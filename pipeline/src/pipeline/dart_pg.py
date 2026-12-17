"""Load Open DART structured rows into puppy-postgres schema ``dart``.

PuppyGraph reads these tables. Hydra ``loom`` is not the source.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from pipeline.fetch_source import (
    UrllibJsonGetter,
    load_sources_plan,
    resolve_secret_ref,
    _opendart_source,
)

SCHEMA_NAME = "dart"


class DartPgError(ValueError):
    """DART postgres load cannot proceed."""


@dataclass(frozen=True)
class DartTables:
    organizations: list[dict[str, str]]
    persons: list[dict[str, str]]
    works_at: list[dict[str, str]]


def dart_schema_sql() -> str:
    return """
CREATE SCHEMA IF NOT EXISTS dart;
CREATE TABLE IF NOT EXISTS dart.organizations (
  ext_id text PRIMARY KEY,
  name text NOT NULL
);
CREATE TABLE IF NOT EXISTS dart.persons (
  ext_id text PRIMARY KEY,
  name text NOT NULL
);
CREATE TABLE IF NOT EXISTS dart.works_at (
  person_ext_id text NOT NULL REFERENCES dart.persons(ext_id),
  org_ext_id text NOT NULL REFERENCES dart.organizations(ext_id),
  PRIMARY KEY (person_ext_id, org_ext_id)
);
""".strip() + "\n"


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def tables_from_opendart(
    *,
    company: Mapping[str, Any] | None,
    executives: Mapping[str, Any] | None,
) -> DartTables:
    organizations: list[dict[str, str]] = []
    persons: list[dict[str, str]] = []
    works_at: list[dict[str, str]] = []
    corp_code = ""
    org_name = ""
    if company:
        corp_code = str(company.get("corp_code") or "")
        org_name = str(company.get("corp_name") or "")
        if not corp_code:
            raise DartPgError("company.corp_code must be a non-empty string")
        organizations.append({"ext_id": corp_code, "name": org_name})
    rows: Sequence[Any] = ()
    if executives:
        raw_list = executives.get("list") or []
        if isinstance(raw_list, list):
            rows = raw_list
        if not corp_code and rows:
            first = rows[0]
            if isinstance(first, Mapping):
                corp_code = str(first.get("corp_code") or "")
                org_name = org_name or str(first.get("corp_name") or "")
                if corp_code and not organizations:
                    organizations.append({"ext_id": corp_code, "name": org_name})
    if corp_code and not isinstance(corp_code, str):
        raise DartPgError("corp_code must be a string")
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        nm = str(row.get("nm") or "").strip()
        birth = str(row.get("birth_ym") or "").strip()
        if not nm or not corp_code:
            continue
        ext_id = f"{corp_code}:{nm}:{birth}"
        persons.append({"ext_id": ext_id, "name": nm})
        works_at.append({"person_ext_id": ext_id, "org_ext_id": corp_code})
    return DartTables(organizations=organizations, persons=persons, works_at=works_at)


def load_sql(tables: DartTables) -> str:
    lines = [dart_schema_sql()]
    for row in tables.organizations:
        lines.append(
            "INSERT INTO dart.organizations (ext_id, name) VALUES ("
            f"{_sql_literal(row['ext_id'])}, {_sql_literal(row['name'])}) "
            "ON CONFLICT (ext_id) DO UPDATE SET name = EXCLUDED.name;"
        )
    for row in tables.persons:
        lines.append(
            "INSERT INTO dart.persons (ext_id, name) VALUES ("
            f"{_sql_literal(row['ext_id'])}, {_sql_literal(row['name'])}) "
            "ON CONFLICT (ext_id) DO UPDATE SET name = EXCLUDED.name;"
        )
    for row in tables.works_at:
        lines.append(
            "INSERT INTO dart.works_at (person_ext_id, org_ext_id) VALUES ("
            f"{_sql_literal(row['person_ext_id'])}, {_sql_literal(row['org_ext_id'])}) "
            "ON CONFLICT (person_ext_id, org_ext_id) DO NOTHING;"
        )
    return "\n".join(lines) + "\n"


def _read_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise DartPgError(f"{path} must be a JSON object")
    return payload


def tables_from_fixture_dir(path: Path | str) -> DartTables:
    root = Path(path)
    return tables_from_opendart(
        company=_read_json(root / "company.json"),
        executives=_read_json(root / "exctv_sttus.json"),
    )


def tables_from_sources(sources_path: Path | str) -> DartTables:
    plan = load_sources_plan(sources_path)
    dart = _opendart_source(plan)
    if dart is None:
        raise DartPgError("sources.yaml has no opendart source")
    secret = resolve_secret_ref(str(dart.get("secret_ref") or ""))
    getter = UrllibJsonGetter()
    sample = dart.get("sample") or {}
    codes = list(sample.get("corp_codes") or [])
    orgs: list[dict[str, str]] = []
    persons: list[dict[str, str]] = []
    works: list[dict[str, str]] = []
    year = str(sample.get("bsns_year") or "")
    reprt = str(sample.get("reprt_code") or "")
    for code in codes:
        if not isinstance(code, str):
            raise DartPgError("corp_code must be a string")
        company = getter.get_json(
            "https://opendart.fss.or.kr/api/company.json",
            {"crtfc_key": secret, "corp_code": code},
        )
        executives = getter.get_json(
            "https://opendart.fss.or.kr/api/exctvSttus.json",
            {
                "crtfc_key": secret,
                "corp_code": code,
                "bsns_year": year,
                "reprt_code": reprt,
            },
        )
        if str(company.get("status") or "") not in {"000", "013"}:
            raise DartPgError(f"opendart company status {company.get('status')}")
        if str(executives.get("status") or "") not in {"000", "013"}:
            raise DartPgError(f"opendart exctvSttus status {executives.get('status')}")
        company_ok = company if str(company.get("status")) == "000" else None
        exec_ok = executives if str(executives.get("status")) == "000" else None
        if company_ok is not None and not company_ok.get("corp_code"):
            company_ok = {**company_ok, "corp_code": code}
        part = tables_from_opendart(company=company_ok, executives=exec_ok)
        orgs.extend(part.organizations)
        persons.extend(part.persons)
        works.extend(part.works_at)
    return DartTables(organizations=orgs, persons=persons, works_at=works)


def apply_sql_kubectl(sql: str) -> None:
    proc = subprocess.run(
        [
            "kubectl",
            "-n",
            "loom",
            "exec",
            "-i",
            "deploy/puppy-postgres",
            "--",
            "psql",
            "-U",
            "postgres",
            "-d",
            "postgres",
            "-v",
            "ON_ERROR_STOP=1",
        ],
        input=sql,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise DartPgError(proc.stderr.strip() or "kubectl psql failed")


def apply_sql_dsn(sql: str, dsn: str) -> None:
    try:
        import psycopg
    except ImportError as exc:
        raise DartPgError("psycopg is required for --dsn apply") from exc
    with psycopg.connect(dsn) as conn:
        for stmt in sql.split(";"):
            piece = stmt.strip()
            if piece:
                conn.execute(piece)
        conn.commit()


def _dsn_from_env() -> str:
    explicit = os.environ.get("PUPPY_PG_DSN", "")
    if explicit:
        return explicit
    password = os.environ.get("PUPPY_PG_PASSWORD", "")
    if not password:
        return ""
    user = os.environ.get("PUPPY_PG_USER", "postgres")
    host = os.environ.get("PUPPY_PG_HOST", "puppy-postgres.loom.svc")
    port = os.environ.get("PUPPY_PG_PORT", "5432")
    db = os.environ.get("PUPPY_PG_DB", "postgres")
    return f"postgresql://{user}:{password}@{host}:{port}/{db}"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Load Open DART structured rows into schema dart")
    parser.add_argument("--tenant-id", default="dart-puppy")
    parser.add_argument("--sources", default="")
    parser.add_argument("--from-fixtures", default="")
    parser.add_argument("--sql-out", default="")
    parser.add_argument("--apply-kubectl", action="store_true")
    parser.add_argument("--dsn", default="")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--run-id", default="")
    parser.add_argument("--ontology-version", default="")
    parser.add_argument("--source-version", default="")
    parser.add_argument("--backend", default="puppy")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    if args.backend != "puppy":
        raise DartPgError("dart_pg load is puppy-only")
    if args.from_fixtures:
        tables = tables_from_fixture_dir(args.from_fixtures)
    else:
        sources = args.sources or f"tenants/{args.tenant_id}/sources.yaml"
        tables = tables_from_sources(sources)
    sql = load_sql(tables)
    if args.sql_out:
        Path(args.sql_out).write_text(sql, encoding="utf-8")
    dsn = args.dsn or _dsn_from_env()
    if args.apply_kubectl:
        apply_sql_kubectl(sql)
    elif args.apply or dsn:
        if not dsn:
            raise DartPgError("missing PUPPY_PG_DSN or --dsn")
        apply_sql_dsn(sql, dsn)
    elif not args.sql_out:
        raise DartPgError("specify --apply-kubectl, --dsn, --apply, or --sql-out")
    print(f"organizations={len(tables.organizations)} persons={len(tables.persons)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
