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
    let text = String::from_utf8_lossy(&bytes);
    let value = serde_json::from_str(&text).unwrap_or(Value::String(text.into_owned()));
    (status, value)
}

fn mcp_body(id: i64, method: &str, params: Value) -> String {
    json!({
        "jsonrpc": "2.0",
        "id": id,
        "method": method,
        "params": params
    })
    .to_string()
}

fn mcp_meta() -> Value {
    json!({
        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": { "name": "test", "version": "1.0" },
        "io.modelcontextprotocol/clientCapabilities": {}
    })
}

async fn mcp(app: &axum::Router, id: i64, method: &str, mut params: Value) -> Value {
    if params.is_null() {
        params = json!({});
    }
    params["_meta"] = mcp_meta();
    let mut builder = Request::builder()
        .method("POST")
        .uri("/mcp")
        .header("content-type", "application/json")
        .header("accept", "application/json, text/event-stream")
        .header("mcp-protocol-version", "2026-07-28")
        .header("mcp-method", method)
        .header("host", "127.0.0.1");
    if let Some(uri) = params.get("uri").and_then(|v| v.as_str()) {
        builder = builder.header("mcp-name", uri);
    }
    let res = app
        .clone()
        .oneshot(
            builder
                .body(Body::from(mcp_body(id, method, params)))
                .unwrap(),
        )
        .await
        .unwrap();
    let (status, body) = json_of(res).await;
    assert_eq!(status, StatusCode::OK, "{body}");
    body
}

#[tokio::test]
async fn mapping_uri_appears_only_after_mapping() {
    let app = app().await;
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
                {"name":"ext_id","type":"string","required":true}
            ]}
        ],
        "relationships":[]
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

    let listed = mcp(&app, 1, "resources/list", json!({})).await;
    let uris: Vec<String> = listed["result"]["resources"]
        .as_array()
        .unwrap()
        .iter()
        .map(|r| r["uri"].as_str().unwrap().to_string())
        .collect();
    assert!(uris.iter().any(|u| u == "loom://tenants/demo/ontology"));
    assert!(!uris.iter().any(|u| u.contains("/mapping")));

    let mapping = json!({
        "store_id": "store_a",
        "ontology_version": "0.2.0",
        "entities":[{"name":"Person","store_label":"Person","property_map":{"ext_id":"ext_id"}}],
        "relationships":[]
    });
    app.clone()
        .oneshot(
            Request::builder()
                .method("PUT")
                .uri("/api/tenants/demo/stores/store_a/mapping")
                .header("content-type", "application/json")
                .body(Body::from(mapping.to_string()))
                .unwrap(),
        )
        .await
        .unwrap();

    let listed = mcp(&app, 2, "resources/list", json!({})).await;
    let uris: Vec<String> = listed["result"]["resources"]
        .as_array()
        .unwrap()
        .iter()
        .map(|r| r["uri"].as_str().unwrap().to_string())
        .collect();
    assert!(uris.iter().any(|u| u == "loom://tenants/demo/stores/store_a/mapping"));

    let read = mcp(
        &app,
        3,
        "resources/read",
        json!({ "uri": "loom://tenants/demo/ontology" }),
    )
    .await;
    let text = read["result"]["contents"][0]["text"].as_str().unwrap();
    assert!(text.contains("Person"));
    assert!(!text.contains("revision"));
}
