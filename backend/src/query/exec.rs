use super::parse::*;
use crate::domain::{Mapping, Ontology, Store};
use crate::graph::{MemoryGraph, MemoryHub};
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet, HashMap};

#[path = "live.rs"]
mod live;
use live::Push;
#[path = "vector.rs"]
mod vector;
pub use vector::{search_similar, vector_store};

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

pub async fn run_cypher(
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
    reject_distinct_rels(&parsed)?;
    check_params(&parsed, params)?;
    let types = query_types(&parsed);
    let requested = requested_props(ctx, &parsed);
    guard_props(ctx.ontology, &requested)?;
    let usable = select_stores(ctx, &types)?;
    reject_unconnected_live(ctx, usable.as_slice(), &types)?;
    coverage(ctx, &usable, &types, &requested)?;
    reject_cross_store(ctx, &usable, &parsed)?;

    let mut limit = None;
    let mut order = None;
    if let [Clause::Match { optional: false, patterns, filter }] = parsed.clauses.as_slice() {
        if let [pattern] = patterns.as_slice() {
            let types = pattern_types(pattern);
            let hosts: Vec<&Store> = usable
                .iter()
                .copied()
                .filter(|s| types.iter().all(|t| hosts(ctx, s, t)))
                .collect();
            if let [store] = hosts.as_slice() {
                if crate::graph::has_live_adapter(&store.kind) {
                    if !parsed.ret.distinct && parsed.ret.items.iter().any(ReturnItem::is_aggregate) {
                        let groups = live::aggregate_live(ctx, store, pattern, filter.as_ref(), &parsed.ret.items, params).await?;
                        if let Some(groups) = groups {
                            let columns = columns_of(&parsed.ret);
                            let mut out = Vec::with_capacity(groups.len());
                            for group in groups {
                                let row: Map<String, Value> = columns.iter().cloned().zip(group).collect();
                                out.push((group_sort_key(&parsed.ret, &columns, &row)?, row));
                            }
                            return Ok(finish(&parsed.ret, columns, out));
                        }
                    } else if !parsed.ret.distinct {
                        order = order_prop(&parsed.ret);
                        if parsed.ret.order.is_none() || order.is_some() {
                            let skip = parsed.ret.skip.unwrap_or(0).max(0) as usize;
                            let take = parsed.ret.limit.unwrap_or(50).clamp(1, 100) as usize;
                            limit = Some(skip.saturating_add(take));
                        }
                    }
                }
            }
        }
    }

    let mut rows = vec![BoundRow {
        vars: HashMap::new(),
    }];
    for clause in &parsed.clauses {
        rows = apply_clause(ctx, &usable, clause, rows, params, Push { filter: None, limit, order }).await?;
        if rows.len() > 10_000 {
            return Err(qerr("intermediate_limit_exceeded", "too many intermediate rows"));
        }
    }
    project(ctx, &parsed, rows, params)
}

/// `ORDER BY`가 가리키는 속성. 별칭이면 그 항목의 속성을 쓴다.
fn order_prop(ret: &ReturnClause) -> Option<(&str, &str, bool)> {
    let (item, desc) = ret.order.as_ref()?;
    let item = match item {
        ReturnItem::Var(v) => ret.aliases.iter().position(|a| a.as_ref() == Some(v)).map_or(item, |i| &ret.items[i]),
        other => other,
    };
    match item {
        ReturnItem::Prop { var, prop } => Some((var, prop, *desc)),
        _ => None,
    }
}

pub async fn search_entities(
    ctx: &QueryContext<'_>,
    type_name: &str,
    filters: &Map<String, Value>,
    limit: Option<i64>,
) -> Result<QueryResult, QueryError> {
    check_search(ctx, type_name, filters)?;
    let lim = limit.unwrap_or(50).clamp(1, 100);
    run_cypher(ctx, &search_query(type_name, filters, lim), filters).await
}

fn check_search<'a>(
    ctx: &QueryContext<'a>,
    type_name: &str,
    filters: &Map<String, Value>,
) -> Result<&'a crate::domain::EntityType, QueryError> {
    let Some(ent) = ctx.ontology.entity(type_name) else {
        return Err(qerr("ontology_guard_rejected", "unknown entity type"));
    };
    for (key, value) in filters {
        let Some(def) = ent.properties.iter().find(|p| p.name == *key) else {
            return Err(qerr("ontology_guard_rejected", "unknown filter property"));
        };
        let fits = match def.ty.as_str() {
            "int" => value.is_i64() || value.is_u64(),
            "float" => value.is_number(),
            "bool" => value.is_boolean(),
            _ => value.is_string(),
        };
        if !fits {
            return Err(qerr("invalid_argument", format!("filter {key} expects {}", def.ty)));
        }
    }
    Ok(ent)
}

fn search_query(type_name: &str, filters: &Map<String, Value>, lim: i64) -> String {
    let mut query = format!("MATCH (n:{type_name})");
    if !filters.is_empty() {
        let parts: Vec<String> = filters.keys().map(|k| format!("n.{k} = ${k}")).collect();
        query.push_str(" WHERE ");
        query.push_str(&parts.join(" AND "));
    }
    query.push_str(&format!(" RETURN n LIMIT {lim}"));
    query
}

fn qerr(code: &str, message: impl Into<String>) -> QueryError {
    QueryError {
        code: code.into(),
        message: message.into(),
    }
}

fn check_params(query: &Query, params: &Map<String, Value>) -> Result<(), QueryError> {
    fn value(v: &ValueExpr, params: &Map<String, Value>) -> Result<(), QueryError> {
        match v {
            ValueExpr::Param(name) if !params.contains_key(name) => Err(qerr("invalid_argument", format!("missing param {name}"))),
            ValueExpr::List(items) => items.iter().try_for_each(|i| value(i, params)),
            _ => Ok(()),
        }
    }
    fn expr(e: &Expr, params: &Map<String, Value>) -> Result<(), QueryError> {
        match e {
            Expr::Or(a, b) | Expr::And(a, b) => {
                expr(a, params)?;
                expr(b, params)
            }
            Expr::Not(e) => expr(e, params),
            Expr::Cmp { left, right, .. } => {
                value(left, params)?;
                value(right, params)
            }
        }
    }
    for clause in &query.clauses {
        let filter = match clause {
            Clause::Unwind { list, .. } => {
                value(list, params)?;
                None
            }
            Clause::Match { patterns, filter, .. } => {
                for (_, v) in patterns.iter().flat_map(|p| &p.nodes).flat_map(|n| &n.props) {
                    value(v, params)?;
                }
                filter.as_ref()
            }
            Clause::With { filter, .. } => filter.as_ref(),
        };
        if let Some(filter) = filter {
            expr(filter, params)?;
        }
    }
    Ok(())
}

fn patterns_of(query: &Query) -> Vec<&Pattern> {
    let mut out = Vec::new();
    for clause in &query.clauses {
        if let Clause::Match { patterns, .. } = clause {
            out.extend(patterns);
        }
    }
    out
}

fn guard(ontology: &Ontology, query: &Query) -> Result<(), QueryError> {
    for pattern in patterns_of(query) {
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

fn guard_props(ontology: &Ontology, requested: &BTreeMap<String, BTreeSet<String>>) -> Result<(), QueryError> {
    for (ty, props) in requested {
        let known = ontology
            .entity(ty)
            .map(|e| &e.properties)
            .or_else(|| ontology.relationship(ty).map(|r| &r.properties));
        let Some(known) = known else { continue };
        for prop in props {
            if !known.iter().any(|p| p.name == *prop) {
                return Err(qerr("ontology_guard_rejected", format!("unknown property {ty}.{prop}")));
            }
        }
    }
    Ok(())
}

fn query_types(query: &Query) -> BTreeSet<String> {
    let mut types = BTreeSet::new();
    for pattern in patterns_of(query) {
        for node in &pattern.nodes {
            types.insert(node.label.clone());
        }
        for rel in &pattern.rels {
            types.insert(rel.rel_type.clone());
        }
    }
    types
}

fn var_types(query: &Query) -> HashMap<String, String> {
    let mut vars = HashMap::new();
    for pattern in patterns_of(query) {
        for node in &pattern.nodes {
            vars.insert(node.var.clone(), node.label.clone());
        }
        for rel in &pattern.rels {
            if let Some(var) = &rel.var {
                vars.insert(var.clone(), rel.rel_type.clone());
            }
        }
    }
    vars
}

fn requested_props(ctx: &QueryContext<'_>, query: &Query) -> BTreeMap<String, BTreeSet<String>> {
    let vars = var_types(query);
    let mut req: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    let mut add = |var: &str, prop: Option<&str>| {
        if let Some(ty) = vars.get(var) {
            let set = req.entry(ty.clone()).or_default();
            if let Some(prop) = prop {
                set.insert(prop.to_string());
            } else {
                set.extend(mapped_props(ctx, ty));
            }
        }
    };
    for clause in &query.clauses {
        match clause {
            Clause::Match { patterns, filter, .. } => {
                for pattern in patterns {
                    for node in &pattern.nodes {
                        for (prop, _) in &node.props {
                            add(&node.var, Some(prop));
                        }
                    }
                }
                if let Some(filter) = filter {
                    collect_expr(filter, &mut add);
                }
            }
            Clause::With { items, filter } => {
                for item in items {
                    collect_return(&item.item, &mut add);
                }
                if let Some(filter) = filter {
                    collect_expr(filter, &mut add);
                }
            }
            Clause::Unwind { .. } => {}
        }
    }
    for item in &query.ret.items {
        collect_return(item, &mut add);
    }
    if let Some((item, _)) = &query.ret.order {
        collect_return(item, &mut add);
    }
    req
}

fn collect_return(item: &ReturnItem, add: &mut impl FnMut(&str, Option<&str>)) {
    match item {
        ReturnItem::Var(v) => add(v, None),
        ReturnItem::Prop { var, prop } => add(var, Some(prop)),
        ReturnItem::Count { arg } | ReturnItem::Agg { arg, .. } => match arg {
            CountArg::Star => {}
            CountArg::Var(v) => add(v, None),
            CountArg::Prop { var, prop } => add(var, Some(prop)),
        },
    }
}

fn collect_expr(expr: &Expr, add: &mut impl FnMut(&str, Option<&str>)) {
    match expr {
        Expr::Or(a, b) | Expr::And(a, b) => {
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
    match v {
        ValueExpr::Prop { var, prop } => add(var, Some(prop)),
        ValueExpr::List(items) => {
            for item in items {
                collect_val(item, add);
            }
        }
        _ => {}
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

fn reject_unconnected_live(
    ctx: &QueryContext<'_>,
    usable: &[&Store],
    types: &BTreeSet<String>,
) -> Result<(), QueryError> {
    if let Some(store) = usable.iter().find(|store| {
        crate::domain::is_live_store_kind(&store.kind)
            && !crate::graph::has_live_adapter(&store.kind)
            && types.iter().any(|t| hosts(ctx, store, t))
    }) {
        return Err(qerr(
            "unsupported_cypher",
            format!("store {} kind {} adapter is not connected", store.id, store.kind),
        ));
    }
    Ok(())
}

fn select_stores<'a>(ctx: &'a QueryContext<'_>, types: &BTreeSet<String>) -> Result<Vec<&'a Store>, QueryError> {
    let mut usable = Vec::new();
    for store in ctx.stores {
        if crate::domain::is_vector_store_kind(&store.kind) {
            continue;
        }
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

fn reject_cross_store(
    ctx: &QueryContext<'_>,
    usable: &[&Store],
    query: &Query,
) -> Result<(), QueryError> {
    for pattern in patterns_of(query) {
        for rel in &pattern.rels {
            if rel.hops.is_some() {
                let rel_hosts: Vec<_> = usable
                    .iter()
                    .copied()
                    .filter(|s| hosts(ctx, s, &rel.rel_type))
                    .collect();
                if rel_hosts.len() != 1
                    || !pattern_types(pattern)
                        .iter()
                        .all(|t| hosts(ctx, rel_hosts[0], t))
                {
                    return Err(qerr(
                        "unsupported_cypher",
                        "variable length cannot cross store boundaries",
                    ));
                }
            }
        }
    }
    let vars = var_types(query);
    for clause in &query.clauses {
        let filter = match clause {
            Clause::Match { filter, .. } | Clause::With { filter, .. } => filter.as_ref(),
            Clause::Unwind { .. } => None,
        };
        if let Some(filter) = filter {
            check_or_store(ctx, usable, filter, &vars)?;
        }
    }
    Ok(())
}

fn check_or_store(
    ctx: &QueryContext<'_>,
    usable: &[&Store],
    expr: &Expr,
    vars: &HashMap<String, String>,
) -> Result<(), QueryError> {
    match expr {
        Expr::Or(a, b) => {
            let mut names = BTreeSet::new();
            collect_vars(a, &mut names);
            collect_vars(b, &mut names);
            let types: BTreeSet<String> = names
                .iter()
                .filter_map(|v| vars.get(v).cloned())
                .collect();
            let common = usable
                .iter()
                .any(|s| types.iter().all(|t| hosts(ctx, s, t)));
            if !types.is_empty() && !common {
                return Err(qerr(
                    "unsupported_cypher",
                    "OR cannot span variables on different stores",
                ));
            }
            check_or_store(ctx, usable, a, vars)?;
            check_or_store(ctx, usable, b, vars)
        }
        Expr::And(a, b) => {
            check_or_store(ctx, usable, a, vars)?;
            check_or_store(ctx, usable, b, vars)
        }
        Expr::Not(e) => check_or_store(ctx, usable, e, vars),
        Expr::Cmp { .. } => Ok(()),
    }
}

fn collect_vars(expr: &Expr, out: &mut BTreeSet<String>) {
    match expr {
        Expr::Or(a, b) | Expr::And(a, b) => {
            collect_vars(a, out);
            collect_vars(b, out);
        }
        Expr::Not(e) => collect_vars(e, out),
        Expr::Cmp { left, right, .. } => {
            collect_val_vars(left, out);
            collect_val_vars(right, out);
        }
    }
}

fn collect_val_vars(v: &ValueExpr, out: &mut BTreeSet<String>) {
    match v {
        ValueExpr::Prop { var, .. } | ValueExpr::Var(var) => {
            out.insert(var.clone());
        }
        ValueExpr::List(items) => {
            for item in items {
                collect_val_vars(item, out);
            }
        }
        _ => {}
    }
}

fn pattern_types(pattern: &Pattern) -> BTreeSet<String> {
    let mut types = BTreeSet::new();
    for node in &pattern.nodes {
        types.insert(node.label.clone());
    }
    for rel in &pattern.rels {
        types.insert(rel.rel_type.clone());
    }
    types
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
    Scalar(Value),
}

async fn apply_clause(
    ctx: &QueryContext<'_>,
    usable: &[&Store],
    clause: &Clause,
    rows: Vec<BoundRow>,
    params: &Map<String, Value>,
    push: Push<'_>,
) -> Result<Vec<BoundRow>, QueryError> {
    match clause {
        Clause::Unwind { list, alias } => unwind_rows(list, alias, rows, params),
        Clause::Match {
            optional,
            patterns,
            filter,
        } => {
            let push = Push { filter: filter.as_ref(), ..push };
            if *optional {
                const SRC: &str = "__loom_src";
                let mut matched: Vec<BoundRow> = rows
                    .iter()
                    .enumerate()
                    .map(|(i, row)| {
                        let mut row = row.clone();
                        row.vars.insert(SRC.into(), Bound::Scalar(json!(i)));
                        row
                    })
                    .collect();
                for pattern in patterns {
                    matched = match_pattern_all(ctx, usable, pattern, matched, params, push).await?;
                }
                if let Some(filter) = filter {
                    matched.retain(|r| eval_expr(filter, r, params).unwrap_or(false));
                }
                let mut by_src: Vec<Vec<BoundRow>> = vec![Vec::new(); rows.len()];
                for mut row in matched {
                    if let Some(Bound::Scalar(src)) = row.vars.remove(SRC) {
                        by_src[src.as_u64().unwrap() as usize].push(row);
                    }
                }
                let mut out = Vec::new();
                for (row, hits) in rows.into_iter().zip(by_src) {
                    if hits.is_empty() {
                        out.push(row);
                    } else {
                        out.extend(hits);
                    }
                }
                Ok(out)
            } else {
                let mut next = rows;
                for pattern in patterns {
                    next = match_pattern_all(ctx, usable, pattern, next, params, push).await?;
                }
                if let Some(filter) = filter {
                    next.retain(|r| eval_expr(filter, r, params).unwrap_or(false));
                }
                Ok(next)
            }
        }
        Clause::With { items, filter } => {
            let mut next = Vec::new();
            for row in rows {
                next.push(project_with(items, &row)?);
            }
            if let Some(filter) = filter {
                next.retain(|r| eval_expr(filter, r, params).unwrap_or(false));
            }
            Ok(next)
        }
    }
}

fn unwind_rows(
    list: &ValueExpr,
    alias: &str,
    rows: Vec<BoundRow>,
    params: &Map<String, Value>,
) -> Result<Vec<BoundRow>, QueryError> {
    let mut out = Vec::new();
    for row in rows {
        let value = eval_value(list, &row, params)?;
        let Some(items) = value.as_array() else {
            if value.is_null() {
                continue;
            }
            return Err(qerr("unsupported_cypher", "UNWIND expects a list"));
        };
        for item in items {
            let mut next = row.clone();
            next.vars.insert(alias.to_string(), Bound::Scalar(item.clone()));
            out.push(next);
        }
    }
    Ok(out)
}

fn project_with(items: &[WithItem], row: &BoundRow) -> Result<BoundRow, QueryError> {
    let mut next = BoundRow {
        vars: HashMap::new(),
    };
    for item in items {
        let name = item.alias.clone().unwrap_or_else(|| match &item.item {
            ReturnItem::Var(v) => v.clone(),
            ReturnItem::Prop { var, prop } => format!("{var}.{prop}"),
            ReturnItem::Count { .. } | ReturnItem::Agg { .. } => "count".into(),
        });
        let bound = match &item.item {
            ReturnItem::Var(v) => row
                .vars
                .get(v)
                .cloned()
                .unwrap_or(Bound::Scalar(Value::Null)),
            ReturnItem::Prop { var, prop } => Bound::Scalar(prop_value(row, var, prop)),
            ReturnItem::Count { .. } => {
                return Err(qerr("unsupported_cypher", "count in WITH is outside M7b"));
            }
            ReturnItem::Agg { func, .. } => {
                return Err(qerr("unsupported_cypher", format!("{} in WITH is not supported", func.name())));
            }
        };
        next.vars.insert(name, bound);
    }
    Ok(next)
}

async fn match_pattern_all(
    ctx: &QueryContext<'_>,
    usable: &[&Store],
    pattern: &Pattern,
    start: Vec<BoundRow>,
    params: &Map<String, Value>,
    push: Push<'_>,
) -> Result<Vec<BoundRow>, QueryError> {
    let types = pattern_types(pattern);
    let hosts: Vec<&Store> = usable
        .iter()
        .copied()
        .filter(|s| types.iter().all(|t| hosts(ctx, s, t)))
        .collect();
    if !hosts.is_empty() {
        let mut merged = Vec::new();
        for store in hosts {
            let rows = if crate::graph::has_live_adapter(&store.kind) {
                live::match_live(ctx, store, pattern, start.clone(), params, push).await?
            } else {
                let mapping = mapping_of(ctx, store);
                let graph = ctx.graphs.get(ctx.tenant_id, &store.id);
                match_pattern(&graph, mapping, pattern, start.clone(), params)?
            };
            merged = merge_rows(merged, rows, ctx.ontology)?;
        }
        return Ok(merged);
    }
    split_pattern(ctx, usable, pattern, start, params, Push { filter: push.filter, ..Push::default() }).await
}

async fn split_pattern(
    ctx: &QueryContext<'_>,
    usable: &[&Store],
    pattern: &Pattern,
    start: Vec<BoundRow>,
    params: &Map<String, Value>,
    push: Push<'_>,
) -> Result<Vec<BoundRow>, QueryError> {
    if pattern.rels.iter().any(|r| r.hops.is_some()) {
        return Err(qerr(
            "unsupported_cypher",
            "variable length cannot cross store boundaries",
        ));
    }
    let mut rows = start;
    rows = expand_node_all(ctx, usable, &pattern.nodes[0], rows, params, push).await?;
    for (i, rel) in pattern.rels.iter().enumerate() {
        let left = &pattern.nodes[i];
        let right = &pattern.nodes[i + 1];
        let mut next = Vec::new();
        for store in usable {
            if !(hosts(ctx, store, &rel.rel_type)
                && hosts(ctx, store, &left.label)
                && hosts(ctx, store, &right.label))
            {
                continue;
            }
            let part = if crate::graph::has_live_adapter(&store.kind) {
                let hop = Pattern { nodes: vec![left.clone(), right.clone()], rels: vec![rel.clone()] };
                live::match_live(ctx, store, &hop, rows.clone(), params, push).await?
            } else {
                let mapping = mapping_of(ctx, store);
                let graph = ctx.graphs.get(ctx.tenant_id, &store.id);
                expand_rel(&graph, mapping, left, rel, right, rows.clone(), params)?
            };
            next = merge_rows(next, part, ctx.ontology)?;
        }
        rows = next;
    }
    Ok(rows)
}

async fn expand_node_all(
    ctx: &QueryContext<'_>,
    usable: &[&Store],
    node: &NodePat,
    rows: Vec<BoundRow>,
    params: &Map<String, Value>,
    push: Push<'_>,
) -> Result<Vec<BoundRow>, QueryError> {
    let mut merged = Vec::new();
    let mut any = false;
    for store in usable {
        if !hosts(ctx, store, &node.label) {
            continue;
        }
        any = true;
        let part = if crate::graph::has_live_adapter(&store.kind) {
            let (bound, free): (Vec<_>, Vec<_>) = rows
                .iter()
                .cloned()
                .partition(|r| matches!(r.vars.get(&node.var), Some(Bound::Node { .. })));
            let single = Pattern { nodes: vec![node.clone()], rels: vec![] };
            let mut part = live::match_live(ctx, store, &single, free, params, push).await?;
            part.extend(bound);
            part
        } else {
            let mapping = mapping_of(ctx, store);
            let graph = ctx.graphs.get(ctx.tenant_id, &store.id);
            expand_node(&graph, mapping, node, rows.clone(), params)?
        };
        merged = merge_rows(merged, part, ctx.ontology)?;
    }
    if !any {
        return Err(qerr("coverage_miss", format!("{} is not hosted", node.label)));
    }
    Ok(merged)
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
    if let Some((min, max)) = rel.hops {
        return expand_var_rel(graph, mapping, left, rel, right, rows, params, min, max);
    }
    let rm = mapping
        .relationship(&rel.rel_type)
        .ok_or_else(|| qerr("coverage_miss", "relationship not mapped"))?;
    let rem = mapping
        .entity(&right.label)
        .ok_or_else(|| qerr("coverage_miss", "entity not mapped"))?;
    let mut out = Vec::new();
    for row in rows {
        let Some(Bound::Node { keys: left_keys, ty, .. }) = row.vars.get(&left.var) else {
            continue;
        };
        let left_idx = find_node(graph, mapping, ty, left_keys);
        let Some(left_idx) = left_idx else { continue };
        for (ri, grel) in graph.rels.iter().enumerate() {
            if grel.rel_type != rm.store_type {
                continue;
            }
            let other = step(grel.from, grel.to, left_idx, rel.dir);
            let Some(other) = other else { continue };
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
            let _ = ri;
            out.push(next);
        }
    }
    Ok(out)
}

fn expand_var_rel(
    graph: &MemoryGraph,
    mapping: &Mapping,
    left: &NodePat,
    rel: &RelPat,
    right: &NodePat,
    rows: Vec<BoundRow>,
    params: &Map<String, Value>,
    min: u8,
    max: u8,
) -> Result<Vec<BoundRow>, QueryError> {
    let rm = mapping
        .relationship(&rel.rel_type)
        .ok_or_else(|| qerr("coverage_miss", "relationship not mapped"))?;
    let rem = mapping
        .entity(&right.label)
        .ok_or_else(|| qerr("coverage_miss", "entity not mapped"))?;
    let mut out = Vec::new();
    for row in rows {
        let Some(Bound::Node { keys: left_keys, ty, .. }) = row.vars.get(&left.var) else {
            continue;
        };
        let Some(start) = find_node(graph, mapping, ty, left_keys) else {
            continue;
        };
        let mut stack = vec![(start, 0u8, Vec::<usize>::new())];
        while let Some((idx, depth, used)) = stack.pop() {
            if depth >= min && depth <= max {
                let gnode = &graph.nodes[idx];
                if gnode.label == rem.store_label {
                    let bound = bind_node(mapping, &right.label, &gnode.props);
                    if node_props_match(right, &bound, params)? {
                        let mut next = row.clone();
                        if let Some(var) = &rel.var {
                            let items: Vec<Value> = used
                                .iter()
                                .map(|i| {
                                    Value::Object(
                                        bind_rel_props(mapping, &rel.rel_type, &graph.rels[*i].props)
                                            .into_iter()
                                            .collect(),
                                    )
                                })
                                .collect();
                            next.vars.insert(var.clone(), Bound::Scalar(Value::Array(items)));
                        }
                        next.vars.insert(right.var.clone(), bound);
                        out.push(next);
                    }
                }
            }
            if depth == max {
                continue;
            }
            for (ri, grel) in graph.rels.iter().enumerate() {
                if grel.rel_type != rm.store_type || used.contains(&ri) {
                    continue;
                }
                let Some(other) = step(grel.from, grel.to, idx, rel.dir) else {
                    continue;
                };
                let mut next_used = used.clone();
                next_used.push(ri);
                stack.push((other, depth + 1, next_used));
            }
        }
    }
    Ok(out)
}

fn step(from: usize, to: usize, at: usize, dir: RelDir) -> Option<usize> {
    match dir {
        RelDir::Out if from == at => Some(to),
        RelDir::In if to == at => Some(from),
        RelDir::Undirected if from == at => Some(to),
        RelDir::Undirected if to == at => Some(from),
        _ => None,
    }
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
                    .map(|got| got == v)
                    .unwrap_or(false)
                    || n.props.get(k) == Some(v)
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
        if !props.get(k).is_some_and(|got| cmp(got, CmpOp::Eq, &want)) {
            return Ok(false);
        }
    }
    Ok(true)
}

fn eval_expr(expr: &Expr, row: &BoundRow, params: &Map<String, Value>) -> Result<bool, QueryError> {
    match expr {
        Expr::Or(a, b) => Ok(eval_expr(a, row, params)? || eval_expr(b, row, params)?),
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
        ValueExpr::Var(var) => match row.vars.get(var) {
            Some(Bound::Scalar(v)) => Ok(v.clone()),
            Some(Bound::Node { props, .. }) | Some(Bound::Rel { props, .. }) => {
                Ok(Value::Object(props.iter().map(|(k, v)| (k.clone(), v.clone())).collect()))
            }
            None => Ok(Value::Null),
        },
        ValueExpr::List(items) => {
            let mut out = Vec::new();
            for item in items {
                out.push(eval_value(item, row, params)?);
            }
            Ok(Value::Array(out))
        }
        ValueExpr::Prop { var, prop } => Ok(prop_value(row, var, prop)),
    }
}

fn prop_value(row: &BoundRow, var: &str, prop: &str) -> Value {
    match row.vars.get(var) {
        Some(Bound::Node { props, .. }) | Some(Bound::Rel { props, .. }) => {
            props.get(prop).cloned().unwrap_or(Value::Null)
        }
        Some(Bound::Scalar(Value::Object(map))) => map.get(prop).cloned().unwrap_or(Value::Null),
        _ => Value::Null,
    }
}

fn cmp(left: &Value, op: CmpOp, right: &Value) -> bool {
    use std::cmp::Ordering;
    let ord = match (left, right) {
        (Value::Number(_), Value::Number(_)) => as_f64(left).zip(as_f64(right)).and_then(|(l, r)| l.partial_cmp(&r)),
        (Value::String(l), Value::String(r)) => Some(cmp_str(l, r)),
        _ => None,
    };
    match op {
        CmpOp::Eq => ord.map_or(left == right, |o| o == Ordering::Equal),
        CmpOp::Ne => !ord.map_or(left == right, |o| o == Ordering::Equal),
        CmpOp::Lt => ord == Some(Ordering::Less),
        CmpOp::Le => matches!(ord, Some(Ordering::Less | Ordering::Equal)),
        CmpOp::Gt => ord == Some(Ordering::Greater),
        CmpOp::Ge => matches!(ord, Some(Ordering::Greater | Ordering::Equal)),
        CmpOp::In => right.as_array().is_some_and(|items| items.iter().any(|i| cmp(left, CmpOp::Eq, i))),
        CmpOp::Contains => matches!((left, right), (Value::String(l), Value::String(r)) if l.contains(r.as_str())),
        CmpOp::StartsWith => matches!((left, right), (Value::String(l), Value::String(r)) if l.starts_with(r.as_str())),
        CmpOp::EndsWith => matches!((left, right), (Value::String(l), Value::String(r)) if l.ends_with(r.as_str())),
        CmpOp::IsNull => left.is_null(),
        CmpOp::IsNotNull => !left.is_null(),
    }
}

fn cmp_str(l: &str, r: &str) -> std::cmp::Ordering {
    if l.len() >= 20 && r.len() >= 20 {
        if let (Ok(a), Ok(b)) = (
            chrono::DateTime::parse_from_rfc3339(l),
            chrono::DateTime::parse_from_rfc3339(r),
        ) {
            return a.cmp(&b);
        }
    }
    l.cmp(r)
}

fn order_values(a: &Value, b: &Value) -> std::cmp::Ordering {
    match (a, b) {
        (Value::Null, Value::Null) => std::cmp::Ordering::Equal,
        (Value::Null, _) => std::cmp::Ordering::Greater,
        (_, Value::Null) => std::cmp::Ordering::Less,
        (Value::Number(_), Value::Number(_)) => as_f64(a)
            .zip(as_f64(b))
            .and_then(|(l, r)| l.partial_cmp(&r))
            .unwrap_or(std::cmp::Ordering::Equal),
        (Value::String(l), Value::String(r)) => cmp_str(l, r),
        (Value::Bool(l), Value::Bool(r)) => l.cmp(r),
        _ => a.to_string().cmp(&b.to_string()),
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
        (Bound::Scalar(v), Some(Bound::Scalar(v2))) => v == v2,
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

fn columns_of(ret: &ReturnClause) -> Vec<String> {
    let counts = ret.items.iter().filter(|i| matches!(i, ReturnItem::Count { .. })).count();
    ret.items
        .iter()
        .zip(&ret.aliases)
        .map(|(item, alias)| match (alias, item) {
            (Some(alias), _) => alias.clone(),
            (None, ReturnItem::Var(v)) => v.clone(),
            (None, ReturnItem::Prop { var, prop }) => format!("{var}.{prop}"),
            (None, ReturnItem::Count { .. }) if counts == 1 => "count".into(),
            (None, ReturnItem::Count { arg }) => call_name("count", arg),
            (None, ReturnItem::Agg { func: AggFn::CountDistinct, arg }) => {
                call_name("count", arg).replacen('(', "(DISTINCT ", 1)
            }
            (None, ReturnItem::Agg { func, arg }) => call_name(func.name(), arg),
        })
        .collect()
}

fn call_name(func: &str, arg: &CountArg) -> String {
    match arg {
        CountArg::Star => format!("{func}(*)"),
        CountArg::Var(v) => format!("{func}({v})"),
        CountArg::Prop { var, prop } => format!("{func}({var}.{prop})"),
    }
}

fn item_value(ctx: &QueryContext<'_>, item: &ReturnItem, bound: &BoundRow) -> Value {
    match item {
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
            Some(Bound::Rel { props, .. }) => Value::Object(props.iter().map(|(k, v)| (k.clone(), v.clone())).collect()),
            Some(Bound::Scalar(v)) => v.clone(),
            None => Value::Null,
        },
        ReturnItem::Prop { var, prop } => prop_value(bound, var, prop),
        ReturnItem::Count { .. } | ReturnItem::Agg { .. } => Value::Null,
    }
}

fn count_of(arg: &CountArg, rows: &[&BoundRow]) -> i64 {
    match arg {
        CountArg::Star => rows.len() as i64,
        CountArg::Var(v) => rows
            .iter()
            .filter(|r| r.vars.get(v).is_some_and(|b| !matches!(b, Bound::Scalar(Value::Null))))
            .count() as i64,
        CountArg::Prop { var, prop } => rows.iter().filter(|r| !prop_value(r, var, prop).is_null()).count() as i64,
    }
}

fn reject_distinct_rels(query: &Query) -> Result<(), QueryError> {
    let mut rels: BTreeSet<String> = BTreeSet::new();
    for clause in &query.clauses {
        match clause {
            Clause::Match { patterns, .. } => {
                rels.extend(patterns.iter().flat_map(|p| &p.rels).filter_map(|r| r.var.clone()));
            }
            Clause::With { items, .. } => {
                rels = items
                    .iter()
                    .filter_map(|i| match &i.item {
                        ReturnItem::Var(v) if rels.contains(v) => Some(i.alias.clone().unwrap_or_else(|| v.clone())),
                        _ => None,
                    })
                    .collect();
            }
            Clause::Unwind { .. } => {}
        }
    }
    let found = query.ret.items.iter().any(|i| {
        matches!(i, ReturnItem::Agg { func: AggFn::CountDistinct, arg: CountArg::Var(v) } if rels.contains(v))
    });
    if found {
        return Err(qerr("unsupported_cypher", "count(DISTINCT) does not support relationships"));
    }
    Ok(())
}

fn aggregate(ctx: &QueryContext<'_>, func: AggFn, arg: &CountArg, rows: &[&BoundRow]) -> Result<Value, QueryError> {
    let item = match arg {
        CountArg::Var(v) => ReturnItem::Var(v.clone()),
        CountArg::Prop { var, prop } => ReturnItem::Prop { var: var.clone(), prop: prop.clone() },
        CountArg::Star => return Err(qerr("unsupported_cypher", format!("{} needs a value", func.name()))),
    };
    if func == AggFn::CountDistinct {
        let mut seen = BTreeSet::new();
        for row in rows {
            let value = match arg {
                CountArg::Var(v) => match row.vars.get(v) {
                    Some(Bound::Node { ty, props, .. }) => {
                        let keys = ctx.ontology.entity(ty).map(|e| e.id_keys.as_slice()).unwrap_or_default();
                        Value::Array(keys.iter().map(|k| props.get(k).cloned().unwrap_or(Value::Null)).collect())
                    }
                    _ => item_value(ctx, &item, row),
                },
                _ => item_value(ctx, &item, row),
            };
            if !value.is_null() {
                seen.insert(distinct_key(&value));
            }
        }
        return Ok(json!(seen.len()));
    }
    let values: Vec<Value> = rows.iter().map(|r| item_value(ctx, &item, r)).filter(|v| !v.is_null()).collect();
    Ok(match func {
        AggFn::CountDistinct => unreachable!(),
        AggFn::Min => values.into_iter().min_by(order_values).unwrap_or(Value::Null),
        AggFn::Max => values.into_iter().max_by(order_values).unwrap_or(Value::Null),
        AggFn::Collect => Value::Array(values),
        AggFn::Sum | AggFn::Avg => {
            if values.iter().any(|v| !v.is_number()) {
                return Err(qerr("invalid_argument", format!("{} expects numbers", func.name())));
            }
            let total: f64 = values.iter().filter_map(as_f64).sum();
            if func == AggFn::Avg {
                if values.is_empty() { Value::Null } else { json!(total / values.len() as f64) }
            } else if values.iter().all(Value::is_i64) {
                json!(values.iter().filter_map(Value::as_i64).fold(0i64, i64::saturating_add))
            } else {
                json!(total)
            }
        }
    })
}

/// 같은 값의 정수·실수와 같은 시각을 하나로 보는 키.
fn distinct_key(value: &Value) -> String {
    match value {
        Value::Number(n) => match n.as_f64() {
            Some(x) if x.fract() == 0.0 && x.abs() < 9.0e15 => (x as i64).to_string(),
            _ => n.to_string(),
        },
        Value::String(s) if s.len() >= 20 => match chrono::DateTime::parse_from_rfc3339(s) {
            Ok(t) => format!("t{}", t.to_utc()),
            Err(_) => value.to_string(),
        },
        Value::Array(items) => format!("[{}]", items.iter().map(distinct_key).collect::<Vec<_>>().join(",")),
        other => other.to_string(),
    }
}

fn project(
    ctx: &QueryContext<'_>,
    query: &Query,
    rows: Vec<BoundRow>,
    params: &Map<String, Value>,
) -> Result<QueryResult, QueryError> {
    let columns = columns_of(&query.ret);
    let items = &query.ret.items;
    let mut out = Vec::new();
    if items.iter().any(ReturnItem::is_aggregate) {
        let keys: Vec<usize> = (0..items.len()).filter(|&i| !items[i].is_aggregate()).collect();
        let mut groups: Vec<(Map<String, Value>, Vec<&BoundRow>)> = Vec::new();
        if keys.is_empty() {
            groups.push((Map::new(), rows.iter().collect()));
        } else {
            let mut index: HashMap<String, usize> = HashMap::new();
            for bound in &rows {
                let row: Map<String, Value> =
                    keys.iter().map(|&i| (columns[i].clone(), item_value(ctx, &items[i], bound))).collect();
                let id = serde_json::to_string(&row).unwrap();
                let at = *index.entry(id).or_insert_with(|| {
                    groups.push((row, Vec::new()));
                    groups.len() - 1
                });
                groups[at].1.push(bound);
            }
        }
        for (mut row, members) in groups {
            for (i, item) in items.iter().enumerate() {
                if let ReturnItem::Count { arg } = item {
                    row.insert(columns[i].clone(), json!(count_of(arg, &members)));
                } else if let ReturnItem::Agg { func, arg } = item {
                    row.insert(columns[i].clone(), aggregate(ctx, *func, arg, &members)?);
                }
            }
            out.push((group_sort_key(&query.ret, &columns, &row)?, row));
        }
    } else {
        for bound in rows {
            let mut row = Map::new();
            for (i, item) in items.iter().enumerate() {
                row.insert(columns[i].clone(), item_value(ctx, item, &bound));
            }
            let sort_key = match &query.ret.order {
                Some((ReturnItem::Prop { var, prop }, _)) => prop_value(&bound, var, prop),
                Some((ReturnItem::Var(v), _)) if query.ret.aliases.iter().flatten().any(|a| a == v) => row[v].clone(),
                Some((ReturnItem::Var(v), _)) => eval_value(&ValueExpr::Var(v.clone()), &bound, params)?,
                _ => Value::Null,
            };
            out.push((sort_key, row));
        }
    }
    Ok(finish(&query.ret, columns, out))
}

fn group_sort_key(ret: &ReturnClause, columns: &[String], row: &Map<String, Value>) -> Result<Value, QueryError> {
    let Some((item, _)) = &ret.order else { return Ok(Value::Null) };
    let at = match item {
        ReturnItem::Var(v) if ret.aliases.iter().flatten().any(|a| a == v) => {
            ret.aliases.iter().position(|a| a.as_ref() == Some(v))
        }
        _ => ret.items.iter().position(|i| i == item),
    };
    let at = at.ok_or_else(|| qerr("unsupported_cypher", "ORDER BY with count must use a returned column"))?;
    Ok(row[&columns[at]].clone())
}

fn finish(ret: &ReturnClause, columns: Vec<String>, mut out: Vec<(Value, Map<String, Value>)>) -> QueryResult {
    if let Some((_, desc)) = &ret.order {
        out.sort_by(|a, b| {
            let ord = order_values(&a.0, &b.0);
            if *desc { ord.reverse() } else { ord }
        });
    }
    let mut out: Vec<Map<String, Value>> = out.into_iter().map(|(_, row)| row).collect();
    if ret.distinct {
        let mut seen = BTreeSet::new();
        out.retain(|row| seen.insert(serde_json::to_string(row).unwrap()));
    }
    if let Some(skip) = ret.skip {
        out = out.into_iter().skip(skip as usize).collect();
    }
    let limit = ret.limit.unwrap_or(50).clamp(1, 100) as usize;
    out.truncate(limit);
    QueryResult { columns, rows: out }
}

fn mapped_props(ctx: &QueryContext<'_>, ty: &str) -> BTreeSet<String> {
    let mut set = BTreeSet::new();
    for store in ctx.stores {
        if store.ontology_version != ctx.ontology.ontology_version || crate::domain::is_vector_store_kind(&store.kind) {
            continue;
        }
        if let Some((_, m)) = ctx.mappings.iter().find(|(id, _)| id == &store.id) {
            if let Some(em) = m.entity(ty) {
                set.extend(em.property_map.keys().cloned());
            } else if let Some(rm) = m.relationship(ty) {
                set.extend(rm.property_map.keys().cloned());
            }
        }
    }
    set
}
