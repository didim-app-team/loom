"""H4-3: 같은 이름·다른 id_keys 쌍을 모델이 판정(제안만, 그래프 불변)."""

from __future__ import annotations

import json
from typing import Any

from compiler.artifacts import extract_schema
from pipeline.er_assist import assist, candidate_pairs, judge_pair


def _schema() -> dict[str, Any]:
    props = [{"name": n, "type": "string"} for n in ("name", "birth_ym")]
    props.insert(0, {"name": "ext_id", "type": "string", "required": True})
    return extract_schema(
        ontology_version="0.4.0",
        store_id="hydra",
        tenant_id="dart",
        entities=[
            {"name": "Person", "id_keys": ["ext_id"], "properties": props, "extract_hints": {"er_distinct_by": ["birth_ym"]}},
            {"name": "Organization", "id_keys": ["ext_id"], "properties": props},
        ],
        relationships=[{"name": "OFFICER_OF", "from": "Person", "to": "Organization", "properties": [{"name": "position", "type": "string"}]}],
    )


def _ent(label: str, ext_id: str, name: str, **extra: Any) -> dict[str, Any]:
    return {"source_id": "s", "text": "", "fields": {"type": label, "ext_id": ext_id, "name": name, **extra}}


def _officer(person: str, org: str, position: str) -> dict[str, Any]:
    return {
        "source_id": "s",
        "text": "",
        "fields": {"rel_type": "OFFICER_OF", "from_type": "Person", "to_type": "Organization", "from_keys": {"ext_id": person}, "to_keys": {"ext_id": org}, "position": position},
    }


ROWS = [
    _ent("Organization", "00181712", "SK(주)"),
    _ent("Organization", "sk", "sk(주)"),
    _ent("Organization", "00181712", "SK(주)"),                       # 같은 키 반복은 쌍이 아니다
    _ent("Organization", "00999999", "다른회사"),
    _ent("Person", "00111111:김영국:196212", "김영국", birth_ym="196212"),
    _ent("Person", "00222222:김영국:196212", "김영국", birth_ym="196212"),
    _ent("Person", "00333333:김영국:197001", "김영국", birth_ym="197001"),   # 생년월 다름 → 쌍 아님
    _officer("00111111:김영국:196212", "00181712", "대표이사"),
    _officer("00222222:김영국:196212", "sk", "사외이사"),
]


def test_candidate_pairs_same_name_different_key_and_respect_distinct_by() -> None:
    pairs = candidate_pairs(ROWS, _schema())
    assert sorted((p["label"], p["a"]["ext_id"], p["b"]["ext_id"]) for p in pairs) == [
        ("Organization", "00181712", "sk"),
        ("Person", "00111111:김영국:196212", "00222222:김영국:196212"),
    ]


def test_context_has_properties_and_neighbor_relationships() -> None:
    person = next(p for p in candidate_pairs(ROWS, _schema()) if p["label"] == "Person")
    text = "\n".join(person["a"]["context"])
    assert "birth_ym=196212" in text and "OFFICER_OF" in text and "SK(주)" in text and "대표이사" in text


def _chat(payload: Any):
    def chat(messages: list[dict[str, str]], fmt: Any = None) -> dict[str, Any]:
        chat.calls.append(messages)
        if isinstance(payload, Exception):
            raise payload
        return {"content": payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)}

    chat.calls = []  # type: ignore[attr-defined]
    return chat


def test_judge_maps_to_same_different_unsure() -> None:
    pair = candidate_pairs(ROWS, _schema())[0]
    assert judge_pair(pair, _chat({"same": True, "confidence": "high", "reason": "같은 법인"}))["decision"] == "same"
    assert judge_pair(pair, _chat({"same": True, "confidence": "low", "reason": "?"}))["decision"] == "unsure"
    assert judge_pair(pair, _chat({"same": False, "confidence": "high", "reason": "다른 법인"}))["decision"] == "different"


def test_judge_failure_is_unsure_not_same() -> None:
    pair = candidate_pairs(ROWS, _schema())[0]
    assert judge_pair(pair, _chat("not json"))["decision"] == "unsure"
    assert judge_pair(pair, _chat(RuntimeError("down")))["decision"] == "unsure"


def test_prompt_carries_both_sides_context_and_the_cautious_rule() -> None:
    pair = candidate_pairs(ROWS, _schema())[0]
    chat = _chat({"same": False, "confidence": "high", "reason": "x"})
    judge_pair(pair, chat)
    system, user = chat.calls[0][0]["content"], chat.calls[0][1]["content"]
    assert "분명히" in system
    assert pair["a"]["ext_id"] in user and pair["b"]["ext_id"] in user


def test_assist_returns_records_and_does_not_touch_rows() -> None:
    before = json.dumps(ROWS, ensure_ascii=False)
    recs = assist(ROWS, _schema(), _chat({"same": True, "confidence": "high", "reason": "r"}), model="m")
    assert len(recs) == 2 and {r["verdict"]["decision"] for r in recs} == {"same"} and recs[0]["model"] == "m"
    assert json.dumps(ROWS, ensure_ascii=False) == before


def test_label_with_er_name_match_false_has_no_pairs() -> None:
    schema = _schema()
    schema["entities"]["Organization"]["extract_hints"] = {"er_name_match": False}
    assert [p["label"] for p in candidate_pairs(ROWS, schema)] == ["Person"]


def test_type_judge_hint_and_korean_reason_are_in_the_system_prompt() -> None:
    schema = _schema()
    schema["entities"]["Person"]["extract_hints"]["er_judge_hint"] = "겸직은 흔하다"
    pairs = candidate_pairs(ROWS, schema)
    person = next(p for p in pairs if p["label"] == "Person")
    org = next(p for p in pairs if p["label"] == "Organization")
    chat = _chat({"same": True, "confidence": "high", "reason": "r"})
    judge_pair(person, chat, schema=schema)
    judge_pair(org, chat, schema=schema)
    assert "겸직은 흔하다" in chat.calls[0][0]["content"] and "한국어" in chat.calls[0][0]["content"]
    assert "겸직은 흔하다" not in chat.calls[1][0]["content"]


def test_sex_in_distinct_by_removes_pair() -> None:
    schema = _schema()
    schema["entities"]["Person"]["extract_hints"]["er_distinct_by"] = ["birth_ym", "sex"]
    rows = [
        _ent("Person", "00111111:이현:198001", "이현", birth_ym="198001", sex="남"),
        _ent("Person", "00222222:이현:198001", "이현", birth_ym="198001", sex="여"),
    ]
    assert candidate_pairs(rows, schema) == []


def test_system_prompt_forbids_external_rebranding_or_ma_speculation() -> None:
    pair = candidate_pairs(ROWS, _schema())[0]
    chat = _chat({"same": False, "confidence": "high", "reason": "별개"})
    judge_pair(pair, chat)
    system = chat.calls[0][0]["content"]
    assert "사명 변경" in system and "인수" in system and "외부 지식" in system


def test_assist_loom_er_pending_attaches_verdict_without_promoting() -> None:
    from pipeline.er_assist import assist_loom_er_pending

    updates: list[tuple[str, tuple[Any, ...]]] = []

    class FakeConn:
        def execute(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
            if "SELECT e.id" in sql:

                class _Cur:
                    def fetchall(self) -> list[tuple[Any, ...]]:
                        return [
                            (
                                "Organization:00260453",
                                "Organization",
                                "삼성자산운용(주)",
                                {"ext_id": "00260453"},
                                [{"score": None, "outcome": "hard_conflict", "matched_id": "Organization:1701110139833"}],
                            )
                        ]

                return _Cur()
            updates.append((sql, params))
            return None

        def commit(self) -> None:
            return None

    class FakeHydra:
        def query(self, cypher: str, parameters: Any = None) -> Any:
            if "OPTIONAL MATCH" in cypher:
                return {
                    "columns": ["rel", "dir", "other_name"],
                    "rows": [[{"type": "string", "value": "MEMBER_OF_GROUP"}, {"type": "string", "value": "out"}, {"type": "string", "value": "삼성"}]],
                }
            return {
                "columns": ["ext_id", "name"],
                "rows": [[{"type": "string", "value": "1701110139833"}, {"type": "string", "value": "삼성자산운용"}]],
            }

    chat = _chat({"same": True, "confidence": "high", "reason": "같은 법인 표기 차이"})
    summary = assist_loom_er_pending(
        FakeConn(),
        store_id="hydra",
        schema=_schema(),
        chat=chat,
        model="qwen4:35b-a3b-nvfp4",
        hydra_client=FakeHydra(),
    )
    assert summary == {"total": 1, "judged": 1, "skipped": 0, "same": 1}
    assert len(updates) == 1
    sql, params = updates[0]
    assert "UPDATE loom.er_pending SET candidate_scores" in sql
    assert "loom.nodes" not in sql
    stored = json.loads(params[0])
    assert stored[0]["matched_id"] == "Organization:1701110139833"
    assert stored[0]["llm_assist"]["decision"] == "same"
    assert stored[0]["llm_assist"]["model"] == "qwen4:35b-a3b-nvfp4"

