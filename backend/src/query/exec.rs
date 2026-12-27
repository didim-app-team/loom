use super::parse::*;
use crate::domain::{Mapping, Ontology, Store};
use crate::graph::{MemoryGraph, MemoryHub};
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet, HashMap};

#[derive(Debug, Clone)]
pub struct QueryError {
    pub code: String,
    pub message: String,
}

#[derive(Debug, Clone)]
pub struct QueryResult {
    pub columns: Vec<String>,
    pub rows: Vec<Map<String, Value>>,
}

pub struct QueryContext<'a> {
    pub tenant_id: &'a str,
    pub ontology: &'a Ontology,
    pub stores: &'a [Store],
    pub mappings: &'a [(String, Mapping)],
    pub graphs: &'a MemoryHub,
}

pub fn run_cypher(
    ctx: &QueryContext<'_>,
    query: &str,
    params: &Map<String, Value>,
) -> Result<QueryResult, QueryError> {
    for key in params.keys() {
        if key.starts_with("__loom_") {
            return Err(qerr("reserved_param", "parameters cannot start with __loom_"));
        }
    }
    let parsed = parse_query(query).map_err(|e| qerr(e.code, e.message))?;
    guard(ctx.ontology, &parsed)?;
    let types = query_types(&parsed);
    let requested = requested_props(ctx, &parsed);
    let usable = select_stores(ctx, &types)?;
    coverage(ctx, &usable, &types, &requested)?;

    let mut merged: Vec<BoundRow> = Vec::new();
    let full_hosts: Vec<&Store> = usable
        .iter()
        .copied()
        .filter(|s| types.iter().all(|t| hosts(ctx, s, t)))
        .collect();
    if !full_hosts.is_empty() {
        for store in full_hosts {
            let mapping = mapping_of(ctx, store);
            let rows = exec_store(ctx, store, mapping, &parsed, params)?;
            merged = merge_rows(merged, rows, ctx.ontology)?;
        }
    } else {
        return Err(qerr(
            "coverage_miss",
            "no pin-matched store hosts every query type",
        ));
    }
    if merged.len() > 10_000 {
        return Err(qerr("intermediate_limit_exceeded", "too many intermediate rows"));
    }
    project(ctx, &parsed, merged, params)
}

pub fn search_entities(
    ctx: &QueryContext<'_>,
    type_name: &str,
    filters: &Map<String, Value>,
    limit: Option<i64>,
) -> Result<QueryResult, QueryError> {
    let Some(ent) = ctx.ontology.entity(type_name) else {
        return Err(qerr("ontology_guard_rejected", "unknown entity type"));
    };
    for key in filters.keys() {
        if !ent.properties.iter().any(|p| p.name == *key) {
            return Err(qerr("ontology_guard_rejected", "unknown filter property"));
        }
    }
    let mut query = format!("MATCH (n:{type_name})");
    if !filters.is_empty() {
        let parts: Vec<String> = filters.keys().map(|k| format!("n.{k} = ${k}")).collect();
        query.push_str(" WHERE ");
        query.push_str(&parts.join(" AND "));
    }
    query.push_str(" RETURN n");
    let lim = limit.unwrap_or(50).clamp(1, 100);
    query.push_str(&format!(" LIMIT {lim}"));
    run_cypher(ctx, &query, filters)
}

fn qerr(code: &str, message: impl Into<String>) -> QueryError {
    QueryError {
        code: code.into(),
        message: message.into(),
    }
}

fn guard(ontology: &Ontology, query: &Query) -> Result<(), QueryError> {
    for pattern in &query.patterns {
        for node in &pattern.nodes {
            let Some(ent) = ontology.entity(&node.label) else {
                return Err(qerr("ontology_guard_rejected", format!("unknown label {}", node.label)));
            };
            for (prop, _) in &node.props {
                if !ent.properties.iter().any(|p| p.name == *prop) {
                    return Err(qerr("ontology_guard_rejected", format!("unknown property {prop}")));
                }
            }
        }
        for rel in &pattern.rels {
            if ontology.relationship(&rel.rel_type).is_none() {
                return Err(qerr(
                    "ontology_guard_rejected",
                    format!("unknown relationship {}", rel.rel_type),
                ));
            }
        }
    }
    Ok(())
}

fn query_types(query: &Query) -> BTreeSet<String> {
    let mut types = BTreeSet::new();
    for pattern in &query.patterns {
        for node in &pattern.nodes {
            types.insert(node.label.clone());
        }
        for rel in &pattern.rels {
            types.insert(rel.rel_type.clone());
        }
    }
    types
}

fn requested_props(ctx: &QueryContext<'_>, query: &Query) -> BTreeMap<String, BTreeSet<String>> {
    let mut vars: HashMap<String, String> = HashMap::new();
    for pattern in &query.patterns {
        for node in &pattern.nodes {
            vars.insert(node.var.clone(), node.label.clone());
        }
        for (i, rel) in pattern.rels.iter().enumerate() {
            if let Some(var) = &rel.var {
                vars.insert(var.clone(), rel.rel_type.clone());
            }
            let _ = i;
        }
    }
    let mut req: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    let mut add = |var: &str, prop: Option<&str>| {
        if let Some(ty) = vars.get(var) {
            let set = req.entry(ty.clone()).or_default();
            if let Some(prop) = prop {
                set.insert(prop.to_string());
            } else if let Some(ent) = ctx.ontology.entity(ty) {
                for p in &ent.properties {
                    set.insert(p.name.clone());
                }
            } else if let Some(rel) = ctx.ontology.relationship(ty) {
                for p in &rel.properties {
                    set.insert(p.name.clone());
                }
            }
        }
    };
    if let Some(filter) = &query.filter {
        collect_expr(filter, &mut add);
    }
    for item in &query.ret.items {
        match item {
            ReturnItem::Var(v) => add(v, None),
            ReturnItem::Prop { var, prop } => add(var, Some(prop)),
            ReturnItem::Count { arg } => match arg {
                CountArg::Star => {}
                CountArg::Var(v) => add(v, None),
                CountArg::Prop { var, prop } => add(var, Some(prop)),
            },
        }
    }
    if let Some((item, _)) = &query.ret.order {
        match item {
            ReturnItem::Var(v) => add(v, None),
            ReturnItem::Prop { var, prop } => add(var, Some(prop)),
            ReturnItem::Count { .. } => {}
        }
    }
    req
}

fn collect_expr(expr: &Expr, add: &mut impl FnMut(&str, Option<&str>)) {
    match expr {
        Expr::And(a, b) => {
            collect_expr(a, add);
            collect_expr(b, add);
        }
        Expr::Not(e) => collect_expr(e, add),
        Expr::Cmp { left, right, .. } => {
            collect_val(left, add);
            collect_val(right, add);
        }
    }
}

fn collect_val(v: &ValueExpr, add: &mut impl FnMut(&str, Option<&str>)) {
    if let ValueExpr::Prop { var, prop } = v {
        add(var, Some(prop));
    }
}

fn mapping_of<'a>(ctx: &'a QueryContext<'_>, store: &Store) -> &'a Mapping {
    ctx.mappings
        .iter()
        .find(|(id, _)| id == &store.id)
        .map(|(_, m)| m)
        .unwrap()
}

fn hosts(ctx: &QueryContext<'_>, store: &Store, ty: &str) -> bool {
    ctx.mappings
        .iter()
        .any(|(id, m)| id == &store.id && m.hosts_type(ty))
}

fn select_stores<'a>(ctx: &'a QueryContext<'_>, types: &BTreeSet<String>) -> Result<Vec<&'a Store>, QueryError> {
    let mut usable = Vec::new();
    for store in ctx.stores {
        let mapping = ctx.mappings.iter().find(|(id, _)| id == &store.id);
        let Some((_, mapping)) = mapping else {
            continue;
        };
        if store.ontology_version != ctx.ontology.ontology_version {
            if types.iter().any(|t| mapping.hosts_type(t)) {
                return Err(qerr(
                    "ontology_version_mismatch",
                    format!("store {} pin does not match tenant version", store.id),
                ));
            }
            continue;
        }
        usable.push(store);
    }
    Ok(usable)
}

fn coverage(
    ctx: &QueryContext<'_>,
    usable: &[&Store],
    types: &BTreeSet<String>,
    requested: &BTreeMap<String, BTreeSet<String>>,
) -> Result<(), QueryError> {
    for ty in types {
        let hosts: Vec<&&Store> = usable.iter().filter(|s| hosts(ctx, s, ty)).collect();
        if hosts.is_empty() {
            return Err(qerr("coverage_miss", format!("{ty} is not hosted")));
        }
        if let Some(props) = requested.get(ty) {
            for store in hosts {
                let mapping = mapping_of(ctx, store);
                let map = mapping
                    .entity(ty)
                    .map(|e| &e.property_map)
                    .or_else(|| mapping.relationship(ty).map(|r| &r.property_map));
                if let Some(map) = map {
                    for prop in props {
                        if !map.contains_key(prop) {
                            return Err(qerr(
                                "coverage_miss",
                                format!("{ty}.{prop} is not mapped on {}", store.id),
                            ));
                        }
                    }
                }
            }
        }
    }
    Ok(())
}

#[derive(Clone)]
struct BoundRow {
    vars: HashMap<String, Bound>,
}

#[derive(Clone)]
enum Bound {
    Node {
        ty: String,
        keys: BTreeMap<String, Value>,
        props: BTreeMap<String, Value>,
    },
    Rel {
        ty: String,
        props: BTreeMap<String, Value>,
    },
}

fn exec_store(
    ctx: &QueryContext<'_>,
    store: &Store,
    mapping: &Mapping,
    query: &Query,
    params: &Map<String, Value>,
) -> Result<Vec<BoundRow>, QueryError> {
    let graph = ctx.graphs.get(ctx.tenant_id, &store.id);
    let mut rows = vec![BoundRow {
        vars: HashMap::new(),
    }];
    for pattern in &query.patterns {
        rows = match_pattern(&graph, mapping, pattern, rows, params)?;
    }
    if let Some(filter) = &query.filter {
        rows.retain(|row| eval_expr(filter, row, params).unwrap_or(false));
    }
    Ok(rows)
}

fn match_pattern(
    graph: &MemoryGraph,
    mapping: &Mapping,
    pattern: &Pattern,
    start: Vec<BoundRow>,
    params: &Map<String, Value>,
) -> Result<Vec<BoundRow>, QueryError> {
    let mut rows = start;
    let first = &pattern.nodes[0];
    rows = expand_node(graph, mapping, first, rows, params)?;
    for (i, rel) in pattern.rels.iter().enumerate() {
        let next = &pattern.nodes[i + 1];
        rows = expand_rel(graph, mapping, &pattern.nodes[i], rel, next, rows, params)?;
    }
    Ok(rows)
}

fn expand_node(
    graph: &MemoryGraph,
    mapping: &Mapping,
    node: &NodePat,
    rows: Vec<BoundRow>,
    params: &Map<String, Value>,
) -> Result<Vec<BoundRow>, QueryError> {
    let em = mapping
        .entity(&node.label)
        .ok_or_else(|| qerr("coverage_miss", "entity not mapped"))?;
    let mut out = Vec::new();
    for row in rows {
        if let Some(Bound::Node { .. }) = row.vars.get(&node.var) {
            out.push(row);
            continue;
        }
        for gnode in &graph.nodes {
            if gnode.label != em.store_label {
                continue;
            }
            let bound = bind_node(mapping, &node.label, &gnode.props);
            if !node_props_match(node, &bound, params)? {
                continue;
            }
            let mut next = row.clone();
            next.vars.insert(node.var.clone(), bound);
            out.push(next);
        }
    }
    Ok(out)
}

fn expand_rel(
    graph: &MemoryGraph,
    mapping: &Mapping,
    left: &NodePat,
    rel: &RelPat,
    right: &NodePat,
    rows: Vec<BoundRow>,
    params: &Map<String, Value>,
) -> Result<Vec<BoundRow>, QueryError> {
    let rm = mapping
        .relationship(&rel.rel_type)
        .ok_or_else(|| qerr("coverage_miss", "relationship not mapped"))?;
    let rem = mapping
        .entity(&right.label)
        .ok_or_else(|| qerr("coverage_miss", "entity not mapped"))?;
    let mut out = Vec::new();
    for row in rows {
        let Some(Bound::Node { keys: left_keys, .. }) = row.vars.get(&left.var) else {
            continue;
        };
        let left_idx = find_node(graph, mapping, &left.label, left_keys);
        let Some(left_idx) = left_idx else { continue };
        for grel in &graph.rels {
            if grel.rel_type != rm.store_type {
                continue;
            }
            let other = match rel.dir {
                RelDir::Out if grel.from == left_idx => grel.to,
                RelDir::In if grel.to == left_idx => grel.from,
                RelDir::Undirected if grel.from == left_idx => grel.to,
                RelDir::Undirected if grel.to == left_idx => grel.from,
                _ => continue,
            };
            let gnode = &graph.nodes[other];
            if gnode.label != rem.store_label {
                continue;
            }
            let bound = bind_node(mapping, &right.label, &gnode.props);
            if !node_props_match(right, &bound, params)? {
                continue;
            }
            let mut next = row.clone();
            if let Some(var) = &rel.var {
                next.vars.insert(
                    var.clone(),
                    Bound::Rel {
                        ty: rel.rel_type.clone(),
                        props: bind_rel_props(mapping, &rel.rel_type, &grel.props),
                    },
                );
            }
            next.vars.insert(right.var.clone(), bound);
            out.push(next);
        }
    }
    Ok(out)
}

fn find_node(
    graph: &MemoryGraph,
    mapping: &Mapping,
    ty: &str,
    keys: &BTreeMap<String, Value>,
) -> Option<usize> {
    let em = mapping.entity(ty)?;
    graph.nodes.iter().position(|n| {
        n.label == em.store_label
            && keys.iter().all(|(k, v)| {
                em.property_map
                    .get(k)
                    .and_then(|sp| n.props.get(sp))
                    == Some(v)
            })
    })
}

fn bind_node(mapping: &Mapping, ty: &str, store_props: &Map<String, Value>) -> Bound {
    let em = mapping.entity(ty).unwrap();
    let mut props = BTreeMap::new();
    for (domain, store) in &em.property_map {
        if let Some(v) = store_props.get(store) {
            props.insert(domain.clone(), v.clone());
        }
    }
    let mut keys = BTreeMap::new();
    // id keys filled later if ontology available; use mapped keys present
    for (k, v) in &props {
        keys.insert(k.clone(), v.clone());
    }
    Bound::Node {
        ty: ty.into(),
        keys,
        props,
    }
}

fn bind_rel_props(mapping: &Mapping, ty: &str, store_props: &Map<String, Value>) -> BTreeMap<String, Value> {
    let mut props = BTreeMap::new();
    if let Some(rm) = mapping.relationship(ty) {
        for (domain, store) in &rm.property_map {
            if let Some(v) = store_props.get(store) {
                props.insert(domain.clone(), v.clone());
            }
        }
    }
    props
}

fn node_props_match(node: &NodePat, bound: &Bound, params: &Map<String, Value>) -> Result<bool, QueryError> {
    let Bound::Node { props, .. } = bound else {
        return Ok(false);
    };
    for (k, expr) in &node.props {
        let want = eval_value(expr, &BoundRow { vars: HashMap::new() }, params)?;
        if props.get(k) != Some(&want) {
            return Ok(false);
        }
    }
    Ok(true)
}

fn eval_expr(expr: &Expr, row: &BoundRow, params: &Map<String, Value>) -> Result<bool, QueryError> {
    match expr {
        Expr::And(a, b) => Ok(eval_expr(a, row, params)? && eval_expr(b, row, params)?),
        Expr::Not(e) => Ok(!eval_expr(e, row, params)?),
        Expr::Cmp { left, op, right } => {
            let l = eval_value(left, row, params)?;
            let r = eval_value(right, row, params)?;
            Ok(cmp(&l, *op, &r))
        }
    }
}

fn eval_value(expr: &ValueExpr, row: &BoundRow, params: &Map<String, Value>) -> Result<Value, QueryError> {
    match expr {
        ValueExpr::Literal(v) => Ok(v.clone()),
        ValueExpr::Param(name) => params
            .get(name)
            .cloned()
            .ok_or_else(|| qerr("unsupported_cypher", format!("missing param {name}"))),
        ValueExpr::Prop { var, prop } => match row.vars.get(var) {
            Some(Bound::Node { props, .. }) | Some(Bound::Rel { props, .. }) => {
                Ok(props.get(prop).cloned().unwrap_or(Value::Null))
            }
            None => Ok(Value::Null),
        },
    }
}

fn cmp(left: &Value, op: CmpOp, right: &Value) -> bool {
    match op {
        CmpOp::Eq => left == right,
        CmpOp::Ne => left != right,
        CmpOp::Lt | CmpOp::Le | CmpOp::Gt | CmpOp::Ge => {
            let (Some(l), Some(r)) = (as_f64(left), as_f64(right)) else {
                return false;
            };
            match op {
                CmpOp::Lt => l < r,
                CmpOp::Le => l <= r,
                CmpOp::Gt => l > r,
                CmpOp::Ge => l >= r,
                _ => false,
            }
        }
    }
}

fn as_f64(v: &Value) -> Option<f64> {
    v.as_f64().or_else(|| v.as_i64().map(|n| n as f64))
}

fn merge_rows(
    mut left: Vec<BoundRow>,
    right: Vec<BoundRow>,
    ontology: &Ontology,
) -> Result<Vec<BoundRow>, QueryError> {
    if left.is_empty() {
        return Ok(right);
    }
    for row in right {
        if let Some(existing) = left.iter_mut().find(|l| same_identity(l, &row, ontology)) {
            merge_bound(existing, &row)?;
        } else {
            left.push(row);
        }
    }
    Ok(left)
}

fn same_identity(a: &BoundRow, b: &BoundRow, ontology: &Ontology) -> bool {
    if a.vars.len() != b.vars.len() {
        return false;
    }
    a.vars.iter().all(|(var, bound)| match (bound, b.vars.get(var)) {
        (Bound::Node { ty, props, .. }, Some(Bound::Node { ty: ty2, props: props2, .. })) if ty == ty2 => {
            let keys = ontology.entity(ty).map(|e| e.id_keys.clone()).unwrap_or_default();
            keys.iter().all(|k| props.get(k) == props2.get(k))
        }
        (Bound::Rel { ty, .. }, Some(Bound::Rel { ty: ty2, .. })) => ty == ty2,
        _ => false,
    })
}

fn merge_bound(left: &mut BoundRow, right: &BoundRow) -> Result<(), QueryError> {
    for (var, rb) in &right.vars {
        if let (Some(Bound::Node { props, .. }), Bound::Node { props: rp, .. }) =
            (left.vars.get_mut(var), rb)
        {
            for (k, v) in rp {
                match props.get(k) {
                    None | Some(Value::Null) => {
                        props.insert(k.clone(), v.clone());
                    }
                    Some(existing) if existing == v || v.is_null() => {}
                    Some(_) => {
                        return Err(qerr(
                            "coverage_miss",
                            "duplicate hosting produced conflicting values",
                        ));
                    }
                }
            }
        }
    }
    Ok(())
}

fn project(
    ctx: &QueryContext<'_>,
    query: &Query,
    rows: Vec<BoundRow>,
    params: &Map<String, Value>,
) -> Result<QueryResult, QueryError> {
    let _ = params;
    let columns: Vec<String> = query
        .ret
        .items
        .iter()
        .map(|item| match item {
            ReturnItem::Var(v) => v.clone(),
            ReturnItem::Prop { var, prop } => format!("{var}.{prop}"),
            ReturnItem::Count { .. } => "count".into(),
        })
        .collect();
    let mut out = Vec::new();
    if query.ret.items.iter().any(|i| matches!(i, ReturnItem::Count { .. })) {
        let mut row = Map::new();
        for (i, item) in query.ret.items.iter().enumerate() {
            if let ReturnItem::Count { arg } = item {
                let n = match arg {
                    CountArg::Star => rows.len() as i64,
                    CountArg::Var(v) => rows.iter().filter(|r| r.vars.contains_key(v)).count() as i64,
                    CountArg::Prop { var, prop } => rows
                        .iter()
                        .filter(|r| match r.vars.get(var) {
                            Some(Bound::Node { props, .. }) | Some(Bound::Rel { props, .. }) => {
                                props.get(prop).map(|v| !v.is_null()).unwrap_or(false)
                            }
                            None => false,
                        })
                        .count() as i64,
                };
                row.insert(columns[i].clone(), json!(n));
            }
        }
        return Ok(QueryResult {
            columns,
            rows: vec![row],
        });
    }
    for bound in rows {
        let mut row = Map::new();
        for (i, item) in query.ret.items.iter().enumerate() {
            let value = match item {
                ReturnItem::Var(v) => match bound.vars.get(v) {
                    Some(Bound::Node { ty, props, .. }) => {
                        let mapped = mapped_props(ctx, ty);
                        let mut obj = Map::new();
                        for p in mapped {
                            if let Some(val) = props.get(&p) {
                                obj.insert(p, val.clone());
                            }
                        }
                        Value::Object(obj)
                    }
                    Some(Bound::Rel { props, .. }) => {
                        Value::Object(props.iter().map(|(k, v)| (k.clone(), v.clone())).collect())
                    }
                    None => Value::Null,
                },
                ReturnItem::Prop { var, prop } => match bound.vars.get(var) {
                    Some(Bound::Node { props, .. }) | Some(Bound::Rel { props, .. }) => {
                        props.get(prop).cloned().unwrap_or(Value::Null)
                    }
                    None => Value::Null,
                },
                ReturnItem::Count { .. } => Value::Null,
            };
            row.insert(columns[i].clone(), value);
        }
        out.push(row);
    }
    if query.ret.distinct {
        let mut seen = BTreeSet::new();
        out.retain(|row| seen.insert(serde_json::to_string(row).unwrap()));
    }
    if let Some((item, desc)) = &query.ret.order {
        let key = match item {
            ReturnItem::Var(v) => v.clone(),
            ReturnItem::Prop { var, prop } => format!("{var}.{prop}"),
            ReturnItem::Count { .. } => "count".into(),
        };
        out.sort_by(|a, b| {
            let ord = format!("{}", a.get(&key).unwrap_or(&Value::Null))
                .cmp(&format!("{}", b.get(&key).unwrap_or(&Value::Null)));
            if *desc { ord.reverse() } else { ord }
        });
    }
    if let Some(skip) = query.ret.skip {
        out = out.into_iter().skip(skip as usize).collect();
    }
    let limit = query.ret.limit.unwrap_or(50).clamp(1, 100) as usize;
    out.truncate(limit);
    Ok(QueryResult { columns, rows: out })
}

fn mapped_props(ctx: &QueryContext<'_>, ty: &str) -> BTreeSet<String> {
    let mut set = BTreeSet::new();
    for store in ctx.stores {
        if store.ontology_version != ctx.ontology.ontology_version {
            continue;
        }
        if let Some((_, m)) = ctx.mappings.iter().find(|(id, _)| id == &store.id) {
            if let Some(em) = m.entity(ty) {
                set.extend(em.property_map.keys().cloned());
            }
        }
    }
    set
}
