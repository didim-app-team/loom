"""Parser queryset observation — unsupported ratio · parse latency (mcp/DESIGN §2.1).

Records trigger inputs for MCP parser ② (Rust/PyO3). Thresholds stay in ROADMAP
미결정 until a real DART/tenant queryset is measured.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from mcp.cypher_ir.parse import UnsupportedCypher, parse

Clock = Callable[[], float]


@dataclass(frozen=True)
class ParseSample:
    """One timed parse attempt against the Core IR parser."""

    query: str
    ok: bool
    parse_ms: float
    error: str | None = None


@dataclass
class QuerysetObservation:
    """Batch parse results for a tenant queryset (② trigger input)."""

    tenant_id: str
    samples: list[ParseSample] = field(default_factory=list)


def observe_parse(query: str, *, clock: Clock = time.perf_counter) -> ParseSample:
    """Time a single ``parse`` call; unsupported → ``ok=False`` with error code."""
    t0 = clock()
    try:
        parse(query)
    except UnsupportedCypher as exc:
        elapsed_ms = (clock() - t0) * 1000.0
        return ParseSample(
            query=query,
            ok=False,
            parse_ms=elapsed_ms,
            error=getattr(exc, "error", "unsupported_cypher"),
        )
    elapsed_ms = (clock() - t0) * 1000.0
    return ParseSample(query=query, ok=True, parse_ms=elapsed_ms)


def observe_queryset(
    queries: Sequence[str],
    *,
    tenant_id: str = "",
    clock: Clock = time.perf_counter,
) -> QuerysetObservation:
    """Run ``observe_parse`` over a queryset (library-first; no store I/O)."""
    samples = [observe_parse(q, clock=clock) for q in queries]
    return QuerysetObservation(tenant_id=tenant_id, samples=samples)


def _percentile_nearest_rank(sorted_values: Sequence[float], pct: float) -> float:
    """Nearest-rank percentile on a non-empty ascending sequence (pct in 0..100)."""
    if not sorted_values:
        return 0.0
    if pct <= 0:
        return float(sorted_values[0])
    if pct >= 100:
        return float(sorted_values[-1])
    n = len(sorted_values)
    # Nearest rank: ceil(pct/100 * n), 1-indexed → clamp to [1, n]
    rank = int((pct / 100.0) * n)
    if (pct / 100.0) * n > rank:
        rank += 1
    if rank < 1:
        rank = 1
    if rank > n:
        rank = n
    return float(sorted_values[rank - 1])


def summarize_parser_observation(obs: QuerysetObservation) -> dict[str, Any]:
    """Stable ②-trigger snapshot: unsupported_ratio · p50/p95 parse_ms."""
    samples = obs.samples
    total = len(samples)
    unsupported = sum(1 for s in samples if not s.ok)
    ok_count = total - unsupported
    latencies = sorted(s.parse_ms for s in samples)
    mean = (sum(latencies) / total) if total else 0.0
    return {
        "tenant_id": obs.tenant_id,
        "total": total,
        "ok_count": ok_count,
        "unsupported_count": unsupported,
        "unsupported_ratio": (unsupported / total) if total else 0.0,
        "p50_parse_ms": _percentile_nearest_rank(latencies, 50),
        "p95_parse_ms": _percentile_nearest_rank(latencies, 95),
        "max_parse_ms": float(latencies[-1]) if latencies else 0.0,
        "mean_parse_ms": mean,
    }


def dart_parser_queryset() -> list[str]:
    """Representative DART/tenant Cypher samples for parser ② trigger measurement.

    Mixes Core-IR-supported reads with known ``unsupported_cypher`` rejects.
    Not a live production log — a fixed fixture until real queryset capture exists.
    """
    return [
        # supported (dart-ish labels / id_keys style)
        "MATCH (p:Person) RETURN p.name AS name LIMIT 10",
        "MATCH (o:Organization) WHERE o.ext_id = $ext_id RETURN o.name AS org",
        (
            "MATCH (p:Person)-[:WORKS_AT]->(o:Organization) "
            "RETURN p.name AS person, o.name AS org"
        ),
        "OPTIONAL MATCH (p:Person)-[:WORKS_AT]->(o:Organization) RETURN p, o",
        "MATCH (p:Person) WITH p WHERE p.name = $name RETURN p LIMIT 5",
        "UNWIND $bindings AS b MATCH (p:Person {ext_id: b.ext_id}) RETURN p",
        # unsupported — Core IR outside
        "MATCH (n:Person) RETURN count(n)",
        "MATCH (n:Person) RETURN n UNION MATCH (m:Organization) RETURN m",
        "CREATE (n:Person {name: 'x'}) RETURN n",
        "CALL db.labels()",
    ]
