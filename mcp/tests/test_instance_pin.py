"""MCP instance pin = tenant_id + ontology_version (ARCHITECTURE §6.1 · mcp/DESIGN §3.1)."""

from __future__ import annotations

import pytest

from mcp.instance import (
    McpInstance,
    McpInstanceError,
    McpPin,
    OntologyVersionMismatch,
    StoreBinding,
    as_is_store_id,
)


def _descriptors(
    *,
    tenant_id: str = "demo",
    ontology_version: str = "0.1.0",
    backend: str | None = "hydra",
    stores: list[dict] | None = None,
) -> dict:
    raw: dict = {
        "tenant_id": tenant_id,
        "ontology_version": ontology_version,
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
    if stores is not None:
        raw["stores"] = stores
    elif backend is not None:
        raw["backend"] = backend
    return raw


def _two_stores(*, ontology_version: str | None = None) -> list[dict]:
    hydra: dict = {
        "store_id": "hydra",
        "backend": "hydra",
        "hosts": {"entities": ["Person"], "relationships": []},
    }
    puppy: dict = {
        "store_id": "puppy",
        "backend": "puppy",
        "hosts": {"entities": ["Organization"], "relationships": ["WORKS_AT"]},
    }
    if ontology_version is not None:
        hydra["ontology_version"] = ontology_version
        puppy["ontology_version"] = ontology_version
    return [hydra, puppy]


def test_mcp_package_importable() -> None:
    import mcp

    assert isinstance(mcp.__version__, str)
    assert mcp.__version__


def test_from_descriptors_pins_tenant_ontology_only() -> None:
    inst = McpInstance.from_descriptors(_descriptors())
    assert inst.pin == McpPin(tenant_id="demo", ontology_version="0.1.0")
    assert "backend" not in inst.pin.__dataclass_fields__
    assert inst.stores == (
        StoreBinding(
            store_id="hydra",
            backend="hydra",
            hosts={"entities": (), "relationships": ()},
        ),
    )
    assert inst.allowed_entity_types == ("Person", "Organization")
    assert inst.allowed_relationship_types == ("WORKS_AT",)
    assert inst.tools == (
        "list_entity_types",
        "list_relationship_types",
        "search_entities",
        "run_cypher",
    )


def test_from_descriptors_accepts_puppy_store() -> None:
    inst = McpInstance.from_descriptors(_descriptors(backend="puppy"))
    assert inst.pin == McpPin(tenant_id="demo", ontology_version="0.1.0")
    assert inst.stores[0].backend == "puppy"
    assert inst.supports_loom_index is False


def test_from_descriptors_derives_store_from_single_stores_entry() -> None:
    raw = _descriptors(backend=None)
    raw["stores"] = [
        {
            "store_id": "hydra",
            "backend": "hydra",
            "hosts": {"entities": ["Person"], "relationships": []},
        }
    ]
    inst = McpInstance.from_descriptors(raw)
    assert inst.pin == McpPin(tenant_id="demo", ontology_version="0.1.0")
    assert inst.stores[0] == StoreBinding(
        store_id="hydra",
        backend="hydra",
        hosts={"entities": ("Person",), "relationships": ()},
    )


def test_from_descriptors_accepts_multi_store() -> None:
    raw = _descriptors(backend=None, stores=_two_stores())
    inst = McpInstance.from_descriptors(raw)
    assert inst.pin == McpPin(tenant_id="demo", ontology_version="0.1.0")
    assert [s.store_id for s in inst.stores] == ["hydra", "puppy"]
    assert inst.supports_loom_index is True


def test_from_descriptors_rejects_empty_stores() -> None:
    raw = _descriptors(backend=None)
    raw["stores"] = []
    with pytest.raises(McpInstanceError, match="stores") as excinfo:
        McpInstance.from_descriptors(raw)
    assert excinfo.value.error == "invalid_instance_pin"


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenant_id", ""),
        ("tenant_id", None),
        ("ontology_version", ""),
        ("ontology_version", None),
    ],
)
def test_from_descriptors_rejects_invalid_pin_fields(field: str, value: object) -> None:
    raw = _descriptors()
    raw[field] = value
    with pytest.raises(McpInstanceError, match=field):
        McpInstance.from_descriptors(raw)


@pytest.mark.parametrize(
    "backend",
    ["", None, "both", "hydra+puppy"],
)
def test_from_descriptors_rejects_invalid_legacy_backend(backend: object) -> None:
    raw = _descriptors()
    raw["backend"] = backend
    with pytest.raises(McpInstanceError, match="backend"):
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
    pin = McpPin(tenant_id="demo", ontology_version="0.1.0")
    inst = McpInstance.from_descriptors(_descriptors(), expected_pin=pin)
    assert inst.pin == pin


def test_expected_pin_ontology_version_mismatch() -> None:
    pin = McpPin(tenant_id="demo", ontology_version="9.9.9")
    with pytest.raises(OntologyVersionMismatch) as excinfo:
        McpInstance.from_descriptors(_descriptors(), expected_pin=pin)
    assert excinfo.value.error == "ontology_version_mismatch"


def test_expected_pin_tenant_id_mismatch() -> None:
    pin = McpPin(tenant_id="other", ontology_version="0.1.0")
    with pytest.raises(McpInstanceError, match="tenant_id"):
        McpInstance.from_descriptors(_descriptors(), expected_pin=pin)


def test_store_catalog_pin_match_ok() -> None:
    raw = _descriptors(backend=None, stores=_two_stores())
    catalogs = [
        {
            "store_id": "hydra",
            "backend": "hydra",
            "ontology_version": "0.1.0",
        },
        {
            "store_id": "puppy",
            "backend": "puppy",
            "ontology_version": "0.1.0",
        },
    ]
    inst = McpInstance.from_descriptors(raw, store_catalogs=catalogs)
    assert inst.pin.ontology_version == "0.1.0"


def test_store_catalog_pin_mismatch_rejects_startup() -> None:
    raw = _descriptors(backend=None, stores=_two_stores())
    catalogs = [
        {
            "store_id": "hydra",
            "backend": "hydra",
            "ontology_version": "0.1.0",
        },
        {
            "store_id": "puppy",
            "backend": "puppy",
            "ontology_version": "9.9.9",
        },
    ]
    with pytest.raises(OntologyVersionMismatch) as excinfo:
        McpInstance.from_descriptors(raw, store_catalogs=catalogs)
    assert excinfo.value.error == "ontology_version_mismatch"


def test_stores_entry_ontology_version_mismatch_rejects() -> None:
    stores = _two_stores()
    stores[1]["ontology_version"] = "9.9.9"
    raw = _descriptors(backend=None, stores=stores)
    with pytest.raises(OntologyVersionMismatch) as excinfo:
        McpInstance.from_descriptors(raw)
    assert excinfo.value.error == "ontology_version_mismatch"


def test_as_is_store_id_falls_back_to_legacy_backend_store_id() -> None:
    inst = McpInstance.from_descriptors(_descriptors(backend="hydra"))
    assert as_is_store_id(inst) == "hydra"


def test_as_is_store_id_prefers_single_stores_entry() -> None:
    raw = _descriptors(backend=None)
    raw["stores"] = [
        {
            "store_id": "hydra-primary",
            "backend": "hydra",
            "hosts": {"entities": ["Person"], "relationships": []},
        }
    ]
    inst = McpInstance.from_descriptors(raw)
    assert as_is_store_id(inst) == "hydra-primary"


def test_as_is_store_id_rejects_multi_store() -> None:
    raw = _descriptors(backend=None, stores=_two_stores())
    inst = McpInstance.from_descriptors(raw)
    with pytest.raises(McpInstanceError, match="multi-store"):
        as_is_store_id(inst)
