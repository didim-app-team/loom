"""Postgres ``loom`` DDL · ER Pending upsert (네트워크 없음)."""

from __future__ import annotations

import json
from typing import Any

from pipeline.er_pending import make_er_pending
from pipeline.loom_pg import LOOM_DDL, clear_resolved, upsert_er_pending
from pipeline.types import BatchMeta


def _meta() -> BatchMeta:
    return BatchMeta(
        run_id="r1", store_id="hydra", ontology_version="0.4.0", backend="hydra",
        source_version="v", started_at="2026-12-23T00:00:00Z", tenant_id="dart",
    )


class _Conn:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        self.calls.append((sql, params))


def test_ddl_creates_loom_tables_idempotently_with_schema_qualified_halfvec() -> None:
    for table in ("loom.nodes", "loom.rejected", "loom.er_pending"):
        assert f"CREATE TABLE IF NOT EXISTS {table} (" in LOOM_DDL
    assert "loom.halfvec(768)" in LOOM_DDL
    assert "CREATE EXTENSION" not in LOOM_DDL
    assert "public." not in LOOM_DDL


def test_upsert_er_pending_writes_pending_node_then_review_row() -> None:
    rec = make_er_pending(
        label="Organization", entity_id="Organization:01229994", properties={"ext_id": "01229994", "name": "㈜레진엔터테인먼트"},
        meta=_meta(), source_id="s1", candidate_scores=[{"matched_id": "Organization:1101114853291", "outcome": "hard_conflict", "score": None}],
        id_keys={"ext_id": "01229994"}, created_at="2026-12-23T00:00:00Z",
    )
    conn = _Conn()
    assert upsert_er_pending(conn, [rec]) == 1
    (node_sql, node_params), (er_sql, er_params) = conn.calls
    assert node_sql.startswith("INSERT INTO loom.nodes") and "WHERE loom.nodes.status = 'Pending'" in node_sql
    assert node_params[:6] == ("hydra", "Organization:01229994", "Organization", json.dumps({"ext_id": "01229994"}, ensure_ascii=False), "㈜레진엔터테인먼트", "Pending")
    assert er_sql.startswith("INSERT INTO loom.er_pending") and "status = 'Pending'" in er_sql
    assert er_params[:3] == ("hydra", "Organization:01229994", "identity_ambiguous")
    assert json.loads(er_params[3]) == [{"matched_id": "Organization:1101114853291", "outcome": "hard_conflict", "score": None}]


def test_clear_resolved_deletes_review_row_then_pending_node_only() -> None:
    conn = _Conn()
    clear_resolved(conn, "hydra", ["Organization:00258801", "Person:p1"])
    (er_sql, er_params), (node_sql, node_params) = conn.calls
    assert er_sql.startswith("DELETE FROM loom.er_pending") and er_params == ("hydra", ["Organization:00258801", "Person:p1"])
    assert node_sql.startswith("DELETE FROM loom.nodes") and "status = 'Pending'" in node_sql and node_params == er_params
    empty = _Conn()
    clear_resolved(empty, "hydra", [])
    assert empty.calls == []
