"""Unified search_entities routing + response schema (ARCHITECTURE §6.2)."""

from __future__ import annotations

from typing import Any

import pytest

from mcp.instance import McpInstance
from mcp.search import (
    GraphExactClient,
    LoomIndexClient,
    SearchEntityHit,
    SearchEntitiesError,
    resolve_search_route,
    search_entities,
)


def _descriptors(*, backend: str = "hydra") -> dict:
    return {
        "tenant_id": "demo",
        "ontology_version": "0.1.0",
        "backend": backend,
        "allowed_entity_types": ["Person", "Organization"],
        "allowed_relationship_types": ["WORKS_AT"],
        "entities": {
            "Person": {
                "id_keys": ["ext_id"],
                "properties": ["ext_id", "name"],
                "filterable": ["name"],
            },
            "Organization": {
                "id_keys": ["ext_id"],
                "properties": ["ext_id", "name"],
                "filterable": ["name"],
            },
        },
        "filter_operators": ["eq"],
        "tools": [
            "list_entity_types",
            "list_relationship_types",
            "search_entities",
            "run_cypher",
        ],
    }


class FakeLoom(LoomIndexClient):
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def search_by_query(
        self,
        *,
        store_id: str,
        query: str,
        types: tuple[str, ...] | None,
        limit: int,
        status: str = "Active",
    ) -> list[SearchEntityHit]:
        self.calls.append(
            {
                "store_id": store_id,
                "query": query,
                "types": types,
                "limit": limit,
                "status": status,
            }
        )
        return [
            SearchEntityHit(
                id="n1",
                type="Person",
                name="Alice",
                keys={"ext_id": "p-1"},
                score=0.91,
            ),
        ]


class FakeGraph(GraphExactClient):
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def search_exact(
        self,
        *,
        store_id: str,
        filters: dict[str, Any],
        entity_type: str | None,
        limit: int,
    ) -> list[SearchEntityHit]:
        self.calls.append(
            {
                "store_id": store_id,
                "filters": filters,
                "entity_type": entity_type,
                "limit": limit,
            }
        )
        return [
            SearchEntityHit(
                id="g1",
                type="Organization",
                name="Acme",
                keys={"ext_id": "o-1"},
                score=None,
            ),
        ]


@pytest.mark.parametrize(
    "query,filters,expected",
    [
        ("alice", None, "loom"),
        ("alice", {}, "loom"),
        (None, {"name": {"eq": "Acme"}}, "graph"),
        ("", {"name": {"eq": "Acme"}}, "graph"),
        ("alice", {"name": {"eq": "Acme"}}, "graph"),
    ],
)
def test_resolve_search_route(
    query: str | None, filters: dict | None, expected: str
) -> None:
    assert resolve_search_route(query=query, filters=filters) == expected


def test_resolve_search_route_requires_signal() -> None:
    with pytest.raises(SearchEntitiesError, match="query|filters") as excinfo:
        resolve_search_route(query=None, filters=None)
    assert excinfo.value.error == "invalid_search_args"


def test_query_routes_to_loom_unified_schema() -> None:
    inst = McpInstance.from_descriptors(_descriptors())
    loom = FakeLoom()
    graph = FakeGraph()

    result = search_entities(
        inst,
        query="alice",
        types=["Person"],
        limit=10,
        loom_client=loom,
        graph_client=graph,
    )

    assert graph.calls == []
    assert len(loom.calls) == 1
    assert loom.calls[0]["store_id"] == "hydra"
    assert loom.calls[0]["query"] == "alice"
    assert loom.calls[0]["types"] == ("Person",)
    assert loom.calls[0]["status"] == "Active"
    assert result == {
        "entities": [
            {
                "id": "n1",
                "type": "Person",
                "name": "Alice",
                "keys": {"ext_id": "p-1"},
                "score": 0.91,
            },
        ]
    }
    assert "route" not in result


def test_filters_exact_routes_to_graph_unified_schema() -> None:
    inst = McpInstance.from_descriptors(_descriptors())
    loom = FakeLoom()
    graph = FakeGraph()

    result = search_entities(
        inst,
        filters={"name": {"eq": "Acme"}},
        type="Organization",
        limit=5,
        loom_client=loom,
        graph_client=graph,
    )

    assert loom.calls == []
    assert len(graph.calls) == 1
    assert graph.calls[0]["store_id"] == "hydra"
    assert graph.calls[0]["filters"] == {"name": {"eq": "Acme"}}
    assert graph.calls[0]["entity_type"] == "Organization"
    assert result == {
        "entities": [
            {
                "id": "g1",
                "type": "Organization",
                "name": "Acme",
                "keys": {"ext_id": "o-1"},
                "score": None,
            },
        ]
    }
    assert "route" not in result


def test_both_query_and_filters_prefers_graph_exact() -> None:
    inst = McpInstance.from_descriptors(_descriptors())
    loom = FakeLoom()
    graph = FakeGraph()

    search_entities(
        inst,
        query="alice",
        filters={"name": {"eq": "Acme"}},
        loom_client=loom,
        graph_client=graph,
    )
    assert loom.calls == []
    assert len(graph.calls) == 1


def test_rejects_disallowed_type() -> None:
    inst = McpInstance.from_descriptors(_descriptors())
    with pytest.raises(SearchEntitiesError, match="not allowed") as excinfo:
        search_entities(
            inst,
            query="x",
            type="Alien",
            loom_client=FakeLoom(),
            graph_client=FakeGraph(),
        )
    assert excinfo.value.error == "ontology_guard_rejected"


def test_rejects_non_eq_filter_operator() -> None:
    inst = McpInstance.from_descriptors(_descriptors())
    with pytest.raises(SearchEntitiesError, match="eq|operator") as excinfo:
        search_entities(
            inst,
            filters={"name": {"contains": "Ac"}},
            loom_client=FakeLoom(),
            graph_client=FakeGraph(),
        )
    assert excinfo.value.error == "unsupported_filter_operator"


def test_puppy_query_rejected_loom_unavailable() -> None:
    inst = McpInstance.from_descriptors(_descriptors(backend="puppy"))
    with pytest.raises(SearchEntitiesError, match="loom|puppy") as excinfo:
        search_entities(
            inst,
            query="alice",
            loom_client=FakeLoom(),
            graph_client=FakeGraph(),
        )
    assert excinfo.value.error == "loom_unavailable"


def test_puppy_filters_exact_still_uses_graph() -> None:
    inst = McpInstance.from_descriptors(_descriptors(backend="puppy"))
    loom = FakeLoom()
    graph = FakeGraph()
    result = search_entities(
        inst,
        filters={"name": {"eq": "Acme"}},
        type="Organization",
        loom_client=loom,
        graph_client=graph,
    )
    assert loom.calls == []
    assert len(graph.calls) == 1
    assert result["entities"][0]["id"] == "g1"
