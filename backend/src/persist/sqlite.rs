use super::*;
use super::secret::SecretBox;
use crate::domain::{Mapping, Ontology, Store, StoreConnection, StoreEmbedding, StoreSchema, Tenant};
use sqlx::sqlite::{SqliteConnectOptions, SqlitePoolOptions};
use sqlx::{Row, SqlitePool};
use std::str::FromStr;

const INIT_SQL: &str = include_str!("../../migrations/sqlite/001_init.sql");
const STORE_NAMESPACE_SQL: &str = include_str!("../../migrations/sqlite/002_store_namespace.sql");
const STORE_CONNECTION_SQL: &str = include_str!("../../migrations/sqlite/003_store_connection.sql");
const STORE_EMBEDDING_SQL: &str = include_str!("../../migrations/sqlite/004_store_embedding.sql");
const STORE_COLUMNS: &str = "tenant_id, id, kind, ontology_version, connection_url, connection_user, connection_secret IS NOT NULL AS secret_set, namespace, embedding_url, embedding_model, embedding_secret IS NOT NULL AS embedding_secret_set, revision";

#[derive(Clone)]
pub struct SqliteStore {
    pool: SqlitePool,
    secrets: Option<SecretBox>,
}

fn secret_aad(tenant_id: &str, store_id: &str) -> String {
    format!("{tenant_id}/{store_id}")
}

fn embedding_aad(tenant_id: &str, store_id: &str) -> String {
    format!("{tenant_id}/{store_id}/embedding")
}

impl SqliteStore {
    pub async fn connect(url: &str) -> anyhow::Result<Self> {
        let opts = SqliteConnectOptions::from_str(url)?
            .create_if_missing(true)
            .foreign_keys(true)
            .busy_timeout(std::time::Duration::from_millis(5000));
        let max = if url.contains(":memory:") { 1 } else { 5 };
        let pool = SqlitePoolOptions::new()
            .max_connections(max)
            .connect_with(opts)
            .await?;
        sqlx::query("PRAGMA foreign_keys = ON")
            .execute(&pool)
            .await?;
        sqlx::query("PRAGMA journal_mode = WAL")
            .execute(&pool)
            .await?;
        for stmt in INIT_SQL.split(';') {
            let stmt = stmt.trim();
            if stmt.is_empty() || stmt.starts_with("PRAGMA") {
                continue;
            }
            sqlx::query(stmt).execute(&pool).await?;
        }
        for (column, sql) in [("namespace", STORE_NAMESPACE_SQL), ("connection_url", STORE_CONNECTION_SQL), ("embedding_url", STORE_EMBEDDING_SQL)] {
            let exists: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM pragma_table_info('stores') WHERE name = ?")
                .bind(column)
                .fetch_one(&pool)
                .await?;
            if exists == 0 {
                let mut tx = pool.begin().await?;
                sqlx::raw_sql(sql).execute(&mut *tx).await?;
                tx.commit().await?;
            }
        }
        Ok(Self { pool, secrets: None })
    }

    pub fn with_secret_key(mut self, key: &str) -> anyhow::Result<Self> {
        self.secrets = Some(SecretBox::from_hex(key)?);
        Ok(self)
    }

    pub fn has_secret_key(&self) -> bool {
        self.secrets.is_some()
    }

    fn secret_box(&self) -> anyhow::Result<&SecretBox> {
        self.secrets.as_ref().ok_or_else(|| anyhow::anyhow!("LOOM_SECRET_KEY is not configured"))
    }
}

fn tenant_from_row(row: sqlx::sqlite::SqliteRow) -> Tenant {
    Tenant {
        id: row.get("id"),
        name: row.get("name"),
        ontology_version: row.get("ontology_version"),
        revision: row.get("revision"),
    }
}

fn store_from_row(row: sqlx::sqlite::SqliteRow) -> Store {
    Store {
        id: row.get("id"),
        tenant_id: row.get("tenant_id"),
        kind: row.get("kind"),
        ontology_version: row.get("ontology_version"),
        connection: row.get::<Option<String>, _>("connection_url").map(|url| StoreConnection {
            url,
            user: row.get("connection_user"),
            secret_set: row.get("secret_set"),
        }),
        namespace: row.get("namespace"),
        embedding: row.get::<Option<String>, _>("embedding_url").map(|url| StoreEmbedding {
            url,
            model: row.get::<Option<String>, _>("embedding_model").unwrap_or_default(),
            secret_set: row.get("embedding_secret_set"),
        }),
        revision: row.get("revision"),
    }
}

#[async_trait::async_trait]
impl TenantRepo for SqliteStore {
    async fn list_tenants(&self) -> anyhow::Result<Vec<Tenant>> {
        let rows = sqlx::query("SELECT id, name, ontology_version, revision FROM tenants ORDER BY id")
            .fetch_all(&self.pool)
            .await?;
        Ok(rows.into_iter().map(tenant_from_row).collect())
    }

    async fn get_tenant(&self, id: &str) -> anyhow::Result<Option<Tenant>> {
        let row = sqlx::query("SELECT id, name, ontology_version, revision FROM tenants WHERE id = ?")
            .bind(id)
            .fetch_optional(&self.pool)
            .await?;
        Ok(row.map(tenant_from_row))
    }

    async fn insert_tenant(&self, tenant: &Tenant, ontology: &Ontology) -> anyhow::Result<()> {
        let mut tx = self.pool.begin().await?;
        sqlx::query(
            "INSERT INTO tenants (id, name, ontology_version, revision) VALUES (?, ?, ?, ?)",
        )
        .bind(&tenant.id)
        .bind(&tenant.name)
        .bind(&tenant.ontology_version)
        .bind(tenant.revision)
        .execute(&mut *tx)
        .await?;
        sqlx::query(
            "INSERT INTO ontologies (tenant_id, ontology_version, payload_json, revision) VALUES (?, ?, ?, ?)",
        )
        .bind(&tenant.id)
        .bind(&ontology.ontology_version)
        .bind(serde_json::to_string(ontology)?)
        .bind(1_i64)
        .execute(&mut *tx)
        .await?;
        tx.commit().await?;
        Ok(())
    }

    async fn update_tenant_name(&self, id: &str, name: &str) -> anyhow::Result<()> {
        sqlx::query("UPDATE tenants SET name = ? WHERE id = ?")
            .bind(name)
            .bind(id)
            .execute(&self.pool)
            .await?;
        Ok(())
    }

    async fn delete_tenant(&self, id: &str) -> anyhow::Result<bool> {
        let res = sqlx::query("DELETE FROM tenants WHERE id = ?")
            .bind(id)
            .execute(&self.pool)
            .await?;
        Ok(res.rows_affected() > 0)
    }
}

#[async_trait::async_trait]
impl OntologyRepo for SqliteStore {
    async fn get_ontology(&self, tenant_id: &str) -> anyhow::Result<Option<(Ontology, i64)>> {
        let row = sqlx::query("SELECT payload_json, revision FROM ontologies WHERE tenant_id = ?")
            .bind(tenant_id)
            .fetch_optional(&self.pool)
            .await?;
        match row {
            Some(row) => {
                let payload: String = row.get("payload_json");
                let revision: i64 = row.get("revision");
                Ok(Some((serde_json::from_str(&payload)?, revision)))
            }
            None => Ok(None),
        }
    }

    async fn put_ontology(
        &self,
        tenant_id: &str,
        ontology: &Ontology,
        expected_revision: i64,
    ) -> anyhow::Result<PutOutcome> {
        let mut tx = self.pool.begin().await?;
        let row = sqlx::query("SELECT revision FROM ontologies WHERE tenant_id = ?")
            .bind(tenant_id)
            .fetch_optional(&mut *tx)
            .await?;
        let Some(row) = row else {
            return Ok(PutOutcome::Missing);
        };
        let current: i64 = row.get("revision");
        if current != expected_revision {
            return Ok(PutOutcome::Mismatch);
        }
        let next = current + 1;
        sqlx::query(
            "UPDATE ontologies SET ontology_version = ?, payload_json = ?, revision = ? WHERE tenant_id = ?",
        )
        .bind(&ontology.ontology_version)
        .bind(serde_json::to_string(ontology)?)
        .bind(next)
        .bind(tenant_id)
        .execute(&mut *tx)
        .await?;
        sqlx::query("UPDATE tenants SET ontology_version = ?, revision = ? WHERE id = ?")
            .bind(&ontology.ontology_version)
            .bind(next)
            .bind(tenant_id)
            .execute(&mut *tx)
            .await?;
        tx.commit().await?;
        Ok(PutOutcome::Updated(next))
    }
}

#[async_trait::async_trait]
impl StoreRepo for SqliteStore {
    async fn list_stores(&self, tenant_id: &str) -> anyhow::Result<Vec<Store>> {
        let rows = sqlx::query(&format!(
            "SELECT {STORE_COLUMNS} FROM stores WHERE tenant_id = ? ORDER BY id",
        ))
        .bind(tenant_id)
        .fetch_all(&self.pool)
        .await?;
        Ok(rows.into_iter().map(store_from_row).collect())
    }

    async fn get_store(&self, tenant_id: &str, store_id: &str) -> anyhow::Result<Option<Store>> {
        let row = sqlx::query(&format!(
            "SELECT {STORE_COLUMNS} FROM stores WHERE tenant_id = ? AND id = ?",
        ))
        .bind(tenant_id)
        .bind(store_id)
        .fetch_optional(&self.pool)
        .await?;
        Ok(row.map(store_from_row))
    }

    async fn insert_store(&self, store: &Store) -> anyhow::Result<()> {
        self.insert_store_with_secret(store, None).await
    }

    async fn insert_store_with_secret(&self, store: &Store, secret: Option<&str>) -> anyhow::Result<()> {
        self.insert_store_with_secrets(store, secret, None).await
    }

    async fn insert_store_with_secrets(
        &self,
        store: &Store,
        secret: Option<&str>,
        embedding_secret: Option<&str>,
    ) -> anyhow::Result<()> {
        let embedding_sealed = match embedding_secret {
            Some(s) => Some(self.secret_box()?.seal(&embedding_aad(&store.tenant_id, &store.id), s)?),
            None => None,
        };
        let emb = store.embedding.as_ref();
        let sealed = match secret {
            Some(s) => Some(self.secret_box()?.seal(&secret_aad(&store.tenant_id, &store.id), s)?),
            None => None,
        };
        let conn = store.connection.as_ref();
        sqlx::query(
            "INSERT INTO stores (tenant_id, id, kind, ontology_version, connection_url, connection_user, connection_secret, namespace, embedding_url, embedding_model, embedding_secret, revision) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        )
        .bind(&store.tenant_id)
        .bind(&store.id)
        .bind(&store.kind)
        .bind(&store.ontology_version)
        .bind(conn.map(|c| &c.url))
        .bind(conn.and_then(|c| c.user.as_ref()))
        .bind(sealed)
        .bind(&store.namespace)
        .bind(emb.map(|e| &e.url))
        .bind(emb.map(|e| &e.model))
        .bind(embedding_sealed)
        .bind(store.revision)
        .execute(&self.pool)
        .await?;
        Ok(())
    }

    async fn update_store_connection(
        &self,
        store: &Store,
        secret: SecretUpdate<'_>,
        embedding_secret: SecretUpdate<'_>,
        expected_revision: i64,
        drop_snapshot: bool,
    ) -> anyhow::Result<PutOutcome> {
        let (replace, sealed) = match secret {
            SecretUpdate::Keep => (false, None),
            SecretUpdate::Clear => (true, None),
            SecretUpdate::Set(s) => (true, Some(self.secret_box()?.seal(&secret_aad(&store.tenant_id, &store.id), s)?)),
        };
        let (emb_replace, emb_sealed) = match embedding_secret {
            SecretUpdate::Keep => (false, None),
            SecretUpdate::Clear => (true, None),
            SecretUpdate::Set(s) => (true, Some(self.secret_box()?.seal(&embedding_aad(&store.tenant_id, &store.id), s)?)),
        };
        let emb = store.embedding.as_ref();
        let conn = store.connection.as_ref();
        let mut tx = self.pool.begin().await?;
        let res = sqlx::query(
            "UPDATE stores SET connection_url = ?, connection_user = ?, namespace = ?,
             connection_secret = CASE WHEN ? THEN ? ELSE connection_secret END,
             embedding_url = ?, embedding_model = ?,
             embedding_secret = CASE WHEN ? THEN ? ELSE embedding_secret END, revision = revision + 1
             WHERE tenant_id = ? AND id = ? AND revision = ?",
        )
        .bind(conn.map(|c| &c.url))
        .bind(conn.and_then(|c| c.user.as_ref()))
        .bind(&store.namespace)
        .bind(replace)
        .bind(sealed)
        .bind(emb.map(|e| &e.url))
        .bind(emb.map(|e| &e.model))
        .bind(emb_replace)
        .bind(emb_sealed)
        .bind(&store.tenant_id)
        .bind(&store.id)
        .bind(expected_revision)
        .execute(&mut *tx)
        .await?;
        if res.rows_affected() == 0 {
            return Ok(PutOutcome::Mismatch);
        }
        if drop_snapshot {
            sqlx::query("DELETE FROM store_schema_snapshots WHERE tenant_id = ? AND store_id = ?")
                .bind(&store.tenant_id)
                .bind(&store.id)
                .execute(&mut *tx)
                .await?;
        }
        tx.commit().await?;
        Ok(PutOutcome::Updated(expected_revision + 1))
    }

    async fn store_secret(&self, tenant_id: &str, store_id: &str) -> anyhow::Result<Option<String>> {
        let sealed: Option<Option<Vec<u8>>> =
            sqlx::query_scalar("SELECT connection_secret FROM stores WHERE tenant_id = ? AND id = ?")
                .bind(tenant_id)
                .bind(store_id)
                .fetch_optional(&self.pool)
                .await?;
        match sealed.flatten() {
            Some(sealed) => Ok(Some(self.secret_box()?.open(&secret_aad(tenant_id, store_id), &sealed)?)),
            None => Ok(None),
        }
    }

    async fn embedding_secret(&self, tenant_id: &str, store_id: &str) -> anyhow::Result<Option<String>> {
        let sealed: Option<Option<Vec<u8>>> =
            sqlx::query_scalar("SELECT embedding_secret FROM stores WHERE tenant_id = ? AND id = ?")
                .bind(tenant_id)
                .bind(store_id)
                .fetch_optional(&self.pool)
                .await?;
        match sealed.flatten() {
            Some(sealed) => Ok(Some(self.secret_box()?.open(&embedding_aad(tenant_id, store_id), &sealed)?)),
            None => Ok(None),
        }
    }

    async fn update_store_pin(
        &self,
        tenant_id: &str,
        store_id: &str,
        ontology_version: &str,
    ) -> anyhow::Result<Option<Store>> {
        sqlx::query(
            "UPDATE stores SET ontology_version = ?, revision = revision + 1 WHERE tenant_id = ? AND id = ?",
        )
        .bind(ontology_version)
        .bind(tenant_id)
        .bind(store_id)
        .execute(&self.pool)
        .await?;
        self.get_store(tenant_id, store_id).await
    }

    async fn delete_store(&self, tenant_id: &str, store_id: &str) -> anyhow::Result<bool> {
        let res = sqlx::query("DELETE FROM stores WHERE tenant_id = ? AND id = ?")
            .bind(tenant_id)
            .bind(store_id)
            .execute(&self.pool)
            .await?;
        Ok(res.rows_affected() > 0)
    }

    async fn get_snapshot(
        &self,
        tenant_id: &str,
        store_id: &str,
    ) -> anyhow::Result<Option<StoreSchema>> {
        let row = sqlx::query(
            "SELECT payload_json FROM store_schema_snapshots WHERE tenant_id = ? AND store_id = ?",
        )
        .bind(tenant_id)
        .bind(store_id)
        .fetch_optional(&self.pool)
        .await?;
        match row {
            Some(row) => {
                let payload: String = row.get("payload_json");
                Ok(Some(serde_json::from_str(&payload)?))
            }
            None => Ok(None),
        }
    }

    async fn put_snapshot(
        &self,
        tenant_id: &str,
        store_id: &str,
        schema: &StoreSchema,
    ) -> anyhow::Result<bool> {
        let exists = self.get_snapshot(tenant_id, store_id).await?.is_some();
        sqlx::query(
            "INSERT INTO store_schema_snapshots (tenant_id, store_id, payload_json, captured_at) VALUES (?, ?, ?, ?)
             ON CONFLICT(tenant_id, store_id) DO UPDATE SET payload_json = excluded.payload_json, captured_at = excluded.captured_at",
        )
        .bind(tenant_id)
        .bind(store_id)
        .bind(serde_json::to_string(schema)?)
        .bind(&schema.captured_at)
        .execute(&self.pool)
        .await?;
        Ok(!exists)
    }
}

#[async_trait::async_trait]
impl MappingRepo for SqliteStore {
    async fn get_mapping(
        &self,
        tenant_id: &str,
        store_id: &str,
    ) -> anyhow::Result<Option<(Mapping, i64)>> {
        let row = sqlx::query(
            "SELECT payload_json, revision FROM mappings WHERE tenant_id = ? AND store_id = ?",
        )
        .bind(tenant_id)
        .bind(store_id)
        .fetch_optional(&self.pool)
        .await?;
        match row {
            Some(row) => {
                let payload: String = row.get("payload_json");
                let revision: i64 = row.get("revision");
                Ok(Some((serde_json::from_str(&payload)?, revision)))
            }
            None => Ok(None),
        }
    }

    async fn list_mappings(&self, tenant_id: &str) -> anyhow::Result<Vec<(String, Mapping)>> {
        let rows = sqlx::query("SELECT store_id, payload_json FROM mappings WHERE tenant_id = ?")
            .bind(tenant_id)
            .fetch_all(&self.pool)
            .await?;
        let mut out = Vec::new();
        for row in rows {
            let store_id: String = row.get("store_id");
            let payload: String = row.get("payload_json");
            out.push((store_id, serde_json::from_str(&payload)?));
        }
        Ok(out)
    }

    async fn put_mapping(
        &self,
        tenant_id: &str,
        mapping: &Mapping,
        expected_revision: Option<i64>,
    ) -> anyhow::Result<Option<i64>> {
        let mut tx = self.pool.begin().await?;
        let existing = sqlx::query(
            "SELECT revision FROM mappings WHERE tenant_id = ? AND store_id = ?",
        )
        .bind(tenant_id)
        .bind(&mapping.store_id)
        .fetch_optional(&mut *tx)
        .await?;
        let next = match (existing, expected_revision) {
            (None, _) => {
                sqlx::query(
                    "INSERT INTO mappings (tenant_id, store_id, ontology_version, payload_json, revision) VALUES (?, ?, ?, ?, 1)",
                )
                .bind(tenant_id)
                .bind(&mapping.store_id)
                .bind(&mapping.ontology_version)
                .bind(serde_json::to_string(mapping)?)
                .execute(&mut *tx)
                .await?;
                1
            }
            (Some(row), Some(expected)) => {
                let current: i64 = row.get("revision");
                if current != expected {
                    return Ok(None);
                }
                let next = current + 1;
                sqlx::query(
                    "UPDATE mappings SET ontology_version = ?, payload_json = ?, revision = ? WHERE tenant_id = ? AND store_id = ?",
                )
                .bind(&mapping.ontology_version)
                .bind(serde_json::to_string(mapping)?)
                .bind(next)
                .bind(tenant_id)
                .bind(&mapping.store_id)
                .execute(&mut *tx)
                .await?;
                next
            }
            (Some(_), None) => return Ok(None),
        };
        sqlx::query(
            "UPDATE stores SET ontology_version = ?, revision = revision + 1 WHERE tenant_id = ? AND id = ?",
        )
        .bind(&mapping.ontology_version)
        .bind(tenant_id)
        .bind(&mapping.store_id)
        .execute(&mut *tx)
        .await?;
        tx.commit().await?;
        Ok(Some(next))
    }

    async fn delete_mapping(&self, tenant_id: &str, store_id: &str) -> anyhow::Result<bool> {
        let res = sqlx::query("DELETE FROM mappings WHERE tenant_id = ? AND store_id = ?")
            .bind(tenant_id)
            .bind(store_id)
            .execute(&self.pool)
            .await?;
        Ok(res.rows_affected() > 0)
    }
}
