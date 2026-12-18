"""Node + 1-hop context embedding → Postgres ``loom.nodes`` derived index intents."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from pipeline.embed import EMBED_MODEL_KEY, Embedder, embed_text
from pipeline.types import BatchMeta

STORAGE_LOOM_INDEX = "loom_index"


@dataclass
class IndexRecord:
    id: str
    label: str
    store_id: str
    status: str
    context_text: str
    embedding: list[float]
    embed_model_key: str
    source_version: str
    run_id: str
    ontology_version: str
    name: str | None
    updated_at: str
    write_intent: dict[str, Any] = field(default_factory=dict)


def entity_id_keys_map(
    label: str,
    properties: Mapping[str, Any],
    *,
    schema: Mapping[str, Any],
) -> dict[str, Any]:
    """Ontology ``id_keys`` property map for ``loom.nodes.id_keys`` / MCP ``keys``.

    Declaration order is preserved. Values are taken from ``properties`` as-is
    (not stringified) so jsonb round-trips match Active MERGE ``row.keys``.
    """
    entities = schema.get("entities") or {}
    spec = entities.get(label) or {}
    id_keys = list(spec.get("id_keys") or ())
    if not id_keys:
        raise ValueError(f"entities[{label!r}] missing id_keys")
    out: dict[str, Any] = {}
    for key in id_keys:
        if key not in properties or properties[key] is None or properties[key] == "":
            raise ValueError(f"missing id_keys value {key!r} for {label}")
        out[key] = properties[key]
    return out


def entity_graph_props(
    label: str,
    properties: Mapping[str, Any],
    *,
    schema: Mapping[str, Any],
) -> dict[str, Any]:
    """Ontology-declared load props for Active Hydra graph ``SET`` (MCP exact/bind).

    Projects only schema ``properties`` (declaration order), always including
    ``id_keys``. Extra / meta keys are dropped so they never become graph attrs.
    """
    entities = schema.get("entities") or {}
    spec = entities.get(label) or {}
    declared = spec.get("properties") or {}
    if not isinstance(declared, Mapping):
        raise ValueError(f"entities[{label!r}].properties must be a mapping")
    keys = entity_id_keys_map(label, properties, schema=schema)
    out: dict[str, Any] = {}
    for name in declared:
        if name in keys:
            out[name] = keys[name]
            continue
        if name not in properties or properties[name] is None or properties[name] == "":
            continue
        out[name] = properties[name]
    # id_keys may be absent from declared map only if schema is broken; still force.
    for key, value in keys.items():
        out[key] = value
    return out


def entity_stable_id(
    label: str,
    properties: Mapping[str, Any],
    *,
    schema: Mapping[str, Any],
) -> str:
    """Stable graph/index id from label + ``id_keys`` values."""
    keys = entity_id_keys_map(label, properties, schema=schema)
    parts = [str(v) for v in keys.values()]
    return f"{label}:{':'.join(parts)}"


def _entity_key_tuple(
    label: str,
    keys: Mapping[str, Any],
    *,
    schema: Mapping[str, Any],
) -> tuple[str, ...]:
    entities = schema.get("entities") or {}
    spec = entities.get(label) or {}
    id_keys = list(spec.get("id_keys") or ())
    return (label, *(str(keys[k]) for k in id_keys))


def _format_props(properties: Mapping[str, Any]) -> str:
    parts: list[str] = []
    for key in sorted(properties):
        value = properties[key]
        if value is None:
            continue
        parts.append(f"{key}={value}")
    return " ".join(parts)


def _format_entity_line(label: str, properties: Mapping[str, Any]) -> str:
    props = _format_props(properties)
    return f"{label} {props}".strip()


def _neighbor_line(
    *,
    rel_type: str,
    direction: str,
    neighbor_label: str,
    neighbor_props: Mapping[str, Any],
) -> str:
    arrow = "->" if direction == "out" else "<-"
    return f"{rel_type} {arrow} {_format_entity_line(neighbor_label, neighbor_props)}"


def build_context_text(
    entity: Mapping[str, Any],
    *,
    relationships: Sequence[Mapping[str, Any]],
    entities: Sequence[Mapping[str, Any]],
    schema: Mapping[str, Any],
) -> str:
    """Node property text plus 1-hop relationship + neighbor text."""
    label = str(entity["type"])
    props = dict(entity.get("properties") or {})
    self_key = _entity_key_tuple(label, props, schema=schema)

    by_key: dict[tuple[str, ...], Mapping[str, Any]] = {}
    for ent in entities:
        elabel = str(ent["type"])
        eprops = dict(ent.get("properties") or {})
        by_key[_entity_key_tuple(elabel, eprops, schema=schema)] = ent

    lines = [_format_entity_line(label, props)]
    for rel in relationships:
        rel_type = str(rel["type"])
        from_type = str(rel["from_type"])
        to_type = str(rel["to_type"])
        from_keys = dict(rel.get("from_keys") or {})
        to_keys = dict(rel.get("to_keys") or {})
        from_key = _entity_key_tuple(from_type, from_keys, schema=schema)
        to_key = _entity_key_tuple(to_type, to_keys, schema=schema)

        if self_key == from_key:
            neighbor = by_key.get(to_key)
            neighbor_props = (
                dict(neighbor.get("properties") or {}) if neighbor is not None else to_keys
            )
            lines.append(
                _neighbor_line(
                    rel_type=rel_type,
                    direction="out",
                    neighbor_label=to_type,
                    neighbor_props=neighbor_props,
                )
            )
        elif self_key == to_key:
            neighbor = by_key.get(from_key)
            neighbor_props = (
                dict(neighbor.get("properties") or {})
                if neighbor is not None
                else from_keys
            )
            lines.append(
                _neighbor_line(
                    rel_type=rel_type,
                    direction="in",
                    neighbor_label=from_type,
                    neighbor_props=neighbor_props,
                )
            )
    return "\n".join(lines)


def _stable_id_from_label_keys(
    label: str,
    keys: Mapping[str, Any],
    *,
    schema: Mapping[str, Any],
) -> str:
    return entity_stable_id(label, keys, schema=schema)


def collect_reembed_ids(
    *,
    changed_entity_ids: set[str] | None = None,
    changed_relationships: Sequence[Mapping[str, Any]] | None = None,
    entities: Sequence[Mapping[str, Any]],
    relationships: Sequence[Mapping[str, Any]],
    schema: Mapping[str, Any],
) -> set[str]:
    """Changed entities ∪ 1-hop neighbors (ARCHITECTURE §5.5 re-embed trigger).

    Relationship endpoint changes are treated as changed entities so both sides
    refresh context text that includes the edge.
    """
    seeds: set[str] = set(changed_entity_ids or ())
    for rel in changed_relationships or ():
        from_type = str(rel["from_type"])
        to_type = str(rel["to_type"])
        from_keys = dict(rel.get("from_keys") or {})
        to_keys = dict(rel.get("to_keys") or {})
        seeds.add(_stable_id_from_label_keys(from_type, from_keys, schema=schema))
        seeds.add(_stable_id_from_label_keys(to_type, to_keys, schema=schema))

    # Build adjacency from the current relationship snapshot.
    adj: dict[str, set[str]] = {}
    for rel in relationships:
        from_type = str(rel["from_type"])
        to_type = str(rel["to_type"])
        from_keys = dict(rel.get("from_keys") or {})
        to_keys = dict(rel.get("to_keys") or {})
        a = _stable_id_from_label_keys(from_type, from_keys, schema=schema)
        b = _stable_id_from_label_keys(to_type, to_keys, schema=schema)
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)

    # Ensure isolated entities appear in the map (no edges).
    for ent in entities:
        label = str(ent["type"])
        props = dict(ent.get("properties") or {})
        eid = entity_stable_id(label, props, schema=schema)
        adj.setdefault(eid, set())

    targets = set(seeds)
    for eid in seeds:
        targets |= adj.get(eid, set())
    return targets


def index_entities_with_embeddings(
    entities: Sequence[Mapping[str, Any]],
    *,
    relationships: Sequence[Mapping[str, Any]],
    schema: Mapping[str, Any],
    meta: BatchMeta,
    embedder: Embedder,
    status: str = "Active",
    updated_at: str | None = None,
    only_ids: set[str] | None = None,
) -> list[IndexRecord]:
    """Embed each entity (node + 1-hop) and emit ``loom.nodes`` upsert intents.

    Puppy / non-hydra backends have no vector index path (ARCHITECTURE §1.12).
    When ``only_ids`` is set, still build context from the full entity snapshot
    but emit upserts only for those ids (1-hop re-embed).
    """
    if meta.backend != "hydra":
        raise ValueError("index_entities_with_embeddings requires backend='hydra'")
    if status not in ("Active", "Pending"):
        raise ValueError("status must be 'Active' or 'Pending'")

    now = updated_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    records: list[IndexRecord] = []
    for entity in entities:
        label = str(entity["type"])
        props = dict(entity.get("properties") or {})
        entity_id = entity_stable_id(label, props, schema=schema)
        if only_ids is not None and entity_id not in only_ids:
            continue
        context = build_context_text(
            entity,
            relationships=relationships,
            entities=entities,
            schema=schema,
        )
        embedding = embed_text(context, embedder=embedder)
        id_keys = entity_id_keys_map(label, props, schema=schema)
        row = {
            "store_id": meta.store_id,
            "id": entity_id,
            "label": label,
            "id_keys": id_keys,
            "name": props.get("name"),
            "status": status,
            "embedding": embedding,
            "embed_model_key": EMBED_MODEL_KEY,
            "context_text": context,
            "source_version": meta.source_version,
            "run_id": meta.run_id,
            "ontology_version": meta.ontology_version,
            "updated_at": now,
        }
        write_intent: dict[str, Any] = {
            "storage": STORAGE_LOOM_INDEX,
            "nodes_upsert": {"table": "loom.nodes", "row": row},
        }
        records.append(
            IndexRecord(
                id=entity_id,
                label=label,
                store_id=meta.store_id,
                status=status,
                context_text=context,
                embedding=embedding,
                embed_model_key=EMBED_MODEL_KEY,
                source_version=meta.source_version,
                run_id=meta.run_id,
                ontology_version=meta.ontology_version,
                name=props.get("name") if isinstance(props.get("name"), str) else None,
                updated_at=now,
                write_intent=write_intent,
            )
        )
    return records


def reembed_affected_entities(
    entities: Sequence[Mapping[str, Any]],
    *,
    relationships: Sequence[Mapping[str, Any]],
    schema: Mapping[str, Any],
    meta: BatchMeta,
    embedder: Embedder,
    changed_entity_ids: set[str] | None = None,
    changed_relationships: Sequence[Mapping[str, Any]] | None = None,
    status: str = "Active",
    updated_at: str | None = None,
) -> list[IndexRecord]:
    """Re-embed changed nodes and their 1-hop neighbors (Hydra-only)."""
    if meta.backend != "hydra":
        raise ValueError("reembed_affected_entities requires backend='hydra'")
    targets = collect_reembed_ids(
        changed_entity_ids=changed_entity_ids,
        changed_relationships=changed_relationships,
        entities=entities,
        relationships=relationships,
        schema=schema,
    )
    return index_entities_with_embeddings(
        entities,
        relationships=relationships,
        schema=schema,
        meta=meta,
        embedder=embedder,
        status=status,
        updated_at=updated_at,
        only_ids=targets,
    )
