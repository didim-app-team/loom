use super::StoreUnavailable;
use crate::domain::{SchemaLabel, SchemaProp, Store, StoreEmbedding, StoreSchema};
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::OnceLock;
use std::time::Duration;

pub(super) const TIMEOUT: Duration = Duration::from_secs(15);
const SAMPLE: usize = 100;

fn client() -> &'static reqwest::Client {
    static CLIENT: OnceLock<reqwest::Client> = OnceLock::new();
    CLIENT.get_or_init(|| {
        reqwest::Client::builder()
            .timeout(TIMEOUT)
            .redirect(reqwest::redirect::Policy::none())
            .build()
            .expect("http client")
    })
}

pub struct QdrantAdapter {
    store_id: String,
    url: String,
    collection: String,
    secret: Option<String>,
    embedding: Option<(StoreEmbedding, Option<String>)>,
}

impl QdrantAdapter {
    pub fn new(store: &Store, secret: Option<String>, embedding_secret: Option<String>) -> Option<Self> {
        Some(Self {
            store_id: store.id.clone(),
            url: store.connection.as_ref()?.url.trim_end_matches('/').to_string(),
            collection: store.namespace.clone()?,
            secret,
            embedding: store.embedding.clone().map(|e| (e, embedding_secret)),
        })
    }

    fn fail(&self, err: impl std::fmt::Display) -> StoreUnavailable {
        tracing::warn!(store = %self.store_id, "qdrant: {err}");
        StoreUnavailable(self.store_id.clone())
    }

    async fn send(&self, req: reqwest::RequestBuilder) -> Result<Value, StoreUnavailable> {
        let res = req.send().await.map_err(|e| self.fail(e))?;
        let status = res.status();
        if !status.is_success() {
            let body = res.text().await.unwrap_or_default();
            return Err(self.fail(format!("{status}: {}", body.chars().take(300).collect::<String>())));
        }
        res.json().await.map_err(|e| self.fail(e))
    }

    async fn call(&self, method: reqwest::Method, path: &str, body: Option<Value>) -> Result<Value, StoreUnavailable> {
        let mut req = client().request(method, format!("{}/collections/{}{path}", self.url, self.collection));
        if let Some(secret) = &self.secret {
            req = req.header("api-key", secret);
        }
        if let Some(body) = body {
            req = req.json(&body);
        }
        let mut out = self.send(req).await?;
        Ok(out.get_mut("result").map(Value::take).unwrap_or(Value::Null))
    }

    pub async fn introspect(&self, type_field: Option<&str>) -> Result<StoreSchema, StoreUnavailable> {
        self.call(reqwest::Method::GET, "", None).await?;
        let page = self
            .call(
                reqwest::Method::POST,
                "/points/scroll",
                Some(json!({"limit": SAMPLE, "with_payload": true, "with_vector": false})),
            )
            .await?;
        let mut labels: BTreeMap<String, BTreeMap<String, BTreeSet<String>>> = BTreeMap::new();
        if type_field.is_none() {
            labels.entry(self.collection.clone()).or_default();
        }
        for point in page["points"].as_array().into_iter().flatten() {
            let Some(payload) = point["payload"].as_object() else { continue };
            let label = match type_field {
                Some(field) => match payload.get(field).and_then(Value::as_str) {
                    Some(v) => v.to_string(),
                    None => continue,
                },
                None => self.collection.clone(),
            };
            let props = labels.entry(label).or_default();
            for (k, v) in payload {
                if !v.is_null() {
                    props.entry(k.clone()).or_default().insert(super::json_type(v));
                }
            }
        }
        Ok(StoreSchema {
            store_id: self.store_id.clone(),
            captured_at: chrono::Utc::now().to_rfc3339_opts(chrono::SecondsFormat::Secs, true),
            labels: labels
                .into_iter()
                .map(|(name, props)| SchemaLabel {
                    name,
                    properties: props
                        .into_iter()
                        .map(|(name, types)| SchemaProp { name, types: types.into_iter().collect() })
                        .collect(),
                    key_candidates: vec![],
                })
                .collect(),
            relationship_types: vec![],
        })
    }

    async fn embed(&self, text: &str) -> Result<Value, StoreUnavailable> {
        embed(self.embedding.as_ref(), text).await.map_err(|e| self.fail(e))
    }

    /// 유사도 순으로 후보 포인트의 payload를 돌려준다.
    pub async fn candidates(
        &self,
        text: &str,
        vector_name: Option<&str>,
        type_filter: Option<(&str, &str)>,
        fields: &[&str],
        limit: usize,
    ) -> Result<Vec<Map<String, Value>>, StoreUnavailable> {
        let mut body = json!({"query": self.embed(text).await?, "limit": limit, "with_payload": fields});
        if let Some(name) = vector_name {
            body["using"] = json!(name);
        }
        if let Some((field, value)) = type_filter {
            body["filter"] = json!({"must": [{"key": field, "match": {"value": value}}]});
        }
        let mut result = self.call(reqwest::Method::POST, "/points/query", Some(body)).await?;
        let Some(Value::Array(points)) = result.get_mut("points").map(Value::take) else {
            return Err(self.fail("invalid query response"));
        };
        Ok(points
            .into_iter()
            .filter_map(|mut p| match p.get_mut("payload").map(Value::take) {
                Some(Value::Object(payload)) => Some(payload),
                _ => None,
            })
            .collect())
    }
}

pub(super) async fn embed(embedding: Option<&(StoreEmbedding, Option<String>)>, text: &str) -> Result<Value, String> {
    let (emb, secret) = embedding.ok_or("embedding is not configured")?;
    let mut req = client()
        .post(format!("{}/embeddings", emb.url.trim_end_matches('/')))
        .json(&json!({"model": emb.model, "input": text}));
    if let Some(secret) = secret {
        req = req.bearer_auth(secret);
    }
    let res = req.send().await.map_err(|e| e.to_string())?;
    let status = res.status();
    if !status.is_success() {
        let body = res.text().await.unwrap_or_default();
        return Err(format!("{status}: {}", body.chars().take(300).collect::<String>()));
    }
    let mut out: Value = res.json().await.map_err(|e| e.to_string())?;
    let vector = out.pointer_mut("/data/0/embedding").map(Value::take).unwrap_or(Value::Null);
    if !vector.as_array().is_some_and(|v| !v.is_empty() && v.iter().all(Value::is_number)) {
        return Err("invalid embedding response".into());
    }
    Ok(vector)
}
