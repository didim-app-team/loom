"""Hydra 정수 id 어댑터: 논리 ``store_id``+``id_keys`` → 물리 정수 ``id`` · MERGE 템플릿.

HydraDB(v0.6.0)는 노드를 정수 ``id``로만 식별한다 (ARCHITECTURE §4 「Hydra 물리 식별」).
논리 키는 속성으로 저장하고, ``id``는 안정 해시다. 템플릿은 평탄 행
(``id``·``store_id``·속성…, 엣지는 ``from_id``·``to_id``)을 읽는다.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence

_SEP = "\x1f"


def physical_id(*parts: str) -> int:
    """Stable 63-bit id from string parts (blake2b-64, sign bit cleared)."""
    if not parts:
        raise ValueError("physical_id needs at least one part")
    digest = hashlib.blake2b(_SEP.join(parts).encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") & 0x7FFF_FFFF_FFFF_FFFF


def entity_physical_id(
    store_id: str,
    label: str,
    id_keys: Sequence[str],
    keys: Mapping[str, object],
) -> int:
    """Node id = H(store_id, label, id_keys values in id_keys order)."""
    if not id_keys:
        raise ValueError("id_keys must be a non-empty sequence")
    values: list[str] = []
    for name in id_keys:
        if name not in keys or keys[name] is None:
            raise ValueError(f"missing id_keys entry {name!r} for {label}")
        values.append(str(keys[name]))
    return physical_id(store_id, label, *values)


def relationship_physical_id(store_id: str, rel_type: str, from_id: int, to_id: int) -> int:
    """Edge id = H(store_id, rel_type, from.id, to.id) — unique per (type, from, to)."""
    return physical_id(store_id, rel_type, str(from_id), str(to_id))


def _set_clause(prefix: str, props: Sequence[str]) -> list[str]:
    out = [f"{prefix}.store_id = row.store_id"]
    for name in props:
        if not name or not isinstance(name, str):
            raise ValueError(f"invalid property name: {name!r}")
        if name != "store_id":
            out.append(f"{prefix}.{name} = row.{name}")
    return out


def node_merge_template(label: str, props: Sequence[str]) -> str:
    """Batch node upsert. ``props`` = id_keys + load props present in every row."""
    if not props:
        raise ValueError("props must be a non-empty sequence")
    sets = ", ".join([f"n:{label}", *_set_clause("n", props)])
    return f"UNWIND $rows AS row\nMERGE (n {{id: row.id}})\nSET {sets}"


def relationship_merge_template(
    rel_type: str,
    *,
    from_label: str,
    to_label: str,
    props: Sequence[str],
) -> str:
    """Batch edge upsert between labelled endpoints matched by physical id."""
    sets = ", ".join(_set_clause("r", props))
    return (
        f"UNWIND $rows AS row\n"
        f"MATCH (a:{from_label} {{id: row.from_id}}), (b:{to_label} {{id: row.to_id}})\n"
        f"MERGE (a)-[r:{rel_type} {{id: row.id}}]->(b)\n"
        f"SET {sets}"
    )


PENDING_REVIEW_FIELDS = ("fingerprint", "reason", "raw_type", "payload", "source_id", "run_id", "ontology_version", "created_at")


def pending_review_merge_template() -> str:
    """Batch ``:PendingReview`` upsert — row ``id`` = H(store_id, "PendingReview", fingerprint)."""
    sets = ", ".join(["p:PendingReview", *_set_clause("p", PENDING_REVIEW_FIELDS)])
    return f"UNWIND $rows AS row\nMERGE (p {{id: row.id}})\nSET {sets}"
