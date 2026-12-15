"""Ingest — normalize raw sources into ``IngestDocument`` rows."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence


@dataclass(frozen=True)
class IngestDocument:
    source_id: str
    text: str = ""
    fields: dict[str, Any] = field(default_factory=dict)


def ingest_documents(
    raw: Sequence[IngestDocument | Mapping[str, Any]],
) -> list[IngestDocument]:
    """Accept ``IngestDocument`` or mapping rows; require non-empty ``source_id``."""
    out: list[IngestDocument] = []
    for item in raw:
        if isinstance(item, IngestDocument):
            if not item.source_id:
                raise ValueError("source_id must be a non-empty string")
            out.append(item)
            continue
        if not isinstance(item, Mapping):
            raise ValueError("ingest item must be IngestDocument or mapping")
        source_id = item.get("source_id")
        if not isinstance(source_id, str) or not source_id:
            raise ValueError("source_id must be a non-empty string")
        text = item.get("text", "")
        if text is None:
            text = ""
        if not isinstance(text, str):
            raise ValueError("text must be a string")
        fields_raw = item.get("fields") or {}
        if not isinstance(fields_raw, Mapping):
            raise ValueError("fields must be a mapping")
        out.append(
            IngestDocument(
                source_id=source_id,
                text=text,
                fields=dict(fields_raw),
            )
        )
    return out
