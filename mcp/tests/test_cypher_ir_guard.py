"""Core IR visitor guard (ROADMAP M8 · mcp/DESIGN §2.1 / §5 / §14)."""

from __future__ import annotations

import pytest

from mcp.cypher_ir.ast import (
    Compare,
    Match,
    NodePattern,
    Param,
    PathPattern,
    Proj,
    Prop,
    Query,
    RelPattern,
    Return,
    Var,
    Where,
)
from mcp.cypher_ir.guard import (
    DEFAULT_LIMIT,
    MAX_DEPTH,
    MAX_LIMIT,
    GuardReject,
    OntologyView,
    guard,
)
from mcp.cypher_ir.parse import parse


def _demo_ontology() -> OntologyView:
    return OntologyView(
        tenant_id="demo",
        ontology_version="0.1.0",
        allowed_entity_types=("Person", "Organization"),
        allowed_relationship_types=("WORKS_AT",),
        entity_properties={
            "Person": frozenset({"ext_id", "name"}),
            "Organization": frozenset({"ext_id", "name"}),
        },
        relationship_properties={"WORKS_AT": frozenset()},
    )


def test_guard_ok_injects_default_limit() -> None:
    ir = parse("MATCH (n:Person) RETURN n")
    out = guard(ir, _demo_ontology())
    ret = out.clauses[-1]
    assert isinstance(ret, Return)
    assert ret.limit == DEFAULT_LIMIT
    assert out.to_cypher() == f"MATCH (n:Person) RETURN n LIMIT {DEFAULT_LIMIT}"


def test_guard_caps_limit_above_max() -> None:
    ir = parse("MATCH (n:Person) RETURN n LIMIT 200")
    out = guard(ir, _demo_ontology())
    ret = out.clauses[-1]
    assert isinstance(ret, Return)
    assert ret.limit == MAX_LIMIT


def test_guard_limit_arg_caps_further() -> None:
    ir = parse("MATCH (n:Person) RETURN n LIMIT 80")
    out = guard(ir, _demo_ontology(), limit=10)
    ret = out.clauses[-1]
    assert isinstance(ret, Return)
    assert ret.limit == 10


def test_guard_rejects_disallowed_label() -> None:
    ir = parse("MATCH (x:Company) RETURN x")
    with pytest.raises(GuardReject) as ei:
        guard(ir, _demo_ontology())
    assert ei.value.error == "ontology_guard_rejected"
    assert "Company" in str(ei.value)
    assert ei.value.allowed_entity_types == ("Person", "Organization")


def test_guard_rejects_disallowed_relationship() -> None:
    ir = parse("MATCH (p:Person)-[:OWNS]->(o:Organization) RETURN p, o")
    with pytest.raises(GuardReject) as ei:
        guard(ir, _demo_ontology())
    assert ei.value.error == "ontology_guard_rejected"
    assert "OWNS" in str(ei.value)


def test_guard_rejects_disallowed_property() -> None:
    ir = parse("MATCH (n:Person {secret: $s}) RETURN n")
    with pytest.raises(GuardReject) as ei:
        guard(ir, _demo_ontology())
    assert ei.value.error == "ontology_guard_rejected"
    assert "secret" in str(ei.value)


def test_guard_allows_infra_props_and_ontology_props() -> None:
    ir = parse(
        "MATCH (n:Organization {tenant_id: $tenant_id, ext_id: $ext_id}) RETURN n"
    )
    out = guard(ir, _demo_ontology())
    assert isinstance(out.clauses[-1], Return)
    assert out.clauses[-1].limit == DEFAULT_LIMIT


def test_guard_rejects_prop_ref_outside_ontology() -> None:
    ir = parse("MATCH (n:Person) WHERE n.active = true RETURN n")
    with pytest.raises(GuardReject) as ei:
        guard(ir, _demo_ontology())
    assert ei.value.error == "ontology_guard_rejected"
    assert "active" in str(ei.value)


def test_guard_rejects_unlabeled_node() -> None:
    ir = Query(
        (
            Match(PathPattern(start=NodePattern(variable="n"))),
            Return((Proj(Var("n")),)),
        )
    )
    with pytest.raises(GuardReject) as ei:
        guard(ir, _demo_ontology())
    assert ei.value.error == "unguarded_raw_rejected"


def test_guard_rejects_untyped_relationship() -> None:
    ir = Query(
        (
            Match(
                PathPattern(
                    start=NodePattern(variable="a", labels=("Person",)),
                    hops=(
                        (
                            RelPattern(direction="out"),
                            NodePattern(variable="b", labels=("Organization",)),
                        ),
                    ),
                )
            ),
            Return((Proj(Var("a")),)),
        )
    )
    with pytest.raises(GuardReject) as ei:
        guard(ir, _demo_ontology())
    assert ei.value.error == "unguarded_raw_rejected"


def test_guard_rejects_reserved_user_params() -> None:
    """``$store_id`` in IR is fine for inject; user params dict is reserved."""
    ir = parse("MATCH (n:Organization {ext_id: $eid}) RETURN n")
    with pytest.raises(GuardReject) as ei:
        guard(ir, _demo_ontology(), params={"store_id": "x"})
    assert ei.value.error == "reserved_param"
    for bad in ("bindings", "tenant_id"):
        with pytest.raises(GuardReject) as ei2:
            guard(ir, _demo_ontology(), params={bad: 1})
        assert ei2.value.error == "reserved_param"


def test_guard_caps_variable_depth_range() -> None:
    ir = parse(
        "MATCH (p:Person)-[:WORKS_AT*1..9]->(o:Organization) RETURN p, o"
    )
    out = guard(ir, _demo_ontology())
    match = out.clauses[0]
    assert isinstance(match, Match)
    rel = match.pattern.hops[0][0]
    assert rel.var_length == (1, MAX_DEPTH)
    assert f"*1..{MAX_DEPTH}" in out.to_cypher()


def test_guard_caps_bare_star_to_range() -> None:
    ir = parse("MATCH (p:Person)-[:WORKS_AT*]->(o:Organization) RETURN p, o")
    out = guard(ir, _demo_ontology())
    rel = out.clauses[0].pattern.hops[0][0]  # type: ignore[index]
    assert rel.var_length == (1, MAX_DEPTH)


def test_guard_from_descriptors() -> None:
    descriptors = {
        "tenant_id": "demo",
        "ontology_version": "0.1.0",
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
            }
        },
    }
    view = OntologyView.from_descriptors(descriptors)
    out = guard(parse("MATCH (n:Person) RETURN n.name AS name"), view)
    assert out.clauses[-1].limit == DEFAULT_LIMIT  # type: ignore[union-attr]


def test_write_rejected_before_guard_via_parse() -> None:
    """쓰기/CALL은 Core IR 밖 — parse가 명시적 reject (DESIGN §5.1 / §14.1#7)."""
    from mcp.cypher_ir.parse import UnsupportedCypher

    for src in (
        "CREATE (n:Person) RETURN n",
        "CALL db.labels() YIELD label RETURN label",
    ):
        with pytest.raises(UnsupportedCypher) as ei:
            parse(src)
        assert ei.value.error == "unsupported_cypher"
        # visitor never sees write nodes
        with pytest.raises(UnsupportedCypher):
            guard(parse(src), _demo_ontology())
