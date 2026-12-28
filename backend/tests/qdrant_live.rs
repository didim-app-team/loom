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

async fn search(app: &axum::Router, args: Value) -> (bool, Value) {
    tool(app, "search_entities", args).await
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

fn qdrant(id: &str, url: &str, embedding: Value) -> Value {
    json!({"id":id,"kind":"qdrant","connection":{"url":url,"secret":"loomtest123"},"namespace":"loom_test","embedding":embedding})
}

fn vector_mapping(id: &str) -> Value {
    json!({"store_id":id,"ontology_version":"0.2.0","vector":{"type_field":"kind"},"entities":[
        {"name":"Person","store_label":"person","property_map":{"ext_id":"pid"}},
        {"name":"Org","store_label":"org","property_map":{"code":"c","no":"n"}}
    ]})
}

#[tokio::test]
async fn embedding_config_is_stored_and_edited() {
    let (app, _) = setup().await;
    let stores = "/api/tenants/demo/stores";
    let emb = json!({"url":"http://localhost:11434/v1","model":"m1","secret":"k"});
    let (status, body) = call(&app, "POST", stores, qdrant("vec", "http://localhost:6333", emb.clone()), None).await;
    assert_eq!(status, StatusCode::CREATED, "{body}");
    assert_eq!(body["embedding"], json!({"url":"http://localhost:11434/v1","model":"m1","secret_set":true}));

    let (status, body) = call(&app, "POST", stores, json!({"id":"m2","kind":"memory","embedding":emb}), None).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(body["issues"][0]["path"], "embedding");
    let bad = qdrant("v2", "http://localhost:6333", json!({"url":"http://h/v1","model":""}));
    let (status, body) = call(&app, "POST", stores, bad, None).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(body["issues"][0]["path"], "embedding.model");

    let conn = "/api/tenants/demo/stores/vec/connection";
    let base = json!({"connection":{"url":"http://localhost:6333"},"namespace":"loom_test"});
    let (status, body) = call(&app, "PUT", conn, base.clone(), Some(1)).await;
    assert_eq!(status, StatusCode::OK, "{body}");
    assert_eq!(body["embedding"]["model"], "m1");

    let mut next = base.clone();
    next["embedding"] = json!({"url":"http://other/v1","model":"m2"});
    let (status, body) = call(&app, "PUT", conn, next.clone(), Some(2)).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(body["issues"][0]["path"], "embedding.secret");

    next["embedding"] = json!({"url":"http://localhost:11434/v1","model":"m2"});
    let (status, body) = call(&app, "PUT", conn, next.clone(), Some(2)).await;
    assert_eq!(status, StatusCode::OK, "{body}");
    assert_eq!(body["embedding"], json!({"url":"http://localhost:11434/v1","model":"m2","secret_set":true}));

    next["embedding"] = Value::Null;
    let (status, body) = call(&app, "PUT", conn, next, Some(3)).await;
    assert_eq!(status, StatusCode::OK, "{body}");
    assert!(body.get("embedding").is_none());
    let (_, body) = call(&app, "GET", "/api/tenants/demo/stores/vec", Value::Null, None).await;
    assert!(body.get("embedding").is_none());
}

#[tokio::test]
async fn vector_mapping_rules_and_ingest_spec() {
    let (app, _) = setup().await;
    let stores = "/api/tenants/demo/stores";
    let emb = json!({"url":"http://localhost:11434/v1","model":"m1"});
    for id in ["vec", "vec2"] {
        call(&app, "POST", stores, qdrant(id, "http://localhost:6333", emb.clone()), None).await;
    }
    let uri = "/api/tenants/demo/stores/vec/mapping";

    let mut rel = vector_mapping("vec");
    rel["relationships"] = json!([{"name":"AT","store_type":"AT","property_map":{}}]);
    let (status, body) = call(&app, "PUT", uri, rel, None).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(body["issues"][0]["code"], "invalid_vector_mapping");

    let mut whole = vector_mapping("vec");
    whole["vector"] = json!({});
    let (status, body) = call(&app, "PUT", uri, whole, None).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(body["issues"][0]["path"], "vector.type_field");

    let (status, body) = call(&app, "PUT", uri, vector_mapping("vec"), None).await;
    assert_eq!(status, StatusCode::OK, "{body}");
    assert_eq!(body["vector"], json!({"type_field":"kind"}));

    let (status, body) = call(&app, "PUT", "/api/tenants/demo/stores/vec2/mapping", vector_mapping("vec2"), None).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(body["issues"][0]["path"], "entities[0].name");

    let (status, body) = call(&app, "GET", "/api/tenants/demo/stores/vec/ingest-spec", Value::Null, None).await;
    assert_eq!(status, StatusCode::OK, "{body}");
    assert_eq!(body["embedding_model"], "m1");
    assert_eq!(body["vector"], json!({"type_field":"kind"}));

    let mut graph = vector_mapping("mem");
    graph["entities"] = json!([]);
    let (status, body) = call(&app, "PUT", "/api/tenants/demo/stores/mem/mapping", graph, Some(1)).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(body["issues"][0]["path"], "vector");
}

#[tokio::test]
async fn query_without_usable_vector_store_fails() {
    let (app, _) = setup().await;
    let (err, body) = search(&app, json!({"type":"Person","query":"ada"})).await;
    assert!(err);
    assert_eq!(body["error"], "vector_search_unavailable");
    let (err, body) = search(&app, json!({"type":"Person","query":" "})).await;
    assert!(!err, "{body}");
    assert_eq!(body["rows"].as_array().unwrap().len(), 3);

    call(&app, "POST", "/api/tenants/demo/stores", qdrant("vec", "http://127.0.0.1:1", Value::Null), None).await;
    call(&app, "PUT", "/api/tenants/demo/stores/vec/mapping", vector_mapping("vec"), None).await;
    let (err, body) = search(&app, json!({"type":"Person","query":"ada"})).await;
    assert!(err);
    assert_eq!(body["error"], "vector_search_unavailable");
    let (err, body) = search(&app, json!({"type":"Person","query":"ada","filters":{"nope":1}})).await;
    assert!(err);
    assert_eq!(body["error"], "ontology_guard_rejected");

    let (status, body) = call(&app, "POST", "/api/tenants/demo/stores/vec/introspect", Value::Null, None).await;
    assert_eq!(status, StatusCode::BAD_GATEWAY, "{body}");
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
async fn qdrant_introspect_and_search() {
    let Ok(url) = std::env::var("LOOM_TEST_QDRANT_URL") else {
        eprintln!("LOOM_TEST_QDRANT_URL not set; skipping");
        return;
    };
    let http = reqwest::Client::new();
    let put = |path: &str, body: Value| {
        http.put(format!("{url}{path}")).header("api-key", "loomtest123").json(&body).send()
    };
    http.delete(format!("{url}/collections/loom_test")).header("api-key", "loomtest123").send().await.unwrap();
    put("/collections/loom_test", json!({"vectors":{"text":{"size":3,"distance":"Cosine"}}}))
        .await
        .unwrap()
        .error_for_status()
        .unwrap();
    let point = |id: i64, v: [f64; 3], payload: Value| json!({"id":id,"vector":{"text":v},"payload":payload});
    put(
        "/collections/loom_test/points?wait=true",
        json!({"points":[
            point(1, [0.0, 1.0, 0.0], json!({"kind":"person","pid":"p1"})),
            point(2, [1.0, 0.0, 0.0], json!({"kind":"person","pid":"p2"})),
            point(3, [0.8, 0.6, 0.0], json!({"kind":"person","pid":"p3"})),
            point(4, [0.9, 0.1, 0.0], json!({"kind":"person","pid":"gone"})),
            point(5, [1.0, 0.0, 0.0], json!({"kind":"org","c":"kr","n":2})),
            point(6, [0.0, 1.0, 0.0], json!({"kind":"org","c":"us","n":1}))
        ]}),
    )
    .await
    .unwrap()
    .error_for_status()
    .unwrap();

    let (app, _) = setup().await;
    let emb = json!({"url":fake_embeddings().await,"model":"fake","secret":"ekey"});
    let (status, body) = call(&app, "POST", "/api/tenants/demo/stores", qdrant("vec", &url, emb), None).await;
    assert_eq!(status, StatusCode::CREATED, "{body}");

    let introspect = "/api/tenants/demo/stores/vec/introspect";
    let (status, schema) = call(&app, "POST", introspect, Value::Null, None).await;
    assert_eq!(status, StatusCode::OK, "{schema}");
    assert_eq!(schema["labels"][0]["name"], "loom_test");

    let mut mapping = vector_mapping("vec");
    mapping["vector"]["vector_name"] = json!("text");
    let (status, body) = call(&app, "PUT", "/api/tenants/demo/stores/vec/mapping", mapping, None).await;
    assert_eq!(status, StatusCode::OK, "{body}");
    let (_, schema) = call(&app, "POST", introspect, Value::Null, None).await;
    let org = schema["labels"].as_array().unwrap().iter().find(|l| l["name"] == "org").unwrap();
    assert!(org["properties"].as_array().unwrap().iter().any(|p| p["name"] == "n" && p["types"] == json!(["int"])));

    let names = |body: &Value, key: &str| -> Vec<String> {
        body["rows"].as_array().unwrap().iter().map(|r| r["n"][key].as_str().unwrap().to_string()).collect()
    };
    let (err, body) = search(&app, json!({"type":"Person","query":"x"})).await;
    assert!(!err, "{body}");
    assert_eq!(names(&body, "name"), ["Grace", "Linus", "Ada"]);

    let (err, body) = search(&app, json!({"type":"Person","query":"x","filters":{"team":"a"},"limit":1})).await;
    assert!(!err, "{body}");
    assert_eq!(names(&body, "name"), ["Linus"]);

    let (err, body) = search(&app, json!({"type":"Org","query":"x"})).await;
    assert!(!err, "{body}");
    assert_eq!(names(&body, "title"), ["Beta", "Gamma"]);

    let (err, body) = search(&app, json!({"type":"Org","query":"y","limit":1})).await;
    assert!(!err, "{body}");
    assert_eq!(names(&body, "title"), ["Gamma"]);
}

#[tokio::test]
async fn tool_arguments_and_vector_search_flag() {
    let (app, _) = setup().await;
    for args in [
        json!({"type":"Person","filter":{"team":"a"}}),
        json!({"type":"Person","limit":"1"}),
        json!({"type":"Person","filters":"team"}),
        json!({"type":"Person","query":1}),
        json!({"type":"Person","filters":{"team":1}}),
        json!({"type":"Org","filters":{"no":"1"}}),
    ] {
        let (err, body) = search(&app, args.clone()).await;
        assert!(err, "{args}: {body}");
        assert_eq!(body["error"], "invalid_argument", "{args}");
    }
    let (err, body) = tool(&app, "run_cypher", json!({"query":"MATCH (p:Person) RETURN p","params":"x"})).await;
    assert!(err);
    assert_eq!(body["error"], "invalid_argument");
    let (err, body) = search(&app, json!({"type":"Org","filters":{"no":1},"query":null,"limit":null})).await;
    assert!(!err, "{body}");

    let emb = json!({"url":"http://localhost:11434/v1","model":"m1"});
    call(&app, "POST", "/api/tenants/demo/stores", qdrant("vec", "http://localhost:6333", emb), None).await;
    let mut mapping = vector_mapping("vec");
    mapping["entities"].as_array_mut().unwrap().truncate(1);
    let (status, body) = call(&app, "PUT", "/api/tenants/demo/stores/vec/mapping", mapping, None).await;
    assert_eq!(status, StatusCode::OK, "{body}");
    let (_, body) = tool(&app, "list_entity_types", json!({})).await;
    assert_eq!(body["items"][0]["vector_search"], true);
    assert_eq!(body["items"][1]["vector_search"], false);
}
