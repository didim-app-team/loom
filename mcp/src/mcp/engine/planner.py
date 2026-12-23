"""Core IR → Fragment[] with same-store pushdown (mcp/DESIGN §7.2)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from mcp.cypher_ir.ast import (
    Match,
    NodePattern,
    PathPattern,
    Proj,
    Prop,
    Query,
    RelPattern,
    Return,
    Var,
)
from mcp.engine.coverage import build_coverage, entity_id_keys
from mcp.engine.types import (
    BindingSlot,
    EngineError,
    Fragment,
    OutputSlot,
    Plan,
)


@dataclass(frozen=True)
class _Hop:
    """Start node, or relationship + end node."""

    node: NodePattern
    rel: RelPattern | None
    candidates: frozenset[str]
    optional: bool


@dataclass(frozen=True)
class _Group:
    hops: tuple[_Hop, ...]
    stores: frozenset[str]


def plan_cypher(ir: Query, descriptors: Mapping[str, Any]) -> Plan:
    stores_raw = descriptors.get("stores") or []
    if not isinstance(stores_raw, (list, tuple)):
        raise EngineError("descriptors.stores required", error="invalid_instance_pin")
    coverage = build_coverage(stores_raw)
    id_keys = entity_id_keys(descriptors)

    match_clauses = [c for c in ir.clauses if isinstance(c, Match)]
    if not match_clauses:
        raise EngineError("run_cypher plan requires MATCH", error="unsupported_cypher")

    hops = _hops_from_matches(match_clauses, coverage)
    groups = _group_hops(hops)
    ret = _find_return(ir)
    output_slots = _output_slots(ret)

    fragments: list[Fragment] = []
    for gi, group in enumerate(groups):
        store_ids = sorted(group.stores)
        if not store_ids:
            raise EngineError("empty store candidates", error="coverage_miss")

        produces: tuple[BindingSlot, ...] = ()
        consumes: tuple[BindingSlot, ...] = ()
        if gi < len(groups) - 1:
            produces = (_slot_for_node(group.hops[-1].node, id_keys),)
        elif len(store_ids) > 1:
            # Duplicate hosts on a terminal stage still need id_keys for merge/dedupe.
            produces = (_slot_for_node(group.hops[0].node, id_keys),)
        if gi > 0:
            consumes = (_slot_for_node(group.hops[0].node, id_keys),)

        # Single-store whole-query pushdown keeps original RETURN; multi-store
        # rewrites so id_keys appear in row props for dedupe.
        whole_query = len(groups) == 1 and len(store_ids) == 1
        frag_ir = _fragment_ir(
            ir=ir,
            hops=group.hops,
            produces=produces,
            consumes=consumes,
            whole_query=whole_query,
        )
        for store_id in store_ids:
            store = coverage.stores[store_id]
            fragments.append(
                Fragment(
                    store=store,
                    kind="graph_cypher",
                    ir=frag_ir,
                    consumes=consumes,
                    produces=produces,
                    is_optional=any(h.optional for h in group.hops),
                    stage=gi,
                )
            )

    return Plan(fragments=tuple(fragments), output_slots=output_slots)


def _hops_from_matches(matches: list[Match], coverage) -> list[_Hop]:
    """Flatten MATCH / OPTIONAL MATCH into hops.

    Continuation clauses (2nd+) rebind an already-matched start variable —
    do **not** emit that start as its own hop, or its ``optional`` flag would
    pollute the prior same-store seed group (DESIGN §8.2.1).
    """
    hops: list[_Hop] = []
    for mi, m in enumerate(matches):
        path = m.pattern
        if mi == 0:
            hops.append(
                _Hop(
                    node=path.start,
                    rel=None,
                    candidates=_node_candidates(path.start, coverage),
                    optional=m.optional,
                )
            )
        for rel, node in path.hops:
            cands = _rel_candidates(rel, coverage) & _node_candidates(node, coverage)
            hops.append(
                _Hop(node=node, rel=rel, candidates=cands, optional=m.optional)
            )
    return hops


def _node_candidates(node: NodePattern, coverage) -> frozenset[str]:
    if not node.labels:
        raise EngineError(
            "unlabeled node cannot be planned", error="unguarded_raw_rejected"
        )
    out: frozenset[str] | None = None
    for lab in node.labels:
        s = coverage.entity_stores.get(lab, frozenset())
        out = s if out is None else out & s
    assert out is not None
    if not out:
        raise EngineError(
            f"no store hosts entity label(s) {','.join(node.labels)}",
            error="coverage_miss",
        )
    return out


def _rel_candidates(rel: RelPattern, coverage) -> frozenset[str]:
    if not rel.types:
        raise EngineError(
            "untyped relationship cannot be planned", error="unguarded_raw_rejected"
        )
    out: frozenset[str] | None = None
    for t in rel.types:
        s = coverage.relationship_stores.get(t, frozenset())
        out = s if out is None else out & s
    assert out is not None
    if not out:
        raise EngineError(
            f"no store hosts relationship type(s) {'|'.join(rel.types)}",
            error="coverage_miss",
        )
    return out


def _group_hops(hops: list[_Hop]) -> list[_Group]:
    """Merge consecutive hops while candidate intersection stays non-empty."""
    if not hops:
        raise EngineError("empty hop list", error="coverage_miss")

    groups: list[_Group] = []
    cur = [hops[0]]
    cur_stores = hops[0].candidates

    for hop in hops[1:]:
        if not hop.candidates:
            raise EngineError("coverage miss on hop", error="coverage_miss")
        inter = cur_stores & hop.candidates
        if inter:
            cur.append(hop)
            cur_stores = inter
            continue
        # Store boundary: close current group; next group reseeds boundary node.
        groups.append(_Group(hops=tuple(cur), stores=cur_stores))
        boundary = cur[-1].node
        seed = _Hop(
            node=boundary,
            rel=None,
            candidates=hop.candidates,
            optional=hop.optional,
        )
        cur = [seed, hop]
        cur_stores = hop.candidates

    groups.append(_Group(hops=tuple(cur), stores=cur_stores))
    return groups


def _slot_for_node(
    node: NodePattern, id_keys: Mapping[str, tuple[str, ...]]
) -> BindingSlot:
    if not node.labels:
        raise EngineError("boundary node needs a label", error="coverage_miss")
    et = node.labels[0]
    keys = id_keys.get(et)
    if not keys:
        raise EngineError(
            f"entity {et} missing id_keys in descriptors", error="coverage_miss"
        )
    var = node.variable or et[0].lower()
    return BindingSlot(variable=var, entity_type=et, id_keys=keys)


def _find_return(ir: Query) -> Return:
    for c in ir.clauses:
        if isinstance(c, Return):
            return c
    raise EngineError("query missing RETURN", error="unsupported_cypher")


def _resolve_proj_alias(item: Proj, index: int, used: set[str]) -> str:
    """Map RETURN item → unique props/record key (DESIGN §6 output_slots)."""
    if item.alias is not None:
        base = item.alias
    elif isinstance(item.expr, Var):
        base = item.expr.name
    elif isinstance(item.expr, Prop):
        base = item.expr.name
    else:
        base = f"col{index}"

    alias = base
    if alias in used:
        if isinstance(item.expr, Prop):
            alias = f"{item.expr.subject}_{item.expr.name}"
        else:
            alias = f"col{index}"
        n = 2
        while alias in used:
            alias = f"{base}_{n}"
            n += 1
    used.add(alias)
    return alias


def _aliased_return_items(ret: Return) -> list[tuple[str, Proj]]:
    """Resolve unique aliases for each RETURN item (shared by plan + fragments)."""
    used: set[str] = set()
    out: list[tuple[str, Proj]] = []
    for i, item in enumerate(ret.items):
        out.append((_resolve_proj_alias(item, i, used), item))
    return out


def _output_slots(ret: Return) -> tuple[OutputSlot, ...]:
    return tuple(
        OutputSlot(alias=alias, source=alias)
        for alias, _ in _aliased_return_items(ret)
    )


def _fragment_ir(
    *,
    ir: Query,
    hops: tuple[_Hop, ...],
    produces: tuple[BindingSlot, ...],
    consumes: tuple[BindingSlot, ...],
    whole_query: bool,
) -> Query:
    if whole_query:
        return ir

    path = _path_from_hops(hops)
    optional = any(h.optional for h in hops)
    match = Match(pattern=path, optional=optional)

    proj: list[Proj] = []
    seen: set[str] = set()

    for slot in (*produces, *consumes):
        for key in slot.id_keys:
            if key in seen:
                continue
            proj.append(Proj(expr=Prop(slot.variable, key), alias=key))
            seen.add(key)
        if slot in produces:
            type_alias = "_type"
            if type_alias not in seen:
                # Constant-like marker via variable echo — executor reads row["_type"].
                proj.append(Proj(expr=Var(slot.variable), alias=type_alias))
                seen.add(type_alias)

    frag_vars = {h.node.variable for h in hops if h.node.variable}
    ret = _find_return(ir)
    # Same aliases as Plan.output_slots so BindingRow.props keys match project().
    for alias, item in _aliased_return_items(ret):
        if alias in seen:
            continue
        if _proj_uses_vars(item, frag_vars):
            proj.append(Proj(expr=item.expr, alias=alias))
            seen.add(alias)

    if not proj:
        for slot in consumes:
            for key in slot.id_keys:
                if key not in seen:
                    proj.append(Proj(expr=Prop(slot.variable, key), alias=key))
                    seen.add(key)

    return Query(clauses=(match, Return(items=tuple(proj), limit=ret.limit)))


def _path_from_hops(hops: tuple[_Hop, ...]) -> PathPattern:
    if not hops:
        raise EngineError("empty hops", error="invalid_plan")
    start = hops[0].node
    path_hops: list[tuple[RelPattern, NodePattern]] = []
    for hop in hops[1:]:
        if hop.rel is None:
            continue
        path_hops.append((hop.rel, hop.node))
    return PathPattern(start=start, hops=tuple(path_hops))


def _proj_uses_vars(item: Proj, frag_vars: set[str | None]) -> bool:
    expr = item.expr
    if isinstance(expr, Var):
        return expr.name in frag_vars
    if isinstance(expr, Prop):
        return expr.subject in frag_vars
    return False
