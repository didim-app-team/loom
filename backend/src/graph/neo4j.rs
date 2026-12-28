use super::fragment::*;
use crate::domain::{SchemaLabel, SchemaProp, SchemaRel, Store, StoreSchema};
use neo4rs::{BoltType, ConfigBuilder, Graph, Row};
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::time::Duration;

#[path = "hydradb.rs"]
mod hydradb;

const TIMEOUT: Duration = Duration::from_secs(15);
const SAMPLE: usize = 100;

#[derive(Debug, thiserror::Error)]
#[error("store {0} is unavailable")]
pub struct StoreUnavailable(pub String);

#[derive(Clone, PartialEq, Eq)]
struct Target {
    kind: String,
    url: String,
    user: String,
    secret: String,
    db: Option<String>,
}

pub struct Neo4jAdapter {
    store_id: String,
    target: Target,
    graph: std::sync::OnceLock<Graph>,
    hydra: std::sync::OnceLock<std::sync::Arc<neo4j::driver::Driver>>,
}

impl Neo4jAdapter {
    pub fn new(store: &Store, secret: Option<String>) -> Option<Self> {
        let conn = store.connection.as_ref()?;
        Some(Self {
            store_id: store.id.clone(),
            target: Target {
                kind: store.kind.clone(),
                url: conn.url.clone(),
                user: conn.user.clone().unwrap_or_default(),
                secret: secret.unwrap_or_default(),
                db: store.namespace.clone(),
            },
            graph: std::sync::OnceLock::new(),
            hydra: std::sync::OnceLock::new(),
        })
    }

    pub fn same_target(&self, other: &Self) -> bool {
        self.target == other.target
    }

    fn fail(&self, err: impl std::fmt::Display) -> StoreUnavailable {
        tracing::warn!(store = %self.store_id, "{}: {err}", self.target.kind);
        StoreUnavailable(self.store_id.clone())
    }

    async fn run(&self, cypher: &str, params: Map<String, Value>) -> Result<Vec<Row>, StoreUnavailable> {
        let work = async {
            let graph = match self.graph.get() {
                Some(graph) => graph,
                None => {
                    let mut config = ConfigBuilder::default()
                        .uri(self.target.url.clone())
                        .user(self.target.user.clone())
                        .password(self.target.secret.clone())
                        .max_connections(8)
                        .fetch_size(1000);
                    if let Some(db) = &self.target.db {
                        config = config.db(db.clone());
                    }
                    let graph = config.build().and_then(Graph::connect).map_err(|e| self.fail(e))?;
                    self.graph.get_or_init(|| graph)
                }
            };
            let mut query = neo4rs::query(cypher);
            for (k, v) in params {
                let bolt = BoltType::try_from(v).map_err(|e| self.fail(e))?;
                query = query.param(&k, bolt);
            }
            let mut txn = graph.start_txn().await.map_err(|e| self.fail(e))?;
            let mut stream = txn.execute(query).await.map_err(|e| self.fail(e))?;
            let mut rows = Vec::new();
            while let Some(row) = stream.next(txn.handle()).await.map_err(|e| self.fail(e))? {
                rows.push(row);
            }
            txn.rollback().await.map_err(|e| self.fail(e))?;
            Ok(rows)
        };
        tokio::time::timeout(TIMEOUT, work)
            .await
            .map_err(|_| self.fail("timed out"))?
    }

    /// 명시적 트랜잭션에서 막힌 메타데이터 조회용.
    async fn run_autocommit(&self, cypher: &str) -> Result<Vec<Row>, StoreUnavailable> {
        let graph = self.graph.get().ok_or_else(|| self.fail("not connected"))?;
        let work = async {
            let mut stream = graph.execute(neo4rs::query(cypher)).await.map_err(|e| self.fail(e))?;
            let mut rows = Vec::new();
            while let Some(row) = stream.next().await.map_err(|e| self.fail(e))? {
                rows.push(row);
            }
            Ok(rows)
        };
        tokio::time::timeout(TIMEOUT, work)
            .await
            .map_err(|_| self.fail("timed out"))?
    }

    fn col(&self, row: &Row, key: &str) -> Result<BoltType, StoreUnavailable> {
        row.get::<BoltType>(key).map_err(|e| self.fail(e))
    }

    pub async fn query(&self, fragment: &StoreFragment) -> Result<Vec<FragRow>, StoreUnavailable> {
        if self.target.kind == "hydradb" {
            return self.query_hydra(fragment).await;
        }
        let puppy = self.target.kind == "puppygraph";
        let (cypher, params) = render(fragment, puppy).map_err(|e| self.fail(e))?;
        let mut out = Vec::new();
        for row in self.run(&cypher, params).await? {
            let input = row.get::<i64>("i").map_err(|e| self.fail(e))? as usize;
            let mut frag = FragRow { input, ..Default::default() };
            for node in projected_nodes(fragment) {
                let value = self.col(&row, &format!("n{}", node.id))?;
                let mut props = unproject(&node.props, value);
                if puppy {
                    if let Some(Value::String(raw)) = props.get(NODE_ID) {
                        let inner = raw
                            .strip_prefix(node.label.as_str())
                            .and_then(|r| r.strip_prefix('['))
                            .and_then(|r| r.strip_suffix(']'))
                            .unwrap_or(raw)
                            .to_string();
                        props.insert(NODE_ID.into(), Value::String(inner));
                    }
                }
                frag.nodes.push((node.id, props));
            }
            for (i, rel) in fragment.rels.iter().enumerate() {
                let Some(props) = &rel.props else { continue };
                let value = self.col(&row, &format!("r{i}"))?;
                let items = match value {
                    BoltType::List(list) => list.value.into_iter().map(|v| unproject(props, v)).collect(),
                    other => vec![unproject(props, other)],
                };
                frag.rels.push((i, items));
            }
            out.push(frag);
        }
        Ok(out)
    }

    pub async fn aggregate(&self, fragment: &StoreFragment) -> Result<Vec<Vec<Value>>, StoreUnavailable> {
        if self.target.kind == "hydradb" {
            return self.aggregate_hydra(fragment).await;
        }
        let puppy = self.target.kind == "puppygraph";
        let (cypher, params) = render(fragment, puppy).map_err(|e| self.fail(e))?;
        let mut out = Vec::new();
        for row in self.run(&cypher, params).await? {
            let mut values = Vec::with_capacity(fragment.aggregates.len());
            for i in 0..fragment.aggregates.len() {
                values.push(to_json(self.col(&row, &format!("a{i}"))?));
            }
            out.push(values);
        }
        Ok(out)
    }

    pub async fn introspect(&self) -> Result<StoreSchema, StoreUnavailable> {
        if self.target.kind == "puppygraph" {
            return self.introspect_puppygraph().await;
        }
        if self.target.kind == "hydradb" {
            return self.introspect_hydra().await;
        }
        let names = |rows: Vec<Row>| -> Vec<String> {
            rows.iter().filter_map(|r| r.get::<String>("name").ok()).collect()
        };
        let mut keys: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
        let (labels, rel_types) = if self.target.kind == "memgraph" {
            let labels = names(
                self.run("MATCH (n) UNWIND labels(n) AS name RETURN DISTINCT name ORDER BY name", Map::new())
                    .await?,
            );
            let rel_types = names(
                self.run("MATCH ()-[r]->() RETURN DISTINCT type(r) AS name ORDER BY name", Map::new())
                    .await?,
            );
            for row in self.run_autocommit("SHOW CONSTRAINT INFO").await.unwrap_or_default() {
                if row.get::<String>("constraint type").ok().as_deref() == Some("unique") {
                    if let (Ok(l), Ok(ps)) = (row.get::<String>("label"), row.get::<Vec<String>>("properties")) {
                        keys.entry(l).or_default().extend(ps);
                    }
                }
            }
            (labels, rel_types)
        } else {
            let labels = names(self.run("CALL db.labels() YIELD label RETURN label AS name", Map::new()).await?);
            let rel_types = names(
                self.run(
                    "CALL db.relationshipTypes() YIELD relationshipType RETURN relationshipType AS name",
                    Map::new(),
                )
                .await?,
            );
            let constraints = self
                .run(
                    "SHOW CONSTRAINTS YIELD type, labelsOrTypes, properties \
                     WHERE type IN ['UNIQUENESS', 'NODE_KEY', 'NODE_PROPERTY_UNIQUENESS'] \
                     RETURN labelsOrTypes AS l, properties AS p",
                    Map::new(),
                )
                .await
                .unwrap_or_default();
            for row in constraints {
                let ls: Vec<String> = row.get("l").unwrap_or_default();
                let ps: Vec<String> = row.get("p").unwrap_or_default();
                for l in ls {
                    keys.entry(l).or_default().extend(ps.iter().cloned());
                }
            }
            (labels, rel_types)
        };

        let mut schema_labels = Vec::new();
        for label in labels {
            let q = format!(
                "MATCH (n:{}) WITH n LIMIT {SAMPLE} RETURN properties(n) AS p",
                ident(&label).map_err(|e| self.fail(e))?
            );
            let mut props = BTreeMap::new();
            for row in self.run(&q, Map::new()).await? {
                observe(&mut props, self.col(&row, "p")?);
            }
            schema_labels.push(SchemaLabel {
                key_candidates: keys.remove(&label).unwrap_or_default().into_iter().collect(),
                properties: schema_props(props),
                name: label,
            });
        }

        let mut schema_rels = Vec::new();
        for rel_type in rel_types {
            let q = format!(
                "MATCH (a)-[r:{}]->(b) WITH a, r, b LIMIT {SAMPLE} \
                 RETURN labels(a) AS f, labels(b) AS t, properties(r) AS p",
                ident(&rel_type).map_err(|e| self.fail(e))?
            );
            let (mut from, mut to, mut props) = (BTreeSet::new(), BTreeSet::new(), BTreeMap::new());
            for row in self.run(&q, Map::new()).await? {
                from.extend(row.get::<Vec<String>>("f").map_err(|e| self.fail(e))?);
                to.extend(row.get::<Vec<String>>("t").map_err(|e| self.fail(e))?);
                observe(&mut props, self.col(&row, "p")?);
            }
            schema_rels.push(SchemaRel {
                name: rel_type,
                from_labels: from.into_iter().collect(),
                to_labels: to.into_iter().collect(),
                properties: schema_props(props),
            });
        }

        Ok(StoreSchema {
            store_id: self.store_id.clone(),
            captured_at: chrono::Utc::now().to_rfc3339_opts(chrono::SecondsFormat::Secs, true),
            labels: schema_labels,
            relationship_types: schema_rels,
        })
    }
}

impl Neo4jAdapter {
    async fn introspect_puppygraph(&self) -> Result<StoreSchema, StoreUnavailable> {
        let collect = |rows: Vec<Row>| -> BTreeMap<String, BTreeMap<String, BTreeSet<String>>> {
            let mut out: BTreeMap<String, BTreeMap<String, BTreeSet<String>>> = BTreeMap::new();
            let mut synthetic = BTreeSet::new();
            for row in rows {
                let Ok(name) = row.get::<String>("t") else { continue };
                let props = out.entry(name.clone()).or_default();
                let Ok(prop) = row.get::<String>("p") else { continue };
                // 첫 `id`는 PuppyGraph가 덧붙이는 가상 키다.
                if prop == "id" && synthetic.insert(name) {
                    continue;
                }
                let types: Vec<String> = row.get("ty").unwrap_or_default();
                props.entry(prop).or_default().extend(types.iter().map(|t| puppy_type(t).to_string()));
            }
            out
        };
        let nodes = collect(
            self.run(
                "CALL db.schema.nodeTypeProperties() YIELD nodeType, propertyName, propertyTypes \
                 RETURN nodeType AS t, propertyName AS p, propertyTypes AS ty",
                Map::new(),
            )
            .await?,
        );
        let rels = collect(
            self.run(
                "CALL db.schema.relTypeProperties() YIELD relType, propertyName, propertyTypes \
                 RETURN relType AS t, propertyName AS p, propertyTypes AS ty",
                Map::new(),
            )
            .await?,
        );

        let mut ends: BTreeMap<String, (BTreeSet<String>, BTreeSet<String>)> = BTreeMap::new();
        for row in self
            .run("CALL db.schema.visualization() YIELD nodes, relationships RETURN nodes, relationships", Map::new())
            .await?
        {
            let mut labels = std::collections::HashMap::new();
            if let BoltType::List(list) = self.col(&row, "nodes")? {
                for item in list.value {
                    if let BoltType::Node(n) = item {
                        if let Some(BoltType::String(l)) = n.labels.value.into_iter().next() {
                            labels.insert(n.id.value, l.value);
                        }
                    }
                }
            }
            if let BoltType::List(list) = self.col(&row, "relationships")? {
                for item in list.value {
                    if let BoltType::Relation(r) = item {
                        let entry = ends.entry(r.typ.value).or_default();
                        entry.0.extend(labels.get(&r.start_node_id.value).cloned());
                        entry.1.extend(labels.get(&r.end_node_id.value).cloned());
                    }
                }
            }
        }

        Ok(StoreSchema {
            store_id: self.store_id.clone(),
            captured_at: chrono::Utc::now().to_rfc3339_opts(chrono::SecondsFormat::Secs, true),
            labels: nodes
                .into_iter()
                .map(|(name, mut props)| {
                    props.insert(NODE_ID.into(), BTreeSet::from(["string".to_string()]));
                    SchemaLabel { name, properties: schema_props(props), key_candidates: vec![NODE_ID.into()] }
                })
                .collect(),
            relationship_types: rels
                .into_iter()
                .map(|(name, props)| {
                    let (from, to) = ends.remove(&name).unwrap_or_default();
                    SchemaRel {
                        name,
                        from_labels: from.into_iter().collect(),
                        to_labels: to.into_iter().collect(),
                        properties: schema_props(props),
                    }
                })
                .collect(),
        })
    }
}

fn puppy_type(ty: &str) -> &'static str {
    match ty.to_ascii_uppercase().as_str() {
        "INT" | "LONG" | "INTEGER" | "BIGINT" => "int",
        "FLOAT" | "DOUBLE" | "DECIMAL" => "float",
        "BOOL" | "BOOLEAN" => "bool",
        "DATE" => "date",
        "DATETIME" | "TIMESTAMP" => "datetime",
        _ => "string",
    }
}

fn observe(props: &mut BTreeMap<String, BTreeSet<String>>, value: BoltType) {
    if let BoltType::Map(map) = value {
        for (k, v) in map.value {
            let ty = match &v {
                BoltType::Date(_) => "date".to_string(),
                BoltType::DateTime(_) | BoltType::LocalDateTime(_) | BoltType::DateTimeZoneId(_) => {
                    "datetime".to_string()
                }
                other => super::json_type(&to_json(other.clone())),
            };
            props.entry(k.value).or_default().insert(ty);
        }
    }
}

fn schema_props(props: BTreeMap<String, BTreeSet<String>>) -> Vec<SchemaProp> {
    props
        .into_iter()
        .map(|(name, types)| SchemaProp { name, types: types.into_iter().collect() })
        .collect()
}

fn ident(name: &str) -> Result<String, String> {
    if name.is_empty() || name.contains('\\') || name.chars().any(char::is_control) {
        return Err(format!("unsupported store identifier {name:?}"));
    }
    Ok(format!("`{}`", name.replace('`', "``")))
}

fn projected_nodes(fragment: &StoreFragment) -> Vec<&FragNode> {
    let mut seen = BTreeSet::new();
    fragment.nodes.iter().filter(|n| seen.insert(n.id)).collect()
}

fn prop_expr(var: &str, prop: &str, puppy: bool) -> Result<String, String> {
    if puppy && prop == NODE_ID && var.starts_with('n') {
        return Ok(format!("id({var})"));
    }
    Ok(format!("{var}.{}", ident(prop)?))
}

fn projection(var: &str, props: &[String], puppy: bool) -> Result<String, String> {
    let items = props
        .iter()
        .enumerate()
        .map(|(i, p)| Ok(format!("k{i}: {}", prop_expr(var, p, puppy)?)))
        .collect::<Result<Vec<_>, String>>()?;
    Ok(format!("{{{}}}", items.join(", ")))
}

fn unproject(props: &[String], value: BoltType) -> Map<String, Value> {
    let mut out = Map::new();
    if let BoltType::Map(map) = value {
        for (k, v) in map.value {
            let idx = k.value.strip_prefix('k').and_then(|s| s.parse::<usize>().ok());
            if let Some(name) = idx.and_then(|i| props.get(i)) {
                let v = to_json(v);
                if !v.is_null() {
                    out.insert(name.clone(), v);
                }
            }
        }
    }
    out
}

fn target_var(t: FragTarget) -> String {
    match t {
        FragTarget::Node(i) => format!("n{i}"),
        FragTarget::Rel(i) => format!("r{i}"),
    }
}

fn render(f: &StoreFragment, puppy: bool) -> Result<(String, Map<String, Value>), String> {
    render_as(f, puppy, false)
}

fn render_as(f: &StoreFragment, puppy: bool, hydra: bool) -> Result<(String, Map<String, Value>), String> {
    let mut params = Map::new();
    if !hydra {
        params.insert(
            "__loom_rows".into(),
            Value::Array(f.rows.iter().cloned().map(Value::Object).collect()),
        );
    }
    let node = |n: &FragNode| -> Result<String, String> { Ok(format!("(n{}:{})", n.id, ident(&n.label)?)) };
    let mut pattern = node(f.nodes.first().ok_or("empty fragment")?)?;
    for (i, rel) in f.rels.iter().enumerate() {
        let hops = rel.hops.map(|(a, b)| format!("*{a}..{b}")).unwrap_or_default();
        let body = format!("[r{i}:{}{hops}]", ident(&rel.rel_type)?);
        pattern.push_str(&match rel.dir {
            FragDir::Out => format!("-{body}->"),
            FragDir::In => format!("<-{body}-"),
            FragDir::Undirected => format!("-{body}-"),
        });
        pattern.push_str(&node(&f.nodes[i + 1])?);
    }

    let mut cypher = if hydra {
        format!("MATCH {pattern}")
    } else {
        format!("UNWIND $__loom_rows AS __loom_in MATCH {pattern}")
    };
    let mut conds = Vec::new();
    let mut binds = Vec::new();
    for (i, filter) in f.filters.iter().enumerate() {
        if let (true, FragValue::Row(slot)) = (hydra, &filter.value) {
            if filter.op != FragOp::Eq {
                return Err("hydradb binds only support equality".into());
            }
            let expr = prop_expr(&target_var(filter.target), &filter.prop, false)?;
            let key = format!("__loom_p{i}");
            let mut seen = BTreeSet::new();
            let values = f
                .rows
                .iter()
                .filter_map(|r| r.get(slot))
                .filter(|v| seen.insert(hydradb::bind_key(v)))
                .cloned()
                .collect();
            params.insert(key.clone(), Value::Array(values));
            conds.push(format!("{expr} IN ${key}"));
            binds.push(format!("{expr} AS b{}", binds.len()));
            continue;
        }
        let node_id = match filter.target {
            FragTarget::Node(id) if puppy && filter.prop == NODE_ID => {
                f.nodes.iter().find(|n| n.id == id).map(|n| n.label.as_str())
            }
            _ => None,
        };
        if matches!(filter.op, FragOp::IsNull | FragOp::IsNotNull) || matches!(filter.value, FragValue::Date(_)) {
            conds.push(render_cmp(filter, false, &format!("__loom_p{i}"), &mut params, puppy)?);
            continue;
        }
        let op = op_str(filter.op);
        let rhs = match &filter.value {
            FragValue::Date(_) => unreachable!(),
            FragValue::Const(v) => {
                let key = format!("__loom_p{i}");
                let v = match node_id {
                    Some(label) => json!(format!("{label}[{}]", plain(v))),
                    None => v.clone(),
                };
                params.insert(key.clone(), v);
                format!("${key}")
            }
            FragValue::Row(key) => match node_id {
                Some(label) => {
                    let pkey = format!("__loom_p{i}");
                    params.insert(pkey.clone(), json!(format!("{label}[")));
                    format!("${pkey} + toString(__loom_in.{}) + ']'", ident(key)?)
                }
                None => format!("__loom_in.{}", ident(key)?),
            },
        };
        conds.push(format!("{} {op} {rhs}", prop_expr(&target_var(filter.target), &filter.prop, puppy)?));
    }
    let mut next = f.filters.len();
    for cond in &f.conditions {
        conds.push(render_cond(cond, &mut next, &mut params, puppy)?);
    }
    if !conds.is_empty() {
        cypher.push_str(" WHERE ");
        cypher.push_str(&conds.join(" AND "));
    }

    if !f.aggregates.is_empty() {
        let mut cols = Vec::new();
        for (i, agg) in f.aggregates.iter().enumerate() {
            let expr = match agg {
                FragAgg::Key(t, p) => prop_expr(&target_var(*t), p, puppy)?,
                FragAgg::Count(None) => "count(*)".into(),
                FragAgg::Count(Some((t, p))) => format!("count({})", prop_expr(&target_var(*t), p, puppy)?),
                FragAgg::CountDistinct(t, None) => format!("count(DISTINCT {})", target_var(*t)),
                FragAgg::CountDistinct(t, Some(p)) => format!("count(DISTINCT {})", prop_expr(&target_var(*t), p, puppy)?),
                FragAgg::Func(func, t, p) => format!("{func}({})", prop_expr(&target_var(*t), p, puppy)?),
            };
            cols.push(format!("{expr} AS a{i}"));
        }
        cypher.push_str(&format!(" RETURN {} LIMIT {}", cols.join(", "), f.limit));
        return Ok((cypher, params));
    }

    let mut cols = if hydra { Vec::new() } else { vec!["__loom_in.i AS i".to_string()] };
    for n in projected_nodes(f) {
        let var = format!("n{}", n.id);
        cols.push(format!("{} AS {var}", projection(&var, &n.props, puppy)?));
    }
    for (i, rel) in f.rels.iter().enumerate() {
        let Some(props) = &rel.props else { continue };
        let var = format!("r{i}");
        if rel.hops.is_some() && hydra {
            cols.push(format!("{var} AS {var}"));
        } else if rel.hops.is_some() {
            cols.push(format!("[x IN {var} | {}] AS {var}", projection("x", props, false)?));
        } else {
            cols.push(format!("{} AS {var}", projection(&var, props, false)?));
        }
    }
    cols.extend(binds);
    let mut order = String::new();
    if let Some(o) = &f.order {
        cols.push(format!("{} AS o", prop_expr(&target_var(o.target), &o.prop, puppy)?));
        order = if o.desc { " ORDER BY o DESC" } else { " ORDER BY o" }.into();
    }
    cypher.push_str(&format!(" RETURN {}{order} LIMIT {}", cols.join(", "), f.limit));
    Ok((cypher, params))
}

fn op_str(op: FragOp) -> &'static str {
    match op {
        FragOp::Eq => "=",
        FragOp::Lt => "<",
        FragOp::Le => "<=",
        FragOp::Gt => ">",
        FragOp::Ge => ">=",
        FragOp::In => "IN",
        FragOp::Contains => "CONTAINS",
        FragOp::StartsWith => "STARTS WITH",
        FragOp::EndsWith => "ENDS WITH",
        FragOp::IsNull => "IS NULL",
        FragOp::IsNotNull => "IS NOT NULL",
    }
}

fn render_cond(cond: &FragCond, next: &mut usize, params: &mut Map<String, Value>, puppy: bool) -> Result<String, String> {
    match cond {
        FragCond::Cmp(f) | FragCond::Not(f) => {
            let key = format!("__loom_p{next}");
            *next += 1;
            render_cmp(f, matches!(cond, FragCond::Not(_)), &key, params, puppy)
        }
        FragCond::And(items) | FragCond::Or(items) => {
            let sep = if matches!(cond, FragCond::And(_)) { " AND " } else { " OR " };
            let parts = items.iter().map(|c| render_cond(c, next, params, puppy)).collect::<Result<Vec<_>, _>>()?;
            Ok(format!("({})", parts.join(sep)))
        }
    }
}

/// 부정은 실행기처럼 null 속성을 참으로 본다.
fn render_cmp(f: &FragFilter, negate: bool, key: &str, params: &mut Map<String, Value>, puppy: bool) -> Result<String, String> {
    let expr = prop_expr(&target_var(f.target), &f.prop, puppy)?;
    let op = op_str(f.op);
    if matches!(f.op, FragOp::IsNull | FragOp::IsNotNull) {
        let op = match (f.op, negate) {
            (FragOp::IsNull, true) => "IS NOT NULL",
            (FragOp::IsNotNull, true) => "IS NULL",
            _ => op,
        };
        return Ok(format!("{expr} {op}"));
    }
    match &f.value {
        FragValue::Const(v) => {
            params.insert(key.into(), v.clone());
            Ok(if negate {
                format!("({expr} IS NULL OR NOT ({expr} {op} ${key}))")
            } else {
                format!("{expr} {op} ${key}")
            })
        }
        FragValue::Date(d) => {
            params.insert(key.into(), json!(d));
            let either = |op: &str| format!("{expr} {op} date(${key}) OR {expr} {op} ${key}");
            if !negate {
                return Ok(format!("({})", either(op)));
            }
            let inner = match f.op {
                FragOp::Eq => format!("(NOT ({expr} = date(${key})) AND NOT ({expr} = ${key}))"),
                FragOp::Lt => either(">="),
                FragOp::Le => either(">"),
                FragOp::Gt => either("<="),
                FragOp::Ge => either("<"),
                _ => return Err("unsupported date comparison".into()),
            };
            Ok(format!("({expr} IS NULL OR {inner})"))
        }
        FragValue::Row(_) => Err("nested conditions need constants".into()),
    }
}

fn plain(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        other => other.to_string(),
    }
}

fn to_json(value: BoltType) -> Value {
    match value {
        BoltType::Null(_) => Value::Null,
        BoltType::Boolean(b) => json!(b.value),
        BoltType::Integer(i) => json!(i.value),
        BoltType::Float(f) => json!(f.value),
        BoltType::String(s) => Value::String(s.value),
        BoltType::List(l) => Value::Array(l.value.into_iter().map(to_json).collect()),
        BoltType::Map(m) => Value::Object(m.value.into_iter().map(|(k, v)| (k.value, to_json(v))).collect()),
        BoltType::Date(d) => TryInto::<chrono::NaiveDate>::try_into(d)
            .map(|d| json!(d.format("%Y-%m-%d").to_string()))
            .unwrap_or(Value::Null),
        BoltType::DateTime(d) => TryInto::<chrono::DateTime<chrono::FixedOffset>>::try_into(d)
            .map(|d| json!(d.to_rfc3339_opts(chrono::SecondsFormat::AutoSi, true)))
            .unwrap_or(Value::Null),
        BoltType::DateTimeZoneId(d) => chrono::DateTime::<chrono::FixedOffset>::try_from(&d)
            .map(|d| json!(d.to_rfc3339_opts(chrono::SecondsFormat::AutoSi, true)))
            .unwrap_or(Value::Null),
        BoltType::LocalDateTime(d) => TryInto::<chrono::NaiveDateTime>::try_into(d)
            .map(|d| json!(d.format("%Y-%m-%dT%H:%M:%S%.f").to_string()))
            .unwrap_or(Value::Null),
        BoltType::LocalTime(t) => json!(chrono::NaiveTime::from(t).format("%H:%M:%S%.f").to_string()),
        BoltType::Time(t) => {
            let (time, offset): (chrono::NaiveTime, chrono::FixedOffset) = t.into();
            json!(format!("{}{offset}", time.format("%H:%M:%S%.f")))
        }
        BoltType::Point2D(p) => json!({"srid": p.sr_id.value, "x": p.x.value, "y": p.y.value}),
        BoltType::Point3D(p) => json!({"srid": p.sr_id.value, "x": p.x.value, "y": p.y.value, "z": p.z.value}),
        other => match Vec::<u8>::try_from(other.clone()) {
            Ok(bytes) => json!(bytes),
            Err(_) => std::time::Duration::try_from(other)
                .map(|d| json!(format!("PT{}S", d.as_secs_f64())))
                .unwrap_or(Value::Null),
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fragment() -> StoreFragment {
        let mut row = Map::new();
        row.insert("i".into(), json!(0));
        row.insert("b0".into(), json!("p1"));
        StoreFragment {
            nodes: vec![
                FragNode { id: 0, label: "Emp".into(), props: vec!["emp_id".into()] },
                FragNode { id: 1, label: "Co`mp".into(), props: vec!["title".into()] },
            ],
            rels: vec![FragRel { rel_type: "AT".into(), dir: FragDir::In, hops: None, props: Some(vec![]) }],
            filters: vec![
                FragFilter { target: FragTarget::Node(0), prop: "emp_id".into(), op: FragOp::Eq, value: FragValue::Row("b0".into()) },
                FragFilter { target: FragTarget::Node(1), prop: "title".into(), op: FragOp::Gt, value: FragValue::Const(json!("A")) },
            ],
            rows: vec![row],
            limit: 50,
            conditions: vec![],
            aggregates: vec![],
            order: None,
        }
    }

    #[test]
    fn renders_store_names_and_params() {
        let (cypher, params) = render(&fragment(), false).unwrap();
        assert_eq!(
            cypher,
            "UNWIND $__loom_rows AS __loom_in MATCH (n0:`Emp`)<-[r0:`AT`]-(n1:`Co``mp`) \
             WHERE n0.`emp_id` = __loom_in.`b0` AND n1.`title` > $__loom_p1 \
             RETURN __loom_in.i AS i, {k0: n0.`emp_id`} AS n0, {k0: n1.`title`} AS n1, {} AS r0 LIMIT 50"
        );
        assert_eq!(params["__loom_p1"], "A");
    }

    #[test]
    fn renders_count_and_var_length() {
        let mut f = fragment();
        f.rels[0].hops = Some((1, 2));
        assert!(render(&f, false).unwrap().0.contains("<-[r0:`AT`*1..2]-"));
        f.aggregates = vec![FragAgg::Count(None)];
        assert!(render(&f, false).unwrap().0.ends_with("RETURN count(*) AS a0 LIMIT 50"));
    }

    #[test]
    fn renders_conditions_dates_and_aggregates() {
        let mut f = fragment();
        f.filters.clear();
        let cmp = |op, value| FragFilter { target: FragTarget::Node(0), prop: "d".into(), op, value };
        f.conditions = vec![
            FragCond::Or(vec![
                FragCond::Cmp(cmp(FragOp::Lt, FragValue::Date("2020-01-01".into()))),
                FragCond::Not(cmp(FragOp::Eq, FragValue::Const(json!(1)))),
            ]),
            FragCond::Not(cmp(FragOp::Ge, FragValue::Date("2021-01-01".into()))),
        ];
        f.aggregates = vec![
            FragAgg::Key(FragTarget::Node(0), "emp_id".into()),
            FragAgg::CountDistinct(FragTarget::Node(1), None),
            FragAgg::Func("max", FragTarget::Rel(0), "y".into()),
        ];
        let (cypher, params) = render(&f, false).unwrap();
        assert!(cypher.contains(
            "WHERE ((n0.`d` < date($__loom_p0) OR n0.`d` < $__loom_p0) OR (n0.`d` IS NULL OR NOT (n0.`d` = $__loom_p1))) AND (n0.`d` IS NULL OR n0.`d` < date($__loom_p2) OR n0.`d` < $__loom_p2)"
        ));
        assert!(cypher.ends_with("RETURN n0.`emp_id` AS a0, count(DISTINCT n1) AS a1, max(r0.`y`) AS a2 LIMIT 50"));
        assert_eq!(params["__loom_p2"], "2021-01-01");
    }

    #[test]
    fn renders_string_null_and_order() {
        let mut f = fragment();
        let filter = |op, v| FragFilter { target: FragTarget::Node(1), prop: "title".into(), op, value: FragValue::Const(v) };
        f.filters = vec![filter(FragOp::Contains, json!("A")), filter(FragOp::In, json!(["A"])), filter(FragOp::IsNull, Value::Null)];
        f.order = Some(FragOrder { target: FragTarget::Rel(0), prop: "y".into(), desc: true });
        let (cypher, params) = render(&f, false).unwrap();
        assert!(cypher.contains("WHERE n1.`title` CONTAINS $__loom_p0 AND n1.`title` IN $__loom_p1 AND n1.`title` IS NULL RETURN"));
        assert!(cypher.ends_with(", r0.`y` AS o ORDER BY o DESC LIMIT 50"));
        assert!(!params.contains_key("__loom_p2"));
    }

    #[test]
    fn renders_puppygraph_node_id() {
        let mut f = fragment();
        f.nodes[0].props = vec![NODE_ID.into()];
        f.filters[0].prop = NODE_ID.into();
        f.filters[1].prop = NODE_ID.into();
        f.filters[1].op = FragOp::Eq;
        let (cypher, params) = render(&f, true).unwrap();
        assert!(cypher.contains("id(n0) = $__loom_p0 + toString(__loom_in.`b0`) + ']'"));
        assert!(cypher.contains("id(n1) = $__loom_p1"));
        assert!(cypher.contains("{k0: id(n0)} AS n0"));
        assert_eq!(params["__loom_p0"], "Emp[");
        assert_eq!(params["__loom_p1"], "Co`mp[A]");
    }

    #[test]
    fn rejects_escaped_identifiers() {
        assert!(ident("a\\u0060b").is_err());
    }
}
