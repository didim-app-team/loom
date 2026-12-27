"""Open DART 정기보고 DS002 → dart.exctv · major_holder · audit_opinion · other_corp_invest.

Plan: tenants/dart/stores/puppy/docs/reports.md
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import time
from datetime import date
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from pipeline.fetch_source import HttpJsonGetter
from pipeline.opendart.fetch import OPENDART_BASE, UrllibJsonGetter
from pipeline.paths import tenant_store_path

DEFAULT_SOURCES = Path(tenant_store_path("dart", "puppy", "sources.yaml"))
DEFAULT_DUMP_DIR = Path("data/opendart/raw/reports")
DEFAULT_DAILY_LIMIT = 8000
DEFAULT_REPRT_CODE = "11011"
REQUEST_GAP_SEC = 0.1

_NUMBER_RE = re.compile(r"-?\d+(\.\d+)?")

# table, columns (name, type). numeric columns drop commas; blank/"-" → empty (NULL on COPY).
_SPECS: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "exctvSttus": (
        "exctv",
        (
            ("rcept_no", "text"),
            ("corp_code", "text"),
            ("corp_name", "text"),
            ("nm", "text"),
            ("sexdstn", "text"),
            ("birth_ym", "text"),
            ("ofcps", "text"),
            ("rgist_exctv_at", "text"),
            ("fte_at", "text"),
            ("chrg_job", "text"),
            ("main_career", "text"),
            ("mxmm_shrholdr_relate", "text"),
            ("hffc_pd", "text"),
            ("tenure_end_on", "text"),
        ),
    ),
    "hyslrSttus": (
        "major_holder",
        (
            ("rcept_no", "text"),
            ("corp_code", "text"),
            ("corp_name", "text"),
            ("nm", "text"),
            ("relate", "text"),
            ("stock_knd", "text"),
            ("bsis_posesn_stock_co", "numeric"),
            ("bsis_posesn_stock_qota_rt", "numeric"),
            ("trmend_posesn_stock_co", "numeric"),
            ("trmend_posesn_stock_qota_rt", "numeric"),
            ("rm", "text"),
        ),
    ),
    "accnutAdtorNmNdAdtOpinion": (
        "audit_opinion",
        (
            ("rcept_no", "text"),
            ("corp_code", "text"),
            ("corp_name", "text"),
            ("bsns_year", "text"),
            ("adtor", "text"),
            ("adt_opinion", "text"),
            ("adt_reprt_spcmnt_matter", "text"),
            ("emphs_matter", "text"),
            ("core_adt_matter", "text"),
        ),
    ),
    "otrCprInvstmntSttus": (
        "other_corp_invest",
        (
            ("rcept_no", "text"),
            ("corp_code", "text"),
            ("corp_name", "text"),
            ("inv_prm", "text"),
            ("frst_acqs_de", "text"),
            ("invstmnt_purps", "text"),
            ("frst_acqs_amount", "numeric"),
            ("incrs_dcrs_acqs_dsps_amount", "numeric"),
            ("incrs_dcrs_evl_lstmn", "numeric"),
            ("trmend_blce_qy", "numeric"),
            ("trmend_blce_qota_rt", "numeric"),
            ("trmend_blce_acntbk_amount", "numeric"),
            ("recent_bsns_year_fnnr_sttus_tot_assets", "numeric"),
            ("recent_bsns_year_fnnr_sttus_thstrm_ntpf", "numeric"),
        ),
    ),
}


class ReportError(ValueError):
    pass


class ReportQuotaError(ReportError):
    pass


def default_bsns_year(*, today: date | None = None) -> str:
    day = today or date.today()
    return str(day.year - 1)


def _columns(api: str) -> tuple[str, ...]:
    return tuple(c for c, _ in _SPECS[api][1])


def _null_columns(api: str) -> list[str]:
    return [c for c, t in _SPECS[api][1] if t == "numeric"]


def report_schema_sql() -> str:
    parts = ["CREATE SCHEMA IF NOT EXISTS dart;"]
    for _api, (table, cols) in _SPECS.items():
        lines = []
        for name, typ in cols:
            if typ == "numeric":
                lines.append(f"  {name} numeric")
            elif name in {"rcept_no", "corp_code"}:
                lines.append(f"  {name} text NOT NULL")
            else:
                lines.append(f"  {name} text NOT NULL")
        parts.append(f"CREATE TABLE IF NOT EXISTS dart.{table} (\n" + ",\n".join(lines) + "\n);")
        parts.append(f"CREATE INDEX IF NOT EXISTS {table}_corp_idx ON dart.{table} (corp_code);")
        parts.append(f"CREATE INDEX IF NOT EXISTS {table}_rcept_idx ON dart.{table} (rcept_no);")
    parts.append(
        "CREATE TABLE IF NOT EXISTS dart.report_fetch (\n"
        "  corp_code text NOT NULL,\n  api text NOT NULL,\n"
        "  bsns_year text NOT NULL,\n  reprt_code text NOT NULL,\n"
        "  status text NOT NULL,\n  fetched_at timestamptz NOT NULL,\n"
        "  PRIMARY KEY (corp_code, api, bsns_year, reprt_code)\n);"
    )
    return "\n".join(parts) + "\n"


def _number(raw: str, api: str, col: str) -> str:
    v = raw.strip().replace(",", "")
    if v in ("", "-") or set(v) <= {"#"}:
        return ""
    if not _NUMBER_RE.fullmatch(v):
        raise ReportError(f"{api}: non-numeric {col} {raw!r}")
    return v


def rows_from_payload(api: str, payload: Mapping[str, Any]) -> list[dict[str, str]]:
    if api not in _SPECS:
        raise ReportError(f"unknown api {api}")
    status = str(payload.get("status") or "")
    if status == "013":
        return []
    if status == "020":
        raise ReportQuotaError(str(payload.get("message") or "request limit exceeded"))
    if status != "000":
        raise ReportError(f"opendart {api} status {status}: {payload.get('message', '')}")
    types = dict(_SPECS[api][1])
    rows: dict[tuple[str, ...], dict[str, str]] = {}
    for item in payload.get("list") or []:
        row: dict[str, str] = {}
        for col in _columns(api):
            raw = str(item.get(col) if col in item else "")
            if col not in item and types[col] != "numeric":
                raw = ""
            elif col not in item:
                raise ReportError(f"{api}: response row misses {col}")
            row[col] = _number(raw, api, col) if types.get(col) == "numeric" else raw
        rows.setdefault(tuple(row.values()), row)
    return list(rows.values())


def _lit(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def report_script(
    items: Sequence[tuple[str, str, str, str, str, Sequence[Mapping[str, str]]]],
) -> str:
    """items: (api, corp_code, bsns_year, reprt_code, status, rows)."""
    parts = ["BEGIN;"]
    for api, corp_code, _year, _reprt, _status, rows in items:
        table = _SPECS[api][0]
        parts.append(f"DELETE FROM dart.{table} WHERE corp_code = {_lit(corp_code)};")
        if rows:
            cols = _columns(api)
            buf = io.StringIO()
            writer = csv.writer(buf, quoting=csv.QUOTE_ALL, lineterminator="\n")
            for row in rows:
                writer.writerow([row[c] for c in cols])
            nulls = _null_columns(api)
            force = f", FORCE_NULL ({', '.join(nulls)})" if nulls else ""
            parts.append(
                f"COPY dart.{table} ({', '.join(cols)}) FROM STDIN "
                f"WITH (FORMAT csv{force});"
            )
            parts.append(f"{buf.getvalue()}\\.")
    values = ", ".join(
        f"({_lit(c)}, {_lit(a)}, {_lit(y)}, {_lit(r)}, {_lit(s)}, now())"
        for a, c, y, r, s, _ in items
    )
    parts.append(
        "INSERT INTO dart.report_fetch (corp_code, api, bsns_year, reprt_code, status, fetched_at) "
        f"VALUES {values} "
        "ON CONFLICT (corp_code, api, bsns_year, reprt_code) DO UPDATE SET "
        "status = EXCLUDED.status, fetched_at = EXCLUDED.fetched_at;"
    )
    parts.append("COMMIT;")
    return "\n".join(parts) + "\n"


def pending_report_keys(
    corp_codes: Sequence[str],
    fetched: set[tuple[str, str, str, str]],
    apis: Sequence[str],
    bsns_year: str,
    reprt_code: str,
    daily_limit: int,
) -> list[tuple[str, str, str, str]]:
    keys = [
        (c, a, bsns_year, reprt_code)
        for c in corp_codes
        for a in apis
        if (c, a, bsns_year, reprt_code) not in fetched
    ]
    return keys[:daily_limit]


def load_reports(
    *,
    pending: Sequence[tuple[str, str, str, str]],
    secret: str,
    getter: HttpJsonGetter,
    dump_dir: Path,
    apply: Callable[[str], None],
    gap_sec: float = 0.0,
    batch_size: int = 25,
) -> tuple[int, bool]:
    batch: list[tuple[str, str, str, str, str, list[dict[str, str]]]] = []
    done = 0

    def flush() -> None:
        if batch:
            apply(report_script(batch))
            batch.clear()

    try:
        for corp_code, api, bsns_year, reprt_code in pending:
            path = dump_dir / api / bsns_year / reprt_code / f"{corp_code}.json"
            fresh = not path.exists()
            if fresh:
                payload = dict(
                    getter.get_json(
                        f"{OPENDART_BASE}/{api}.json",
                        {
                            "crtfc_key": secret,
                            "corp_code": corp_code,
                            "bsns_year": bsns_year,
                            "reprt_code": reprt_code,
                        },
                    )
                )
            else:
                payload = json.loads(path.read_text(encoding="utf-8"))
            rows = rows_from_payload(api, payload)
            if fresh:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
                if gap_sec > 0:
                    time.sleep(gap_sec)
            batch.append((api, corp_code, bsns_year, reprt_code, str(payload.get("status") or ""), rows))
            done += 1
            if len(batch) >= batch_size:
                flush()
    except ReportQuotaError:
        flush()
        return done, True
    except BaseException:
        flush()
        raise
    flush()
    return done, False


def main(argv: Sequence[str] | None = None) -> int:
    from pipeline.opendart import pg

    parser = argparse.ArgumentParser(description="Load Open DART DS002 into dart report tables")
    parser.add_argument("--apis", default=",".join(_SPECS))
    parser.add_argument("--sources", type=Path, default=DEFAULT_SOURCES)
    parser.add_argument("--dump-dir", type=Path, default=DEFAULT_DUMP_DIR)
    parser.add_argument("--daily-limit", type=int, default=DEFAULT_DAILY_LIMIT)
    parser.add_argument("--bsns-year", default=default_bsns_year())
    parser.add_argument("--reprt-code", default=DEFAULT_REPRT_CODE)
    parser.add_argument("--apply-kubectl", action="store_true")
    pg.add_stage1_pg_args(parser)
    args = parser.parse_args(argv)
    apis = args.apis.split(",")
    unknown = [a for a in apis if a not in _SPECS]
    if unknown:
        parser.error(f"unknown api {unknown}")
    executors = pg.resolve_pg_executors(
        apply_kubectl=args.apply_kubectl, apply=args.apply, dsn=args.dsn
    )
    if executors is None:
        parser.error("--apply-kubectl, --apply, or --dsn is required")
    apply_fn, query_fn = executors
    apply_fn(report_schema_sql())
    corps = query_fn("SELECT corp_code FROM dart.corp_master WHERE stock_code <> '' ORDER BY corp_code;")
    fetched: set[tuple[str, str, str, str]] = set()
    for line in query_fn(
        "SELECT corp_code || '|' || api || '|' || bsns_year || '|' || reprt_code FROM dart.report_fetch;"
    ):
        parts = line.split("|")
        if len(parts) == 4:
            fetched.add((parts[0], parts[1], parts[2], parts[3]))
    pending = pending_report_keys(
        corps, fetched, apis, args.bsns_year, args.reprt_code, args.daily_limit
    )
    print(f"companies={len(corps)} pending={len(pending)}", flush=True)
    if not pending:
        return 0
    done, quota = load_reports(
        pending=pending,
        secret=pg._profile_secret(args.sources),
        getter=UrllibJsonGetter(),
        dump_dir=args.dump_dir,
        apply=apply_fn,
        gap_sec=REQUEST_GAP_SEC,
    )
    print(f"done={done} quota_stop={quota}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
