"""정기보고 DS002 → dart 유형 테이블 (no live network)."""

from __future__ import annotations

import pytest

from pipeline.opendart.reports import (
    ReportError,
    ReportQuotaError,
    pending_report_keys,
    report_schema_sql,
    report_script,
    rows_from_payload,
)


EXCTV = {
    "rcept_no": "20260315000001",
    "corp_code": "00126380",
    "corp_name": "삼성전자",
    "nm": "한종희",
    "sexdstn": "남",
    "birth_ym": "196203",
    "ofcps": "대표이사",
    "rgist_exctv_at": "등기임원",
    "fte_at": "상근",
    "chrg_job": "DX",
    "main_career": "-",
    "mxmm_shrholdr_relate": "-",
    "hffc_pd": "3년",
    "tenure_end_on": "2027-03-15",
}

HOLDER = {
    "rcept_no": "20260315000001",
    "corp_code": "00126380",
    "corp_name": "삼성전자",
    "nm": "삼성물산",
    "relate": "최대주주",
    "stock_knd": "보통주",
    "bsis_posesn_stock_co": "1,198,119,017",
    "bsis_posesn_stock_qota_rt": "20.07",
    "trmend_posesn_stock_co": "1198119017",
    "trmend_posesn_stock_qota_rt": "20.07",
    "rm": "-",
}

AUDIT = {
    "rcept_no": "20260315000001",
    "corp_code": "00126380",
    "corp_name": "삼성전자",
    "bsns_year": "제57기",
    "adtor": "삼정",
    "adt_opinion": "적정의견",
    "adt_reprt_spcmnt_matter": "-",
    "emphs_matter": "-",
    "core_adt_matter": "-",
}

INVEST = {
    "rcept_no": "20260315000001",
    "corp_code": "00126380",
    "corp_name": "삼성전자",
    "inv_prm": "삼성디스플레이",
    "frst_acqs_de": "2012-04-01",
    "invstmnt_purps": "경영참여",
    "frst_acqs_amount": "1000",
    "incrs_dcrs_acqs_dsps_amount": "0",
    "incrs_dcrs_evl_lstmn": "0",
    "trmend_blce_qy": "10",
    "trmend_blce_qota_rt": "84.8",
    "trmend_blce_acntbk_amount": "2000",
    "recent_bsns_year_fnnr_sttus_tot_assets": "3000",
    "recent_bsns_year_fnnr_sttus_thstrm_ntpf": "100",
}


def test_schema_sql_creates_report_tables() -> None:
    sql = report_schema_sql()
    for name in ("exctv", "major_holder", "audit_opinion", "other_corp_invest", "report_fetch"):
        assert f"CREATE TABLE IF NOT EXISTS dart.{name}" in sql
    assert "PRIMARY KEY (corp_code, api, bsns_year, reprt_code)" in sql


def test_rows_from_payload_strips_commas() -> None:
    rows = rows_from_payload("hyslrSttus", {"status": "000", "list": [HOLDER, dict(HOLDER)]})
    assert len(rows) == 1
    assert rows[0]["bsis_posesn_stock_co"] == "1198119017"
    ex = rows_from_payload("exctvSttus", {"status": "000", "list": [EXCTV]})[0]
    assert ex["nm"] == "한종희" and ex["corp_code"] == "00126380"
    assert rows_from_payload("accnutAdtorNmNdAdtOpinion", {"status": "013"}) == []
    with pytest.raises(ReportQuotaError):
        rows_from_payload("exctvSttus", {"status": "020", "message": "limit"})
    with pytest.raises(ReportError):
        rows_from_payload("exctvSttus", {"status": "010", "message": "bad"})


def test_report_script_replaces_company_slice() -> None:
    rows = rows_from_payload("exctvSttus", {"status": "000", "list": [EXCTV]})
    sql = report_script(
        [("exctvSttus", "00126380", "2025", "11011", "000", rows)]
    )
    assert "DELETE FROM dart.exctv WHERE corp_code = '00126380'" in sql
    assert "INSERT INTO dart.report_fetch" in sql
    assert "COPY dart.exctv" in sql


def test_pending_report_keys_respects_limit() -> None:
    keys = pending_report_keys(
        ["00126380", "00164779"],
        {("00126380", "exctvSttus", "2025", "11011")},
        ["exctvSttus", "hyslrSttus"],
        "2025",
        "11011",
        daily_limit=2,
    )
    assert keys == [
        ("00126380", "hyslrSttus", "2025", "11011"),
        ("00164779", "exctvSttus", "2025", "11011"),
    ]
    assert rows_from_payload("otrCprInvstmntSttus", {"status": "000", "list": [INVEST]})[0][
        "inv_prm"
    ] == "삼성디스플레이"
    assert rows_from_payload(
        "accnutAdtorNmNdAdtOpinion", {"status": "000", "list": [AUDIT]}
    )[0]["adt_opinion"] == "적정의견"
    hashed = dict(INVEST)
    hashed["recent_bsns_year_fnnr_sttus_tot_assets"] = "####################"
    assert (
        rows_from_payload("otrCprInvstmntSttus", {"status": "000", "list": [hashed]})[0][
            "recent_bsns_year_fnnr_sttus_tot_assets"
        ]
        == ""
    )
