use super::*;

pub fn build_ingest_spec(
    tenant_id: &str,
    store: &Store,
    ontology: &Ontology,
    mapping: &Mapping,
) -> Result<IngestSpec, Vec<Issue>> {
    let mut issues = Vec::new();
    if store.ontology_version != ontology.ontology_version {
        issues.push(Issue::error(
            "ontology_version_mismatch",
            "ontology_version",
            "store pin does not match tenant ontology_version",
        ));
    }
    for em in &mapping.entities {
        if let Some(ent) = ontology.entity(&em.name) {
            for prop in &ent.properties {
                let required = if is_vector_store_kind(&store.kind) { ent.id_keys.contains(&prop.name) } else { prop.required };
                if required && !em.property_map.contains_key(&prop.name) {
                    issues.push(Issue::error(
                        "missing_id_key",
                        format!("entities.{}.property_map.{}", em.name, prop.name),
                        "required property missing from property_map",
                    ));
                }
            }
        }
    }
    for rm in &mapping.relationships {
        if let Some(rel) = ontology.relationship(&rm.name) {
            for prop in &rel.properties {
                if prop.required && !rm.property_map.contains_key(&prop.name) {
                    issues.push(Issue::error(
                        "missing_id_key",
                        format!("relationships.{}.property_map.{}", rm.name, prop.name),
                        "required property missing from property_map",
                    ));
                }
            }
        }
    }
    if has_errors(&issues) {
        return Err(issues);
    }
    let entities = mapping
        .entities
        .iter()
        .filter_map(|em| {
            ontology.entity(&em.name).map(|ent| IngestEntity {
                name: em.name.clone(),
                id_keys: ent.id_keys.clone(),
                properties: ent.properties.clone(),
                store_label: em.store_label.clone(),
                property_map: em.property_map.clone(),
            })
        })
        .collect();
    let relationships = mapping
        .relationships
        .iter()
        .filter_map(|rm| {
            ontology.relationship(&rm.name).map(|rel| IngestRelationship {
                name: rm.name.clone(),
                from: rel.from.clone(),
                to: rel.to.clone(),
                properties: rel.properties.clone(),
                store_type: rm.store_type.clone(),
                property_map: rm.property_map.clone(),
            })
        })
        .collect();
    Ok(IngestSpec {
        tenant_id: tenant_id.into(),
        store_id: store.id.clone(),
        namespace: store.namespace.clone(),
        ontology_version: ontology.ontology_version.clone(),
        embedding_model: store.embedding.as_ref().map(|e| e.model.clone()),
        vector: mapping.vector.clone(),
        entities,
        relationships,
    })
}
