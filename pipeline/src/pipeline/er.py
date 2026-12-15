"""Entity resolution: id_keys → name → embedding; hard conflict forbids Active merge."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

# ROADMAP 결정 로그: ER 중간 밴드 유사도 임계 ≈ 0.75
ER_HIGH_SIMILARITY = 0.75


@dataclass(frozen=True)
class ActiveCandidate:
    """Existing Active (or index) entity considered for merge."""

    id: str
    label: str
    properties: Mapping[str, Any]
    embedding: Sequence[float] | None = None


@dataclass(frozen=True)
class ErDecision:
    """ER outcome for one incoming entity against Active candidates."""

    outcome: str  # active_merge | hard_conflict | unmatched
    allow_active_merge: bool
    matched_id: str | None = None
    match_via: str | None = None  # id_keys | name | embedding
    score: float | None = None
    reason: str | None = None


def _id_key_values(
    label: str,
    properties: Mapping[str, Any],
    *,
    schema: Mapping[str, Any],
) -> tuple[str, ...]:
    entities = schema.get("entities") or {}
    spec = entities.get(label) or {}
    id_keys = list(spec.get("id_keys") or ())
    if not id_keys:
        raise ValueError(f"entities[{label!r}] missing id_keys")
    values: list[str] = []
    for key in id_keys:
        if key not in properties or properties[key] is None or properties[key] == "":
            raise ValueError(f"missing id_keys value {key!r} for {label}")
        values.append(str(properties[key]))
    return tuple(values)


def _normalize_name(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().casefold()
    return text or None


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b) or not a:
        raise ValueError("embedding length mismatch or empty")
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b, strict=True):
        fx = float(x)
        fy = float(y)
        dot += fx * fy
        na += fx * fx
        nb += fy * fy
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


def resolve_entity(
    incoming: Mapping[str, Any],
    active_candidates: Sequence[ActiveCandidate],
    *,
    schema: Mapping[str, Any],
    high_similarity: float = ER_HIGH_SIMILARITY,
) -> ErDecision:
    """Resolve one entity: id_keys first, then name, then embedding.

    Hard conflict (name/embedding hit with different ``id_keys``) sets
    ``allow_active_merge=False`` — vector alone must not Active-merge over keys.
    """
    label = str(incoming["type"])
    props = dict(incoming.get("properties") or {})
    incoming_keys = _id_key_values(label, props, schema=schema)
    incoming_name = _normalize_name(props.get("name"))
    incoming_emb = incoming.get("embedding")

    same_label = [c for c in active_candidates if c.label == label]

    # 1) id_keys exact match → Active merge
    for cand in same_label:
        cand_keys = _id_key_values(cand.label, cand.properties, schema=schema)
        if cand_keys == incoming_keys:
            return ErDecision(
                outcome="active_merge",
                allow_active_merge=True,
                matched_id=cand.id,
                match_via="id_keys",
            )

    # 2) name lexical candidates with conflicting id_keys → hard conflict
    if incoming_name is not None:
        for cand in same_label:
            cand_name = _normalize_name(cand.properties.get("name"))
            if cand_name is None or cand_name != incoming_name:
                continue
            cand_keys = _id_key_values(cand.label, cand.properties, schema=schema)
            if cand_keys != incoming_keys:
                return ErDecision(
                    outcome="hard_conflict",
                    allow_active_merge=False,
                    matched_id=cand.id,
                    match_via="name",
                    reason="identity_ambiguous",
                )

    # 3) high embedding similarity with conflicting id_keys → hard conflict
    if incoming_emb is not None:
        best: tuple[ActiveCandidate, float] | None = None
        for cand in same_label:
            if cand.embedding is None:
                continue
            score = cosine_similarity(incoming_emb, cand.embedding)
            if score < high_similarity:
                continue
            if best is None or score > best[1]:
                best = (cand, score)
        if best is not None:
            cand, score = best
            cand_keys = _id_key_values(cand.label, cand.properties, schema=schema)
            if cand_keys != incoming_keys:
                return ErDecision(
                    outcome="hard_conflict",
                    allow_active_merge=False,
                    matched_id=cand.id,
                    match_via="embedding",
                    score=score,
                    reason="identity_ambiguous",
                )

    # 4) no merge target — caller may treat as new Active (not merge-into)
    return ErDecision(outcome="unmatched", allow_active_merge=True)
