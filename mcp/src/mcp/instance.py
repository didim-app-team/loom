"""MCP instance pin: tenant_id + ontology_version (ARCHITECTURE §6.1 · mcp/DESIGN §3.1)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

_ALLOWED_BACKENDS = frozenset({"hydra", "puppy"})


class McpInstanceError(ValueError):
    """Startup / load failure for the MCP instance pin."""

    def __init__(self, message: str, *, error: str = "invalid_instance_pin") -> None:
        super().__init__(message)
        self.error = error


class OntologyVersionMismatch(McpInstanceError):
    """Config / store catalog ontology_version does not match the instance pin."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error="ontology_version_mismatch")


@dataclass(frozen=True)
class McpPin:
    """Deployment identity of one MCP process (tenant + ontology_version only)."""

    tenant_id: str
    ontology_version: str


@dataclass(frozen=True)
class StoreBinding:
    """One store under the tenant pin (mcp/DESIGN §3.1)."""

    store_id: str
    backend: str
    hosts: Mapping[str, tuple[str, ...]]


@dataclass(frozen=True)
class McpInstance:
    """One loaded ``mcp_tool_descriptors`` envelope; no multi-version map."""

    pin: McpPin
    stores: tuple[StoreBinding, ...]
    descriptors: Mapping[str, Any]
    allowed_entity_types: tuple[str, ...]
    allowed_relationship_types: tuple[str, ...]
    tools: tuple[str, ...]

    @property
    def supports_loom_index(self) -> bool:
        """Postgres ``loom`` search exists on Hydra stores (ARCHITECTURE §1.6 · §6.2)."""
        return any(store.backend == "hydra" for store in self.stores)

    @classmethod
    def from_descriptors(
        cls,
        descriptors: Mapping[str, Any] | Sequence[Any],
        *,
        expected_pin: McpPin | None = None,
        store_catalogs: Sequence[Mapping[str, Any]] | None = None,
    ) -> McpInstance:
        if isinstance(descriptors, Sequence) and not isinstance(
            descriptors, (str, bytes, bytearray)
        ):
            raise McpInstanceError(
                "MCP instance requires a single mcp_tool_descriptors mapping "
                f"(got list/sequence of length {len(descriptors)})",
                error="multi_instance_rejected",
            )
        if not isinstance(descriptors, Mapping):
            raise McpInstanceError(
                f"MCP instance requires a mapping, got {type(descriptors).__name__}"
            )
        if _looks_like_version_map(descriptors):
            raise McpInstanceError(
                "MCP instance rejects ontology_version maps; load one "
                "mcp_tool_descriptors document per process",
                error="multi_instance_rejected",
            )

        pin = _pin_from_descriptors(descriptors)
        if expected_pin is not None:
            _assert_pin_match(expected_pin, pin)

        stores = _stores_from_descriptors(descriptors, pin=pin)
        if store_catalogs is not None:
            _assert_store_catalog_pins(store_catalogs, pin=pin)

        entities = _require_str_list(descriptors, "allowed_entity_types")
        relationships = _require_str_list(descriptors, "allowed_relationship_types")
        tools = _require_str_list(descriptors, "tools")

        return cls(
            pin=pin,
            stores=stores,
            descriptors=dict(descriptors),
            allowed_entity_types=tuple(entities),
            allowed_relationship_types=tuple(relationships),
            tools=tuple(tools),
        )


def as_is_store_id(instance: McpInstance) -> str:
    """M7 Hydra/PG scope for As-Is single-store MCP (ARCHITECTURE §1.11 · §6.2).

    Prefer the sole ``stores`` binding ``store_id``. Multi-store → federation path.
    """
    if len(instance.stores) == 1:
        return instance.stores[0].store_id
    raise McpInstanceError(
        "multi-store mcp_tool_descriptors need M8 store routing; "
        "As-Is search requires a single store",
        error="multi_instance_rejected",
    )


def _non_empty_str(raw: Mapping[str, Any], field: str) -> str:
    value = raw.get(field)
    if not isinstance(value, str) or not value:
        raise McpInstanceError(f"{field} must be a non-empty string")
    return value


def _pin_from_descriptors(raw: Mapping[str, Any]) -> McpPin:
    return McpPin(
        tenant_id=_non_empty_str(raw, "tenant_id"),
        ontology_version=_non_empty_str(raw, "ontology_version"),
    )


def _assert_pin_match(expected: McpPin, actual: McpPin) -> None:
    if expected.ontology_version != actual.ontology_version:
        raise OntologyVersionMismatch(
            "ontology_version_mismatch: expected "
            f"{expected.ontology_version!r}, descriptors have "
            f"{actual.ontology_version!r}"
        )
    if expected.tenant_id != actual.tenant_id:
        raise McpInstanceError(
            f"tenant_id mismatch: expected {expected.tenant_id!r}, "
            f"descriptors have {actual.tenant_id!r}",
            error="pin_mismatch",
        )


def _assert_store_catalog_pins(
    catalogs: Sequence[Mapping[str, Any]],
    *,
    pin: McpPin,
) -> None:
    if isinstance(catalogs, (str, bytes, bytearray)):
        raise McpInstanceError("store_catalogs must be a sequence of mappings")
    for catalog in catalogs:
        if not isinstance(catalog, Mapping):
            raise McpInstanceError("each store_catalogs entry must be a mapping")
        version = catalog.get("ontology_version")
        if not isinstance(version, str) or not version:
            raise McpInstanceError(
                "store catalog ontology_version must be a non-empty string"
            )
        if version != pin.ontology_version:
            store_id = catalog.get("store_id", "?")
            raise OntologyVersionMismatch(
                "ontology_version_mismatch: store catalog "
                f"{store_id!r} has {version!r}, pin has {pin.ontology_version!r}"
            )


def _stores_from_descriptors(
    raw: Mapping[str, Any],
    *,
    pin: McpPin,
) -> tuple[StoreBinding, ...]:
    stores_raw = raw.get("stores")
    if stores_raw is None:
        return (_legacy_single_store(raw),)

    if not isinstance(stores_raw, Sequence) or isinstance(
        stores_raw, (str, bytes, bytearray)
    ):
        raise McpInstanceError("stores must be a list of store descriptors")
    if len(stores_raw) == 0:
        raise McpInstanceError("stores must be a non-empty list")

    out: list[StoreBinding] = []
    seen: set[str] = set()
    for entry in stores_raw:
        if not isinstance(entry, Mapping):
            raise McpInstanceError("each stores[] entry must be a mapping")
        store_id = entry.get("store_id")
        backend = entry.get("backend")
        if not isinstance(store_id, str) or not store_id:
            raise McpInstanceError("stores[].store_id must be a non-empty string")
        if store_id in seen:
            raise McpInstanceError(f"duplicate stores[].store_id: {store_id!r}")
        seen.add(store_id)
        if not isinstance(backend, str) or backend not in _ALLOWED_BACKENDS:
            raise McpInstanceError(
                f"stores[].backend must be one of {sorted(_ALLOWED_BACKENDS)} "
                f"(got {backend!r})"
            )
        entry_version = entry.get("ontology_version")
        if entry_version is not None:
            if not isinstance(entry_version, str) or not entry_version:
                raise McpInstanceError(
                    "stores[].ontology_version must be a non-empty string when set"
                )
            if entry_version != pin.ontology_version:
                raise OntologyVersionMismatch(
                    "ontology_version_mismatch: stores[] "
                    f"{store_id!r} has {entry_version!r}, pin has "
                    f"{pin.ontology_version!r}"
                )
        out.append(
            StoreBinding(
                store_id=store_id,
                backend=backend,
                hosts=_normalize_hosts(entry.get("hosts")),
            )
        )
    out.sort(key=lambda item: item.store_id)
    return tuple(out)


def _legacy_single_store(raw: Mapping[str, Any]) -> StoreBinding:
    """As-Is envelopes stamped top-level ``backend`` without ``stores[]``."""
    backend = raw.get("backend")
    if not isinstance(backend, str) or not backend:
        raise McpInstanceError("backend must be a non-empty string")
    if backend not in _ALLOWED_BACKENDS:
        raise McpInstanceError(
            f"backend must be one of {sorted(_ALLOWED_BACKENDS)} (got {backend!r})"
        )
    return StoreBinding(
        store_id=backend,
        backend=backend,
        hosts={"entities": (), "relationships": ()},
    )


def _normalize_hosts(raw: object) -> dict[str, tuple[str, ...]]:
    if raw is None:
        return {"entities": (), "relationships": ()}
    if not isinstance(raw, Mapping):
        raise McpInstanceError("stores[].hosts must be a mapping")
    return {
        "entities": tuple(_require_name_list(raw, "entities")),
        "relationships": tuple(_require_name_list(raw, "relationships")),
    }


def _require_name_list(raw: Mapping[str, Any], field: str) -> list[str]:
    value = raw.get(field, [])
    if value is None:
        return []
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        raise McpInstanceError(f"stores[].hosts.{field} must be a list of strings")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item:
            raise McpInstanceError(
                f"stores[].hosts.{field} entries must be non-empty strings"
            )
        out.append(item)
    return out


def _require_str_list(raw: Mapping[str, Any], field: str) -> list[str]:
    value = raw.get(field)
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        raise McpInstanceError(f"{field} must be a list of strings")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item:
            raise McpInstanceError(f"{field} entries must be non-empty strings")
        out.append(item)
    return out


def _looks_like_version_map(raw: Mapping[str, Any]) -> bool:
    """True when payload is {version: descriptors, ...} instead of one envelope."""
    if "tenant_id" in raw and "ontology_version" in raw and (
        "backend" in raw or "stores" in raw
    ):
        return False
    if not raw:
        return False
    nested = [v for v in raw.values() if isinstance(v, Mapping)]
    if len(nested) < 2:
        return False
    return all(
        isinstance(v, Mapping)
        and "tenant_id" in v
        and "ontology_version" in v
        and ("backend" in v or "stores" in v)
        for v in nested
    )
