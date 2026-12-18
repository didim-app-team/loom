import io
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from doc_profile import profile_bytes, profile_path, summarize  # noqa: E402

XML = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<DOCUMENT><DOCUMENT-NAME ACODE="11306">유상증자 결정</DOCUMENT-NAME>'
    '<COMPANY-NAME AREGCIK="00126380">회사</COMPANY-NAME>'
    '<TITLE AASSOCNOTE="D-0-1-0-0">결정</TITLE>'
    '<TABLE><TR><TD>신주수</TD><TE ACODE="CST_CNT">100</TE></TR>'
    '<TR><TD>납입일</TD><TU AUNIT="PYM_DT" AUNITVALUE="20261222">2026.12.22</TU></TR></TABLE>'
    "</DOCUMENT>"
)


def test_xml_profile_attrs_tables_and_ids():
    rec = profile_bytes("a.xml", XML.encode("utf-8"), {"corp_code": r'AREGCIK="(\d{8})"'})
    assert rec["markup"] == "xml"
    assert rec["root"] == "DOCUMENT"
    assert rec["encoding_declared"] == "utf-8"
    assert rec["encoding_actual"] == "utf-8"
    assert rec["encoding_mismatch"] is False
    assert rec["tables"] == 1
    assert rec["ids"] == {"corp_code": "00126380"}
    assert rec["attrs"]["ACODE"] == {"count": 2, "distinct": 2}
    assert rec["attrs"]["AASSOCNOTE"]["count"] == 1
    assert rec["text_chars"] == len("유상증자 결정 회사 결정 신주수 100 납입일 2026.12.22")


def test_html_declared_euc_kr_but_actually_utf8():
    html = '<html><head><meta charset="euc-kr"><style>.x{}</style></head><body><table><tr><td>제목</td></tr></table></body></html>'
    rec = profile_bytes("b.html", html.encode("utf-8"))
    assert rec["markup"] == "html"
    assert rec["encoding_declared"] == "euc-kr"
    assert rec["encoding_actual"] == "utf-8"
    assert rec["encoding_mismatch"] is True
    assert rec["text_chars"] == 2


def test_cp949_text_and_pdf():
    rec = profile_bytes("c.txt", "가나다 라".encode("cp949"))
    assert rec["markup"] == "text"
    assert rec["encoding_actual"] == "cp949"
    assert rec["text_chars"] == 5
    pdf = profile_bytes("d.pdf", b"%PDF-1.7\n...")
    assert pdf["markup"] == "pdf"
    assert pdf["text_chars"] is None


def test_zip_members_profiled(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("m1.xml", XML)
        z.writestr("m2.txt", "hello")
    p = tmp_path / "doc1.zip"
    p.write_bytes(buf.getvalue())
    recs = profile_path(str(p))
    assert [r["member"] for r in recs] == ["m1.xml", "m2.txt"]
    assert all(r["doc_id"] == "doc1" and r["container"] == "zip" and r["members"] == 2 for r in recs)


def test_summarize_by_group():
    recs = [
        {"group": "A", "markup": "xml", "text_chars": 10, "tables": 1, "attrs": {"ACODE": {"count": 3, "distinct": 2}}, "ids": {"corp_code": "1"}, "encoding_mismatch": False},
        {"group": "A", "markup": "xml", "text_chars": 30, "tables": 3, "attrs": {}, "ids": {}, "encoding_mismatch": False},
        {"group": "B", "markup": "html", "text_chars": 5, "tables": 0, "attrs": {}, "ids": {}, "encoding_mismatch": True},
    ]
    out = {r["group"]: r for r in summarize(recs, "group")}
    assert out["A"]["n"] == 2
    assert out["A"]["markup"] == {"xml": 2}
    assert out["A"]["text_chars"] == (10, 30)
    assert out["A"]["tables"] == (1, 3)
    assert out["A"]["coded_docs"] == 1
    assert out["A"]["id_coverage"] == {"corp_code": 1}
    assert out["B"]["encoding_mismatch"] == 1


def test_coded_requires_min_code_count():
    recs = [
        {"group": "J", "markup": "xml", "text_chars": 1, "tables": 1, "attrs": {"ACODE": {"count": 1, "distinct": 1}}, "ids": {}},
        {"group": "J", "markup": "xml", "text_chars": 1, "tables": 1, "attrs": {"ACODE": {"count": 2, "distinct": 2}, "AUNIT": {"count": 1, "distinct": 1}}, "ids": {}},
    ]
    out = summarize(recs, "group", code_attrs=["ACODE", "AUNIT"], min_codes=3)
    assert out[0]["coded_docs"] == 1


def test_summarize_counts_distinct_id_values():
    recs = [
        {"group": "J", "markup": "xml", "text_chars": 1, "tables": 1, "attrs": {}, "ids": {"form": "80702"}},
        {"group": "J", "markup": "xml", "text_chars": 1, "tables": 1, "attrs": {}, "ids": {"form": "80706"}},
        {"group": "J", "markup": "xml", "text_chars": 1, "tables": 1, "attrs": {}, "ids": {"form": "80706"}},
    ]
    out = summarize(recs, "group")
    assert out[0]["id_distinct"] == {"form": 2}
