"""Rejected write-intents for Postgres ``loom.rejected`` (not Active / ER Pending)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping

from pipeline.types import BatchMeta

STORAGE_REJECTED = "rejected"


@dataclass
class RejectedRecord:
    id: str
    label: str
    reason: str
    store_id: str
    run_id: str
    ontology_version: str
    source_id: str
    source_version: str
    properties: dict[str, Any]
    score: float | None
    matched_id: str | None
    created_at: str
    write_intent: dict[str, Any] = field(default_factory=dict)
    tenant_id: str | None = None


def make_rejected(
    *,
    reason: str = "low_similarity",
    label: str,
    entity_id: str,
    properties: Mapping[str, Any],
    meta: BatchMeta,
    source_id: str,
    score: float | None = None,
    matched_id: str | None = None,
    fingerprint: str | None = None,
    created_at: str | None = None,
) -> RejectedRecord:
    """Build insert intent for ``loom.rejected``.

    Never emits Hydra Cypher or ``loom.nodes`` / ``loom.er_pending`` upserts.
    """
    created = created_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    props = dict(properties)
    row: dict[str, Any] = {
        "store_id": meta.store_id,
        "id": entity_id,
        "label": label,
        "name": props.get("name"),
        "reason": reason,
        "score": score,
        "payload": props,
        "matched_id": matched_id,
        "source_version": meta.source_version,
        "run_id": meta.run_id,
        "ontology_version": meta.ontology_version,
        "fingerprint": fingerprint,
        "created_at": created,
        "source_id": source_id,
    }
    write_intent: dict[str, Any] = {
        "storage": STORAGE_REJECTED,
        "rejected_insert": {"table": "loom.rejected", "row": row},
    }
    return RejectedRecord(
        id=entity_id,
        label=label,
        reason=reason,
        store_id=meta.store_id,
        run_id=meta.run_id,
        ontology_version=meta.ontology_version,
        source_id=source_id,
        source_version=meta.source_version,
        properties=props,
        score=score,
        matched_id=matched_id,
        created_at=created,
        write_intent=write_intent,
        tenant_id=meta.tenant_id,
    )
