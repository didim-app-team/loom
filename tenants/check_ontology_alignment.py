#!/usr/bin/env python3
"""테넌트 ontology SSOT · ARCHITECTURE §3 예제 정합 검사."""

from __future__ import annotations

import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    print("FAIL: PyYAML required (pip install pyyaml)", file=sys.stderr)
    sys.exit(2)

ROOT = Path(__file__).resolve().parents[1]
DART_ONT = ROOT / "tenants" / "dart" / "ontology.yaml"
DEMO_ONT = ROOT / "tenants" / "demo" / "ontology.yaml"
ARCHITECTURE = ROOT / "ARCHITECTURE.md"


def load_yaml(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"FAIL: {path} is not a mapping")
    return data


def arch_section3_example() -> dict:
    text = ARCHITECTURE.read_text(encoding="utf-8")
    m = re.search(
        r"## 3\. Canonical Ontology 형태.*?```yaml\n(.*?)```",
        text,
        re.S,
    )
    if not m:
        raise SystemExit("FAIL: ARCHITECTURE §3 yaml fence not found")
    data = yaml.safe_load(m.group(1))
    if not isinstance(data, dict):
        raise SystemExit("FAIL: ARCHITECTURE §3 example is not a mapping")
    return data


def main() -> int:
    dart = load_yaml(DART_ONT)
    demo = load_yaml(DEMO_ONT)
    arch = arch_section3_example()

    errors: list[str] = []
    # ARCHITECTURE §3 예제 = 최소 파일럿(demo). dart는 확장 온톨로지(0.4.1)라 예제와 같지 않다.
    if arch != demo:
        errors.append("ARCHITECTURE §3 example != tenants/demo/ontology.yaml")

    demo_version = demo.get("ontology_version")
    demo_entities = sorted(e["name"] for e in demo.get("entities") or [])
    demo_rels = sorted(
        (r["name"], r["from"], r["to"]) for r in demo.get("relationships") or []
    )
    if demo_version != "0.1.0":
        errors.append(f"demo ontology_version want 0.1.0 got {demo_version!r}")
    if demo_entities != ["Organization", "Person"]:
        errors.append(f"demo entities want ['Organization', 'Person'] got {demo_entities}")
    if demo_rels != [("WORKS_AT", "Person", "Organization")]:
        errors.append(f"demo relationships want WORKS_AT only got {demo_rels}")

    dart_version = dart.get("ontology_version")
    dart_entities = {e["name"] for e in dart.get("entities") or []}
    dart_rels = {r["name"] for r in dart.get("relationships") or []}
    if dart_version != "0.4.1":
        errors.append(f"dart ontology_version want 0.4.1 got {dart_version!r}")
    for store_cat in (ROOT / "tenants" / "dart" / "stores").glob("*/catalog.yaml"):
        cat = load_yaml(store_cat)
        if cat.get("ontology_version") != dart_version:
            errors.append(f"{store_cat} ontology_version {cat.get('ontology_version')!r} != {dart_version!r}")
    fin = {"BalanceSheet", "IncomeStatement", "CashFlow"}
    missing_fin = (fin | {f"{t}Line" for t in fin}) - dart_entities
    if missing_fin:
        errors.append(f"dart missing financial entities: {sorted(missing_fin)}")
    dart_org_props = {
        p["name"]
        for e in dart.get("entities") or []
        if e["name"] == "Organization"
        for p in e.get("properties") or []
    }
    missing = {"stock_code", "jurir_no", "bizr_no", "induty_code", "acc_mt"} - dart_org_props
    if missing:
        errors.append(f"dart Organization missing properties: {sorted(missing)}")
    if not {"Person", "Organization"} <= dart_entities:
        errors.append(f"dart entities must include Person, Organization: {sorted(dart_entities)}")
    if "OFFICER_OF" not in dart_rels or "WORKS_AT" in dart_rels:
        errors.append("dart must use OFFICER_OF (not WORKS_AT)")

    if errors:
        for e in errors:
            print(f"FAIL: {e}", file=sys.stderr)
        return 1

    print(
        "OK: ARCHITECTURE §3 == tenants/demo/ontology.yaml "
        f"(demo {demo_version}); dart {dart_version} "
        f"(entities={len(dart_entities)}, relationships={len(dart_rels)})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
