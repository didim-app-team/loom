use loom_backend::domain::{
    EntityMapping, EntityType, Mapping, Ontology, PropertyDef, RelationshipMapping, RelationshipType,
    Store, Tenant,
};
use loom_backend::graph::{MemoryGraph, MemoryHub, MemoryNode, MemoryRel};
use loom_backend::persist::{MappingRepo, OntologyRepo, SqliteStore, StoreRepo, TenantRepo};
use loom_backend::query::{run_cypher, QueryContext};
use serde_json::{json, Map};

fn person_org() -> Ontology {
    Ontology {
        ontology_version: "0.2.0".into(),
        entities: vec![
            EntityType {
                name: "Person".into(),
                id_keys: vec!["ext_id".into()],
                properties: vec![
                    PropertyDef { name: "ext_id".into(), ty: "string".into(), required: true },
                    PropertyDef { name: "name".into(), ty: "string".into(), required: false },
                ],
            },
            EntityType {
                name: "Organization".into(),
                id_keys: vec!["ext_id".into()],
                properties: vec![
                    PropertyDef { name: "ext_id".into(), ty: "string".into(), required: true },
                    PropertyDef { name: "name".into(), ty: "string".into(), required: false },
                ],
            },
        ],
        relationships: vec![RelationshipType {
            name: "WORKS_AT".into(),
            from: "Person".into(),
            to: "Organization".into(),
            properties: vec![],
        }],
    }
}

fn mapping(store: &str, person_name: bool, org: bool) -> Mapping {
    let mut pmap = std::collections::BTreeMap::new();
    pmap.insert("ext_id".into(), "ext_id".into());
    if person_name {
        pmap.insert("name".into(), "name".into());
    }
    let mut entities = vec![EntityMapping {
        name: "Person".into(),
        store_label: "Person".into(),
        property_map: pmap,
    }];
    let mut relationships = vec![];
    if org {
        let mut omap = std::collections::BTreeMap::new();
        omap.insert("ext_id".into(), "ext_id".into());
        omap.insert("name".into(), "name".into());
        entities.push(EntityMapping {
            name: "Organization".into(),
            store_label: "Organization".into(),
            property_map: omap,
        });
        relationships.push(RelationshipMapping {
            name: "WORKS_AT".into(),
            store_type: "WORKS_AT".into(),
            property_map: Default::default(),
        });
    }
    Mapping {
        store_id: store.into(),
        ontology_version: "0.2.0".into(),
        entities,
        relationships,
        vector: None,
    }
}

fn node(label: &str, id: &str, name: &str) -> MemoryNode {
    let mut props = Map::new();
    props.insert("ext_id".into(), json!(id));
    props.insert("name".into(), json!(name));
    MemoryNode {
        label: label.into(),
        props,
    }
}

async fn setup() -> (SqliteStore, MemoryHub, Ontology) {
    let db = SqliteStore::connect("sqlite::memory:").await.unwrap();
    let ont = person_org();
    db.insert_tenant(
        &Tenant {
            id: "demo".into(),
            name: "Demo".into(),
            ontology_version: "0.1.0".into(),
            revision: 1,
        },
        &Ontology::empty(),
    )
    .await
    .unwrap();
    db.put_ontology("demo", &ont, 1).await.unwrap();
    (db, MemoryHub::default(), ont)
}

async fn add_store(db: &SqliteStore, id: &str, pin: &str) {
    db.insert_store(&Store {
        id: id.into(),
        tenant_id: "demo".into(),
        kind: "memory".into(),
        ontology_version: pin.into(),
        connection: None,
        namespace: None,
        embedding: None,
        revision: 1,
    })
    .await
    .unwrap();
}

#[tokio::test]
async fn works_at_and_params() {
    let (db, graphs, ont) = setup().await;
    add_store(&db, "store_a", "0.2.0").await;
    db.put_mapping("demo", &mapping("store_a", true, true), None)
        .await
        .unwrap();
    graphs.seed(
        "demo",
        "store_a",
        MemoryGraph {
            nodes: vec![node("Person", "p1", "Ada"), node("Organization", "o1", "Acme")],
            rels: vec![MemoryRel {
                rel_type: "WORKS_AT".into(),
                from: 0,
                to: 1,
                props: Map::new(),
            }],
        },
    );
    let stores = db.list_stores("demo").await.unwrap();
    let mappings = db.list_mappings("demo").await.unwrap();
    let ctx = QueryContext {
        tenant_id: "demo",
        ontology: &ont,
        stores: &stores,
        mappings: &mappings,
        graphs: &graphs,
    };
    let mut params = Map::new();
    params.insert("store_id".into(), json!("store_a"));
    let result = run_cypher(
        &ctx,
        "MATCH (p:Person)-[:WORKS_AT]->(o:Organization) WHERE p.name = $who RETURN p.name, o.name",
        &{
            let mut m = params;
            m.insert("who".into(), json!("Ada"));
            m
        },
    )
    .await
    .unwrap();
    assert_eq!(result.rows[0]["p.name"], "Ada");
    assert_eq!(result.rows[0]["o.name"], "Acme");

    let err = run_cypher(&ctx, "MATCH (p:Person) RETURN p.name", &{
        let mut m = Map::new();
        m.insert("__loom_x".into(), json!(1));
        m
    })
    .await
    .unwrap_err();
    assert_eq!(err.code, "reserved_param");
}

#[tokio::test]
async fn coverage_mismatch_and_unrelated_stale_store() {
    let (db, graphs, ont) = setup().await;
    add_store(&db, "store_a", "0.2.0").await;
    add_store(&db, "store_b", "0.1.0").await;
    add_store(&db, "store_c", "0.1.0").await;
    db.put_mapping("demo", &mapping("store_a", true, true), None)
        .await
        .unwrap();
    db.put_mapping("demo", &mapping("store_b", true, true), None)
        .await
        .unwrap();
    db.update_store_pin("demo", "store_b", "0.1.0").await.unwrap();
    db.put_mapping("demo", &mapping("store_c", true, false), None)
        .await
        .unwrap();
    db.update_store_pin("demo", "store_c", "0.1.0").await.unwrap();
    graphs.seed(
        "demo",
        "store_a",
        MemoryGraph {
            nodes: vec![node("Person", "p1", "Ada")],
            rels: vec![],
        },
    );
    let stores = db.list_stores("demo").await.unwrap();
    let mappings = db.list_mappings("demo").await.unwrap();
    let ctx = QueryContext {
        tenant_id: "demo",
        ontology: &ont,
        stores: &stores,
        mappings: &mappings,
        graphs: &graphs,
    };
    let err = run_cypher(&ctx, "MATCH (p:Person) RETURN p.name", &Map::new()).await.unwrap_err();
    assert_eq!(err.code, "ontology_version_mismatch");
}

#[tokio::test]
async fn unrelated_stale_store_is_ignored() {
    let (db, graphs, ont) = setup().await;
    add_store(&db, "store_a", "0.2.0").await;
    add_store(&db, "store_c", "0.1.0").await;
    db.put_mapping("demo", &mapping("store_a", true, true), None)
        .await
        .unwrap();
    let mut org_only = mapping("store_c", true, true);
    org_only.entities.retain(|e| e.name == "Organization");
    org_only.relationships.clear();
    db.put_mapping("demo", &org_only, None).await.unwrap();
    db.update_store_pin("demo", "store_c", "0.1.0").await.unwrap();
    graphs.seed(
        "demo",
        "store_a",
        MemoryGraph {
            nodes: vec![node("Person", "p1", "Ada")],
            rels: vec![],
        },
    );
    let stores = db.list_stores("demo").await.unwrap();
    let mappings = db.list_mappings("demo").await.unwrap();
    let ctx = QueryContext {
        tenant_id: "demo",
        ontology: &ont,
        stores: &stores,
        mappings: &mappings,
        graphs: &graphs,
    };
    let result = run_cypher(&ctx, "MATCH (p:Person) RETURN p.name", &Map::new()).await.unwrap();
    assert_eq!(result.rows[0]["p.name"], "Ada");
}

#[tokio::test]
async fn unmapped_property_is_coverage_miss() {
    let (db, graphs, ont) = setup().await;
    add_store(&db, "store_a", "0.2.0").await;
    db.put_mapping("demo", &mapping("store_a", false, true), None)
        .await
        .unwrap();
    let stores = db.list_stores("demo").await.unwrap();
    let mappings = db.list_mappings("demo").await.unwrap();
    let ctx = QueryContext {
        tenant_id: "demo",
        ontology: &ont,
        stores: &stores,
        mappings: &mappings,
        graphs: &graphs,
    };
    let err = run_cypher(&ctx, "MATCH (p:Person) RETURN p.name", &Map::new()).await.unwrap_err();
    assert_eq!(err.code, "coverage_miss");
}

#[tokio::test]
async fn two_store_merge() {
    let (db, graphs, ont) = setup().await;
    add_store(&db, "store_a", "0.2.0").await;
    add_store(&db, "store_b", "0.2.0").await;
    db.put_mapping("demo", &mapping("store_a", true, true), None)
        .await
        .unwrap();
    db.put_mapping("demo", &mapping("store_b", true, true), None)
        .await
        .unwrap();
    let graph = MemoryGraph {
        nodes: vec![node("Person", "p1", "Ada"), node("Organization", "o1", "Acme")],
        rels: vec![MemoryRel {
            rel_type: "WORKS_AT".into(),
            from: 0,
            to: 1,
            props: Map::new(),
        }],
    };
    graphs.seed("demo", "store_a", graph.clone());
    graphs.seed("demo", "store_b", graph);
    let stores = db.list_stores("demo").await.unwrap();
    let mappings = db.list_mappings("demo").await.unwrap();
    let ctx = QueryContext {
        tenant_id: "demo",
        ontology: &ont,
        stores: &stores,
        mappings: &mappings,
        graphs: &graphs,
    };
    let result = run_cypher(
        &ctx,
        "MATCH (p:Person)-[:WORKS_AT]->(o:Organization) RETURN p.name, o.name",
        &Map::new(),
    )
    .await
    .unwrap();
    assert_eq!(result.rows.len(), 1);
    assert_eq!(result.rows[0]["o.name"], "Acme");
}

#[tokio::test]
async fn live_store_without_attached_adapter_is_unavailable() {
    let (db, graphs, ont) = setup().await;
    db.insert_store(&Store {
        id: "store_a".into(),
        tenant_id: "demo".into(),
        kind: "hydradb".into(),
        ontology_version: "0.2.0".into(),
        connection: None,
        namespace: None,
        embedding: None,
        revision: 1,
    })
    .await
    .unwrap();
    db.put_mapping("demo", &mapping("store_a", true, true), None)
        .await
        .unwrap();
    let stores = db.list_stores("demo").await.unwrap();
    let mappings = db.list_mappings("demo").await.unwrap();
    let ctx = QueryContext {
        tenant_id: "demo",
        ontology: &ont,
        stores: &stores,
        mappings: &mappings,
        graphs: &graphs,
    };
    let err = run_cypher(&ctx, "MATCH (p:Person) RETURN p.name", &Map::new()).await.unwrap_err();
    assert_eq!(err.code, "store_unavailable");
}

#[tokio::test]
async fn vector_store_is_excluded_from_cypher_and_coverage() {
    let (db, graphs, ont) = setup().await;
    add_store(&db, "store_a", "0.2.0").await;
    db.insert_store(&Store {
        id: "vec".into(),
        tenant_id: "demo".into(),
        kind: "qdrant".into(),
        ontology_version: "0.2.0".into(),
        connection: None,
        namespace: None,
        embedding: None,
        revision: 1,
    })
    .await
    .unwrap();
    db.put_mapping("demo", &mapping("store_a", true, false), None)
        .await
        .unwrap();
    let mut vector_map = mapping("vec", false, true);
    vector_map.relationships.clear();
    db.put_mapping("demo", &vector_map, None).await.unwrap();
    graphs.seed(
        "demo",
        "store_a",
        MemoryGraph {
            nodes: vec![node("Person", "p1", "Ada")],
            rels: vec![],
        },
    );
    let stores = db.list_stores("demo").await.unwrap();
    let mappings = db.list_mappings("demo").await.unwrap();
    let ctx = QueryContext {
        tenant_id: "demo",
        ontology: &ont,
        stores: &stores,
        mappings: &mappings,
        graphs: &graphs,
    };
    let result = run_cypher(&ctx, "MATCH (p:Person) RETURN p", &Map::new()).await.unwrap();
    assert_eq!(result.rows[0]["p"]["name"], "Ada");
    let err = run_cypher(&ctx, "MATCH (o:Organization) RETURN o.name", &Map::new()).await.unwrap_err();
    assert_eq!(err.code, "coverage_miss");
    let issues = loom_backend::domain::validate_coverage(&ont, &stores, &mappings);
    assert!(issues.iter().any(|i| i.path == "entities.Organization"));
}

#[tokio::test]
async fn return_node_requires_only_mapped_properties() {
    let (db, graphs, ont) = setup().await;
    add_store(&db, "store_a", "0.2.0").await;
    db.put_mapping("demo", &mapping("store_a", false, true), None)
        .await
        .unwrap();
    graphs.seed(
        "demo",
        "store_a",
        MemoryGraph {
            nodes: vec![node("Person", "p1", "Ada")],
            rels: vec![],
        },
    );
    let stores = db.list_stores("demo").await.unwrap();
    let mappings = db.list_mappings("demo").await.unwrap();
    let ctx = QueryContext {
        tenant_id: "demo",
        ontology: &ont,
        stores: &stores,
        mappings: &mappings,
        graphs: &graphs,
    };
    let result = run_cypher(&ctx, "MATCH (p:Person) RETURN p", &Map::new()).await.unwrap();
    assert_eq!(result.rows[0]["p"], json!({"ext_id": "p1"}));
    let result = run_cypher(&ctx, "MATCH (p:Person) RETURN count(p)", &Map::new()).await.unwrap();
    assert_eq!(result.rows[0]["count"], 1);

    let err = run_cypher(&ctx, "MATCH (p:Person) WHERE p.nope = 1 RETURN p", &Map::new())
        .await
        .unwrap_err();
    assert_eq!(err.code, "ontology_guard_rejected");
    let err = run_cypher(&ctx, "MATCH (p:Person) RETURN p.nope", &Map::new())
        .await
        .unwrap_err();
    assert_eq!(err.code, "ontology_guard_rejected");
}

#[tokio::test]
async fn string_order_comparison_and_numeric_sort() {
    let (db, graphs, ont) = setup().await;
    add_store(&db, "store_a", "0.2.0").await;
    db.put_mapping("demo", &mapping("store_a", true, true), None)
        .await
        .unwrap();
    let mut a = node("Person", "p1", "Ada");
    a.props.insert("ext_id".into(), json!(9));
    let mut b = node("Person", "p2", "Grace");
    b.props.insert("ext_id".into(), json!(10));
    graphs.seed("demo", "store_a", MemoryGraph { nodes: vec![b, a], rels: vec![] });
    let stores = db.list_stores("demo").await.unwrap();
    let mappings = db.list_mappings("demo").await.unwrap();
    let ctx = QueryContext {
        tenant_id: "demo",
        ontology: &ont,
        stores: &stores,
        mappings: &mappings,
        graphs: &graphs,
    };
    let result = run_cypher(&ctx, "MATCH (p:Person) WHERE p.name > 'B' RETURN p.name", &Map::new())
        .await
        .unwrap();
    assert_eq!(result.rows.len(), 1);
    assert_eq!(result.rows[0]["p.name"], "Grace");
    let result = run_cypher(&ctx, "MATCH (p:Person) RETURN p.ext_id ORDER BY p.ext_id", &Map::new())
        .await
        .unwrap();
    assert_eq!(result.rows[0]["p.ext_id"], 9);
}
