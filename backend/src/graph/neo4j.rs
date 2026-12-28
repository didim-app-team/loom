use super::fragment::*;
use crate::domain::{SchemaLabel, SchemaProp, SchemaRel, Store, StoreSchema};
use neo4rs::{BoltType, ConfigBuilder, Graph, Row};
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::time::Duration;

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
    db: String,
}

pub struct Neo4jAdapter {
    store_id: String,
    target: Target,
    graph: tokio::sync::OnceCell<Graph>,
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
                db: store.namespace.clone().unwrap_or_else(|| store.kind.clone()),
            },
            graph: tokio::sync::OnceCell::new(),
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
            let graph = self
                .graph
                .get_or_try_init(|| async {
                    let config = ConfigBuilder::default()
                        .uri(self.target.url.clone())
                        .user(self.target.user.clone())
                        .password(self.target.secret.clone())
                        .db(self.target.db.clone())
                        .max_connections(8)
                        .fetch_size(1000)
                        .build()?;
                    Graph::connect(config).await
                })
                .await
                .map_err(|e: neo4rs::Error| self.fail(e))?;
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
        let (cypher, params) = render(fragment).map_err(|e| self.fail(e))?;
        let mut out = Vec::new();
        for row in self.run(&cypher, params).await? {
            let input = row.get::<i64>("i").map_err(|e| self.fail(e))? as usize;
            let mut frag = FragRow { input, ..Default::default() };
            for node in projected_nodes(fragment) {
                let value = self.col(&row, &format!("n{}", node.id))?;
                frag.nodes.push((node.id, unproject(&node.props, value)));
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

    pub async fn count(&self, fragment: &StoreFragment) -> Result<i64, StoreUnavailable> {
        let (cypher, params) = render(fragment).map_err(|e| self.fail(e))?;
        let rows = self.run(&cypher, params).await?;
        let row = rows.first().ok_or_else(|| self.fail("empty count"))?;
        row.get::<i64>("c").map_err(|e| self.fail(e))
    }

    pub async fn introspect(&self) -> Result<StoreSchema, StoreUnavailable> {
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

fn projection(var: &str, props: &[String]) -> Result<String, String> {
    let items = props
        .iter()
        .enumerate()
        .map(|(i, p)| Ok(format!("k{i}: {var}.{}", ident(p)?)))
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

fn render(f: &StoreFragment) -> Result<(String, Map<String, Value>), String> {
    let mut params = Map::new();
    params.insert(
        "__loom_rows".into(),
        Value::Array(f.rows.iter().cloned().map(Value::Object).collect()),
    );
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

    let mut cypher = format!("UNWIND $__loom_rows AS __loom_in MATCH {pattern}");
    let mut conds = Vec::new();
    for (i, filter) in f.filters.iter().enumerate() {
        let rhs = match &filter.value {
            FragValue::Const(v) => {
                let key = format!("__loom_p{i}");
                params.insert(key.clone(), v.clone());
                format!("${key}")
            }
            FragValue::Row(key) => format!("__loom_in.{}", ident(key)?),
        };
        let op = match filter.op {
            FragOp::Eq => "=",
            FragOp::Lt => "<",
            FragOp::Le => "<=",
            FragOp::Gt => ">",
            FragOp::Ge => ">=",
        };
        conds.push(format!("{}.{} {op} {rhs}", target_var(filter.target), ident(&filter.prop)?));
    }
    if !conds.is_empty() {
        cypher.push_str(" WHERE ");
        cypher.push_str(&conds.join(" AND "));
    }

    if let Some(count) = &f.count {
        let arg = match count {
            FragCount::Star => "*".to_string(),
            FragCount::Prop(t, p) => format!("{}.{}", target_var(*t), ident(p)?),
        };
        cypher.push_str(&format!(" RETURN count({arg}) AS c"));
        return Ok((cypher, params));
    }

    let mut cols = vec!["__loom_in.i AS i".to_string()];
    for n in projected_nodes(f) {
        let var = format!("n{}", n.id);
        cols.push(format!("{} AS {var}", projection(&var, &n.props)?));
    }
    for (i, rel) in f.rels.iter().enumerate() {
        let Some(props) = &rel.props else { continue };
        let var = format!("r{i}");
        if rel.hops.is_some() {
            cols.push(format!("[x IN {var} | {}] AS {var}", projection("x", props)?));
        } else {
            cols.push(format!("{} AS {var}", projection(&var, props)?));
        }
    }
    cypher.push_str(&format!(" RETURN {} LIMIT {}", cols.join(", "), f.limit));
    Ok((cypher, params))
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
            count: None,
        }
    }

    #[test]
    fn renders_store_names_and_params() {
        let (cypher, params) = render(&fragment()).unwrap();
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
        assert!(render(&f).unwrap().0.contains("<-[r0:`AT`*1..2]-"));
        f.count = Some(FragCount::Star);
        assert!(render(&f).unwrap().0.ends_with("RETURN count(*) AS c"));
    }

    #[test]
    fn rejects_escaped_identifiers() {
        assert!(ident("a\\u0060b").is_err());
    }
}
