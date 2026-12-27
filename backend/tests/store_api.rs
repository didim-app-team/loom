use axum::body::Body;
use axum::http::{Request, StatusCode};
use http_body_util::BodyExt;
use loom_backend::api::{self, AppState};
use loom_backend::graph::{MemoryGraph, MemoryHub, MemoryNode};
use loom_backend::persist::SqliteStore;
use serde_json::{json, Value};
use tower::ServiceExt;

async fn setup() -> (axum::Router, MemoryHub) {
    let store = SqliteStore::connect("sqlite::memory:").await.unwrap();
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
