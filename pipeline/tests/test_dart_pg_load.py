"""Open DART structured rows → puppy-postgres schema dart (no live network)."""

from __future__ import annotations

import json
from pathlib import Path

from pipeline.opendart.pg import (
    dart_schema_sql,
    load_sql,
    tables_from_opendart,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = ROOT / "pipeline" / "tests" / "fixtures" / "opendart"
CATALOG = ROOT / "tenants" / "dart" / "stores" / "puppy" / "catalog.yaml"


def test_dart_puppy_catalog_maps_schema_dart() -> None:
    text = CATALOG.read_text(encoding="utf-8")
    assert "store_id: puppy" in text
    assert "tenant_id: dart" in text
    assert "backend: puppy" in text
    assert "schema: dart" in text
    assert "password" not in text.lower()
    assert "postgres123" not in text


def test_schema_sql_creates_dart_tables_with_text_keys() -> None:
    sql = dart_schema_sql()
    assert "CREATE SCHEMA IF NOT EXISTS dart" in sql
    assert "dart.organizations" in sql
    assert "dart.persons" in sql
    assert "dart.officer_of" in sql
    assert "ext_id text" in sql
    assert "loom." not in sql


def test_tables_from_opendart_fixtures_keep_string_codes() -> None:
    company = json.loads((FIXTURE_DIR / "company.json").read_text(encoding="utf-8"))
    executives = json.loads((FIXTURE_DIR / "exctv_sttus.json").read_text(encoding="utf-8"))
    tables = tables_from_opendart(company=company, executives=executives)
    assert tables.organizations == [
        {"ext_id": "00100000", "name": "예시전자"},
    ]
    assert tables.persons == [
        {"ext_id": "00100000:홍길동:1970년 01월", "name": "홍길동"},
    ]
    assert tables.officer_of == [
        {
            "person_ext_id": "00100000:홍길동:1970년 01월",
            "org_ext_id": "00100000",
        }
    ]
    assert isinstance(tables.organizations[0]["ext_id"], str)


def test_load_sql_upserts_without_secret() -> None:
    company = json.loads((FIXTURE_DIR / "company.json").read_text(encoding="utf-8"))
    executives = json.loads((FIXTURE_DIR / "exctv_sttus.json").read_text(encoding="utf-8"))
    sql = load_sql(tables_from_opendart(company=company, executives=executives))
    assert "INSERT INTO dart.organizations" in sql
    assert "00100000" in sql
    assert "ON CONFLICT" in sql
    assert "crtfc_key" not in sql
    assert "DART_CRTFC_KEY" not in sql
