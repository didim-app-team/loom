"""backend: puppy → puppy_schema.json + mcp descriptors (extract/hydra 미생성)."""

from __future__ import annotations

from pathlib import Path

import pytest

from compiler.compile import compile_artifacts
from compiler.load import load_ontology

ROOT = Path(__file__).resolve().parents[2]
PILOT = ROOT / "tenants" / "demo" / "ontology.yaml"

PUPPY_CATALOG = {
    "store_id": "puppy",
    "tenant_id": "demo",
    "ontology_version": "0.1.0",
    "backend": "puppy",
    "sources": [
        {
            "name": "primary",
            "type": "postgresql",
            "secret_ref": "tenants/demo/primary",
        }
    ],
    "mappings": {
        "entities": {
            "Person": {
                "catalog": "primary",
                "schema": "public",
                "table": "people",
                "fields": {
                    "ext_id": "id",
                    "name": "name",
                },
            },
            "Organization": {
                "catalog": "primary",
                "schema": "public",
                "table": "organizations",
                "fields": {
                    "ext_id": "id",
                    "name": "name",
                },
            },
        },
        "relationships": {
            "WORKS_AT": {
                "catalog": "primary",
                "schema": "public",
                "table": "works_at",
                "from_fields": {"ext_id": "person_id"},
                "to_fields": {"ext_id": "org_id"},
                "fields": {},
            }
        },
    },
}


def test_compile_puppy_emits_schema_and_mcp_only() -> None:
    out = compile_artifacts(load_ontology(PILOT), PUPPY_CATALOG)
    assert set(out) == {"puppy_schema", "mcp_tool_descriptors"}
    assert "extract_schema" not in out
    assert "hydra_load_templates" not in out
    schema = out["puppy_schema"]
    assert schema["ontology_version"] == "0.1.0"
    assert schema["store_id"] == "puppy"
    assert schema["backend"] == "puppy"
    assert schema["tenant_id"] == "demo"
    mcp = out["mcp_tool_descriptors"]
    assert mcp["ontology_version"] == "0.1.0"
    assert mcp["tenant_id"] == "demo"
    assert "backend" not in mcp
    assert mcp["stores"][0]["store_id"] == "puppy"


def test_puppy_schema_catalog_nodes_edges() -> None:
    schema = compile_artifacts(load_ontology(PILOT), PUPPY_CATALOG)["puppy_schema"]
    assert schema["catalog"] == [
        {
            "name": "primary",
            "type": "postgresql",
            "secret_ref": "tenants/demo/primary",
        }
    ]
    labels = sorted(n["label"] for n in schema["node"])
    assert labels == ["Organization", "Person"]
    org = next(n for n in schema["node"] if n["label"] == "Organization")
    assert org["id"] == [{"name": "ext_id", "type": "STRING"}]
    assert org["attribute"] == [
        {"name": "ext_id", "type": "STRING"},
        {"name": "name", "type": "STRING"},
    ]
    eds = org["dataSourceGroup"]["externalDataSource"]
    assert eds["enabled"] is True
    assert eds["catalog"] == "primary"
    assert eds["schema"] == "public"
    assert eds["table"] == "organizations"
    assert eds["mappedField"] == [
        {"sourceFieldName": "id", "targetFieldName": "ext_id"},
        {"sourceFieldName": "name", "targetFieldName": "name"},
    ]

    assert len(schema["edge"]) == 1
    edge = schema["edge"][0]
    assert edge["label"] == "WORKS_AT"
    assert edge["fromNodeLabel"] == "Person"
    assert edge["toNodeLabel"] == "Organization"
    assert edge["fromKey"] == [{"name": "person_id", "type": "STRING"}]
    assert edge["toKey"] == [{"name": "org_id", "type": "STRING"}]
    # 엣지 id = fromKey + toKey 열 (계약: (type, from, to) 유일). 읽히도록 attribute에도 포함.
    assert edge["id"] == [
        {"name": "person_id", "type": "STRING"},
        {"name": "org_id", "type": "STRING"},
    ]
    assert edge["attribute"][:2] == edge["id"]
    eeds = edge["dataSourceGroup"]["externalDataSource"]
    assert eeds["table"] == "works_at"
    assert eeds["mappedField"] == [
        {"sourceFieldName": "person_id", "targetFieldName": "person_id"},
        {"sourceFieldName": "org_id", "targetFieldName": "org_id"},
    ]


def test_puppy_mcp_allows_mapped_types_only() -> None:
    mcp = compile_artifacts(load_ontology(PILOT), PUPPY_CATALOG)["mcp_tool_descriptors"]
    assert mcp["allowed_entity_types"] == ["Organization", "Person"]
    assert mcp["allowed_relationship_types"] == ["WORKS_AT"]
    assert mcp["filter_operators"] == ["eq"]
    assert set(mcp["tools"]) >= {
        "list_entity_types",
        "list_relationship_types",
        "search_entities",
        "run_cypher",
    }


def test_puppy_mcp_excludes_unmapped_entity() -> None:
    """매핑 없는 Canonical 타입은 MCP 허용 목록에 넣지 않는다."""
    catalog = {
        **PUPPY_CATALOG,
        "mappings": {
            "entities": {
                "Organization": PUPPY_CATALOG["mappings"]["entities"]["Organization"],
            },
            "relationships": {},
        },
    }
    out = compile_artifacts(load_ontology(PILOT), catalog)
    assert [n["label"] for n in out["puppy_schema"]["node"]] == ["Organization"]
    assert out["mcp_tool_descriptors"]["allowed_entity_types"] == ["Organization"]
    assert out["mcp_tool_descriptors"]["allowed_relationship_types"] == []


def test_puppy_rejects_field_target_not_in_ontology() -> None:
    catalog = {
        **PUPPY_CATALOG,
        "mappings": {
            "entities": {
                "Organization": {
                    "catalog": "primary",
                    "schema": "public",
                    "table": "organizations",
                    "fields": {"ext_id": "id", "bogus": "x"},
                }
            },
            "relationships": {},
        },
    }
    with pytest.raises(ValueError, match="bogus"):
        compile_artifacts(load_ontology(PILOT), catalog)


def test_puppy_rejects_missing_id_key_in_fields() -> None:
    catalog = {
        **PUPPY_CATALOG,
        "mappings": {
            "entities": {
                "Organization": {
                    "catalog": "primary",
                    "schema": "public",
                    "table": "organizations",
                    "fields": {"name": "name"},
                }
            },
            "relationships": {},
        },
    }
    with pytest.raises(ValueError, match="id_keys"):
        compile_artifacts(load_ontology(PILOT), catalog)


def test_puppy_rejects_unknown_mapped_entity() -> None:
    catalog = {
        **PUPPY_CATALOG,
        "mappings": {
            "entities": {
                "Alien": {
                    "catalog": "primary",
                    "schema": "public",
                    "table": "aliens",
                    "fields": {"ext_id": "id"},
                }
            },
            "relationships": {},
        },
    }
    with pytest.raises(ValueError, match="Alien"):
        compile_artifacts(load_ontology(PILOT), catalog)


def test_puppy_rejects_relationship_with_unmapped_endpoint() -> None:
    catalog = {
        **PUPPY_CATALOG,
        "mappings": {
            "entities": {
                "Organization": PUPPY_CATALOG["mappings"]["entities"]["Organization"],
            },
            "relationships": {
                "WORKS_AT": PUPPY_CATALOG["mappings"]["relationships"]["WORKS_AT"],
            },
        },
    }
    with pytest.raises(ValueError, match="Person"):
        compile_artifacts(load_ontology(PILOT), catalog)


def test_puppy_float_property_maps_to_double() -> None:
    ontology = {
        "ontology_version": "0.1.0",
        "entities": [
            {
                "name": "Org",
                "id_keys": ["ext_id"],
                "properties": [
                    {"name": "ext_id", "type": "string", "required": True},
                    {"name": "revenue", "type": "float"},
                ],
            }
        ],
        "relationships": [],
    }
    catalog = {
        **PUPPY_CATALOG,
        "mappings": {
            "entities": {
                "Org": {
                    "catalog": "primary",
                    "schema": "dart",
                    "table": "org",
                    "fields": {"ext_id": "id", "revenue": "revenue"},
                }
            },
            "relationships": {},
        },
    }
    schema = compile_artifacts(ontology, catalog)["puppy_schema"]
    node = schema["node"][0]
    assert node["attribute"] == [
        {"name": "ext_id", "type": "STRING"},
        {"name": "revenue", "type": "DOUBLE"},
    ]


def test_puppy_bool_property_maps_to_boolean() -> None:
    ontology = {
        "ontology_version": "0.1.0",
        "entities": [
            {
                "name": "Org",
                "id_keys": ["ext_id"],
                "properties": [
                    {"name": "ext_id", "type": "string", "required": True},
                    {"name": "listed", "type": "bool"},
                ],
            }
        ],
        "relationships": [],
    }
    catalog = {
        **PUPPY_CATALOG,
        "mappings": {
            "entities": {
                "Org": {
                    "catalog": "primary",
                    "schema": "dart",
                    "table": "org",
                    "fields": {"ext_id": "id", "listed": "listed"},
                }
            },
            "relationships": {},
        },
    }
    node = compile_artifacts(ontology, catalog)["puppy_schema"]["node"][0]
    assert {"name": "listed", "type": "BOOLEAN"} in node["attribute"]


def test_puppy_edge_id_dedupes_shared_key_columns_and_keeps_property_attributes() -> None:
    ontology = {
        "ontology_version": "0.1.0",
        "entities": [
            {
                "name": "Org",
                "id_keys": ["ext_id"],
                "properties": [{"name": "ext_id", "type": "string", "required": True}],
            },
            {
                "name": "Stmt",
                "id_keys": ["corp_code", "year"],
                "properties": [
                    {"name": "corp_code", "type": "string", "required": True},
                    {"name": "year", "type": "string", "required": True},
                ],
            },
        ],
        "relationships": [
            {
                "name": "REPORTS",
                "from": "Org",
                "to": "Stmt",
                "properties": [{"name": "note", "type": "string"}],
            }
        ],
    }
    mapping = {"catalog": "primary", "schema": "dart"}
    catalog = {
        **PUPPY_CATALOG,
        "hosts": {"entities": ["Org", "Stmt"], "relationships": ["REPORTS"]},
        "mappings": {
            "entities": {
                "Org": {**mapping, "table": "org", "fields": {"ext_id": "id"}},
                "Stmt": {
                    **mapping,
                    "table": "stmt",
                    "fields": {"corp_code": "corp_code", "year": "yr"},
                },
            },
            "relationships": {
                "REPORTS": {
                    **mapping,
                    "table": "stmt",
                    "from_fields": {"ext_id": "corp_code"},
                    "to_fields": {"corp_code": "corp_code", "year": "yr"},
                    "fields": {"note": "note"},
                }
            },
        },
    }
    edge = compile_artifacts(ontology, catalog)["puppy_schema"]["edge"][0]
    assert [k["name"] for k in edge["id"]] == ["corp_code", "yr"]
    assert [a["name"] for a in edge["attribute"]] == ["corp_code", "yr", "note"]
    assert [m["targetFieldName"] for m in edge["dataSourceGroup"]["externalDataSource"]["mappedField"]] == [
        "corp_code",
        "yr",
        "note",
    ]
