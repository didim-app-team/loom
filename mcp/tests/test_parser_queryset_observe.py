"""M8 parser queryset observation — unsupported ratio · parse latency (② trigger input).

ROADMAP M8 · mcp/DESIGN §2.1 / §14.
"""

from __future__ import annotations

from mcp.cypher_ir.observe import (
    ParseSample,
    QuerysetObservation,
    dart_parser_queryset,
    observe_parse,
    observe_queryset,
    summarize_parser_observation,
)


def test_observe_parse_ok_records_latency() -> None:
    sample = observe_parse("MATCH (p:Person) RETURN p.name AS name")
    assert sample.ok is True
    assert sample.error is None
    assert sample.parse_ms >= 0.0
    assert "MATCH" in sample.query


def test_observe_parse_unsupported_cypher() -> None:
    sample = observe_parse("MATCH (n:Person) RETURN count(n)")
    assert sample.ok is False
    assert sample.error == "unsupported_cypher"
    assert sample.parse_ms >= 0.0


def test_summarize_parser_observation_ratio_and_p95() -> None:
    # Deterministic latencies: 1,2,3,4,5 → p50=3, p95≈5 (nearest-rank).
    samples = [
        ParseSample(query="ok1", ok=True, parse_ms=1.0),
        ParseSample(query="bad1", ok=False, parse_ms=2.0, error="unsupported_cypher"),
        ParseSample(query="ok2", ok=True, parse_ms=3.0),
        ParseSample(query="bad2", ok=False, parse_ms=4.0, error="unsupported_cypher"),
        ParseSample(query="ok3", ok=True, parse_ms=5.0),
    ]
    obs = QuerysetObservation(tenant_id="demo", samples=samples)
    summary = summarize_parser_observation(obs)
    assert summary["tenant_id"] == "demo"
    assert summary["total"] == 5
    assert summary["unsupported_count"] == 2
    assert summary["unsupported_ratio"] == 0.4
    assert summary["ok_count"] == 3
    assert summary["p50_parse_ms"] == 3.0
    assert summary["p95_parse_ms"] == 5.0
    assert summary["max_parse_ms"] == 5.0
    assert summary["mean_parse_ms"] == 3.0


def test_summarize_empty_queryset() -> None:
    obs = QuerysetObservation(tenant_id="dart", samples=[])
    summary = summarize_parser_observation(obs)
    assert summary["total"] == 0
    assert summary["unsupported_count"] == 0
    assert summary["unsupported_ratio"] == 0.0
    assert summary["p50_parse_ms"] == 0.0
    assert summary["p95_parse_ms"] == 0.0


def test_observe_queryset_dart_fixture_records_trigger_inputs() -> None:
    queries = dart_parser_queryset()
    assert len(queries) >= 8
    obs = observe_queryset(queries, tenant_id="dart")
    summary = summarize_parser_observation(obs)
    assert summary["tenant_id"] == "dart"
    assert summary["total"] == len(queries)
    assert 0.0 < summary["unsupported_ratio"] < 1.0
    assert summary["unsupported_count"] >= 1
    assert summary["ok_count"] >= 1
    assert summary["p95_parse_ms"] >= summary["p50_parse_ms"]
    assert summary["max_parse_ms"] >= summary["p95_parse_ms"]
    # Trigger-input keys for ROADMAP §미결정 (thresholds decided after real queryset).
    for key in ("unsupported_ratio", "p95_parse_ms"):
        assert key in summary
