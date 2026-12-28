use crate::api::AppState;
use crate::domain::build_ingest_spec;
use crate::persist::{MappingRepo, OntologyRepo, StoreRepo, TenantRepo};
use crate::query::{run_cypher, search_entities, search_similar, vector_store, QueryContext};
use rmcp::model::*;
use rmcp::service::{RequestContext, SubscriptionContext};
use rmcp::{ErrorData as McpError, RoleServer, ServerHandler};
use serde_json::{json, Value};
use std::path::PathBuf;

#[derive(Clone)]
pub struct LoomMcp {
    pub state: AppState,
}

impl LoomMcp {
    pub fn new(state: AppState) -> Self {
        Self { state }
    }

    async fn resources(&self) -> Result<Vec<Resource>, McpError> {
        let mut out = Vec::new();
        let tenants = self
            .state
            .store
            .list_tenants()
            .await
            .map_err(internal)?;
        for tenant in tenants {
            out.push(
                Resource::new(format!("loom://tenants/{}/ontology", tenant.id), format!("{} ontology", tenant.id))
                    .with_mime_type("application/json"),
            );
            out.push(
                Resource::new(format!("loom://tenants/{}/stores", tenant.id), format!("{} stores", tenant.id))
                    .with_mime_type("application/json"),
            );
            let stores = self.state.store.list_stores(&tenant.id).await.map_err(internal)?;
            for store in stores {
                if self
                    .state
                    .store
                    .get_snapshot(&tenant.id, &store.id)
                    .await
                    .map_err(internal)?
                    .is_some()
                {
                    out.push(
                        Resource::new(
                            format!("loom://tenants/{}/stores/{}/schema", tenant.id, store.id),
                            format!("{} schema", store.id),
                        )
                        .with_mime_type("application/json"),
                    );
                }
                if self
                    .state
                    .store
                    .get_mapping(&tenant.id, &store.id)
                    .await
                    .map_err(internal)?
                    .is_some()
                {
                    out.push(
                        Resource::new(
                            format!("loom://tenants/{}/stores/{}/mapping", tenant.id, store.id),
                            format!("{} mapping", store.id),
                        )
                        .with_mime_type("application/json"),
                    );
                    out.push(
                        Resource::new(
                            format!("loom://tenants/{}/stores/{}/ingest-spec", tenant.id, store.id),
                            format!("{} ingest-spec", store.id),
                        )
                        .with_mime_type("application/json"),
                    );
                }
            }
        }
        if let Ok(entries) = std::fs::read_dir(&self.state.skills_dir) {
            for entry in entries.flatten() {
                let skill_id = entry.file_name().to_string_lossy().to_string();
                let path = entry.path().join("SKILL.md");
                if path.is_file() {
                    out.push(
                        Resource::new(format!("loom://skills/{skill_id}"), skill_id)
                            .with_mime_type("text/markdown"),
                    );
                }
            }
        }
        Ok(out)
    }

    async fn read_uri(&self, uri: &str) -> Result<(String, &'static str), McpError> {
        if let Some(skill) = uri.strip_prefix("loom://skills/") {
            let path = PathBuf::from(&self.state.skills_dir).join(skill).join("SKILL.md");
            let text = std::fs::read_to_string(path).map_err(|_| not_found(uri))?;
            return Ok((text, "text/markdown"));
        }
        let rest = uri
            .strip_prefix("loom://tenants/")
            .ok_or_else(|| not_found(uri))?;
        let mut parts = rest.split('/');
        let tid = parts.next().ok_or_else(|| not_found(uri))?;
        match (parts.next(), parts.next(), parts.next(), parts.next()) {
            (Some("ontology"), None, None, None) => {
                let (ont, _) = self
                    .state
                    .store
                    .get_ontology(tid)
                    .await
                    .map_err(internal)?
                    .ok_or_else(|| not_found(uri))?;
                Ok((serde_json::to_string(&ont).unwrap(), "application/json"))
            }
            (Some("stores"), None, None, None) => {
                if self.state.store.get_tenant(tid).await.map_err(internal)?.is_none() {
                    return Err(not_found(uri));
                }
                let mut stores = self.state.store.list_stores(tid).await.map_err(internal)?;
                for store in &mut stores {
                    store.connection = None;
                    store.embedding = None;
                }
                Ok((
                    serde_json::to_string(&json!({ "items": stores })).unwrap(),
                    "application/json",
                ))
            }
            (Some("stores"), Some(sid), Some("schema"), None) => {
                let schema = self
                    .state
                    .store
                    .get_snapshot(tid, sid)
                    .await
                    .map_err(internal)?
                    .ok_or_else(|| not_found(uri))?;
                Ok((serde_json::to_string(&schema).unwrap(), "application/json"))
            }
            (Some("stores"), Some(sid), Some("mapping"), None) => {
                let (mapping, _) = self
                    .state
                    .store
                    .get_mapping(tid, sid)
                    .await
                    .map_err(internal)?
                    .ok_or_else(|| not_found(uri))?;
                Ok((serde_json::to_string(&mapping).unwrap(), "application/json"))
            }
            (Some("stores"), Some(sid), Some("ingest-spec"), None) => {
                let tenant = self
                    .state
                    .store
                    .get_tenant(tid)
                    .await
                    .map_err(internal)?
                    .ok_or_else(|| not_found(uri))?;
                let store = self
                    .state
                    .store
                    .get_store(tid, sid)
                    .await
                    .map_err(internal)?
                    .ok_or_else(|| not_found(uri))?;
                let (ontology, _) = self
                    .state
                    .store
                    .get_ontology(tid)
                    .await
                    .map_err(internal)?
                    .ok_or_else(|| not_found(uri))?;
                let mapping = self
                    .state
                    .store
                    .get_mapping(tid, sid)
                    .await
                    .map_err(internal)?
                    .ok_or_else(|| not_found(uri))?
                    .0;
                if store.ontology_version != tenant.ontology_version {
                    return Err(not_found(uri));
                }
                let spec = build_ingest_spec(tid, &store, &ontology, &mapping)
                    .map_err(|_| not_found(uri))?;
                Ok((serde_json::to_string(&spec).unwrap(), "application/json"))
            }
            _ => Err(not_found(uri)),
        }
    }
}

fn internal(err: anyhow::Error) -> McpError {
    McpError::internal_error(err.to_string(), None)
}

fn not_found(uri: &str) -> McpError {
    McpError::resource_not_found("resource_not_found", Some(json!({ "uri": uri })))
}

impl ServerHandler for LoomMcp {
    fn get_info(&self) -> ServerConfig {
        ServerConfig::new(
            ServerCapabilities::builder()
                .enable_resources()
                .enable_resources_list_changed()
                .enable_tools()
                .build(),
        )
    }

    async fn list_resources(
        &self,
        _request: Option<PaginatedRequestParams>,
        _context: RequestContext<RoleServer>,
    ) -> Result<ListResourcesResult, McpError> {
        Ok(ListResourcesResult::with_all_items(self.resources().await?))
    }

    async fn list_resource_templates(
        &self,
        _request: Option<PaginatedRequestParams>,
        _context: RequestContext<RoleServer>,
    ) -> Result<ListResourceTemplatesResult, McpError> {
        Ok(ListResourceTemplatesResult::with_all_items(vec![
            ResourceTemplate::new("loom://tenants/{tid}/ontology", "ontology"),
            ResourceTemplate::new("loom://tenants/{tid}/stores", "stores"),
            ResourceTemplate::new("loom://tenants/{tid}/stores/{sid}/schema", "schema"),
            ResourceTemplate::new("loom://tenants/{tid}/stores/{sid}/mapping", "mapping"),
            ResourceTemplate::new("loom://tenants/{tid}/stores/{sid}/ingest-spec", "ingest-spec"),
            ResourceTemplate::new("loom://skills/{skill_id}", "skill"),
        ]))
    }

    async fn read_resource(
        &self,
        request: ReadResourceRequestParams,
        _context: RequestContext<RoleServer>,
    ) -> Result<ReadResourceResponse, McpError> {
        let (text, mime) = self.read_uri(&request.uri).await?;
        Ok(ReadResourceResult::new(vec![
            ResourceContents::text(text, request.uri).with_mime_type(mime),
        ])
        .into())
    }

    fn accepted_subscription_filter(&self, requested: &SubscriptionFilter) -> Option<SubscriptionFilter> {
        Some(requested.clone())
    }

    async fn listen(&self, context: SubscriptionContext) -> Result<(), McpError> {
        let mut rx = self.state.events.subscribe();
        loop {
            tokio::select! {
                _ = context.cancelled() => break,
                msg = rx.recv() => {
                    if msg.is_ok() && context.accepted().resources_list_changed == Some(true) {
                        context
                            .sink()
                            .notify_resource_list_changed()
                            .await
                            .map_err(|e| McpError::internal_error(e.to_string(), None))?;
                    }
                }
            }
        }
        Ok(())
    }

    async fn list_tools(
        &self,
        _request: Option<PaginatedRequestParams>,
        _context: RequestContext<RoleServer>,
    ) -> Result<ListToolsResult, McpError> {
        Ok(ListToolsResult::with_all_items(tools()))
    }

    async fn call_tool(
        &self,
        request: CallToolRequestParams,
        _context: RequestContext<RoleServer>,
    ) -> Result<CallToolResponse, McpError> {
        let args = request.arguments.unwrap_or_default();
        if let Some(tool) = tools().into_iter().find(|t| t.name == request.name) {
            if let Err(message) = check_args(&tool.input_schema, &args) {
                return Ok(tool_err("invalid_argument", &message));
            }
        }
        let tenant_id = args
            .get("tenant_id")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string();
        match request.name.as_ref() {
            "list_entity_types" => self.tool_list_entities(&tenant_id).await,
            "list_relationship_types" => self.tool_list_rels(&tenant_id).await,
            "search_entities" => {
                let ty = args.get("type").and_then(|v| v.as_str()).unwrap_or("");
                if ty.is_empty() {
                    return Ok(tool_err("ontology_guard_rejected", "type is required"));
                }
                let filters = args
                    .get("filters")
                    .and_then(|v| v.as_object())
                    .cloned()
                    .unwrap_or_default();
                let limit = args.get("limit").and_then(|v| v.as_i64());
                let query = args.get("query").and_then(|v| v.as_str()).map(str::trim).filter(|q| !q.is_empty());
                self.tool_search(&tenant_id, ty, query, filters, limit).await
            }
            "run_cypher" => {
                let query = args.get("query").and_then(|v| v.as_str()).unwrap_or("");
                let params = args
                    .get("params")
                    .and_then(|v| v.as_object())
                    .cloned()
                    .unwrap_or_default();
                self.tool_cypher(&tenant_id, query, params).await
            }
            _ => Err(McpError::invalid_params("unknown tool", None)),
        }
    }
}

impl LoomMcp {
    async fn load_ctx(&self, tenant_id: &str) -> Result<(crate::domain::Ontology, Vec<crate::domain::Store>, Vec<(String, crate::domain::Mapping)>), McpError> {
        let tenant = self
            .state
            .store
            .get_tenant(tenant_id)
            .await
            .map_err(internal)?
            .ok_or_else(|| McpError::invalid_params("tenant not found", None))?;
        let (ontology, _) = self
            .state
            .store
            .get_ontology(tenant_id)
            .await
            .map_err(internal)?
            .ok_or_else(|| McpError::invalid_params("ontology not found", None))?;
        let _ = tenant;
        let stores = self.state.store.list_stores(tenant_id).await.map_err(internal)?;
        let mappings = self.state.store.list_mappings(tenant_id).await.map_err(internal)?;
        Ok((ontology, stores, mappings))
    }

    async fn attach_live(&self, stores: &[crate::domain::Store]) {
        for store in stores.iter().filter(|s| crate::graph::has_live_adapter(&s.kind)) {
            // 실패한 스토어는 질의가 그 스토어를 쓸 때 store_unavailable이 된다.
            let _ = crate::api::attach_live(&self.state, store).await;
        }
    }

    async fn tool_list_entities(&self, tenant_id: &str) -> Result<CallToolResponse, McpError> {
        let (ontology, stores, mappings) = self.load_ctx(tenant_id).await?;
        let items: Vec<_> = ontology
            .entities
            .iter()
            .filter(|e| hosted(&ontology, &stores, &mappings, &e.name))
            .map(|e| {
                let vector_search = stores.iter().any(|s| {
                    crate::domain::is_vector_store_kind(&s.kind)
                        && s.ontology_version == ontology.ontology_version
                        && s.embedding.is_some()
                        && mappings.iter().any(|(id, m)| id == &s.id && m.hosts_type(&e.name))
                });
                json!({"name": e.name, "id_keys": e.id_keys, "properties": e.properties, "vector_search": vector_search})
            })
            .collect();
        Ok(tool_ok(json!({ "items": items })))
    }

    async fn tool_list_rels(&self, tenant_id: &str) -> Result<CallToolResponse, McpError> {
        let (ontology, stores, mappings) = self.load_ctx(tenant_id).await?;
        let items: Vec<_> = ontology
            .relationships
            .iter()
            .filter(|r| hosted(&ontology, &stores, &mappings, &r.name))
            .map(|r| json!({"name": r.name, "from": r.from, "to": r.to, "properties": r.properties}))
            .collect();
        Ok(tool_ok(json!({ "items": items })))
    }

    async fn tool_search(
        &self,
        tenant_id: &str,
        ty: &str,
        query: Option<&str>,
        filters: JsonObject,
        limit: Option<i64>,
    ) -> Result<CallToolResponse, McpError> {
        let (ontology, stores, mappings) = self.load_ctx(tenant_id).await?;
        self.attach_live(&stores).await;
        let ctx = QueryContext {
            tenant_id,
            ontology: &ontology,
            stores: &stores,
            mappings: &mappings,
            graphs: &self.state.graphs,
        };
        let result = match query {
            Some(text) => match vector_store(&ctx, ty, &filters) {
                Ok(store) => match crate::api::vector_adapter(&self.state, store).await {
                    Ok(adapter) => search_similar(&ctx, store, &adapter, ty, text, &filters, limit).await,
                    Err(err) => Err(err.into()),
                },
                Err(err) => Err(err),
            },
            None => search_entities(&ctx, ty, &filters, limit).await,
        };
        match result {
            Ok(result) => Ok(tool_ok(json!({"columns": result.columns, "rows": result.rows}))),
            Err(err) => Ok(tool_err(&err.code, &err.message)),
        }
    }

    async fn tool_cypher(
        &self,
        tenant_id: &str,
        query: &str,
        params: JsonObject,
    ) -> Result<CallToolResponse, McpError> {
        let (ontology, stores, mappings) = self.load_ctx(tenant_id).await?;
        self.attach_live(&stores).await;
        let ctx = QueryContext {
            tenant_id,
            ontology: &ontology,
            stores: &stores,
            mappings: &mappings,
            graphs: &self.state.graphs,
        };
        match run_cypher(&ctx, query, &params).await {
            Ok(result) => Ok(tool_ok(json!({"columns": result.columns, "rows": result.rows}))),
            Err(err) => Ok(tool_err(&err.code, &err.message)),
        }
    }
}

fn tools() -> Vec<Tool> {
    let schema = |props: Value| -> std::sync::Arc<JsonObject> {
        std::sync::Arc::new(props.as_object().cloned().unwrap_or_default())
    };
    let tenant = json!({"type":"string","description":"Tenant id"});
    vec![
        Tool::new(
            "list_entity_types",
            "List queryable entity types with their id_keys and properties. vector_search is true when search_entities accepts a query for that type.",
            schema(json!({"type":"object","properties":{"tenant_id":tenant},"required":["tenant_id"],"additionalProperties":false})),
        ),
        Tool::new(
            "list_relationship_types",
            "List queryable relationship types with their from and to entity types and properties.",
            schema(json!({"type":"object","properties":{"tenant_id":tenant},"required":["tenant_id"],"additionalProperties":false})),
        ),
        Tool::new(
            "search_entities",
            "Search entities of one type. filters match exact property values. query ranks entities by similarity and needs vector_search on that type. Each result row holds the entity under n.",
            schema(json!({"type":"object","properties":{
                "tenant_id":tenant,
                "type":{"type":"string","description":"Entity type name from list_entity_types"},
                "query":{"type":"string","description":"Natural language text for similarity search"},
                "filters":{"type":"object","description":"Property name to exact value, combined with AND"},
                "limit":{"type":"integer","description":"Maximum rows, default 50, max 100"}
            },"required":["tenant_id","type"],"additionalProperties":false})),
        ),
        Tool::new(
            "run_cypher",
            "Run read-only Cypher over ontology names. Supported: MATCH, OPTIONAL MATCH, WITH, UNWIND, WHERE, RETURN [DISTINCT] item [AS alias], count(), count(DISTINCT x), min(), max(), sum(), avg(), collect(), ORDER BY, SKIP, LIMIT. Conditions: =, <>, <, <=, >, >=, IN, CONTAINS, STARTS WITH, ENDS WITH, IS [NOT] NULL, AND, OR, NOT, parentheses, $params. Every node needs a label on first use and every relationship needs a type, e.g. MATCH (p:Person)-[:WORKS_AT]->(o:Organization) RETURN p.name, o.name. Variable length is at most 3 hops. Default 50 rows, max 100.",
            schema(json!({"type":"object","properties":{
                "tenant_id":tenant,
                "query":{"type":"string","description":"Read-only Cypher query"},
                "params":{"type":"object","description":"Values for $params used in the query"}
            },"required":["tenant_id","query"],"additionalProperties":false})),
        ),
    ]
}

/// 모르는 인자와 타입이 다른 인자를 거부한다. 선택 인자의 null은 생략으로 본다.
fn check_args(schema: &JsonObject, args: &JsonObject) -> Result<(), String> {
    let props = schema["properties"].as_object().unwrap();
    let required = schema["required"].as_array().unwrap();
    for (name, value) in args {
        let Some(def) = props.get(name) else {
            return Err(format!("unknown argument {name}"));
        };
        if value.is_null() && !required.iter().any(|r| r == name) {
            continue;
        }
        let ty = def["type"].as_str().unwrap();
        let fits = match ty {
            "string" => value.is_string(),
            "object" => value.is_object(),
            "integer" => value.is_i64(),
            _ => true,
        };
        if !fits {
            return Err(format!("{name} must be {ty}"));
        }
    }
    Ok(())
}

fn hosted(
    ontology: &crate::domain::Ontology,
    stores: &[crate::domain::Store],
    mappings: &[(String, crate::domain::Mapping)],
    ty: &str,
) -> bool {
    stores.iter().any(|s| {
        s.ontology_version == ontology.ontology_version
            && !crate::domain::is_vector_store_kind(&s.kind)
            && mappings.iter().any(|(id, m)| id == &s.id && m.hosts_type(ty))
    })
}

fn tool_ok(value: Value) -> CallToolResponse {
    CallToolResult::success(vec![ContentBlock::text(value.to_string())]).into()
}

fn tool_err(code: &str, message: &str) -> CallToolResponse {
    CallToolResult::error(vec![ContentBlock::text(
        json!({"error": code, "message": message}).to_string(),
    )])
    .into()
}
