"""Load Canonical ontology YAML and tenant catalog (ARCHITECTURE §3 · §4)."""

from __future__ import annotations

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
    """Load Canonical Ontology YAML (no backend/mappings)."""
    return _load_mapping(path, kind="ontology")


def load_catalog(path: Path | str) -> dict[str, Any]:
    """Load ``tenants/<id>/catalog.yaml``."""
    return _load_mapping(path, kind="catalog")
