"""주어 고정 과업 추출 (H3, ARCHITECTURE §4) — 모델은 목적어 목록만, 근거 게이트 미통과는 evidence_review."""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping

from pipeline.opendart.doc_mapping import normalize_org_name
from pipeline.types import ExtractedEntity, ExtractedRelationship, ExtractPayload

Chat = Callable[..., Mapping[str, Any]]

_SYSTEM = (
    "텍스트는 정해진 주어 한 명(또는 하나)에 대한 서술이다. 주어와 주어진 관계를 맺는 대상을 빠짐없이 뽑는다. "
    "텍스트에 없는 대상·값은 만들지 않는다. name과 문자열 값은 원문 표기 그대로 옮긴다. 없으면 items는 빈 목록. JSON으로만 답한다."
)


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s)


def _enums(rel: Mapping[str, Any], fill: list[str]) -> dict[str, list[str]]:
    hints = rel.get("extract_hints") or {}
    return {p: list(hints[f"{p}_values"]) for p in fill if hints.get(f"{p}_values")}


def _format(fill: list[str], enums: Mapping[str, list[str]]) -> dict[str, Any]:
    props: dict[str, Any] = {"name": {"type": "string"}}
    for p in fill:
        props[p] = {"type": "string", "enum": enums[p]} if p in enums else {"type": "string"}
    item = {"type": "object", "properties": props, "required": ["name", *fill]}
    return {"type": "object", "properties": {"items": {"type": "array", "items": item}}, "required": ["items"]}


class TaskLlmExtractor:
    def __init__(self, chat: Chat) -> None:
        self._chat = chat

    def extract_task(self, *, text: str, task: Mapping[str, Any], schema: Mapping[str, Any]) -> ExtractPayload:
        rel_name = task["relationship"]
        rel = (schema.get("relationships") or {}).get(rel_name) or {}
        fill = list(task["fill"])
        enums = _enums(rel, fill)
        user = (
            f"주어: {task['from_type']}\n관계: {rel_name} → 대상 {task['to_type']}\n"
            f"채울 속성: {', '.join(fill)}" + "".join(f"\n{p} 값: {' / '.join(v)}" for p, v in enums.items()) + f"\n텍스트:\n{text}"
        )
        try:
            hint = (rel.get("extract_hints") or {}).get("llm_hint")
            system = f"{_SYSTEM} {hint}" if hint else _SYSTEM
            r = self._chat([{"role": "system", "content": system}, {"role": "user", "content": user}], _format(fill, enums))
            items = json.loads(r["content"])["items"]
        except Exception:  # 모델 실패는 아무것도 만들지 않는다
            return ExtractPayload(entities=[], relationships=[])

        haystack = _squash(text)
        skip = {_squash(n) for n in (rel.get("extract_hints") or {}).get("llm_skip_names") or ()}
        entities: dict[str, ExtractedEntity] = {}
        relationships: list[ExtractedRelationship] = []
        review: list[dict[str, Any]] = []
        for item in items if isinstance(items, list) else []:
            name = str((item or {}).get("name") or "").strip()
            if not name or _squash(name) in skip:
                continue
            values = {p: str(item.get(p) or "").strip() for p in fill}
            grounded = _squash(name) in haystack and all(
                (v in enums[p]) if p in enums else (not v or _squash(v) in haystack) for p, v in values.items()
            )
            ext_id = normalize_org_name(name)
            if not grounded or not ext_id:
                review.append({"raw_type": rel_name, "payload": {"item": {"name": name, **values}, "task": dict(task), "text": text}})
                continue
            entities.setdefault(ext_id, ExtractedEntity(type=task["to_type"], properties={"ext_id": ext_id, "name": name}))
            relationships.append(
                ExtractedRelationship(
                    type=rel_name,
                    from_type=task["from_type"],
                    from_keys=dict(task["from_keys"]),
                    to_type=task["to_type"],
                    to_keys={"ext_id": ext_id},
                    properties={**{p: v for p, v in values.items() if v}, **dict(task.get("set") or {})},
                )
            )
        return ExtractPayload(entities=list(entities.values()), relationships=relationships, review=review)
