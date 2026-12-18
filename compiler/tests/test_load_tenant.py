"""M6 input: tenants/<id>/ontology.yaml + stores/*/catalog.yaml."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from compiler.load import load_tenant

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "tenants" / "demo"
DART = ROOT / "tenants" / "dart"


def test_load_tenant_demo_single_hydra_store() -> None:
    loaded = load_tenant(DEMO)
    assert loaded.tenant_id == "demo"
    assert loaded.ontology["ontology_version"] == "0.1.0"
    assert set(loaded.stores) == {"hydra"}
    catalog = loaded.stores["hydra"]
    assert catalog["store_id"] == "hydra"
    assert catalog["backend"] == "hydra"
    assert catalog["ontology_version"] == "0.1.0"
    assert loaded.ontology_path == DEMO / "ontology.yaml"
    assert loaded.store_paths["hydra"] == DEMO / "stores" / "hydra" / "catalog.yaml"


def test_load_tenant_dart_hydra_and_puppy_stores() -> None:
    loaded = load_tenant(DART)
    assert loaded.tenant_id == "dart"
    assert set(loaded.stores) == {"hydra", "puppy"}
    assert loaded.stores["hydra"]["backend"] == "hydra"
    assert loaded.stores["puppy"]["backend"] == "puppy"
    assert loaded.store_paths["puppy"].name == "catalog.yaml"


def test_load_tenant_rejects_missing_ontology(tmp_path: Path) -> None:
    tenant = tmp_path / "orphan"
    (tenant / "stores" / "hydra").mkdir(parents=True)
    (tenant / "stores" / "hydra" / "catalog.yaml").write_text(
        "store_id: hydra\nbackend: hydra\nontology_version: '0.1.0'\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="ontology.yaml"):
        load_tenant(tenant)


def test_load_tenant_rejects_empty_stores(tmp_path: Path) -> None:
    tenant = tmp_path / "empty"
    tenant.mkdir()
    (tenant / "ontology.yaml").write_text(
        "ontology_version: '0.1.0'\nentities: []\nrelationships: []\n",
        encoding="utf-8",
    )
    (tenant / "stores").mkdir()
    with pytest.raises(ValueError, match="stores"):
        load_tenant(tenant)


def test_load_tenant_rejects_store_id_mismatch(tmp_path: Path) -> None:
    tenant = tmp_path / "bad"
    (tenant / "stores" / "hydra").mkdir(parents=True)
    (tenant / "ontology.yaml").write_text(
        "ontology_version: '0.1.0'\nentities: []\nrelationships: []\n",
        encoding="utf-8",
    )
    (tenant / "stores" / "hydra" / "catalog.yaml").write_text(
        "store_id: puppy\nbackend: hydra\nontology_version: '0.1.0'\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="store_id"):
        load_tenant(tenant)


def test_load_tenant_rejects_tenant_id_meta_mismatch(tmp_path: Path) -> None:
    tenant = tmp_path / "demo"
    (tenant / "stores" / "hydra").mkdir(parents=True)
    (tenant / "ontology.yaml").write_text(
        "ontology_version: '0.1.0'\nentities: []\nrelationships: []\n",
        encoding="utf-8",
    )
    catalog = {
        "store_id": "hydra",
        "tenant_id": "other",
        "backend": "hydra",
        "ontology_version": "0.1.0",
    }
    (tenant / "stores" / "hydra" / "catalog.yaml").write_text(
        yaml.safe_dump(catalog),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="tenant_id"):
        load_tenant(tenant)


def test_load_tenant_rejects_store_ontology_version_mismatch(tmp_path: Path) -> None:
    tenant = tmp_path / "demo"
    (tenant / "stores" / "hydra").mkdir(parents=True)
    (tenant / "ontology.yaml").write_text(
        "ontology_version: '0.1.0'\nentities: []\nrelationships: []\n",
        encoding="utf-8",
    )
    (tenant / "stores" / "hydra" / "catalog.yaml").write_text(
        "store_id: hydra\nbackend: hydra\nontology_version: '9.9.9'\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="ontology_version"):
        load_tenant(tenant)


def test_load_tenant_rejects_one_of_two_stores_version_mismatch(
    tmp_path: Path,
) -> None:
    tenant = tmp_path / "dart"
    (tenant / "stores" / "hydra").mkdir(parents=True)
    (tenant / "stores" / "puppy").mkdir(parents=True)
    (tenant / "ontology.yaml").write_text(
        "ontology_version: '0.1.0'\nentities: []\nrelationships: []\n",
        encoding="utf-8",
    )
    (tenant / "stores" / "hydra" / "catalog.yaml").write_text(
        "store_id: hydra\nbackend: hydra\nontology_version: '0.1.0'\n",
        encoding="utf-8",
    )
    (tenant / "stores" / "puppy" / "catalog.yaml").write_text(
        "store_id: puppy\nbackend: puppy\nontology_version: '0.2.0'\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="ontology_version"):
        load_tenant(tenant)
