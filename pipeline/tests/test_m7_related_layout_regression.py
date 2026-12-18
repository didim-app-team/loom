"""M7 closeout: related tests lock store layout without live data reload.

Operational puppy/Hydra re-ingest is out of scope — fixtures + path helpers only.
"""

from __future__ import annotations

from pathlib import Path

from pipeline.ingest import ingest_documents
from pipeline.opendart.fetch import documents_from_opendart
from pipeline.opendart.pg import tables_from_opendart
from pipeline.paths import tenant_ontology_path, tenant_store_path

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "pipeline" / "tests" / "fixtures" / "opendart"


def test_tenant_trees_use_stores_layout_not_legacy_catalog() -> None:
    assert (ROOT / tenant_ontology_path("demo")).is_file()
    assert (ROOT / tenant_ontology_path("dart")).is_file()
    assert (ROOT / tenant_store_path("demo", "hydra", "catalog.yaml")).is_file()
    assert (ROOT / tenant_store_path("dart", "hydra", "catalog.yaml")).is_file()
    assert (ROOT / tenant_store_path("dart", "puppy", "catalog.yaml")).is_file()
    assert (ROOT / tenant_store_path("dart", "hydra", "sources.yaml")).is_file()
    assert not (ROOT / "tenants" / "demo" / "catalog.yaml").exists()
    assert not (ROOT / "tenants" / "dart" / "catalog.yaml").exists()
    assert not (ROOT / "tenants" / "demo" / "sources.yaml").exists()


def test_opendart_fixtures_cover_hydra_and_puppy_without_network() -> None:
    import json

    company = json.loads((FIXTURE / "company.json").read_text(encoding="utf-8"))
    executives = json.loads((FIXTURE / "exctv_sttus.json").read_text(encoding="utf-8"))
    docs = documents_from_opendart(
        corp_code="00100000",
        company=company,
        executives=executives,
    )
    loaded = ingest_documents(docs)
    assert loaded[0].fields["ext_id"] == "00100000"
    tables = tables_from_opendart(company=company, executives=executives)
    assert tables.organizations[0]["ext_id"] == "00100000"
    assert tables.persons[0]["ext_id"].startswith("00100000:")
