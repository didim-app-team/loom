"""Hydra fetch-source — tenant sources.yaml → ingest documents.

Open DART is the first source adapter. Secrets stay in env (`secret_ref`);
they are never written to ingest artifacts.
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Protocol, Sequence

import yaml

OPENDART_BASE = "https://opendart.fss.or.kr/api"
_EMPTY_STATUS = "013"
_OK_STATUS = "000"


class FetchSourceError(ValueError):
    """Source plan, secret, or upstream payload cannot be fetched."""


class HttpJsonGetter(Protocol):
    def get_json(self, url: str, params: Mapping[str, str]) -> dict[str, Any]: ...


@dataclass(frozen=True)
class FetchSourceResult:
    source_version: str
    document_count: int
    ingest_path: Path


class UrllibJsonGetter:
    """GET JSON from Open DART. Failures are often HTTP 200 + ``status``."""

    def get_json(self, url: str, params: Mapping[str, str]) -> dict[str, Any]:
        query = urllib.parse.urlencode(dict(params))
        req = urllib.request.Request(
            f"{url}?{query}",
            headers={"User-Agent": "loom-pipeline"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read()
        except urllib.error.URLError as exc:
            raise FetchSourceError(f"opendart request failed: {exc.reason}") from exc
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FetchSourceError("opendart response is not JSON") from exc
        if not isinstance(payload, dict):
            raise FetchSourceError("opendart JSON must be an object")
        return payload


def resolve_secret_ref(secret_ref: str) -> str:
    if not isinstance(secret_ref, str) or not secret_ref.startswith("env:"):
        raise FetchSourceError("secret_ref must be env:<NAME>")
    name = secret_ref.split(":", 1)[1].strip()
    if not name:
        raise FetchSourceError("secret_ref env name is empty")
    value = os.environ.get(name, "")
    if not value:
        raise FetchSourceError(f"missing secret env {name}")
    return value


def load_sources_plan(path: Path | str) -> dict[str, Any]:
    raw = Path(path).read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    if not isinstance(data, dict):
        raise FetchSourceError(f"sources plan must be a mapping: {path}")
    sources = data.get("sources")
    if sources is None:
        return {"sources": []}
    if not isinstance(sources, list):
        raise FetchSourceError("sources must be a list")
    return data


def _payload_or_empty(payload: Mapping[str, Any], *, api: str) -> dict[str, Any] | None:
    status = str(payload.get("status") or "")
    if status == _OK_STATUS:
        return dict(payload)
    if status == _EMPTY_STATUS:
        return None
    message = str(payload.get("message") or "")
    raise FetchSourceError(f"opendart {api} status {status}: {message}".strip())


def documents_from_opendart(
    *,
    corp_code: str,
    company: Mapping[str, Any] | None,
    executives: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    if not isinstance(corp_code, str) or not corp_code:
        raise FetchSourceError("corp_code must be a non-empty string")
    docs: list[dict[str, Any]] = []
    org_name = ""
    if company:
        org_name = str(company.get("corp_name") or "")
        ceo = str(company.get("ceo_nm") or "")
        text = f"{org_name} 대표이사 {ceo}".strip()
        docs.append(
            {
                "source_id": f"opendart:company:{corp_code}",
                "text": text,
                "fields": {
                    "type": "Organization",
                    "ext_id": corp_code,
                    "name": org_name,
                },
            }
        )
    rows: Sequence[Any] = ()
    if executives:
        raw_list = executives.get("list") or []
        if isinstance(raw_list, list):
            rows = raw_list
        if not org_name and rows:
            first = rows[0]
            if isinstance(first, Mapping):
                org_name = str(first.get("corp_name") or "")
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        nm = str(row.get("nm") or "").strip()
        birth = str(row.get("birth_ym") or "").strip()
        if not nm:
            continue
        ext_id = f"{corp_code}:{nm}:{birth}"
        docs.append(
            {
                "source_id": f"opendart:exctv:{ext_id}",
                "text": f"{nm} works at {org_name}".strip(),
                "fields": {"type": "Person", "ext_id": ext_id, "name": nm},
            }
        )
        docs.append(
            {
                "source_id": f"opendart:works_at:{ext_id}",
                "text": f"{nm} works at {org_name}".strip(),
                "fields": {
                    "rel_type": "WORKS_AT",
                    "from_type": "Person",
                    "to_type": "Organization",
                    "from_keys": {"ext_id": ext_id},
                    "to_keys": {"ext_id": corp_code},
                },
            }
        )
    return docs


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _opendart_source(plan: Mapping[str, Any]) -> dict[str, Any] | None:
    for item in plan.get("sources") or []:
        if isinstance(item, Mapping) and item.get("type") == "opendart":
            return dict(item)
    return None


def fetch_opendart_documents(
    source: Mapping[str, Any],
    *,
    getter: HttpJsonGetter,
    secret: str,
    out_dir: Path,
    corp_codes: Sequence[str] | None = None,
) -> tuple[list[dict[str, Any]], str, str]:
    sample = source.get("sample") or {}
    if not isinstance(sample, Mapping):
        raise FetchSourceError("opendart sample must be a mapping")
    codes = list(corp_codes) if corp_codes is not None else list(sample.get("corp_codes") or [])
    if not codes:
        raise FetchSourceError("opendart sample.corp_codes is required")
    year = str(sample.get("bsns_year") or "")
    reprt = str(sample.get("reprt_code") or "")
    apis = list(sample.get("apis") or ["company", "exctvSttus"])
    if "exctvSttus" in apis and (not year or not reprt):
        raise FetchSourceError("opendart sample needs bsns_year and reprt_code")

    docs: list[dict[str, Any]] = []
    raw_root = out_dir / "raw"
    for code in codes:
        if not isinstance(code, str) or not code:
            raise FetchSourceError("corp_code must be a string")
        company_payload: dict[str, Any] | None = None
        exec_payload: dict[str, Any] | None = None
        if "company" in apis:
            raw_company = getter.get_json(
                f"{OPENDART_BASE}/company.json",
                {"crtfc_key": secret, "corp_code": code},
            )
            _write_json(raw_root / "company" / f"{code}.json", raw_company)
            company_payload = _payload_or_empty(raw_company, api="company")
        if "exctvSttus" in apis:
            raw_exec = getter.get_json(
                f"{OPENDART_BASE}/exctvSttus.json",
                {
                    "crtfc_key": secret,
                    "corp_code": code,
                    "bsns_year": year,
                    "reprt_code": reprt,
                },
            )
            _write_json(raw_root / "exctv_sttus" / f"{code}_{year}_{reprt}.json", raw_exec)
            exec_payload = _payload_or_empty(raw_exec, api="exctvSttus")
        docs.extend(
            documents_from_opendart(
                corp_code=code,
                company=company_payload,
                executives=exec_payload,
            )
        )
    return docs, year, reprt


def run_fetch_source(
    *,
    sources_path: Path | str,
    out_dir: Path | str,
    getter: HttpJsonGetter | None = None,
    fetched_at: str | None = None,
    corp_codes: Sequence[str] | None = None,
    fallback_source_version: str = "",
) -> FetchSourceResult:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    plan_path = Path(sources_path)
    docs: list[dict[str, Any]] = []
    source_version = fallback_source_version
    stamp = fetched_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if plan_path.is_file():
        plan = load_sources_plan(plan_path)
        dart = _opendart_source(plan)
        if dart is not None:
            secret = resolve_secret_ref(str(dart.get("secret_ref") or ""))
            client = getter or UrllibJsonGetter()
            docs, year, reprt = fetch_opendart_documents(
                dart,
                getter=client,
                secret=secret,
                out_dir=out,
                corp_codes=corp_codes,
            )
            source_version = f"opendart:{year}:{reprt}:{stamp}"

    ingest_path = out / "ingest.jsonl"
    lines = [json.dumps(row, ensure_ascii=False) for row in docs]
    ingest_path.write_text(("\n".join(lines) + ("\n" if lines else "")), encoding="utf-8")
    (out / "source_version").write_text(source_version, encoding="utf-8")
    return FetchSourceResult(
        source_version=source_version,
        document_count=len(docs),
        ingest_path=ingest_path,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fetch tenant sources into ingest.jsonl")
    parser.add_argument("--tenant-id", default="dart")
    parser.add_argument("--sources", default="")
    parser.add_argument("--out-dir", default="/work")
    parser.add_argument("--run-id", default="")
    parser.add_argument("--ontology-version", default="")
    parser.add_argument("--source-version", default="")
    parser.add_argument("--backend", default="hydra")
    parser.add_argument("--fetched-at", default="")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    if args.backend != "hydra":
        raise FetchSourceError("fetch-source is hydra-only")
    sources = args.sources or f"tenants/{args.tenant_id}/sources.yaml"
    result = run_fetch_source(
        sources_path=sources,
        out_dir=args.out_dir,
        fetched_at=args.fetched_at or None,
        fallback_source_version=args.source_version,
    )
    print(result.source_version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
