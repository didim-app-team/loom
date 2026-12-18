"""ER Pending write-intents for Postgres ``loom`` (not Hydra ``:PendingReview``)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from pipeline.storage_route import STORAGE_ER_PENDING, require_storage
from pipeline.types import BatchMeta


@dataclass
class ErPendingRecord:
    id: str
    label: str
    reason: str
    store_id: str
    status: str
    run_id: str
    ontology_version: str
    source_id: str
    source_version: str
    properties: dict[str, Any]
    candidate_scores: list[dict[str, Any]]
    created_at: str
    write_intent: dict[str, Any] = field(default_factory=dict)
    tenant_id: str | None = None


def make_er_pending(
    *,
    reason: str = "identity_ambiguous",
    label: str,
    entity_id: str,
    properties: Mapping[str, Any],
    meta: BatchMeta,
    source_id: str,
    candidate_scores: Sequence[Mapping[str, Any]] | None = None,
    policy: Mapping[str, str | bool] | None = None,
    created_at: str | None = None,
    schema: Mapping[str, Any] | None = None,
    id_keys: Mapping[str, Any] | None = None,
) -> ErPendingRecord:
    """Build Postgres upsert intents for ``loom.nodes`` + ``loom.er_pending``.

    Never emits Hydra ``:PendingReview`` Cypher.
    ``loom.nodes.id_keys`` is required when ``schema`` or ``id_keys`` is supplied.
    """
    require_storage(reason, STORAGE_ER_PENDING, policy=policy)
    created = created_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    props = dict(properties)
    scores = [dict(s) for s in (candidate_scores or ())]
    keys_map: dict[str, Any] | None = None
    if id_keys is not None:
        keys_map = dict(id_keys)
    elif schema is not None:
        from pipeline.loom_index import entity_id_keys_map

        keys_map = entity_id_keys_map(label, props, schema=schema)
    nodes_row: dict[str, Any] = {
        "store_id": meta.store_id,
        "id": entity_id,
        "label": label,
        "name": props.get("name"),
        "status": "Pending",
        "source_version": meta.source_version,
        "run_id": meta.run_id,
        "ontology_version": meta.ontology_version,
        "created_at": created,
        "updated_at": created,
        "properties": props,
        "source_id": source_id,
    }
    if keys_map is not None:
        nodes_row["id_keys"] = keys_map

    er_row = {
        "store_id": meta.store_id,
        "id": entity_id,
        "reason": reason,
        "candidate_scores": scores,
        "run_id": meta.run_id,
        "created_at": created,
    }
    write_intent: dict[str, Any] = {
        "storage": STORAGE_ER_PENDING,
        "nodes_upsert": {"table": "loom.nodes", "row": nodes_row},
        "er_pending_upsert": {"table": "loom.er_pending", "row": er_row},
    }
    return ErPendingRecord(
        id=entity_id,
        label=label,
        reason=reason,
        store_id=meta.store_id,
        status="Pending",
        run_id=meta.run_id,
        ontology_version=meta.ontology_version,
        source_id=source_id,
        source_version=meta.source_version,
        properties=props,
        candidate_scores=scores,
        created_at=created,
        write_intent=write_intent,
        tenant_id=meta.tenant_id,
    )
