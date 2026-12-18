"""search_entities filter operators + ontology filterable/id_keys guard (DESIGN §7.3 · §9.2)."""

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


def _descriptors() -> dict:
    return {
        "tenant_id": "demo",
        "ontology_version": "0.1.0",
        "backend": "hydra",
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
        return []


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
            )
        ]


@pytest.mark.parametrize(
    "filters",
    [
        {"name": {"contains": "Ac"}},
        {"name": {"gt": "A"}},
        {"name": {"eq": "Acme", "gt": "A"}},
    ],
)
def test_non_eq_filter_operator_is_unsupported(filters: dict) -> None:
    with pytest.raises(SearchEntitiesError, match="eq|operator") as excinfo:
        search_entities(
            McpInstance.from_descriptors(_descriptors()),
            filters=filters,
            loom_client=FakeLoom(),
            graph_client=FakeGraph(),
        )
    assert excinfo.value.error == "unsupported_filter_operator"


def test_filter_prop_outside_id_keys_and_filterable_rejected() -> None:
    with pytest.raises(SearchEntitiesError, match="filter|ontology|not allowed") as excinfo:
        search_entities(
            McpInstance.from_descriptors(_descriptors()),
            filters={"secret": {"eq": "x"}},
            type="Organization",
            loom_client=FakeLoom(),
            graph_client=FakeGraph(),
        )
    assert excinfo.value.error == "ontology_guard_rejected"


def test_filter_on_id_key_allowed() -> None:
    graph = FakeGraph()
    result = search_entities(
        McpInstance.from_descriptors(_descriptors()),
        filters={"ext_id": {"eq": "00126380"}},
        type="Organization",
        loom_client=FakeLoom(),
        graph_client=graph,
    )
    assert len(graph.calls) == 1
    assert result["entities"][0]["keys"] == {"ext_id": "o-1"}


def test_filter_on_filterable_prop_allowed() -> None:
    graph = FakeGraph()
    search_entities(
        McpInstance.from_descriptors(_descriptors()),
        filters={"name": {"eq": "Acme"}},
        type="Organization",
        loom_client=FakeLoom(),
        graph_client=graph,
    )
    assert len(graph.calls) == 1


def test_filters_plus_query_drops_query_and_uses_graph() -> None:
    loom = FakeLoom()
    graph = FakeGraph()
    search_entities(
        McpInstance.from_descriptors(_descriptors()),
        query="should-be-dropped",
        filters={"name": {"eq": "Acme"}},
        loom_client=loom,
        graph_client=graph,
    )
    assert loom.calls == []
    assert len(graph.calls) == 1
