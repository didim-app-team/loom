"""search_entities.keys comes from loom.nodes.id_keys (no id-string parse)."""

from __future__ import annotations

from typing import Any

import pytest

from mcp.instance import McpInstance
from mcp.search import (
    GraphExactClient,
    LoomIndexClient,
    SearchEntitiesError,
    SearchEntityHit,
    search_entities,
    search_entity_hit_from_loom_row,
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
    def search_by_query(
        self,
        *,
        store_id: str,
        query: str,
        types: tuple[str, ...] | None,
        limit: int,
        status: str = "Active",
    ) -> list[SearchEntityHit]:
        return [
            SearchEntityHit(
                id="Person:corp:이름:생년",
                type="Person",
                name="Ada",
                keys={"ext_id": "corp:이름:생년"},
                score=0.88,
            )
        ]


class FakeGraph(GraphExactClient):
    def search_exact(
        self,
        *,
        store_id: str,
        filters: dict[str, Any],
        entity_type: str | None,
        limit: int,
    ) -> list[SearchEntityHit]:
        return [
            SearchEntityHit(
                id="g1",
                type="Organization",
                name="Acme",
                keys={"ext_id": "00126380"},
            )
        ]


def test_hit_from_loom_row_uses_id_keys_column() -> None:
    hit = search_entity_hit_from_loom_row(
        {
            "id": "Person:corp:이름:생년",
            "label": "Person",
            "name": "Ada",
            "id_keys": {"ext_id": "corp:이름:생년"},
            "score": 0.91,
        }
    )
    assert hit.keys == {"ext_id": "corp:이름:생년"}
    assert hit.id == "Person:corp:이름:생년"
    assert hit.to_dict()["keys"] == {"ext_id": "corp:이름:생년"}


def test_hit_from_loom_row_rejects_missing_id_keys() -> None:
    with pytest.raises(SearchEntitiesError, match="id_keys") as excinfo:
        search_entity_hit_from_loom_row(
            {
                "id": "Person:p-1",
                "label": "Person",
                "name": "Ada",
            }
        )
    assert excinfo.value.error == "invalid_loom_row"


def test_hit_from_loom_row_does_not_parse_id_for_keys() -> None:
    """Colon-rich stable ids must not become join keys."""
    with pytest.raises(SearchEntitiesError, match="id_keys"):
        search_entity_hit_from_loom_row(
            {
                "id": "Person:a:b:c",
                "label": "Person",
                "name": "Ada",
                "id_keys": {},
            }
        )


def test_search_entities_response_includes_keys() -> None:
    result = search_entities(
        McpInstance.from_descriptors(_descriptors()),
        query="ada",
        loom_client=FakeLoom(),
        graph_client=FakeGraph(),
    )
    assert result["entities"][0]["keys"] == {"ext_id": "corp:이름:생년"}
    assert "route" not in result


def test_graph_exact_response_also_includes_keys() -> None:
    result = search_entities(
        McpInstance.from_descriptors(_descriptors()),
        filters={"ext_id": {"eq": "00126380"}},
        type="Organization",
        loom_client=FakeLoom(),
        graph_client=FakeGraph(),
    )
    assert result["entities"][0]["keys"] == {"ext_id": "00126380"}
