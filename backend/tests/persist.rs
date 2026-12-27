use loom_backend::domain::{Ontology, Tenant};
use loom_backend::persist::{OntologyRepo, PutOutcome, SqliteStore, TenantRepo};

async fn store() -> SqliteStore {
    SqliteStore::connect("sqlite::memory:").await.unwrap()
}

fn tenant(id: &str) -> Tenant {
    Tenant {
        id: id.into(),
        name: "Demo".into(),
        ontology_version: "0.1.0".into(),
        revision: 1,
    }
}

#[tokio::test]
async fn ontology_roundtrip_and_if_match() {
    let db = store().await;
    db.insert_tenant(&tenant("demo"), &Ontology::empty())
        .await
        .unwrap();
    let (ont, rev) = db.get_ontology("demo").await.unwrap().unwrap();
    assert_eq!(rev, 1);
    assert_eq!(ont.ontology_version, "0.1.0");

    let mut next = Ontology::empty();
    next.ontology_version = "0.1.1".into();
    assert_eq!(
        db.put_ontology("demo", &next, 1).await.unwrap(),
        PutOutcome::Updated(2)
    );
    assert_eq!(
        db.put_ontology("demo", &next, 1).await.unwrap(),
        PutOutcome::Mismatch
    );
    let tenant = db.get_tenant("demo").await.unwrap().unwrap();
    assert_eq!(tenant.ontology_version, "0.1.1");
    assert_eq!(tenant.revision, 2);
}

#[tokio::test]
async fn tenant_delete_cascades_ontology() {
    let db = store().await;
    db.insert_tenant(&tenant("demo"), &Ontology::empty())
        .await
        .unwrap();
    assert!(db.delete_tenant("demo").await.unwrap());
    assert!(db.get_ontology("demo").await.unwrap().is_none());
}
