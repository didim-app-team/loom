"""max_intermediate_rows → intermediate_limit_exceeded (no partial results).

ROADMAP M8 · mcp/DESIGN §8.1 · §8.3 · §12 · §14.
Fail-closed: raise before returning records; do not continue remaining
store/batch work after the limit is exceeded.
"""

from __future__ import annotations

from typing import Any

import pytest

from mcp.cypher_ir.guard import OntologyView, guard
from mcp.cypher_ir.parse import parse
from mcp.engine import EngineError, ExecLimits, StoreRef, execute_cypher
from mcp.engine.query import execute_cypher_query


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


def _descriptors_two_store() -> dict[str, Any]:
    """Person on hydra; WORKS_AT+Organization on puppy → bind join boundary."""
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


def _ontology(descriptors: dict[str, Any]) -> OntologyView:
    return OntologyView.from_descriptors(descriptors)


def test_seed_duplicate_hosts_exceed_raises_no_partial() -> None:
    """Seed merge past max → intermediate_limit_exceeded; no records returned."""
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
                {"org": "C", "ext_id": "3", "_type": "Organization"},
            ]
        ],
    )
    puppy = FakeStoreClient(
        StoreRef(store_id="puppy", backend="puppy"),
        responses=[[{"org": "D", "ext_id": "4", "_type": "Organization"}]],
    )
    with pytest.raises(EngineError) as ei:
        execute_cypher(
            ir,
            descriptors=desc,
            store_clients={"hydra": hydra, "puppy": puppy},
            limits=ExecLimits(max_intermediate_rows=2),
        )
    assert ei.value.error == "intermediate_limit_exceeded"
    # Fail-closed: first store alone exceeded → second store never queried.
    assert len(hydra.calls) == 1
    assert len(puppy.calls) == 0


def test_seed_at_limit_succeeds() -> None:
    """Exactly max_intermediate_rows is allowed (초과만 reject)."""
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
        responses=[[]],  # no extra rows after dedupe path
    )
    out = execute_cypher(
        ir,
        descriptors=desc,
        store_clients={"hydra": hydra, "puppy": puppy},
        limits=ExecLimits(max_intermediate_rows=2),
    )
    assert "error" not in out
    assert len(out["records"]) == 2


def test_bind_batch_precheck_skips_remaining_batches() -> None:
    """Pre-batch estimate exceed → raise; later batches must not run."""
    desc = _descriptors_two_store()
    ir = guard(
        parse(
            "MATCH (p:Person)-[:WORKS_AT]->(o:Organization) "
            "RETURN p.name AS person, o.name AS org"
        ),
        _ontology(desc),
    )
    # Seed 2 keys (≤ max=2). Batch1 fan-out fills next_rows to 2;
    # Batch2 pre-check (2 + 1 > 2) raises without calling puppy again.
    hydra = FakeStoreClient(
        StoreRef(store_id="hydra", backend="hydra"),
        responses=[
            [
                {"person": "A", "ext_id": "1", "_type": "Person"},
                {"person": "B", "ext_id": "2", "_type": "Person"},
            ]
        ],
    )
    puppy = FakeStoreClient(
        StoreRef(store_id="puppy", backend="puppy"),
        responses=[
            [
                {"org": "X", "ext_id": "1", "_type": "Person"},
                {"org": "Y", "ext_id": "1", "_type": "Person"},
            ],
            [{"org": "Z", "ext_id": "2", "_type": "Person"}],
        ],
    )
    with pytest.raises(EngineError) as ei:
        execute_cypher(
            ir,
            descriptors=desc,
            store_clients={"puppy": puppy, "hydra": hydra},
            limits=ExecLimits(bind_batch_size=1, max_intermediate_rows=2),
        )
    assert ei.value.error == "intermediate_limit_exceeded"
    assert len(hydra.calls) == 1
    assert len(puppy.calls) == 1


def test_bind_post_join_exceed_raises_no_records() -> None:
    """Join fan-out past max → raise; execute_cypher_query never returns records."""
    desc = _descriptors_two_store()
    query = (
        "MATCH (p:Person {ext_id: $ext_id})-[:WORKS_AT]->(o:Organization) "
        "RETURN p.name AS person, o.name AS org"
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
        execute_cypher_query(
            query,
            descriptors=desc,
            store_clients={"puppy": puppy, "hydra": hydra},
            params={"ext_id": "1"},
            limits=ExecLimits(bind_batch_size=100, max_intermediate_rows=1),
        )
    assert ei.value.error == "intermediate_limit_exceeded"
