"""M6: ontology validation — names, reserved, id_keys, filterable ⊆ properties."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest

from compiler.compile import compile_artifacts, compile_tenant
from compiler.load import load_catalog, load_ontology, load_tenant
from compiler.validate import validate_ontology

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "tenants" / "demo"
DEMO_CATALOG = DEMO / "stores" / "hydra" / "catalog.yaml"


def _pilot() -> dict:
    return load_ontology(DEMO / "ontology.yaml")


def _compile(ontology: dict) -> None:
    compile_artifacts(ontology, load_catalog(DEMO_CATALOG))


def test_validate_ontology_accepts_pilot() -> None:
    validate_ontology(_pilot())


def test_compile_paths_run_ontology_validation() -> None:
    _compile(_pilot())
    compile_tenant(load_tenant(DEMO))


def test_entity_name_must_match_regex() -> None:
    ontology = _pilot()
    ontology["entities"][0]["name"] = "person"
    with pytest.raises(ValueError, match=r"entity name|regex"):
        validate_ontology(ontology)


def test_relationship_name_must_match_regex() -> None:
    ontology = _pilot()
    ontology["relationships"][0]["name"] = "Works_At"
    with pytest.raises(ValueError, match=r"relationship name|regex"):
        validate_ontology(ontology)


def test_property_name_must_match_regex() -> None:
    ontology = _pilot()
    ontology["entities"][0]["properties"][1]["name"] = "Name"
    with pytest.raises(ValueError, match=r"property name|regex"):
        validate_ontology(ontology)


@pytest.mark.parametrize("reserved", ["store_id", "tenant_id", "bindings"])
def test_reserved_property_names_rejected(reserved: str) -> None:
    ontology = _pilot()
    ontology["entities"][0]["properties"].append(
        {"name": reserved, "type": "string"}
    )
    with pytest.raises(ValueError, match=reserved):
        validate_ontology(ontology)


def test_reserved_entity_pending_review_rejected() -> None:
    ontology = _pilot()
    ontology["entities"].append(
        {
            "name": "PendingReview",
            "id_keys": ["ext_id"],
            "properties": [
                {"name": "ext_id", "type": "string", "required": True},
            ],
        }
    )
    with pytest.raises(ValueError, match="PendingReview"):
        validate_ontology(ontology)


def test_id_keys_required_non_empty() -> None:
    ontology = _pilot()
    ontology["entities"][0]["id_keys"] = []
    with pytest.raises(ValueError, match="id_keys"):
        validate_ontology(ontology)


def test_id_keys_must_be_present() -> None:
    ontology = _pilot()
    del ontology["entities"][0]["id_keys"]
    with pytest.raises(ValueError, match="id_keys"):
        validate_ontology(ontology)


def test_id_keys_must_subset_properties() -> None:
    ontology = _pilot()
    ontology["entities"][0]["id_keys"] = ["missing_key"]
    with pytest.raises(ValueError, match=r"id_keys|properties"):
        validate_ontology(ontology)


def test_id_keys_members_must_be_required() -> None:
    ontology = _pilot()
    for prop in ontology["entities"][0]["properties"]:
        if prop["name"] == "ext_id":
            prop["required"] = False
    with pytest.raises(ValueError, match=r"id_keys|required"):
        validate_ontology(ontology)


def test_filterable_must_subset_properties() -> None:
    ontology = _pilot()
    ontology["entities"][0]["search_hints"]["filterable"] = ["unknown_prop"]
    with pytest.raises(ValueError, match=r"filterable"):
        validate_ontology(ontology)


def test_relationship_reserved_property_rejected() -> None:
    ontology = _pilot()
    ontology["relationships"][0]["properties"] = [
        {"name": "store_id", "type": "string"},
    ]
    with pytest.raises(ValueError, match="store_id"):
        validate_ontology(ontology)


def test_compile_rejects_invalid_ontology() -> None:
    ontology = deepcopy(_pilot())
    ontology["entities"][0]["name"] = "PendingReview"
    with pytest.raises(ValueError, match="PendingReview"):
        _compile(ontology)
