#!/usr/bin/env python3
"""M5: ARCHITECTURE §3 예제 · tenants/*/ontology.yaml · examples/minimal.yaml 정합 검사."""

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
MINIMAL = ROOT / "ontology" / "examples" / "minimal.yaml"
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
    minimal = load_yaml(MINIMAL)
    arch = arch_section3_example()

    errors: list[str] = []
    if dart != demo:
        errors.append("tenants/dart/ontology.yaml != tenants/demo/ontology.yaml")
    if dart != minimal:
        errors.append("tenant ontology != ontology/examples/minimal.yaml (mirror drift)")
    if arch != dart:
        errors.append("ARCHITECTURE §3 example != tenants/dart/ontology.yaml")

    version = dart.get("ontology_version")
    entities = sorted(e["name"] for e in dart.get("entities") or [])
    rels = sorted(
        (r["name"], r["from"], r["to"]) for r in dart.get("relationships") or []
    )
    expected_entities = ["Organization", "Person"]
    expected_rels = [("WORKS_AT", "Person", "Organization")]
    if version != "0.1.0":
        errors.append(f"ontology_version want 0.1.0 got {version!r}")
    if entities != expected_entities:
        errors.append(f"entities want {expected_entities} got {entities}")
    if rels != expected_rels:
        errors.append(f"relationships want {expected_rels} got {rels}")

    if errors:
        for e in errors:
            print(f"FAIL: {e}", file=sys.stderr)
        return 1

    print(
        "OK: ARCHITECTURE §3 == tenants/*/ontology.yaml == examples/minimal.yaml "
        f"(ontology_version={version}, entities={entities}, relationships={rels})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
