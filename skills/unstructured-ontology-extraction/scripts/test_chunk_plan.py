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


def _mk(group, i, chars=500, codes=0, doc="d"):
    return {"doc_id": f"{doc}{i}", "group": group, "section": "S", "name": "", "chunk_id": f"{group}:{i}",
            "kind": "text", "chars": chars, "tables": 0, "codes": codes, "split": False, "text": "x" * chars}


def test_sample_is_per_group_seeded_and_skips_coded_and_tiny():
    from chunk_plan import sample

    chunks = [_mk("A", i) for i in range(30)] + [_mk("B", i) for i in range(3)]
    chunks += [_mk("A", 100 + i, codes=2) for i in range(5)] + [_mk("A", 200, chars=50)]
    got = sample(chunks, per_group=10, seed=7)
    ids = [c["chunk_id"] for c in got]
    assert sum(c["group"] == "A" for c in got) == 10 and sum(c["group"] == "B" for c in got) == 3
    assert all(c["codes"] == 0 and c["chars"] >= 200 for c in got)
    assert ids == [c["chunk_id"] for c in sample(chunks, per_group=10, seed=7)]  # 재현
    assert ids != [c["chunk_id"] for c in sample(chunks, per_group=10, seed=8)]


def test_sample_spreads_over_documents_before_repeating_one():
    from chunk_plan import sample

    big = [{**_mk("A", i), "doc_id": "big"} for i in range(50)]
    small = [{**_mk("A", 100 + i), "doc_id": "small"} for i in range(3)]
    got = sample(big + small, per_group=6, seed=1)
    assert sum(c["doc_id"] == "small" for c in got) == 3 and sum(c["doc_id"] == "big" for c in got) == 3


def test_main_sample_writes_only_sampled_chunks(tmp_path, capsys):
    p = tmp_path / "D1.xml"
    p.write_text(DOC, encoding="utf-8")
    out = tmp_path / "s.jsonl"
    assert main([str(p), "--group-re", r'DOCUMENT-NAME ACODE="(\d+)"', "--section-re", SR, "--max-chars", "1000",
                 "--sample", "2", "--seed", "1", "--min-chars", "5", "--jsonl", str(out)]) == 0
    import json
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert 0 < len(rows) <= 2 and all(r["codes"] == 0 for r in rows)


def test_main_manifest_supplies_group_when_document_has_no_form_code(tmp_path, capsys):
    p = tmp_path / "H1.html"
    p.write_text("<html><body><p>" + "가나다라마바사 " * 60 + "</p></body></html>", encoding="utf-8")
    m = tmp_path / "m.tsv"
    m.write_text("rcept_no\tdetail_ty\nH1\tI001\n", encoding="utf-8")
    assert main([str(p), "--group-re", r'DOCUMENT-NAME ACODE="(\d+)"', "--manifest", str(m), "--id-col", "rcept_no",
                 "--group-col", "detail_ty"]) == 0
    assert "| I001 / (머리) |" in capsys.readouterr().out


def test_style_and_script_content_is_not_chunk_text():
    html = ("<html><head><style>.xforms td { font-family: 돋움체; }</style>"
            "<script>var a = 1;</script></head><body><p>실제 본문 문장입니다.</p></body></html>")
    chunks = chunk_doc(html, "H", "G", max_chars=1000)
    body = " ".join(c["text"] for c in chunks)
    assert "실제 본문 문장입니다." in body and "font-family" not in body and "var a" not in body
