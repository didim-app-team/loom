"""HydraDB HTTP 실행기 — ``POST /v1/graphs/default/query`` (v0.6.0, ARCHITECTURE §4)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Callable, Mapping, Sequence

from compiler.id_keys import PENDING_REVIEW_FIELDS, physical_id

from pipeline.active import ActiveMergePlan
from pipeline.types import PendingReviewRecord

Poster = Callable[[str, dict[str, str], bytes], tuple[int, bytes]]


class HydraError(RuntimeError):
    """Non-2xx response from HydraDB."""


def _urllib_post(url: str, headers: dict[str, str], data: bytes) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class HydraClient:
    def __init__(
        self,
        base_url: str,
        *,
        token: str,
        cell_id: str = "cell-0",
        namespace: str = "default",
        post: Poster = _urllib_post,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/v1/graphs/default/query"
        self._headers = {
            "Authorization": f"Bearer {token}",
            "X-Graph-Namespace": namespace,
            "Content-Type": "application/json",
        }
        self._cell_id = cell_id
        self._post = post

    def query(self, cypher: str, parameters: Mapping[str, Any] | None = None) -> Any:
        body: dict[str, Any] = {"cell_id": self._cell_id, "query": cypher, "consistency": "strong"}
        if parameters is not None:
            body["parameters"] = dict(parameters)
        status, raw = self._post(self._url, self._headers, json.dumps(body).encode())
        if not 200 <= status < 300:
            raise HydraError(f"hydra query failed: HTTP {status}: {raw[:300]!r}")
        return json.loads(raw.decode() or "null")


DEFAULT_BATCH_SIZE = 1000
MAX_HYDRA_BATCH_ITEMS = 1024


def apply_plan(
    client: HydraClient,
    plan: ActiveMergePlan,
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> dict[str, int]:
    """Execute entity batches, then relationship batches in <=1024-row chunks."""
    if not 1 <= batch_size <= MAX_HYDRA_BATCH_ITEMS:
        raise ValueError(f"batch_size must be in 1..{MAX_HYDRA_BATCH_ITEMS}, got {batch_size}")
    counts = {"entities": 0, "relationships": 0}
    for key, batches in (
        ("entities", plan.entity_batches),
        ("relationships", plan.relationship_batches),
    ):
        for batch in batches.values():
            rows = list(batch.params["rows"])
            for start in range(0, len(rows), batch_size):
                chunk = rows[start : start + batch_size]
                client.query(batch.cypher, {**batch.params, "rows": chunk})
                counts[key] += len(chunk)
    return counts


def apply_pending_review(
    client: HydraClient,
    records: Sequence[PendingReviewRecord],
    cypher: str,
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> int:
    """MERGE ``:PendingReview`` rows (id = H(store_id, PendingReview, fingerprint)); returns row count."""
    rows = [
        {
            "id": physical_id(r.store_id, "PendingReview", r.fingerprint),
            "store_id": r.store_id,
            **{f: getattr(r, f) for f in PENDING_REVIEW_FIELDS if f != "payload"},
            "payload": json.dumps(r.payload, ensure_ascii=False, default=str),
        }
        for r in records
    ]
    for start in range(0, len(rows), batch_size):
        client.query(cypher, {"rows": rows[start : start + batch_size]})
    return len(rows)


def decode_rows(result: Mapping[str, Any]) -> list[list[Any]]:
    """Unwrap HydraDB typed cells (``{"type", "value"}``; null → None)."""
    return [
        [None if cell.get("type") == "null" else cell.get("value") for cell in row]
        for row in result.get("rows") or []
    ]
