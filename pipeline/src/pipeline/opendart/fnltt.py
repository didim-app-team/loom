"""Open DART 재무정보 일괄다운로드 ZIP/TXT → schema dart fs_* tables.

Plan: tenants/dart/stores/puppy/docs/fnltt-bulk.md
"""

from __future__ import annotations

import argparse
import csv
import http.cookiejar
import io
import re
import time
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence

from pipeline.opendart.fetch import with_backoff
from pipeline.paths import tenant_store_path

MAIN_URL = "https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/main.do"
LIST_URL = "https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/list.do"
ZIP_URL = "https://opendart.fss.or.kr/cmm/downloadFnlttZip.do?fl_nm="
# The site answers non-browser user agents with an HTTP 200 HTML error page.
BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
DEFAULT_DUMP_DIR = Path("data/opendart/raw/fnltt")
DEFAULT_ALIAS_CSV = Path(tenant_store_path("dart", "puppy", "fnltt-corp-alias.csv"))

REPRT_CODES = {"FQ": "11013", "HY": "11012", "TQ": "11014", "FY": "11011"}
TABLES = {"BS": "fs_bs", "PL": "fs_is", "CF": "fs_cf", "CE": "fs_sce"}
COMMON_COLUMNS = (
    "bsns_year",
    "reprt_code",
    "fs_div",
    "stock_code",
    "corp_name",
    "stmt_kind",
    "account_id",
    "account_nm",
    "settle_dt",
    "currency",
    "corp_code",
    "generated_on",
    "source_file",
)
AMOUNT_COLUMNS = {
    "fs_bs": ("amt_thstrm", "amt_frmtrm", "amt_bfefrmtrm"),
    "fs_is": (
        "amt_thstrm_3m",
        "amt_thstrm",
        "amt_frmtrm_3m",
        "amt_frmtrm_acc",
        "amt_frmtrm",
        "amt_bfefrmtrm",
    ),
    "fs_cf": ("amt_thstrm", "amt_frmtrm_acc", "amt_frmtrm", "amt_bfefrmtrm"),
    "fs_sce": ("component_id", "component_nm", "amount_col", "amount"),
}
TEXT_AMOUNT_COLUMNS = {"component_id", "component_nm", "amount_col"}
LINE_COLUMNS = ("line_no", "line_id")
# 집계 view 속성 → account_id. 근거: tenants/dart/stores/puppy/docs/fnltt-bulk.md「집계 view」
SUMMARY_ACCOUNTS: dict[str, dict[str, str]] = {
    "fs_bs": {
        "current_assets": "ifrs-full_CurrentAssets",
        "noncurrent_assets": "ifrs-full_NoncurrentAssets",
        "total_assets": "ifrs-full_Assets",
        "current_liabilities": "ifrs-full_CurrentLiabilities",
        "noncurrent_liabilities": "ifrs-full_NoncurrentLiabilities",
        "total_liabilities": "ifrs-full_Liabilities",
        "issued_capital": "ifrs-full_IssuedCapital",
        "retained_earnings": "ifrs-full_RetainedEarnings",
        "total_equity": "ifrs-full_Equity",
        "cash_and_equivalents": "ifrs-full_CashAndCashEquivalents",
        "ppe": "ifrs-full_PropertyPlantAndEquipment",
        "inventories": "ifrs-full_Inventories",
        "equity_owners_of_parent": "ifrs-full_EquityAttributableToOwnersOfParent",
    },
    "fs_is": {
        "revenue": "ifrs-full_Revenue",
        "operating_income": "dart_OperatingIncomeLoss",
        "profit_before_tax": "ifrs-full_ProfitLossBeforeTax",
        "net_income": "ifrs-full_ProfitLoss",
        "cost_of_sales": "ifrs-full_CostOfSales",
        "gross_profit": "ifrs-full_GrossProfit",
        "sga": "dart_TotalSellingGeneralAdministrativeExpenses",
        "income_tax": "ifrs-full_IncomeTaxExpenseContinuingOperations",
        "comprehensive_income": "ifrs-full_ComprehensiveIncome",
        "basic_eps": "ifrs-full_BasicEarningsLossPerShare",
        "net_income_owners_of_parent": "ifrs-full_ProfitLossAttributableToOwnersOfParent",
        "finance_costs": "ifrs-full_FinanceCosts",
    },
    "fs_cf": {
        "operating_cf": "ifrs-full_CashFlowsFromUsedInOperatingActivities",
        "investing_cf": "ifrs-full_CashFlowsFromUsedInInvestingActivities",
        "financing_cf": "ifrs-full_CashFlowsFromUsedInFinancingActivities",
        "cash_begin": "dart_CashAndCashEquivalentsAtBeginningOfPeriodCf",
        "cash_end": "dart_CashAndCashEquivalentsAtEndOfPeriodCf",
        "capex": "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
        "dividends_paid": "ifrs-full_DividendsPaidClassifiedAsFinancingActivities",
    },
}

_LINK_RE = re.compile(
    r"download_ext002\(\s*'(\d{4})'\s*,\s*'(\w+)'\s*,\s*'(\w+)'\s*,\s*'([^']+)'\s*\)"
)
_TS_RE = re.compile(r"_(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})\.zip$")
_NUMBER_RE = re.compile(r"-?\d+(\.\d+)?")
_STOCK_RE = re.compile(r"\[[^\]\t]*\]")


class FnlttError(ValueError):
    pass


@dataclass(frozen=True)
class FnlttLink:
    bsns_year: str
    docu_cd: str
    role_cd: str
    fl_nm: str

    @property
    def reprt_code(self) -> str:
        return REPRT_CODES[self.docu_cd]

    @property
    def table(self) -> str:
        return TABLES[self.role_cd]

    @property
    def generated_on(self) -> str:
        m = _TS_RE.search(self.fl_nm)
        if not m:
            raise FnlttError(f"no timestamp in {self.fl_nm}")
        y, mo, d, h, mi, s = m.groups()
        return f"{y}-{mo}-{d} {h}:{mi}:{s}"


def parse_list_html(html: str) -> list[FnlttLink]:
    return [FnlttLink(*m.groups()) for m in _LINK_RE.finditer(html)]


def zip_members(body: bytes) -> list[tuple[str, str]]:
    if not body.startswith(b"PK"):
        raise FnlttError("download is not a ZIP (site returned an error page)")
    out: list[tuple[str, str]] = []
    with zipfile.ZipFile(io.BytesIO(body)) as zf:
        for info in zf.infolist():
            name = info.filename
            if not info.flag_bits & 0x800:
                name = name.encode("cp437").decode("cp949")
            out.append((name, zf.read(info).decode("cp949")))
    return out


def amount_column(table: str, header: str) -> str | None:
    h = header.strip()
    if not h:
        return None
    if h.startswith("전전기"):
        col = "amt_bfefrmtrm"
    elif h.startswith("당기"):
        col = "amt_thstrm_3m" if "3개월" in h else "amt_thstrm"
    elif h.startswith("전기"):
        if "3개월" in h:
            col = "amt_frmtrm_3m"
        elif h == "전기" or h.endswith("말"):
            col = "amt_frmtrm"
        else:
            col = "amt_frmtrm_acc"
    else:
        raise FnlttError(f"unknown amount header {header!r}")
    if col not in AMOUNT_COLUMNS[table]:
        raise FnlttError(f"amount header {header!r} does not fit dart.{table}")
    return col


def _amount(raw: str, source: str) -> str:
    v = raw.strip().replace(",", "")
    if v and not _NUMBER_RE.fullmatch(v):
        raise FnlttError(f"{source}: non-numeric amount {raw!r}")
    return v


def _stock_code(raw: str) -> str:
    code = raw.strip().strip("[]")
    return "" if code == "null" else code


def rows_from_txt(
    link: FnlttLink, name: str, text: str, corp_codes: Mapping[str, str]
) -> list[dict[str, str]]:
    lines = text.splitlines()
    header = lines[0].split("\t")
    table = link.table
    fs_div = "CFS" if "_연결_" in name else "OFS"
    heads = header[12:]
    matrix = table == "fs_sce" and not any(h.strip() for h in heads)
    if table == "fs_sce":
        slots = [h.strip() or None for h in heads]
    else:
        slots = [amount_column(table, h) for h in heads]
    used = [s for s in slots if s]
    if len(used) != len(set(used)):
        raise FnlttError(f"{name}: duplicate amount headers {heads}")

    rows: dict[tuple[str, ...], dict[str, str]] = {}

    def add(row: dict[str, str]) -> None:
        rows.setdefault(tuple(row.values()), row)

    header_block: list[list[str]] = []
    components: list[tuple[str, str]] | None = None
    for line in _records(lines[1:]):
        c = line.split("\t")
        if len(c) < 12:
            continue
        stock = _stock_code(c[1])
        base = {
            "bsns_year": link.bsns_year,
            "reprt_code": link.reprt_code,
            "fs_div": fs_div,
            "stock_code": stock,
            "corp_name": c[2].strip(),
            "stmt_kind": c[0].strip(),
            "account_id": c[10].strip(),
            "account_nm": c[11].strip(),
            "settle_dt": c[7].strip(),
            "currency": c[9].strip(),
            "corp_code": corp_codes.get(stock, "") if stock else "",
            "generated_on": link.generated_on,
            "source_file": name,
        }
        cells = c[12:]
        if matrix:
            if not base["account_id"] and not base["account_nm"]:
                if components is not None or not header_block:
                    header_block, components = [], None
                header_block.append(cells)
                continue
            if components is None:
                if not header_block or len(header_block) % 2:
                    raise FnlttError(f"{name}: bad component header block before {base['account_id']}")
                components = _components(header_block)
                header_block = []
            for j, raw in enumerate(cells):
                amt = _amount(raw, name)
                if not amt:
                    continue
                if j >= len(components) or not components[j][0]:
                    raise FnlttError(f"{name}: amount without component at column {j}")
                add({**base, "component_id": components[j][0], "component_nm": components[j][1], "amount_col": "", "amount": amt})
            continue
        amounts = {col: "" for col in AMOUNT_COLUMNS[table]}
        for j, raw in enumerate(cells):
            amt = _amount(raw, name)
            slot = slots[j] if j < len(slots) else None
            if slot is None:
                if amt:
                    raise FnlttError(f"{name}: value under blank header at column {j}")
                continue
            if table == "fs_sce":
                if amt:
                    add({**base, "component_id": "", "component_nm": "", "amount_col": slot, "amount": amt})
            else:
                amounts[slot] = amt
        if table != "fs_sce" and any(amounts.values()):
            add({**base, **amounts})
    return [
        {**row, "line_no": str(n), "line_id": f"{name}:{n}"}
        for n, row in enumerate(rows.values(), 1)
    ]


def _records(lines: Sequence[str]) -> list[str]:
    """Rejoin records whose cells contain a newline; every record has 종목코드 like `[060310]`."""
    out: list[str] = []
    for line in lines:
        parts = line.split("\t", 2)
        if out and (len(parts) < 2 or not _STOCK_RE.fullmatch(parts[1].strip())):
            out[-1] += " " + line
        else:
            out.append(line)
    return out


def _components(block: list[list[str]]) -> list[tuple[str, str]]:
    half = len(block) // 2
    width = max(len(r) for r in block)

    def deepest(rows: list[list[str]], j: int) -> str:
        for r in reversed(rows):
            if j < len(r) and r[j].strip():
                return r[j].strip()
        return ""

    return [(deepest(block[:half], j), deepest(block[half:], j)) for j in range(width)]


def _columns(table: str) -> tuple[str, ...]:
    return COMMON_COLUMNS + AMOUNT_COLUMNS[table] + LINE_COLUMNS


def _null_columns(table: str) -> list[str]:
    return ["settle_dt", "generated_on"] + [c for c in AMOUNT_COLUMNS[table] if c not in TEXT_AMOUNT_COLUMNS]


def fnltt_schema_sql() -> str:
    types = {"settle_dt": "date", "generated_on": "timestamp NOT NULL"}
    parts = ["CREATE SCHEMA IF NOT EXISTS dart;"]
    for table in AMOUNT_COLUMNS:
        cols = []
        for col in COMMON_COLUMNS + AMOUNT_COLUMNS[table]:
            if col in types:
                cols.append(f"  {col} {types[col]}")
            elif col in COMMON_COLUMNS or col in TEXT_AMOUNT_COLUMNS:
                cols.append(f"  {col} text NOT NULL")
            else:
                cols.append(f"  {col} numeric")
        parts.append(f"CREATE TABLE IF NOT EXISTS dart.{table} (\n" + ",\n".join(cols) + "\n);")
        parts.append(
            f"CREATE INDEX IF NOT EXISTS {table}_slice_idx ON dart.{table} (bsns_year, reprt_code, generated_on);"
        )
        parts.append(f"CREATE INDEX IF NOT EXISTS {table}_stock_idx ON dart.{table} (stock_code);")
        parts.append(f"CREATE INDEX IF NOT EXISTS {table}_corp_idx ON dart.{table} (corp_code);")
        parts.append(
            f"ALTER TABLE dart.{table} ADD COLUMN IF NOT EXISTS line_no integer, "
            "ADD COLUMN IF NOT EXISTS line_id text;"
        )
        parts.append(f"CREATE UNIQUE INDEX IF NOT EXISTS {table}_line_idx ON dart.{table} (line_id);")
    return "\n".join(parts) + "\n"


def slice_script(link: FnlttLink, rows: Sequence[Mapping[str, str]]) -> str:
    table = link.table
    cols = _columns(table)
    buf = io.StringIO()
    writer = csv.writer(buf, quoting=csv.QUOTE_ALL, lineterminator="\n")
    for row in rows:
        writer.writerow([row[c] for c in cols])
    return (
        "BEGIN;\n"
        f"DELETE FROM dart.{table} WHERE bsns_year = '{link.bsns_year}' AND reprt_code = '{link.reprt_code}';\n"
        f"COPY dart.{table} ({', '.join(cols)}) FROM STDIN WITH (FORMAT csv, FORCE_NULL ({', '.join(_null_columns(table))}));\n"
        f"{buf.getvalue()}\\.\n"
        "COMMIT;\n"
    )


def corp_code_fill_sql() -> str:
    """Fill unlisted rows' corp_code from company extension element ids `entity{corp_code}_…`."""
    prefix = "'^entity([0-9]{8})_'"
    sources = [(t, "account_id") for t in AMOUNT_COLUMNS] + [("fs_sce", "component_id")]
    union = "\n  UNION ALL\n".join(
        f"  SELECT bsns_year, reprt_code, corp_name, substring({col} from {prefix}) AS corp_code "
        f"FROM dart.{table} WHERE stock_code = '' AND {col} ~ {prefix}"
        for table, col in sources
    )
    parts = [
        "BEGIN;",
        "CREATE TEMP TABLE fs_entity ON COMMIT DROP AS\n"
        "SELECT s.bsns_year, s.reprt_code, s.corp_name, min(s.corp_code) AS corp_code FROM (\n"
        f"{union}\n) s JOIN dart.corp_master m ON m.corp_code = s.corp_code\n"
        "GROUP BY s.bsns_year, s.reprt_code, s.corp_name HAVING count(DISTINCT s.corp_code) = 1;",
        "CREATE TEMP TABLE fs_entity_name ON COMMIT DROP AS\n"
        "SELECT corp_name, min(corp_code) AS corp_code FROM fs_entity GROUP BY corp_name "
        "HAVING count(DISTINCT corp_code) = 1;",
    ]
    for table in AMOUNT_COLUMNS:
        parts.append(
            f"UPDATE dart.{table} f SET corp_code = e.corp_code FROM fs_entity e "
            "WHERE f.stock_code = '' AND f.corp_code = '' AND f.bsns_year = e.bsns_year "
            "AND f.reprt_code = e.reprt_code AND f.corp_name = e.corp_name;"
        )
        parts.append(
            f"UPDATE dart.{table} f SET corp_code = e.corp_code FROM fs_entity_name e "
            "WHERE f.stock_code = '' AND f.corp_code = '' AND f.corp_name = e.corp_name;"
        )
    parts.append("COMMIT;")
    return "\n".join(parts) + "\n"


def line_id_backfill_sql() -> str:
    """Number rows loaded before line_no/line_id existed; new loads get them while parsing."""
    parts = []
    for table in AMOUNT_COLUMNS:
        parts.append(
            f"UPDATE dart.{table} f SET line_no = s.rn, line_id = f.source_file || ':' || s.rn FROM (\n"
            "  SELECT ctid, row_number() OVER (PARTITION BY source_file ORDER BY ctid) AS rn "
            f"FROM dart.{table} WHERE line_id IS NULL\n"
            ") s WHERE f.ctid = s.ctid;"
        )
    return "\n".join(parts) + "\n"


def summary_views_sql(rebuild: bool = False) -> str:
    parts = []
    for table, accounts in SUMMARY_ACCOUNTS.items():
        picks = ",\n".join(
            f"  (array_agg(amt_thstrm::float8 ORDER BY source_file, line_no) "
            f"FILTER (WHERE account_id = '{account}'))[1] AS {prop}"
            for prop, account in accounts.items()
        )
        if rebuild:
            parts.append(f"DROP MATERIALIZED VIEW IF EXISTS dart.{table}_summary;")
        parts.append(
            f"CREATE MATERIALIZED VIEW IF NOT EXISTS dart.{table}_summary AS\n"
            "SELECT corp_code || '|' || bsns_year || '|' || reprt_code || '|' || fs_div AS ext_id,\n"
            "  corp_code, bsns_year, reprt_code, fs_div, min(currency) AS currency, max(settle_dt)::text AS settle_dt,\n"
            f"{picks}\n"
            f"FROM dart.{table} WHERE corp_code <> ''\n"
            "GROUP BY corp_code, bsns_year, reprt_code, fs_div;"
        )
        parts.append(
            f"CREATE UNIQUE INDEX IF NOT EXISTS {table}_summary_ext_idx ON dart.{table}_summary (ext_id);"
        )
        parts.append(f"CREATE INDEX IF NOT EXISTS {table}_summary_corp_idx ON dart.{table}_summary (corp_code);")
    return "\n".join(parts) + "\n"


def line_views_sql() -> str:
    """재무 1행 view. 금액은 double precision (PuppyGraph는 정밀도 없는 numeric을 String으로 읽는다)."""
    return "".join(
        f"CREATE OR REPLACE VIEW dart.{table}_line AS SELECT line_id AS ext_id, corp_code, bsns_year, "
        "reprt_code, fs_div, account_id, account_nm, amt_thstrm::float8 AS amount "
        f"FROM dart.{table} WHERE corp_code <> '';\n"
        for table in SUMMARY_ACCOUNTS
    )


def refresh_summary_sql() -> str:
    return "".join(f"REFRESH MATERIALIZED VIEW CONCURRENTLY dart.{t}_summary;\n" for t in SUMMARY_ACCOUNTS)


def load_corp_aliases(path: Path | str) -> dict[str, str]:
    aliases: dict[str, str] = {}
    with open(path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            name, code = row["corp_name"].strip(), row["corp_code"].strip()
            if not re.fullmatch(r"\d{8}", code):
                raise FnlttError(f"{path}: bad corp_code {code!r} for {name}")
            if name in aliases:
                raise FnlttError(f"{path}: duplicate corp_name {name}")
            aliases[name] = code
    return aliases


def alias_fill_sql(aliases: Mapping[str, str]) -> str:
    if not aliases:
        return ""
    values = ", ".join(
        f"('{n.replace(chr(39), chr(39) * 2)}', '{c}')" for n, c in sorted(aliases.items())
    )
    parts = ["BEGIN;"]
    for table in AMOUNT_COLUMNS:
        parts.append(
            f"UPDATE dart.{table} f SET corp_code = a.corp_code FROM (VALUES {values}) AS a(corp_name, corp_code) "
            "WHERE f.stock_code = '' AND f.corp_code = '' AND f.corp_name = a.corp_name;"
        )
    parts.append("COMMIT;")
    return "\n".join(parts) + "\n"


class FnlttSession:
    def __init__(self, timeout: float = 300.0, *, sleep: Callable[[float], None] = time.sleep) -> None:
        self._timeout = timeout
        self._sleep = sleep
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    def _get(self, url: str) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, "Referer": MAIN_URL})

        def read() -> bytes:
            with self._opener.open(req, timeout=self._timeout) as resp:
                return resp.read()

        return with_backoff(read, sleep=self._sleep)

    def list_links(self) -> list[FnlttLink]:
        self._get(MAIN_URL)
        return parse_list_html(self._get(LIST_URL).decode("utf-8", errors="replace"))

    def download(self, fl_nm: str) -> bytes:
        return self._get(ZIP_URL + urllib.parse.quote(fl_nm))


def zip_body(session: FnlttSession, link: FnlttLink, dump_dir: Path) -> bytes:
    path = dump_dir / link.bsns_year / link.docu_cd / link.role_cd / link.fl_nm
    if path.exists():
        return path.read_bytes()
    body = session.download(link.fl_nm)
    if not body.startswith(b"PK"):
        raise FnlttError(f"{link.fl_nm}: download is not a ZIP (site returned an error page)")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return body


def rows_from_zip(link: FnlttLink, body: bytes, corp_codes: Mapping[str, str]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for name, text in zip_members(body):
        if name.endswith(".txt"):
            rows.extend(rows_from_txt(link, name, text, corp_codes))
    return rows


def loaded_slices(query: Callable[[str], list[str]]) -> set[str]:
    done: set[str] = set()
    for table in AMOUNT_COLUMNS:
        done.update(
            query(
                f"SELECT DISTINCT '{table}|' || bsns_year || '|' || reprt_code || '|' "
                f"|| to_char(generated_on, 'YYYY-MM-DD HH24:MI:SS') FROM dart.{table}"
            )
        )
    return done


def _slice_key(link: FnlttLink) -> str:
    return f"{link.table}|{link.bsns_year}|{link.reprt_code}|{link.generated_on}"


def _years(spec: str) -> set[str]:
    lo, _, hi = spec.partition("-")
    return {str(y) for y in range(int(lo), int(hi or lo) + 1)}


def main(argv: Sequence[str] | None = None) -> int:
    from pipeline.opendart import pg

    parser = argparse.ArgumentParser(description="Load Open DART 재무정보 일괄다운로드 into dart.fs_*")
    parser.add_argument("--years", default="2015-2026")
    parser.add_argument("--roles", default="BS,PL,CF,CE")
    parser.add_argument("--dump-dir", type=Path, default=DEFAULT_DUMP_DIR)
    parser.add_argument("--corp-alias", type=Path, default=DEFAULT_ALIAS_CSV)
    parser.add_argument("--apply-kubectl", action="store_true")
    parser.add_argument("--views-only", action="store_true", help="line_id 채움 + 집계 view만 (다운로드 없음)")
    pg.add_stage1_pg_args(parser)
    args = parser.parse_args(argv)
    executors = pg.resolve_pg_executors(
        apply_kubectl=args.apply_kubectl, apply=args.apply, dsn=args.dsn
    )

    if args.views_only:
        if executors is not None:
            apply_fn, _ = executors
            apply_fn(fnltt_schema_sql())
            apply_fn(line_id_backfill_sql())
            apply_fn(summary_views_sql(rebuild=True))
            apply_fn(line_views_sql())
            print("line_id filled; summary views rebuilt; line views created", flush=True)
        else:
            print(line_id_backfill_sql() + summary_views_sql(rebuild=True) + line_views_sql(), end="")
        return 0

    years, roles = _years(args.years), set(args.roles.split(","))
    session = FnlttSession()
    links = [l for l in session.list_links() if l.bsns_year in years and l.role_cd in roles]
    corp_codes: dict[str, str] = {}
    done: set[str] = set()
    if executors is not None:
        apply_fn, query_fn = executors
        apply_fn(fnltt_schema_sql())
        for line in query_fn(
            "SELECT stock_code || '|' || corp_code FROM dart.corp_master WHERE stock_code <> ''"
        ):
            stock, _, corp = line.partition("|")
            corp_codes[stock] = corp
        done = loaded_slices(query_fn)
    print(f"links={len(links)} loaded={len(done)}", flush=True)
    for link in links:
        if _slice_key(link) in done:
            print(f"skip {link.fl_nm}", flush=True)
            continue
        rows = rows_from_zip(link, zip_body(session, link, args.dump_dir), corp_codes)
        if executors is not None:
            apply_fn(slice_script(link, rows))
        print(f"{link.fl_nm} dart.{link.table} rows={len(rows)}", flush=True)
    if executors is not None:
        apply_fn(corp_code_fill_sql())
        print("corp_code filled from entity prefixes", flush=True)
        if args.corp_alias.exists():
            aliases = load_corp_aliases(args.corp_alias)
            apply_fn(alias_fill_sql(aliases))
            print(f"corp_code filled from {len(aliases)} aliases", flush=True)
        apply_fn(line_id_backfill_sql())
        apply_fn(summary_views_sql())
        apply_fn(line_views_sql())
        apply_fn(refresh_summary_sql())
        print("summary views refreshed", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
