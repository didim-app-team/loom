"""run_cypher ontology guards: read-only, allowlist, Hydra tenant_id, depth/limit."""

from __future__ import annotations

from typing import Any

import pytest

from mcp.cypher import (
    DEFAULT_LIMIT,
    MAX_DEPTH,
    MAX_LIMIT,
    GraphCypherClient,
    RunCypherError,
    run_cypher,
)
from mcp.instance import McpInstance


def _descriptors(*, backend: str = "hydra") -> dict:
    return {
        "tenant_id": "demo",
        "ontology_version": "0.1.0",
        "backend": backend,
        "allowed_entity_types": ["Person", "Organization"],
        "allowed_relationship_types": ["WORKS_AT"],
        "filter_operators": ["eq"],
        "tools": [
            "list_entity_types",
            "list_relationship_types",
            "search_entities",
            "run_cypher",
        ],
    }


class FakeGraph(GraphCypherClient):
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def run(self, *, query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        self.calls.append({"query": query, "params": dict(params)})
        return [{"n": {"id": "p1", "name": "Alice"}}]


def _instance(*, backend: str = "hydra") -> McpInstance:
    return McpInstance.from_descriptors(_descriptors(backend=backend))


def test_run_cypher_allows_read_and_forces_hydra_tenant() -> None:
    graph = FakeGraph()
    instance = _instance()
    out = run_cypher(
        instance,
        query="MATCH (p:Person) RETURN p LIMIT 5",
        params={"tenant_id": "attacker"},
        graph_client=graph,
    )
    assert out == {"records": [{"n": {"id": "p1", "name": "Alice"}}]}
    assert len(graph.calls) == 1
    assert graph.calls[0]["params"]["tenant_id"] == "demo"
    q = graph.calls[0]["query"]
    assert "tenant_id: $tenant_id" in q
    assert "LIMIT 5" in q


def test_run_cypher_rejects_disallowed_label() -> None:
    graph = FakeGraph()
    with pytest.raises(RunCypherError, match="entity type") as ei:
        run_cypher(
            _instance(),
            query="MATCH (x:Company) RETURN x",
            graph_client=graph,
        )
    assert ei.value.error == "ontology_guard_rejected"
    assert graph.calls == []


def test_run_cypher_rejects_disallowed_relationship() -> None:
    graph = FakeGraph()
    with pytest.raises(RunCypherError, match="relationship type") as ei:
        run_cypher(
            _instance(),
            query="MATCH (p:Person)-[:OWNS]->(o:Organization) RETURN p, o",
            graph_client=graph,
        )
    assert ei.value.error == "ontology_guard_rejected"
    assert graph.calls == []


@pytest.mark.parametrize(
    "query",
    [
        "CREATE (p:Person {name: 'x'}) RETURN p",
        "MATCH (p:Person) SET p.name = 'x' RETURN p",
        "MATCH (p:Person) MERGE (o:Organization {name:'Acme'}) RETURN p, o",
        "MATCH (p:Person) DELETE p",
        "MATCH (p:Person) DETACH DELETE p",
        "MATCH (p:Person) REMOVE p.name RETURN p",
        "CALL db.labels()",
        "LOAD CSV FROM 'file:///x' AS row RETURN row",
    ],
)
def test_run_cypher_rejects_writes_and_procedures(query: str) -> None:
    graph = FakeGraph()
    with pytest.raises(RunCypherError) as ei:
        run_cypher(_instance(), query=query, graph_client=graph)
    assert ei.value.error == "ontology_guard_rejected"
    assert graph.calls == []


def test_run_cypher_caps_variable_depth() -> None:
    graph = FakeGraph()
    run_cypher(
        _instance(),
        query="MATCH (p:Person)-[:WORKS_AT*1..9]->(o:Organization) RETURN p, o",
        graph_client=graph,
    )
    q = graph.calls[0]["query"]
    assert f"*1..{MAX_DEPTH}" in q
    assert "*1..9" not in q


def test_run_cypher_rejects_unbounded_depth_star() -> None:
    """Bare * is rewritten to an explicit capped range."""
    graph = FakeGraph()
    run_cypher(
        _instance(),
        query="MATCH (p:Person)-[:WORKS_AT*]->(o:Organization) RETURN p, o",
        graph_client=graph,
    )
    q = graph.calls[0]["query"]
    assert f"*1..{MAX_DEPTH}" in q


def test_run_cypher_caps_limit_and_appends_default() -> None:
    graph = FakeGraph()
    run_cypher(
        _instance(),
        query="MATCH (p:Person) RETURN p LIMIT 9999",
        graph_client=graph,
    )
    assert f"LIMIT {MAX_LIMIT}" in graph.calls[0]["query"]

    graph2 = FakeGraph()
    run_cypher(
        _instance(),
        query="MATCH (p:Person) RETURN p",
        graph_client=graph2,
    )
    assert f"LIMIT {DEFAULT_LIMIT}" in graph2.calls[0]["query"]


def test_run_cypher_puppy_skips_tenant_injection() -> None:
    graph = FakeGraph()
    run_cypher(
        _instance(backend="puppy"),
        query="MATCH (p:Person) RETURN p LIMIT 1",
        graph_client=graph,
    )
    q = graph.calls[0]["query"]
    assert "tenant_id: $tenant_id" not in q
    # pin tenant still available if caller referenced it, but not forced into pattern
    assert "tenant_id" not in graph.calls[0]["params"]


def test_run_cypher_allows_relationship_on_allowlist() -> None:
    graph = FakeGraph()
    run_cypher(
        _instance(),
        query=(
            "MATCH (p:Person)-[:WORKS_AT]->(o:Organization) "
            "RETURN p, o LIMIT 2"
        ),
        graph_client=graph,
    )
    assert len(graph.calls) == 1
    assert graph.calls[0]["params"]["tenant_id"] == "demo"


def test_run_cypher_empty_query_rejected() -> None:
    graph = FakeGraph()
    with pytest.raises(RunCypherError, match="query") as ei:
        run_cypher(_instance(), query="  ", graph_client=graph)
    assert ei.value.error == "invalid_cypher_args"
