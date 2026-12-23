"""Load Open DART structured rows into puppy-postgres schema ``dart``.

PuppyGraph reads these tables. Hydra ``loom`` is not the source.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from pipeline.fetch_source import (
    HttpJsonGetter,
    load_sources_plan,
    resolve_secret_ref,
)
from pipeline.paths import tenant_store_path
from pipeline.opendart.fetch import (
    OPENDART_BASE,
    UrllibJsonGetter,
    opendart_source,
)
from pipeline.opendart.keys import organization_ext_id, person_ext_id

SCHEMA_NAME = "dart"
DEFAULT_PROFILE_DAILY_LIMIT = 19000
PROFILE_REQUEST_GAP_SEC = 0.1
DEFAULT_PROFILE_WORKERS = 4
PROFILE_TEXT_FIELDS = (
    "corp_name",
    "corp_name_eng",
    "stock_name",
    "stock_code",
    "ceo_nm",
    "corp_cls",
    "jurir_no",
    "bizr_no",
    "adres",
    "hm_url",
    "ir_url",
    "phn_no",
    "fax_no",
    "induty_code",
    "est_dt",
    "acc_mt",
)


class DartPgError(ValueError):
    """DART postgres load cannot proceed."""


class DartPgQuotaError(DartPgError):
    """Open DART daily request quota is exhausted."""


@dataclass(frozen=True)
class DartTables:
    organizations: list[dict[str, str]]
    persons: list[dict[str, str]]
    officer_of: list[dict[str, str]]


def dart_schema_sql() -> str:
    return """
CREATE SCHEMA IF NOT EXISTS dart;
CREATE TABLE IF NOT EXISTS dart.corp_master (
  corp_code text PRIMARY KEY,
  corp_name text NOT NULL,
  corp_eng_name text NOT NULL,
  stock_code text NOT NULL,
  modify_date text NOT NULL
);
CREATE TABLE IF NOT EXISTS dart.corp_profile (
  corp_code text PRIMARY KEY REFERENCES dart.corp_master(corp_code),
  corp_name text NOT NULL,
  corp_name_eng text NOT NULL,
  stock_name text NOT NULL,
  stock_code text NOT NULL,
  ceo_nm text NOT NULL,
  corp_cls text NOT NULL,
  jurir_no text NOT NULL,
  bizr_no text NOT NULL,
  adres text NOT NULL,
  hm_url text NOT NULL,
  ir_url text NOT NULL,
  phn_no text NOT NULL,
  fax_no text NOT NULL,
  induty_code text NOT NULL,
  est_dt text NOT NULL,
  acc_mt text NOT NULL,
  status text NOT NULL
);
CREATE TABLE IF NOT EXISTS dart.organizations (
  ext_id text PRIMARY KEY,
  name text NOT NULL
);
CREATE TABLE IF NOT EXISTS dart.persons (
  ext_id text PRIMARY KEY,
  name text NOT NULL
);
CREATE TABLE IF NOT EXISTS dart.officer_of (
  person_ext_id text NOT NULL REFERENCES dart.persons(ext_id),
  org_ext_id text NOT NULL REFERENCES dart.organizations(ext_id),
  PRIMARY KEY (person_ext_id, org_ext_id)
);
""".strip() + "\n"


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _xml_text(node: ET.Element, tag: str) -> str:
    child = node.find(tag)
    if child is None or child.text is None:
        return ""
    return child.text.strip()


def _corp_code_error_status(body: bytes) -> str:
    text = body.decode("utf-8", errors="replace")
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            return ""
        if isinstance(payload, dict):
            return str(payload.get("status") or "")
        return ""
    status = root.findtext("status") or ""
    return status.strip()


def rows_from_corp_xml(xml: bytes) -> list[dict[str, str]]:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise DartPgError("CORPCODE.xml is not valid XML") from exc
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for node in root.findall("list"):
        corp_code = _xml_text(node, "corp_code")
        if not corp_code:
            raise DartPgError("corp_code must be a non-empty string")
        if corp_code in seen:
            raise DartPgError(f"duplicate corp_code {corp_code}")
        seen.add(corp_code)
        rows.append(
            {
                "corp_code": corp_code,
                "corp_name": _xml_text(node, "corp_name"),
                "corp_eng_name": _xml_text(node, "corp_eng_name"),
                "stock_code": _xml_text(node, "stock_code"),
                "modify_date": _xml_text(node, "modify_date"),
            }
        )
    if not rows:
        raise DartPgError("CORPCODE.xml has no list rows")
    return rows


def rows_from_corp_zip(body: bytes) -> list[dict[str, str]]:
    if not body.startswith(b"PK"):
        status = _corp_code_error_status(body)
        if status:
            raise DartPgError(f"opendart corpCode status {status}")
        raise DartPgError("opendart corpCode response is not a ZIP")
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as zf:
            names = [name for name in zf.namelist() if name.lower().endswith(".xml")]
            if not names:
                raise DartPgError("corpCode ZIP has no XML member")
            preferred = next((name for name in names if name.upper().endswith("CORPCODE.XML")), names[0])
            xml = zf.read(preferred)
    except zipfile.BadZipFile as exc:
        raise DartPgError("opendart corpCode response is not a ZIP") from exc
    return rows_from_corp_xml(xml)


def corp_master_sql(rows: Sequence[Mapping[str, str]], *, batch_size: int = 500) -> str:
    lines = [dart_schema_sql()]
    batch: list[str] = []

    def flush() -> None:
        if not batch:
            return
        lines.append(
            "INSERT INTO dart.corp_master "
            "(corp_code, corp_name, corp_eng_name, stock_code, modify_date) VALUES\n"
            + ",\n".join(batch)
            + "\nON CONFLICT (corp_code) DO UPDATE SET "
            "corp_name = EXCLUDED.corp_name, "
            "corp_eng_name = EXCLUDED.corp_eng_name, "
            "stock_code = EXCLUDED.stock_code, "
            "modify_date = EXCLUDED.modify_date;"
        )
        batch.clear()

    for row in rows:
        batch.append(
            "("
            f"{_sql_literal(row['corp_code'])}, "
            f"{_sql_literal(row['corp_name'])}, "
            f"{_sql_literal(row['corp_eng_name'])}, "
            f"{_sql_literal(row['stock_code'])}, "
            f"{_sql_literal(row['modify_date'])}"
            ")"
        )
        if len(batch) >= batch_size:
            flush()
    flush()
    return "\n".join(lines) + "\n"


def fetch_corp_zip(secret: str) -> bytes:
    query = urllib.parse.urlencode({"crtfc_key": secret})
    req = urllib.request.Request(
        f"{OPENDART_BASE}/corpCode.xml?{query}",
        headers={"User-Agent": "loom-pipeline"},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.read()
    except urllib.error.URLError as exc:
        raise DartPgError(f"opendart corpCode request failed: {exc.reason}") from exc


def write_corp_dump(dump_dir: Path, body: bytes) -> None:
    dump_dir.mkdir(parents=True, exist_ok=True)
    (dump_dir / "corpCode.zip").write_bytes(body)
    if body.startswith(b"PK"):
        with zipfile.ZipFile(io.BytesIO(body)) as zf:
            names = [name for name in zf.namelist() if name.lower().endswith(".xml")]
            if names:
                preferred = next(
                    (name for name in names if name.upper().endswith("CORPCODE.XML")),
                    names[0],
                )
                (dump_dir / "CORPCODE.xml").write_bytes(zf.read(preferred))


def corp_rows_from_sources(
    sources_path: Path | str,
    *,
    zip_path: str = "",
    dump_dir: str = "",
) -> list[dict[str, str]]:
    if zip_path:
        body = Path(zip_path).read_bytes()
    else:
        plan = load_sources_plan(sources_path)
        dart = opendart_source(plan)
        if dart is None:
            raise DartPgError("sources.yaml has no opendart source")
        secret = resolve_secret_ref(str(dart.get("secret_ref") or ""))
        body = fetch_corp_zip(secret)
    if dump_dir:
        write_corp_dump(Path(dump_dir), body)
    return rows_from_corp_zip(body)


def tables_from_opendart(
    *,
    company: Mapping[str, Any] | None,
    executives: Mapping[str, Any] | None,
) -> DartTables:
    organizations: list[dict[str, str]] = []
    persons: list[dict[str, str]] = []
    officer_of: list[dict[str, str]] = []
    corp_code = ""
    org_name = ""
    if company:
        corp_code = str(company.get("corp_code") or "")
        org_name = str(company.get("corp_name") or "")
        if not corp_code:
            raise DartPgError("company.corp_code must be a non-empty string")
        organizations.append(
            {"ext_id": organization_ext_id(corp_code), "name": org_name}
        )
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
                    organizations.append(
                        {
                            "ext_id": organization_ext_id(corp_code),
                            "name": org_name,
                        }
                    )
    if corp_code and not isinstance(corp_code, str):
        raise DartPgError("corp_code must be a string")
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        nm = str(row.get("nm") or "").strip()
        birth = str(row.get("birth_ym") or "").strip()
        if not nm or not corp_code:
            continue
        ext_id = person_ext_id(corp_code, nm, birth)
        persons.append({"ext_id": ext_id, "name": nm})
        officer_of.append(
            {
                "person_ext_id": ext_id,
                "org_ext_id": organization_ext_id(corp_code),
            }
        )
    return DartTables(organizations=organizations, persons=persons, officer_of=officer_of)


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
    for row in tables.officer_of:
        lines.append(
            "INSERT INTO dart.officer_of (person_ext_id, org_ext_id) VALUES ("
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
    dart = opendart_source(plan)
    if dart is None:
        raise DartPgError("sources.yaml has no opendart source")
    secret = resolve_secret_ref(str(dart.get("secret_ref") or ""))
    getter = UrllibJsonGetter()
    sample = dart.get("sample") or {}
    codes = list(sample.get("corp_codes") or [])
    orgs: list[dict[str, str]] = []
    persons: list[dict[str, str]] = []
    officers: list[dict[str, str]] = []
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
        officers.extend(part.officer_of)
    return DartTables(organizations=orgs, persons=persons, officer_of=officers)


def corp_profile_schema_sql() -> str:
    return """
CREATE SCHEMA IF NOT EXISTS dart;
CREATE TABLE IF NOT EXISTS dart.corp_master (
  corp_code text PRIMARY KEY,
  corp_name text NOT NULL,
  corp_eng_name text NOT NULL,
  stock_code text NOT NULL,
  modify_date text NOT NULL
);
CREATE TABLE IF NOT EXISTS dart.corp_profile (
  corp_code text PRIMARY KEY REFERENCES dart.corp_master(corp_code),
  corp_name text NOT NULL,
  corp_name_eng text NOT NULL,
  stock_name text NOT NULL,
  stock_code text NOT NULL,
  ceo_nm text NOT NULL,
  corp_cls text NOT NULL,
  jurir_no text NOT NULL,
  bizr_no text NOT NULL,
  adres text NOT NULL,
  hm_url text NOT NULL,
  ir_url text NOT NULL,
  phn_no text NOT NULL,
  fax_no text NOT NULL,
  induty_code text NOT NULL,
  est_dt text NOT NULL,
  acc_mt text NOT NULL,
  status text NOT NULL
);
""".strip() + "\n"


def _profile_text(payload: Mapping[str, Any], key: str) -> str:
    value = payload.get(key)
    if value is None:
        return ""
    return str(value).strip()


def profile_row_from_payload(corp_code: str, payload: Mapping[str, Any]) -> dict[str, str]:
    if not isinstance(corp_code, str) or not corp_code:
        raise DartPgError("corp_code must be a non-empty string")
    status = str(payload.get("status") or "")
    if status == "020":
        raise DartPgQuotaError("opendart company status 020")
    if status == "013":
        row = {field: "" for field in PROFILE_TEXT_FIELDS}
        row["corp_code"] = corp_code
        row["status"] = "013"
        return row
    if status != "000":
        message = str(payload.get("message") or "")
        raise DartPgError(f"opendart company status {status}: {message}".strip())
    payload_code = _profile_text(payload, "corp_code") or corp_code
    if payload_code != corp_code:
        raise DartPgError(f"company corp_code {payload_code} != {corp_code}")
    row = {field: _profile_text(payload, field) for field in PROFILE_TEXT_FIELDS}
    row["corp_code"] = corp_code
    row["status"] = "000"
    return row


def corp_profile_sql(rows: Sequence[Mapping[str, str]], *, batch_size: int = 200) -> str:
    lines = [corp_profile_schema_sql()]
    columns = ("corp_code", *PROFILE_TEXT_FIELDS, "status")
    updates = ", ".join(f"{col} = EXCLUDED.{col}" for col in columns if col != "corp_code")
    batch: list[str] = []

    def flush() -> None:
        if not batch:
            return
        lines.append(
            "INSERT INTO dart.corp_profile ("
            + ", ".join(columns)
            + ") VALUES\n"
            + ",\n".join(batch)
            + "\nON CONFLICT (corp_code) DO UPDATE SET "
            + updates
            + ";"
        )
        batch.clear()

    for row in rows:
        batch.append("(" + ", ".join(_sql_literal(row[col]) for col in columns) + ")")
        if len(batch) >= batch_size:
            flush()
    flush()
    return "\n".join(lines) + "\n"


def pending_profile_codes(
    *,
    master_codes: Sequence[str],
    loaded_codes: Sequence[str],
    daily_limit: int,
) -> list[str]:
    if daily_limit < 0:
        raise DartPgError("daily_limit must be >= 0")
    loaded = set(loaded_codes)
    pending = [code for code in master_codes if code not in loaded]
    return pending[:daily_limit]


def write_company_dump(dump_dir: Path, corp_code: str, payload: Mapping[str, Any]) -> None:
    dump_dir.mkdir(parents=True, exist_ok=True)
    (dump_dir / f"{corp_code}.json").write_text(
        json.dumps(dict(payload), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def query_sql_kubectl(sql: str) -> list[str]:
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
            "-t",
            "-A",
            "-v",
            "ON_ERROR_STOP=1",
            "-c",
            sql,
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise DartPgError(proc.stderr.strip() or "kubectl psql query failed")
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def _profile_secret(sources_path: Path | str) -> str:
    plan = load_sources_plan(sources_path)
    dart = opendart_source(plan)
    if dart is None:
        raise DartPgError("sources.yaml has no opendart source")
    return resolve_secret_ref(str(dart.get("secret_ref") or ""))


def profile_master_codes_sql(*, with_financials: bool, with_holders: bool = False) -> str:
    """Profile fetch order: stake holders (if stake_report_v exists), listed, financial filers (if fs_is_summary exists), rest."""
    parts = []
    if with_holders:
        parts.append(
            "corp_code NOT IN (SELECT holder_corp_code FROM dart.stake_report_v WHERE holder_corp_code IS NOT NULL)"
        )
    parts.append("(stock_code = '')")
    if with_financials:
        parts.append("NOT EXISTS (SELECT 1 FROM dart.fs_is_summary f WHERE f.corp_code = corp_master.corp_code)")
    return f"SELECT corp_code FROM dart.corp_master ORDER BY {', '.join(parts)}, corp_code;"


def load_corp_profile_kubectl(
    *,
    sources_path: Path | str,
    dump_dir: Path | str,
    daily_limit: int = DEFAULT_PROFILE_DAILY_LIMIT,
    getter: HttpJsonGetter | None = None,
    gap_sec: float = PROFILE_REQUEST_GAP_SEC,
    apply_fn: Any = None,
    query_fn: Any = None,
    workers: int = 1,
) -> tuple[int, int]:
    run_apply = apply_fn or apply_sql_kubectl
    run_query = query_fn or query_sql_kubectl
    run_apply(corp_profile_schema_sql())
    with_fs = run_query("SELECT to_regclass('dart.fs_is_summary') IS NOT NULL;") == ["t"]
    with_holders = run_query("SELECT to_regclass('dart.stake_report_v') IS NOT NULL;") == ["t"]
    master_codes = run_query(profile_master_codes_sql(with_financials=with_fs, with_holders=with_holders))
    loaded_codes = run_query("SELECT corp_code FROM dart.corp_profile ORDER BY corp_code;")
    pending = pending_profile_codes(
        master_codes=master_codes,
        loaded_codes=loaded_codes,
        daily_limit=daily_limit,
    )
    secret = _profile_secret(sources_path)
    client = getter or UrllibJsonGetter()
    dump_root = Path(dump_dir)
    added = 0
    batch: list[dict[str, str]] = []

    def flush() -> None:
        if batch:
            run_apply(corp_profile_sql(batch))
            batch.clear()

    def fetch(corp_code: str) -> Mapping[str, Any]:
        payload = client.get_json(
            f"{OPENDART_BASE}/company.json",
            {"crtfc_key": secret, "corp_code": corp_code},
        )
        if gap_sec > 0:
            time.sleep(gap_sec)
        return payload

    # 최대 workers개만 동시에 띄워 두고 corp_code 순서대로 소비한다(020 시 초과 호출 ≤ workers-1).
    try:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            inflight: deque[tuple[str, Any]] = deque()
            codes = iter(pending)

            def refill() -> None:
                while len(inflight) < max(1, workers):
                    code = next(codes, None)
                    if code is None:
                        return
                    inflight.append((code, pool.submit(fetch, code)))

            refill()
            while inflight:
                corp_code, future = inflight.popleft()
                payload = future.result()
                write_company_dump(dump_root, corp_code, payload)
                try:
                    row = profile_row_from_payload(corp_code, payload)
                except DartPgQuotaError:
                    for _, rest in inflight:
                        rest.cancel()
                    remaining = len(master_codes) - len(loaded_codes) - added
                    return added, remaining
                batch.append(row)
                added += 1
                if len(batch) >= 50:
                    flush()
                refill()
    finally:
        flush()
    remaining = len(master_codes) - len(loaded_codes) - added
    return added, remaining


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
    with psycopg.connect(dsn, autocommit=True) as conn:
        lines = sql.splitlines(keepends=True)
        buf: list[str] = []
        idx = 0
        while idx < len(lines):
            line = lines[idx]
            stripped = line.strip()
            if stripped.upper().startswith("COPY ") and "FROM STDIN" in stripped.upper():
                _exec_sql_chunk(conn, "".join(buf))
                buf.clear()
                copy_stmt = stripped
                idx += 1
                copy_lines: list[str] = []
                while idx < len(lines):
                    if lines[idx].strip() == r"\.":
                        idx += 1
                        break
                    copy_lines.append(lines[idx])
                    idx += 1
                with conn.cursor() as cur, cur.copy(copy_stmt) as copy:
                    if copy_lines:
                        copy.write("".join(copy_lines))
                continue
            buf.append(line)
            idx += 1
        _exec_sql_chunk(conn, "".join(buf))
        conn.commit()


def _split_sql_statements(sql_chunk: str) -> list[str]:
    """Split on ``;`` outside '...' / "..." literals and ``--`` comments."""
    stmts: list[str] = []
    start = 0
    i = 0
    n = len(sql_chunk)
    while i < n:
        ch = sql_chunk[i]
        if ch in ("'", '"'):
            i += 1
            while i < n:
                if sql_chunk[i] == ch:
                    if i + 1 < n and sql_chunk[i + 1] == ch:
                        i += 2
                        continue
                    break
                i += 1
        elif ch == "-" and sql_chunk.startswith("--", i):
            nl = sql_chunk.find("\n", i)
            i = n if nl < 0 else nl
        elif ch == ";":
            stmts.append(sql_chunk[start:i])
            start = i + 1
        i += 1
    stmts.append(sql_chunk[start:])
    return stmts


def _exec_sql_chunk(conn: Any, sql_chunk: str) -> None:
    for stmt in _split_sql_statements(sql_chunk):
        piece = stmt.strip()
        if piece:
            conn.execute(piece)


def query_sql_dsn(sql: str, dsn: str) -> list[str]:
    try:
        import psycopg
    except ImportError as exc:
        raise DartPgError("psycopg is required for --dsn query") from exc
    with psycopg.connect(dsn, autocommit=True) as conn:
        rows = conn.execute(sql).fetchall()
    out: list[str] = []
    for row in rows:
        if not row or row[0] is None:
            continue
        val = row[0]
        if isinstance(val, bool):
            out.append("t" if val else "f")
        else:
            text = str(val).strip()
            if text:
                out.append(text)
    return out


def resolve_pg_executors(
    *,
    apply_kubectl: bool,
    apply: bool = False,
    dsn: str = "",
) -> tuple[Any, Any] | None:
    if apply_kubectl:
        return apply_sql_kubectl, query_sql_kubectl
    resolved_dsn = dsn or _dsn_from_env()
    if apply or dsn:
        if not resolved_dsn:
            raise DartPgError("missing PUPPY_PG_DSN / PUPPY_PG_PASSWORD or --dsn")
        return (
            lambda sql_text: apply_sql_dsn(sql_text, resolved_dsn),
            lambda sql_text: query_sql_dsn(sql_text, resolved_dsn),
        )
    return None


def add_stage1_pg_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dsn", default="")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--run-id", default="")
    parser.add_argument("--tenant-id", default="dart")
    parser.add_argument("--store-id", default="")
    parser.add_argument("--ontology-version", default="")
    parser.add_argument("--source-version", default="")
    parser.add_argument("--backend", default="puppy")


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
    parser.add_argument("--tenant-id", default="dart")
    parser.add_argument("--store-id", default="")
    parser.add_argument("--sources", default="")
    parser.add_argument("--from-fixtures", default="")
    parser.add_argument("--corp-master", action="store_true")
    parser.add_argument("--corp-profile", action="store_true")
    parser.add_argument("--daily-limit", type=int, default=DEFAULT_PROFILE_DAILY_LIMIT)
    parser.add_argument("--workers", type=int, default=DEFAULT_PROFILE_WORKERS)
    parser.add_argument("--from-corp-zip", default="")
    parser.add_argument("--dump-dir", default="")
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
    store_id = args.store_id or "puppy"
    default_sources = tenant_store_path(args.tenant_id, store_id, "sources.yaml")
    if args.corp_master and args.corp_profile:
        raise DartPgError("choose one of --corp-master or --corp-profile")
    if args.corp_profile:
        executors = resolve_pg_executors(
            apply_kubectl=args.apply_kubectl, apply=args.apply, dsn=args.dsn
        )
        if executors is None:
            raise DartPgError("--corp-profile requires --apply-kubectl, --apply, or --dsn")
        apply_fn, query_fn = executors
        sources = args.sources or default_sources
        dump_dir = args.dump_dir or "data/opendart/raw/company"
        added, remaining = load_corp_profile_kubectl(
            sources_path=sources,
            dump_dir=dump_dir,
            daily_limit=args.daily_limit,
            workers=args.workers,
            apply_fn=apply_fn,
            query_fn=query_fn,
        )
        print(f"corp_profile_added={added} remaining={remaining}")
        return 0
    if args.corp_master:
        sources = args.sources or default_sources
        dump_dir = args.dump_dir or "data/opendart/raw/corp_code"
        rows = corp_rows_from_sources(
            sources,
            zip_path=args.from_corp_zip,
            dump_dir=dump_dir,
        )
        sql = corp_master_sql(rows)
        summary = f"corp_master={len(rows)}"
    else:
        if args.from_fixtures:
            tables = tables_from_fixture_dir(args.from_fixtures)
        else:
            sources = args.sources or default_sources
            tables = tables_from_sources(sources)
        sql = load_sql(tables)
        summary = f"organizations={len(tables.organizations)} persons={len(tables.persons)}"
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
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
