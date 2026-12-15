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


_CANONICAL_TO_PUPPY_TYPE: dict[str, str] = {
    "string": "STRING",
}


def _puppy_type(canonical_type: str) -> str:
    mapped = _CANONICAL_TO_PUPPY_TYPE.get(canonical_type)
    if mapped is None:
        raise ValueError(f"unsupported puppy property type: {canonical_type!r}")
    return mapped


def _require_mapping_str(spec: Mapping[str, Any], key: str, ctx: str) -> str:
    value = spec.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{ctx}.{key} must be a non-empty string")
    return value


def _mapped_fields(
    fields: Mapping[str, str],
) -> list[dict[str, str]]:
    return [
        {"sourceFieldName": source, "targetFieldName": target}
        for target, source in fields.items()
    ]


def puppy_schema(
    *,
    ontology_version: str,
    tenant_id: str,
    sources: Sequence[Mapping[str, Any]],
    entity_mappings: Mapping[str, Mapping[str, Any]],
    relationship_mappings: Mapping[str, Mapping[str, Any]],
    entity_index: Mapping[str, Mapping[str, Any]],
    relationship_index: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Assemble ``puppy_schema.json`` for ``backend: puppy`` (DESIGN §3)."""
    root = artifact_root(
        ontology_version=ontology_version,
        tenant_id=tenant_id,
        backend="puppy",
    )

    catalog: list[dict[str, str]] = []
    source_names: set[str] = set()
    for src in sources:
        if not isinstance(src, Mapping):
            raise ValueError("each source must be a mapping")
        name = _require_mapping_str(src, "name", "sources[]")
        if name in source_names:
            raise ValueError(f"duplicate source name: {name!r}")
        source_names.add(name)
        catalog.append(
            {
                "name": name,
                "type": _require_mapping_str(src, "type", f"sources[{name!r}]"),
                "secret_ref": _require_mapping_str(
                    src, "secret_ref", f"sources[{name!r}]"
                ),
            }
        )

    nodes: list[dict[str, Any]] = []
    for label in sorted(entity_mappings):
        mapping = entity_mappings[label]
        if label not in entity_index:
            raise ValueError(f"mapped entity {label!r} is unknown in ontology")
        ent = entity_index[label]
        id_keys = ent["id_keys"]
        if not isinstance(id_keys, Sequence) or isinstance(id_keys, (str, bytes)):
            raise ValueError(f"entities[{label!r}].id_keys must be a sequence")
        prop_map = _property_map(ent.get("properties") or [])
        fields_raw = mapping.get("fields")
        if not isinstance(fields_raw, Mapping) or not fields_raw:
            raise ValueError(f"mappings.entities[{label!r}].fields must be a mapping")
        fields: dict[str, str] = {}
        for target, source in fields_raw.items():
            if not isinstance(target, str) or not target:
                raise ValueError(
                    f"mappings.entities[{label!r}].fields keys must be non-empty strings"
                )
            if not isinstance(source, str) or not source:
                raise ValueError(
                    f"mappings.entities[{label!r}].fields[{target!r}] must be a "
                    f"non-empty string"
                )
            if target not in prop_map:
                raise ValueError(
                    f"mappings.entities[{label!r}].fields target {target!r} "
                    f"is not an ontology property"
                )
            fields[target] = source
        for key in id_keys:
            if key not in fields:
                raise ValueError(
                    f"mappings.entities[{label!r}].fields missing id_keys entry "
                    f"{key!r}"
                )
        catalog_name = _require_mapping_str(
            mapping, "catalog", f"mappings.entities[{label!r}]"
        )
        if catalog_name not in source_names:
            raise ValueError(
                f"mappings.entities[{label!r}].catalog {catalog_name!r} "
                f"is not in sources"
            )
        schema_name = _require_mapping_str(
            mapping, "schema", f"mappings.entities[{label!r}]"
        )
        table = _require_mapping_str(mapping, "table", f"mappings.entities[{label!r}]")
        # Preserve catalog fields order for stable golden diffs.
        attr_names = list(fields.keys())
        nodes.append(
            {
                "label": label,
                "dataSourceGroup": {
                    "externalDataSource": {
                        "enabled": True,
                        "catalog": catalog_name,
                        "schema": schema_name,
                        "table": table,
                        "mappedField": _mapped_fields(fields),
                    }
                },
                "id": [
                    {"name": key, "type": _puppy_type(prop_map[key])} for key in id_keys
                ],
                "attribute": [
                    {"name": name, "type": _puppy_type(prop_map[name])}
                    for name in attr_names
                ],
            }
        )

    edges: list[dict[str, Any]] = []
    for rel_name in sorted(relationship_mappings):
        mapping = relationship_mappings[rel_name]
        if rel_name not in relationship_index:
            raise ValueError(
                f"mapped relationship {rel_name!r} is unknown in ontology"
            )
        rel = relationship_index[rel_name]
        from_label = rel["from"]
        to_label = rel["to"]
        if from_label not in entity_mappings:
            raise ValueError(
                f"relationship {rel_name!r} from={from_label!r} is not mapped"
            )
        if to_label not in entity_mappings:
            raise ValueError(
                f"relationship {rel_name!r} to={to_label!r} is not mapped"
            )
        from_ent = entity_index[from_label]
        to_ent = entity_index[to_label]
        from_id_keys = list(from_ent["id_keys"])
        to_id_keys = list(to_ent["id_keys"])
        from_prop = _property_map(from_ent.get("properties") or [])
        to_prop = _property_map(to_ent.get("properties") or [])
        from_fields = mapping.get("from_fields")
        to_fields = mapping.get("to_fields")
        if not isinstance(from_fields, Mapping) or not from_fields:
            raise ValueError(
                f"mappings.relationships[{rel_name!r}].from_fields must be a mapping"
            )
        if not isinstance(to_fields, Mapping) or not to_fields:
            raise ValueError(
                f"mappings.relationships[{rel_name!r}].to_fields must be a mapping"
            )
        for key in from_id_keys:
            if key not in from_fields:
                raise ValueError(
                    f"mappings.relationships[{rel_name!r}].from_fields missing "
                    f"id_keys entry {key!r}"
                )
        for key in to_id_keys:
            if key not in to_fields:
                raise ValueError(
                    f"mappings.relationships[{rel_name!r}].to_fields missing "
                    f"id_keys entry {key!r}"
                )
        for target in from_fields:
            if target not in from_prop:
                raise ValueError(
                    f"mappings.relationships[{rel_name!r}].from_fields target "
                    f"{target!r} is not an ontology property of {from_label!r}"
                )
        for target in to_fields:
            if target not in to_prop:
                raise ValueError(
                    f"mappings.relationships[{rel_name!r}].to_fields target "
                    f"{target!r} is not an ontology property of {to_label!r}"
                )
        edge_fields = mapping.get("fields") or {}
        if not isinstance(edge_fields, Mapping):
            raise ValueError(
                f"mappings.relationships[{rel_name!r}].fields must be a mapping"
            )
        rel_prop = _property_map(rel.get("properties") or [])
        for target in edge_fields:
            if target not in rel_prop:
                raise ValueError(
                    f"mappings.relationships[{rel_name!r}].fields target "
                    f"{target!r} is not an ontology relationship property"
                )
        catalog_name = _require_mapping_str(
            mapping, "catalog", f"mappings.relationships[{rel_name!r}]"
        )
        if catalog_name not in source_names:
            raise ValueError(
                f"mappings.relationships[{rel_name!r}].catalog {catalog_name!r} "
                f"is not in sources"
            )
        schema_name = _require_mapping_str(
            mapping, "schema", f"mappings.relationships[{rel_name!r}]"
        )
        table = _require_mapping_str(
            mapping, "table", f"mappings.relationships[{rel_name!r}]"
        )

        from_key_cols = [from_fields[k] for k in from_id_keys]
        to_key_cols = [to_fields[k] for k in to_id_keys]
        # Edge mappedField: join columns + optional edge property columns.
        mapped: list[dict[str, str]] = []
        for col in from_key_cols + to_key_cols:
            mapped.append({"sourceFieldName": col, "targetFieldName": col})
        for target, source in edge_fields.items():
            mapped.append({"sourceFieldName": source, "targetFieldName": target})

        edges.append(
            {
                "label": rel_name,
                "fromNodeLabel": from_label,
                "toNodeLabel": to_label,
                "dataSourceGroup": {
                    "externalDataSource": {
                        "enabled": True,
                        "catalog": catalog_name,
                        "schema": schema_name,
                        "table": table,
                        "mappedField": mapped,
                    }
                },
                "fromKey": [
                    {
                        "name": from_fields[k],
                        "type": _puppy_type(from_prop[k]),
                    }
                    for k in from_id_keys
                ],
                "toKey": [
                    {
                        "name": to_fields[k],
                        "type": _puppy_type(to_prop[k]),
                    }
                    for k in to_id_keys
                ],
                "attribute": [
                    {
                        "name": target,
                        "type": _puppy_type(rel_prop[target]),
                    }
                    for target in edge_fields
                ],
            }
        )

    return {
        **root,
        "catalog": catalog,
        "node": nodes,
        "edge": edges,
    }
