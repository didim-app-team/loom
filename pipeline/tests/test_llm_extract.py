"""H3 주어 고정 과업 추출 — fake chat으로 게이트·정규화 경로 검증."""

from __future__ import annotations

import json
from typing import Any, Mapping

from pipeline.extract import extract_from_document
from pipeline.ingest import IngestDocument
from pipeline.llm_extract import TaskLlmExtractor
from pipeline.normalize import normalize_extract
from pipeline.types import BatchMeta, ExtractPayload

SCHEMA: dict[str, Any] = {
    "entities": {
        "Person": {"id_keys": ["ext_id"], "properties": {"ext_id": "string", "name": "string"}, "required_properties": ["ext_id"]},
        "Organization": {"id_keys": ["ext_id"], "properties": {"ext_id": "string", "name": "string"}, "required_properties": ["ext_id"]},
    },
    "relationships": {
        "OFFICER_OF": {
            "from": "Person",
            "to": "Organization",
            "properties": {"position": "string", "status": "string", "source": "string"},
            "extract_hints": {"status_values": ["현직", "전직"]},
        }
    },
    "pending_review_policy": {
        "unknown_type": "pending_review",
        "unknown_relationship": "pending_review",
        "validation_failure": "pending_review",
        "evidence_review": "pending_review",
        "identity_ambiguous": "er_pending",
        "discard": False,
    },
}

TASK = {
    "relationship": "OFFICER_OF",
    "from_type": "Person",
    "from_keys": {"ext_id": "001:홍길동:196201"},
    "to_type": "Organization",
    "fill": ["position", "status"],
    "set": {"source": "LLM:11013"},
}
TEXT = "('20.03~현재) 예시전자 사외이사('15.01~'19.12) (주)샘플 화학 부사장"


def _doc(text: str = TEXT) -> IngestDocument:
    return IngestDocument(source_id="opendart:docmap:1:9:0", text=text, fields={"_llm": TASK})


def _chat(items: list[dict[str, Any]], seen: list[Any] | None = None):
    def chat(messages, fmt=None) -> Mapping[str, Any]:
        if seen is not None:
            seen.append((messages, fmt))
        return {"content": json.dumps({"items": items}, ensure_ascii=False)}

    return chat


def test_passing_items_become_object_and_relationship() -> None:
    llm = TaskLlmExtractor(_chat([
        {"name": "예시전자", "position": "사외이사", "status": "현직"},
        {"name": "샘플화학", "position": "부사장", "status": "전직"},
    ]))
    out = extract_from_document(_doc(), schema=SCHEMA, llm=None, task_llm=llm)
    assert [(e.type, e.properties) for e in out.entities] == [
        ("Organization", {"ext_id": "예시전자", "name": "예시전자"}),
        ("Organization", {"ext_id": "샘플화학", "name": "샘플화학"}),
    ]
    assert [(r.type, r.from_keys, r.to_keys, r.properties) for r in out.relationships] == [
        ("OFFICER_OF", {"ext_id": "001:홍길동:196201"}, {"ext_id": "예시전자"}, {"position": "사외이사", "status": "현직", "source": "LLM:11013"}),
        ("OFFICER_OF", {"ext_id": "001:홍길동:196201"}, {"ext_id": "샘플화학"}, {"position": "부사장", "status": "전직", "source": "LLM:11013"}),
    ]
    assert out.review == []


def test_ungrounded_items_go_to_review() -> None:
    llm = TaskLlmExtractor(_chat([
        {"name": "없는회사", "position": "사외이사", "status": "현직"},
        {"name": "예시전자", "position": "대표이사", "status": "현직"},
        {"name": "예시전자", "position": "사외이사", "status": "모름"},
    ]))
    out = extract_from_document(_doc(), schema=SCHEMA, llm=None, task_llm=llm)
    assert out.entities == [] and out.relationships == []
    assert [r["payload"]["item"]["position"] for r in out.review] == ["사외이사", "대표이사", "사외이사"]
    assert all(r["raw_type"] == "OFFICER_OF" for r in out.review)
    assert out.review[0]["payload"]["text"] == TEXT
    assert out.review[0]["payload"]["task"] == TASK


def test_format_closes_fill_and_enum() -> None:
    seen: list[Any] = []
    TaskLlmExtractor(_chat([], seen)).extract_task(text=TEXT, task=TASK, schema=SCHEMA)
    messages, fmt = seen[0]
    item = fmt["properties"]["items"]["items"]
    assert item["required"] == ["name", "position", "status"]
    assert item["properties"]["status"] == {"type": "string", "enum": ["현직", "전직"]}
    assert TEXT in messages[-1]["content"]


def test_chat_error_yields_nothing() -> None:
    def broken(messages, fmt=None):
        raise RuntimeError("down")

    out = TaskLlmExtractor(broken).extract_task(text=TEXT, task=TASK, schema=SCHEMA)
    assert out == ExtractPayload(entities=[], relationships=[])


def test_task_row_without_extractor_yields_nothing() -> None:
    out = extract_from_document(_doc(), schema=SCHEMA, llm=None)
    assert out.entities == [] and out.relationships == [] and out.review == []


def test_normalize_routes_review_to_evidence_review_pending() -> None:
    llm = TaskLlmExtractor(_chat([{"name": "없는회사", "position": "이사", "status": "현직"}]))
    payload = extract_from_document(_doc(), schema=SCHEMA, llm=None, task_llm=llm)
    meta = BatchMeta(run_id="r1", store_id="hydra", ontology_version="0.1.0", backend="hydra", source_version="t", started_at="2026-12-21T00:00:00Z")
    result = normalize_extract(payload, schema=SCHEMA, meta=meta, source_id="opendart:docmap:1:9:0")
    assert [p.reason for p in result.pending] == ["evidence_review"]
    assert result.pending[0].raw_type == "OFFICER_OF"


def test_relationship_llm_hint_is_appended_to_system_prompt() -> None:
    seen: list[Any] = []
    schema = {**SCHEMA, "relationships": {"OFFICER_OF": {**SCHEMA["relationships"]["OFFICER_OF"], "extract_hints": {"status_values": ["현직", "전직"], "llm_hint": "당사는 뽑지 않는다."}}}}
    TaskLlmExtractor(_chat([], seen)).extract_task(text=TEXT, task=TASK, schema=schema)
    assert seen[0][0][0]["content"].endswith("당사는 뽑지 않는다.")


def test_llm_skip_names_are_dropped() -> None:
    schema = {**SCHEMA, "relationships": {"OFFICER_OF": {**SCHEMA["relationships"]["OFFICER_OF"], "extract_hints": {"status_values": ["현직", "전직"], "llm_skip_names": ["당사"]}}}}
    llm = TaskLlmExtractor(_chat([{"name": "당사", "position": "이사", "status": "현직"}, {"name": "예시전자", "position": "사외이사", "status": "현직"}]))
    out = llm.extract_task(text="당사 이사 " + TEXT, task=TASK, schema=schema)
    assert [r.to_keys["ext_id"] for r in out.relationships] == ["예시전자"] and out.review == []


def test_review_row_becomes_evidence_review_payload() -> None:
    review = {"raw_type": "OFFICER_OF", "payload": {"item": {"name": "x"}}}
    out = extract_from_document(IngestDocument(source_id="s", text="t", fields={"_review": review}), schema=SCHEMA, llm=None)
    assert out.entities == [] and out.relationships == [] and out.review == [review]


def test_materialize_rows_rewrites_task_rows_and_keeps_others() -> None:
    from pipeline.llm_extract import materialize_rows

    person = {"source_id": "p", "text": "", "fields": {"type": "Person", "ext_id": "001:홍길동:196201", "name": "홍길동"}}
    task = {"source_id": "t", "text": TEXT, "fields": {"_llm": TASK}}
    llm = TaskLlmExtractor(_chat([{"name": "예시전자", "position": "사외이사", "status": "현직"}, {"name": "없는회사", "position": "이사", "status": "현직"}]))
    rows = list(materialize_rows([person, task], llm, schema=SCHEMA))
    assert rows[0] == person
    assert [r["fields"] for r in rows[1:]] == [
        {"type": "Organization", "ext_id": "예시전자", "name": "예시전자"},
        {"rel_type": "OFFICER_OF", "from_type": "Person", "to_type": "Organization", "from_keys": {"ext_id": "001:홍길동:196201"}, "to_keys": {"ext_id": "예시전자"}, "position": "사외이사", "status": "현직", "source": "LLM:11013"},
        {"_review": {"raw_type": "OFFICER_OF", "payload": {"item": {"name": "없는회사", "position": "이사", "status": "현직"}, "task": TASK, "text": TEXT}}},
    ]
    assert [r["source_id"] for r in rows[1:]] == ["t:0", "t:1", "t:2"]
    assert all(r["text"] == "" for r in rows[1:])


PAIR_SCHEMA: dict[str, Any] = {
    **SCHEMA,
    "relationships": {"ABSORBED_BY": {"from": "Organization", "to": "Organization", "properties": {"effective_date": "string"}, "extract_hints": {"llm_hint": "from = 소멸, to = 존속."}}},
}
PAIR_TASK = {"relationship": "ABSORBED_BY", "from_type": "Organization", "to_type": "Organization", "fill": [], "set": {"effective_date": "20261231"}}
PAIR_TEXT = "주식회사 사조대림이 주식회사 삼아벤처를 흡수합병함.- 존속회사 : 주식회사 사조대림- 소멸회사 : 주식회사 삼아벤처, ㈜네오팝"


def test_pair_task_fills_both_ends() -> None:
    seen: list[Any] = []
    llm = TaskLlmExtractor(_chat([
        {"from_name": "주식회사 삼아벤처", "to_name": "주식회사 사조대림"},
        {"from_name": "㈜네오팝", "to_name": "주식회사 사조대림"},
    ], seen))
    out = llm.extract_task(text=PAIR_TEXT, task=PAIR_TASK, schema=PAIR_SCHEMA)
    item = seen[0][1]["properties"]["items"]["items"]
    assert item["required"] == ["from_name", "to_name"]
    assert seen[0][0][0]["content"].endswith("from = 소멸, to = 존속.")
    assert sorted(e.properties["ext_id"] for e in out.entities) == ["네오팝", "사조대림", "삼아벤처"]
    assert [(r.from_keys, r.to_keys, r.properties) for r in out.relationships] == [
        ({"ext_id": "삼아벤처"}, {"ext_id": "사조대림"}, {"effective_date": "20261231"}),
        ({"ext_id": "네오팝"}, {"ext_id": "사조대림"}, {"effective_date": "20261231"}),
    ]


def test_pair_task_gate_rejects_ungrounded_or_self_pairs() -> None:
    llm = TaskLlmExtractor(_chat([
        {"from_name": "없는회사", "to_name": "주식회사 사조대림"},
        {"from_name": "주식회사 사조대림", "to_name": "사조대림"},
    ]))
    out = llm.extract_task(text=PAIR_TEXT, task=PAIR_TASK, schema=PAIR_SCHEMA)
    assert out.relationships == [] and out.entities == []
    assert [r["payload"]["item"]["from_name"] for r in out.review] == ["없는회사", "주식회사 사조대림"]
