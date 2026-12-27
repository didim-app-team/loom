#!/usr/bin/env python3
"""Keep quotes that are exact substrings of the source text."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: check_quotes.py <source> <quotes.json>", file=sys.stderr)
        return 2
    source = Path(sys.argv[1]).read_text()
    quotes = json.loads(Path(sys.argv[2]).read_text())
    kept = [q for q in quotes if q and q in source]
    dropped = [q for q in quotes if q not in kept]
    print(json.dumps({"kept": kept, "dropped": dropped}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
