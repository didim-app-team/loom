"""Step 10: score schema_extract output against a hand-labelled gold set (triple precision by gate status,
recall, F1). A triple is correct only if predicate, subject, object (and role, when gold has one) all match.

    python gold_eval.py results.jsonl [more.jsonl ...] --gold gold.jsonl

gold.jsonl: {"chunk_id": ..., "triples": [{"s", "p", "o", "role"?}]} — only chunks in the gold file are scored.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from er_resolve import normalize_name


def _name_match(a: str, b: str) -> bool:
    x, y = normalize_name(a), normalize_name(b)
    if not x or not y:
        return False
    return x == y or (min(len(x), len(y)) >= 2 and (x in y or y in x))


def _any_match(pred_name: str, gold_name: str | list[str]) -> bool:
    names = gold_name if isinstance(gold_name, list) else [gold_name]
    return any(_name_match(pred_name, n) for n in names)


def same_triple(pred: Mapping[str, Any], gold: Mapping[str, Any]) -> bool:
    if pred.get("predicate") != gold.get("p"):
        return False
    if not (_any_match(pred.get("subject", ""), gold["s"]) and _any_match(pred.get("object", ""), gold["o"])):
        return False
    return not gold.get("role") or pred.get("role") == gold["role"]


def dedupe(preds: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Identical triples (after name normalization) become one graph edge; keep the best gate."""
    rank = {"pass": 0, "review": 1}
    best: dict[tuple, Mapping[str, Any]] = {}
    for p in preds:
        k = (normalize_name(p.get("subject", "")), p.get("predicate"), normalize_name(p.get("object", "")), p.get("role") or "")
        if k not in best or rank.get(p.get("gate"), 9) < rank.get(best[k].get("gate"), 9):
            best[k] = p
    return sorted(best.values(), key=lambda p: rank.get(p.get("gate"), 9))


def _reversed_triple(pred: Mapping[str, Any], gold: Mapping[str, Any]) -> bool:
    return (
        pred.get("predicate") == gold.get("p")
        and _any_match(pred.get("subject", ""), gold["o"])
        and _any_match(pred.get("object", ""), gold["s"])
        and not (_any_match(pred.get("subject", ""), gold["s"]) and _any_match(pred.get("object", ""), gold["o"]))
    )


def _wrong_role(pred: Mapping[str, Any], gold: Mapping[str, Any]) -> bool:
    return (
        bool(gold.get("role"))
        and bool(pred.get("role"))
        and pred.get("predicate") == gold.get("p")
        and _any_match(pred.get("subject", ""), gold["s"])
        and _any_match(pred.get("object", ""), gold["o"])
        and pred.get("role") != gold["role"]
    )


def evaluate(preds: Mapping[str, Sequence[Mapping[str, Any]]], gold: Mapping[str, Sequence[Mapping[str, Any]]]) -> dict[str, Any]:
    stats = {k: {"n": 0, "correct": 0} for k in ("pass", "review")}
    hit_pass = hit_any = dir_err = role_err = role_total = 0
    for cid, gs in gold.items():
        used_p: set[int] = set()
        used_a: set[int] = set()
        for p in dedupe(preds.get(cid, [])):
            st = p.get("gate")
            if st not in stats:
                continue
            stats[st]["n"] += 1
            if p.get("role"):
                role_total += 1
            j = next((i for i, gt in enumerate(gs) if i not in used_a and same_triple(p, gt)), None)
            if j is not None:
                stats[st]["correct"] += 1
                used_a.add(j)
                if st == "pass":
                    used_p.add(j)
            else:
                if any(_reversed_triple(p, gt) for gt in gs):
                    dir_err += 1
                if any(_wrong_role(p, gt) for gt in gs):
                    role_err += 1
        hit_pass += len(used_p)
        hit_any += len(used_a)
    n_gold = sum(len(v) for v in gold.values())
    n_eval = stats["pass"]["n"] + stats["review"]["n"]
    out: dict[str, Any] = {}
    for k, s in stats.items():
        out[k] = {**s, "precision": round(s["correct"] / s["n"], 3) if s["n"] else 0.0}
    out["gold"] = n_gold
    out["recall_pass"] = round(hit_pass / n_gold, 3) if n_gold else 0.0
    out["recall_pass_review"] = round(hit_any / n_gold, 3) if n_gold else 0.0
    pp, rp = out["pass"]["precision"], hit_pass / n_gold if n_gold else 0.0
    out["f1_pass"] = round(2 * pp * rp / (pp + rp), 3) if pp + rp else 0.0
    out["direction_errors"] = dir_err
    out["direction_error_rate"] = round(dir_err / n_eval, 4) if n_eval else 0.0
    out["role_errors"] = role_err
    out["role_error_rate"] = round(role_err / role_total, 4) if role_total else 0.0
    return out


def restrict(gold: Mapping[str, Sequence[Mapping[str, Any]]], predicates: set[str]) -> dict[str, list]:
    return {cid: [gt for gt in gs if gt["p"] in predicates] for cid, gs in gold.items()}


def errors(preds: Mapping[str, Sequence[Mapping[str, Any]]], gold: Mapping[str, Sequence[Mapping[str, Any]]]) -> list[dict]:
    out = []
    for cid, gs in gold.items():
        used: set[int] = set()
        for p in dedupe(preds.get(cid, [])):
            if p.get("gate") not in ("pass", "review"):
                continue
            j = next((i for i, gt in enumerate(gs) if i not in used and same_triple(p, gt)), None)
            if j is None:
                out.append({"chunk_id": cid, "kind": "fp", "triple": p})
            else:
                used.add(j)
        out += [{"chunk_id": cid, "kind": "fn", "triple": gt} for i, gt in enumerate(gs) if i not in used]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("results", nargs="+")
    ap.add_argument("--gold", required=True)
    ap.add_argument("--schema", help="drop gold triples whose predicate is not in this schema's relations")
    ap.add_argument("--errors", help="write fp/fn triples (pass+review) to this JSONL")
    a = ap.parse_args(argv)
    gold = {}
    for line in Path(a.gold).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            gold[r["chunk_id"]] = r["triples"]
    preds = {}
    for f in a.results:
        for line in Path(f).read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                if r["chunk_id"] in gold:
                    preds[r["chunk_id"]] = r["relations"]
    gold = {cid: gs for cid, gs in gold.items() if cid in preds}
    if a.schema:
        gold = restrict(gold, set(json.loads(Path(a.schema).read_text(encoding="utf-8"))["relations"]))
    if a.errors:
        Path(a.errors).write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in errors(preds, gold)),
                                  encoding="utf-8")
    print(json.dumps(evaluate(preds, gold), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
