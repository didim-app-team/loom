"""Postgres ``loom`` DDL · ER Pending upsert (네트워크 없음)."""

from __future__ import annotations

import json
from typing import Any

from pipeline.er_pending import make_er_pending
import pytest

from pipeline.loom_pg import (
    LOOM_DDL,
    clear_resolved,
    fetch_er_decisions,
    list_er_pending,
    promote_er,
    reject_er,
    upsert_er_pending,
)
from pipeline.types import BatchMeta


def _meta() -> BatchMeta:
    return BatchMeta(
        run_id="r1", store_id="hydra", ontology_version="0.4.0", backend="hydra",
        source_version="v", started_at="2026-12-23T00:00:00Z", tenant_id="dart",
    )


class _Cursor:
    def __init__(self, rows: list[tuple[Any, ...]], rowcount: int) -> None:
        self.rows, self.rowcount = rows, rowcount

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self.rows


class _Conn:
    def __init__(self, rows: list[tuple[Any, ...]] | None = None, rowcount: int = 1) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.rows, self.rowcount = rows or [], rowcount

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _Cursor:
        self.calls.append((sql, params))
        return _Cursor(self.rows, self.rowcount)


def test_ddl_creates_loom_tables_idempotently_with_schema_qualified_halfvec() -> None:
    for table in ("loom.nodes", "loom.rejected", "loom.er_pending"):
        assert f"CREATE TABLE IF NOT EXISTS {table} (" in LOOM_DDL
    assert "public.halfvec(768)" in LOOM_DDL
    assert "loom.halfvec" not in LOOM_DDL
    assert "CREATE EXTENSION" not in LOOM_DDL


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


def test_promote_er_marks_node_active_as_manual_and_drops_review_row() -> None:
    conn = _Conn()
    promote_er(conn, "hydra", "Organization:00365590", review_id="eric-1")
    (node_sql, node_params), (er_sql, er_params) = conn.calls
    assert node_sql.startswith("UPDATE loom.nodes SET status = 'Active'") and "status = 'Pending'" in node_sql
    assert node_params == ("review:eric-1", "hydra", "Organization:00365590")
    assert er_sql.startswith("DELETE FROM loom.er_pending") and er_params == ("hydra", "Organization:00365590")
    with pytest.raises(LookupError):
        promote_er(_Conn(rowcount=0), "hydra", "Organization:none", review_id="eric-1")


def test_reject_er_records_rejection_then_drops_pending_rows() -> None:
    conn = _Conn()
    reject_er(conn, "hydra", "Person:p1", reason="manual_reject", review_id="eric-1")
    (ins_sql, ins_params), (er_sql, _), (node_sql, _) = conn.calls
    assert ins_sql.startswith("INSERT INTO loom.rejected") and "matched_id" in ins_sql
    assert ins_params == ("manual_reject", "review:eric-1", "hydra", "Person:p1")
    assert er_sql.startswith("DELETE FROM loom.er_pending") and node_sql.startswith("DELETE FROM loom.nodes") and "status = 'Pending'" in node_sql
    with pytest.raises(LookupError):
        reject_er(_Conn(rowcount=0), "hydra", "Person:none", reason="manual_reject", review_id="eric-1")


def test_fetch_er_decisions_reads_manual_active_and_rejected_ids() -> None:
    conn = _Conn(rows=[("Organization:1", "Active"), ("Person:2", "Rejected")])
    assert fetch_er_decisions(conn, "hydra") == {"Organization:1": "Active", "Person:2": "Rejected"}
    sql, params = conn.calls[0]
    assert "run_id LIKE 'review:%%'" in sql and "loom.rejected" in sql and params == ("hydra", "hydra")


def test_insert_rejected_keeps_pending_review_fingerprint() -> None:
    from pipeline.loom_pg import insert_rejected

    conn = _Conn()
    rec = {"key": "fp1", "raw_type": "Person", "payload": {"name": "x"}}
    insert_rejected(conn, "hydra", rec, reason="manual_reject", review_id="eric-1")
    sql, params = conn.calls[0]
    assert sql.startswith("INSERT INTO loom.rejected") and params == ("hydra", "fp1", "Person", "x", "manual_reject", json.dumps({"name": "x"}, ensure_ascii=False), "review:eric-1", "fp1")


def test_list_er_pending_returns_queue_rows() -> None:
    row = ("hydra", "Person:p1", "identity_ambiguous", [{"matched_id": "Person:p0"}], "r1", "2026-12-23", "Person", "Ada", "Pending", "v", "0.4.0")
    items = list_er_pending(_Conn(rows=[row]), "hydra")
    assert items == [{"storage": "er_pending", "key": "Person:p1", "label": "Person", "name": "Ada", "reason": "identity_ambiguous", "candidate_scores": [{"matched_id": "Person:p0"}], "run_id": "r1", "created_at": "2026-12-23"}]
