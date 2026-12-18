"""Tenant / store filesystem layout helpers."""

from __future__ import annotations


def tenant_ontology_path(tenant_id: str) -> str:
    """``tenants/<tenant_id>/ontology.yaml`` SSOT (ARCHITECTURE §1.10)."""
    return f"tenants/{tenant_id}/ontology.yaml"


def tenant_store_path(tenant_id: str, store_id: str, *parts: str) -> str:
    """``tenants/<tenant_id>/stores/<store_id>/…`` layout (ARCHITECTURE §1)."""
    base = f"tenants/{tenant_id}/stores/{store_id}"
    if not parts:
        return base
    return "/".join((base, *parts))
