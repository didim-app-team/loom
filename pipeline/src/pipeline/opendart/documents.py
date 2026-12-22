"""Open DART list.json + document.xml → ingest ``text`` rows (hydra).

Plan: tenants/dart/stores/puppy/docs/today-filings.md · stores/hydra/PLAN.md (H0).
"""

from __future__ import annotations

import html
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Mapping, Protocol, Sequence

from pipeline.fetch_source import FetchSourceError, HttpJsonGetter
from pipeline.opendart.fetch import OPENDART_BASE, write_json

_PAGE_COUNT = "100"
_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")


class OpenDartQuotaError(FetchSourceError):
    """Open DART daily limit (status 020)."""


class HttpBytesGetter(Protocol):
    def get_bytes(self, url: str, params: Mapping[str, str]) -> bytes: ...


class UrllibBytesGetter:
    def get_bytes(self, url: str, params: Mapping[str, str]) -> bytes:
        query = urllib.parse.urlencode(dict(params))
        req = urllib.request.Request(f"{url}?{query}", headers={"User-Agent": "loom-pipeline"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except urllib.error.URLError as exc:
            raise FetchSourceError(f"opendart request failed: {exc.reason}") from exc


def fetch_filing_list(
    getter: HttpJsonGetter,
    *,
    secret: str,
    bgn_de: str,
    end_de: str,
    corp_cls: Sequence[str],
    pblntf_detail_ty: Sequence[str],
    dump_dir: Path,
    gap_sec: float = 0.0,
) -> list[dict[str, str]]:
    """All list.json pages for each (corp_cls × pblntf_detail_ty); dedup by rcept_no."""
    classes = list(corp_cls) or [""]
    details = list(pblntf_detail_ty) or [""]
    seen: set[str] = set()
    rows: list[dict[str, str]] = []
    for cls in classes:
        for detail in details:
            page, total = 1, 1
            while page <= total:
                dump_path = dump_dir / f"list_{cls}_{detail}_{bgn_de}_{end_de}_p{page}.json"
                if dump_path.is_file():
                    payload = json.loads(dump_path.read_text(encoding="utf-8"))
                else:
                    params = {
                        "crtfc_key": secret,
                        "bgn_de": bgn_de,
                        "end_de": end_de,
                        "last_reprt_at": "N",
                        "page_no": str(page),
                        "page_count": _PAGE_COUNT,
                    }
                    if cls:
                        params["corp_cls"] = cls
                    if detail:
                        params["pblntf_detail_ty"] = detail
                    payload = getter.get_json(f"{OPENDART_BASE}/list.json", params)
                    status = str(payload.get("status") or "")
                    if status == "013":
                        write_json(dump_path, payload)
                        break
                    if status == "020":
                        raise OpenDartQuotaError("opendart list status 020")
                    if status != "000":
                        message = str(payload.get("message") or "")
                        raise FetchSourceError(f"opendart list status {status}: {message}".strip())
                    write_json(dump_path, payload)
                    if gap_sec > 0:
                        time.sleep(gap_sec)
                if str(payload.get("status") or "") == "013":
                    break
                total = int(payload.get("total_page") or 1)
                for item in payload.get("list") or []:
                    rcept_no = str(item.get("rcept_no") or "")
                    if rcept_no and rcept_no not in seen:
                        seen.add(rcept_no)
                        rows.append({k: str(v) for k, v in item.items()})
                page += 1
    return rows


def document_xml_from_zip(data: bytes, rcept_no: str) -> str:
    """Filing XML (``{rcept_no}.xml`` first, else first ``.xml``); '' if none."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".xml")]
        if not names:
            return ""
        name = f"{rcept_no}.xml" if f"{rcept_no}.xml" in names else names[0]
        return zf.read(name).decode("utf-8", errors="replace")


def document_text_from_zip(data: bytes, rcept_no: str) -> str:
    """Body text of the filing XML; '' if none."""
    raw = document_xml_from_zip(data, rcept_no)
    return _SPACE.sub(" ", html.unescape(_TAG.sub(" ", raw))).strip()


def _mapped_rows(
    data: bytes,
    row: Mapping[str, str],
    document_mappings: Mapping[str, Any] | None,
    schema: Mapping[str, Any] | None,
) -> list[dict[str, Any]] | None:
    if not document_mappings or schema is None:
        return None
    from pipeline.opendart.doc_mapping import apply_document_mapping, parse_filing, parse_html_filing

    raw = document_xml_from_zip(data, str(row["rcept_no"]))
    try:
        filing = parse_filing(raw)
    except ET.ParseError:
        filing = parse_html_filing(raw)
    spec = document_mappings.get(filing.acode)
    if spec is None:
        return None
    return apply_document_mapping(spec, filing, row, schema=schema)


def fetch_document_rows(
    rows: Sequence[Mapping[str, str]],
    getter: HttpBytesGetter,
    *,
    secret: str,
    dump_dir: Path,
    limit: int | None = None,
    gap_sec: float = 0.0,
    document_mappings: Mapping[str, Any] | None = None,
    schema: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """document.xml ZIP per filing → ingest rows. Cached ZIPs are reused; 020 stops (progress kept).

    A form with a ``mappings.documents`` entry yields deterministic rows instead of a text row.
    """
    docs: list[dict[str, Any]] = []
    dump_dir.mkdir(parents=True, exist_ok=True)
    for row in rows:
        if limit is not None and len(docs) >= limit:
            break
        rcept_no = str(row["rcept_no"])
        path = dump_dir / f"{rcept_no}.zip"
        if path.is_file():
            data = path.read_bytes()
        else:
            data = getter.get_bytes(f"{OPENDART_BASE}/document.xml", {"crtfc_key": secret, "rcept_no": rcept_no})
            if not data.startswith(b"PK"):
                try:
                    status = str(json.loads(data.decode("utf-8")).get("status") or "")
                except (UnicodeDecodeError, json.JSONDecodeError):
                    status = ""
                if status == "020":
                    break
                continue
            path.write_bytes(data)
            if gap_sec > 0:
                time.sleep(gap_sec)
        mapped = _mapped_rows(data, row, document_mappings, schema)
        if mapped is not None:
            docs.extend(mapped)
            continue
        text = document_text_from_zip(data, rcept_no)
        if not text:
            continue
        docs.append(
            {
                "source_id": f"opendart:document:{rcept_no}",
                "text": text,
                "fields": {
                    "corp_code": str(row.get("corp_code") or ""),
                    "rcept_no": rcept_no,
                    "report_nm": str(row.get("report_nm") or ""),
                },
            }
        )
    return docs
