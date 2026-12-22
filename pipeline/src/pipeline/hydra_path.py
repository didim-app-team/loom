"""Hydra pre-ER path: ingest → extract → normalize → schema/validation pending.

ER Pending (``identity_ambiguous``) is recorded separately into Postgres ``loom``
write-intents — never mixed into Hydra ``:PendingReview``.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from compiler.compile import compile_artifacts
from compiler.load import load_catalog, load_ontology
from pipeline.er_pending import ErPendingRecord, make_er_pending
from pipeline.extract import extract_from_document
from pipeline.ingest import IngestDocument, ingest_documents
from pipeline.normalize import normalize_extract
from pipeline.paths import tenant_ontology_path, tenant_store_path
from pipeline.types import BatchMeta, LlmExtractor, PendingReviewRecord, TaskExtractor


@dataclass
class HydraPreErResult:
    ok_entities: list[dict[str, Any]] = field(default_factory=list)
    ok_relationships: list[dict[str, Any]] = field(default_factory=list)
    pending: list[PendingReviewRecord] = field(default_factory=list)
    er_pending: list[ErPendingRecord] = field(default_factory=list)


def run_hydra_pre_er(
    documents: Sequence[IngestDocument | Mapping[str, Any]],
    *,
    schema: Mapping[str, Any],
    meta: BatchMeta,
    llm: LlmExtractor | None = None,
    task_llm: TaskExtractor | None = None,
    pending_review_template: str | None = None,
    er_pending_inputs: Sequence[Mapping[str, Any]] | None = None,
) -> HydraPreErResult:
    """Run Stage1 through schema/validation split (no ER / Active MERGE).

    Optional ``er_pending_inputs`` attach Postgres ER Pending records
    (``identity_ambiguous`` / mid-band). They never become ``:PendingReview``.
    """
    if meta.backend != "hydra":
        raise ValueError("run_hydra_pre_er requires backend='hydra'")
    if schema.get("backend") not in (None, "hydra"):
        raise ValueError("extract_schema backend must be hydra")
    if schema.get("store_id") and schema["store_id"] != meta.store_id:
        raise ValueError("schema.store_id must match batch store_id")
    if (
        schema.get("tenant_id")
        and meta.tenant_id is not None
        and schema["tenant_id"] != meta.tenant_id
    ):
        raise ValueError("schema.tenant_id must match batch tenant_id")
    if (
        schema.get("ontology_version")
        and schema["ontology_version"] != meta.ontology_version
    ):
        raise ValueError("schema.ontology_version must match batch ontology_version")

    policy = schema.get("pending_review_policy")
    docs = ingest_documents(documents)
    out = HydraPreErResult()
    for doc in docs:
        payload = extract_from_document(doc, schema=schema, llm=llm, task_llm=task_llm)
        normalized = normalize_extract(
            payload,
            schema=schema,
            meta=meta,
            source_id=doc.source_id,
            pending_review_template=pending_review_template,
        )
        out.ok_entities.extend(normalized.ok_entities)
        out.ok_relationships.extend(normalized.ok_relationships)
        out.pending.extend(normalized.pending)

    for item in er_pending_inputs or ():
        out.er_pending.append(
            make_er_pending(
                reason=str(item.get("reason") or "identity_ambiguous"),
                label=str(item["label"]),
                entity_id=str(item["entity_id"]),
                properties=dict(item.get("properties") or {}),
                meta=meta,
                source_id=str(item.get("source_id") or ""),
                candidate_scores=list(item.get("candidate_scores") or []),
                policy=policy if isinstance(policy, Mapping) else None,
                schema=schema,
            )
        )
    return out


def load_ingest_jsonl(path: Path | str) -> list[IngestDocument]:
    rows: list[dict[str, Any]] = []
    text = Path(path).read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.strip():
            item = json.loads(line)
            if not isinstance(item, dict):
                raise ValueError("ingest.jsonl rows must be objects")
            rows.append(item)
    return ingest_documents(rows)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Hydra pre-ER from ingest.jsonl")
    parser.add_argument("--ingest", default="/work/ingest.jsonl")
    parser.add_argument("--out-dir", default="/work")
    parser.add_argument("--run-id", default="")
    parser.add_argument("--tenant-id", default="dart")
    parser.add_argument("--store-id", default="")
    parser.add_argument("--ontology-version", default="0.1.0")
    parser.add_argument("--source-version", default="")
    parser.add_argument("--backend", default="hydra")
    parser.add_argument("--ontology", default="")
    parser.add_argument("--catalog", default="")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    store_id_arg = args.store_id or args.backend
    catalog_path = args.catalog or tenant_store_path(
        args.tenant_id, store_id_arg, "catalog.yaml"
    )
    ontology_path = args.ontology or tenant_ontology_path(args.tenant_id)
    ontology = load_ontology(ontology_path)
    catalog = load_catalog(catalog_path)
    artifacts = compile_artifacts(ontology, catalog)
    schema = artifacts["extract_schema"]
    templates = artifacts.get("hydra_load_templates") or {}
    docs = load_ingest_jsonl(args.ingest)
    store_id = str(catalog.get("store_id") or store_id_arg)
    meta = BatchMeta(
        run_id=args.run_id,
        store_id=store_id,
        ontology_version=args.ontology_version,
        backend=args.backend,
        source_version=args.source_version,
        started_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        tenant_id=args.tenant_id,
    )
    result = run_hydra_pre_er(
        docs,
        schema=schema,
        meta=meta,
        llm=None,
        pending_review_template=templates.get("pending_review"),
    )
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "run_id": meta.run_id,
        "ok_entity_count": len(result.ok_entities),
        "ok_relationship_count": len(result.ok_relationships),
        "pending_count": len(result.pending),
    }
    (out_dir / "pre_er.json").write_text(
        json.dumps(summary, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

