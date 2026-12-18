"""Core IR schema + to_cypher() (ROADMAP M8 · mcp/DESIGN §2.1 / §2.2)."""

from __future__ import annotations

from mcp.cypher_ir.ast import (
    And,
    BoolLit,
    Compare,
    Match,
    NodePattern,
    Not,
    NullLit,
    NumberLit,
    Or,
    Param,
    PathPattern,
    Proj,
    Prop,
    Query,
    RelPattern,
    Return,
    StringLit,
    Unwind,
    Var,
    Where,
    With,
)


def test_param_and_literals_to_cypher() -> None:
    assert Param("store_id").to_cypher() == "$store_id"
    assert StringLit("acme").to_cypher() == "'acme'"
    assert StringLit("a'b\\c").to_cypher() == "'a\\'b\\\\c'"
    assert NumberLit(42).to_cypher() == "42"
    assert NumberLit(3.5).to_cypher() == "3.5"
    assert BoolLit(True).to_cypher() == "true"
    assert BoolLit(False).to_cypher() == "false"
    assert NullLit().to_cypher() == "null"


def test_compare_and_logic_to_cypher() -> None:
    eq = Compare(Prop("n", "ext_id"), "=", Param("id"))
    assert eq.to_cypher() == "n.ext_id = $id"

    conj = And(
        (
            Compare(Prop("n", "name"), "=", StringLit("x")),
            Compare(Prop("n", "score"), ">", NumberLit(0)),
        )
    )
    assert conj.to_cypher() == "n.name = 'x' AND n.score > 0"

    disj = Or((eq, Compare(Var("flag"), "=", BoolLit(True))))
    assert disj.to_cypher() == "n.ext_id = $id OR flag = true"

    assert Not(eq).to_cypher() == "NOT (n.ext_id = $id)"


def test_match_return_round_trip() -> None:
    path = PathPattern(
        start=NodePattern(variable="n", labels=("Organization",)),
    )
    q = Query(
        (
            Match(path),
            Return((Proj(Var("n")),)),
        )
    )
    assert q.to_cypher() == "MATCH (n:Organization) RETURN n"


def test_optional_match_with_where() -> None:
    path = PathPattern(
        start=NodePattern(
            variable="n",
            labels=("Person",),
            properties=(("ext_id", Param("eid")),),
        ),
    )
    q = Query(
        (
            Match(path, optional=True),
            Where(Compare(Prop("n", "active"), "=", BoolLit(True))),
            Return((Proj(Prop("n", "name"), alias="name"),)),
        )
    )
    assert (
        q.to_cypher()
        == "OPTIONAL MATCH (n:Person {ext_id: $eid}) "
        "WHERE n.active = true RETURN n.name AS name"
    )


def test_path_with_relationship() -> None:
    path = PathPattern(
        start=NodePattern(variable="p", labels=("Person",)),
        hops=(
            (
                RelPattern(variable="r", types=("WORKS_AT",), direction="out"),
                NodePattern(variable="o", labels=("Organization",)),
            ),
        ),
    )
    q = Query(
        (
            Match(path),
            Return((Proj(Var("p")), Proj(Var("o"), alias="org"))),
        )
    )
    assert (
        q.to_cypher()
        == "MATCH (p:Person)-[r:WORKS_AT]->(o:Organization) RETURN p, o AS org"
    )


def test_rel_direction_and_type_union() -> None:
    inbound = RelPattern(types=("OWNS",), direction="in")
    both = RelPattern(types=("A", "B"), direction="both")
    assert (
        PathPattern(
            NodePattern(variable="a"),
            hops=((inbound, NodePattern(variable="b")),),
        ).to_cypher()
        == "(a)<-[:OWNS]-(b)"
    )
    assert (
        PathPattern(
            NodePattern(variable="a"),
            hops=((both, NodePattern(variable="b")),),
        ).to_cypher()
        == "(a)-[:A|B]-(b)"
    )


def test_with_and_unwind_minimal() -> None:
    q = Query(
        (
            Unwind(Param("bindings"), alias="b"),
            Match(
                PathPattern(
                    start=NodePattern(
                        variable="n",
                        labels=("Organization",),
                        properties=(("ext_id", Prop("b", "ext_id")),),
                    ),
                )
            ),
            With((Proj(Var("n")),), where=Compare(Prop("n", "x"), "<>", NullLit())),
            Return((Proj(Var("n"), alias="org"),), distinct=True, limit=50),
        )
    )
    assert (
        q.to_cypher()
        == "UNWIND $bindings AS b "
        "MATCH (n:Organization {ext_id: b.ext_id}) "
        "WITH n WHERE n.x <> null "
        "RETURN DISTINCT n AS org LIMIT 50"
    )


def test_every_exported_node_has_to_cypher() -> None:
    nodes = [
        Param("p"),
        StringLit("s"),
        NumberLit(1),
        BoolLit(True),
        NullLit(),
        Var("n"),
        Prop("n", "k"),
        Compare(Var("a"), "=", Var("b")),
        And((BoolLit(True), BoolLit(False))),
        Or((BoolLit(True),)),
        Not(BoolLit(False)),
        NodePattern(variable="n", labels=("L",)),
        RelPattern(types=("T",)),
        PathPattern(NodePattern(variable="n")),
        Match(PathPattern(NodePattern(variable="n"))),
        Where(BoolLit(True)),
        Unwind(Param("xs"), "x"),
        Proj(Var("n"), "alias"),
        With((Proj(Var("n")),)),
        Return((Proj(Var("n")),)),
        Query((Return((Proj(Var("n")),)),)),
    ]
    for node in nodes:
        out = node.to_cypher()
        assert isinstance(out, str) and out
