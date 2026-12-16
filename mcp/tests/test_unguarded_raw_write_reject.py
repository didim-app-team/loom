"""Unguarded raw Cypher and write reject paths (ARCHITECTURE §1.6 · §6.3).

Locks that ``run_cypher`` never executes:
- unlabeled / empty node patterns (tenant + allowlist bypass)
- untyped relationship patterns (including ``-->`` shorthand)
- write / procedure clauses

Graph client must not be called on reject.
"""

from __future__ import annotations

from typing import Any

import pytest

from mcp.cypher import GraphCypherClient, RunCypherError, run_cypher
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
        return [{"ok": True}]


def _instance(*, backend: str = "hydra") -> McpInstance:
    return McpInstance.from_descriptors(_descriptors(backend=backend))


def _assert_guard_reject(graph: FakeGraph, query: str) -> RunCypherError:
    with pytest.raises(RunCypherError) as ei:
        run_cypher(_instance(), query=query, graph_client=graph)
    assert ei.value.error == "ontology_guard_rejected"
    assert ei.value.allowed_entity_types == ("Person", "Organization")
    assert ei.value.allowed_relationship_types == ("WORKS_AT",)
    assert graph.calls == []
    return ei.value


@pytest.mark.parametrize(
    "query",
    [
        "MATCH (n) RETURN n",
        "MATCH (n) WHERE n.name = 'x' RETURN n",
        "MATCH () RETURN 1",
        "MATCH (n {name: 'x'}) RETURN n",
        "MATCH (p:Person)-[:WORKS_AT]->(x) RETURN p, x",
        "MATCH (a)-[r]->(b) RETURN a, r, b",
        "MATCH (p:Person)-->(o:Organization) RETURN p, o",
        "MATCH (p:Person)-[r]->(o:Organization) RETURN p, o",
        "MATCH (p:Person)-[*1..2]->(o:Organization) RETURN p, o",
        "MATCH (p:Person)-[:WORKS_AT|OWNS]->(o:Organization) RETURN p, o",
    ],
)
def test_run_cypher_rejects_unguarded_raw_patterns(query: str) -> None:
    _assert_guard_reject(FakeGraph(), query)


@pytest.mark.parametrize(
    "query",
    [
        "CREATE (p:Person {name: 'x'}) RETURN p",
        "MATCH (p:Person) SET p.name = 'x' RETURN p",
        "MATCH (p:Person) MERGE (o:Organization {name:'Acme'}) RETURN p, o",
        "MATCH (p:Person) DELETE p",
        "MATCH (p:Person) DETACH DELETE p",
        "MATCH (p:Person) REMOVE p.name RETURN p",
        "FOREACH (x IN [] | CREATE (p:Person))",
        "CALL db.labels()",
        "LOAD CSV FROM 'file:///x' AS row RETURN row",
        "CREATE INDEX FOR (p:Person) ON (p.name)",
        "DROP CONSTRAINT ON (p:Person) ASSERT p.id IS UNIQUE",
    ],
)
def test_run_cypher_rejects_write_and_procedure_paths(query: str) -> None:
    _assert_guard_reject(FakeGraph(), query)


def test_write_hidden_in_line_comment_still_allows_read() -> None:
    """Comments are stripped before guards; write text in comments must not trip reject."""
    graph = FakeGraph()
    run_cypher(
        _instance(),
        query=(
            "MATCH (p:Person)-[:WORKS_AT]->(o:Organization) "
            "RETURN p, o // CREATE (x:Person)"
        ),
        graph_client=graph,
    )
    assert len(graph.calls) == 1


def test_unguarded_reject_same_on_puppy_backend() -> None:
    graph = FakeGraph()
    with pytest.raises(RunCypherError) as ei:
        run_cypher(
            _instance(backend="puppy"),
            query="MATCH (n) RETURN n",
            graph_client=graph,
        )
    assert ei.value.error == "ontology_guard_rejected"
    assert graph.calls == []


def test_guarded_typed_path_still_allowed() -> None:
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
    assert "tenant_id: $tenant_id" in graph.calls[0]["query"]


def test_package_exposes_no_unguarded_raw_cypher_entry() -> None:
    import mcp

    forbidden = {
        "raw_cypher",
        "execute_cypher",
        "execute_raw",
        "write_cypher",
        "run_raw_cypher",
    }
    assert forbidden.isdisjoint(set(mcp.__all__))
    for name in forbidden:
        assert not hasattr(mcp, name)
