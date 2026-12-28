mod ingest;
mod validate;

pub use ingest::build_ingest_spec;
pub use validate::{
    is_live_store_kind, is_vector_store_kind, ontology_body_changed, validate_connection, validate_coverage, validate_embedding,
    validate_mapping, validate_vector_mapping,
    validate_namespace, validate_ontology, validate_store_id, validate_store_kind, validate_tenant_id,
};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Tenant {
    pub id: String,
    pub name: String,
    pub ontology_version: String,
    pub revision: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Ontology {
    pub ontology_version: String,
    #[serde(default)]
    pub entities: Vec<EntityType>,
    #[serde(default)]
    pub relationships: Vec<RelationshipType>,
}

impl Ontology {
    pub fn empty() -> Self {
        Self {
            ontology_version: "0.1.0".into(),
            entities: vec![],
            relationships: vec![],
        }
    }

    pub fn entity(&self, name: &str) -> Option<&EntityType> {
        self.entities.iter().find(|e| e.name == name)
    }

    pub fn relationship(&self, name: &str) -> Option<&RelationshipType> {
        self.relationships.iter().find(|r| r.name == name)
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct EntityType {
    pub name: String,
    #[serde(default)]
    pub id_keys: Vec<String>,
    #[serde(default)]
    pub properties: Vec<PropertyDef>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct RelationshipType {
    pub name: String,
    pub from: String,
    pub to: String,
    #[serde(default)]
    pub properties: Vec<PropertyDef>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct PropertyDef {
    pub name: String,
    #[serde(rename = "type")]
    pub ty: String,
    #[serde(default)]
    pub required: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Store {
    pub id: String,
    pub tenant_id: String,
    pub kind: String,
    pub ontology_version: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub connection: Option<StoreConnection>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub namespace: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub embedding: Option<StoreEmbedding>,
    pub revision: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct StoreEmbedding {
    pub url: String,
    pub model: String,
    pub secret_set: bool,
}

#[derive(Clone, Deserialize)]
pub struct EmbeddingInput {
    pub url: String,
    pub model: String,
    pub secret: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct StoreConnection {
    pub url: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub user: Option<String>,
    pub secret_set: bool,
}

#[derive(Clone, Deserialize)]
pub struct ConnectionInput {
    pub url: String,
    pub user: Option<String>,
    pub secret: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct StoreSchema {
    pub store_id: String,
    pub captured_at: String,
    #[serde(default)]
    pub labels: Vec<SchemaLabel>,
    #[serde(default)]
    pub relationship_types: Vec<SchemaRel>,
}

impl StoreSchema {
    pub fn is_empty_observation(&self) -> bool {
        self.labels.is_empty() && self.relationship_types.is_empty()
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct SchemaLabel {
    pub name: String,
    #[serde(default)]
    pub properties: Vec<SchemaProp>,
    #[serde(default)]
    pub key_candidates: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct SchemaRel {
    pub name: String,
    #[serde(default)]
    pub from_labels: Vec<String>,
    #[serde(default)]
    pub to_labels: Vec<String>,
    #[serde(default)]
    pub properties: Vec<SchemaProp>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct SchemaProp {
    pub name: String,
    #[serde(default)]
    pub types: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Mapping {
    pub store_id: String,
    pub ontology_version: String,
    #[serde(default)]
    pub entities: Vec<EntityMapping>,
    #[serde(default)]
    pub relationships: Vec<RelationshipMapping>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub vector: Option<VectorMapping>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct VectorMapping {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub type_field: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub vector_name: Option<String>,
}

impl Mapping {
    pub fn entity(&self, name: &str) -> Option<&EntityMapping> {
        self.entities.iter().find(|e| e.name == name)
    }

    pub fn relationship(&self, name: &str) -> Option<&RelationshipMapping> {
        self.relationships.iter().find(|r| r.name == name)
    }

    pub fn hosts_type(&self, name: &str) -> bool {
        self.entity(name).is_some() || self.relationship(name).is_some()
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct EntityMapping {
    pub name: String,
    pub store_label: String,
    #[serde(default)]
    pub property_map: BTreeMap<String, String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct RelationshipMapping {
    pub name: String,
    pub store_type: String,
    #[serde(default)]
    pub property_map: BTreeMap<String, String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Issue {
    pub code: String,
    pub path: String,
    pub severity: String,
    pub message: String,
}

impl Issue {
    pub fn error(code: &str, path: impl Into<String>, message: impl Into<String>) -> Self {
        Self {
            code: code.into(),
            path: path.into(),
            severity: "error".into(),
            message: message.into(),
        }
    }

    pub fn warning(code: &str, path: impl Into<String>, message: impl Into<String>) -> Self {
        Self {
            code: code.into(),
            path: path.into(),
            severity: "warning".into(),
            message: message.into(),
        }
    }
}

pub fn has_errors(issues: &[Issue]) -> bool {
    issues.iter().any(|i| i.severity == "error")
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OntologyDoc {
    #[serde(flatten)]
    pub ontology: Ontology,
    pub revision: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MappingDoc {
    #[serde(flatten)]
    pub mapping: Mapping,
    pub revision: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct IngestSpec {
    pub tenant_id: String,
    pub store_id: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub namespace: Option<String>,
    pub ontology_version: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub embedding_model: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub vector: Option<VectorMapping>,
    pub entities: Vec<IngestEntity>,
    pub relationships: Vec<IngestRelationship>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct IngestEntity {
    pub name: String,
    pub id_keys: Vec<String>,
    pub properties: Vec<PropertyDef>,
    pub store_label: String,
    pub property_map: BTreeMap<String, String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct IngestRelationship {
    pub name: String,
    pub from: String,
    pub to: String,
    pub properties: Vec<PropertyDef>,
    pub store_type: String,
    pub property_map: BTreeMap<String, String>,
}

pub fn ontology_logical_eq(a: &Ontology, b: &Ontology) -> bool {
    let mut left = a.clone();
    let mut right = b.clone();
    left.ontology_version.clear();
    right.ontology_version.clear();
    left == right
}

pub fn json_value(v: &impl Serialize) -> Value {
    serde_json::to_value(v).unwrap_or(Value::Null)
}
