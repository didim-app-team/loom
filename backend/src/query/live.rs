use super::*;
use crate::graph::fragment::*;
use crate::graph::StoreUnavailable;

impl From<StoreUnavailable> for QueryError {
    fn from(err: StoreUnavailable) -> Self {
        qerr("store_unavailable", err.to_string())
    }
}

/// fragment로 내려보낼 조건과 상한.
#[derive(Clone, Copy, Default)]
pub(super) struct Push<'a> {
    pub filter: Option<&'a Expr>,
    pub limit: Option<usize>,
    /// (변수, 속성, 내림차순)
    pub order: Option<(&'a str, &'a str, bool)>,
}

struct Built {
    fragment: StoreFragment,
    node_ids: Vec<usize>,
    all_pushed: bool,
    residual_inline: Vec<usize>,
}

pub(super) async fn match_live(
    ctx: &QueryContext<'_>,
    store: &Store,
    pattern: &Pattern,
    start: Vec<BoundRow>,
    params: &Map<String, Value>,
    push: Push<'_>,
) -> Result<Vec<BoundRow>, QueryError> {
    let adapter = ctx.graphs.live(ctx.tenant_id, &store.id)?;
    let mapping = mapping_of(ctx, store);
    let mut out = Vec::new();
    for (bound, rows) in group_rows(pattern, start) {
        let puppy = store.kind == "puppygraph";
        let built = build(ctx, mapping, pattern, &bound, &rows, params, push.filter, &store.kind)?;
        let mut fragment = built.fragment;
        if fragment.rows.is_empty() {
            continue;
        }
        let order = match push.order {
            Some(order) => push_order(ctx.ontology, mapping, pattern, &built.node_ids, order, &store.kind),
            None => None,
        };
        let ordered = push.order.is_none() || order.is_some();
        fragment.limit = match push.limit {
            Some(limit) if built.all_pushed && ordered => {
                fragment.order = order;
                limit.min(10_001)
            }
            _ => 10_001,
        };
        let hits = adapter.query(&fragment).await?;
        if hits.len() > 10_000 {
            return Err(qerr("intermediate_limit_exceeded", "too many intermediate rows"));
        }
        for hit in hits {
            let mut row = rows[hit.input].clone();
            let nodes: HashMap<usize, Map<String, Value>> = hit.nodes.into_iter().collect();
            for (i, node) in pattern.nodes.iter().enumerate() {
                let id = built.node_ids[i];
                if !bound.contains(&id) {
                    let mut value = bind_node(mapping, &node.label, &nodes[&id]);
                    if puppy {
                        coerce_node_id(ctx.ontology, mapping, &mut value);
                    }
                    row.vars.insert(node.var.clone(), value);
                }
            }
            let mut keep = true;
            for &i in &built.residual_inline {
                let node = &pattern.nodes[i];
                keep &= node_props_match(node, &row.vars[&node.var], params)?;
            }
            if !keep {
                continue;
            }
            for (i, items) in hit.rels {
                let rel = &pattern.rels[i];
                let Some(var) = &rel.var else { continue };
                let value = if rel.hops.is_some() {
                    Bound::Scalar(Value::Array(
                        items
                            .iter()
                            .map(|p| Value::Object(bind_rel_props(mapping, &rel.rel_type, p).into_iter().collect()))
                            .collect(),
                    ))
                } else {
                    Bound::Rel {
                        ty: rel.rel_type.clone(),
                        props: bind_rel_props(mapping, &rel.rel_type, &items[0]),
                    }
                };
                row.vars.insert(var.clone(), value);
            }
            out.push(row);
        }
    }
    Ok(out)
}

pub(super) async fn aggregate_live(
    ctx: &QueryContext<'_>,
    store: &Store,
    pattern: &Pattern,
    filter: Option<&Expr>,
    items: &[ReturnItem],
    params: &Map<String, Value>,
) -> Result<Option<Vec<Vec<Value>>>, QueryError> {
    let mapping = mapping_of(ctx, store);
    let rows = vec![BoundRow { vars: HashMap::new() }];
    let built = build(ctx, mapping, pattern, &BTreeSet::new(), &rows, params, filter, &store.kind)?;
    if !built.all_pushed {
        return Ok(None);
    }
    let ids = &built.node_ids;
    let prop_of = |var: &str, prop: &str| {
        let (target, pmap) = target_props(mapping, pattern, ids, var)?;
        let sp = pmap.get(prop)?;
        let ty = prop_type(ctx.ontology, pattern, var, prop)?;
        if store.kind == "puppygraph" && sp == NODE_ID {
            return None;
        }
        Some((target, sp.clone(), ty))
    };
    let plan = |item: &ReturnItem| -> Option<FragAgg> {
        Some(match item {
            ReturnItem::Var(_) => return None,
            ReturnItem::Prop { var, prop } => {
                let (t, sp, ty) = prop_of(var, prop)?;
                if ty == "datetime" {
                    return None;
                }
                FragAgg::Key(t, sp)
            }
            ReturnItem::Count { arg } => match arg {
                CountArg::Star => FragAgg::Count(None),
                CountArg::Var(v) => {
                    target_of(pattern, ids, v)?;
                    FragAgg::Count(None)
                }
                CountArg::Prop { var, prop } => {
                    let (t, sp, _) = prop_of(var, prop)?;
                    FragAgg::Count(Some((t, sp)))
                }
            },
            ReturnItem::Agg { func: AggFn::CountDistinct, arg } => match arg {
                CountArg::Var(v) => match target_of(pattern, ids, v)? {
                    t @ FragTarget::Node(_) => FragAgg::CountDistinct(t, None),
                    FragTarget::Rel(_) => return None,
                },
                CountArg::Prop { var, prop } => {
                    let (t, sp, ty) = prop_of(var, prop)?;
                    if ty == "datetime" {
                        return None;
                    }
                    FragAgg::CountDistinct(t, Some(sp))
                }
                CountArg::Star => return None,
            },
            ReturnItem::Agg { func, arg: CountArg::Prop { var, prop } } => {
                let (t, sp, ty) = prop_of(var, prop)?;
                let ok = match func {
                    AggFn::Min | AggFn::Max => ty != "datetime",
                    AggFn::Sum | AggFn::Avg => matches!(ty, "int" | "float"),
                    _ => false,
                };
                if !ok {
                    return None;
                }
                FragAgg::Func(func.name(), t, sp)
            }
            ReturnItem::Agg { .. } => return None,
        })
    };
    let Some(aggregates) = items.iter().map(plan).collect::<Option<Vec<_>>>() else {
        return Ok(None);
    };
    let mut fragment = built.fragment;
    fragment.aggregates = aggregates;
    fragment.limit = 10_001;
    let adapter = ctx.graphs.live(ctx.tenant_id, &store.id)?;
    let mut groups = adapter.aggregate(&fragment).await?;
    if groups.len() > 10_000 {
        return Err(qerr("intermediate_limit_exceeded", "too many intermediate rows"));
    }
    for group in &mut groups {
        for (item, value) in items.iter().zip(group.iter_mut()) {
            match item {
                ReturnItem::Agg { func: AggFn::Sum, .. } if value.is_null() => *value = json!(0),
                ReturnItem::Agg { func: AggFn::Avg, .. } if value.is_number() => *value = json!(as_f64(value)),
                _ => {}
            }
        }
    }
    Ok(Some(groups))
}

fn push_order(
    ontology: &Ontology,
    mapping: &Mapping,
    pattern: &Pattern,
    ids: &[usize],
    (var, prop, desc): (&str, &str, bool),
    kind: &str,
) -> Option<FragOrder> {
    let (target, pmap) = target_props(mapping, pattern, ids, var)?;
    let sp = pmap.get(prop)?;
    if prop_type(ontology, pattern, var, prop)? == "datetime" || (kind == "puppygraph" && sp == NODE_ID) {
        return None;
    }
    Some(FragOrder { target, prop: sp.clone(), desc })
}

fn coerce_node_id(ontology: &Ontology, mapping: &Mapping, value: &mut Bound) {
    let Bound::Node { ty, keys, props } = value else { return };
    let (Some(ent), Some(em)) = (ontology.entity(ty), mapping.entity(ty)) else { return };
    for def in &ent.properties {
        if em.property_map.get(&def.name).map(String::as_str) != Some(NODE_ID) {
            continue;
        }
        let Some(Value::String(raw)) = props.get(&def.name) else { continue };
        let num = match def.ty.as_str() {
            "int" => raw.parse::<i64>().ok().map(Value::from),
            "float" => raw.parse::<f64>().ok().map(Value::from),
            _ => None,
        };
        if let Some(num) = num {
            keys.insert(def.name.clone(), num.clone());
            props.insert(def.name.clone(), num);
        }
    }
}

fn node_ids(pattern: &Pattern) -> Vec<usize> {
    let mut ids: HashMap<&str, usize> = HashMap::new();
    pattern
        .nodes
        .iter()
        .map(|n| {
            let next = ids.len();
            *ids.entry(n.var.as_str()).or_insert(next)
        })
        .collect()
}

fn group_rows(pattern: &Pattern, rows: Vec<BoundRow>) -> BTreeMap<BTreeSet<usize>, Vec<BoundRow>> {
    let ids = node_ids(pattern);
    let mut groups: BTreeMap<BTreeSet<usize>, Vec<BoundRow>> = BTreeMap::new();
    'rows: for row in rows {
        let mut bound = BTreeSet::new();
        for (node, id) in pattern.nodes.iter().zip(&ids) {
            match row.vars.get(&node.var) {
                Some(Bound::Node { .. }) => {
                    bound.insert(*id);
                }
                Some(_) => continue 'rows,
                None => {}
            }
        }
        groups.entry(bound).or_default().push(row);
    }
    groups
}

fn target_of(pattern: &Pattern, ids: &[usize], var: &str) -> Option<FragTarget> {
    if let Some(i) = pattern.nodes.iter().position(|n| n.var == var) {
        return Some(FragTarget::Node(ids[i]));
    }
    pattern
        .rels
        .iter()
        .position(|r| r.hops.is_none() && r.var.as_deref() == Some(var))
        .map(FragTarget::Rel)
}

fn target_props<'a>(
    mapping: &'a Mapping,
    pattern: &Pattern,
    ids: &[usize],
    var: &str,
) -> Option<(FragTarget, &'a BTreeMap<String, String>)> {
    let target = target_of(pattern, ids, var)?;
    let pmap = match target {
        FragTarget::Node(_) => {
            let node = pattern.nodes.iter().find(|n| n.var == var)?;
            &mapping.entity(&node.label)?.property_map
        }
        FragTarget::Rel(i) => &mapping.relationship(&pattern.rels[i].rel_type)?.property_map,
    };
    Some((target, pmap))
}

fn prop_type<'a>(ontology: &'a Ontology, pattern: &Pattern, var: &str, prop: &str) -> Option<&'a str> {
    let defs = if let Some(n) = pattern.nodes.iter().find(|n| n.var == var) {
        &ontology.entity(&n.label)?.properties
    } else {
        let r = pattern.rels.iter().find(|r| r.var.as_deref() == Some(var))?;
        &ontology.relationship(&r.rel_type)?.properties
    };
    defs.iter().find(|p| p.name == prop).map(|p| p.ty.as_str())
}

fn pushable(ty: &str, op: FragOp, value: &Value) -> bool {
    match (ty, value) {
        ("string", Value::String(s)) => chrono::DateTime::parse_from_rfc3339(s).is_err(),
        ("int" | "float", Value::Number(n)) => n.is_i64() || n.is_f64(),
        ("bool", Value::Bool(_)) => op == FragOp::Eq,
        _ => false,
    }
}

fn date_const(ty: &str, value: &Value) -> Option<String> {
    let s = value.as_str().filter(|_| ty == "date")?;
    let date = chrono::NaiveDate::parse_from_str(s, "%Y-%m-%d").ok()?;
    (date.format("%Y-%m-%d").to_string() == s).then(|| s.to_string())
}

fn constant(expr: &ValueExpr, params: &Map<String, Value>) -> Option<Value> {
    match expr {
        ValueExpr::Literal(v) => Some(v.clone()),
        ValueExpr::Param(name) => params.get(name).cloned(),
        _ => None,
    }
}

fn conjuncts<'a>(expr: &'a Expr, out: &mut Vec<&'a Expr>) {
    match expr {
        Expr::And(a, b) => {
            conjuncts(a, out);
            conjuncts(b, out);
        }
        other => out.push(other),
    }
}

fn build(
    ctx: &QueryContext<'_>,
    mapping: &Mapping,
    pattern: &Pattern,
    bound: &BTreeSet<usize>,
    rows: &[BoundRow],
    params: &Map<String, Value>,
    filter: Option<&Expr>,
    kind: &str,
) -> Result<Built, QueryError> {
    let ids = node_ids(pattern);
    let mut fragment = StoreFragment::default();
    let mut all_pushed = true;
    let mut residual_inline = Vec::new();
    // (row key, input var, id key)
    let mut binds: Vec<(String, String, Option<String>)> = Vec::new();

    for (i, node) in pattern.nodes.iter().enumerate() {
        let em = mapping
            .entity(&node.label)
            .ok_or_else(|| qerr("coverage_miss", "entity not mapped"))?;
        let id = ids[i];
        fragment.nodes.push(FragNode {
            id,
            label: em.store_label.clone(),
            props: em.property_map.values().cloned().collect(),
        });
        if bound.contains(&id) && !ids[..i].contains(&id) {
            let ent = ctx.ontology.entity(&node.label).unwrap();
            for key in &ent.id_keys {
                let Some(sp) = em.property_map.get(key) else {
                    return Err(qerr("coverage_miss", format!("{}.{key} is not mapped", node.label)));
                };
                let ty = ent.properties.iter().find(|p| p.name == *key).map(|p| p.ty.as_str());
                if matches!(ty, Some("date" | "datetime")) {
                    return Err(qerr("unsupported_cypher", "temporal id_keys cannot be bound on a live store"));
                }
                let slot = format!("b{}", binds.len());
                binds.push((slot.clone(), node.var.clone(), Some(key.clone())));
                fragment.filters.push(FragFilter {
                    target: FragTarget::Node(id),
                    prop: sp.clone(),
                    op: FragOp::Eq,
                    value: FragValue::Row(slot),
                });
            }
        }
        for (prop, expr) in &node.props {
            let want = eval_value(expr, &BoundRow { vars: HashMap::new() }, params)?;
            let ty = prop_type(ctx.ontology, pattern, &node.var, prop).unwrap_or("");
            match em.property_map.get(prop) {
                Some(sp) if !bound.contains(&id) && pushable(ty, FragOp::Eq, &want) => {
                    fragment.filters.push(FragFilter {
                        target: FragTarget::Node(id),
                        prop: sp.clone(),
                        op: FragOp::Eq,
                        value: FragValue::Const(want),
                    });
                }
                Some(sp) if !bound.contains(&id) && sp != NODE_ID && date_const(ty, &want).is_some() => {
                    fragment.filters.push(FragFilter {
                        target: FragTarget::Node(id),
                        prop: sp.clone(),
                        op: FragOp::Eq,
                        value: FragValue::Date(date_const(ty, &want).unwrap()),
                    });
                }
                _ => {
                    all_pushed = false;
                    if !residual_inline.contains(&i) {
                        residual_inline.push(i);
                    }
                }
            }
        }
    }

    for rel in &pattern.rels {
        let rm = mapping
            .relationship(&rel.rel_type)
            .ok_or_else(|| qerr("coverage_miss", "relationship not mapped"))?;
        fragment.rels.push(FragRel {
            rel_type: rm.store_type.clone(),
            dir: match rel.dir {
                RelDir::Out => FragDir::Out,
                RelDir::In => FragDir::In,
                RelDir::Undirected => FragDir::Undirected,
            },
            hops: rel.hops,
            props: rel.var.as_ref().map(|_| rm.property_map.values().cloned().collect()),
        });
    }

    let mut parts = Vec::new();
    if let Some(filter) = filter {
        conjuncts(filter, &mut parts);
    }
    for part in parts {
        if let Expr::Cmp { op, .. } = part {
            if !matches!(op, CmpOp::Ne) {
                let pushed = push_cmp(ctx, mapping, pattern, &ids, bound, rows, params, part, &mut binds)
                    .filter(|f| store_accepts(kind, f));
                if let Some(f) = pushed {
                    fragment.filters.push(f);
                    continue;
                }
            }
        }
        let mut leaf = |expr: &Expr| {
            let mut unused = Vec::new();
            push_cmp(ctx, mapping, pattern, &ids, bound, rows, params, expr, &mut unused)
                .filter(|f| !matches!(f.value, FragValue::Row(_)))
                .filter(|f| !(kind == "puppygraph" && f.prop == NODE_ID))
        };
        match push_cond(part, false, params, &mut leaf) {
            Some(cond) => fragment.conditions.push(cond),
            None => all_pushed = false,
        }
    }

    'rows: for (i, row) in rows.iter().enumerate() {
        let mut input = Map::new();
        input.insert("i".into(), json!(i));
        for (slot, var, key) in &binds {
            let value = match key {
                Some(key) => prop_value(row, var, key),
                None => eval_value(&ValueExpr::Var(var.clone()), row, params)?,
            };
            if value.is_null() {
                continue 'rows;
            }
            input.insert(slot.clone(), value);
        }
        fragment.rows.push(input);
    }

    Ok(Built { fragment, node_ids: ids, all_pushed, residual_inline })
}

fn store_accepts(kind: &str, f: &FragFilter) -> bool {
    if kind == "puppygraph" && f.prop == NODE_ID {
        return f.op == FragOp::Eq && !matches!(f.value, FragValue::Date(_));
    }
    !(kind == "hydradb" && matches!(f.value, FragValue::Row(_)) && f.op != FragOp::Eq)
}

/// 부정을 잎까지 내려 조건 트리를 만든다.
fn push_cond(
    expr: &Expr,
    negate: bool,
    params: &Map<String, Value>,
    leaf: &mut impl FnMut(&Expr) -> Option<FragFilter>,
) -> Option<FragCond> {
    match expr {
        Expr::Not(inner) => push_cond(inner, !negate, params, leaf),
        Expr::And(a, b) | Expr::Or(a, b) => {
            let items = vec![push_cond(a, negate, params, leaf)?, push_cond(b, negate, params, leaf)?];
            Some(if matches!(expr, Expr::And(..)) != negate { FragCond::And(items) } else { FragCond::Or(items) })
        }
        Expr::Cmp { left, op: CmpOp::Ne, right } => {
            let eq = Expr::Cmp { left: left.clone(), op: CmpOp::Eq, right: right.clone() };
            push_cond(&eq, !negate, params, leaf)
        }
        Expr::Cmp { left, op: CmpOp::In, right } if leaf(expr).is_none() => {
            let items = match right {
                ValueExpr::List(items) => items.clone(),
                other => constant(other, params)?.as_array()?.iter().cloned().map(ValueExpr::Literal).collect(),
            };
            if items.is_empty() {
                return None;
            }
            let parts = items
                .into_iter()
                .map(|right| push_cond(&Expr::Cmp { left: left.clone(), op: CmpOp::Eq, right }, negate, params, leaf))
                .collect::<Option<Vec<_>>>()?;
            Some(if negate { FragCond::And(parts) } else { FragCond::Or(parts) })
        }
        Expr::Cmp { .. } => {
            let f = leaf(expr)?;
            Some(if negate { FragCond::Not(f) } else { FragCond::Cmp(f) })
        }
    }
}

#[allow(clippy::too_many_arguments)]
fn push_cmp(
    ctx: &QueryContext<'_>,
    mapping: &Mapping,
    pattern: &Pattern,
    ids: &[usize],
    bound: &BTreeSet<usize>,
    rows: &[BoundRow],
    params: &Map<String, Value>,
    expr: &Expr,
    binds: &mut Vec<(String, String, Option<String>)>,
) -> Option<FragFilter> {
    let Expr::Cmp { left, op, right } = expr else { return None };
    let extra = match op {
        CmpOp::In => Some(FragOp::In),
        CmpOp::Contains => Some(FragOp::Contains),
        CmpOp::StartsWith => Some(FragOp::StartsWith),
        CmpOp::EndsWith => Some(FragOp::EndsWith),
        CmpOp::IsNull => Some(FragOp::IsNull),
        CmpOp::IsNotNull => Some(FragOp::IsNotNull),
        _ => None,
    };
    if let Some(op) = extra {
        let ValueExpr::Prop { var, prop } = left else { return None };
        let (target, pmap) = target_props(mapping, pattern, ids, var)?;
        if matches!(target, FragTarget::Node(id) if bound.contains(&id)) {
            return None;
        }
        let sp = pmap.get(prop)?.clone();
        let ty = prop_type(ctx.ontology, pattern, var, prop)?;
        let value = match op {
            FragOp::IsNull | FragOp::IsNotNull => Value::Null,
            FragOp::In => {
                let items = match right {
                    ValueExpr::List(items) => items.iter().map(|i| constant(i, params)).collect::<Option<Vec<_>>>()?,
                    other => constant(other, params)?.as_array()?.clone(),
                };
                if !items.iter().all(|v| pushable(ty, FragOp::Eq, v)) {
                    return None;
                }
                Value::Array(items)
            }
            _ => {
                let v = constant(right, params)?;
                if ty != "string" || !v.is_string() {
                    return None;
                }
                v
            }
        };
        return Some(FragFilter { target, prop: sp, op, value: FragValue::Const(value) });
    }
    let op = match op {
        CmpOp::Eq => FragOp::Eq,
        CmpOp::Lt => FragOp::Lt,
        CmpOp::Le => FragOp::Le,
        CmpOp::Gt => FragOp::Gt,
        CmpOp::Ge => FragOp::Ge,
        _ => return None,
    };
    let (var, prop, other, op) = match (left, right) {
        (ValueExpr::Prop { var, prop }, other) => (var, prop, other, op),
        (other, ValueExpr::Prop { var, prop }) => {
            let flipped = match op {
                FragOp::Eq => FragOp::Eq,
                FragOp::Lt => FragOp::Gt,
                FragOp::Le => FragOp::Ge,
                FragOp::Gt => FragOp::Lt,
                FragOp::Ge => FragOp::Le,
                other => other,
            };
            (var, prop, other, flipped)
        }
        _ => return None,
    };
    let (target, pmap) = target_props(mapping, pattern, ids, var)?;
    if matches!(target, FragTarget::Node(id) if bound.contains(&id)) {
        return None;
    }
    let sp = pmap.get(prop)?.clone();
    let ty = prop_type(ctx.ontology, pattern, var, prop)?;
    let value = if let Some(v) = constant(other, params) {
        if let Some(date) = date_const(ty, &v) {
            FragValue::Date(date)
        } else if pushable(ty, op, &v) {
            FragValue::Const(v)
        } else {
            return None;
        }
    } else if let ValueExpr::Var(src) = other {
        let scalar = rows.iter().all(|r| match r.vars.get(src) {
            Some(Bound::Scalar(v)) => v.is_null() || pushable(ty, op, v),
            _ => false,
        });
        if !scalar || target_of(pattern, ids, src).is_some() {
            return None;
        }
        let slot = format!("b{}", binds.len());
        binds.push((slot.clone(), src.clone(), None));
        FragValue::Row(slot)
    } else {
        return None;
    };
    Some(FragFilter { target, prop: sp, op, value })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn coerces_puppygraph_node_id_to_number() {
        let ontology: Ontology = serde_json::from_value(json!({
            "ontology_version": "0.1.0",
            "entities": [{"name":"N","id_keys":["k"],"properties":[{"name":"k","type":"int"}]}],
            "relationships": []
        }))
        .unwrap();
        let mapping: Mapping = serde_json::from_value(json!({
            "store_id": "s", "ontology_version": "0.1.0",
            "entities": [{"name":"N","store_label":"Num","property_map":{"k":"id()"}}],
            "relationships": []
        }))
        .unwrap();
        let raw = json!({"id()": "1201"}).as_object().unwrap().clone();
        let mut node = bind_node(&mapping, "N", &raw);
        coerce_node_id(&ontology, &mapping, &mut node);
        let Bound::Node { props, .. } = node else { panic!() };
        assert_eq!(props["k"], 1201);
    }
}
