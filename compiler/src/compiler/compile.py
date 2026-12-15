"""Compile Canonical ontology + tenant catalog into §4 artifacts."""

from __future__ import annotations

from typing import Any

from compiler.artifacts import (
    extract_schema,
    hydra_load_templates,
    mcp_tool_descriptors,
)


def _require_str(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{key} must be a non-empty string")
    return value


def _entity_index(ontology: dict[str, Any]) -> dict[str, dict[str, Any]]:
    entities = ontology.get("entities")
    if not isinstance(entities, list):
        raise ValueError("ontology.entities must be a list")
    index: dict[str, dict[str, Any]] = {}
    for ent in entities:
        if not isinstance(ent, dict) or "name" not in ent:
            raise ValueError("each entity must be a mapping with name")
        name = ent["name"]
        if name in index:
            raise ValueError(f"duplicate entity name: {name!r}")
        index[name] = ent
    return index


def _validate_relationships(
    relationships: list[Any],
    entity_names: set[str],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for rel in relationships:
        if not isinstance(rel, dict) or "name" not in rel:
            raise ValueError("each relationship must be a mapping with name")
        name = rel["name"]
        if name in seen:
            raise ValueError(f"duplicate relationship name: {name!r}")
        seen.add(name)
        frm = rel.get("from")
        to = rel.get("to")
        if frm not in entity_names:
            raise ValueError(f"relationship {name!r} from={frm!r} is unknown entity")
        if to not in entity_names:
            raise ValueError(f"relationship {name!r} to={to!r} is unknown entity")
        out.append(rel)
    return out


def compile_artifacts(
    ontology: dict[str, Any],
    catalog: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Emit artifacts for ``backend: hydra`` only (puppy is a later M1 item)."""
    ontology_version = _require_str(ontology, "ontology_version")
    catalog_version = _require_str(catalog, "ontology_version")
    if ontology_version != catalog_version:
        raise ValueError(
            f"ontology_version mismatch: ontology={ontology_version!r} "
            f"catalog={catalog_version!r}"
        )

    tenant_id = _require_str(catalog, "tenant_id")
    backend = catalog.get("backend")
    if backend == "puppy":
        raise ValueError(
            "backend 'puppy' compile is not implemented "
            "(see ROADMAP M1 puppy_schema item)"
        )
    if backend != "hydra":
        raise ValueError("backend must be 'hydra' or 'puppy'")

    entity_index = _entity_index(ontology)
    relationships_raw = ontology.get("relationships")
    if not isinstance(relationships_raw, list):
        raise ValueError("ontology.relationships must be a list")
    relationships = _validate_relationships(
        relationships_raw, set(entity_index)
    )
    entities = list(entity_index.values())

    schema = extract_schema(
        ontology_version=ontology_version,
        tenant_id=tenant_id,
        entities=entities,
        relationships=relationships,
    )

    hydra_entities = {
        name: {"id_keys": ent["id_keys"]} for name, ent in schema["entities"].items()
    }
    hydra_relationships = {
        name: {
            "from": rel["from"],
            "to": rel["to"],
            "from_id_keys": schema["entities"][rel["from"]]["id_keys"],
            "to_id_keys": schema["entities"][rel["to"]]["id_keys"],
        }
        for name, rel in schema["relationships"].items()
    }
    templates = hydra_load_templates(
        ontology_version=ontology_version,
        tenant_id=tenant_id,
        entities=hydra_entities,
        relationships=hydra_relationships,
    )

    mcp = mcp_tool_descriptors(
        ontology_version=ontology_version,
        tenant_id=tenant_id,
        backend="hydra",
        allowed_entity_types=sorted(schema["entities"]),
        allowed_relationship_types=sorted(schema["relationships"]),
    )

    return {
        "extract_schema": schema,
        "hydra_load_templates": templates,
        "mcp_tool_descriptors": mcp,
    }
