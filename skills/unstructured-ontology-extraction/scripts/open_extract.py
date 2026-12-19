"""Step 5 runner: open (schema-free) extraction over sampled chunks with a local Ollama model (stdlib only).

One fact per line, `주어 | 관계 | 목적어 | 근거문장`. Line format, not JSON: small models degenerate under
grammar-constrained JSON (measured: gemma4:e2b looped on whitespace). The quote gate (verbatim in the chunk,
whitespace-insensitive) is applied to every triple. Output is resumable JSONL, one record per chunk,
with token and time cost.

    python open_extract.py chunks.jsonl --out results.jsonl [--model gemma4:e2b-mlx] [--host http://localhost:11434]
        [--num-ctx N (default: server's)] [--num-predict 900] [--prompt-file prompt.txt] [--limit N]
"""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

PROMPT = (
    "문서 조각에서 사실을 추출한다. 한 줄에 사실 하나, 형식: 주어 | 관계 | 목적어 | 근거문장\n"
    "관계는 '설립했다', '위탁한다', '제공한다', '보유한다'처럼 동사구다. 주어·목적어는 회사·사람·상품·법·금액·날짜 같은 개체다. "
    "표의 머리글·항목명·메모는 개체가 아니다. 근거문장은 문서에서 한 글자도 바꾸지 말고 복사한다. "
    "문서에 없는 내용은 쓰지 않는다. 최대 8줄. 다른 설명 없이 줄만 출력한다.\n"
    "예) 현대카드코스모스제1차유동화전문 유한회사 | 설립되었다 | 2026년 11월 09일 | "
    "현대카드코스모스제1차유동화전문 유한회사는 자산유동화에관한법률에 의하여 2026년 11월 09일에 설립된 특별목적법인입니다."
)

Chat = Callable[[list[dict[str, str]]], Mapping[str, Any]]


def parse_lines(text: str) -> list[dict[str, str]]:
    out = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split("|", 3)]
        if len(parts) == 4 and all(parts):
            out.append(dict(zip(("s", "p", "o", "quote"), parts)))
    return out


_QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "「": '"', "」": '"', "『": '"', "』": '"'})


def _squash(s: str) -> str:
    """Whitespace-insensitive and typographic-quote-insensitive (models emit straight quotes for curly ones)."""
    return re.sub(r"\s+", "", s.translate(_QUOTES))


def quote_ok(quote: str, text: str) -> bool:
    q = _squash(quote)
    return bool(q) and q in _squash(text)


def extract_chunk(chunk: Mapping[str, Any], chat: Chat) -> dict[str, Any]:
    t0 = time.time()
    rec: dict[str, Any] = {"chunk_id": chunk["chunk_id"], "doc_id": chunk.get("doc_id"), "group": chunk.get("group"),
                           "section": chunk.get("section"), "triples": [], "prompt_tokens": 0, "out_tokens": 0,
                           "error": None}
    try:
        r = chat([{"role": "user", "content": chunk["text"]}])
        rec["triples"] = [{**t, "quote_ok": quote_ok(t["quote"], chunk["text"])} for t in parse_lines(r["content"])]
        rec["prompt_tokens"] = r.get("prompt_tokens") or 0
        rec["out_tokens"] = r.get("out_tokens") or 0
    except Exception as e:  # keep the run going; the error is part of the cost record
        rec["error"] = f"{type(e).__name__}: {e}"
    rec["seconds"] = round(time.time() - t0, 2)
    return rec


def run(chunks: Iterable[Mapping[str, Any]], out_path: Path | str, chat: Chat, log: Callable[[str], None] | None = None) -> int:
    out_path = Path(out_path)
    done = set()
    if out_path.exists():
        done = {json.loads(line)["chunk_id"] for line in out_path.read_text(encoding="utf-8").splitlines() if line}
    n = 0
    with open(out_path, "a", encoding="utf-8") as fh:
        for c in chunks:
            if c["chunk_id"] in done:
                continue
            rec = extract_chunk(c, chat)
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            n += 1
            if log:
                log(f"{n} {c['chunk_id']} {rec['seconds']}s triples={len(rec['triples'])} err={bool(rec['error'])}")
    return n


def summarize(records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    recs = list(records)
    tr = [t for r in recs for t in r["triples"]]
    return {"chunks": len(recs), "triples": len(tr),
            "quote_rate": round(sum(t["quote_ok"] for t in tr) / len(tr), 3) if tr else 0.0,
            "errors": sum(1 for r in recs if r["error"]),
            "prompt_tokens": sum(r["prompt_tokens"] for r in recs), "out_tokens": sum(r["out_tokens"] for r in recs),
            "seconds": round(sum(r["seconds"] for r in recs), 1),
            "triples_per_chunk": round(len(tr) / len(recs), 2) if recs else 0.0}


def request_body(model: str, prompt: str, messages: list[dict[str, str]], num_ctx: int | None,
                 num_predict: int) -> dict[str, Any]:
    """num_ctx is sent only when given: a request whose num_ctx differs from the loaded instance's
    (e.g. the server default) makes Ollama reload the model, so other callers would thrash it."""
    options: dict[str, Any] = {"temperature": 0, "num_predict": num_predict}
    if num_ctx:
        options["num_ctx"] = num_ctx
    return {"model": model, "stream": False, "think": False, "options": options,
            "messages": [{"role": "system", "content": prompt}, *messages]}


def ollama_chat(host: str, model: str, prompt: str, num_ctx: int | None, num_predict: int, timeout: int) -> Chat:
    def chat(messages: list[dict[str, str]]) -> Mapping[str, Any]:
        body = request_body(model, prompt, messages, num_ctx, num_predict)
        req = urllib.request.Request(f"{host}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
        r = json.load(urllib.request.urlopen(req, timeout=timeout))
        return {"content": r["message"]["content"], "prompt_tokens": r.get("prompt_eval_count"),
                "out_tokens": r.get("eval_count")}

    return chat


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("chunks", help="JSONL from chunk_plan.py --sample")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="gemma4:e2b-mlx")
    ap.add_argument("--host", default="http://localhost:11434")
    ap.add_argument("--num-ctx", type=int, default=None,
                    help="omit to use the server's context (no reload); chunks <=2800 chars need ~3K tokens")
    ap.add_argument("--num-predict", type=int, default=900)
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--prompt-file")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args(argv)

    prompt = Path(a.prompt_file).read_text(encoding="utf-8") if a.prompt_file else PROMPT
    chunks = [json.loads(line) for line in Path(a.chunks).read_text(encoding="utf-8").splitlines() if line]
    if a.limit:
        chunks = chunks[: a.limit]
    chat = ollama_chat(host=a.host, model=a.model, prompt=prompt, num_ctx=a.num_ctx, num_predict=a.num_predict,
                       timeout=a.timeout)
    run(chunks, a.out, chat, log=lambda m: print(m, flush=True))
    recs = [json.loads(line) for line in Path(a.out).read_text(encoding="utf-8").splitlines() if line]
    print("| total | " + " | ".join(f"{k} {v}" for k, v in summarize(recs).items()) + " |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
