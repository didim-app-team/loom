import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from open_extract import extract_chunk, main, parse_lines, quote_ok, run, summarize  # noqa: E402

TEXT = "현대카드코스모스제1차유동화전문 유한회사는 2026년 11월 09일에 설립된 특별목적법인입니다. 업무는 위탁방식으로 수행합니다."
CHUNK = {"chunk_id": "d:S:0", "doc_id": "d", "group": "G", "section": "S", "text": TEXT}


def fake_chat(reply, ptok=100, otok=20):
    calls = []

    def chat(messages):
        calls.append(messages)
        return {"content": reply, "prompt_tokens": ptok, "out_tokens": otok}

    chat.calls = calls
    return chat


def test_parse_lines_keeps_pipes_inside_quote_and_skips_garbage():
    out = "회사 | 설립되었다 | 2026년 11월 09일 | 설립된 | 특별목적법인\n설명 문장입니다\n a | b | c \n\n"
    got = parse_lines(out)
    assert got == [{"s": "회사", "p": "설립되었다", "o": "2026년 11월 09일", "quote": "설립된 | 특별목적법인"}]


def test_quote_ok_ignores_whitespace_but_not_content():
    assert quote_ok("2026년  11월 09일에 설립된", TEXT)
    assert quote_ok("특별목적 법인입니다.", TEXT)
    assert not quote_ok("2025년 11월 09일에 설립된", TEXT)
    assert not quote_ok("", TEXT)


def test_quote_ok_treats_typographic_and_straight_quotes_alike():
    text = "에어서울 주식회사(“에어서울”)와 진에어(‘진에어’)는 합병한다."
    assert quote_ok('에어서울 주식회사("에어서울")와 진에어(\'진에어\')는 합병한다.', text)
    assert not quote_ok('에어서울 주식회사("에어부산")', text)


def test_extract_chunk_marks_quote_gate_and_records_cost():
    reply = ("현대카드코스모스제1차유동화전문 유한회사 | 설립되었다 | 2026년 11월 09일 | 2026년 11월 09일에 설립된 특별목적법인입니다.\n"
             "회사 | 상장했다 | 코스닥 | 코스닥에 상장했습니다.")
    rec = extract_chunk(CHUNK, fake_chat(reply, ptok=321, otok=45))
    assert [t["quote_ok"] for t in rec["triples"]] == [True, False]
    assert rec["chunk_id"] == "d:S:0" and rec["prompt_tokens"] == 321 and rec["out_tokens"] == 45
    assert rec["error"] is None and rec["seconds"] >= 0


def test_extract_chunk_records_error_instead_of_raising():
    def boom(messages):
        raise TimeoutError("timed out")

    rec = extract_chunk(CHUNK, boom)
    assert rec["triples"] == [] and "timed out" in rec["error"]


def test_run_is_resumable(tmp_path):
    out = tmp_path / "o.jsonl"
    chunks = [CHUNK, {**CHUNK, "chunk_id": "d:S:1"}]
    c1 = fake_chat("a | b | c | 설립된")
    assert run(chunks[:1], out, c1) == 1
    c2 = fake_chat("a | b | c | 설립된")
    assert run(chunks, out, c2) == 1  # 이미 한 청크는 건너뜀
    assert len(c2.calls) == 1
    assert [json.loads(line)["chunk_id"] for line in out.read_text(encoding="utf-8").splitlines()] == ["d:S:0", "d:S:1"]


def test_summarize_reports_quote_rate_and_cost():
    recs = [
        {"group": "G", "triples": [{"quote_ok": True}, {"quote_ok": False}], "prompt_tokens": 100, "out_tokens": 10,
         "seconds": 2.0, "error": None},
        {"group": "G", "triples": [], "prompt_tokens": 50, "out_tokens": 5, "seconds": 1.0, "error": "x"},
    ]
    s = summarize(recs)
    assert s["chunks"] == 2 and s["triples"] == 2 and s["quote_rate"] == 0.5
    assert s["errors"] == 1 and s["prompt_tokens"] == 150 and s["seconds"] == 3.0


def test_main_reads_jsonl_and_writes_results(tmp_path, monkeypatch, capsys):
    import open_extract

    src = tmp_path / "chunks.jsonl"
    src.write_text(json.dumps(CHUNK, ensure_ascii=False) + "\n", encoding="utf-8")
    monkeypatch.setattr(open_extract, "ollama_chat", lambda **kw: fake_chat("회사 | 설립되었다 | 법인 | 2026년 11월 09일에 설립된"))
    out = tmp_path / "r.jsonl"
    assert main([str(src), "--out", str(out), "--model", "m"]) == 0
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["triples"][0]["quote_ok"] is True
    assert "quote_rate" in capsys.readouterr().out


def test_request_body_omits_num_ctx_unless_given_to_avoid_model_reload():
    from open_extract import request_body

    msgs = [{"role": "user", "content": "x"}]
    b = request_body("m", "sys", msgs, num_ctx=None, num_predict=900)
    assert "num_ctx" not in b["options"] and b["think"] is False and b["options"]["num_predict"] == 900
    assert b["messages"][0] == {"role": "system", "content": "sys"}
    assert request_body("m", "sys", msgs, num_ctx=8192, num_predict=900)["options"]["num_ctx"] == 8192
