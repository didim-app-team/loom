"""Check a puppy store's mapped source tables/views against its compiled schema (read-only).

    python catalog_check.py tenants/<id> --store puppy --psql "<command that runs psql, SQL on stdin>" [--only T,R]

1. columns — every mapped column exists with a type PuppyGraph reads as declared (pg_catalog: covers materialized views)
2. nodes   — rows, duplicate id rows, null id rows
3. edges   — rows, duplicate edge id rows ((from, to) per contract), rows whose from/to node is missing
"""

from __future__ import annotations

import argparse
import shlex
import subprocess
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

Query = Callable[[str], list[list[str]]]

# PuppyGraph type → PG column types it accepts (format_type, length/precision stripped)
COMPATIBLE = {
    "STRING": ("text", "character varying", "character"),
    "DOUBLE": ("double precision", "real"),
    "BOOLEAN": ("boolean",),
}


def _source(element: Mapping[str, Any]) -> tuple[str, str, dict[str, str]]:
    eds = element["dataSourceGroup"]["externalDataSource"]
    return eds["schema"], eds["table"], {m["targetFieldName"]: m["sourceFieldName"] for m in eds["mappedField"]}


def _cols(fields: Sequence[Mapping[str, str]], mapped: Mapping[str, str]) -> list[str]:
    return [mapped[f["name"]] for f in fields]


def build_sql(schema: Mapping[str, Any], only: set[str] | None = None) -> dict[str, str]:
    nodes = {n["label"]: n for n in schema["node"]}
    sql: dict[str, str] = {}
    tables = sorted({_source(x)[:2] for x in schema["node"] + schema["edge"]})
    sql["columns"] = (
        "SELECT n.nspname, c.relname, a.attname, format_type(a.atttypid, a.atttypmod) "
        "FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE a.attnum > 0 AND NOT a.attisdropped AND (n.nspname, c.relname) IN ("
        + ", ".join(f"('{s}', '{t}')" for s, t in tables) + ");"
    )
    for label, node in nodes.items():
        if only and label not in only:
            continue
        s, t, mapped = _source(node)
        ids = _cols(node["id"], mapped)
        sql[f"node:{label}"] = (
            f"SELECT count(*), count(DISTINCT ({', '.join(ids)})), "
            f"count(*) FILTER (WHERE {' OR '.join(f'{c} IS NULL' for c in ids)}) FROM {s}.{t};"
        )
    for edge in schema["edge"]:
        label = edge["label"]
        if only and label not in only:
            continue
        s, t, mapped = _source(edge)
        parts = [
            f"(SELECT count(*) FROM {s}.{t})",
            f"(SELECT count(*) - count(DISTINCT ({', '.join(_cols(edge['id'], mapped))})) FROM {s}.{t})",
        ]
        for side in ("from", "to"):
            node = nodes[edge[f"{side}NodeLabel"]]
            ns, nt, nmapped = _source(node)
            pairs = zip(_cols(node["id"], nmapped), _cols(edge[f"{side}Key"], mapped))
            cond = " AND ".join(f"n.{nc} = e.{ec}" for nc, ec in pairs)
            # WHERE NOT EXISTS plans as an anti-join; inside an aggregate FILTER it runs per row
            parts.append(f"(SELECT count(*) FROM {s}.{t} e WHERE NOT EXISTS (SELECT 1 FROM {ns}.{nt} n WHERE {cond}))")
        sql[f"edge:{label}"] = f"SELECT {', '.join(parts)};"
    return sql


def _column_problems(schema: Mapping[str, Any], rows: list[list[str]], only: set[str] | None) -> list[str]:
    actual = {(s, t, c): typ.split("(")[0] for s, t, c, typ in rows}
    problems: list[str] = []
    for x in schema["node"] + schema["edge"]:
        if only and x["label"] not in only:
            continue
        s, t, mapped = _source(x)
        declared = {f["name"]: f["type"] for f in x.get("attribute", []) + x.get("id", [])
                    + x.get("fromKey", []) + x.get("toKey", [])}
        for target, want in declared.items():
            col = mapped[target]
            got = actual.get((s, t, col))
            if got is None:
                problems.append(f"{x['label']}: column {s}.{t}.{col} missing")
            elif got not in COMPATIBLE.get(want, ()):
                problems.append(
                    f"{x['label']}: column {s}.{t}.{col} is {got}, want {want} ({'|'.join(COMPATIBLE.get(want, ()))})"
                )
    return sorted(set(problems))


def check(schema: Mapping[str, Any], query: Query, only: set[str] | None = None) -> tuple[list[str], list[str]]:
    sql = build_sql(schema, only)

    def run(key: str) -> list[list[str]]:
        try:
            return query(sql[key])
        except SystemExit as e:
            raise SystemExit(f"{key}: {e}") from None

    problems = _column_problems(schema, run("columns"), only)
    lines: list[str] = []
    for key in sql:
        if key == "columns":
            continue
        kind, label = key.split(":", 1)
        row = [int(v) for v in run(key)[0]]
        if kind == "node":
            rows, distinct, nulls = row
            lines.append(f"node {label}: rows={rows} distinct_id={distinct} null_id={nulls}")
            if rows - distinct:
                problems.append(f"{label}: {rows - distinct} duplicate id rows")
            if nulls:
                problems.append(f"{label}: {nulls} null id rows")
        else:
            edge = next(e for e in schema["edge"] if e["label"] == label)
            rows, dup, no_from, no_to = row
            lines.append(f"edge {label}: rows={rows} dup_id={dup} no_from={no_from} no_to={no_to}")
            if dup:
                problems.append(f"{label}: {dup} duplicate edge id rows")
            if no_from:
                problems.append(f"{label}: {no_from} rows with no {edge['fromNodeLabel']}")
            if no_to:
                problems.append(f"{label}: {no_to} rows with no {edge['toNodeLabel']}")
    return lines, problems


def psql_input(sql: str) -> str:
    return (
        "\\set QUIET on\n\\set ON_ERROR_STOP on\n\\pset format unaligned\n\\pset tuples_only on\n"
        "\\pset fieldsep '|'\nSET default_transaction_read_only = on;\n" + sql + "\n"
    )


def psql_query(command: str) -> Query:
    def query(sql: str) -> list[list[str]]:
        proc = subprocess.run(shlex.split(command), input=psql_input(sql), capture_output=True, text=True)
        if proc.returncode != 0:
            raise SystemExit(f"psql failed: {proc.stderr.strip()}")
        return [line.split("|") for line in proc.stdout.splitlines() if line]
    return query


def main(argv: Sequence[str] | None = None) -> int:
    from compiler.compile import compile_tenant
    from compiler.load import load_tenant

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("tenant", type=Path)
    ap.add_argument("--store", default="puppy")
    ap.add_argument("--psql", required=True)
    ap.add_argument("--only", default="", help="comma-separated labels to check (columns are always checked for them)")
    a = ap.parse_args(argv)
    store = compile_tenant(load_tenant(a.tenant))["stores"].get(a.store) or {}
    if "puppy_schema" not in store:
        ap.error(f"store {a.store!r} has no puppy_schema (only puppy backends are checked)")
    only = set(filter(None, a.only.split(","))) or None
    lines, problems = check(store["puppy_schema"], psql_query(a.psql), only)
    for line in lines:
        print(line)
    print("problems:", "none" if not problems else len(problems))
    for p in problems:
        print("  -", p)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
