"""Single MCP instance pin: tenant_id + ontology_version + backend (ARCHITECTURE §6.1)."""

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
    """Config pin ontology_version does not match loaded descriptors."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error="ontology_version_mismatch")


@dataclass(frozen=True)
class McpPin:
    """Deployment identity of one MCP process (ARCHITECTURE §6.1)."""

    tenant_id: str
    ontology_version: str
    backend: str


@dataclass(frozen=True)
class McpInstance:
    """One loaded ``mcp_tool_descriptors`` envelope; no multi-version map."""

    pin: McpPin
    descriptors: Mapping[str, Any]
    allowed_entity_types: tuple[str, ...]
    allowed_relationship_types: tuple[str, ...]
    tools: tuple[str, ...]

    @property
    def supports_loom_index(self) -> bool:
        """Postgres ``loom`` semantic/name search exists only on Hydra (ARCHITECTURE §1.6 · §6.2)."""
        return self.pin.backend == "hydra"

    @classmethod
    def from_descriptors(
        cls,
        descriptors: Mapping[str, Any] | Sequence[Any],
        *,
        expected_pin: McpPin | None = None,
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

        entities = _require_str_list(descriptors, "allowed_entity_types")
        relationships = _require_str_list(descriptors, "allowed_relationship_types")
        tools = _require_str_list(descriptors, "tools")

        return cls(
            pin=pin,
            descriptors=dict(descriptors),
            allowed_entity_types=tuple(entities),
            allowed_relationship_types=tuple(relationships),
            tools=tuple(tools),
        )


def as_is_store_id(instance: McpInstance) -> str:
    """M7 Hydra/PG scope for As-Is single-store MCP (ARCHITECTURE §1.11 · §6.2).

    Prefer ``stores[0].store_id`` when present; else ``pin.backend`` (demo/hydra
    convention where store_id matches backend name). Multi-store → M8.
    """
    stores = instance.descriptors.get("stores")
    if isinstance(stores, Sequence) and not isinstance(stores, (str, bytes, bytearray)):
        if len(stores) == 1 and isinstance(stores[0], Mapping):
            store_id = stores[0].get("store_id")
            if isinstance(store_id, str) and store_id:
                return store_id
        if len(stores) > 1:
            raise McpInstanceError(
                "multi-store mcp_tool_descriptors need M8 store routing; "
                "As-Is search requires a single store",
                error="multi_instance_rejected",
            )
    return instance.pin.backend


def _non_empty_str(raw: Mapping[str, Any], field: str) -> str:
    value = raw.get(field)
    if not isinstance(value, str) or not value:
        raise McpInstanceError(f"{field} must be a non-empty string")
    return value


def _backend_from_descriptors(raw: Mapping[str, Any]) -> str:
    """As-Is pin still needs one backend; derive from single ``stores[]`` when omitted."""
    backend = raw.get("backend")
    if isinstance(backend, str) and backend:
        return backend
    stores = raw.get("stores")
    if isinstance(stores, Sequence) and not isinstance(stores, (str, bytes, bytearray)):
        if len(stores) == 1 and isinstance(stores[0], Mapping):
            derived = stores[0].get("backend")
            if isinstance(derived, str) and derived:
                return derived
        if len(stores) > 1:
            raise McpInstanceError(
                "multi-store mcp_tool_descriptors need M8 pin; "
                "As-Is accepts a single store only",
                error="multi_instance_rejected",
            )
    raise McpInstanceError("backend must be a non-empty string")


def _pin_from_descriptors(raw: Mapping[str, Any]) -> McpPin:
    tenant_id = _non_empty_str(raw, "tenant_id")
    ontology_version = _non_empty_str(raw, "ontology_version")
    backend = _backend_from_descriptors(raw)
    if backend not in _ALLOWED_BACKENDS:
        raise McpInstanceError(
            f"backend must be one of {sorted(_ALLOWED_BACKENDS)} (got {backend!r})"
        )
    return McpPin(
        tenant_id=tenant_id,
        ontology_version=ontology_version,
        backend=backend,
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
    if expected.backend != actual.backend:
        raise McpInstanceError(
            f"backend mismatch: expected {expected.backend!r}, "
            f"descriptors have {actual.backend!r}",
            error="pin_mismatch",
        )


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
