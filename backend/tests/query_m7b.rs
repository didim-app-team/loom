use loom_backend::domain::{
    EntityMapping, EntityType, Mapping, Ontology, PropertyDef, RelationshipMapping, RelationshipType,
    Store, Tenant,
};
use loom_backend::graph::{MemoryGraph, MemoryHub, MemoryNode, MemoryRel};
use loom_backend::persist::{MappingRepo, OntologyRepo, SqliteStore, StoreRepo, TenantRepo};
use loom_backend::query::{run_cypher, QueryContext};
use serde_json::{json, Map, Value};

fn ontology() -> Ontology {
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
        relationships: vec![
            RelationshipType {
                name: "WORKS_AT".into(),
                from: "Person".into(),
                to: "Organization".into(),
                properties: vec![],
            },
            RelationshipType {
                name: "KNOWS".into(),
                from: "Person".into(),
                to: "Person".into(),
                properties: vec![],
            },
        ],
    }
}

fn mapping(store: &str, person: bool, org: bool, works: bool, knows: bool) -> Mapping {
    let mut pmap = std::collections::BTreeMap::new();
    pmap.insert("ext_id".into(), "ext_id".into());
    pmap.insert("name".into(), "name".into());
    let mut entities = Vec::new();
    if person {
        entities.push(EntityMapping {
            name: "Person".into(),
            store_label: "Person".into(),
            property_map: pmap.clone(),
        });
    }
    if org {
        entities.push(EntityMapping {
            name: "Organization".into(),
            store_label: "Organization".into(),
            property_map: pmap,
        });
    }
    let mut relationships = Vec::new();
    if works {
        relationships.push(RelationshipMapping {
            name: "WORKS_AT".into(),
            store_type: "WORKS_AT".into(),
            property_map: Default::default(),
        });
    }
    if knows {
        relationships.push(RelationshipMapping {
            name: "KNOWS".into(),
            store_type: "KNOWS".into(),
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
    MemoryNode { label: label.into(), props }
}

async fn base() -> (SqliteStore, MemoryHub, Ontology) {
    let db = SqliteStore::connect("sqlite::memory:").await.unwrap();
    let ont = ontology();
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

async fn add_store(db: &SqliteStore, id: &str) {
    db.insert_store(&Store {
        id: id.into(),
        tenant_id: "demo".into(),
        kind: "memory".into(),
        ontology_version: "0.2.0".into(),
        connection: None,
        namespace: None,
        embedding: None,
        revision: 1,
    })
    .await
    .unwrap();
}

async fn single_store() -> (SqliteStore, MemoryHub, Ontology) {
    let (db, graphs, ont) = base().await;
    add_store(&db, "store_a").await;
    db.put_mapping("demo", &mapping("store_a", true, true, true, true), None)
        .await
        .unwrap();
    graphs.seed(
        "demo",
        "store_a",
        MemoryGraph {
            nodes: vec![
                node("Person", "p1", "Ada"),
                node("Person", "p2", "Grace"),
                node("Organization", "o1", "Acme"),
            ],
            rels: vec![
                MemoryRel { rel_type: "WORKS_AT".into(), from: 0, to: 2, props: Map::new() },
                MemoryRel { rel_type: "KNOWS".into(), from: 0, to: 1, props: Map::new() },
            ],
        },
    );
    (db, graphs, ont)
}

async fn run(
    db: &SqliteStore,
    graphs: &MemoryHub,
    ont: &Ontology,
    query: &str,
    params: &Map<String, Value>,
) -> Result<loom_backend::query::QueryResult, loom_backend::query::QueryError> {
    let stores = db.list_stores("demo").await.unwrap();
    let mappings = db.list_mappings("demo").await.unwrap();
    let ctx = QueryContext {
        tenant_id: "demo",
        ontology: ont,
        stores: &stores,
        mappings: &mappings,
        graphs,
    };
    run_cypher(&ctx, query, params).await
}

#[tokio::test]
async fn optional_match_keeps_left_row() {
    let (db, graphs, ont) = single_store().await;
    let result = run(
        &db,
        &graphs,
        &ont,
        "MATCH (p:Person) OPTIONAL MATCH (p:Person)-[:WORKS_AT]->(o:Organization) RETURN p.name, o.name",
        &Map::new(),
    )
    .await
    .unwrap();
    let grace = result.rows.iter().find(|r| r["p.name"] == "Grace").unwrap();
    assert!(grace["o.name"].is_null());
    let ada = result.rows.iter().find(|r| r["p.name"] == "Ada").unwrap();
    assert_eq!(ada["o.name"], "Acme");
}

#[tokio::test]
async fn or_unwind_and_with() {
    let (db, graphs, ont) = single_store().await;
    let result = run(
        &db,
        &graphs,
        &ont,
        "MATCH (p:Person) WHERE p.name = 'Ada' OR p.name = 'Grace' RETURN p.name",
        &Map::new(),
    )
    .await
    .unwrap();
    assert_eq!(result.rows.len(), 2);

    let mut params = Map::new();
    params.insert("ids".into(), json!(["p1", "p2"]));
    let result = run(
        &db,
        &graphs,
        &ont,
        "UNWIND $ids AS id MATCH (p:Person) WHERE p.ext_id = id RETURN p.name",
        &params,
    )
    .await
    .unwrap();
    assert_eq!(result.rows.len(), 2);

    let result = run(
        &db,
        &graphs,
        &ont,
        "MATCH (p:Person) WITH p.name AS name WHERE name = 'Ada' RETURN name",
        &Map::new(),
    )
    .await
    .unwrap();
    assert_eq!(result.rows.len(), 1);
    assert_eq!(result.rows[0]["name"], "Ada");
}

#[tokio::test]
async fn single_store_var_length() {
    let (db, graphs, ont) = single_store().await;
    let result = run(
        &db,
        &graphs,
        &ont,
        "MATCH (p:Person)-[:KNOWS*1..2]->(q:Person) RETURN p.name, q.name",
        &Map::new(),
    )
    .await
    .unwrap();
    assert!(result.rows.iter().any(|r| r["p.name"] == "Ada" && r["q.name"] == "Grace"));

    let err = run(
        &db,
        &graphs,
        &ont,
        "MATCH (p:Person)-[:KNOWS*1..4]->(q:Person) RETURN p.name",
        &Map::new(),
    )
    .await
    .unwrap_err();
    assert_eq!(err.code, "unsupported_cypher");
}

#[tokio::test]
async fn cross_store_optional_match_is_left_outer() {
    let (db, graphs, ont) = base().await;
    add_store(&db, "people").await;
    add_store(&db, "orgs").await;
    db.put_mapping("demo", &mapping("people", true, false, false, false), None)
        .await
        .unwrap();
    db.put_mapping("demo", &mapping("orgs", true, true, true, false), None)
        .await
        .unwrap();
    graphs.seed(
        "demo",
        "people",
        MemoryGraph {
            nodes: vec![node("Person", "p1", "Ada"), node("Person", "p2", "Grace")],
            rels: vec![],
        },
    );
    graphs.seed(
        "demo",
        "orgs",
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
    let result = run(
        &db,
        &graphs,
        &ont,
        "MATCH (p:Person) OPTIONAL MATCH (p:Person)-[:WORKS_AT]->(o:Organization) RETURN p.name, o.name",
        &Map::new(),
    )
    .await
    .unwrap();
    let ada = result.rows.iter().find(|r| r["p.name"] == "Ada").unwrap();
    assert_eq!(ada["o.name"], "Acme");
    let grace = result.rows.iter().find(|r| r["p.name"] == "Grace").unwrap();
    assert!(grace["o.name"].is_null());
}

#[tokio::test]
async fn cross_store_var_length_and_or_are_rejected() {
    let (db, graphs, ont) = base().await;
    add_store(&db, "left").await;
    add_store(&db, "right").await;
    db.put_mapping("demo", &mapping("left", true, false, false, true), None)
        .await
        .unwrap();
    db.put_mapping("demo", &mapping("right", true, false, false, true), None)
        .await
        .unwrap();
    graphs.seed(
        "demo",
        "left",
        MemoryGraph {
            nodes: vec![node("Person", "p1", "Ada"), node("Person", "p2", "Grace")],
            rels: vec![MemoryRel { rel_type: "KNOWS".into(), from: 0, to: 1, props: Map::new() }],
        },
    );
    graphs.seed(
        "demo",
        "right",
        MemoryGraph {
            nodes: vec![node("Person", "p2", "Grace"), node("Person", "p3", "Alan")],
            rels: vec![MemoryRel { rel_type: "KNOWS".into(), from: 0, to: 1, props: Map::new() }],
        },
    );
    let err = run(
        &db,
        &graphs,
        &ont,
        "MATCH (p:Person)-[:KNOWS*1..2]->(q:Person) RETURN q.name",
        &Map::new(),
    )
    .await
    .unwrap_err();
    assert_eq!(err.code, "unsupported_cypher");

    let (db, graphs, ont) = base().await;
    add_store(&db, "people").await;
    add_store(&db, "orgs").await;
    db.put_mapping("demo", &mapping("people", true, false, false, false), None)
        .await
        .unwrap();
    db.put_mapping("demo", &mapping("orgs", false, true, false, false), None)
        .await
        .unwrap();
    graphs.seed(
        "demo",
        "people",
        MemoryGraph {
            nodes: vec![node("Person", "p1", "Ada")],
            rels: vec![],
        },
    );
    graphs.seed(
        "demo",
        "orgs",
        MemoryGraph {
            nodes: vec![node("Organization", "o1", "Acme")],
            rels: vec![],
        },
    );
    let err = run(
        &db,
        &graphs,
        &ont,
        "MATCH (p:Person), (o:Organization) WHERE p.name = 'Ada' OR o.name = 'Acme' RETURN p.name, o.name",
        &Map::new(),
    )
    .await
    .unwrap_err();
    assert_eq!(err.code, "unsupported_cypher");
}

#[tokio::test]
async fn convenience_syntax_and_grouped_count() {
    let (db, graphs, ont) = single_store().await;
    let params = json!({"ids": ["p2"]}).as_object().unwrap().clone();
    let cases = [
        ("MATCH (p:Person) OPTIONAL MATCH (p)-[:WORKS_AT]->(o:Organization) RETURN o.name AS org, count(*) AS n ORDER BY n",
         json!([{"org": "Acme", "n": 1}, {"org": null, "n": 1}])),
        ("MATCH (p:Person) RETURN count(p), count(p.name)", json!([{"count(p)": 2, "count(p.name)": 2}])),
        ("MATCH (p:Person) RETURN p.name AS who ORDER BY who DESC", json!([{"who": "Grace"}, {"who": "Ada"}])),
        ("MATCH (p:Person) WHERE p.ext_id IN $ids RETURN p.name", json!([{"p.name": "Grace"}])),
        ("MATCH (p:Person) WHERE p.name CONTAINS 'da' OR (p.name STARTS WITH 'G' AND p.name ENDS WITH 'x') RETURN p.name;",
         json!([{"p.name": "Ada"}])),
        ("MATCH (p:Person) OPTIONAL MATCH (p)-[:WORKS_AT]->(o:Organization) WITH p, o WHERE o IS NULL RETURN p.name",
         json!([{"p.name": "Grace"}])),
        ("MATCH (p:Person) WHERE p.name IS NOT NULL AND NOT (p.name = 'Ada') RETURN p.name", json!([{"p.name": "Grace"}])),
        ("MATCH (p:Person {ext_id: 'p1'}) WITH p MATCH (p)-[:KNOWS]->(q:Person) RETURN q.name", json!([{"q.name": "Grace"}])),
        ("MATCH (p:Person) WHERE p.name = 'create set' RETURN p.name", json!([])),
    ];
    for (query, want) in cases {
        let result = run(&db, &graphs, &ont, query, &params).await.unwrap_or_else(|e| panic!("{query}: {e:?}"));
        assert_eq!(json!(result.rows), want, "{query}");
    }
    for (query, code) in [
        ("MATCH (p:Person) WHERE p.name = $nope RETURN p.name", "invalid_argument"),
        ("MATCH (p:Person) WHERE 한미 = 1 RETURN p", "unsupported_cypher"),
        ("MATCH (p:Person) WHERE p.name = 'abc", "unsupported_cypher"),
        ("MATCH (p) RETURN p", "unguarded_raw_rejected"),
        ("MATCH (p:Person) WITH p.name AS n MATCH (p) RETURN p", "unguarded_raw_rejected"),
        ("MATCH (p:Person) DETACH DELETE p", "write_rejected"),
    ] {
        let err = run(&db, &graphs, &ont, query, &params).await.unwrap_err();
        assert_eq!(err.code, code, "{query}");
    }
}

#[tokio::test]
async fn aggregate_functions() {
    let (db, graphs, ont) = single_store().await;
    let params = json!({"xs": [2, 4, null, 9], "ys": [1, 1.0, 2, null]}).as_object().unwrap().clone();
    let cases = [
        ("UNWIND $ys AS y RETURN count(DISTINCT y)", json!([{"count(DISTINCT y)": 2}])),
        ("UNWIND $xs AS x MATCH (p:Person) RETURN count(p) AS n, count(DISTINCT p) AS d", json!([{"n": 8, "d": 2}])),
        ("MATCH (p:Person) OPTIONAL MATCH (p)-[:WORKS_AT]->(o:Organization) RETURN count(DISTINCT o.name) AS d, count(DISTINCT o) AS e",
         json!([{"d": 1, "e": 1}])),
        ("MATCH (p:Person {ext_id: 'none'}) RETURN count(DISTINCT p.name) AS d", json!([{"d": 0}])),
        ("MATCH (p:Person) RETURN min(p.name), max(p.name)", json!([{"min(p.name)": "Ada", "max(p.name)": "Grace"}])),
        ("MATCH (p:Person) OPTIONAL MATCH (p)-[:WORKS_AT]->(o:Organization) RETURN o.name AS org, count(*) AS n, max(p.name) AS last ORDER BY last",
         json!([{"org": "Acme", "n": 1, "last": "Ada"}, {"org": null, "n": 1, "last": "Grace"}])),
        ("MATCH (p:Person) OPTIONAL MATCH (p)-[:WORKS_AT]->(o:Organization) RETURN collect(o.name) AS orgs", json!([{"orgs": ["Acme"]}])),
        ("MATCH (p:Person {ext_id: 'p1'}) RETURN collect(p) AS ps", json!([{"ps": [{"ext_id": "p1", "name": "Ada"}]}])),
        ("UNWIND $xs AS x RETURN sum(x) AS s, avg(x) AS a, min(x) AS lo, max(x) AS hi", json!([{"s": 15, "a": 5.0, "lo": 2, "hi": 9}])),
        ("MATCH (p:Person {ext_id: 'none'}) RETURN max(p.name) AS m, sum(p.name) AS s, avg(p.name) AS a, collect(p.name) AS c",
         json!([{"m": null, "s": 0, "a": null, "c": []}])),
        ("MATCH (max:Person) RETURN max.name ORDER BY max.name LIMIT 1", json!([{"max.name": "Ada"}])),
    ];
    for (query, want) in cases {
        let result = run(&db, &graphs, &ont, query, &params).await.unwrap_or_else(|e| panic!("{query}: {e:?}"));
        assert_eq!(json!(result.rows), want, "{query}");
    }
    for (query, code) in [
        ("MATCH (p:Person) RETURN sum(p.name)", "invalid_argument"),
        ("MATCH (p:Person) RETURN max(*)", "unsupported_cypher"),
        ("MATCH (p:Person) RETURN count(DISTINCT *)", "unsupported_cypher"),
        ("MATCH (p:Person)-[r:WORKS_AT]->(o:Organization) RETURN count(DISTINCT r)", "unsupported_cypher"),
        ("MATCH (p:Person) RETURN max(p.nope)", "ontology_guard_rejected"),
        ("MATCH (p:Person) WITH max(p.name) AS m RETURN m", "unsupported_cypher"),
    ] {
        let err = run(&db, &graphs, &ont, query, &params).await.unwrap_err();
        assert_eq!(err.code, code, "{query}");
    }
}
