"""M2: schema/validation → Hydra :PendingReview; identity_ambiguous → Postgres loom."""

from __future__ import annotations

from typing import Any

import pytest

from compiler.artifacts import extract_schema, pending_review_policy
from pipeline.er_pending import ErPendingRecord, make_er_pending
from pipeline.hydra_path import run_hydra_pre_er
from pipeline.ingest import IngestDocument
from pipeline.pending import make_pending
from pipeline.storage_route import (
    STORAGE_ER_PENDING,
    STORAGE_PENDING_REVIEW,
    StorageMixError,
    require_storage,
    route_reason,
)
from pipeline.types import BatchMeta


def _meta() -> BatchMeta:
    return BatchMeta(
        run_id="run-1",
        store_id="hydra",
        ontology_version="0.1.0",
        backend="hydra",
        source_version="src-v1",
        started_at="2026-12-15T00:00:00Z",
        tenant_id="demo",
    )


def _pilot_schema() -> dict[str, Any]:
    return extract_schema(
        ontology_version="0.1.0",
        store_id="hydra",
        tenant_id="demo",
        entities=[
            {
                "name": "Person",
                "id_keys": ["ext_id"],
                "properties": [
                    {"name": "ext_id", "type": "string", "required": True},
                    {"name": "name", "type": "string"},
                ],
            }
        ],
        relationships=[],
    )


def test_policy_routes_schema_validation_to_pending_review() -> None:
    policy = pending_review_policy()
    for reason in ("unknown_type", "unknown_relationship", "validation_failure"):
        assert route_reason(reason, policy=policy) == STORAGE_PENDING_REVIEW


def test_policy_routes_identity_ambiguous_to_er_pending() -> None:
    policy = pending_review_policy()
    assert route_reason("identity_ambiguous", policy=policy) == STORAGE_ER_PENDING


def test_make_pending_rejects_identity_ambiguous() -> None:
    with pytest.raises(StorageMixError, match="identity_ambiguous"):
        make_pending(
            reason="identity_ambiguous",
            raw_type="Person",
            payload={"properties": {"ext_id": "p-1"}},
            meta=_meta(),
            source_id="d1",
            pending_review_template="MERGE (p:PendingReview {fingerprint: $fingerprint})",
        )


def test_make_er_pending_writes_postgres_intent_not_hydra() -> None:
    rec = make_er_pending(
        label="Person",
        entity_id="person:p-1",
        properties={"ext_id": "p-1", "name": "Ada"},
        meta=_meta(),
        source_id="d1",
        candidate_scores=[{"matched_id": "person:other", "score": 0.72}],
    )
    assert isinstance(rec, ErPendingRecord)
    assert rec.reason == "identity_ambiguous"
    assert rec.status == "Pending"
    assert rec.write_intent["storage"] == STORAGE_ER_PENDING
    assert rec.write_intent["nodes_upsert"]["table"] == "loom.nodes"
    assert rec.write_intent["nodes_upsert"]["row"]["status"] == "Pending"
    assert rec.write_intent["er_pending_upsert"]["table"] == "loom.er_pending"
    assert "cypher" not in rec.write_intent
    assert "PendingReview" not in str(rec.write_intent)


def test_make_er_pending_rejects_schema_validation_reasons() -> None:
    for reason in ("unknown_type", "unknown_relationship", "validation_failure"):
        with pytest.raises(StorageMixError, match=reason):
            make_er_pending(
                reason=reason,
                label="Person",
                entity_id="x",
                properties={},
                meta=_meta(),
                source_id="d1",
            )


def test_require_storage_blocks_cross_store() -> None:
    with pytest.raises(StorageMixError):
        require_storage("validation_failure", STORAGE_ER_PENDING)
    with pytest.raises(StorageMixError):
        require_storage("identity_ambiguous", STORAGE_PENDING_REVIEW)


def test_hydra_pending_write_intent_marks_pending_review_storage() -> None:
    schema = _pilot_schema()
    rec = make_pending(
        reason="validation_failure",
        raw_type="Person",
        payload={"detail": "missing"},
        meta=_meta(),
        source_id="d1",
        policy=schema["pending_review_policy"],
        pending_review_template="MERGE (p:PendingReview {fingerprint: $fingerprint})",
    )
    assert rec.write_intent["storage"] == STORAGE_PENDING_REVIEW
    assert "PendingReview" in rec.write_intent["cypher"]


def test_run_hydra_pre_er_keeps_er_pending_out_of_hydra_pending() -> None:
    schema = _pilot_schema()
    out = run_hydra_pre_er(
        [
            IngestDocument(
                source_id="ok",
                text="",
                fields={"type": "Person", "ext_id": "p-1", "name": "Ada"},
            )
        ],
        schema=schema,
        meta=_meta(),
        er_pending_inputs=[
            {
                "entity_id": "person:amb",
                "label": "Person",
                "properties": {"ext_id": "amb", "name": "Amb"},
                "source_id": "er-doc",
                "candidate_scores": [{"matched_id": "person:p-1", "score": 0.7}],
            }
        ],
    )
    assert len(out.ok_entities) == 1
    assert out.pending == []
    assert len(out.er_pending) == 1
    assert out.er_pending[0].reason == "identity_ambiguous"
    assert out.er_pending[0].write_intent["storage"] == STORAGE_ER_PENDING
    assert all(p.write_intent.get("storage") != STORAGE_ER_PENDING for p in out.pending)
