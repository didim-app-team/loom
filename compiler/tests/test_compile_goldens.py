"""M6 golden regression: compile_tenant / composite id_keys artifacts (store_id)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from compiler.compile import compile_artifacts, compile_tenant
from compiler.load import load_tenant

ROOT = Path(__file__).resolve().parents[2]
GOLDENS = Path(__file__).resolve().parent / "goldens"


def _load_golden(name: str) -> Any:
    path = GOLDENS / name
    return json.loads(path.read_text(encoding="utf-8"))


def _assert_matches_golden(actual: Any, name: str) -> None:
    expected = _load_golden(name)
    assert actual == expected, f"golden drift: {name}"


def test_demo_compile_tenant_matches_golden() -> None:
    out = compile_tenant(load_tenant(ROOT / "tenants" / "demo"))
    _assert_matches_golden(out, "demo.compile_tenant.json")
    assert out["stores"]["hydra"]["hydra_load_templates"]["store_id"] == "hydra"
    person = out["stores"]["hydra"]["hydra_load_templates"]["templates"]["entities"][
        "Person"
    ]
    assert "n.store_id = row.store_id" in person
    assert "$tenant_id" not in person


def test_dart_compile_tenant_matches_golden() -> None:
    out = compile_tenant(load_tenant(ROOT / "tenants" / "dart"))
    _assert_matches_golden(out, "dart.compile_tenant.json")
    assert set(out["stores"]) == {"hydra", "puppy"}
    assert [s["store_id"] for s in out["mcp_tool_descriptors"]["stores"]] == [
        "hydra",
        "puppy",
    ]
    assert "puppy_schema" in out["stores"]["puppy"]
    assert "extract_schema" in out["stores"]["hydra"]


def test_composite_id_keys_compile_artifacts_matches_golden() -> None:
    ontology = {
        "ontology_version": "0.1.0",
        "entities": [
            {
                "name": "OrgUnit",
                "id_keys": ["org_code", "code"],
                "properties": [
                    {"name": "org_code", "type": "string", "required": True},
                    {"name": "code", "type": "string", "required": True},
                    {"name": "label", "type": "string"},
                ],
            },
            {
                "name": "Person",
                "id_keys": ["ext_id"],
                "properties": [
                    {"name": "ext_id", "type": "string", "required": True},
                    {"name": "name", "type": "string"},
                ],
            },
        ],
        "relationships": [
            {
                "name": "MEMBER_OF",
                "from": "Person",
                "to": "OrgUnit",
                "properties": [],
            }
        ],
    }
    catalog = {
        "store_id": "hydra",
        "tenant_id": "fixture",
        "ontology_version": "0.1.0",
        "backend": "hydra",
        "hosts": {
            "entities": ["OrgUnit", "Person"],
            "relationships": ["MEMBER_OF"],
        },
        "sources": [],
        "mappings": {"entities": {}, "relationships": {}},
    }
    out = compile_artifacts(ontology, catalog)
    _assert_matches_golden(out, "composite_id_keys.compile_artifacts.json")
    org = out["hydra_load_templates"]["templates"]["entities"]["OrgUnit"]
    assert "MERGE (n {id: row.id})" in org
    assert "n.org_code = row.org_code" in org and "n.code = row.code" in org
    assert "tenant_id" not in org
