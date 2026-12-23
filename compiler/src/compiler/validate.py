"""Canonical ontology validation (tenants/DESIGN name rules · reserved · id_keys)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

# tenants/DESIGN.md — 이름 규칙 · 예약어
_ENTITY_NAME = re.compile(r"^[A-Z][A-Za-z0-9_]*$")
_RELATIONSHIP_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
_PROPERTY_NAME = re.compile(r"^[a-z][a-z0-9_]*$")

_RESERVED_PROPERTIES = frozenset({"store_id", "tenant_id", "bindings"})
_RESERVED_ENTITIES = frozenset({"PendingReview"})


def _require_mapping(value: Any, *, path: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{path} must be a mapping")
    return value


def _require_list(value: Any, *, path: str) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError(f"{path} must be a list")
    return value


def _check_property_name(name: str, *, path: str) -> None:
    if not _PROPERTY_NAME.fullmatch(name):
        raise ValueError(
            f"{path} property name {name!r} must match regex {_PROPERTY_NAME.pattern}"
        )
    if name in _RESERVED_PROPERTIES:
        raise ValueError(
            f"{path} property name {name!r} is reserved "
            f"(store_id/tenant_id/bindings)"
        )


def _property_index(
    properties: Any,
    *,
    path: str,
) -> dict[str, Mapping[str, Any]]:
    props = properties if properties is not None else []
    if not isinstance(props, list):
        raise ValueError(f"{path}.properties must be a list")
    index: dict[str, Mapping[str, Any]] = {}
    for i, prop in enumerate(props):
        prop_path = f"{path}.properties[{i}]"
        mapping = _require_mapping(prop, path=prop_path)
        name = mapping.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"{prop_path}.name must be a non-empty string")
        _check_property_name(name, path=prop_path)
        if name in index:
            raise ValueError(f"{path} duplicate property name: {name!r}")
        index[name] = mapping
    return index


def _validate_id_keys(
    id_keys: Any,
    prop_index: Mapping[str, Mapping[str, Any]],
    *,
    path: str,
) -> None:
    if id_keys is None:
        raise ValueError(f"{path}.id_keys is required")
    if not isinstance(id_keys, Sequence) or isinstance(id_keys, (str, bytes)):
        raise ValueError(f"{path}.id_keys must be a sequence")
    if not id_keys:
        raise ValueError(f"{path}.id_keys must be non-empty")
    seen: set[str] = set()
    for key in id_keys:
        if not isinstance(key, str) or not key:
            raise ValueError(f"{path}.id_keys entries must be non-empty strings")
        if key in seen:
            raise ValueError(f"{path}.id_keys duplicate entry: {key!r}")
        seen.add(key)
        if key not in prop_index:
            raise ValueError(
                f"{path}.id_keys entry {key!r} missing from properties"
            )
        if prop_index[key].get("required") is not True:
            raise ValueError(
                f"{path}.id_keys entry {key!r} must have required: true"
            )


def _validate_filterable(
    hints: Any,
    prop_index: Mapping[str, Mapping[str, Any]],
    *,
    path: str,
) -> None:
    if hints is None:
        return
    mapping = _require_mapping(hints, path=f"{path}.search_hints")
    filterable = mapping.get("filterable")
    if filterable is None:
        return
    if not isinstance(filterable, Sequence) or isinstance(filterable, (str, bytes)):
        raise ValueError(f"{path}.search_hints.filterable must be a sequence")
    for name in filterable:
        if not isinstance(name, str) or not name:
            raise ValueError(
                f"{path}.search_hints.filterable entries must be non-empty strings"
            )
        if name not in prop_index:
            raise ValueError(
                f"{path}.search_hints.filterable entry {name!r} "
                f"must be ⊆ properties"
            )


def validate_ontology(ontology: Mapping[str, Any]) -> None:
    """Fail-fast ontology checks before artifact emit (partial publish forbidden).

    Rules: tenants/DESIGN.md name regex · reserved names · ``id_keys`` required
    (⊆ properties, ``required: true``) · ``filterable`` ⊆ properties.
    """
    entities = _require_list(ontology.get("entities"), path="ontology.entities")
    relationships = _require_list(
        ontology.get("relationships"), path="ontology.relationships"
    )

    entity_names: set[str] = set()
    for i, ent in enumerate(entities):
        path = f"ontology.entities[{i}]"
        mapping = _require_mapping(ent, path=path)
        name = mapping.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"{path}.name must be a non-empty string")
        if not _ENTITY_NAME.fullmatch(name):
            raise ValueError(
                f"{path} entity name {name!r} must match regex {_ENTITY_NAME.pattern}"
            )
        if name in _RESERVED_ENTITIES:
            raise ValueError(f"{path} entity name {name!r} is reserved (PendingReview)")
        if name in entity_names:
            raise ValueError(f"duplicate entity name: {name!r}")
        entity_names.add(name)

        prop_index = _property_index(mapping.get("properties"), path=path)
        _validate_id_keys(mapping.get("id_keys"), prop_index, path=path)
        _validate_filterable(mapping.get("search_hints"), prop_index, path=path)

    rel_names: set[str] = set()
    for i, rel in enumerate(relationships):
        path = f"ontology.relationships[{i}]"
        mapping = _require_mapping(rel, path=path)
        name = mapping.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"{path}.name must be a non-empty string")
        if not _RELATIONSHIP_NAME.fullmatch(name):
            raise ValueError(
                f"{path} relationship name {name!r} must match regex "
                f"{_RELATIONSHIP_NAME.pattern}"
            )
        if name in rel_names:
            raise ValueError(f"duplicate relationship name: {name!r}")
        rel_names.add(name)

        frm = mapping.get("from")
        to = mapping.get("to")
        if frm not in entity_names:
            raise ValueError(f"{path} from={frm!r} is unknown entity")
        if to not in entity_names:
            raise ValueError(f"{path} to={to!r} is unknown entity")

        _property_index(mapping.get("properties"), path=path)


def _ontology_type_names(
    ontology: Mapping[str, Any],
) -> tuple[set[str], set[str], dict[str, Mapping[str, Any]], dict[str, Mapping[str, Any]]]:
    entities = _require_list(ontology.get("entities"), path="ontology.entities")
    relationships = _require_list(
        ontology.get("relationships"), path="ontology.relationships"
    )
    entity_index: dict[str, Mapping[str, Any]] = {}
    for i, ent in enumerate(entities):
        path = f"ontology.entities[{i}]"
        mapping = _require_mapping(ent, path=path)
        name = mapping.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"{path}.name must be a non-empty string")
        entity_index[name] = mapping
    relationship_index: dict[str, Mapping[str, Any]] = {}
    for i, rel in enumerate(relationships):
        path = f"ontology.relationships[{i}]"
        mapping = _require_mapping(rel, path=path)
        name = mapping.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"{path}.name must be a non-empty string")
        relationship_index[name] = mapping
    return (
        set(entity_index),
        set(relationship_index),
        entity_index,
        relationship_index,
    )


def _hosts_name_list(hosts: Mapping[str, Any], key: str) -> list[str]:
    raw = hosts.get(key) or []
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise ValueError(f"hosts.{key} must be a sequence of strings")
    out: list[str] = []
    for name in raw:
        if not isinstance(name, str) or not name:
            raise ValueError(f"hosts.{key} entries must be non-empty strings")
        out.append(name)
    return out


def _mapping_fields(spec: Mapping[str, Any], *, path: str) -> Mapping[str, Any]:
    fields = spec.get("fields")
    if not isinstance(fields, Mapping):
        raise ValueError(f"{path}.fields must be a mapping")
    return fields


def _validate_puppy_hosted_mappings(
    catalog: Mapping[str, Any],
    *,
    hosted_entities: Sequence[str],
    hosted_relationships: Sequence[str],
    entity_index: Mapping[str, Mapping[str, Any]],
    relationship_index: Mapping[str, Mapping[str, Any]],
) -> None:
    mappings = catalog.get("mappings")
    if not isinstance(mappings, Mapping):
        raise ValueError("catalog.mappings must be a mapping for backend puppy")
    entity_mappings = mappings.get("entities") or {}
    relationship_mappings = mappings.get("relationships") or {}
    if not isinstance(entity_mappings, Mapping):
        raise ValueError("catalog.mappings.entities must be a mapping")
    if not isinstance(relationship_mappings, Mapping):
        raise ValueError("catalog.mappings.relationships must be a mapping")

    for name in hosted_entities:
        if name not in entity_mappings:
            raise ValueError(
                f"hosts entity {name!r} missing from puppy catalog.mappings.entities"
            )
        spec = _require_mapping(
            entity_mappings[name], path=f"mappings.entities[{name!r}]"
        )
        fields = _mapping_fields(spec, path=f"mappings.entities[{name!r}]")
        prop_index = _property_index(
            entity_index[name].get("properties"),
            path=f"ontology.entities[{name!r}]",
        )
        for key in fields:
            if not isinstance(key, str) or not key:
                raise ValueError(
                    f"mappings.entities[{name!r}].fields keys must be non-empty strings"
                )
            if key not in prop_index:
                raise ValueError(
                    f"mappings.entities[{name!r}].fields key {key!r} "
                    f"must be an ontology property"
                )
        id_keys = entity_index[name].get("id_keys") or []
        for key in id_keys:
            if key not in fields:
                raise ValueError(
                    f"mappings.entities[{name!r}].fields missing id_keys entry {key!r}"
                )

    for name in hosted_relationships:
        if name not in relationship_mappings:
            raise ValueError(
                f"hosts relationship {name!r} missing from "
                f"puppy catalog.mappings.relationships"
            )
        spec = _require_mapping(
            relationship_mappings[name],
            path=f"mappings.relationships[{name!r}]",
        )
        rel = relationship_index[name]
        from_label = rel["from"]
        to_label = rel["to"]
        from_id_keys = list(entity_index[from_label].get("id_keys") or [])
        to_id_keys = list(entity_index[to_label].get("id_keys") or [])
        from_fields = spec.get("from_fields")
        to_fields = spec.get("to_fields")
        if not isinstance(from_fields, Mapping):
            raise ValueError(
                f"mappings.relationships[{name!r}].from_fields must be a mapping"
            )
        if not isinstance(to_fields, Mapping):
            raise ValueError(
                f"mappings.relationships[{name!r}].to_fields must be a mapping"
            )
        for key in from_id_keys:
            if key not in from_fields:
                raise ValueError(
                    f"mappings.relationships[{name!r}].from_fields missing "
                    f"id_keys entry {key!r}"
                )
        for key in to_id_keys:
            if key not in to_fields:
                raise ValueError(
                    f"mappings.relationships[{name!r}].to_fields missing "
                    f"id_keys entry {key!r}"
                )


def validate_store_hosts(
    ontology: Mapping[str, Any],
    catalog: Mapping[str, Any],
) -> None:
    """Per-store ``hosts`` checks (⊆ ontology · relationship endpoints · puppy mappings)."""
    entity_names, relationship_names, entity_index, relationship_index = (
        _ontology_type_names(ontology)
    )
    hosts_raw = catalog.get("hosts")
    if hosts_raw is None:
        hosts: Mapping[str, Any] = {}
    else:
        hosts = _require_mapping(hosts_raw, path="hosts")

    hosted_entities = _hosts_name_list(hosts, "entities")
    hosted_relationships = _hosts_name_list(hosts, "relationships")
    hosted_entity_set = set(hosted_entities)

    for name in hosted_entities:
        if name not in entity_names:
            raise ValueError(
                f"hosts.entities entry {name!r} is not in ontology entities"
            )
    for name in hosted_relationships:
        if name not in relationship_names:
            raise ValueError(
                f"hosts.relationships entry {name!r} is not in ontology relationships"
            )
        rel = relationship_index[name]
        frm = rel.get("from")
        to = rel.get("to")
        missing = [ep for ep in (frm, to) if ep not in hosted_entity_set]
        if missing:
            raise ValueError(
                f"hosts relationship {name!r} requires endpoint entities "
                f"{frm!r}/{to!r} also in hosts.entities (missing {missing!r})"
            )

    if catalog.get("backend") == "puppy":
        _validate_puppy_hosted_mappings(
            catalog,
            hosted_entities=hosted_entities,
            hosted_relationships=hosted_relationships,
            entity_index=entity_index,
            relationship_index=relationship_index,
        )


def validate_hosts_coverage(
    ontology: Mapping[str, Any],
    stores: Mapping[str, Mapping[str, Any]],
) -> None:
    """Tenant-wide: every ontology entity/relationship hosted by ≥1 store."""
    entity_names, relationship_names, _, _ = _ontology_type_names(ontology)
    covered_entities: set[str] = set()
    covered_relationships: set[str] = set()
    for store_id, catalog in stores.items():
        hosts_raw = catalog.get("hosts")
        if hosts_raw is None:
            hosts: Mapping[str, Any] = {}
        else:
            hosts = _require_mapping(hosts_raw, path=f"stores[{store_id!r}].hosts")
        covered_entities.update(_hosts_name_list(hosts, "entities"))
        covered_relationships.update(_hosts_name_list(hosts, "relationships"))

    missing_entities = sorted(entity_names - covered_entities)
    missing_relationships = sorted(relationship_names - covered_relationships)
    if missing_entities or missing_relationships:
        parts: list[str] = []
        if missing_entities:
            parts.append(f"entities {missing_entities}")
        if missing_relationships:
            parts.append(f"relationships {missing_relationships}")
        raise ValueError(
            "hosts coverage incomplete — ontology types with no hosting store: "
            + "; ".join(parts)
        )


_DOC_FIELDS = frozenset({"rcept_no", "rcept_dt", "corp_code", "corp_name", "report_nm", "is_correction", "acode", "form_name"})
_INTERPOLATION = re.compile(r"\$\{([^}]*)\}")
_ACODE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_CODE_REF = re.compile(r"^(val|text|ym|bizr|jurir|norm|date)\.[A-Z][A-Z0-9_]*$")


def _validate_when(when: Any, *, path: str) -> None:
    if when is None:
        return
    mapping = _require_mapping(when, path=path)
    for code, expected in mapping.items():
        if not isinstance(code, str) or not _ACODE.fullmatch(code):
            raise ValueError(f"{path} key {code!r} must be an ACODE")
        if expected is None:
            continue
        if isinstance(expected, Mapping):
            pattern = expected.get("re", expected.get("not_re"))
            if len(expected) != 1 or set(expected) - {"re", "not_re"} or not isinstance(pattern, str) or not pattern:
                raise ValueError(f"{path}[{code!r}] must be {{re: <regex>}} or {{not_re: <regex>}}")
            try:
                re.compile(pattern)
            except re.error as e:
                raise ValueError(f"{path}[{code!r}] bad regex: {e}") from e
            continue
        values = [expected] if isinstance(expected, str) else list(_require_list(expected, path=f"{path}[{code!r}]"))
        if not values or any(not isinstance(v, str) or not v for v in values):
            raise ValueError(f"{path}[{code!r}] must be a non-empty string or non-empty list of strings")


def _validate_interpolation(value: Any, *, path: str) -> None:
    if not isinstance(value, str):
        return
    if value.count("${") != len(_INTERPOLATION.findall(value)):
        raise ValueError(f"{path} has an unterminated ${{ in {value!r}")
    for ref in _INTERPOLATION.findall(value):
        if not all(_known_ref(alt) for alt in ref.split("|")):
            raise ValueError(f"{path} unknown reference ${{{ref}}}")


def _known_ref(ref: str) -> bool:
    if ref.startswith("norm.doc."):
        return ref[9:] in _DOC_FIELDS
    if ref.startswith("doc."):
        return ref[4:] in _DOC_FIELDS
    return bool(_CODE_REF.fullmatch(ref))


_COLUMN_REF = re.compile(r"^(.+?)(?:#([1-9]\d*))?$")
_TABLE_KEYS = frozenset({"section", "header", "columns", "skip", "until", "amount_unit"})
_ANCHOR_KEYS = frozenset({"each", "from", "when"})


def _require_text(value: Any, *, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{path} must be a non-empty string")
    return value


def _validate_virtual_codes(spec: Mapping[str, Any], *, base: str) -> None:
    """``labels`` / ``tables`` / ``transposed`` / ``anchors`` virtual codes (ARCHITECTURE §4, H2)."""
    labels = spec.get("labels")
    if labels is not None:
        for code, label in _require_mapping(labels, path=f"{base}.labels").items():
            if not isinstance(code, str) or not _ACODE.fullmatch(code):
                raise ValueError(f"{base}.labels key {code!r} must be an ACODE-like name")
            alternatives = label if isinstance(label, list) else [label]
            if not alternatives:
                raise ValueError(f"{base}.labels[{code!r}] must be non-empty")
            for j, alt in enumerate(alternatives):
                _require_text(alt, path=f"{base}.labels[{code!r}][{j}]")
    _validate_amount_unit(spec.get("amount_unit"), "codes", set(labels or {}), path=f"{base}.amount_unit")
    transposed = spec.get("transposed")
    if transposed is not None:
        transposed = _require_mapping(transposed, path=f"{base}.transposed")
        if not transposed:
            raise ValueError(f"{base}.transposed must be non-empty")
        for code, src in transposed.items():
            if not isinstance(code, str) or not _ACODE.fullmatch(code):
                raise ValueError(f"{base}.transposed key {code!r} must be an ACODE-like name")
            if not isinstance(src, str) or not _ACODE.fullmatch(src):
                raise ValueError(f"{base}.transposed[{code!r}] {src!r} must be an ACODE-like name")
    anchors = spec.get("anchors")
    if anchors is not None:
        anchors = _require_mapping(anchors, path=f"{base}.anchors")
        if not anchors:
            raise ValueError(f"{base}.anchors must be non-empty")
        for code, rule in anchors.items():
            apath = f"{base}.anchors[{code!r}]"
            if not isinstance(code, str) or not _ACODE.fullmatch(code):
                raise ValueError(f"{apath} key {code!r} must be an ACODE-like name")
            rule = _require_mapping(rule, path=apath)
            unknown = set(rule) - _ANCHOR_KEYS
            if unknown:
                raise ValueError(f"{apath} unknown keys {sorted(unknown)}")
            for req in ("each", "from"):
                val = rule.get(req)
                if not isinstance(val, str) or not _ACODE.fullmatch(val):
                    raise ValueError(f"{apath}.{req} must be an ACODE-like name")
            _validate_when(rule.get("when"), path=f"{apath}.when")
    tables = spec.get("tables")
    if tables is None:
        return
    for i, table in enumerate(_require_list(tables, path=f"{base}.tables")):
        path = f"{base}.tables[{i}]"
        table = _require_mapping(table, path=path)
        unknown = set(table) - _TABLE_KEYS
        if unknown:
            raise ValueError(f"{path} unknown keys {sorted(unknown)}")
        if table.get("section") is not None:
            _require_text(table["section"], path=f"{path}.section")
        header = _require_list(table.get("header"), path=f"{path}.header")
        if not header:
            raise ValueError(f"{path}.header must be non-empty")
        for j, h in enumerate(header):
            alts = _require_list(h, path=f"{path}.header[{j}]") if isinstance(h, list) else [h]
            if not alts:
                raise ValueError(f"{path}.header[{j}] must be non-empty")
            for alt in alts:
                _require_text(alt, path=f"{path}.header[{j}]")
        columns = _require_mapping(table.get("columns"), path=f"{path}.columns")
        if not columns:
            raise ValueError(f"{path}.columns must be non-empty")
        for code, ref in columns.items():
            if not isinstance(code, str) or not _ACODE.fullmatch(code):
                raise ValueError(f"{path}.columns key {code!r} must be an ACODE-like name")
            refs = _require_list(ref, path=f"{path}.columns[{code!r}]") if isinstance(ref, list) else [ref]
            if not refs:
                raise ValueError(f"{path}.columns[{code!r}] alternatives must be non-empty")
            for one in refs:
                if not _COLUMN_REF.fullmatch(_require_text(one, path=f"{path}.columns[{code!r}]")) or one.endswith("#0"):
                    raise ValueError(f"{path}.columns[{code!r}] must be '<header>' or '<header>#n' (n ≥ 1)")
        for key in ("skip", "until"):
            if table.get(key) is not None:
                for j, s in enumerate(_require_list(table[key], path=f"{path}.{key}")):
                    _require_text(s, path=f"{path}.{key}[{j}]")
        _validate_amount_unit(table.get("amount_unit"), "columns", set(columns), path=f"{path}.amount_unit")


def _validate_amount_unit(unit: Any, key: str, allowed: set[str], *, path: str) -> None:
    if unit is None:
        return
    unit = _require_mapping(unit, path=path)
    codes = _require_list(unit.get(key), path=f"{path}.{key}")
    if not codes or any(c not in allowed for c in codes):
        raise ValueError(f"{path}.{key} must be non-empty and ⊆ {'columns' if key == 'columns' else 'labels'}")
    units = _require_mapping(unit.get("units"), path=f"{path}.units")
    if not units or any(not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0 for v in units.values()):
        raise ValueError(f"{path}.units must map unit text → positive number")


def _validate_llm_item(
    item: Mapping[str, Any],
    declared: Mapping[str, tuple[str, bool]],
    is_row: bool,
    entity_index: Mapping[str, Any],
    relationship_index: Mapping[str, Any],
    hosted_entities: set[str],
    hosted_relationships: set[str],
    *,
    path: str,
) -> None:
    """LLM 과업 항목 (ARCHITECTURE §4 H3). ``from`` 생략 = 양끝 과업."""
    relationship = item["llm"]
    if relationship not in relationship_index or relationship not in hosted_relationships:
        raise ValueError(f"{path}.llm {relationship!r} is not a hosted ontology relationship")
    rel = relationship_index[relationship]
    ref = item.get("from")
    for end in ("to",) if ref is not None else ("from", "to"):
        target = rel.get(end)
        target_spec = entity_index.get(target) or {}
        if target not in hosted_entities or list(target_spec.get("id_keys") or []) != ["ext_id"] or "name" not in {
            p["name"] for p in target_spec.get("properties") or []
        }:
            raise ValueError(
                f"{path}.llm {relationship} {end} {target!r} must be hosted with id_keys [ext_id] and a name property"
            )
    if ref is not None:
        if ref not in declared or declared[ref][0] != rel.get("from"):
            raise ValueError(f"{path}.from {ref!r} must be an earlier `as` of type {rel.get('from')}")
        if declared[ref][1] and not is_row:
            raise ValueError(f"{path}.from {ref!r} is a row item (each); the llm item needs each too")
    text = item.get("text")
    if not isinstance(text, str) or not text:
        raise ValueError(f"{path}.text must be a non-empty interpolation string")
    _validate_interpolation(text, path=f"{path}.text")
    props = {p["name"] for p in rel.get("properties") or []}
    sets = _require_mapping(item.get("set") or {}, path=f"{path}.set")
    for key in sets:
        if key not in props:
            raise ValueError(f"{path}.set key {key!r} is not a property of {relationship}")
    fill = _require_list(item.get("fill") or [], path=f"{path}.fill")
    if any(f not in props or f in sets for f in fill):
        raise ValueError(f"{path}.fill must be properties of {relationship} not fixed in set")


def validate_document_mappings(
    ontology: Mapping[str, Any],
    catalog: Mapping[str, Any],
) -> None:
    """Hydra ``mappings.documents`` (ARCHITECTURE §3): emit items ⊆ ontology ∩ hosts."""
    mappings = catalog.get("mappings")
    documents = mappings.get("documents") if isinstance(mappings, Mapping) else None
    if documents is None:
        return
    documents = _require_mapping(documents, path="mappings.documents")
    _, _, entity_index, relationship_index = _ontology_type_names(ontology)
    hosts_raw = catalog.get("hosts")
    hosts = _require_mapping(hosts_raw, path="hosts") if hosts_raw is not None else {}
    hosted_entities = set(_hosts_name_list(hosts, "entities"))
    hosted_relationships = set(_hosts_name_list(hosts, "relationships"))

    for form, spec in documents.items():
        base = f"mappings.documents[{form!r}]"
        if not isinstance(form, str) or not form:
            raise ValueError("mappings.documents keys must be non-empty strings")
        _validate_virtual_codes(_require_mapping(spec, path=base), base=base)
        emit = _require_list(_require_mapping(spec, path=base).get("emit"), path=f"{base}.emit")
        if not emit:
            raise ValueError(f"{base}.emit must be non-empty")
        declared: dict[str, tuple[str, bool]] = {}  # as -> (entity, is_row)
        for i, item in enumerate(emit):
            path = f"{base}.emit[{i}]"
            item = _require_mapping(item, path=path)
            entity, relationship, llm = item.get("entity"), item.get("relationship"), item.get("llm")
            if sum(x is not None for x in (entity, relationship, llm)) != 1:
                raise ValueError(f"{path} needs exactly one of entity / relationship / llm")
            each = item.get("each")
            if each is not None and (not isinstance(each, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]*", each)):
                raise ValueError(f"{path}.each must be an ACODE like DSM_NM")
            is_row = each is not None
            _validate_when(item.get("when"), path=f"{path}.when")
            sets = _require_mapping(item.get("set") or {}, path=f"{path}.set")
            for key, value in sets.items():
                _validate_interpolation(value, path=f"{path}.set[{key!r}]")

            if llm is not None:
                _validate_llm_item(item, declared, is_row, entity_index, relationship_index, hosted_entities, hosted_relationships, path=path)
                continue

            if entity is not None:
                if entity not in entity_index:
                    raise ValueError(f"{path}.entity {entity!r} is not in ontology entities")
                if entity not in hosted_entities:
                    raise ValueError(f"{path}.entity {entity!r} is not in store hosts.entities")
                props = {p["name"] for p in entity_index[entity].get("properties") or []}
                for key in sets:
                    if key not in props:
                        raise ValueError(f"{path}.set key {key!r} is not a property of {entity}")
                for key in entity_index[entity].get("id_keys") or []:
                    if key not in sets:
                        raise ValueError(f"{path}.set missing id_keys entry {key!r} of {entity}")
                name = item.get("as")
                if name is not None:
                    if not isinstance(name, str) or not name:
                        raise ValueError(f"{path}.as must be a non-empty string")
                    if name in declared:
                        raise ValueError(f"{path}.as duplicate name {name!r}")
                    declared[name] = (entity, is_row)
                continue

            if relationship not in relationship_index:
                raise ValueError(f"{path}.relationship {relationship!r} is not in ontology relationships")
            if relationship not in hosted_relationships:
                raise ValueError(f"{path}.relationship {relationship!r} is not in store hosts.relationships")
            rel = relationship_index[relationship]
            props = {p["name"] for p in rel.get("properties") or []}
            for key in sets:
                if key not in props:
                    raise ValueError(f"{path}.set key {key!r} is not a property of {relationship}")
            for end, expected in (("from", rel.get("from")), ("to", rel.get("to"))):
                ref = item.get(end)
                if ref not in declared:
                    raise ValueError(f"{path}.{end} {ref!r} is not an earlier emit `as` name")
                ref_entity, ref_row = declared[ref]
                if ref_entity != expected:
                    raise ValueError(
                        f"{path}.{end} {ref!r} is {ref_entity}, but {relationship} needs {expected}"
                    )
                if ref_row and not is_row:
                    raise ValueError(
                        f"{path}.{end} {ref!r} is a row item (each); the referencing item needs each too"
                    )
