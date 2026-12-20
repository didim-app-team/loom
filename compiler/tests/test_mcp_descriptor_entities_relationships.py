"""M6: mcp_tool_descriptors expose entity/relationship detail (no ontology YAML read)."""

from __future__ import annotations

from pathlib import Path

from compiler.compile import compile_artifacts, compile_tenant
from compiler.load import load_catalog, load_ontology, load_tenant

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "tenants" / "demo"
DART = ROOT / "tenants" / "dart"
DEMO_CATALOG = DEMO / "stores" / "hydra" / "catalog.yaml"
DART_ENTITIES = {
    "BusinessGroup", "CorporateEvent", "Filing", "Organization", "Person", "Security",
    "BalanceSheet", "IncomeStatement", "CashFlow",
    "BalanceSheetLine", "IncomeStatementLine", "CashFlowLine",
}


def test_compile_artifacts_mcp_includes_entity_and_relationship_detail() -> None:
    mcp = compile_artifacts(
        load_ontology(DEMO / "ontology.yaml"),
        load_catalog(DEMO_CATALOG),
    )["mcp_tool_descriptors"]

    assert mcp["entities"] == {
        "Organization": {
            "id_keys": ["ext_id"],
            "properties": ["ext_id", "name"],
            "filterable": ["name"],
        },
        "Person": {
            "id_keys": ["ext_id"],
            "properties": ["ext_id", "name"],
            "filterable": ["name"],
        },
    }
    assert mcp["relationships"] == {
        "WORKS_AT": {
            "from": "Person",
            "to": "Organization",
            "properties": [],
            "default_direction": "out",
        }
    }


def test_compile_tenant_dart_mcp_entities_cover_full_ontology() -> None:
    mcp = compile_tenant(load_tenant(DART))["mcp_tool_descriptors"]
    assert set(mcp["entities"]) == DART_ENTITIES
    assert mcp["entities"]["Person"]["filterable"] == ["name"]
    assert mcp["relationships"]["OFFICER_OF"]["default_direction"] == "out"
    assert "WORKS_AT" not in mcp["relationships"]
    assert [s["store_id"] for s in mcp["stores"]] == ["hydra", "puppy"]


def test_puppy_single_store_still_emits_full_ontology_entity_detail() -> None:
    """allowed_* may be mapping-scoped; entities/relationships stay ontology SSOT."""
    catalog = load_catalog(DART / "stores" / "puppy" / "catalog.yaml")
    # Narrow hosts + mappings to Organization only (hosts ⊆ mappings for puppy).
    catalog = {
        **catalog,
        "hosts": {"entities": ["Organization"], "relationships": []},
        "mappings": {
            "entities": {
                "Organization": catalog["mappings"]["entities"]["Organization"],
            },
            "relationships": {},
        },
    }
    mcp = compile_artifacts(load_ontology(DART / "ontology.yaml"), catalog)[
        "mcp_tool_descriptors"
    ]
    assert mcp["allowed_entity_types"] == ["Organization"]
    assert set(mcp["entities"]) == DART_ENTITIES
    assert "OFFICER_OF" in mcp["relationships"]
