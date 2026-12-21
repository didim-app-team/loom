"""Entity resolution: id_keys → name → embedding bands; hard conflict forbids Active merge."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

# ROADMAP 결정 로그: 중간 밴드 상한 ≈ 0.75, 하한 0.55 (구현 시 분리)
ER_HIGH_SIMILARITY = 0.75
ER_LOW_SIMILARITY = 0.55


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

    outcome: str  # active_merge | hard_conflict | mid_band | rejected | unmatched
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


def _is_distinct(
    label: str,
    incoming: Mapping[str, Any],
    candidate: Mapping[str, Any],
    *,
    schema: Mapping[str, Any],
) -> bool:
    """``extract_hints.er_distinct_by`` 속성이 양쪽에 있고 다르면 같은 이름이어도 다른 개체."""
    hints = ((schema.get("entities") or {}).get(label) or {}).get("extract_hints") or {}
    for attr in hints.get("er_distinct_by") or ():
        a, b = incoming.get(attr), candidate.get(attr)
        if a not in (None, "") and b not in (None, "") and str(a) != str(b):
            return True
    return False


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
    low_similarity: float = ER_LOW_SIMILARITY,
) -> ErDecision:
    """Resolve one entity: id_keys first, then name, then embedding bands.

    Embedding bands (best same-label candidate with embedding):
    - ``score >= high`` + different ``id_keys`` → ``hard_conflict`` / ``identity_ambiguous``
    - ``low <= score < high`` → ``mid_band`` / ``identity_ambiguous`` (ER Pending)
    - ``score < low`` → ``rejected`` (``loom.rejected``)
    Hard conflict / mid band never Active-merge on vector alone.
    """
    if not (0.0 <= low_similarity < high_similarity <= 1.0):
        raise ValueError("require 0 <= low_similarity < high_similarity <= 1")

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
            if _is_distinct(label, props, cand.properties, schema=schema):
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

    # 3) embedding bands (best score among same-label candidates with embeddings)
    if incoming_emb is not None:
        best: tuple[ActiveCandidate, float] | None = None
        for cand in same_label:
            if cand.embedding is None:
                continue
            score = cosine_similarity(incoming_emb, cand.embedding)
            if best is None or score > best[1]:
                best = (cand, score)
        if best is not None:
            cand, score = best
            cand_keys = _id_key_values(cand.label, cand.properties, schema=schema)
            if cand_keys == incoming_keys:
                return ErDecision(
                    outcome="active_merge",
                    allow_active_merge=True,
                    matched_id=cand.id,
                    match_via="id_keys",
                    score=score,
                )
            if score >= high_similarity:
                return ErDecision(
                    outcome="hard_conflict",
                    allow_active_merge=False,
                    matched_id=cand.id,
                    match_via="embedding",
                    score=score,
                    reason="identity_ambiguous",
                )
            if score >= low_similarity:
                return ErDecision(
                    outcome="mid_band",
                    allow_active_merge=False,
                    matched_id=cand.id,
                    match_via="embedding",
                    score=score,
                    reason="identity_ambiguous",
                )
            return ErDecision(
                outcome="rejected",
                allow_active_merge=False,
                matched_id=cand.id,
                match_via="embedding",
                score=score,
                reason="low_similarity",
            )

    # 4) no merge/band target — new Active candidate
    return ErDecision(outcome="unmatched", allow_active_merge=True)
