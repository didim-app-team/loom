"""Narrow lexer + recursive-descent parser → Core IR (mcp/DESIGN §2.1).

Unsupported / unconsumed input → ``UnsupportedCypher`` with
``error="unsupported_cypher"`` (no partial success).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import NoReturn

from mcp.cypher_ir.ast import (
    And,
    BoolLit,
    Compare,
    CmpOp,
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
    RelDir,
    RelPattern,
    Return,
    StringLit,
    Unwind,
    Var,
    Where,
    With,
)


class UnsupportedCypher(ValueError):
    """Parse failure or Core-IR-outside construct (explicit reject)."""

    def __init__(self, message: str, *, error: str = "unsupported_cypher") -> None:
        super().__init__(message)
        self.error = error


class _TokKind(Enum):
    IDENT = auto()
    PARAM = auto()
    STRING = auto()
    NUMBER = auto()
    KW = auto()
    # punctuation / operators
    LPAREN = auto()
    RPAREN = auto()
    LBRACK = auto()
    RBRACK = auto()
    LBRACE = auto()
    RBRACE = auto()
    COLON = auto()
    COMMA = auto()
    DOT = auto()
    PIPE = auto()
    EQ = auto()
    NEQ = auto()
    LT = auto()
    GT = auto()
    LTE = auto()
    GTE = auto()
    MINUS = auto()
    STAR = auto()  # *
    ARROW_R = auto()  # ->
    ARROW_L = auto()  # <-
    EOF = auto()


_KEYWORDS = frozenset(
    {
        "MATCH",
        "OPTIONAL",
        "WHERE",
        "WITH",
        "RETURN",
        "UNWIND",
        "AS",
        "AND",
        "OR",
        "NOT",
        "DISTINCT",
        "LIMIT",
        "TRUE",
        "FALSE",
        "NULL",
    }
)

# Words that must never be accepted as Core IR (explicit reject).
_FORBIDDEN = frozenset(
    {
        "CREATE",
        "MERGE",
        "DELETE",
        "DETACH",
        "SET",
        "REMOVE",
        "DROP",
        "FOREACH",
        "LOAD",
        "CALL",
        "USING",
        "CONSTRAINT",
        "INDEX",
        "PERIODIC",
        "ORDER",
        "BY",
        "SKIP",
        "UNION",
        "YIELD",
        "CASE",
        "WHEN",
        "THEN",
        "ELSE",
        "END",
        "ASC",
        "DESC",
        "STARTS",
        "ENDS",
        "CONTAINS",
        "IN",
        "IS",
        "XOR",
    }
)


@dataclass(frozen=True)
class _Token:
    kind: _TokKind
    value: str
    pos: int


def parse(src: str) -> Query:
    """Parse openCypher read-core into a ``Query`` IR, or raise ``UnsupportedCypher``."""
    if not isinstance(src, str) or not src.strip():
        raise UnsupportedCypher("empty cypher", error="unsupported_cypher")
    tokens = _lex(src)
    parser = _Parser(tokens)
    query = parser.parse_query()
    parser.expect_eof()
    return query


def _lex(src: str) -> list[_Token]:
    tokens: list[_Token] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "/":
            i += 2
            while i < n and src[i] not in "\n\r":
                i += 1
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "*":
            end = src.find("*/", i + 2)
            if end < 0:
                raise UnsupportedCypher("unclosed block comment", error="unsupported_cypher")
            i = end + 2
            continue
        if ch == "`":
            raise UnsupportedCypher(
                "backtick identifiers are not supported",
                error="unsupported_cypher",
            )
        start = i
        if ch == "$":
            i += 1
            if i >= n or not _is_ident_start(src[i]):
                raise UnsupportedCypher("invalid parameter name", error="unsupported_cypher")
            i += 1
            while i < n and _is_ident_cont(src[i]):
                i += 1
            tokens.append(_Token(_TokKind.PARAM, src[start + 1 : i], start))
            continue
        if ch in ("'", '"'):
            quote = ch
            i += 1
            buf: list[str] = []
            while i < n:
                c = src[i]
                if c == "\\":
                    if i + 1 >= n:
                        raise UnsupportedCypher("bad string escape", error="unsupported_cypher")
                    buf.append(src[i + 1])
                    i += 2
                    continue
                if c == quote:
                    i += 1
                    tokens.append(_Token(_TokKind.STRING, "".join(buf), start))
                    break
                buf.append(c)
                i += 1
            else:
                raise UnsupportedCypher("unclosed string", error="unsupported_cypher")
            continue
        # Numbers start with a digit only (``0.5`` ok; bare ``.5`` not — keeps ``..`` ranges).
        if ch.isdigit():
            i += 1
            while i < n and src[i].isdigit():
                i += 1
            if (
                i + 1 < n
                and src[i] == "."
                and src[i + 1].isdigit()
            ):
                i += 1
                while i < n and src[i].isdigit():
                    i += 1
            tokens.append(_Token(_TokKind.NUMBER, src[start:i], start))
            continue
        if _is_ident_start(ch):
            i += 1
            while i < n and _is_ident_cont(src[i]):
                i += 1
            raw = src[start:i]
            upper = raw.upper()
            if upper in _FORBIDDEN:
                raise UnsupportedCypher(
                    f"unsupported keyword {raw!r}",
                    error="unsupported_cypher",
                )
            if upper in _KEYWORDS:
                tokens.append(_Token(_TokKind.KW, upper, start))
            else:
                tokens.append(_Token(_TokKind.IDENT, raw, start))
            continue
        # multi-char ops
        if src.startswith("<>", i) or src.startswith("!=", i):
            tokens.append(_Token(_TokKind.NEQ, src[i : i + 2], start))
            i += 2
            continue
        if src.startswith("<=", i):
            tokens.append(_Token(_TokKind.LTE, "<=", start))
            i += 2
            continue
        if src.startswith(">=", i):
            tokens.append(_Token(_TokKind.GTE, ">=", start))
            i += 2
            continue
        if src.startswith("->", i):
            tokens.append(_Token(_TokKind.ARROW_R, "->", start))
            i += 2
            continue
        if src.startswith("<-", i):
            tokens.append(_Token(_TokKind.ARROW_L, "<-", start))
            i += 2
            continue
        single = {
            "(": _TokKind.LPAREN,
            ")": _TokKind.RPAREN,
            "[": _TokKind.LBRACK,
            "]": _TokKind.RBRACK,
            "{": _TokKind.LBRACE,
            "}": _TokKind.RBRACE,
            ":": _TokKind.COLON,
            ",": _TokKind.COMMA,
            ".": _TokKind.DOT,
            "|": _TokKind.PIPE,
            "=": _TokKind.EQ,
            "<": _TokKind.LT,
            ">": _TokKind.GT,
            "-": _TokKind.MINUS,
            "*": _TokKind.STAR,
        }
        if ch in single:
            tokens.append(_Token(single[ch], ch, start))
            i += 1
            continue
        raise UnsupportedCypher(f"unexpected character {ch!r}", error="unsupported_cypher")
    tokens.append(_Token(_TokKind.EOF, "", len(src)))
    return tokens


def _is_ident_start(ch: str) -> bool:
    return ch.isalpha() or ch == "_"


def _is_ident_cont(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


class _Parser:
    def __init__(self, tokens: list[_Token]) -> None:
        self._toks = tokens
        self._i = 0

    def _peek(self) -> _Token:
        return self._toks[self._i]

    def _advance(self) -> _Token:
        tok = self._toks[self._i]
        if tok.kind != _TokKind.EOF:
            self._i += 1
        return tok

    def _fail(self, msg: str) -> NoReturn:
        raise UnsupportedCypher(msg, error="unsupported_cypher")

    def expect_eof(self) -> None:
        if self._peek().kind != _TokKind.EOF:
            self._fail(f"trailing input near {self._peek().value!r}")

    def parse_query(self) -> Query:
        clauses: list[object] = []
        while self._peek().kind != _TokKind.EOF:
            clause = self._parse_clause()
            clauses.append(clause)
            # stop after RETURN (final)
            if isinstance(clause, Return):
                break
        if not clauses:
            self._fail("expected at least one clause")
        if not isinstance(clauses[-1], Return):
            self._fail("query must end with RETURN")
        return Query(tuple(clauses))  # type: ignore[arg-type]

    def _parse_clause(self) -> object:
        tok = self._peek()
        if tok.kind == _TokKind.KW and tok.value == "OPTIONAL":
            self._advance()
            self._expect_kw("MATCH")
            return Match(self._parse_path(), optional=True)
        if tok.kind == _TokKind.KW and tok.value == "MATCH":
            self._advance()
            return Match(self._parse_path(), optional=False)
        if tok.kind == _TokKind.KW and tok.value == "WHERE":
            self._advance()
            return Where(self._parse_or())
        if tok.kind == _TokKind.KW and tok.value == "UNWIND":
            self._advance()
            expr = self._parse_primary()
            self._expect_kw("AS")
            alias = self._expect_ident()
            return Unwind(expr, alias)
        if tok.kind == _TokKind.KW and tok.value == "WITH":
            self._advance()
            return self._parse_with()
        if tok.kind == _TokKind.KW and tok.value == "RETURN":
            self._advance()
            return self._parse_return()
        self._fail(f"unexpected token {tok.value!r}")

    def _parse_with(self) -> With:
        distinct = False
        if self._peek().kind == _TokKind.KW and self._peek().value == "DISTINCT":
            self._advance()
            distinct = True
        items = self._parse_proj_list()
        where = None
        if self._peek().kind == _TokKind.KW and self._peek().value == "WHERE":
            self._advance()
            where = self._parse_or()
        return With(items, where=where, distinct=distinct)

    def _parse_return(self) -> Return:
        distinct = False
        if self._peek().kind == _TokKind.KW and self._peek().value == "DISTINCT":
            self._advance()
            distinct = True
        items = self._parse_proj_list()
        limit = None
        if self._peek().kind == _TokKind.KW and self._peek().value == "LIMIT":
            self._advance()
            num = self._expect_number()
            if not isinstance(num, int):
                self._fail("LIMIT requires an integer")
            limit = num
        return Return(items, distinct=distinct, limit=limit)

    def _parse_proj_list(self) -> tuple[Proj, ...]:
        items = [self._parse_proj()]
        while self._peek().kind == _TokKind.COMMA:
            self._advance()
            items.append(self._parse_proj())
        return tuple(items)

    def _parse_proj(self) -> Proj:
        expr = self._parse_or()
        alias = None
        if self._peek().kind == _TokKind.KW and self._peek().value == "AS":
            self._advance()
            alias = self._expect_ident()
        return Proj(expr, alias=alias)

    # --- expressions: OR < AND < NOT < compare < primary -----------------

    def _parse_or(self):
        parts = [self._parse_and()]
        while self._peek().kind == _TokKind.KW and self._peek().value == "OR":
            self._advance()
            parts.append(self._parse_and())
        if len(parts) == 1:
            return parts[0]
        return Or(tuple(parts))

    def _parse_and(self):
        parts = [self._parse_not()]
        while self._peek().kind == _TokKind.KW and self._peek().value == "AND":
            self._advance()
            parts.append(self._parse_not())
        if len(parts) == 1:
            return parts[0]
        return And(tuple(parts))

    def _parse_not(self):
        if self._peek().kind == _TokKind.KW and self._peek().value == "NOT":
            self._advance()
            # allow NOT (expr) or NOT compare
            if self._peek().kind == _TokKind.LPAREN:
                self._advance()
                inner = self._parse_or()
                self._expect(_TokKind.RPAREN)
                return Not(inner)
            return Not(self._parse_compare())
        return self._parse_compare()

    def _parse_compare(self):
        left = self._parse_primary()
        op = self._cmp_op()
        if op is None:
            return left
        right = self._parse_primary()
        return Compare(left, op, right)

    def _cmp_op(self) -> CmpOp | None:
        kind = self._peek().kind
        mapping: dict[_TokKind, CmpOp] = {
            _TokKind.EQ: "=",
            _TokKind.NEQ: "<>",
            _TokKind.LT: "<",
            _TokKind.GT: ">",
            _TokKind.LTE: "<=",
            _TokKind.GTE: ">=",
        }
        if kind in mapping:
            self._advance()
            return mapping[kind]
        return None

    def _parse_primary(self):
        tok = self._peek()
        if tok.kind == _TokKind.PARAM:
            self._advance()
            return Param(tok.value)
        if tok.kind == _TokKind.STRING:
            self._advance()
            return StringLit(tok.value)
        if tok.kind == _TokKind.NUMBER:
            self._advance()
            return NumberLit(int(tok.value) if "." not in tok.value else float(tok.value))
        if tok.kind == _TokKind.KW and tok.value == "TRUE":
            self._advance()
            return BoolLit(True)
        if tok.kind == _TokKind.KW and tok.value == "FALSE":
            self._advance()
            return BoolLit(False)
        if tok.kind == _TokKind.KW and tok.value == "NULL":
            self._advance()
            return NullLit()
        if tok.kind == _TokKind.LPAREN:
            self._advance()
            inner = self._parse_or()
            self._expect(_TokKind.RPAREN)
            return inner
        if tok.kind == _TokKind.IDENT:
            name = self._advance().value
            if self._peek().kind == _TokKind.DOT:
                self._advance()
                prop = self._expect_ident()
                return Prop(name, prop)
            if self._peek().kind == _TokKind.LPAREN:
                # function call — not in Core IR
                self._fail(f"unsupported function call {name!r}")
            return Var(name)
        self._fail(f"expected expression, got {tok.value!r}")

    # --- patterns --------------------------------------------------------

    def _parse_path(self) -> PathPattern:
        start = self._parse_node()
        hops: list[tuple[RelPattern, NodePattern]] = []
        while self._is_rel_start():
            rel = self._parse_rel()
            node = self._parse_node()
            hops.append((rel, node))
        return PathPattern(start, tuple(hops))

    def _is_rel_start(self) -> bool:
        kind = self._peek().kind
        return kind in (_TokKind.MINUS, _TokKind.ARROW_L)

    def _parse_node(self) -> NodePattern:
        self._expect(_TokKind.LPAREN)
        variable: str | None = None
        if self._peek().kind == _TokKind.IDENT:
            variable = self._advance().value
        labels: list[str] = []
        while self._peek().kind == _TokKind.COLON:
            self._advance()
            labels.append(self._expect_label_or_type())
        properties: tuple[tuple[str, object], ...] = ()
        if self._peek().kind == _TokKind.LBRACE:
            properties = self._parse_props()
        self._expect(_TokKind.RPAREN)
        return NodePattern(
            variable=variable,
            labels=tuple(labels),
            properties=properties,  # type: ignore[arg-type]
        )

    def _parse_rel(self) -> RelPattern:
        direction: RelDir
        if self._peek().kind == _TokKind.ARROW_L:
            self._advance()
            self._expect(_TokKind.LBRACK)
            direction = "in"
            body = self._parse_rel_body()
            self._expect(_TokKind.RBRACK)
            self._expect(_TokKind.MINUS)
            return RelPattern(
                variable=body[0],
                types=body[1],
                direction=direction,
                properties=body[2],
                var_length=body[3],
            )
        # out or both: start with -
        self._expect(_TokKind.MINUS)
        if self._peek().kind != _TokKind.LBRACK:
            # shorthand --( or -->( without bracket — reject
            self._fail("untyped relationship shorthand is not supported")
        self._advance()  # [
        body = self._parse_rel_body()
        self._expect(_TokKind.RBRACK)
        if self._peek().kind == _TokKind.ARROW_R:
            self._advance()
            direction = "out"
        elif self._peek().kind == _TokKind.MINUS:
            self._advance()
            direction = "both"
        else:
            self._fail("expected -> or - after relationship")
        return RelPattern(
            variable=body[0],
            types=body[1],
            direction=direction,
            properties=body[2],
            var_length=body[3],
        )

    def _parse_rel_body(
        self,
    ) -> tuple[
        str | None,
        tuple[str, ...],
        tuple[tuple[str, object], ...],
        tuple[int | None, int | None] | None,
    ]:
        variable: str | None = None
        if self._peek().kind == _TokKind.IDENT:
            variable = self._advance().value
        types: list[str] = []
        if self._peek().kind == _TokKind.COLON:
            self._advance()
            types.append(self._expect_label_or_type())
            while self._peek().kind == _TokKind.PIPE:
                self._advance()
                types.append(self._expect_label_or_type())
        var_length = self._parse_var_length_opt()
        if var_length is not None and not types:
            self._fail("untyped variable-length relationships are not supported")
        properties: tuple[tuple[str, object], ...] = ()
        if self._peek().kind == _TokKind.LBRACE:
            properties = self._parse_props()
        return variable, tuple(types), properties, var_length

    def _parse_var_length_opt(self) -> tuple[int | None, int | None] | None:
        """Parse ``*`` / ``*N`` / ``*a..b`` (open sides allowed)."""
        if self._peek().kind != _TokKind.STAR:
            return None
        self._advance()
        # bare *
        if self._peek().kind not in (_TokKind.NUMBER, _TokKind.DOT):
            return (None, None)
        lo: int | None = None
        if self._peek().kind == _TokKind.NUMBER:
            lo = int(self._advance().value)
        if self._peek().kind == _TokKind.DOT:
            self._advance()
            if self._peek().kind != _TokKind.DOT:
                self._fail("expected .. in variable-length range")
            self._advance()
            hi: int | None = None
            if self._peek().kind == _TokKind.NUMBER:
                hi = int(self._advance().value)
            return (lo, hi)
        # exact *N
        if lo is None:
            self._fail("invalid variable-length quantifier")
        return (lo, lo)

    def _parse_props(self) -> tuple[tuple[str, object], ...]:
        self._expect(_TokKind.LBRACE)
        items: list[tuple[str, object]] = []
        if self._peek().kind != _TokKind.RBRACE:
            while True:
                key = self._expect_ident()
                self._expect(_TokKind.COLON)
                val = self._parse_primary()
                items.append((key, val))
                if self._peek().kind == _TokKind.COMMA:
                    self._advance()
                    continue
                break
        self._expect(_TokKind.RBRACE)
        return tuple(items)

    def _expect_label_or_type(self) -> str:
        tok = self._peek()
        if tok.kind == _TokKind.IDENT:
            return self._advance().value
        # keywords as labels? reject for safety
        self._fail(f"expected label/type name, got {tok.value!r}")

    def _expect_ident(self) -> str:
        tok = self._peek()
        if tok.kind == _TokKind.IDENT:
            return self._advance().value
        self._fail(f"expected identifier, got {tok.value!r}")

    def _expect_number(self) -> int | float:
        tok = self._peek()
        if tok.kind != _TokKind.NUMBER:
            self._fail(f"expected number, got {tok.value!r}")
        self._advance()
        return int(tok.value) if "." not in tok.value else float(tok.value)

    def _expect_kw(self, value: str) -> None:
        tok = self._peek()
        if tok.kind == _TokKind.KW and tok.value == value:
            self._advance()
            return
        self._fail(f"expected {value}, got {tok.value!r}")

    def _expect(self, kind: _TokKind) -> _Token:
        tok = self._peek()
        if tok.kind != kind:
            self._fail(f"expected {kind.name}, got {tok.value!r}")
        return self._advance()
