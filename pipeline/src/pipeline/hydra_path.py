"""Hydra pre-ER path: ingest → extract → normalize → schema/validation pending."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from pipeline.extract import extract_from_document
from pipeline.ingest import IngestDocument, ingest_documents
from pipeline.normalize import normalize_extract
from pipeline.types import BatchMeta, LlmExtractor, PendingReviewRecord


@dataclass
class HydraPreErResult:
    ok_entities: list[dict[str, Any]] = field(default_factory=list)
    ok_relationships: list[dict[str, Any]] = field(default_factory=list)
    pending: list[PendingReviewRecord] = field(default_factory=list)


def run_hydra_pre_er(
    documents: Sequence[IngestDocument | Mapping[str, Any]],
    *,
    schema: Mapping[str, Any],
    meta: BatchMeta,
    llm: LlmExtractor | None = None,
    pending_review_template: str | None = None,
) -> HydraPreErResult:
    """Run Stage1 through schema/validation split (no ER / Active MERGE)."""
    if meta.backend != "hydra":
        raise ValueError("run_hydra_pre_er requires backend='hydra'")
    if schema.get("backend") not in (None, "hydra"):
        raise ValueError("extract_schema backend must be hydra")
    if schema.get("tenant_id") and schema["tenant_id"] != meta.tenant_id:
        raise ValueError("schema.tenant_id must match batch tenant_id")
    if (
        schema.get("ontology_version")
        and schema["ontology_version"] != meta.ontology_version
    ):
        raise ValueError("schema.ontology_version must match batch ontology_version")

    docs = ingest_documents(documents)
    out = HydraPreErResult()
    for doc in docs:
        payload = extract_from_document(doc, schema=schema, llm=llm)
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
    return out
