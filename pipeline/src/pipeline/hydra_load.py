"""Hydra 적재 (소스 무관): ingest → pre-ER → ER(Hydra 후보) → Active MERGE.

id_keys 일치는 물리 id가 같아 MERGE가 곧 병합이고, 같은 라벨·같은 이름·다른 id_keys는
``identity_ambiguous``로 ER Pending에 두며 적재하지 않는다 (ARCHITECTURE §4).
"""

from __future__ import annotations

import argparse
import json
import os
from contextlib import ExitStack
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from compiler.compile import compile_artifacts
from compiler.load import load_catalog, load_ontology
from pipeline.active import (
    _entity_id_keys,
    _keys_from_properties,
    confirm_from_er,
    confirm_manual,
    plan_active_merge,
)
from pipeline.er import ActiveCandidate, resolve_entity
from pipeline.er_pending import ErPendingRecord, make_er_pending
from pipeline.hydra_client import (
    DEFAULT_BATCH_SIZE,
    MAX_HYDRA_BATCH_ITEMS,
    HydraClient,
    apply_pending_review,
    apply_plan,
    decode_rows,
)
from pipeline.hydra_path import load_ingest_jsonl, run_hydra_pre_er
from pipeline.er_assist import ollama_chat
from pipeline.ingest import IngestDocument
from pipeline.llm_extract import TaskLlmExtractor
from pipeline.loom_index import entity_stable_id
from pipeline.paths import tenant_ontology_path, tenant_store_path
from pipeline.types import BatchMeta, PendingReviewRecord, TaskExtractor

_ZERO = {"entities": 0, "relationships": 0}


@dataclass
class HydraLoadResult:
    written: dict[str, int] = field(default_factory=lambda: dict(_ZERO))
    planned: dict[str, int] = field(default_factory=lambda: dict(_ZERO))
    er_pending: list[dict[str, Any]] = field(default_factory=list)
    dropped_relationships: int = 0
    pending_count: int = 0
    pending: list[PendingReviewRecord] = field(default_factory=list)
    pending_written: int = 0
    er_pending_written: int = 0
    er_pending_cleared: int = 0
    er_manual_active: int = 0
    er_rejected_skipped: int = 0


def _candidates(
    client: Any,
    entities: Sequence[Mapping[str, Any]],
    *,
    schema: Mapping[str, Any],
) -> dict[str, list[ActiveCandidate]]:
    """Existing same-name nodes per label (skips ``extract_hints.er_name_match: false``)."""
    names: dict[str, set[str]] = {}
    for ent in entities:
        hints = (schema["entities"].get(str(ent["type"])) or {}).get("extract_hints") or {}
        if hints.get("er_name_match") is False:
            continue
        name = (ent.get("properties") or {}).get("name")
        if name:
            names.setdefault(str(ent["type"]), set()).add(str(name))
    out: dict[str, list[ActiveCandidate]] = {}
    for label, wanted in names.items():
        id_keys = _entity_id_keys(label, schema)
        distinct = [a for a in ((schema["entities"].get(label) or {}).get("extract_hints") or {}).get("er_distinct_by") or () if a not in id_keys]
        columns = [*id_keys, "name", *distinct]
        cols = ", ".join(f"n.{c}" for c in columns)
        ordered = sorted(wanted)
        for start in range(0, len(ordered), DEFAULT_BATCH_SIZE):
            chunk = ordered[start : start + DEFAULT_BATCH_SIZE]
            skip = 0
            while True:
                result = client.query(
                    f"MATCH (n:{label}) WHERE n.name IN $names RETURN {cols} ORDER BY n.id SKIP $skip LIMIT {MAX_HYDRA_BATCH_ITEMS}",
                    {"names": chunk, "skip": skip},
                )
                rows = decode_rows(result)
                for row in rows:
                    props = dict(zip(columns, row))
                    out.setdefault(label, []).append(
                        ActiveCandidate(
                            id=f"{label}:{'|'.join(str(props[k]) for k in id_keys)}",
                            label=label,
                            properties=props,
                        )
                    )
                if len(rows) < MAX_HYDRA_BATCH_ITEMS:
                    break
                skip += MAX_HYDRA_BATCH_ITEMS
    return out


def _key_tuple(label: str, props: Mapping[str, Any], schema: Mapping[str, Any]) -> tuple[Any, ...]:
    keys = _keys_from_properties(label, dict(props), schema=schema)
    return (label, *(keys[k] for k in _entity_id_keys(label, schema)))


def run_hydra_load(
    documents: Sequence[IngestDocument | Mapping[str, Any]],
    *,
    schema: Mapping[str, Any],
    meta: BatchMeta,
    client: Any,
    templates: Mapping[str, Any] | None = None,
    pending_review_template: str | None = None,
    dry_run: bool = False,
    task_llm: TaskExtractor | None = None,
    er_writer: Callable[[list[ErPendingRecord]], int] | None = None,
    er_clear: Callable[[list[str]], int] | None = None,
    er_decisions: Mapping[str, str] | None = None,
) -> HydraLoadResult:
    pre = run_hydra_pre_er(
        documents,
        schema=schema,
        meta=meta,
        llm=None,
        task_llm=task_llm,
        pending_review_template=pending_review_template,
    )
    res = HydraLoadResult(pending_count=len(pre.pending), pending=list(pre.pending))
    if pending_review_template and pre.pending and not dry_run:
        res.pending_written = apply_pending_review(client, pre.pending, pending_review_template)
    candidates = _candidates(client, pre.ok_entities, schema=schema)

    confirmed = []
    er_records = []
    for ent in pre.ok_entities:
        label = str(ent["type"])
        decision = resolve_entity(ent, candidates.get(label, []), schema=schema)
        if decision.allow_active_merge:
            confirmed.append(confirm_from_er(ent, decision=decision, schema=schema))
            continue
        props = dict(ent.get("properties") or {})
        review = (er_decisions or {}).get(entity_stable_id(label, props, schema=schema))
        if review == "Active":
            confirmed.append(confirm_manual(ent, schema=schema, reason=decision.reason))
            res.er_manual_active += 1
            continue
        if review == "Rejected":
            res.er_rejected_skipped += 1
            continue
        er_records.append(
            make_er_pending(
                reason=decision.reason or "identity_ambiguous",
                label=label,
                entity_id=entity_stable_id(label, props, schema=schema),
                properties=props,
                meta=meta,
                source_id=str(ent.get("source_id") or ""),
                candidate_scores=[{"matched_id": decision.matched_id, "outcome": decision.outcome, "score": decision.score}],
                schema=schema,
            )
        )
        res.er_pending.append(
            {
                "reason": decision.reason or "identity_ambiguous",
                "label": label,
                "properties": props,
                "outcome": decision.outcome,
                "matched_id": decision.matched_id,
                "score": decision.score,
            }
        )

    if er_writer and er_records and not dry_run:
        res.er_pending_written = er_writer(er_records)
    if er_clear and confirmed and not dry_run:
        res.er_pending_cleared = er_clear(
            sorted({entity_stable_id(str(c.entity["type"]), c.entity["properties"], schema=schema) for c in confirmed})
        )

    keys = {_key_tuple(str(c.entity["type"]), c.entity["properties"], schema) for c in confirmed}
    rels = []
    for rel in pre.ok_relationships:
        ends = (
            _key_tuple(str(rel["from_type"]), rel["from_keys"], schema),
            _key_tuple(str(rel["to_type"]), rel["to_keys"], schema),
        )
        if all(e in keys for e in ends):
            rels.append(rel)
        else:
            res.dropped_relationships += 1

    if not confirmed:
        return res
    plan = plan_active_merge(
        confirmed,
        rels,
        templates=templates or {"entities": {c.entity["type"]: "" for c in confirmed}, "relationships": {r["type"]: "" for r in rels}},
        schema=schema,
        meta=meta,
    )
    res.planned = {
        "entities": sum(len(b.params["rows"]) for b in plan.entity_batches.values()),
        "relationships": sum(len(b.params["rows"]) for b in plan.relationship_batches.values()),
    }
    if not dry_run:
        res.written = apply_plan(client, plan)
    return res


def _make_client(args: argparse.Namespace) -> HydraClient:
    return HydraClient(args.hydra_url, token=os.environ.get(args.token_env, ""))


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Hydra load: ingest.jsonl → ER → Active MERGE")
    p.add_argument("--ingest", default="/work/ingest.jsonl")
    p.add_argument("--out-dir", default="/work")
    p.add_argument("--run-id", default="")
    p.add_argument("--tenant-id", default="dart")
    p.add_argument("--store-id", default="")
    p.add_argument("--ontology-version", default="0.1.0")
    p.add_argument("--source-version", default="")
    p.add_argument("--backend", default="hydra")
    p.add_argument("--ontology", default="")
    p.add_argument("--catalog", default="")
    p.add_argument("--hydra-url", default=os.environ.get("HYDRA_URL", "http://hydradb:8443"))
    p.add_argument("--token-env", default="HYDRA_AUTH_TOKEN")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--llm-model", default="", help="주어 고정 과업(fields._llm) 추출 모델 (없으면 과업 행 건너뜀)")
    p.add_argument("--llm-host", default=os.environ.get("OLLAMA_HOST", "http://localhost:11434"))
    p.add_argument("--loom-dsn", default=os.environ.get("LOOM_PG_DSN", ""), help="ER 보류 → Postgres loom.er_pending (없으면 로컬 er_pending.json만)")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    store_id_arg = args.store_id or args.backend
    catalog = load_catalog(args.catalog or tenant_store_path(args.tenant_id, store_id_arg, "catalog.yaml"))
    ontology = load_ontology(args.ontology or tenant_ontology_path(args.tenant_id))
    artifacts = compile_artifacts(ontology, catalog)
    templates = artifacts.get("hydra_load_templates") or {}
    meta = BatchMeta(
        run_id=args.run_id,
        store_id=str(catalog.get("store_id") or store_id_arg),
        ontology_version=args.ontology_version,
        backend=args.backend,
        source_version=args.source_version,
        started_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        tenant_id=args.tenant_id,
    )
    er_writer = er_clear = er_decisions = None
    if args.loom_dsn and not args.dry_run:
        import time

        import psycopg

        from pipeline.loom_pg import clear_resolved, fetch_er_decisions, upsert_er_pending

        def _with_conn(fn):
            for attempt in range(3):
                try:
                    with psycopg.connect(args.loom_dsn) as conn:
                        return fn(conn)
                except psycopg.OperationalError:
                    if attempt == 2:
                        raise
                    time.sleep(1.0)

        er_decisions = _with_conn(lambda c: fetch_er_decisions(c, meta.store_id))
        er_writer = lambda records: _with_conn(lambda c: upsert_er_pending(c, records))  # noqa: E731
        er_clear = lambda ids: _with_conn(lambda c: clear_resolved(c, meta.store_id, ids))  # noqa: E731
    res = run_hydra_load(
        load_ingest_jsonl(args.ingest),
        schema=artifacts["extract_schema"],
        meta=meta,
        client=_make_client(args),
        templates=templates.get("templates"),
        pending_review_template=(templates.get("templates") or {}).get("pending_review"),
        dry_run=args.dry_run,
        task_llm=TaskLlmExtractor(ollama_chat(args.llm_host, args.llm_model, num_predict=2000)) if args.llm_model else None,
        er_writer=er_writer,
        er_clear=er_clear,
        er_decisions=er_decisions,
    )
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    summary = {
        "run_id": meta.run_id,
        "dry_run": args.dry_run,
        "written": res.written,
        "planned": res.planned,
        "er_pending_count": len(res.er_pending),
        "dropped_relationships": res.dropped_relationships,
        "pending_count": res.pending_count,
        "pending_written": res.pending_written,
        "er_pending_written": res.er_pending_written,
        "er_pending_cleared": res.er_pending_cleared,
        "er_manual_active": res.er_manual_active,
        "er_rejected_skipped": res.er_rejected_skipped,
    }
    (out / "hydra_load.json").write_text(json.dumps(summary, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "er_pending.json").write_text(json.dumps(res.er_pending, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "pending_review.jsonl").write_text("".join(json.dumps(asdict(p), ensure_ascii=False) + "\n" for p in res.pending), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
