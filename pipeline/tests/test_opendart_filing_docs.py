"""document.xml ZIP → dart.filing_* (no live network)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from pipeline.opendart.filing_docs import (
    download_pending_zips,
    filing_docs_schema_sql,
    parse_zip_document,
    pending_rcept_nos,
)

ROOT = Path(__file__).resolve().parents[2]
XML = (ROOT / "pipeline/tests/fixtures/opendart/d002_00634.xml").read_bytes()
QUARTER = (ROOT / "pipeline/tests/fixtures/opendart/a003_11013.xml").read_bytes()
RCEPT = "20260921000123"


def _zip_bytes(xml: bytes, name: str = f"{RCEPT}.xml") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, xml)
    return buf.getvalue()


def test_schema_sql_creates_filing_tables() -> None:
    sql = filing_docs_schema_sql()
    for name in ("filing_zip", "filing_document", "filing_section", "filing_table", "filing_cell"):
        assert f"CREATE TABLE IF NOT EXISTS dart.{name}" in sql
    assert "PRIMARY KEY (rcept_no, section_no)" in sql
    assert "PRIMARY KEY (rcept_no, table_no, row_no, col_no)" in sql
    assert "CREATE TABLE IF NOT EXISTS dart.filing_fact" not in sql
    assert "acode text" in sql


def test_parse_zip_document_reads_form_sections_and_text() -> None:
    parsed = parse_zip_document(_zip_bytes(XML), RCEPT)
    assert parsed["acode"] == "00634"
    assert parsed["corp_code"] == "00410915"
    assert parsed["parse_status"] == "ok"
    assert "이호재" in parsed["body_text"]
    assert parsed["sections"]
    assert parsed["sections"][0]["section_no"] == 1
    cells = [c for t in parsed["tables"] for c in t["cells"]]
    assert any(c["acode"] == "IFR_NM" and c["text"] == "이호재" for c in cells)
    tu = next(c for c in cells if c["aunit"] == "STF_RYN")
    assert tu["aunit_value"] == "Y" and tu["text"] == "등기임원"


def test_parse_zip_keeps_each_table_and_cell_grid() -> None:
    parsed = parse_zip_document(_zip_bytes(QUARTER, "20260331000001.xml"), "20260331000001")
    assert parsed["acode"] == "11013"
    assert len(parsed["tables"]) == 5
    first = parsed["tables"][0]
    assert first["table_no"] == 1
    opn = {(c["row_no"], c["col_no"]): c for c in first["cells"]}
    assert opn[(1, 1)]["acode"] == "OPN_YEAR1"
    assert opn[(1, 3)]["aunit"] == "OPN_CMT1_A" and opn[(1, 3)]["text"] == "적정의견"
    officers = parsed["tables"][4]
    names = [c["text"] for c in officers["cells"] if c["acode"] == "SH5_NM_T"]
    assert names == ["홍길동", "김예시"]


def test_pending_rcept_nos_skips_done_and_caps_limit() -> None:
    pending = pending_rcept_nos(
        ["20260921000123", "20260921000124", "20260921000125"],
        {"20260921000123"},
        daily_limit=1,
    )
    assert pending == ["20260921000124"]


class _Bytes:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.calls: list[str] = []

    def get_bytes(self, url: str, params: dict) -> bytes:
        self.calls.append(params["rcept_no"])
        return self.payload


def test_download_pending_zips_writes_files_and_stops_on_quota(tmp_path: Path) -> None:
    getter = _Bytes(_zip_bytes(XML))
    applied: list[str] = []
    n, quota = download_pending_zips(
        pending=[RCEPT, "20260921000999"],
        secret="k",
        getter=getter,
        dump_dir=tmp_path,
        apply=applied.append,
        gap_sec=0,
    )
    assert n == 2 and quota is False
    assert (tmp_path / f"{RCEPT}.zip").is_file()
    assert any("dart.filing_zip" in s for s in applied)

    quota_getter = _Bytes(b'{"status":"020","message":"limit"}')
    n2, stopped = download_pending_zips(
        pending=["20260921000888"],
        secret="k",
        getter=quota_getter,
        dump_dir=tmp_path,
        apply=applied.append,
        gap_sec=0,
    )
    assert n2 == 0 and stopped is True
