"""Load tenant ontology YAML and store catalogs (ARCHITECTURE §3 · §4)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


def _load_mapping(path: Path | str, *, kind: str) -> dict[str, Any]:
    raw = Path(path).read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    if not isinstance(data, dict):
        raise ValueError(f"{kind} must be a YAML mapping: {path}")
    return data


def load_ontology(path: Path | str) -> dict[str, Any]:
    """Load ``tenants/<id>/ontology.yaml`` (no backend/mappings/hosts)."""
    return _load_mapping(path, kind="ontology")


def load_catalog(path: Path | str) -> dict[str, Any]:
    """Load ``tenants/<id>/stores/<store_id>/catalog.yaml``."""
    return _load_mapping(path, kind="catalog")


@dataclass(frozen=True)
class TenantInputs:
    """Resolved multi-store tenant inputs (M6 layout)."""

    tenant_id: str
    ontology: dict[str, Any]
    stores: dict[str, dict[str, Any]]
    ontology_path: Path
    store_paths: dict[str, Path]


def _require_ontology_version(mapping: dict[str, Any], *, kind: str) -> str:
    value = mapping.get("ontology_version")
    if not isinstance(value, str) or not value:
        raise ValueError(f"{kind} ontology_version must be a non-empty string")
    return value


def load_tenant(tenant_dir: Path | str) -> TenantInputs:
    """Load ``tenants/<id>/ontology.yaml`` + every ``stores/*/catalog.yaml``.

    Structural checks (paths, ``store_id`` dirname match, optional
    ``tenant_id`` meta) plus store ``ontology_version`` pin == ontology SSOT.
    Artifact emit / ``hosts`` coverage: ``compile_tenant``.
    """
    root = Path(tenant_dir)
    if not root.is_dir():
        raise ValueError(f"tenant directory not found: {root}")

    tenant_id = root.name
    ontology_path = root / "ontology.yaml"
    if not ontology_path.is_file():
        raise ValueError(f"missing ontology.yaml: {ontology_path}")

    stores_root = root / "stores"
    if not stores_root.is_dir():
        raise ValueError(f"missing stores/ directory: {stores_root}")

    store_dirs = sorted(p for p in stores_root.iterdir() if p.is_dir())
    if not store_dirs:
        raise ValueError(f"stores/ has no store directories: {stores_root}")

    ontology = load_ontology(ontology_path)
    ssot_version = _require_ontology_version(ontology, kind="ontology")
    stores: dict[str, dict[str, Any]] = {}
    store_paths: dict[str, Path] = {}

    for store_dir in store_dirs:
        expected_store_id = store_dir.name
        catalog_path = store_dir / "catalog.yaml"
        if not catalog_path.is_file():
            raise ValueError(f"missing catalog.yaml: {catalog_path}")
        catalog = load_catalog(catalog_path)

        store_id = catalog.get("store_id")
        if store_id != expected_store_id:
            raise ValueError(
                f"store_id mismatch: catalog={store_id!r} "
                f"directory={expected_store_id!r} ({catalog_path})"
            )

        meta_tenant = catalog.get("tenant_id")
        if meta_tenant is not None and meta_tenant != tenant_id:
            raise ValueError(
                f"tenant_id meta mismatch: catalog={meta_tenant!r} "
                f"directory={tenant_id!r} ({catalog_path})"
            )

        catalog_version = _require_ontology_version(catalog, kind="catalog")
        if catalog_version != ssot_version:
            raise ValueError(
                f"ontology_version mismatch: ontology={ssot_version!r} "
                f"catalog={catalog_version!r} ({catalog_path})"
            )

        stores[expected_store_id] = catalog
        store_paths[expected_store_id] = catalog_path

    return TenantInputs(
        tenant_id=tenant_id,
        ontology=ontology,
        stores=stores,
        ontology_path=ontology_path,
        store_paths=store_paths,
    )
