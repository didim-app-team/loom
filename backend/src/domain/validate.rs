use super::*;
use regex::Regex;
use std::collections::HashSet;
use std::sync::OnceLock;

fn entity_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"^[A-Z][A-Za-z0-9_]*$").unwrap())
}
fn rel_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"^[A-Z][A-Z0-9_]*$").unwrap())
}
fn prop_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"^[a-z][a-z0-9_]*$").unwrap())
}
fn id_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"^[a-z][a-z0-9_]*$").unwrap())
}

const TYPES: &[&str] = &["string", "int", "float", "bool", "date", "datetime"];

pub fn validate_tenant_id(id: &str) -> Vec<Issue> {
    validate_id(id, "id", "tenant id must match ^[a-z][a-z0-9_]*$")
}

pub fn validate_store_id(id: &str) -> Vec<Issue> {
    validate_id(id, "id", "store id must match ^[a-z][a-z0-9_]*$")
}

fn validate_id(id: &str, path: &str, message: &str) -> Vec<Issue> {
    if id_re().is_match(id) {
        vec![]
    } else {
        vec![Issue::error("invalid_name", path, message)]
    }
}

const STORE_KINDS: &[&str] = &["memory", "neo4j", "memgraph", "puppygraph", "hydradb", "pgvector", "qdrant"];

pub fn is_vector_store_kind(kind: &str) -> bool {
    matches!(kind, "pgvector" | "qdrant")
}

pub fn is_live_store_kind(kind: &str) -> bool {
    matches!(kind, "neo4j" | "memgraph" | "puppygraph" | "hydradb") || is_vector_store_kind(kind)
}

pub fn validate_store_kind(kind: &str) -> Vec<Issue> {
    if STORE_KINDS.contains(&kind) {
        vec![]
    } else {
        vec![Issue::error(
            "invalid_name",
            "kind",
            "unsupported store kind; expected neo4j, memgraph, puppygraph, hydradb, pgvector, qdrant, or memory",
        )]
    }
}

fn connection_url_ok(kind: &str, raw: &str) -> bool {
    let Ok(url) = url::Url::parse(raw) else { return false };
    let schemes: &[&str] = match kind {
        "pgvector" => &["postgres", "postgresql"],
        "qdrant" => &["http", "https"],
        _ => &["neo4j", "neo4j+s", "neo4j+ssc", "bolt", "bolt+s", "bolt+ssc"],
    };
    let credential_query = url.query_pairs().any(|(k, _)| {
        matches!(k.to_ascii_lowercase().as_str(), "user" | "username" | "password" | "token" | "api_key" | "api-key")
    });
    schemes.contains(&url.scheme())
        && url.host_str().is_some_and(|h| !h.is_empty())
        && url.username().is_empty()
        && url.password().is_none()
        && !credential_query
}

/// `has_secret` is whether a secret will be stored after this request.
pub fn validate_connection(kind: &str, conn: Option<&ConnectionInput>, has_secret: bool) -> Vec<Issue> {
    let issue = |path: &str, msg: &str| Issue::error("invalid_connection", path, msg);
    let conn = match (kind, conn) {
        ("memory", None) => return vec![],
        ("memory", Some(_)) => return vec![issue("connection", "connection is not used by memory stores")],
        (k, _) if !is_live_store_kind(k) => return vec![],
        (_, None) => return vec![issue("connection", "connection is required for live stores")],
        (_, Some(conn)) => conn,
    };
    let mut issues = Vec::new();
    if !connection_url_ok(kind, &conn.url) {
        issues.push(issue("connection.url", "url must use a supported scheme and contain no credentials"));
    }
    let has_user = conn.user.as_deref().is_some_and(|u| !u.is_empty());
    match kind {
        "neo4j" | "puppygraph" | "pgvector" if !has_user => issues.push(issue("connection.user", "user is required")),
        "hydradb" | "qdrant" if has_user => issues.push(issue("connection.user", "user is not used by this store kind")),
        _ => {}
    }
    if matches!(kind, "neo4j" | "puppygraph" | "hydradb") && !has_secret {
        issues.push(issue("connection.secret", "secret is required"));
    }
    issues
}

pub fn validate_embedding(kind: &str, input: Option<&EmbeddingInput>) -> Vec<Issue> {
    let Some(input) = input else { return vec![] };
    let issue = |path: &str, msg: &str| Issue::error("invalid_embedding", path, msg);
    if !is_vector_store_kind(kind) {
        return vec![issue("embedding", "embedding is only used by vector stores")];
    }
    let mut issues = Vec::new();
    if !connection_url_ok("qdrant", &input.url) {
        issues.push(issue("embedding.url", "url must use http or https and contain no credentials"));
    }
    if input.model.trim().is_empty() {
        issues.push(issue("embedding.model", "model is required"));
    }
    issues
}

/// 벡터 스토어 매핑 규칙. `mappings`는 같은 테넌트의 다른 매핑을 포함한다.
pub fn validate_vector_mapping(store: &Store, mapping: &Mapping, stores: &[Store], mappings: &[(String, Mapping)]) -> Vec<Issue> {
    let issue = |path: String, msg: String| Issue::error("invalid_vector_mapping", path, msg);
    let mut issues = Vec::new();
    if mapping.vector.is_some() && !is_vector_store_kind(&store.kind) {
        issues.push(issue("vector".into(), "vector is only used by vector stores".into()));
    }
    if !is_vector_store_kind(&store.kind) {
        return issues;
    }
    if !mapping.relationships.is_empty() {
        issues.push(issue("relationships".into(), "vector stores do not map relationships".into()));
    }
    if store.kind == "qdrant" {
        let type_field = mapping.vector.as_ref().and_then(|v| v.type_field.as_deref()).unwrap_or("");
        if type_field.is_empty() && mapping.entities.len() > 1 {
            issues.push(issue("vector.type_field".into(), "type_field is required to map several entities".into()));
        }
    }
    if store.kind == "pgvector" {
        if mapping.vector.as_ref().and_then(|v| v.type_field.as_deref()).is_some_and(|f| !f.is_empty()) {
            issues.push(issue("vector.type_field".into(), "type_field is only used by qdrant stores".into()));
        }
        for (i, em) in mapping.entities.iter().enumerate() {
            if mapping.entities[..i].iter().any(|e| e.store_label == em.store_label) {
                issues.push(issue(format!("entities[{i}].store_label"), "a table maps only one entity".into()));
            }
        }
    }
    for (i, em) in mapping.entities.iter().enumerate() {
        let other = stores.iter().find(|s| {
            s.id != store.id
                && is_vector_store_kind(&s.kind)
                && mappings.iter().any(|(sid, m)| *sid == s.id && m.entity(&em.name).is_some())
        });
        if let Some(other) = other {
            issues.push(issue(
                format!("entities[{i}].name"),
                format!("{} is already mapped on vector store {}", em.name, other.id),
            ));
        }
    }
    issues
}

fn namespace_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,254}$").unwrap())
}

pub fn validate_namespace(kind: &str, namespace: Option<&str>) -> Vec<Issue> {
    let message = match (kind, namespace.filter(|s| !s.is_empty())) {
        ("qdrant", None) => "namespace is required for qdrant",
        (_, None) => return vec![],
        ("memory", Some(_)) => "namespace is not used by memory stores",
        (_, Some(name)) if namespace_re().is_match(name) => return vec![],
        (_, Some(_)) => "namespace must match ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,254}$",
    };
    vec![Issue::error("invalid_namespace", "namespace", message)]
}

pub fn ontology_body_changed(current: &Ontology, next: &Ontology) -> bool {
    !ontology_logical_eq(current, next)
}

pub fn validate_ontology(ont: &Ontology) -> Vec<Issue> {
    let mut issues = Vec::new();
    if ont.ontology_version.trim().is_empty() {
        issues.push(Issue::error(
            "invalid_name",
            "ontology_version",
            "ontology_version is required",
        ));
    }
    let mut entity_names = HashSet::new();
    for (i, e) in ont.entities.iter().enumerate() {
        let p = format!("entities[{i}]");
        if !entity_re().is_match(&e.name) {
            issues.push(Issue::error("invalid_name", format!("{p}.name"), "invalid entity name"));
        }
        if !entity_names.insert(e.name.clone()) {
            issues.push(Issue::error("duplicate_name", format!("{p}.name"), "duplicate entity name"));
        }
        let mut prop_names = HashSet::new();
        for (j, prop) in e.properties.iter().enumerate() {
            let pp = format!("{p}.properties[{j}]");
            if !prop_re().is_match(&prop.name) {
                issues.push(Issue::error("invalid_name", format!("{pp}.name"), "invalid property name"));
            }
            if !prop_names.insert(prop.name.clone()) {
                issues.push(Issue::error("duplicate_name", format!("{pp}.name"), "duplicate property"));
            }
            if !TYPES.contains(&prop.ty.as_str()) {
                issues.push(Issue::error(
                    "invalid_property_type",
                    format!("{pp}.type"),
                    "unsupported property type",
                ));
            }
        }
        if e.id_keys.is_empty() {
            issues.push(Issue::error("missing_id_key", format!("{p}.id_keys"), "id_keys required"));
        }
        for (k, key) in e.id_keys.iter().enumerate() {
            match e.properties.iter().find(|pr| pr.name == *key) {
                None => issues.push(Issue::error(
                    "missing_id_key",
                    format!("{p}.id_keys[{k}]"),
                    "id_keys must be properties",
                )),
                Some(pr) if !pr.required => issues.push(Issue::error(
                    "id_key_not_required",
                    format!("{p}.id_keys[{k}]"),
                    "id_keys must be required",
                )),
                Some(_) => {}
            }
        }
    }
    let mut rel_names = HashSet::new();
    for (i, r) in ont.relationships.iter().enumerate() {
        let p = format!("relationships[{i}]");
        if !rel_re().is_match(&r.name) {
            issues.push(Issue::error(
                "invalid_name",
                format!("{p}.name"),
                "invalid relationship name",
            ));
        }
        if !rel_names.insert(r.name.clone()) {
            issues.push(Issue::error(
                "duplicate_name",
                format!("{p}.name"),
                "duplicate relationship name",
            ));
        }
        if ont.entity(&r.from).is_none() {
            issues.push(Issue::error("unknown_endpoint", format!("{p}.from"), "unknown from entity"));
        }
        if ont.entity(&r.to).is_none() {
            issues.push(Issue::error("unknown_endpoint", format!("{p}.to"), "unknown to entity"));
        }
        let mut prop_names = HashSet::new();
        for (j, prop) in r.properties.iter().enumerate() {
            let pp = format!("{p}.properties[{j}]");
            if !prop_re().is_match(&prop.name) {
                issues.push(Issue::error("invalid_name", format!("{pp}.name"), "invalid property name"));
            }
            if !prop_names.insert(prop.name.clone()) {
                issues.push(Issue::error("duplicate_name", format!("{pp}.name"), "duplicate property"));
            }
            if !TYPES.contains(&prop.ty.as_str()) {
                issues.push(Issue::error(
                    "invalid_property_type",
                    format!("{pp}.type"),
                    "unsupported property type",
                ));
            }
        }
    }
    issues
}

pub fn validate_mapping(
    mapping: &Mapping,
    ontology: &Ontology,
    tenant_version: &str,
    snapshot: Option<&StoreSchema>,
) -> Vec<Issue> {
    let mut issues = Vec::new();
    if mapping.ontology_version != tenant_version {
        issues.push(Issue::error(
            "mapping_version_mismatch",
            "ontology_version",
            "mapping ontology_version must equal tenant ontology_version",
        ));
    }
    let mut mapped_entities = HashSet::new();
    for (i, em) in mapping.entities.iter().enumerate() {
        let p = format!("entities[{i}]");
        let Some(ent) = ontology.entity(&em.name) else {
            issues.push(Issue::error(
                "unknown_domain_name",
                format!("{p}.name"),
                "entity is not in ontology",
            ));
            continue;
        };
        mapped_entities.insert(em.name.clone());
        if em.store_label.is_empty() {
            issues.push(Issue::error("invalid_name", format!("{p}.store_label"), "store_label required"));
        }
        for key in &ent.id_keys {
            if !em.property_map.contains_key(key) {
                issues.push(Issue::error(
                    "missing_id_key",
                    format!("{p}.property_map.{key}"),
                    format!("id_keys {key} must be in property_map"),
                ));
            }
        }
        for domain_prop in em.property_map.keys() {
            if !ent.properties.iter().any(|pr| pr.name == *domain_prop) {
                issues.push(Issue::error(
                    "unknown_domain_name",
                    format!("{p}.property_map.{domain_prop}"),
                    "property is not in ontology",
                ));
            }
        }
        if let Some(schema) = snapshot {
            warn_label(schema, em, &p, &mut issues);
        } else {
            issues.push(Issue::warning(
                "snapshot_name_missing",
                format!("{p}.store_label"),
                "no schema snapshot; store names are unverified",
            ));
        }
    }
    for (i, rm) in mapping.relationships.iter().enumerate() {
        let p = format!("relationships[{i}]");
        let Some(rel) = ontology.relationship(&rm.name) else {
            issues.push(Issue::error(
                "unknown_domain_name",
                format!("{p}.name"),
                "relationship is not in ontology",
            ));
            continue;
        };
        if !mapped_entities.contains(&rel.from) {
            issues.push(Issue::error(
                "unmapped_endpoint",
                format!("{p}.name"),
                "from entity must be mapped on this store",
            ));
        }
        if !mapped_entities.contains(&rel.to) {
            issues.push(Issue::error(
                "unmapped_endpoint",
                format!("{p}.name"),
                "to entity must be mapped on this store",
            ));
        }
        for domain_prop in rm.property_map.keys() {
            if !rel.properties.iter().any(|pr| pr.name == *domain_prop) {
                issues.push(Issue::error(
                    "unknown_domain_name",
                    format!("{p}.property_map.{domain_prop}"),
                    "property is not in ontology",
                ));
            }
        }
        if let Some(schema) = snapshot {
            warn_rel(schema, rm, mapping, ontology, &p, &mut issues);
        }
    }
    issues
}

fn warn_label(schema: &StoreSchema, em: &EntityMapping, path: &str, issues: &mut Vec<Issue>) {
    let label = schema.labels.iter().find(|l| l.name == em.store_label);
    if label.is_none() {
        issues.push(Issue::warning(
            "snapshot_name_missing",
            format!("{path}.store_label"),
            "store_label not observed in snapshot",
        ));
        return;
    }
    let label = label.unwrap();
    for (domain, store_prop) in &em.property_map {
        if !label.properties.iter().any(|p| p.name == *store_prop) {
            issues.push(Issue::warning(
                "snapshot_name_missing",
                format!("{path}.property_map.{domain}"),
                "store property not observed in snapshot",
            ));
        }
    }
}

fn warn_rel(
    schema: &StoreSchema,
    rm: &RelationshipMapping,
    mapping: &Mapping,
    ontology: &Ontology,
    path: &str,
    issues: &mut Vec<Issue>,
) {
    let rel = schema.relationship_types.iter().find(|r| r.name == rm.store_type);
    if rel.is_none() {
        issues.push(Issue::warning(
            "snapshot_name_missing",
            format!("{path}.store_type"),
            "store_type not observed in snapshot",
        ));
        return;
    }
    let observed = rel.unwrap();
    if let Some(ont_rel) = ontology.relationship(&rm.name) {
        if let Some(from) = mapping.entity(&ont_rel.from) {
            if !observed.from_labels.is_empty() && !observed.from_labels.contains(&from.store_label) {
                issues.push(Issue::warning(
                    "snapshot_name_missing",
                    format!("{path}.store_type"),
                    "from_labels do not include mapped store_label",
                ));
            }
        }
        if let Some(to) = mapping.entity(&ont_rel.to) {
            if !observed.to_labels.is_empty() && !observed.to_labels.contains(&to.store_label) {
                issues.push(Issue::warning(
                    "snapshot_name_missing",
                    format!("{path}.store_type"),
                    "to_labels do not include mapped store_label",
                ));
            }
        }
    }
}

pub fn validate_coverage(
    ontology: &Ontology,
    stores: &[Store],
    mappings: &[(String, Mapping)],
) -> Vec<Issue> {
    let mut issues = Vec::new();
    let pinned: Vec<&Mapping> = mappings
        .iter()
        .filter(|(sid, m)| {
            stores.iter().any(|s| {
                s.id == *sid
                    && !is_vector_store_kind(&s.kind)
                    && s.ontology_version == ontology.ontology_version
                    && m.ontology_version == s.ontology_version
            })
        })
        .map(|(_, m)| m)
        .collect();
    for e in &ontology.entities {
        if !pinned.iter().any(|m| m.entity(&e.name).is_some()) {
            issues.push(Issue::error(
                "coverage_miss",
                format!("entities.{}", e.name),
                "entity is not mapped on any pin-matched store",
            ));
        }
    }
    for r in &ontology.relationships {
        if !pinned.iter().any(|m| m.relationship(&r.name).is_some()) {
            issues.push(Issue::error(
                "coverage_miss",
                format!("relationships.{}", r.name),
                "relationship is not mapped on any pin-matched store",
            ));
        }
    }
    issues
}
