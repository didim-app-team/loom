"""Chunk plan for step 4: section-bounded chunks, tables kept atomic (stdlib only).

Measures what a chunker would produce per (form, section): chunk count, size, tables,
chunks cut from tables larger than the cap (split: row groups with the header repeated,
over-long rows by sentence), and chunks carrying semantic codes (deterministic layer,
not LLM input). Sizes are characters of cleaned text; tables render as
"cell | cell" rows. Token ratio is model-specific: measure it, do not assume it.

    python chunk_plan.py DIR_OR_FILES... --group-re 'DOCUMENT-NAME ACODE="(\\d+)"'
        --section-re '<TITLE\\b[^>]*AASSOCNOTE="([^"]+)"[^>]*>([^<]*)'
        [--manifest m.tsv --id-col rcept_no --group-col detail_ty] [--max-chars 4000]
        [--exclude 'CORRECTION|CERT'] [--groups 11011] [--sample 10 --seed 0] [--jsonl out.jsonl]
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import statistics
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping

from code_inventory import _ROW, _TEXT_EXT, _cell, _clean, _decode, _split

_TABLE = re.compile(r"(<table\b.*?</table>)", re.S | re.I)
_NOISE = re.compile(r"<(style|script)\b.*?</\1>", re.S | re.I)
_LEAD_TITLE = re.compile(r"^\s*<TITLE\b.*?</TITLE>", re.S | re.I)
_CELL_TAG = re.compile(r"<(t[dhue])\b[^>]*>(.*?)</\1>", re.S | re.I)


def _codes(raw: str, code_attrs: Iterable[str]) -> int:
    names = "|".join(map(re.escape, code_attrs))
    return len(re.findall(rf'<(?!DOCUMENT-NAME)[A-Za-z-]+\b[^>]*\b(?:{names})="[^"]+"', raw))


def _table_text(raw: str) -> str:
    rows = [" | ".join(_clean(c.group(2)) for c in _CELL_TAG.finditer(r.group(0))) for r in _ROW.finditer(raw)]
    return "\n".join(r for r in rows if r.strip(" |"))


def units(text: str) -> list[tuple[str, str]]:
    """[(kind, raw)] with kind 'table' or 'text'; tables are never split."""
    out = []
    for part in _TABLE.split(text):
        if _TABLE.fullmatch(part):
            out.append(("table", part))
        elif _clean(part):
            out.append(("text", part))
    return out


def _sentences(s: str, max_chars: int) -> list[str]:
    pieces, buf = [], ""
    for sent in re.split(r"(?<=[.!?。])\s+", s):
        while len(sent) > max_chars:
            pieces += [buf] if buf else []
            buf, pieces = "", pieces + [sent[:max_chars]]
            sent = sent[max_chars:]
        if buf and len(buf) + 1 + len(sent) > max_chars:
            pieces.append(buf)
            buf = sent
        else:
            buf = f"{buf} {sent}" if buf else sent
    return pieces + ([buf] if buf else [])


def _split_table(text: str, max_chars: int) -> list[str]:
    """Row groups under max_chars, header row repeated; a row over the cap splits by sentences.

    A first row longer than half the cap is content, not a header (layout tables holding prose).
    """
    rows = text.split("\n")
    header = rows[0] if len(rows) > 1 and len(rows[0]) <= max_chars // 2 else ""
    data = rows[1:] if header else rows
    pieces: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        if buf:
            pieces.append("\n".join(([header] if header else []) + buf))
            buf.clear()

    room = max_chars - (len(header) + 1 if header else 0)
    for row in data:
        if len(row) > room:
            flush()
            pieces += _sentences(row, max_chars)
        elif buf and len("\n".join(buf)) + 1 + len(row) > room:
            flush()
            buf.append(row)
        else:
            buf.append(row)
    flush()
    return pieces


def chunk_doc(text: str, doc_id: str, group: Any, section_re: str | None = None, max_chars: int = 4000,
              exclude_re: str | None = None, code_attrs: Iterable[str] = ("ACODE", "AUNIT")) -> list[dict[str, Any]]:
    code_attrs = tuple(code_attrs)
    text = _NOISE.sub("", text)  # CSS/JS inside the markup is not document text
    out: list[dict[str, Any]] = []
    for sid, chunk, name in _split(text, section_re):
        sid = sid or "(머리)"
        if exclude_re and (re.search(exclude_re, sid) or re.search(exclude_re, name)):
            continue
        buf: list[str] = []
        kinds: set[str] = set()
        stats = {"codes": 0, "tables": 0}

        def flush(split: bool = False) -> None:
            if buf:
                kind = "mixed" if len(kinds) > 1 else next(iter(kinds))
                body = "\n".join(buf)
                out.append({"doc_id": doc_id, "group": group, "section": sid, "name": name,
                            "chunk_id": f"{doc_id}:{sid}:{sum(1 for c in out if c['section'] == sid and c['doc_id'] == doc_id)}",
                            "kind": kind, "chars": len(body), "tables": stats["tables"], "codes": stats["codes"],
                            "split": split, "text": body})
            buf.clear()
            kinds.clear()
            stats.update(codes=0, tables=0)

        for kind, raw in units(_LEAD_TITLE.sub("", chunk, count=1)):
            pieces = [_table_text(raw)] if kind == "table" else _sentences(_clean(raw), max_chars)
            for i, piece in enumerate(pieces):
                if kind == "table" and len(piece) > max_chars:
                    flush()
                    for j, sub in enumerate(_split_table(piece, max_chars)):
                        buf.append(sub)
                        kinds.add(kind)
                        stats.update(codes=_codes(raw, code_attrs) if j == 0 else 0, tables=1 if j == 0 else 0)
                        flush(split=True)
                    continue
                if buf and len("\n".join(buf)) + 1 + len(piece) > max_chars:
                    flush()
                buf.append(piece)
                kinds.add(kind)
                if i == 0:
                    stats["codes"] += _codes(raw, code_attrs)
                    stats["tables"] += kind == "table"
        flush()
    return out


def summarize(chunks: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for c in chunks:
        groups[f"{c['group']} / {c['section']}"].append(c)
    rows = []
    for g in sorted(groups):
        cs = groups[g]
        sizes = [c["chars"] for c in cs]
        rows.append({"group": g, "name": next((c["name"] for c in cs if c["name"]), ""),
                     "docs": len({c["doc_id"] for c in cs}), "chunks": len(cs),
                     "p50": int(statistics.median(sizes)), "max": max(sizes),
                     "tables": sum(c["tables"] for c in cs), "split": sum(c["split"] for c in cs),
                     "coded": sum(1 for c in cs if c["codes"])})
    return rows


def sample(chunks: Iterable[Mapping[str, Any]], per_group: int, seed: int = 0,
           min_chars: int = 200) -> list[Mapping[str, Any]]:
    """Step 5: up to per_group random LLM-path chunks per group, round-robin over documents.

    Coded chunks (deterministic layer) and tiny stubs ('해당사항 없음') are not LLM input.
    Round-robin keeps one large document from taking the whole group's quota.
    """
    rng = random.Random(seed)
    groups: dict[str, dict[str, list[Mapping[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for c in chunks:
        if not c["codes"] and c["chars"] >= min_chars:
            groups[str(c["group"])][c["doc_id"]].append(c)
    out: list[Mapping[str, Any]] = []
    for g in sorted(groups):
        docs = {d: rng.sample(cs, len(cs)) for d, cs in sorted(groups[g].items())}
        order = sorted(docs)
        rng.shuffle(order)
        picked: list[Mapping[str, Any]] = []
        while len(picked) < per_group and any(docs.values()):
            for d in order:
                if docs[d] and len(picked) < per_group:
                    picked.append(docs[d].pop())
        out += picked
    return out


def _docs(path: str) -> list[tuple[str, str]]:
    p = Path(path)
    if zipfile.is_zipfile(p):
        with zipfile.ZipFile(p) as z:
            return [(p.stem, _decode(z.read(n))) for n in z.namelist() if Path(n).suffix.lower() in _TEXT_EXT]
    return [(p.stem, _decode(p.read_bytes()))]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--group-re", help="regex on document text; group 1 = form key")
    ap.add_argument("--manifest", help="TSV doc id -> group, used when --group-re misses (e.g. HTML without form codes)")
    ap.add_argument("--id-col", default="doc_id")
    ap.add_argument("--group-col", default="group")
    ap.add_argument("--section-re", help="section start marker; group 1 = id, optional group 2 = name")
    ap.add_argument("--max-chars", type=int, default=4000)
    ap.add_argument("--exclude", help="regex on section id or name to drop (cover, certification, corrections)")
    ap.add_argument("--groups", help="comma list of form keys to keep")
    ap.add_argument("--code-attrs", default="ACODE,AUNIT")
    ap.add_argument("--sample", type=int, help="step 5: per-group random LLM-path chunks; --jsonl gets only these")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--min-chars", type=int, default=200, help="--sample: skip chunks shorter than this")
    ap.add_argument("--jsonl", help="write chunks (with text); with --sample only the sampled ones")
    a = ap.parse_args(argv)

    files: list[str] = []
    for p in a.paths:
        q = Path(p)
        files += sorted(str(f) for f in q.iterdir() if f.is_file()) if q.is_dir() else [p]
    want = set(a.groups.split(",")) if a.groups else None
    manifest: dict[str, str] = {}
    if a.manifest:
        with open(a.manifest, encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                manifest.setdefault(row[a.id_col], row[a.group_col])
    chunks = []
    for f in files:
        if Path(f).suffix.lower() not in _TEXT_EXT | {".zip"}:
            continue
        for doc_id, text in _docs(f):
            m = re.search(a.group_re, text) if a.group_re else None
            group = m.group(1) if m else manifest.get(doc_id)
            if want and str(group) not in want:
                continue
            chunks += chunk_doc(text, doc_id, group, a.section_re, a.max_chars, a.exclude, a.code_attrs.split(","))
    if a.jsonl:
        out = sample(chunks, a.sample, a.seed, a.min_chars) if a.sample else chunks
        with open(a.jsonl, "w", encoding="utf-8") as fh:
            for c in out:
                fh.write(json.dumps(c, ensure_ascii=False) + "\n")
    print("| group / section | name | docs | chunks | chars p50 | chars max | tables | split | coded |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for r in summarize(chunks):
        print(f"| {r['group']} | {_cell(r['name'])} | {r['docs']} | {r['chunks']} | {r['p50']} | {r['max']} "
              f"| {r['tables']} | {r['split']} | {r['coded']} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
