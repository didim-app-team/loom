"""Open DART list.json → dart.filings. ZIP은 받지 않는다.

Plan: tenants/dart/stores/puppy/docs/filings.md
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from pipeline.fetch_source import HttpJsonGetter
from pipeline.opendart.documents import fetch_filing_list
from pipeline.opendart.fetch import UrllibJsonGetter
from pipeline.paths import tenant_store_path

DEFAULT_SOURCES = Path(tenant_store_path("dart", "puppy", "sources.yaml"))
DEFAULT_DUMP_DIR = Path("data/opendart/raw/filings")
DEFAULT_LOOKBACK_DAYS = 7

_COLS = (
    "rcept_no",
    "corp_code",
    "corp_name",
    "stock_code",
    "corp_cls",
    "report_nm",
    "flr_nm",
    "rcept_dt",
    "rm",
)


class FilingsError(ValueError):
    pass


def filings_schema_sql() -> str:
    return """CREATE SCHEMA IF NOT EXISTS dart;
CREATE TABLE IF NOT EXISTS dart.filings (
  rcept_no text NOT NULL,
  corp_code text NOT NULL,
  corp_name text NOT NULL,
  stock_code text NOT NULL,
  corp_cls text NOT NULL,
  report_nm text NOT NULL,
  flr_nm text NOT NULL,
  rcept_dt date,
  rm text NOT NULL,
  PRIMARY KEY (rcept_no)
);
CREATE INDEX IF NOT EXISTS filings_corp_idx ON dart.filings (corp_code);
CREATE INDEX IF NOT EXISTS filings_rcept_dt_idx ON dart.filings (rcept_dt);
"""


def _ymd_to_iso(raw: str) -> str:
    v = raw.strip()
    if len(v) == 8 and v.isdigit():
        return f"{v[0:4]}-{v[4:6]}-{v[6:8]}"
    return v


def normalize_filing_row(item: Mapping[str, Any]) -> dict[str, str]:
    rcept_no = str(item.get("rcept_no") or "")
    corp_code = str(item.get("corp_code") or "")
    if not rcept_no or not corp_code:
        raise FilingsError(f"list row misses rcept_no/corp_code: {item!r}")
    return {
        "rcept_no": rcept_no,
        "corp_code": corp_code,
        "corp_name": str(item.get("corp_name") or ""),
        "stock_code": str(item.get("stock_code") or ""),
        "corp_cls": str(item.get("corp_cls") or ""),
        "report_nm": str(item.get("report_nm") or ""),
        "flr_nm": str(item.get("flr_nm") or ""),
        "rcept_dt": _ymd_to_iso(str(item.get("rcept_dt") or "")),
        "rm": str(item.get("rm") or ""),
    }


def _lit(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def filings_upsert_sql(rows: Sequence[Mapping[str, str]]) -> str:
    if not rows:
        return "SELECT 1;\n"
    values = []
    for row in rows:
        cells = []
        for col in _COLS:
            if col == "rcept_dt":
                cells.append("NULL" if not row[col] else _lit(row[col]))
            else:
                cells.append(_lit(row[col]))
        values.append("(" + ", ".join(cells) + ")")
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in _COLS if c != "rcept_no")
    return (
        f"INSERT INTO dart.filings ({', '.join(_COLS)}) VALUES\n"
        + ",\n".join(values)
        + f"\nON CONFLICT (rcept_no) DO UPDATE SET {updates};\n"
    )


def default_window(*, today: date | None = None, days: int = DEFAULT_LOOKBACK_DAYS) -> tuple[str, str]:
    end = today or date.today()
    start = end - timedelta(days=max(days, 1) - 1)
    return start.strftime("%Y%m%d"), end.strftime("%Y%m%d")


def load_filings(
    *,
    secret: str,
    getter: HttpJsonGetter,
    dump_dir: Path,
    bgn_de: str,
    end_de: str,
    apply: Callable[[str], None],
    gap_sec: float = 0.0,
) -> int:
    raw = fetch_filing_list(
        getter,
        secret=secret,
        bgn_de=bgn_de,
        end_de=end_de,
        corp_cls=[""],
        pblntf_detail_ty=[""],
        dump_dir=dump_dir,
        gap_sec=gap_sec,
    )
    rows = [normalize_filing_row(item) for item in raw]
    apply(filings_schema_sql())
    apply(filings_upsert_sql(rows))
    return len(rows)


def main(argv: Sequence[str] | None = None) -> int:
    from pipeline.opendart import pg

    parser = argparse.ArgumentParser(description="Load Open DART list.json into dart.filings")
    parser.add_argument("--sources", type=Path, default=DEFAULT_SOURCES)
    parser.add_argument("--dump-dir", type=Path, default=DEFAULT_DUMP_DIR)
    parser.add_argument("--bgn-de", default="")
    parser.add_argument("--end-de", default="")
    parser.add_argument("--lookback-days", type=int, default=DEFAULT_LOOKBACK_DAYS)
    parser.add_argument("--apply-kubectl", action="store_true")
    pg.add_stage1_pg_args(parser)
    args = parser.parse_args(argv)
    executors = pg.resolve_pg_executors(
        apply_kubectl=args.apply_kubectl, apply=args.apply, dsn=args.dsn
    )
    if executors is None:
        parser.error("--apply-kubectl, --apply, or --dsn is required")
    apply_fn, _query_fn = executors
    bgn, end = default_window(days=args.lookback_days)
    if args.bgn_de:
        bgn = args.bgn_de
    if args.end_de:
        end = args.end_de
    n = load_filings(
        secret=pg._profile_secret(args.sources),
        getter=UrllibJsonGetter(),
        dump_dir=args.dump_dir,
        bgn_de=bgn,
        end_de=end,
        apply=apply_fn,
        gap_sec=0.1,
    )
    print(f"filings={n} bgn_de={bgn} end_de={end}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
