"""Open DART 지분공시 majorstock · elestock → schema dart major_stock · exec_stock.

Plan: tenants/dart/stores/puppy/docs/stake-filings.md
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from pipeline.fetch_source import HttpJsonGetter
from pipeline.opendart.fetch import OPENDART_BASE, UrllibJsonGetter
from pipeline.paths import tenant_store_path

DEFAULT_SOURCES = Path(tenant_store_path("dart", "puppy", "sources.yaml"))
DEFAULT_DUMP_DIR = Path("data/opendart/raw/stake")
DEFAULT_DAILY_LIMIT = 19000
REQUEST_GAP_SEC = 0.1

_COMMON = ("rcept_no", "rcept_dt", "corp_code", "corp_name", "repror")
# (column, sql type). numeric columns drop commas; blank and "-" become null.
_SPECS: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "majorstock": (
        "major_stock",
        (
            ("report_tp", "text"),
            ("stkqy", "numeric"),
            ("stkqy_irds", "numeric"),
            ("stkrt", "numeric"),
            ("stkrt_irds", "numeric"),
            ("ctr_stkqy", "numeric"),
            ("ctr_stkrt", "numeric"),
            ("report_resn", "text"),
        ),
    ),
    "elestock": (
        "exec_stock",
        (
            ("isu_exctv_rgist_at", "text"),
            ("isu_exctv_ofcps", "text"),
            ("isu_main_shrholdr", "text"),
            ("sp_stock_lmp_cnt", "numeric"),
            ("sp_stock_lmp_irds_cnt", "numeric"),
            ("sp_stock_lmp_rate", "numeric"),
            ("sp_stock_lmp_irds_rate", "numeric"),
        ),
    ),
}
_NUMBER_RE = re.compile(r"-?\d+(\.\d+)?")


class StakeError(ValueError):
    pass


class StakeQuotaError(StakeError):
    pass


def _columns(api: str) -> tuple[str, ...]:
    return _COMMON + tuple(c for c, _ in _SPECS[api][1])


def _null_columns(api: str) -> list[str]:
    return ["rcept_dt"] + [c for c, t in _SPECS[api][1] if t == "numeric"]


def stake_schema_sql() -> str:
    parts = ["CREATE SCHEMA IF NOT EXISTS dart;"]
    for api, (table, extra) in _SPECS.items():
        cols = ["  rcept_no text NOT NULL", "  rcept_dt date"]
        cols += [f"  {c} text NOT NULL" for c in _COMMON[2:]]
        cols += [f"  {c} {t}" if t == "numeric" else f"  {c} text NOT NULL" for c, t in extra]
        parts.append(f"CREATE TABLE IF NOT EXISTS dart.{table} (\n" + ",\n".join(cols) + "\n);")
        parts.append(f"CREATE INDEX IF NOT EXISTS {table}_corp_idx ON dart.{table} (corp_code);")
        parts.append(f"CREATE INDEX IF NOT EXISTS {table}_rcept_idx ON dart.{table} (rcept_no);")
    parts.append(
        "CREATE TABLE IF NOT EXISTS dart.stake_fetch (\n"
        "  corp_code text NOT NULL,\n  api text NOT NULL,\n  status text NOT NULL,\n"
        "  fetched_at timestamptz NOT NULL,\n  PRIMARY KEY (corp_code, api)\n);"
    )
    return "\n".join(parts) + "\n"


def _number(raw: str, api: str, col: str) -> str:
    v = raw.strip().replace(",", "")
    if v in ("", "-"):
        return ""
    if not _NUMBER_RE.fullmatch(v):
        raise StakeError(f"{api}: non-numeric {col} {raw!r}")
    return v


def rows_from_payload(api: str, payload: Mapping[str, Any]) -> list[dict[str, str]]:
    status = str(payload.get("status") or "")
    if status == "013":
        return []
    if status == "020":
        raise StakeQuotaError(str(payload.get("message") or "request limit exceeded"))
    if status != "000":
        raise StakeError(f"opendart {api} status {status}: {payload.get('message', '')}")
    types = dict(_SPECS[api][1])
    rows: dict[tuple[str, ...], dict[str, str]] = {}
    for item in payload.get("list") or []:
        row: dict[str, str] = {}
        for col in _columns(api):
            if col not in item:
                raise StakeError(f"{api}: response row misses {col}")
            raw = str(item[col])
            row[col] = _number(raw, api, col) if types.get(col) == "numeric" else raw
        rows.setdefault(tuple(row.values()), row)
    return list(rows.values())


def _lit(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def stake_script(items: Sequence[tuple[str, str, str, Sequence[Mapping[str, str]]]]) -> str:
    """items: (api, corp_code, status, rows) → one transaction."""
    parts = ["BEGIN;"]
    for api, corp_code, _status, rows in items:
        table = _SPECS[api][0]
        parts.append(f"DELETE FROM dart.{table} WHERE corp_code = {_lit(corp_code)};")
        if rows:
            cols = _columns(api)
            buf = io.StringIO()
            writer = csv.writer(buf, quoting=csv.QUOTE_ALL, lineterminator="\n")
            for row in rows:
                writer.writerow([row[c] for c in cols])
            parts.append(
                f"COPY dart.{table} ({', '.join(cols)}) FROM STDIN "
                f"WITH (FORMAT csv, FORCE_NULL ({', '.join(_null_columns(api))}));"
            )
            parts.append(f"{buf.getvalue()}\\.")
    values = ", ".join(f"({_lit(c)}, {_lit(a)}, {_lit(s)}, now())" for a, c, s, _ in items)
    parts.append(
        f"INSERT INTO dart.stake_fetch (corp_code, api, status, fetched_at) VALUES {values} "
        "ON CONFLICT (corp_code, api) DO UPDATE SET status = EXCLUDED.status, fetched_at = EXCLUDED.fetched_at;"
    )
    parts.append("COMMIT;")
    return "\n".join(parts) + "\n"


def pending_pairs(
    corp_codes: Sequence[str],
    fetched: set[tuple[str, str]],
    apis: Sequence[str],
    daily_limit: int,
) -> list[tuple[str, str]]:
    pairs = [(c, a) for c in corp_codes for a in apis if (c, a) not in fetched]
    return pairs[:daily_limit]


def load_stake(
    *,
    pending: Sequence[tuple[str, str]],
    secret: str,
    getter: HttpJsonGetter,
    dump_dir: Path,
    apply: Callable[[str], None],
    gap_sec: float = 0.0,
    batch_size: int = 25,
) -> tuple[int, bool]:
    """Returns (processed pairs, stopped_by_quota)."""
    batch: list[tuple[str, str, str, list[dict[str, str]]]] = []
    done = 0

    def flush() -> None:
        if batch:
            apply(stake_script(batch))
            batch.clear()

    try:
        for corp_code, api in pending:
            path = dump_dir / api / f"{corp_code}.json"
            fresh = not path.exists()
            if fresh:
                payload = dict(
                    getter.get_json(
                        f"{OPENDART_BASE}/{api}.json",
                        {"crtfc_key": secret, "corp_code": corp_code},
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
            batch.append((api, corp_code, str(payload["status"]), rows))
            done += 1
            if len(batch) >= batch_size:
                flush()
    except StakeQuotaError:
        flush()
        return done, True
    except BaseException:
        flush()
        raise
    flush()
    return done, False


def main(argv: Sequence[str] | None = None) -> int:
    from pipeline.opendart import pg

    parser = argparse.ArgumentParser(description="Load Open DART 지분공시 into dart.major_stock / exec_stock")
    parser.add_argument("--apis", default="majorstock,elestock")
    parser.add_argument("--sources", type=Path, default=DEFAULT_SOURCES)
    parser.add_argument("--dump-dir", type=Path, default=DEFAULT_DUMP_DIR)
    parser.add_argument("--daily-limit", type=int, default=DEFAULT_DAILY_LIMIT)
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

    apply_fn(stake_schema_sql())
    corps = query_fn("SELECT corp_code FROM dart.corp_master WHERE stock_code <> '' ORDER BY corp_code;")
    fetched: set[tuple[str, str]] = set()
    for line in query_fn("SELECT corp_code || '|' || api FROM dart.stake_fetch;"):
        corp_code, _, api = line.partition("|")
        fetched.add((corp_code, api))
    pending = pending_pairs(corps, fetched, apis, args.daily_limit)
    print(f"companies={len(corps)} pending={len(pending)}", flush=True)
    done, quota = load_stake(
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
