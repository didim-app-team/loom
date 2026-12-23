"""Postgres ``loom`` 스키마 DDL 정본 · ER Pending upsert (pipeline DESIGN «loom.* DDL»).

``vector`` 확장은 슈퍼유저가 ``loom`` 스키마에 먼저 설치한다 (deploy/SETUP.md).
"""

from __future__ import annotations

import json
import sys
from typing import Any, Mapping, Protocol, Sequence

from pipeline.embed import EMBED_MODEL_KEY
from pipeline.er_pending import ErPendingRecord
from pipeline.loom_index import IndexRecord

LOOM_DDL = """\
CREATE TABLE IF NOT EXISTS loom.nodes (
  store_id         text        NOT NULL,
  id               text        NOT NULL,
  label            text        NOT NULL,
  id_keys          jsonb       NOT NULL,
  name             text,
  status           text        NOT NULL CHECK (status IN ('Active', 'Pending')),
  embedding        public.halfvec(768),
  embed_model_key  text,
  context_text     text,
  source_version   text,
  run_id           text,
  ontology_version text,
  fingerprint      text,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (store_id, id)
);
CREATE INDEX IF NOT EXISTS nodes_store_status_label_idx ON loom.nodes (store_id, status, label);
CREATE INDEX IF NOT EXISTS nodes_store_name_idx ON loom.nodes (store_id, name);

CREATE TABLE IF NOT EXISTS loom.rejected (
  store_id         text        NOT NULL,
  id               text        NOT NULL,
  label            text        NOT NULL,
  name             text,
  reason           text        NOT NULL,
  score            float8,
  payload          jsonb,
  matched_id       text,
  source_version   text,
  run_id           text,
  ontology_version text,
  fingerprint      text,
  created_at       timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (store_id, id, created_at)
);

CREATE TABLE IF NOT EXISTS loom.er_pending (
  store_id         text        NOT NULL,
  id               text        NOT NULL,
  reason           text        NOT NULL DEFAULT 'identity_ambiguous',
  candidate_scores jsonb,
  run_id           text,
  created_at       timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (store_id, id),
  FOREIGN KEY (store_id, id) REFERENCES loom.nodes (store_id, id)
);
"""

_NODE_UPSERT = """\
INSERT INTO loom.nodes (store_id, id, label, id_keys, name, status, source_version, run_id, ontology_version, created_at, updated_at)
VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (store_id, id) DO UPDATE SET
  label = EXCLUDED.label, id_keys = EXCLUDED.id_keys, name = EXCLUDED.name, source_version = EXCLUDED.source_version,
  run_id = EXCLUDED.run_id, ontology_version = EXCLUDED.ontology_version, updated_at = EXCLUDED.updated_at
WHERE loom.nodes.status = 'Pending'"""

_ER_UPSERT = """\
INSERT INTO loom.er_pending (store_id, id, reason, candidate_scores, run_id, created_at)
SELECT %s, %s, %s, %s::jsonb, %s, %s
WHERE EXISTS (SELECT 1 FROM loom.nodes n WHERE n.store_id = %s AND n.id = %s AND n.status = 'Pending')
ON CONFLICT (store_id, id) DO UPDATE SET
  reason = EXCLUDED.reason, candidate_scores = EXCLUDED.candidate_scores, run_id = EXCLUDED.run_id"""


class Executor(Protocol):
    def execute(self, sql: str, params: Sequence[Any] = ...) -> Any: ...


def upsert_er_pending(conn: Executor, records: Sequence[ErPendingRecord]) -> int:
    """``loom.nodes``(Pending) → ``loom.er_pending`` per record; Active rows are never demoted."""
    for rec in records:
        node = rec.write_intent["nodes_upsert"]["row"]
        conn.execute(
            _NODE_UPSERT,
            (
                rec.store_id, rec.id, rec.label, json.dumps(node.get("id_keys") or {}, ensure_ascii=False), node.get("name"),
                "Pending", rec.source_version, rec.run_id, rec.ontology_version, rec.created_at, rec.created_at,
            ),
        )
        conn.execute(
            _ER_UPSERT,
            (
                rec.store_id, rec.id, rec.reason, json.dumps(rec.candidate_scores, ensure_ascii=False, default=str),
                rec.run_id, rec.created_at, rec.store_id, rec.id,
            ),
        )
    return len(records)


def clear_resolved(conn: Executor, store_id: str, ids: Sequence[str]) -> int:
    """Drop ER Pending rows for ids now Active in the graph (review row first — FK)."""
    if not ids:
        return 0
    params = (store_id, list(ids))
    conn.execute("DELETE FROM loom.er_pending WHERE store_id = %s AND id = ANY(%s)", params)
    conn.execute("DELETE FROM loom.nodes WHERE store_id = %s AND id = ANY(%s) AND status = 'Pending'", params)
    return len(ids)


REVIEW_RUN_PREFIX = "review:"

_REJECT_INSERT = """\
INSERT INTO loom.rejected (store_id, id, label, name, reason, payload, matched_id, source_version, run_id, ontology_version)
SELECT n.store_id, n.id, n.label, n.name, %s, n.id_keys, e.candidate_scores -> 0 ->> 'matched_id', n.source_version, %s, n.ontology_version
FROM loom.nodes n JOIN loom.er_pending e ON e.store_id = n.store_id AND e.id = n.id
WHERE n.store_id = %s AND n.id = %s AND n.status = 'Pending'"""

_DECISIONS = """\
SELECT id, 'Active' FROM loom.nodes WHERE store_id = %s AND status = 'Active' AND run_id LIKE 'review:%%'
UNION SELECT id, 'Rejected' FROM loom.rejected WHERE store_id = %s"""


def list_er_pending(conn: Executor, store_id: str) -> list[dict[str, Any]]:
    from pipeline.review import ER_PENDING_LIST_SQL

    rows = conn.execute(ER_PENDING_LIST_SQL, (store_id,)).fetchall()
    return [
        {"storage": "er_pending", "key": r[1], "label": r[6], "name": r[7], "reason": r[2], "candidate_scores": r[3], "run_id": r[4], "created_at": str(r[5])}
        for r in rows
    ]


def promote_er(conn: Executor, store_id: str, entity_id: str, *, review_id: str) -> None:
    """Manual Active decision; the graph write happens on the next ``hydra_load`` (no full properties here)."""
    cur = conn.execute(
        "UPDATE loom.nodes SET status = 'Active', run_id = %s, updated_at = now() WHERE store_id = %s AND id = %s AND status = 'Pending'",
        (REVIEW_RUN_PREFIX + review_id, store_id, entity_id),
    )
    if cur.rowcount != 1:
        raise LookupError(f"no Pending node {entity_id!r} in store {store_id!r}")
    conn.execute("DELETE FROM loom.er_pending WHERE store_id = %s AND id = %s", (store_id, entity_id))


def reject_er(conn: Executor, store_id: str, entity_id: str, *, reason: str, review_id: str) -> None:
    cur = conn.execute(_REJECT_INSERT, (reason, REVIEW_RUN_PREFIX + review_id, store_id, entity_id))
    if cur.rowcount != 1:
        raise LookupError(f"no ER pending {entity_id!r} in store {store_id!r}")
    conn.execute("DELETE FROM loom.er_pending WHERE store_id = %s AND id = %s", (store_id, entity_id))
    conn.execute("DELETE FROM loom.nodes WHERE store_id = %s AND id = %s AND status = 'Pending'", (store_id, entity_id))


def insert_rejected(conn: Executor, store_id: str, rec: Mapping[str, Any], *, reason: str, review_id: str) -> None:
    """Rejected ``:PendingReview`` item — ``id`` and ``fingerprint`` are its fingerprint."""
    payload = rec.get("payload") or {}
    conn.execute(
        "INSERT INTO loom.rejected (store_id, id, label, name, reason, payload, run_id, fingerprint) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s)",
        (store_id, rec["key"], rec.get("raw_type") or "Unknown", payload.get("name"), reason,
         json.dumps(payload, ensure_ascii=False, default=str), REVIEW_RUN_PREFIX + review_id, rec["key"]),
    )


def fetch_er_decisions(conn: Executor, store_id: str) -> dict[str, str]:
    """{entity id: 'Active' | 'Rejected'} from manual review."""
    return {str(i): str(d) for i, d in conn.execute(_DECISIONS, (store_id, store_id)).fetchall()}


_ACTIVE_NODE_UPSERT = """\
INSERT INTO loom.nodes (
  store_id, id, label, id_keys, name, status,
  embedding, embed_model_key, context_text,
  source_version, run_id, ontology_version, updated_at
)
VALUES (
  %s, %s, %s, %s::jsonb, %s, 'Active',
  %s::public.halfvec(768), %s, %s,
  %s, %s, %s, %s
)
ON CONFLICT (store_id, id) DO UPDATE SET
  label = EXCLUDED.label,
  id_keys = EXCLUDED.id_keys,
  name = COALESCE(EXCLUDED.name, loom.nodes.name),
  status = 'Active',
  embedding = EXCLUDED.embedding,
  embed_model_key = EXCLUDED.embed_model_key,
  context_text = EXCLUDED.context_text,
  source_version = EXCLUDED.source_version,
  run_id = CASE WHEN loom.nodes.run_id LIKE 'review:%%' THEN loom.nodes.run_id ELSE EXCLUDED.run_id END,
  ontology_version = EXCLUDED.ontology_version,
  updated_at = EXCLUDED.updated_at"""


def _vec_literal(vec: Sequence[float]) -> str:
    return "[" + ",".join(f"{float(x):.7g}" for x in vec) + "]"


def upsert_active_index(conn: Executor, records: Sequence[IndexRecord]) -> int:
    """Upsert Active ``loom.nodes`` rows with ``halfvec(768)`` embeddings and clear resolved ER pending."""
    if not records:
        return 0
    by_store: dict[str, list[str]] = {}
    for rec in records:
        by_store.setdefault(rec.store_id, []).append(rec.id)
    for store_id, ids in by_store.items():
        conn.execute(
            "DELETE FROM loom.er_pending WHERE store_id = %s AND id = ANY(%s)",
            (store_id, ids),
        )
    for rec in records:
        row = ((rec.write_intent.get("nodes_upsert") or {}).get("row")) or {}
        id_keys = row.get("id_keys") or {}
        conn.execute(
            _ACTIVE_NODE_UPSERT,
            (
                rec.store_id,
                rec.id,
                rec.label,
                json.dumps(id_keys, ensure_ascii=False),
                rec.name,
                _vec_literal(rec.embedding),
                rec.embed_model_key,
                rec.context_text,
                rec.source_version,
                rec.run_id,
                rec.ontology_version,
                rec.updated_at,
            ),
        )
    return len(records)


def fetch_indexed_active_ids(
    conn: Executor,
    store_id: str,
    *,
    embed_model_key: str = EMBED_MODEL_KEY,
) -> set[str]:
    rows = conn.execute(
        "SELECT id FROM loom.nodes WHERE store_id = %s AND status = 'Active' AND embedding IS NOT NULL AND embed_model_key = %s",
        (store_id, embed_model_key),
    ).fetchall()
    return {str(r[0]) for r in rows}


if __name__ == "__main__":
    if sys.argv[1:] != ["ddl"]:
        raise SystemExit("usage: python -m pipeline.loom_pg ddl")
    sys.stdout.write(LOOM_DDL)
