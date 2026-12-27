use axum::body::Body;
use axum::http::{Request, StatusCode};
use http_body_util::BodyExt;
use loom_backend::api;
use loom_backend::domain::Ontology;
use loom_backend::persist::SqliteStore;
use serde_json::{json, Value};
use tower::ServiceExt;

async fn app() -> axum::Router {
    let store = SqliteStore::connect("sqlite::memory:").await.unwrap();
    api::router(store)
}

async fn json_of(res: axum::http::Response<Body>) -> (StatusCode, Value) {
    let status = res.status();
    let bytes = res.into_body().collect().await.unwrap().to_bytes();
    let value = if bytes.is_empty() {
        Value::Null
    } else {
        serde_json::from_slice(&bytes).unwrap_or(Value::String(
            String::from_utf8_lossy(&bytes).into_owned(),
        ))
    };
    (status, value)
}

fn person_org() -> Value {
    json!({
        "ontology_version": "0.2.0",
        "entities": [
            {
                "name": "Person",
                "id_keys": ["ext_id"],
                "properties": [
                    { "name": "ext_id", "type": "string", "required": true },
                    { "name": "name", "type": "string", "required": false }
                ]
            },
            {
                "name": "Organization",
                "id_keys": ["ext_id"],
                "properties": [
                    { "name": "ext_id", "type": "string", "required": true },
                    { "name": "name", "type": "string", "required": false }
                ]
            }
        ],
        "relationships": [
            { "name": "WORKS_AT", "from": "Person", "to": "Organization", "properties": [] }
        ]
    })
}

#[tokio::test]
async fn create_list_and_empty_ontology() {
    let app = app().await;
    let res = app
        .clone()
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
    let (status, body) = json_of(res).await;
    assert_eq!(status, StatusCode::CREATED);
    assert_eq!(body["ontology_version"], "0.1.0");
    assert_eq!(body["revision"], 1);

    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/api/tenants")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    let (_, body) = json_of(res).await;
    assert_eq!(body["items"].as_array().unwrap().len(), 1);

    let res = app
        .oneshot(
            Request::builder()
                .uri("/api/tenants/demo/ontology")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    let (status, body) = json_of(res).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["revision"], 1);
    assert!(body["entities"].as_array().unwrap().is_empty());
}

#[tokio::test]
async fn ontology_put_requires_if_match_and_bump() {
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

    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .method("PUT")
                .uri("/api/tenants/demo/ontology")
                .header("content-type", "application/json")
                .body(Body::from(person_org().to_string()))
                .unwrap(),
        )
        .await
        .unwrap();
    let (status, body) = json_of(res).await;
    assert_eq!(status, StatusCode::PRECONDITION_FAILED);
    assert_eq!(body["error"], "precondition_failed");

    let mut stale = person_org();
    stale["ontology_version"] = json!("0.1.0");
    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .method("PUT")
                .uri("/api/tenants/demo/ontology")
                .header("content-type", "application/json")
                .header("if-match", "\"1\"")
                .body(Body::from(stale.to_string()))
                .unwrap(),
        )
        .await
        .unwrap();
    let (status, body) = json_of(res).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(body["error"], "validation_failed");
    assert!(body["issues"]
        .as_array()
        .unwrap()
        .iter()
        .any(|i| i["code"] == "version_not_bumped"));

    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .method("PUT")
                .uri("/api/tenants/demo/ontology")
                .header("content-type", "application/json")
                .header("if-match", "\"1\"")
                .body(Body::from(person_org().to_string()))
                .unwrap(),
        )
        .await
        .unwrap();
    let (status, body) = json_of(res).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["revision"], 2);
    assert_eq!(body["ontology_version"], "0.2.0");

    let res = app
        .oneshot(
            Request::builder()
                .method("PUT")
                .uri("/api/tenants/demo/ontology")
                .header("content-type", "application/json")
                .header("if-match", "\"1\"")
                .body(Body::from(person_org().to_string()))
                .unwrap(),
        )
        .await
        .unwrap();
    let (status, _) = json_of(res).await;
    assert_eq!(status, StatusCode::PRECONDITION_FAILED);
}

#[tokio::test]
async fn yaml_roundtrip_and_validate_missing_id_key() {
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

    let yaml = serde_yaml::to_string(&serde_json::from_value::<Ontology>(person_org()).unwrap()).unwrap();
    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .method("PUT")
                .uri("/api/tenants/demo/ontology.yaml")
                .header("if-match", "\"1\"")
                .body(Body::from(yaml))
                .unwrap(),
        )
        .await
        .unwrap();
    let (status, body) = json_of(res).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["revision"], 2);

    let res = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/api/tenants/demo/ontology.yaml")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(res.status(), StatusCode::OK);
    let bytes = res.into_body().collect().await.unwrap().to_bytes();
    let text = String::from_utf8(bytes.to_vec()).unwrap();
    assert!(text.contains("Person"));
    assert!(!text.contains("revision"));

    let bad = json!({
        "ontology": {
            "ontology_version": "0.3.0",
            "entities": [{ "name": "Person", "id_keys": [], "properties": [] }],
            "relationships": []
        }
    });
    let res = app
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/tenants/demo/validate")
                .header("content-type", "application/json")
                .body(Body::from(bad.to_string()))
                .unwrap(),
        )
        .await
        .unwrap();
    let (status, body) = json_of(res).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["ok"], false);
    assert!(body["issues"]
        .as_array()
        .unwrap()
        .iter()
        .any(|i| i["code"] == "missing_id_key"));
}

#[tokio::test]
async fn domain_rejects_bad_id_key() {
    let ont = Ontology {
        ontology_version: "0.1.0".into(),
        entities: vec![loom_backend::domain::EntityType {
            name: "Person".into(),
            id_keys: vec!["ext_id".into()],
            properties: vec![loom_backend::domain::PropertyDef {
                name: "ext_id".into(),
                ty: "string".into(),
                required: false,
            }],
        }],
        relationships: vec![],
    };
    let issues = loom_backend::domain::validate_ontology(&ont);
    assert!(issues.iter().any(|i| i.code == "id_key_not_required"));
}
