import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from schema_extract import (  # noqa: E402
    extract_chunk,
    gate,
    regate,
    relation_format,
    run,
    summarize,
    validate_schema,
)

SCHEMA = {
    "entity_types": {"Person": "자연인", "Organization": "법인·기관", "CorporateEvent": "결정·계약 이벤트"},
    "relations": {
        "OFFICER_OF": {"from": ["Person"], "to": ["Organization"], "def": "임원", "roles": []},
        "PARTICIPATES_IN": {"from": ["Organization", "Person"], "to": ["CorporateEvent"], "def": "참여",
                            "roles": ["양도", "양수"]},
    },
}
TEXT = "김용태는 現 법무법인(유)화우 고문이다. 당사는 (주)가나와 주식매매계약을 체결했다."
CHUNK = {"chunk_id": "d:S:0", "doc_id": "d", "group": "I001", "section": "S", "text": TEXT}
ENT = {"김용태": "Person", "법무법인(유)화우": "Organization", "(주)가나": "Organization",
       "주식매매계약": "CorporateEvent"}


def rel(s, p, o, quote, role=None):
    return {"subject": s, "predicate": p, "object": o, "role": role, "quote": quote}


def test_validate_schema_rejects_unknown_type():
    bad = {"entity_types": {"Person": "x"}, "relations": {"R": {"from": ["Person"], "to": ["Nope"], "def": "d"}}}
    try:
        validate_schema(bad)
    except ValueError as e:
        assert "Nope" in str(e)
    else:
        raise AssertionError("expected ValueError")
    validate_schema(SCHEMA)


def test_gate_pass():
    r = rel("김용태", "OFFICER_OF", "법무법인(유)화우", "김용태는 現 법무법인(유)화우 고문이다.")
    assert gate(r, ENT, SCHEMA, TEXT) == "pass"


def test_gate_quote_not_in_chunk():
    r = rel("김용태", "OFFICER_OF", "법무법인(유)화우", "김용태는 법무법인 화우의 대표다.")
    assert gate(r, ENT, SCHEMA, TEXT) == "quote"


def test_gate_predicate_not_in_schema():
    r = rel("김용태", "LIKES", "법무법인(유)화우", "김용태는 現 법무법인(유)화우 고문이다.")
    assert gate(r, ENT, SCHEMA, TEXT) == "schema"


def test_gate_domain_range_mismatch():
    r = rel("법무법인(유)화우", "OFFICER_OF", "김용태", "김용태는 現 법무법인(유)화우 고문이다.")
    assert gate(r, ENT, SCHEMA, TEXT) == "schema"


def test_gate_rejects_self_relation():
    r = rel("김용태", "OFFICER_OF", "김용태", "김용태는 現 법무법인(유)화우 고문이다.")
    ent = {**ENT}
    assert gate(r, ent, {**SCHEMA, "relations": {"OFFICER_OF": {"from": ["Person"], "to": ["Person"],
                                                               "def": "d", "roles": []}}}, TEXT) == "schema"


def test_gate_requires_cooccurrence_in_quote():
    r = rel("김용태", "OFFICER_OF", "법무법인(유)화우", "당사는 (주)가나와 주식매매계약을 체결했다.")
    assert gate(r, ENT, SCHEMA, TEXT) == "cooccur"


def test_gate_review_when_one_side_is_context_only():
    # 행 맥락 청크: 주어(김용태)는 본문 머리에만 있고 인용에는 목적어만 있다 → 자동 통과 대신 검수 대기
    r = rel("김용태", "OFFICER_OF", "법무법인(유)화우", "現 법무법인(유)화우 고문")
    assert gate(r, ENT, SCHEMA, TEXT) == "review"


def test_regate_recomputes_from_stored_record():
    rec = {"entities": [{"name": n, "type": t} for n, t in ENT.items()],
           "relations": [{**rel("김용태", "OFFICER_OF", "법무법인(유)화우", "現 법무법인(유)화우 고문"), "gate": "cooccur"}]}
    assert regate(rec, TEXT, SCHEMA)["relations"][0]["gate"] == "review"


def test_gate_cooccurrence_ignores_legal_form_marks():
    # 인용은 '진에어'·'㈜가나', 개체 이름은 '주식회사 진에어'·'(주)가나' → 같은 법인으로 본다
    text = "진에어가 ㈜가나를 흡수합병한다."
    ent = {"주식회사 진에어": "Organization", "(주)가나": "Organization"}
    r = rel("(주)가나", "OFFICER_OF2", "주식회사 진에어", "진에어가 ㈜가나를 흡수합병한다.")
    sch = {"entity_types": {"Organization": "x"},
           "relations": {"OFFICER_OF2": {"from": ["Organization"], "to": ["Organization"], "def": "d"}}}
    assert gate(r, ent, sch, text) == "pass"


def test_gate_role_must_be_listed():
    q = "당사는 (주)가나와 주식매매계약을 체결했다."
    ok = rel("(주)가나", "PARTICIPATES_IN", "주식매매계약", q, role="양수")
    bad = rel("(주)가나", "PARTICIPATES_IN", "주식매매계약", q, role="구경꾼")
    assert gate(ok, ENT, SCHEMA, TEXT) == "pass"
    assert gate(bad, ENT, SCHEMA, TEXT) == "role"


def test_relation_prompt_asks_for_every_entity_and_row():
    from schema_extract import relation_prompt

    p = relation_prompt(SCHEMA)
    assert "빠짐없이" in p and "행" in p


def test_relation_format_closes_vocabulary_and_names():
    f = relation_format(SCHEMA, list(ENT))
    item = f["properties"]["relations"]["items"]["properties"]
    assert item["predicate"]["enum"] == ["OFFICER_OF", "PARTICIPATES_IN"]
    assert item["subject"]["enum"] == list(ENT)
    assert "quote" in f["properties"]["relations"]["items"]["required"]


def test_relation_format_adds_declared_props_as_closed_fields():
    schema = {**SCHEMA, "relations": {**SCHEMA["relations"], "OFFICER_OF": {
        **SCHEMA["relations"]["OFFICER_OF"], "props": {"status": ["현직", "전직"], "position": None}}}}
    item = relation_format(schema, list(ENT))["properties"]["relations"]["items"]["properties"]
    assert item["status"]["enum"] == ["", "현직", "전직"]
    assert item["position"] == {"type": "string"}


def scripted_chat(replies):
    it = iter(replies)
    calls = []

    def chat(messages, fmt=None):
        calls.append((messages, fmt))
        return {"content": next(it), "prompt_tokens": 100, "out_tokens": 10}

    chat.calls = calls
    return chat


ENT_REPLY = json.dumps({"entities": [{"name": n, "type": t} for n, t in ENT.items()] +
                        [{"name": "환각회사", "type": "Organization"}, {"name": "김용태", "type": "Bogus"}]},
                       ensure_ascii=False)
REL_REPLY = json.dumps({"relations": [
    rel("김용태", "OFFICER_OF", "법무법인(유)화우", "김용태는 現 법무법인(유)화우 고문이다."),
    rel("(주)가나", "PARTICIPATES_IN", "주식매매계약", "없는 문장", role="양수"),
]}, ensure_ascii=False)


def test_extract_chunk_filters_entities_and_gates_relations():
    chat = scripted_chat([ENT_REPLY, REL_REPLY])
    rec = extract_chunk(CHUNK, chat, SCHEMA)
    names = {e["name"] for e in rec["entities"]}
    assert names == set(ENT)  # 본문에 없는 이름·미정의 타입은 제거
    assert [r["gate"] for r in rec["relations"]] == ["pass", "quote"]
    fmt = chat.calls[1][1]  # 2단계는 1단계에서 살아남은 이름으로 닫힌 형식
    assert fmt["properties"]["relations"]["items"]["properties"]["subject"]["enum"] == list(ENT)
    assert rec["error"] is None and rec["prompt_tokens"] == 200


def test_extract_chunk_without_entities_skips_second_call():
    chat = scripted_chat([json.dumps({"entities": []})])
    rec = extract_chunk(CHUNK, chat, SCHEMA)
    assert rec["relations"] == [] and len(chat.calls) == 1


def test_extract_chunk_bad_json_is_recorded_not_raised():
    rec = extract_chunk(CHUNK, scripted_chat(["not json"]), SCHEMA)
    assert rec["error"].startswith("JSONDecodeError")


def test_run_is_resumable_and_summarize(tmp_path):
    out = tmp_path / "o.jsonl"
    n1 = run([CHUNK], out, scripted_chat([ENT_REPLY, REL_REPLY]), SCHEMA)
    n2 = run([CHUNK], out, scripted_chat([]), SCHEMA)
    assert (n1, n2) == (1, 0)
    s = summarize(json.loads(line) for line in out.read_text().splitlines())
    assert s["relations"] == 2 and s["gate_pass"] == 1 and s["gate_fail"] == {"quote": 1}
    assert s["gate_review"] == 0
