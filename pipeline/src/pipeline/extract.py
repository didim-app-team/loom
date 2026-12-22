"""Extract path C — deterministic rules first, then optional LLM (DESIGN)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from pipeline.ingest import IngestDocument
from pipeline.types import (
    ExtractedEntity,
    ExtractedRelationship,
    ExtractPayload,
    LlmExtractor,
    TaskExtractor,
)

_META_FIELD_KEYS = frozenset({"type", "rel_type", "from_type", "to_type", "from_keys", "to_keys"})


@dataclass(frozen=True)
class RuleExtractHints:
    entity_aliases: Mapping[str, str]
    relationship_aliases: Mapping[str, str]
    relationship_candidates: Mapping[str, tuple[str, ...]] = ()  # type: ignore[assignment]
    relationship_endpoints: Mapping[str, tuple[str, str]] = ()  # type: ignore[assignment]

    @classmethod
    def from_schema(cls, schema: Mapping[str, Any]) -> RuleExtractHints:
        entity_aliases: dict[str, str] = {}
        for name, spec in (schema.get("entities") or {}).items():
            hints = spec.get("extract_hints") or {}
            for alias in hints.get("aliases") or ():
                if isinstance(alias, str) and alias:
                    entity_aliases[alias.lower()] = name
        for name in (schema.get("entities") or {}):
            entity_aliases[name.lower()] = name

        rel_aliases: dict[str, str] = {}
        rel_cands: dict[str, list[str]] = {}
        rel_endpoints: dict[str, tuple[str, str]] = {}
        for name, spec in (schema.get("relationships") or {}).items():
            rel_endpoints[name] = (str(spec.get("from") or ""), str(spec.get("to") or ""))
            rel_cands.setdefault(name.lower(), []).append(name)
            hints = spec.get("extract_hints") or {}
            for alias in hints.get("aliases") or ():
                if isinstance(alias, str) and alias:
                    rel_aliases[alias.lower()] = name
                    if name not in rel_cands.setdefault(alias.lower(), []):
                        rel_cands[alias.lower()].append(name)
        for name in (schema.get("relationships") or {}):
            rel_aliases[name.lower()] = name

        return cls(
            entity_aliases=entity_aliases,
            relationship_aliases=rel_aliases,
            relationship_candidates={k: tuple(v) for k, v in rel_cands.items()},
            relationship_endpoints=rel_endpoints,
        )

    def resolve_entity_type(self, raw: str) -> str | None:
        if not isinstance(raw, str) or not raw:
            return None
        return self.entity_aliases.get(raw.lower())

    def resolve_relationship_type(
        self,
        raw: str,
        *,
        from_type: str | None = None,
        to_type: str | None = None,
    ) -> str | None:
        if not isinstance(raw, str) or not raw:
            return None
        key = raw.lower()
        cands = self.relationship_candidates.get(key) or ()
        if from_type and to_type and cands:
            for cand in cands:
                if cand.lower() == key and self.relationship_endpoints.get(cand) == (from_type, to_type):
                    return cand
            for cand in cands:
                if self.relationship_endpoints.get(cand) == (from_type, to_type):
                    return cand
        return self.relationship_aliases.get(key)


def _entity_id_tuple(entity: ExtractedEntity, schema: Mapping[str, Any]) -> tuple[str, ...] | None:
    spec = (schema.get("entities") or {}).get(entity.type)
    if not spec:
        return (entity.type,)
    keys = []
    for key in spec.get("id_keys") or ():
        val = entity.properties.get(key)
        if val is None:
            return None
        keys.append(str(val))
    return (entity.type, *keys)


def _merge_entities(
    preferred: list[ExtractedEntity],
    secondary: list[ExtractedEntity],
    schema: Mapping[str, Any],
) -> list[ExtractedEntity]:
    by_key: dict[tuple[str, ...], ExtractedEntity] = {}
    order: list[tuple[str, ...]] = []
    for ent in preferred:
        key = _entity_id_tuple(ent, schema) or (ent.type, f"anon:{id(ent)}")
        if key not in by_key:
            order.append(key)
        by_key[key] = ent
    for ent in secondary:
        key = _entity_id_tuple(ent, schema) or (ent.type, f"anon:{id(ent)}")
        if key in by_key:
            continue
        order.append(key)
        by_key[key] = ent
    return [by_key[k] for k in order]


def _rule_extract(
    doc: IngestDocument,
    *,
    schema: Mapping[str, Any],
    hints: RuleExtractHints,
) -> ExtractPayload:
    fields = doc.fields
    entities: list[ExtractedEntity] = []
    relationships: list[ExtractedRelationship] = []

    raw_type = fields.get("type")
    if isinstance(raw_type, str) and raw_type:
        resolved = hints.resolve_entity_type(raw_type) or raw_type
        props = {
            k: v
            for k, v in fields.items()
            if k not in _META_FIELD_KEYS and not str(k).startswith("_")
        }
        entities.append(ExtractedEntity(type=resolved, properties=props))

    raw_rel = fields.get("rel_type")
    if isinstance(raw_rel, str) and raw_rel:
        from_type = fields.get("from_type")
        to_type = fields.get("to_type")
        from_keys = fields.get("from_keys") or {}
        to_keys = fields.get("to_keys") or {}
        if (
            isinstance(from_type, str)
            and isinstance(to_type, str)
            and isinstance(from_keys, Mapping)
            and isinstance(to_keys, Mapping)
        ):
            resolved_from = hints.resolve_entity_type(from_type) or from_type
            resolved_to = hints.resolve_entity_type(to_type) or to_type
            resolved_rel = (
                hints.resolve_relationship_type(raw_rel, from_type=resolved_from, to_type=resolved_to)
                or raw_rel
            )
            relationships.append(
                ExtractedRelationship(
                    type=resolved_rel,
                    from_type=resolved_from,
                    from_keys=dict(from_keys),
                    to_type=resolved_to,
                    to_keys=dict(to_keys),
                    properties={
                        k: v
                        for k, v in fields.items()
                        if k not in _META_FIELD_KEYS and not str(k).startswith("_")
                    },
                )
            )

    return ExtractPayload(entities=entities, relationships=relationships)


def extract_from_document(
    doc: IngestDocument,
    *,
    schema: Mapping[str, Any],
    llm: LlmExtractor | None,
    task_llm: TaskExtractor | None = None,
) -> ExtractPayload:
    """Rule extract first; LLM fills gaps. Rules win on the same id_keys. ``fields._llm`` rows go to ``task_llm`` only."""
    review = doc.fields.get("_review")
    if isinstance(review, Mapping):
        return ExtractPayload(entities=[], relationships=[], review=[dict(review)])
    task = doc.fields.get("_llm")
    if isinstance(task, Mapping):
        if task_llm is None:
            return ExtractPayload(entities=[], relationships=[])
        return task_llm.extract_task(text=doc.text, task=task, schema=schema)
    hints = RuleExtractHints.from_schema(schema)
    ruled = _rule_extract(doc, schema=schema, hints=hints)
    if llm is None or not doc.text.strip():
        return ruled

    llm_payload = llm.extract(text=doc.text, schema=dict(schema))
    return ExtractPayload(
        entities=_merge_entities(ruled.entities, llm_payload.entities, schema),
        relationships=[*ruled.relationships, *llm_payload.relationships],
    )
