"""Domain-agnostic document profiler (stdlib only).

Measures container, encoding (declared vs actual), markup, size, tables, attribute
vocabulary and identifier coverage for each document, and summarizes by group.

    python doc_profile.py DIR_OR_FILES... [--manifest m.tsv --id-col doc --group-col type]
        [--id corp_code='AREGCIK="(\\d{8})"'] [--code-attrs ACODE,AUNIT --min-codes 3] [--jsonl out.jsonl]
"""
from __future__ import annotations

import argparse
import codecs
import csv
import html
import json
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping

PRESENTATION_ATTRS = {
    "width", "height", "align", "valign", "colspan", "rowspan", "border", "class", "style",
    "cellpadding", "cellspacing", "bgcolor", "color", "size", "face", "nowrap", "lang", "dir",
    "xmlns:xsi", "xsi:nonamespaceschemalocation", "http-equiv", "content", "type", "rel", "href", "src",
}
SUFFIXES = {".zip", ".xml", ".html", ".htm", ".txt", ".pdf", ".json"}
_TAG = re.compile(r"<[^>]*>")
_ATTR = re.compile(r"\s([\w:\-]+)\s*=\s*\"([^\"]*)\"")
_ELEM = re.compile(r"<([A-Za-z][\w\-:.]*)((?:\s[^<>]*?)?)/?>")
_SAME = {"euc_kr": "cp949"}


def _norm_enc(name: str) -> str:
    try:
        n = codecs.lookup(name).name
    except LookupError:
        return name.lower()
    return _SAME.get(n, n)


def _decode(data: bytes) -> tuple[str, str]:
    for enc in ("utf-8", "cp949"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1"), "latin-1"


def _markup(data: bytes, text: str) -> str:
    head = text[:1000].lstrip("\ufeff \r\n\t")
    if data[:5] == b"%PDF-":
        return "pdf"
    if head[:1] in "{[":
        try:
            json.loads(text)
            return "json"
        except ValueError:
            pass
    if "<html" in head.lower():
        return "html"
    if head.startswith("<"):
        return "xml"
    return "text"


def _text_chars(text: str, markup: str) -> int:
    if markup in ("xml", "html"):
        text = re.sub(r"<(style|script)\b.*?</\1>", " ", text, flags=re.S | re.I)
        text = _TAG.sub(" ", text)
        text = html.unescape(text)
    return len(re.sub(r"\s+", " ", text).strip())


def profile_bytes(name: str, data: bytes, id_patterns: Mapping[str, str] | None = None) -> dict[str, Any]:
    if data[:5] == b"%PDF-":
        return {"member": name, "bytes": len(data), "markup": "pdf", "root": None,
                "encoding_declared": None, "encoding_actual": None, "encoding_mismatch": False,
                "text_chars": None, "tables": None, "attrs": {}, "ids": {}}
    text, actual = _decode(data)
    markup = _markup(data, text)
    declared = None
    m = re.search(r"<\?xml[^>]*encoding=[\"']([\w\-]+)", text[:300]) or re.search(
        r"charset=[\"']?([\w\-]+)", text[:2000], re.I)
    if m and markup in ("xml", "html"):
        declared = m.group(1).lower()
    root = None
    attrs: dict[str, dict[str, int]] = {}
    tables = 0
    if markup in ("xml", "html"):
        body = re.sub(r"<\?.*?\?>|<!--.*?-->|<!DOCTYPE[^>]*>", "", text, flags=re.S | re.I)
        counts: Counter[str] = Counter()
        values: dict[str, set[str]] = {}
        for em in _ELEM.finditer(body):
            if root is None:
                root = em.group(1)
            for an, av in _ATTR.findall(" " + em.group(2)):
                if an.lower() in PRESENTATION_ATTRS:
                    continue
                counts[an] += 1
                values.setdefault(an, set()).add(av)
        attrs = {k: {"count": c, "distinct": len(values[k])} for k, c in counts.most_common()}
        tables = len(re.findall(r"<table[\s>]", text, re.I))
    ids = {}
    for key, pat in (id_patterns or {}).items():
        hit = re.search(pat, text)
        if hit:
            ids[key] = hit.group(1) if hit.groups() else hit.group(0)
    return {
        "member": name,
        "bytes": len(data),
        "markup": markup,
        "root": root,
        "encoding_declared": declared,
        "encoding_actual": actual,
        "encoding_mismatch": bool(declared) and _norm_enc(declared) != _norm_enc(actual),
        "text_chars": _text_chars(text, markup),
        "tables": tables,
        "attrs": attrs,
        "ids": ids,
    }


def profile_path(path: str, id_patterns: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    p = Path(path)
    if zipfile.is_zipfile(p):
        with zipfile.ZipFile(p) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            recs = [profile_bytes(n, z.read(n), id_patterns) for n in names]
        container = "zip"
    else:
        recs = [profile_bytes(p.name, p.read_bytes(), id_patterns)]
        container = "file"
    for r in recs:
        r.update(doc_id=p.stem, container=container, members=len(recs))
    return recs


def summarize(records: Iterable[Mapping[str, Any]], group_key: str,
              code_attrs: Iterable[str] | None = None, min_codes: int = 1) -> list[dict[str, Any]]:
    wanted = set(code_attrs or [])
    groups: dict[str, list[Mapping[str, Any]]] = {}
    for r in records:
        groups.setdefault(str(r.get(group_key, "")), []).append(r)

    def rng(vals):
        vals = [v for v in vals if v is not None]
        return (min(vals), max(vals)) if vals else None

    out = []
    for g, rs in groups.items():
        ids: Counter[str] = Counter()
        id_vals: dict[str, set[str]] = {}
        for r in rs:
            ids.update(r.get("ids", {}).keys())
            for k, v in r.get("ids", {}).items():
                id_vals.setdefault(k, set()).add(v)
        def n_codes(r):
            a = r.get("attrs", {})
            return sum(v["count"] for k, v in a.items() if not wanted or k in wanted)

        coded = sum(1 for r in rs if n_codes(r) >= min_codes)
        out.append({
            group_key: g,
            "n": len(rs),
            "markup": dict(Counter(r["markup"] for r in rs)),
            "text_chars": rng(r.get("text_chars") for r in rs),
            "tables": rng(r.get("tables") for r in rs),
            "coded_docs": coded,
            "id_coverage": dict(ids),
            "id_distinct": {k: len(v) for k, v in id_vals.items()},
            "encoding_mismatch": sum(1 for r in rs if r.get("encoding_mismatch")),
        })
    return out


def _fmt_rng(v):
    if not v:
        return "-"
    return f"{v[0]:,}" if v[0] == v[1] else f"{v[0]:,}~{v[1]:,}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--manifest", help="TSV joining doc ids to groups")
    ap.add_argument("--id-col", default="doc_id")
    ap.add_argument("--group-col", default="group")
    ap.add_argument("--id", action="append", default=[], metavar="NAME=REGEX")
    ap.add_argument("--code-attrs", default="", help="comma list; defines a 'coded' document")
    ap.add_argument("--min-codes", type=int, default=1, help="code attribute occurrences to count as coded")
    ap.add_argument("--jsonl", help="write per-member records")
    a = ap.parse_args(argv)

    id_patterns = dict(s.split("=", 1) for s in a.id)
    files: list[Path] = []
    for raw in a.paths:
        p = Path(raw)
        files += sorted(f for f in p.iterdir() if f.suffix.lower() in SUFFIXES) if p.is_dir() else [p]
    groups = {}
    if a.manifest:
        with open(a.manifest, newline="") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                groups.setdefault(row[a.id_col], row[a.group_col])
    recs = []
    for f in files:
        for r in profile_path(str(f), id_patterns):
            r["group"] = groups.get(r["doc_id"], "(unlisted)") if a.manifest else r["markup"]
            recs.append(r)
    if a.jsonl:
        with open(a.jsonl, "w") as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    code_attrs = [c for c in a.code_attrs.split(",") if c]
    keys = list(id_patterns)
    print("| group | n | markup | text_chars | tables | coded | encoding_mismatch |"
          + "".join(f" {k} |" for k in keys))
    print("|---|---:|---|---:|---:|---:|---:|" + "---:|" * len(keys))
    for s in sorted(summarize(recs, "group", code_attrs, a.min_codes), key=lambda s: s["group"]):
        mk = ", ".join(f"{k} {v}" for k, v in s["markup"].items())
        idc = "".join(f" {s['id_coverage'].get(k, 0)}/{s['n']} (고유 {s['id_distinct'].get(k, 0)}) |" for k in keys)
        print(f"| {s['group']} | {s['n']} | {mk} | {_fmt_rng(s['text_chars'])} | {_fmt_rng(s['tables'])} "
              f"| {s['coded_docs']} | {s['encoding_mismatch']} |{idc}")
    print(f"\nfiles={len(files)} members={len(recs)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
