import io
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from code_inventory import cells, enum_table, inventory_path, main, row_labels, summarize  # noqa: E402

XML = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<DOCUMENT><DOCUMENT-NAME ACODE="11306">유상증자 결정</DOCUMENT-NAME>'
    '<EXTRACTION ACODE="AUDIT_CIK" AFEATURE="BOTH">00260116</EXTRACTION>'
    "<TABLE>"
    '<TR><TD>1. 신주수</TD><TE ACODE="CST_CNT">100</TE></TR>'
    '<TR><TD>납입일</TD><TU AUNIT="PYM_DT" AUNITVALUE="20261222">2026.12.22</TU></TR>'
    '<TR><TD>회사명</TD><TE ACODE="CRP_NM">에이</TE><TD>법인구분</TD><TE ACODE="CRP_DST">코스닥</TE></TR>'
    "</TABLE></DOCUMENT>"
)

HTML = (
    "<html><body><table>"
    "<tr><td>1. 거래상대방</td><td>(주)비</td></tr>"
    "<tr><td>2. 거래금액</td><td>85,277</td></tr>"
    "<tr><td>단독 셀</td></tr>"
    "</table></body></html>"
)


def test_cells_use_nearest_label_and_normalized_value():
    got = {c["code"]: c for c in cells(XML)}
    assert "11306" not in got  # DOCUMENT-NAME skipped
    assert got["CST_CNT"] == {"code": "CST_CNT", "label": "1. 신주수", "value": "100", "text": "100", "section": ""}
    assert got["PYM_DT"]["value"] == "20261222" and got["PYM_DT"]["text"] == "2026.12.22"
    assert got["CRP_NM"]["label"] == "회사명"
    assert got["CRP_DST"]["label"] == "법인구분"
    assert got["AUDIT_CIK"] == {"code": "AUDIT_CIK", "label": "", "value": "00260116", "text": "00260116", "section": ""}


def test_cells_fall_back_to_column_header_marked():
    t = (
        "<TABLE><TR><TD>성명</TD><TD>사유</TD></TR>"
        '<TR><TE ACODE="DSM_NM">최</TE><TE ACODE="DSM_RSN">일신상</TE></TR></TABLE>'
    )
    got = {c["code"]: c["label"] for c in cells(t)}
    assert got == {"DSM_NM": "[열] 성명", "DSM_RSN": "[열] 사유"}


def test_row_labels_first_cell_of_multi_cell_rows():
    assert row_labels(HTML) == ["1. 거래상대방", "2. 거래금액"]


def test_row_labels_skip_labels_without_letters():
    t = "<table><tr><td>10,277,800</td><td>x</td></tr><tr><td>(A)</td><td>y</td></tr></table>"
    assert row_labels(t) == ["(A)"]


def test_inventory_path_zip_with_group_regex(tmp_path):
    zp = tmp_path / "20261217000001.zip"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("20261217000001.xml", XML.encode("utf-8"))
    zp.write_bytes(buf.getvalue())
    [rec] = inventory_path(str(zp), group_re=r'DOCUMENT-NAME ACODE="(\d+)"')
    assert rec["doc_id"] == "20261217000001"
    assert rec["group"] == "11306"
    assert {c["code"] for c in rec["cells"]} >= {"CST_CNT", "AUDIT_CIK"}
    assert rec["labels"] == ["1. 신주수", "납입일", "회사명"]


def test_summarize_counts_docs_and_dedups_examples():
    recs = [
        {"group": "G", "cells": [{"code": "X", "label": "라벨", "value": "1"},
                                 {"code": "X", "label": "라벨", "value": "1"}], "labels": ["가"]},
        {"group": "G", "cells": [{"code": "X", "label": "다른", "value": "2"}], "labels": ["가", "나"]},
    ]
    [g] = summarize(recs)
    assert g["group"] == "G" and g["n"] == 2
    [x] = g["codes"]
    assert x["code"] == "X" and x["docs"] == 2 and x["examples"] == ["1", "2"]
    assert x["label"] == "라벨"  # most common
    assert g["labels"][0] == {"label": "가", "docs": 2}


def test_main_writes_markdown_per_group(tmp_path, capsys):
    p = tmp_path / "a.xml"
    p.write_text(XML, encoding="utf-8")
    assert main([str(p), "--group-re", r'DOCUMENT-NAME ACODE="(\d+)"']) == 0
    out = capsys.readouterr().out
    assert "### 11306 (n=1)" in out
    assert "| CST_CNT | 1. 신주수 | 1/1 | 100 |" in out


SECTIONED = (
    '<DOCUMENT><DOCUMENT-NAME ACODE="11013">분기</DOCUMENT-NAME>'
    '<TITLE AASSOCNOTE="D-0-8-1-0">임원</TITLE>'
    '<TABLE><TR><TE ACODE="SH5_NM_T">김</TE><TU AUNIT="SH5_SEX" AUNITVALUE="1">남</TU></TR></TABLE>'
    '<TITLE AASSOCNOTE="D-0-7-0-0">주주</TITLE>'
    '<TABLE><TR><TE ACODE="SH5_NM_T">이</TE><TU AUNIT="SH5_SEX" AUNITVALUE="2">여</TU>'
    '<TU AUNIT="BASE_DT" AUNITVALUE="20260930">2026.09.30</TU></TR></TABLE></DOCUMENT>'
)
SECTION_RE = r'<TITLE\b[^>]*AASSOCNOTE="([^"]+)"'


def test_cells_carry_section_when_section_re_given():
    got = cells(SECTIONED, section_re=SECTION_RE)
    by = {(c["section"], c["code"]) for c in got}
    assert ("D-0-8-1-0", "SH5_NM_T") in by and ("D-0-7-0-0", "SH5_NM_T") in by
    assert all(c["section"] for c in got)
    assert {c["section"] for c in cells(SECTIONED)} == {""}  # default: no section


def test_summarize_by_section_splits_reused_codes():
    recs = [{"group": "G", "labels": [], "cells": cells(SECTIONED, section_re=SECTION_RE)}]
    out = {g["group"]: g for g in summarize(recs, by_section=True)}
    assert set(out) == {"G / D-0-8-1-0", "G / D-0-7-0-0"}
    assert {c["code"] for c in out["G / D-0-7-0-0"]["codes"]} == {"SH5_NM_T", "SH5_SEX", "BASE_DT"}


def test_enum_table_pairs_value_with_text_and_skips_dates():
    recs = [{"group": "G", "labels": [], "cells": cells(SECTIONED, section_re=SECTION_RE)}]
    et = enum_table(recs)
    assert et == {("G", "SH5_SEX"): {"1": "남", "2": "여"}}


def test_enum_table_never_mixes_value_spaces_of_different_groups_or_sections():
    mk = lambda g, v, t, sec: {"group": g, "labels": [], "cells": [  # noqa: E731
        {"code": "KND", "label": "", "value": v, "text": t, "section": sec}]}
    recs = [mk("A", "1", "보통주", "s1"), mk("B", "1", "주가연계증권", "s1"), mk("A", "11", "의결권주", "s2")]
    assert enum_table(recs) == {("A", "KND"): {"1": "보통주", "11": "의결권주"}, ("B", "KND"): {"1": "주가연계증권"}}
    assert enum_table(recs, by_section=True) == {
        ("A / s1", "KND"): {"1": "보통주"}, ("A / s2", "KND"): {"11": "의결권주"},
        ("B / s1", "KND"): {"1": "주가연계증권"}}


def test_main_by_section_and_enums(tmp_path, capsys):
    p = tmp_path / "a.xml"
    p.write_text(SECTIONED, encoding="utf-8")
    assert main([str(p), "--group-re", r'DOCUMENT-NAME ACODE="(\d+)"', "--section-re", SECTION_RE,
                 "--by-section", "--enums"]) == 0
    out = capsys.readouterr().out
    assert "### 11013 / D-0-8-1-0 (n=1)" in out
    assert "| 11013 / D-0-8-1-0 | SH5_SEX | 1=남 |" in out and "| 11013 / D-0-7-0-0 | SH5_SEX | 2=여 |" in out


UNCODED = (
    '<DOCUMENT><DOCUMENT-NAME ACODE="80706">수익증권</DOCUMENT-NAME>'
    "<TABLE><TR><TD>1. 거래상대방</TD><TD>A사</TD></TR></TABLE></DOCUMENT>"
)
MIXED = (
    '<DOCUMENT><TITLE AASSOCNOTE="S1">가</TITLE>'
    "<TABLE><TR><TD>소계 항목</TD><TD>1</TD></TR></TABLE>"
    '<TITLE AASSOCNOTE="S2">나</TITLE>'
    '<TABLE><TR><TD>이름</TD><TE ACODE="NM">김</TE></TR></TABLE></DOCUMENT>'
)


def test_by_section_keeps_documents_without_any_code():
    recs = [{"group": "80706", "cells": cells(UNCODED, section_re=SECTION_RE), "labels": row_labels(UNCODED)}]
    out = summarize(recs, by_section=True)
    assert [g["group"] for g in out] == ["80706 / (머리)"]
    assert [x["label"] for x in out[0]["labels"]] == ["1. 거래상대방"]


def test_record_splits_labels_by_section(tmp_path):
    p = tmp_path / "d.xml"
    p.write_text(MIXED, encoding="utf-8")
    rec = inventory_path(str(p), None, section_re=SECTION_RE)[0]
    assert rec["sec_labels"] == {"S1": ["소계 항목"], "S2": ["이름"]}
    out = {g["group"]: g for g in summarize([{**rec, "group": "G"}], by_section=True)}
    assert [x["label"] for x in out["G / S1"]["labels"]] == ["소계 항목"]
    assert [c["code"] for c in out["G / S1"]["codes"]] == []
    assert [c["code"] for c in out["G / S2"]["codes"]] == ["NM"]


def test_outline_one_row_per_group_section(tmp_path, capsys):
    p = tmp_path / "d.xml"
    p.write_text(MIXED, encoding="utf-8")
    assert main([str(p), "--group-re", r"(AASSOCNOTE)", "--section-re", SECTION_RE, "--outline"]) == 0
    out = capsys.readouterr().out
    assert "| AASSOCNOTE / S1 |  | 1 | 0 | 1 | " in out  # 코드 0, 라벨 1 → 표 파싱 장
    assert "| AASSOCNOTE / S2 |  | 1 | 1 | 0 | " in out  # 코드 1, 라벨은 코드가 설명 → 0


def test_outline_shows_section_name_when_regex_has_second_group(tmp_path, capsys):
    p = tmp_path / "d.xml"
    p.write_text(MIXED, encoding="utf-8")
    named = r'<TITLE\b[^>]*AASSOCNOTE="([^"]+)"[^>]*>([^<]*)'
    assert main([str(p), "--group-re", r"(AASSOCNOTE)", "--section-re", named, "--outline"]) == 0
    out = capsys.readouterr().out
    assert "| AASSOCNOTE / S1 | 가 | 1 | 0 | 1 | " in out
    assert "| group / section | name |" in out


def test_enums_respects_groups_filter(tmp_path, capsys):
    p = tmp_path / "a.xml"
    p.write_text(SECTIONED, encoding="utf-8")
    assert main([str(p), "--group-re", r'DOCUMENT-NAME ACODE="(\d+)"', "--groups", "99999", "--enums"]) == 0
    assert "SH5_SEX" not in capsys.readouterr().out


PROSE = (
    '<DOCUMENT><TITLE AASSOCNOTE="P1">서술 장</TITLE><P>가나다라마바사 아자차카타파하 열네글자 이상입니다.</P>'
    '<TITLE AASSOCNOTE="P2">표 장</TITLE><TABLE><TR><TD>이름</TD><TE ACODE="NM">김</TE></TR></TABLE></DOCUMENT>'
)


def test_outline_lists_prose_only_sections_with_char_count(tmp_path, capsys):
    p = tmp_path / "d.xml"
    p.write_text(PROSE, encoding="utf-8")
    named = r'<TITLE\b[^>]*AASSOCNOTE="([^"]+)"[^>]*>([^<]*)'
    assert main([str(p), "--group-re", r"(AASSOCNOTE)", "--section-re", named, "--outline"]) == 0
    out = capsys.readouterr().out
    assert "| group / section | name | n | codes | uncoded labels | chars |" in out
    row = next(line for line in out.splitlines() if line.startswith("| AASSOCNOTE / P1 |"))
    assert row.startswith("| AASSOCNOTE / P1 | 서술 장 | 1 | 0 | 0 | ") and int(row.rstrip(" |").split("|")[-1]) > 20
