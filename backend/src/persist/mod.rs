mod secret;
mod sqlite;

pub use sqlite::SqliteStore;

use crate::domain::{Mapping, Ontology, Store, StoreSchema, Tenant};
use async_trait::async_trait;

#[async_trait]
pub trait TenantRepo: Send + Sync {
    async fn list_tenants(&self) -> anyhow::Result<Vec<Tenant>>;
    async fn get_tenant(&self, id: &str) -> anyhow::Result<Option<Tenant>>;
    async fn insert_tenant(&self, tenant: &Tenant, ontology: &Ontology) -> anyhow::Result<()>;
    async fn update_tenant_name(&self, id: &str, name: &str) -> anyhow::Result<()>;
    async fn delete_tenant(&self, id: &str) -> anyhow::Result<bool>;
}

#[async_trait]
pub trait OntologyRepo: Send + Sync {
    async fn get_ontology(&self, tenant_id: &str) -> anyhow::Result<Option<(Ontology, i64)>>;
    async fn put_ontology(
        &self,
        tenant_id: &str,
        ontology: &Ontology,
        expected_revision: i64,
    ) -> anyhow::Result<PutOutcome>;
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PutOutcome {
    Missing,
    Mismatch,
    Updated(i64),
}

#[derive(Clone, Copy)]
pub enum SecretUpdate<'a> {
    Keep,
    Set(&'a str),
    Clear,
}

#[async_trait]
pub trait StoreRepo: Send + Sync {
    async fn list_stores(&self, tenant_id: &str) -> anyhow::Result<Vec<Store>>;
    async fn get_store(&self, tenant_id: &str, store_id: &str) -> anyhow::Result<Option<Store>>;
    async fn insert_store(&self, store: &Store) -> anyhow::Result<()>;
    async fn insert_store_with_secret(&self, store: &Store, secret: Option<&str>) -> anyhow::Result<()>;
    async fn insert_store_with_secrets(
        &self,
        store: &Store,
        secret: Option<&str>,
        embedding_secret: Option<&str>,
    ) -> anyhow::Result<()>;
    async fn update_store_connection(
        &self,
        store: &Store,
        secret: SecretUpdate<'_>,
        embedding_secret: SecretUpdate<'_>,
        expected_revision: i64,
        drop_snapshot: bool,
    ) -> anyhow::Result<PutOutcome>;
    async fn store_secret(&self, tenant_id: &str, store_id: &str) -> anyhow::Result<Option<String>>;
    async fn embedding_secret(&self, tenant_id: &str, store_id: &str) -> anyhow::Result<Option<String>>;
    async fn update_store_pin(
        &self,
        tenant_id: &str,
        store_id: &str,
        ontology_version: &str,
    ) -> anyhow::Result<Option<Store>>;
    async fn delete_store(&self, tenant_id: &str, store_id: &str) -> anyhow::Result<bool>;
    async fn get_snapshot(
        &self,
        tenant_id: &str,
        store_id: &str,
    ) -> anyhow::Result<Option<StoreSchema>>;
    async fn put_snapshot(
        &self,
        tenant_id: &str,
        store_id: &str,
        schema: &StoreSchema,
    ) -> anyhow::Result<bool>;
}

#[async_trait]
pub trait MappingRepo: Send + Sync {
    async fn get_mapping(
        &self,
        tenant_id: &str,
        store_id: &str,
    ) -> anyhow::Result<Option<(Mapping, i64)>>;
    async fn list_mappings(&self, tenant_id: &str) -> anyhow::Result<Vec<(String, Mapping)>>;
    async fn put_mapping(
        &self,
        tenant_id: &str,
        mapping: &Mapping,
        expected_revision: Option<i64>,
    ) -> anyhow::Result<Option<i64>>;
    async fn delete_mapping(&self, tenant_id: &str, store_id: &str) -> anyhow::Result<bool>;
}
