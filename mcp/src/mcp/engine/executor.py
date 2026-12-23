"""Fragment execution · bind join · project (mcp/DESIGN §8)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from mcp.cypher_ir.ast import Query
from mcp.engine.clients import StoreClient
from mcp.engine.join import (
    binding_key,
    chunked,
    dedupe_by_keys,
    dedupe_by_keys_and_props,
    extract_bindings,
    hash_join,
    project_rows,
)
from mcp.engine.planner import plan_cypher
from mcp.engine.types import (
    BindingRow,
    BindingSlot,
    EngineError,
    ExecLimits,
    Fragment,
    Plan,
    reject_reserved_user_params,
)


def execute_cypher(
    ir: Query,
    *,
    descriptors: Mapping[str, Any],
    store_clients: Mapping[str, StoreClient],
    params: Mapping[str, Any] | None = None,
    limits: ExecLimits | None = None,
) -> dict[str, Any]:
    """Plan + execute guarded Core IR; return ``{records: [...]}``."""
    user_params = dict(params or {})
    reject_reserved_user_params(user_params)
    lim = limits or ExecLimits()
    plan = plan_cypher(ir, descriptors)
    rows = _run_plan(
        plan,
        store_clients=store_clients,
        params=user_params,
        limits=lim,
    )
    response_limit = lim.max_limit
    # Prefer RETURN LIMIT from last fragment IR when present.
    for frag in reversed(plan.fragments):
        if frag.ir is not None:
            for clause in frag.ir.clauses:
                lim_v = getattr(clause, "limit", None)
                if isinstance(lim_v, int):
                    response_limit = lim_v
                    break
            else:
                continue
            break
    records = project_rows(rows, plan.output_slots, limit=response_limit)
    return {"records": records}


def _stages(plan: Plan) -> list[list[Fragment]]:
    """Group fragments by ``stage`` (parallel duplicate-hosts fan-out)."""
    by_stage: dict[int, list[Fragment]] = {}
    order: list[int] = []
    for frag in plan.fragments:
        if frag.stage not in by_stage:
            order.append(frag.stage)
            by_stage[frag.stage] = []
        by_stage[frag.stage].append(frag)
    return [by_stage[s] for s in order]


def _run_plan(
    plan: Plan,
    *,
    store_clients: Mapping[str, StoreClient],
    params: dict[str, Any],
    limits: ExecLimits,
) -> list[BindingRow]:
    rows: list[BindingRow] = []
    stages = _stages(plan)
    for stage_i, frags in enumerate(stages):
        if stage_i == 0:
            rows = _exec_seed_stage(frags, store_clients=store_clients, params=params, limits=limits)
            continue
        rows = _exec_bind_stage(
            frags,
            left_rows=rows,
            store_clients=store_clients,
            params=params,
            limits=limits,
        )
    return rows


def _frag_has_hops(frag: Fragment) -> bool:
    if frag.ir is None:
        return False
    return any(getattr(getattr(c, "pattern", None), "hops", ()) for c in frag.ir.clauses)


def _exec_seed_stage(
    frags: Sequence[Fragment],
    *,
    store_clients: Mapping[str, StoreClient],
    params: dict[str, Any],
    limits: ExecLimits,
) -> list[BindingRow]:
    merged: list[BindingRow] = []
    for frag in frags:
        client = _client(store_clients, frag)
        raw = _exec_fragment(client, frag, params=params, bindings=None)
        part = _rows_from_raw(raw, frag)
        merged.extend(part)
        _check_intermediate(len(merged), limits)
    if len(frags) > 1:
        rows = dedupe_by_keys_and_props(merged) if _frag_has_hops(frags[0]) else dedupe_by_keys(merged)
    else:
        rows = merged
    _check_intermediate(len(rows), limits)
    return rows


def _exec_bind_stage(
    frags: Sequence[Fragment],
    *,
    left_rows: list[BindingRow],
    store_clients: Mapping[str, StoreClient],
    params: dict[str, Any],
    limits: ExecLimits,
) -> list[BindingRow]:
    if not frags:
        return left_rows
    # All parallel frags at a bind stage share the same consumes slot.
    slot = frags[0].consumes[0] if frags[0].consumes else None
    if slot is None:
        raise EngineError(
            "non-first fragment missing consumes", error="invalid_plan"
        )
    for frag in frags[1:]:
        if not frag.consumes or frag.consumes[0].id_keys != slot.id_keys:
            raise EngineError(
                "parallel bind fragments must share consumes id_keys",
                error="invalid_plan",
            )

    keys = extract_bindings(left_rows, slot.id_keys)
    if not keys:
        if any(f.is_optional for f in frags):
            return left_rows
        return []

    batches = chunked(keys, limits.bind_batch_size)
    optional = any(f.is_optional for f in frags)
    next_rows: list[BindingRow] = []
    for batch in batches:
        if len(next_rows) + len(batch) > limits.max_intermediate_rows:
            raise EngineError(
                "intermediate row limit exceeded",
                error="intermediate_limit_exceeded",
            )
        # Join only left rows whose keys are in this batch — otherwise OPTIONAL
        # would re-emit unmatched left rows on every batch (DESIGN §8.2.1).
        batch_key_set = {
            tuple(item[name] for name in slot.id_keys) for item in batch
        }
        left_batch = [r for r in left_rows if binding_key(r) in batch_key_set]
        all_bound: list[BindingRow] = []
        for frag in frags:
            client = _client(store_clients, frag)
            bound_raw = _exec_fragment(
                client, frag, params=params, bindings=list(batch)
            )
            bound_rows = _rows_from_raw(bound_raw, frag, consume_slot=slot)
            all_bound.extend(bound_rows)
            if len(next_rows) + len(all_bound) > limits.max_intermediate_rows:
                raise EngineError(
                    "intermediate row limit exceeded",
                    error="intermediate_limit_exceeded",
                )
        if len(frags) > 1:
            all_bound = dedupe_by_keys_and_props(all_bound)
        joined = hash_join(left_batch, all_bound, optional=optional)
        next_rows.extend(joined)
        if len(next_rows) > limits.max_intermediate_rows:
            raise EngineError(
                "intermediate row limit exceeded",
                error="intermediate_limit_exceeded",
            )
    if len(frags) > 1:
        next_rows = dedupe_by_keys_and_props(next_rows)
        _check_intermediate(len(next_rows), limits)
    return next_rows


def _client(
    store_clients: Mapping[str, StoreClient], frag: Fragment
) -> StoreClient:
    client = store_clients.get(frag.store.store_id)
    if client is None:
        raise EngineError(
            f"no StoreClient for store_id={frag.store.store_id!r}",
            error="invalid_instance_pin",
        )
    return client


def _exec_fragment(
    client: StoreClient,
    frag: Fragment,
    *,
    params: dict[str, Any],
    bindings: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    query = frag.to_cypher()
    run_params = dict(params)
    if bindings is not None:
        run_params["bindings"] = bindings
    if frag.store.backend == "hydra":
        run_params["store_id"] = frag.store.store_id
    return client.execute_fragment(query=query, params=run_params)


def _rows_from_raw(
    raw: list[dict[str, Any]],
    frag: Fragment,
    *,
    consume_slot: BindingSlot | None = None,
) -> list[BindingRow]:
    slot = None
    if frag.produces:
        slot = frag.produces[0]
    elif consume_slot is not None:
        slot = consume_slot
    elif frag.consumes:
        slot = frag.consumes[0]

    id_keys = slot.id_keys if slot is not None else ()
    entity_type = slot.entity_type if slot is not None else ""
    rows: list[BindingRow] = []
    for rec in raw:
        props = {k: v for k, v in rec.items() if not str(k).startswith("_")}
        if id_keys:
            key_vals = tuple(rec.get(k) for k in id_keys)
            # Also accept keys nested under common shapes.
            if any(v is None for v in key_vals):
                nested = rec.get("keys")
                if isinstance(nested, dict):
                    key_vals = tuple(nested.get(k) for k in id_keys)
        else:
            key_vals = ()
        row_type = rec.get("_type") or entity_type
        if not isinstance(row_type, str):
            row_type = entity_type
        rows.append(
            BindingRow(
                type=row_type,
                keys=key_vals,
                props=props,
                store_id=frag.store.store_id,
            )
        )
    return rows


def _check_intermediate(n: int, limits: ExecLimits) -> None:
    if n > limits.max_intermediate_rows:
        raise EngineError(
            "intermediate row limit exceeded",
            error="intermediate_limit_exceeded",
        )
