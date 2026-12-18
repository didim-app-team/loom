"""M2: mid-band → identity_ambiguous (ER Pending); low-band → loom.rejected."""

from __future__ import annotations

import math
from typing import Any

import pytest

from compiler.artifacts import extract_schema
from pipeline.er import (
    ER_HIGH_SIMILARITY,
    ER_LOW_SIMILARITY,
    ActiveCandidate,
    resolve_entity,
)
from pipeline.er_pending import make_er_pending
from pipeline.rejected import STORAGE_REJECTED, make_rejected
from pipeline.types import BatchMeta


def _schema() -> dict[str, Any]:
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
            },
        ],
        relationships=[],
    )


def _meta() -> BatchMeta:
    return BatchMeta(
        run_id="run-band-1",
        store_id="hydra",
        ontology_version="0.1.0",
        backend="hydra",
        source_version="src-v1",
        started_at="2026-12-15T00:00:00Z",
        tenant_id="demo",
    )


def _incoming(
    *,
    ext_id: str,
    name: str | None = "Bob",
    embedding: list[float] | None = None,
) -> dict[str, Any]:
    props: dict[str, Any] = {"ext_id": ext_id}
    if name is not None:
        props["name"] = name
    ent: dict[str, Any] = {
        "type": "Person",
        "properties": props,
        "store_id": "hydra",
        "source_id": "doc-1",
    }
    if embedding is not None:
        ent["embedding"] = embedding
    return ent


def _candidate(
    *,
    entity_id: str,
    ext_id: str,
    name: str | None = "Alice",
    embedding: list[float] | None = None,
) -> ActiveCandidate:
    props: dict[str, Any] = {"ext_id": ext_id}
    if name is not None:
        props["name"] = name
    return ActiveCandidate(
        id=entity_id,
        label="Person",
        properties=props,
        embedding=embedding,
    )


def _unit(angle_deg: float) -> list[float]:
    r = math.radians(angle_deg)
    return [math.cos(r), math.sin(r)]


def test_thresholds_ordered() -> None:
    assert 0.0 < ER_LOW_SIMILARITY < ER_HIGH_SIMILARITY <= 1.0
    assert ER_HIGH_SIMILARITY == pytest.approx(0.75)
    assert ER_LOW_SIMILARITY == pytest.approx(0.55)


def test_mid_band_embedding_is_identity_ambiguous_pending() -> None:
    """low <= score < high → mid_band / identity_ambiguous (not Active merge)."""
    schema = _schema()
    # cos(50°) ≈ 0.643 ∈ [0.55, 0.75)
    decision = resolve_entity(
        _incoming(ext_id="p-2", name="Bob", embedding=_unit(0)),
        [
            _candidate(
                entity_id="Person:p-1",
                ext_id="p-1",
                name="Alice",
                embedding=_unit(50),
            )
        ],
        schema=schema,
    )
    assert decision.outcome == "mid_band"
    assert decision.allow_active_merge is False
    assert decision.match_via == "embedding"
    assert decision.matched_id == "Person:p-1"
    assert decision.reason == "identity_ambiguous"
    assert decision.score is not None
    assert ER_LOW_SIMILARITY <= decision.score < ER_HIGH_SIMILARITY

    rec = make_er_pending(
        reason=decision.reason,
        label="Person",
        entity_id="Person:p-2",
        properties={"ext_id": "p-2", "name": "Bob"},
        meta=_meta(),
        source_id="doc-1",
        candidate_scores=[
            {
                "matched_id": decision.matched_id,
                "match_via": decision.match_via,
                "score": decision.score,
            }
        ],
    )
    assert rec.write_intent["storage"] == "er_pending"
    assert rec.write_intent["nodes_upsert"]["row"]["status"] == "Pending"
    assert "cypher" not in rec.write_intent


def test_low_band_embedding_routes_to_rejected_table() -> None:
    """score < low → Rejected into loom.rejected (not Pending, not Active)."""
    schema = _schema()
    # cos(60°) = 0.5 < 0.55
    decision = resolve_entity(
        _incoming(ext_id="p-2", name="Bob", embedding=_unit(0)),
        [
            _candidate(
                entity_id="Person:p-1",
                ext_id="p-1",
                name="Alice",
                embedding=_unit(60),
            )
        ],
        schema=schema,
    )
    assert decision.outcome == "rejected"
    assert decision.allow_active_merge is False
    assert decision.match_via == "embedding"
    assert decision.matched_id == "Person:p-1"
    assert decision.reason == "low_similarity"
    assert decision.score is not None
    assert decision.score < ER_LOW_SIMILARITY

    rec = make_rejected(
        reason=decision.reason,
        label="Person",
        entity_id="Person:p-2",
        properties={"ext_id": "p-2", "name": "Bob"},
        meta=_meta(),
        source_id="doc-1",
        score=decision.score,
        matched_id=decision.matched_id,
    )
    assert rec.write_intent["storage"] == STORAGE_REJECTED
    assert rec.write_intent["rejected_insert"]["table"] == "loom.rejected"
    row = rec.write_intent["rejected_insert"]["row"]
    assert row["store_id"] == "hydra"
    assert row["id"] == "Person:p-2"
    assert row["reason"] == "low_similarity"
    assert row["score"] == decision.score
    assert row["matched_id"] == "Person:p-1"
    assert "nodes_upsert" not in rec.write_intent
    assert "cypher" not in rec.write_intent


def test_high_band_still_hard_conflict_not_mid() -> None:
    schema = _schema()
    vec = [1.0, 0.0]
    decision = resolve_entity(
        _incoming(ext_id="p-2", name="Bob", embedding=vec),
        [
            _candidate(
                entity_id="Person:p-1",
                ext_id="p-1",
                name="Alice",
                embedding=vec,
            )
        ],
        schema=schema,
    )
    assert decision.outcome == "hard_conflict"
    assert decision.reason == "identity_ambiguous"
    assert decision.score is not None
    assert decision.score >= ER_HIGH_SIMILARITY


def test_no_embedding_candidates_remains_unmatched() -> None:
    schema = _schema()
    decision = resolve_entity(
        _incoming(ext_id="p-2", name="Bob", embedding=[1.0, 0.0]),
        [_candidate(entity_id="Person:p-1", ext_id="p-1", name="Alice", embedding=None)],
        schema=schema,
    )
    assert decision.outcome == "unmatched"
    assert decision.allow_active_merge is True
    assert decision.matched_id is None


def test_make_rejected_does_not_touch_er_pending_or_hydra() -> None:
    rec = make_rejected(
        reason="low_similarity",
        label="Person",
        entity_id="Person:p-9",
        properties={"ext_id": "p-9", "name": "Zed"},
        meta=_meta(),
        source_id="doc-9",
        score=0.1,
        matched_id="Person:p-1",
    )
    dumped = str(rec.write_intent)
    assert "PendingReview" not in dumped
    assert "er_pending" not in dumped
    assert rec.write_intent["storage"] == "rejected"
