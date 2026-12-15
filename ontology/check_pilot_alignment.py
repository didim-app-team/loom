#!/usr/bin/env python3
"""M0: ARCHITECTURE §3 예제 · pilot.yaml · examples/minimal.yaml 정합 검사."""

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
PILOT = ROOT / "ontology" / "pilot.yaml"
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
    pilot = load_yaml(PILOT)
    minimal = load_yaml(MINIMAL)
    arch = arch_section3_example()

    errors: list[str] = []
    if pilot != minimal:
        errors.append("pilot.yaml != examples/minimal.yaml (mirror drift)")
    if arch != pilot:
        errors.append("ARCHITECTURE §3 example != ontology/pilot.yaml")

    version = pilot.get("ontology_version")
    entities = sorted(e["name"] for e in pilot.get("entities") or [])
    rels = sorted(
        (r["name"], r["from"], r["to"]) for r in pilot.get("relationships") or []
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
        "OK: ARCHITECTURE §3 == pilot.yaml == examples/minimal.yaml "
        f"(ontology_version={version}, entities={entities}, relationships={rels})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
