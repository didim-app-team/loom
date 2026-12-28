use super::qdrant::{embed, TIMEOUT};
use super::StoreUnavailable;
use crate::domain::{SchemaLabel, SchemaProp, Store, StoreEmbedding, StoreSchema};
use serde_json::{Map, Value};
use sqlx::postgres::{PgConnectOptions, PgConnection};
use sqlx::{Connection, Executor, Row};
use std::collections::BTreeMap;
use std::future::Future;

pub struct PgvectorAdapter {
    store_id: String,
    options: PgConnectOptions,
    schema: Option<String>,
    embedding: Option<(StoreEmbedding, Option<String>)>,
}

fn ident(name: &str) -> String {
    format!("\"{}\"", name.replace('"', "\"\""))
}

fn column_type(ty: &str) -> &'static str {
    match ty {
        "int2" | "int4" | "int8" => "int",
        "float4" | "float8" | "numeric" => "float",
        "bool" => "bool",
        "date" => "date",
        "timestamp" | "timestamptz" => "datetime",
        "vector" | "halfvec" => "vector",
        _ => "string",
    }
}

fn distance_op(opclass: Option<&str>) -> &'static str {
    let name = opclass.unwrap_or("");
    if name.ends_with("_l2_ops") {
        "<->"
    } else if name.ends_with("_ip_ops") {
        "<#>"
    } else if name.ends_with("_l1_ops") {
        "<+>"
    } else {
        "<=>"
    }
}

impl PgvectorAdapter {
    pub fn new(store: &Store, secret: Option<String>, embedding_secret: Option<String>) -> Option<Self> {
        let conn = store.connection.as_ref()?;
        let mut options = conn.url.parse::<PgConnectOptions>().ok()?.username(conn.user.as_deref()?);
        options = options.password(secret.as_deref().unwrap_or(""));
        Some(Self {
            store_id: store.id.clone(),
            options,
            schema: store.namespace.clone(),
            embedding: store.embedding.clone().map(|e| (e, embedding_secret)),
        })
    }

    fn fail(&self, err: impl std::fmt::Display) -> StoreUnavailable {
        tracing::warn!(store = %self.store_id, "pgvector: {err}");
        StoreUnavailable(self.store_id.clone())
    }

    async fn bounded<T>(&self, work: impl Future<Output = anyhow::Result<T>>) -> Result<T, StoreUnavailable> {
        match tokio::time::timeout(TIMEOUT, work).await {
            Ok(result) => result.map_err(|e| self.fail(e)),
            Err(e) => Err(self.fail(e)),
        }
    }

    /// 읽기 전용 트랜잭션을 열고 대상 스키마와 `vector` 확장 스키마를 돌려준다.
    async fn open(&self) -> anyhow::Result<(PgConnection, String, String)> {
        let mut db = PgConnection::connect_with(&self.options).await?;
        db.execute("BEGIN READ ONLY; SET LOCAL statement_timeout = '15s'").await?;
        let row = sqlx::query(
            "SELECT COALESCE($1, current_schema())::text,
                    (SELECT n.nspname::text FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
                     WHERE e.extname = 'vector')",
        )
        .bind(self.schema.as_deref())
        .fetch_one(&mut db)
        .await?;
        let schema: Option<String> = row.try_get(0)?;
        let ext: Option<String> = row.try_get(1)?;
        let schema = schema.ok_or_else(|| anyhow::anyhow!("no schema"))?;
        let ext = ext.ok_or_else(|| anyhow::anyhow!("vector extension is not installed"))?;
        Ok((db, schema, ext))
    }

    pub async fn introspect(&self) -> Result<StoreSchema, StoreUnavailable> {
        self.bounded(async {
            let (mut db, schema, _) = self.open().await?;
            let exists: bool = sqlx::query_scalar("SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = $1)")
                .bind(&schema)
                .fetch_one(&mut db)
                .await?;
            anyhow::ensure!(exists, "schema {schema} not found");
            let rows = sqlx::query(
                "SELECT c.relname::text, a.attname::text, t.typname::text,
                        COALESCE(a.attnum = ANY (i.indkey), false)
                 FROM pg_class c
                 JOIN pg_namespace n ON n.oid = c.relnamespace
                 JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
                 JOIN pg_type t ON t.oid = a.atttypid
                 LEFT JOIN pg_index i ON i.indrelid = c.oid AND i.indisprimary
                 WHERE n.nspname = $1 AND c.relkind IN ('r', 'p', 'v', 'm', 'f') AND NOT c.relispartition
                 ORDER BY c.relname, a.attnum",
            )
            .bind(&schema)
            .fetch_all(&mut db)
            .await?;
            let mut labels: BTreeMap<String, SchemaLabel> = BTreeMap::new();
            for row in rows {
                let table: String = row.try_get(0)?;
                let column: String = row.try_get(1)?;
                let ty: String = row.try_get(2)?;
                let key: bool = row.try_get(3)?;
                let label = labels.entry(table.clone()).or_insert_with(|| SchemaLabel {
                    name: table,
                    properties: vec![],
                    key_candidates: vec![],
                });
                if key {
                    label.key_candidates.push(column.clone());
                }
                label.properties.push(SchemaProp { name: column, types: vec![column_type(&ty).into()] });
            }
            Ok(StoreSchema {
                store_id: self.store_id.clone(),
                captured_at: chrono::Utc::now().to_rfc3339_opts(chrono::SecondsFormat::Secs, true),
                labels: labels.into_values().collect(),
                relationship_types: vec![],
            })
        })
        .await
    }

    /// 유사도 순으로 후보 행의 컬럼 값을 돌려준다.
    pub async fn candidates(
        &self,
        text: &str,
        table: &str,
        vector_name: Option<&str>,
        fields: &[&str],
        limit: usize,
    ) -> Result<Vec<Map<String, Value>>, StoreUnavailable> {
        let vector = embed(self.embedding.as_ref(), text).await.map_err(|e| self.fail(e))?;
        self.bounded(async {
            let (mut db, schema, ext) = self.open().await?;
            let columns = sqlx::query(
                "SELECT a.attname::text, t.typname::text,
                        (SELECT oc.opcname::text FROM pg_index i
                         JOIN pg_class ic ON ic.oid = i.indexrelid
                         JOIN pg_am am ON am.oid = ic.relam
                         JOIN pg_opclass oc ON oc.oid = i.indclass[0]
                         WHERE i.indrelid = c.oid AND i.indkey[0] = a.attnum AND i.indisvalid
                           AND am.amname IN ('hnsw', 'ivfflat')
                         ORDER BY i.indexrelid LIMIT 1)
                 FROM pg_class c
                 JOIN pg_namespace n ON n.oid = c.relnamespace
                 JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
                 JOIN pg_type t ON t.oid = a.atttypid
                 JOIN pg_namespace tn ON tn.oid = t.typnamespace
                 WHERE n.nspname = $1 AND c.relname = $2 AND tn.nspname = $3
                   AND t.typname IN ('vector', 'halfvec') AND ($4::text IS NULL OR a.attname = $4)",
            )
            .bind(&schema)
            .bind(table)
            .bind(&ext)
            .bind(vector_name)
            .fetch_all(&mut db)
            .await?;
            anyhow::ensure!(columns.len() == 1, "expected one vector column on {table}, found {}", columns.len());
            let column: String = columns[0].try_get(0)?;
            let ty: String = columns[0].try_get(1)?;
            let opclass: Option<String> = columns[0].try_get(2)?;

            let ef = limit.clamp(40, 1000).to_string();
            sqlx::query("SELECT set_config('hnsw.ef_search', $1, true)").bind(ef).execute(&mut db).await?;

            let ext = ident(&ext);
            let column = ident(&column);
            let keys = fields.iter().map(|f| format!("to_jsonb({})", ident(f))).collect::<Vec<_>>().join(", ");
            let sql = format!(
                "SELECT jsonb_build_array({keys})::text FROM {}.{} WHERE {column} IS NOT NULL
                 ORDER BY {column} OPERATOR({ext}.{}) $1::text::{ext}.{} LIMIT $2",
                ident(&schema),
                ident(table),
                distance_op(opclass.as_deref()),
                ident(&ty),
            );
            let rows: Vec<String> =
                sqlx::query_scalar(&sql).bind(vector.to_string()).bind(limit as i64).fetch_all(&mut db).await?;
            rows.iter()
                .map(|row| {
                    let values: Vec<Value> = serde_json::from_str(row)?;
                    Ok(fields.iter().map(|f| f.to_string()).zip(values).collect())
                })
                .collect()
        })
        .await
    }
}
