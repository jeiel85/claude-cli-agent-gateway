#!/usr/bin/env python3
"""Generate or verify MANIFEST.json.

MANIFEST.json lists every tracked file in the repository with its size.

Rules (recovered from the initial commit e4fd138, enforced here):

  entries : every file in the git index, minus {.gitignore, MANIFEST.json}
  bytes   : git blob size (LF-normalized) -- NOT the worktree size. On a
            checkout with core.autocrlf=true the two differ, so reading the
            file from disk would produce sizes that no longer match what is
            actually committed.
  order   : git's own byte order, i.e. `git ls-files` output order

The git index is the source of truth, so stage changes before generating:

    git add -A
    python scripts/gen_manifest.py
    git add MANIFEST.json

Run with --check to verify instead of write. That is what CI does; the check
fails if MANIFEST.json does not match the staged tree.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import TypedDict

EXCLUDE = frozenset({".gitignore", "MANIFEST.json"})
MANIFEST_NAME = "MANIFEST.json"


class Entry(TypedDict):
    path: str
    bytes: int


def _git(args: list[str], cwd: Path | None = None, stdin: str | None = None) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        input=stdin,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def repo_root() -> Path:
    return Path(_git(["rev-parse", "--show-toplevel"]).strip())


def build_manifest(root: Path) -> list[Entry]:
    """Read the git index and return manifest entries in git order."""
    paths: list[str] = []
    blobs: list[str] = []
    for line in _git(["ls-files", "-s"], cwd=root).splitlines():
        meta, path = line.split("\t", 1)
        if path in EXCLUDE:
            continue
        paths.append(path)
        blobs.append(meta.split()[1])

    if not paths:
        raise SystemExit("git index holds no eligible files")

    sizes = _git(
        ["cat-file", "--batch-check=%(objectsize)"],
        cwd=root,
        stdin="\n".join(blobs) + "\n",
    ).split()

    if len(sizes) != len(paths):
        raise SystemExit(f"git returned {len(sizes)} sizes for {len(paths)} files")

    return [
        Entry(path=path, bytes=int(size))
        for path, size in zip(paths, sizes, strict=True)
    ]


def render(manifest: list[Entry]) -> str:
    return json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"


def _print_fix() -> None:
    print("", file=sys.stderr)
    print("Regenerate it with:", file=sys.stderr)
    print("    git add -A", file=sys.stderr)
    print("    python scripts/gen_manifest.py", file=sys.stderr)
    print("    git add MANIFEST.json", file=sys.stderr)


def report_drift(existing_text: str, expected: list[Entry]) -> None:
    """Explain how the committed manifest differs from the staged tree."""
    print(f"{MANIFEST_NAME} is out of date.", file=sys.stderr)

    try:
        existing = {e["path"]: e["bytes"] for e in json.loads(existing_text)}
    except (json.JSONDecodeError, AttributeError, KeyError, TypeError):
        print("  existing file is not a readable manifest", file=sys.stderr)
        _print_fix()
        return

    fresh = {e["path"]: e["bytes"] for e in expected}
    drifted = False

    for path in sorted(set(fresh) - set(existing)):
        print(f"  + {path} (missing from manifest)", file=sys.stderr)
        drifted = True
    for path in sorted(set(existing) - set(fresh)):
        print(f"  - {path} (no longer tracked)", file=sys.stderr)
        drifted = True
    for path in sorted(set(existing) & set(fresh)):
        if existing[path] != fresh[path]:
            print(f"  ~ {path}: {existing[path]} -> {fresh[path]}", file=sys.stderr)
            drifted = True

    if not drifted:
        print("  same entries; ordering or formatting differs", file=sys.stderr)

    _print_fix()


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate or verify MANIFEST.json.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify MANIFEST.json matches the git index; exit 1 if it does not",
    )
    args = parser.parse_args()

    root = repo_root()
    manifest = build_manifest(root)
    expected = render(manifest)
    target = root / MANIFEST_NAME

    if not args.check:
        target.write_text(expected, encoding="utf-8", newline="\n")
        print(f"wrote {len(manifest)} entries to {MANIFEST_NAME}")
        return 0

    if not target.exists():
        print(f"{MANIFEST_NAME} does not exist.", file=sys.stderr)
        _print_fix()
        return 1

    existing_text = target.read_text(encoding="utf-8")
    if existing_text == expected:
        print(f"{MANIFEST_NAME} is current ({len(manifest)} entries)")
        return 0

    report_drift(existing_text, manifest)
    return 1


if __name__ == "__main__":
    sys.exit(main())
