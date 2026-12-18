"""id_keys hash join · props merge · project (mcp/DESIGN §8.3)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from mcp.engine.types import BindingRow, EngineError, OutputSlot


def binding_key(row: BindingRow) -> tuple[Any, ...]:
    return row.keys


def hash_join(
    left: Sequence[BindingRow],
    right: Sequence[BindingRow],
    *,
    key_index: int | None = None,
    optional: bool = False,
) -> list[BindingRow]:
    """Join on full ``keys`` tuple (id_keys order). Right props win on clash."""
    del key_index  # API hook for partial-key joins; M8 uses full tuple.
    index: dict[tuple[Any, ...], list[BindingRow]] = {}
    for r in right:
        index.setdefault(binding_key(r), []).append(r)

    out: list[BindingRow] = []
    for lrow in left:
        k = binding_key(lrow)
        matches = index.get(k, [])
        if not matches:
            if optional:
                out.append(lrow)
            continue
        for rrow in matches:
            merged = {**lrow.props, **rrow.props}
            out.append(
                BindingRow(
                    type=rrow.type or lrow.type,
                    keys=k,
                    props=merged,
                    store_id=rrow.store_id or lrow.store_id,
                    score=rrow.score if rrow.score is not None else lrow.score,
                )
            )
    return out


def dedupe_by_keys(rows: Sequence[BindingRow]) -> list[BindingRow]:
    """Keep first non-empty props per id_keys tuple (duplicate hosts seed)."""
    seen: dict[tuple[Any, ...], BindingRow] = {}
    for row in rows:
        k = binding_key(row)
        prev = seen.get(k)
        if prev is None:
            seen[k] = row
            continue
        # Prefer first non-empty prop values.
        merged = dict(prev.props)
        for pk, pv in row.props.items():
            if pk not in merged or merged[pk] in (None, ""):
                merged[pk] = pv
        seen[k] = BindingRow(
            type=prev.type,
            keys=prev.keys,
            props=merged,
            store_id=prev.store_id,
            score=prev.score,
        )
    return list(seen.values())


def dedupe_by_keys_and_props(rows: Sequence[BindingRow]) -> list[BindingRow]:
    """Duplicate-hosts bind merge: same join keys + same props → one row.

    Distinct prop payloads (e.g. two Organizations for one Person) are kept.
    """
    seen: dict[tuple[Any, ...], BindingRow] = {}
    for row in rows:
        prop_sig = tuple(sorted((k, repr(v)) for k, v in row.props.items()))
        sig: tuple[Any, ...] = (row.keys, prop_sig)
        prev = seen.get(sig)
        if prev is None:
            seen[sig] = row
            continue
        merged = dict(prev.props)
        for pk, pv in row.props.items():
            if pk not in merged or merged[pk] in (None, ""):
                merged[pk] = pv
        seen[sig] = BindingRow(
            type=prev.type,
            keys=prev.keys,
            props=merged,
            store_id=prev.store_id,
            score=prev.score,
        )
    return list(seen.values())


def project_rows(
    rows: Sequence[BindingRow],
    output_slots: Sequence[OutputSlot],
    *,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for row in rows:
        rec = {slot.alias: row.props.get(slot.source) for slot in output_slots}
        records.append(rec)
        if limit is not None and len(records) >= limit:
            break
    return records


def extract_bindings(
    rows: Sequence[BindingRow],
    id_keys: Sequence[str],
) -> list[dict[str, Any]]:
    """Map rows → ``$bindings`` list of id_keys maps (DESIGN §8.2)."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for row in rows:
        if len(row.keys) != len(id_keys):
            raise EngineError(
                "binding row keys length mismatch id_keys",
                error="invalid_plan",
            )
        tup = tuple(row.keys)
        if tup in seen:
            continue
        seen.add(tup)
        out.append({name: row.keys[i] for i, name in enumerate(id_keys)})
    return out


def chunked(items: Sequence[Any], size: int) -> list[Sequence[Any]]:
    if size <= 0:
        raise EngineError("bind_batch_size must be positive", error="invalid_plan")
    return [items[i : i + size] for i in range(0, len(items), size)]
