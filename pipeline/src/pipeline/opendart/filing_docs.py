"""Open DART document.xml ZIP → dart.filing_zip · filing_document · filing_section · filing_table · filing_cell.

Plan: tenants/dart/stores/puppy/docs/zip-filings.md
"""

from __future__ import annotations

import argparse
import html
import json
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from pipeline.opendart.documents import (
    UrllibBytesGetter,
    document_text_from_zip,
    document_xml_from_zip,
)
from pipeline.opendart.doc_mapping import parse_filing, parse_html_filing
from pipeline.paths import tenant_store_path

DEFAULT_SOURCES = Path(tenant_store_path("dart", "puppy", "sources.yaml"))
DEFAULT_DUMP_DIR = Path("data/opendart/raw/documents")
DEFAULT_DAILY_LIMIT = 3000
REQUEST_GAP_SEC = 0.1

_SPACE = re.compile(r"\s+")
_TAG = re.compile(r"<[^>]+>")
_CELL_TAGS = {"TD", "TH", "TE", "TU"}
_SECTION_TAG = re.compile(r"^SECTION(?:-\d+)?$", re.IGNORECASE)


class FilingDocsError(ValueError):
    pass


def filing_docs_schema_sql() -> str:
    return """CREATE SCHEMA IF NOT EXISTS dart;
DROP TABLE IF EXISTS dart.filing_fact;
CREATE TABLE IF NOT EXISTS dart.filing_zip (
  rcept_no text NOT NULL,
  zip_path text NOT NULL,
  byte_size integer NOT NULL,
  fetched_at timestamptz NOT NULL,
  PRIMARY KEY (rcept_no)
);
CREATE TABLE IF NOT EXISTS dart.filing_document (
  rcept_no text NOT NULL,
  acode text NOT NULL,
  form_name text NOT NULL,
  corp_code text NOT NULL,
  body_text text NOT NULL,
  parse_status text NOT NULL,
  parsed_at timestamptz NOT NULL,
  PRIMARY KEY (rcept_no)
);
CREATE TABLE IF NOT EXISTS dart.filing_section (
  rcept_no text NOT NULL,
  section_no integer NOT NULL,
  section_title text NOT NULL,
  section_text text NOT NULL,
  PRIMARY KEY (rcept_no, section_no)
);
CREATE TABLE IF NOT EXISTS dart.filing_table (
  rcept_no text NOT NULL,
  table_no integer NOT NULL,
  section_no integer NOT NULL,
  title text NOT NULL,
  PRIMARY KEY (rcept_no, table_no)
);
CREATE TABLE IF NOT EXISTS dart.filing_cell (
  rcept_no text NOT NULL,
  table_no integer NOT NULL,
  row_no integer NOT NULL,
  col_no integer NOT NULL,
  text text NOT NULL,
  acode text NOT NULL,
  aunit text NOT NULL,
  aunit_value text NOT NULL,
  rowspan integer NOT NULL,
  colspan integer NOT NULL,
  header boolean NOT NULL,
  PRIMARY KEY (rcept_no, table_no, row_no, col_no)
);
CREATE INDEX IF NOT EXISTS filing_cell_acode_idx ON dart.filing_cell (acode);
"""


def pending_rcept_nos(
    rcept_nos: Sequence[str],
    done: set[str],
    daily_limit: int,
) -> list[str]:
    return [r for r in rcept_nos if r not in done][:daily_limit]


def _clean(text: str) -> str:
    return _SPACE.sub(" ", text or "").strip()


def _cell_text(el: ET.Element) -> str:
    return _clean("".join(el.itertext()))


def _sections_from_root(root: ET.Element) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    current_title: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        if current_title is None and not buffer:
            return
        text = _clean(" ".join(buffer))
        if text or current_title:
            sections.append(
                {
                    "section_no": len(sections) + 1,
                    "section_title": current_title or "(제목없음)",
                    "section_text": text,
                }
            )

    for el in root.iter():
        if el.attrib.get("ATOC") == "Y":
            flush()
            current_title = _clean("".join(el.itertext()))
            buffer = []
            continue
        if el.text and el.text.strip():
            buffer.append(el.text.strip())
        if el.tail and el.tail.strip():
            buffer.append(el.tail.strip())
    flush()
    if not sections:
        text = _clean("".join(root.itertext()))
        if text:
            sections.append(
                {"section_no": 1, "section_title": "본문", "section_text": text}
            )
    return sections


def _parent_map(root: ET.Element) -> dict[ET.Element, ET.Element]:
    return {child: parent for parent in root.iter() for child in parent}


def _section_index(root: ET.Element) -> dict[ET.Element, int]:
    out: dict[ET.Element, int] = {}
    n = 0
    for el in root.iter():
        if _SECTION_TAG.match(el.tag or ""):
            n += 1
            out[el] = n
    return out


def _section_no(el: ET.Element, parent: Mapping[ET.Element, ET.Element], sections: Mapping[ET.Element, int]) -> int:
    cur: ET.Element | None = el
    while cur is not None:
        if cur in sections:
            return sections[cur]
        cur = parent.get(cur)
    return 1


def _span(el: ET.Element, name: str) -> int:
    raw = el.get(name) or el.get(name.lower()) or "1"
    try:
        value = int(raw)
    except ValueError:
        return 1
    return value if value > 0 else 1


def tables_from_root(root: ET.Element) -> list[dict[str, Any]]:
    parent = _parent_map(root)
    sections = _section_index(root)
    tables: list[dict[str, Any]] = []
    for table in root.iter("TABLE"):
        own_rows: list[ET.Element] = []
        for tr in table.iter("TR"):
            owner = parent.get(tr)
            while owner is not None and owner.tag != "TABLE":
                owner = parent.get(owner)
            if owner is table:
                own_rows.append(tr)
        cells: list[dict[str, Any]] = []
        occupied: set[tuple[int, int]] = set()
        for row_no, tr in enumerate(own_rows, start=1):
            col_no = 1
            for cell in tr:
                if cell.tag not in _CELL_TAGS:
                    continue
                while (row_no, col_no) in occupied:
                    col_no += 1
                rowspan = _span(cell, "ROWSPAN")
                colspan = _span(cell, "COLSPAN")
                cells.append(
                    {
                        "row_no": row_no,
                        "col_no": col_no,
                        "text": _cell_text(cell),
                        "acode": cell.get("ACODE") or "",
                        "aunit": cell.get("AUNIT") or "",
                        "aunit_value": cell.get("AUNITVALUE") or "",
                        "rowspan": rowspan,
                        "colspan": colspan,
                        "header": cell.tag == "TH",
                    }
                )
                for dr in range(rowspan):
                    for dc in range(colspan):
                        occupied.add((row_no + dr, col_no + dc))
                col_no += colspan
        if not cells:
            continue
        title_el = table.find("TITLE")
        tables.append(
            {
                "table_no": len(tables) + 1,
                "section_no": _section_no(table, parent, sections),
                "title": _cell_text(title_el) if title_el is not None else "",
                "cells": cells,
            }
        )
    return tables


def parse_zip_document(data: bytes, rcept_no: str) -> dict[str, Any]:
    raw = document_xml_from_zip(data, rcept_no)
    body = document_text_from_zip(data, rcept_no)
    empty = {
        "acode": "",
        "form_name": "",
        "corp_code": "",
        "body_text": "",
        "parse_status": "empty",
        "sections": [],
        "tables": [],
    }
    if not raw:
        return empty
    try:
        filing = parse_filing(raw)
        status = "ok"
    except ET.ParseError:
        filing = parse_html_filing(raw)
        status = "html"
        body = body or _clean(html.unescape(_TAG.sub(" ", raw)))
    root = filing._root
    sections = _sections_from_root(root) if root is not None else []
    tables = tables_from_root(root) if root is not None else []
    if not sections and body:
        sections = [{"section_no": 1, "section_title": "본문", "section_text": body}]
    return {
        "acode": filing.acode,
        "form_name": filing.form_name,
        "corp_code": filing.corp_code,
        "body_text": body,
        "parse_status": status,
        "sections": sections,
        "tables": tables,
    }


def _lit(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def zip_upsert_sql(rcept_no: str, zip_path: str, byte_size: int) -> str:
    return (
        "INSERT INTO dart.filing_zip (rcept_no, zip_path, byte_size, fetched_at) VALUES ("
        f"{_lit(rcept_no)}, {_lit(zip_path)}, {int(byte_size)}, now()) "
        "ON CONFLICT (rcept_no) DO UPDATE SET zip_path = EXCLUDED.zip_path, "
        "byte_size = EXCLUDED.byte_size, fetched_at = EXCLUDED.fetched_at;\n"
    )


def parse_upsert_sql(rcept_no: str, parsed: Mapping[str, Any]) -> str:
    parts = [
        "BEGIN;",
        f"DELETE FROM dart.filing_cell WHERE rcept_no = {_lit(rcept_no)};",
        f"DELETE FROM dart.filing_table WHERE rcept_no = {_lit(rcept_no)};",
        f"DELETE FROM dart.filing_section WHERE rcept_no = {_lit(rcept_no)};",
        (
            "INSERT INTO dart.filing_document "
            "(rcept_no, acode, form_name, corp_code, body_text, parse_status, parsed_at) VALUES ("
            f"{_lit(rcept_no)}, {_lit(str(parsed['acode']))}, {_lit(str(parsed['form_name']))}, "
            f"{_lit(str(parsed['corp_code']))}, {_lit(str(parsed['body_text']))}, "
            f"{_lit(str(parsed['parse_status']))}, now()) "
            "ON CONFLICT (rcept_no) DO UPDATE SET acode = EXCLUDED.acode, form_name = EXCLUDED.form_name, "
            "corp_code = EXCLUDED.corp_code, body_text = EXCLUDED.body_text, "
            "parse_status = EXCLUDED.parse_status, parsed_at = EXCLUDED.parsed_at;"
        ),
    ]
    for section in parsed.get("sections") or []:
        parts.append(
            "INSERT INTO dart.filing_section (rcept_no, section_no, section_title, section_text) VALUES ("
            f"{_lit(rcept_no)}, {int(section['section_no'])}, {_lit(str(section['section_title']))}, "
            f"{_lit(str(section['section_text']))});"
        )
    for table in parsed.get("tables") or []:
        parts.append(
            "INSERT INTO dart.filing_table (rcept_no, table_no, section_no, title) VALUES ("
            f"{_lit(rcept_no)}, {int(table['table_no'])}, {int(table['section_no'])}, "
            f"{_lit(str(table.get('title') or ''))});"
        )
        for cell in table.get("cells") or []:
            header = "true" if cell.get("header") else "false"
            parts.append(
                "INSERT INTO dart.filing_cell ("
                "rcept_no, table_no, row_no, col_no, text, acode, aunit, aunit_value, rowspan, colspan, header"
                ") VALUES ("
                f"{_lit(rcept_no)}, {int(table['table_no'])}, {int(cell['row_no'])}, {int(cell['col_no'])}, "
                f"{_lit(str(cell['text']))}, {_lit(str(cell['acode']))}, {_lit(str(cell['aunit']))}, "
                f"{_lit(str(cell['aunit_value']))}, {int(cell['rowspan'])}, {int(cell['colspan'])}, {header});"
            )
    parts.append("COMMIT;")
    return "\n".join(parts) + "\n"


def download_pending_zips(
    *,
    pending: Sequence[str],
    secret: str,
    getter: Any,
    dump_dir: Path,
    apply: Callable[[str], None],
    gap_sec: float = 0.0,
) -> tuple[int, bool]:
    dump_dir.mkdir(parents=True, exist_ok=True)
    done = 0
    for rcept_no in pending:
        path = dump_dir / f"{rcept_no}.zip"
        if path.is_file():
            data = path.read_bytes()
        else:
            data = getter.get_bytes(
                "https://opendart.fss.or.kr/api/document.xml",
                {"crtfc_key": secret, "rcept_no": rcept_no},
            )
            if not data.startswith(b"PK"):
                try:
                    status = str(json.loads(data.decode("utf-8")).get("status") or "")
                except (UnicodeDecodeError, json.JSONDecodeError):
                    status = ""
                if status == "020":
                    return done, True
                continue
            path.write_bytes(data)
            if gap_sec > 0:
                time.sleep(gap_sec)
        apply(zip_upsert_sql(rcept_no, str(path), len(data)))
        done += 1
    return done, False


def parse_pending_zips(
    *,
    rows: Sequence[Mapping[str, str]],
    dump_dir: Path,
    apply: Callable[[str], None],
) -> int:
    done = 0
    for row in rows:
        rcept_no = str(row["rcept_no"])
        path = dump_dir / f"{rcept_no}.zip"
        if not path.is_file():
            continue
        parsed = parse_zip_document(path.read_bytes(), rcept_no)
        apply(parse_upsert_sql(rcept_no, parsed))
        done += 1
    return done


def main(argv: Sequence[str] | None = None) -> int:
    from pipeline.opendart import pg

    parser = argparse.ArgumentParser(description="Download/parse Open DART document ZIPs into dart.filing_*")
    parser.add_argument("--sources", type=Path, default=DEFAULT_SOURCES)
    parser.add_argument("--dump-dir", type=Path, default=DEFAULT_DUMP_DIR)
    parser.add_argument("--daily-limit", type=int, default=DEFAULT_DAILY_LIMIT)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--parse", action="store_true")
    parser.add_argument("--apply-kubectl", action="store_true")
    pg.add_stage1_pg_args(parser)
    args = parser.parse_args(argv)
    if args.download == args.parse:
        parser.error("specify exactly one of --download or --parse")
    executors = pg.resolve_pg_executors(
        apply_kubectl=args.apply_kubectl, apply=args.apply, dsn=args.dsn
    )
    if executors is None:
        parser.error("--apply-kubectl, --apply, or --dsn is required")
    apply_fn, query_fn = executors
    apply_fn(filing_docs_schema_sql())

    if args.download:
        listed = query_fn("SELECT rcept_no FROM dart.filings ORDER BY rcept_dt, rcept_no;")
        done = set(query_fn("SELECT rcept_no FROM dart.filing_zip;"))
        pending = pending_rcept_nos(listed, done, args.daily_limit)
        print(f"download pending={len(pending)}", flush=True)
        if not pending:
            return 0
        n, quota = download_pending_zips(
            pending=pending,
            secret=pg._profile_secret(args.sources),
            getter=UrllibBytesGetter(),
            dump_dir=args.dump_dir,
            apply=apply_fn,
            gap_sec=REQUEST_GAP_SEC,
        )
        print(f"downloaded={n} quota_stop={quota}", flush=True)
        return 0

    raw_rows = query_fn(
        "SELECT f.rcept_no FROM dart.filings f "
        "JOIN dart.filing_zip z ON z.rcept_no = f.rcept_no "
        "LEFT JOIN dart.filing_document d ON d.rcept_no = f.rcept_no "
        "WHERE d.rcept_no IS NULL ORDER BY f.rcept_no;"
    )
    rows = [{"rcept_no": line} for line in raw_rows[: args.daily_limit]]
    print(f"parse pending={len(rows)}", flush=True)
    if not rows:
        return 0
    n = parse_pending_zips(rows=rows, dump_dir=args.dump_dir, apply=apply_fn)
    print(f"parsed={n}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
