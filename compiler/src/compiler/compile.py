"""Compile Canonical ontology + tenant catalog into §4 artifacts."""

from __future__ import annotations

from typing import Any

from compiler.artifacts import (
    extract_schema,
    hydra_load_templates,
    mcp_entity_descriptors,
    mcp_relationship_descriptors,
    mcp_tool_descriptors,
    normalize_hosts,
    puppy_schema,
)
from compiler.load import TenantInputs
from compiler.validate import (
    validate_document_mappings,
    validate_hosts_coverage,
    validate_ontology,
    validate_store_hosts,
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


def _relationship_index(
    relationships: list[Any],
    entity_names: set[str],
) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for rel in relationships:
        if not isinstance(rel, dict) or "name" not in rel:
            raise ValueError("each relationship must be a mapping with name")
        name = rel["name"]
        if name in index:
            raise ValueError(f"duplicate relationship name: {name!r}")
        frm = rel.get("from")
        to = rel.get("to")
        if frm not in entity_names:
            raise ValueError(f"relationship {name!r} from={frm!r} is unknown entity")
        if to not in entity_names:
            raise ValueError(f"relationship {name!r} to={to!r} is unknown entity")
        index[name] = rel
    return index


def _mapping_section(
    catalog: dict[str, Any], section: str
) -> dict[str, dict[str, Any]]:
    mappings = catalog.get("mappings")
    if not isinstance(mappings, dict):
        raise ValueError("catalog.mappings must be a mapping")
    raw = mappings.get(section)
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"catalog.mappings.{section} must be a mapping")
    out: dict[str, dict[str, Any]] = {}
    for name, spec in raw.items():
        if not isinstance(name, str) or not name:
            raise ValueError(f"catalog.mappings.{section} keys must be non-empty strings")
        if not isinstance(spec, dict):
            raise ValueError(
                f"catalog.mappings.{section}[{name!r}] must be a mapping"
            )
        out[name] = spec
    return out


def compile_artifacts(
    ontology: dict[str, Any],
    catalog: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Emit §4 artifacts for one store catalog (``store_id``·``backend`` stamped)."""
    ontology_version = _require_str(ontology, "ontology_version")
    catalog_version = _require_str(catalog, "ontology_version")
    if ontology_version != catalog_version:
        raise ValueError(
            f"ontology_version mismatch: ontology={ontology_version!r} "
            f"catalog={catalog_version!r}"
        )

    store_id = _require_str(catalog, "store_id")
    # MERGE Cypher binds $store_id (tenant_id remains optional artifact meta).
    tenant_id = _require_str(catalog, "tenant_id")
    backend = catalog.get("backend")
    if backend not in ("hydra", "puppy"):
        raise ValueError("backend must be 'hydra' or 'puppy'")

    validate_ontology(ontology)
    validate_store_hosts(ontology, catalog)
    entity_index = _entity_index(ontology)
    relationships_raw = ontology.get("relationships")
    if not isinstance(relationships_raw, list):
        raise ValueError("ontology.relationships must be a list")
    relationship_index = _relationship_index(
        relationships_raw, set(entity_index)
    )
    hosts = normalize_hosts(catalog.get("hosts"))
    store_entry = {
        "store_id": store_id,
        "backend": backend,
        "hosts": hosts,
    }
    entity_detail = mcp_entity_descriptors(entity_index)
    relationship_detail = mcp_relationship_descriptors(relationship_index)

    if backend == "puppy":
        sources = catalog.get("sources")
        if not isinstance(sources, list):
            raise ValueError("catalog.sources must be a list for backend puppy")
        entity_mappings = _mapping_section(catalog, "entities")
        relationship_mappings = _mapping_section(catalog, "relationships")
        schema = puppy_schema(
            ontology_version=ontology_version,
            store_id=store_id,
            tenant_id=tenant_id,
            sources=sources,
            entity_mappings=entity_mappings,
            relationship_mappings=relationship_mappings,
            entity_index=entity_index,
            relationship_index=relationship_index,
        )
        mcp = mcp_tool_descriptors(
            ontology_version=ontology_version,
            tenant_id=tenant_id,
            stores=[store_entry],
            allowed_entity_types=sorted(entity_mappings),
            allowed_relationship_types=sorted(relationship_mappings),
            entities=entity_detail,
            relationships=relationship_detail,
        )
        return {
            "puppy_schema": schema,
            "mcp_tool_descriptors": mcp,
        }

    # extract_schema / hydra templates: store hosts only (DESIGN §1).
    hosted_entities = [
        entity_index[name] for name in hosts["entities"] if name in entity_index
    ]
    hosted_relationships = [
        relationship_index[name]
        for name in hosts["relationships"]
        if name in relationship_index
    ]
    schema = extract_schema(
        ontology_version=ontology_version,
        store_id=store_id,
        tenant_id=tenant_id,
        entities=hosted_entities,
        relationships=hosted_relationships,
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
        store_id=store_id,
        tenant_id=tenant_id,
        entities=hydra_entities,
        relationships=hydra_relationships,
    )

    mcp = mcp_tool_descriptors(
        ontology_version=ontology_version,
        tenant_id=tenant_id,
        stores=[store_entry],
        allowed_entity_types=sorted(schema["entities"]),
        allowed_relationship_types=sorted(schema["relationships"]),
        entities=entity_detail,
        relationships=relationship_detail,
    )

    artifacts: dict[str, dict[str, Any]] = {
        "extract_schema": schema,
        "hydra_load_templates": templates,
        "mcp_tool_descriptors": mcp,
    }
    mappings = catalog.get("mappings")
    documents = mappings.get("documents") if isinstance(mappings, dict) else None
    if documents:
        validate_document_mappings(ontology, catalog)
        artifacts["document_mappings"] = {
            "ontology_version": ontology_version,
            "store_id": store_id,
            "backend": backend,
            "tenant_id": tenant_id,
            "documents": {form: documents[form] for form in sorted(documents)},
        }
    return artifacts


def compile_tenant(inputs: TenantInputs) -> dict[str, Any]:
    """Multi-store compile: per-store artifacts + one tenant ``mcp_tool_descriptors``."""
    ontology_version = _require_str(inputs.ontology, "ontology_version")
    validate_ontology(inputs.ontology)
    for catalog in inputs.stores.values():
        validate_store_hosts(inputs.ontology, catalog)
    validate_hosts_coverage(inputs.ontology, inputs.stores)
    entity_index = _entity_index(inputs.ontology)
    relationships_raw = inputs.ontology.get("relationships")
    if not isinstance(relationships_raw, list):
        raise ValueError("ontology.relationships must be a list")
    relationship_index = _relationship_index(relationships_raw, set(entity_index))
    entity_detail = mcp_entity_descriptors(entity_index)
    relationship_detail = mcp_relationship_descriptors(relationship_index)

    stores_out: dict[str, dict[str, dict[str, Any]]] = {}
    stores_meta: list[dict[str, Any]] = []
    for store_id, catalog in sorted(inputs.stores.items()):
        catalog_for_compile = dict(catalog)
        if not catalog_for_compile.get("tenant_id"):
            catalog_for_compile["tenant_id"] = inputs.tenant_id
        arts = compile_artifacts(inputs.ontology, catalog_for_compile)
        mcp_piece = arts.pop("mcp_tool_descriptors")
        stores_out[store_id] = arts
        stores_meta.extend(mcp_piece["stores"])

    mcp = mcp_tool_descriptors(
        ontology_version=ontology_version,
        tenant_id=inputs.tenant_id,
        stores=stores_meta,
        allowed_entity_types=sorted(entity_index),
        allowed_relationship_types=sorted(relationship_index),
        entities=entity_detail,
        relationships=relationship_detail,
    )
    return {"stores": stores_out, "mcp_tool_descriptors": mcp}
