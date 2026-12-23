"""Manual promote/reject for Hydra ``:PendingReview`` and Postgres ``loom.er_pending``.

Minimal pre-UI review surface (ROADMAP M2). Storage locations stay split —
schema/validation never lands in ``loom.er_pending``, and ER Pending never
uses Hydra ``:PendingReview``.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from pipeline.active import ConfirmedActive, confirm_manual
from pipeline.er_pending import ErPendingRecord, make_er_pending
from pipeline.pending import make_pending
from pipeline.rejected import RejectedRecord, make_rejected
from pipeline.storage_route import STORAGE_ER_PENDING, STORAGE_PENDING_REVIEW
from pipeline.types import BatchMeta, PendingReviewRecord

PENDING_REVIEW_LIST_CYPHER = (
    "MATCH (p:PendingReview)\n"
    "WHERE p.store_id = $store_id\n"
    "RETURN p.fingerprint AS fingerprint, p.reason AS reason, p.raw_type AS raw_type,\n"
    "       p.payload AS payload, p.source_id AS source_id, p.created_at AS created_at,\n"
    "       p.run_id AS run_id, p.ontology_version AS ontology_version\n"
    "ORDER BY p.created_at"
)

ER_PENDING_LIST_SQL = (
    "SELECT e.store_id, e.id, e.reason, e.candidate_scores, e.run_id, e.created_at,\n"
    "       n.label, n.name, n.status, n.source_version, n.ontology_version\n"
    "FROM loom.er_pending e\n"
    "JOIN loom.nodes n ON n.store_id = e.store_id AND n.id = e.id\n"
    "WHERE e.store_id = %s AND n.status = 'Pending'\n"
    "ORDER BY e.created_at"
)


PENDING_REVIEW_LIVE_CYPHER = (
    "MATCH (p:PendingReview) WHERE p.store_id = $store_id AND p.decision IS NULL\n"
    "RETURN p.fingerprint, p.reason, p.raw_type, p.payload, p.source_id, p.created_at, p.run_id\n"
    "ORDER BY p.id SKIP $skip LIMIT {page}"
)

_MARK_PENDING_REVIEW = (
    "MATCH (p:PendingReview {id: $id}) WHERE p.decision IS NULL\n"
    "SET p.decision = $decision, p.decided_by = $by, p.decided_at = $at\n"
    "RETURN count(p)"
)


def list_pending_review(client: Any, store_id: str, *, page: int = 1000) -> list[dict[str, Any]]:
    """Undecided Hydra ``:PendingReview`` rows (paged — Hydra caps result rows)."""
    from pipeline.hydra_client import decode_rows

    out: list[dict[str, Any]] = []
    while True:
        rows = decode_rows(client.query(PENDING_REVIEW_LIVE_CYPHER.format(page=page), {"store_id": store_id, "skip": len(out)}))
        out += [
            {"storage": STORAGE_PENDING_REVIEW, "key": r[0], "reason": r[1], "raw_type": r[2], "payload": json.loads(r[3] or "{}"),
             "source_id": r[4], "created_at": r[5], "run_id": r[6]}
            for r in rows
        ]
        if len(rows) < page:
            return out


def mark_pending_review(client: Any, store_id: str, fingerprint: str, *, decision: str, review_id: str) -> None:
    """Record the decision on the node (kept, never deleted — ARCHITECTURE §1.7)."""
    from compiler.id_keys import physical_id
    from pipeline.hydra_client import decode_rows

    params = {
        "id": physical_id(store_id, "PendingReview", fingerprint),
        "decision": decision,
        "by": f"review:{review_id}",
        "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if not decode_rows(client.query(_MARK_PENDING_REVIEW, params))[0][0]:
        raise LookupError(f"no undecided PendingReview {fingerprint!r} in store {store_id!r}")


def write_confirmed(client: Any, confirmed: ConfirmedActive, *, schema: Mapping[str, Any], templates: Mapping[str, Any], meta: BatchMeta) -> None:
    from pipeline.active import plan_active_merge
    from pipeline.hydra_client import apply_plan

    apply_plan(client, plan_active_merge([confirmed], [], templates=templates, schema=schema, meta=meta))


class ReviewCliError(ValueError):
    """Invalid promote/reject input for the review CLI."""


@dataclass(frozen=True)
class ReviewItem:
    storage: str
    key: str
    reason: str
    label: str
    properties: dict[str, Any]
    source_id: str
    created_at: str
    write_intent: dict[str, Any] = field(default_factory=dict)
    candidate_scores: list[dict[str, Any]] = field(default_factory=list)
    raw_type: str | None = None
    payload: dict[str, Any] | None = None


@dataclass
class ReviewActionResult:
    action: str
    confirmed: ConfirmedActive | None = None
    rejected: RejectedRecord | None = None
    clear_intent: dict[str, Any] = field(default_factory=dict)


def build_pending_review_list_cypher() -> str:
    return PENDING_REVIEW_LIST_CYPHER


def build_er_pending_list_sql() -> str:
    return ER_PENDING_LIST_SQL


def list_review_queue(
    *,
    pending_reviews: Sequence[PendingReviewRecord] | None = None,
    er_pending: Sequence[ErPendingRecord] | None = None,
) -> list[ReviewItem]:
    """Merge both stores into one queue without mixing write-intent storages."""
    items: list[ReviewItem] = []
    for rec in pending_reviews or ():
        items.append(
            ReviewItem(
                storage=STORAGE_PENDING_REVIEW,
                key=rec.fingerprint,
                reason=rec.reason,
                label=rec.raw_type,
                properties=dict(rec.payload),
                source_id=rec.source_id,
                created_at=rec.created_at,
                write_intent=dict(rec.write_intent),
                raw_type=rec.raw_type,
                payload=dict(rec.payload),
            )
        )
    for rec in er_pending or ():
        items.append(
            ReviewItem(
                storage=STORAGE_ER_PENDING,
                key=rec.id,
                reason=rec.reason,
                label=rec.label,
                properties=dict(rec.properties),
                source_id=rec.source_id,
                created_at=rec.created_at,
                write_intent=dict(rec.write_intent),
                candidate_scores=[dict(s) for s in rec.candidate_scores],
            )
        )
    return items


def _entity_from_er(item: ReviewItem) -> dict[str, Any]:
    return {
        "type": item.label,
        "properties": dict(item.properties),
        "source_id": item.source_id,
    }


def _clear_pending_review(fingerprint: str) -> dict[str, Any]:
    return {
        "storage": STORAGE_PENDING_REVIEW,
        "cypher": (
            "MATCH (p:PendingReview {fingerprint: $fingerprint, store_id: $store_id})\n"
            "DETACH DELETE p"
        ),
        "params": {"fingerprint": fingerprint},
    }


def _clear_er_pending_promote(*, entity_id: str) -> dict[str, Any]:
    return {
        "storage": STORAGE_ER_PENDING,
        "er_pending_delete": {"table": "loom.er_pending", "id": entity_id},
        "nodes_status": "Active",
        "nodes_update": {"table": "loom.nodes", "id": entity_id, "status": "Active"},
    }


def _clear_er_pending_reject(*, entity_id: str) -> dict[str, Any]:
    return {
        "storage": STORAGE_ER_PENDING,
        "er_pending_delete": {"table": "loom.er_pending", "id": entity_id},
        "nodes_delete": {"table": "loom.nodes", "id": entity_id},
    }


def promote_review_item(
    item: ReviewItem,
    *,
    schema: Mapping[str, Any],
    meta: BatchMeta,
    entity: Mapping[str, Any] | None = None,
) -> ReviewActionResult:
    """Promote a queue item via ``confirm_manual`` + store-specific clear intent."""
    if item.storage == STORAGE_ER_PENDING:
        entity_map = dict(entity) if entity is not None else _entity_from_er(item)
        confirmed = confirm_manual(entity_map, schema=schema, reason=item.reason)
        return ReviewActionResult(
            action="promote",
            confirmed=confirmed,
            clear_intent=_clear_er_pending_promote(entity_id=item.key),
        )

    if item.storage == STORAGE_PENDING_REVIEW:
        if entity is None:
            raise ReviewCliError(
                "pending_review promote requires corrected entity with properties/id_keys"
            )
        confirmed = confirm_manual(dict(entity), schema=schema, reason=item.reason)
        return ReviewActionResult(
            action="promote",
            confirmed=confirmed,
            clear_intent=_clear_pending_review(item.key),
        )

    raise ReviewCliError(f"unknown review storage: {item.storage!r}")


def reject_review_item(
    item: ReviewItem,
    *,
    schema: Mapping[str, Any],
    meta: BatchMeta,
    reason: str = "manual_reject",
) -> ReviewActionResult:
    """Reject a queue item into ``loom.rejected`` and clear the source store."""
    del schema  # schema reserved for future validation; reject path is storage-only
    if item.storage == STORAGE_ER_PENDING:
        rejected = make_rejected(
            reason=reason,
            label=item.label,
            entity_id=item.key,
            properties=item.properties,
            meta=meta,
            source_id=item.source_id,
        )
        return ReviewActionResult(
            action="reject",
            rejected=rejected,
            clear_intent=_clear_er_pending_reject(entity_id=item.key),
        )

    if item.storage == STORAGE_PENDING_REVIEW:
        rejected = make_rejected(
            reason=reason,
            label=item.label or item.raw_type or "Unknown",
            entity_id=item.key,
            properties=dict(item.payload or item.properties),
            meta=meta,
            source_id=item.source_id,
            fingerprint=item.key,
        )
        return ReviewActionResult(
            action="reject",
            rejected=rejected,
            clear_intent=_clear_pending_review(item.key),
        )

    raise ReviewCliError(f"unknown review storage: {item.storage!r}")


def review_item_to_dict(item: ReviewItem) -> dict[str, Any]:
    return {
        "storage": item.storage,
        "key": item.key,
        "reason": item.reason,
        "label": item.label,
        "properties": item.properties,
        "source_id": item.source_id,
        "created_at": item.created_at,
        "candidate_scores": item.candidate_scores,
        "raw_type": item.raw_type,
        "payload": item.payload,
        "write_intent": item.write_intent,
    }


def action_result_to_dict(result: ReviewActionResult) -> dict[str, Any]:
    out: dict[str, Any] = {
        "action": result.action,
        "clear_intent": result.clear_intent,
        "confirmed": asdict(result.confirmed) if result.confirmed is not None else None,
        "rejected": None,
    }
    if result.rejected is not None:
        out["rejected"] = {
            "id": result.rejected.id,
            "label": result.rejected.label,
            "reason": result.rejected.reason,
            "write_intent": result.rejected.write_intent,
        }
    return out


def records_from_snapshot(
    snapshot: Mapping[str, Any],
) -> tuple[list[PendingReviewRecord], list[ErPendingRecord], BatchMeta, dict[str, Any]]:
    """Rebuild queue records from a JSON snapshot (offline CLI / tests)."""
    meta_raw = dict(snapshot["meta"])
    meta = BatchMeta(
        run_id=str(meta_raw["run_id"]),
        store_id=str(meta_raw["store_id"]),
        ontology_version=str(meta_raw["ontology_version"]),
        backend=str(meta_raw["backend"]),
        source_version=str(meta_raw["source_version"]),
        started_at=str(meta_raw["started_at"]),
        tenant_id=str(meta_raw["tenant_id"]) if meta_raw.get("tenant_id") else None,
    )
    schema = dict(snapshot.get("schema") or {})
    pending_reviews: list[PendingReviewRecord] = []
    for row in snapshot.get("pending_reviews") or ():
        pending_reviews.append(
            make_pending(
                reason=str(row["reason"]),
                raw_type=str(row["raw_type"]),
                payload=dict(row.get("payload") or {}),
                meta=meta,
                source_id=str(row["source_id"]),
                created_at=str(row["created_at"]) if row.get("created_at") else None,
            )
        )
        # Prefer snapshot fingerprint when provided (idempotent round-trip).
        if row.get("fingerprint") and pending_reviews[-1].fingerprint != row["fingerprint"]:
            fp = str(row["fingerprint"])
            rec = pending_reviews[-1]
            pending_reviews[-1] = PendingReviewRecord(
                fingerprint=fp,
                reason=rec.reason,
                raw_type=rec.raw_type,
                payload=rec.payload,
                run_id=rec.run_id,
                store_id=rec.store_id,
                ontology_version=rec.ontology_version,
                source_id=rec.source_id,
                created_at=rec.created_at,
                write_intent={**rec.write_intent, "fingerprint": fp},
                tenant_id=rec.tenant_id,
            )

    er_pending: list[ErPendingRecord] = []
    for row in snapshot.get("er_pending") or ():
        er_pending.append(
            make_er_pending(
                reason=str(row.get("reason") or "identity_ambiguous"),
                label=str(row["label"]),
                entity_id=str(row["id"]),
                properties=dict(row.get("properties") or {}),
                meta=meta,
                source_id=str(row["source_id"]),
                candidate_scores=list(row.get("candidate_scores") or ()),
                created_at=str(row["created_at"]) if row.get("created_at") else None,
                schema=schema,
                id_keys=dict(row["id_keys"]) if isinstance(row.get("id_keys"), Mapping) else None,
            )
        )
    return pending_reviews, er_pending, meta, schema


def find_review_item(
    queue: Sequence[ReviewItem],
    *,
    storage: str,
    key: str,
) -> ReviewItem:
    for item in queue:
        if item.storage == storage and item.key == key:
            return item
    raise ReviewCliError(f"review item not found: storage={storage!r} id={key!r}")
