use axum::body::Body;
use axum::http::{Request, StatusCode};
use loom_backend::api;
use loom_backend::persist::SqliteStore;
use serde_json::json;
use tower::ServiceExt;

async fn mcp_status(host: &str) -> StatusCode {
    let app = api::router(SqliteStore::connect("sqlite::memory:").await.unwrap());
    let body = json!({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": { "name": "test", "version": "1" }
        }
    });
    app.oneshot(
        Request::post("/mcp")
            .header("content-type", "application/json")
            .header("accept", "application/json, text/event-stream")
            .header("host", host)
            .body(Body::from(body.to_string()))
            .unwrap(),
    )
    .await
    .unwrap()
    .status()
}

#[tokio::test]
async fn mcp_accepts_configured_hosts() {
    assert_eq!(mcp_status("127.0.0.1").await, StatusCode::OK);
    assert_eq!(
        mcp_status("loom.loom.svc.cluster.local:8080").await,
        StatusCode::FORBIDDEN
    );

    std::env::set_var(
        "LOOM_MCP_ALLOWED_HOSTS",
        "loom.loom.svc.cluster.local, loom",
    );
    assert_eq!(
        mcp_status("loom.loom.svc.cluster.local:8080").await,
        StatusCode::OK
    );
    assert_eq!(mcp_status("loom").await, StatusCode::OK);
    assert_eq!(mcp_status("evil.example").await, StatusCode::FORBIDDEN);
}
