#!/usr/bin/env python3
"""Read-only offline integrity check for the optional local archive.

Usage:
    python -B tools/verify_archive.py [--archive .local/archive]
                                      [--inventory .local/archive-inventory.json]

Checks every inventoried file's size and streaming SHA-256 digest, and reports
missing, changed, unexpected, unsafe-link, and read errors. It never writes,
copies, downloads, imports archive code, or follows symlinks/reparse points.
Exit codes: 0 verified, 1 integrity problems, 2 archive/inventory unavailable or invalid.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ARCHIVE = ".local/archive"
DEFAULT_INVENTORY = ".local/archive-inventory.json"
CHUNK_SIZE = 1024 * 1024
HEX64 = re.compile(r"[0-9a-fA-F]{64}\Z")
WINDOWS_BAD_CHARS = set('\\:*?"<>|')
ISSUE_KINDS = ("missing", "changed", "unexpected", "unsafe", "error")


class InputError(Exception):
    """Inventory or input path is unavailable or invalid."""


def project_path(value: str) -> Path:
    """Resolve relative paths against the project root, not the current directory."""
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def validate_inventory_path(value: object) -> list[str]:
    """Accept only canonical relative POSIX paths that are portable to Windows."""
    if not isinstance(value, str) or not value:
        raise InputError(f"invalid inventory path: {value!r}")
    if value.startswith("/") or any(
        ch in WINDOWS_BAD_CHARS or ord(ch) < 32 or ord(ch) == 127 for ch in value
    ):
        raise InputError(f"invalid or non-portable inventory path: {value!r}")
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise InputError(f"invalid or escaping inventory path: {value!r}")
    return parts


def load_inventory(path: Path) -> tuple[dict[str, tuple[int, str]], dict[str, int]]:
    """Load and validate the inventory without modifying it."""
    if not path.is_file():
        raise InputError(f"inventory not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise InputError(f"cannot read inventory {path}: {exc}") from None
    if not isinstance(raw, dict) or not isinstance(raw.get("files"), list):
        raise InputError("inventory must be a JSON object with a 'files' list")

    excluded = raw.get("excluded", {})
    if not isinstance(excluded, dict) or any(
        not isinstance(key, str) or type(count) is not int or count < 0
        for key, count in excluded.items()
    ):
        raise InputError("inventory 'excluded' must map strings to non-negative integers")

    entries: dict[str, tuple[int, str]] = {}
    folded: dict[str, str] = {}
    for index, row in enumerate(raw["files"]):
        if not isinstance(row, list) or len(row) != 3:
            raise InputError(f"inventory entry {index} must be [path, bytes, sha256]")
        rel, size, digest = row
        try:
            validate_inventory_path(rel)
        except InputError as exc:
            raise InputError(f"inventory entry {index}: {exc}") from None
        if rel in entries:
            raise InputError(f"duplicate inventory path: {rel!r}")
        key = rel.casefold()
        if key in folded:
            raise InputError(
                f"duplicate inventory path (case-insensitive): {rel!r} and {folded[key]!r}"
            )
        if type(size) is not int or size < 0:
            raise InputError(f"invalid byte size for {rel!r}: {size!r}")
        if not isinstance(digest, str) or not HEX64.fullmatch(digest):
            raise InputError(f"invalid SHA-256 for {rel!r}: {digest!r}")
        folded[key] = rel
        entries[rel] = (size, digest.lower())

    for rel in entries:
        parts = rel.split("/")
        for end in range(1, len(parts)):
            prefix = "/".join(parts[:end]).casefold()
            if prefix in folded:
                raise InputError(
                    "conflicting file/directory inventory paths: "
                    f"{folded[prefix]!r} and {rel!r}"
                )
    return entries, excluded


def within(root: str, target: str) -> bool:
    """True when target resolves inside root (case-insensitive on Windows)."""
    try:
        common = os.path.commonpath([root, target])
    except ValueError:
        return False
    return os.path.normcase(common) == os.path.normcase(root)


def scan_archive(root: str) -> tuple[set[str], list[str], list[str]]:
    """List regular files without following symlinks, junctions, or reparse points."""
    actual: set[str] = set()
    links: list[str] = []
    errors: list[str] = []
    stack = [(root, "")]
    while stack:
        directory, prefix = stack.pop()
        try:
            with os.scandir(directory) as iterator:
                children = list(iterator)
        except OSError as exc:
            errors.append(f"cannot scan {prefix or '.'}: {exc}")
            continue
        for entry in children:
            rel = f"{prefix}/{entry.name}" if prefix else entry.name
            try:
                real = os.path.realpath(entry.path)
                lexical = os.path.abspath(entry.path)
                if (
                    entry.is_symlink()
                    or os.path.normcase(real) != os.path.normcase(lexical)
                    or not within(root, real)
                ):
                    links.append(rel)
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append((entry.path, rel))
                elif entry.is_file(follow_symlinks=False):
                    actual.add(rel)
                else:
                    links.append(rel)
            except OSError as exc:
                errors.append(f"cannot inspect {rel}: {exc}")
    return actual, links, errors


def sha256_file(path: str) -> tuple[str, int]:
    """Hash a file in fixed-size chunks and return (hex_digest, bytes_read)."""
    digest = hashlib.sha256()
    total = 0
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
            total += len(chunk)
    return digest.hexdigest(), total


def check_archive(
    archive: Path, entries: dict[str, tuple[int, str]]
) -> list[tuple[str, str]]:
    """Compare the archive directory with validated inventory entries."""
    root = os.path.realpath(archive)
    actual, links, errors = scan_archive(root)
    issues: list[tuple[str, str]] = []
    issues.extend(("error", message) for message in sorted(errors))
    for link in sorted(links):
        issues.append(("unsafe", f"{link} (symlink or reparse point, not followed)"))

    link_paths = set(links)
    for rel, (expected_size, expected_digest) in entries.items():
        if rel in link_paths:
            continue  # Already reported once as an unsafe link.
        parts = rel.split("/")
        link = next(
            (
                "/".join(parts[:end])
                for end in range(1, len(parts))
                if "/".join(parts[:end]) in link_paths
            ),
            None,
        )
        if link is not None:
            issues.append(("unsafe", f"{rel} (path traverses link {link!r})"))
            continue
        target = os.path.join(root, *parts)
        if rel not in actual:
            if os.path.lexists(target) and not os.path.isfile(target):
                issues.append(("changed", f"{rel} (not a regular file)"))
            else:
                issues.append(("missing", rel))
            continue
        try:
            size = os.stat(target).st_size
        except FileNotFoundError:
            issues.append(("missing", rel))
            continue
        except OSError as exc:
            issues.append(("error", f"{rel}: {exc}"))
            continue
        if size != expected_size:
            issues.append(
                ("changed", f"{rel} (size expected {expected_size}, actual {size})")
            )
            continue
        try:
            digest, total = sha256_file(target)
        except FileNotFoundError:
            issues.append(("missing", rel))
            continue
        except OSError as exc:
            issues.append(("error", f"{rel}: {exc}"))
            continue
        if total != expected_size:
            issues.append(
                (
                    "changed",
                    f"{rel} (size changed while reading: expected {expected_size}, read {total})",
                )
            )
        elif digest != expected_digest:
            issues.append(
                ("changed", f"{rel} (SHA-256 expected {expected_digest}, actual {digest})")
            )

    for rel in sorted(set(actual) - set(entries)):
        issues.append(("unexpected", rel))
    return issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only offline integrity check for the optional local archive."
    )
    parser.add_argument(
        "--archive",
        default=DEFAULT_ARCHIVE,
        help="archive directory, relative to project root (default: %(default)s)",
    )
    parser.add_argument(
        "--inventory",
        default=DEFAULT_INVENTORY,
        help="inventory JSON, relative to project root (default: %(default)s)",
    )
    args = parser.parse_args(argv)
    archive = project_path(args.archive)
    inventory = project_path(args.inventory)

    if not archive.exists():
        print(
            f"ERROR: optional private archive is not available: {archive}",
            file=sys.stderr,
        )
        print(
            "Restore it under the project or pass --archive PATH; "
            "it is not distributed with the repository. See docs/ARCHIVE_zh.md.",
            file=sys.stderr,
        )
        return 2
    if not archive.is_dir():
        print(f"ERROR: archive path is not a directory: {archive}", file=sys.stderr)
        return 2
    try:
        entries, _excluded = load_inventory(inventory)
    except InputError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    issues = check_archive(archive, entries)
    if issues:
        for kind, detail in issues:
            print(f"{kind.upper()}: {detail}")
        counts = {
            kind: sum(1 for issue_kind, _ in issues if issue_kind == kind)
            for kind in ISSUE_KINDS
        }
        summary = ", ".join(f"{kind}={counts[kind]}" for kind in ISSUE_KINDS)
        print(f"FAIL: archive verification failed: {len(issues)} problem(s) ({summary})")
        return 1

    total_bytes = sum(size for size, _ in entries.values())
    print(
        f"OK: {len(entries)} files, {total_bytes} bytes verified "
        "(sizes and streaming SHA-256)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
