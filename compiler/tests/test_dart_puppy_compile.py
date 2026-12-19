"""dart stores/puppy catalog compiles to Puppy schema on postgres schema dart."""

from __future__ import annotations

from pathlib import Path

from compiler.compile import compile_artifacts
from compiler.load import load_catalog, load_ontology

ROOT = Path(__file__).resolve().parents[2]
PILOT = ROOT / "tenants" / "dart" / "ontology.yaml"
CATALOG = ROOT / "tenants" / "dart" / "stores" / "puppy" / "catalog.yaml"


def test_dart_puppy_schema_points_at_dart_tables() -> None:
    schema = compile_artifacts(load_ontology(PILOT), load_catalog(CATALOG))["puppy_schema"]
    assert schema["store_id"] == "puppy"
    assert schema["tenant_id"] == "dart"
    assert schema["backend"] == "puppy"
    org = next(n for n in schema["node"] if n["label"] == "Organization")
    eds = org["dataSourceGroup"]["externalDataSource"]
    assert eds["schema"] == "dart"
    assert eds["table"] == "organizations"
    person = next(n for n in schema["node"] if n["label"] == "Person")
    assert person["dataSourceGroup"]["externalDataSource"]["table"] == "persons"
    edge = schema["edge"][0]
    assert edge["label"] == "OFFICER_OF"
    eeds = edge["dataSourceGroup"]["externalDataSource"]
    assert eeds["schema"] == "dart"
    assert eeds["table"] == "officer_of"
    assert edge["fromKey"] == [{"name": "person_ext_id", "type": "STRING"}]
    assert edge["toKey"] == [{"name": "org_ext_id", "type": "STRING"}]
