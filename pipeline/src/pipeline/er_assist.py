"""ER 모델 보조 (H4-3): 같은 이름·다른 ``id_keys`` 쌍을 모델이 판정해 검수 큐에 근거와 함께 올린다.

판정은 제안일 뿐이다 — 그래프·ER 결과를 바꾸지 않고 자동 병합하지 않는다 (ARCHITECTURE §5.4, pipeline/DESIGN).
"""

from __future__ import annotations

import argparse
import itertools
import json
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from compiler.load import load_catalog, load_ontology

Chat = Callable[..., Mapping[str, Any]]

_META = frozenset({"type", "rel_type", "from_type", "to_type", "from_keys", "to_keys"})
_CONTEXT_LINES = 6

_SYSTEM = (
    "두 개체가 같은 실체(같은 법인·같은 사람)인지 판정한다. 표기 차이(법인 형태, 띄어쓰기, 약칭)는 같을 수 있다. "
    "그러나 이름이 같아도 다른 실체일 수 있다(동명이인, 같은 이름의 별개 법인·펀드). "
    "맥락(식별자·소속·직위·관계)이 서로 어긋나면 다르다. 분명히 같을 때만 same=true, 확신이 낮으면 confidence=low. reason은 한국어로 쓴다. JSON으로만 답한다."
)
_FORMAT = {
    "type": "object",
    "required": ["same", "confidence", "reason"],
    "properties": {"same": {"type": "boolean"}, "confidence": {"type": "string", "enum": ["high", "low"]}, "reason": {"type": "string"}},
}


def _name_key(value: Any) -> str | None:
    text = str(value or "").strip().casefold()
    return text or None


def _distinct(label: str, a: Mapping[str, Any], b: Mapping[str, Any], schema: Mapping[str, Any]) -> bool:
    hints = ((schema.get("entities") or {}).get(label) or {}).get("extract_hints") or {}
    for attr in hints.get("er_distinct_by") or ():
        x, y = a.get(attr), b.get(attr)
        if x not in (None, "") and y not in (None, "") and str(x) != str(y):
            return True
    return False


def _context(label: str, ext_id: str, props: Mapping[str, Any], edges: Sequence[tuple[str, Mapping[str, Any]]], names: Mapping[tuple[str, str], str]) -> list[str]:
    shown = ", ".join(f"{k}={v}" for k, v in props.items() if v not in (None, ""))
    lines = [shown]
    for here, e in edges:
        there = "to" if here == "from" else "from"
        other_type, other_id = e.get(f"{there}_type"), (e.get(f"{there}_keys") or {}).get("ext_id")
        other = names.get((str(other_type), str(other_id)), str(other_id))
        extra = ", ".join(f"{k}={v}" for k, v in e.items() if k not in _META and v not in (None, ""))
        arrow = "→" if here == "from" else "←"
        lines.append(f"{e['rel_type']} {arrow} {other} ({other_type}{'; ' + extra if extra else ''})")
    return list(dict.fromkeys(lines))[:_CONTEXT_LINES]


def candidate_pairs(rows: Sequence[Mapping[str, Any]], schema: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Same label + same name (casefold) + different ext_id, minus ``er_distinct_by`` differences."""
    props: dict[tuple[str, str], dict[str, Any]] = {}
    edges: dict[tuple[str, str], list[tuple[str, Mapping[str, Any]]]] = defaultdict(list)
    for row in rows:
        f = row.get("fields") or {}
        if f.get("rel_type"):
            for end in ("from", "to"):
                edges[(str(f.get(f"{end}_type")), str((f.get(f"{end}_keys") or {}).get("ext_id")))].append((end, f))
        elif f.get("type") and f.get("ext_id"):
            merged = props.setdefault((str(f["type"]), str(f["ext_id"])), {})
            for k, v in f.items():
                if k != "type" and v not in (None, "") and k not in merged:
                    merged[k] = v
    names = {key: str(p.get("name") or "") or key[1] for key, p in props.items()}
    by_name: dict[tuple[str, str], list[str]] = defaultdict(list)
    for (label, ext_id), p in props.items():
        if (((schema.get("entities") or {}).get(label) or {}).get("extract_hints") or {}).get("er_name_match") is False:
            continue
        key = _name_key(p.get("name"))
        if key:
            by_name[(label, key)].append(ext_id)
    out: list[dict[str, Any]] = []
    for (label, _), ids in sorted(by_name.items()):
        for x, y in itertools.combinations(sorted(ids), 2):
            if _distinct(label, props[(label, x)], props[(label, y)], schema):
                continue
            out.append(
                {
                    "label": label,
                    "a": {"ext_id": x, "context": _context(label, x, props[(label, x)], edges[(label, x)], names)},
                    "b": {"ext_id": y, "context": _context(label, y, props[(label, y)], edges[(label, y)], names)},
                }
            )
    return out


def judge_pair(pair: Mapping[str, Any], chat: Chat, *, schema: Mapping[str, Any] | None = None) -> dict[str, Any]:
    def side(tag: str) -> str:
        s = pair[tag]
        return f"{tag.upper()} ({s['ext_id']}):\n" + "\n".join(f"- {line}" for line in s["context"])

    user = f"유형: {pair['label']}\n{side('a')}\n{side('b')}"
    hint = (((schema or {}).get("entities") or {}).get(pair["label"]) or {}).get("extract_hints", {}).get("er_judge_hint")
    system = f"{_SYSTEM} {hint}" if hint else _SYSTEM
    try:
        r = chat([{"role": "system", "content": system}, {"role": "user", "content": user}], _FORMAT)
        d = json.loads(r["content"])
        reason = str(d.get("reason", ""))
        if bool(d["same"]):
            return {"decision": "same" if d.get("confidence") == "high" else "unsure", "confidence": d.get("confidence"), "reason": reason}
        return {"decision": "different", "confidence": d.get("confidence"), "reason": reason}
    except Exception:  # 판정 실패는 같다고 보지 않는다
        return {"decision": "unsure", "confidence": None, "reason": "judge-error"}


def assist(rows: Sequence[Mapping[str, Any]], schema: Mapping[str, Any], chat: Chat, *, model: str, limit: int | None = None) -> list[dict[str, Any]]:
    pairs = candidate_pairs(rows, schema)
    return [{**p, "verdict": judge_pair(p, chat, schema=schema), "model": model} for p in (pairs[:limit] if limit else pairs)]


def ollama_chat(host: str, model: str, timeout: int = 300, num_predict: int = 300) -> Chat:
    def chat(messages: list[dict[str, str]], fmt: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
        body: dict[str, Any] = {"model": model, "stream": False, "think": False, "options": {"temperature": 0, "num_predict": num_predict}, "messages": messages}
        if fmt:
            body["format"] = fmt
        req = urllib.request.Request(f"{host}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
        return {"content": json.load(urllib.request.urlopen(req, timeout=timeout))["message"]["content"]}

    return chat


def main(argv: Sequence[str] | None = None) -> int:
    from compiler.compile import compile_artifacts

    ap = argparse.ArgumentParser(description="ER 모델 보조: 같은 이름·다른 키 쌍 판정 → er_review.jsonl (그래프 불변)")
    ap.add_argument("--ingest", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--tenant-id", default="dart")
    ap.add_argument("--store-id", default="hydra")
    ap.add_argument("--model", required=True)
    ap.add_argument("--host", default="http://localhost:11434")
    ap.add_argument("--limit", type=int)
    args = ap.parse_args(argv)
    root = Path("tenants") / args.tenant_id
    artifacts = compile_artifacts(load_ontology(root / "ontology.yaml"), load_catalog(root / "stores" / args.store_id / "catalog.yaml"))
    rows = [json.loads(line) for line in args.ingest.read_text(encoding="utf-8").splitlines() if line.strip()]
    records = assist(rows, artifacts["extract_schema"], ollama_chat(args.host, args.model), model=args.model, limit=args.limit)
    args.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    counts: dict[str, int] = defaultdict(int)
    for r in records:
        counts[r["verdict"]["decision"]] += 1
    print(json.dumps({"pairs": len(records), **counts}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
