"""Hydra fetch-source — tenant sources.yaml → ingest documents.

Source adapters live under ``pipeline.<source>``. Secrets stay in env
(``secret_ref``) and are never written to ingest artifacts.
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Protocol, Sequence

import yaml

from pipeline.paths import tenant_ontology_path, tenant_store_path


class FetchSourceError(ValueError):
    """Source plan, secret, or upstream payload cannot be fetched."""


class HttpJsonGetter(Protocol):
    def get_json(self, url: str, params: Mapping[str, str]) -> dict[str, Any]: ...


@dataclass(frozen=True)
class FetchSourceResult:
    source_version: str
    document_count: int
    ingest_path: Path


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


def run_fetch_source(
    *,
    sources_path: Path | str,
    out_dir: Path | str,
    getter: HttpJsonGetter | None = None,
    bytes_getter: Any = None,
    artifacts: Mapping[str, Any] | None = None,
    fetched_at: str | None = None,
    corp_codes: Sequence[str] | None = None,
    fallback_source_version: str = "",
) -> FetchSourceResult:
    from pipeline.opendart.fetch import (
        UrllibJsonGetter,
        fetch_opendart_documents,
        opendart_source,
    )

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    plan_path = Path(sources_path)
    docs: list[dict[str, Any]] = []
    source_version = fallback_source_version
    stamp = fetched_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if plan_path.is_file():
        plan = load_sources_plan(plan_path)
        dart = opendart_source(plan)
        if dart is not None:
            secret = resolve_secret_ref(str(dart.get("secret_ref") or ""))
            client = getter or UrllibJsonGetter()
            doc_plan = dart.get("documents")
            sample = dart.get("sample") or {}
            has_codes = bool(corp_codes if corp_codes is not None else sample.get("corp_codes"))
            year = reprt = ""
            if has_codes or not doc_plan:
                docs, year, reprt = fetch_opendart_documents(
                    dart,
                    getter=client,
                    secret=secret,
                    out_dir=out,
                    corp_codes=corp_codes,
                )
            if doc_plan:
                docs += _fetch_filing_documents(doc_plan, client, bytes_getter, secret, out, artifacts)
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


def _fetch_filing_documents(
    plan: Any,
    client: HttpJsonGetter,
    bytes_getter: Any,
    secret: str,
    out: Path,
    artifacts: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    from pipeline.opendart.documents import (
        OpenDartQuotaError,
        UrllibBytesGetter,
        fetch_document_rows,
        fetch_filing_list,
    )

    if not isinstance(plan, Mapping):
        raise FetchSourceError("opendart documents must be a mapping")
    bgn, end = str(plan.get("bgn_de") or ""), str(plan.get("end_de") or "")
    if not bgn or not end:
        raise FetchSourceError("opendart documents needs bgn_de and end_de")
    gap = float(plan.get("gap_sec", 0.1))
    limit = plan.get("limit")
    try:
        rows = fetch_filing_list(
            client,
            secret=secret,
            bgn_de=bgn,
            end_de=end,
            corp_cls=list(plan.get("corp_cls") or []),
            pblntf_detail_ty=list(plan.get("pblntf_detail_ty") or []),
            dump_dir=out / "raw" / "list",
            gap_sec=gap,
        )
    except OpenDartQuotaError:
        return []
    return fetch_document_rows(
        rows,
        bytes_getter or UrllibBytesGetter(),
        secret=secret,
        dump_dir=out / "raw" / "document",
        limit=int(limit) if limit is not None else None,
        gap_sec=gap,
        document_mappings=((artifacts or {}).get("document_mappings") or {}).get("documents"),
        schema=(artifacts or {}).get("extract_schema"),
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fetch tenant sources into ingest.jsonl")
    parser.add_argument("--tenant-id", default="dart")
    parser.add_argument("--store-id", default="")
    parser.add_argument("--sources", default="")
    parser.add_argument("--out-dir", default="/work")
    parser.add_argument("--run-id", default="")
    parser.add_argument("--ontology-version", default="")
    parser.add_argument("--source-version", default="")
    parser.add_argument("--backend", default="hydra")
    parser.add_argument("--fetched-at", default="")
    parser.add_argument("--ontology", default="")
    parser.add_argument("--catalog", default="")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    if args.backend != "hydra":
        raise FetchSourceError("fetch-source is hydra-only")
    store_id = args.store_id or "hydra"
    sources = args.sources or tenant_store_path(args.tenant_id, store_id, "sources.yaml")
    artifacts = None
    catalog_path = args.catalog or tenant_store_path(args.tenant_id, store_id, "catalog.yaml")
    if Path(catalog_path).is_file():
        from compiler.compile import compile_artifacts
        from compiler.load import load_catalog, load_ontology

        ontology_path = args.ontology or tenant_ontology_path(args.tenant_id)
        artifacts = compile_artifacts(load_ontology(ontology_path), load_catalog(catalog_path))
    result = run_fetch_source(
        sources_path=sources,
        out_dir=args.out_dir,
        artifacts=artifacts,
        fetched_at=args.fetched_at or None,
        fallback_source_version=args.source_version,
    )
    print(result.source_version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
