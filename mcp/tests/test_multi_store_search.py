"""Multi-store search_entities routing + id_keys dedupe (mcp/DESIGN §7.3 · §9.2)."""

from __future__ import annotations

from typing import Any

import pytest

from mcp.engine.types import EngineError
from mcp.instance import McpInstance
from mcp.search import GraphExactClient, LoomIndexClient, SearchEntityHit
from mcp.tools import search_entities


def _dart_like_descriptors() -> dict[str, Any]:
    return {
        "tenant_id": "dart",
        "ontology_version": "0.4.0",
        "stores": [
            {
                "store_id": "hydra",
                "backend": "hydra",
                "hosts": {
                    "entities": ["Organization", "BusinessGroup"],
                    "relationships": ["MEMBER_OF_GROUP"],
                },
            },
            {
                "store_id": "puppy",
                "backend": "puppy",
                "hosts": {
                    "entities": ["Organization", "BalanceSheet"],
                    "relationships": ["REPORTS_BS"],
                },
            },
        ],
        "allowed_entity_types": ["Organization", "BusinessGroup", "BalanceSheet"],
        "allowed_relationship_types": ["MEMBER_OF_GROUP", "REPORTS_BS"],
        "entities": {
            "Organization": {
                "id_keys": ["ext_id"],
                "properties": ["ext_id", "name", "stock_code"],
                "filterable": ["name", "stock_code"],
            },
            "BusinessGroup": {
                "id_keys": ["ext_id"],
                "properties": ["ext_id", "name"],
                "filterable": ["name"],
            },
            "BalanceSheet": {
                "id_keys": ["corp_code", "year", "report_code", "fs_div"],
                "properties": ["corp_code", "year", "report_code", "fs_div", "assets"],
                "filterable": ["corp_code", "year", "report_code", "fs_div"],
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


class _RecordingLoom(LoomIndexClient):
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
        self.calls.append({"store_id": store_id, "query": query, "types": types})
        return [
            SearchEntityHit(
                id="Organization:00126380",
                type="Organization",
                name="삼성전자",
                keys={"ext_id": "00126380"},
                score=0.95,
            )
        ]


class _RecordingGraph(GraphExactClient):
    def __init__(self, by_store: dict[str, list[SearchEntityHit]]) -> None:
        self.by_store = by_store
        self.calls: list[dict[str, Any]] = []

    def search_exact(
        self,
        *,
        store_id: str,
        filters: dict[str, Any],
        entity_type: str | None,
        limit: int,
    ) -> list[SearchEntityHit]:
        self.calls.append({"store_id": store_id, "filters": filters, "entity_type": entity_type})
        return list(self.by_store.get(store_id, []))


def test_multi_store_query_routes_to_hydra_loom_only() -> None:
    inst = McpInstance.from_descriptors(_dart_like_descriptors())
    loom = _RecordingLoom()
    graph = _RecordingGraph({})
    out = search_entities(
        inst,
        query="삼성전자",
        type="Organization",
        loom_client=loom,
        graph_client=graph,
    )
    assert graph.calls == []
    assert loom.calls == [{"store_id": "hydra", "query": "삼성전자", "types": ("Organization",)}]
    assert out["entities"][0]["keys"] == {"ext_id": "00126380"}


def test_multi_store_query_on_puppy_only_type_raises_loom_unavailable() -> None:
    inst = McpInstance.from_descriptors(_dart_like_descriptors())
    with pytest.raises(EngineError) as ei:
        search_entities(
            inst,
            query="2024",
            type="BalanceSheet",
            loom_client=_RecordingLoom(),
            graph_client=_RecordingGraph({}),
        )
    assert ei.value.error == "loom_unavailable"


def test_multi_store_exact_fans_out_and_dedupes_duplicate_hosts_by_id_keys() -> None:
    inst = McpInstance.from_descriptors(_dart_like_descriptors())
    graph = _RecordingGraph(
        {
            "hydra": [
                SearchEntityHit(
                    id="h:00126380",
                    type="Organization",
                    name="",
                    keys={"ext_id": "00126380"},
                )
            ],
            "puppy": [
                SearchEntityHit(
                    id="p:00126380",
                    type="Organization",
                    name="삼성전자",
                    keys={"ext_id": "00126380"},
                )
            ],
        }
    )
    out = search_entities(
        inst,
        filters={"stock_code": {"eq": "005930"}},
        loom_client=_RecordingLoom(),
        graph_client=graph,
    )
    # Only Organization allows stock_code; both hydra and puppy host Organization.
    assert [c["store_id"] for c in graph.calls] == ["hydra", "puppy"]
    assert all(c["entity_type"] == "Organization" for c in graph.calls)
    assert len(out["entities"]) == 1
    assert out["entities"][0]["keys"] == {"ext_id": "00126380"}
    assert out["entities"][0]["name"] == "삼성전자"


def test_multi_store_exact_puppy_only_type_skips_hydra() -> None:
    inst = McpInstance.from_descriptors(_dart_like_descriptors())
    bs_hit = SearchEntityHit(
        id="bs:1",
        type="BalanceSheet",
        name="",
        keys={"corp_code": "00126380", "year": "2024", "report_code": "11011", "fs_div": "CFS"},
    )
    graph = _RecordingGraph({"puppy": [bs_hit]})
    out = search_entities(
        inst,
        filters={"corp_code": {"eq": "00126380"}, "year": {"eq": "2024"}},
        type="BalanceSheet",
        loom_client=_RecordingLoom(),
        graph_client=graph,
    )
    assert [c["store_id"] for c in graph.calls] == ["puppy"]
    assert out["entities"][0]["keys"]["corp_code"] == "00126380"
