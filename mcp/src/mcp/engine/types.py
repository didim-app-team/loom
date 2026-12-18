"""Engine data types (mcp/DESIGN §6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

FragmentKind = Literal["graph_cypher", "loom_search", "graph_exact"]
Backend = Literal["hydra", "puppy"]

_RESERVED_USER_PARAMS = frozenset({"store_id", "bindings", "tenant_id"})


class EngineError(ValueError):
    """Planner / executor failure (DESIGN §12)."""

    def __init__(self, message: str, *, error: str) -> None:
        super().__init__(message)
        self.error = error


@dataclass(frozen=True)
class StoreRef:
    store_id: str
    backend: Backend


@dataclass(frozen=True)
class BindingSlot:
    """Boundary ``id_keys`` slot (variable + entity type + ordered key names)."""

    variable: str
    entity_type: str
    id_keys: tuple[str, ...]


@dataclass(frozen=True)
class BindingRow:
    type: str
    keys: tuple[Any, ...]
    props: dict[str, Any] = field(default_factory=dict)
    store_id: str | None = None
    score: float | None = None


@dataclass(frozen=True)
class OutputSlot:
    alias: str
    source: str


@dataclass(frozen=True)
class ExecLimits:
    default_limit: int = 50
    max_limit: int = 100
    max_depth: int = 3
    bind_batch_size: int = 100
    max_intermediate_rows: int = 5000


@dataclass(frozen=True)
class Fragment:
    store: StoreRef
    kind: FragmentKind
    ir: Any  # Query | None — Core IR subtree
    consumes: tuple[BindingSlot, ...] = ()
    produces: tuple[BindingSlot, ...] = ()
    is_optional: bool = False
    stage: int = 0  # same stage = parallel duplicate-hosts fan-out

    def to_cypher(self) -> str:
        """Emit store Cypher from owned IR; bind consumers get ``UNWIND $bindings``."""
        from mcp.cypher_ir.ast import (
            Match,
            NodePattern,
            Param,
            PathPattern,
            Prop,
            Query,
            Unwind,
        )

        if self.ir is None:
            raise EngineError("graph_cypher fragment missing ir", error="invalid_plan")

        clauses = list(self.ir.clauses)
        if not self.consumes and self.store.backend != "hydra":
            return self.ir.to_cypher()

        if not clauses or not isinstance(clauses[0], Match):
            if self.consumes:
                raise EngineError(
                    "bind fragment must start with MATCH", error="invalid_plan"
                )
            return self.ir.to_cypher()

        match0: Match = clauses[0]
        path = match0.pattern
        new_hops = _inject_hydra_store_id_hops(path.hops, self.store.backend)
        boundary = path.start
        props = list(boundary.properties)
        if self.consumes:
            slot = self.consumes[0]
            for key in slot.id_keys:
                props.append((key, Prop("b", key)))
        if self.store.backend == "hydra" and not any(
            k == "store_id" for k, _ in props
        ):
            props.append(("store_id", Param("store_id")))
        new_start = NodePattern(
            variable=boundary.variable,
            labels=boundary.labels,
            properties=tuple(props),
        )
        new_match = Match(
            pattern=PathPattern(start=new_start, hops=new_hops),
            optional=match0.optional,
        )
        tail = (new_match, *clauses[1:])
        if self.consumes:
            bind_q = Query(
                clauses=(Unwind(expr=Param("bindings"), alias="b"), *tail)
            )
            return bind_q.to_cypher()
        return Query(clauses=tail).to_cypher()


def _inject_hydra_store_id_hops(
    hops: tuple, backend: Backend
) -> tuple:
    """Add ``store_id: $store_id`` on labeled hop end-nodes for Hydra."""
    from mcp.cypher_ir.ast import NodePattern, Param

    if backend != "hydra":
        return hops
    out = []
    for rel, node in hops:
        props = list(node.properties)
        if node.labels and not any(k == "store_id" for k, _ in props):
            props.append(("store_id", Param("store_id")))
            node = NodePattern(
                variable=node.variable,
                labels=node.labels,
                properties=tuple(props),
            )
        out.append((rel, node))
    return tuple(out)
@dataclass(frozen=True)
class Plan:
    fragments: tuple[Fragment, ...]
    output_slots: tuple[OutputSlot, ...]


def reject_reserved_user_params(params: dict[str, Any] | None) -> None:
    if not params:
        return
    bad = sorted(_RESERVED_USER_PARAMS.intersection(params))
    if bad:
        raise EngineError(
            f"reserved params not allowed in user params: {', '.join(bad)}",
            error="reserved_param",
        )
