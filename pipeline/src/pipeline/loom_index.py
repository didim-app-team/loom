"""Node + 1-hop context embedding → Postgres ``loom.nodes`` derived index intents."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from pipeline.embed import EMBED_MODEL_KEY, Embedder, OllamaEmbedder, embed_text, embed_texts
from pipeline.types import BatchMeta

STORAGE_LOOM_INDEX = "loom_index"


@dataclass
class IndexRecord:
    id: str
    label: str
    store_id: str
    status: str
    context_text: str
    embedding: list[float]
    embed_model_key: str
    source_version: str
    run_id: str
    ontology_version: str
    name: str | None
    updated_at: str
    write_intent: dict[str, Any] = field(default_factory=dict)


def entity_id_keys_map(
    label: str,
    properties: Mapping[str, Any],
    *,
    schema: Mapping[str, Any],
) -> dict[str, Any]:
    """Ontology ``id_keys`` property map for ``loom.nodes.id_keys`` / MCP ``keys``.

    Declaration order is preserved. Values are taken from ``properties`` as-is
    (not stringified) so jsonb round-trips match Active MERGE ``row.keys``.
    """
    entities = schema.get("entities") or {}
    spec = entities.get(label) or {}
    id_keys = list(spec.get("id_keys") or ())
    if not id_keys:
        raise ValueError(f"entities[{label!r}] missing id_keys")
    out: dict[str, Any] = {}
    for key in id_keys:
        if key not in properties or properties[key] is None or properties[key] == "":
            raise ValueError(f"missing id_keys value {key!r} for {label}")
        out[key] = properties[key]
    return out


def entity_graph_props(
    label: str,
    properties: Mapping[str, Any],
    *,
    schema: Mapping[str, Any],
) -> dict[str, Any]:
    """Ontology-declared load props for Active Hydra graph ``SET`` (MCP exact/bind).

    Projects only schema ``properties`` (declaration order), always including
    ``id_keys``. Extra / meta keys are dropped so they never become graph attrs.
    """
    entities = schema.get("entities") or {}
    spec = entities.get(label) or {}
    declared = spec.get("properties") or {}
    if not isinstance(declared, Mapping):
        raise ValueError(f"entities[{label!r}].properties must be a mapping")
    keys = entity_id_keys_map(label, properties, schema=schema)
    out: dict[str, Any] = {}
    for name in declared:
        if name in keys:
            out[name] = keys[name]
            continue
        if name not in properties or properties[name] is None or properties[name] == "":
            continue
        out[name] = properties[name]
    # id_keys may be absent from declared map only if schema is broken; still force.
    for key, value in keys.items():
        out[key] = value
    return out


def entity_stable_id(
    label: str,
    properties: Mapping[str, Any],
    *,
    schema: Mapping[str, Any],
) -> str:
    """Stable graph/index id from label + ``id_keys`` values."""
    keys = entity_id_keys_map(label, properties, schema=schema)
    parts = [str(v) for v in keys.values()]
    return f"{label}:{':'.join(parts)}"


def _entity_key_tuple(
    label: str,
    keys: Mapping[str, Any],
    *,
    schema: Mapping[str, Any],
) -> tuple[str, ...]:
    entities = schema.get("entities") or {}
    spec = entities.get(label) or {}
    id_keys = list(spec.get("id_keys") or ())
    return (label, *(str(keys[k]) for k in id_keys))


def _format_props(properties: Mapping[str, Any]) -> str:
    parts: list[str] = []
    for key in sorted(properties):
        value = properties[key]
        if value is None:
            continue
        parts.append(f"{key}={value}")
    return " ".join(parts)


def _format_entity_line(label: str, properties: Mapping[str, Any]) -> str:
    props = _format_props(properties)
    return f"{label} {props}".strip()


def _neighbor_line(
    *,
    rel_type: str,
    direction: str,
    neighbor_label: str,
    neighbor_props: Mapping[str, Any],
) -> str:
    arrow = "->" if direction == "out" else "<-"
    return f"{rel_type} {arrow} {_format_entity_line(neighbor_label, neighbor_props)}"


def build_context_text(
    entity: Mapping[str, Any],
    *,
    relationships: Sequence[Mapping[str, Any]],
    entities: Sequence[Mapping[str, Any]],
    schema: Mapping[str, Any],
) -> str:
    """Node property text plus 1-hop relationship + neighbor text."""
    label = str(entity["type"])
    props = dict(entity.get("properties") or {})
    self_key = _entity_key_tuple(label, props, schema=schema)

    by_key: dict[tuple[str, ...], Mapping[str, Any]] = {}
    for ent in entities:
        elabel = str(ent["type"])
        eprops = dict(ent.get("properties") or {})
        by_key[_entity_key_tuple(elabel, eprops, schema=schema)] = ent

    lines = [_format_entity_line(label, props)]
    for rel in relationships:
        rel_type = str(rel["type"])
        from_type = str(rel["from_type"])
        to_type = str(rel["to_type"])
        from_keys = dict(rel.get("from_keys") or {})
        to_keys = dict(rel.get("to_keys") or {})
        from_key = _entity_key_tuple(from_type, from_keys, schema=schema)
        to_key = _entity_key_tuple(to_type, to_keys, schema=schema)

        if self_key == from_key:
            neighbor = by_key.get(to_key)
            neighbor_props = (
                dict(neighbor.get("properties") or {}) if neighbor is not None else to_keys
            )
            lines.append(
                _neighbor_line(
                    rel_type=rel_type,
                    direction="out",
                    neighbor_label=to_type,
                    neighbor_props=neighbor_props,
                )
            )
        elif self_key == to_key:
            neighbor = by_key.get(from_key)
            neighbor_props = (
                dict(neighbor.get("properties") or {})
                if neighbor is not None
                else from_keys
            )
            lines.append(
                _neighbor_line(
                    rel_type=rel_type,
                    direction="in",
                    neighbor_label=from_type,
                    neighbor_props=neighbor_props,
                )
            )
    return "\n".join(lines)


def _stable_id_from_label_keys(
    label: str,
    keys: Mapping[str, Any],
    *,
    schema: Mapping[str, Any],
) -> str:
    return entity_stable_id(label, keys, schema=schema)


def collect_reembed_ids(
    *,
    changed_entity_ids: set[str] | None = None,
    changed_relationships: Sequence[Mapping[str, Any]] | None = None,
    entities: Sequence[Mapping[str, Any]],
    relationships: Sequence[Mapping[str, Any]],
    schema: Mapping[str, Any],
) -> set[str]:
    """Changed entities ∪ 1-hop neighbors (ARCHITECTURE §5.5 re-embed trigger).

    Relationship endpoint changes are treated as changed entities so both sides
    refresh context text that includes the edge.
    """
    seeds: set[str] = set(changed_entity_ids or ())
    for rel in changed_relationships or ():
        from_type = str(rel["from_type"])
        to_type = str(rel["to_type"])
        from_keys = dict(rel.get("from_keys") or {})
        to_keys = dict(rel.get("to_keys") or {})
        seeds.add(_stable_id_from_label_keys(from_type, from_keys, schema=schema))
        seeds.add(_stable_id_from_label_keys(to_type, to_keys, schema=schema))

    # Build adjacency from the current relationship snapshot.
    adj: dict[str, set[str]] = {}
    for rel in relationships:
        from_type = str(rel["from_type"])
        to_type = str(rel["to_type"])
        from_keys = dict(rel.get("from_keys") or {})
        to_keys = dict(rel.get("to_keys") or {})
        a = _stable_id_from_label_keys(from_type, from_keys, schema=schema)
        b = _stable_id_from_label_keys(to_type, to_keys, schema=schema)
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)

    # Ensure isolated entities appear in the map (no edges).
    for ent in entities:
        label = str(ent["type"])
        props = dict(ent.get("properties") or {})
        eid = entity_stable_id(label, props, schema=schema)
        adj.setdefault(eid, set())

    targets = set(seeds)
    for eid in seeds:
        targets |= adj.get(eid, set())
    return targets


def index_entities_with_embeddings(
    entities: Sequence[Mapping[str, Any]],
    *,
    relationships: Sequence[Mapping[str, Any]],
    schema: Mapping[str, Any],
    meta: BatchMeta,
    embedder: Embedder,
    status: str = "Active",
    updated_at: str | None = None,
    only_ids: set[str] | None = None,
) -> list[IndexRecord]:
    """Embed each entity (node + 1-hop) and emit ``loom.nodes`` upsert intents.

    Puppy / non-hydra backends have no vector index path (ARCHITECTURE §1.12).
    When ``only_ids`` is set, still build context from the full entity snapshot
    but emit upserts only for those ids (1-hop re-embed).
    """
    if meta.backend != "hydra":
        raise ValueError("index_entities_with_embeddings requires backend='hydra'")
    if status not in ("Active", "Pending"):
        raise ValueError("status must be 'Active' or 'Pending'")

    now = updated_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    records: list[IndexRecord] = []
    for entity in entities:
        label = str(entity["type"])
        props = dict(entity.get("properties") or {})
        entity_id = entity_stable_id(label, props, schema=schema)
        if only_ids is not None and entity_id not in only_ids:
            continue
        context = build_context_text(
            entity,
            relationships=relationships,
            entities=entities,
            schema=schema,
        )
        embedding = embed_text(context, embedder=embedder)
        id_keys = entity_id_keys_map(label, props, schema=schema)
        row = {
            "store_id": meta.store_id,
            "id": entity_id,
            "label": label,
            "id_keys": id_keys,
            "name": props.get("name"),
            "status": status,
            "embedding": embedding,
            "embed_model_key": EMBED_MODEL_KEY,
            "context_text": context,
            "source_version": meta.source_version,
            "run_id": meta.run_id,
            "ontology_version": meta.ontology_version,
            "updated_at": now,
        }
        write_intent: dict[str, Any] = {
            "storage": STORAGE_LOOM_INDEX,
            "nodes_upsert": {"table": "loom.nodes", "row": row},
        }
        records.append(
            IndexRecord(
                id=entity_id,
                label=label,
                store_id=meta.store_id,
                status=status,
                context_text=context,
                embedding=embedding,
                embed_model_key=EMBED_MODEL_KEY,
                source_version=meta.source_version,
                run_id=meta.run_id,
                ontology_version=meta.ontology_version,
                name=props.get("name") if isinstance(props.get("name"), str) else None,
                updated_at=now,
                write_intent=write_intent,
            )
        )
    return records


def reembed_affected_entities(
    entities: Sequence[Mapping[str, Any]],
    *,
    relationships: Sequence[Mapping[str, Any]],
    schema: Mapping[str, Any],
    meta: BatchMeta,
    embedder: Embedder,
    changed_entity_ids: set[str] | None = None,
    changed_relationships: Sequence[Mapping[str, Any]] | None = None,
    status: str = "Active",
    updated_at: str | None = None,
) -> list[IndexRecord]:
    """Re-embed changed nodes and their 1-hop neighbors (Hydra-only)."""
    if meta.backend != "hydra":
        raise ValueError("reembed_affected_entities requires backend='hydra'")
    targets = collect_reembed_ids(
        changed_entity_ids=changed_entity_ids,
        changed_relationships=changed_relationships,
        entities=entities,
        relationships=relationships,
        schema=schema,
    )
    return index_entities_with_embeddings(
        entities,
        relationships=relationships,
        schema=schema,
        meta=meta,
        embedder=embedder,
        status=status,
        updated_at=updated_at,
        only_ids=targets,
    )


def _fetch_hydra_label_entities(
    client: Any,
    label: str,
    *,
    store_id: str,
    schema: Mapping[str, Any],
    limit: int = 0,
) -> list[dict[str, Any]]:
    from pipeline.hydra_client import MAX_HYDRA_BATCH_ITEMS, decode_rows

    spec = (schema.get("entities") or {}).get(label) or {}
    props_map = spec.get("properties") or {}
    cols = list(props_map.keys()) if isinstance(props_map, Mapping) else list(spec.get("id_keys") or ())
    if not cols:
        return []
    ret = ", ".join(f"n.{c}" for c in cols)
    entities: list[dict[str, Any]] = []
    skip = 0
    while True:
        page = MAX_HYDRA_BATCH_ITEMS if limit <= 0 else min(MAX_HYDRA_BATCH_ITEMS, max(0, limit - len(entities)))
        if page <= 0:
            break
        raw = client.query(
            f"MATCH (n:{label}) WHERE n.store_id = $store_id RETURN {ret} ORDER BY n.id SKIP $skip LIMIT {page}",
            {"store_id": store_id, "skip": skip},
        )
        rows = decode_rows(raw)
        for row in rows:
            props = {c: v for c, v in zip(cols, row) if v is not None and v != ""}
            try:
                entity_id_keys_map(label, props, schema=schema)
            except ValueError:
                continue
            entities.append({"type": label, "properties": props})
        if len(rows) < page or (limit > 0 and len(entities) >= limit):
            break
        skip += len(rows)
    return entities


def sync_hydra_active_index(
    *,
    client: Any,
    conn: Any = None,
    dsn: str = "",
    schema: Mapping[str, Any],
    meta: BatchMeta,
    embedder: Any,
    labels: Sequence[str] | None = None,
    limit_per_label: int = 0,
    batch_size: int = 64,
    force: bool = False,
    record_sink: Callable[[list[IndexRecord]], None] | None = None,
) -> dict[str, int]:
    """Read Active nodes from HydraDB, batch-embed, and upsert into ``loom.nodes``."""
    from contextlib import nullcontext
    from pipeline.loom_pg import fetch_indexed_active_ids, upsert_active_index

    if meta.backend != "hydra":
        raise ValueError("sync_hydra_active_index requires backend='hydra'")
    if conn is None and not dsn:
        raise ValueError("sync_hydra_active_index requires conn or dsn")

    def _open_conn() -> Any:
        if conn is not None:
            return nullcontext(conn)
        import time
        import psycopg

        for attempt in range(3):
            try:
                return psycopg.connect(dsn)
            except psycopg.OperationalError:
                if attempt == 2:
                    raise
                time.sleep(1.0)
        return psycopg.connect(dsn)

    embed_key = getattr(embedder, "model", EMBED_MODEL_KEY)
    if force:
        already: set[str] = set()
    else:
        with _open_conn() as c:
            already = fetch_indexed_active_ids(c, meta.store_id, embed_model_key=embed_key)
    target_labels = list(labels) if labels is not None else list((schema.get("entities") or {}).keys())

    stats = {"scanned": 0, "skipped": 0, "indexed": 0}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    pending_entities: list[tuple[str, dict[str, Any], str]] = []

    def flush() -> None:
        if not pending_entities:
            return
        texts = [ctx for _, _, ctx in pending_entities]
        vecs = embed_texts(texts, embedder=embedder, batch_size=batch_size)
        batch_records: list[IndexRecord] = []
        for (entity_id, ent, ctx), vec in zip(pending_entities, vecs):
            lbl = str(ent["type"])
            props = dict(ent["properties"])
            id_keys = entity_id_keys_map(lbl, props, schema=schema)
            row = {
                "store_id": meta.store_id,
                "id": entity_id,
                "label": lbl,
                "id_keys": id_keys,
                "name": props.get("name"),
                "status": "Active",
                "embedding": vec,
                "embed_model_key": embed_key,
                "context_text": ctx,
                "source_version": meta.source_version,
                "run_id": meta.run_id,
                "ontology_version": meta.ontology_version,
                "updated_at": now,
            }
            batch_records.append(
                IndexRecord(
                    id=entity_id,
                    label=lbl,
                    store_id=meta.store_id,
                    status="Active",
                    context_text=ctx,
                    embedding=vec,
                    embed_model_key=embed_key,
                    source_version=meta.source_version,
                    run_id=meta.run_id,
                    ontology_version=meta.ontology_version,
                    name=props.get("name") if isinstance(props.get("name"), str) else None,
                    updated_at=now,
                    write_intent={
                        "storage": STORAGE_LOOM_INDEX,
                        "nodes_upsert": {"table": "loom.nodes", "row": row},
                    },
                )
            )
        for attempt in range(4):
            try:
                with _open_conn() as c:
                    upsert_active_index(c, batch_records)
                    if hasattr(c, "commit"):
                        c.commit()
                break
            except Exception as exc:
                if conn is not None or attempt == 3 or "OperationalError" not in type(exc).__name__:
                    raise
                import time

                time.sleep(1.0)
        if record_sink is not None:
            record_sink(batch_records)
        stats["indexed"] += len(batch_records)
        pending_entities.clear()

    step = max(1, int(batch_size))
    for lbl in target_labels:
        if lbl not in (schema.get("entities") or {}):
            continue
        ents = _fetch_hydra_label_entities(
            client, lbl, store_id=meta.store_id, schema=schema, limit=limit_per_label
        )
        for ent in ents:
            stats["scanned"] += 1
            eid = entity_stable_id(lbl, ent["properties"], schema=schema)
            if eid in already:
                stats["skipped"] += 1
                continue
            ctx = _format_entity_line(lbl, ent["properties"])
            pending_entities.append((eid, ent, ctx))
            if len(pending_entities) >= step:
                flush()
    flush()
    return stats


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Hydra derived index (loom.nodes) builder / live sync")
    p.add_argument("--run-id", default="loom-index")
    p.add_argument("--tenant-id", default="dart")
    p.add_argument("--store-id", default="hydra")
    p.add_argument("--ontology-version", default="0.4.1")
    p.add_argument("--source-version", default="hydra-active")
    p.add_argument("--backend", default="hydra")
    p.add_argument("--ontology", default="")
    p.add_argument("--catalog", default="")
    p.add_argument("--ingest", default="")
    p.add_argument("--out-dir", default="/work")
    p.add_argument("--sync-hydra", action="store_true")
    p.add_argument("--hydra-url", default=os.environ.get("HYDRA_URL", "http://localhost:8443"))
    p.add_argument("--token-env", default="HYDRA_AUTH_TOKEN")
    p.add_argument("--loom-dsn", default=os.environ.get("LOOM_PG_DSN", ""))
    p.add_argument("--embed-host", default=os.environ.get("OLLAMA_HOST", "http://localhost:11434"))
    p.add_argument("--embed-model", default=EMBED_MODEL_KEY)
    p.add_argument("--labels", default="", help="Comma-separated entity labels (default: all hosted)")
    p.add_argument("--limit-per-label", type=int, default=0)
    p.add_argument("--batch-size", type=int, default=64)
    p.add_argument("--force", action="store_true")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    from compiler.compile import compile_artifacts
    from compiler.load import load_catalog, load_ontology
    from pipeline.hydra_client import HydraClient
    from pipeline.hydra_path import load_ingest_jsonl, run_hydra_pre_er
    from pipeline.paths import tenant_ontology_path, tenant_store_path

    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    store_id = args.store_id or args.backend
    catalog = load_catalog(args.catalog or tenant_store_path(args.tenant_id, store_id, "catalog.yaml"))
    ontology = load_ontology(args.ontology or tenant_ontology_path(args.tenant_id))
    artifacts = compile_artifacts(ontology, catalog)
    schema = artifacts["extract_schema"]
    meta = BatchMeta(
        run_id=args.run_id or "loom-index",
        store_id=str(catalog.get("store_id") or store_id),
        ontology_version=str(ontology.get("ontology_version") or args.ontology_version),
        backend=args.backend,
        source_version=args.source_version or "hydra-active",
        started_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        tenant_id=args.tenant_id,
    )
    embedder = OllamaEmbedder(args.embed_host, model=args.embed_model)

    if args.sync_hydra:
        if not args.loom_dsn:
            raise SystemExit("--sync-hydra requires --loom-dsn or LOOM_PG_DSN")
        labels = [x.strip() for x in args.labels.split(",") if x.strip()] or None
        client = HydraClient(args.hydra_url, token=os.environ.get(args.token_env, ""))
        stats = sync_hydra_active_index(
            client=client,
            dsn=args.loom_dsn,
            schema=schema,
            meta=meta,
            embedder=embedder,
            labels=labels,
            limit_per_label=args.limit_per_label,
            batch_size=args.batch_size,
            force=args.force,
        )
        print(json.dumps(stats, ensure_ascii=False))
        return 0

    ingest_path = Path(args.ingest or (Path(args.out_dir) / "ingest.jsonl"))
    pre = run_hydra_pre_er(load_ingest_jsonl(ingest_path), schema=schema, meta=meta)
    records = index_entities_with_embeddings(
        pre.ok_entities,
        relationships=pre.ok_relationships,
        schema=schema,
        meta=meta,
        embedder=embedder,
    )
    if args.loom_dsn:
        import psycopg
        from pipeline.loom_pg import upsert_active_index

        with psycopg.connect(args.loom_dsn) as conn:
            upsert_active_index(conn, records)
            conn.commit()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "loom_index.jsonl").write_text(
        "".join(json.dumps(asdict(r), ensure_ascii=False) + "\n" for r in records),
        encoding="utf-8",
    )
    print(json.dumps({"indexed": len(records)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
