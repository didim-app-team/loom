"""M4: pilot-tenant Hydra Pipeline batch once (Stage1 observation).

Loads ``tenants/demo/ontology.yaml`` + ``tenants/<id>/stores/<store_id>/catalog.yaml`` via compiler,
runs pre-ER → embed/index → ER classify once, and returns counts. Live Hydra/PG
writers are ports for a later deploy step — this module stays library-first.
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from compiler.compile import compile_artifacts
from compiler.load import load_catalog, load_ontology
from pipeline.argo import HYDRA_TEMPLATE_NAME, LOOM_WORKFLOW_NS, PUPPY_TEMPLATE_NAME
from pipeline.embed import Embedder
from pipeline.er import ActiveCandidate, ErDecision, resolve_entity
from pipeline.er_pending import ErPendingRecord, make_er_pending
from pipeline.hydra_path import HydraPreErResult, run_hydra_pre_er
from pipeline.loom_index import IndexRecord, entity_stable_id, index_entities_with_embeddings
from pipeline.rejected import RejectedRecord, make_rejected
from pipeline.types import BatchMeta, LlmExtractor, PendingReviewRecord

PILOT_ONTOLOGY_VERSION = "0.1.0"
PILOT_SERVICE_ACCOUNT = "loom-pipeline"


class BatchRunError(ValueError):
    """Pilot batch cannot run (wrong backend / pin mismatch)."""


class ObservationStampError(ValueError):
    """Batch observation record is missing or mismatches ``run_id``."""


@dataclass
class BatchObservation:
    """ARCHITECTURE §5.1 meta + Stage1 observation counts (DESIGN «관측»)."""

    meta: BatchMeta
    ok_entity_count: int
    ok_relationship_count: int
    schema_pending_count: int
    er_pending_count: int
    rejected_count: int
    unmatched_count: int
    active_merge_count: int
    index_record_count: int
    er_decisions: list[ErDecision] = field(default_factory=list)
    schema_pending: list[PendingReviewRecord] = field(default_factory=list)
    er_pending: list[ErPendingRecord] = field(default_factory=list)
    rejected: list[RejectedRecord] = field(default_factory=list)
    index_records: list[IndexRecord] = field(default_factory=list)
    pre_er: HydraPreErResult | None = None


def summarize_batch_observation(obs: BatchObservation) -> dict[str, Any]:
    """Stable DESIGN «관측» snapshot: run_id + pending·Active counts.

    ``reembed_count`` is 0 on the pilot batch-once path (neighbor re-embed is
    a separate Stage1 trigger, not part of ``run_pilot_batch_once``).
    """
    by_reason = Counter(str(p.reason) for p in obs.schema_pending)
    return {
        "run_id": obs.meta.run_id,
        "store_id": obs.meta.store_id,
        "tenant_id": obs.meta.tenant_id,
        "ontology_version": obs.meta.ontology_version,
        "backend": obs.meta.backend,
        "ok_entity_count": obs.ok_entity_count,
        "ok_relationship_count": obs.ok_relationship_count,
        "schema_pending_count": obs.schema_pending_count,
        "schema_pending_by_reason": dict(sorted(by_reason.items())),
        "er_pending_count": obs.er_pending_count,
        "rejected_count": obs.rejected_count,
        "unmatched_count": obs.unmatched_count,
        "active_merge_count": obs.active_merge_count,
        "index_record_count": obs.index_record_count,
        "reembed_count": 0,
    }


def verify_observation_run_ids(obs: BatchObservation) -> None:
    """Require every pending / rejected / index record to carry ``meta.run_id``."""
    expected = obs.meta.run_id
    if not expected:
        raise ObservationStampError("meta.run_id is required")

    def _check(kind: str, run_id: str | None, *, identity: str) -> None:
        if run_id != expected:
            raise ObservationStampError(
                f"{kind} {identity} run_id={run_id!r} != meta.run_id={expected!r}"
            )

    for p in obs.schema_pending:
        _check("schema_pending", p.run_id, identity=p.fingerprint)
    for p in obs.er_pending:
        _check("er_pending", p.run_id, identity=p.id)
    for r in obs.rejected:
        _check("rejected", r.run_id, identity=r.id)
    for rec in obs.index_records:
        _check("index", rec.run_id, identity=rec.id)


def _resolve_ontology_catalog(
    *,
    ontology: Mapping[str, Any] | None,
    catalog: Mapping[str, Any] | None,
    ontology_path: Path | str | None,
    catalog_path: Path | str | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if ontology is None:
        if ontology_path is None:
            raise BatchRunError("ontology or ontology_path required")
        ontology = load_ontology(ontology_path)
    if catalog is None:
        if catalog_path is None:
            raise BatchRunError("catalog or catalog_path required")
        catalog = load_catalog(catalog_path)
    return dict(ontology), dict(catalog)


def run_pilot_batch_once(
    documents: Sequence[Mapping[str, Any]],
    *,
    embedder: Embedder,
    ontology: Mapping[str, Any] | None = None,
    catalog: Mapping[str, Any] | None = None,
    ontology_path: Path | str | None = None,
    catalog_path: Path | str | None = None,
    llm: LlmExtractor | None = None,
    active_candidates: Sequence[ActiveCandidate] = (),
    run_id: str | None = None,
    source_version: str | None = None,
    started_at: str | None = None,
    pending_review_template: str | None = None,
) -> BatchObservation:
    """Run one Hydra Stage1 batch for the pilot tenant catalog (backend=hydra).

    Path: ingest→extract→normalize → embed/index → ER classify.
    Active MERGE is **not** performed (manual promote stays separate).
    """
    ont, cat = _resolve_ontology_catalog(
        ontology=ontology,
        catalog=catalog,
        ontology_path=ontology_path,
        catalog_path=catalog_path,
    )
    if cat.get("backend") != "hydra":
        raise BatchRunError(
            f"pilot Pipeline batch requires backend='hydra', got {cat.get('backend')!r}"
        )
    ontology_version = str(cat.get("ontology_version") or "")
    if ontology_version != PILOT_ONTOLOGY_VERSION:
        raise BatchRunError(
            f"pilot ontology_version must be {PILOT_ONTOLOGY_VERSION!r}, "
            f"got {ontology_version!r}"
        )
    if str(ont.get("ontology_version") or "") != ontology_version:
        raise BatchRunError("ontology.ontology_version must match catalog pin")

    artifacts = compile_artifacts(ont, cat)
    schema = artifacts["extract_schema"]
    templates = artifacts.get("hydra_load_templates") or {}
    pending_tpl = pending_review_template or templates.get("pending_review")

    meta = BatchMeta(
        run_id=run_id or str(uuid.uuid4()),
        store_id=str(cat["store_id"]),
        ontology_version=ontology_version,
        backend="hydra",
        source_version=source_version or "",
        started_at=started_at or "",
        tenant_id=str(cat["tenant_id"]) if cat.get("tenant_id") else None,
    )

    pre = run_hydra_pre_er(
        documents,
        schema=schema,
        meta=meta,
        llm=llm,
        pending_review_template=pending_tpl,
    )

    index_records = index_entities_with_embeddings(
        pre.ok_entities,
        relationships=pre.ok_relationships,
        schema=schema,
        meta=meta,
        embedder=embedder,
        status="Pending",  # pre-Active index projection for ER candidates
    )
    emb_by_id = {rec.id: rec.embedding for rec in index_records}

    er_decisions: list[ErDecision] = []
    er_pending: list[ErPendingRecord] = list(pre.er_pending)
    rejected: list[RejectedRecord] = []
    unmatched = 0
    active_merge = 0

    for ent in pre.ok_entities:
        label = str(ent["type"])
        props = dict(ent.get("properties") or {})
        eid = entity_stable_id(label, props, schema=schema)
        incoming = dict(ent)
        if eid in emb_by_id:
            incoming["embedding"] = emb_by_id[eid]
        decision = resolve_entity(
            incoming,
            active_candidates,
            schema=schema,
        )
        er_decisions.append(decision)
        if decision.outcome == "unmatched":
            unmatched += 1
        elif decision.outcome == "active_merge":
            active_merge += 1
        elif decision.outcome in ("hard_conflict", "mid_band"):
            er_pending.append(
                make_er_pending(
                    reason="identity_ambiguous",
                    label=label,
                    entity_id=eid,
                    properties=props,
                    meta=meta,
                    source_id=str(ent.get("source_id") or ""),
                    candidate_scores=(
                        [{"id": decision.matched_id, "score": decision.score}]
                        if decision.matched_id is not None
                        else []
                    ),
                    policy=schema.get("pending_review_policy")
                    if isinstance(schema.get("pending_review_policy"), Mapping)
                    else None,
                    schema=schema,
                )
            )
        elif decision.outcome == "rejected":
            rejected.append(
                make_rejected(
                    reason="low_similarity",
                    label=label,
                    entity_id=eid,
                    properties=props,
                    meta=meta,
                    source_id=str(ent.get("source_id") or ""),
                    score=decision.score,
                    matched_id=decision.matched_id,
                )
            )

    return BatchObservation(
        meta=meta,
        ok_entity_count=len(pre.ok_entities),
        ok_relationship_count=len(pre.ok_relationships),
        schema_pending_count=len(pre.pending),
        er_pending_count=len(er_pending),
        rejected_count=len(rejected),
        unmatched_count=unmatched,
        active_merge_count=active_merge,
        index_record_count=len(index_records),
        er_decisions=er_decisions,
        schema_pending=list(pre.pending),
        er_pending=er_pending,
        rejected=rejected,
        index_records=index_records,
        pre_er=pre,
    )


def build_oneshot_workflow(
    *,
    backend: str,
    run_id: str,
    tenant_id: str = "demo",
    store_id: str | None = None,
    ontology_version: str = PILOT_ONTOLOGY_VERSION,
    source_version: str = "",
) -> dict[str, Any]:
    """Workflow (not Cron) that refs Stage1 template for a single pilot batch."""
    if backend == "hydra":
        template = HYDRA_TEMPLATE_NAME
    elif backend == "puppy":
        template = PUPPY_TEMPLATE_NAME
    else:
        raise BatchRunError(f"unsupported backend for oneshot workflow: {backend!r}")

    resolved_store = store_id or backend
    return {
        "apiVersion": "argoproj.io/v1alpha1",
        "kind": "Workflow",
        "metadata": {
            "generateName": f"loom-{backend}-once-",
            "namespace": LOOM_WORKFLOW_NS,
            "labels": {
                "app.kubernetes.io/part-of": "loom",
                "loom.didim.app/backend": backend,
                "loom.didim.app/batch": "once",
            },
        },
        "spec": {
            "serviceAccountName": PILOT_SERVICE_ACCOUNT,
            "workflowTemplateRef": {"name": template},
            "arguments": {
                "parameters": [
                    {"name": "run_id", "value": run_id},
                    {"name": "tenant_id", "value": tenant_id},
                    {"name": "store_id", "value": resolved_store},
                    {"name": "ontology_version", "value": ontology_version},
                    {"name": "source_version", "value": source_version},
                    {"name": "backend", "value": backend},
                ],
            },
        },
    }


def build_pipeline_service_account() -> dict[str, Any]:
    """ServiceAccount referenced by WorkflowTemplate / oneshot Workflow."""
    return {
        "apiVersion": "v1",
        "kind": "ServiceAccount",
        "metadata": {
            "name": PILOT_SERVICE_ACCOUNT,
            "namespace": LOOM_WORKFLOW_NS,
            "labels": {"app.kubernetes.io/part-of": "loom"},
        },
    }
