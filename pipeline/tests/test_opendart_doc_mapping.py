"""catalog mappings.documents interpreter: XML cells → ingest rows (no network)."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any, Mapping

import pytest

from compiler.compile import compile_artifacts
from compiler.load import load_catalog, load_ontology
from pipeline.fetch_source import run_fetch_source
from pipeline.opendart.doc_mapping import apply_document_mapping, coerce_value, parse_filing

ROOT = Path(__file__).resolve().parents[2]
XML = (ROOT / "pipeline/tests/fixtures/opendart/e005_12020.xml").read_text(encoding="utf-8")
SECRET = "test-dart-key-not-real"
LIST_ROW = {
    "corp_code": "00138792",
    "corp_name": "아시아나항공",
    "report_nm": "독립이사의선임ㆍ해임또는중도퇴임에관한신고",
    "rcept_no": "20261217000480",
    "rcept_dt": "20261217",
}


@pytest.fixture(scope="module")
def artifacts() -> dict[str, Any]:
    ontology = load_ontology(ROOT / "tenants/dart/ontology.yaml")
    catalog = load_catalog(ROOT / "tenants/dart/stores/hydra/catalog.yaml")
    return compile_artifacts(ontology, catalog)


def _rows(artifacts: Mapping[str, Any], row: Mapping[str, str] = LIST_ROW) -> list[dict[str, Any]]:
    filing = parse_filing(XML)
    spec = artifacts["document_mappings"]["documents"][filing.acode]
    return apply_document_mapping(
        spec, filing, row, schema=artifacts["extract_schema"]
    )


def test_parse_filing_reads_form_company_and_cells() -> None:
    filing = parse_filing(XML)
    assert filing.acode == "12020"
    assert filing.corp_code == "00138792"
    assert filing.first("OSM_290_DT") == ("20261217", "2026년 12월 17일")
    assert filing.first("DSM_CNT") == ("3", "3")
    assert len(filing.rows("DSM_NM")) == 3
    assert filing.rows("DSM_NM")[0]["DSM_SEX"] == ("1", "남")


def test_parse_filing_tolerates_bare_ampersand() -> None:
    filing = parse_filing(XML.replace("홍길동", "S&P 홍길동"))
    assert filing.rows("DSM_NM")[0]["DSM_NM"][0] == "S&P 홍길동"


def test_document_items_emit_once(artifacts: Mapping[str, Any]) -> None:
    by_type = {}
    for row in _rows(artifacts):
        by_type.setdefault(row["fields"].get("type") or row["fields"]["rel_type"], []).append(row["fields"])
    assert by_type["Organization"] == [
        {"type": "Organization", "ext_id": "00138792", "name": "아시아나항공"}
    ]
    assert by_type["Filing"] == [
        {
            "type": "Filing",
            "ext_id": "20261217000480",
            "form": LIST_ROW["report_nm"],
            "filed_at": "20261217",
            "is_correction": False,
        }
    ]
    assert by_type["CorporateEvent"] == [
        {
            "type": "CorporateEvent",
            "ext_id": "독립이사변경|00138792|20261217",
            "name": "독립이사 변경",
            "kind": "독립이사변경",
            "event_date": "20261217",
        }
    ]
    assert by_type["FILED_BY"][0]["from_keys"] == {"ext_id": "20261217000480"}
    assert by_type["FILED_BY"][0]["to_keys"] == {"ext_id": "00138792"}
    assert by_type["FILED_BY"][0]["form"] == LIST_ROW["report_nm"]
    assert by_type["DISCLOSES"][0]["to_keys"] == {"ext_id": "독립이사변경|00138792|20261217"}
    assert by_type["ORG_PARTICIPATES_IN"][0]["role"] == "보고자"


def test_row_items_emit_per_row_and_skip_null_id(artifacts: Mapping[str, Any]) -> None:
    rows = _rows(artifacts)
    persons = [r["fields"] for r in rows if r["fields"].get("type") == "Person"]
    # 3번째 행은 DSM_BTH가 '-' → ext_id 보간 null → Person·종속 엣지 생략
    assert [p["ext_id"] for p in persons] == ["00138792:홍길동:195109", "00138792:김영희:197205"]
    assert persons[0] == {
        "type": "Person",
        "ext_id": "00138792:홍길동:195109",
        "name": "홍길동",
        "birth_ym": "195109",
        "sex": "남",
    }
    officer = [r["fields"] for r in rows if r["fields"].get("rel_type") == "OFFICER_OF"]
    assert len(officer) == 2
    assert officer[0] == {
        "rel_type": "OFFICER_OF",
        "from_type": "Person",
        "to_type": "Organization",
        "from_keys": {"ext_id": "00138792:홍길동:195109"},
        "to_keys": {"ext_id": "00138792"},
        "position": "독립이사",
        "appointed_at": "20250116",
        "resigned_at": "20261217",
        "reason": "합병으로 임기만료 전 퇴임함",
        "status": "전직",
        "source": "12020",
    }
    assert "reason" not in officer[1]  # '-' → null → 속성 생략
    pp = [r["fields"] for r in rows if r["fields"].get("rel_type") == "PERSON_PARTICIPATES_IN"]
    assert len(pp) == 2 and pp[0]["role"] == "안건대상"
    assert len(rows) == 6 + 3 * 2


def test_source_ids_are_unique_and_deterministic(artifacts: Mapping[str, Any]) -> None:
    ids = [r["source_id"] for r in _rows(artifacts)]
    assert len(ids) == len(set(ids))
    assert ids == [r["source_id"] for r in _rows(artifacts)]
    assert all(i.startswith("opendart:docmap:20261217000480:") for i in ids)


def test_correction_flag_from_report_name(artifacts: Mapping[str, Any]) -> None:
    row = {**LIST_ROW, "report_nm": "[기재정정]독립이사의선임ㆍ해임또는중도퇴임에관한신고"}
    filing = next(r["fields"] for r in _rows(artifacts, row) if r["fields"].get("type") == "Filing")
    assert filing["is_correction"] is True


def test_coerce_value_by_property_type() -> None:
    assert coerce_value("1,234.5", "float") == 1234.5
    assert coerce_value("Y", "bool") is True and coerce_value("N", "bool") is False
    assert coerce_value("abc", "float") is None
    assert coerce_value("x", "string") == "x"


def _zip(rcept_no: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{rcept_no}.xml", XML)
    return buf.getvalue()


def test_fetch_source_uses_mapping_instead_of_text_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, artifacts: Mapping[str, Any]) -> None:
    monkeypatch.setenv("DART_CRTFC_KEY", SECRET)
    sources = tmp_path / "sources.yaml"
    sources.write_text(
        """
sources:
  - name: opendart
    type: opendart
    secret_ref: env:DART_CRTFC_KEY
    sample: {corp_codes: [], apis: []}
    documents: {bgn_de: "20261217", end_de: "20261217", corp_cls: [Y], gap_sec: 0}
""",
        encoding="utf-8",
    )

    class _List:
        def get_json(self, url: str, params: Mapping[str, str]) -> dict[str, Any]:
            return {"status": "000", "total_page": 1, "list": [dict(LIST_ROW)]}

    class _Bytes:
        def get_bytes(self, url: str, params: Mapping[str, str]) -> bytes:
            return _zip(params["rcept_no"])

    result = run_fetch_source(
        sources_path=sources,
        out_dir=tmp_path / "out",
        getter=_List(),
        bytes_getter=_Bytes(),
        artifacts=artifacts,
        fetched_at="2026-12-20T00:00:00Z",
    )
    lines = [json.loads(line) for line in result.ingest_path.read_text(encoding="utf-8").splitlines()]
    assert result.document_count == len(lines) == 12
    assert not any(line["source_id"].startswith("opendart:document:") for line in lines)


def test_organization_name_dropped_when_list_row_has_no_corp_name(artifacts: Mapping[str, Any]) -> None:
    row = {k: v for k, v in LIST_ROW.items() if k != "corp_name"}
    spec = artifacts["document_mappings"]["documents"]["12020"]
    out = apply_document_mapping(spec, parse_filing(XML), row, schema=artifacts["extract_schema"])
    orgs = [r["fields"] for r in out if r["fields"].get("type") == "Organization"]
    assert orgs == [{"type": "Organization", "ext_id": "00138792"}]


def test_elected_rows_emit_person_and_current_officer(artifacts: Mapping[str, Any]) -> None:
    xml = (ROOT / "pipeline/tests/fixtures/opendart/e005_12020_elc.xml").read_text(encoding="utf-8")
    filing = parse_filing(xml)
    spec = artifacts["document_mappings"]["documents"][filing.acode]
    rows = apply_document_mapping(spec, filing, LIST_ROW, schema=artifacts["extract_schema"])
    fields = [r["fields"] for r in rows]
    persons = [f for f in fields if f.get("type") == "Person"]
    assert persons[0] == {
        "type": "Person",
        "ext_id": "00138792:김명운:196304",
        "name": "김명운",
        "birth_ym": "196304",
        "sex": "남",
    }
    assert [p["name"] for p in persons] == ["김명운", "안승재"]
    officer = [f for f in fields if f.get("rel_type") == "OFFICER_OF"]
    assert officer[0] == {
        "rel_type": "OFFICER_OF",
        "from_type": "Person",
        "to_type": "Organization",
        "from_keys": {"ext_id": "00138792:김명운:196304"},
        "to_keys": {"ext_id": "00138792"},
        "position": "독립이사",
        "appointed_at": "20261208",
        "reason": "신규",
        "status": "현직",
        "source": "12020",
    }
    assert officer[1]["reason"] == "재선임"
    pp = [f for f in fields if f.get("rel_type") == "PERSON_PARTICIPATES_IN"]
    assert [p["role"] for p in pp] == ["선임", "선임"]
    assert pp[0]["to_keys"] == {"ext_id": "독립이사변경|00138792|20261207"}


D002_ROW = {
    "corp_code": "00410915",
    "corp_name": "서울옥션",
    "report_nm": "임원ㆍ주요주주특정증권등소유상황보고서",
    "rcept_no": "20260921000024",
    "rcept_dt": "20260921",
}


def test_parse_filing_tolerates_unquoted_korean_angle_brackets() -> None:
    xml = (ROOT / "pipeline/tests/fixtures/opendart/d002_00634.xml").read_text(encoding="utf-8")
    filing = parse_filing(xml)
    assert filing.acode == "00634"
    assert filing.first("IFR_NM") == ("이호재", "이호재")


def test_d002_person_officer_and_major_shareholder_mapping(artifacts: Mapping[str, Any]) -> None:
    xml = (ROOT / "pipeline/tests/fixtures/opendart/d002_00634.xml").read_text(encoding="utf-8")
    filing = parse_filing(xml)
    spec = artifacts["document_mappings"]["documents"]["00634"]
    rows = apply_document_mapping(spec, filing, D002_ROW, schema=artifacts["extract_schema"])
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        f = r["fields"]
        by_kind.setdefault(f.get("type") or f["rel_type"], []).append(f)

    assert by_kind["Organization"] == [
        {"type": "Organization", "ext_id": "00410915", "name": "서울옥션", "stock_code": "063170"}
    ]
    assert by_kind["Person"] == [
        {"type": "Person", "ext_id": "00410915:이호재:195411", "name": "이호재", "birth_ym": "195411"}
    ]
    assert by_kind["OFFICER_OF"] == [
        {
            "rel_type": "OFFICER_OF",
            "from_type": "Person",
            "to_type": "Organization",
            "from_keys": {"ext_id": "00410915:이호재:195411"},
            "to_keys": {"ext_id": "00410915"},
            "position": "이사",
            "registered": True,
            "appointed_at": "20260330",
            "source": "00634",
        }
    ]
    # 수량·비율은 puppy 정본이므로 ratio 없이 관계만 생성
    assert by_kind["PERSON_HOLDS_STAKE"] == [
        {
            "rel_type": "PERSON_HOLDS_STAKE",
            "from_type": "Person",
            "to_type": "Organization",
            "from_keys": {"ext_id": "00410915:이호재:195411"},
            "to_keys": {"ext_id": "00410915"},
            "holder_role": "사실상지배주주",
            "as_of": "20260921",
            "canonical_source": "D002",
        }
    ]
    assert "HOLDS_STAKE" not in by_kind


def test_d002_young_non_officer_shareholder_skips_officer_and_uses_20xx(artifacts: Mapping[str, Any]) -> None:
    xml = (
        (ROOT / "pipeline/tests/fixtures/opendart/d002_00634.xml")
        .read_text(encoding="utf-8")
        .replace(">541111<", ">000114<")
        .replace('AUNIT="STF_RYN" AUNITVALUE="Y">등기임원', 'AUNIT="STF_RYN" AUNITVALUE="98">-')
        .replace(">이사<", ">-<")
    )
    spec = artifacts["document_mappings"]["documents"]["00634"]
    rows = apply_document_mapping(spec, parse_filing(xml), D002_ROW, schema=artifacts["extract_schema"])
    fields = [r["fields"] for r in rows]
    person = next(f for f in fields if f.get("type") == "Person")
    assert person["birth_ym"] == "200001"
    assert person["ext_id"] == "00410915:이호재:200001"
    assert not any(f.get("rel_type") == "OFFICER_OF" for f in fields)
    assert any(f.get("rel_type") == "PERSON_HOLDS_STAKE" for f in fields)


def test_d002_corporate_reporter_emits_holds_stake_without_person(artifacts: Mapping[str, Any]) -> None:
    xml = (
        (ROOT / "pipeline/tests/fixtures/opendart/d002_00634.xml")
        .read_text(encoding="utf-8")
        .replace('AUNIT="IFR_TP" AUNITVALUE="D">개인(국내)', 'AUNIT="IFR_TP" AUNITVALUE="I">국내법인')
        .replace(">이호재<", ">(주)비앤피주성<")
        .replace(">541111<", ">104-86-46656<")
        .replace('AUNIT="STF_RYN" AUNITVALUE="Y">등기임원', 'AUNIT="STF_RYN" AUNITVALUE="98">-')
        .replace(">이사<", ">-<")
    )
    spec = artifacts["document_mappings"]["documents"]["00634"]
    rows = apply_document_mapping(spec, parse_filing(xml), D002_ROW, schema=artifacts["extract_schema"])
    fields = [r["fields"] for r in rows]
    orgs = [f for f in fields if f.get("type") == "Organization"]
    assert orgs[1] == {
        "type": "Organization",
        "ext_id": "I:104-86-46656",
        "name": "(주)비앤피주성",
        "bizr_no": "1048646656",
    }
    assert not any(f.get("type") == "Person" or f.get("rel_type") == "OFFICER_OF" for f in fields)
    stake = [f for f in fields if f.get("rel_type") == "HOLDS_STAKE"]
    assert stake == [
        {
            "rel_type": "HOLDS_STAKE",
            "from_type": "Organization",
            "to_type": "Organization",
            "from_keys": {"ext_id": "I:104-86-46656"},
            "to_keys": {"ext_id": "00410915"},
            "holder_role": "사실상지배주주",
            "as_of": "20260921",
            "canonical_source": "D002",
        }
    ]
