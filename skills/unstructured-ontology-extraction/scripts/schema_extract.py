"""Step 7+8 runner: schema-constrained extraction (entities first, then relations) with the evidence gate.

The schema file (JSON) holds the candidate vocabulary from step 6:
    {"entity_types": {Type: definition}, "relations": {NAME: {"from": [Type], "to": [Type], "def": str,
     "roles": [str]}}}
Stage 1 lists entities (type from the schema, name copied from the chunk). Stage 2 lists relations whose
predicate/subject/object are closed with a JSON-schema `format` (enum), so the model cannot invent vocabulary.
Gate (step 8, per relation): quote verbatim in chunk -> schema fit (predicate, domain/range) -> subject and
object both inside the quote -> role in the allowed list. Output is resumable JSONL, one record per chunk.

    python schema_extract.py chunks.jsonl --schema schema.json --out results.jsonl [--model M] [--limit N]
"""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from open_extract import _squash, quote_ok

Chat = Callable[..., Mapping[str, Any]]  # chat(messages, fmt=None) -> {content, prompt_tokens, out_tokens}


def validate_schema(schema: Mapping[str, Any]) -> None:
    types = set(schema["entity_types"])
    for name, r in schema["relations"].items():
        for t in [*r["from"], *r["to"]]:
            if t not in types:
                raise ValueError(f"relation {name}: unknown entity type {t}")


def entity_format(schema: Mapping[str, Any]) -> dict[str, Any]:
    return {"type": "object", "required": ["entities"], "properties": {"entities": {
        "type": "array", "items": {"type": "object", "required": ["name", "type"], "properties": {
            "name": {"type": "string"}, "type": {"type": "string", "enum": list(schema["entity_types"])}}}}}}


def relation_format(schema: Mapping[str, Any], names: list[str]) -> dict[str, Any]:
    roles = sorted({r for rel in schema["relations"].values() for r in rel.get("roles", [])})
    extra: dict[str, Any] = {}  # 관계 속성(선언된 것만): 열거면 닫고, None이면 자유 문자열
    for rel in schema["relations"].values():
        for p, values in (rel.get("props") or {}).items():
            extra[p] = {"type": "string", "enum": ["", *values]} if values else {"type": "string"}
    fmt = {"type": "object", "required": ["relations"], "properties": {"relations": {
        "type": "array", "items": {"type": "object", "required": ["subject", "predicate", "object", "quote"],
                                   "properties": {
                                       "subject": {"type": "string", "enum": names},
                                       "predicate": {"type": "string", "enum": list(schema["relations"])},
                                       "object": {"type": "string", "enum": names},
                                       "role": {"type": "string", "enum": ["", *roles]},
                                       "quote": {"type": "string"}, **extra}}}}}
    return fmt


def entity_prompt(schema: Mapping[str, Any]) -> str:
    types = "\n".join(f"- {t}: {d}" for t, d in schema["entity_types"].items())
    return ("문서 조각에서 아래 타입의 개체를 뽑는다. 이름은 문서에 나온 표기 그대로(한 글자도 바꾸지 말고) 쓴다. "
            "'당사'·'회사' 같은 대명사는 문서에 실제 회사명이 있으면 그 이름을 쓰고 없으면 뽑지 않는다. "
            "이벤트(CorporateEvent)는 문서에 있는 표현(예: 주식매매계약 체결)을 이름으로 쓴다. "
            "아래 타입에 해당하지 않으면 뽑지 않는다. JSON으로만 답한다.\n" + types)


def relation_prompt(schema: Mapping[str, Any]) -> str:
    lines = []
    for n, r in schema["relations"].items():
        role = f" role∈{r['roles']}" if r.get("roles") else ""
        props = f" 속성 {list((r.get('props') or {}))}(근거에 없으면 빈 문자열)" if r.get("props") else ""
        lines.append(f"- {n}: {'|'.join(r['from'])} → {'|'.join(r['to'])}{role}{props}. {r['def']}")
    return ("본문과 개체 목록을 보고 개체 사이의 관계를 뽑는다. 아래 관계만 쓰고, 맞는 관계가 없으면 relations를 빈 배열로 둔다. "
            "개체 목록의 각 개체마다 해당하는 관계를 빠짐없이 모두 뽑는다. 표의 행·경력 목록의 항목마다 관계를 하나씩 따로 쓴다. "
            "quote는 본문에서 한 글자도 바꾸지 말고 복사하며, subject와 object의 이름이 둘 다 quote 안에 들어 있어야 한다. "
            "role이 정의된 관계는 role을 채우고 아니면 빈 문자열이다. JSON으로만 답한다.\n" + "\n".join(lines))


def gate(rel: Mapping[str, Any], entities: Mapping[str, str], schema: Mapping[str, Any], text: str) -> str:
    """Return 'pass' or the name of the first failed gate: quote | schema | cooccur | role."""
    quote = rel.get("quote") or ""
    if not quote_ok(quote, text):
        return "quote"
    spec = schema["relations"].get(rel.get("predicate"))
    s, o = rel.get("subject"), rel.get("object")
    if spec is None or s not in entities or o not in entities or s == o:
        return "schema"
    if entities[s] not in spec["from"] or entities[o] not in spec["to"]:
        return "schema"
    if spec.get("roles") and rel.get("role") not in spec["roles"]:
        return "role"
    q, t = _name(quote), _name(text)
    in_s, in_o = _name(s) in q, _name(o) in q
    if in_s and in_o:
        return "pass"
    # 한쪽이 인용에 없고 본문(행 머리 등)에만 있으면 자동 통과하지 않고 검수 대기로 보낸다
    if (in_s or in_o) and _name(s) in t and _name(o) in t:
        return "review"
    return "cooccur"


_LEGAL = re.compile(r"주식회사|유한회사|유한책임회사|\(주\)|\(유\)|\(재\)|㈜|㈔|\(사\)")


def _name(s: str) -> str:
    """Squashed name without legal-form marks, so '주식회사 진에어' and '진에어(주)' match '진에어'."""
    return _squash(_LEGAL.sub("", s))


def regate(rec: Mapping[str, Any], text: str, schema: Mapping[str, Any]) -> dict[str, Any]:
    """Re-apply the gate to a stored record (no LLM call), e.g. after the gate rules changed."""
    ents = {e["name"]: e["type"] for e in rec["entities"]}
    return {**rec, "relations": [{**r, "gate": gate(r, ents, schema, text)} for r in rec["relations"]]}


def _json(content: str) -> Any:
    return json.loads(content)


def extract_chunk(chunk: Mapping[str, Any], chat: Chat, schema: Mapping[str, Any]) -> dict[str, Any]:
    t0 = time.time()
    rec: dict[str, Any] = {"chunk_id": chunk["chunk_id"], "doc_id": chunk.get("doc_id"), "group": chunk.get("group"),
                           "section": chunk.get("section"), "entities": [], "relations": [], "prompt_tokens": 0,
                           "out_tokens": 0, "error": None}
    text = chunk["text"]
    try:
        r1 = chat([{"role": "system", "content": entity_prompt(schema)}, {"role": "user", "content": text}],
                  entity_format(schema))
        rec["prompt_tokens"] += r1.get("prompt_tokens") or 0
        rec["out_tokens"] += r1.get("out_tokens") or 0
        ents: dict[str, str] = {}
        for e in _json(r1["content"])["entities"]:
            name, typ = e.get("name", "").strip(), e.get("type")
            if typ in schema["entity_types"] and name and _squash(name) in _squash(text) and name not in ents:
                ents[name] = typ
        rec["entities"] = [{"name": n, "type": t} for n, t in ents.items()]
        if ents:
            listing = "\n".join(f"- {n} ({t})" for n, t in ents.items())
            r2 = chat([{"role": "system", "content": relation_prompt(schema)},
                       {"role": "user", "content": f"본문:\n{text}\n\n개체:\n{listing}"}],
                      relation_format(schema, list(ents)))
            rec["prompt_tokens"] += r2.get("prompt_tokens") or 0
            rec["out_tokens"] += r2.get("out_tokens") or 0
            for rel in _json(r2["content"])["relations"]:
                rec["relations"].append({**rel, "gate": gate(rel, ents, schema, text)})
    except Exception as e:  # keep the run going; the error is part of the cost record
        rec["error"] = f"{type(e).__name__}: {e}"
    rec["seconds"] = round(time.time() - t0, 2)
    return rec


def run(chunks: Iterable[Mapping[str, Any]], out_path: Path | str, chat: Chat, schema: Mapping[str, Any],
        log: Callable[[str], None] | None = None) -> int:
    out_path = Path(out_path)
    done = set()
    if out_path.exists():
        done = {json.loads(line)["chunk_id"] for line in out_path.read_text(encoding="utf-8").splitlines() if line}
    n = 0
    with open(out_path, "a", encoding="utf-8") as fh:
        for c in chunks:
            if c["chunk_id"] in done:
                continue
            rec = extract_chunk(c, chat, schema)
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            n += 1
            if log:
                ok = sum(r["gate"] == "pass" for r in rec["relations"])
                log(f"{n} {c['chunk_id']} {rec['seconds']}s ents={len(rec['entities'])} "
                    f"rels={len(rec['relations'])} pass={ok} err={bool(rec['error'])}")
    return n


def summarize(records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    recs = list(records)
    rels = [r for rec in recs for r in rec["relations"]]
    fail = Counter(r["gate"] for r in rels if r["gate"] not in ("pass", "review"))
    review = sum(r["gate"] == "review" for r in rels)
    return {"chunks": len(recs), "entities": sum(len(r["entities"]) for r in recs), "relations": len(rels),
            "gate_pass": len(rels) - sum(fail.values()) - review, "gate_review": review, "gate_fail": dict(fail),
            "errors": sum(1 for r in recs if r["error"]),
            "prompt_tokens": sum(r["prompt_tokens"] for r in recs), "out_tokens": sum(r["out_tokens"] for r in recs),
            "seconds": round(sum(r.get("seconds", 0) for r in recs), 1)}


def ollama_chat(host: str, model: str, num_ctx: int | None, num_predict: int, timeout: int) -> Chat:
    """num_ctx is sent only when given (a different value makes Ollama reload the model)."""

    def chat(messages: list[dict[str, str]], fmt: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
        options: dict[str, Any] = {"temperature": 0, "num_predict": num_predict}
        if num_ctx:
            options["num_ctx"] = num_ctx
        body: dict[str, Any] = {"model": model, "stream": False, "think": False, "options": options,
                                "messages": messages}
        if fmt:
            body["format"] = fmt
        req = urllib.request.Request(f"{host}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
        r = json.load(urllib.request.urlopen(req, timeout=timeout))
        return {"content": r["message"]["content"], "prompt_tokens": r.get("prompt_eval_count"),
                "out_tokens": r.get("eval_count")}

    return chat


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("chunks", help="JSONL of {chunk_id, text, ...}")
    ap.add_argument("--schema", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--host", default="http://localhost:11434")
    ap.add_argument("--num-ctx", type=int, default=None)
    ap.add_argument("--num-predict", type=int, default=1500)
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args(argv)

    schema = json.loads(Path(a.schema).read_text(encoding="utf-8"))
    validate_schema(schema)
    chunks = [json.loads(line) for line in Path(a.chunks).read_text(encoding="utf-8").splitlines() if line]
    if a.limit:
        chunks = chunks[: a.limit]
    chat = ollama_chat(a.host, a.model, a.num_ctx, a.num_predict, a.timeout)
    run(chunks, a.out, chat, schema, log=lambda m: print(m, flush=True))
    recs = [json.loads(line) for line in Path(a.out).read_text(encoding="utf-8").splitlines() if line]
    print("| total | " + " | ".join(f"{k} {v}" for k, v in summarize(recs).items()) + " |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
