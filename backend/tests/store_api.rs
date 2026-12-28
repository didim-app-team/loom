use axum::body::Body;
use axum::http::{Request, StatusCode};
use http_body_util::BodyExt;
use loom_backend::api::{self, AppState};
use loom_backend::graph::{MemoryGraph, MemoryHub, MemoryNode};
use loom_backend::persist::SqliteStore;
use serde_json::{json, Value};
use tower::ServiceExt;

async fn setup() -> (axum::Router, MemoryHub) {
    let store = SqliteStore::connect("sqlite::memory:")
        .await
        .unwrap()
        .with_secret_key(&"ab".repeat(32))
        .unwrap();
    let graphs = MemoryHub::default();
    let app = api::router_with(AppState {
        store,
        graphs: graphs.clone(),
        events: loom_backend::events::EventBus::default(),
        skills_dir: std::path::PathBuf::from("../skills"),
    });
    (app, graphs)
}

async fn json_of(res: axum::http::Response<Body>) -> (StatusCode, Value) {
    let status = res.status();
    let bytes = res.into_body().collect().await.unwrap().to_bytes();
    let value = if bytes.is_empty() {
        Value::Null
    } else {
        serde_json::from_slice(&bytes).unwrap()
    };
    (status, value)
}

async fn create_tenant(app: &axum::Router) {
    app.clone()
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/tenants")
                .header("content-type", "application/json")
                .body(Body::from(r#"{"id":"demo","name":"Demo"}"#))
                .unwrap(),
        )
        .await
        .unwrap();
}

#[tokio::test]
async fn register_two_memory_stores_and_introspect() {
    let (app, graphs) = setup().await;
    create_tenant(&app).await;

    for id in ["store_a", "store_b"] {
        let res = app
            .clone()
            .oneshot(
                Request::builder()
                    .method("POST")
                    .uri("/api/tenants/demo/stores")
                    .header("content-type", "application/json")
                    .body(Body::from(format!(r#"{{"id":"{id}","kind":"memory"}}"#)))
                    .unwrap(),
            )
            .await
            .unwrap();
        let (status, body) = json_of(res).await;
        assert_eq!(status, StatusCode::CREATED);
        assert_eq!(body["ontology_version"], "0.1.0");
    }

    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/api/tenants/demo/stores")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    let (_, body) = json_of(res).await;
    assert_eq!(body["items"].as_array().unwrap().len(), 2);

    let mut props = serde_json::Map::new();
    props.insert("ext_id".into(), json!("p1"));
    graphs.seed(
        "demo",
        "store_a",
        MemoryGraph {
            nodes: vec![MemoryNode {
                label: "Person".into(),
                props,
            }],
            rels: vec![],
        },
    );

    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/tenants/demo/stores/store_a/introspect")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    let (status, body) = json_of(res).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["labels"][0]["name"], "Person");

    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/api/tenants/demo/stores/store_a/schema")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    let (status, body) = json_of(res).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["store_id"], "store_a");

    let res = app
        .oneshot(
            Request::builder()
                .uri("/api/tenants/demo/stores/store_b/schema")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(res.status(), StatusCode::NOT_FOUND);
}

async fn call(app: &axum::Router, method: &str, uri: &str, body: Value) -> (StatusCode, Value) {
    call_with(app, method, uri, body, None).await
}

async fn call_with(app: &axum::Router, method: &str, uri: &str, body: Value, rev: Option<i64>) -> (StatusCode, Value) {
    let mut req = Request::builder()
        .method(method)
        .uri(uri)
        .header("content-type", "application/json");
    if let Some(rev) = rev {
        req = req.header("if-match", format!("\"{rev}\""));
    }
    let body = if body.is_null() { Body::empty() } else { Body::from(body.to_string()) };
    json_of(app.clone().oneshot(req.body(body).unwrap()).await.unwrap()).await
}

fn connection(kind: &str) -> Value {
    match kind {
        "neo4j" | "memgraph" | "puppygraph" => json!({"url":"bolt://localhost:7687","user":"u","secret":"pw"}),
        "hydradb" => json!({"url":"bolt://localhost:7687","secret":"tok"}),
        "pgvector" => json!({"url":"postgresql://localhost:5432/db","user":"u"}),
        _ => json!({"url":"http://localhost:6333"}),
    }
}

#[tokio::test]
async fn register_live_store_kinds_and_require_connection() {
    let (app, _) = setup().await;
    create_tenant(&app).await;
    let stores = "/api/tenants/demo/stores";

    for (id, kind) in [
        ("neo", "neo4j"),
        ("memg", "memgraph"),
        ("puppy", "puppygraph"),
        ("hydra", "hydradb"),
        ("pgv", "pgvector"),
        ("qd", "qdrant"),
    ] {
        let conn = connection(kind);
        let (status, body) = call(&app, "POST", stores, json!({"id":id,"kind":kind,"connection":conn,"namespace":"demo"})).await;
        assert_eq!(status, StatusCode::CREATED, "{kind} {body}");
        assert_eq!(body["kind"], kind);
        assert_eq!(body["connection"]["url"], conn["url"]);
        assert_eq!(body["connection"]["secret_set"], conn.get("secret").is_some());
        assert!(body["connection"].get("secret").is_none());
    }

    for (bad, path) in [
        (json!({"id":"x","kind":"neo4j"}), "connection"),
        (json!({"id":"x","kind":"neo4j","connection":{"url":"http://h","user":"u","secret":"p"}}), "connection.url"),
        (json!({"id":"x","kind":"pgvector","connection":{"url":"postgresql://u:p@h/db","user":"u"}}), "connection.url"),
        (json!({"id":"x","kind":"pgvector","connection":{"url":"postgresql://h/db?password=p","user":"u"}}), "connection.url"),
        (json!({"id":"x","kind":"neo4j","connection":{"url":"bolt://h","secret":"p"}}), "connection.user"),
        (json!({"id":"x","kind":"neo4j","connection":{"url":"bolt://h","user":"u"}}), "connection.secret"),
        (json!({"id":"x","kind":"hydradb","connection":{"url":"bolt://h","user":"u","secret":"t"}}), "connection.user"),
        (json!({"id":"x","kind":"memory","connection":{"url":"bolt://h"}}), "connection"),
        (json!({"id":"x","kind":"falkordb"}), "kind"),
    ] {
        let (status, body) = call(&app, "POST", stores, bad).await;
        assert_eq!(status, StatusCode::BAD_REQUEST);
        assert_eq!(body["issues"][0]["path"], path, "{body}");
    }

    let (status, body) = call(&app, "POST", "/api/tenants/demo/stores/hydra/introspect", Value::Null).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(body["issues"][0]["path"], "kind");
}

#[tokio::test]
async fn secret_requires_a_key() {
    let app = api::router(SqliteStore::connect("sqlite::memory:").await.unwrap());
    create_tenant(&app).await;
    let (status, body) = call(
        &app,
        "POST",
        "/api/tenants/demo/stores",
        json!({"id":"neo","kind":"neo4j","connection":connection("neo4j")}),
    )
    .await;
    assert_eq!(status, StatusCode::CONFLICT);
    assert!(body["message"].as_str().unwrap().contains("LOOM_SECRET_KEY"));
}

#[tokio::test]
async fn store_namespace_is_validated_and_exported() {
    let (app, _) = setup().await;
    create_tenant(&app).await;
    let stores = "/api/tenants/demo/stores";

    let (status, body) = call(
        &app,
        "POST",
        stores,
        json!({"id":"vec","kind":"qdrant","connection":connection("qdrant"),"namespace":"demo-entities"}),
    )
    .await;
    assert_eq!(status, StatusCode::CREATED);
    assert_eq!(body["namespace"], "demo-entities");

    let (status, _) = call(
        &app,
        "PUT",
        "/api/tenants/demo/stores/vec/mapping",
        json!({"store_id":"vec","ontology_version":"0.1.0","entities":[],"relationships":[]}),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    let (status, body) = call(&app, "GET", "/api/tenants/demo/stores/vec/ingest-spec", Value::Null).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["namespace"], "demo-entities");
    assert!(body.get("connection").is_none());

    let (status, body) = call(&app, "POST", stores, json!({"id":"neo","kind":"neo4j","connection":connection("neo4j")})).await;
    assert_eq!(status, StatusCode::CREATED);
    assert!(body.get("namespace").is_none());

    for bad in [
        json!({"id":"q2","kind":"qdrant","connection":connection("qdrant")}),
        json!({"id":"pg","kind":"pgvector","connection":connection("pgvector"),"namespace":"a b"}),
        json!({"id":"mem","kind":"memory","namespace":"demo"}),
    ] {
        let (status, body) = call(&app, "POST", stores, bad).await;
        assert_eq!(status, StatusCode::BAD_REQUEST);
        assert_eq!(body["issues"][0]["code"], "invalid_namespace");
    }
}

#[tokio::test]
async fn update_store_connection() {
    use loom_backend::persist::StoreRepo;
    let db = SqliteStore::connect("sqlite::memory:").await.unwrap().with_secret_key(&"ab".repeat(32)).unwrap();
    let app = api::router(db.clone());
    create_tenant(&app).await;
    let base = "/api/tenants/demo/stores/neo";
    let edit = format!("{base}/connection");
    call(&app, "POST", "/api/tenants/demo/stores", json!({"id":"neo","kind":"neo4j","connection":connection("neo4j")})).await;
    let snapshot = loom_backend::domain::StoreSchema {
        store_id: "neo".into(),
        captured_at: "2026-12-28T00:00:00Z".into(),
        labels: vec![],
        relationship_types: vec![],
    };
    db.put_snapshot("demo", "neo", &snapshot).await.unwrap();

    let same = json!({"connection":{"url":"bolt://localhost:7687","user":"u"}});
    let (status, _) = call(&app, "PUT", &edit, same.clone()).await;
    assert_eq!(status, StatusCode::PRECONDITION_FAILED);
    let (status, _) = call_with(&app, "PUT", &edit, same.clone(), Some(9)).await;
    assert_eq!(status, StatusCode::PRECONDITION_FAILED);

    let (status, body) = call_with(&app, "PUT", &edit, same, Some(1)).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["connection"]["secret_set"], true);
    assert_eq!(body["revision"], 2);
    assert_eq!(db.store_secret("demo", "neo").await.unwrap().as_deref(), Some("pw"));
    assert!(db.get_snapshot("demo", "neo").await.unwrap().is_some());

    let moved = json!({"connection":{"url":"bolt://other:7687","user":"u"}});
    let (status, body) = call_with(&app, "PUT", &edit, moved, Some(2)).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(body["issues"][0]["path"], "connection.secret");

    let moved = json!({"connection":{"url":"bolt://other:7687","user":"u","secret":"new"},"namespace":"acme"});
    let (status, body) = call_with(&app, "PUT", &edit, moved, Some(2)).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["connection"]["url"], "bolt://other:7687");
    assert_eq!(body["namespace"], "acme");
    assert_eq!(db.store_secret("demo", "neo").await.unwrap().as_deref(), Some("new"));
    assert!(db.get_snapshot("demo", "neo").await.unwrap().is_none());

    call(&app, "POST", "/api/tenants/demo/stores", json!({"id":"q","kind":"qdrant","connection":{"url":"http://h:6333","secret":"k"},"namespace":"c"})).await;
    let clear = json!({"connection":{"url":"http://h:6333","secret":""},"namespace":"c"});
    let (status, body) = call_with(&app, "PUT", "/api/tenants/demo/stores/q/connection", clear, Some(1)).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["connection"]["secret_set"], false);

    call(&app, "POST", "/api/tenants/demo/stores", json!({"id":"mem","kind":"memory"})).await;
    let (status, _) = call_with(&app, "PUT", "/api/tenants/demo/stores/mem/connection", json!({"connection":{"url":"bolt://h"}}), Some(1)).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
}

#[tokio::test]
async fn memory_adapter_collects_labels() {
    use loom_backend::graph::{GraphAdapter, MemoryAdapter};
    let mut props = serde_json::Map::new();
    props.insert("ext_id".into(), json!("p1"));
    let adapter = MemoryAdapter::new(MemoryGraph {
        nodes: vec![MemoryNode {
            label: "Person".into(),
            props,
        }],
        rels: vec![],
    });
    let schema = adapter.introspect("store_a");
    assert_eq!(schema.labels[0].name, "Person");
    assert_eq!(schema.labels[0].properties[0].name, "ext_id");
}
