"""M6: hydra extract_schema scope = store hosts; deterministic key order."""

from __future__ import annotations

from compiler.artifacts import extract_schema
from compiler.compile import compile_artifacts


def _ontology_with_extra_types() -> dict:
    return {
        "ontology_version": "0.1.0",
        "entities": [
            {
                "name": "Zebra",
                "id_keys": ["code"],
                "properties": [
                    {"name": "code", "type": "string", "required": True}
                ],
            },
            {
                "name": "Apple",
                "id_keys": ["code"],
                "properties": [
                    {"name": "z_field", "type": "string"},
                    {"name": "a_field", "type": "string"},
                    {"name": "code", "type": "string", "required": True},
                ],
            },
            {
                "name": "Orphan",
                "id_keys": ["code"],
                "properties": [
                    {"name": "code", "type": "string", "required": True}
                ],
            },
        ],
        "relationships": [
            {
                "name": "ZZ_LINK",
                "from": "Zebra",
                "to": "Apple",
                "properties": [
                    {"name": "z_attr", "type": "string"},
                    {"name": "a_attr", "type": "string"},
                ],
            },
            {
                "name": "AA_LINK",
                "from": "Apple",
                "to": "Zebra",
                "properties": [],
            },
            {
                "name": "ORPHAN_LINK",
                "from": "Orphan",
                "to": "Apple",
                "properties": [],
            },
        ],
    }


def _hydra_catalog_hosts_subset() -> dict:
    return {
        "store_id": "hydra",
        "tenant_id": "t1",
        "ontology_version": "0.1.0",
        "backend": "hydra",
        "hosts": {
            "entities": ["Zebra", "Apple"],  # deliberate unsorted input
            "relationships": ["ZZ_LINK", "AA_LINK"],
        },
        "sources": [],
        "mappings": {"entities": {}, "relationships": {}},
    }


def test_extract_schema_includes_only_hosted_types() -> None:
    schema = compile_artifacts(
        _ontology_with_extra_types(),
        _hydra_catalog_hosts_subset(),
    )["extract_schema"]
    assert set(schema["entities"]) == {"Apple", "Zebra"}
    assert "Orphan" not in schema["entities"]
    assert set(schema["relationships"]) == {"AA_LINK", "ZZ_LINK"}
    assert "ORPHAN_LINK" not in schema["relationships"]


def test_extract_schema_entity_and_relationship_keys_sorted() -> None:
    schema = compile_artifacts(
        _ontology_with_extra_types(),
        _hydra_catalog_hosts_subset(),
    )["extract_schema"]
    assert list(schema["entities"]) == ["Apple", "Zebra"]
    assert list(schema["relationships"]) == ["AA_LINK", "ZZ_LINK"]


def test_extract_schema_property_maps_sorted_by_name() -> None:
    schema = extract_schema(
        ontology_version="0.1.0",
        store_id="hydra",
        entities=[
            {
                "name": "Apple",
                "id_keys": ["code"],
                "properties": [
                    {"name": "z_field", "type": "string"},
                    {"name": "a_field", "type": "string"},
                    {"name": "code", "type": "string", "required": True},
                ],
            }
        ],
        relationships=[
            {
                "name": "ZZ_LINK",
                "from": "Apple",
                "to": "Apple",
                "properties": [
                    {"name": "z_attr", "type": "string"},
                    {"name": "a_attr", "type": "string"},
                ],
            }
        ],
    )
    assert list(schema["entities"]["Apple"]["properties"]) == [
        "a_field",
        "code",
        "z_field",
    ]
    assert list(schema["relationships"]["ZZ_LINK"]["properties"]) == [
        "a_attr",
        "z_attr",
    ]


def test_hydra_load_templates_follow_extract_hosts_scope() -> None:
    out = compile_artifacts(
        _ontology_with_extra_types(),
        _hydra_catalog_hosts_subset(),
    )
    templates = out["hydra_load_templates"]["templates"]
    assert set(templates["entities"]) == {"Apple", "Zebra"}
    assert set(templates["relationships"]) == {"AA_LINK", "ZZ_LINK"}
    assert list(templates["entities"]) == ["Apple", "Zebra"]
    assert list(templates["relationships"]) == ["AA_LINK", "ZZ_LINK"]
