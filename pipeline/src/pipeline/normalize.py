"""Normalize / validate extract payload against ``extract_schema``."""

from __future__ import annotations

from typing import Any, Mapping

from pipeline.pending import make_pending
from pipeline.types import (
    BatchMeta,
    ExtractPayload,
    NormalizeResult,
    PendingReviewRecord,
)

_SUPPORTED_TYPES: dict[str, type | tuple[type, ...]] = {
    "string": str,
    "bool": bool,
    "float": (int, float),
}


def _validate_entity(
    *,
    entity_type: str,
    properties: Mapping[str, Any],
    spec: Mapping[str, Any],
) -> str | None:
    """Return failure detail or ``None`` if ok."""
    prop_types: Mapping[str, str] = spec.get("properties") or {}
    required = list(spec.get("required_properties") or [])
    for key in required:
        if key not in properties or properties[key] is None or properties[key] == "":
            return f"missing required property {key!r}"
    for key, value in properties.items():
        if key not in prop_types:
            return f"unknown property {key!r}"
        expected = prop_types[key]
        py_type = _SUPPORTED_TYPES.get(expected)
        if py_type is None:
            return f"unsupported property type {expected!r} for {key!r}"
        if not isinstance(value, py_type) or (expected == "float" and isinstance(value, bool)):
            return f"property {key!r} expected {expected}, got {type(value).__name__}"
    return None


def normalize_extract(
    payload: ExtractPayload,
    *,
    schema: Mapping[str, Any],
    meta: BatchMeta,
    source_id: str,
    pending_review_template: str | None = None,
) -> NormalizeResult:
    entities_spec: Mapping[str, Any] = schema.get("entities") or {}
    rels_spec: Mapping[str, Any] = schema.get("relationships") or {}
    policy = schema.get("pending_review_policy")
    policy_map = policy if isinstance(policy, Mapping) else None

    ok_entities: list[dict[str, Any]] = []
    ok_relationships: list[dict[str, Any]] = []
    pending: list[PendingReviewRecord] = []

    for ent in payload.entities:
        if ent.type not in entities_spec:
            pending.append(
                make_pending(
                    reason="unknown_type",
                    raw_type=ent.type,
                    payload={"properties": ent.properties},
                    meta=meta,
                    source_id=source_id,
                    pending_review_template=pending_review_template,
                    policy=policy_map,
                )
            )
            continue
        err = _validate_entity(
            entity_type=ent.type,
            properties=ent.properties,
            spec=entities_spec[ent.type],
        )
        if err is not None:
            pending.append(
                make_pending(
                    reason="validation_failure",
                    raw_type=ent.type,
                    payload={"properties": ent.properties, "detail": err},
                    meta=meta,
                    source_id=source_id,
                    pending_review_template=pending_review_template,
                    policy=policy_map,
                )
            )
            continue
        ok_entities.append(
            {
                "type": ent.type,
                "properties": dict(ent.properties),
                "store_id": meta.store_id,
                "source_id": source_id,
            }
        )

    for rel in payload.relationships:
        if rel.type not in rels_spec:
            pending.append(
                make_pending(
                    reason="unknown_relationship",
                    raw_type=rel.type,
                    payload={
                        "from_type": rel.from_type,
                        "from_keys": rel.from_keys,
                        "to_type": rel.to_type,
                        "to_keys": rel.to_keys,
                        "properties": rel.properties,
                    },
                    meta=meta,
                    source_id=source_id,
                    pending_review_template=pending_review_template,
                    policy=policy_map,
                )
            )
            continue
        spec = rels_spec[rel.type]
        if rel.from_type != spec.get("from") or rel.to_type != spec.get("to"):
            pending.append(
                make_pending(
                    reason="validation_failure",
                    raw_type=rel.type,
                    payload={
                        "from_type": rel.from_type,
                        "to_type": rel.to_type,
                        "detail": "endpoint types do not match relationship schema",
                    },
                    meta=meta,
                    source_id=source_id,
                    pending_review_template=pending_review_template,
                    policy=policy_map,
                )
            )
            continue
        ok_relationships.append(
            {
                "type": rel.type,
                "from_type": rel.from_type,
                "from_keys": dict(rel.from_keys),
                "to_type": rel.to_type,
                "to_keys": dict(rel.to_keys),
                "properties": dict(rel.properties),
                "store_id": meta.store_id,
                "source_id": source_id,
            }
        )

    for item in payload.review:
        pending.append(
            make_pending(
                reason="evidence_review",
                raw_type=item["raw_type"],
                payload=item["payload"],
                meta=meta,
                source_id=source_id,
                pending_review_template=pending_review_template,
                policy=policy_map,
            )
        )

    return NormalizeResult(
        ok_entities=ok_entities,
        ok_relationships=ok_relationships,
        pending=pending,
    )
