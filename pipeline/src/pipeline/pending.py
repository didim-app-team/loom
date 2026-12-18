"""Build ``:PendingReview`` records + Cypher write intents (DESIGN).

스키마/`validation` only — ``identity_ambiguous`` uses ``er_pending`` (Postgres).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping

from pipeline.storage_route import STORAGE_PENDING_REVIEW, require_storage
from pipeline.types import BatchMeta, PendingReviewRecord


def _stable_dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def fingerprint_for(
    *,
    store_id: str,
    source_id: str,
    reason: str,
    raw_type: str,
    payload: Mapping[str, Any],
) -> str:
    material = _stable_dumps(
        {
            "store_id": store_id,
            "source_id": source_id,
            "reason": reason,
            "raw_type": raw_type,
            "payload": payload,
        }
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def make_pending(
    *,
    reason: str,
    raw_type: str,
    payload: Mapping[str, Any],
    meta: BatchMeta,
    source_id: str,
    pending_review_template: str | None = None,
    policy: Mapping[str, str | bool] | None = None,
    created_at: str | None = None,
) -> PendingReviewRecord:
    require_storage(reason, STORAGE_PENDING_REVIEW, policy=policy)
    created = created_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload_dict = dict(payload)
    fp = fingerprint_for(
        store_id=meta.store_id,
        source_id=source_id,
        reason=reason,
        raw_type=raw_type,
        payload=payload_dict,
    )
    properties = {
        "reason": reason,
        "raw_type": raw_type,
        "payload": payload_dict,
        "run_id": meta.run_id,
        "ontology_version": meta.ontology_version,
        "source_id": source_id,
        "source_version": meta.source_version,
        "created_at": created,
    }
    write_intent: dict[str, Any] = {
        "storage": STORAGE_PENDING_REVIEW,
        "fingerprint": fp,
        "store_id": meta.store_id,
        "properties": properties,
    }
    if pending_review_template:
        write_intent["cypher"] = pending_review_template
    return PendingReviewRecord(
        fingerprint=fp,
        reason=reason,
        raw_type=raw_type,
        payload=payload_dict,
        run_id=meta.run_id,
        store_id=meta.store_id,
        ontology_version=meta.ontology_version,
        source_id=source_id,
        created_at=created,
        write_intent=write_intent,
        tenant_id=meta.tenant_id,
    )
