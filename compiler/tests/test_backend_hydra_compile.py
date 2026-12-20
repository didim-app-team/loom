"""backend: hydra → extract_schema + hydra_load_templates + mcp descriptors (M1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from compiler.compile import compile_artifacts
from compiler.load import load_catalog, load_ontology

ROOT = Path(__file__).resolve().parents[2]
PILOT = ROOT / "tenants" / "demo" / "ontology.yaml"
DEMO_CATALOG = ROOT / "tenants" / "demo" / "stores" / "hydra" / "catalog.yaml"


def test_load_pilot_and_demo_catalog() -> None:
    ontology = load_ontology(PILOT)
    catalog = load_catalog(DEMO_CATALOG)
    assert ontology["ontology_version"] == "0.1.0"
    assert catalog["tenant_id"] == "demo"
    assert catalog["backend"] == "hydra"


def test_compile_hydra_emits_three_artifacts() -> None:
    out = compile_artifacts(load_ontology(PILOT), load_catalog(DEMO_CATALOG))
    assert set(out) == {
        "extract_schema",
        "hydra_load_templates",
        "mcp_tool_descriptors",
    }
    for name in ("extract_schema", "hydra_load_templates"):
        artifact = out[name]
        assert artifact["ontology_version"] == "0.1.0", name
        assert artifact["store_id"] == "hydra", name
        assert artifact["backend"] == "hydra", name
        assert artifact["tenant_id"] == "demo", name
    mcp = out["mcp_tool_descriptors"]
    assert mcp["tenant_id"] == "demo"
    assert "backend" not in mcp
    assert mcp["stores"][0]["store_id"] == "hydra"


def test_extract_schema_matches_pilot_contract() -> None:
    schema = compile_artifacts(load_ontology(PILOT), load_catalog(DEMO_CATALOG))[
        "extract_schema"
    ]
    assert schema["entities"]["Person"] == {
        "id_keys": ["ext_id"],
        "required_properties": ["ext_id"],
        "properties": {"ext_id": "string", "name": "string"},
        "extract_hints": {"aliases": ["person", "employee"]},
    }
    assert schema["entities"]["Organization"]["id_keys"] == ["ext_id"]
    assert schema["relationships"]["WORKS_AT"] == {
        "from": "Person",
        "to": "Organization",
        "properties": {},
        "extract_hints": {"aliases": ["works at", "employed by"]},
    }
    assert schema["pending_review_policy"]["identity_ambiguous"] == "er_pending"
    assert schema["pending_review_policy"]["discard"] is False


def test_hydra_templates_and_mcp_from_pilot() -> None:
    out = compile_artifacts(load_ontology(PILOT), load_catalog(DEMO_CATALOG))
    templates = out["hydra_load_templates"]["templates"]
    assert "Person" in templates["entities"]
    assert "Organization" in templates["entities"]
    assert "WORKS_AT" in templates["relationships"]
    assert "PendingReview" in templates["pending_review"]
    assert "MERGE (n {id: row.id})" in templates["entities"]["Person"]
    assert "n.store_id = row.store_id" in templates["entities"]["Person"]
    assert "$tenant_id" not in templates["entities"]["Person"]

    mcp = out["mcp_tool_descriptors"]
    assert mcp["allowed_entity_types"] == ["Organization", "Person"]
    assert mcp["allowed_relationship_types"] == ["WORKS_AT"]
    assert mcp["stores"][0]["hosts"]["entities"] == ["Organization", "Person"]
    assert mcp["filter_operators"] == ["eq"]
    assert "search_entities" in mcp["tools"]
    assert "run_cypher" in mcp["tools"]


def test_compile_rejects_ontology_version_mismatch() -> None:
    ontology = load_ontology(PILOT)
    catalog = load_catalog(DEMO_CATALOG)
    catalog = {**catalog, "ontology_version": "9.9.9"}
    with pytest.raises(ValueError, match="ontology_version"):
        compile_artifacts(ontology, catalog)


def test_compile_rejects_invalid_backend() -> None:
    ontology = load_ontology(PILOT)
    catalog = {**load_catalog(DEMO_CATALOG), "backend": "both"}
    with pytest.raises(ValueError, match="backend"):
        compile_artifacts(ontology, catalog)


def test_required_properties_include_explicit_required_and_id_keys() -> None:
    ontology = {
        "ontology_version": "0.1.0",
        "entities": [
            {
                "name": "Thing",
                "id_keys": ["code"],
                "properties": [
                    {"name": "code", "type": "string", "required": True},
                    {"name": "label", "type": "string", "required": True},
                    {"name": "note", "type": "string"},
                ],
            }
        ],
        "relationships": [],
    }
    catalog = {
        "store_id": "hydra",
        "tenant_id": "t1",
        "ontology_version": "0.1.0",
        "backend": "hydra",
        "hosts": {"entities": ["Thing"], "relationships": []},
        "sources": [],
        "mappings": {"entities": {}, "relationships": {}},
    }
    schema = compile_artifacts(ontology, catalog)["extract_schema"]
    assert schema["entities"]["Thing"]["required_properties"] == ["code", "label"]
