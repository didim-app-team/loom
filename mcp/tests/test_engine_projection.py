"""mcp/engine — BindingRow.props preserve + Plan.output_slots → RETURN records.

ROADMAP M8 · mcp/DESIGN §6 투영 계약 · §8.3 project.
"""

from __future__ import annotations

from typing import Any

from mcp.cypher_ir.guard import OntologyView, guard
from mcp.cypher_ir.parse import parse
from mcp.engine import BindingRow, StoreRef, execute_cypher, plan_cypher, project_rows
from mcp.engine.types import OutputSlot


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


def test_output_slots_follow_return_aliases() -> None:
    desc = _descriptors_two_store()
    ir = guard(
        parse(
            "MATCH (p:Person)-[:WORKS_AT]->(o:Organization) "
            "RETURN p.name AS person, o.name AS org"
        ),
        _ontology(desc),
    )
    plan = plan_cypher(ir, desc)
    assert [(s.alias, s.source) for s in plan.output_slots] == [
        ("person", "person"),
        ("org", "org"),
    ]


def test_output_slots_unaliased_props_are_unique() -> None:
    """Bare ``p.name, o.name`` must not collapse both slots to ``name``."""
    desc = _descriptors_two_store()
    ir = guard(
        parse(
            "MATCH (p:Person)-[:WORKS_AT]->(o:Organization) RETURN p.name, o.name"
        ),
        _ontology(desc),
    )
    plan = plan_cypher(ir, desc)
    aliases = [s.alias for s in plan.output_slots]
    assert len(aliases) == 2
    assert len(set(aliases)) == 2
    # Fragment IR must emit those aliases so props keys match slots.
    frag0_cypher = plan.fragments[0].to_cypher()
    frag1_cypher = plan.fragments[1].to_cypher()
    for alias in aliases:
        assert f"AS {alias}" in frag0_cypher or f"AS {alias}" in frag1_cypher


def test_fragment_includes_return_vars_as_props_aliases() -> None:
    desc = _descriptors_two_store()
    ir = guard(
        parse("MATCH (p:Person)-[:WORKS_AT]->(o:Organization) RETURN p, o"),
        _ontology(desc),
    )
    plan = plan_cypher(ir, desc)
    assert [s.alias for s in plan.output_slots] == ["p", "o"]
    assert "AS p" in plan.fragments[0].to_cypher()
    assert "AS o" in plan.fragments[1].to_cypher()


def test_project_missing_slot_is_null() -> None:
    rows = [
        BindingRow(
            type="Person",
            keys=("1",),
            props={"person": "Ada"},  # org absent
        )
    ]
    records = project_rows(
        rows,
        (
            OutputSlot(alias="person", source="person"),
            OutputSlot(alias="org", source="org"),
        ),
    )
    assert records == [{"person": "Ada", "org": None}]


def test_project_emits_only_output_slot_keys() -> None:
    rows = [
        BindingRow(
            type="Person",
            keys=("1",),
            props={"person": "Ada", "ext_id": "1", "noise": True},
        )
    ]
    records = project_rows(
        rows,
        (OutputSlot(alias="person", source="person"),),
    )
    assert records == [{"person": "Ada"}]


def test_execute_preserves_frag0_props_across_bind_join() -> None:
    """DESIGN §6: Frag0 aliases stay in BindingRow.props after join.

    Puppy fragment returns only ``org`` — person must still come from hydra.
    """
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
        # No person — join must keep Frag0 props.
        responses=[[{"org": "Acme", "ext_id": "001"}]],
    )
    out = execute_cypher(
        ir,
        descriptors=desc,
        store_clients={"puppy": puppy, "hydra": hydra},
        params={"ext_id": "001"},
    )
    assert out["records"] == [{"person": "Ada", "org": "Acme"}]


def test_execute_null_when_no_fragment_produced_alias() -> None:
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
        responses=[[{"ext_id": "001"}]],  # org missing → null
    )
    out = execute_cypher(
        ir,
        descriptors=desc,
        store_clients={"puppy": puppy, "hydra": hydra},
        params={"ext_id": "001"},
    )
    assert out["records"] == [{"person": "Ada", "org": None}]
