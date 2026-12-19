"""M7: Hydra opendart.fetch ↔ Puppy opendart.pg share the same dart ext_id rules."""

from __future__ import annotations

import json
from pathlib import Path

from pipeline.opendart.fetch import documents_from_opendart
from pipeline.opendart.keys import organization_ext_id, person_ext_id
from pipeline.opendart.pg import tables_from_opendart

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = ROOT / "pipeline" / "tests" / "fixtures" / "opendart"


def _fixture_payloads() -> tuple[dict, dict]:
    company = json.loads((FIXTURE_DIR / "company.json").read_text(encoding="utf-8"))
    executives = json.loads((FIXTURE_DIR / "exctv_sttus.json").read_text(encoding="utf-8"))
    return company, executives


def test_dart_ext_id_helpers_preserve_leading_zeros() -> None:
    corp = "00126380"
    assert organization_ext_id(corp) == "00126380"
    assert isinstance(organization_ext_id(corp), str)
    assert person_ext_id(corp, "김테스트", "1980년 05월") == "00126380:김테스트:1980년 05월"


def test_fetch_and_pg_emit_identical_ext_ids_from_same_opendart_payload() -> None:
    company, executives = _fixture_payloads()
    corp_code = str(company["corp_code"])
    assert corp_code == "00100000"
    assert corp_code.startswith("00")

    docs = documents_from_opendart(
        corp_code=corp_code,
        company=company,
        executives=executives,
    )
    tables = tables_from_opendart(company=company, executives=executives)

    org_docs = [d for d in docs if d["fields"].get("type") == "Organization"]
    person_docs = [d for d in docs if d["fields"].get("type") == "Person"]
    officer_docs = [d for d in docs if d["fields"].get("rel_type") == "OFFICER_OF"]

    assert [d["fields"]["ext_id"] for d in org_docs] == [
        row["ext_id"] for row in tables.organizations
    ]
    assert [d["fields"]["ext_id"] for d in person_docs] == [
        row["ext_id"] for row in tables.persons
    ]
    assert [
        (d["fields"]["from_keys"]["ext_id"], d["fields"]["to_keys"]["ext_id"])
        for d in officer_docs
    ] == [(row["person_ext_id"], row["org_ext_id"]) for row in tables.officer_of]

    assert tables.organizations[0]["ext_id"] == organization_ext_id(corp_code)
    assert tables.persons[0]["ext_id"] == person_ext_id(
        corp_code, "홍길동", "1970년 01월"
    )
