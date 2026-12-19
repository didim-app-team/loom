"""M6: hosts validation — ⊆ ontology · endpoints · coverage · puppy mappings."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest

from compiler.compile import compile_artifacts, compile_tenant
from compiler.load import TenantInputs, load_catalog, load_ontology, load_tenant
from compiler.validate import validate_hosts_coverage, validate_store_hosts

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "tenants" / "demo"
DART = ROOT / "tenants" / "dart"
DEMO_HYDRA = DEMO / "stores" / "hydra" / "catalog.yaml"
DART_PUPPY = DART / "stores" / "puppy" / "catalog.yaml"


def _pilot() -> dict:
    return load_ontology(DEMO / "ontology.yaml")


def _hydra_catalog() -> dict:
    return load_catalog(DEMO_HYDRA)


def _puppy_catalog() -> dict:
    return load_catalog(DART_PUPPY)


def test_validate_store_hosts_accepts_demo_hydra() -> None:
    validate_store_hosts(_pilot(), _hydra_catalog())


def test_validate_store_hosts_accepts_dart_puppy() -> None:
    validate_store_hosts(load_ontology(DART / "ontology.yaml"), _puppy_catalog())


def test_compile_tenant_runs_hosts_validation() -> None:
    compile_tenant(load_tenant(DEMO))
    compile_tenant(load_tenant(DART))


def test_hosts_entity_must_subset_ontology() -> None:
    catalog = _hydra_catalog()
    catalog["hosts"]["entities"] = ["Person", "UnknownType"]
    with pytest.raises(ValueError, match=r"hosts\.entities|UnknownType|ontology"):
        validate_store_hosts(_pilot(), catalog)


def test_hosts_relationship_must_subset_ontology() -> None:
    catalog = _hydra_catalog()
    catalog["hosts"]["relationships"] = ["WORKS_AT", "UNKNOWN_REL"]
    with pytest.raises(ValueError, match=r"hosts\.relationships|UNKNOWN_REL|ontology"):
        validate_store_hosts(_pilot(), catalog)


def test_hosted_relationship_requires_endpoint_entities() -> None:
    catalog = _hydra_catalog()
    catalog["hosts"]["entities"] = ["Person"]  # missing Organization
    catalog["hosts"]["relationships"] = ["WORKS_AT"]
    with pytest.raises(ValueError, match=r"WORKS_AT|Organization|endpoint|hosts"):
        validate_store_hosts(_pilot(), catalog)


def test_coverage_requires_every_entity_hosted() -> None:
    ontology = _pilot()
    catalog = _hydra_catalog()
    catalog["hosts"]["entities"] = ["Person"]  # Organization uncovered
    catalog["hosts"]["relationships"] = []
    with pytest.raises(ValueError, match=r"Organization|coverage|hosts"):
        validate_hosts_coverage(ontology, {"hydra": catalog})


def test_coverage_requires_every_relationship_hosted() -> None:
    ontology = _pilot()
    catalog = _hydra_catalog()
    catalog["hosts"]["relationships"] = []
    with pytest.raises(ValueError, match=r"WORKS_AT|coverage|hosts"):
        validate_hosts_coverage(ontology, {"hydra": catalog})


def test_coverage_union_across_stores() -> None:
    ontology = _pilot()
    hydra = {
        "store_id": "hydra",
        "backend": "hydra",
        "ontology_version": "0.1.0",
        "hosts": {"entities": ["Person"], "relationships": []},
    }
    puppy = {
        "store_id": "puppy",
        "backend": "puppy",
        "ontology_version": "0.1.0",
        "hosts": {
            "entities": ["Organization"],
            "relationships": ["WORKS_AT"],
        },
        "sources": [{"name": "primary", "type": "postgresql", "secret_ref": "x"}],
        "mappings": {
            "entities": {
                "Organization": {
                    "catalog": "primary",
                    "schema": "public",
                    "table": "orgs",
                    "fields": {"ext_id": "id", "name": "name"},
                }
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
    # WORKS_AT hosted on puppy without Person endpoint → store check fails first
    with pytest.raises(ValueError, match=r"WORKS_AT|Person|endpoint|hosts"):
        validate_store_hosts(ontology, puppy)

    puppy["hosts"]["entities"] = ["Person", "Organization"]
    puppy["mappings"]["entities"]["Person"] = {
        "catalog": "primary",
        "schema": "public",
        "table": "people",
        "fields": {"ext_id": "id", "name": "name"},
    }
    validate_store_hosts(ontology, hydra)
    validate_store_hosts(ontology, puppy)
    validate_hosts_coverage(ontology, {"hydra": hydra, "puppy": puppy})


def test_puppy_hosted_entity_requires_mapping() -> None:
    catalog = _puppy_catalog()
    del catalog["mappings"]["entities"]["Person"]
    with pytest.raises(ValueError, match=r"Person|mappings|hosts"):
        validate_store_hosts(load_ontology(DART / "ontology.yaml"), catalog)


def test_puppy_hosted_relationship_requires_mapping() -> None:
    catalog = _puppy_catalog()
    del catalog["mappings"]["relationships"]["OFFICER_OF"]
    with pytest.raises(ValueError, match=r"OFFICER_OF|mappings|hosts"):
        validate_store_hosts(load_ontology(DART / "ontology.yaml"), catalog)


def test_puppy_mapping_id_keys_must_be_in_fields() -> None:
    catalog = _puppy_catalog()
    catalog["mappings"]["entities"]["Person"]["fields"] = {"name": "name"}
    with pytest.raises(ValueError, match=r"id_keys|ext_id|fields"):
        validate_store_hosts(load_ontology(DART / "ontology.yaml"), catalog)


def test_compile_artifacts_rejects_unknown_hosts_entity() -> None:
    catalog = deepcopy(_hydra_catalog())
    catalog["hosts"]["entities"].append("Ghost")
    with pytest.raises(ValueError, match=r"Ghost|hosts"):
        compile_artifacts(_pilot(), catalog)


def test_compile_tenant_rejects_coverage_miss() -> None:
    inputs = load_tenant(DEMO)
    broken = deepcopy(inputs.stores["hydra"])
    broken["hosts"]["entities"] = ["Person"]
    broken["hosts"]["relationships"] = []
    bad = TenantInputs(
        tenant_id=inputs.tenant_id,
        ontology=inputs.ontology,
        stores={"hydra": broken},
        ontology_path=inputs.ontology_path,
        store_paths=inputs.store_paths,
    )
    with pytest.raises(ValueError, match=r"coverage|Organization|WORKS_AT|hosts"):
        compile_tenant(bad)
