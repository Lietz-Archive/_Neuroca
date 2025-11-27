#!/usr/bin/env python3
"""
verify_loc_limit.py

Purpose:
    Enforce the repository architecture constraint that no single source file exceeds
    500 lines (500-LOC rule) across the application source tree.

Scope:
    - Scans Python source files under _Neuroca/src (default).
    - Exits with non-zero status if any file exceeds the LOC threshold.
    - Prints a human-readable report listing offending files and line counts.

Usage:
    python _Neuroca/scripts/ci/verify_loc_limit.py
    python _Neuroca/scripts/ci/verify_loc_limit.py --root _Neuroca/src --limit 500
    python _Neuroca/scripts/ci/verify_loc_limit.py --write-baseline _Neuroca/scripts/ci/loc_allowlist.txt
    python _Neuroca/scripts/ci/verify_loc_limit.py --allowlist _Neuroca/scripts/ci/loc_allowlist.txt

Notes:
    - Intended for CI/pre-commit enforcement.
    - Supports a temporary allowlist for exceptional files to gate NEW violations in CI,
      while existing large files are refactored down over time.
    - Allowlist format: POSIX-style relative file paths, one per line; '#' comments allowed; blanks ignored.

Timeout/Retries:
    Not applicable. This is a local filesystem check.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Iterable


DEFAULT_ROOT = Path("_Neuroca") / "src"
DEFAULT_LIMIT = 500
DEFAULT_ALLOWLIST_PATH = Path("_Neuroca") / "scripts" / "ci" / "loc_allowlist.txt"

# Built-in allowlist (discouraged). Prefer the file-based allowlist.
# If an exceptional file must be allowed temporarily, list it here as a POSIX path
# relative to repository root. Keep this empty by default.
ALLOWLIST: set[str] = set()


def iter_python_files(root: Path) -> Iterable[Path]:
    for p in root.rglob("*.py"):
        # Skip virtual envs or build caches if the root was set too high
        parts = set(p.parts)
        if any(x in parts for x in {".venv", "venv", "__pycache__"}):
            continue
        yield p


def count_lines(path: Path) -> int:
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            # Count physical lines; blank lines count toward the total, as per rule.
            return sum(1 for _ in f)
    except OSError:
        # If file cannot be read, treat as 0 to avoid false positives and let CI fail elsewhere
        return 0


def load_allowlist(path: Path) -> set[str]:
    """
    Load allowlist entries from file (if it exists).
    Each entry should be a POSIX-style relative path from repo root.
    Lines starting with '#' and blank lines are ignored.
    """
    entries: set[str] = set()
    if not path.exists():
        return entries
    try:
        with path.open("r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                # Normalize to POSIX-style strings for comparison
                entries.add(Path(line).as_posix())
    except OSError:
        # Fail-open on allowlist read errors (treat as empty)
        return set()
    return entries


def write_allowlist(path: Path, items: Iterable[Path]) -> None:
    """
    Write the given items (Paths) as a sorted, de-duplicated allowlist file.
    Entries are written as POSIX-style relative paths.
    """
    lines = {p.as_posix() for p in items}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        f.write("# LOC baseline allowlist (auto-generated)\n")
        f.write("# These files currently exceed the LOC limit and are scheduled for refactor.\n")
        f.write("# CI will only fail on NEW violations not present in this list.\n\n")
        for entry in sorted(lines):
            f.write(f"{entry}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify no source file exceeds LOC limit.")
    parser.add_argument(
        "--root",
        type=str,
        default=str(DEFAULT_ROOT),
        help="Root directory to scan (default: _Neuroca/src)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help=f"Maximum allowed lines per file (default: {DEFAULT_LIMIT})",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail fast and print minimal report.",
    )
    parser.add_argument(
        "--allowlist",
        type=str,
        default=str(DEFAULT_ALLOWLIST_PATH),
        help="Path to LOC allowlist file (default: _Neuroca/scripts/ci/loc_allowlist.txt)",
    )
    parser.add_argument(
        "--write-baseline",
        type=str,
        default=None,
        metavar="PATH",
        help="Write a baseline allowlist of current offending files to PATH and exit 0.",
    )
    args = parser.parse_args()

    root = Path(args.root)
    limit = int(args.limit)

    if not root.exists():
        print(f"[verify-loc] ERROR: root path does not exist: {root}", file=sys.stderr)
        return 2

    # Merge built-in and file-based allowlists
    builtin_allowlist = {Path(p).as_posix() for p in ALLOWLIST}
    file_allowlist = load_allowlist(Path(args.allowlist)) if args.allowlist else set()
    effective_allowlist = builtin_allowlist | file_allowlist

    offending: list[tuple[int, Path]] = []
    total_files = 0

    for file_path in iter_python_files(root):
        total_files += 1

        rel_posix = file_path.as_posix()
        if rel_posix in effective_allowlist:
            continue

        loc = count_lines(file_path)
        if loc > limit:
            offending.append((loc, file_path))
            if args.strict:
                break

    # Optionally write a baseline allowlist and exit success
    if args.write_baseline:
        write_allowlist(Path(args.write_baseline), (p for _, p in offending))
        print(f"[verify-loc] Baseline allowlist written to {Path(args.write_baseline).as_posix()}. "
              f"{len(offending)} file(s) recorded.")
        print(f"[verify-loc] EXIT: 0 (baseline write mode)")
        return 0

    if offending:
        offending.sort(reverse=True)  # largest first
        print("\n[verify-loc] Files exceeding LOC limit:")
        for loc, path in offending:
            rel = path.as_posix()
            print(f"  - {rel}: {loc} lines (limit {limit})")
        print(f"\n[verify-loc] FAIL: {len(offending)} file(s) exceed the {limit}-LOC limit. "
              f"Scanned {total_files} Python files under {root.as_posix()}.")
        return 1

    print(f"[verify-loc] PASS: All files within {limit}-LOC limit. "
          f"Scanned {total_files} Python files under {root.as_posix()}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())