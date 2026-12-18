"""OPTIONAL left bind join · reserved_param (mcp/DESIGN §8.2 · §8.2.1 · §14).

ROADMAP M8: store_id/bindings/tenant_id → reserved_param;
OPTIONAL = left bind join (empty keys / unmatched keep left).
"""

from __future__ import annotations

from typing import Any

import pytest

from mcp.cypher_ir.guard import OntologyView, guard
from mcp.cypher_ir.parse import parse
from mcp.engine import (
    EngineError,
    ExecLimits,
    StoreRef,
    execute_cypher,
    plan_cypher,
)
def _descriptors_two_store() -> dict[str, Any]:
    return {
        "ontology_version": "0.1.0",
        "tenant_id": "dart",
        "stores": [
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


def _ontology(descriptors: dict[str, Any]) -> OntologyView:
    return OntologyView.from_descriptors(descriptors)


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


_OPTIONAL_CROSS = (
    "MATCH (p:Person {ext_id: $ext_id}) "
    "OPTIONAL MATCH (p:Person)-[:WORKS_AT]->(o:Organization) "
    "RETURN p.name AS person, o.name AS org"
)


def test_plan_optional_continuation_keeps_seed_required() -> None:
    """Continuation OPTIONAL MATCH must not flip seed fragment to optional."""
    desc = _descriptors_two_store()
    ir = guard(parse(_OPTIONAL_CROSS), _ontology(desc))
    plan = plan_cypher(ir, desc)
    assert len(plan.fragments) == 2
    seed, bind = plan.fragments
    assert seed.store.store_id == "hydra"
    assert seed.is_optional is False
    assert "OPTIONAL" not in seed.to_cypher()
    assert bind.store.store_id == "puppy"
    assert bind.is_optional is True
    assert "OPTIONAL MATCH" in bind.to_cypher()
    assert "UNWIND $bindings" in bind.to_cypher()


@pytest.mark.parametrize("bad", ("store_id", "bindings", "tenant_id"))
def test_execute_rejects_all_reserved_params(bad: str) -> None:
    desc = _descriptors_two_store()
    ir = guard(parse(_OPTIONAL_CROSS), _ontology(desc))
    hydra = FakeStoreClient(StoreRef(store_id="hydra", backend="hydra"))
    puppy = FakeStoreClient(StoreRef(store_id="puppy", backend="puppy"))
    with pytest.raises(EngineError) as ei:
        execute_cypher(
            ir,
            descriptors=desc,
            store_clients={"hydra": hydra, "puppy": puppy},
            params={bad: "x", "ext_id": "001"},
        )
    assert ei.value.error == "reserved_param"
    assert hydra.calls == []
    assert puppy.calls == []


def test_optional_empty_seed_skips_bind_store() -> None:
    """Empty left after seed → empty keys; never UNWIND $bindings=[]."""
    desc = _descriptors_two_store()
    ir = guard(parse(_OPTIONAL_CROSS), _ontology(desc))
    hydra = FakeStoreClient(
        StoreRef(store_id="hydra", backend="hydra"),
        responses=[[]],
    )
    puppy = FakeStoreClient(StoreRef(store_id="puppy", backend="puppy"))
    out = execute_cypher(
        ir,
        descriptors=desc,
        store_clients={"hydra": hydra, "puppy": puppy},
        params={"ext_id": "001"},
    )
    assert out["records"] == []
    assert puppy.calls == []


def test_optional_unmatched_keeps_left_with_null_right_props() -> None:
    desc = _descriptors_two_store()
    ir = guard(parse(_OPTIONAL_CROSS), _ontology(desc))
    hydra = FakeStoreClient(
        StoreRef(store_id="hydra", backend="hydra"),
        responses=[[{"person": "Ada", "ext_id": "001", "_type": "Person"}]],
    )
    puppy = FakeStoreClient(
        StoreRef(store_id="puppy", backend="puppy"),
        responses=[[]],  # no match
    )
    out = execute_cypher(
        ir,
        descriptors=desc,
        store_clients={"hydra": hydra, "puppy": puppy},
        params={"ext_id": "001"},
    )
    assert out["records"] == [{"person": "Ada", "org": None}]
    assert len(puppy.calls) == 1
    assert puppy.calls[0][1]["bindings"] == [{"ext_id": "001"}]
    assert puppy.calls[0][1]["bindings"] != []


def test_required_unmatched_drops_left() -> None:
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
        responses=[[{"person": "Ada", "ext_id": "001", "_type": "Person"}]],
    )
    puppy = FakeStoreClient(
        StoreRef(store_id="puppy", backend="puppy"),
        responses=[[]],
    )
    out = execute_cypher(
        ir,
        descriptors=desc,
        store_clients={"hydra": hydra, "puppy": puppy},
        params={"ext_id": "001"},
    )
    assert out["records"] == []


def test_optional_partial_match_keeps_unmatched_left() -> None:
    desc = _descriptors_two_store()
    ir = guard(
        parse(
            "MATCH (p:Person) "
            "OPTIONAL MATCH (p:Person)-[:WORKS_AT]->(o:Organization) "
            "RETURN p.name AS person, o.name AS org"
        ),
        _ontology(desc),
    )
    hydra = FakeStoreClient(
        StoreRef(store_id="hydra", backend="hydra"),
        responses=[
            [
                {"person": "Ada", "ext_id": "001", "_type": "Person"},
                {"person": "Bob", "ext_id": "002", "_type": "Person"},
            ]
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
            ]
        ],
    )
    out = execute_cypher(
        ir,
        descriptors=desc,
        store_clients={"hydra": hydra, "puppy": puppy},
        params={},
    )
    assert out["records"] == [
        {"person": "Ada", "org": "Acme"},
        {"person": "Bob", "org": None},
    ]


def test_optional_multi_batch_does_not_duplicate_left() -> None:
    """Each left row joins only in its bind batch (DESIGN §8.2.1)."""
    desc = _descriptors_two_store()
    ir = guard(
        parse(
            "MATCH (p:Person) "
            "OPTIONAL MATCH (p:Person)-[:WORKS_AT]->(o:Organization) "
            "RETURN p.name AS person, o.name AS org"
        ),
        _ontology(desc),
    )
    hydra = FakeStoreClient(
        StoreRef(store_id="hydra", backend="hydra"),
        responses=[
            [
                {"person": "Ada", "ext_id": "001", "_type": "Person"},
                {"person": "Bob", "ext_id": "002", "_type": "Person"},
            ]
        ],
    )
    puppy = FakeStoreClient(
        StoreRef(store_id="puppy", backend="puppy"),
        responses=[
            [{"person": "Ada", "org": "Acme", "ext_id": "001", "_type": "Person"}],
            [],  # Bob unmatched in batch 2
        ],
    )
    out = execute_cypher(
        ir,
        descriptors=desc,
        store_clients={"hydra": hydra, "puppy": puppy},
        params={},
        limits=ExecLimits(bind_batch_size=1, max_intermediate_rows=100),
    )
    assert out["records"] == [
        {"person": "Ada", "org": "Acme"},
        {"person": "Bob", "org": None},
    ]
    assert len(puppy.calls) == 2
    assert puppy.calls[0][1]["bindings"] == [{"ext_id": "001"}]
    assert puppy.calls[1][1]["bindings"] == [{"ext_id": "002"}]


def test_optional_keeps_left_when_bindings_list_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DESIGN §8.2.1: empty keys + OPTIONAL → keep left; no store call."""
    from mcp.engine import BindingRow
    from mcp.engine import executor as ex
    from mcp.engine.types import BindingSlot, Fragment

    frag = Fragment(
        store=StoreRef(store_id="puppy", backend="puppy"),
        kind="graph_cypher",
        ir=None,
        consumes=(
            BindingSlot(variable="p", entity_type="Person", id_keys=("ext_id",)),
        ),
        produces=(),
        is_optional=True,
        stage=1,
    )
    left = [
        BindingRow(type="Person", keys=("001",), props={"person": "Ada", "org": None}),
    ]
    puppy = FakeStoreClient(StoreRef(store_id="puppy", backend="puppy"))
    monkeypatch.setattr(ex, "extract_bindings", lambda *_a, **_k: [])
    out = ex._exec_bind_stage(
        [frag],
        left_rows=left,
        store_clients={"puppy": puppy},
        params={},
        limits=ExecLimits(),
    )
    assert out == left
    assert puppy.calls == []
