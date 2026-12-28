use crate::domain::{
    build_ingest_spec, has_errors, is_live_store_kind, ontology_body_changed, validate_connection, validate_coverage,
    validate_mapping, validate_namespace, validate_ontology, validate_store_id, validate_store_kind,
    validate_tenant_id,
    ConnectionInput, Issue, Mapping, MappingDoc, Ontology, OntologyDoc, Store, StoreConnection, Tenant,
};
use crate::error::{AppError, AppResult};
use crate::events::EventBus;
use crate::graph::{GraphAdapter, MemoryAdapter, MemoryHub};
use crate::mcp::LoomMcp;
use crate::persist::{MappingRepo, OntologyRepo, PutOutcome, SecretUpdate, SqliteStore, StoreRepo, TenantRepo};
use rmcp::transport::streamable_http_server::{
    session::local::LocalSessionManager, StreamableHttpServerConfig, StreamableHttpService,
};
use std::path::PathBuf;
use std::sync::Arc;
use axum::extract::{Path, State};
use axum::http::{header, HeaderMap, StatusCode};
use axum::routing::{get, post, put};
use axum::{Json, Router};
use serde::{Deserialize, Serialize};
use tower_http::cors::CorsLayer;

#[derive(Clone)]
pub struct AppState {
    pub store: SqliteStore,
    pub graphs: MemoryHub,
    pub events: EventBus,
    pub skills_dir: PathBuf,
}

pub fn router(store: SqliteStore) -> Router {
    router_with(AppState {
        store,
        graphs: MemoryHub::default(),
        events: EventBus::default(),
        skills_dir: PathBuf::from(
            std::env::var("LOOM_SKILLS_DIR").unwrap_or_else(|_| "../skills".into()),
        ),
    })
}

pub fn router_with(state: AppState) -> Router {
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
        .route(
            "/api/tenants/{tid}/stores",
            get(list_stores).post(create_store),
        )
        .route(
            "/api/tenants/{tid}/stores/{sid}",
            get(get_store).put(repin_store).delete(delete_store),
        )
        .route(
            "/api/tenants/{tid}/stores/{sid}/connection",
            put(update_store_connection),
        )
        .route(
            "/api/tenants/{tid}/stores/{sid}/introspect",
            post(introspect_store),
        )
        .route("/api/tenants/{tid}/stores/{sid}/schema", get(get_schema))
        .route(
            "/api/tenants/{tid}/stores/{sid}/mapping",
            get(get_mapping).put(put_mapping).delete(delete_mapping),
        )
        .route(
            "/api/tenants/{tid}/stores/{sid}/ingest-spec",
            get(get_ingest_spec),
        )
        .route_service("/mcp", mcp_service(state.clone()))
        .layer(CorsLayer::permissive())
        .with_state(state)
}

fn mcp_service(state: AppState) -> StreamableHttpService<LoomMcp, LocalSessionManager> {
    StreamableHttpService::new(
        move || Ok(LoomMcp::new(state.clone())),
        Arc::new(LocalSessionManager::default()),
        StreamableHttpServerConfig::default().with_json_response(true),
    )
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
    state.events.list_changed();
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
        state.events.list_changed();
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

#[derive(Deserialize)]
struct CreateStore {
    id: String,
    kind: String,
    connection: Option<ConnectionInput>,
    namespace: Option<String>,
}

#[derive(Deserialize)]
struct UpdateConnection {
    connection: Option<ConnectionInput>,
    namespace: Option<String>,
}

fn non_empty(value: &Option<String>) -> Option<&str> {
    value.as_deref().filter(|s| !s.is_empty())
}

fn require_secret_key(state: &AppState, secret: Option<&str>) -> AppResult<()> {
    if secret.is_some() && !state.store.has_secret_key() {
        return Err(AppError::conflict("conflict", "LOOM_SECRET_KEY is not configured on the server"));
    }
    Ok(())
}

fn public_connection(input: &ConnectionInput, secret_set: bool) -> StoreConnection {
    StoreConnection {
        url: input.url.clone(),
        user: non_empty(&input.user).map(str::to_owned),
        secret_set,
    }
}

#[derive(Deserialize)]
struct RepinStore {
    ontology_version: String,
}

#[derive(Serialize)]
struct ListStores {
    items: Vec<Store>,
}

async fn require_tenant(state: &AppState, tid: &str) -> AppResult<Tenant> {
    state
        .store
        .get_tenant(tid)
        .await?
        .ok_or_else(|| AppError::not_found("tenant not found"))
}

async fn list_stores(
    State(state): State<AppState>,
    Path(tid): Path<String>,
) -> AppResult<Json<ListStores>> {
    require_tenant(&state, &tid).await?;
    Ok(Json(ListStores {
        items: state.store.list_stores(&tid).await?,
    }))
}

async fn create_store(
    State(state): State<AppState>,
    Path(tid): Path<String>,
    Json(body): Json<CreateStore>,
) -> AppResult<(StatusCode, Json<Store>)> {
    let tenant = require_tenant(&state, &tid).await?;
    let mut issues = validate_store_id(&body.id);
    issues.extend(validate_store_kind(&body.kind));
    let secret = body.connection.as_ref().and_then(|c| non_empty(&c.secret));
    issues.extend(validate_connection(&body.kind, body.connection.as_ref(), secret.is_some()));
    issues.extend(validate_namespace(&body.kind, body.namespace.as_deref()));
    if has_errors(&issues) {
        return Err(AppError::validation(issues));
    }
    if state.store.get_store(&tid, &body.id).await?.is_some() {
        return Err(AppError::conflict("conflict", "store already exists"));
    }
    require_secret_key(&state, secret)?;
    let store = Store {
        id: body.id,
        tenant_id: tid,
        kind: body.kind,
        ontology_version: tenant.ontology_version,
        connection: body.connection.as_ref().map(|c| public_connection(c, secret.is_some())),
        namespace: body.namespace.filter(|s| !s.is_empty()),
        revision: 1,
    };
    state.store.insert_store_with_secret(&store, secret).await?;
    state.events.list_changed();
    Ok((StatusCode::CREATED, Json(store)))
}

async fn get_store(
    State(state): State<AppState>,
    Path((tid, sid)): Path<(String, String)>,
) -> AppResult<Json<Store>> {
    require_tenant(&state, &tid).await?;
    state
        .store
        .get_store(&tid, &sid)
        .await?
        .map(Json)
        .ok_or_else(|| AppError::not_found("store not found"))
}

async fn repin_store(
    State(state): State<AppState>,
    Path((tid, sid)): Path<(String, String)>,
    Json(body): Json<RepinStore>,
) -> AppResult<Json<Store>> {
    let tenant = require_tenant(&state, &tid).await?;
    if state.store.get_store(&tid, &sid).await?.is_none() {
        return Err(AppError::not_found("store not found"));
    }
    if state.store.get_mapping(&tid, &sid).await?.is_some() {
        return Err(AppError::conflict(
            "conflict",
            "cannot repin a store that has a mapping",
        ));
    }
    if body.ontology_version != tenant.ontology_version {
        return Err(AppError::conflict(
            "ontology_version_mismatch",
            "repin version must equal tenant ontology_version",
        ));
    }
    let store = state
        .store
        .update_store_pin(&tid, &sid, &body.ontology_version)
        .await?
        .ok_or_else(|| AppError::not_found("store not found"))?;
    Ok(Json(store))
}

async fn update_store_connection(
    State(state): State<AppState>,
    Path((tid, sid)): Path<(String, String)>,
    headers: HeaderMap,
    Json(body): Json<UpdateConnection>,
) -> AppResult<Json<Store>> {
    let mut store = state
        .store
        .get_store(&tid, &sid)
        .await?
        .ok_or_else(|| AppError::not_found("store not found"))?;
    let expected = parse_if_match(&headers)?;
    if store.revision != expected {
        return Err(AppError::precondition("revision mismatch"));
    }
    let Some(input) = body.connection.as_ref().filter(|_| is_live_store_kind(&store.kind)) else {
        return Err(AppError::validation(vec![Issue::error(
            "invalid_connection",
            "connection",
            "connection is required and only live stores have one",
        )]));
    };
    let current = store.connection.clone();
    let had_secret = current.as_ref().is_some_and(|c| c.secret_set);
    let secret = match input.secret.as_deref() {
        None => SecretUpdate::Keep,
        Some("") => SecretUpdate::Clear,
        Some(s) => SecretUpdate::Set(s),
    };
    let has_secret = match secret {
        SecretUpdate::Keep => had_secret,
        SecretUpdate::Set(_) => true,
        SecretUpdate::Clear => false,
    };
    let next = public_connection(input, has_secret);
    let namespace = body.namespace.filter(|s| !s.is_empty());
    let endpoint_changed = current.as_ref().is_none_or(|c| c.url != next.url || c.user != next.user);
    let mut issues = validate_connection(&store.kind, Some(input), has_secret);
    if endpoint_changed && had_secret && matches!(secret, SecretUpdate::Keep) {
        issues.push(Issue::error(
            "invalid_connection",
            "connection.secret",
            "secret must be re-entered when url or user changes",
        ));
    }
    issues.extend(validate_namespace(&store.kind, namespace.as_deref()));
    if has_errors(&issues) {
        return Err(AppError::validation(issues));
    }
    require_secret_key(&state, non_empty(&input.secret))?;
    let drop_snapshot = endpoint_changed || store.namespace != namespace;
    let had_snapshot = drop_snapshot && state.store.get_snapshot(&tid, &sid).await?.is_some();
    store.connection = Some(next);
    store.namespace = namespace;
    match state.store.update_store_connection(&store, secret, expected, drop_snapshot).await? {
        PutOutcome::Updated(rev) => store.revision = rev,
        _ => return Err(AppError::precondition("revision mismatch")),
    }
    if had_snapshot {
        state.events.list_changed();
    }
    Ok(Json(store))
}

async fn delete_store(
    State(state): State<AppState>,
    Path((tid, sid)): Path<(String, String)>,
) -> AppResult<StatusCode> {
    require_tenant(&state, &tid).await?;
    if state.store.delete_store(&tid, &sid).await? {
        state.graphs.remove(&tid, &sid);
        state.events.list_changed();
        Ok(StatusCode::NO_CONTENT)
    } else {
        Err(AppError::not_found("store not found"))
    }
}

async fn introspect_store(
    State(state): State<AppState>,
    Path((tid, sid)): Path<(String, String)>,
) -> AppResult<Json<crate::domain::StoreSchema>> {
    require_tenant(&state, &tid).await?;
    let store = state
        .store
        .get_store(&tid, &sid)
        .await?
        .ok_or_else(|| AppError::not_found("store not found"))?;
    let schema = if crate::graph::has_live_adapter(&store.kind) {
        let unavailable = |e: crate::graph::StoreUnavailable| AppError::store_unavailable(e.to_string());
        let adapter = attach_live(&state, &store).await.map_err(unavailable)?;
        adapter.introspect().await.map_err(unavailable)?
    } else {
        if is_live_store_kind(&store.kind) {
            return Err(AppError::validation(vec![crate::domain::Issue::error(
                "invalid_name",
                "kind",
                "live store adapter is not connected",
            )]));
        }
        if store.kind != "memory" {
            return Err(AppError::validation(vec![crate::domain::Issue::error(
                "invalid_name",
                "kind",
                "unsupported store kind",
            )]));
        }
        MemoryAdapter::new(state.graphs.get(&tid, &sid)).introspect(&sid)
    };
    if state.store.put_snapshot(&tid, &sid, &schema).await? {
        state.events.list_changed();
    }
    Ok(Json(schema))
}

pub async fn attach_live(
    state: &AppState,
    store: &crate::domain::Store,
) -> Result<std::sync::Arc<crate::graph::Neo4jAdapter>, crate::graph::StoreUnavailable> {
    let secret = state.store.store_secret(&store.tenant_id, &store.id).await.map_err(|e| {
        tracing::warn!(store = %store.id, "store secret: {e}");
        state.graphs.detach_live(&store.tenant_id, &store.id);
        crate::graph::StoreUnavailable(store.id.clone())
    })?;
    state.graphs.attach_live(store, secret).inspect_err(|_| {
        state.graphs.detach_live(&store.tenant_id, &store.id);
    })
}

async fn get_schema(
    State(state): State<AppState>,
    Path((tid, sid)): Path<(String, String)>,
) -> AppResult<Json<crate::domain::StoreSchema>> {
    require_tenant(&state, &tid).await?;
    if state.store.get_store(&tid, &sid).await?.is_none() {
        return Err(AppError::not_found("store not found"));
    }
    state
        .store
        .get_snapshot(&tid, &sid)
        .await?
        .map(Json)
        .ok_or_else(|| AppError::not_found("schema snapshot not found"))
}

#[derive(Serialize)]
struct MappingPutResponse {
    #[serde(flatten)]
    mapping: MappingDoc,
    issues: Vec<crate::domain::Issue>,
    store: Store,
}

async fn get_mapping(
    State(state): State<AppState>,
    Path((tid, sid)): Path<(String, String)>,
) -> AppResult<Json<MappingDoc>> {
    require_tenant(&state, &tid).await?;
    if state.store.get_store(&tid, &sid).await?.is_none() {
        return Err(AppError::not_found("store not found"));
    }
    let (mapping, revision) = state
        .store
        .get_mapping(&tid, &sid)
        .await?
        .ok_or_else(|| AppError::not_found("mapping not found"))?;
    Ok(Json(MappingDoc { mapping, revision }))
}

async fn put_mapping(
    State(state): State<AppState>,
    Path((tid, sid)): Path<(String, String)>,
    headers: HeaderMap,
    Json(mut mapping): Json<Mapping>,
) -> AppResult<Json<MappingPutResponse>> {
    let tenant = require_tenant(&state, &tid).await?;
    if state.store.get_store(&tid, &sid).await?.is_none() {
        return Err(AppError::not_found("store not found"));
    }
    mapping.store_id = sid.clone();
    let (ontology, _) = require_ontology(&state, &tid).await?;
    let snapshot = state.store.get_snapshot(&tid, &sid).await?;
    let issues = validate_mapping(&mapping, &ontology, &tenant.ontology_version, snapshot.as_ref());
    if has_errors(&issues) {
        return Err(AppError::validation(issues));
    }
    let existing = state.store.get_mapping(&tid, &sid).await?;
    let first = existing.is_none();
    let expected = if existing.is_some() {
        Some(parse_if_match(&headers)?)
    } else {
        None
    };
    let revision = state
        .store
        .put_mapping(&tid, &mapping, expected)
        .await?
        .ok_or_else(|| AppError::precondition("If-Match revision mismatch"))?;
    if first {
        state.events.list_changed();
    }
    let store = state
        .store
        .get_store(&tid, &sid)
        .await?
        .ok_or_else(|| AppError::not_found("store not found"))?;
    Ok(Json(MappingPutResponse {
        mapping: MappingDoc { mapping, revision },
        issues,
        store,
    }))
}

async fn delete_mapping(
    State(state): State<AppState>,
    Path((tid, sid)): Path<(String, String)>,
) -> AppResult<StatusCode> {
    require_tenant(&state, &tid).await?;
    if state.store.delete_mapping(&tid, &sid).await? {
        state.events.list_changed();
        Ok(StatusCode::NO_CONTENT)
    } else {
        Err(AppError::not_found("mapping not found"))
    }
}

async fn get_ingest_spec(
    State(state): State<AppState>,
    Path((tid, sid)): Path<(String, String)>,
) -> AppResult<Json<crate::domain::IngestSpec>> {
    let tenant = require_tenant(&state, &tid).await?;
    let store = state
        .store
        .get_store(&tid, &sid)
        .await?
        .ok_or_else(|| AppError::not_found("store not found"))?;
    let (ontology, _) = require_ontology(&state, &tid).await?;
    let mapping = state
        .store
        .get_mapping(&tid, &sid)
        .await?
        .ok_or_else(|| AppError::conflict("conflict", "mapping required for ingest-spec"))?
        .0;
    if store.ontology_version != tenant.ontology_version {
        return Err(AppError::conflict(
            "ontology_version_mismatch",
            "store pin does not match tenant ontology_version",
        ));
    }
    match build_ingest_spec(&tid, &store, &ontology, &mapping) {
        Ok(spec) => Ok(Json(spec)),
        Err(_) => Err(AppError::conflict(
            "conflict",
            "required properties missing from property_map",
        )),
    }
}
