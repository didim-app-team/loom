use super::*;
use neo4j::driver::{auth::AuthToken, ConnectionConfig, Driver, DriverConfig, RoutingControl};
use neo4j::session::SessionConfig;
use neo4j::transaction::TransactionTimeout;
use neo4j::{ValueReceive, ValueSend};
use std::collections::HashMap;
use std::sync::Arc;

type HydraRow = HashMap<String, ValueReceive>;

fn render_hydra(f: &StoreFragment) -> Result<(String, Map<String, Value>), String> {
    render_as(f, false, true)
}

/// 입력 행 bind 값을 결과와 맞출 때 쓰는 키. 정수와 같은 값의 실수는 같게 본다.
pub(super) fn bind_key(v: &Value) -> String {
    match v {
        Value::Number(n) => match n.as_f64() {
            Some(x) if n.is_f64() && x.fract() == 0.0 && x.abs() < 9.0e18 => (x as i64).to_string(),
            _ => n.to_string(),
        },
        other => other.to_string(),
    }
}

fn bind_slots(f: &StoreFragment) -> Vec<&str> {
    f.filters
        .iter()
        .filter_map(|x| match &x.value {
            FragValue::Row(slot) => Some(slot.as_str()),
            FragValue::Const(_) | FragValue::Date(_) => None,
        })
        .collect()
}

fn row_key(row: &Map<String, Value>, slots: &[&str]) -> Vec<String> {
    slots.iter().map(|s| bind_key(row.get(*s).unwrap_or(&Value::Null))).collect()
}

impl Neo4jAdapter {
    fn hydra_driver(&self) -> Result<Arc<Driver>, StoreUnavailable> {
        if let Some(driver) = self.hydra.get() {
            return Ok(driver.clone());
        }
        let conn: ConnectionConfig = self.target.url.parse().map_err(|e| self.fail(e))?;
        let auth = AuthToken::new_basic_auth("neo4j", self.target.secret.clone());
        let config = DriverConfig::new()
            .with_auth(Arc::new(auth))
            .with_max_connection_pool_size(8)
            .with_connection_timeout(TIMEOUT)
            .with_connection_acquisition_timeout(TIMEOUT);
        Ok(self.hydra.get_or_init(|| Arc::new(Driver::new(conn, config))).clone())
    }

    async fn run_hydra(&self, cypher: String, params: Map<String, Value>) -> Result<Vec<HydraRow>, StoreUnavailable> {
        let driver = self.hydra_driver()?;
        let db = self.target.db.clone();
        let params: HashMap<String, ValueSend> = params.into_iter().map(|(k, v)| (k, to_send(v))).collect();
        let work = tokio::task::spawn_blocking(move || {
            let mut config = SessionConfig::new();
            if let Some(db) = db {
                config = config.with_database(Arc::new(db));
            }
            let mut session = driver.session(config);
            let timeout = TransactionTimeout::from_millis(TIMEOUT.as_millis() as i64).unwrap_or_default();
            let result = session
                .auto_commit(cypher)
                .with_parameters(params)
                .with_routing_control(RoutingControl::Read)
                .with_transaction_timeout(timeout)
                .run()
                .map_err(|e| e.to_string())?;
            Ok::<_, String>(
                result
                    .records
                    .into_iter()
                    .map(|r| r.into_entries().map(|(k, v)| (k.to_string(), v)).collect())
                    .collect(),
            )
        });
        tokio::time::timeout(TIMEOUT, work)
            .await
            .map_err(|_| self.fail("timed out"))?
            .map_err(|e| self.fail(e))?
            .map_err(|e| self.fail(e))
    }

    fn take(&self, row: &mut HydraRow, key: &str) -> Result<ValueReceive, StoreUnavailable> {
        row.remove(key).ok_or_else(|| self.fail(format!("missing column {key}")))
    }

    pub(super) async fn query_hydra(&self, f: &StoreFragment) -> Result<Vec<FragRow>, StoreUnavailable> {
        let slots = bind_slots(f);
        let mut groups: BTreeMap<Vec<String>, Vec<usize>> = BTreeMap::new();
        for row in &f.rows {
            let input = row.get("i").and_then(Value::as_u64).ok_or_else(|| self.fail("missing input"))? as usize;
            groups.entry(row_key(row, &slots)).or_default().push(input);
        }

        let (cypher, params) = render_hydra(f).map_err(|e| self.fail(e))?;
        let rows = self.run_hydra(cypher, params).await?;
        let full = rows.len() >= f.limit;
        let mut out = Vec::new();
        let mut missed = false;
        for mut row in rows {
            let mut key = Vec::with_capacity(slots.len());
            for i in 0..slots.len() {
                key.push(bind_key(&from_receive(self.take(&mut row, &format!("b{i}"))?)));
            }
            let Some(inputs) = groups.get(&key) else {
                missed = true;
                continue;
            };
            let hit = self.hydra_hit(f, &mut row)?;
            for &input in inputs {
                out.push(FragRow { input, ..hit.clone() });
            }
            if out.len() >= f.limit {
                break;
            }
        }
        if full && missed && out.len() < f.limit {
            return self.query_hydra_each(f, &slots).await;
        }
        out.truncate(f.limit);
        Ok(out)
    }

    /// 복합 bind의 후보가 상한을 채웠을 때 bind 값 묶음마다 조회한다.
    async fn query_hydra_each(&self, f: &StoreFragment, slots: &[&str]) -> Result<Vec<FragRow>, StoreUnavailable> {
        let work = async {
            let mut groups: BTreeMap<Vec<String>, Vec<Map<String, Value>>> = BTreeMap::new();
            for row in &f.rows {
                groups.entry(row_key(row, slots)).or_default().push(row.clone());
            }
            let mut out = Vec::new();
            for rows in groups.into_values() {
                let mut part = f.clone();
                part.rows = rows;
                part.limit = f.limit - out.len();
                let (cypher, params) = render_hydra(&part).map_err(|e| self.fail(e))?;
                for mut row in self.run_hydra(cypher, params).await? {
                    let hit = self.hydra_hit(&part, &mut row)?;
                    for input in &part.rows {
                        let input = input["i"].as_u64().unwrap_or_default() as usize;
                        out.push(FragRow { input, ..hit.clone() });
                    }
                }
                if out.len() >= f.limit {
                    break;
                }
            }
            out.truncate(f.limit);
            Ok(out)
        };
        tokio::time::timeout(TIMEOUT, work).await.map_err(|_| self.fail("timed out"))?
    }

    fn hydra_hit(&self, f: &StoreFragment, row: &mut HydraRow) -> Result<FragRow, StoreUnavailable> {
        let mut hit = FragRow::default();
        for node in projected_nodes(f) {
            let value = self.take(row, &format!("n{}", node.id))?;
            hit.nodes.push((node.id, unproject_hydra(&node.props, value)));
        }
        for (i, rel) in f.rels.iter().enumerate() {
            let Some(props) = &rel.props else { continue };
            let items = match self.take(row, &format!("r{i}"))? {
                ValueReceive::List(list) => list
                    .into_iter()
                    .map(|item| {
                        let mut out = Map::new();
                        if let ValueReceive::Relationship(mut r) = item {
                            for p in props {
                                if let Some(v) = r.properties.remove(p) {
                                    let v = from_receive(v);
                                    if !v.is_null() {
                                        out.insert(p.clone(), v);
                                    }
                                }
                            }
                        }
                        out
                    })
                    .collect(),
                other => vec![unproject_hydra(props, other)],
            };
            hit.rels.push((i, items));
        }
        Ok(hit)
    }

    pub(super) async fn aggregate_hydra(&self, f: &StoreFragment) -> Result<Vec<Vec<Value>>, StoreUnavailable> {
        let (cypher, params) = render_hydra(f).map_err(|e| self.fail(e))?;
        let mut out = Vec::new();
        for mut row in self.run_hydra(cypher, params).await? {
            let mut values = Vec::with_capacity(f.aggregates.len());
            for i in 0..f.aggregates.len() {
                values.push(from_receive(self.take(&mut row, &format!("a{i}"))?));
            }
            out.push(values);
        }
        Ok(out)
    }

    pub(super) async fn introspect_hydra(&self) -> Result<StoreSchema, StoreUnavailable> {
        let names = |rows: Vec<HydraRow>| -> Vec<String> {
            rows.into_iter()
                .filter_map(|mut r| match r.remove("name") {
                    Some(ValueReceive::String(s)) => Some(s),
                    _ => None,
                })
                .collect()
        };
        let labels = names(
            self.run_hydra("MATCH (n) UNWIND labels(n) AS name RETURN DISTINCT name ORDER BY name".into(), Map::new())
                .await?,
        );
        let rel_types = names(
            self.run_hydra("MATCH ()-[r]->() RETURN DISTINCT type(r) AS name ORDER BY name".into(), Map::new())
                .await?,
        );

        let mut schema_labels = Vec::new();
        for label in labels {
            let q = format!(
                "MATCH (n:{}) RETURN properties(n) AS p LIMIT {SAMPLE}",
                ident(&label).map_err(|e| self.fail(e))?
            );
            let mut props = BTreeMap::new();
            for mut row in self.run_hydra(q, Map::new()).await? {
                observe_hydra(&mut props, self.take(&mut row, "p")?);
            }
            schema_labels.push(SchemaLabel {
                name: label,
                properties: schema_props(props),
                key_candidates: vec!["id".into()],
            });
        }

        let mut schema_rels = Vec::new();
        for rel_type in rel_types {
            let q = format!(
                "MATCH (a)-[r:{}]->(b) RETURN labels(a) AS f, labels(b) AS t, properties(r) AS p LIMIT {SAMPLE}",
                ident(&rel_type).map_err(|e| self.fail(e))?
            );
            let (mut from, mut to, mut props) = (BTreeSet::new(), BTreeSet::new(), BTreeMap::new());
            for mut row in self.run_hydra(q, Map::new()).await? {
                for (key, set) in [("f", &mut from), ("t", &mut to)] {
                    if let ValueReceive::List(list) = self.take(&mut row, key)? {
                        set.extend(list.into_iter().filter_map(|v| match v {
                            ValueReceive::String(s) => Some(s),
                            _ => None,
                        }));
                    }
                }
                observe_hydra(&mut props, self.take(&mut row, "p")?);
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

fn observe_hydra(props: &mut BTreeMap<String, BTreeSet<String>>, value: ValueReceive) {
    if let ValueReceive::Map(map) = value {
        for (k, v) in map {
            let ty = match &v {
                ValueReceive::Date(_) => "date".to_string(),
                ValueReceive::DateTime(_) | ValueReceive::DateTimeFixed(_) | ValueReceive::LocalDateTime(_) => {
                    "datetime".to_string()
                }
                _ => crate::graph::json_type(&from_receive(v)),
            };
            props.entry(k).or_default().insert(ty);
        }
    }
}

fn unproject_hydra(props: &[String], value: ValueReceive) -> Map<String, Value> {
    let mut out = Map::new();
    if let ValueReceive::Map(map) = value {
        for (k, v) in map {
            let idx = k.strip_prefix('k').and_then(|s| s.parse::<usize>().ok());
            if let Some(name) = idx.and_then(|i| props.get(i)) {
                let v = from_receive(v);
                if !v.is_null() {
                    out.insert(name.clone(), v);
                }
            }
        }
    }
    out
}

fn to_send(v: Value) -> ValueSend {
    match v {
        Value::Null => ValueSend::Null,
        Value::Bool(b) => ValueSend::Boolean(b),
        Value::Number(n) => match n.as_i64() {
            Some(i) => ValueSend::Integer(i),
            None => ValueSend::Float(n.as_f64().unwrap_or_default()),
        },
        Value::String(s) => ValueSend::String(s),
        Value::Array(a) => ValueSend::List(a.into_iter().map(to_send).collect()),
        Value::Object(o) => ValueSend::Map(o.into_iter().map(|(k, v)| (k, to_send(v))).collect()),
    }
}

fn from_receive(v: ValueReceive) -> Value {
    use chrono::SecondsFormat::AutoSi;
    match v {
        ValueReceive::Boolean(b) => json!(b),
        ValueReceive::Integer(i) => json!(i),
        ValueReceive::Float(f) => json!(f),
        ValueReceive::String(s) => Value::String(s),
        ValueReceive::Bytes(b) => json!(b),
        ValueReceive::List(l) => Value::Array(l.into_iter().map(from_receive).collect()),
        ValueReceive::Map(m) => Value::Object(m.into_iter().map(|(k, v)| (k, from_receive(v))).collect()),
        ValueReceive::Date(d) => json!(d.format("%Y-%m-%d").to_string()),
        ValueReceive::DateTime(d) => json!(d.to_rfc3339_opts(AutoSi, true)),
        ValueReceive::DateTimeFixed(d) => json!(d.to_rfc3339_opts(AutoSi, true)),
        ValueReceive::LocalDateTime(d) => json!(d.format("%Y-%m-%dT%H:%M:%S%.f").to_string()),
        ValueReceive::LocalTime(t) => json!(t.format("%H:%M:%S%.f").to_string()),
        ValueReceive::Time(t) => json!(format!("{}{}", t.time.format("%H:%M:%S%.f"), t.offset)),
        _ => Value::Null,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fragment() -> StoreFragment {
        let row = |i: i64, k: &str| json!({"i": i, "b0": k}).as_object().unwrap().clone();
        StoreFragment {
            nodes: vec![
                FragNode { id: 0, label: "Emp".into(), props: vec!["emp_id".into()] },
                FragNode { id: 1, label: "Co".into(), props: vec!["title".into()] },
            ],
            rels: vec![FragRel { rel_type: "AT".into(), dir: FragDir::Out, hops: None, props: Some(vec!["y".into()]) }],
            filters: vec![
                FragFilter { target: FragTarget::Node(0), prop: "emp_id".into(), op: FragOp::Eq, value: FragValue::Row("b0".into()) },
                FragFilter { target: FragTarget::Node(1), prop: "title".into(), op: FragOp::Gt, value: FragValue::Const(json!("A")) },
            ],
            rows: vec![row(0, "p1"), row(1, "p2"), row(2, "p1")],
            limit: 50,
            conditions: vec![],
            aggregates: vec![],
            order: None,
        }
    }

    #[test]
    fn renders_binds_as_in_list() {
        let (cypher, params) = render_hydra(&fragment()).unwrap();
        assert_eq!(
            cypher,
            "MATCH (n0:`Emp`)-[r0:`AT`]->(n1:`Co`) \
             WHERE n0.`emp_id` IN $__loom_p0 AND n1.`title` > $__loom_p1 \
             RETURN {k0: n0.`emp_id`} AS n0, {k0: n1.`title`} AS n1, {k0: r0.`y`} AS r0, n0.`emp_id` AS b0 LIMIT 50"
        );
        assert_eq!(params["__loom_p0"], json!(["p1", "p2"]));
        assert_eq!(params["__loom_p1"], "A");
        assert!(!params.contains_key("__loom_rows"));
    }

    #[test]
    fn bind_key_matches_equal_numbers() {
        assert_eq!(bind_key(&json!(3)), bind_key(&json!(3.0)));
        assert_ne!(bind_key(&json!(3)), bind_key(&json!("3")));
    }

    #[test]
    fn renders_var_length_and_count() {
        let mut f = fragment();
        f.rels[0].hops = Some((1, 2));
        assert!(render_hydra(&f).unwrap().0.contains(", r0 AS r0,"));
        f.filters.remove(0);
        f.aggregates = vec![FragAgg::Count(None)];
        assert!(render_hydra(&f).unwrap().0.ends_with("RETURN count(*) AS a0 LIMIT 50"));
    }
}
