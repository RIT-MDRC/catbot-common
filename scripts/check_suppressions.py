"""Fail if any inline lint/type suppression comment exists in the tree.

Total ban: no per-line and no file-level suppressions.

The ban covers src/, tests/, scripts/, and the root conftest.py, outside
samples/ and external/. The only escape hatches are per-file-ignores in
ruff.toml and ty baseline entries, both visible in review. This script
builds its pattern from fragments and excludes itself, so it never
matches its own source.
"""

import re
import sys
from pathlib import Path

_FRAGMENTS = (
    "no" + "qa",
    "type:" + r"\s*ignore",
    "ty:" + r"\s*ignore",
    "pyright:" + r"\s*ignore",
    "pylint:" + r"\s*disable",
    "fmt:" + r"\s*(off|skip)",
    "ruff:" + r"\s*(file-)?ignore",
)
_PATTERN = re.compile("|".join(_FRAGMENTS))
_SCAN_DIRS = ("src", "tests", "scripts")
_EXCLUDED_PARTS = frozenset({"samples", "external", "__pycache__"})


def find_suppressions(root: Path) -> list[str]:
    """Return one 'path:line: text' entry per banned suppression."""
    self_path = Path(__file__).resolve()
    candidates: list[Path] = []
    for name in _SCAN_DIRS:
        directory = root / name
        if directory.is_dir():
            candidates.extend(sorted(p for p in directory.rglob("*") if p.is_file()))
    conftest = root / "conftest.py"
    if conftest.is_file():
        candidates.append(conftest)
    hits: list[str] = []
    for path in candidates:
        if path.resolve() == self_path:
            continue
        if _EXCLUDED_PARTS.intersection(path.relative_to(root).parts):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            if _PATTERN.search(line):
                hits.append(f"{path.relative_to(root)}:{number}: {line.strip()}")
    return hits


def main(argv: list[str]) -> int:
    """Scan the repo root (or argv[1] when given); exit 1 on any hit."""
    root = (
        Path(argv[1]).resolve()
        if len(argv) > 1
        else Path(__file__).resolve().parent.parent
    )
    hits = find_suppressions(root)
    if hits:
        sys.stderr.write(
            "Inline suppressions are banned; use ruff.toml "
            "per-file-ignores or a ty baseline entry instead:\n"
        )
        for hit in hits:
            sys.stderr.write(f"  {hit}\n")
        return 1
    sys.stdout.write("No inline suppressions found.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
