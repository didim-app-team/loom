"""CLI entry for manual PendingReview / er_pending promote·reject (pre-UI).

Usage (JSON snapshot, or live ``loom`` for ER pending — decisions apply on the next ``hydra_load``)::

    python -m pipeline.review_cli list --snapshot '{...}'
    python -m pipeline.review_cli promote --snapshot '{...}' --storage er_pending --id Person:x
    python -m pipeline.review_cli reject --snapshot '{...}' --storage pending_review --id <fp> --reason manual_reject
    python -m pipeline.review_cli list --loom-dsn "$LOOM_PG_DSN" --store-id hydra
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Sequence

from pipeline.loom_pg import list_er_pending, promote_er, reject_er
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

    list_p = sub.add_parser("list", help="List review queue from snapshot JSON or live loom")
    promote_p = sub.add_parser("promote", help="Promote one queue item")
    reject_p = sub.add_parser("reject", help="Reject one queue item to loom.rejected")
    for p in (list_p, promote_p, reject_p):
        p.add_argument("--snapshot", default="", help="JSON string or @path (wins over --loom-dsn)")
        p.add_argument("--loom-dsn", default=os.environ.get("LOOM_PG_DSN", ""), help="live loom (ER pending only)")
        p.add_argument("--store-id", default="hydra")
    for p in (promote_p, reject_p):
        p.add_argument("--review-id", default="manual", help="recorded as run_id review:<id>")

    promote_p.add_argument("--storage", required=True, choices=["pending_review", "er_pending"])
    promote_p.add_argument("--id", required=True, help="fingerprint or entity id")
    promote_p.add_argument(
        "--entity",
        default=None,
        help="Corrected entity JSON (required for pending_review promote)",
    )

    reject_p.add_argument("--storage", required=True, choices=["pending_review", "er_pending"])
    reject_p.add_argument("--id", required=True)
    reject_p.add_argument("--reason", default="manual_reject")
    return parser


def _connect(dsn: str) -> Any:
    import psycopg

    return psycopg.connect(dsn)


def _live(args: argparse.Namespace) -> int:
    if args.command != "list" and args.storage != "er_pending":
        raise ReviewCliError("live review covers er_pending only; use --snapshot for pending_review")
    with _connect(args.loom_dsn) as conn:
        if args.command == "list":
            print(json.dumps(list_er_pending(conn, args.store_id), ensure_ascii=False, default=str))
            return 0
        if args.command == "promote":
            promote_er(conn, args.store_id, args.id, review_id=args.review_id)
        else:
            reject_er(conn, args.store_id, args.id, reason=str(args.reason), review_id=args.review_id)
    print(json.dumps({"action": args.command, "storage": "er_pending", "id": args.id, "applied": "next hydra_load"}, ensure_ascii=False))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if not args.snapshot:
            if not args.loom_dsn:
                raise ReviewCliError("--snapshot or --loom-dsn required")
            return _live(args)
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
    except (ReviewCliError, LookupError, json.JSONDecodeError, TypeError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
