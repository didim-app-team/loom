"""CLI entry for manual PendingReview / er_pending promote·reject (pre-UI).

Usage (JSON snapshot — live Hydra/PG adapters are out of scope for this M2 item)::

    python -m pipeline.review_cli list --snapshot '{...}'
    python -m pipeline.review_cli promote --snapshot '{...}' --storage er_pending --id Person:x
    python -m pipeline.review_cli reject --snapshot '{...}' --storage pending_review --id <fp> --reason manual_reject
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Sequence

from pipeline.review import (
    ReviewCliError,
    action_result_to_dict,
    find_review_item,
    list_review_queue,
    promote_review_item,
    records_from_snapshot,
    reject_review_item,
    review_item_to_dict,
)


def _load_snapshot(raw: str) -> dict[str, Any]:
    if raw.startswith("@"):
        with open(raw[1:], encoding="utf-8") as fh:
            return json.load(fh)
    return json.loads(raw)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pipeline.review_cli",
        description="List/promote/reject Hydra :PendingReview and loom.er_pending",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    list_p = sub.add_parser("list", help="List review queue from snapshot JSON")
    list_p.add_argument("--snapshot", required=True, help="JSON string or @path")

    promote_p = sub.add_parser("promote", help="Promote one queue item")
    promote_p.add_argument("--snapshot", required=True)
    promote_p.add_argument("--storage", required=True, choices=["pending_review", "er_pending"])
    promote_p.add_argument("--id", required=True, help="fingerprint or entity id")
    promote_p.add_argument(
        "--entity",
        default=None,
        help="Corrected entity JSON (required for pending_review promote)",
    )

    reject_p = sub.add_parser("reject", help="Reject one queue item to loom.rejected")
    reject_p.add_argument("--snapshot", required=True)
    reject_p.add_argument("--storage", required=True, choices=["pending_review", "er_pending"])
    reject_p.add_argument("--id", required=True)
    reject_p.add_argument("--reason", default="manual_reject")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        snapshot = _load_snapshot(args.snapshot)
        pending, er_pending, meta, schema = records_from_snapshot(snapshot)
        queue = list_review_queue(pending_reviews=pending, er_pending=er_pending)

        if args.command == "list":
            print(json.dumps([review_item_to_dict(item) for item in queue], ensure_ascii=False))
            return 0

        item = find_review_item(queue, storage=args.storage, key=args.id)
        if args.command == "promote":
            entity = json.loads(args.entity) if args.entity else None
            result = promote_review_item(item, schema=schema, meta=meta, entity=entity)
            print(json.dumps(action_result_to_dict(result), ensure_ascii=False))
            return 0

        if args.command == "reject":
            result = reject_review_item(
                item, schema=schema, meta=meta, reason=str(args.reason)
            )
            print(json.dumps(action_result_to_dict(result), ensure_ascii=False))
            return 0

        parser.error(f"unknown command: {args.command}")
        return 2
    except (ReviewCliError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
