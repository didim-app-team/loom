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


@pytest.mark.parametrize(
    "noise",
    [
        "<P><NICE 신용평가 신용등급별 정의>-장기</P>",
        "<P><NK세포의 항암 작용 기전></P>",
        "<P>IEA의 <Global Hydrogen Review 2024>에 따르면</P>",
        "<TD>미 <Daniel S. Chen, Immunity 39</TD>",
        "<P>본 보고서의 <III. 재무에 관한 사항 - 3. 주석> 참조</P>",
        '<TABLE><TR><TH WIDTH="291" ENG=""Shenzhen Co., Ltd.">심천(유)</TH></TR></TABLE>',
        '<TABLE><TR><TE ENG="Provision for Losses"" VALIGN="MIDDLE">충당부채</TE></TR></TABLE>',
        '<TABLE><TR><TD WIDTH="614" ENG="※ the entity’s "projected quantity." According to law">※ 예정</TD></TR></TABLE>',
    ],
)
def test_parse_filing_tolerates_angle_bracket_text_and_doubled_quote(noise: str) -> None:
    xml = XML.replace("<BODY>", f"<BODY>{noise}", 1)
    filing = parse_filing(xml)
    assert filing.acode == "12020"
    assert len(filing.rows("DSM_NM")) == 3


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


A003_ROW = {
    "corp_code": "00100000",
    "corp_name": "예시전자",
    "report_nm": "분기보고서 (2026.09)",
    "rcept_no": "20261113000001",
    "rcept_dt": "20261113",
}


@pytest.mark.parametrize("acode", ["11011", "11012", "11013"])
def test_periodic_report_officer_table_emits_officer_of(artifacts: Mapping[str, Any], acode: str) -> None:
    xml = (
        (ROOT / "pipeline/tests/fixtures/opendart/a003_11013.xml")
        .read_text(encoding="utf-8")
        .replace('ACODE="11013"', f'ACODE="{acode}"')
    )
    filing = parse_filing(xml)
    spec = artifacts["document_mappings"]["documents"][acode]
    rows = apply_document_mapping(spec, filing, A003_ROW, schema=artifacts["extract_schema"])
    fields = [r["fields"] for r in rows]

    persons = [f for f in fields if f.get("type") == "Person"]
    # 주주표(D-0-7-0-0)의 SH5_NM_T 행은 SH5_LEV가 없어 임원으로 읽지 않는다
    assert persons == [
        {"type": "Person", "ext_id": "00100000:홍길동:196201", "name": "홍길동", "birth_ym": "196201", "sex": "남"},
        {"type": "Person", "ext_id": "00100000:김예시:197511", "name": "김예시", "birth_ym": "197511", "sex": "여"},
    ]
    officer = [f for f in fields if f.get("rel_type") == "OFFICER_OF"]
    assert officer == [
        {
            "rel_type": "OFFICER_OF",
            "from_type": "Person",
            "to_type": "Organization",
            "from_keys": {"ext_id": "00100000:홍길동:196201"},
            "to_keys": {"ext_id": "00100000"},
            "position": "대표이사",
            "registered": True,
            "full_time": True,
            "term_end": "20280330",
            "status": "현직",
            "source": acode,
        },
        {
            "rel_type": "OFFICER_OF",
            "from_type": "Person",
            "to_type": "Organization",
            "from_keys": {"ext_id": "00100000:김예시:197511"},
            "to_keys": {"ext_id": "00100000"},
            "position": "상무",
            "registered": False,
            "full_time": False,
            "status": "현직",
            "source": acode,
        },
    ]
    assert [f["ext_id"] for f in fields if f.get("type") == "Filing"] == ["20261113000001"]


@pytest.mark.parametrize("code", ["5", "8"])  # 5 기타비상무이사 · 8 집행임원(상법 §317 등기)
def test_periodic_report_other_registered_codes(artifacts: Mapping[str, Any], code: str) -> None:
    xml = (
        (ROOT / "pipeline/tests/fixtures/opendart/a003_11013.xml")
        .read_text(encoding="utf-8")
        .replace('AUNITVALUE="2" ENG="Unregistered"', f'AUNITVALUE="{code}" ENG="Other"')
    )
    spec = artifacts["document_mappings"]["documents"]["11013"]
    rows = apply_document_mapping(spec, parse_filing(xml), A003_ROW, schema=artifacts["extract_schema"])
    officer = [r["fields"] for r in rows if r["fields"].get("rel_type") == "OFFICER_OF"]
    assert [(o["position"], o["registered"], o["full_time"]) for o in officer] == [
        ("대표이사", True, True),
        ("상무", True, False),
    ]


def test_periodic_report_unknown_registration_code_skips_officer_edge(artifacts: Mapping[str, Any]) -> None:
    xml = (
        (ROOT / "pipeline/tests/fixtures/opendart/a003_11013.xml")
        .read_text(encoding="utf-8")
        .replace('AUNITVALUE="2" ENG="Unregistered"', 'AUNITVALUE="7" ENG="Unknown"')
    )
    spec = artifacts["document_mappings"]["documents"]["11013"]
    rows = apply_document_mapping(spec, parse_filing(xml), A003_ROW, schema=artifacts["extract_schema"])
    officer = [r["fields"] for r in rows if r["fields"].get("rel_type") == "OFFICER_OF"]
    assert [o["from_keys"]["ext_id"] for o in officer] == ["00100000:홍길동:196201"]


def _a003_fields(artifacts: Mapping[str, Any], xml: str | None = None) -> list[dict[str, Any]]:
    xml = xml or (ROOT / "pipeline/tests/fixtures/opendart/a003_11013.xml").read_text(encoding="utf-8")
    spec = artifacts["document_mappings"]["documents"]["11013"]
    rows = apply_document_mapping(spec, parse_filing(xml), A003_ROW, schema=artifacts["extract_schema"])
    return [r["fields"] for r in rows]


def test_periodic_report_group_and_domestic_affiliates(artifacts: Mapping[str, Any]) -> None:
    fields = _a003_fields(artifacts)
    assert [f for f in fields if f.get("type") == "BusinessGroup"] == [
        {"type": "BusinessGroup", "ext_id": "예시그룹", "name": "(주)예시그룹"}
    ]
    # 계열회사 키 = 법인등록번호 13자리. 해외 등록번호 형식은 추측하지 않고 건너뛴다
    affiliates = [f for f in fields if f.get("type") == "Organization" and f.get("jurir_no")]
    assert affiliates == [
        {"type": "Organization", "ext_id": "1101110000001", "name": "예시전자(주)", "jurir_no": "1101110000001"},
        {"type": "Organization", "ext_id": "1101110000002", "name": "예시물산(주)", "jurir_no": "1101110000002"},
    ]
    members = [f for f in fields if f.get("rel_type") == "MEMBER_OF_GROUP"]
    assert [m["from_keys"]["ext_id"] for m in members] == ["00100000", "1101110000001", "1101110000002"]
    assert all(m["to_keys"] == {"ext_id": "예시그룹"} and m["as_of"] == "20261113" for m in members)


def test_periodic_report_without_group_emits_no_membership(artifacts: Mapping[str, Any]) -> None:
    xml = (ROOT / "pipeline/tests/fixtures/opendart/a003_11013.xml").read_text(encoding="utf-8").replace(">(주)예시그룹<", ">-<")
    fields = _a003_fields(artifacts, xml)
    assert not any(f.get("type") == "BusinessGroup" or f.get("rel_type") == "MEMBER_OF_GROUP" for f in fields)


def test_periodic_report_current_period_auditor(artifacts: Mapping[str, Any]) -> None:
    fields = _a003_fields(artifacts)
    # 감사인·기업집단 키 = 정규화 이름(공백·법인격·끝 괄호 주석 제거), name은 원문
    assert [f for f in fields if f.get("type") == "Organization" and f["ext_id"].endswith("회계법인")] == [
        {"type": "Organization", "ext_id": "가나회계법인", "name": "가나 회계법인(*1)"}
    ]
    assert [f for f in fields if f.get("rel_type") == "AUDITED_BY"] == [
        {
            "rel_type": "AUDITED_BY",
            "from_type": "Organization",
            "to_type": "Organization",
            "from_keys": {"ext_id": "00100000"},
            "to_keys": {"ext_id": "가나회계법인"},
            "fiscal_year": "제12기 3분기(당분기)",
            "opinion": "적정의견",
        }
    ]


@pytest.mark.parametrize(
    ("raw", "norm"),
    [
        ("삼정 회계법인", "삼정회계법인"),
        ("대주회계법인(*1)", "대주회계법인"),
        ("대성회계법인(구, 대성삼경회계법인)", "대성회계법인"),
        ("(주)씨티씨바이오(110111-1227077)", "씨티씨바이오"),
        ("에스브이인베스트먼트(주)(107-86-77065)", "에스브이인베스트먼트"),
        ("㈜농심", "농심"),
        ("신성통상 주식회사", "신성통상"),
        ("KPMG MALAYSIA", "kpmgmalaysia"),
        ("KCP (엔에이치한국사이버결제 (주)) ※1", "kcp"),
        ("DB손해보험㈜ 註1)", "db손해보험"),
        ("주식회사 태림 주1)", "태림"),
        ("베트남 현지법인(Pinetree Securities Coporation) 주4) 주5)", "베트남현지법인"),
        ("엔에이치투자증권현대얼터너티브제1호(가칭) 주1)", "엔에이치투자증권현대얼터너티브제1호"),
        ("(주)리씨엠바이오*2", "리씨엠바이오"),
        ("SVIC 81호 생산적금융신기술사업투자조합", "svic81호생산적금융신기술사업투자조합"),
        ("임성기외 4인", "임성기"),
        ("케이비엔홀딩스 주식회사 외 4인", "케이비엔홀딩스"),
        ("대주단 외 3개사", "대주단"),
        ("홍길동 외 12명", "홍길동"),
    ],
)
def test_norm_org_name(raw: str, norm: str) -> None:
    from pipeline.opendart.doc_mapping import normalize_org_name

    assert normalize_org_name(raw) == norm


D001_ROW = {
    "corp_code": "00100000",
    "corp_name": "예시전자",
    "report_nm": "주식등의대량보유상황보고서(일반)",
    "rcept_no": "20261217000598",
    "rcept_dt": "20261217",
}


def _d001_fields(artifacts: Mapping[str, Any], xml: str | None = None, acode: str = "00636") -> list[dict[str, Any]]:
    xml = xml or (ROOT / "pipeline/tests/fixtures/opendart/d001_00636.xml").read_text(encoding="utf-8")
    xml = xml.replace('ACODE="00636"', f'ACODE="{acode}"')
    spec = artifacts["document_mappings"]["documents"][acode]
    rows = apply_document_mapping(spec, parse_filing(xml), D001_ROW, schema=artifacts["extract_schema"])
    return [r["fields"] for r in rows]


def _edge(fields: list[dict[str, Any]], rel: str) -> list[tuple[str, str, dict[str, Any]]]:
    out = []
    for f in fields:
        if f.get("rel_type") == rel:
            props = {k: v for k, v in f.items() if k not in ("rel_type", "from_type", "to_type", "from_keys", "to_keys")}
            out.append((f["from_keys"]["ext_id"], f["to_keys"]["ext_id"], props))
    return out


@pytest.mark.parametrize("acode", ["00636", "00637"])
def test_d001_person_reporter_and_special_relations(artifacts: Mapping[str, Any], acode: str) -> None:
    fields = _d001_fields(artifacts, acode=acode)
    assert [f for f in fields if f.get("type") == "Person"] == [
        {"type": "Person", "ext_id": "00100000:홍길동:196802", "name": "홍길동", "birth_ym": "196802"},
        {"type": "Person", "ext_id": "00100000:홍아들:199501", "name": "홍아들", "birth_ym": "199501"},
    ]
    assert {"type": "Organization", "ext_id": "I:101-87-04843", "name": "(주)예시홀딩스", "bizr_no": "1018704843"} in fields
    # 수량·비율은 puppy major_stock 정본 → 관계·사유만
    assert _edge(fields, "PERSON_HOLDS_STAKE") == [
        ("00100000:홍길동:196802", "00100000", {"as_of": "20261217", "reason": "유상증자납입", "canonical_source": "D001"}),
        ("00100000:홍아들:199501", "00100000", {"holder_role": "특별관계자", "as_of": "20261217", "canonical_source": "D001"}),
    ]
    assert _edge(fields, "HOLDS_STAKE") == [
        ("I:101-87-04843", "00100000", {"holder_role": "특별관계자", "as_of": "20261217", "canonical_source": "D001"}),
    ]
    assert _edge(fields, "RELATED_PERSON") == [("00100000:홍길동:196802", "00100000:홍아들:199501", {"relation": "친인척"})]


def test_d001_corporate_reporter(artifacts: Mapping[str, Any]) -> None:
    xml = (
        (ROOT / "pipeline/tests/fixtures/opendart/d001_00636.xml")
        .read_text(encoding="utf-8")
        .replace('AUNIT="CRP_TP" AUNITVALUE="D">개인(국내)', 'AUNIT="CRP_TP" AUNITVALUE="C">민법상 조합')
        .replace(">홍길동<", ">에스엔디코1호조합<")
        .replace(">680228<", ">565-80-04067<")
    )
    fields = _d001_fields(artifacts, xml)
    assert {"type": "Organization", "ext_id": "C:565-80-04067", "name": "에스엔디코1호조합", "bizr_no": "5658004067"} in fields
    assert ("C:565-80-04067", "00100000", {"as_of": "20261217", "reason": "유상증자납입", "canonical_source": "D001"}) in _edge(
        fields, "HOLDS_STAKE"
    )
    assert not any(f.get("ext_id", "").startswith("00100000:에스엔디코") for f in fields)
    assert _edge(fields, "RELATED_PERSON") == []


def test_merger_decision_event_and_counterparty(artifacts: Mapping[str, Any]) -> None:
    xml = (ROOT / "pipeline/tests/fixtures/opendart/b001_11344.xml").read_text(encoding="utf-8")
    spec = artifacts["document_mappings"]["documents"]["11344"]
    row = {**A003_ROW, "report_nm": "주요사항보고서(회사합병결정)", "rcept_no": "20261021000001", "rcept_dt": "20261021"}
    fields = [r["fields"] for r in apply_document_mapping(spec, parse_filing(xml), row, schema=artifacts["extract_schema"])]
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": "합병|00100000|20261231", "name": "회사합병", "kind": "합병", "event_date": "20261231"}
    ]
    # 존속·소멸 구분 코드가 없어(합병방법은 서술) 방향(ABSORBED_BY)은 만들지 않는다. 상대 회사 키 = 정규화 이름
    assert {"type": "Organization", "ext_id": "예시물산", "name": "예시물산(주)"} in fields
    assert _edge(fields, "ORG_PARTICIPATES_IN") == [
        ("00100000", "합병|00100000|20261231", {"role": "보고자"}),
        ("예시물산", "합병|00100000|20261231", {"role": "합병상대"}),
    ]
    assert _edge(fields, "DISCLOSES") == [("20261021000001", "합병|00100000|20261231", {})]
    assert not _edge(fields, "ABSORBED_BY")


F001_XML = (ROOT / "pipeline/tests/fixtures/opendart/f001_00760.xml").read_text(encoding="utf-8")


def test_parse_filing_reads_summary_extraction_codes() -> None:
    filing = parse_filing(F001_XML)
    assert filing.first("AUDIT_CIK") == ("00260116", "00260116")
    assert filing.first("SUB_PERIODTO") == ("20260630", "2026년 06월 30일")


def test_audit_report_auditor_by_corp_code(artifacts: Mapping[str, Any]) -> None:
    spec = artifacts["document_mappings"]["documents"]["00760"]
    row = {**A003_ROW, "report_nm": "감사보고서 (2026.06)", "rcept_no": "20261216000456", "rcept_dt": "20261216"}
    fields = [r["fields"] for r in apply_document_mapping(spec, parse_filing(F001_XML), row, schema=artifacts["extract_schema"])]
    assert {"type": "Organization", "ext_id": "00100000", "name": "예시전자", "jurir_no": "1101110000001"} in fields
    assert {"type": "Organization", "ext_id": "00260116"} in fields
    # 의견 코드는 100000000000(=적정)만 확인됨 → 원값 보존
    assert _edge(fields, "AUDITED_BY") == [
        ("00100000", "00260116", {"fiscal_year": "20250701-20260630", "opinion": "100000000000"})
    ]
    assert _edge(fields, "FILED_BY") == [("20261216000456", "00100000", {"form": "감사보고서 (2026.06)"})]


J004_XML = (ROOT / "pipeline/tests/fixtures/opendart/j004_80621.xml").read_text(encoding="utf-8")
J004_ROW = {**A003_ROW, "report_nm": "[기재정정]기업집단현황공시", "rcept_no": "20261202000001", "rcept_dt": "20261202"}
J004_SPEC = {
    "labels": {"J4_BG_NM": "기업집단명"},
    "tables": [
        {
            "section": "D-0-6-14-0",
            "header": ["채무보증 받은 자", "채권자"],
            "columns": {"J4_TO": "채무보증 받은 자#2", "J4_CRED": "채권자", "J4_AMT": "채무보증금액", "J4_PERIOD": "채무보증기간"},
            "skip": ["소 계", "해당사항 없음"],
            "amount_unit": {"columns": ["J4_AMT"], "units": {"백만원": 1000000, "천원": 1000}},
        }
    ],
    "emit": [],
}


def _virtual(spec: Mapping[str, Any], xml: str = J004_XML) -> list[dict[str, tuple[str, str]]]:
    from pipeline.opendart.doc_mapping import virtual_rows

    return virtual_rows(spec, parse_filing(xml))


def test_virtual_rows_label_and_expanded_table() -> None:
    rows = _virtual(J004_SPEC)
    assert rows[0] == {"J4_BG_NM": ("가나", "가나")}
    # 정정 전(CORRECTION) 표·소계 행 제외, ROWSPAN/COLSPAN 펼침, 단위 백만원 → 원
    assert [{k: v[0] for k, v in r.items()} for r in rows[1:]] == [
        {"J4_TO": "GANA USA Corporation", "J4_CRED": "다라은행", "J4_AMT": "6683000000", "J4_PERIOD": "2026.03.25~2027.08.21"},
        {"J4_TO": "GANA India Ltd.", "J4_CRED": "마바은행", "J4_AMT": "50369000000", "J4_PERIOD": "2026.03.25~2027.03.25"},
    ]


def test_virtual_rows_without_section_reads_correction_table_too() -> None:
    spec = {**J004_SPEC, "tables": [{**J004_SPEC["tables"][0], "section": None}]}
    assert len(_virtual(spec)) == 1 + 3


def test_virtual_rows_unknown_or_mixed_unit_gives_null_amount() -> None:
    rows = _virtual(J004_SPEC, J004_XML.replace("단위 : 백만원)</TD></TR></TBODY></TABLE>\n<TABLE>\n<THEAD><TR>\n<TH COLSPAN", "단위 : 천USD)</TD></TR></TBODY></TABLE>\n<TABLE>\n<THEAD><TR>\n<TH COLSPAN"))
    assert [r["J4_AMT"] for r in rows[1:]] == [("", ""), ("", "")]


def test_j004_group_membership_and_guarantees(artifacts: Mapping[str, Any]) -> None:
    spec = artifacts["document_mappings"]["documents"]["80621"]
    fields = [r["fields"] for r in apply_document_mapping(spec, parse_filing(J004_XML), J004_ROW, schema=artifacts["extract_schema"])]
    assert {"type": "BusinessGroup", "ext_id": "가나", "name": "가나"} in fields
    assert _edge(fields, "MEMBER_OF_GROUP") == [("00999999", "가나", {"as_of": "20261202"})]
    ev1 = "채무보증|00999999|ganausacorporation|다라은행|2026.03.25~2027.08.21"
    ev2 = "채무보증|00999999|ganaindialtd|마바은행|2026.03.25~2027.03.25"
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": ev1, "name": "채무보증", "kind": "채무보증", "amount": 6683000000.0},
        {"type": "CorporateEvent", "ext_id": ev2, "name": "채무보증", "kind": "채무보증", "amount": 50369000000.0},
    ]
    assert sorted(_edge(fields, "ORG_PARTICIPATES_IN")) == sorted(
        [
            ("00999999", ev1, {"role": "보증인"}),
            ("ganausacorporation", ev1, {"role": "피보증인"}),
            ("다라은행", ev1, {"role": "채권자"}),
            ("00999999", ev2, {"role": "보증인"}),
            ("ganaindialtd", ev2, {"role": "피보증인"}),
            ("마바은행", ev2, {"role": "채권자"}),
        ]
    )
    assert _edge(fields, "DISCLOSES") == [("20261202000001", ev1, {}), ("20261202000001", ev2, {})]


J001_XML = (ROOT / "pipeline/tests/fixtures/opendart/j001_80718.xml").read_text(encoding="utf-8")
J001_ROW = {**A003_ROW, "report_nm": "특수관계인으로부터자금차입", "rcept_no": "20261208000001", "rcept_dt": "20261208"}


def test_labels_ignore_numbering_use_physical_next_cell_and_priority() -> None:
    spec = {
        "labels": {
            "J1_TYPE": "차입유형",
            "J1_CP": ["거래상대방", "차입처"],
            "J1_REL": "회사와의 관계",
            "J1_AMT": "차입금액",
        },
        "amount_unit": {"codes": ["J1_AMT"], "units": {"백만원": 1000000}},
        "emit": [],
    }
    from pipeline.opendart.doc_mapping import virtual_rows

    assert virtual_rows(spec, parse_filing(J001_XML)) == [
        {
            "J1_TYPE": ("단기차입금", "단기차입금"),
            "J1_CP": ("(주)가나홀딩스", "(주)가나홀딩스"),
            "J1_REL": ("계열회사", "계열회사"),
            "J1_AMT": ("5500000000", "5500000000"),
        }
    ]


@pytest.mark.parametrize(
    ("raw", "ymd"),
    [("2026.12.04", "20261204"), ("2026.1.4.", "20260104"), ("2026-12-04", "20261204"), ("2026 년 11 월 18 일", "20261118"),
     ("'26.12.04", "20261204"), ("26.12.17", "20261217"), ("-", None), ("2027.01.15.(예정)", None)],
)
def test_date_interpolation(raw: str, ymd: str | None) -> None:
    from pipeline.opendart.doc_mapping import to_ymd

    assert to_ymd(raw) == ymd


def test_j001_shared_mapping_borrowing(artifacts: Mapping[str, Any]) -> None:
    spec = artifacts["document_mappings"]["documents"]["80718"]
    fields = [r["fields"] for r in apply_document_mapping(spec, parse_filing(J001_XML), J001_ROW, schema=artifacts["extract_schema"])]
    ev = "특수관계인으로부터자금차입|00888888|가나홀딩스|20261204"
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": ev, "name": "특수관계인으로부터자금차입", "kind": "특수관계인으로부터자금차입",
         "event_date": "20261204", "amount": 5500000000.0}
    ]
    assert sorted(_edge(fields, "ORG_PARTICIPATES_IN")) == [("00888888", ev, {"role": "보고자"}), ("가나홀딩스", ev, {"role": "거래상대방"})]
    assert _edge(fields, "DISCLOSES") == [("20261208000001", ev, {})]
    # 회사와의 관계 = 계열회사 → 상대도 같은 기업집단
    assert sorted(_edge(fields, "MEMBER_OF_GROUP")) == [("00888888", "가나", {"as_of": "20261208"}), ("가나홀딩스", "가나", {"as_of": "20261208"})]


def test_j001_non_affiliate_counterparty_has_no_membership(artifacts: Mapping[str, Any]) -> None:
    spec = artifacts["document_mappings"]["documents"]["80718"]
    xml = J001_XML.replace("<TD>계열회사</TD>", "<TD>비계열회사</TD>")
    fields = [r["fields"] for r in apply_document_mapping(spec, parse_filing(xml), J001_ROW, schema=artifacts["extract_schema"])]
    assert _edge(fields, "MEMBER_OF_GROUP") == [("00888888", "가나", {"as_of": "20261208"})]


def _j001_goods_fields(artifacts: Mapping[str, Any], acode: str) -> list[dict[str, Any]]:
    xml = (ROOT / f"pipeline/tests/fixtures/opendart/j001_{acode}.xml").read_text(encoding="utf-8")
    spec = artifacts["document_mappings"]["documents"][acode]
    row = {**J001_ROW, "rcept_no": "20261216000001", "rcept_dt": "20261216"}
    return [r["fields"] for r in apply_document_mapping(spec, parse_filing(xml), row, schema=artifacts["extract_schema"])]


def test_td_header_table_stops_at_until_row() -> None:
    from pipeline.opendart.doc_mapping import virtual_rows

    xml = (ROOT / "pipeline/tests/fixtures/opendart/j001_80703.xml").read_text(encoding="utf-8")
    spec = {
        "tables": [
            {
                "header": ["거래상대방(동일인 등 출자계열회사)", "합계액(D=B+C)"],
                "columns": {"J2_CP": "거래상대방(동일인 등 출자계열회사)", "J2_AMT": "합계액(D=B+C)"},
                "until": ["상품ㆍ용역 거래내역"],
            }
        ],
        "emit": [],
    }
    assert virtual_rows(spec, parse_filing(xml)) == [
        {"J2_CP": ("가나홀딩스(주)",) * 2, "J2_AMT": ("2,713",) * 2},
        {"J2_CP": ("가나물류(주)",) * 2, "J2_AMT": ("1,000",) * 2},
    ]


def test_goods_services_counterparty_rows(artifacts: Mapping[str, Any]) -> None:
    fields = _j001_goods_fields(artifacts, "80703")
    kind = "동일인등출자계열회사와의상품ㆍ용역거래변경"
    ev1, ev2 = f"{kind}|00777777|가나홀딩스|2027010120271231", f"{kind}|00777777|가나물류|2027010120271231"
    assert [(f["ext_id"], f.get("amount")) for f in fields if f.get("type") == "CorporateEvent"] == [
        (ev1, 2713000000.0),
        (ev2, 1000000000.0),
    ]
    assert ("가나물류", ev2, {"role": "거래상대방"}) in _edge(fields, "ORG_PARTICIPATES_IN")
    # 동일인등출자계열회사 = 정의상 같은 기업집단
    assert ("가나물류", "가나", {"as_of": "20261216"}) in _edge(fields, "MEMBER_OF_GROUP")


def test_goods_services_quarterly_rows_use_label_counterparty(artifacts: Mapping[str, Any]) -> None:
    fields = _j001_goods_fields(artifacts, "80702")
    kind = "동일인등출자계열회사와의상품ㆍ용역거래"
    events = [f for f in fields if f.get("type") == "CorporateEvent"]
    assert [(f["ext_id"], f["name"], f.get("amount")) for f in events] == [
        (f"{kind}|00777777|가나홀딩스|2027년14분기", f"{kind} 2027년 1/4 분기", 13703000000.0),
        (f"{kind}|00777777|가나홀딩스|2027년24분기", f"{kind} 2027년 2/4 분기", 16048000000.0),
    ]
    assert {"type": "Organization", "ext_id": "가나홀딩스", "name": "가나홀딩스(주)"} in fields
    assert not any(f.get("name") == "매출액(B)" for f in fields)


def test_goods_services_without_board_date_keeps_event(artifacts: Mapping[str, Any]) -> None:
    xml = (ROOT / "pipeline/tests/fixtures/opendart/j001_80703.xml").read_text(encoding="utf-8")
    xml = xml.replace('<TD ROWSPAN="2">2026.12.16</TD>', '<TD ROWSPAN="2">-</TD>')
    spec = artifacts["document_mappings"]["documents"]["80703"]
    fields = [r["fields"] for r in apply_document_mapping(spec, parse_filing(xml), J001_ROW, schema=artifacts["extract_schema"])]
    events = [f for f in fields if f.get("type") == "CorporateEvent"]
    assert len(events) == 2 and not any("event_date" in f for f in events)


def test_label_alternatives_skip_null_values() -> None:
    from pipeline.opendart.doc_mapping import virtual_rows

    xml = J001_XML.replace("'26.12.04", "-")
    spec = {"labels": {"J1_KEY": ["이사회의결일", "계약체결일"]}, "emit": []}
    assert virtual_rows(spec, parse_filing(xml)) == [{"J1_KEY": ("2026.12.07", "2026.12.07")}]


def test_j001_without_board_date_keeps_event_without_date(artifacts: Mapping[str, Any]) -> None:
    spec = artifacts["document_mappings"]["documents"]["80718"]
    xml = J001_XML.replace("'26.12.04", "-")
    fields = [r["fields"] for r in apply_document_mapping(spec, parse_filing(xml), J001_ROW, schema=artifacts["extract_schema"])]
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": "특수관계인으로부터자금차입|00888888|가나홀딩스|20261207",
         "name": "특수관계인으로부터자금차입", "kind": "특수관계인으로부터자금차입", "amount": 5500000000.0}
    ]


@pytest.mark.parametrize("raw", ["거래상대방", "1. 거래상대방", ". 거래상대방", "가. 거래상대방", "(1) 거래상대방", "- 거래상대방", "※ 거래상대방 :"])
def test_label_key_ignores_numbering(raw: str) -> None:
    from pipeline.opendart.doc_mapping import _label_key

    assert _label_key(raw) == "거래상대방"


@pytest.mark.parametrize("acode", ["80712", "80710"])
def test_private_bond_issue_per_subscriber(artifacts: Mapping[str, Any], acode: str) -> None:
    xml = (ROOT / "pipeline/tests/fixtures/opendart/j001_80712.xml").read_text(encoding="utf-8").replace('ACODE="80712"', f'ACODE="{acode}"')
    spec = artifacts["document_mappings"]["documents"][acode]
    row = {**J001_ROW, "rcept_no": "20261116000001", "rcept_dt": "20261116"}
    fields = [r["fields"] for r in apply_document_mapping(spec, parse_filing(xml), row, schema=artifacts["extract_schema"])]
    kind = "특수관계인에대한사모사채발행의결"
    ev1, ev2 = f"{kind}|00666666|가나캐피탈|20261112", f"{kind}|00666666|다라투자|20261112"
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": ev1, "name": kind, "kind": kind, "event_date": "20261112", "amount": 30000000000.0},
        {"type": "CorporateEvent", "ext_id": ev2, "name": kind, "kind": kind, "event_date": "20261112", "amount": 10000000000.0},
    ]
    assert ("다라투자", ev2, {"role": "거래상대방"}) in _edge(fields, "ORG_PARTICIPATES_IN")
    # 계열회사인 인수자만 같은 기업집단
    assert sorted(_edge(fields, "MEMBER_OF_GROUP")) == [("00666666", "가나", {"as_of": "20261116"}), ("가나캐피탈", "가나", {"as_of": "20261116"})]


def test_terms_financial_transactions_one_event_per_product_row(artifacts: Mapping[str, Any]) -> None:
    xml = (ROOT / "pipeline/tests/fixtures/opendart/j001_80757.xml").read_text(encoding="utf-8")
    spec = artifacts["document_mappings"]["documents"]["80757"]
    row = {**J001_ROW, "rcept_no": "20261126000001", "rcept_dt": "20261126"}
    fields = [r["fields"] for r in apply_document_mapping(spec, parse_filing(xml), row, schema=artifacts["extract_schema"])]
    kind = "약관에의한금융거래시계열금융회사의거래상대방의공시"
    base = f"{kind}|00777777|"
    events = [f for f in fields if f.get("type") == "CorporateEvent"]
    # 소계·총계 행 제외, 운용자금 또는 조달자금 중 값 있는 쪽(억 원 → 원), 의결일 = 이사회 의결일
    assert [(e["ext_id"], e["amount"]) for e in events] == [
        (f"{base}나다은행|예금|정기예금|2027.01.01.~2027.03.31.|20261125", 150000000000.0),
        (f"{base}나다은행|예금|외화예금(정기예금)|2027.01.01.~2027.03.31.|20261125", 268800000000.0),
        (f"{base}나다은행|대출|무역금융|2027.01.01.~2027.03.31.|20261125", 300000000000.0),
        (f"{base}라마투자증권|공모사채|공모사채|2027.01.01. ~2027.03.31.|20261125", 30000000000.0),
    ]
    assert {e["event_date"] for e in events} == {"20261125"}
    assert ("라마투자증권", events[3]["ext_id"], {"role": "거래상대방"}) in _edge(fields, "ORG_PARTICIPATES_IN")
    # 행마다 같은 소속 엣지가 나오지만 키가 같아 적재 시 하나로 합쳐진다
    assert {(f, t) for f, t, _ in _edge(fields, "MEMBER_OF_GROUP")} == {("00777777", "가나"), ("나다은행", "가나"), ("라마투자증권", "가나")}


def test_terms_financial_transactions_unit_won_only_and_period_in_key(artifacts: Mapping[str, Any]) -> None:
    xml = (ROOT / "pipeline/tests/fixtures/opendart/j001_80757.xml").read_text(encoding="utf-8").replace("(단위 : 억 원, %)", "(단위 : 억 원)")
    # 거래예정기간이 키에 들어간다(같은 상대·상품이 분기별 행으로 이어지는 서식 대비)
    xml = xml.replace("2027.01.01.~2027.03.31.</TD><TD ROWSPAN=\"3\">", "2027.04.01.~2027.06.30.</TD><TD ROWSPAN=\"3\">")
    spec = artifacts["document_mappings"]["documents"]["80757"]
    row = {**J001_ROW, "rcept_no": "20261126000002", "rcept_dt": "20261126"}
    events = [r["fields"] for r in apply_document_mapping(spec, parse_filing(xml), row, schema=artifacts["extract_schema"]) if r["fields"].get("type") == "CorporateEvent"]
    assert [e["amount"] for e in events] == [150000000000.0, 268800000000.0, 300000000000.0, 30000000000.0]
    assert len({e["ext_id"] for e in events}) == 4
    assert "2027.04.01.~2027.06.30." in events[0]["ext_id"]


def test_terms_financial_transactions_dash_product_falls_back_to_item(artifacts: Mapping[str, Any]) -> None:
    xml = (ROOT / "pipeline/tests/fixtures/opendart/j001_80757.xml").read_text(encoding="utf-8").replace("<TD>정기예금</TD>", "<TD>-</TD>")
    spec = artifacts["document_mappings"]["documents"]["80757"]
    row = {**J001_ROW, "rcept_no": "20261126000003", "rcept_dt": "20261126"}
    events = [r["fields"] for r in apply_document_mapping(spec, parse_filing(xml), row, schema=artifacts["extract_schema"]) if r["fields"].get("type") == "CorporateEvent"]
    assert len(events) == 4
    assert events[0]["ext_id"].endswith("|나다은행|예금|예금|2027.01.01.~2027.03.31.|20261125")


def test_periodic_report_career_cell_emits_llm_task_row(artifacts: Mapping[str, Any]) -> None:
    xml = (ROOT / "pipeline/tests/fixtures/opendart/a003_11013.xml").read_text(encoding="utf-8")
    spec = artifacts["document_mappings"]["documents"]["11013"]
    rows = apply_document_mapping(spec, parse_filing(xml), A003_ROW, schema=artifacts["extract_schema"])
    tasks = [r for r in rows if "_llm" in r["fields"]]
    # 김예시의 경력 셀은 "-"(null)이라 태스크가 없다
    assert len(tasks) == 1
    assert "예시전자 사외이사" in tasks[0]["text"] and "샘플화학 부사장" in tasks[0]["text"]
    assert tasks[0]["fields"] == {
        "_llm": {
            "relationship": "OFFICER_OF",
            "from_type": "Person",
            "from_keys": {"ext_id": "00100000:홍길동:196201"},
            "to_type": "Organization",
            "fill": ["position", "status"],
            "set": {"source": "LLM:11013"},
        }
    }


def test_merger_method_emits_pair_llm_task_row(artifacts: Mapping[str, Any]) -> None:
    xml = (ROOT / "pipeline/tests/fixtures/opendart/b001_11344.xml").read_text(encoding="utf-8")
    spec = artifacts["document_mappings"]["documents"]["11344"]
    rows = apply_document_mapping(spec, parse_filing(xml), {**A003_ROW, "rcept_no": "20261021000001"}, schema=artifacts["extract_schema"])
    tasks = [r for r in rows if "_llm" in r["fields"]]
    assert [t["text"] for t in tasks] == ["예시전자(주)가 예시물산(주)를 흡수합병"]
    assert tasks[0]["fields"] == {
        "_llm": {
            "relationship": "ABSORBED_BY",
            "from_type": "Organization",
            "to_type": "Organization",
            "fill": [],
            "set": {"effective_date": "20261231"},
        }
    }


I001_HTML = (ROOT / "pipeline/tests/fixtures/opendart/i001_stake_acq.html").read_text(encoding="utf-8")


def test_parse_html_filing_reads_title_form_and_table_cells() -> None:
    from pipeline.opendart.doc_mapping import parse_html_filing

    filing = parse_html_filing(I001_HTML)
    assert filing.acode == filing.form_name == "타법인주식및출자증권취득결정"
    trs = list(filing._root.iter("TR"))
    assert len(trs) == 12
    assert [c.get("ROWSPAN") for c in trs[0] if c.tag == "TD"][:1] == ["3"]


def test_html_stake_acquisition_emits_event_issuer_and_stake(artifacts: Mapping[str, Any]) -> None:
    from pipeline.opendart.doc_mapping import parse_html_filing

    spec = artifacts["document_mappings"]["documents"]["타법인주식및출자증권취득결정"]
    row = {**A003_ROW, "report_nm": "타법인주식및출자증권취득결정", "rcept_no": "20261214900001", "rcept_dt": "20261214"}
    fields = [r["fields"] for r in apply_document_mapping(spec, parse_html_filing(I001_HTML), row, schema=artifacts["extract_schema"])]
    event_id = "타법인주식및출자증권취득결정|예시전자|예시테크|20261214"
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": event_id, "name": "타법인주식및출자증권취득결정", "kind": "타법인주식및출자증권취득결정", "event_date": "20261214", "amount": 4999998052.0}
    ]
    assert {"type": "Organization", "ext_id": "예시테크", "name": "(주)예시테크"} in fields
    assert _edge(fields, "ORG_PARTICIPATES_IN") == [("00100000", event_id, {"role": "양수"}), ("예시테크", event_id, {"role": "발행회사"})]
    assert _edge(fields, "HOLDS_STAKE") == [("00100000", "예시테크", {"ratio": 5.44, "as_of": "20261222", "canonical_source": "I001"})]
    assert _edge(fields, "DISCLOSES") == [("20261214900001", event_id, {})]
    assert "타법인주식및출자증권취득결정(자율공시)" in artifacts["document_mappings"]["documents"]


def test_mapped_rows_fall_back_to_html(artifacts: Mapping[str, Any]) -> None:
    from pipeline.opendart.documents import _mapped_rows

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("20261214900001.xml", I001_HTML)
    row = {**A003_ROW, "report_nm": "타법인주식및출자증권취득결정", "rcept_no": "20261214900001", "rcept_dt": "20261214"}
    rows = _mapped_rows(buf.getvalue(), row, artifacts["document_mappings"]["documents"], artifacts["extract_schema"])
    assert rows and any(r["fields"].get("rel_type") == "HOLDS_STAKE" for r in rows)


def test_html_stake_acquisition_by_subsidiary_uses_subsidiary_as_acquirer(artifacts: Mapping[str, Any]) -> None:
    from pipeline.opendart.doc_mapping import parse_html_filing

    html = I001_HTML.replace(
        '<tbody>\n     <tr>\n      <td rowspan="3"',
        '<tbody>\n     <tr><td><span>자회사인</span></td><td><span>예시자회사㈜</span></td><td><span>의 주요경영사항신고</span></td></tr>\n     <tr>\n      <td rowspan="3"',
        1,
    ).replace("<td><span>회사명(국적)</span></td>", "<td><span>회사명</span></td>")
    spec = artifacts["document_mappings"]["documents"]["타법인주식및출자증권취득결정"]
    row = {**A003_ROW, "report_nm": "타법인주식및출자증권취득결정", "rcept_no": "20261214900001", "rcept_dt": "20261214"}
    fields = [r["fields"] for r in apply_document_mapping(spec, parse_html_filing(html), row, schema=artifacts["extract_schema"])]
    event_id = "타법인주식및출자증권취득결정|예시자회사|예시테크|20261214"
    assert _edge(fields, "HOLDS_STAKE") == [("예시자회사", "예시테크", {"ratio": 5.44, "as_of": "20261222", "canonical_source": "I001"})]
    assert _edge(fields, "ORG_PARTICIPATES_IN") == [("예시자회사", event_id, {"role": "양수"}), ("예시테크", event_id, {"role": "발행회사"})]


def test_html_stake_acquisition_subsidiary_title_variant(artifacts: Mapping[str, Any]) -> None:
    from pipeline.opendart.doc_mapping import parse_html_filing

    html = (
        I001_HTML.replace(
            "/타법인주식및출자증권취득결정/(2026.12.14)",
            "/타법인 주식 및 출자증권 취득결정(종속회사의 주요경영사항) /(2026.12.14)",
        ).replace(
            '<tbody>\n     <tr>\n      <td rowspan="3"',
            '<tbody>\n     <tr><td><span>종속회사인</span></td><td><span>Example Global Pte. Ltd.</span></td><td><span>의 주요경영사항 신고</span></td></tr>\n     <tr>\n      <td rowspan="3"',
            1,
        )
    )
    filing = parse_html_filing(html)
    assert filing.acode == "타법인주식및출자증권취득결정(종속회사의주요경영사항)"
    docs = artifacts["document_mappings"]["documents"]
    assert "타법인주식및출자증권취득결정(자율공시)(종속회사의주요경영사항)" in docs
    row = {**A003_ROW, "report_nm": "타법인주식및출자증권취득결정(종속회사의주요경영사항)", "rcept_no": "20261214900001", "rcept_dt": "20261214"}
    fields = [r["fields"] for r in apply_document_mapping(docs[filing.acode], filing, row, schema=artifacts["extract_schema"])]
    assert _edge(fields, "HOLDS_STAKE") == [("exampleglobalpteltd", "예시테크", {"ratio": 5.44, "as_of": "20261222", "canonical_source": "I001"})]


def test_html_correction_table_is_not_read_for_labels(artifacts: Mapping[str, Any]) -> None:
    from pipeline.opendart.doc_mapping import parse_html_filing

    correction = (
        '<table><tbody><tr><td>정정일자</td><td>2026-12-15</td></tr>'
        "<tr><td>4. 정정사항</td></tr><tr><td>정정항목</td><td>정정전</td><td>정정후</td></tr>"
        "<tr><td>6. 취득예정일자</td><td>2026-12-01</td><td>2026-12-22</td></tr></tbody></table>\n"
    )
    html = I001_HTML.replace('<table border="1" id="XFormD6_Form0_Table0">', correction + '<table border="1" id="XFormD6_Form0_Table0">', 1)
    filing = parse_html_filing(html)
    assert len(list(filing._root.iter("TR"))) == 12
    spec = artifacts["document_mappings"]["documents"]["타법인주식및출자증권취득결정"]
    row = {**A003_ROW, "report_nm": "[기재정정]타법인주식및출자증권취득결정", "rcept_no": "20261215900001", "rcept_dt": "20261215"}
    fields = [r["fields"] for r in apply_document_mapping(spec, filing, row, schema=artifacts["extract_schema"])]
    assert [s[2]["as_of"] for s in _edge(fields, "HOLDS_STAKE")] == ["20261222"]


def _xforms(form: str, rows: list[list[str]]) -> str:
    body = "".join("<tr>" + "".join(f"<td><span>{c}</span></td>" for c in r) + "</tr>" for r in rows)
    return f"<html><head><title>예시전자/{form}/(2026.12.14){form}</title></head><body><table><tbody>{body}</tbody></table></body></html>"


SUPPLY_ROWS = [
    ["1. 판매ㆍ공급계약 내용", "메모리반도체 공급"],
    ["2. 계약내역", "조건부 계약여부", "미해당"],
    ["계약금액 총액(원)", "6,091,248,000"],
    ["3. 계약상대방", "Example Communications LTD"],
    ["5. 계약기간", "시작일", "2026-10-13"],
    ["종료일", "2026-11-06"],
    ["8. 계약(수주)일자", "2026-10-13"],
]


def test_html_supply_contract_emits_event_and_parties(artifacts: Mapping[str, Any]) -> None:
    from pipeline.opendart.doc_mapping import parse_html_filing

    filing = parse_html_filing(_xforms("단일판매ㆍ공급계약체결", SUPPLY_ROWS))
    docs = artifacts["document_mappings"]["documents"]
    assert "단일판매ㆍ공급계약체결(자율공시)" in docs
    row = {**A003_ROW, "report_nm": "단일판매ㆍ공급계약체결", "rcept_no": "20261013900001", "rcept_dt": "20261013"}
    fields = [r["fields"] for r in apply_document_mapping(docs[filing.acode], filing, row, schema=artifacts["extract_schema"])]
    event_id = "단일판매ㆍ공급계약체결|예시전자|examplecommunicationsltd|20261013"
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": event_id, "name": "단일판매ㆍ공급계약체결", "kind": "단일판매ㆍ공급계약체결", "event_date": "20261013", "amount": 6091248000.0}
    ]
    assert _edge(fields, "ORG_PARTICIPATES_IN") == [
        ("00100000", event_id, {"role": "공급자"}),
        ("examplecommunicationsltd", event_id, {"role": "계약상대방"}),
    ]
    assert _edge(fields, "DISCLOSES") == [("20261013900001", event_id, {})]


def test_html_supply_contract_with_hidden_counterparty_keys_by_content(artifacts: Mapping[str, Any]) -> None:
    from pipeline.opendart.doc_mapping import parse_html_filing

    rows = [r if r[0] != "3. 계약상대방" else ["3. 계약상대방", "-"] for r in SUPPLY_ROWS]
    filing = parse_html_filing(_xforms("단일판매ㆍ공급계약체결", rows))
    row = {**A003_ROW, "report_nm": "단일판매ㆍ공급계약체결", "rcept_no": "20261013900001", "rcept_dt": "20261013"}
    fields = [r["fields"] for r in apply_document_mapping(artifacts["document_mappings"]["documents"][filing.acode], filing, row, schema=artifacts["extract_schema"])]
    assert [f["ext_id"] for f in fields if f.get("type") == "CorporateEvent"] == ["단일판매ㆍ공급계약체결|예시전자|메모리반도체공급|20261013"]
    assert [e[2]["role"] for e in _edge(fields, "ORG_PARTICIPATES_IN")] == ["공급자"]


def test_html_stake_disposal_emits_event_seller_and_issuer(artifacts: Mapping[str, Any]) -> None:
    from pipeline.opendart.doc_mapping import parse_html_filing

    rows = [
        ["자회사인", "예시자회사㈜", "의 주요경영사항신고"],
        ["1. 발행회사", "회사명(국적)", "(주)예시테크(대한민국)", "대표이사", "홍길동"],
        ["2. 처분내역", "처분주식수(주)", "750"],
        ["처분금액(원)", "351,268,500"],
        ["지분비율(%)", "-"],
        ["5. 처분예정일자", "2026-12-11"],
        ["6. 이사회결의일(결정일)", "2026-12-10"],
    ]
    filing = parse_html_filing(_xforms("타법인주식및출자증권처분결정(종속회사의주요경영사항)", rows))
    docs = artifacts["document_mappings"]["documents"]
    assert {"타법인주식및출자증권처분결정", "타법인주식및출자증권처분결정(자율공시)", "타법인주식및출자증권처분결정(자율공시)(종속회사의주요경영사항)"} <= set(docs)
    row = {**A003_ROW, "report_nm": "타법인주식및출자증권처분결정", "rcept_no": "20261211900001", "rcept_dt": "20261211"}
    fields = [r["fields"] for r in apply_document_mapping(docs[filing.acode], filing, row, schema=artifacts["extract_schema"])]
    event_id = "타법인주식및출자증권처분결정|예시자회사|예시테크|20261210"
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": event_id, "name": "타법인주식및출자증권처분결정", "kind": "타법인주식및출자증권처분결정", "event_date": "20261210", "amount": 351268500.0}
    ]
    assert _edge(fields, "ORG_PARTICIPATES_IN") == [("예시자회사", event_id, {"role": "양도"}), ("예시테크", event_id, {"role": "발행회사"})]
    assert _edge(fields, "HOLDS_STAKE") == []
    self_filed = parse_html_filing(_xforms("타법인주식및출자증권처분결정", rows[1:]))
    self_row = {**row, "corp_code": "00200000", "corp_name": "예시자회사㈜"}
    self_fields = [r["fields"] for r in apply_document_mapping(docs[self_filed.acode], self_filed, self_row, schema=artifacts["extract_schema"])]
    assert [f["ext_id"] for f in self_fields if f.get("type") == "CorporateEvent"] == [event_id]


def _xforms_fields(artifacts: Mapping[str, Any], form: str, rows: list[list[str]], **doc: str) -> list[dict[str, Any]]:
    from pipeline.opendart.doc_mapping import parse_html_filing

    filing = parse_html_filing(_xforms(form, rows))
    row = {**A003_ROW, "report_nm": form, "rcept_no": "20261214900001", "rcept_dt": "20261214", **doc}
    return [r["fields"] for r in apply_document_mapping(artifacts["document_mappings"]["documents"][filing.acode], filing, row, schema=artifacts["extract_schema"])]


def test_html_guarantee_emits_guarantor_debtor_and_creditor(artifacts: Mapping[str, Any]) -> None:
    rows = [
        ["1. 채무자", "예시씨엠에스주식회사"],
        ["- 회사와의 관계", "계열회사"],
        ["2. 채권자", "KDB산업은행"],
        ["3. 채무(차입)금액(원)", "30,000,000,000"],
        ["4. 채무보증내역", "채무보증금액(원)", "36,000,000,000"],
        ["6. 이사회결의일(결정일)", "2026-12-14"],
    ]
    assert "타인에대한채무보증결정(자율공시)" in artifacts["document_mappings"]["documents"]
    fields = _xforms_fields(artifacts, "타인에대한채무보증결정", rows)
    event_id = "타인에대한채무보증결정|예시전자|예시씨엠에스|20261214"
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": event_id, "name": "타인에대한채무보증결정", "kind": "타인에대한채무보증결정", "event_date": "20261214", "amount": 36000000000.0}
    ]
    assert _edge(fields, "ORG_PARTICIPATES_IN") == [
        ("00100000", event_id, {"role": "보증인"}),
        ("예시씨엠에스", event_id, {"role": "피보증인"}),
        ("kdb산업은행", event_id, {"role": "채권자"}),
    ]
    sub = _xforms_fields(artifacts, "타인에대한채무보증결정", [["자회사인", "예시자회사㈜", "의 주요경영사항신고"], *rows])
    assert _edge(sub, "ORG_PARTICIPATES_IN")[0] == ("예시자회사", "타인에대한채무보증결정|예시자회사|예시씨엠에스|20261214", {"role": "보증인"})


def test_html_collateral_emits_provider_debtor_and_creditor(artifacts: Mapping[str, Any]) -> None:
    rows = [
        ["1. 채무자", "인천예시터미널(주)"],
        ["2. 채권자", "대주단 (한국산업은행 외 1)"],
        ["4. 담보제공 내역", "담보설정금액(원)", "468,000,000,000"],
        ["6. 이사회결의일(결정일)", "2026-12-11"],
    ]
    fields = _xforms_fields(artifacts, "타인에대한담보제공결정", rows)
    event_id = "타인에대한담보제공결정|예시전자|인천예시터미널|20261211"
    assert [f["amount"] for f in fields if f.get("type") == "CorporateEvent"] == [468000000000.0]
    assert _edge(fields, "ORG_PARTICIPATES_IN") == [
        ("00100000", event_id, {"role": "담보제공자"}),
        ("인천예시터미널", event_id, {"role": "채무자"}),
        ("대주단", event_id, {"role": "채권자"}),
    ]


def test_html_loan_emits_lender_and_borrower_for_both_layouts(artifacts: Mapping[str, Any]) -> None:
    a = [
        ["1. 대여 상대", "프로젝트예시(주)", "영문", "Project Example Co., Ltd."],
        ["2. 금전대여 내역", "거래일자", "2025-07-17"],
        ["대여금액(원)", "200,000,000,000"],
        ["5. 이사회결의일(결정일)", "2025-07-14"],
    ]
    b = [
        ["자회사인", "(주)예시바이오", "의 주요경영사항신고"],
        ["1. 성명(법인명)", "PATHWAY EXAMPLE LTD.", "(회사와의 관계)", "종속회사"],
        ["2. 금전대여 내역", "거래일자", "2026-11-26"],
        ["대여금액 (원)", "12,540,438,701"],
        ["5. 이사회결의일(결정일)", "2026-11-26"],
    ]
    fa = _xforms_fields(artifacts, "금전대여결정", a)
    ea = "금전대여결정|예시전자|프로젝트예시|20250717"
    assert [(f["event_date"], f["amount"]) for f in fa if f.get("type") == "CorporateEvent"] == [("20250714", 200000000000.0)]
    assert _edge(fa, "ORG_PARTICIPATES_IN") == [("00100000", ea, {"role": "채권자"}), ("프로젝트예시", ea, {"role": "채무자"})]
    fb = _xforms_fields(artifacts, "금전대여결정", b)
    eb = "금전대여결정|예시바이오|pathwayexampleltd|20261126"
    assert _edge(fb, "ORG_PARTICIPATES_IN") == [("예시바이오", eb, {"role": "채권자"}), ("pathwayexampleltd", eb, {"role": "채무자"})]


def test_html_subsidiary_merger_emits_parties_and_direction_task(artifacts: Mapping[str, Any]) -> None:
    from pipeline.opendart.doc_mapping import parse_html_filing

    rows = [
        ["종속회사인", "㈜예시바이오로직스", "의 주요경영사항 신고"],
        ["1. 합병방법", "㈜예시전자가 ㈜예시바이오로직스를 흡수합병"],
        ["6. 합병상대회사", "회사명", "㈜예시전자"],
        ["합병기일", "2027-02-16"],
        ["10. 이사회결의일(결정일)", "2026-10-06"],
    ]
    filing = parse_html_filing(_xforms("회사합병결정(종속회사의주요경영사항)", rows))
    row = {**A003_ROW, "report_nm": "회사합병결정(자회사의주요경영사항)", "rcept_no": "20261006900001", "rcept_dt": "20261006"}
    out = apply_document_mapping(artifacts["document_mappings"]["documents"][filing.acode], filing, row, schema=artifacts["extract_schema"])
    fields = [r["fields"] for r in out if "_llm" not in r["fields"]]
    event_id = "회사합병결정|예시바이오로직스|예시전자|20261006"
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": event_id, "name": "회사합병결정", "kind": "회사합병결정", "event_date": "20261006"}
    ]
    assert _edge(fields, "ORG_PARTICIPATES_IN") == [("예시바이오로직스", event_id, {"role": "계약당사자"}), ("예시전자", event_id, {"role": "계약당사자"})]
    tasks = [r for r in out if "_llm" in r["fields"]]
    assert [t["text"] for t in tasks] == ["㈜예시전자가 ㈜예시바이오로직스를 흡수합병"]
    assert tasks[0]["fields"]["_llm"]["relationship"] == "ABSORBED_BY"
    assert tasks[0]["fields"]["_llm"]["set"] == {"effective_date": "20270216"}


def test_html_litigation_emits_case_event_and_reporter(artifacts: Mapping[str, Any]) -> None:
    rows = [
        ["1. 사건의 명칭", "손해배상(기)청구의소", "사건번호", "2026가합1234"],
        ["2. 원고(신청인)", "노○○ 외 434명"],
        ["4. 청구금액", "청구금액(원)", "47,945,917,874"],
        ["7. 제기ㆍ신청일자", "2026-12-10"],
    ]
    docs = artifacts["document_mappings"]["documents"]
    assert {"소송등의제기ㆍ신청(경영권분쟁소송)", "소송등의판결ㆍ결정", "소송등의판결ㆍ결정(자율공시:일정금액미만의청구)"} <= set(docs)
    fields = _xforms_fields(artifacts, "소송등의제기ㆍ신청(일정금액이상의청구)", rows)
    event_id = "소송등의제기ㆍ신청(일정금액이상의청구)|예시전자|2026가합1234|20261210"
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": event_id, "name": "손해배상(기)청구의소", "kind": "소송등의제기ㆍ신청(일정금액이상의청구)", "event_date": "20261210", "amount": 47945917874.0}
    ]
    assert _edge(fields, "ORG_PARTICIPATES_IN") == [("00100000", event_id, {"role": "보고자"})]
    ruling = _xforms_fields(artifacts, "소송등의판결ㆍ결정", [["1. 사건의 명칭", "신주발행금지가처분", "사건번호", "-"], ["6. 판결ㆍ결정일자", "2026-10-12"]])
    assert [f["ext_id"] for f in ruling if f.get("type") == "CorporateEvent"] == ["소송등의판결ㆍ결정|예시전자|신주발행금지가처분|20261012"]


SINGLE_ORG_FORMS = [
    "현금ㆍ현물배당결정", "주식소각결정", "주식병합결정", "신규시설투자등", "신규시설투자등(자율공시)",
    "유형자산취득결정", "유형자산취득결정(종속회사의주요경영사항)", "단기차입금증가결정", "유상증자결정(종속회사의주요경영사항)",
    "거래처와의거래중단", "단일판매ㆍ공급계약해지", "생산중단", "회생절차개시결정", "횡령ㆍ배임혐의발생",
    "중대재해발생", "중대재해발생(종속회사의주요경영사항)", "전환사채(해외전환사채포함)발행후만기전사채취득",
    "신주인수권부사채(해외신주인수권부사채포함)발행후만기전사채취득", "교환사채(해외교환사채포함)발행후만기전사채취득",
]


def test_html_single_org_forms_are_mapped(artifacts: Mapping[str, Any]) -> None:
    assert set(SINGLE_ORG_FORMS) <= set(artifacts["document_mappings"]["documents"])


def test_html_single_org_event_uses_actor_amount_and_date(artifacts: Mapping[str, Any]) -> None:
    dividend = [
        ["자회사인", "예시캐피탈(주)", "의 주요경영사항신고"],
        ["5. 배당금총액(원)", "4,725,000,000"],
        ["10. 이사회결의일(결정일)", "2026-12-11"],
    ]
    fields = _xforms_fields(artifacts, "현금ㆍ현물배당결정", dividend)
    event_id = "현금ㆍ현물배당결정|예시캐피탈|20261211"
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": event_id, "name": "현금ㆍ현물배당결정", "kind": "현금ㆍ현물배당결정", "event_date": "20261211", "amount": 4725000000.0}
    ]
    assert _edge(fields, "ORG_PARTICIPATES_IN") == [("예시캐피탈", event_id, {"role": "주체"})]
    embezzle = _xforms_fields(artifacts, "횡령ㆍ배임혐의발생", [["2. 횡령 등 금액", "혐의발생금액(원)", "17,730,099,751"], ["4. 발생일자", "2025-06-24"]])
    assert [(f["ext_id"], f["amount"]) for f in embezzle if f.get("type") == "CorporateEvent"] == [("횡령ㆍ배임혐의발생|예시전자|20250624", 17730099751.0)]
    assert _edge(embezzle, "ORG_PARTICIPATES_IN") == [("00100000", "횡령ㆍ배임혐의발생|예시전자|20250624", {"role": "주체"})]
    bond = _xforms_fields(artifacts, "교환사채(해외교환사채포함)발행후만기전사채취득", [["- 취득일자", "2026-12-14"]])
    assert [f for f in bond if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": "교환사채(해외교환사채포함)발행후만기전사채취득|예시전자|20261214", "name": "교환사채(해외교환사채포함)발행후만기전사채취득", "kind": "교환사채(해외교환사채포함)발행후만기전사채취득", "event_date": "20261214"}
    ]


HOLDER_TABLE = [
    ["성명(법인)명", "관계", "변경전", "변경후", "비고"],
    ["주식수(주)", "지분율(%)", "주식수(주)", "지분율(%)"],
    ["Example Overseas B.V.", "변경전 최대주주", "71,387,560", "63.41", "0", "0.00"],
    ["예시홀딩스 주식회사", "변경후 최대주주", "0", "0.00", "71,387,560", "63.41"],
    ["홍길동", "변경후 최대주주의 특수관계인", "9,140", "0.01", "9,140", "0.01"],
]


def _parties(fields: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    return [(f["rel_type"], f["from_keys"]["ext_id"], f["role"]) for f in fields if f.get("rel_type") in ("ORG_PARTICIPATES_IN", "PERSON_PARTICIPATES_IN")]


def test_html_largest_holder_change_reads_holder_rows_as_org_or_person(artifacts: Mapping[str, Any]) -> None:
    rows = [["1. 변경내용", "변경전", "최대주주등", "Example Overseas B.V. 외 5인"], ["4. 변경일자", "2026-10-01"], *HOLDER_TABLE]
    fields = _xforms_fields(artifacts, "최대주주변경", rows)
    event_id = "최대주주변경|예시전자|20261001"
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": event_id, "name": "최대주주변경", "kind": "최대주주변경", "event_date": "20261001"}
    ]
    assert _parties(fields) == [
        ("ORG_PARTICIPATES_IN", "00100000", "보고자"),
        ("ORG_PARTICIPATES_IN", "exampleoverseasbv", "변경전 최대주주"),
        ("ORG_PARTICIPATES_IN", "예시홀딩스", "변경후 최대주주"),
    ]
    person_rows = [r if r[1:2] != ["변경후 최대주주"] else ["구미현", "변경후 최대주주", "0", "0.00", "1", "20.00"] for r in rows]
    pf = _xforms_fields(artifacts, "최대주주변경", person_rows)
    assert {"type": "Person", "ext_id": "00100000:구미현:", "name": "구미현"} in pf
    assert ("PERSON_PARTICIPATES_IN", "00100000:구미현:", "변경후 최대주주") in _parties(pf)


def test_html_share_transfer_reads_seller_and_buyer_rows(artifacts: Mapping[str, Any]) -> None:
    rows = [
        ["1. 계약 당사자", "-양도인", "유창수 외 3인", "회사와의 관계", "변경 전 최대주주"],
        ["2. 계약 내역", "양수도 주식수(주)", "8,801,533"],
        ["양수도 대금(원)", "22,003,832,500"],
        ["4. 계약일자", "2026-08-06"],
        ["성명(법인명, 조합명, 기타 단체명)", "관계", "변경전", "변경후", "비고"],
        ["유창수", "변경전 최대주주", "8,451,533", "61.66", "-", "-"],
        ["정혜진", "변경전 최대주주의 특수관계인", "300,000", "2.19", "-", "-"],
        ["케이비엔홀딩스 주식회사", "변경예정 최대주주", "-", "-", "3,001,533", "21.90"],
    ]
    fields = _xforms_fields(artifacts, "최대주주변경을수반하는주식양수도계약체결", rows)
    assert [(f["ext_id"], f["amount"]) for f in fields if f.get("type") == "CorporateEvent"] == [
        ("최대주주변경을수반하는주식양수도계약체결|예시전자|20260806", 22003832500.0)
    ]
    assert _parties(fields) == [
        ("ORG_PARTICIPATES_IN", "00100000", "보고자"),
        ("PERSON_PARTICIPATES_IN", "00100000:유창수:", "양도"),
        ("ORG_PARTICIPATES_IN", "케이비엔홀딩스", "양수"),
    ]


def test_html_control_contract_reads_label_parties(artifacts: Mapping[str, Any]) -> None:
    rows = [
        ["1. 계약 당사자", "양도인", "권영원", "회사와의 관계", "최대주주의 최대주주"],
        ["양수인", "(주)크리스티아너티 외 2인", "회사와의 관계", "-"],
        ["양수도 대금(원)", "12,750,000,000"],
        ["3. 계약일자", "2025-01-16"],
    ]
    fields = _xforms_fields(artifacts, "경영권변경등에관한계약체결", rows)
    assert [(f["ext_id"], f["amount"]) for f in fields if f.get("type") == "CorporateEvent"] == [("경영권변경등에관한계약체결|예시전자|20250116", 12750000000.0)]
    assert _parties(fields) == [
        ("ORG_PARTICIPATES_IN", "00100000", "보고자"),
        ("PERSON_PARTICIPATES_IN", "00100000:권영원:", "양도"),
        ("ORG_PARTICIPATES_IN", "크리스티아너티", "양수"),
    ]


def test_html_share_pledge_reads_pledgor(artifacts: Mapping[str, Any]) -> None:
    rows = [
        ["1. 담보제공자(최대주주) 관련 사항"],
        ["- 명칭(성명, 법인명, 조합명, 단체명)", "김영섬"],
        ["3. 담보설정금액 총액(원)", "21,025,211,200"],
        ["5. 담보권 설정계약 체결일(당해 건)", "2025-10-31"],
    ]
    fields = _xforms_fields(artifacts, "최대주주변경을수반하는주식담보제공계약체결", rows)
    event_id = "최대주주변경을수반하는주식담보제공계약체결|예시전자|김영섬|20251031"
    assert [(f["ext_id"], f["amount"]) for f in fields if f.get("type") == "CorporateEvent"] == [(event_id, 21025211200.0)]
    assert _parties(fields) == [("ORG_PARTICIPATES_IN", "00100000", "보고자"), ("PERSON_PARTICIPATES_IN", "00100000:김영섬:", "담보제공자")]


def test_html_ceo_change_reads_new_and_former_ceo(artifacts: Mapping[str, Any]) -> None:
    rows = [
        ["1. 변경내용", "변경전 대표이사", "오석주"],
        ["변경후 대표이사", "배웅식"],
        ["3. 변경일", "2026-12-14"],
        ["4. 이사회결의일", "2026-12-14"],
    ]
    fields = _xforms_fields(artifacts, "대표이사변경", rows)
    assert [f["ext_id"] for f in fields if f.get("type") == "CorporateEvent"] == ["대표이사변경|예시전자|20261214"]
    assert _parties(fields) == [
        ("ORG_PARTICIPATES_IN", "00100000", "보고자"),
        ("PERSON_PARTICIPATES_IN", "00100000:오석주:", "전임 대표이사"),
        ("PERSON_PARTICIPATES_IN", "00100000:배웅식:", "신임 대표이사"),
    ]
    resign = _xforms_fields(artifacts, "대표이사변경", [rows[0], ["변경후 대표이사", "-"], rows[2]])
    assert [p[2] for p in _parties(resign)] == ["보고자", "전임 대표이사"]


def test_html_multi_name_person_cell_is_skipped(artifacts: Mapping[str, Any]) -> None:
    rows = [["1. 변경내용", "변경전 대표이사", "오석주"], ["변경후 대표이사", "김광일,이형노(각자대표)"], ["3. 변경일", "2026-12-14"]]
    fields = _xforms_fields(artifacts, "대표이사변경", rows)
    assert [p[2] for p in _parties(fields)] == ["보고자", "전임 대표이사"]
    assert not any(f.get("type") == "Person" and "이형노" in f["name"] for f in fields)


def _xforms_table_fields(artifacts: Mapping[str, Any], form: str, body: str) -> list[dict[str, Any]]:
    from pipeline.opendart.doc_mapping import parse_html_filing

    html = f"<html><head><title>예시전자/{form}/(2026.12.14){form}</title></head><body><table><tbody>{body}</tbody></table></body></html>"
    filing = parse_html_filing(html)
    row = {**A003_ROW, "report_nm": form, "rcept_no": "20261214900001", "rcept_dt": "20261214"}
    return [r["fields"] for r in apply_document_mapping(artifacts["document_mappings"]["documents"][filing.acode], filing, row, schema=artifacts["extract_schema"])]


def test_virtual_rows_cell_unit_suffix() -> None:
    from pipeline.opendart.doc_mapping import parse_html_filing, virtual_rows

    html = "<html><head><title>예시/X/X</title></head><body><table><tbody><tr><td>회차</td><td>청구금액</td></tr><tr><td>11</td><td>2,300,000,000원</td></tr><tr><td>12</td><td>3백만원</td></tr></tbody></table></body></html>"
    spec = {"tables": [{"header": ["회차", "청구금액"], "columns": {"N": "회차", "A": "청구금액"}, "amount_unit": {"columns": ["A"], "units": {"백만원": 1000000, "원": 1}}}]}
    assert [r["A"][0] for r in virtual_rows(spec, parse_html_filing(html))] == ["2300000000", "3000000"]


def test_virtual_rows_header_alternatives_and_caption_table_unit() -> None:
    from pipeline.opendart.doc_mapping import parse_html_filing, virtual_rows

    html = (
        "<html><head><title>예시/X/X</title></head><body>"
        "<table><tbody><tr><td>일별 청구 내역</td><td>(단위 : 원, 주)</td></tr></tbody></table>"
        "<table><tbody><tr><td>청구일</td><td>청구금액</td></tr><tr><td>2026-10-07</td><td>4,000,000,000</td></tr></tbody></table>"
        "<table><tbody><tr><td>잔액</td><td>(단위 : 주)</td></tr></tbody></table>"
        "<table><tbody><tr><td>회차</td><td>잔액</td></tr><tr><td>15</td><td>3</td></tr></tbody></table>"
        "</body></html>"
    )
    spec = {"tables": [{"header": [["청구일자", "청구일"], "청구금액"], "columns": {"D": ["청구일자", "청구일"], "A": "청구금액"}, "amount_unit": {"columns": ["A"], "units": {"원, 주": 1}}}]}
    assert [(r["D"][0], r["A"][0]) for r in virtual_rows(spec, parse_html_filing(html))] == [("2026-10-07", "4000000000")]


def test_html_conversion_price_adjustment_per_series(artifacts: Mapping[str, Any]) -> None:
    body = (
        '<tr><td rowspan="3">1. 조정에 관한 사항</td><td>회차</td><td>상장여부</td><td>조정전 전환가액 (원)</td><td>조정후 전환가액 (원)</td></tr>'
        "<tr><td>13</td><td>비상장</td><td>3,904</td><td>2,733</td></tr>"
        "<tr><td>14</td><td>비상장</td><td>1,000</td><td>3,500</td></tr>"
        '<tr><td rowspan="2">2. 전환가능주식수 변동</td><td>회차</td><td>미전환사채의 권면(전자등록)총액 (통화단위)</td><td>조정전 전환가능 주식수 (주)</td></tr>'
        "<tr><td>14</td><td>10,000,000,000</td><td>10,000,000</td></tr>"
        "<tr><td>5. 조정가액 적용일</td><td>2026-12-14</td></tr>"
        "<tr><td>6. 이사회결의일(결정일)</td><td>-</td></tr>"
    )
    fields = _xforms_table_fields(artifacts, "전환가액의조정", body)
    ev13, ev14 = "전환가액의조정|예시전자|13|20261214", "전환가액의조정|예시전자|14|20261214"
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": ev13, "name": "전환가액의조정(13) 3,904→2,733원", "kind": "전환가액의조정", "event_date": "20261214"},
        {"type": "CorporateEvent", "ext_id": ev14, "name": "전환가액의조정(14) 1,000→3,500원", "kind": "전환가액의조정", "event_date": "20261214"},
    ]
    assert _edge(fields, "ORG_PARTICIPATES_IN") == [("00100000", ev13, {"role": "주체"}), ("00100000", ev14, {"role": "주체"})]


def test_html_sibling_price_adjustments_share_the_mapping(artifacts: Mapping[str, Any]) -> None:
    bw = (
        '<tr><td rowspan="2">1. 조정에 관한 사항</td><td>회차</td><td>상장여부</td><td>조정전 행사가액 (원)</td><td>조정후 행사가액 (원)</td></tr>'
        "<tr><td>8</td><td>비상장</td><td>10,547</td><td>8,965</td></tr>"
        '<tr><td rowspan="2">2. 행사가능주식수 변동</td><td>회차</td><td>조정전 행사가능 주식수(주)</td></tr>'
        "<tr><td>8</td><td>2,085,901</td></tr>"
        "<tr><td>5. 조정가액 적용일</td><td>2026-12-14</td></tr>"
    )
    events = [f for f in _xforms_table_fields(artifacts, "신주인수권행사가액의조정", bw) if f.get("type") == "CorporateEvent"]
    assert events == [{"type": "CorporateEvent", "ext_id": "신주인수권행사가액의조정|예시전자|8|20261214", "name": "신주인수권행사가액의조정(8) 10,547→8,965원", "kind": "신주인수권행사가액의조정", "event_date": "20261214"}]
    preferred = (
        '<tr><td colspan="2">1. 전환주식의 종류</td><td>발행일</td><td>2026-03-17</td><td>종류</td><td>전환우선주</td></tr>'
        '<tr><td rowspan="2" colspan="2">2. 조정에 관한 사항</td><td colspan="2">상장여부</td><td>조정전 전환가액(원)</td><td>조정후 전환가액(원)</td></tr>'
        '<tr><td colspan="2">비상장</td><td>91,077</td><td>63,800</td></tr>'
        '<tr><td rowspan="2" colspan="2">3. 전환가능주식수 변동</td><td>신고일 현재 전환주식수(주)</td></tr>'
        "<tr><td>579,150</td></tr>"
        '<tr><td colspan="2">6. 조정가액 적용일</td><td>2026-10-19</td></tr>'
    )
    events = [f for f in _xforms_table_fields(artifacts, "전환주식의전환가액조정", preferred) if f.get("type") == "CorporateEvent"]
    assert events == [{"type": "CorporateEvent", "ext_id": "전환주식의전환가액조정|예시전자|20260317|20261019", "name": "전환주식의전환가액조정(2026-03-17) 91,077→63,800원", "kind": "전환주식의전환가액조정", "event_date": "20261019"}]
    assert "교환가액의조정" in artifacts["document_mappings"]["documents"]


def test_html_conversion_claim_per_claim_row(artifacts: Mapping[str, Any]) -> None:
    body = (
        "<tr><td>1. 전환청구권 행사주식수 누계 (주) (기 신고된 주식수량 제외)</td><td>696,125</td></tr>"
        '<tr><td rowspan="2">청구일자</td><td colspan="2">사채의 명칭</td><td rowspan="2">청구금액</td><td rowspan="2">전환가액</td><td rowspan="2">발행한 주식수</td><td rowspan="2">상장일 또는 예정일</td></tr>'
        "<tr><td>회차</td><td>종류</td></tr>"
        "<tr><td>2026-10-12</td><td>11</td><td>무기명식 이권부 무보증 사모 전환사채</td><td>2,300,000,000원</td><td>3,304</td><td>696,125</td><td>2026-11-02</td></tr>"
        "<tr><td>회차</td><td>발행당시 사채의 권면(전자등록)총액(통화단위)</td><td>전환가능 주식수</td></tr>"
        "<tr><td>11</td><td>15,000,000,000</td><td>151</td></tr>"
    )
    fields = _xforms_table_fields(artifacts, "전환청구권행사", body)
    event_id = "전환청구권행사|예시전자|11|20261012"
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": event_id, "name": "전환청구권행사(11) 696,125주(가액 3,304원)", "kind": "전환청구권행사", "event_date": "20261012", "amount": 2300000000.0}
    ]
    assert _edge(fields, "ORG_PARTICIPATES_IN") == [("00100000", event_id, {"role": "주체"})]


def test_html_sibling_claims_share_the_mapping(artifacts: Mapping[str, Any]) -> None:
    eb = (
        '<tr><td rowspan="2">청구일자</td><td colspan="2">사채의 종류</td><td rowspan="2">청구금액</td><td rowspan="2">교환가액</td><td rowspan="2">교환 주식수</td></tr>'
        "<tr><td>회차</td><td>종류</td></tr>"
        "<tr><td>2026-05-29</td><td>16</td><td>무기명식 무보증 사모 교환사채</td><td>350,000,000</td><td>9,182</td><td>38,118</td></tr>"
    )
    events = [f for f in _xforms_table_fields(artifacts, "교환청구권행사", eb) if f.get("type") == "CorporateEvent"]
    assert events == [{"type": "CorporateEvent", "ext_id": "교환청구권행사|예시전자|16|20260529", "name": "교환청구권행사(16) 38,118주(가액 9,182원)", "kind": "교환청구권행사", "event_date": "20260529"}]
    combined = eb.replace("청구일자", "청구일").replace("교환 주식수", "교환주식수")
    events = [f for f in _xforms_table_fields(artifacts, "전환청구권·신주인수권·교환청구권행사", combined) if f.get("type") == "CorporateEvent"]
    assert [e["ext_id"] for e in events] == ["전환청구권·신주인수권·교환청구권행사|예시전자|16|20260529"]
    preferred = (
        '<tr><td rowspan="2">청구일자</td><td colspan="2">전환주식의 종류</td><td rowspan="2">청구주식수</td><td rowspan="2">전환가액</td><td rowspan="2">전환주식수(주)</td></tr>'
        "<tr><td>발행일</td><td>종류</td></tr>"
        "<tr><td>2026-05-29</td><td>2025-03-27</td><td>의결권부 전환우선주</td><td>29,232</td><td>12,458</td><td>32,107</td></tr>"
    )
    events = [f for f in _xforms_table_fields(artifacts, "전환주식의전환청구권행사", preferred) if f.get("type") == "CorporateEvent"]
    assert events == [{"type": "CorporateEvent", "ext_id": "전환주식의전환청구권행사|예시전자|20250327|20260529", "name": "전환주식의전환청구권행사(2025-03-27) 32,107주(가액 12,458원)", "kind": "전환주식의전환청구권행사", "event_date": "20260529"}]


def test_periodic_report_shareholder_related_person_cq05(artifacts: Mapping[str, Any]) -> None:
    sh_rows = (
        '<TR><TE ACODE="SH5_NM_T">홍길동</TE><TE ACODE="SH5_RET">최대주주 본인</TE><TE ACODE="SH5_END_CNT">1,000</TE></TR>'
        '<TR><TE ACODE="SH5_NM_T">홍아들</TE><TE ACODE="SH5_RET">최대주주의 자</TE><TE ACODE="SH5_END_CNT">200</TE></TR>'
        '<TR><TE ACODE="SH5_NM_T">이친척</TE><TE ACODE="SH5_RET">친인척</TE><TE ACODE="SH5_END_CNT">100</TE></TR>'
        '<TR><TE ACODE="SH5_NM_T">(주)건보</TE><TE ACODE="SH5_RET">특수관계법인</TE><TE ACODE="SH5_END_CNT">50</TE></TR>'
        '<TR><TE ACODE="SH5_NM_T">합계</TE><TE ACODE="SH5_RET">계</TE><TE ACODE="SH5_END_CNT">1,350</TE></TR>'
    )
    base = (ROOT / "pipeline/tests/fixtures/opendart/a003_11013.xml").read_text(encoding="utf-8")
    target = (
        "        <TR>\n"
        '          <TE ACODE="SH5_NM_T">홍길동</TE>\n'
        '          <TE ACODE="SH5_RET">본인</TE>\n'
        '          <TE ACODE="SH5_END_CNT">1,000</TE>\n'
        "        </TR>"
    )
    fields = _a003_fields(artifacts, base.replace(target, sh_rows))
    assert _edge(fields, "RELATED_PERSON") == [
        ("00100000:홍길동:", "00100000:홍아들:", {"relation": "최대주주의 자"}),
        ("00100000:홍길동:", "00100000:이친척:", {"relation": "친인척"}),
    ]
    # 최대주주가 법인이면 Person·RELATED_PERSON을 만들지 않는다
    corp_sh = sh_rows.replace(">홍길동<", ">미래에셋자산운용(주)<")
    assert _edge(_a003_fields(artifacts, base.replace(target, corp_sh)), "RELATED_PERSON") == []


@pytest.mark.parametrize("acode", ["10431", "10081"])
def test_c009_merger_registration_cq12(artifacts: Mapping[str, Any], acode: str) -> None:
    xml = f"""<?xml version="1.0" encoding="utf-8"?>
<DOCUMENT>
  <DOCUMENT-NAME ACODE="{acode}">소액공모공시서류(합병)</DOCUMENT-NAME>
  <COMPANY-NAME AREGCIK="00453929">메디포스트(주)</COMPANY-NAME>
  <BODY>
    <TABLE><TBODY>
      <TR><TD>합병형태</TD><TU AUNIT="FRM_KND" AUNITVALUE="M1">흡수합병</TU></TR>
      <TR><TD>이사회 결의일</TD><TU AUNIT="DRC_DT" AUNITVALUE="20261207">2026년 12월 07일</TU></TR>
      <TR><TD>계약일</TD><TU AUNIT="CTR_DT" AUNITVALUE="20261208">2026년 12월 08일</TU></TR>
      <TR><TD>승인을 위한 주주총회일</TD><TU AUNIT="AGR_DT" AUNITVALUE="20270106">2027년 01월 06일</TU></TR>
      <TR><TD COLSPAN="2">합병기일 등</TD><TE ACODE="DT_OTH">2027년 02월 11일</TE></TR>
    </TBODY></TABLE>
    <TABLE><TBODY>
      <TR><TD COLSPAN="2">회사명</TD><TE ACODE="TK_CRP">메디포스트(주)</TE><TE ACODE="TK_CRP">이뮤니크(주)</TE></TR>
      <TR><TD COLSPAN="2">구분</TD><TU AUNIT="TK_SEC" AUNITVALUE="M1">존속회사</TU><TU AUNIT="TK_SEC" AUNITVALUE="M2">소멸회사</TU></TR>
    </TBODY></TABLE>
  </BODY>
</DOCUMENT>"""
    spec = artifacts["document_mappings"]["documents"][acode]
    row = {
        "rcept_no": "20261208000383",
        "rcept_dt": "20261208",
        "corp_code": "00453929",
        "corp_name": "메디포스트",
        "report_nm": "소액공모공시서류(합병)",
    }
    fields = [r["fields"] for r in apply_document_mapping(spec, parse_filing(xml), row, schema=artifacts["extract_schema"])]
    ev_id = "합병|00453929|20261207"
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": ev_id, "name": "흡수합병", "kind": "합병", "event_date": "20261207"}
    ]
    assert _edge(fields, "ORG_PARTICIPATES_IN") == [
        ("메디포스트", ev_id, {"role": "존속"}),
        ("이뮤니크", ev_id, {"role": "소멸"}),
    ]
    assert _edge(fields, "ABSORBED_BY") == [("이뮤니크", "메디포스트", {"effective_date": "20270211"})]


def test_j001_merger_decision_80530(artifacts: Mapping[str, Any]) -> None:
    xml = """<?xml version="1.0" encoding="utf-8"?>
<DOCUMENT>
  <DOCUMENT-NAME ACODE="80530">회사합병 결정</DOCUMENT-NAME>
  <COMPANY-NAME AREGCIK="00770738">한덕철광산업(주)</COMPANY-NAME>
  <BODY><TABLE><TBODY>
    <TR><TE ACODE="KB_NM">SM</TE><TE ACODE="CRP_NM">한덕철광산업(주)</TE><TU AUNIT="DIS_DT" AUNITVALUE="20260922">2026.09.22</TU></TR>
    <TR><TE ACODE="MGR_MTH">에스엠국일(주)가 한덕철광산업(주)를 흡수합병</TE></TR>
    <TR><TE ACODE="OTH_INC">에스엠국일 (주)</TE><TE ACODE="OTH_REL">계열회사</TE></TR>
    <TR><TU AUNIT="MGR_DT" AUNITVALUE="20261124">2026.11.24</TU><TU AUNIT="DRC_DT" AUNITVALUE="20260918">2026.09.18</TU></TR>
  </TBODY></TABLE></BODY>
</DOCUMENT>"""
    spec = artifacts["document_mappings"]["documents"]["80530"]
    row = {"rcept_no": "20260922000279", "rcept_dt": "20260922", "corp_code": "00770738", "corp_name": "한덕철광산업", "report_nm": "회사합병결정"}
    rows = apply_document_mapping(spec, parse_filing(xml), row, schema=artifacts["extract_schema"])
    fields = [r["fields"] for r in rows]
    assert [f for f in fields if f.get("type") == "CorporateEvent"] == [
        {"type": "CorporateEvent", "ext_id": "합병|00770738|20261124", "name": "회사합병", "kind": "합병", "event_date": "20261124"}
    ]
    assert _edge(fields, "MEMBER_OF_GROUP") == [
        ("00770738", "sm", {"as_of": "20260922"}),
        ("에스엠국일", "sm", {"as_of": "20260922"}),
    ]
    assert [r["text"] for r in rows if "_llm" in r["fields"]] == ["에스엠국일(주)가 한덕철광산업(주)를 흡수합병"]

