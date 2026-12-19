"""Step 9 runner: entity resolution over name mentions — exact normalized match, then embedding candidates
judged by an LLM ("different unless clearly the same"). Deterministic keys (registry ids) are applied by the
caller before/after; this tool does the key-less part and the pairwise evaluation.

    python er_resolve.py mentions.json --type Organization --out er.jsonl [--gold gold.json]
        [--embed-model M] [--judge-model M] [--low 0.8]

mentions.json: ["name", ...]; gold.json: {"groups": [[mention, ...]], "uncertain": [mention, ...], "uncertain_pairs": [[a, b], ...]} (each group = one real entity; uncertain ones are not scored).
Output JSONL follows reference.md (ER 산출물 형식).
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import re
import unicodedata
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

Chat = Callable[..., Mapping[str, Any]]
Embed = Callable[[list[str]], list[list[float]]]

_LEGAL = re.compile(r"주식회사|유한회사|유한책임회사|합자회사|합명회사|\((주|유|재|사|합)\)")
_PUNCT = re.compile(r"[^0-9a-z가-힣]")


def normalize_name(s: str) -> str:
    """NFKC (㈜→(주)), lowercase, drop whitespace, legal-form marks and punctuation."""
    t = re.sub(r"\s+", "", unicodedata.normalize("NFKC", s).lower())
    return _PUNCT.sub("", _LEGAL.sub("", t))


def exact_clusters(mentions: Iterable[str]) -> list[dict[str, Any]]:
    by: dict[str, dict[str, Any]] = {}
    for m in mentions:
        n = normalize_name(m)
        if not n:
            continue
        c = by.setdefault(n, {"canonical_norm": n, "aliases": [], "method": "exact", "status": "merged"})
        if m not in c["aliases"]:
            c["aliases"].append(m)
    return list(by.values())


def _cos(a: Sequence[float], b: Sequence[float]) -> float:
    d = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / d if d else 0.0


def candidate_pairs(clusters: list[dict[str, Any]], embed: Embed, low: float) -> list[tuple[int, int, float]]:
    vecs = embed([c["canonical_norm"] for c in clusters])
    out = [(i, j, _cos(vecs[i], vecs[j])) for i, j in itertools.combinations(range(len(clusters)), 2)]
    return sorted((p for p in out if p[2] >= low), key=lambda p: -p[2])


def _judge_prompt() -> str:
    return ("두 이름이 같은 개체(같은 법인·기관·사람)를 가리키는지 판정한다. 표기 차이(법인 형태, 띄어쓰기, 약칭)는 같을 수 있다. "
            "그러나 이름이 비슷해도 다른 개체일 수 있다(예: 모회사와 자회사, 펀드의 GP와 LP, 철자만 비슷한 별개 법인). "
            "분명히 같지 않으면 same=false. 확신이 낮으면 confidence=low. JSON으로만 답한다.")


_JUDGE_FMT = {"type": "object", "required": ["same", "confidence", "reason"], "properties": {
    "same": {"type": "boolean"}, "confidence": {"type": "string", "enum": ["high", "low"]},
    "reason": {"type": "string"}}}


def judge_pair(a: str, b: str, chat: Chat, context: str = "") -> dict[str, Any]:
    msg = f"A: {a}\nB: {b}" + (f"\n맥락: {context}" if context else "")
    try:
        r = chat([{"role": "system", "content": _judge_prompt()}, {"role": "user", "content": msg}], _JUDGE_FMT)
        d = json.loads(r["content"])
        return {"same": bool(d["same"]), "confidence": d.get("confidence", "high"), "reason": d.get("reason", "")}
    except Exception:  # unparsable → keep separate (do not merge on failure)
        return {"same": False, "confidence": "low", "reason": "judge-error"}


def resolve(mentions: Iterable[str], embed: Embed, chat: Chat, low: float = 0.8,
            auto_merge: bool = True) -> dict[str, Any]:
    """auto_merge=False: LLM-judged "same" pairs are not merged (측정: LLM 병합 정밀도가 낮아 검수 큐로 보낸다)."""
    clusters = exact_clusters(mentions)
    parent = list(range(len(clusters)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    pairs = candidate_pairs(clusters, embed, low)
    log, merged, pending, review_pairs = [], 0, set(), []
    for i, j, sim in pairs:
        a, b = clusters[i]["aliases"][0], clusters[j]["aliases"][0]
        d = judge_pair(a, b, chat)
        log.append({"a": a, "b": b, "sim": round(sim, 3), **d})
        if d["same"] and d["confidence"] == "high" and auto_merge:
            parent[find(i)] = find(j)
            merged += 1
        elif d["same"]:  # 같다고 보지만 자동 병합하지 않는다(확신 낮음 또는 검수 모드) → 검수 대기
            pending.update((i, j))
            review_pairs.append([a, b])
    groups: dict[int, dict[str, Any]] = {}
    members: dict[int, int] = {}
    for idx, c in enumerate(clusters):
        root = find(idx)
        g = groups.setdefault(root, {"canonical_norm": c["canonical_norm"], "aliases": [], "method": "exact",
                                     "status": "merged"})
        members[root] = members.get(root, 0) + 1
        g["aliases"] += [a for a in c["aliases"] if a not in g["aliases"]]
        if idx in pending:
            g["status"] = "PendingReview"
    for root, g in groups.items():
        if members[root] > 1:  # 서로 다른 정규화 이름을 판정이 묶었다
            g["method"] = "llm"
    return {"clusters": list(groups.values()), "judged": len(pairs), "merged_by_judge": merged, "judge_log": log,
            "review_pairs": review_pairs}


def to_records(clusters: list[dict[str, Any]], typ: str) -> list[dict[str, Any]]:
    return [{"canonical": c["aliases"][0], "type": typ, "key": c.get("key"), "aliases": c["aliases"],
             "method": c["method"], "status": c["status"]} for c in clusters]


def pair_metrics(pred: Iterable[Iterable[str]], gold: Iterable[Iterable[str]],
                 ignore: Iterable[str] = (), ignore_pairs: Iterable[Sequence[str]] = ()) -> dict[str, Any]:
    """Pairwise precision/recall; mentions in `ignore` (unadjudicated/uncertain) are dropped from both sides."""
    skip = set(ignore)
    skip_pairs = {frozenset(p) for p in ignore_pairs}

    def pairs(cs: Iterable[Iterable[str]]) -> set[frozenset[str]]:
        return {frozenset(p) for c in cs for p in itertools.combinations(sorted(set(c) - skip), 2)} - skip_pairs

    p, g = pairs(pred), pairs(gold)
    tp, fp, fn = len(p & g), len(p - g), len(g - p)
    return {"tp": tp, "fp": fp, "fn": fn, "precision": tp / (tp + fp) if tp + fp else 1.0,
            "recall": tp / (tp + fn) if tp + fn else 1.0}


def ollama_embed(host: str, model: str, timeout: int = 120) -> Embed:
    def embed(texts: list[str]) -> list[list[float]]:
        req = urllib.request.Request(f"{host}/api/embed", json.dumps({"model": model, "input": texts}).encode(),
                                     {"Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(req, timeout=timeout))["embeddings"]

    return embed


def ollama_judge(host: str, model: str, timeout: int = 300) -> Chat:
    def chat(messages: list[dict[str, str]], fmt: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
        body: dict[str, Any] = {"model": model, "stream": False, "think": False,
                                "options": {"temperature": 0, "num_predict": 300}, "messages": messages}
        if fmt:
            body["format"] = fmt
        req = urllib.request.Request(f"{host}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
        r = json.load(urllib.request.urlopen(req, timeout=timeout))
        return {"content": r["message"]["content"], "prompt_tokens": r.get("prompt_eval_count"),
                "out_tokens": r.get("eval_count")}

    return chat


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mentions")
    ap.add_argument("--type", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--gold", help="JSON: {\"groups\": [[mention,...]], \"uncertain\": [mention,...]}")
    ap.add_argument("--host", default="http://localhost:11434")
    ap.add_argument("--embed-model", default="embeddinggemma-2:270m-mxfp8-text")
    ap.add_argument("--judge-model", required=True)
    ap.add_argument("--low", type=float, default=0.8)
    ap.add_argument("--llm-merge", choices=["review", "auto"], default="review",
                    help="review(기본): LLM이 같다고 한 쌍은 병합하지 않고 PendingReview로 낸다")
    a = ap.parse_args(argv)

    mentions = json.loads(Path(a.mentions).read_text(encoding="utf-8"))
    exact = exact_clusters(mentions)
    res = resolve(mentions, ollama_embed(a.host, a.embed_model), ollama_judge(a.host, a.judge_model), a.low,
                  auto_merge=a.llm_merge == "auto")
    Path(a.out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in to_records(res["clusters"], a.type)),
                           encoding="utf-8")
    Path(a.out).with_suffix(".review.json").write_text(json.dumps(res["review_pairs"], ensure_ascii=False, indent=1),
                                                       encoding="utf-8")
    Path(a.out).with_suffix(".judge.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in res["judge_log"]), encoding="utf-8")
    print(f"mentions {len(set(mentions))} exact_clusters {len(exact)} final_clusters {len(res['clusters'])} "
          f"judged {res['judged']} merged_by_judge {res['merged_by_judge']}")
    if a.gold:
        g = json.loads(Path(a.gold).read_text(encoding="utf-8"))
        for name, cl in (("exact", exact), ("exact+embed+llm", res["clusters"])):
            m = pair_metrics([c["aliases"] for c in cl], g["groups"], ignore=g.get("uncertain", []),
                              ignore_pairs=g.get("uncertain_pairs", []))
            print(name, {k: round(v, 3) if isinstance(v, float) else v for k, v in m.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
