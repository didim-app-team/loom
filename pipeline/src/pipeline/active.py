"""Active 수동 승격 → 확정분만 Hydra 일괄 MERGE → Postgres 인덱스 동기화.

ARCHITECTURE §1.12 · §5.4–5.5 / pipeline DESIGN «Hydra 적재».
ER Pending·Rejected는 이 경로에 넣지 않는다. 승격은 ``confirm_manual`` 또는
``confirm_from_er``(``allow_active_merge``)로만 확정한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

from compiler.id_keys import (
    entity_physical_id,
    node_merge_template,
    relationship_merge_template,
    relationship_physical_id,
)
from pipeline.index_sync import IndexSyncCursor, IndexSyncResult, apply_index_sync
from pipeline.loom_index import IndexRecord, entity_stable_id
from pipeline.types import BatchMeta

STORAGE_HYDRA_ACTIVE = "hydra_active"

MergeWriter = Callable[["ActiveMergeBatch"], None]
IndexWriter = Callable[[IndexRecord], None]


class ActiveLoadError(ValueError):
    """Unconfirmed input, template gap, or confirmed/index set mismatch."""


@dataclass(frozen=True)
class ConfirmedActive:
    """Entity explicitly cleared for Hydra Active MERGE."""

    entity: Mapping[str, Any]
    promotion: str  # er_id_keys | er_unmatched | er_active_merge | manual
    allow_hydra_merge: bool
    entity_id: str
    reason: str | None = None


@dataclass
class ActiveMergeBatch:
    """One UNWIND/MERGE batch for a label or relationship type."""

    label: str
    cypher: str
    params: dict[str, Any]
    storage: str = STORAGE_HYDRA_ACTIVE
    kind: str = "entity"  # entity | relationship


@dataclass
class ActiveMergePlan:
    entity_batches: dict[str, ActiveMergeBatch] = field(default_factory=dict)
    relationship_batches: dict[str, ActiveMergeBatch] = field(default_factory=dict)
    confirmed_ids: list[str] = field(default_factory=list)


@dataclass
class ActiveLoadResult:
    ok: bool
    plan: ActiveMergePlan
    merged_batches: list[ActiveMergeBatch]
    index_sync: IndexSyncResult | None = None
    merge_error: str | None = None
    failed_batch_label: str | None = None


def _entity_id_keys(label: str, schema: Mapping[str, Any]) -> list[str]:
    entities = schema.get("entities") or {}
    spec = entities.get(label) or {}
    id_keys = list(spec.get("id_keys") or ())
    if not id_keys:
        raise ActiveLoadError(f"entities[{label!r}] missing id_keys")
    return id_keys


def _keys_from_properties(
    label: str,
    properties: Mapping[str, Any],
    *,
    schema: Mapping[str, Any],
) -> dict[str, Any]:
    from pipeline.loom_index import entity_id_keys_map

    try:
        return entity_id_keys_map(label, properties, schema=schema)
    except ValueError as exc:
        raise ActiveLoadError(str(exc)) from exc


def confirm_from_er(
    entity: Mapping[str, Any],
    *,
    decision: Any,
    schema: Mapping[str, Any],
) -> ConfirmedActive:
    """Confirm Active when ER already allows merge (id_keys / unmatched).

    Mid/hard/rejected decisions require ``confirm_manual`` instead.
    """
    allow = bool(getattr(decision, "allow_active_merge", False))
    if not allow:
        raise ActiveLoadError(
            "ER decision does not allow_active_merge; use confirm_manual for Active promotion"
        )
    label = str(entity["type"])
    props = dict(entity.get("properties") or {})
    entity_id = entity_stable_id(label, props, schema=schema)
    outcome = str(getattr(decision, "outcome", "") or "")
    match_via = getattr(decision, "match_via", None)
    if match_via == "id_keys" or outcome == "active_merge":
        promotion = "er_id_keys"
    elif outcome == "unmatched":
        promotion = "er_unmatched"
    else:
        promotion = "er_active_merge"
    return ConfirmedActive(
        entity=dict(entity),
        promotion=promotion,
        allow_hydra_merge=True,
        entity_id=entity_id,
        reason=getattr(decision, "reason", None),
    )


def confirm_manual(
    entity: Mapping[str, Any],
    *,
    schema: Mapping[str, Any],
    reason: str | None = None,
) -> ConfirmedActive:
    """Manual Active promotion (ER Pending → confirmed). See ``pipeline.review`` CLI."""
    label = str(entity["type"])
    props = dict(entity.get("properties") or {})
    entity_id = entity_stable_id(label, props, schema=schema)
    return ConfirmedActive(
        entity=dict(entity),
        promotion="manual",
        allow_hydra_merge=True,
        entity_id=entity_id,
        reason=reason,
    )


def _entity_row(
    confirmed: ConfirmedActive,
    *,
    schema: Mapping[str, Any],
    store_id: str,
) -> dict[str, Any]:
    """Flat Hydra row: physical ``id`` + ``store_id`` + id_keys + ontology load props.

    Graph attributes are limited to declared props so MCP exact/bind can filter on them.
    """
    from pipeline.loom_index import entity_graph_props

    props = dict(confirmed.entity.get("properties") or {})
    label = str(confirmed.entity["type"])
    keys = _keys_from_properties(label, props, schema=schema)
    row: dict[str, Any] = {
        "id": entity_physical_id(store_id, label, _entity_id_keys(label, schema), keys),
        "store_id": store_id,
    }
    row.update(entity_graph_props(label, props, schema=schema))
    return row


def _relationship_row(
    rel: Mapping[str, Any],
    *,
    schema: Mapping[str, Any],
    store_id: str,
) -> dict[str, Any]:
    from_type = str(rel["from_type"])
    to_type = str(rel["to_type"])
    from_keys = _keys_from_properties(from_type, dict(rel.get("from_keys") or {}), schema=schema)
    to_keys = _keys_from_properties(to_type, dict(rel.get("to_keys") or {}), schema=schema)
    from_id = entity_physical_id(store_id, from_type, _entity_id_keys(from_type, schema), from_keys)
    to_id = entity_physical_id(store_id, to_type, _entity_id_keys(to_type, schema), to_keys)
    row: dict[str, Any] = {
        "id": relationship_physical_id(store_id, str(rel["type"]), from_id, to_id),
        "from_id": from_id,
        "to_id": to_id,
        "store_id": store_id,
    }
    row.update({k: v for k, v in dict(rel.get("properties") or {}).items() if v is not None})
    return row


_ROW_META = frozenset({"id", "from_id", "to_id", "store_id"})


def _signature(row: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(k for k in row if k not in _ROW_META)


def _coalesce_rows(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge duplicate physical ``id`` rows in order (non-null props overwrite)."""
    merged: dict[int, dict[str, Any]] = {}
    for row in rows:
        pid = int(row["id"])
        if pid in merged:
            merged[pid].update(row)
        else:
            merged[pid] = dict(row)
    return list(merged.values())


def _grouped_batches(
    name: str,
    rows: Sequence[dict[str, Any]],
    *,
    kind: str,
    cypher_for: Callable[[tuple[str, ...]], str],
) -> dict[str, ActiveMergeBatch]:
    """One batch per property signature (HydraDB rejects null/missing row fields)."""
    groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for row in _coalesce_rows(rows):
        groups.setdefault(_signature(row), []).append(row)
    out: dict[str, ActiveMergeBatch] = {}
    for n, signature in enumerate(sorted(groups), start=1):
        key = name if len(groups) == 1 else f"{name}#{n}"
        out[key] = ActiveMergeBatch(
            label=name,
            cypher=cypher_for(signature),
            params={"rows": groups[signature]},
            storage=STORAGE_HYDRA_ACTIVE,
            kind=kind,
        )
    return out


def plan_active_merge(
    confirmed: Sequence[ConfirmedActive],
    relationships: Sequence[Mapping[str, Any]],
    *,
    templates: Mapping[str, Any],
    schema: Mapping[str, Any],
    meta: BatchMeta,
) -> ActiveMergePlan:
    """Build Hydra Active MERGE batches for confirmed entities only."""
    if meta.backend != "hydra":
        raise ActiveLoadError("Active MERGE requires backend='hydra'")
    if not confirmed:
        raise ActiveLoadError("confirmed set is empty — nothing to MERGE")
    for item in confirmed:
        if not item.allow_hydra_merge:
            raise ActiveLoadError(f"unconfirmed entity cannot MERGE: {item.entity_id}")

    tmpl_root = templates.get("templates") or templates
    entity_tmpls = dict(tmpl_root.get("entities") or {})
    rel_tmpls = dict(tmpl_root.get("relationships") or {})

    by_label: dict[str, list[dict[str, Any]]] = {}
    confirmed_ids: list[str] = []
    for item in confirmed:
        label = str(item.entity["type"])
        if label not in entity_tmpls:
            raise ActiveLoadError(f"missing hydra_load_templates entity for {label!r}")
        by_label.setdefault(label, []).append(
            _entity_row(item, schema=schema, store_id=meta.store_id)
        )
        confirmed_ids.append(item.entity_id)

    entity_batches: dict[str, ActiveMergeBatch] = {}
    for label, rows in by_label.items():
        entity_batches.update(
            _grouped_batches(
                label,
                rows,
                kind="entity",
                cypher_for=lambda sig, label=label: node_merge_template(label, sig),
            )
        )

    confirmed_key_set = {
        (
            str(item.entity["type"]),
            tuple(
                sorted(
                    _keys_from_properties(
                        str(item.entity["type"]),
                        dict(item.entity.get("properties") or {}),
                        schema=schema,
                    ).items()
                )
            ),
        )
        for item in confirmed
    }

    by_rel: dict[str, list[dict[str, Any]]] = {}
    for rel in relationships:
        rel_type = str(rel["type"])
        if rel_type not in rel_tmpls:
            raise ActiveLoadError(f"missing hydra_load_templates relationship for {rel_type!r}")
        from_type = str(rel["from_type"])
        to_type = str(rel["to_type"])
        from_key = (
            from_type,
            tuple(sorted(_keys_from_properties(from_type, dict(rel.get("from_keys") or {}), schema=schema).items())),
        )
        to_key = (
            to_type,
            tuple(sorted(_keys_from_properties(to_type, dict(rel.get("to_keys") or {}), schema=schema).items())),
        )
        if from_key not in confirmed_key_set or to_key not in confirmed_key_set:
            raise ActiveLoadError(
                f"relationship {rel_type!r} endpoints must both be in confirmed set"
            )
        by_rel.setdefault(rel_type, []).append(
            _relationship_row(rel, schema=schema, store_id=meta.store_id)
        )

    relationship_batches: dict[str, ActiveMergeBatch] = {}
    for rel_type, rows in by_rel.items():
        ends = {(r["from_type"], r["to_type"]) for r in relationships if r["type"] == rel_type}
        (from_label, to_label), = ends
        relationship_batches.update(
            _grouped_batches(
                rel_type,
                rows,
                kind="relationship",
                cypher_for=lambda sig, t=rel_type, f=from_label, o=to_label: (
                    relationship_merge_template(t, from_label=f, to_label=o, props=sig)
                ),
            )
        )

    return ActiveMergePlan(
        entity_batches=entity_batches,
        relationship_batches=relationship_batches,
        confirmed_ids=confirmed_ids,
    )


def merge_confirmed_then_sync(
    confirmed: Sequence[ConfirmedActive],
    relationships: Sequence[Mapping[str, Any]],
    *,
    index_records: Sequence[IndexRecord],
    templates: Mapping[str, Any],
    schema: Mapping[str, Any],
    meta: BatchMeta,
    cursor: IndexSyncCursor,
    merge_writer: MergeWriter,
    index_writer: IndexWriter,
    existing_by_id: Mapping[str, Mapping[str, Any]] | None = None,
) -> ActiveLoadResult:
    """Hydra Active MERGE for confirmed set, then Postgres index sync (order fixed)."""
    plan = plan_active_merge(
        confirmed,
        relationships,
        templates=templates,
        schema=schema,
        meta=meta,
    )
    confirmed_id_set = set(plan.confirmed_ids)
    for record in index_records:
        if record.id not in confirmed_id_set:
            raise ActiveLoadError(
                f"index record {record.id!r} is outside confirmed Active set"
            )
        if record.status != "Active":
            raise ActiveLoadError(f"index record {record.id!r} status must be Active")

    ordered: list[ActiveMergeBatch] = [
        *plan.entity_batches.values(),
        *plan.relationship_batches.values(),
    ]
    merged: list[ActiveMergeBatch] = []
    for batch in ordered:
        try:
            merge_writer(batch)
        except Exception as exc:  # noqa: BLE001 — surface for replay without index advance
            return ActiveLoadResult(
                ok=False,
                plan=plan,
                merged_batches=merged,
                index_sync=None,
                merge_error=str(exc),
                failed_batch_label=batch.label,
            )
        merged.append(batch)

    sync = apply_index_sync(
        list(index_records),
        cursor=cursor,
        writer=index_writer,
        existing_by_id=existing_by_id,
    )
    return ActiveLoadResult(
        ok=sync.ok,
        plan=plan,
        merged_batches=merged,
        index_sync=sync,
        merge_error=None if sync.ok else sync.error,
        failed_batch_label=None,
    )
