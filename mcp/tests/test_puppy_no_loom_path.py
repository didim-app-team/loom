"""Puppy has no Postgres ``loom`` path — exact/graph only (ARCHITECTURE §1.6 · §6.2)."""

from __future__ import annotations

from typing import Any

import pytest

from mcp.instance import McpInstance
from mcp.search import (
    GraphExactClient,
    LoomIndexClient,
    SearchEntityHit,
    SearchEntitiesError,
    search_entities,
)


def _descriptors(*, backend: str) -> dict:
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


class TrackingLoom(LoomIndexClient):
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
                score=0.9,
            )
        ]


class TrackingGraph(GraphExactClient):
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
            )
        ]


def test_puppy_instance_does_not_support_loom_index() -> None:
    puppy = McpInstance.from_descriptors(_descriptors(backend="puppy"))
    hydra = McpInstance.from_descriptors(_descriptors(backend="hydra"))
    assert puppy.supports_loom_index is False
    assert hydra.supports_loom_index is True


def test_puppy_query_fails_closed_without_touching_clients() -> None:
    inst = McpInstance.from_descriptors(_descriptors(backend="puppy"))
    loom = TrackingLoom()
    graph = TrackingGraph()

    with pytest.raises(SearchEntitiesError) as excinfo:
        search_entities(
            inst,
            query="alice",
            loom_client=loom,
            graph_client=graph,
        )

    assert excinfo.value.error == "loom_unavailable"
    assert loom.calls == []
    assert graph.calls == []


def test_puppy_exact_filters_use_graph_only() -> None:
    inst = McpInstance.from_descriptors(_descriptors(backend="puppy"))
    loom = TrackingLoom()
    graph = TrackingGraph()

    result = search_entities(
        inst,
        filters={"name": {"eq": "Acme"}},
        type="Organization",
        loom_client=loom,
        graph_client=graph,
    )

    assert loom.calls == []
    assert len(graph.calls) == 1
    assert graph.calls[0]["store_id"] == "puppy"
    assert result["entities"][0]["id"] == "g1"
    assert "route" not in result


def test_puppy_query_plus_filters_still_graph_not_loom() -> None:
    """filters win routing; puppy must not fall through to loom."""
    inst = McpInstance.from_descriptors(_descriptors(backend="puppy"))
    loom = TrackingLoom()
    graph = TrackingGraph()

    search_entities(
        inst,
        query="alice",
        filters={"name": {"eq": "Acme"}},
        loom_client=loom,
        graph_client=graph,
    )

    assert loom.calls == []
    assert len(graph.calls) == 1
