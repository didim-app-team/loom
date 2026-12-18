"""Core IR parser fixtures (ROADMAP M8 · mcp/DESIGN §2.1 / §14.1)."""

from __future__ import annotations

import pytest

from mcp.cypher_ir.ast import (
    Match,
    Param,
    Query,
    Return,
    Where,
)
from mcp.cypher_ir.parse import UnsupportedCypher, parse


def test_fixture_1_match_return_round_trip() -> None:
    src = "MATCH (n:Organization) RETURN n"
    ir = parse(src)
    assert isinstance(ir, Query)
    assert ir.to_cypher() == src
    assert len(ir.clauses) == 2
    match, ret = ir.clauses
    assert isinstance(match, Match) and not match.optional
    assert isinstance(ret, Return) and ret.limit is None


def test_fixture_2_optional_match_preserved() -> None:
    src = "OPTIONAL MATCH (n:Person {ext_id: $eid}) WHERE n.active = true RETURN n.name AS name"
    ir = parse(src)
    assert isinstance(ir.clauses[0], Match)
    assert ir.clauses[0].optional is True
    assert ir.to_cypher() == src


def test_fixture_3_composite_id_keys_property_order() -> None:
    """Property map order is BindingTuple order — must not be reordered."""
    src = (
        "MATCH (n:Organization {tenant_id: $tenant_id, ext_id: $ext_id}) "
        "RETURN n"
    )
    ir = parse(src)
    match = ir.clauses[0]
    assert isinstance(match, Match)
    props = match.pattern.start.properties
    assert [k for k, _ in props] == ["tenant_id", "ext_id"]
    assert props[0][1] == Param("tenant_id")
    assert props[1][1] == Param("ext_id")
    assert ir.to_cypher() == src


def test_fixture_4_limit_absent_leaves_none() -> None:
    """Guard injects DEFAULT_LIMIT later; parser must leave limit unset."""
    ir = parse("MATCH (n:Person) RETURN n")
    ret = ir.clauses[-1]
    assert isinstance(ret, Return)
    assert ret.limit is None


def test_fixture_5_limit_parsed_verbatim() -> None:
    """Cap/reject of LIMIT > MAX_LIMIT is guard; parser preserves the value."""
    ir = parse("MATCH (n:Person) RETURN n LIMIT 200")
    ret = ir.clauses[-1]
    assert isinstance(ret, Return)
    assert ret.limit == 200
    assert ir.to_cypher() == "MATCH (n:Person) RETURN n LIMIT 200"


def test_fixture_6_reserved_param_names_parse_as_param() -> None:
    """``store_id`` / ``bindings`` reserved check is guard; parse keeps Param."""
    ir = parse(
        "MATCH (n:Organization {ext_id: $store_id}) RETURN n"
    )
    match = ir.clauses[0]
    assert isinstance(match, Match)
    assert match.pattern.start.properties == (("ext_id", Param("store_id")),)


def test_fixture_7_write_and_call_rejected() -> None:
    for src in (
        "CREATE (n:Person) RETURN n",
        "MATCH (n:Person) SET n.x = 1 RETURN n",
        "CALL db.labels() YIELD label RETURN label",
        "MERGE (n:Person {ext_id: $id}) RETURN n",
        "MATCH (n:Person) DELETE n",
    ):
        with pytest.raises(UnsupportedCypher) as ei:
            parse(src)
        assert ei.value.error == "unsupported_cypher"


def test_fixture_8_core_outside_rejected_no_partial() -> None:
    for src in (
        "MATCH (n:Person) RETURN n ORDER BY n.name",
        "MATCH (n:Person) RETURN n UNION MATCH (m:Org) RETURN m",
        "MATCH (n:Person)-[*]->(m) RETURN n",
        "MATCH (n:`Backtick`) RETURN n",
        "MATCH (n:Person) RETURN count(n)",
        "MATCH (a)-->(b) RETURN a",
        "MATCH (n:Person) RETURN n SKIP 1",
        "FOREACH (x IN [] | CREATE (n))",
    ):
        with pytest.raises(UnsupportedCypher) as ei:
            parse(src)
        assert ei.value.error == "unsupported_cypher"


def test_path_with_rel_round_trip() -> None:
    src = "MATCH (p:Person)-[r:WORKS_AT]->(o:Organization) RETURN p, o AS org"
    ir = parse(src)
    assert ir.to_cypher() == src
    match = ir.clauses[0]
    assert isinstance(match, Match)
    assert len(match.pattern.hops) == 1
    rel, node = match.pattern.hops[0]
    assert rel.direction == "out"
    assert rel.types == ("WORKS_AT",)
    assert node.labels == ("Organization",)


def test_rel_inbound_and_both_and_union() -> None:
    assert (
        parse("MATCH (a)<-[:OWNS]-(b) RETURN a, b").to_cypher()
        == "MATCH (a)<-[:OWNS]-(b) RETURN a, b"
    )
    assert (
        parse("MATCH (a)-[:A|B]-(b) RETURN a").to_cypher()
        == "MATCH (a)-[:A|B]-(b) RETURN a"
    )


def test_with_where_and_unwind() -> None:
    src = (
        "UNWIND $bindings AS b "
        "MATCH (n:Organization {ext_id: b.ext_id}) "
        "WITH n WHERE n.x <> null "
        "RETURN DISTINCT n AS org LIMIT 50"
    )
    ir = parse(src)
    assert ir.to_cypher() == src


def test_empty_and_whitespace_rejected() -> None:
    for src in ("", "   ", "\n"):
        with pytest.raises(UnsupportedCypher) as ei:
            parse(src)
        assert ei.value.error == "unsupported_cypher"


def test_trailing_junk_rejected() -> None:
    with pytest.raises(UnsupportedCypher) as ei:
        parse("MATCH (n:Person) RETURN n EXTRA")
    assert ei.value.error == "unsupported_cypher"


def test_compare_ops_and_logic() -> None:
    src = (
        "MATCH (n:Person) "
        "WHERE n.score > 0 AND NOT (n.name = 'x') OR n.flag = true "
        "RETURN n"
    )
    ir = parse(src)
    assert isinstance(ir.clauses[1], Where)
    assert ir.to_cypher() == src
