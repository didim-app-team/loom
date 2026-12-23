"""Store client protocol and live HTTP/PG adapters (mcp/DESIGN §10)."""

from __future__ import annotations

import base64
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
import json
import re
from typing import Any, Protocol, runtime_checkable
import urllib.error
import urllib.request

from compiler.id_keys import entity_physical_id
from mcp.search import (
    GraphExactClient,
    LoomIndexClient,
    SearchEntityHit,
    search_entity_hit_from_loom_row,
)

Poster = Callable[[str, dict[str, str], bytes], tuple[int, bytes]]
Embedder = Callable[[str], Sequence[float]]

_UNWIND_BIND_RE = re.compile(
    r"^UNWIND \$bindings AS b\n"
    r"MATCH \((?P<var>[A-Za-z_][A-Za-z0-9_]*)?:(?P<label>[A-Za-z_][A-Za-z0-9_]*)"
    r"\s*\{(?P<props>[^}]*)\}\)"
)
_NODE_MAP_RE = re.compile(
    r"\((?P<var>[A-Za-z_][A-Za-z0-9_]*)?:(?P<label>[A-Za-z_][A-Za-z0-9_]*)"
    r"\s*\{(?P<props>[^}]*)\}\)"
)
_KV_ENTRY_RE = re.compile(
    r"^(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*:\s*(?P<val>.+)$"
)


class StoreClientError(RuntimeError):
    """HTTP or database error from a backing store."""


def _urllib_post(url: str, headers: dict[str, str], data: bytes) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except urllib.error.URLError as exc:
        raise StoreClientError(f"HTTP request failed for {url}: {exc}") from exc


@runtime_checkable
class StoreClient(Protocol):
    def execute_fragment(
        self, *, query: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Run one fragment Cypher (already ``to_cypher`` + bind unwind)."""
        ...


def _entity_meta_from_descriptors(
    descriptors: Mapping[str, Any] | None,
) -> tuple[dict[str, tuple[str, ...]], dict[str, frozenset[str]]]:
    id_keys: dict[str, tuple[str, ...]] = {}
    props: dict[str, frozenset[str]] = {}
    raw = (descriptors or {}).get("entities")
    if isinstance(raw, Mapping):
        for label, meta in raw.items():
            if not isinstance(label, str) or not isinstance(meta, Mapping):
                continue
            ks = meta.get("id_keys") or ()
            if isinstance(ks, Sequence) and not isinstance(ks, (str, bytes, bytearray)):
                id_keys[label] = tuple(str(x) for x in ks)
            ps = meta.get("properties") or ()
            if isinstance(ps, Sequence) and not isinstance(ps, (str, bytes, bytearray)):
                props[label] = frozenset(str(x) for x in ps)
    return id_keys, props


class HydraGraphClient:
    """HydraDB v0.6.0 HTTP Cypher + exact adapter (integer ``id`` bind rewrite)."""

    def __init__(
        self,
        base_url: str,
        *,
        token: str,
        entity_id_keys: Mapping[str, Sequence[str]] | None = None,
        entity_properties: Mapping[str, Sequence[str]] | None = None,
        descriptors: Mapping[str, Any] | None = None,
        cell_id: str = "cell-0",
        namespace: str = "default",
        post: Poster | None = None,
    ) -> None:
        desc_keys, desc_props = _entity_meta_from_descriptors(descriptors)
        self.base_url = base_url.rstrip("/")
        self._url = f"{self.base_url}/v1/graphs/default/query"
        self.token = token
        self.entity_id_keys: dict[str, tuple[str, ...]] = {
            **desc_keys,
            **{k: tuple(v) for k, v in (entity_id_keys or {}).items()},
        }
        self.entity_properties: dict[str, frozenset[str]] = {
            **desc_props,
            **{k: frozenset(v) for k, v in (entity_properties or {}).items()},
        }
        self.cell_id = cell_id
        self.namespace = namespace
        self._post = post or _urllib_post
        self._headers = {
            "Authorization": f"Bearer {token}",
            "X-Graph-Namespace": namespace,
            "Content-Type": "application/json",
        }

    def execute_fragment(
        self, *, query: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]:
        adapted_q, adapted_params = self._adapt_bind_query(query, params)
        if adapted_q is None:
            return []
        payload = self._raw_query(adapted_q, adapted_params)
        columns = list(payload.get("columns") or [])
        rows = payload.get("rows") or []
        out: list[dict[str, Any]] = []
        for row in rows:
            decoded = [
                None if cell.get("type") == "null" else cell.get("value")
                for cell in row
            ]
            out.append(dict(zip(columns, decoded)))
        return out

    def search_exact(
        self,
        *,
        store_id: str,
        filters: dict[str, Any],
        entity_type: str | None,
        limit: int,
    ) -> list[SearchEntityHit]:
        if not entity_type:
            raise StoreClientError("HydraGraphClient.search_exact requires entity_type")
        id_keys = self.entity_id_keys.get(entity_type, ("ext_id",))
        known_props = self.entity_properties.get(entity_type)
        has_name = known_props is None or "name" in known_props

        flat = {k: (v["eq"] if isinstance(v, Mapping) else v) for k, v in filters.items()}
        prop_parts = ["store_id: $store_id"]
        params: dict[str, Any] = {"store_id": store_id}

        if id_keys and all(k in flat and flat[k] is not None for k in id_keys):
            params["_pid"] = entity_physical_id(
                store_id, entity_type, id_keys, flat
            )
            prop_parts.insert(0, "id: $_pid")

        for idx, (k, val) in enumerate(flat.items()):
            pname = f"f_{idx}"
            prop_parts.append(f"{k}: ${pname}")
            params[pname] = val

        ret_cols = [f"n.{k} AS {k}" for k in id_keys]
        if has_name and "name" not in id_keys:
            ret_cols.append("n.name AS name")
        cypher = (
            f"MATCH (n:{entity_type} {{{', '.join(prop_parts)}}}) "
            f"RETURN {', '.join(ret_cols)} LIMIT {int(limit)}"
        )
        rows = self.execute_fragment(query=cypher, params=params)
        hits: list[SearchEntityHit] = []
        for r in rows:
            keys = {k: r.get(k) for k in id_keys}
            name_val = r.get("name")
            hits.append(
                SearchEntityHit(
                    id=f"{entity_type}:{'|'.join(str(keys[k]) for k in id_keys)}",
                    type=entity_type,
                    name="" if name_val is None else str(name_val),
                    keys=keys,
                )
            )
        return hits

    def _raw_query(
        self, cypher: str, params: Mapping[str, Any] | None
    ) -> Mapping[str, Any]:
        body: dict[str, Any] = {
            "cell_id": self.cell_id,
            "query": cypher,
            "consistency": "strong",
        }
        if params:
            body["parameters"] = dict(params)
        status, raw = self._post(
            self._url, self._headers, json.dumps(body).encode("utf-8")
        )
        if not 200 <= status < 300:
            raise StoreClientError(
                f"HydraDB query failed (HTTP {status}): {raw[:300]!r}"
            )
        parsed = json.loads(raw.decode("utf-8") or "null")
        if not isinstance(parsed, Mapping):
            return {"columns": [], "rows": []}
        return parsed

    def _adapt_bind_query(
        self, query: str, params: Mapping[str, Any]
    ) -> tuple[str | None, dict[str, Any]]:
        if "bindings" not in params:
            return self._inject_node_physical_ids(query, dict(params))
        bindings = params.get("bindings")
        if not isinstance(bindings, Sequence) or isinstance(
            bindings, (str, bytes, bytearray)
        ):
            return self._inject_node_physical_ids(query, dict(params))
        if len(bindings) == 0:
            return None, dict(params)

        m = _UNWIND_BIND_RE.match(query)
        store_id = params.get("store_id")
        if m is None or not isinstance(store_id, str) or not store_id:
            return self._inject_node_physical_ids(query, dict(params))

        var = m.group("var") or ""
        label = m.group("label")
        props_raw = m.group("props")
        tail = query[m.end() :]
        if re.search(r"\bb\.", tail):
            return self._inject_node_physical_ids(query, dict(params))

        id_keys = self.entity_id_keys.get(label)
        if not id_keys:
            first = bindings[0]
            if isinstance(first, Mapping):
                id_keys = tuple(str(k) for k in first.keys())
        if not id_keys:
            return self._inject_node_physical_ids(query, dict(params))

        items = [part.strip() for part in props_raw.split(",") if part.strip()]
        bind_targets = {f"{k}: b.{k}" for k in id_keys}
        if not bind_targets.issubset(set(items)):
            return self._inject_node_physical_ids(query, dict(params))

        kept = [it for it in items if it not in bind_targets]
        new_props = ", ".join(["id: _bid", *kept])
        new_head = f"UNWIND $bindings AS _bid\nMATCH ({var}:{label} {{{new_props}}})"
        pids = [
            entity_physical_id(store_id, label, id_keys, row)
            for row in bindings
        ]
        new_params = {**params, "bindings": pids}
        rewritten_tail, new_params = self._inject_node_physical_ids(tail, new_params)
        return new_head + (rewritten_tail or ""), new_params

    def _inject_node_physical_ids(
        self, query: str, params: dict[str, Any]
    ) -> tuple[str, dict[str, Any]]:
        store_id = params.get("store_id")
        if not isinstance(store_id, str) or not store_id or not self.entity_id_keys:
            return query, params

        counter = 0

        def _replace(match: re.Match[str]) -> str:
            nonlocal counter
            var = match.group("var") or ""
            label = match.group("label")
            props_raw = match.group("props")
            id_keys = self.entity_id_keys.get(label)
            if not id_keys:
                return match.group(0)
            parts = [p.strip() for p in props_raw.split(",") if p.strip()]
            kv_exprs: dict[str, str] = {}
            for p in parts:
                kvm = _KV_ENTRY_RE.match(p)
                if kvm:
                    kv_exprs[kvm.group("key")] = kvm.group("val").strip()
            if "id" in kv_exprs:
                return match.group(0)
            resolved: dict[str, Any] = {}
            for k in id_keys:
                expr = kv_exprs.get(k)
                if expr is None:
                    return match.group(0)
                val = _resolve_scalar_expr(expr, params)
                if val is None:
                    return match.group(0)
                resolved[k] = val
            pname = f"_loom_pid_{counter}"
            counter += 1
            params[pname] = entity_physical_id(store_id, label, id_keys, resolved)
            new_props = ", ".join([f"id: ${pname}", *parts])
            return f"({var}:{label} {{{new_props}}})"

        return _NODE_MAP_RE.sub(_replace, query), params


def _resolve_scalar_expr(expr: str, params: Mapping[str, Any]) -> Any:
    if expr.startswith("$"):
        return params.get(expr[1:])
    if len(expr) >= 2 and expr[0] == expr[-1] and expr[0] in ("'", '"'):
        try:
            return json.loads('"' + expr[1:-1].replace('"', '\\"') + '"')
        except json.JSONDecodeError:
            return expr[1:-1]
    return None


class PuppyGraphClient:
    """PuppyGraph HTTP ``/submitCypher`` Cypher + exact adapter."""

    def __init__(
        self,
        base_url: str,
        *,
        username: str = "puppygraph",
        password: str = "puppygraph123",
        entity_id_keys: Mapping[str, Sequence[str]] | None = None,
        entity_properties: Mapping[str, Sequence[str]] | None = None,
        descriptors: Mapping[str, Any] | None = None,
        post: Poster | None = None,
    ) -> None:
        desc_keys, desc_props = _entity_meta_from_descriptors(descriptors)
        self.base_url = base_url.rstrip("/")
        if self.base_url.endswith("/submitCypher"):
            self._url = self.base_url
        else:
            self._url = f"{self.base_url}/submitCypher"
        self.username = username
        self.password = password
        self.entity_id_keys: dict[str, tuple[str, ...]] = {
            **desc_keys,
            **{k: tuple(v) for k, v in (entity_id_keys or {}).items()},
        }
        self.entity_properties: dict[str, frozenset[str]] = {
            **desc_props,
            **{k: frozenset(v) for k, v in (entity_properties or {}).items()},
        }
        self._post = post or _urllib_post
        basic = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        self._headers = {
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/json",
        }

    def execute_fragment(
        self, *, query: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]:
        if "bindings" in params and params["bindings"] == []:
            return []
        body: dict[str, Any] = {"query": query}
        if params:
            body["parameters"] = dict(params)
        status, raw = self._post(
            self._url, self._headers, json.dumps(body).encode("utf-8")
        )
        if not 200 <= status < 300:
            raise StoreClientError(
                f"PuppyGraph query failed (HTTP {status}): {raw[:300]!r}"
            )
        return _decode_puppy_rows(raw.decode("utf-8"))

    def search_exact(
        self,
        *,
        store_id: str,
        filters: dict[str, Any],
        entity_type: str | None,
        limit: int,
    ) -> list[SearchEntityHit]:
        del store_id
        if not entity_type:
            raise StoreClientError("PuppyGraphClient.search_exact requires entity_type")
        id_keys = self.entity_id_keys.get(entity_type, ("ext_id",))
        known_props = self.entity_properties.get(entity_type)
        has_name = known_props is None or "name" in known_props

        flat = {k: (v["eq"] if isinstance(v, Mapping) else v) for k, v in filters.items()}
        prop_parts: list[str] = []
        params: dict[str, Any] = {}
        for idx, (k, val) in enumerate(flat.items()):
            pname = f"f_{idx}"
            prop_parts.append(f"{k}: ${pname}")
            params[pname] = val

        ret_cols = [f"n.{k} AS {k}" for k in id_keys]
        if has_name and "name" not in id_keys:
            ret_cols.append("n.name AS name")
        prop_clause = f" {{{', '.join(prop_parts)}}}" if prop_parts else ""
        cypher = (
            f"MATCH (n:{entity_type}{prop_clause}) "
            f"RETURN {', '.join(ret_cols)} LIMIT {int(limit)}"
        )
        rows = self.execute_fragment(query=cypher, params=params)
        hits: list[SearchEntityHit] = []
        for r in rows:
            keys = {k: r.get(k) for k in id_keys}
            name_val = r.get("name")
            hits.append(
                SearchEntityHit(
                    id=f"{entity_type}:{'|'.join(str(keys[k]) for k in id_keys)}",
                    type=entity_type,
                    name="" if name_val is None else str(name_val),
                    keys=keys,
                )
            )
        return hits


def _decode_puppy_rows(text: str) -> list[dict[str, Any]]:
    stripped = text.strip()
    if not stripped:
        return []
    try:
        parsed = json.loads(stripped)
        entries = parsed if isinstance(parsed, list) else [parsed]
    except json.JSONDecodeError:
        entries = [
            json.loads(line) for line in stripped.splitlines() if line.strip()
        ]
    out: list[dict[str, Any]] = []
    for item in entries:
        if not isinstance(item, Mapping):
            continue
        if "error" in item and "Keys" not in item:
            raise StoreClientError(f"PuppyGraph query error: {item['error']}")
        keys = item.get("Keys") or []
        vals = item.get("Values") or []
        out.append(dict(zip(keys, vals)))
    return out


class HydraLoomClient:
    """Postgres ``loom.nodes`` Active search client (vector cosine + name fallback)."""

    def __init__(
        self,
        conn_or_dsn: Any,
        *,
        embedder: Embedder | None = None,
    ) -> None:
        self._conn_or_dsn = conn_or_dsn
        self._embedder = embedder

    def search_by_query(
        self,
        *,
        store_id: str,
        query: str,
        types: tuple[str, ...] | None,
        limit: int,
        status: str = "Active",
    ) -> list[SearchEntityHit]:
        q = query.strip()
        like_pat = f"%{q}%"
        type_clause = " AND label = ANY(%s)" if types else ""

        with ExitStack() as stack:
            conn = self._open_conn(stack)
            if self._embedder is not None:
                vec = "[" + ",".join(f"{float(v):.8f}" for v in self._embedder(q)) + "]"
                sql = (
                    "SELECT id, label, id_keys, name, "
                    "GREATEST("
                    "  COALESCE(1 - (embedding OPERATOR(public.<=>) %s::public.halfvec), 0.0), "
                    "  CASE WHEN lower(COALESCE(name, '')) = lower(%s) THEN 1.0 "
                    "       WHEN COALESCE(name, '') ILIKE %s THEN 0.85 ELSE 0.0 END"
                    ") AS score "
                    "FROM loom.nodes "
                    f"WHERE store_id = %s AND status = %s{type_clause} "
                    "AND (embedding IS NOT NULL OR COALESCE(name, '') ILIKE %s) "
                    "ORDER BY score DESC, id "
                    "LIMIT %s"
                )
                params: list[Any] = [vec, q, like_pat, store_id, status]
                if types:
                    params.append(list(types))
                params.extend([like_pat, int(limit)])
            else:
                sql = (
                    "SELECT id, label, id_keys, name, "
                    "CASE WHEN lower(COALESCE(name, '')) = lower(%s) THEN 1.0 "
                    "     ELSE 0.8 END AS score "
                    "FROM loom.nodes "
                    f"WHERE store_id = %s AND status = %s{type_clause} "
                    "AND (COALESCE(name, '') ILIKE %s OR id ILIKE %s) "
                    "ORDER BY score DESC, id "
                    "LIMIT %s"
                )
                params = [q, store_id, status]
                if types:
                    params.append(list(types))
                params.extend([like_pat, like_pat, int(limit)])

            rows = conn.execute(sql, tuple(params)).fetchall()

        hits: list[SearchEntityHit] = []
        for r in rows:
            raw_keys = r[2]
            if isinstance(raw_keys, str):
                raw_keys = json.loads(raw_keys)
            hits.append(
                search_entity_hit_from_loom_row(
                    {
                        "id": r[0],
                        "label": r[1],
                        "id_keys": raw_keys,
                        "name": r[3],
                        "score": r[4],
                    }
                )
            )
        return hits

    def _open_conn(self, stack: ExitStack) -> Any:
        if isinstance(self._conn_or_dsn, str):
            import psycopg

            return stack.enter_context(psycopg.connect(self._conn_or_dsn))
        return self._conn_or_dsn


class FederatedGraphExactClient:
    """Dispatch ``search_exact`` by ``store_id`` across multiple store clients."""

    def __init__(self, clients: Mapping[str, GraphExactClient]) -> None:
        self._clients = dict(clients)

    def search_exact(
        self,
        *,
        store_id: str,
        filters: dict[str, Any],
        entity_type: str | None,
        limit: int,
    ) -> list[SearchEntityHit]:
        client = self._clients.get(store_id)
        if client is None:
            raise StoreClientError(f"no GraphExactClient for store_id={store_id!r}")
        return client.search_exact(
            store_id=store_id,
            filters=filters,
            entity_type=entity_type,
            limit=limit,
        )
