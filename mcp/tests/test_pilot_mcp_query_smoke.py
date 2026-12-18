"""M4: same pilot pin — MCP query smoke (list / search / run_cypher)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from mcp.cypher import RunCypherError
from mcp.instance import McpInstanceError, McpPin
from mcp.query_smoke import (
    PILOT_MCP_PIN,
    PILOT_ONTOLOGY_VERSION,
    QuerySmokeError,
    QuerySmokeObservation,
    run_pilot_mcp_query_smoke,
)
from mcp.search import SearchEntityHit


ROOT = Path(__file__).resolve().parents[2]
PILOT = ROOT / "tenants" / "demo" / "ontology.yaml"
DEMO_CATALOG = ROOT / "tenants" / "demo" / "stores" / "hydra" / "catalog.yaml"


class _FakeLoom:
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
                name="Ada",
                keys={"ext_id": "p-1"},
                score=0.9,
            )
        ]


class _FakeGraphExact:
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


class _FakeGraphCypher:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def run(self, *, query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        self.calls.append({"query": query, "params": dict(params)})
        return [{"person": "Ada", "org": "Acme"}]


def test_pilot_pin_constants_match_demo_catalog() -> None:
    assert PILOT_ONTOLOGY_VERSION == "0.1.0"
    assert PILOT_MCP_PIN == McpPin(
        tenant_id="demo",
        ontology_version="0.1.0",
        backend="hydra",
    )


def test_run_pilot_mcp_query_smoke_lists_searches_and_cypher() -> None:
    loom = _FakeLoom()
    graph = _FakeGraphExact()
    cypher = _FakeGraphCypher()

    obs = run_pilot_mcp_query_smoke(
        ontology_path=PILOT,
        catalog_path=DEMO_CATALOG,
        loom_client=loom,
        graph_client=graph,
        graph_cypher_client=cypher,
    )

    assert isinstance(obs, QuerySmokeObservation)
    assert obs.pin == PILOT_MCP_PIN
    assert set(obs.entity_types) == {"Person", "Organization"}
    assert obs.relationship_types == ["WORKS_AT"]
    assert obs.query_hit_count == 1
    assert obs.filter_hit_count == 1
    assert obs.cypher_record_count == 1

    assert loom.calls[0]["store_id"] == "hydra"
    assert loom.calls[0]["query"] == "Ada"
    assert graph.calls[0]["store_id"] == "hydra"
    assert graph.calls[0]["filters"] == {"name": {"eq": "Acme"}}
    # run_cypher As-Is still injects tenant_id until M8 store_id rewrite
    assert cypher.calls[0]["params"]["tenant_id"] == "demo"
    assert "Person" in cypher.calls[0]["query"]
    assert "WORKS_AT" in cypher.calls[0]["query"]


def test_run_pilot_mcp_query_smoke_rejects_wrong_backend_catalog(
    tmp_path: Path,
) -> None:
    puppy = tmp_path / "puppy.yaml"
    puppy.write_text(
        "\n".join(
            [
                "tenant_id: demo",
                'ontology_version: "0.1.0"',
                "backend: puppy",
                "sources: []",
                "mappings:",
                "  entities: {}",
                "  relationships: {}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises((QuerySmokeError, McpInstanceError)):
        run_pilot_mcp_query_smoke(
            ontology_path=PILOT,
            catalog_path=puppy,
            loom_client=_FakeLoom(),
            graph_client=_FakeGraphExact(),
            graph_cypher_client=_FakeGraphCypher(),
        )


def test_run_pilot_mcp_query_smoke_propagates_guard_reject() -> None:
    class _RejectCypher:
        def run(self, *, query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
            raise AssertionError("guard must reject before client")

    with pytest.raises(RunCypherError) as excinfo:
        run_pilot_mcp_query_smoke(
            ontology_path=PILOT,
            catalog_path=DEMO_CATALOG,
            loom_client=_FakeLoom(),
            graph_client=_FakeGraphExact(),
            graph_cypher_client=_RejectCypher(),
            cypher_query="MATCH (n) RETURN n",
        )
    assert excinfo.value.error in {
        "ontology_guard_rejected",
        "unguarded_raw_rejected",
    }
