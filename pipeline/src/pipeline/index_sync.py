"""Index sync watermark via ``source_version`` / ``updated_at`` — failure → replay.

Postgres ``loom.nodes`` rows already carry these meta fields (ARCHITECTURE §5.5).
This module plans which upsert intents still need apply, advances a tenant cursor
only through successful writes, and replays the remainder after a partial failure.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

from pipeline.loom_index import IndexRecord

Writer = Callable[[IndexRecord], None]


class IndexSyncError(ValueError):
    """Invalid sync meta or tenant mismatch."""


@dataclass(frozen=True)
class IndexSyncCursor:
    """Last successfully applied index watermark for a tenant."""

    tenant_id: str
    source_version: str | None = None
    updated_at: str | None = None


@dataclass
class IndexSyncPlan:
    to_apply: list[IndexRecord] = field(default_factory=list)
    skipped: list[IndexRecord] = field(default_factory=list)


@dataclass
class IndexSyncResult:
    ok: bool
    applied: list[IndexRecord]
    cursor: IndexSyncCursor
    failed_at_id: str | None = None
    error: str | None = None


def _meta_tuple(source_version: str, updated_at: str) -> tuple[str, str]:
    """Order key: ISO ``updated_at`` first, then opaque ``source_version``."""
    return (updated_at, source_version)


def _record_meta(record: IndexRecord) -> tuple[str, str]:
    if not record.source_version or not record.updated_at:
        raise IndexSyncError("source_version and updated_at are required on every index record")
    return _meta_tuple(record.source_version, record.updated_at)


def _cursor_meta(cursor: IndexSyncCursor) -> tuple[str, str] | None:
    if cursor.source_version is None or cursor.updated_at is None:
        return None
    return _meta_tuple(cursor.source_version, cursor.updated_at)


def _existing_meta(row: Mapping[str, Any]) -> tuple[str, str] | None:
    sv = row.get("source_version")
    ua = row.get("updated_at")
    if not sv or not ua:
        return None
    return _meta_tuple(str(sv), str(ua))


def _is_behind_or_equal(left: tuple[str, str], right: tuple[str, str]) -> bool:
    return left <= right


def plan_index_sync(
    records: Sequence[IndexRecord],
    *,
    cursor: IndexSyncCursor,
    existing_by_id: Mapping[str, Mapping[str, Any]] | None = None,
) -> IndexSyncPlan:
    """Select records that still need upsert relative to cursor / existing meta."""
    existing_by_id = existing_by_id or {}
    cursor_key = _cursor_meta(cursor)
    to_apply: list[IndexRecord] = []
    skipped: list[IndexRecord] = []

    for record in records:
        if record.tenant_id != cursor.tenant_id:
            raise IndexSyncError(
                f"tenant mismatch: record {record.tenant_id!r} vs cursor {cursor.tenant_id!r}"
            )
        meta = _record_meta(record)

        if cursor_key is not None and _is_behind_or_equal(meta, cursor_key):
            skipped.append(record)
            continue

        existing = existing_by_id.get(record.id)
        if existing is not None:
            existing_key = _existing_meta(existing)
            if existing_key is not None and _is_behind_or_equal(meta, existing_key):
                skipped.append(record)
                continue

        to_apply.append(record)

    return IndexSyncPlan(to_apply=to_apply, skipped=skipped)


def advance_cursor(
    cursor: IndexSyncCursor,
    applied: Sequence[IndexRecord],
) -> IndexSyncCursor:
    """Advance watermark to the max ``(updated_at, source_version)`` among applied."""
    if not applied:
        return cursor
    best = _record_meta(applied[0])
    best_sv = applied[0].source_version
    best_ua = applied[0].updated_at
    for record in applied[1:]:
        meta = _record_meta(record)
        if meta > best:
            best = meta
            best_sv = record.source_version
            best_ua = record.updated_at
    if cursor.tenant_id and any(r.tenant_id != cursor.tenant_id for r in applied):
        raise IndexSyncError("cannot advance cursor across tenants")
    return IndexSyncCursor(
        tenant_id=cursor.tenant_id,
        source_version=best_sv,
        updated_at=best_ua,
    )


def apply_index_sync(
    records: Sequence[IndexRecord],
    *,
    cursor: IndexSyncCursor,
    writer: Writer,
    existing_by_id: Mapping[str, Mapping[str, Any]] | None = None,
) -> IndexSyncResult:
    """Apply planned upserts in order; on writer failure keep cursor for replay."""
    plan = plan_index_sync(records, cursor=cursor, existing_by_id=existing_by_id)
    applied: list[IndexRecord] = []
    current = cursor
    for record in plan.to_apply:
        try:
            writer(record)
        except Exception as exc:  # noqa: BLE001 — surface as sync result for replay
            return IndexSyncResult(
                ok=False,
                applied=applied,
                cursor=current,
                failed_at_id=record.id,
                error=str(exc),
            )
        applied.append(record)
        current = advance_cursor(cursor, applied)
    return IndexSyncResult(ok=True, applied=applied, cursor=current)


def replay_index_sync(
    records: Sequence[IndexRecord],
    *,
    cursor: IndexSyncCursor,
    writer: Writer,
    existing_by_id: Mapping[str, Mapping[str, Any]] | None = None,
) -> IndexSyncResult:
    """Re-plan from watermark (and existing rows) then apply remaining intents."""
    return apply_index_sync(
        records,
        cursor=cursor,
        writer=writer,
        existing_by_id=existing_by_id,
    )
