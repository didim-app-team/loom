"""M2: ER id_keys → name → embedding; hard conflict forbids Active merge."""

from __future__ import annotations

from typing import Any

import pytest

from compiler.artifacts import extract_schema
from pipeline.er import (
    ER_HIGH_SIMILARITY,
    ActiveCandidate,
    ErDecision,
    resolve_entity,
)
from pipeline.er_pending import make_er_pending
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
        run_id="run-er-1",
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
    name: str | None = "Ada",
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
    name: str | None = "Ada",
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


def test_id_keys_exact_match_allows_active_merge() -> None:
    schema = _schema()
    decision = resolve_entity(
        _incoming(ext_id="p-1", name="Ada Lovelace"),
        [_candidate(entity_id="Person:p-1", ext_id="p-1", name="Ada")],
        schema=schema,
    )
    assert isinstance(decision, ErDecision)
    assert decision.outcome == "active_merge"
    assert decision.match_via == "id_keys"
    assert decision.matched_id == "Person:p-1"
    assert decision.allow_active_merge is True


def test_id_keys_priority_over_name_and_embedding() -> None:
    """Same name + high embedding to another Active must not win over id_keys."""
    schema = _schema()
    high = [1.0, 0.0, 0.0]
    decision = resolve_entity(
        _incoming(ext_id="p-1", name="Ada", embedding=high),
        [
            _candidate(
                entity_id="Person:p-other",
                ext_id="p-other",
                name="Ada",
                embedding=high,
            ),
            _candidate(
                entity_id="Person:p-1",
                ext_id="p-1",
                name="Different",
                embedding=[0.0, 1.0, 0.0],
            ),
        ],
        schema=schema,
    )
    assert decision.outcome == "active_merge"
    assert decision.match_via == "id_keys"
    assert decision.matched_id == "Person:p-1"
    assert decision.allow_active_merge is True


def test_name_match_with_different_id_keys_is_hard_conflict() -> None:
    schema = _schema()
    decision = resolve_entity(
        _incoming(ext_id="p-2", name="Ada"),
        [_candidate(entity_id="Person:p-1", ext_id="p-1", name="Ada")],
        schema=schema,
    )
    assert decision.outcome == "hard_conflict"
    assert decision.match_via == "name"
    assert decision.matched_id == "Person:p-1"
    assert decision.allow_active_merge is False
    assert decision.reason == "identity_ambiguous"


def test_high_embedding_with_different_id_keys_forbids_active_merge() -> None:
    """벡터만으로 Active 병합 금지 — hard conflict when keys differ."""
    schema = _schema()
    vec = [0.9, 0.1, 0.0]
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
        high_similarity=ER_HIGH_SIMILARITY,
    )
    assert decision.outcome == "hard_conflict"
    assert decision.match_via == "embedding"
    assert decision.matched_id == "Person:p-1"
    assert decision.allow_active_merge is False
    assert decision.score is not None
    assert decision.score >= ER_HIGH_SIMILARITY
    assert decision.reason == "identity_ambiguous"


def test_embedding_orthogonal_is_low_band_rejected() -> None:
    """Best embedding below low band → Rejected (not new Active)."""
    schema = _schema()
    decision = resolve_entity(
        _incoming(ext_id="p-2", name="Bob", embedding=[1.0, 0.0, 0.0]),
        [
            _candidate(
                entity_id="Person:p-1",
                ext_id="p-1",
                name="Alice",
                embedding=[0.0, 1.0, 0.0],
            )
        ],
        schema=schema,
    )
    assert decision.outcome == "rejected"
    assert decision.allow_active_merge is False
    assert decision.matched_id == "Person:p-1"
    assert decision.reason == "low_similarity"
    assert decision.score is not None
    assert decision.score < ER_HIGH_SIMILARITY


def test_hard_conflict_routes_to_er_pending_not_active() -> None:
    schema = _schema()
    decision = resolve_entity(
        _incoming(ext_id="p-2", name="Ada"),
        [_candidate(entity_id="Person:p-1", ext_id="p-1", name="Ada")],
        schema=schema,
    )
    assert decision.allow_active_merge is False
    rec = make_er_pending(
        reason=decision.reason or "identity_ambiguous",
        label="Person",
        entity_id="Person:p-2",
        properties={"ext_id": "p-2", "name": "Ada"},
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
    assert "cypher" not in rec.write_intent
    assert rec.write_intent["nodes_upsert"]["row"]["status"] == "Pending"


def test_label_mismatch_ignored_for_id_keys() -> None:
    schema = _schema()
    other = ActiveCandidate(
        id="Organization:o-1",
        label="Organization",
        properties={"ext_id": "p-1", "name": "Ada"},
        embedding=None,
    )
    decision = resolve_entity(
        _incoming(ext_id="p-1"),
        [other],
        schema=schema,
    )
    assert decision.outcome == "unmatched"


def test_resolve_entity_requires_hydra_backend_meta_optional() -> None:
    """ER decision itself is pure; no backend gate on resolve_entity."""
    schema = _schema()
    decision = resolve_entity(
        _incoming(ext_id="p-1"),
        [_candidate(entity_id="Person:p-1", ext_id="p-1")],
        schema=schema,
    )
    assert decision.outcome == "active_merge"


def test_missing_id_keys_on_incoming_raises() -> None:
    schema = _schema()
    with pytest.raises(ValueError, match="id_keys"):
        resolve_entity(
            {"type": "Person", "properties": {"name": "Ada"}},
            [],
            schema=schema,
        )
