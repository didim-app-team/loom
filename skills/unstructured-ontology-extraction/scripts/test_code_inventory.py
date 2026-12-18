import io
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from code_inventory import cells, inventory_path, main, row_labels, summarize  # noqa: E402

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
    assert got["CST_CNT"] == {"code": "CST_CNT", "label": "1. 신주수", "value": "100"}
    assert got["PYM_DT"]["value"] == "20261222"
    assert got["CRP_NM"]["label"] == "회사명"
    assert got["CRP_DST"]["label"] == "법인구분"
    assert got["AUDIT_CIK"] == {"code": "AUDIT_CIK", "label": "", "value": "00260116"}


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
