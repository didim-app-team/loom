"""Canonical YAML + tenant catalog → compile artifacts (ARCHITECTURE §4)."""

from __future__ import annotations

from compiler.id_keys import (
    merge_map_props,
    node_merge_template,
    relationship_merge_template,
)

__version__ = "0.0.0"

__all__ = [
    "__version__",
    "merge_map_props",
    "node_merge_template",
    "relationship_merge_template",
]
