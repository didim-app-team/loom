import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from chunk_plan import chunk_doc, main, summarize, units  # noqa: E402

SR = r'<TITLE\b[^>]*AASSOCNOTE="([^"]+)"[^>]*>([^<]*)'
BIG_TABLE = "<TABLE>" + "".join(f"<TR><TD>행{i}</TD><TD>{'가' * 20}</TD></TR>" for i in range(20)) + "</TABLE>"
DOC = (
    '<DOCUMENT><DOCUMENT-NAME ACODE="11011">사업보고서</DOCUMENT-NAME>'
    '<TITLE AASSOCNOTE="CORRECTION">정 정 신 고</TITLE><P>정정 사유 설명입니다.</P>'
    '<TITLE AASSOCNOTE="S1">사업의 개요</TITLE>'
    "<P>첫 문단입니다. 회사는 반도체를 만든다.</P>"
    "<TABLE><TR><TD>제품</TD><TD>메모리</TD></TR></TABLE>"
    "<P>둘째 문단입니다.</P>"
    '<TITLE AASSOCNOTE="S2">임원</TITLE>'
    '<TABLE><TR><TD>성명</TD><TE ACODE="SH5_NM_T">김</TE></TR></TABLE>'
    '<TITLE AASSOCNOTE="S3">상세표</TITLE>' + BIG_TABLE + "</DOCUMENT>"
)


def test_units_keep_tables_atomic():
    got = units("<P>앞 글</P><TABLE><TR><TD>a</TD></TR></TABLE><P>뒤 글</P>")
    assert [k for k, _ in got] == ["text", "table", "text"]


def test_chunk_doc_splits_on_sections_and_tags_ids():
    chunks = chunk_doc(DOC, "D1", "11011", section_re=SR, max_chars=1000)
    by = {c["section"]: c for c in chunks}
    assert set(by) == {"(머리)", "CORRECTION", "S1", "S2", "S3"}
    assert by["S1"]["chunk_id"] == "D1:S1:0" and by["S1"]["name"] == "사업의 개요"
    assert by["S1"]["kind"] == "mixed" and by["S2"]["codes"] == 1 and by["S1"]["codes"] == 0


def test_small_max_flushes_before_overflow_keeps_context_with_table_and_flags_oversize():
    chunks = chunk_doc(DOC, "D1", "11011", section_re=SR, max_chars=30)
    s1 = [c for c in chunks if c["section"] == "S1"]
    assert [c["kind"] for c in s1] == ["text", "mixed"]  # 표 + 뒤 짧은 글은 한 청크
    s3 = [c for c in chunks if c["section"] == "S3"]
    assert len(s3) > 1 and all(c["kind"] == "table" and c["split"] and c["chars"] <= 30 for c in s3)


def test_oversize_table_splits_by_rows_repeating_header():
    rows = "".join(f"<TR><TD>r{i}</TD><TD>값{i}</TD></TR>" for i in range(10))
    doc = '<TITLE AASSOCNOTE="T">t</TITLE><TABLE><TR><TH>구분</TH><TH>내용</TH></TR>' + rows + "</TABLE>"
    chunks = chunk_doc(doc, "D", "G", section_re=SR, max_chars=40)
    assert len(chunks) > 1 and all(c["text"].startswith("구분 | 내용") for c in chunks)
    assert all(c["chars"] <= 40 and c["split"] for c in chunks)
    assert sum(c["text"].count("값") for c in chunks) == 10  # 행 누락·중복 없음


def test_layout_table_with_long_prose_cell_splits_into_sentences():
    prose = " ".join(f"위험 문장{i}입니다." for i in range(30))
    doc = f'<TITLE AASSOCNOTE="R">r</TITLE><TABLE><TR><TD>사업위험</TD><TD>{prose}</TD></TR></TABLE>'
    chunks = chunk_doc(doc, "D", "G", section_re=SR, max_chars=60)
    assert len(chunks) > 1 and all(c["chars"] <= 60 and c["split"] for c in chunks)


def test_long_text_is_split_at_sentence_boundaries_within_max():
    text = "<P>" + " ".join(f"문장{i}입니다." for i in range(40)) + "</P>"
    chunks = chunk_doc('<TITLE AASSOCNOTE="X">x</TITLE>' + text, "D", "G", section_re=SR, max_chars=60)
    assert len(chunks) > 1 and all(c["chars"] <= 60 for c in chunks)
    assert all(not c["split"] for c in chunks)


def test_exclude_drops_sections_by_id_or_name():
    chunks = chunk_doc(DOC, "D1", "11011", section_re=SR, max_chars=1000, exclude_re=r"CORRECTION|상세표")
    assert {c["section"] for c in chunks} == {"(머리)", "S1", "S2"}


def test_summarize_per_group_section():
    chunks = chunk_doc(DOC, "D1", "11011", section_re=SR, max_chars=30)
    rows = {r["group"]: r for r in summarize(chunks)}
    s1 = rows["11011 / S1"]
    assert (s1["docs"], s1["chunks"], s1["tables"], s1["split"], s1["coded"]) == (1, 2, 1, 0, 0)
    assert rows["11011 / S3"]["split"] > 1 and rows["11011 / S2"]["coded"] == 1


def test_main_prints_table(tmp_path, capsys):
    p = tmp_path / "D1.xml"
    p.write_text(DOC, encoding="utf-8")
    assert main([str(p), "--group-re", r'DOCUMENT-NAME ACODE="(\d+)"', "--section-re", SR,
                 "--max-chars", "30", "--exclude", "CORRECTION"]) == 0
    out = capsys.readouterr().out
    assert "| group / section | name | docs | chunks | chars p50 | chars max | tables | split | coded |" in out
    assert "| 11011 / S3 | 상세표 | 1 |" in out and "CORRECTION" not in out
