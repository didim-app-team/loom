"""M8 contract: single-store round-trip · 2-store bind join · reject list · dart fixture.

ROADMAP M8 · mcp/DESIGN §2.1 · §11 · §12 · §14.
Locks the end-to-end engine/tools surface (not As-Is ``mcp.cypher``).
"""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from compiler.compile import compile_artifacts, compile_tenant
from compiler.load import load_catalog, load_ontology, load_tenant
from mcp.cypher_ir.guard import OntologyView, guard
from mcp.cypher_ir.parse import parse
from mcp.engine import EngineError, StoreRef, plan_cypher
from mcp.engine.clients import StoreClient
from mcp.instance import McpInstance, McpPin
from mcp.search import SearchEntityHit
from mcp.tools import run_cypher, search_entities

ROOT = Path(__file__).resolve().parents[2]


class FakeStoreClient:
    def __init__(
        self,
        store: StoreRef,
        *,
        responses: list[list[dict[str, Any]]] | None = None,
    ) -> None:
        self.store = store
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._responses = list(responses or [])

    def execute_fragment(
        self, *, query: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]:
        self.calls.append((query, dict(params)))
        if self._responses:
            return self._responses.pop(0)
        return []


class TrackingLoom:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def search_by_query(self, **kwargs: Any) -> list[SearchEntityHit]:
        self.calls.append(dict(kwargs))
        return [
            SearchEntityHit(
                id="n1",
                type="Person",
                name="Ada",
                keys={"ext_id": "001"},
                score=0.9,
            )
        ]


class TrackingGraphExact:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def search_exact(self, **kwargs: Any) -> list[SearchEntityHit]:
        self.calls.append(dict(kwargs))
        return [
            SearchEntityHit(
                id="o1",
                type="Organization",
                name="Acme",
                keys={"ext_id": "001"},
                score=None,
            )
        ]


def _dart_descriptors() -> dict[str, Any]:
    """Real ``tenants/dart`` compile envelope (hydra + puppy, shared hosts)."""
    out = compile_tenant(load_tenant(ROOT / "tenants" / "dart"))
    desc = out["mcp_tool_descriptors"]
    assert isinstance(desc, dict)
    return dict(desc)


def _demo_single_store_descriptors() -> dict[str, Any]:
    out = compile_artifacts(
        load_ontology(ROOT / "tenants" / "demo" / "ontology.yaml"),
        load_catalog(ROOT / "tenants" / "demo" / "stores" / "hydra" / "catalog.yaml"),
    )
    desc = out["mcp_tool_descriptors"]
    assert isinstance(desc, dict)
    return dict(desc)


def _dart_bind_join_descriptors() -> dict[str, Any]:
    """dart ontology SSOT + DESIGN §11 boundary hosts (bind join, not fan-out).

    Catalog YAML hosts both stores for Person/Organization/OFFICER_OF (duplicate-host
    fan-out). Contract bind join uses the §11 split: Person on hydra; OFFICER_OF +
    Organization on puppy.
    """
    desc = _dart_descriptors()
    desc["stores"] = [
        {
            "store_id": "hydra",
            "backend": "hydra",
            "hosts": {"entities": ["Person"], "relationships": []},
        },
        {
            "store_id": "puppy",
            "backend": "puppy",
            "hosts": {
                "entities": ["Organization"],
                "relationships": ["OFFICER_OF"],
            },
        },
    ]
    return desc


# --- dart fixture -----------------------------------------------------------


def test_dart_fixture_compiles_two_store_pin() -> None:
    desc = _dart_descriptors()
    assert desc["tenant_id"] == "dart"
    assert desc["ontology_version"] == "0.4.0"
    assert [s["store_id"] for s in desc["stores"]] == ["hydra", "puppy"]
    assert {s["backend"] for s in desc["stores"]} == {"hydra", "puppy"}

    inst = McpInstance.from_descriptors(
        desc,
        expected_pin=McpPin(tenant_id="dart", ontology_version="0.4.0"),
    )
    assert inst.pin.tenant_id == "dart"
    assert inst.supports_loom_index is True  # hydra present
    assert {"Person", "Organization", "CorporateEvent"} <= set(inst.allowed_entity_types)
    assert "WORKS_AT" not in inst.allowed_relationship_types
    assert "OFFICER_OF" in set(inst.allowed_relationship_types)


# --- single-store round-trip ------------------------------------------------


def test_single_store_parse_to_cypher_round_trip() -> None:
    src = (
        "MATCH (p:Person)-[:WORKS_AT]->(o:Organization) "
        "RETURN p.name AS person, o.name AS org"
    )
    assert parse(src).to_cypher() == src


def test_single_store_execute_round_trip_via_tools() -> None:
    desc = _demo_single_store_descriptors()
    assert len(desc["stores"]) == 1
    inst = McpInstance.from_descriptors(desc)
    client = FakeStoreClient(
        StoreRef(store_id="hydra", backend="hydra"),
        responses=[[{"person": "Ada", "org": "Acme"}]],
    )
    out = run_cypher(
        inst,
        query=(
            "MATCH (p:Person)-[:WORKS_AT]->(o:Organization) "
            "RETURN p.name AS person, o.name AS org"
        ),
        store_clients={"hydra": client},
    )
    assert out == {"records": [{"person": "Ada", "org": "Acme"}]}
    assert len(client.calls) == 1
    q, params = client.calls[0]
    assert "MATCH (p:Person" in q and "WORKS_AT" in q
    assert "store_id: $store_id" in q
    assert params.get("store_id") == "hydra"
    assert "UNION" not in q.upper()
    assert "bindings" not in params
    assert isinstance(client, StoreClient)


# --- 2-store bind join (dart fixture) ---------------------------------------


def test_dart_two_store_bind_join_plan_and_execute() -> None:
    desc = _dart_bind_join_descriptors()
    query = (
        "MATCH (p:Person {ext_id: $ext_id})-[:OFFICER_OF]->(o:Organization) "
        "RETURN p.name AS person, o.name AS org"
    )
    ir = guard(parse(query), OntologyView.from_descriptors(desc))
    plan = plan_cypher(ir, desc)
    assert len(plan.fragments) == 2
    assert plan.fragments[0].store.store_id == "hydra"
    assert plan.fragments[1].store.store_id == "puppy"
    assert plan.fragments[0].produces
    assert plan.fragments[1].consumes
    assert "UNWIND $bindings" in plan.fragments[1].to_cypher()

    inst = McpInstance.from_descriptors(desc)
    hydra = FakeStoreClient(
        StoreRef(store_id="hydra", backend="hydra"),
        responses=[[{"person": "Ada", "ext_id": "001", "_type": "Person"}]],
    )
    puppy = FakeStoreClient(
        StoreRef(store_id="puppy", backend="puppy"),
        responses=[
            [
                {
                    "person": "Ada",
                    "org": "Acme",
                    "ext_id": "001",
                    "_type": "Person",
                }
            ]
        ],
    )
    out = run_cypher(
        inst,
        query=query,
        params={"ext_id": "001"},
        store_clients={"hydra": hydra, "puppy": puppy},
    )
    assert out["records"] == [{"person": "Ada", "org": "Acme"}]
    assert len(hydra.calls) == 1 and len(puppy.calls) == 1
    assert "UNWIND $bindings" in puppy.calls[0][0]
    assert puppy.calls[0][1]["bindings"] == [{"ext_id": "001"}]
    assert hydra.calls[0][1].get("store_id") == "hydra"
    assert "store_id" not in puppy.calls[0][1]
    for client in (hydra, puppy):
        for q, _ in client.calls:
            assert " UNION " not in q.upper()


# --- reject list (DESIGN §12) -----------------------------------------------


@pytest.mark.parametrize(
    ("query", "error"),
    [
        ("MATCH (n:Person) RETURN n UNION MATCH (m:Organization) RETURN m", "unsupported_cypher"),
        ("MATCH (n:Person) RETURN count(n)", "unsupported_cypher"),
        ("CREATE (n:Person) RETURN n", "unsupported_cypher"),
        ("CALL db.labels()", "unsupported_cypher"),
        ("MATCH (n) RETURN n", "unguarded_raw_rejected"),
        ("MATCH (p:Person)-[r]->(o:Organization) RETURN p, o", "unguarded_raw_rejected"),
        ("MATCH (p:Alien) RETURN p", "ontology_guard_rejected"),
        (
            "MATCH (p:Person)-[:OWNS]->(o:Organization) RETURN p, o",
            "ontology_guard_rejected",
        ),
    ],
)
def test_reject_list_run_cypher(query: str, error: str) -> None:
    desc = _dart_descriptors()
    inst = McpInstance.from_descriptors(desc)
    clients = {
        "hydra": FakeStoreClient(StoreRef(store_id="hydra", backend="hydra")),
        "puppy": FakeStoreClient(StoreRef(store_id="puppy", backend="puppy")),
    }
    with pytest.raises(EngineError) as ei:
        run_cypher(inst, query=query, store_clients=clients)
    assert ei.value.error == error
    assert clients["hydra"].calls == []
    assert clients["puppy"].calls == []


@pytest.mark.parametrize("bad", ["store_id", "bindings", "tenant_id"])
def test_reject_list_reserved_param(bad: str) -> None:
    desc = _demo_single_store_descriptors()
    inst = McpInstance.from_descriptors(desc)
    client = FakeStoreClient(StoreRef(store_id="hydra", backend="hydra"))
    with pytest.raises(EngineError) as ei:
        run_cypher(
            inst,
            query="MATCH (p:Person) RETURN p.name AS person",
            params={bad: "x"},
            store_clients={"hydra": client},
        )
    assert ei.value.error == "reserved_param"
    assert client.calls == []


def test_reject_list_coverage_miss() -> None:
    desc = _dart_bind_join_descriptors()
    # Organization not on hydra-only seed store; drop puppy → coverage miss.
    desc["stores"] = [desc["stores"][0]]
    inst = McpInstance.from_descriptors(desc)
    client = FakeStoreClient(StoreRef(store_id="hydra", backend="hydra"))
    with pytest.raises(EngineError) as ei:
        run_cypher(
            inst,
            query="MATCH (o:Organization) RETURN o.name AS org",
            store_clients={"hydra": client},
        )
    assert ei.value.error == "coverage_miss"
    assert client.calls == []


def test_reject_list_unsupported_filter_operator() -> None:
    desc = _demo_single_store_descriptors()
    inst = McpInstance.from_descriptors(desc)
    loom, graph = TrackingLoom(), TrackingGraphExact()
    with pytest.raises(EngineError) as ei:
        search_entities(
            inst,
            filters={"name": {"contains": "Acme"}},
            loom_client=loom,
            graph_client=graph,
        )
    assert ei.value.error == "unsupported_filter_operator"
    assert loom.calls == []
    assert graph.calls == []


# --- Puppy loom path stays rejected (DESIGN §14) ----------------------------


def test_puppy_loom_path_rejected_via_tools() -> None:
    """Puppy-only pin: query-only search → loom_unavailable; clients untouched."""
    desc = deepcopy(_dart_descriptors())
    desc["stores"] = [
        s for s in desc["stores"] if s["store_id"] == "puppy"
    ]
    assert len(desc["stores"]) == 1
    inst = McpInstance.from_descriptors(desc)
    assert inst.supports_loom_index is False
    loom, graph = TrackingLoom(), TrackingGraphExact()
    with pytest.raises(EngineError) as ei:
        search_entities(
            inst,
            query="Ada",
            loom_client=loom,
            graph_client=graph,
        )
    assert ei.value.error == "loom_unavailable"
    assert loom.calls == []
    assert graph.calls == []
