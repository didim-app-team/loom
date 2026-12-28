pub mod fragment;
mod neo4j;
mod pgvector;
mod qdrant;

pub use neo4j::{Neo4jAdapter, StoreUnavailable};
pub use pgvector::PgvectorAdapter;
pub use qdrant::QdrantAdapter;

pub enum VectorAdapter {
    Qdrant(QdrantAdapter),
    Pgvector(PgvectorAdapter),
}

impl VectorAdapter {
    pub fn new(store: &Store, secret: Option<String>, embedding_secret: Option<String>) -> Option<Self> {
        match store.kind.as_str() {
            "qdrant" => QdrantAdapter::new(store, secret, embedding_secret).map(Self::Qdrant),
            "pgvector" => PgvectorAdapter::new(store, secret, embedding_secret).map(Self::Pgvector),
            _ => None,
        }
    }

    pub async fn introspect(&self, type_field: Option<&str>) -> Result<StoreSchema, StoreUnavailable> {
        match self {
            Self::Qdrant(a) => a.introspect(type_field).await,
            Self::Pgvector(a) => a.introspect().await,
        }
    }

    pub async fn candidates(
        &self,
        text: &str,
        label: &str,
        vector: &crate::domain::VectorMapping,
        fields: &[&str],
        limit: usize,
    ) -> Result<Vec<Map<String, Value>>, StoreUnavailable> {
        let name = vector.vector_name.as_deref();
        match self {
            Self::Qdrant(a) => a.candidates(text, name, vector.type_field.as_deref().map(|f| (f, label)), fields, limit).await,
            Self::Pgvector(a) => a.candidates(text, label, name, fields, limit).await,
        }
    }
}

use crate::domain::{SchemaLabel, SchemaProp, SchemaRel, Store, StoreSchema};
use serde_json::{Map, Value};
use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::sync::{Arc, Mutex};

#[derive(Debug, Clone, Default)]
pub struct CypherCaps {
    pub r#match: bool,
    pub r#where: bool,
    pub ret: bool,
    pub distinct: bool,
    pub count: bool,
    pub order: bool,
    pub skip: bool,
    pub limit: bool,
    pub param: bool,
    pub optional_match: bool,
    pub with: bool,
    pub unwind: bool,
    pub or: bool,
    pub var_length: bool,
    pub unwind_bind_rows: bool,
}

impl CypherCaps {
    pub fn memory_m7a() -> Self {
        Self::memory_m7b()
    }

    pub fn memory_m7b() -> Self {
        Self {
            r#match: true,
            r#where: true,
            ret: true,
            distinct: true,
            count: true,
            order: true,
            skip: true,
            limit: true,
            param: true,
            optional_match: true,
            with: true,
            unwind: true,
            or: true,
            var_length: true,
            unwind_bind_rows: true,
        }
    }
}

#[derive(Debug, Clone)]
pub struct MemoryNode {
    pub label: String,
    pub props: Map<String, Value>,
}

#[derive(Debug, Clone)]
pub struct MemoryRel {
    pub rel_type: String,
    pub from: usize,
    pub to: usize,
    pub props: Map<String, Value>,
}

#[derive(Debug, Clone, Default)]
pub struct MemoryGraph {
    pub nodes: Vec<MemoryNode>,
    pub rels: Vec<MemoryRel>,
}

pub fn has_live_adapter(kind: &str) -> bool {
    matches!(kind, "neo4j" | "memgraph" | "puppygraph" | "hydradb")
}

type LiveAdapters = HashMap<(String, String), Arc<Neo4jAdapter>>;

#[derive(Clone, Default)]
pub struct MemoryHub {
    inner: Arc<Mutex<HashMap<(String, String), MemoryGraph>>>,
    live: Arc<Mutex<LiveAdapters>>,
}

impl MemoryHub {
    pub fn attach_live(&self, store: &Store, secret: Option<String>) -> Result<Arc<Neo4jAdapter>, StoreUnavailable> {
        let next = Neo4jAdapter::new(store, secret).ok_or_else(|| StoreUnavailable(store.id.clone()))?;
        let mut live = self.live.lock().unwrap();
        let key = (store.tenant_id.clone(), store.id.clone());
        if let Some(current) = live.get(&key).filter(|c| c.same_target(&next)) {
            return Ok(current.clone());
        }
        let next = Arc::new(next);
        live.insert(key, next.clone());
        Ok(next)
    }

    pub fn live(&self, tenant_id: &str, store_id: &str) -> Result<Arc<Neo4jAdapter>, StoreUnavailable> {
        self.live
            .lock()
            .unwrap()
            .get(&(tenant_id.into(), store_id.into()))
            .cloned()
            .ok_or_else(|| StoreUnavailable(store_id.into()))
    }

    pub fn detach_live(&self, tenant_id: &str, store_id: &str) {
        self.live.lock().unwrap().remove(&(tenant_id.into(), store_id.into()));
    }

    pub fn seed(&self, tenant_id: &str, store_id: &str, graph: MemoryGraph) {
        self.inner
            .lock()
            .unwrap()
            .insert((tenant_id.into(), store_id.into()), graph);
    }

    pub fn get(&self, tenant_id: &str, store_id: &str) -> MemoryGraph {
        self.inner
            .lock()
            .unwrap()
            .get(&(tenant_id.into(), store_id.into()))
            .cloned()
            .unwrap_or_default()
    }

    pub fn remove(&self, tenant_id: &str, store_id: &str) {
        self.inner
            .lock()
            .unwrap()
            .remove(&(tenant_id.into(), store_id.into()));
        self.detach_live(tenant_id, store_id);
    }
}

pub trait GraphAdapter: Send + Sync {
    fn kind(&self) -> &'static str;
    fn capabilities(&self) -> CypherCaps;
    fn introspect(&self, store_id: &str) -> StoreSchema;
}

pub struct MemoryAdapter {
    graph: MemoryGraph,
}

impl MemoryAdapter {
    pub fn new(graph: MemoryGraph) -> Self {
        Self { graph }
    }
}

impl GraphAdapter for MemoryAdapter {
    fn kind(&self) -> &'static str {
        "memory"
    }

    fn capabilities(&self) -> CypherCaps {
        CypherCaps::memory_m7b()
    }

    fn introspect(&self, store_id: &str) -> StoreSchema {
        let mut labels: BTreeMap<String, BTreeMap<String, BTreeSet<String>>> = BTreeMap::new();
        for node in &self.graph.nodes {
            let entry = labels.entry(node.label.clone()).or_default();
            for (k, v) in &node.props {
                entry.entry(k.clone()).or_default().insert(json_type(v));
            }
        }
        let mut rels: BTreeMap<String, (BTreeSet<String>, BTreeSet<String>, BTreeMap<String, BTreeSet<String>>)> =
            BTreeMap::new();
        for rel in &self.graph.rels {
            let from = self
                .graph
                .nodes
                .get(rel.from)
                .map(|n| n.label.clone())
                .unwrap_or_default();
            let to = self
                .graph
                .nodes
                .get(rel.to)
                .map(|n| n.label.clone())
                .unwrap_or_default();
            let entry = rels
                .entry(rel.rel_type.clone())
                .or_insert_with(|| (BTreeSet::new(), BTreeSet::new(), BTreeMap::new()));
            if !from.is_empty() {
                entry.0.insert(from);
            }
            if !to.is_empty() {
                entry.1.insert(to);
            }
            for (k, v) in &rel.props {
                entry.2.entry(k.clone()).or_default().insert(json_type(v));
            }
        }
        StoreSchema {
            store_id: store_id.into(),
            captured_at: chrono::Utc::now().to_rfc3339_opts(chrono::SecondsFormat::Secs, true),
            labels: labels
                .into_iter()
                .map(|(name, props)| SchemaLabel {
                    key_candidates: props.keys().cloned().collect(),
                    properties: props
                        .into_iter()
                        .map(|(n, types)| SchemaProp {
                            name: n,
                            types: types.into_iter().collect(),
                        })
                        .collect(),
                    name,
                })
                .collect(),
            relationship_types: rels
                .into_iter()
                .map(|(name, (from_labels, to_labels, props))| SchemaRel {
                    name,
                    from_labels: from_labels.into_iter().collect(),
                    to_labels: to_labels.into_iter().collect(),
                    properties: props
                        .into_iter()
                        .map(|(n, types)| SchemaProp {
                            name: n,
                            types: types.into_iter().collect(),
                        })
                        .collect(),
                })
                .collect(),
        }
    }
}

fn json_type(v: &Value) -> String {
    match v {
        Value::Bool(_) => "bool".into(),
        Value::Number(n) if n.is_i64() || n.is_u64() => "int".into(),
        Value::Number(_) => "float".into(),
        _ => "string".into(),
    }
}
