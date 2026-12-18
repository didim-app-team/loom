"""Fragment execution · bind join · project (mcp/DESIGN §8)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from mcp.cypher_ir.ast import Query
from mcp.engine.clients import StoreClient
from mcp.engine.join import chunked, extract_bindings, hash_join, project_rows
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


def _run_plan(
    plan: Plan,
    *,
    store_clients: Mapping[str, StoreClient],
    params: dict[str, Any],
    limits: ExecLimits,
) -> list[BindingRow]:
    rows: list[BindingRow] = []
    for i, frag in enumerate(plan.fragments):
        client = store_clients.get(frag.store.store_id)
        if client is None:
            raise EngineError(
                f"no StoreClient for store_id={frag.store.store_id!r}",
                error="invalid_instance_pin",
            )
        if i == 0:
            raw = _exec_fragment(client, frag, params=params, bindings=None)
            rows = _rows_from_raw(raw, frag)
            _check_intermediate(len(rows), limits)
            continue

        if not frag.consumes:
            raise EngineError(
                "non-first fragment missing consumes", error="invalid_plan"
            )
        slot = frag.consumes[0]
        keys = extract_bindings(rows, slot.id_keys)
        if not keys:
            if frag.is_optional:
                continue
            return []

        batches = chunked(keys, limits.bind_batch_size)
        next_rows: list[BindingRow] = []
        for batch in batches:
            if len(next_rows) + len(batch) > limits.max_intermediate_rows:
                raise EngineError(
                    "intermediate row limit exceeded",
                    error="intermediate_limit_exceeded",
                )
            bound_raw = _exec_fragment(
                client, frag, params=params, bindings=list(batch)
            )
            bound_rows = _rows_from_raw(bound_raw, frag, consume_slot=slot)
            joined = hash_join(
                rows, bound_rows, optional=frag.is_optional
            )
            next_rows.extend(joined)
            if len(next_rows) > limits.max_intermediate_rows:
                raise EngineError(
                    "intermediate row limit exceeded",
                    error="intermediate_limit_exceeded",
                )
        rows = next_rows
    return rows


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
