use axum::body::Body;
use axum::http::{Request, StatusCode};
use http_body_util::BodyExt;
use loom_backend::api::{self, AppState};
use loom_backend::domain::{Mapping, Ontology, Store, StoreConnection, Tenant};
use loom_backend::graph::{MemoryGraph, MemoryHub, MemoryNode};
use loom_backend::persist::{MappingRepo, OntologyRepo, SqliteStore, StoreRepo, TenantRepo};
use serde_json::{json, Value};
use tower::ServiceExt;

fn ontology() -> Ontology {
    serde_json::from_value(json!({
        "ontology_version": "0.2.0",
        "entities": [
            {"name":"Person","id_keys":["ext_id"],"properties":[
                {"name":"ext_id","type":"string","required":true},
                {"name":"name","type":"string"},
                {"name":"age","type":"int"},
                {"name":"born","type":"date"},
                {"name":"seen","type":"datetime"},
                {"name":"email","type":"string"}
            ]},
            {"name":"Organization","id_keys":["ext_id"],"properties":[
                {"name":"ext_id","type":"string","required":true},
                {"name":"name","type":"string"}
            ]}
        ],
        "relationships": [
            {"name":"WORKS_AT","from":"Person","to":"Organization","properties":[{"name":"since","type":"int"}]},
            {"name":"KNOWS","from":"Person","to":"Person","properties":[]}
        ]
    }))
    .unwrap()
}

fn neo_mapping(store: &str, kind: &str) -> Mapping {
    let (name, cid) = match kind {
        "puppygraph" => ("full_name", "id()"),
        "hydradb" => ("full_name", "cid"),
        _ => ("full name", "cid"),
    };
    serde_json::from_value(json!({
        "store_id": store,
        "ontology_version": "0.2.0",
        "entities": [
            {"name":"Person","store_label":"Employee","property_map":{"ext_id":"emp_id","name":name,"age":"age","born":"born","seen":"seen"}},
            {"name":"Organization","store_label":"Company","property_map":{"ext_id":cid,"name":"title"}}
        ],
        "relationships": [
            {"name":"WORKS_AT","store_type":"EMPLOYED_BY","property_map":{"since":"from_year"}},
            {"name":"KNOWS","store_type":"FRIEND","property_map":{}}
        ]
    }))
    .unwrap()
}

async fn setup(url: &str, secret: &str) -> (axum::Router, SqliteStore, MemoryHub) {
    setup_kind("neo4j", url, secret).await
}

async fn setup_kind(kind: &str, url: &str, secret: &str) -> (axum::Router, SqliteStore, MemoryHub) {
    let db = SqliteStore::connect("sqlite::memory:")
        .await
        .unwrap()
        .with_secret_key(&"ab".repeat(32))
        .unwrap();
    db.insert_tenant(
        &Tenant { id: "demo".into(), name: "Demo".into(), ontology_version: "0.1.0".into(), revision: 1 },
        &Ontology::empty(),
    )
    .await
    .unwrap();
    db.put_ontology("demo", &ontology(), 1).await.unwrap();
    db.insert_store_with_secret(
        &Store {
            id: "neo".into(),
            tenant_id: "demo".into(),
            kind: kind.into(),
            ontology_version: "0.2.0".into(),
            connection: Some(StoreConnection { url: url.into(), user: (kind != "hydradb").then(|| kind.into()), secret_set: true }),
            namespace: None,
            embedding: None,
            revision: 1,
        },
        Some(secret),
    )
    .await
    .unwrap();
    db.put_mapping("demo", &neo_mapping("neo", kind), None).await.unwrap();
    let graphs = MemoryHub::default();
    let app = api::router_with(AppState {
        store: db.clone(),
        graphs: graphs.clone(),
        events: loom_backend::events::EventBus::default(),
        skills_dir: std::path::PathBuf::from("../skills"),
    });
    (app, db, graphs)
}

async fn introspect(app: &axum::Router) -> (StatusCode, Value) {
    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/tenants/demo/stores/neo/introspect")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    let status = res.status();
    let bytes = res.into_body().collect().await.unwrap().to_bytes();
    (status, serde_json::from_slice(&bytes).unwrap())
}

async fn tool(app: &axum::Router, name: &str, mut args: Value) -> (bool, Value) {
    args["tenant_id"] = json!("demo");
    let body = json!({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {
            "name": name, "arguments": args,
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientInfo": { "name": "test", "version": "1.0" },
                "io.modelcontextprotocol/clientCapabilities": {}
            }
        }
    });
    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/mcp")
                .header("content-type", "application/json")
                .header("accept", "application/json, text/event-stream")
                .header("mcp-protocol-version", "2026-07-28")
                .header("mcp-method", "tools/call")
                .header("mcp-name", name)
                .header("host", "127.0.0.1")
                .body(Body::from(body.to_string()))
                .unwrap(),
        )
        .await
        .unwrap();
    let bytes = res.into_body().collect().await.unwrap().to_bytes();
    let text = String::from_utf8_lossy(&bytes);
    let payload = text.lines().find_map(|l| l.strip_prefix("data: ")).unwrap_or(&text);
    let rpc: Value = serde_json::from_str(payload).unwrap_or_else(|_| panic!("{text}"));
    let result = &rpc["result"];
    let content = result["content"][0]["text"].as_str().unwrap_or_else(|| panic!("{rpc}"));
    (result["isError"].as_bool().unwrap_or(false), serde_json::from_str(content).unwrap())
}

async fn cypher(app: &axum::Router, query: &str, params: Value) -> Vec<Value> {
    let (err, body) = tool(app, "run_cypher", json!({"query": query, "params": params})).await;
    assert!(!err, "{query}: {body}");
    body["rows"].as_array().unwrap().clone()
}

#[tokio::test]
async fn unreachable_neo4j_is_store_unavailable() {
    let (app, _, _) = setup("bolt://127.0.0.1:1", "pw").await;
    let (status, body) = introspect(&app).await;
    assert_eq!(status, StatusCode::BAD_GATEWAY, "{body}");
    assert_eq!(body["error"], "store_unavailable");
    let (err, body) = tool(&app, "run_cypher", json!({"query": "MATCH (p:Person) RETURN p.name"})).await;
    assert!(err);
    assert_eq!(body["error"], "store_unavailable");

    let (app, _, _) = setup_kind("hydradb", "bolt://127.0.0.1:1", "pw").await;
    let (status, body) = introspect(&app).await;
    assert_eq!(status, StatusCode::BAD_GATEWAY, "{body}");
    assert_eq!(body["error"], "store_unavailable");
}

#[tokio::test]
async fn neo4j_introspect_and_query() {
    live_case("neo4j").await;
}

#[tokio::test]
async fn memgraph_introspect_and_query() {
    live_case("memgraph").await;
}

#[tokio::test]
async fn puppygraph_introspect_and_query() {
    live_case("puppygraph").await;
}

#[tokio::test]
async fn hydradb_introspect_and_query() {
    live_case("hydradb").await;
}

fn hydra_run(url: &str, secret: &str, queries: Vec<(&str, Vec<std::collections::HashMap<String, neo4j::ValueSend>>)>) {
    use neo4j::driver::{auth::AuthToken, Driver, DriverConfig};
    use std::collections::HashMap;
    let auth = std::sync::Arc::new(AuthToken::new_basic_auth("neo4j", secret));
    let driver = Driver::new(url.parse().unwrap(), DriverConfig::new().with_auth(auth));
    let mut session = driver.session(neo4j::session::SessionConfig::new());
    for (q, rows) in queries {
        let mut params = HashMap::new();
        if !rows.is_empty() {
            params.insert("rows".to_string(), neo4j::ValueSend::from(rows));
        }
        session.auto_commit(q).with_parameters(params).run().unwrap_or_else(|e| panic!("{q}: {e}"));
    }
}

fn hydra_bulk(url: &str, secret: &str, query: &str) {
    let ids: Vec<i64> = (100..10_101).collect();
    let queries = ids
        .chunks(1000)
        .map(|chunk| {
            let rows = chunk
                .iter()
                .map(|i| neo4j::value_map!({"id": *i, "cid": i.to_string(), "title": "bulk"}))
                .collect();
            (query, rows)
        })
        .collect();
    hydra_run(url, secret, queries);
}

async fn live_case(kind: &str) {
    let prefix = format!("LOOM_TEST_{}", kind.to_uppercase());
    let Ok(url) = std::env::var(format!("{prefix}_URL")) else {
        eprintln!("{prefix}_URL not set; skipping");
        return;
    };
    let secret = std::env::var(format!("{prefix}_SECRET")).unwrap_or_else(|_| match kind {
        "puppygraph" => "puppygraph123",
        "hydradb" => "local-development-token-32-bytes",
        _ => "loomtest123",
    }
    .into());
    let config = neo4rs::ConfigBuilder::default()
        .uri(url.as_str())
        .user(kind)
        .password(secret.as_str())
        .build()
        .unwrap();
    let graph = neo4rs::Graph::connect(config).unwrap();
    let constraint = if kind == "memgraph" {
        "CREATE CONSTRAINT ON (e:Employee) ASSERT e.emp_id IS UNIQUE"
    } else {
        "CREATE CONSTRAINT emp_id IF NOT EXISTS FOR (e:Employee) REQUIRE e.emp_id IS UNIQUE"
    };
    let seed = [
        "MATCH (n) DETACH DELETE n",
        constraint,
        "CREATE (a:Employee {emp_id:'p1', `full name`:'Ada', age:36, born:date('1815-12-10'), seen:datetime('2024-01-02T03:04:05Z'), hidden:'x'}),
                (g:Employee {emp_id:'p2', `full name`:'Grace', age:45}),
                (l:Employee {emp_id:'p3', `full name`:'Linus', age:9}),
                (c:Company {cid:'o1', title:'Acme'}),
                (a)-[:EMPLOYED_BY {from_year:1843}]->(c),
                (a)-[:FRIEND]->(g), (g)-[:FRIEND]->(l)",
    ];
    if kind == "hydradb" {
        let seed = [
            "MATCH (n:Employee) DETACH DELETE n",
            "MATCH (n:Company) DETACH DELETE n",
            "CREATE (:Employee {id:1, emp_id:'p1', full_name:'Ada', age:36, born:date('1815-12-10'), seen:'2024-01-02T03:04:05Z', hidden:'x'})",
            "CREATE (:Employee {id:2, emp_id:'p2', full_name:'Grace', age:45})",
            "CREATE (:Employee {id:3, emp_id:'p3', full_name:'Linus', age:9})",
            "CREATE (:Company {id:10, cid:'o1', title:'Acme'})",
            "MERGE ({id:1})-[:EMPLOYED_BY {from_year:1843}]->({id:10})",
            "MERGE ({id:1})-[:FRIEND]->({id:2})",
            "MERGE ({id:2})-[:FRIEND]->({id:3})",
        ];
        hydra_run(&url, &secret, seed.into_iter().map(|q| (q, vec![])).collect());
    } else if kind != "puppygraph" {
        for q in seed {
            graph.run(neo4rs::query(q)).await.unwrap();
        }
    }

    let (app, db, graphs) = setup_kind(kind, &url, &secret).await;

    let (status, schema) = introspect(&app).await;
    assert_eq!(status, StatusCode::OK, "{schema}");
    let emp = schema["labels"].as_array().unwrap().iter().find(|l| l["name"] == "Employee").unwrap();
    assert_eq!(emp["key_candidates"], match kind {
        "puppygraph" => json!(["id()"]),
        "hydradb" => json!(["id"]),
        _ => json!(["emp_id"]),
    });
    let born = emp["properties"].as_array().unwrap().iter().find(|p| p["name"] == "born").unwrap();
    assert_eq!(born["types"], json!(["date"]));
    let rel = schema["relationship_types"].as_array().unwrap().iter().find(|r| r["name"] == "EMPLOYED_BY").unwrap();
    assert_eq!(rel["from_labels"], json!(["Employee"]));
    assert_eq!(rel["to_labels"], json!(["Company"]));

    let (err, body) = tool(&app, "search_entities", json!({"type":"Person","filters":{"name":"Ada"}})).await;
    assert!(!err, "{body}");
    assert_eq!(body["rows"][0]["n"], json!({"ext_id":"p1","name":"Ada","age":36,"born":"1815-12-10","seen":"2024-01-02T03:04:05Z"}));

    let rows = cypher(&app, "MATCH (p:Person)-[r:WORKS_AT]->(o:Organization) RETURN p.name, r.since, o.name", json!({})).await;
    assert_eq!(rows, vec![json!({"p.name":"Ada","r.since":1843,"o.name":"Acme"})]);

    let rows = cypher(&app, "MATCH (o:Organization)<-[:WORKS_AT]-(p:Person) RETURN p.name", json!({})).await;
    assert_eq!(rows[0]["p.name"], "Ada");

    let rows = cypher(&app, "MATCH (p:Person) WHERE p.age > $min RETURN p.name ORDER BY p.age DESC", json!({"min":10})).await;
    assert_eq!(rows, vec![json!({"p.name":"Grace"}), json!({"p.name":"Ada"})]);

    let rows = cypher(&app, "MATCH (p:Person) RETURN p.age ORDER BY p.age", json!({})).await;
    assert_eq!(rows[0]["p.age"], 9);

    let rows = cypher(&app, "MATCH (p:Person) WHERE p.born < '1900-01-01' RETURN p.name", json!({})).await;
    assert_eq!(rows, vec![json!({"p.name":"Ada"})]);

    let rows = cypher(&app, "MATCH (p:Person) WHERE p.seen = '2024-01-02T12:04:05+09:00' RETURN p.name", json!({})).await;
    assert_eq!(rows, vec![json!({"p.name":"Ada"})]);

    let rows = cypher(&app, "MATCH (p:Person) RETURN count(*)", json!({})).await;
    assert_eq!(rows, vec![json!({"count":3})]);
    let rows = cypher(&app, "MATCH (p:Person) RETURN count(p.born)", json!({})).await;
    assert_eq!(rows, vec![json!({"count":1})]);

    for (query, want) in [
        ("MATCH (p:Person) WHERE p.name CONTAINS 'ra' RETURN p.name", json!([{"p.name":"Grace"}])),
        ("MATCH (p:Person) WHERE p.name STARTS WITH 'A' RETURN p.name", json!([{"p.name":"Ada"}])),
        ("MATCH (p:Person) WHERE p.name ENDS WITH 'us' RETURN p.name", json!([{"p.name":"Linus"}])),
        ("MATCH (p:Person) WHERE p.age IN [9, 45] RETURN p.name ORDER BY p.age", json!([{"p.name":"Linus"},{"p.name":"Grace"}])),
        ("MATCH (p:Person) WHERE p.name IN $names RETURN p.name", json!([{"p.name":"Ada"}])),
        ("MATCH (p:Person) WHERE p.born IS NULL RETURN count(p)", json!([{"count":2}])),
        ("MATCH (p:Person) WHERE p.born IS NOT NULL RETURN p.name", json!([{"p.name":"Ada"}])),
        ("MATCH (p:Person) RETURN p.name AS who ORDER BY who DESC LIMIT 2", json!([{"who":"Linus"},{"who":"Grace"}])),
        ("MATCH (p:Person) RETURN p.name ORDER BY p.born LIMIT 1", json!([{"p.name":"Ada"}])),
        ("MATCH (p:Person)-[r:WORKS_AT]->(o:Organization) RETURN p.name ORDER BY r.since DESC", json!([{"p.name":"Ada"}])),
        ("MATCH (p:Person) RETURN max(p.born) AS b, sum(p.age) AS s", json!([{"b":"1815-12-10","s":90}])),
        ("MATCH (p:Person) WHERE p.born = '1815-12-10' RETURN count(p)", json!([{"count":1}])),
        ("MATCH (p:Person) WHERE '1900-01-01' > p.born RETURN count(p)", json!([{"count":1}])),
        ("MATCH (p:Person {born: '1815-12-10'}) RETURN count(p)", json!([{"count":1}])),
        ("MATCH (p:Person) WHERE p.born IN ['1815-12-10', '1900-01-01'] RETURN count(p)", json!([{"count":1}])),
        ("MATCH (p:Person) WHERE p.born <> '1815-12-10' RETURN count(p)", json!([{"count":2}])),
        ("MATCH (p:Person) WHERE p.born <> '1900-01-01' RETURN count(p)", json!([{"count":3}])),
        ("MATCH (p:Person) WHERE NOT p.born > '1900-01-01' RETURN count(p)", json!([{"count":3}])),
        ("MATCH (p:Person) WHERE NOT p.born IN ['1815-12-10'] RETURN count(p)", json!([{"count":2}])),
        ("MATCH (p:Person) WHERE p.age <> 9 RETURN count(p)", json!([{"count":2}])),
        ("MATCH (p:Person) WHERE NOT p.name CONTAINS 'a' RETURN p.name", json!([{"p.name":"Linus"}])),
        ("MATCH (p:Person) WHERE NOT (p.age > 10 AND p.born IS NULL) RETURN count(p)", json!([{"count":2}])),
        ("MATCH (p:Person) WHERE p.age = 9 OR (p.age = 45 AND p.name = 'Grace') RETURN count(p)", json!([{"count":2}])),
        ("MATCH (p:Person) WHERE NOT p.born IS NULL RETURN count(p)", json!([{"count":1}])),
        ("MATCH (p:Person) RETURN avg(p.age) AS a, min(p.name) AS m, count(DISTINCT p) AS d, count(p.born) AS b",
         json!([{"a":30.0,"m":"Ada","d":3,"b":1}])),
        ("MATCH (p:Person) WHERE p.age > 100 RETURN sum(p.age) AS s, avg(p.age) AS a, max(p.age) AS m, count(*) AS n",
         json!([{"s":0,"a":null,"m":null,"n":0}])),
        ("MATCH (p:Person) RETURN p.born AS b, count(*) AS n, max(p.age) AS m ORDER BY n DESC",
         json!([{"b":null,"n":2,"m":45},{"b":"1815-12-10","n":1,"m":36}])),
        ("MATCH (p:Person)-[:KNOWS*1..2]->(q:Person) RETURN count(q) AS n, count(DISTINCT q) AS d", json!([{"n":3,"d":2}])),
        ("MATCH (p:Person)-[r:WORKS_AT]->(o:Organization) RETURN o.name, sum(r.since) AS s", json!([{"o.name":"Acme","s":1843}])),
    ] {
        let rows = cypher(&app, query, json!({"names":["Ada"]})).await;
        assert_eq!(json!(rows), want, "{query}");
    }

    let rows = cypher(&app, "MATCH (p:Person) RETURN p.name SKIP 1 LIMIT 1", json!({})).await;
    assert_eq!(rows.len(), 1);

    let rows = cypher(&app, "UNWIND $ids AS id MATCH (p:Person) WHERE p.ext_id = id RETURN p.name", json!({"ids":["p1","p3"]})).await;
    assert_eq!(rows.len(), 2);

    let rows = cypher(&app, "MATCH (p:Person) OPTIONAL MATCH (p:Person)-[:WORKS_AT]->(o:Organization) RETURN p.name, o.name", json!({})).await;
    assert_eq!(rows.len(), 3);
    assert!(rows.iter().any(|r| r["p.name"] == "Grace" && r["o.name"].is_null()));
    assert!(rows.iter().any(|r| r["p.name"] == "Ada" && r["o.name"] == "Acme"));

    let rows = cypher(&app, "MATCH (p:Person {ext_id:'p1'})-[k:KNOWS*1..2]->(q:Person) RETURN q.name, k", json!({})).await;
    assert_eq!(rows.len(), 2);
    assert!(rows.iter().any(|r| r["q.name"] == "Linus" && r["k"].as_array().unwrap().len() == 2));

    let rows = cypher(&app, "UNWIND $ages AS a MATCH (p:Person) WHERE p.age > a RETURN p.name", json!({"ages":[40, 30]})).await;
    assert_eq!(rows.len(), 3);
    let rows = cypher(&app, "UNWIND $ids AS id MATCH (p:Person) WHERE p.ext_id = id RETURN p.name", json!({"ids":["p1","p1"]})).await;
    assert_eq!(rows.len(), 2);

    let rows = cypher(&app, "MATCH (o:Organization) WHERE o.ext_id = 'o1' RETURN o.ext_id", json!({})).await;
    assert_eq!(rows, vec![json!({"o.ext_id":"o1"})]);
    let rows = cypher(&app, "MATCH (o:Organization) MATCH (p:Person)-[:WORKS_AT]->(o:Organization) RETURN p.name", json!({})).await;
    assert_eq!(rows, vec![json!({"p.name":"Ada"})]);
    let rows = cypher(&app, "MATCH (p:Person) MATCH (o:Organization) MATCH (p:Person)-[:WORKS_AT]->(o:Organization) RETURN p.name", json!({})).await;
    assert_eq!(rows, vec![json!({"p.name":"Ada"})]);

    // 중간 행 상한보다 큰 그래프에서도 LIMIT·count는 DB로 내려간다
    if kind != "puppygraph" {
        if kind == "hydradb" {
            hydra_bulk(&url, &secret, "UNWIND $rows AS row MERGE (n {id: row.id}) SET n:Company, n.cid = row.cid, n.title = row.title");
        } else {
            graph
                .run(neo4rs::query("UNWIND range(1, 10001) AS i CREATE (:Company {cid: toString(i), title: 'bulk'})"))
                .await
                .unwrap();
        }
        let rows = cypher(&app, "MATCH (o:Organization) RETURN o.name LIMIT 5", json!({})).await;
        assert_eq!(rows.len(), 5);
        let rows = cypher(&app, "MATCH (o:Organization) WHERE o.name = 'bulk' RETURN count(o)", json!({})).await;
        assert_eq!(rows, vec![json!({"count":10001})]);
        let (err, body) = tool(&app, "run_cypher", json!({"query": "MATCH (o:Organization) RETURN DISTINCT o.name"})).await;
        assert!(err);
        assert_eq!(body["error"], "intermediate_limit_exceeded");
        for query in [
            "MATCH (o:Organization) WHERE o.name <> o.ext_id RETURN o.name",
            "MATCH (o:Organization) WHERE o.name = 'Acme' OR o.name = o.ext_id RETURN count(o)",
            "MATCH (o:Organization) RETURN o.ext_id, count(o)",
        ] {
            let (err, body) = tool(&app, "run_cypher", json!({"query": query})).await;
            assert!(err, "{query}: {body}");
            assert_eq!(body["error"], "intermediate_limit_exceeded");
        }
        for (query, want) in [
            ("MATCH (o:Organization) WHERE o.name CONTAINS 'ul' RETURN count(o)", json!([{"count":10001}])),
            ("MATCH (o:Organization) WHERE o.name IN ['Acme'] RETURN o.name", json!([{"o.name":"Acme"}])),
            ("MATCH (o:Organization) WHERE o.name IS NOT NULL RETURN count(o)", json!([{"count":10002}])),
            ("MATCH (o:Organization) RETURN o.name ORDER BY o.name LIMIT 1", json!([{"o.name":"Acme"}])),
            ("MATCH (o:Organization) RETURN o.name AS n ORDER BY n DESC LIMIT 1", json!([{"n":"bulk"}])),
            ("MATCH (o:Organization) WHERE o.name <> 'bulk' RETURN o.name", json!([{"o.name":"Acme"}])),
            ("MATCH (o:Organization) WHERE NOT o.name = 'bulk' RETURN count(o)", json!([{"count":1}])),
            ("MATCH (o:Organization) WHERE o.name = 'Acme' OR o.name = 'none' RETURN count(o)", json!([{"count":1}])),
            ("MATCH (o:Organization) RETURN o.name, count(o) AS n ORDER BY n DESC",
             json!([{"o.name":"bulk","n":10001},{"o.name":"Acme","n":1}])),
            ("MATCH (o:Organization) RETURN count(DISTINCT o.name) AS d, max(o.name) AS m", json!([{"d":2,"m":"bulk"}])),
        ] {
            let rows = cypher(&app, query, json!({})).await;
            assert_eq!(json!(rows), want, "{query}");
        }
        if kind == "hydradb" {
            hydra_run(&url, &secret, vec![("MATCH (n:Company {title:'bulk'}) SET n:Employee, n.born = date('2000-01-01'), n.age = 1", vec![])]);
        } else {
            graph.run(neo4rs::query("MATCH (n:Company {title:'bulk'}) SET n:Employee, n.born = date('2000-01-01'), n.age = 1")).await.unwrap();
        }
        for (query, want) in [
            ("MATCH (p:Person) WHERE p.born < '1900-01-01' RETURN p.name", json!([{"p.name":"Ada"}])),
            ("MATCH (p:Person) WHERE p.born >= '2000-01-01' RETURN count(p)", json!([{"count":10001}])),
            ("MATCH (p:Person) RETURN sum(p.age) AS s, max(p.born) AS b", json!([{"s":10091,"b":"2000-01-01"}])),
        ] {
            let rows = cypher(&app, query, json!({})).await;
            assert_eq!(json!(rows), want, "{query}");
        }
        if kind == "hydradb" {
            hydra_bulk(&url, &secret, "UNWIND $rows AS row MATCH (n {id: row.id}) DETACH DELETE n");
        } else {
            graph.run(neo4rs::query("MATCH (c:Company {title:'bulk'}) DELETE c")).await.unwrap();
        }
    }

    // 교차 스토어: memory 스토어의 Person에서 neo4j 관계로 bind join
    let mut split = neo_mapping("neo", kind);
    split.entities[0].property_map.retain(|k, _| k == "ext_id");
    db.delete_mapping("demo", "neo").await.unwrap();
    db.put_mapping("demo", &split, None).await.unwrap();
    db.insert_store(&Store {
        id: "mem".into(),
        tenant_id: "demo".into(),
        kind: "memory".into(),
        ontology_version: "0.2.0".into(),
        connection: None,
        namespace: None,
        embedding: None,
        revision: 1,
    })
    .await
    .unwrap();
    let mem: Mapping = serde_json::from_value(json!({
        "store_id":"mem","ontology_version":"0.2.0",
        "entities":[{"name":"Person","store_label":"P","property_map":{"ext_id":"id"}}],
        "relationships":[]
    }))
    .unwrap();
    db.put_mapping("demo", &mem, None).await.unwrap();
    graphs.seed(
        "demo",
        "mem",
        MemoryGraph {
            nodes: vec![MemoryNode { label: "P".into(), props: json!({"id":"p9"}).as_object().unwrap().clone() }],
            rels: vec![],
        },
    );
    let rows = cypher(&app, "MATCH (p:Person) OPTIONAL MATCH (p:Person)-[:WORKS_AT]->(o:Organization) RETURN p.ext_id, o.name", json!({})).await;
    assert_eq!(rows.len(), 4);
    assert!(rows.iter().any(|r| r["p.ext_id"] == "p9" && r["o.name"].is_null()));
    assert!(rows.iter().any(|r| r["p.ext_id"] == "p1" && r["o.name"] == "Acme"));

    let (bad, _, _) = setup_kind(kind, &url, "wrong").await;
    let (status, body) = introspect(&bad).await;
    assert_eq!(status, StatusCode::BAD_GATEWAY, "{body}");
}
