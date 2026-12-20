#!/usr/bin/env python3
"""Negative and read-only tests for tools/verify_archive.py using temp fixtures."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERIFY = ROOT / "tools" / "verify_archive.py"
VALID_HASH = "0" * 64


class VerifyArchiveTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)
        self.archive = self.base / "archive"
        self.archive.mkdir()
        self.inventory = self.base / "inventory.json"
        self.contents = {"a.txt": b"alpha", "sub/b.bin": b"\x00\x01bravo"}
        for rel, data in self.contents.items():
            self.write_file(rel, data)
        self.write_inventory(self.default_rows(), {"": 3, ".log": 2})

    def tearDown(self) -> None:
        self._temp.cleanup()

    def write_file(self, rel: str, data: bytes) -> Path:
        path = self.archive / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def default_rows(self) -> list[list[object]]:
        return [
            [rel, len(data), hashlib.sha256(data).hexdigest()]
            for rel, data in self.contents.items()
        ]

    def write_inventory(
        self, rows: list[object], excluded: object | None = None
    ) -> None:
        payload: dict[str, object] = {"files": rows}
        if excluded is not None:
            payload["excluded"] = excluded
        self.inventory.write_text(json.dumps(payload), encoding="utf-8")

    def run_verify(self, archive: Path | None = None, inventory: Path | None = None):
        cmd = [
            sys.executable,
            "-B",
            str(VERIFY),
            "--archive",
            str(self.archive if archive is None else archive),
            "--inventory",
            str(self.inventory if inventory is None else inventory),
        ]
        # Run from the temp directory so a default/relative cwd assumption would fail.
        return subprocess.run(
            cmd,
            cwd=self.base,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )

    def assert_failed_cleanly(self, proc, code: int) -> None:
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stdout + proc.stderr)

    def test_valid_archive_is_verified_and_read_only(self) -> None:
        before = sorted(
            str(path.relative_to(self.base)) for path in self.base.rglob("*")
        )
        proc = self.run_verify()
        after = sorted(
            str(path.relative_to(self.base)) for path in self.base.rglob("*")
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("OK: 2 files, 12 bytes verified", proc.stdout)
        self.assertIn("streaming SHA-256", proc.stdout)
        self.assertEqual(proc.stderr, "")
        self.assertEqual(before, after)

    def test_relative_inputs_resolve_against_project_root(self) -> None:
        try:
            rel_archive = Path(os.path.relpath(self.archive, ROOT))
            rel_inventory = Path(os.path.relpath(self.inventory, ROOT))
        except ValueError:
            self.skipTest("temporary directory and project root are on different drives")
        # cwd is the temp dir, not the project root, so cwd-relative resolving would fail.
        proc = self.run_verify(archive=rel_archive, inventory=rel_inventory)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("OK: 2 files, 12 bytes verified", proc.stdout)

    def test_missing_file_is_reported(self) -> None:
        (self.archive / "sub" / "b.bin").unlink()
        proc = self.run_verify()
        self.assert_failed_cleanly(proc, 1)
        self.assertIn("MISSING: sub/b.bin", proc.stdout)
        self.assertIn("missing=1", proc.stdout)

    def test_changed_size_is_reported(self) -> None:
        self.write_file("a.txt", b"alphaX")
        proc = self.run_verify()
        self.assert_failed_cleanly(proc, 1)
        self.assertIn("CHANGED: a.txt (size expected 5, actual 6)", proc.stdout)
        self.assertIn("changed=1", proc.stdout)

    def test_changed_hash_with_same_size_is_reported(self) -> None:
        self.write_file("a.txt", b"alphb")
        proc = self.run_verify()
        self.assert_failed_cleanly(proc, 1)
        self.assertIn("CHANGED: a.txt (SHA-256 expected", proc.stdout)
        self.assertIn("changed=1", proc.stdout)

    def test_unexpected_file_is_reported(self) -> None:
        self.write_file("extra/note.txt", b"extra")
        proc = self.run_verify()
        self.assert_failed_cleanly(proc, 1)
        self.assertIn("UNEXPECTED: extra/note.txt", proc.stdout)
        self.assertIn("unexpected=1", proc.stdout)

    def test_expected_file_replaced_by_directory_is_reported(self) -> None:
        (self.archive / "a.txt").unlink()
        (self.archive / "a.txt").mkdir()
        proc = self.run_verify()
        self.assert_failed_cleanly(proc, 1)
        self.assertIn("CHANGED: a.txt (not a regular file)", proc.stdout)

    def test_invalid_and_escaping_inventory_paths_are_rejected(self) -> None:
        outside = self.base / "outside.txt"
        outside.write_bytes(b"outside")
        bad_paths = [
            "",
            "../outside.txt",
            "sub/../../outside.txt",
            "/outside.txt",
            "./a.txt",
            "a//b.txt",
            "a/./b.txt",
            "a/b/",
            "a\\b.txt",
            "C:\\temp\\x.txt",
            "C:/temp/x.txt",
            "C:relative.txt",
            "\\\\server\\share\\x.txt",
            "//server/share/x.txt",
            "file.txt:stream",
            "bad\x00name.txt",
            "bad\nname.txt",
            "bad?.txt",
        ]
        for bad in bad_paths:
            with self.subTest(path=bad):
                self.write_inventory([[bad, 1, VALID_HASH]])
                proc = self.run_verify()
                self.assert_failed_cleanly(proc, 2)
                self.assertIn("ERROR:", proc.stderr)
                self.assertIn("invalid", proc.stderr)
                self.assertNotIn("OK:", proc.stdout)

    def test_duplicate_inventory_paths_are_rejected(self) -> None:
        digest = hashlib.sha256(b"alpha").hexdigest()
        cases = {
            "exact": [["a.txt", 5, digest], ["a.txt", 5, digest]],
            "case-insensitive": [["a.txt", 5, digest], ["A.TXT", 5, digest]],
            "file-directory-conflict": [
                ["a.txt", 5, digest],
                ["a.txt/child", 5, digest],
            ],
        }
        for label, rows in cases.items():
            with self.subTest(case=label):
                self.write_inventory(rows)
                proc = self.run_verify()
                self.assert_failed_cleanly(proc, 2)
                self.assertIn("ERROR:", proc.stderr)
                if label == "file-directory-conflict":
                    self.assertIn("conflicting file/directory", proc.stderr)
                else:
                    self.assertIn("duplicate", proc.stderr.lower())

    def test_malformed_inventory_is_rejected_cleanly(self) -> None:
        digest = hashlib.sha256(b"alpha").hexdigest()
        bad_payloads = [
            "[]",
            "{not json",
            json.dumps({"excluded": {}}),
            json.dumps({"files": "nope"}),
            json.dumps({"files": [["a.txt", 5]]}),
            json.dumps({"files": [["a.txt", -1, digest]]}),
            json.dumps({"files": [["a.txt", True, digest]]}),
            json.dumps({"files": [["a.txt", 5, "abc"]]}),
            json.dumps({"files": [["a.txt", 5, digest]], "excluded": []}),
            json.dumps({"files": [["a.txt", 5, digest]], "excluded": {".log": -1}}),
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload[:70]):
                self.inventory.write_text(payload, encoding="utf-8")
                proc = self.run_verify()
                self.assert_failed_cleanly(proc, 2)
                self.assertIn("ERROR:", proc.stderr)

    def test_missing_archive_gives_clear_optional_error(self) -> None:
        missing = self.base / "absent-archive"
        proc = self.run_verify(archive=missing)
        self.assert_failed_cleanly(proc, 2)
        self.assertIn("optional private archive is not available", proc.stderr)
        self.assertIn("--archive", proc.stderr)
        self.assertEqual(proc.stdout, "")

    def test_archive_path_not_directory_is_clear(self) -> None:
        not_dir = self.base / "not-a-dir"
        not_dir.write_bytes(b"x")
        proc = self.run_verify(archive=not_dir)
        self.assert_failed_cleanly(proc, 2)
        self.assertIn("not a directory", proc.stderr)

    def test_missing_inventory_gives_clear_error(self) -> None:
        proc = self.run_verify(inventory=self.base / "absent.json")
        self.assert_failed_cleanly(proc, 2)
        self.assertIn("inventory not found", proc.stderr)
        self.assertEqual(proc.stdout, "")

    def _make_symlink(self, link: Path, target: Path, target_is_directory: bool) -> bool:
        try:
            os.symlink(target, link, target_is_directory=target_is_directory)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable on this platform: {exc}")
        self.addCleanup(self._remove_link, link)
        return True

    def _make_dir_link(self, link: Path, target: Path) -> None:
        """Create a directory symlink, or an unprivileged Windows junction."""
        try:
            os.symlink(target, link, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            if os.name != "nt":
                self.skipTest(f"directory symlinks unavailable: {exc}")
            proc = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(target)],
                cwd=self.base,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode != 0 or not os.path.lexists(link):
                self.skipTest("directory symlinks/junctions unavailable")
        self.addCleanup(self._remove_link, link)

    @staticmethod
    def _remove_link(path: Path) -> None:
        if not os.path.lexists(path):
            return
        try:
            os.unlink(path)
        except OSError:
            try:
                os.rmdir(path)
            except OSError:
                pass

    def test_symlink_file_escape_is_rejected(self) -> None:
        outside = self.base / "outside-target.txt"
        outside.write_bytes(b"outside")
        link = self.archive / "a.txt"
        link.unlink()
        self._make_symlink(link, outside, False)
        # Inventory matches the outside target, so following the link would pass.
        rows = self.default_rows()
        rows[0] = ["a.txt", len(b"outside"), hashlib.sha256(b"outside").hexdigest()]
        self.write_inventory(rows)
        proc = self.run_verify()
        self.assert_failed_cleanly(proc, 1)
        self.assertIn("UNSAFE: a.txt", proc.stdout)
        self.assertIn("symlink or reparse point", proc.stdout)
        self.assertIn("unsafe=1", proc.stdout)
        self.assertEqual(outside.read_bytes(), b"outside")

    def test_symlink_directory_escape_is_rejected(self) -> None:
        outside_dir = self.base / "outside-dir"
        outside_dir.mkdir()
        secret = outside_dir / "secret.bin"
        secret.write_bytes(b"secret")
        self._make_dir_link(self.archive / "expected-link", outside_dir)
        self._make_dir_link(self.archive / "linked", outside_dir)
        # Inventory expects the link path itself as a file and a file through the
        # linked directory. A buggy follower would accept linked/secret.bin.
        rows = self.default_rows() + [
            ["expected-link", 0, "0" * 64],
            ["linked/secret.bin", 6, hashlib.sha256(b"secret").hexdigest()],
        ]
        self.write_inventory(rows)
        proc = self.run_verify()
        self.assert_failed_cleanly(proc, 1)
        self.assertIn("UNSAFE: expected-link", proc.stdout)
        self.assertIn("UNSAFE: linked", proc.stdout)
        self.assertIn("UNSAFE: linked/secret.bin", proc.stdout)
        self.assertIn("unsafe=3", proc.stdout)
        self.assertEqual(secret.read_bytes(), b"secret")


if __name__ == "__main__":
    unittest.main()
