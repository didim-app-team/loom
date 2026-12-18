"""지분공시 majorstock · elestock → dart.major_stock · dart.exec_stock (no live network)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

import pytest

from pipeline.opendart.stake import (
    StakeError,
    StakeQuotaError,
    load_stake,
    pending_pairs,
    rows_from_payload,
    stake_schema_sql,
    stake_script,
)

MAJOR = {
    "rcept_no": "20241220000709",
    "rcept_dt": "2024-12-20",
    "corp_code": "00126380",
    "corp_name": "삼성전자",
    "report_tp": "일반",
    "repror": "삼성물산",
    "stkqy": "1,198,119,017",
    "stkqy_irds": "-91,303",
    "stkrt": "20.07",
    "stkrt_irds": "-0.00",
    "ctr_stkqy": "95,423,993",
    "ctr_stkrt": "1.60",
    "report_resn": "- 보유주식수 변동\n- 계약의 변경",
}
ELE = {
    "rcept_no": "20241219000121",
    "rcept_dt": "2024-12-19",
    "corp_code": "00126380",
    "corp_name": "삼성전자",
    "repror": "홍준화",
    "isu_exctv_rgist_at": "비등기임원",
    "isu_exctv_ofcps": "상무",
    "isu_main_shrholdr": "-",
    "sp_stock_lmp_cnt": "100",
    "sp_stock_lmp_irds_cnt": "",
    "sp_stock_lmp_rate": "0.00",
    "sp_stock_lmp_irds_rate": "-",
}


def test_schema_sql_creates_tables_and_progress() -> None:
    sql = stake_schema_sql()
    for name in ("major_stock", "exec_stock", "stake_fetch"):
        assert f"CREATE TABLE IF NOT EXISTS dart.{name}" in sql
    assert "PRIMARY KEY (corp_code, api)" in sql
    assert "stkqy numeric" in sql and "rcept_dt date" in sql
    assert "CREATE INDEX IF NOT EXISTS major_stock_corp_idx ON dart.major_stock (corp_code)" in sql


def test_rows_from_payload_normalizes_numbers_and_dedupes() -> None:
    rows = rows_from_payload("majorstock", {"status": "000", "list": [MAJOR, dict(MAJOR)]})
    assert len(rows) == 1
    r = rows[0]
    assert (r["stkqy"], r["stkqy_irds"], r["stkrt_irds"]) == ("1198119017", "-91303", "-0.00")
    assert r["rcept_no"] == "20241220000709" and r["report_resn"].count("\n") == 1
    ele = rows_from_payload("elestock", {"status": "000", "list": [ELE]})[0]
    assert ele["sp_stock_lmp_cnt"] == "100"
    assert ele["sp_stock_lmp_irds_cnt"] == "" and ele["sp_stock_lmp_irds_rate"] == ""
    assert ele["isu_main_shrholdr"] == "-"


def test_rows_from_payload_status_handling() -> None:
    assert rows_from_payload("majorstock", {"status": "013", "message": "no data"}) == []
    with pytest.raises(StakeQuotaError):
        rows_from_payload("majorstock", {"status": "020", "message": "limit"})
    with pytest.raises(StakeError):
        rows_from_payload("majorstock", {"status": "010", "message": "bad key"})
    with pytest.raises(StakeError):
        rows_from_payload("majorstock", {"status": "000", "list": [{"rcept_no": "1"}]})
    with pytest.raises(StakeError):
        rows_from_payload("majorstock", {"status": "000", "list": [{**MAJOR, "stkqy": "abc"}]})


def test_stake_script_replaces_company_rows_and_marks_progress() -> None:
    rows = rows_from_payload("majorstock", {"status": "000", "list": [MAJOR]})
    script = stake_script([("majorstock", "00126380", "000", rows), ("elestock", "00000001", "013", [])])
    lines = script.splitlines()
    assert lines[0] == "BEGIN;" and lines[-1] == "COMMIT;"
    assert "DELETE FROM dart.major_stock WHERE corp_code = '00126380';" in lines
    assert "DELETE FROM dart.exec_stock WHERE corp_code = '00000001';" in lines
    assert any(l.startswith("COPY dart.major_stock (") and "FORMAT csv" in l for l in lines)
    assert not any(l.startswith("COPY dart.exec_stock") for l in lines)
    assert '"20241220000709","2024-12-20","00126380","삼성전자"' in script
    assert '"- 보유주식수 변동\n- 계약의 변경"' in script
    assert "INSERT INTO dart.stake_fetch (corp_code, api, status, fetched_at) VALUES" in script
    assert "('00126380', 'majorstock', '000', now())" in script
    assert "('00000001', 'elestock', '013', now())" in script
    assert "ON CONFLICT (corp_code, api) DO UPDATE" in script


def test_pending_pairs_skips_fetched_and_applies_limit() -> None:
    fetched = {("00000002", "majorstock")}
    pairs = pending_pairs(["00000001", "00000002"], fetched, ["majorstock", "elestock"], 10)
    assert pairs == [("00000001", "majorstock"), ("00000001", "elestock"), ("00000002", "elestock")]
    assert pending_pairs(["00000001", "00000002"], fetched, ["majorstock", "elestock"], 2) == pairs[:2]


class FakeGetter:
    def __init__(self, payloads: Mapping[tuple[str, str], dict[str, Any]]) -> None:
        self.payloads = payloads
        self.calls: list[tuple[str, str]] = []

    def get_json(self, url: str, params: Mapping[str, str]) -> dict[str, Any]:
        key = (url.rsplit("/", 1)[-1].removesuffix(".json"), params["corp_code"])
        self.calls.append(key)
        return self.payloads[key]


def test_load_stake_dumps_marks_and_stops_on_quota(tmp_path: Path) -> None:
    getter = FakeGetter(
        {
            ("majorstock", "00126380"): {"status": "000", "list": [MAJOR]},
            ("elestock", "00126380"): {"status": "013", "message": "none"},
            ("majorstock", "00000001"): {"status": "020", "message": "limit"},
        }
    )
    scripts: list[str] = []
    pending = [("00126380", "majorstock"), ("00126380", "elestock"), ("00000001", "majorstock")]
    done, quota = load_stake(pending=pending, secret="k", getter=getter, dump_dir=tmp_path, apply=scripts.append)
    assert (done, quota) == (2, True)
    assert len(scripts) == 1
    assert "('00126380', 'majorstock', '000', now())" in scripts[0]
    assert "('00126380', 'elestock', '013', now())" in scripts[0]
    assert "00000001" not in scripts[0]
    assert json.loads((tmp_path / "majorstock" / "00126380.json").read_text(encoding="utf-8"))["status"] == "000"
    assert not (tmp_path / "majorstock" / "00000001.json").exists()


def test_load_stake_reuses_dump_without_calling_api(tmp_path: Path) -> None:
    (tmp_path / "majorstock").mkdir()
    (tmp_path / "majorstock" / "00126380.json").write_text(
        json.dumps({"status": "000", "list": [MAJOR]}, ensure_ascii=False), encoding="utf-8"
    )
    getter = FakeGetter({})
    scripts: list[str] = []
    done, quota = load_stake(
        pending=[("00126380", "majorstock")], secret="k", getter=getter, dump_dir=tmp_path, apply=scripts.append
    )
    assert (done, quota) == (1, False)
    assert getter.calls == []
    assert "COPY dart.major_stock" in scripts[0]
