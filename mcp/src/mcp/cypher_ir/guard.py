"""Core IR visitor: ontology allowlist · read-only surface · LIMIT/depth (mcp/DESIGN §5).

Write/CALL/DDL never appear in Core IR — ``parse`` rejects them as
``unsupported_cypher`` before this visitor runs (DESIGN §14.1#7).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from mcp.cypher_ir.ast import (
    And,
    Compare,
    Match,
    NodePattern,
    Not,
    Or,
    Param,
    PathPattern,
    Proj,
    Prop,
    Query,
    RelPattern,
    Return,
    Unwind,
    Where,
    With,
)

DEFAULT_LIMIT = 50
MAX_LIMIT = 100
MAX_DEPTH = 3

# Injected / reserved graph keys — allowed on patterns even if not in ontology props.
_INFRA_PROPS = frozenset({"store_id", "tenant_id"})
# User-supplied run_cypher params — not Param nodes in IR (``$bindings`` /
# ``$tenant_id`` appear in engine/inject fragments). DESIGN §12.
_RESERVED_USER_PARAMS = frozenset({"store_id", "bindings", "tenant_id"})


class GuardReject(ValueError):
    """IR visitor rejection (DESIGN §5 / §12)."""

    def __init__(
        self,
        message: str,
        *,
        error: str,
        ontology_version: str | None = None,
        tenant_id: str | None = None,
        allowed_entity_types: tuple[str, ...] | None = None,
        allowed_relationship_types: tuple[str, ...] | None = None,
    ) -> None:
        super().__init__(message)
        self.error = error
        self.ontology_version = ontology_version
        self.tenant_id = tenant_id
        self.allowed_entity_types = allowed_entity_types
        self.allowed_relationship_types = allowed_relationship_types


@dataclass(frozen=True)
class OntologyView:
    """Allowlist surface for the visitor (from mcp_tool_descriptors)."""

    tenant_id: str
    ontology_version: str
    allowed_entity_types: tuple[str, ...]
    allowed_relationship_types: tuple[str, ...]
    entity_properties: Mapping[str, frozenset[str]]
    relationship_properties: Mapping[str, frozenset[str]]

    @classmethod
    def from_descriptors(cls, descriptors: Mapping[str, Any]) -> OntologyView:
        entities_raw = descriptors.get("entities") or {}
        rels_raw = descriptors.get("relationships") or {}
        entity_properties: dict[str, frozenset[str]] = {}
        if isinstance(entities_raw, Mapping):
            for name, meta in entities_raw.items():
                if not isinstance(name, str) or not isinstance(meta, Mapping):
                    continue
                props = meta.get("properties") or []
                if isinstance(props, (list, tuple)):
                    entity_properties[name] = frozenset(
                        p for p in props if isinstance(p, str)
                    )
        relationship_properties: dict[str, frozenset[str]] = {}
        if isinstance(rels_raw, Mapping):
            for name, meta in rels_raw.items():
                if not isinstance(name, str) or not isinstance(meta, Mapping):
                    continue
                props = meta.get("properties") or []
                if isinstance(props, (list, tuple)):
                    relationship_properties[name] = frozenset(
                        p for p in props if isinstance(p, str)
                    )
        allowed_e = descriptors.get("allowed_entity_types") or []
        allowed_r = descriptors.get("allowed_relationship_types") or []
        return cls(
            tenant_id=str(descriptors.get("tenant_id") or ""),
            ontology_version=str(descriptors.get("ontology_version") or ""),
            allowed_entity_types=tuple(
                x for x in allowed_e if isinstance(x, str)
            ),
            allowed_relationship_types=tuple(
                x for x in allowed_r if isinstance(x, str)
            ),
            entity_properties=entity_properties,
            relationship_properties=relationship_properties,
        )


def reject_reserved_params(params: Mapping[str, Any] | None) -> None:
    """Reject user params that collide with engine/inject reserved names."""
    if not params:
        return
    for key in params:
        if key in _RESERVED_USER_PARAMS:
            raise GuardReject(
                f"reserved param {key!r}",
                error="reserved_param",
            )


def guard(
    ir: Query,
    ontology: OntologyView,
    *,
    limit: int | None = None,
    params: Mapping[str, Any] | None = None,
) -> Query:
    """Walk Core IR; reject or return a rewritten Query (LIMIT/depth capped)."""
    if limit is not None and limit < 1:
        raise GuardReject("limit must be >= 1", error="invalid_cypher_args")
    reject_reserved_params(params)

    ctx = _GuardCtx(ontology=ontology, limit_arg=limit)
    new_clauses = tuple(ctx.visit_clause(c) for c in ir.clauses)
    return Query(new_clauses)


@dataclass
class _GuardCtx:
    ontology: OntologyView
    limit_arg: int | None
    var_labels: dict[str, tuple[str, ...]] | None = None

    def __post_init__(self) -> None:
        if self.var_labels is None:
            self.var_labels = {}

    def _ontology_reject(self, message: str) -> GuardReject:
        return GuardReject(
            message,
            error="ontology_guard_rejected",
            ontology_version=self.ontology.ontology_version,
            tenant_id=self.ontology.tenant_id,
            allowed_entity_types=self.ontology.allowed_entity_types,
            allowed_relationship_types=self.ontology.allowed_relationship_types,
        )

    def visit_clause(self, clause: object) -> object:
        if isinstance(clause, Match):
            return self._visit_match(clause)
        if isinstance(clause, Where):
            return Where(self._visit_expr(clause.expr))
        if isinstance(clause, Unwind):
            return Unwind(self._visit_expr(clause.expr), clause.alias)
        if isinstance(clause, With):
            items = tuple(
                Proj(self._visit_expr(i.expr), i.alias) for i in clause.items
            )
            where = (
                self._visit_expr(clause.where) if clause.where is not None else None
            )
            return With(items, where=where, distinct=clause.distinct)
        if isinstance(clause, Return):
            items = tuple(
                Proj(self._visit_expr(i.expr), i.alias) for i in clause.items
            )
            capped = _cap_limit(clause.limit, arg_cap=self.limit_arg)
            return Return(items, distinct=clause.distinct, limit=capped)
        # Unknown clause type — leave as-is (Core IR should not produce these).
        return clause

    def _visit_match(self, clause: Match) -> Match:
        pattern = self._visit_path(clause.pattern)
        return Match(pattern, optional=clause.optional)

    def _visit_path(self, path: PathPattern) -> PathPattern:
        start = self._visit_node(path.start)
        hops: list[tuple[RelPattern, NodePattern]] = []
        for rel, node in path.hops:
            hops.append((self._visit_rel(rel), self._visit_node(node)))
        return PathPattern(start=start, hops=tuple(hops))

    def _visit_node(self, node: NodePattern) -> NodePattern:
        if not node.labels:
            raise GuardReject(
                "unguarded raw Cypher: every node pattern must declare a label",
                error="unguarded_raw_rejected",
                ontology_version=self.ontology.ontology_version,
                tenant_id=self.ontology.tenant_id,
                allowed_entity_types=self.ontology.allowed_entity_types,
                allowed_relationship_types=self.ontology.allowed_relationship_types,
            )
        allowed_e = set(self.ontology.allowed_entity_types)
        for label in node.labels:
            if label not in allowed_e:
                raise self._ontology_reject(f"entity type {label!r} not allowed")
        for key, val in node.properties:
            self._assert_node_prop(node.labels, key)
            self._visit_expr(val)
        if node.variable:
            assert self.var_labels is not None
            self.var_labels[node.variable] = node.labels
        return node

    def _visit_rel(self, rel: RelPattern) -> RelPattern:
        if not rel.types:
            raise GuardReject(
                "unguarded raw Cypher: every relationship pattern must declare a type",
                error="unguarded_raw_rejected",
                ontology_version=self.ontology.ontology_version,
                tenant_id=self.ontology.tenant_id,
                allowed_entity_types=self.ontology.allowed_entity_types,
                allowed_relationship_types=self.ontology.allowed_relationship_types,
            )
        allowed_r = set(self.ontology.allowed_relationship_types)
        for typ in rel.types:
            if typ not in allowed_r:
                raise self._ontology_reject(
                    f"relationship type {typ!r} not allowed"
                )
        for key, val in rel.properties:
            self._assert_rel_prop(rel.types, key)
            self._visit_expr(val)
        return replace(rel, var_length=_cap_var_length(rel.var_length))

    def _assert_node_prop(self, labels: tuple[str, ...], key: str) -> None:
        if key in _INFRA_PROPS:
            return
        allowed: set[str] = set()
        for lab in labels:
            allowed |= set(self.ontology.entity_properties.get(lab, frozenset()))
        if not allowed and not self.ontology.entity_properties:
            # Descriptors without entities detail — label allowlist only.
            return
        if key not in allowed:
            raise self._ontology_reject(f"property {key!r} not allowed")

    def _assert_rel_prop(self, types: tuple[str, ...], key: str) -> None:
        if key in _INFRA_PROPS:
            return
        allowed: set[str] = set()
        for typ in types:
            allowed |= set(
                self.ontology.relationship_properties.get(typ, frozenset())
            )
        if not allowed and not self.ontology.relationship_properties:
            return
        if key not in allowed:
            raise self._ontology_reject(f"property {key!r} not allowed")

    def _visit_expr(self, expr: object) -> object:
        if isinstance(expr, Param):
            return expr
        if isinstance(expr, Prop):
            self._assert_prop_ref(expr)
            return expr
        if isinstance(expr, Compare):
            return Compare(
                self._visit_expr(expr.left),  # type: ignore[arg-type]
                expr.op,
                self._visit_expr(expr.right),  # type: ignore[arg-type]
            )
        if isinstance(expr, And):
            return And(tuple(self._visit_expr(p) for p in expr.parts))  # type: ignore[arg-type]
        if isinstance(expr, Or):
            return Or(tuple(self._visit_expr(p) for p in expr.parts))  # type: ignore[arg-type]
        if isinstance(expr, Not):
            return Not(self._visit_expr(expr.expr))  # type: ignore[arg-type]
        return expr

    def _assert_prop_ref(self, prop: Prop) -> None:
        if prop.name in _INFRA_PROPS:
            return
        assert self.var_labels is not None
        labels = self.var_labels.get(prop.subject)
        if labels is None:
            return
        self._assert_node_prop(labels, prop.name)


def _cap_limit(existing: int | None, *, arg_cap: int | None) -> int:
    if existing is None:
        base = DEFAULT_LIMIT if arg_cap is None else arg_cap
        return min(base, MAX_LIMIT)
    capped = min(existing, MAX_LIMIT)
    if arg_cap is not None:
        capped = min(capped, arg_cap)
    return capped


def _cap_var_length(
    var_length: tuple[int | None, int | None] | None,
) -> tuple[int | None, int | None] | None:
    if var_length is None:
        return None
    lo, hi = var_length
    if lo is None and hi is None:
        # bare * → explicit capped range (As-Is cypher.py)
        return (1, MAX_DEPTH)
    if lo is not None and hi is not None and lo == hi:
        n = min(lo, MAX_DEPTH)
        return (n, n)
    lo_n = 1 if lo is None else min(lo, MAX_DEPTH)
    if hi is None:
        hi_n = MAX_DEPTH
    else:
        hi_n = min(hi, MAX_DEPTH)
    if hi_n < lo_n:
        hi_n = lo_n
    return (lo_n, hi_n)
