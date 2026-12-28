#!/usr/bin/env python3
"""Extract, validate, and export ontology-aligned instances. GraphDB is out of scope."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from extract_lib import (
    drop_bad_quotes,
    export_csv,
    extract_from_sources,
    load_json,
    load_ontology_file,
    load_ontology_url,
    report,
    source_map,
    validate_instances,
    write_json,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="instance-extract")
    sub = parser.add_subparsers(dest="command", required=True)

    extract = sub.add_parser("extract")
    extract.add_argument("--tenant", required=True)
    extract.add_argument("--ontology")
    extract.add_argument("--ontology-url")
    extract.add_argument("--source", action="append", required=True)
    extract.add_argument("--out-dir", required=True)

    validate = sub.add_parser("validate")
    validate.add_argument("--ontology")
    validate.add_argument("--ontology-url")
    validate.add_argument("--tenant")
    validate.add_argument("--instances", required=True)
    validate.add_argument("--source", action="append", required=True)

    export = sub.add_parser("export")
    export.add_argument("--instances", required=True)
    export.add_argument("--out-dir", required=True)
    return parser


def load_ontology(args: argparse.Namespace) -> dict:
    if bool(args.ontology) == bool(args.ontology_url):
        raise ValueError("provide exactly one of --ontology or --ontology-url")
    if args.ontology:
        return load_ontology_file(Path(args.ontology))
    if not args.tenant:
        raise ValueError("--tenant is required with --ontology-url")
    return load_ontology_url(args.ontology_url, args.tenant)


def cmd_extract(args: argparse.Namespace) -> int:
    ontology = load_ontology(args)
    instances, result = extract_from_sources(args.tenant, ontology, [Path(path) for path in args.source])
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["ok"]:
        return 1
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_json(out_dir / "instances.json", instances)
    export_csv(instances, out_dir)
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    ontology = load_ontology(args)
    instances = load_json(Path(args.instances))
    sources = source_map([Path(path) for path in args.source], args.tenant or "")
    kept, quote_issues = drop_bad_quotes(instances, sources)
    result = report(quote_issues + validate_instances(kept, ontology))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


def cmd_export(args: argparse.Namespace) -> int:
    instances = load_json(Path(args.instances))
    export_csv(instances, Path(args.out_dir))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        if args.command == "extract":
            return cmd_extract(args)
        if args.command == "validate":
            return cmd_validate(args)
        return cmd_export(args)
    except SystemExit as exc:
        code = exc.code
        return 2 if code not in (0, None) else 0
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
