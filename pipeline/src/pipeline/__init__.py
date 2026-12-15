"""Stage1 Pipeline — Hydra ingest/extract/normalize (pre-ER) and later ER paths."""

from pipeline.embed import EMBED_DIM, EMBED_MODEL_KEY, EmbedDimensionError, embed_text
from pipeline.er import (
    ER_HIGH_SIMILARITY,
    ER_LOW_SIMILARITY,
    ActiveCandidate,
    ErDecision,
    cosine_similarity,
    resolve_entity,
)
from pipeline.er_pending import ErPendingRecord, make_er_pending
from pipeline.hydra_path import HydraPreErResult, run_hydra_pre_er
from pipeline.ingest import IngestDocument, ingest_documents
from pipeline.index_sync import (
    IndexSyncCursor,
    IndexSyncError,
    IndexSyncPlan,
    IndexSyncResult,
    advance_cursor,
    apply_index_sync,
    plan_index_sync,
    replay_index_sync,
)
from pipeline.loom_index import (
    STORAGE_LOOM_INDEX,
    IndexRecord,
    build_context_text,
    index_entities_with_embeddings,
)
from pipeline.pg_target import (
    AURA_COMPAT_IMAGE,
    AURA_NS,
    AURA_PG_CLUSTER,
    AURA_POOLER_HOST,
    LOOM_SCHEMA,
    AuraPgObservation,
    CnpgInstallPlan,
    PgTarget,
    PgTargetError,
    assert_loom_table,
    loom_schema_ddl,
    parse_postgres_major,
    qualify_loom_table,
    resolve_pg_target,
)
from pipeline.rejected import STORAGE_REJECTED, RejectedRecord, make_rejected
from pipeline.storage_route import (
    STORAGE_ER_PENDING,
    STORAGE_PENDING_REVIEW,
    StorageMixError,
    route_reason,
)
from pipeline.types import BatchMeta, ExtractPayload

__all__ = [
    "AURA_COMPAT_IMAGE",
    "AURA_NS",
    "AURA_PG_CLUSTER",
    "AURA_POOLER_HOST",
    "ActiveCandidate",
    "AuraPgObservation",
    "BatchMeta",
    "CnpgInstallPlan",
    "EMBED_DIM",
    "EMBED_MODEL_KEY",
    "ER_HIGH_SIMILARITY",
    "ER_LOW_SIMILARITY",
    "EmbedDimensionError",
    "ErDecision",
    "ErPendingRecord",
    "ExtractPayload",
    "HydraPreErResult",
    "IndexRecord",
    "IndexSyncCursor",
    "IndexSyncError",
    "IndexSyncPlan",
    "IndexSyncResult",
    "IngestDocument",
    "LOOM_SCHEMA",
    "PgTarget",
    "PgTargetError",
    "RejectedRecord",
    "STORAGE_ER_PENDING",
    "STORAGE_LOOM_INDEX",
    "STORAGE_PENDING_REVIEW",
    "STORAGE_REJECTED",
    "StorageMixError",
    "advance_cursor",
    "apply_index_sync",
    "assert_loom_table",
    "build_context_text",
    "cosine_similarity",
    "embed_text",
    "index_entities_with_embeddings",
    "ingest_documents",
    "loom_schema_ddl",
    "make_er_pending",
    "make_rejected",
    "parse_postgres_major",
    "plan_index_sync",
    "qualify_loom_table",
    "replay_index_sync",
    "resolve_entity",
    "resolve_pg_target",
    "route_reason",
    "run_hydra_pre_er",
]
