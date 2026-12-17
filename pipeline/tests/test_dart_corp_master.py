"""corpCode ZIP → dart.corp_master (no live network)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from pipeline.opendart.pg import (
    DartPgError,
    corp_master_sql,
    dart_schema_sql,
    rows_from_corp_xml,
    rows_from_corp_zip,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_XML = ROOT / "pipeline" / "tests" / "fixtures" / "opendart" / "CORPCODE.xml"


def _zip_bytes(xml: bytes, name: str = "CORPCODE.xml") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, xml)
    return buf.getvalue()


def test_schema_sql_creates_corp_master_text_keys() -> None:
    sql = dart_schema_sql()
    assert "CREATE TABLE IF NOT EXISTS dart.corp_master" in sql
    assert "corp_code text PRIMARY KEY" in sql
    assert "stock_code text" in sql


def test_rows_from_corp_xml_keep_leading_zeros_and_blank_unlisted() -> None:
    rows = rows_from_corp_xml(FIXTURE_XML.read_bytes())
    assert rows == [
        {
            "corp_code": "00100000",
            "corp_name": "예시전자",
            "corp_eng_name": "Example Electronics",
            "stock_code": "000000",
            "modify_date": "20260101",
        },
        {
            "corp_code": "00100001",
            "corp_name": "예시비상장",
            "corp_eng_name": "",
            "stock_code": "",
            "modify_date": "20260102",
        },
    ]
    assert isinstance(rows[0]["corp_code"], str)
    assert isinstance(rows[0]["stock_code"], str)


def test_rows_from_corp_zip_reads_corpcode_xml() -> None:
    rows = rows_from_corp_zip(_zip_bytes(FIXTURE_XML.read_bytes()))
    assert [row["corp_code"] for row in rows] == ["00100000", "00100001"]


def test_corp_zip_error_xml_is_failure() -> None:
    body = b'<?xml version="1.0"?><result><status>010</status><message>bad key</message></result>'
    with pytest.raises(DartPgError, match="010"):
        rows_from_corp_zip(body)


def test_corp_master_sql_upserts_without_secret() -> None:
    rows = rows_from_corp_xml(FIXTURE_XML.read_bytes())
    sql = corp_master_sql(rows)
    assert "INSERT INTO dart.corp_master" in sql
    assert "00100000" in sql
    assert "ON CONFLICT (corp_code)" in sql
    assert "crtfc_key" not in sql
    assert "DART_CRTFC_KEY" not in sql
    assert "company.json" not in sql
