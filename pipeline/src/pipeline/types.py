"""Shared pipeline value types (ARCHITECTURE §5.1 · §5.3)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol


@dataclass(frozen=True)
class BatchMeta:
    """ARCHITECTURE §5.1 batch metadata.

    ``store_id`` is the Hydra/PG write scope. ``tenant_id`` is optional
    membership meta for observation/logs (not a graph/PG isolation key).
    """

    run_id: str
    store_id: str
    ontology_version: str
    backend: str
    source_version: str
    started_at: str
    tenant_id: str | None = None


@dataclass(frozen=True)
class ExtractedEntity:
    type: str
    properties: dict[str, Any]


@dataclass(frozen=True)
class ExtractedRelationship:
    type: str
    from_type: str
    from_keys: dict[str, Any]
    to_type: str
    to_keys: dict[str, Any]
    properties: dict[str, Any] = field(default_factory=dict)


@dataclass
class ExtractPayload:
    """ARCHITECTURE §5.3 extract payload (pre-tenant stamp)."""

    entities: list[ExtractedEntity]
    relationships: list[ExtractedRelationship]
    review: list[dict[str, Any]] = field(default_factory=list)  # {raw_type, payload} → evidence_review


class LlmExtractor(Protocol):
    """Ollama (or test double) JSON extract against ``extract_schema``."""

    def extract(self, *, text: str, schema: dict[str, Any]) -> ExtractPayload: ...


class TaskExtractor(Protocol):
    """주어 고정 과업(``fields._llm``) 추출기 (ARCHITECTURE §4 H3)."""

    def extract_task(self, *, text: str, task: Mapping[str, Any], schema: Mapping[str, Any]) -> ExtractPayload: ...


@dataclass
class PendingReviewRecord:
    fingerprint: str
    reason: str
    raw_type: str
    payload: dict[str, Any]
    run_id: str
    store_id: str
    ontology_version: str
    source_id: str
    created_at: str
    write_intent: dict[str, Any] = field(default_factory=dict)
    tenant_id: str | None = None


@dataclass
class NormalizeResult:
    ok_entities: list[dict[str, Any]]
    ok_relationships: list[dict[str, Any]]
    pending: list[PendingReviewRecord]
