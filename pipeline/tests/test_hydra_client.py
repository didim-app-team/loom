"""Hydra HTTP 실행기: 요청 형태 · 배치 적용 순서 (네트워크 없음)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from pipeline.active import ActiveMergeBatch, ActiveMergePlan
from pipeline.hydra_client import HydraClient, HydraError, apply_plan


class _Poster:
    def __init__(self, status: int = 200, body: Any = None) -> None:
        self.calls: list[tuple[str, dict[str, str], bytes]] = []
        self.status = status
        self.body = body if body is not None else {"rows": []}

    def __call__(self, url: str, headers: dict[str, str], data: bytes) -> tuple[int, bytes]:
        self.calls.append((url, headers, data))
        return self.status, json.dumps(self.body).encode()


def _client(poster: _Poster) -> HydraClient:
    return HydraClient("http://h:8443", token="tok", post=poster)


def test_query_posts_parameters_with_auth_headers() -> None:
    poster = _Poster(body={"rows": [[1]]})
    out = _client(poster).query("RETURN $x", {"x": 1})
    url, headers, data = poster.calls[0]
    assert url == "http://h:8443/v1/graphs/default/query"
    assert headers["Authorization"] == "Bearer tok"
    assert headers["X-Graph-Namespace"] == "default"
    assert json.loads(data) == {
        "cell_id": "cell-0",
        "query": "RETURN $x",
        "parameters": {"x": 1},
        "consistency": "strong",
    }
    assert out == {"rows": [[1]]}


def test_query_without_parameters_omits_key() -> None:
    poster = _Poster()
    _client(poster).query("MATCH (n) RETURN count(n)")
    assert "parameters" not in json.loads(poster.calls[0][2])


def test_query_raises_hydra_error_on_http_failure() -> None:
    with pytest.raises(HydraError, match="500"):
        _client(_Poster(status=500, body={"error": "boom"})).query("RETURN 1")


def _batch(kind: str, label: str, rows: list[dict[str, Any]]) -> ActiveMergeBatch:
    return ActiveMergeBatch(
        label=label,
        cypher=f"-- {kind} {label}",
        params={"rows": rows},
        storage="hydra_active",
        kind=kind,
    )


def test_apply_plan_runs_entities_before_relationships_and_counts_rows() -> None:
    poster = _Poster()
    plan = ActiveMergePlan(
        entity_batches={"Person": _batch("entity", "Person", [{"id": 1}, {"id": 2}])},
        relationship_batches={"R": _batch("relationship", "R", [{"id": 3}])},
        confirmed_ids=["Person:a"],
    )
    counts = apply_plan(_client(poster), plan)
    queries = [json.loads(c[2])["query"] for c in poster.calls]
    assert queries == ["-- entity Person", "-- relationship R"]
    assert counts == {"entities": 2, "relationships": 1}


def test_apply_plan_chunks_rows_under_hydra_1024_limit() -> None:
    poster = _Poster()
    rows = [{"id": i} for i in range(2500)]
    plan = ActiveMergePlan(
        entity_batches={"Filing": _batch("entity", "Filing", rows)},
        relationship_batches={},
        confirmed_ids=["Filing:0"],
    )
    counts = apply_plan(_client(poster), plan)
    sizes = [len(json.loads(c[2])["parameters"]["rows"]) for c in poster.calls]
    assert sizes == [1000, 1000, 500]
    assert counts == {"entities": 2500, "relationships": 0}
    with pytest.raises(ValueError, match="batch_size"):
        apply_plan(_client(poster), plan, batch_size=1025)


def test_apply_pending_review_rows_use_fingerprint_id_and_json_payload() -> None:
    from compiler.id_keys import physical_id
    from pipeline.hydra_client import apply_pending_review
    from pipeline.types import PendingReviewRecord

    rec = PendingReviewRecord(
        fingerprint="fp1", reason="evidence_review", raw_type="OFFICER_OF", payload={"item": {"name": "가"}},
        run_id="r1", store_id="hydra", ontology_version="0.4.0", source_id="s1", created_at="2026-12-23T00:00:00Z",
    )
    poster = _Poster()
    assert apply_pending_review(_client(poster), [rec] * 1001, "-- pending") == 1001
    sent = [json.loads(c[2]) for c in poster.calls]
    assert [s["query"] for s in sent] == ["-- pending", "-- pending"]
    assert sent[0]["parameters"]["rows"][0] == {
        "id": physical_id("hydra", "PendingReview", "fp1"), "store_id": "hydra", "fingerprint": "fp1",
        "reason": "evidence_review", "raw_type": "OFFICER_OF", "payload": '{"item": {"name": "가"}}',
        "source_id": "s1", "run_id": "r1", "ontology_version": "0.4.0", "created_at": "2026-12-23T00:00:00Z",
    }
