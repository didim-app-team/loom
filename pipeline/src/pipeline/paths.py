"""Tenant / store filesystem layout helpers."""

from __future__ import annotations


def tenant_store_path(tenant_id: str, store_id: str, *parts: str) -> str:
    """``tenants/<tenant_id>/stores/<store_id>/…`` layout (ARCHITECTURE §1)."""
    base = f"tenants/{tenant_id}/stores/{store_id}"
    if not parts:
        return base
    return "/".join((base, *parts))
