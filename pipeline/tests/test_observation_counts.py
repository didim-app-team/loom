"""M4: confirm run_id + pending·Active observation counts (DESIGN «관측»)."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

import pytest

from pipeline.batch import (
    BatchObservation,
    ObservationStampError,
    summarize_batch_observation,
    verify_observation_run_ids,
    run_pilot_batch_once,
)
from pipeline.embed import EMBED_DIM
from pipeline.er import ActiveCandidate
from pipeline.er_pending import make_er_pending
from pipeline.rejected import make_rejected
from pipeline.types import BatchMeta, PendingReviewRecord


ROOT = Path(__file__).resolve().parents[2]
PILOT = ROOT / "tenants" / "demo" / "ontology.yaml"
DEMO_CATALOG = ROOT / "tenants" / "demo" / "stores" / "hydra" / "catalog.yaml"


class _FakeEmbedder:
    def __init__(self, dim: int = EMBED_DIM) -> None:
        self.dim = dim

    def embed(self, text: str) -> Sequence[float]:
        seed = sum(ord(c) for c in text) % 97
        return [((seed + i) % 97) / 97.0 for i in range(self.dim)]


def _meta(run_id: str = "run-obs-1") -> BatchMeta:
    return BatchMeta(
        run_id=run_id,
        store_id="hydra",
        ontology_version="0.1.0",
        backend="hydra",
        source_version="v1",
        started_at="2026-12-16T02:00:00Z",
        tenant_id="demo",
    )


def test_summarize_batch_observation_exposes_design_counts() -> None:
    meta = _meta("run-summary")
    schema_pending = [
        PendingReviewRecord(
            fingerprint="fp-1",
            reason="unknown_type",
            raw_type="Alien",
            payload={},
            run_id=meta.run_id,
            store_id=meta.store_id,
            ontology_version=meta.ontology_version,
            source_id="d1",
            created_at=meta.started_at,
        ),
        PendingReviewRecord(
            fingerprint="fp-2",
            reason="validation_failure",
            raw_type="Person",
            payload={},
            run_id=meta.run_id,
            store_id=meta.store_id,
            ontology_version=meta.ontology_version,
            source_id="d2",
            created_at=meta.started_at,
        ),
    ]
    er_pending = [
        make_er_pending(
            reason="identity_ambiguous",
            label="Person",
            entity_id="Person:p-2",
            properties={"ext_id": "p-2", "name": "Ada"},
            meta=meta,
            source_id="d3",
        )
    ]
    rejected = [
        make_rejected(
            reason="low_similarity",
            label="Person",
            entity_id="Person:p-3",
            properties={"ext_id": "p-3", "name": "Zoe"},
            meta=meta,
            source_id="d4",
            score=0.4,
            matched_id="Person:other",
        )
    ]
    obs = BatchObservation(
        meta=meta,
        ok_entity_count=3,
        ok_relationship_count=0,
        schema_pending_count=2,
        er_pending_count=1,
        rejected_count=1,
        unmatched_count=1,
        active_merge_count=1,
        index_record_count=3,
        schema_pending=schema_pending,
        er_pending=er_pending,
        rejected=rejected,
    )
    summary = summarize_batch_observation(obs)
    assert summary["run_id"] == "run-summary"
    assert summary["store_id"] == "hydra"
    assert summary["ontology_version"] == "0.1.0"
    assert summary["backend"] == "hydra"
    assert summary["active_merge_count"] == 1
    assert summary["er_pending_count"] == 1
    assert summary["rejected_count"] == 1
    assert summary["schema_pending_count"] == 2
    assert summary["schema_pending_by_reason"] == {
        "unknown_type": 1,
        "validation_failure": 1,
    }
    assert summary["unmatched_count"] == 1
    assert summary["ok_entity_count"] == 3
    assert summary["reembed_count"] == 0
    verify_observation_run_ids(obs)


def test_verify_observation_run_ids_rejects_mismatch() -> None:
    meta = _meta("run-a")
    bad = PendingReviewRecord(
        fingerprint="fp",
        reason="unknown_type",
        raw_type="Alien",
        payload={},
        run_id="run-other",
        store_id=meta.store_id,
        ontology_version=meta.ontology_version,
        source_id="d1",
        created_at=meta.started_at,
    )
    obs = BatchObservation(
        meta=meta,
        ok_entity_count=0,
        ok_relationship_count=0,
        schema_pending_count=1,
        er_pending_count=0,
        rejected_count=0,
        unmatched_count=0,
        active_merge_count=0,
        index_record_count=0,
        schema_pending=[bad],
    )
    with pytest.raises(ObservationStampError, match="run_id"):
        verify_observation_run_ids(obs)


def test_pilot_batch_confirms_run_id_pending_and_active_counts() -> None:
    """Live pilot batch: schema pending + ER pending + Active merge share run_id."""
    run_id = "run-obs-confirm"
    obs = run_pilot_batch_once(
        [
            {
                "source_id": "d-active",
                "text": "",
                "fields": {"type": "Person", "ext_id": "p-1", "name": "Ada"},
            },
            {
                "source_id": "d-er",
                "text": "",
                "fields": {"type": "Person", "ext_id": "p-2", "name": "Ada"},
            },
            {
                "source_id": "d-schema",
                "text": "",
                "fields": {"type": "Alien", "ext_id": "a-1", "name": "X"},
            },
        ],
        ontology_path=PILOT,
        catalog_path=DEMO_CATALOG,
        llm=None,
        embedder=_FakeEmbedder(),
        active_candidates=[
            ActiveCandidate(
                id="Person:p-1",
                label="Person",
                properties={"ext_id": "p-1", "name": "Ada"},
                embedding=None,
            )
        ],
        run_id=run_id,
        source_version="fixture-obs",
        started_at="2026-12-16T02:30:00Z",
    )
    summary = summarize_batch_observation(obs)
    assert summary["run_id"] == run_id
    assert summary["schema_pending_count"] == 1
    assert summary["schema_pending_by_reason"] == {"unknown_type": 1}
    assert summary["er_pending_count"] == 1
    assert summary["active_merge_count"] == 1
    assert summary["rejected_count"] == 0
    assert summary["unmatched_count"] == 0
    assert summary["ok_entity_count"] == 2
    verify_observation_run_ids(obs)
    assert all(p.run_id == run_id for p in obs.schema_pending)
    assert all(p.run_id == run_id for p in obs.er_pending)
    assert all(rec.run_id == run_id for rec in obs.index_records)
