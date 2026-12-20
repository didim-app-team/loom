"""재무정보 일괄다운로드 ZIP/TXT → dart.fs_* (synthetic TXT, no live network)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from pipeline.opendart.fnltt import (
    FnlttError,
    FnlttLink,
    alias_fill_sql,
    amount_column,
    load_corp_aliases,
    SUMMARY_ACCOUNTS,
    corp_code_fill_sql,
    fnltt_schema_sql,
    line_id_backfill_sql,
    line_views_sql,
    parse_list_html,
    refresh_summary_sql,
    rows_from_txt,
    slice_script,
    summary_views_sql,
    zip_members,
)

HEAD = "재무제표종류\t종목코드\t회사명\t시장구분\t업종\t업종명\t결산월\t결산기준일\t보고서종류\t통화\t항목코드\t항목명"
META_A = "재무상태표, 유동/비유동법 - 별도\t[060310]\t3S\t코스닥시장상장법인\t272\t정밀기기\t03\t2026-06-30\t1분기보고서\tKRW"
CODES = {"060310": "00123456"}
ALIAS_CSV = Path(__file__).resolve().parents[2] / "tenants/dart/stores/puppy/fnltt-corp-alias.csv"


def _link(role: str = "BS", docu: str = "FQ") -> FnlttLink:
    return FnlttLink("2026", docu, role, f"2026_1Q_{role}_20261216074349.zip")


def _txt(header_amounts: list[str], *lines: str) -> str:
    return "\n".join(["\t".join([HEAD, *header_amounts]), *lines]) + "\n"


def test_link_maps_report_table_and_generated_on() -> None:
    link = _link("PL", "HY")
    assert link.reprt_code == "11012"
    assert link.table == "fs_is"
    assert link.generated_on == "2026-12-16 07:43:49"
    assert _link("CE").table == "fs_sce"
    assert FnlttLink("2015", "FY", "CF", "x_20230503040109.zip").reprt_code == "11011"


def test_parse_list_html_reads_download_links() -> None:
    html = (
        "<a href=\"javascript:download_ext002('2026','FQ', 'BS', '2026_1Q_BS_20261216074349.zip')\">"
        "<a href=\"#\" onclick=\"download_ext002('2015','FY','CE','2015_4Q_CE_20230503040337.zip');\">"
    )
    assert parse_list_html(html) == [
        FnlttLink("2026", "FQ", "BS", "2026_1Q_BS_20261216074349.zip"),
        FnlttLink("2015", "FY", "CE", "2015_4Q_CE_20230503040337.zip"),
    ]


def test_zip_members_decode_cp949_names_and_text() -> None:
    buf = io.BytesIO()
    name = "2026_1분기보고서_01_재무상태표_연결_20261216.txt"
    raw_name = name.encode("cp949")
    placeholder = b"x" * len(raw_name)
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(placeholder.decode(), "항목\n".encode("cp949"))
    body = buf.getvalue().replace(placeholder, raw_name)
    assert zip_members(body) == [(name, "항목\n")]


def test_zip_members_rejects_html_error_page() -> None:
    with pytest.raises(FnlttError):
        zip_members("\r\n<html>잠시후에 다시 이용해 주시기 바랍니다</html>".encode())


@pytest.mark.parametrize(
    ("table", "header", "col"),
    [
        ("fs_bs", "당기 1분기말", "amt_thstrm"),
        ("fs_bs", "전기말", "amt_frmtrm"),
        ("fs_bs", "전전기말", "amt_bfefrmtrm"),
        ("fs_is", "당기 1분기 3개월 ", "amt_thstrm_3m"),
        ("fs_is", "당기 1분기 누적", "amt_thstrm"),
        ("fs_is", "전기 1분기 3개월", "amt_frmtrm_3m"),
        ("fs_is", "전기 1분기 누적", "amt_frmtrm_acc"),
        ("fs_is", "전기", "amt_frmtrm"),
        ("fs_cf", "당기1분기", "amt_thstrm"),
        ("fs_cf", "전기1분기", "amt_frmtrm_acc"),
        ("fs_cf", "전전기", "amt_bfefrmtrm"),
        ("fs_bs", "", None),
    ],
)
def test_amount_column_rules(table: str, header: str, col: str | None) -> None:
    assert amount_column(table, header) == col


def test_amount_column_rejects_unknown_or_foreign_header() -> None:
    with pytest.raises(FnlttError):
        amount_column("fs_bs", "합계")
    with pytest.raises(FnlttError):
        amount_column("fs_bs", "당기 1분기 3개월")


def test_rows_from_bs_txt_normalizes_keys_amounts_and_dedupes() -> None:
    text = _txt(
        ["당기 1분기말", "전기말", "전전기말", ""],
        f"{META_A}\tifrs-full_AssetsAbstract\t자산 [abstract]\t\t\t\t",
        f"{META_A}\tifrs-full_Assets\t   자산총계\t1,234\t-56\t\t",
        f"{META_A}\tifrs-full_Assets\t   자산총계\t1,234\t-56\t\t",
        " 재무상태표, 보험 - 별도\t[null]\tDB생명\t기타법인\t651\t보험업\t12\t2026-03-31\t1분기보고서\tKRW\tdart_Cash\t현금\t7\t\t\t",
    )
    rows = rows_from_txt(_link("BS"), "2026_1분기보고서_01_재무상태표_20261216.txt", text, CODES)
    assert len(rows) == 2
    assert rows[0] == {
        "bsns_year": "2026",
        "reprt_code": "11013",
        "fs_div": "OFS",
        "stock_code": "060310",
        "corp_name": "3S",
        "stmt_kind": "재무상태표, 유동/비유동법 - 별도",
        "account_id": "ifrs-full_Assets",
        "account_nm": "자산총계",
        "settle_dt": "2026-06-30",
        "currency": "KRW",
        "corp_code": "00123456",
        "generated_on": "2026-12-16 07:43:49",
        "source_file": "2026_1분기보고서_01_재무상태표_20261216.txt",
        "amt_thstrm": "1234",
        "amt_frmtrm": "-56",
        "amt_bfefrmtrm": "",
        "line_no": "1",
        "line_id": "2026_1분기보고서_01_재무상태표_20261216.txt:1",
    }
    assert rows[1]["line_no"] == "2"
    assert rows[1]["stock_code"] == ""
    assert rows[1]["corp_code"] == ""
    assert rows[1]["stmt_kind"] == "재무상태표, 보험 - 별도"


def test_rows_from_is_txt_fy_header_with_blank_columns_and_cfs() -> None:
    text = _txt(
        ["", "당기", "", "", "전기", "전전기", ""],
        f"{META_A}\tifrs-full_Revenue\t매출액\t\t100\t\t\t90\t80",
    )
    rows = rows_from_txt(_link("PL", "FY"), "2025_사업보고서_02_손익계산서_연결_20261218.txt", text, CODES)
    assert rows[0]["fs_div"] == "CFS"
    assert rows[0]["reprt_code"] == "11011"
    assert {k: rows[0][k] for k in rows[0] if k.startswith("amt_")} == {
        "amt_thstrm_3m": "",
        "amt_thstrm": "100",
        "amt_frmtrm_3m": "",
        "amt_frmtrm_acc": "",
        "amt_frmtrm": "90",
        "amt_bfefrmtrm": "80",
    }


def test_rows_from_txt_fails_on_value_under_blank_header_or_non_number() -> None:
    blank = _txt(["", "당기", "전기", "전전기"], f"{META_A}\tx\ty\t5\t1\t2\t3")
    with pytest.raises(FnlttError):
        rows_from_txt(_link("PL", "FY"), "a_02_손익계산서_x.txt", blank, CODES)
    bad = _txt(["당기", "전기", "전전기"], f"{META_A}\tx\ty\tabc\t\t")
    with pytest.raises(FnlttError):
        rows_from_txt(_link("BS", "FY"), "a_01_재무상태표_x.txt", bad, CODES)


def test_rows_from_sce_matrix_unrolls_components() -> None:
    blank = "\t\t\t"
    text = _txt(
        [],
        f"{META_A}{blank}ifrs-full_ComponentsOfEquityDomain\tifrs-full_ComponentsOfEquityDomain",
        f"{META_A}{blank}ifrs-full_IssuedCapitalMember\tdart_CapitalSurplusMember",
        f"{META_A}{blank}자본의 구성요소\t자본의 구성요소",
        f"{META_A}{blank}자본금\t기타불입자본",
        f"{META_A}\tdart_EquityAtBeginningOfPeriod\t  2026.01.01 (기초자본)\t10\t",
        f"{META_A}\tifrs-full_Equity\t  2026.03.31 (자본총계)\t11\t-2",
    )
    rows = rows_from_txt(_link("CE"), "2026_1분기보고서_05_자본변동표_20261216.txt", text, CODES)
    got = [(r["account_id"], r["account_nm"], r["component_id"], r["component_nm"], r["amount_col"], r["amount"]) for r in rows]
    assert got == [
        ("dart_EquityAtBeginningOfPeriod", "2026.01.01 (기초자본)", "ifrs-full_IssuedCapitalMember", "자본금", "", "10"),
        ("ifrs-full_Equity", "2026.03.31 (자본총계)", "ifrs-full_IssuedCapitalMember", "자본금", "", "11"),
        ("ifrs-full_Equity", "2026.03.31 (자본총계)", "dart_CapitalSurplusMember", "기타불입자본", "", "-2"),
    ]


def test_rows_from_txt_joins_record_split_by_newline_in_cell() -> None:
    blank = "\t\t\t"
    text = _txt(
        [],
        f"{META_A}{blank}ifrs-full_IssuedCapitalMember\tdart_CapitalSurplusMember",
        f"{META_A}{blank}자본금\t기타불입",
        "자본\t",
        f"{META_A}\tifrs-full_Equity\t자본총계\t1\t2",
    )
    rows = rows_from_txt(_link("CE"), "a_05_자본변동표_x.txt", text, CODES)
    assert [(r["component_nm"], r["amount"]) for r in rows] == [("자본금", "1"), ("기타불입 자본", "2")]


def test_rows_from_sce_flat_file_uses_amount_col() -> None:
    text = _txt(
        ["당기 1분기말", "전기말", "전전기말", ""],
        f"{META_A}\tdart_EquityAtBeginningOfPeriod\t기초자본\t5\t4\t\t",
    )
    rows = rows_from_txt(_link("CE"), "2026_1분기보고서_05_자본변동표_은행_20261216.txt", text, CODES)
    got = [(r["component_id"], r["component_nm"], r["amount_col"], r["amount"]) for r in rows]
    assert got == [("", "", "당기 1분기말", "5"), ("", "", "전기말", "4")]


def test_rows_from_sce_rejects_odd_header_block() -> None:
    blank = "\t\t\t"
    text = _txt(
        [],
        f"{META_A}{blank}a",
        f"{META_A}{blank}b",
        f"{META_A}{blank}c",
        f"{META_A}\tx\ty\t1",
    )
    with pytest.raises(FnlttError):
        rows_from_txt(_link("CE"), "a_05_자본변동표_x.txt", text, CODES)


def test_schema_sql_creates_four_tables_with_numeric_amounts() -> None:
    sql = fnltt_schema_sql()
    for table in ("fs_bs", "fs_is", "fs_cf", "fs_sce"):
        assert f"CREATE TABLE IF NOT EXISTS dart.{table}" in sql
        assert f"ON dart.{table} (bsns_year, reprt_code, generated_on)" in sql
    assert "amt_thstrm_3m numeric" in sql
    assert "component_id text" in sql
    assert "settle_dt date" in sql


def test_schema_sql_adds_line_columns_to_existing_tables_with_unique_index() -> None:
    sql = fnltt_schema_sql()
    for table in ("fs_bs", "fs_is", "fs_cf", "fs_sce"):
        assert (
            f"ALTER TABLE dart.{table} ADD COLUMN IF NOT EXISTS line_no integer, "
            "ADD COLUMN IF NOT EXISTS line_id text;"
        ) in sql
        assert f"CREATE UNIQUE INDEX IF NOT EXISTS {table}_line_idx ON dart.{table} (line_id);" in sql


def test_line_id_backfill_numbers_only_unassigned_rows_per_source_file() -> None:
    sql = line_id_backfill_sql()
    for table in ("fs_bs", "fs_is", "fs_cf", "fs_sce"):
        assert f"UPDATE dart.{table} f SET line_no = s.rn, line_id = f.source_file || ':' || s.rn" in sql
        assert f"FROM dart.{table} WHERE line_id IS NULL" in sql
    assert sql.count("row_number() OVER (PARTITION BY source_file ORDER BY ctid)") == 4


def test_summary_accounts_cover_agreed_properties() -> None:
    assert len(SUMMARY_ACCOUNTS["fs_bs"]) == 13
    assert len(SUMMARY_ACCOUNTS["fs_is"]) == 12
    assert len(SUMMARY_ACCOUNTS["fs_cf"]) == 7
    assert SUMMARY_ACCOUNTS["fs_bs"]["total_assets"] == "ifrs-full_Assets"
    assert SUMMARY_ACCOUNTS["fs_is"]["operating_income"] == "dart_OperatingIncomeLoss"
    assert SUMMARY_ACCOUNTS["fs_cf"]["capex"] == (
        "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"
    )


def test_summary_views_pick_first_reported_line_per_statement() -> None:
    sql = summary_views_sql()
    for table in ("fs_bs", "fs_is", "fs_cf"):
        assert f"CREATE MATERIALIZED VIEW IF NOT EXISTS dart.{table}_summary AS" in sql
        assert f"CREATE UNIQUE INDEX IF NOT EXISTS {table}_summary_ext_idx ON dart.{table}_summary (ext_id);" in sql
        assert f"CREATE INDEX IF NOT EXISTS {table}_summary_corp_idx ON dart.{table}_summary (corp_code);" in sql
    assert "fs_sce_summary" not in sql
    assert "max(settle_dt)::text AS settle_dt" in sql
    assert "corp_code || '|' || bsns_year || '|' || reprt_code || '|' || fs_div AS ext_id" in sql
    assert (
        "(array_agg(amt_thstrm::float8 ORDER BY source_file, line_no) "
        "FILTER (WHERE account_id = 'ifrs-full_Revenue'))[1] AS revenue"
    ) in sql
    assert sql.count("WHERE corp_code <> ''") == 3
    assert "GROUP BY corp_code, bsns_year, reprt_code, fs_div" in sql


def test_summary_views_rebuild_drops_first() -> None:
    assert "DROP MATERIALIZED VIEW" not in summary_views_sql()
    sql = summary_views_sql(rebuild=True)
    for table in ("fs_bs", "fs_is", "fs_cf"):
        assert f"DROP MATERIALIZED VIEW IF EXISTS dart.{table}_summary;" in sql
        assert sql.index(f"DROP MATERIALIZED VIEW IF EXISTS dart.{table}_summary;") < sql.index(
            f"CREATE MATERIALIZED VIEW IF NOT EXISTS dart.{table}_summary AS"
        )


def test_line_views_expose_double_amount_and_composite_statement_keys() -> None:
    sql = line_views_sql()
    for table in ("fs_bs", "fs_is", "fs_cf"):
        assert f"CREATE OR REPLACE VIEW dart.{table}_line AS" in sql
        assert f"FROM dart.{table} WHERE corp_code <> '';" in sql
    assert "fs_sce_line" not in sql
    assert "line_id AS ext_id, corp_code, bsns_year, reprt_code, fs_div, account_id, account_nm, amt_thstrm::float8 AS amount" in sql


def test_refresh_summary_is_concurrent_for_three_views() -> None:
    sql = refresh_summary_sql()
    for table in ("fs_bs", "fs_is", "fs_cf"):
        assert f"REFRESH MATERIALIZED VIEW CONCURRENTLY dart.{table}_summary;" in sql


def test_corp_code_fill_sql_uses_entity_prefix_for_unlisted_rows() -> None:
    sql = corp_code_fill_sql()
    assert "'^entity([0-9]{8})_'" in sql
    for table in ("fs_bs", "fs_is", "fs_cf", "fs_sce"):
        assert f"FROM dart.{table}" in sql
        assert f"UPDATE dart.{table} f SET corp_code" in sql
    assert "component_id" in sql
    assert "JOIN dart.corp_master" in sql
    assert "HAVING count(DISTINCT corp_code) = 1" in sql
    assert sql.count("f.stock_code = '' AND f.corp_code = ''") == 8


def test_load_corp_aliases_reads_csv(tmp_path: Path) -> None:
    path = tmp_path / "alias.csv"
    path.write_text("corp_name,corp_code,evidence\n야나두,01157545,\"동명 중 정기보고서 제출, 2026\"\n", encoding="utf-8")
    assert load_corp_aliases(path) == {"야나두": "01157545"}


def test_load_corp_aliases_rejects_bad_code_and_duplicates(tmp_path: Path) -> None:
    bad = tmp_path / "bad.csv"
    bad.write_text("corp_name,corp_code,evidence\n가,123,x\n", encoding="utf-8")
    with pytest.raises(FnlttError):
        load_corp_aliases(bad)
    dup = tmp_path / "dup.csv"
    dup.write_text("corp_name,corp_code,evidence\n가,00000001,x\n가,00000002,y\n", encoding="utf-8")
    with pytest.raises(FnlttError):
        load_corp_aliases(dup)


def test_repo_alias_table_is_well_formed() -> None:
    aliases = load_corp_aliases(ALIAS_CSV)
    assert len(aliases) >= 36
    assert aliases["오스템카디오"] == aliases["오스템바스큘라"]


def test_alias_fill_sql_updates_only_unresolved_rows() -> None:
    sql = alias_fill_sql({"야나두": "01157545", "O'Neil": "00000001"})
    assert "'야나두'" in sql and "'O''Neil'" in sql
    assert sql.count("f.stock_code = '' AND f.corp_code = ''") == 4
    for table in ("fs_bs", "fs_is", "fs_cf", "fs_sce"):
        assert f"UPDATE dart.{table} f SET corp_code = a.corp_code FROM (VALUES" in sql
    assert alias_fill_sql({}) == ""


def test_slice_script_replaces_slice_with_copy() -> None:
    row = {
        "bsns_year": "2026", "reprt_code": "11013", "fs_div": "OFS", "stock_code": "",
        "corp_name": 'A "B", C', "stmt_kind": "k", "account_id": "a", "account_nm": "n",
        "settle_dt": "2026-03-31", "currency": "KRW", "corp_code": "", "generated_on": "2026-12-16 07:43:49",
        "source_file": "f.txt", "amt_thstrm": "1", "amt_frmtrm": "", "amt_bfefrmtrm": "",
        "line_no": "1", "line_id": "f.txt:1",
    }
    script = slice_script(_link("BS"), [row])
    lines = script.splitlines()
    assert lines[0] == "BEGIN;"
    assert "DELETE FROM dart.fs_bs WHERE bsns_year = '2026' AND reprt_code = '11013';" in lines
    copy_at = next(i for i, l in enumerate(lines) if l.startswith("COPY dart.fs_bs ("))
    assert "FORMAT csv" in lines[copy_at] and "FORCE_NULL (settle_dt, generated_on, amt_thstrm, amt_frmtrm, amt_bfefrmtrm)" in lines[copy_at]
    assert lines[copy_at].endswith("amt_bfefrmtrm, line_no, line_id) FROM STDIN WITH (FORMAT csv, FORCE_NULL (settle_dt, generated_on, amt_thstrm, amt_frmtrm, amt_bfefrmtrm));")
    assert lines[copy_at + 1].startswith('"2026","11013","OFS","","A ""B"", C"')
    assert lines[copy_at + 1].endswith('"1","f.txt:1"')
    assert lines[copy_at + 2] == "\\."
    assert lines[-1] == "COMMIT;"
