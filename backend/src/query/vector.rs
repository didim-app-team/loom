use super::*;
use crate::domain::EntityType;
use crate::graph::QdrantAdapter;

/// `query` 검색에 쓸 벡터 스토어를 고른다. 그래프 쪽 가드와 coverage를 먼저 확인한다.
pub fn vector_store<'a>(
    ctx: &QueryContext<'a>,
    type_name: &str,
    filters: &Map<String, Value>,
) -> Result<&'a Store, QueryError> {
    check_search(ctx, type_name, filters)?;
    let parsed = parse_query(&search_query(type_name, filters, 1)).map_err(|e| qerr(e.code, e.message))?;
    let types = query_types(&parsed);
    let usable = select_stores(ctx, &types)?;
    reject_unconnected_live(ctx, &usable, &types)?;
    coverage(ctx, &usable, &types, &requested_props(ctx, &parsed))?;

    let store = ctx
        .stores
        .iter()
        .find(|s| crate::domain::is_vector_store_kind(&s.kind) && hosts(ctx, s, type_name))
        .ok_or_else(|| qerr("vector_search_unavailable", format!("no vector store maps {type_name}")))?;
    if store.ontology_version != ctx.ontology.ontology_version {
        return Err(qerr("ontology_version_mismatch", format!("store {} pin does not match tenant version", store.id)));
    }
    if store.kind != "qdrant" {
        return Err(qerr("vector_search_unavailable", format!("store {} kind {} has no vector adapter", store.id, store.kind)));
    }
    if store.embedding.is_none() {
        return Err(qerr("vector_search_unavailable", format!("store {} has no embedding config", store.id)));
    }
    Ok(store)
}

pub async fn search_similar(
    ctx: &QueryContext<'_>,
    store: &Store,
    adapter: &QdrantAdapter,
    type_name: &str,
    text: &str,
    filters: &Map<String, Value>,
    limit: Option<i64>,
) -> Result<QueryResult, QueryError> {
    let ent = check_search(ctx, type_name, filters)?;
    let lim = limit.unwrap_or(50).clamp(1, 100) as usize;
    let mapping = mapping_of(ctx, store);
    let em = mapping.entity(type_name).ok_or_else(|| qerr("coverage_miss", "entity not mapped"))?;
    let fields = ent
        .id_keys
        .iter()
        .map(|k| {
            em.property_map
                .get(k)
                .map(String::as_str)
                .ok_or_else(|| qerr("coverage_miss", format!("{type_name}.{k} is not mapped on {}", store.id)))
        })
        .collect::<Result<Vec<_>, _>>()?;
    let vector = mapping.vector.clone().unwrap_or_default();
    let wanted = if filters.is_empty() { lim } else { (lim * 10).min(1000) };
    let hits = adapter
        .candidates(
            text,
            vector.vector_name.as_deref(),
            vector.type_field.as_deref().map(|f| (f, em.store_label.as_str())),
            &fields,
            wanted,
        )
        .await?;

    let mut parsed = parse_query(&search_query(type_name, filters, lim as i64)).map_err(|e| qerr(e.code, e.message))?;
    let usable = select_stores(ctx, &query_types(&parsed))?;
    let Some(Clause::Match { filter, .. }) = parsed.clauses.first_mut() else {
        return Err(qerr("unsupported_cypher", "unexpected search query"));
    };
    for (i, key) in ent.id_keys.iter().enumerate() {
        let eq = Expr::Cmp {
            left: ValueExpr::Prop { var: "n".into(), prop: key.clone() },
            op: CmpOp::Eq,
            right: ValueExpr::Var(format!("__loom_k{i}")),
        };
        *filter = Some(match filter.take() {
            Some(prev) => Expr::And(Box::new(prev), Box::new(eq)),
            None => eq,
        });
    }

    let mut seen = BTreeSet::new();
    let mut rows = Vec::new();
    for hit in hits {
        let keys: Option<Vec<Value>> = ent
            .id_keys
            .iter()
            .zip(&fields)
            .map(|(k, f)| hit.get(*f).filter(|v| !v.is_null()).map(|v| coerce(ent, k, v.clone())))
            .collect();
        let Some(keys) = keys else { continue };
        if !seen.insert(serde_json::to_string(&keys).unwrap_or_default()) {
            continue;
        }
        let mut vars: HashMap<String, Bound> =
            keys.into_iter().enumerate().map(|(i, v)| (format!("__loom_k{i}"), Bound::Scalar(v))).collect();
        vars.insert("__loom_rank".into(), Bound::Scalar(json!(rows.len())));
        rows.push(BoundRow { vars });
    }
    if rows.is_empty() {
        return project(ctx, &parsed, rows, filters);
    }
    let mut found = apply_clause(ctx, &usable, &parsed.clauses[0], rows, filters, None).await?;
    let rank = |r: &BoundRow| match r.vars.get("__loom_rank") {
        Some(Bound::Scalar(v)) => v.as_u64().unwrap_or(u64::MAX),
        _ => u64::MAX,
    };
    found.sort_by_key(rank);
    found.dedup_by_key(|r| rank(r));
    found.truncate(lim);
    project(ctx, &parsed, found, filters)
}

fn coerce(ent: &EntityType, key: &str, v: Value) -> Value {
    let ty = ent.properties.iter().find(|p| p.name == key).map(|p| p.ty.as_str()).unwrap_or("");
    match (ty, v) {
        ("int", Value::String(s)) => s.parse::<i64>().map(Value::from).unwrap_or(Value::String(s)),
        ("float", Value::String(s)) => s.parse::<f64>().map(Value::from).unwrap_or(Value::String(s)),
        ("string", Value::Number(n)) => Value::String(n.to_string()),
        (_, v) => v,
    }
}
