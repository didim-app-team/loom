"""LLM 과업 추출 (H3, ARCHITECTURE §4) — 주어 고정이면 목적어 목록만, 양끝이면 두 이름. 근거 게이트 미통과는 evidence_review."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Sequence

from pipeline.opendart.doc_mapping import normalize_org_name
from pipeline.types import ExtractedEntity, ExtractedRelationship, ExtractPayload

Chat = Callable[..., Mapping[str, Any]]

_SYSTEM = (
    "텍스트에서 주어진 관계를 빠짐없이 뽑는다. 주어가 정해져 있으면 텍스트는 그 주어에 대한 서술이고 대상만 뽑는다. "
    "텍스트에 없는 대상·값은 만들지 않는다. name과 문자열 값은 원문 표기 그대로 옮긴다. 없으면 items는 빈 목록. JSON으로만 답한다."
)


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s)


def _enums(rel: Mapping[str, Any], fill: list[str]) -> dict[str, list[str]]:
    hints = rel.get("extract_hints") or {}
    return {p: list(hints[f"{p}_values"]) for p in fill if hints.get(f"{p}_values")}


def _format(names: list[str], fill: list[str], enums: Mapping[str, list[str]]) -> dict[str, Any]:
    props: dict[str, Any] = {n: {"type": "string"} for n in names}
    for p in fill:
        props[p] = {"type": "string", "enum": enums[p]} if p in enums else {"type": "string"}
    item = {"type": "object", "properties": props, "required": [*names, *fill]}
    return {"type": "object", "properties": {"items": {"type": "array", "items": item}}, "required": ["items"]}


class TaskLlmExtractor:
    def __init__(self, chat: Chat) -> None:
        self._chat = chat

    def extract_task(self, *, text: str, task: Mapping[str, Any], schema: Mapping[str, Any]) -> ExtractPayload:
        rel_name = task["relationship"]
        rel = (schema.get("relationships") or {}).get(rel_name) or {}
        fill = list(task.get("fill") or [])
        enums = _enums(rel, fill)
        pair = "from_keys" not in task
        names = ["from_name", "to_name"] if pair else ["name"]
        head = (
            f"주어 없음(양끝): from_name = {task['from_type']}, to_name = {task['to_type']}\n관계: {rel_name} (from → to)\n"
            if pair
            else f"주어: {task['from_type']}\n관계: {rel_name} → 대상 {task['to_type']}\n"
        )
        user = head + f"채울 속성: {', '.join(fill) or '없음'}" + "".join(f"\n{p} 값: {' / '.join(v)}" for p, v in enums.items()) + f"\n텍스트:\n{text}"
        try:
            hint = (rel.get("extract_hints") or {}).get("llm_hint")
            system = f"{_SYSTEM} {hint}" if hint else _SYSTEM
            r = self._chat([{"role": "system", "content": system}, {"role": "user", "content": user}], _format(names, fill, enums))
            items = json.loads(r["content"])["items"]
        except Exception:  # 모델 실패는 아무것도 만들지 않는다
            return ExtractPayload(entities=[], relationships=[])

        haystack = _squash(text)
        skip = {_squash(n) for n in (rel.get("extract_hints") or {}).get("llm_skip_names") or ()}
        entities: dict[tuple[str, str], ExtractedEntity] = {}
        relationships: list[ExtractedRelationship] = []
        review: list[dict[str, Any]] = []
        for item in items if isinstance(items, list) else []:
            found = {n: str((item or {}).get(n) or "").strip() for n in names}
            if not all(found.values()) or any(_squash(v) in skip for v in found.values()):
                continue
            values = {p: str(item.get(p) or "").strip() for p in fill}
            ids = {n: normalize_org_name(v) for n, v in found.items()}
            grounded = (
                all(_squash(v) in haystack for v in found.values())
                and all((v in enums[p]) if p in enums else (not v or _squash(v) in haystack) for p, v in values.items())
                and all(ids.values())
                and len(set(ids.values())) == len(ids)
            )
            if not grounded:
                review.append({"raw_type": rel_name, "payload": {"item": {**found, **values}, "task": dict(task), "text": text}})
                continue
            if pair:
                ends = [(task["from_type"], "from_name"), (task["to_type"], "to_name")]
                from_keys = {"ext_id": ids["from_name"]}
                to_id = ids["to_name"]
            else:
                ends = [(task["to_type"], "name")]
                from_keys = dict(task["from_keys"])
                to_id = ids["name"]
            for label, n in ends:
                entities.setdefault((label, ids[n]), ExtractedEntity(type=label, properties={"ext_id": ids[n], "name": found[n]}))
            relationships.append(
                ExtractedRelationship(
                    type=rel_name,
                    from_type=task["from_type"],
                    from_keys=from_keys,
                    to_type=task["to_type"],
                    to_keys={"ext_id": to_id},
                    properties={**{p: v for p, v in values.items() if v}, **dict(task.get("set") or {})},
                )
            )
        return ExtractPayload(entities=list(entities.values()), relationships=relationships, review=review)


def materialize_rows(rows: Iterable[Mapping[str, Any]], extractor: TaskLlmExtractor, *, schema: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
    """과업 행(``fields._llm``) → 엔티티·관계·``_review`` ingest 행. 다른 행은 그대로."""
    for row in rows:
        task = (row.get("fields") or {}).get("_llm")
        if not isinstance(task, Mapping):
            yield dict(row)
            continue
        p = extractor.extract_task(text=str(row.get("text") or ""), task=task, schema=schema)
        fields: list[dict[str, Any]] = [{"type": e.type, **e.properties} for e in p.entities]
        fields += [
            {"rel_type": r.type, "from_type": r.from_type, "to_type": r.to_type, "from_keys": r.from_keys, "to_keys": r.to_keys, **r.properties}
            for r in p.relationships
        ]
        fields += [{"_review": item} for item in p.review]
        for i, f in enumerate(fields):
            yield {"source_id": f"{row['source_id']}:{i}", "text": "", "fields": f}


def main(argv: Sequence[str] | None = None) -> int:
    from compiler.compile import compile_artifacts
    from compiler.load import load_catalog, load_ontology

    from pipeline.er_assist import ollama_chat

    ap = argparse.ArgumentParser(description="주어 고정 과업 물질화: 과업 행 → 엔티티·관계·_review 행 (org_identity·hydra_load 전에)")
    ap.add_argument("--ingest", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--tenant-id", default="dart")
    ap.add_argument("--store-id", default="hydra")
    ap.add_argument("--model", required=True)
    ap.add_argument("--host", default="http://localhost:11434")
    args = ap.parse_args(argv)
    root = Path("tenants") / args.tenant_id
    schema = compile_artifacts(load_ontology(root / "ontology.yaml"), load_catalog(root / "stores" / args.store_id / "catalog.yaml"))["extract_schema"]
    rows = [json.loads(line) for line in args.ingest.read_text(encoding="utf-8").splitlines() if line.strip()]
    extractor = TaskLlmExtractor(ollama_chat(args.host, args.model, num_predict=2000))
    counts: Counter[str] = Counter()
    with args.out.open("w", encoding="utf-8") as out:
        for row in materialize_rows(rows, extractor, schema=schema):
            f = row["fields"]
            counts["review" if "_review" in f else "relationship" if "rel_type" in f else "entity"] += 1
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
    print(json.dumps(dict(counts), ensure_ascii=False), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
