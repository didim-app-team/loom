"""§4 artifact envelopes — always stamp ``tenant_id`` (ARCHITECTURE §1.11 · §4)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from compiler.id_keys import (
    node_merge_template,
    pending_review_merge_template,
    relationship_merge_template,
)

_MCP_TOOLS = (
    "list_entity_types",
    "list_relationship_types",
    "search_entities",
    "run_cypher",
)

# ARCHITECTURE §5.4 / compiler DESIGN extract_schema.pending_review_policy
# Schema/validation → Hydra :PendingReview; identity_ambiguous → ER Pending (Postgres).
_PENDING_REVIEW_POLICY: dict[str, str | bool] = {
    "unknown_type": "pending_review",
    "unknown_relationship": "pending_review",
    "validation_failure": "pending_review",
    "identity_ambiguous": "er_pending",
    "discard": False,
}


def pending_review_policy() -> dict[str, str | bool]:
    """Reason → routing for extract_schema (schema/validation vs ER Pending)."""
    return dict(_PENDING_REVIEW_POLICY)


def _property_map(properties: Sequence[Mapping[str, Any]] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for prop in properties or ():
        name = prop["name"]
        if not isinstance(name, str) or not name:
            raise ValueError(f"invalid property name: {name!r}")
        prop_type = prop.get("type")
        if not isinstance(prop_type, str) or not prop_type:
            raise ValueError(f"property {name!r} needs a type string")
        out[name] = prop_type
    return out


def _required_properties(
    id_keys: Sequence[str],
    properties: Sequence[Mapping[str, Any]] | None,
) -> list[str]:
    required: list[str] = []
    seen: set[str] = set()
    for key in id_keys:
        if key not in seen:
            required.append(key)
            seen.add(key)
    for prop in properties or ():
        name = prop["name"]
        if prop.get("required") is True and name not in seen:
            required.append(name)
            seen.add(name)
    return required


def extract_schema(
    *,
    ontology_version: str,
    tenant_id: str,
    entities: Sequence[Mapping[str, Any]],
    relationships: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Assemble ``extract_schema`` for ``backend: hydra`` (DESIGN §1)."""
    root = artifact_root(
        ontology_version=ontology_version,
        tenant_id=tenant_id,
        backend="hydra",
    )
    entity_out: dict[str, Any] = {}
    for ent in entities:
        name = ent["name"]
        id_keys = ent["id_keys"]
        if not isinstance(id_keys, Sequence) or isinstance(id_keys, (str, bytes)):
            raise ValueError(f"entities[{name!r}].id_keys must be a sequence")
        if not id_keys:
            raise ValueError(f"entities[{name!r}].id_keys must be non-empty")
        props = ent.get("properties") or []
        prop_map = _property_map(props)
        for key in id_keys:
            if key not in prop_map:
                raise ValueError(
                    f"entities[{name!r}].id_keys entry {key!r} missing from properties"
                )
        entity_out[name] = {
            "id_keys": list(id_keys),
            "required_properties": _required_properties(id_keys, props),
            "properties": prop_map,
            "extract_hints": dict(ent.get("extract_hints") or {}),
        }

    rel_out: dict[str, Any] = {}
    for rel in relationships:
        name = rel["name"]
        rel_out[name] = {
            "from": rel["from"],
            "to": rel["to"],
            "properties": _property_map(rel.get("properties") or []),
            "extract_hints": dict(rel.get("extract_hints") or {}),
        }

    return {
        **root,
        "entities": entity_out,
        "relationships": rel_out,
        "pending_review_policy": pending_review_policy(),
    }


def artifact_root(
    *,
    ontology_version: str,
    tenant_id: str,
    backend: str,
) -> dict[str, str]:
    """Common root fields for every compiler artifact."""
    if not tenant_id or not isinstance(tenant_id, str):
        raise ValueError("tenant_id must be a non-empty string")
    if not ontology_version or not isinstance(ontology_version, str):
        raise ValueError("ontology_version must be a non-empty string")
    if backend not in ("hydra", "puppy"):
        raise ValueError("backend must be 'hydra' or 'puppy'")
    return {
        "ontology_version": ontology_version,
        "tenant_id": tenant_id,
        "backend": backend,
    }


def hydra_load_templates(
    *,
    ontology_version: str,
    tenant_id: str,
    entities: Mapping[str, Mapping[str, Any]],
    relationships: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Assemble ``hydra_load_templates`` with ``tenant_id``-bound Cypher."""
    root = artifact_root(
        ontology_version=ontology_version,
        tenant_id=tenant_id,
        backend="hydra",
    )
    entity_templates: dict[str, str] = {}
    for label, spec in entities.items():
        id_keys = spec["id_keys"]
        if not isinstance(id_keys, Sequence) or isinstance(id_keys, (str, bytes)):
            raise ValueError(f"entities[{label!r}].id_keys must be a sequence")
        entity_templates[label] = node_merge_template(label, id_keys)

    rel_templates: dict[str, str] = {}
    for rel_type, spec in relationships.items():
        rel_templates[rel_type] = relationship_merge_template(
            rel_type,
            from_label=spec["from"],
            to_label=spec["to"],
            from_id_keys=spec["from_id_keys"],
            to_id_keys=spec["to_id_keys"],
        )

    return {
        **root,
        "templates": {
            "entities": entity_templates,
            "relationships": rel_templates,
            "pending_review": pending_review_merge_template(),
        },
    }


def mcp_tool_descriptors(
    *,
    ontology_version: str,
    tenant_id: str,
    backend: str,
    allowed_entity_types: Sequence[str],
    allowed_relationship_types: Sequence[str],
) -> dict[str, Any]:
    """``mcp_tool_descriptors`` root including ``tenant_id`` (tool schemas later M1)."""
    root = artifact_root(
        ontology_version=ontology_version,
        tenant_id=tenant_id,
        backend=backend,
    )
    return {
        **root,
        "allowed_entity_types": list(allowed_entity_types),
        "allowed_relationship_types": list(allowed_relationship_types),
        "filter_operators": ["eq"],
        "tools": list(_MCP_TOOLS),
    }
