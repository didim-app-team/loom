"""Tenant source loaders. Default reads text; dart converts XML/ZIP."""

from __future__ import annotations

from pathlib import Path

from adapters.dart import load_dart_source, seed_dart_instances

DART_SUFFIXES = {".xml", ".zip"}


def load_source(tenant_id: str, path: Path) -> str:
    if tenant_id == "dart" and path.suffix.lower() in DART_SUFFIXES:
        return load_dart_source(path)
    return path.read_text()


def seed_instances(tenant_id: str, ontology: dict, path: Path, text: str) -> dict:
    if tenant_id == "dart" and path.suffix.lower() in DART_SUFFIXES:
        return seed_dart_instances(ontology, path, text)
    return {"entities": [], "relationships": []}
