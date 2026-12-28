use axum::body::Body;
use axum::http::{Request, StatusCode};
use http_body_util::BodyExt;
use loom_backend::api;
use loom_backend::persist::SqliteStore;
use tower::ServiceExt;

async fn get(app: &axum::Router, uri: &str) -> (StatusCode, String) {
    let res = app
        .clone()
        .oneshot(Request::get(uri).body(Body::empty()).unwrap())
        .await
        .unwrap();
    let status = res.status();
    let bytes = res.into_body().collect().await.unwrap().to_bytes();
    (status, String::from_utf8_lossy(&bytes).into_owned())
}

#[tokio::test]
async fn serves_spa_without_shadowing_api() {
    let dir = std::env::temp_dir().join(format!("loom-static-{}", std::process::id()));
    std::fs::create_dir_all(dir.join("assets")).unwrap();
    std::fs::write(dir.join("index.html"), "<html>spa</html>").unwrap();
    std::fs::write(dir.join("assets/app.js"), "console.log(1)").unwrap();

    let store = SqliteStore::connect("sqlite::memory:").await.unwrap();
    let app = api::with_static_dir(api::router(store), dir.clone());

    assert_eq!(get(&app, "/").await, (StatusCode::OK, "<html>spa</html>".into()));
    assert_eq!(
        get(&app, "/assets/app.js").await,
        (StatusCode::OK, "console.log(1)".into())
    );
    assert_eq!(
        get(&app, "/t/demo/ontology").await,
        (StatusCode::OK, "<html>spa</html>".into())
    );
    assert_eq!(get(&app, "/api/tenants").await, (StatusCode::OK, r#"{"items":[]}"#.into()));
    assert_eq!(get(&app, "/api/missing").await.0, StatusCode::NOT_FOUND);
    assert_ne!(get(&app, "/mcp").await.1, "<html>spa</html>");

    std::fs::remove_dir_all(dir).unwrap();
}
