"""Core IR nodes + ``to_cypher()`` (mcp/DESIGN §2.1 · §2.2).

Covers openCypher read-core used by the M8 engine: MATCH / OPTIONAL MATCH,
WHERE, WITH, RETURN, minimal UNWIND, comparison/logic, ``$param`` / literals.
Parser / guard / planner live in sibling modules — this file is schema + unparse only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable


@runtime_checkable
class CypherNode(Protocol):
    def to_cypher(self) -> str: ...


CmpOp = Literal["=", "<>", "<", ">", "<=", ">="]
RelDir = Literal["out", "in", "both"]


def _join_props(properties: tuple[tuple[str, CypherNode], ...]) -> str:
    if not properties:
        return ""
    inner = ", ".join(f"{k}: {v.to_cypher()}" for k, v in properties)
    return f" {{{inner}}}"


def _labels(labels: tuple[str, ...]) -> str:
    return "".join(f":{lab}" for lab in labels)


# --- atoms -----------------------------------------------------------------


@dataclass(frozen=True)
class Param:
    name: str

    def to_cypher(self) -> str:
        return f"${self.name}"


@dataclass(frozen=True)
class StringLit:
    value: str

    def to_cypher(self) -> str:
        escaped = self.value.replace("\\", "\\\\").replace("'", "\\'")
        return f"'{escaped}'"


@dataclass(frozen=True)
class NumberLit:
    value: int | float

    def to_cypher(self) -> str:
        return str(self.value)


@dataclass(frozen=True)
class BoolLit:
    value: bool

    def to_cypher(self) -> str:
        return "true" if self.value else "false"


@dataclass(frozen=True)
class NullLit:
    def to_cypher(self) -> str:
        return "null"


@dataclass(frozen=True)
class Var:
    name: str

    def to_cypher(self) -> str:
        return self.name


@dataclass(frozen=True)
class Prop:
    subject: str
    name: str

    def to_cypher(self) -> str:
        return f"{self.subject}.{self.name}"


# --- expressions -----------------------------------------------------------


@dataclass(frozen=True)
class Compare:
    left: CypherNode
    op: CmpOp
    right: CypherNode

    def to_cypher(self) -> str:
        return f"{self.left.to_cypher()} {self.op} {self.right.to_cypher()}"


@dataclass(frozen=True)
class And:
    parts: tuple[CypherNode, ...]

    def to_cypher(self) -> str:
        if not self.parts:
            raise ValueError("And requires at least one part")
        return " AND ".join(p.to_cypher() for p in self.parts)


@dataclass(frozen=True)
class Or:
    parts: tuple[CypherNode, ...]

    def to_cypher(self) -> str:
        if not self.parts:
            raise ValueError("Or requires at least one part")
        return " OR ".join(p.to_cypher() for p in self.parts)


@dataclass(frozen=True)
class Not:
    expr: CypherNode

    def to_cypher(self) -> str:
        return f"NOT ({self.expr.to_cypher()})"


# --- patterns --------------------------------------------------------------


@dataclass(frozen=True)
class NodePattern:
    variable: str | None = None
    labels: tuple[str, ...] = ()
    properties: tuple[tuple[str, CypherNode], ...] = ()

    def to_cypher(self) -> str:
        var = self.variable or ""
        return f"({var}{_labels(self.labels)}{_join_props(self.properties)})"


def _var_length_suffix(var_length: tuple[int | None, int | None] | None) -> str:
    """Encode Cypher ``*`` / ``*N`` / ``*a..b`` (``None`` sides = open)."""
    if var_length is None:
        return ""
    lo, hi = var_length
    if lo is None and hi is None:
        return "*"
    if lo is not None and lo == hi:
        return f"*{lo}"
    lo_s = "" if lo is None else str(lo)
    hi_s = "" if hi is None else str(hi)
    return f"*{lo_s}..{hi_s}"


@dataclass(frozen=True)
class RelPattern:
    variable: str | None = None
    types: tuple[str, ...] = ()
    direction: RelDir = "out"
    properties: tuple[tuple[str, CypherNode], ...] = ()
    # None = no *; (None, None) = bare *; (n, n) = *n; (lo, hi) = *lo..hi
    var_length: tuple[int | None, int | None] | None = None

    def to_cypher(self) -> str:
        var = self.variable or ""
        types = f":{'|'.join(self.types)}" if self.types else ""
        star = _var_length_suffix(self.var_length)
        body = f"[{var}{types}{star}{_join_props(self.properties)}]"
        if self.direction == "out":
            return f"-{body}->"
        if self.direction == "in":
            return f"<-{body}-"
        return f"-{body}-"


@dataclass(frozen=True)
class PathPattern:
    start: NodePattern
    hops: tuple[tuple[RelPattern, NodePattern], ...] = ()

    def to_cypher(self) -> str:
        parts = [self.start.to_cypher()]
        for rel, node in self.hops:
            parts.append(rel.to_cypher())
            parts.append(node.to_cypher())
        return "".join(parts)


# --- clauses ---------------------------------------------------------------


@dataclass(frozen=True)
class Match:
    pattern: PathPattern
    optional: bool = False

    def to_cypher(self) -> str:
        kw = "OPTIONAL MATCH" if self.optional else "MATCH"
        return f"{kw} {self.pattern.to_cypher()}"


@dataclass(frozen=True)
class Where:
    expr: CypherNode

    def to_cypher(self) -> str:
        return f"WHERE {self.expr.to_cypher()}"


@dataclass(frozen=True)
class Unwind:
    expr: CypherNode
    alias: str

    def to_cypher(self) -> str:
        return f"UNWIND {self.expr.to_cypher()} AS {self.alias}"


@dataclass(frozen=True)
class Proj:
    expr: CypherNode
    alias: str | None = None

    def to_cypher(self) -> str:
        body = self.expr.to_cypher()
        if self.alias is None:
            return body
        return f"{body} AS {self.alias}"


@dataclass(frozen=True)
class With:
    items: tuple[Proj, ...]
    where: CypherNode | None = None
    distinct: bool = False

    def to_cypher(self) -> str:
        if not self.items:
            raise ValueError("With requires at least one projection item")
        dist = "DISTINCT " if self.distinct else ""
        body = f"WITH {dist}{', '.join(i.to_cypher() for i in self.items)}"
        if self.where is not None:
            body = f"{body} WHERE {self.where.to_cypher()}"
        return body


@dataclass(frozen=True)
class Return:
    items: tuple[Proj, ...]
    distinct: bool = False
    limit: int | None = None

    def to_cypher(self) -> str:
        if not self.items:
            raise ValueError("Return requires at least one projection item")
        dist = "DISTINCT " if self.distinct else ""
        body = f"RETURN {dist}{', '.join(i.to_cypher() for i in self.items)}"
        if self.limit is not None:
            body = f"{body} LIMIT {self.limit}"
        return body


@dataclass(frozen=True)
class Query:
    clauses: tuple[CypherNode, ...]

    def to_cypher(self) -> str:
        if not self.clauses:
            raise ValueError("Query requires at least one clause")
        return " ".join(c.to_cypher() for c in self.clauses)
