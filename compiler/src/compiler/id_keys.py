"""Arbitrary/composite ``id_keys`` → Hydra Cypher parameter bindings.

See compiler/DESIGN.md ``hydra_load_templates``:
노드 MERGE 키 = ``store_id`` + 모든 ``id_keys`` (``row.keys.<name>``).
관계 from/to 키는 ``row.from_keys`` / ``row.to_keys``.
"""

from __future__ import annotations

from collections.abc import Sequence


def merge_map_props(
    id_keys: Sequence[str],
    *,
    keys_path: str = "row.keys",
) -> str:
    """Cypher map fragment: ``store_id`` + each id key bound from ``keys_path``."""
    if not id_keys:
        raise ValueError("id_keys must be a non-empty sequence")
    parts = ["store_id: $store_id"]
    for name in id_keys:
        if not name or not isinstance(name, str):
            raise ValueError(f"invalid id_keys entry: {name!r}")
        parts.append(f"{name}: {keys_path}.{name}")
    return ", ".join(parts)


def node_merge_template(label: str, id_keys: Sequence[str]) -> str:
    """UNWIND/MERGE/SET template for one entity label with arbitrary id_keys.

    ``SET`` writes ``row.keys`` (id_keys) and ``row.properties`` (load props) as
    graph attributes so MCP exact/bind can filter without reading ``loom.nodes``.
    """
    props = merge_map_props(id_keys, keys_path="row.keys")
    return (
        f"UNWIND $rows AS row\n"
        f"MERGE (n:{label} {{{props}}})\n"
        f"SET n += row.keys, n += row.properties, n.store_id = $store_id"
    )


def relationship_merge_template(
    rel_type: str,
    *,
    from_label: str,
    to_label: str,
    from_id_keys: Sequence[str],
    to_id_keys: Sequence[str],
) -> str:
    """MATCH endpoints by their id_keys, then MERGE the relationship edge."""
    from_props = merge_map_props(from_id_keys, keys_path="row.from_keys")
    to_props = merge_map_props(to_id_keys, keys_path="row.to_keys")
    return (
        f"UNWIND $rows AS row\n"
        f"MATCH (a:{from_label} {{{from_props}}})\n"
        f"MATCH (b:{to_label} {{{to_props}}})\n"
        f"MERGE (a)-[r:{rel_type}]->(b)\n"
        f"SET r += row.properties, r.store_id = $store_id"
    )


def pending_review_merge_template() -> str:
    """MERGE ``:PendingReview`` keyed by fingerprint + ``store_id``."""
    return (
        "MERGE (p:PendingReview {fingerprint: $fingerprint, store_id: $store_id})\n"
        "SET p += $properties, p.store_id = $store_id"
    )
