"""Store artifacts stamp store_id/backend; tenant mcp has stores[] + hosts (M6)."""

from __future__ import annotations

from pathlib import Path

import pytest

from compiler.artifacts import artifact_root, mcp_tool_descriptors
from compiler.compile import compile_artifacts, compile_tenant
from compiler.load import load_catalog, load_ontology, load_tenant

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "tenants" / "demo"
DART = ROOT / "tenants" / "dart"
DEMO_CATALOG = DEMO / "stores" / "hydra" / "catalog.yaml"


def test_artifact_root_requires_store_id() -> None:
    with pytest.raises(ValueError, match="store_id"):
        artifact_root(
            ontology_version="0.1.0",
            store_id="",
            backend="hydra",
        )


def test_artifact_root_stamps_store_id_backend_optional_tenant() -> None:
    assert artifact_root(
        ontology_version="0.1.0",
        store_id="hydra",
        backend="hydra",
        tenant_id="demo",
    ) == {
        "ontology_version": "0.1.0",
        "store_id": "hydra",
        "backend": "hydra",
        "tenant_id": "demo",
    }
    assert artifact_root(
        ontology_version="0.1.0",
        store_id="puppy",
        backend="puppy",
    ) == {
        "ontology_version": "0.1.0",
        "store_id": "puppy",
        "backend": "puppy",
    }


def test_mcp_tool_descriptors_includes_stores_and_hosts() -> None:
    out = mcp_tool_descriptors(
        ontology_version="0.1.0",
        tenant_id="dart",
        stores=[
            {
                "store_id": "hydra",
                "backend": "hydra",
                "hosts": {
                    "entities": ["Person", "Organization"],
                    "relationships": ["WORKS_AT"],
                },
            },
            {
                "store_id": "puppy",
                "backend": "puppy",
                "hosts": {
                    "entities": ["Organization", "Person"],
                    "relationships": ["WORKS_AT"],
                },
            },
        ],
        allowed_entity_types=["Organization", "Person"],
        allowed_relationship_types=["WORKS_AT"],
        entities={},
        relationships={},
    )
    assert out["ontology_version"] == "0.1.0"
    assert out["tenant_id"] == "dart"
    assert "backend" not in out
    assert "store_id" not in out
    assert out["stores"] == [
        {
            "store_id": "hydra",
            "backend": "hydra",
            "hosts": {
                "entities": ["Organization", "Person"],
                "relationships": ["WORKS_AT"],
            },
        },
        {
            "store_id": "puppy",
            "backend": "puppy",
            "hosts": {
                "entities": ["Organization", "Person"],
                "relationships": ["WORKS_AT"],
            },
        },
    ]


def test_compile_artifacts_stamps_store_id_and_mcp_stores() -> None:
    out = compile_artifacts(
        load_ontology(DEMO / "ontology.yaml"),
        load_catalog(DEMO_CATALOG),
    )
    for name in ("extract_schema", "hydra_load_templates"):
        artifact = out[name]
        assert artifact["store_id"] == "hydra", name
        assert artifact["backend"] == "hydra", name
        assert artifact["tenant_id"] == "demo", name

    mcp = out["mcp_tool_descriptors"]
    assert mcp["tenant_id"] == "demo"
    assert "backend" not in mcp
    assert mcp["stores"] == [
        {
            "store_id": "hydra",
            "backend": "hydra",
            "hosts": {
                "entities": ["Organization", "Person"],
                "relationships": ["WORKS_AT"],
            },
        }
    ]


def test_compile_tenant_demo_and_dart() -> None:
    demo = compile_tenant(load_tenant(DEMO))
    assert set(demo["stores"]) == {"hydra"}
    assert set(demo["stores"]["hydra"]) == {
        "extract_schema",
        "hydra_load_templates",
    }
    assert demo["mcp_tool_descriptors"]["stores"][0]["store_id"] == "hydra"

    dart = compile_tenant(load_tenant(DART))
    assert set(dart["stores"]) == {"hydra", "puppy"}
    assert set(dart["stores"]["puppy"]) == {"puppy_schema"}
    assert [s["store_id"] for s in dart["mcp_tool_descriptors"]["stores"]] == [
        "hydra",
        "puppy",
    ]
    assert dart["mcp_tool_descriptors"]["allowed_entity_types"] == [
        "BalanceSheet",
        "BalanceSheetLine",
        "BusinessGroup",
        "CashFlow",
        "CashFlowLine",
        "CorporateEvent",
        "Filing",
        "IncomeStatement",
        "IncomeStatementLine",
        "Organization",
        "Person",
        "Security",
    ]
