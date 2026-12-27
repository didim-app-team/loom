use crate::api::AppState;
use crate::domain::build_ingest_spec;
use crate::persist::{MappingRepo, OntologyRepo, StoreRepo, TenantRepo};
use rmcp::model::*;
use rmcp::service::{RequestContext, SubscriptionContext};
use rmcp::{ErrorData as McpError, RoleServer, ServerHandler};
use serde_json::json;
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
                let stores = self.state.store.list_stores(tid).await.map_err(internal)?;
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
}
