"""Dart cross-store ``ext_id`` rules (Hydra fetch ↔ Puppy pg).

Canonical rules: pipeline/DESIGN.md 「교차 스토어 키 네임스페이스」
and tenants/DESIGN.md 「교차 조인」.

- ``Organization.ext_id`` = DART ``corp_code`` (text; keep leading zeros)
- ``Person.ext_id`` = ``{corp_code}:{nm}:{birth_ym}``
"""

from __future__ import annotations


def organization_ext_id(corp_code: str) -> str:
    """Join key for Organization across hydra / puppy stores."""
    return corp_code


def person_ext_id(corp_code: str, nm: str, birth_ym: str) -> str:
    """Join key for Person across hydra / puppy stores."""
    return f"{corp_code}:{nm}:{birth_ym}"
