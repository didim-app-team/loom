"""mcp/engine — same-store pushdown · boundary bind join · id_keys hash join.

ROADMAP M8 · mcp/DESIGN §2.1#3–5 · §6–§8 · §14.
"""

from __future__ import annotations

from typing import Any

import pytest

from mcp.cypher_ir.guard import OntologyView, guard
from mcp.cypher_ir.parse import parse
from mcp.engine import (
    BindingRow,
    EngineError,
    ExecLimits,
    StoreRef,
    build_coverage,
    execute_cypher,
    hash_join,
    plan_cypher,
    project_rows,
)
from mcp.engine.clients import StoreClient


def _descriptors_two_store() -> dict[str, Any]:
    """Cross-store fixture: Person only on hydra; WORKS_AT+Organization on puppy.

    Hop candidate intersection is empty → planner splits at Person boundary
    (DESIGN §7.2 · §8.4 bind join).
    """
    return {
        "ontology_version": "0.1.0",
        "tenant_id": "dart",
        "stores": [
            {
                "store_id": "hydra",
                "backend": "hydra",
                "hosts": {
                    "entities": ["Person"],
                    "relationships": [],
                },
            },
            {
                "store_id": "puppy",
                "backend": "puppy",
                "hosts": {
                    "entities": ["Organization"],
                    "relationships": ["WORKS_AT"],
                },
            },
        ],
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
        "relationships": {
            "WORKS_AT": {
                "from": "Person",
                "to": "Organization",
                "properties": [],
                "default_direction": "out",
            }
        },
    }

def _descriptors_single_hydra() -> dict[str, Any]:
    d = _descriptors_two_store()
    d["stores"] = [
        {
            "store_id": "hydra",
            "backend": "hydra",
            "hosts": {
                "entities": ["Person", "Organization"],
                "relationships": ["WORKS_AT"],
            },
        }
    ]
    return d


def _ontology(descriptors: dict[str, Any]) -> OntologyView:
    return OntologyView.from_descriptors(descriptors)


class FakeStoreClient:
    """Records emitted Cypher; returns canned rows keyed by store_id."""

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


def test_coverage_from_hosts() -> None:
    cov = build_coverage(_descriptors_two_store()["stores"])
    assert cov.entity_stores["Organization"] == frozenset({"puppy"})
    assert cov.entity_stores["Person"] == frozenset({"hydra"})
    assert cov.relationship_stores["WORKS_AT"] == frozenset({"puppy"})

def test_plan_single_store_is_one_pushdown_fragment() -> None:
    desc = _descriptors_single_hydra()
    ir = guard(
        parse(
            "MATCH (p:Person)-[:WORKS_AT]->(o:Organization) "
            "RETURN p.name AS person, o.name AS org"
        ),
        _ontology(desc),
    )
    plan = plan_cypher(ir, desc)
    assert len(plan.fragments) == 1
    frag = plan.fragments[0]
    assert frag.store.store_id == "hydra"
    assert frag.kind == "graph_cypher"
    assert frag.consumes == ()
    assert frag.ir is not None
    cypher = frag.to_cypher()
    assert "MATCH (p:Person" in cypher and "WORKS_AT" in cypher
    assert "store_id: $store_id" in cypher  # Hydra inject
    assert {s.alias for s in plan.output_slots} == {"person", "org"}


def test_plan_splits_only_at_store_boundary() -> None:
    desc = _descriptors_two_store()
    ir = guard(
        parse(
            "MATCH (p:Person {ext_id: $ext_id})-[:WORKS_AT]->(o:Organization) "
            "RETURN p.name AS person, o.name AS org"
        ),
        _ontology(desc),
    )
    plan = plan_cypher(ir, desc)
    assert len(plan.fragments) == 2
    assert plan.fragments[0].store.store_id == "hydra"
    assert plan.fragments[1].store.store_id == "puppy"
    assert plan.fragments[0].produces
    assert plan.fragments[1].consumes
    assert plan.fragments[0].produces[0].id_keys == ("ext_id",)
    assert plan.fragments[1].consumes[0].id_keys == ("ext_id",)
    # Same-store hops are not split further — second fragment owns the hop.
    assert plan.fragments[1].ir is not None
    assert "WORKS_AT" in plan.fragments[1].to_cypher()
    assert "UNWIND $bindings" in plan.fragments[1].to_cypher()

def test_plan_coverage_miss() -> None:
    desc = _descriptors_single_hydra()
    desc["stores"][0]["hosts"]["entities"] = ["Person"]  # Organization missing
    ir = guard(
        parse("MATCH (o:Organization) RETURN o.name AS org"),
        _ontology(desc),
    )
    with pytest.raises(EngineError) as ei:
        plan_cypher(ir, desc)
    assert ei.value.error == "coverage_miss"


def test_hash_join_on_id_keys_merges_props() -> None:
    left = [
        BindingRow(
            type="Organization",
            keys=("acme",),
            props={"org": "Acme", "ext_id": "acme"},
        )
    ]
    right = [
        BindingRow(
            type="Person",
            keys=("acme",),
            props={"person": "Ada", "ext_id": "acme"},
        )
    ]
    joined = hash_join(left, right, key_index=0, optional=False)
    assert len(joined) == 1
    assert joined[0].props["org"] == "Acme"
    assert joined[0].props["person"] == "Ada"


def test_hash_join_composite_id_keys_order() -> None:
    left = [
        BindingRow(type="X", keys=("a", 1), props={"L": 1}),
        BindingRow(type="X", keys=("a", 2), props={"L": 2}),
    ]
    right = [
        BindingRow(type="Y", keys=("a", 2), props={"R": 20}),
    ]
    joined = hash_join(left, right, key_index=None, optional=False)
    assert len(joined) == 1
    assert joined[0].keys == ("a", 2)
    assert joined[0].props == {"L": 2, "R": 20}


def test_hash_join_optional_keeps_left_on_miss() -> None:
    left = [BindingRow(type="Organization", keys=("x",), props={"org": "X"})]
    joined = hash_join(left, [], key_index=None, optional=True)
    assert len(joined) == 1
    assert joined[0].props["org"] == "X"


def test_project_output_slots() -> None:
    rows = [
        BindingRow(
            type="Person",
            keys=("1",),
            props={"person": "Ada", "org": "Acme"},
        )
    ]
    from mcp.engine.types import OutputSlot

    records = project_rows(
        rows,
        (OutputSlot(alias="person", source="person"), OutputSlot(alias="org", source="org")),
        limit=10,
    )
    assert records == [{"person": "Ada", "org": "Acme"}]


def test_execute_single_store_uses_fragment_to_cypher() -> None:
    desc = _descriptors_single_hydra()
    ir = guard(
        parse("MATCH (p:Person) RETURN p.name AS person"),
        _ontology(desc),
    )
    client = FakeStoreClient(
        StoreRef(store_id="hydra", backend="hydra"),
        responses=[[{"person": "Ada", "ext_id": "p1", "_type": "Person"}]],
    )
    out = execute_cypher(
        ir,
        descriptors=desc,
        store_clients={"hydra": client},
        params={},
    )
    assert out["records"] == [{"person": "Ada"}]
    assert len(client.calls) == 1
    q, params = client.calls[0]
    assert "MATCH (p:Person" in q
    assert "store_id: $store_id" in q
    assert params.get("store_id") == "hydra"
    assert "bindings" not in params


def test_execute_bind_join_two_store() -> None:
    desc = _descriptors_two_store()
    ir = guard(
        parse(
            "MATCH (p:Person {ext_id: $ext_id})-[:WORKS_AT]->(o:Organization) "
            "RETURN p.name AS person, o.name AS org"
        ),
        _ontology(desc),
    )
    hydra = FakeStoreClient(
        StoreRef(store_id="hydra", backend="hydra"),
        responses=[
            [{"person": "Ada", "ext_id": "001", "_type": "Person"}],
        ],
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
            ],
        ],
    )
    out = execute_cypher(
        ir,
        descriptors=desc,
        store_clients={"puppy": puppy, "hydra": hydra},
        params={"ext_id": "001"},
    )
    assert out["records"] == [{"person": "Ada", "org": "Acme"}]
    assert len(puppy.calls) == 1
    assert len(hydra.calls) == 1
    pq, pp = puppy.calls[0]
    assert "UNWIND $bindings" in pq
    assert pp["bindings"] == [{"ext_id": "001"}]
    assert "store_id" not in pp  # puppy: no store_id inject
    hq, hp = hydra.calls[0]
    assert hp.get("store_id") == "hydra"
    assert "UNWIND" not in hq

def test_execute_rejects_reserved_param() -> None:
    desc = _descriptors_single_hydra()
    ir = guard(parse("MATCH (p:Person) RETURN p.name AS person"), _ontology(desc))
    client = FakeStoreClient(StoreRef(store_id="hydra", backend="hydra"))
    with pytest.raises(EngineError) as ei:
        execute_cypher(
            ir,
            descriptors=desc,
            store_clients={"hydra": client},
            params={"store_id": "hack"},
        )
    assert ei.value.error == "reserved_param"


def test_execute_intermediate_limit_exceeded() -> None:
    desc = _descriptors_two_store()
    ir = guard(
        parse(
            "MATCH (p:Person {ext_id: $ext_id})-[:WORKS_AT]->(o:Organization) "
            "RETURN p.name AS person, o.name AS org"
        ),
        _ontology(desc),
    )
    hydra = FakeStoreClient(
        StoreRef(store_id="hydra", backend="hydra"),
        responses=[
            [
                {"person": "A", "ext_id": "1", "_type": "Person"},
                {"person": "B", "ext_id": "2", "_type": "Person"},
            ],
        ],
    )
    puppy = FakeStoreClient(
        StoreRef(store_id="puppy", backend="puppy"),
        responses=[[{"org": "X", "ext_id": "1", "_type": "Person"}]],
    )
    with pytest.raises(EngineError) as ei:
        execute_cypher(
            ir,
            descriptors=desc,
            store_clients={"puppy": puppy, "hydra": hydra},
            params={"ext_id": "1"},
            limits=ExecLimits(bind_batch_size=100, max_intermediate_rows=1),
        )
    assert ei.value.error == "intermediate_limit_exceeded"

def test_store_client_protocol_runtime() -> None:
    client = FakeStoreClient(StoreRef(store_id="hydra", backend="hydra"))
    assert isinstance(client, StoreClient)
