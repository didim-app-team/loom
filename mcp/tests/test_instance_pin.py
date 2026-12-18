"""MCP instance pin = tenant_id + ontology_version + backend (ARCHITECTURE §6.1)."""

from __future__ import annotations

import pytest

from mcp.instance import (
    McpInstance,
    McpInstanceError,
    McpPin,
    OntologyVersionMismatch,
    as_is_store_id,
)


def _descriptors(
    *,
    tenant_id: str = "demo",
    ontology_version: str = "0.1.0",
    backend: str = "hydra",
) -> dict:
    return {
        "tenant_id": tenant_id,
        "ontology_version": ontology_version,
        "backend": backend,
        "allowed_entity_types": ["Person", "Organization"],
        "allowed_relationship_types": ["WORKS_AT"],
        "filter_operators": ["eq"],
        "tools": [
            "list_entity_types",
            "list_relationship_types",
            "search_entities",
            "run_cypher",
        ],
    }


def test_mcp_package_importable() -> None:
    import mcp

    assert isinstance(mcp.__version__, str)
    assert mcp.__version__


def test_from_descriptors_pins_tenant_ontology_backend() -> None:
    inst = McpInstance.from_descriptors(_descriptors())
    assert inst.pin == McpPin(
        tenant_id="demo",
        ontology_version="0.1.0",
        backend="hydra",
    )
    assert inst.allowed_entity_types == ("Person", "Organization")
    assert inst.allowed_relationship_types == ("WORKS_AT",)
    assert inst.tools == (
        "list_entity_types",
        "list_relationship_types",
        "search_entities",
        "run_cypher",
    )


def test_from_descriptors_accepts_puppy_backend() -> None:
    inst = McpInstance.from_descriptors(_descriptors(backend="puppy"))
    assert inst.pin.backend == "puppy"


def test_from_descriptors_derives_backend_from_single_store() -> None:
    raw = _descriptors()
    del raw["backend"]
    raw["stores"] = [
        {
            "store_id": "hydra",
            "backend": "hydra",
            "hosts": {"entities": ["Person"], "relationships": []},
        }
    ]
    inst = McpInstance.from_descriptors(raw)
    assert inst.pin.backend == "hydra"


def test_from_descriptors_rejects_multi_store_without_top_level_backend() -> None:
    raw = _descriptors()
    del raw["backend"]
    raw["stores"] = [
        {"store_id": "hydra", "backend": "hydra", "hosts": {"entities": [], "relationships": []}},
        {"store_id": "puppy", "backend": "puppy", "hosts": {"entities": [], "relationships": []}},
    ]
    with pytest.raises(McpInstanceError, match="multi-store|single store"):
        McpInstance.from_descriptors(raw)


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenant_id", ""),
        ("tenant_id", None),
        ("ontology_version", ""),
        ("ontology_version", None),
        ("backend", ""),
        ("backend", None),
        ("backend", "both"),
        ("backend", "hydra+puppy"),
    ],
)
def test_from_descriptors_rejects_invalid_pin_fields(field: str, value: object) -> None:
    raw = _descriptors()
    raw[field] = value
    with pytest.raises(McpInstanceError, match=field):
        McpInstance.from_descriptors(raw)


def test_rejects_version_map_payload() -> None:
    version_map = {
        "0.1.0": _descriptors(ontology_version="0.1.0"),
        "0.2.0": _descriptors(ontology_version="0.2.0"),
    }
    with pytest.raises(McpInstanceError, match="single|map|multi"):
        McpInstance.from_descriptors(version_map)


def test_rejects_list_of_descriptors() -> None:
    with pytest.raises(McpInstanceError, match="single|list|multi"):
        McpInstance.from_descriptors([_descriptors(), _descriptors(tenant_id="other")])


def test_expected_pin_match_ok() -> None:
    pin = McpPin(tenant_id="demo", ontology_version="0.1.0", backend="hydra")
    inst = McpInstance.from_descriptors(_descriptors(), expected_pin=pin)
    assert inst.pin == pin


def test_expected_pin_ontology_version_mismatch() -> None:
    pin = McpPin(tenant_id="demo", ontology_version="9.9.9", backend="hydra")
    with pytest.raises(OntologyVersionMismatch) as excinfo:
        McpInstance.from_descriptors(_descriptors(), expected_pin=pin)
    assert excinfo.value.error == "ontology_version_mismatch"


def test_expected_pin_tenant_id_mismatch() -> None:
    pin = McpPin(tenant_id="other", ontology_version="0.1.0", backend="hydra")
    with pytest.raises(McpInstanceError, match="tenant_id"):
        McpInstance.from_descriptors(_descriptors(), expected_pin=pin)


def test_expected_pin_backend_mismatch() -> None:
    pin = McpPin(tenant_id="demo", ontology_version="0.1.0", backend="puppy")
    with pytest.raises(McpInstanceError, match="backend"):
        McpInstance.from_descriptors(_descriptors(), expected_pin=pin)


def test_as_is_store_id_falls_back_to_backend() -> None:
    inst = McpInstance.from_descriptors(_descriptors(backend="hydra"))
    assert as_is_store_id(inst) == "hydra"


def test_as_is_store_id_prefers_single_stores_entry() -> None:
    raw = _descriptors(backend="hydra")
    raw["stores"] = [
        {
            "store_id": "hydra-primary",
            "backend": "hydra",
            "hosts": {"entities": ["Person"], "relationships": []},
        }
    ]
    inst = McpInstance.from_descriptors(raw)
    assert as_is_store_id(inst) == "hydra-primary"
