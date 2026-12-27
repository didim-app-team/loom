#!/usr/bin/env python3
"""Profile a CSV or JSON table. Numbers, dates, and identifiers are read here only."""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}T")
INT = re.compile(r"^-?\d+$")
FLOAT = re.compile(r"^-?\d+\.\d+$")


def infer(values: list[str]) -> str:
    nonempty = [v for v in values if v != ""]
    if not nonempty:
        return "string"
    if all(v.lower() in {"true", "false"} for v in nonempty):
        return "bool"
    if all(INT.match(v) for v in nonempty):
        return "int"
    if all(FLOAT.match(v) or INT.match(v) for v in nonempty):
        return "float"
    if all(DATE.match(v) for v in nonempty):
        return "date"
    if all(DATETIME.match(v) for v in nonempty):
        return "datetime"
    return "string"


def load_rows(path: Path) -> list[dict[str, str]]:
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text())
        if isinstance(data, dict):
            data = data.get("rows") or data.get("items") or []
        return [{k: "" if v is None else str(v) for k, v in row.items()} for row in data]
    with path.open(newline="") as fh:
        return list(csv.DictReader(fh))


def profile(path: Path) -> dict:
    rows = load_rows(path)
    columns = list(rows[0].keys()) if rows else []
    out_cols = []
    key_candidates = []
    for name in columns:
        values = [row.get(name, "") for row in rows]
        inferred = infer(values)
        unique = len(set(values)) == len(values) and all(values)
        out_cols.append(
            {
                "name": name,
                "inferred_type": inferred,
                "unique": unique,
                "nulls": sum(1 for v in values if v == ""),
            }
        )
        if unique or name.endswith("_id") or name in {"id", "ext_id"}:
            key_candidates.append(name)
    return {
        "source": str(path),
        "row_count": len(rows),
        "columns": out_cols,
        "key_candidates": key_candidates,
        "sample": rows[:5],
    }


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: profile_tabular.py <csv-or-json>", file=sys.stderr)
        return 2
    print(json.dumps(profile(Path(sys.argv[1])), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
