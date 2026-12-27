use crate::domain::{
    has_errors, ontology_body_changed, validate_coverage, validate_mapping, validate_ontology,
    validate_tenant_id, Mapping, Ontology, OntologyDoc, Tenant,
};
use crate::error::{AppError, AppResult};
use crate::persist::{MappingRepo, OntologyRepo, PutOutcome, SqliteStore, StoreRepo, TenantRepo};
use axum::extract::{Path, State};
use axum::http::{header, HeaderMap, StatusCode};
use axum::routing::{get, post};
use axum::{Json, Router};
use serde::{Deserialize, Serialize};
use tower_http::cors::CorsLayer;

#[derive(Clone)]
pub struct AppState {
    pub store: SqliteStore,
}

pub fn router(store: SqliteStore) -> Router {
    let state = AppState { store };
    Router::new()
        .route("/api/tenants", get(list_tenants).post(create_tenant))
        .route(
            "/api/tenants/{tid}",
            get(get_tenant).put(update_tenant).delete(delete_tenant),
        )
        .route(
            "/api/tenants/{tid}/ontology",
            get(get_ontology).put(put_ontology),
        )
        .route(
            "/api/tenants/{tid}/ontology.yaml",
            get(get_ontology_yaml).put(put_ontology_yaml),
        )
        .route("/api/tenants/{tid}/validate", post(validate_tenant))
        .layer(CorsLayer::permissive())
        .with_state(state)
}

#[derive(Deserialize)]
struct CreateTenant {
    id: String,
    name: String,
}

#[derive(Deserialize)]
struct UpdateTenant {
    name: String,
}

#[derive(Serialize)]
struct ListTenants {
    items: Vec<Tenant>,
}

#[derive(Serialize)]
struct ValidateResponse {
    ok: bool,
    issues: Vec<crate::domain::Issue>,
}

#[derive(Default, Deserialize)]
struct ValidateBody {
    ontology: Option<Ontology>,
    mappings: Option<Vec<DraftMapping>>,
}

#[derive(Deserialize)]
struct DraftMapping {
    store_id: String,
    mapping: Mapping,
}

fn parse_if_match(headers: &HeaderMap) -> AppResult<i64> {
    let Some(raw) = headers.get(header::IF_MATCH).and_then(|v| v.to_str().ok()) else {
        return Err(AppError::precondition("If-Match is required"));
    };
    let trimmed = raw.trim().trim_matches('"');
    trimmed
        .parse::<i64>()
        .map_err(|_| AppError::precondition("If-Match must be a revision"))
}

async fn list_tenants(State(state): State<AppState>) -> AppResult<Json<ListTenants>> {
    Ok(Json(ListTenants {
        items: state.store.list_tenants().await?,
    }))
}

async fn create_tenant(
    State(state): State<AppState>,
    Json(body): Json<CreateTenant>,
) -> AppResult<(StatusCode, Json<Tenant>)> {
    let mut issues = validate_tenant_id(&body.id);
    if body.name.trim().is_empty() {
        issues.push(crate::domain::Issue::error(
            "invalid_name",
            "name",
            "name is required",
        ));
    }
    if has_errors(&issues) {
        return Err(AppError::validation(issues));
    }
    if state.store.get_tenant(&body.id).await?.is_some() {
        return Err(AppError::conflict("conflict", "tenant already exists"));
    }
    let ontology = Ontology::empty();
    let tenant = Tenant {
        id: body.id,
        name: body.name,
        ontology_version: ontology.ontology_version.clone(),
        revision: 1,
    };
    state.store.insert_tenant(&tenant, &ontology).await?;
    Ok((StatusCode::CREATED, Json(tenant)))
}

async fn get_tenant(State(state): State<AppState>, Path(tid): Path<String>) -> AppResult<Json<Tenant>> {
    state
        .store
        .get_tenant(&tid)
        .await?
        .map(Json)
        .ok_or_else(|| AppError::not_found("tenant not found"))
}

async fn update_tenant(
    State(state): State<AppState>,
    Path(tid): Path<String>,
    Json(body): Json<UpdateTenant>,
) -> AppResult<Json<Tenant>> {
    if body.name.trim().is_empty() {
        return Err(AppError::validation(vec![crate::domain::Issue::error(
            "invalid_name",
            "name",
            "name is required",
        )]));
    }
    let Some(mut tenant) = state.store.get_tenant(&tid).await? else {
        return Err(AppError::not_found("tenant not found"));
    };
    state.store.update_tenant_name(&tid, &body.name).await?;
    tenant.name = body.name;
    Ok(Json(tenant))
}

async fn delete_tenant(
    State(state): State<AppState>,
    Path(tid): Path<String>,
) -> AppResult<StatusCode> {
    if state.store.delete_tenant(&tid).await? {
        Ok(StatusCode::NO_CONTENT)
    } else {
        Err(AppError::not_found("tenant not found"))
    }
}

async fn require_ontology(state: &AppState, tid: &str) -> AppResult<(Ontology, i64)> {
    if state.store.get_tenant(tid).await?.is_none() {
        return Err(AppError::not_found("tenant not found"));
    }
    state
        .store
        .get_ontology(tid)
        .await?
        .ok_or_else(|| AppError::not_found("ontology not found"))
}

async fn get_ontology(
    State(state): State<AppState>,
    Path(tid): Path<String>,
) -> AppResult<Json<OntologyDoc>> {
    let (ontology, revision) = require_ontology(&state, &tid).await?;
    Ok(Json(OntologyDoc { ontology, revision }))
}

fn check_ontology_put(current: &Ontology, next: &Ontology) -> AppResult<Vec<crate::domain::Issue>> {
    let mut issues = validate_ontology(next);
    if ontology_body_changed(current, next) && current.ontology_version == next.ontology_version {
        issues.push(crate::domain::Issue::error(
            "version_not_bumped",
            "ontology_version",
            "ontology body changed without a version bump",
        ));
    }
    if has_errors(&issues) {
        Err(AppError::validation(issues))
    } else {
        Ok(issues)
    }
}

async fn save_ontology(
    state: &AppState,
    tid: &str,
    headers: &HeaderMap,
    next: Ontology,
) -> AppResult<Json<OntologyDoc>> {
    let (current, _) = require_ontology(state, tid).await?;
    let expected = parse_if_match(headers)?;
    check_ontology_put(&current, &next)?;
    match state.store.put_ontology(tid, &next, expected).await? {
        PutOutcome::Updated(revision) => Ok(Json(OntologyDoc {
            ontology: next,
            revision,
        })),
        PutOutcome::Missing => Err(AppError::not_found("ontology not found")),
        PutOutcome::Mismatch => Err(AppError::precondition("If-Match revision mismatch")),
    }
}

async fn put_ontology(
    State(state): State<AppState>,
    Path(tid): Path<String>,
    headers: HeaderMap,
    Json(next): Json<Ontology>,
) -> AppResult<Json<OntologyDoc>> {
    save_ontology(&state, &tid, &headers, next).await
}

async fn get_ontology_yaml(
    State(state): State<AppState>,
    Path(tid): Path<String>,
) -> AppResult<impl axum::response::IntoResponse> {
    let (ontology, _) = require_ontology(&state, &tid).await?;
    let yaml = serde_yaml::to_string(&ontology).map_err(|e| AppError::Internal(e.into()))?;
    Ok((
        [(header::CONTENT_TYPE, "application/yaml")],
        yaml,
    ))
}

async fn put_ontology_yaml(
    State(state): State<AppState>,
    Path(tid): Path<String>,
    headers: HeaderMap,
    body: String,
) -> AppResult<Json<OntologyDoc>> {
    let next: Ontology = serde_yaml::from_str(&body).map_err(|e| {
        AppError::validation(vec![crate::domain::Issue::error(
            "validation_failed",
            "body",
            e.to_string(),
        )])
    })?;
    save_ontology(&state, &tid, &headers, next).await
}

async fn validate_tenant(
    State(state): State<AppState>,
    Path(tid): Path<String>,
    body: Option<Json<ValidateBody>>,
) -> AppResult<Json<ValidateResponse>> {
    let Some(tenant) = state.store.get_tenant(&tid).await? else {
        return Err(AppError::not_found("tenant not found"));
    };
    let body = body.map(|Json(b)| b).unwrap_or_default();
    let stored = state
        .store
        .get_ontology(&tid)
        .await?
        .ok_or_else(|| AppError::not_found("ontology not found"))?
        .0;
    let ontology = body.ontology.unwrap_or(stored);
    let mut issues = validate_ontology(&ontology);
    let stores = state.store.list_stores(&tid).await?;
    let stored_mappings = state.store.list_mappings(&tid).await?;
    let mappings = if let Some(drafts) = body.mappings {
        drafts
            .into_iter()
            .map(|d| (d.store_id, d.mapping))
            .collect::<Vec<_>>()
    } else {
        stored_mappings
    };
    for (sid, mapping) in &mappings {
        let snapshot = state.store.get_snapshot(&tid, sid).await?;
        issues.extend(validate_mapping(
            mapping,
            &ontology,
            &tenant.ontology_version,
            snapshot.as_ref(),
        ));
        if let Some(store) = stores.iter().find(|s| s.id == *sid) {
            if store.ontology_version != tenant.ontology_version {
                issues.push(crate::domain::Issue::error(
                    "ontology_version_mismatch",
                    format!("stores.{sid}.ontology_version"),
                    "store pin does not match tenant ontology_version",
                ));
            }
        }
    }
    if ontology.entities.is_empty() && ontology.relationships.is_empty() {
        // empty ontology has nothing to host
    } else {
        issues.extend(validate_coverage(&ontology, &stores, &mappings));
    }
    let ok = !has_errors(&issues);
    Ok(Json(ValidateResponse { ok, issues }))
}

// Keep store repo trait in the M1 compile unit so later milestones can call it.
#[allow(dead_code)]
fn _store_repo_bound(_: &dyn StoreRepo) {}
