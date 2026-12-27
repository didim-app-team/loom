"""list.json → dart.filings (no live network)."""

from __future__ import annotations

import json
from pathlib import Path

from pipeline.opendart.filings import (
    filings_schema_sql,
    filings_upsert_sql,
    load_filings,
    normalize_filing_row,
)


LIST_ROW = {
    "corp_code": "00126380",
    "corp_name": "삼성전자",
    "stock_code": "005930",
    "corp_cls": "Y",
    "report_nm": "사업보고서",
    "rcept_no": "20260315000001",
    "flr_nm": "삼성전자",
    "rcept_dt": "20260315",
    "rm": "",
}


def test_schema_sql_creates_filings() -> None:
    sql = filings_schema_sql()
    assert "CREATE TABLE IF NOT EXISTS dart.filings" in sql
    assert "rcept_no text" in sql
    assert "PRIMARY KEY" in sql


def test_normalize_keeps_leading_zeros_and_date() -> None:
    row = normalize_filing_row(LIST_ROW)
    assert row["rcept_no"] == "20260315000001"
    assert row["corp_code"] == "00126380"
    assert row["stock_code"] == "005930"
    assert row["rcept_dt"] == "2026-03-15"


def test_upsert_sql_on_conflict() -> None:
    sql = filings_upsert_sql([normalize_filing_row(LIST_ROW)])
    assert "INSERT INTO dart.filings" in sql
    assert "ON CONFLICT (rcept_no)" in sql


class _Getter:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls = 0

    def get_json(self, url: str, params: dict) -> dict:
        self.calls += 1
        return self.payload


def test_load_filings_upserts_list_pages(tmp_path: Path) -> None:
    applied: list[str] = []
    getter = _Getter({"status": "000", "total_page": 1, "list": [LIST_ROW]})
    n = load_filings(
        secret="k",
        getter=getter,
        dump_dir=tmp_path,
        bgn_de="20260315",
        end_de="20260315",
        apply=applied.append,
        gap_sec=0,
    )
    assert n == 1
    assert any("dart.filings" in s for s in applied)
    dumped = json.loads(next(tmp_path.glob("list_*.json")).read_text(encoding="utf-8"))
    assert dumped["list"][0]["rcept_no"] == "20260315000001"
