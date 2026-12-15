"""Hydra pre-ER path: ingest → extract → normalize → schema/validation pending.

ER Pending (``identity_ambiguous``) is recorded separately into Postgres ``loom``
write-intents — never mixed into Hydra ``:PendingReview``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from pipeline.er_pending import ErPendingRecord, make_er_pending
from pipeline.extract import extract_from_document
from pipeline.ingest import IngestDocument, ingest_documents
from pipeline.normalize import normalize_extract
from pipeline.types import BatchMeta, LlmExtractor, PendingReviewRecord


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
    pending_review_template: str | None = None,
    er_pending_inputs: Sequence[Mapping[str, Any]] | None = None,
) -> HydraPreErResult:
    """Run Stage1 through schema/validation split (no ER / Active MERGE).

    Optional ``er_pending_inputs`` attach Postgres ER Pending records (mid-band
    placeholders until full ER bands land). They never become ``:PendingReview``.
    """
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

    policy = schema.get("pending_review_policy")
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
            )
        )
    return out
