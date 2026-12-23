"""company.json → dart.corp_profile (no live network)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipeline.opendart.pg import (
    DartPgError,
    DartPgQuotaError,
    corp_profile_schema_sql,
    corp_profile_sql,
    pending_profile_codes,
    profile_row_from_payload,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "pipeline" / "tests" / "fixtures" / "opendart" / "company.json"

FULL = {
    "status": "000",
    "message": "정상",
    "corp_code": "00100000",
    "corp_name": "예시전자",
    "corp_name_eng": "Example Electronics",
    "stock_name": "예시전자",
    "stock_code": "000000",
    "ceo_nm": "홍길동",
    "corp_cls": "Y",
    "jurir_no": "1101110000000",
    "bizr_no": "0000000000",
    "adres": "서울특별시 예시구",
    "hm_url": "www.example.test",
    "ir_url": "",
    "phn_no": "02-000-0000",
    "fax_no": "02-000-0001",
    "induty_code": "264",
    "est_dt": "19700101",
    "acc_mt": "12",
}


def test_profile_schema_sql_creates_text_keys_and_fk() -> None:
    sql = corp_profile_schema_sql()
    assert "CREATE TABLE IF NOT EXISTS dart.corp_profile" in sql
    assert "corp_code text PRIMARY KEY" in sql
    assert "REFERENCES dart.corp_master(corp_code)" in sql
    assert "jurir_no text" in sql
    assert "bizr_no text" in sql
    assert "stock_code text" in sql
    assert "crtfc_key" not in sql


def test_profile_row_keeps_leading_zeros_and_blank_missing() -> None:
    row = profile_row_from_payload("00100000", json.loads(FIXTURE.read_text(encoding="utf-8")))
    assert row["corp_code"] == "00100000"
    assert row["stock_code"] == "000000"
    assert row["corp_name"] == "예시전자"
    assert row["ceo_nm"] == "홍길동"
    assert row["status"] == "000"
    assert row["adres"] == ""
    assert row["bizr_no"] == ""
    assert isinstance(row["corp_code"], str)
    assert isinstance(row["stock_code"], str)


def test_profile_row_maps_full_company_json() -> None:
    row = profile_row_from_payload("00100000", FULL)
    assert row["jurir_no"] == "1101110000000"
    assert row["bizr_no"] == "0000000000"
    assert row["est_dt"] == "19700101"
    assert row["acc_mt"] == "12"
    assert row["induty_code"] == "264"


def test_profile_013_is_empty_row() -> None:
    row = profile_row_from_payload(
        "00100000",
        {"status": "013", "message": "조회된 데이타가 없습니다."},
    )
    assert row["corp_code"] == "00100000"
    assert row["status"] == "013"
    assert row["corp_name"] == ""
    assert row["stock_code"] == ""


def test_profile_020_is_quota() -> None:
    with pytest.raises(DartPgQuotaError, match="020"):
        profile_row_from_payload("00100000", {"status": "020", "message": "요청 제한을 초과하였습니다."})


def test_profile_other_status_is_failure() -> None:
    with pytest.raises(DartPgError, match="010"):
        profile_row_from_payload("00100000", {"status": "010", "message": "등록되지 않은 키입니다."})


def test_profile_sql_upserts_without_secret() -> None:
    sql = corp_profile_sql([profile_row_from_payload("00100000", FULL)])
    assert "INSERT INTO dart.corp_profile" in sql
    assert "00100000" in sql
    assert "ON CONFLICT (corp_code)" in sql
    assert "crtfc_key" not in sql
    assert "DART_CRTFC_KEY" not in sql


def test_pending_profile_codes_skip_loaded_and_respect_limit() -> None:
    pending = pending_profile_codes(
        master_codes=["00100000", "00100001", "00100002", "00100003"],
        loaded_codes=["00100001"],
        daily_limit=2,
    )
    assert pending == ["00100000", "00100002"]


class _ThreadedGetter:
    """Fake company.json getter; quota (020) for corp_codes >= ``quota_from``."""

    def __init__(self, quota_from: str | None = None) -> None:
        self.calls = 0
        self.threads: set[int] = set()
        self.quota_from = quota_from
        self._lock = __import__("threading").Lock()

    def get_json(self, url: str, params: dict[str, str]) -> dict[str, str]:
        import threading
        import time

        with self._lock:
            self.calls += 1
            self.threads.add(threading.get_ident())
        time.sleep(0.01)
        if self.quota_from is not None and params["corp_code"] >= self.quota_from:
            return {"status": "020", "message": "limit"}
        return {**FULL, "corp_code": params["corp_code"]}


def _run_profile(
    tmp_path: Path,
    codes: list[str],
    getter: _ThreadedGetter,
    workers: int,
    applied: list[str] | None = None,
):
    from pipeline.opendart.pg import load_corp_profile_kubectl

    sources = tmp_path / "sources.yaml"
    sources.write_text(
        "sources:\n  - name: opendart\n    type: opendart\n    secret_ref: env:DART_CRTFC_KEY\n",
        encoding="utf-8",
    )
    applied = [] if applied is None else applied

    def query(sql: str) -> list[str]:
        if "to_regclass" in sql:
            return ["f"]
        if "FROM dart.corp_master" in sql:
            return codes
        return []

    result = load_corp_profile_kubectl(
        sources_path=sources,
        dump_dir=tmp_path / "dump",
        daily_limit=200,
        getter=getter,
        gap_sec=0,
        apply_fn=applied.append,
        query_fn=query,
        workers=workers,
    )
    return result, applied


def test_profile_parallel_workers_load_all_in_order(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DART_CRTFC_KEY", "k")
    codes = [f"{i:08d}" for i in range(120)]
    getter = _ThreadedGetter()
    (added, remaining), applied = _run_profile(tmp_path, codes, getter, workers=4)
    assert (added, remaining) == (120, 0)
    assert len(getter.threads) > 1
    inserts = "".join(applied)
    positions = [inserts.index(f"'{c}'") for c in codes]
    assert positions == sorted(positions)
    assert len(list((tmp_path / "dump").glob("*.json"))) == 120


class _FlakyGetter(_ThreadedGetter):
    """Always fails for ``dead_code``."""

    def __init__(self, dead_code: str | None = None) -> None:
        super().__init__()
        self.dead_code = dead_code

    def get_json(self, url: str, params: dict[str, str]) -> dict[str, str]:
        from pipeline.fetch_source import FetchSourceError

        if params["corp_code"] == self.dead_code:
            raise FetchSourceError("opendart request failed: connection reset")
        return super().get_json(url, params)


def test_profile_flushes_loaded_rows_before_raising_on_persistent_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from pipeline.fetch_source import FetchSourceError

    monkeypatch.setenv("DART_CRTFC_KEY", "k")
    codes = [f"{i:08d}" for i in range(10)]
    getter = _FlakyGetter(dead_code="00000007")
    applied: list[str] = []
    with pytest.raises(FetchSourceError):
        _run_profile(tmp_path, codes, getter, workers=3, applied=applied)
    inserts = "".join(applied)
    assert "'00000006'" in inserts and "'00000007'" not in inserts


def test_profile_parallel_stops_on_quota_with_bounded_overrun(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DART_CRTFC_KEY", "k")
    codes = [f"{i:08d}" for i in range(120)]
    getter = _ThreadedGetter(quota_from="00000020")
    (added, _), _ = _run_profile(tmp_path, codes, getter, workers=4)
    assert added == 20
    assert getter.calls <= 20 + 4
