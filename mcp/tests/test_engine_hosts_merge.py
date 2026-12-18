"""Duplicate hosts → query all stores, merge/dedupe by id_keys; intermediate limit/batch.

ROADMAP M8 · mcp/DESIGN §7.1 · §7.2#5–6 · §8.1 · §8.3.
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
    dedupe_by_keys,
    execute_cypher,
    plan_cypher,
)
from mcp.engine.types import BindingRow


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


def _descriptors_dup_hosts() -> dict[str, Any]:
    """Organization (+ Person seed path) hosted on both hydra and puppy."""
    return {
        "ontology_version": "0.1.0",
        "tenant_id": "dart",
        "stores": [
            {
                "store_id": "hydra",
                "backend": "hydra",
                "hosts": {
                    "entities": ["Organization", "Person"],
                    "relationships": ["WORKS_AT"],
                },
            },
            {
                "store_id": "puppy",
                "backend": "puppy",
                "hosts": {
                    "entities": ["Organization", "Person"],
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


def test_dedupe_by_keys_keeps_first_nonempty_props() -> None:
    rows = [
        BindingRow(
            type="Organization",
            keys=("acme",),
            props={"org": "Acme", "ext_id": "acme"},
            store_id="hydra",
        ),
        BindingRow(
            type="Organization",
            keys=("acme",),
            props={"org": "", "ext_id": "acme", "extra": "from-puppy"},
            store_id="puppy",
        ),
        BindingRow(
            type="Organization",
            keys=("beta",),
            props={"org": "Beta", "ext_id": "beta"},
            store_id="puppy",
        ),
    ]
    out = dedupe_by_keys(rows)
    assert len(out) == 2
    by_key = {r.keys: r for r in out}
    assert by_key[("acme",)].props["org"] == "Acme"
    assert by_key[("acme",)].props["extra"] == "from-puppy"
    assert by_key[("beta",)].props["org"] == "Beta"


def test_plan_duplicate_hosts_emits_parallel_fragments() -> None:
    desc = _descriptors_dup_hosts()
    ir = guard(
        parse("MATCH (o:Organization) RETURN o.name AS org"),
        _ontology(desc),
    )
    plan = plan_cypher(ir, desc)
    store_ids = [f.store.store_id for f in plan.fragments]
    assert store_ids == ["hydra", "puppy"]
    stages = {f.stage for f in plan.fragments}
    assert stages == {0}
    # id_keys available for merge even when RETURN omits them
    for frag in plan.fragments:
        assert frag.produces
        assert frag.produces[0].id_keys == ("ext_id",)


def test_execute_duplicate_hosts_merges_and_dedupes() -> None:
    desc = _descriptors_dup_hosts()
    ir = guard(
        parse("MATCH (o:Organization) RETURN o.name AS org"),
        _ontology(desc),
    )
    hydra = FakeStoreClient(
        StoreRef(store_id="hydra", backend="hydra"),
        responses=[
            [
                {"org": "Acme", "ext_id": "acme", "_type": "Organization"},
                {"org": "OnlyHydra", "ext_id": "h1", "_type": "Organization"},
            ]
        ],
    )
    puppy = FakeStoreClient(
        StoreRef(store_id="puppy", backend="puppy"),
        responses=[
            [
                {"org": "Acme From Puppy", "ext_id": "acme", "_type": "Organization"},
                {"org": "OnlyPuppy", "ext_id": "p1", "_type": "Organization"},
            ]
        ],
    )
    out = execute_cypher(
        ir,
        descriptors=desc,
        store_clients={"hydra": hydra, "puppy": puppy},
        params={},
    )
    orgs = {r["org"] for r in out["records"]}
    # acme deduped — first (hydra) props win for org name
    assert "Acme" in orgs
    assert "Acme From Puppy" not in orgs
    assert "OnlyHydra" in orgs
    assert "OnlyPuppy" in orgs
    assert len(out["records"]) == 3
    assert len(hydra.calls) == 1
    assert len(puppy.calls) == 1


def test_execute_duplicate_hosts_bind_join_fans_out_and_batches() -> None:
    """Person only on hydra; Organization on both — bind each host, merge."""
    desc = _descriptors_dup_hosts()
    desc["stores"][0]["hosts"] = {
        "entities": ["Person"],
        "relationships": [],
    }
    desc["stores"][1]["hosts"] = {
        "entities": ["Organization"],
        "relationships": ["WORKS_AT"],
    }
    # Add a third store also hosting Organization+WORKS_AT to force multi-host bind.
    desc["stores"].append(
        {
            "store_id": "puppy_b",
            "backend": "puppy",
            "hosts": {
                "entities": ["Organization"],
                "relationships": ["WORKS_AT"],
            },
        }
    )

    ir = guard(
        parse(
            "MATCH (p:Person {ext_id: $ext_id})-[:WORKS_AT]->(o:Organization) "
            "RETURN p.name AS person, o.name AS org"
        ),
        _ontology(desc),
    )
    plan = plan_cypher(ir, desc)
    assert plan.fragments[0].store.store_id == "hydra"
    assert {f.store.store_id for f in plan.fragments[1:]} == {"puppy", "puppy_b"}
    assert {f.stage for f in plan.fragments[1:]} == {1}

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
    puppy_b = FakeStoreClient(
        StoreRef(store_id="puppy_b", backend="puppy"),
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
        store_clients={"hydra": hydra, "puppy": puppy, "puppy_b": puppy_b},
        params={"ext_id": "001"},
        limits=ExecLimits(bind_batch_size=1, max_intermediate_rows=5000),
    )
    assert out["records"] == [{"person": "Ada", "org": "Acme"}]
    assert len(puppy.calls) == 1
    assert len(puppy_b.calls) == 1
    assert puppy.calls[0][1]["bindings"] == [{"ext_id": "001"}]


def test_execute_duplicate_hosts_bind_keeps_distinct_orgs() -> None:
    """Same Person join key, different Organization props from two hosts → both kept."""
    desc = _descriptors_dup_hosts()
    desc["stores"][0]["hosts"] = {
        "entities": ["Person"],
        "relationships": [],
    }
    desc["stores"][1]["hosts"] = {
        "entities": ["Organization"],
        "relationships": ["WORKS_AT"],
    }
    desc["stores"].append(
        {
            "store_id": "puppy_b",
            "backend": "puppy",
            "hosts": {
                "entities": ["Organization"],
                "relationships": ["WORKS_AT"],
            },
        }
    )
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
    puppy_b = FakeStoreClient(
        StoreRef(store_id="puppy_b", backend="puppy"),
        responses=[
            [
                {
                    "person": "Ada",
                    "org": "Beta",
                    "ext_id": "001",
                    "_type": "Person",
                }
            ]
        ],
    )
    out = execute_cypher(
        ir,
        descriptors=desc,
        store_clients={"hydra": hydra, "puppy": puppy, "puppy_b": puppy_b},
        params={"ext_id": "001"},
    )
    assert sorted(out["records"], key=lambda r: r["org"]) == [
        {"person": "Ada", "org": "Acme"},
        {"person": "Ada", "org": "Beta"},
    ]


def test_execute_duplicate_hosts_intermediate_limit() -> None:
    desc = _descriptors_dup_hosts()
    ir = guard(
        parse("MATCH (o:Organization) RETURN o.name AS org"),
        _ontology(desc),
    )
    hydra = FakeStoreClient(
        StoreRef(store_id="hydra", backend="hydra"),
        responses=[
            [
                {"org": "A", "ext_id": "1", "_type": "Organization"},
                {"org": "B", "ext_id": "2", "_type": "Organization"},
            ]
        ],
    )
    puppy = FakeStoreClient(
        StoreRef(store_id="puppy", backend="puppy"),
        responses=[
            [{"org": "C", "ext_id": "3", "_type": "Organization"}]
        ],
    )
    with pytest.raises(EngineError) as ei:
        execute_cypher(
            ir,
            descriptors=desc,
            store_clients={"hydra": hydra, "puppy": puppy},
            params={},
            limits=ExecLimits(max_intermediate_rows=2),
        )
    assert ei.value.error == "intermediate_limit_exceeded"
