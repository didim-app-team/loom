"""Guarded ``run_cypher`` — read-only ontology Cypher (ARCHITECTURE §6.2–6.3)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Protocol

from mcp.instance import McpInstance

DEFAULT_LIMIT = 50
MAX_LIMIT = 100
MAX_DEPTH = 3

_FORBIDDEN_CLAUSE = re.compile(
    r"\b(?:"
    r"CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|FOREACH|LOAD|CALL|"
    r"USING|CONSTRAINT|INDEX|PERIODIC"
    r")\b",
    re.IGNORECASE,
)
_NODE_LABEL = re.compile(r"(?<!\[):([A-Za-z_][A-Za-z0-9_]*)")
# Bracketed relationship: alias? :Type(|Type)*? *varlen? {props}?
# Cypher union form is ``[:A|B]`` (single leading colon).
_REL_BRACKET = re.compile(
    r"\["
    r"(?P<alias>[A-Za-z_][A-Za-z0-9_]*)?"
    r"(?P<types>:[A-Za-z_][A-Za-z0-9_]*(?:\s*\|\s*[A-Za-z_][A-Za-z0-9_]*)*)?"
    r"(?P<varlen>\*(?:(?:\d*)\.\.(?:\d*)|\d+)?)?"
    r"(?P<props>\s*\{[^{}]*\})?"
    r"\]"
)
_REL_UNION_NAMES = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Untyped shorthand hops: (a)-->(b), (a)--(b), (a)<--(b) — no [ :Type ]
_SHORTHAND_REL = re.compile(r"\)\s*<?-+>?\s*\(")
_VAR_LEN = re.compile(
    r"\["
    r"(?P<head>[^\*\]]*?)"
    r"\*"
    r"(?:"
    r"(?P<lo>\d*)\.\.(?P<hi>\d*)"
    r"|"
    r"(?P<exact>\d+)"
    r")?"
    r"(?P<tail>[^\]]*)"
    r"\]"
)
_LIMIT_CLAUSE = re.compile(r"\bLIMIT\s+(\d+)\b", re.IGNORECASE)
_NODE_PATTERN = re.compile(
    r"\("
    r"(?P<alias>[A-Za-z_][A-Za-z0-9_]*)?"
    r"(?P<labels>(?::[A-Za-z_][A-Za-z0-9_]*)+)?"
    r"(?P<props>\s*\{[^{}]*\})?"
    r"\)"
)
_LINE_COMMENT = re.compile(r"//.*?$", re.MULTILINE)
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
# Pattern space only — avoid treating RETURN count(n) parens as node patterns.
_MATCH_CLAUSE = re.compile(
    r"\b(?:OPTIONAL\s+MATCH|MATCH)\b\s*(?P<body>.*?)"
    r"(?=\b(?:WHERE|RETURN|WITH|ORDER|SKIP|LIMIT|UNION|"
    r"OPTIONAL\s+MATCH|MATCH)\b|$)",
    re.IGNORECASE | re.DOTALL,
)


class RunCypherError(ValueError):
    """Guard or argument failure for ``run_cypher``."""

    def __init__(
        self,
        message: str,
        *,
        error: str,
        allowed_entity_types: tuple[str, ...] | None = None,
        allowed_relationship_types: tuple[str, ...] | None = None,
    ) -> None:
        super().__init__(message)
        self.error = error
        self.allowed_entity_types = allowed_entity_types
        self.allowed_relationship_types = allowed_relationship_types


class GraphCypherClient(Protocol):
    def run(
        self, *, query: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]: ...


def run_cypher(
    instance: McpInstance,
    *,
    query: str,
    params: Mapping[str, Any] | None = None,
    limit: int | None = None,
    graph_client: GraphCypherClient,
) -> dict[str, Any]:
    """Validate, rewrite, and execute a read-only guarded Cypher query."""
    if not isinstance(query, str) or not query.strip():
        raise RunCypherError(
            "query must be a non-empty string",
            error="invalid_cypher_args",
        )

    if limit is not None and limit < 1:
        raise RunCypherError("limit must be >= 1", error="invalid_cypher_args")
    # Explicit arg caps both missing and present LIMIT; else append DEFAULT / cap to MAX.
    arg_cap = None if limit is None else min(limit, MAX_LIMIT)

    stripped = _strip_comments(query)
    _reject_writes_and_procedures(instance, stripped)
    _reject_unguarded_raw(instance, stripped)
    _assert_allowlist(instance, stripped)

    rewritten = _cap_variable_depth(stripped)
    # As-Is single-store Hydra path (legacy); multi-store uses engine + store_id.
    as_is_hydra = (
        len(instance.stores) == 1 and instance.stores[0].backend == "hydra"
    )
    if as_is_hydra:
        rewritten = _inject_tenant_id(rewritten)
    rewritten = _enforce_limit(rewritten, arg_cap=arg_cap)

    out_params: dict[str, Any] = dict(params) if params else {}
    if as_is_hydra:
        out_params["tenant_id"] = instance.pin.tenant_id

    records = graph_client.run(query=rewritten, params=out_params)
    return {"records": list(records)}


def _strip_comments(query: str) -> str:
    no_block = _BLOCK_COMMENT.sub(" ", query)
    return _LINE_COMMENT.sub(" ", no_block)


def _guard_reject(instance: McpInstance, message: str) -> RunCypherError:
    return RunCypherError(
        message,
        error="ontology_guard_rejected",
        allowed_entity_types=instance.allowed_entity_types,
        allowed_relationship_types=instance.allowed_relationship_types,
    )


def _reject_writes_and_procedures(instance: McpInstance, query: str) -> None:
    if _FORBIDDEN_CLAUSE.search(query):
        raise _guard_reject(
            instance, "write or procedure clause not allowed in run_cypher"
        )


def _match_pattern_bodies(query: str) -> list[str]:
    bodies = [m.group("body") for m in _MATCH_CLAUSE.finditer(query)]
    # No MATCH (e.g. bare CALL already rejected) — fall back to full query.
    return bodies if bodies else [query]


def _reject_unguarded_raw(instance: McpInstance, query: str) -> None:
    """Reject patterns that bypass label/rel allowlist or Hydra tenant injection."""
    for body in _match_pattern_bodies(query):
        for match in _NODE_PATTERN.finditer(body):
            if not match.group("labels"):
                raise _guard_reject(
                    instance,
                    "unguarded raw Cypher: every node pattern must declare a label",
                )

        if _SHORTHAND_REL.search(body):
            raise _guard_reject(
                instance,
                "unguarded raw Cypher: relationship shorthand must use [:TYPE]",
            )

        for match in _REL_BRACKET.finditer(body):
            if not match.group("types"):
                raise _guard_reject(
                    instance,
                    "unguarded raw Cypher: every relationship pattern must "
                    "declare a type",
                )


def _assert_allowlist(instance: McpInstance, query: str) -> None:
    allowed_entities = set(instance.allowed_entity_types)
    allowed_rels = set(instance.allowed_relationship_types)

    for body in _match_pattern_bodies(query):
        for label in _NODE_LABEL.findall(body):
            if label not in allowed_entities:
                raise _guard_reject(instance, f"entity type {label!r} not allowed")

        for match in _REL_BRACKET.finditer(body):
            types = match.group("types")
            if not types:
                continue
            for rel in _REL_UNION_NAMES.findall(types):
                if rel not in allowed_rels:
                    raise _guard_reject(
                        instance, f"relationship type {rel!r} not allowed"
                    )


def _cap_variable_depth(query: str) -> str:
    def repl(match: re.Match[str]) -> str:
        head = match.group("head") or ""
        tail = match.group("tail") or ""
        exact = match.group("exact")
        lo = match.group("lo")
        hi = match.group("hi")

        if exact is not None:
            n = min(int(exact), MAX_DEPTH)
            return f"[{head}*{n}{tail}]"
        if lo is None and hi is None:
            # bare * → explicit capped range
            return f"[{head}*1..{MAX_DEPTH}{tail}]"

        lo_s = lo if lo else "1"
        lo_n = min(int(lo_s), MAX_DEPTH)
        if hi == "":
            hi_n = MAX_DEPTH
        else:
            hi_n = min(int(hi), MAX_DEPTH)
        if hi_n < lo_n:
            hi_n = lo_n
        return f"[{head}*{lo_n}..{hi_n}{tail}]"

    return _VAR_LEN.sub(repl, query)


def _inject_tenant_id(query: str) -> str:
    def repl(match: re.Match[str]) -> str:
        alias = match.group("alias") or ""
        labels = match.group("labels") or ""
        props = match.group("props")
        if not labels and not alias:
            return match.group(0)
        if not labels:
            # unlabeled binding — leave as-is; caller must filter if needed
            return match.group(0)

        if props is None:
            return f"({alias}{labels} {{tenant_id: $tenant_id}})"

        inner = props.strip()
        assert inner.startswith("{") and inner.endswith("}")
        body = inner[1:-1].strip()
        if re.search(r"\btenant_id\s*:", body, re.IGNORECASE):
            # Replace any tenant_id property with the forced param binding.
            body = re.sub(
                r"\btenant_id\s*:\s*[^,}]+",
                "tenant_id: $tenant_id",
                body,
                count=1,
                flags=re.IGNORECASE,
            )
            return f"({alias}{labels} {{{body}}})"
        if body:
            return f"({alias}{labels} {{tenant_id: $tenant_id, {body}}})"
        return f"({alias}{labels} {{tenant_id: $tenant_id}})"

    return _NODE_PATTERN.sub(repl, query)


def _enforce_limit(query: str, *, arg_cap: int | None) -> str:
    match = _LIMIT_CLAUSE.search(query)
    if match:
        existing = int(match.group(1))
        capped = min(existing, MAX_LIMIT)
        if arg_cap is not None:
            capped = min(capped, arg_cap)
        return (
            query[: match.start()]
            + f"LIMIT {capped}"
            + query[match.end() :]
        )
    append = DEFAULT_LIMIT if arg_cap is None else arg_cap
    return f"{query.rstrip()} LIMIT {min(append, MAX_LIMIT)}"
