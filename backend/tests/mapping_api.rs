use axum::body::Body;
use axum::http::{Request, StatusCode};
use http_body_util::BodyExt;
use loom_backend::api;
use loom_backend::persist::SqliteStore;
use serde_json::{json, Value};
use tower::ServiceExt;

async fn app() -> axum::Router {
    api::router(SqliteStore::connect("sqlite::memory:").await.unwrap())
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

async fn seed(app: &axum::Router) {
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
    let ont = json!({
        "ontology_version": "0.2.0",
        "entities": [
            {"name":"Person","id_keys":["ext_id"],"properties":[
                {"name":"ext_id","type":"string","required":true},
                {"name":"name","type":"string","required":true}
            ]},
            {"name":"Organization","id_keys":["ext_id"],"properties":[
                {"name":"ext_id","type":"string","required":true},
                {"name":"name","type":"string","required":true}
            ]}
        ],
        "relationships":[{"name":"WORKS_AT","from":"Person","to":"Organization","properties":[]}]
    });
    app.clone()
        .oneshot(
            Request::builder()
                .method("PUT")
                .uri("/api/tenants/demo/ontology")
                .header("content-type", "application/json")
                .header("if-match", "\"1\"")
                .body(Body::from(ont.to_string()))
                .unwrap(),
        )
        .await
        .unwrap();
    app.clone()
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/tenants/demo/stores")
                .header("content-type", "application/json")
                .body(Body::from(r#"{"id":"store_a","kind":"memory"}"#))
                .unwrap(),
        )
        .await
        .unwrap();
}

fn mapping(include_name: bool) -> Value {
    let mut props = json!({"ext_id":"ext_id"});
    if include_name {
        props["name"] = json!("name");
    }
    json!({
        "store_id": "store_a",
        "ontology_version": "0.2.0",
        "entities": [
            {"name":"Person","store_label":"Person","property_map": props},
            {"name":"Organization","store_label":"Organization","property_map":{"ext_id":"ext_id","name":"name"}}
        ],
        "relationships":[{"name":"WORKS_AT","store_type":"WORKS_AT","property_map":{}}]
    })
}

#[tokio::test]
async fn first_mapping_put_pins_store_without_if_match() {
    let app = app().await;
    seed(&app).await;
    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .method("PUT")
                .uri("/api/tenants/demo/stores/store_a/mapping")
                .header("content-type", "application/json")
                .body(Body::from(mapping(false).to_string()))
                .unwrap(),
        )
        .await
        .unwrap();
    let (status, body) = json_of(res).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["revision"], 1);
    assert!(body["issues"]
        .as_array()
        .unwrap()
        .iter()
        .any(|i| i["code"] == "snapshot_name_missing"));

    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/api/tenants/demo/stores/store_a")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    let (_, store) = json_of(res).await;
    assert_eq!(store["ontology_version"], "0.2.0");

    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .method("PUT")
                .uri("/api/tenants/demo/stores/store_a")
                .header("content-type", "application/json")
                .body(Body::from(r#"{"ontology_version":"0.2.0"}"#))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(res.status(), StatusCode::CONFLICT);

    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/api/tenants/demo/stores/store_a/ingest-spec")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(res.status(), StatusCode::CONFLICT);

    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .method("PUT")
                .uri("/api/tenants/demo/stores/store_a/mapping")
                .header("content-type", "application/json")
                .header("if-match", "\"1\"")
                .body(Body::from(mapping(true).to_string()))
                .unwrap(),
        )
        .await
        .unwrap();
    let (status, body) = json_of(res).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["revision"], 2);

    let res = app
        .oneshot(
            Request::builder()
                .uri("/api/tenants/demo/stores/store_a/ingest-spec")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    let (status, spec) = json_of(res).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(spec["relationships"][0]["from"], "Person");
    assert_eq!(spec["entities"][0]["id_keys"][0], "ext_id");
}
