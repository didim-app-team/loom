"""Unified ``search_entities`` — internal loom vs graph exact routing (ARCHITECTURE §6.2)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Protocol

from mcp.cypher_ir.guard import MAX_LIMIT
from mcp.instance import McpInstance, StoreBinding, as_is_store_id

_DEFAULT_LIMIT = 20


class SearchEntitiesError(ValueError):
    """Invalid args, ontology guard, or backend capability failure for search."""

    def __init__(self, message: str, *, error: str) -> None:
        super().__init__(message)
        self.error = error


@dataclass(frozen=True)
class SearchEntityHit:
    """Unified hit shape for both loom and graph paths (agent-facing)."""

    id: str
    type: str
    name: str
    keys: dict[str, Any]
    score: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def search_entity_hit_from_loom_row(row: Mapping[str, Any]) -> SearchEntityHit:
    """Map a ``loom.nodes`` row to a hit — ``keys`` from ``id_keys`` jsonb only.

    Never parse ``id`` for join keys (values may contain ``:``).
    """
    raw_keys = row.get("id_keys")
    if not isinstance(raw_keys, Mapping) or not raw_keys:
        raise SearchEntitiesError(
            "loom.nodes row missing non-empty id_keys jsonb",
            error="invalid_loom_row",
        )
    score = row.get("score")
    name = row.get("name")
    return SearchEntityHit(
        id=str(row["id"]),
        type=str(row["label"]),
        name="" if name is None else str(name),
        keys=dict(raw_keys),
        score=float(score) if score is not None else None,
    )


class LoomIndexClient(Protocol):
    def search_by_query(
        self,
        *,
        store_id: str,
        query: str,
        types: tuple[str, ...] | None,
        limit: int,
        status: str = "Active",
    ) -> list[SearchEntityHit]: ...


class GraphExactClient(Protocol):
    def search_exact(
        self,
        *,
        store_id: str,
        filters: dict[str, Any],
        entity_type: str | None,
        limit: int,
    ) -> list[SearchEntityHit]: ...


def resolve_search_route(
    *,
    query: str | None,
    filters: Mapping[str, Any] | None,
) -> str:
    """Fixed priority: non-empty exact ``filters`` → ``graph``; else ``query`` → ``loom``."""
    has_filters = bool(filters)
    has_query = isinstance(query, str) and bool(query.strip())
    if has_filters:
        return "graph"
    if has_query:
        return "loom"
    raise SearchEntitiesError(
        "search_entities requires query and/or filters",
        error="invalid_search_args",
    )


def search_entities(
    instance: McpInstance,
    *,
    query: str | None = None,
    type: str | None = None,
    types: Sequence[str] | None = None,
    filters: Mapping[str, Any] | None = None,
    limit: int = _DEFAULT_LIMIT,
    loom_client: LoomIndexClient,
    graph_client: GraphExactClient,
) -> dict[str, Any]:
    """Run unified search; do not expose which store was used in the response."""
    if limit < 1:
        raise SearchEntitiesError("limit must be >= 1", error="invalid_search_args")
    capped_limit = min(limit, MAX_LIMIT)

    normalized_filters = _normalize_filters(filters) if filters else None
    route = resolve_search_route(query=query, filters=normalized_filters)
    type_filter = _resolve_types(instance, type=type, types=types)

    if len(instance.stores) == 1:
        hits = _search_single_store(
            instance,
            route=route,
            query=query,
            type=type,
            type_filter=type_filter,
            normalized_filters=normalized_filters,
            limit=capped_limit,
            loom_client=loom_client,
            graph_client=graph_client,
        )
    elif route == "loom":
        assert query is not None
        hits = _search_multi_store_loom(
            instance,
            query=query.strip(),
            type_filter=type_filter,
            limit=capped_limit,
            loom_client=loom_client,
        )
    else:
        assert normalized_filters is not None
        hits = _search_multi_store_exact(
            instance,
            normalized_filters=normalized_filters,
            type_filter=type_filter,
            limit=capped_limit,
            graph_client=graph_client,
        )

    return {"entities": [h.to_dict() for h in hits]}


def _search_single_store(
    instance: McpInstance,
    *,
    route: str,
    query: str | None,
    type: str | None,
    type_filter: tuple[str, ...] | None,
    normalized_filters: dict[str, Any] | None,
    limit: int,
    loom_client: LoomIndexClient,
    graph_client: GraphExactClient,
) -> list[SearchEntityHit]:
    if route == "loom":
        if not instance.supports_loom_index:
            raise SearchEntitiesError(
                "query/loom search requires Hydra backend (puppy has no loom index)",
                error="loom_unavailable",
            )
        store = instance.stores[0]
        if (
            type_filter is not None
            and store.hosts["entities"]
            and not any(t in store.hosts["entities"] for t in type_filter)
        ):
            raise SearchEntitiesError(
                "query/loom search requires Hydra store hosting requested type(s)",
                error="loom_unavailable",
            )
        assert query is not None
        return loom_client.search_by_query(
            store_id=as_is_store_id(instance),
            query=query.strip(),
            types=type_filter,
            limit=limit,
            status="Active",
        )[:limit]

    assert normalized_filters is not None
    _assert_filter_props_allowed(
        instance, filters=normalized_filters, types=type_filter
    )
    entity_type = type
    if entity_type is None and type_filter is not None and len(type_filter) == 1:
        entity_type = type_filter[0]
    return graph_client.search_exact(
        store_id=as_is_store_id(instance),
        filters=dict(normalized_filters),
        entity_type=entity_type,
        limit=limit,
    )[:limit]


def _search_multi_store_loom(
    instance: McpInstance,
    *,
    query: str,
    type_filter: tuple[str, ...] | None,
    limit: int,
    loom_client: LoomIndexClient,
) -> list[SearchEntityHit]:
    if not instance.supports_loom_index:
        raise SearchEntitiesError(
            "query/loom search requires Hydra backend (puppy has no loom index)",
            error="loom_unavailable",
        )
    hydra_stores: list[tuple[StoreBinding, tuple[str, ...] | None]] = []
    for store in instance.stores:
        if store.backend != "hydra":
            continue
        hosted = store.hosts["entities"]
        if type_filter is None:
            hydra_stores.append((store, None))
        elif not hosted:
            hydra_stores.append((store, type_filter))
        else:
            inter = tuple(t for t in type_filter if t in hosted)
            if inter:
                hydra_stores.append((store, inter))
    if not hydra_stores:
        raise SearchEntitiesError(
            "query/loom search requires Hydra store hosting requested type(s)",
            error="loom_unavailable",
        )
    merged: list[SearchEntityHit] = []
    for store, store_types in hydra_stores:
        merged.extend(
            loom_client.search_by_query(
                store_id=store.store_id,
                query=query,
                types=store_types,
                limit=limit,
                status="Active",
            )
        )
    return _dedupe_hits(instance, merged, limit=limit)


def _search_multi_store_exact(
    instance: McpInstance,
    *,
    normalized_filters: dict[str, Any],
    type_filter: tuple[str, ...] | None,
    limit: int,
    graph_client: GraphExactClient,
) -> list[SearchEntityHit]:
    _assert_filter_props_allowed(
        instance, filters=normalized_filters, types=type_filter
    )
    candidate_types = _matching_filter_types(
        instance, filters=normalized_filters, types=type_filter
    )
    if not candidate_types:
        raise SearchEntitiesError(
            "no entity type allows all requested filter properties",
            error="ontology_guard_rejected",
        )
    merged: list[SearchEntityHit] = []
    for store in instance.stores:
        hosted = store.hosts["entities"]
        store_types = [
            et for et in candidate_types if not hosted or et in hosted
        ]
        for et in store_types:
            merged.extend(
                graph_client.search_exact(
                    store_id=store.store_id,
                    filters=dict(normalized_filters),
                    entity_type=et,
                    limit=limit,
                )
            )
    return _dedupe_hits(instance, merged, limit=limit)


def _matching_filter_types(
    instance: McpInstance,
    *,
    filters: Mapping[str, Any],
    types: tuple[str, ...] | None,
) -> list[str]:
    scope: Sequence[str] = types if types is not None else instance.allowed_entity_types
    entities = instance.descriptors.get("entities")
    if not isinstance(entities, Mapping) or not entities:
        return list(scope)
    needed = set(filters.keys())
    matched: list[str] = []
    for et in scope:
        allowed = _allowed_filter_props(instance, types=(et,))
        if needed.issubset(allowed):
            matched.append(et)
    return matched


def _dedupe_hits(
    instance: McpInstance,
    hits: Sequence[SearchEntityHit],
    *,
    limit: int,
) -> list[SearchEntityHit]:
    entities = instance.descriptors.get("entities")
    entity_meta = entities if isinstance(entities, Mapping) else {}
    by_key: dict[tuple[Any, ...], SearchEntityHit] = {}
    order: list[tuple[Any, ...]] = []
    for hit in hits:
        meta = entity_meta.get(hit.type)
        id_keys: tuple[str, ...] = ()
        if isinstance(meta, Mapping):
            raw = meta.get("id_keys") or ()
            if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes, bytearray)):
                id_keys = tuple(str(k) for k in raw)
        if id_keys:
            ktuple: tuple[Any, ...] = (hit.type, *(hit.keys.get(k) for k in id_keys))
        else:
            ktuple = (hit.type, tuple(sorted(hit.keys.items())))
        prev = by_key.get(ktuple)
        if prev is None:
            by_key[ktuple] = hit
            order.append(ktuple)
            continue
        best_name = prev.name or hit.name
        best_score = prev.score
        if hit.score is not None and (best_score is None or hit.score > best_score):
            best_score = hit.score
        merged_keys = {**hit.keys, **{k: v for k, v in prev.keys.items() if v is not None}}
        by_key[ktuple] = SearchEntityHit(
            id=prev.id,
            type=prev.type,
            name=best_name,
            keys=merged_keys,
            score=best_score,
        )
    return [by_key[k] for k in order[:limit]]


def _normalize_filters(filters: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, raw in filters.items():
        if not isinstance(key, str) or not key:
            raise SearchEntitiesError(
                "filter keys must be non-empty strings",
                error="invalid_search_args",
            )
        if isinstance(raw, Mapping):
            if set(raw.keys()) != {"eq"}:
                raise SearchEntitiesError(
                    "search_entities filters support only the eq operator",
                    error="unsupported_filter_operator",
                )
            out[key] = {"eq": raw["eq"]}
        else:
            # shorthand value → eq
            out[key] = {"eq": raw}
    if not out:
        raise SearchEntitiesError(
            "filters must contain at least one exact predicate",
            error="invalid_search_args",
        )
    return out


def _assert_filter_props_allowed(
    instance: McpInstance,
    *,
    filters: Mapping[str, Any],
    types: tuple[str, ...] | None,
) -> None:
    """Reject filter props outside ``id_keys`` ∪ ``filterable`` (DESIGN §7.3)."""
    allowed = _allowed_filter_props(instance, types=types)
    for prop in filters:
        if prop not in allowed:
            raise SearchEntitiesError(
                f"filter property {prop!r} not in id_keys∪filterable",
                error="ontology_guard_rejected",
            )


def _allowed_filter_props(
    instance: McpInstance,
    *,
    types: tuple[str, ...] | None,
) -> set[str]:
    entities = instance.descriptors.get("entities")
    if not isinstance(entities, Mapping):
        entities = {}
    scope: Sequence[str] = types if types is not None else instance.allowed_entity_types
    allowed: set[str] = set()
    for et in scope:
        meta = entities.get(et)
        if not isinstance(meta, Mapping):
            continue
        for field in ("id_keys", "filterable"):
            raw = meta.get(field) or []
            if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes, bytearray)):
                for name in raw:
                    if isinstance(name, str) and name:
                        allowed.add(name)
    return allowed


def _resolve_types(
    instance: McpInstance,
    *,
    type: str | None,
    types: Sequence[str] | None,
) -> tuple[str, ...] | None:
    requested: list[str] = []
    if type:
        requested.append(type)
    if types:
        for t in types:
            if t not in requested:
                requested.append(t)

    if not requested:
        return None

    allowed = set(instance.allowed_entity_types)
    for t in requested:
        if t not in allowed:
            raise SearchEntitiesError(
                f"entity type {t!r} not allowed",
                error="ontology_guard_rejected",
            )
    return tuple(requested)
