"""Fail if the ty baseline grew; a missing base baseline passes."""

import json
import sys
from pathlib import Path


def count_entries(path: Path) -> int:
    data = json.loads(path.read_text(encoding="utf-8"))
    return sum(len(entries) for entries in data["files"].values())


def main(argv: list[str]) -> int:
    args = argv[1:]
    current = Path(args[0]) if args else Path("ty-baseline.json")
    base = Path(args[1]) if len(args) > 1 else None
    current_count = count_entries(current)
    if base is None or not base.is_file():
        sys.stdout.write(
            f"ty baseline: {current_count} entries, no base baseline "
            "to compare (introduction).\n"
        )
        return 0
    base_count = count_entries(base)
    if current_count > base_count:
        sys.stderr.write(
            f"ty baseline grew: {base_count} -> {current_count} entries. "
            "Fix the new diagnostics instead of baselining them.\n"
        )
        return 1
    sys.stdout.write(
        f"ty baseline: {current_count} entries (base {base_count}), not growing.\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
