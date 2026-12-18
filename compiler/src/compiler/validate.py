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
