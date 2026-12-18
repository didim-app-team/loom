"""Per-form inventory of semantic cell codes and table row labels (stdlib only).

Input for step 3 (deterministic layer): which codes and labels each form carries,
with example values and document coverage.

    python code_inventory.py DIR_OR_FILES... [--group-re 'DOCUMENT-NAME ACODE="(\\d+)"']
        [--manifest m.tsv --id-col doc --group-col type] [--groups 00634,12020]
        [--code-attrs ACODE,AUNIT] [--value-attr AUNITVALUE] [--min-docs 1] [--jsonl out.jsonl]
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping

_ROW = re.compile(r"<tr\b.*?</tr>", re.S | re.I)
_CELL = re.compile(r"<(td|th|te|tu)\b([^>]*)>(.*?)</\1>", re.S | re.I)
_TEXT_EXT = {".xml", ".html", ".htm", ".txt"}
_LETTER = re.compile(r"[^\W\d_]")


def _decode(data: bytes) -> str:
    for enc in ("utf-8", "cp949"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1")


def _clean(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def _attr(attrs: str, name: str) -> str | None:
    m = re.search(rf'\b{re.escape(name)}="([^"]*)"', attrs)
    return m.group(1) if m else None


def _code(attrs: str, code_attrs: Iterable[str]) -> str | None:
    for a in code_attrs:
        v = _attr(attrs, a)
        if v:
            return v
    return None


def cells(text: str, code_attrs: Iterable[str] = ("ACODE", "AUNIT"), value_attr: str = "AUNITVALUE",
          skip_tags: Iterable[str] = ("DOCUMENT-NAME",)) -> list[dict[str, str]]:
    code_attrs = tuple(code_attrs)
    out: list[dict[str, str]] = []
    header: list[str] = []
    prev_end = 0
    for row in _ROW.finditer(text):
        if re.search(r"<table\b", text[prev_end:row.start()], re.I):
            header = []
        prev_end = row.end()
        label = ""
        texts, coded = [], False
        for i, c in enumerate(_CELL.finditer(row.group(0))):
            attrs, body = c.group(2), c.group(3)
            code = _code(attrs, code_attrs)
            val = _clean(body)
            texts.append(val)
            if code:
                coded = True
                lab = label or (f"[열] {header[i]}" if i < len(header) and header[i] else "")
                out.append({"code": code, "label": lab, "value": _attr(attrs, value_attr) or val})
            elif val:
                label = val
        if not coded and sum(1 for t in texts if t) >= 2:
            header = texts
    rest = _ROW.sub(" ", text)
    skip = {t.upper() for t in skip_tags}
    for m in re.finditer(r"<([A-Za-z][\w-]*)\b([^>]*)>([^<]*)</\1>", rest):
        tag, attrs, body = m.groups()
        code = _code(attrs, code_attrs)
        if code and tag.upper() not in skip and tag.upper() not in {"TD", "TH", "TE", "TU"}:
            out.append({"code": code, "label": "", "value": _attr(attrs, value_attr) or _clean(body)})
    return out


def row_labels(text: str) -> list[str]:
    out = []
    for row in _ROW.finditer(text):
        vals = [v for v in (_clean(c.group(3)) for c in _CELL.finditer(row.group(0))) if v]
        if len(vals) >= 2 and _LETTER.search(vals[0]):
            out.append(vals[0])
    return out


def _record(doc_id: str, member: str, data: bytes, group_re: str | None, **kw: Any) -> dict[str, Any]:
    text = _decode(data)
    m = re.search(group_re, text) if group_re else None
    return {"doc_id": doc_id, "member": member, "group": m.group(1) if m else None,
            "cells": cells(text, **kw), "labels": row_labels(text)}


def inventory_path(path: str, group_re: str | None = None, **kw: Any) -> list[dict[str, Any]]:
    p = Path(path)
    if zipfile.is_zipfile(p):
        with zipfile.ZipFile(p) as z:
            return [_record(p.stem, n, z.read(n), group_re, **kw)
                    for n in z.namelist() if Path(n).suffix.lower() in _TEXT_EXT]
    return [_record(p.stem, p.name, p.read_bytes(), group_re, **kw)]


def summarize(records: Iterable[Mapping[str, Any]], group_key: str = "group",
              max_examples: int = 3) -> list[dict[str, Any]]:
    groups: dict[Any, list[Mapping[str, Any]]] = defaultdict(list)
    for r in records:
        groups[r.get(group_key)].append(r)
    out = []
    for g in sorted(groups, key=lambda x: str(x)):
        rs = groups[g]
        docs: Counter = Counter()
        labels: dict[str, Counter] = defaultdict(Counter)
        examples: dict[str, list[str]] = defaultdict(list)
        lab_docs: Counter = Counter()
        for r in rs:
            for code in {c["code"] for c in r.get("cells", [])}:
                docs[code] += 1
            for c in r.get("cells", []):
                labels[c["code"]][c["label"]] += 1
                ex = examples[c["code"]]
                if c["value"] and c["value"] not in ex and len(ex) < max_examples:
                    ex.append(c["value"])
            for lab in set(r.get("labels", [])):
                lab_docs[lab] += 1
        codes = [{"code": k, "label": labels[k].most_common(1)[0][0], "docs": docs[k], "examples": examples[k]}
                 for k in sorted(docs, key=lambda k: (-docs[k], k))]
        out.append({"group": g, "n": len(rs), "codes": codes,
                    "labels": [{"label": k, "docs": v} for k, v in sorted(lab_docs.items(), key=lambda kv: (-kv[1], kv[0]))]})
    return out


def _cell(s: str) -> str:
    return s.replace("|", "\\|")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--group-re", help="regex on document text; group 1 = form key")
    ap.add_argument("--manifest", help="TSV mapping doc id → group (used when --group-re misses)")
    ap.add_argument("--id-col", default="doc_id")
    ap.add_argument("--group-col", default="group")
    ap.add_argument("--groups", help="comma list of groups to print")
    ap.add_argument("--code-attrs", default="ACODE,AUNIT")
    ap.add_argument("--value-attr", default="AUNITVALUE")
    ap.add_argument("--min-docs", type=int, default=1)
    ap.add_argument("--max-labels", type=int, default=30, help="uncoded row labels per group")
    ap.add_argument("--jsonl", help="write per-document records")
    a = ap.parse_args(argv)

    files: list[str] = []
    for p in a.paths:
        q = Path(p)
        files += sorted(str(f) for f in q.iterdir() if f.is_file()) if q.is_dir() else [p]
    manifest: dict[str, str] = {}
    if a.manifest:
        with open(a.manifest, encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                manifest.setdefault(row[a.id_col], row[a.group_col])
    kw = {"code_attrs": a.code_attrs.split(","), "value_attr": a.value_attr}
    recs = []
    for f in files:
        if Path(f).suffix.lower() not in _TEXT_EXT | {".zip"}:
            continue
        for r in inventory_path(f, a.group_re, **kw):
            r["group"] = r["group"] or manifest.get(r["doc_id"])
            recs.append(r)
    if a.jsonl:
        with open(a.jsonl, "w", encoding="utf-8") as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    want = set(a.groups.split(",")) if a.groups else None
    for g in summarize(recs):
        if want and str(g["group"]) not in want:
            continue
        n = g["n"]
        print(f"### {g['group']} (n={n})\n")
        codes = [c for c in g["codes"] if c["docs"] >= a.min_docs]
        if codes:
            print("| code | label | docs | examples |\n|---|---|---:|---|")
            for c in codes:
                print(f"| {c['code']} | {_cell(c['label'])} | {c['docs']}/{n} | {_cell(' · '.join(c['examples']))} |")
        coded_labels = {c["label"] for c in g["codes"]}
        labels = [x for x in g["labels"] if x["label"] not in coded_labels and x["docs"] >= a.min_docs][: a.max_labels]
        if labels:
            print("\n| uncoded row label | docs |\n|---|---:|")
            for x in labels:
                print(f"| {_cell(x['label'][:60])} | {x['docs']}/{n} |")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
