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
)

_META_FIELD_KEYS = frozenset({"type", "rel_type", "from_type", "to_type", "from_keys", "to_keys"})


@dataclass(frozen=True)
class RuleExtractHints:
    entity_aliases: Mapping[str, str]
    relationship_aliases: Mapping[str, str]

    @classmethod
    def from_schema(cls, schema: Mapping[str, Any]) -> RuleExtractHints:
        entity_aliases: dict[str, str] = {}
        for name, spec in (schema.get("entities") or {}).items():
            entity_aliases[name.lower()] = name
            hints = spec.get("extract_hints") or {}
            for alias in hints.get("aliases") or ():
                if isinstance(alias, str) and alias:
                    entity_aliases[alias.lower()] = name
        rel_aliases: dict[str, str] = {}
        for name, spec in (schema.get("relationships") or {}).items():
            rel_aliases[name.lower()] = name
            hints = spec.get("extract_hints") or {}
            for alias in hints.get("aliases") or ():
                if isinstance(alias, str) and alias:
                    rel_aliases[alias.lower()] = name
        return cls(entity_aliases=entity_aliases, relationship_aliases=rel_aliases)

    def resolve_entity_type(self, raw: str) -> str | None:
        if not isinstance(raw, str) or not raw:
            return None
        return self.entity_aliases.get(raw.lower())

    def resolve_relationship_type(self, raw: str) -> str | None:
        if not isinstance(raw, str) or not raw:
            return None
        return self.relationship_aliases.get(raw.lower())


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
        resolved_rel = hints.resolve_relationship_type(raw_rel) or raw_rel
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
            relationships.append(
                ExtractedRelationship(
                    type=resolved_rel,
                    from_type=hints.resolve_entity_type(from_type) or from_type,
                    from_keys=dict(from_keys),
                    to_type=hints.resolve_entity_type(to_type) or to_type,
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
) -> ExtractPayload:
    """Rule extract first; LLM fills gaps. Rules win on the same id_keys."""
    hints = RuleExtractHints.from_schema(schema)
    ruled = _rule_extract(doc, schema=schema, hints=hints)
    if llm is None or not doc.text.strip():
        return ruled

    llm_payload = llm.extract(text=doc.text, schema=dict(schema))
    return ExtractPayload(
        entities=_merge_entities(ruled.entities, llm_payload.entities, schema),
        relationships=[*ruled.relationships, *llm_payload.relationships],
    )
