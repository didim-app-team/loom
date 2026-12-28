use axum::body::Body;
use axum::http::{HeaderMap, Request, StatusCode};
use http_body_util::BodyExt;
use loom_backend::api::{self, AppState};
use loom_backend::domain::{Ontology, Tenant};
use loom_backend::graph::{MemoryGraph, MemoryHub, MemoryNode};
use loom_backend::persist::{OntologyRepo, SqliteStore, TenantRepo};
use serde_json::{json, Value};
use tower::ServiceExt;

async fn setup() -> (axum::Router, MemoryHub) {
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
    let ontology: Ontology = serde_json::from_value(json!({
        "ontology_version": "0.2.0",
        "entities": [
            {"name":"Person","id_keys":["ext_id"],"properties":[
                {"name":"ext_id","type":"string","required":true},
                {"name":"name","type":"string","required":true},
                {"name":"team","type":"string"}
            ]},
            {"name":"Org","id_keys":["code","no"],"properties":[
                {"name":"code","type":"string","required":true},
                {"name":"no","type":"int","required":true},
                {"name":"title","type":"string"}
            ]}
        ],
        "relationships": [{"name":"AT","from":"Person","to":"Org","properties":[]}]
    }))
    .unwrap();
    db.put_ontology("demo", &ontology, 1).await.unwrap();
    let graphs = MemoryHub::default();
    let app = api::router_with(AppState {
        store: db,
        graphs: graphs.clone(),
        events: loom_backend::events::EventBus::default(),
        skills_dir: std::path::PathBuf::from("../skills"),
    });
    let (status, _) = call(&app, "POST", "/api/tenants/demo/stores", json!({"id":"mem","kind":"memory"}), None).await;
    assert_eq!(status, StatusCode::CREATED);
    let (status, body) = call(
        &app,
        "PUT",
        "/api/tenants/demo/stores/mem/mapping",
        json!({"store_id":"mem","ontology_version":"0.2.0","entities":[
            {"name":"Person","store_label":"P","property_map":{"ext_id":"id","name":"name","team":"team"}},
            {"name":"Org","store_label":"O","property_map":{"code":"code","no":"no","title":"title"}}
        ]}),
        None,
    )
    .await;
    assert_eq!(status, StatusCode::OK, "{body}");
    let node = |label: &str, props: Value| MemoryNode { label: label.into(), props: props.as_object().unwrap().clone() };
    graphs.seed(
        "demo",
        "mem",
        MemoryGraph {
            nodes: vec![
                node("P", json!({"id":"p1","name":"Ada","team":"a"})),
                node("P", json!({"id":"p2","name":"Grace","team":"b"})),
                node("P", json!({"id":"p3","name":"Linus","team":"a"})),
                node("O", json!({"code":"kr","no":1,"title":"Acme"})),
                node("O", json!({"code":"kr","no":2,"title":"Beta"})),
                node("O", json!({"code":"us","no":1,"title":"Gamma"})),
            ],
            rels: vec![],
        },
    );
    (app, graphs)
}

async fn call(app: &axum::Router, method: &str, uri: &str, body: Value, rev: Option<i64>) -> (StatusCode, Value) {
    let mut req = Request::builder().method(method).uri(uri).header("content-type", "application/json");
    if let Some(rev) = rev {
        req = req.header("if-match", format!("\"{rev}\""));
    }
    let body = if body.is_null() { Body::empty() } else { Body::from(body.to_string()) };
    let res = app.clone().oneshot(req.body(body).unwrap()).await.unwrap();
    let status = res.status();
    let bytes = res.into_body().collect().await.unwrap().to_bytes();
    (status, serde_json::from_slice(&bytes).unwrap_or(Value::Null))
}

async fn search(app: &axum::Router, mut args: Value) -> (bool, Value) {
    args["tenant_id"] = json!("demo");
    let body = json!({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {
            "name": "search_entities", "arguments": args,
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
                .header("mcp-name", "search_entities")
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

fn pgvector(id: &str, url: &str, embedding: Value) -> Value {
    json!({"id":id,"kind":"pgvector","connection":{"url":url,"user":"postgres","secret":"loomtest123"},"namespace":"loom_test","embedding":embedding})
}

fn vector_mapping(id: &str) -> Value {
    json!({"store_id":id,"ontology_version":"0.2.0","entities":[
        {"name":"Person","store_label":"people","property_map":{"ext_id":"pid"}},
        {"name":"Org","store_label":"orgs","property_map":{"code":"c","no":"n"}}
    ]})
}

#[tokio::test]
async fn pgvector_config_and_mapping_rules() {
    let (app, _) = setup().await;
    let emb = json!({"url":"http://localhost:11434/v1","model":"m1"});
    let (status, body) = call(&app, "POST", "/api/tenants/demo/stores", pgvector("pg", "postgresql://127.0.0.1:1/db", emb), None).await;
    assert_eq!(status, StatusCode::CREATED, "{body}");
    assert_eq!(body["embedding"]["model"], "m1");

    let uri = "/api/tenants/demo/stores/pg/mapping";
    let mut typed = vector_mapping("pg");
    typed["vector"] = json!({"type_field":"kind"});
    let (status, body) = call(&app, "PUT", uri, typed, None).await;
    assert_eq!(status, StatusCode::BAD_REQUEST, "{body}");
    assert_eq!(body["issues"][0]["path"], "vector.type_field");

    let mut shared = vector_mapping("pg");
    shared["entities"][1]["store_label"] = json!("people");
    let (status, body) = call(&app, "PUT", uri, shared, None).await;
    assert_eq!(status, StatusCode::BAD_REQUEST, "{body}");
    assert_eq!(body["issues"][0]["path"], "entities[1].store_label");

    let mut ok = vector_mapping("pg");
    ok["vector"] = json!({"vector_name":"emb"});
    let (status, body) = call(&app, "PUT", uri, ok, None).await;
    assert_eq!(status, StatusCode::OK, "{body}");
    let (status, body) = call(&app, "GET", "/api/tenants/demo/stores/pg/ingest-spec", Value::Null, None).await;
    assert_eq!(status, StatusCode::OK, "{body}");
    assert_eq!(body["embedding_model"], "m1");
    assert_eq!(body["vector"], json!({"vector_name":"emb"}));

    let (status, body) = call(&app, "POST", "/api/tenants/demo/stores/pg/introspect", Value::Null, None).await;
    assert_eq!(status, StatusCode::BAD_GATEWAY, "{body}");
    let (err, body) = search(&app, json!({"type":"Person","query":"x"})).await;
    assert!(err);
    assert_eq!(body["error"], "store_unavailable");
}

async fn fake_embeddings() -> String {
    async fn embed(headers: HeaderMap, axum::Json(body): axum::Json<Value>) -> (StatusCode, axum::Json<Value>) {
        if headers.get("authorization").and_then(|v| v.to_str().ok()) != Some("Bearer ekey") || body["model"] != "fake" {
            return (StatusCode::UNAUTHORIZED, axum::Json(json!({})));
        }
        let v = match body["input"].as_str().unwrap_or("") {
            "x" => json!([1.0, 0.0, 0.0]),
            _ => json!([0.0, 1.0, 0.0]),
        };
        (StatusCode::OK, axum::Json(json!({"data":[{"embedding":v}]})))
    }
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    let app = axum::Router::new().route("/v1/embeddings", axum::routing::post(embed));
    tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    format!("http://{addr}/v1")
}

#[tokio::test]
async fn pgvector_introspect_and_search() {
    let Ok(url) = std::env::var("LOOM_TEST_PGVECTOR_URL") else {
        eprintln!("LOOM_TEST_PGVECTOR_URL not set; skipping");
        return;
    };
    use sqlx::{ConnectOptions, Executor};
    let opts: sqlx::postgres::PgConnectOptions = url.parse().unwrap();
    let mut db = opts.username("postgres").password("loomtest123").connect().await.unwrap();
    db.execute(
        "CREATE EXTENSION IF NOT EXISTS vector;
         DROP SCHEMA IF EXISTS loom_test CASCADE;
         CREATE SCHEMA loom_test;
         CREATE TABLE loom_test.people (pid text PRIMARY KEY, emb vector(3));
         INSERT INTO loom_test.people VALUES
           ('p1','[0,1,0]'), ('p2','[10,0,0]'), ('p3','[0.8,0.6,0]'), ('gone','[0.9,0.1,0]'), ('none',NULL);
         CREATE TABLE loom_test.orgs (c text, n int, emb halfvec(3), PRIMARY KEY (c, n));
         CREATE INDEX ON loom_test.orgs USING hnsw (emb halfvec_l2_ops);
         INSERT INTO loom_test.orgs VALUES ('kr',2,'[5,0,0]'), ('us',1,'[0.8,0.6,0]'), ('kr',1,'[0,1,0]');",
    )
    .await
    .unwrap();

    let (app, _) = setup().await;
    let emb = json!({"url":fake_embeddings().await,"model":"fake","secret":"ekey"});
    let (status, body) = call(&app, "POST", "/api/tenants/demo/stores", pgvector("pg", &url, emb), None).await;
    assert_eq!(status, StatusCode::CREATED, "{body}");

    let (status, schema) = call(&app, "POST", "/api/tenants/demo/stores/pg/introspect", Value::Null, None).await;
    assert_eq!(status, StatusCode::OK, "{schema}");
    let orgs = schema["labels"].as_array().unwrap().iter().find(|l| l["name"] == "orgs").unwrap();
    assert_eq!(orgs["key_candidates"], json!(["c", "n"]));
    assert!(orgs["properties"].as_array().unwrap().iter().any(|p| p["name"] == "n" && p["types"] == json!(["int"])));

    let (status, body) = call(&app, "PUT", "/api/tenants/demo/stores/pg/mapping", vector_mapping("pg"), None).await;
    assert_eq!(status, StatusCode::OK, "{body}");

    let names = |body: &Value, key: &str| -> Vec<String> {
        body["rows"].as_array().unwrap().iter().map(|r| r["n"][key].as_str().unwrap().to_string()).collect()
    };
    // 인덱스가 없으면 cosine
    let (err, body) = search(&app, json!({"type":"Person","query":"x"})).await;
    assert!(!err, "{body}");
    assert_eq!(names(&body, "name"), ["Grace", "Linus", "Ada"]);
    let (err, body) = search(&app, json!({"type":"Person","query":"x","filters":{"team":"a"},"limit":1})).await;
    assert!(!err, "{body}");
    assert_eq!(names(&body, "name"), ["Linus"]);
    // L2 인덱스를 따른다
    let (err, body) = search(&app, json!({"type":"Org","query":"x"})).await;
    assert!(!err, "{body}");
    assert_eq!(names(&body, "title"), ["Gamma", "Acme", "Beta"]);

    let mut named = vector_mapping("pg");
    named["vector"] = json!({"vector_name":"emb"});
    let (status, body) = call(&app, "PUT", "/api/tenants/demo/stores/pg/mapping", named.clone(), Some(1)).await;
    assert_eq!(status, StatusCode::OK, "{body}");
    let (err, body) = search(&app, json!({"type":"Org","query":"y","limit":1})).await;
    assert!(!err, "{body}");
    assert_eq!(names(&body, "title"), ["Acme"]);

    named["vector"] = json!({"vector_name":"pid"});
    call(&app, "PUT", "/api/tenants/demo/stores/pg/mapping", named, Some(2)).await;
    let (err, body) = search(&app, json!({"type":"Person","query":"x"})).await;
    assert!(err);
    assert_eq!(body["error"], "store_unavailable");
}
