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
