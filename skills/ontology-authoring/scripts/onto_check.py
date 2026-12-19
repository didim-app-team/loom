"""Check an ontology.yaml (proposal or SSOT) before it is adopted.

    python onto_check.py ontology.yaml [--schema schema-vN.json] [--cq cq-paths.json]

1. structure — compiler.validate.validate_ontology (names, reserved words, id_keys)
2. vocab     — every extraction type/relation/prop/role of schema-vN.json has a home in the ontology
3. cq        — every competency question's required entities/relationships/properties exist

cq-paths.json: {"CQ-01": ["Person", "OFFICER_OF.position"], "CQ-21": null}  (null = deliberately outside the graph)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Mapping

import yaml
from compiler.validate import validate_ontology


def check_structure(ontology: Mapping[str, Any]) -> list[str]:
    try:
        validate_ontology(ontology)
    except ValueError as e:
        return [str(e)]
    return []


def _props(item: Mapping[str, Any]) -> set[str]:
    return {p["name"] for p in item.get("properties") or []}


def _matches(ontology: Mapping[str, Any], pred: str, f: str, t: str) -> list[Mapping[str, Any]]:
    return [r for r in ontology["relationships"]
            if r["from"] == f and r["to"] == t
            and (r["name"] == pred or pred in ((r.get("extract_hints") or {}).get("aliases") or []))]


def check_vocab(ontology: Mapping[str, Any], schema: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    names = {e["name"] for e in ontology["entities"]}
    problems += [f"entity {t} (추출 어휘)가 온톨로지에 없다" for t in schema["entity_types"] if t not in names]
    for pred, spec in schema["relations"].items():
        for f in spec["from"]:
            for t in spec["to"]:
                found = _matches(ontology, pred, f, t)
                if not found:
                    problems.append(f"{pred} {f}→{t}: 온톨로지에 이름·별칭이 맞는 관계가 없다")
                    continue
                for r in found:
                    need = list(spec.get("props") or {}) + (["role"] if spec.get("roles") else [])
                    problems += [f"{r['name']}.{p}: 추출 어휘({pred})가 쓰는 속성이 없다"
                                 for p in need if p not in _props(r)]
    return sorted(set(problems))


def check_cq(ontology: Mapping[str, Any], cq_paths: Mapping[str, list[str] | None]) -> dict[str, Any]:
    items = {e["name"]: e for e in ontology["entities"]} | {r["name"]: r for r in ontology["relationships"]}
    covered, missing, outside = [], {}, []
    for cq, tokens in cq_paths.items():
        if tokens is None:
            outside.append(cq)
            continue
        absent = [tok for tok in tokens
                  if (tok.split(".")[0] not in items)
                  or ("." in tok and tok.split(".", 1)[1] not in _props(items[tok.split(".")[0]]))]
        if absent:
            missing[cq] = absent
        else:
            covered.append(cq)
    return {"covered": covered, "missing": missing, "out_of_graph": outside}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("ontology")
    ap.add_argument("--schema")
    ap.add_argument("--cq")
    a = ap.parse_args(argv)
    ontology = yaml.safe_load(Path(a.ontology).read_text(encoding="utf-8"))
    bad = 0
    problems = broken = check_structure(ontology)
    print("structure:", "OK" if not problems else "")
    for p in problems:
        print("  -", p)
    bad += len(problems)
    if a.schema and not broken:
        problems = check_vocab(ontology, json.loads(Path(a.schema).read_text(encoding="utf-8")))
        print("vocab:", "OK" if not problems else f"{len(problems)} 문제")
        for p in problems:
            print("  -", p)
        bad += len(problems)
    if a.cq and not broken:
        r = check_cq(ontology, json.loads(Path(a.cq).read_text(encoding="utf-8")))
        n = len(r["covered"]) + len(r["missing"])
        print(f"cq: {len(r['covered'])}/{n} 충족 (그래프 밖 {len(r['out_of_graph'])}: {', '.join(r['out_of_graph'])})")
        for cq, toks in r["missing"].items():
            print(f"  - {cq}: 없음 {', '.join(toks)}")
        bad += len(r["missing"])
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
