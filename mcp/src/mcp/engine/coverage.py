"""Store coverage from descriptors ``stores[].hosts`` (mcp/DESIGN §7.1)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from mcp.engine.types import EngineError, StoreRef

@dataclass(frozen=True)
class Coverage:
    """entity/relationship type → set of store_id."""

    entity_stores: Mapping[str, frozenset[str]]
    relationship_stores: Mapping[str, frozenset[str]]
    stores: Mapping[str, StoreRef]


def build_coverage(stores: Sequence[Mapping[str, Any]] | Sequence[Any]) -> Coverage:
    entity: dict[str, set[str]] = {}
    rel: dict[str, set[str]] = {}
    store_refs: dict[str, StoreRef] = {}

    for raw in stores:
        if not isinstance(raw, Mapping):
            continue
        store_id = raw.get("store_id")
        backend = raw.get("backend")
        if not isinstance(store_id, str) or not store_id:
            continue
        if backend not in ("hydra", "puppy"):
            raise EngineError(
                f"unknown backend for store {store_id!r}: {backend!r}",
                error="invalid_instance_pin",
            )
        store_refs[store_id] = StoreRef(store_id=store_id, backend=backend)  # type: ignore[arg-type]
        hosts = raw.get("hosts") or {}
        if not isinstance(hosts, Mapping):
            continue
        for et in hosts.get("entities") or []:
            if isinstance(et, str) and et:
                entity.setdefault(et, set()).add(store_id)
        for rt in hosts.get("relationships") or []:
            if isinstance(rt, str) and rt:
                rel.setdefault(rt, set()).add(store_id)

    return Coverage(
        entity_stores={k: frozenset(v) for k, v in entity.items()},
        relationship_stores={k: frozenset(v) for k, v in rel.items()},
        stores=store_refs,
    )


def entity_id_keys(descriptors: Mapping[str, Any]) -> dict[str, tuple[str, ...]]:
    out: dict[str, tuple[str, ...]] = {}
    entities = descriptors.get("entities") or {}
    if not isinstance(entities, Mapping):
        return out
    for name, meta in entities.items():
        if not isinstance(name, str) or not isinstance(meta, Mapping):
            continue
        keys = meta.get("id_keys") or []
        if isinstance(keys, (list, tuple)) and keys:
            out[name] = tuple(k for k in keys if isinstance(k, str))
    return out
