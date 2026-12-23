"""Offline tests for Maya 2024/2027 version parsing, paths and isolation."""

from __future__ import annotations

import argparse
import contextlib
import importlib.machinery
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cc_lab.render import (
    cli,
    exr_io,
    extract,
    maya_build,
    maya_version,
    profile,
    specs,
)


def _make_fake_install(program_files, version, *, mayapy=True,
                       render=True, oiio=True, oiio_dir=None):
    root = Path(program_files)
    maya_bin = root / "Autodesk" / ("Maya%s" % version) / "bin"
    maya_bin.mkdir(parents=True, exist_ok=True)
    if mayapy:
        (maya_bin / "mayapy.exe").write_bytes(b"dummy mayapy")
    if render:
        (maya_bin / "Render.exe").write_bytes(b"dummy render")
    if oiio:
        arnold_dir = oiio_dir or ("maya%s" % version)
        oiio_bin = root / "Autodesk" / "Arnold" / arnold_dir / "bin"
        oiio_bin.mkdir(parents=True, exist_ok=True)
        (oiio_bin / "oiiotool.exe").write_bytes(b"dummy oiio")
    return root


def _program_files_env(root):
    return {
        "ProgramW6432": str(root),
        "ProgramFiles": str(root),
    }


def _write_solid_atlas(path, layout, colors):
    width = layout["resolution"]["width"]
    height = layout["resolution"]["height"]
    cols = layout["patch_grid"]["cols"]
    rows = layout["patch_grid"]["rows"]
    tiles = layout["tiles"]
    out_rows = []
    for y in range(height):
        row = []
        for x in range(width):
            tile = next(
                t for t in tiles
                if t["pixel_rect"]["x"] <= x < t["pixel_rect"]["x"] +
                t["pixel_rect"]["width"] and
                t["pixel_rect"]["y"] <= y < t["pixel_rect"]["y"] +
                t["pixel_rect"]["height"])
            rect = tile["pixel_rect"]
            rx = x - rect["x"]
            ry = y - rect["y"]
            pcol = min(cols - 1, int(rx * cols / rect["width"]))
            prow = min(rows - 1, int(ry * rows / rect["height"]))
            row.extend(tuple(colors[prow * cols + pcol]))
        out_rows.append(row)
    exr_io.write_rgb_exr(path, width, height, out_rows)


class VersionParsingTests(unittest.TestCase):
    def test_parse_supported_versions_and_reject_unknown(self):
        self.assertEqual(maya_version.DEFAULT_MAYA_VERSION, "2024")
        self.assertEqual(maya_version.SUPPORTED_MAYA_VERSIONS, ("2024", "2027"))
        for value, expected in (
                ("2024", "2024"), ("2027", "2027"), (" 2027 ", "2027"),
                (2024, "2024"), (2027, "2027")):
            self.assertEqual(maya_version.parse_maya_version(value), expected)
        for bad in ("2025", "2024.0", 2025, "Maya2027", "", None, True, 2024.0):
            with self.assertRaises(maya_version.MayaVersionError):
                maya_version.parse_maya_version(bad)

    def test_actual_version_match_and_mismatch(self):
        self.assertEqual(maya_version.actual_maya_version_major("2024"), "2024")
        self.assertEqual(maya_version.actual_maya_version_major("2024.2"), "2024")
        self.assertEqual(maya_version.actual_maya_version_major("2027"), "2027")
        self.assertEqual(maya_version.actual_maya_version_major("2027.1"), "2027")
        self.assertEqual(
            maya_version.actual_maya_version_major("2027 Update 1"), "2027")
        info = maya_version.validate_actual_maya_version("2027.1", "2027")
        self.assertEqual(info, {
            "target": "2027",
            "actual": "2027.1",
            "actual_major": "2027",
            "match": True,
        })
        with self.assertRaises(maya_version.MayaVersionError) as ctx:
            maya_version.validate_actual_maya_version("2024", "2027")
        text = str(ctx.exception)
        self.assertIn("Maya version mismatch", text)
        self.assertIn("target=2027", text)
        self.assertIn("actual='2024'", text)
        self.assertIn("silent fallback", text)
        for bad in ("", "unknown", None, True):
            with self.assertRaises(maya_version.MayaVersionError):
                maya_version.actual_maya_version_major(bad)


class PathResolutionTests(unittest.TestCase):
    def test_version_scoped_windows_paths_and_no_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            program_files = Path(tmp) / "ProgramFiles"
            _make_fake_install(program_files, "2024")
            root_2024 = program_files / "Autodesk" / "Maya2024"
            self.assertEqual(
                maya_version.default_mayapy_path("2024", program_files),
                root_2024 / "bin" / "mayapy.exe")
            self.assertEqual(
                maya_version.default_render_exe_path("2024", program_files),
                root_2024 / "bin" / "Render.exe")
            self.assertEqual(
                maya_version.default_oiio_path("2024", program_files),
                program_files / "Autodesk" / "Arnold" / "maya2024" /
                "bin" / "oiiotool.exe")
            home = Path(tmp) / "home"
            self.assertEqual(
                maya_version.default_maya_env_path("2027", home),
                home / "Documents" / "maya" / "2027" / "Maya.env")
            tools_2024 = maya_version.resolve_maya_tools(
                "2024", program_files=program_files)
            self.assertEqual(tools_2024["mayapy"]["source"], "auto")
            self.assertTrue(tools_2024["mayapy"]["exists"])
            self.assertEqual(tools_2024["oiio"]["source"], "auto")
            # Target 2027 must never fall back to installed 2024 tools.
            tools_2027 = maya_version.resolve_maya_tools(
                "2027", program_files=program_files)
            self.assertEqual(tools_2027["mayapy"]["source"], "unresolved")
            self.assertIsNone(tools_2027["mayapy"]["path"])
            self.assertFalse(tools_2027["mayapy"]["exists"])
            self.assertEqual(
                tools_2027["mayapy"]["display"],
                "<Maya2027>/bin/mayapy.exe")
            self.assertNotIn("2024", json.dumps(tools_2027))
            # Both installed: resolution picks only the requested version.
            _make_fake_install(program_files, "2027")
            tools_2027 = maya_version.resolve_maya_tools(
                "2027", program_files=program_files)
            self.assertEqual(tools_2027["mayapy"]["source"], "auto")
            self.assertEqual(
                Path(tools_2027["mayapy"]["path"]).resolve(),
                (program_files / "Autodesk" / "Maya2027" / "bin" /
                 "mayapy.exe").resolve())
            self.assertEqual(tools_2027["render_exe"]["source"], "auto")
            self.assertEqual(tools_2027["oiio"]["source"], "auto")
            self.assertEqual(
                Path(tools_2027["render_exe"]["path"]).resolve(),
                (program_files / "Autodesk" / "Maya2027" / "bin" /
                 "Render.exe").resolve())

    def test_explicit_override_and_arnold_case_variant(self):
        with tempfile.TemporaryDirectory() as tmp:
            program_files = Path(tmp) / "ProgramFiles"
            _make_fake_install(
                program_files, "2027", oiio_dir="Maya2027")
            oiio_path = maya_version.default_oiio_path("2027", program_files)
            self.assertTrue(Path(oiio_path).is_file())
            self.assertEqual(
                Path(oiio_path).parent.parent.name.lower(), "maya2027")
            explicit = Path(tmp) / "custom" / "mayapy.exe"
            tools = maya_version.resolve_maya_tools(
                "2024", mayapy=str(explicit), render_exe=r"C:\tools\Render.exe",
                oiiotool=r"C:\tools\oiiotool.exe",
                program_files=program_files)
            self.assertEqual(tools["mayapy"]["source"], "explicit")
            self.assertEqual(tools["mayapy"]["display"], str(explicit))
            self.assertFalse(tools["mayapy"]["exists"])
            self.assertEqual(tools["render_exe"]["display"], r"C:\tools\Render.exe")
            self.assertEqual(tools["oiio"]["display"], r"C:\tools\oiiotool.exe")
            with self.assertRaises(maya_version.MayaVersionError):
                maya_version.resolve_maya_tool(
                    "mayapy", "2026", program_files=program_files)


class VersionedProfileTests(unittest.TestCase):
    def test_default_2024_compatibility_and_2027_default_lookup(self):
        self.assertEqual(profile.MAYA_VERSION_DIR, "2024")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile_dir = root / "run" / "profile"
            self.assertEqual(
                profile.profile_maya_env_target(profile_dir),
                profile_dir / "2024" / "Maya.env")
            self.assertEqual(
                profile.profile_maya_env_target(profile_dir, "2027"),
                profile_dir / "2027" / "Maya.env")

            docs = root / "Documents" / "maya"
            (docs / "2024").mkdir(parents=True)
            env_2024 = docs / "2024" / "Maya.env"
            env_2024.write_bytes(b"MAYA_2024=1\n")
            (docs / "2027").mkdir(parents=True)
            env_2027 = docs / "2027" / "Maya.env"
            env_2027.write_bytes(b"MAYA_2027=1\n")

            def fake_versioned_env(maya_version=maya_version.DEFAULT_MAYA_VERSION):
                return docs / str(maya_version) / "Maya.env"

            with mock.patch.object(
                    profile, "default_local_maya_env",
                    side_effect=fake_versioned_env):
                resolved_2024 = profile.resolve_maya_env_source("default")
                self.assertEqual(resolved_2024.resolve(), env_2024.resolve())
                resolved_2027 = profile.resolve_maya_env_source(
                    "default", maya_version="2027")
                self.assertEqual(resolved_2027.resolve(), env_2027.resolve())
                # 2027 must not fall back to an existing 2024 source.
                env_2027.unlink()
                with self.assertRaises(profile.ProfileError) as ctx:
                    profile.resolve_maya_env_source(
                        "default", maya_version="2027")
                text = str(ctx.exception)
                self.assertIn("local Maya 2027 Maya.env not found", text)
                self.assertIn("--maya-env", text)
                self.assertIn("--no-maya-env", text)
                self.assertNotIn("local Maya 2024", text)

    def test_2027_profile_copy_target_and_protections(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "maya2027.env"
            payload = b"MAYA_PLUG_IN_PATH=C:/example/2027\nSENTINEL_2027=1\n"
            source.write_bytes(payload)
            profile_dir = root / "run" / "profile"
            preflight = profile.validate_isolated_profile(
                profile_dir, mode="explicit", source_path=source,
                maya_version="2027")
            self.assertEqual(preflight["mode"], "explicit")
            self.assertEqual(preflight["bytes"], len(payload))
            self.assertFalse(profile_dir.exists())
            info = profile.prepare_isolated_profile(
                profile_dir, mode="explicit", source_path=source,
                maya_version="2027")
            self.assertEqual(info, {
                "mode": "explicit",
                "copied": True,
                "bytes": len(payload),
                "existing_preserved": False,
            })
            self.assertEqual(
                profile.profile_maya_env_target(
                    profile_dir, "2027").read_bytes(), payload)
            self.assertFalse((profile_dir / "2024").exists())
            # Existing profile directory is protected from reuse in copy mode.
            with self.assertRaises(profile.ProfileError):
                profile.prepare_isolated_profile(
                    profile_dir, mode="explicit", source_path=source,
                    maya_version="2027")
            disabled = profile.prepare_isolated_profile(
                profile_dir, mode="disabled", maya_version="2027")
            self.assertEqual(disabled["mode"], "disabled")
            self.assertTrue(disabled["existing_preserved"])
            # Existing 2027 profile file preserved when disabled on a fresh dir.
            other = root / "other" / "profile"
            target = profile.profile_maya_env_target(other, "2027")
            target.parent.mkdir(parents=True)
            target.write_bytes(b"EXISTING_2027=1\n")
            disabled_other = profile.prepare_isolated_profile(
                other, mode="disabled", maya_version="2027")
            self.assertTrue(disabled_other["existing_preserved"])
            self.assertEqual(target.read_bytes(), b"EXISTING_2027=1\n")
            with self.assertRaises(profile.ProfileError):
                profile.resolve_maya_env_source("disabled", maya_version="2026")
            with self.assertRaises(profile.ProfileError):
                profile.profile_maya_env_target(profile_dir, "2026")


class BuildCliVersionTests(unittest.TestCase):
    def _fake_run_factory(self, calls, actual_version="2027",
                          report_target="2027", layout_version="2027"):
        def fake_run(command, cwd=None, env=None, stdout=None, stderr=None,
                     timeout=None):
            calls.append({"command": command, "cwd": cwd, "env": env})
            out_dir = Path(command[command.index("--out-dir") + 1])
            (out_dir / "scene.ma").write_text("// fake scene\n", encoding="utf-8")
            (out_dir / "layout.json").write_text(
                json.dumps({
                    "camera": {"shape": "cc_orthoShape1"},
                    "maya_version": layout_version,
                }),
                encoding="utf-8")
            (out_dir / "build_report.json").write_text(
                json.dumps({
                    "status": "built",
                    "target_maya_version": report_target,
                    "environment": {"maya_version": actual_version},
                }),
                encoding="utf-8")
            if stdout is not None:
                stdout.write(b"FAKE_BUILD_OK\n")
            return SimpleNamespace(returncode=0)
        return fake_run

    def test_dry_run_2027_uses_versioned_paths_without_cross_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            program_files = _make_fake_install(root / "ProgramFiles", "2024")
            env = os.environ.copy()
            env.update(_program_files_env(program_files))
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["PYTHONPATH"] = str(ROOT)
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "cc_lab.render",
                 "--maya-version", "2027", "--renderer", "vray", "--json"],
                cwd=str(root), env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            plan = json.loads(proc.stdout)
            self.assertEqual(plan["maya_version"], "2027")
            self.assertEqual(plan["maya_tools"]["mayapy"]["source"], "unresolved")
            self.assertEqual(
                plan["maya_tools"]["mayapy"]["path"],
                "<Maya2027>/bin/mayapy.exe")
            self.assertEqual(
                plan["maya_tools"]["render_exe"]["path"],
                "<Maya2027>/bin/Render.exe")
            self.assertEqual(
                plan["maya_tools"]["oiiotool"]["path"],
                "<Autodesk/Arnold/maya2027>/bin/oiiotool.exe")
            entry = plan["renderers"][0]
            self.assertEqual(entry["maya_version"], "2027")
            self.assertEqual(entry["layout"]["maya_version"], "2027")
            commands = entry["commands"]
            self.assertIn("--maya-version", commands["build"])
            self.assertEqual(
                commands["build"][commands["build"].index("--maya-version") + 1],
                "2027")
            self.assertEqual(commands["render_batch"][0], "<Maya2027>/bin/Render.exe")
            self.assertEqual(
                commands["extract"][commands["extract"].index("--maya-version") + 1],
                "2027")
            self.assertEqual(
                commands["extract"][commands["extract"].index("--oiio") + 1],
                "<Autodesk/Arnold/maya2027>/bin/oiiotool.exe")
            self.assertNotIn("Maya2024", json.dumps(plan))
            self.assertEqual(list(root.iterdir()), [program_files])

    def test_dry_run_explicit_overrides_and_invalid_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            program_files = _make_fake_install(root / "ProgramFiles", "2027")
            env = os.environ.copy()
            env.update(_program_files_env(program_files))
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["PYTHONPATH"] = str(ROOT)
            explicit = root / "custom-mayapy.exe"
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "cc_lab.render",
                 "--maya-version", "2027", "--renderer", "arnold",
                 "--mayapy", str(explicit),
                 "--render-exe", r"C:\override\Render.exe",
                 "--oiio", r"C:\override\oiiotool.exe", "--json"],
                cwd=str(root), env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            plan = json.loads(proc.stdout)
            self.assertEqual(plan["maya_tools"]["mayapy"]["source"], "explicit")
            self.assertEqual(plan["maya_tools"]["mayapy"]["path"], str(explicit))
            self.assertEqual(
                plan["maya_tools"]["render_exe"]["path"], r"C:\override\Render.exe")
            self.assertEqual(
                plan["maya_tools"]["oiiotool"]["path"], r"C:\override\oiiotool.exe")
            self.assertEqual(
                plan["renderers"][0]["commands"]["render_batch"][0],
                r"C:\override\Render.exe")
            bad = subprocess.run(
                [sys.executable, "-B", "-m", "cc_lab.render",
                 "--maya-version", "2026", "--json"],
                cwd=str(root), env=env, capture_output=True, text=True, timeout=60)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("invalid choice", bad.stderr)
            self.assertEqual(bad.stdout, "")

    def test_build_2027_auto_resolves_and_records_actual_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            program_files = _make_fake_install(root / "ProgramFiles", "2027")
            source = root / "maya2027.env"
            payload = b"MAYA_PLUG_IN_PATH=C:/example/2027\n"
            source.write_bytes(payload)
            out_dir = root / "out"
            args = cli.build_parser().parse_args([
                "--build", "--renderer", "vray", "--maya-version", "2027",
                "--maya-env", str(source), "--out-dir", str(out_dir),
                "--tile-width", "64", "--tile-height", "40", "--json"])
            calls = []
            capture = io.StringIO()
            with mock.patch.dict(os.environ, _program_files_env(program_files)):
                with mock.patch.object(
                        cli.subprocess, "run",
                        side_effect=self._fake_run_factory(calls)):
                    with contextlib.redirect_stdout(capture):
                        rc = cli.run_build(args)
            self.assertEqual(rc, 0)
            result = json.loads(capture.getvalue())
            self.assertEqual(result["maya_version"], "2027")
            run = result["runs"][0]
            self.assertEqual(run["maya_version"], "2027")
            self.assertEqual(run["actual_maya_version"], "2027")
            self.assertTrue(run["maya_version_verified"])
            self.assertEqual(run["mayapy_source"], "auto")
            self.assertEqual(run["maya_env"], {
                "mode": "explicit",
                "copied": True,
                "bytes": len(payload),
                "existing_preserved": False,
            })
            self.assertEqual(
                run["profile_version_dir"],
                str((out_dir / "profile" / "2027").resolve()))
            self.assertEqual(
                profile.profile_maya_env_target(
                    out_dir / "profile", "2027").read_bytes(), payload)
            self.assertFalse((out_dir / "profile" / "2024").exists())
            self.assertEqual(
                Path(calls[0]["command"][0]).resolve(),
                (program_files / "Autodesk" / "Maya2027" / "bin" /
                 "mayapy.exe").resolve())
            self.assertIn("--maya-version", calls[0]["command"])
            self.assertEqual(
                calls[0]["command"][calls[0]["command"].index("--maya-version") + 1],
                "2027")
            commands = run["commands"]
            self.assertEqual(
                commands["build"][commands["build"].index("--maya-version") + 1],
                "2027")
            self.assertEqual(
                commands["build"][commands["build"].index("--maya-env") + 1],
                str(source))
            self.assertEqual(commands["build"][-1], out_dir.as_posix())
            self.assertEqual(
                Path(commands["render_batch"][0]).resolve(),
                (program_files / "Autodesk" / "Maya2027" / "bin" /
                 "Render.exe").resolve())
            self.assertEqual(
                Path(commands["extract"][commands["extract"].index("--oiio") + 1]).resolve(),
                (program_files / "Autodesk" / "Arnold" / "maya2027" / "bin" /
                 "oiiotool.exe").resolve())
            self.assertEqual(
                commands["extract"][commands["extract"].index("--maya-version") + 1],
                "2027")
            render_env = run["render_environment"]
            self.assertEqual(
                render_env["MAYA_APP_DIR"],
                str((out_dir / "profile").resolve()))
            self.assertEqual(render_env["TEMP"], str((out_dir / "tmp").resolve()))

    def test_build_2027_missing_mayapy_does_not_use_2024(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            program_files = _make_fake_install(root / "ProgramFiles", "2024")
            args = cli.build_parser().parse_args([
                "--build", "--renderer", "vray", "--maya-version", "2027",
                "--no-maya-env", "--out-dir", str(root / "out")])
            with mock.patch.dict(os.environ, _program_files_env(program_files)):
                with self.assertRaises(cli.CliError) as ctx:
                    cli.run_build(args)
            text = str(ctx.exception)
            self.assertIn("Maya 2027", text)
            self.assertIn("Maya2027", text)
            self.assertIn("no cross-version fallback", text)
            self.assertNotIn("Maya2024", text)
            self.assertFalse((root / "out").exists())

    def test_build_2027_default_maya_env_does_not_fall_back_to_2024(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            program_files = _make_fake_install(root / "ProgramFiles", "2027")
            docs = root / "Documents" / "maya"
            (docs / "2024").mkdir(parents=True)
            (docs / "2024" / "Maya.env").write_bytes(b"OLD_2024=1\n")
            args = cli.build_parser().parse_args([
                "--build", "--renderer", "vray", "--maya-version", "2027",
                "--out-dir", str(root / "out")])
            with mock.patch.dict(os.environ, _program_files_env(program_files)):
                with mock.patch.object(
                        profile, "default_local_maya_env",
                        side_effect=lambda version="2024": docs / str(version) /
                        "Maya.env"):
                    with self.assertRaises(cli.CliError) as ctx:
                        cli.run_build(args)
            text = str(ctx.exception)
            self.assertIn("local Maya 2027 Maya.env not found", text)
            self.assertIn("--maya-env", text)
            self.assertIn("--no-maya-env", text)
            self.assertFalse((root / "out").exists())

    def test_build_report_actual_version_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            program_files = _make_fake_install(root / "ProgramFiles", "2027")
            source = root / "maya2027.env"
            source.write_bytes(b"MAYA=1\n")
            out_dir = root / "out"
            args = cli.build_parser().parse_args([
                "--build", "--renderer", "vray", "--maya-version", "2027",
                "--maya-env", str(source), "--out-dir", str(out_dir),
                "--json"])
            calls = []
            capture = io.StringIO()
            with mock.patch.dict(os.environ, _program_files_env(program_files)):
                with mock.patch.object(
                        cli.subprocess, "run",
                        side_effect=self._fake_run_factory(
                            calls, actual_version="2024",
                            report_target="2027", layout_version="2027")):
                    with self.assertRaises(cli.CliError) as ctx:
                        with contextlib.redirect_stdout(capture):
                            cli.run_build(args)
            text = str(ctx.exception)
            self.assertIn("version verification failed", text)
            self.assertIn("target=2027", text)
            self.assertIn("actual='2024'", text)
            self.assertEqual(capture.getvalue(), "")


class BuilderVersionTests(unittest.TestCase):
    def _namespace(self, root, version=None, profile_version="2027",
                   app_is_version_dir=False):
        run_dir = root / "run"
        profile_root = run_dir / "profile"
        app_dir = profile_root / profile_version if app_is_version_dir else profile_root
        (profile_root / profile_version).mkdir(parents=True, exist_ok=True)
        texture = root / "texture.exr"
        texture.write_bytes(b"placeholder")
        ns = argparse.Namespace(
            renderer="vray",
            cases=str(specs.bundled_cases_path("vray")),
            texture=str(texture),
            texture_meta=str(specs.bundled_texture_meta_path()),
            out_dir=str(run_dir), tile_width=64, tile_height=40,
            tag=None, plugin_path=None)
        if version is not None:
            ns.maya_version = version
        return ns, app_dir, run_dir

    def test_validate_project_version_defaults_and_profile_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = os.environ.get("MAYA_APP_DIR")
            try:
                ns, app_dir, run_dir = self._namespace(
                    root, version=None, profile_version="2024")
                os.environ["MAYA_APP_DIR"] = str(app_dir)
                project = maya_build.validate_project(ns)
                self.assertEqual(project["maya_version"], "2024")
                self.assertEqual(project["layout"]["maya_version"], "2024")

                ns_2027, app_2027, _ = self._namespace(
                    root / "v2027", version="2027", profile_version="2027")
                os.environ["MAYA_APP_DIR"] = str(app_2027)
                project_2027 = maya_build.validate_project(ns_2027)
                self.assertEqual(project_2027["maya_version"], "2027")
                self.assertEqual(
                    project_2027["layout"]["maya_version"], "2027")
                self.assertEqual(
                    project_2027["profile_version_dir"].name, "2027")

                # Only a 2024 profile directory exists while target is 2027.
                ns_bad_profile, app_bad, run_bad = self._namespace(
                    root / "mix", version="2027", profile_version="2024")
                os.environ["MAYA_APP_DIR"] = str(app_bad)
                with self.assertRaises(maya_build.BuildError) as ctx:
                    maya_build.validate_project(ns_bad_profile)
                self.assertIn(
                    "missing isolated profile version directory for Maya 2027",
                    str(ctx.exception))
                self.assertFalse((run_bad / "scene.ma").exists())

                ns_bad_version, app_v, _ = self._namespace(
                    root / "badver", version="2026", profile_version="2027")
                os.environ["MAYA_APP_DIR"] = str(app_v)
                with self.assertRaises(maya_build.BuildError):
                    maya_build.validate_project(ns_bad_version)

                # Legacy direct version-directory MAYA_APP_DIR still accepted.
                ns_direct, app_direct, _ = self._namespace(
                    root / "direct", version="2027", profile_version="2027",
                    app_is_version_dir=True)
                os.environ["MAYA_APP_DIR"] = str(app_direct)
                direct = maya_build.validate_project(ns_direct)
                self.assertEqual(direct["maya_version"], "2027")
            finally:
                if old is None:
                    os.environ.pop("MAYA_APP_DIR", None)
                else:
                    os.environ["MAYA_APP_DIR"] = old

    def test_check_runtime_maya_version(self):
        class FakeCmds:
            def __init__(self, version):
                self.version = version
                self.queries = []

            def about(self, version=False, apiVersion=False):
                self.queries.append({"version": version, "apiVersion": apiVersion})
                if version:
                    if self.version is None:
                        raise RuntimeError("no version")
                    return self.version
                if apiVersion:
                    return 2027
                raise AssertionError("unexpected about query")

        good = maya_build.check_runtime_maya_version(FakeCmds("2027"), "2027")
        self.assertEqual(good["actual_major"], "2027")
        good_patch = maya_build.check_runtime_maya_version(FakeCmds("2027.1"), "2027")
        self.assertEqual(good_patch["actual"], "2027.1")
        with self.assertRaises(maya_build.BuildError) as ctx:
            maya_build.check_runtime_maya_version(FakeCmds("2024"), "2027")
        self.assertIn("version mismatch", str(ctx.exception))
        self.assertEqual(ctx.exception.actual_maya_version, "2024")
        self.assertEqual(ctx.exception.target_maya_version, "2027")
        with self.assertRaises(maya_build.BuildError):
            maya_build.check_runtime_maya_version(FakeCmds(None), "2027")

    def test_build_scene_rejects_version_mismatch_at_startup_before_scene(self):
        calls = []

        class FakeCmdsModule(types.ModuleType):
            def __init__(self, name):
                super().__init__(name)

            def about(self, **kwargs):
                calls.append(kwargs)
                if kwargs.get("batch"):
                    return True
                if kwargs.get("version"):
                    return "2024"
                raise AssertionError("unexpected about query: %r" % (kwargs,))

            def file(self, *args, **kwargs):
                raise AssertionError("scene was touched before version check")

        modules = {
            "maya": types.ModuleType("maya"),
            "maya.standalone": types.ModuleType("maya.standalone"),
            "maya.cmds": FakeCmdsModule("maya.cmds"),
            "maya.mel": types.ModuleType("maya.mel"),
        }
        modules["maya"].__path__ = []
        modules["maya.standalone"].initialize = lambda **kwargs: None
        uninitialized = []
        modules["maya.standalone"].uninitialize = lambda: uninitialized.append(True)

        class Finder:
            def find_spec(self, fullname, path=None, target=None):
                if fullname in modules:
                    return importlib.machinery.ModuleSpec(fullname, self)
                return None

            def create_module(self, spec):
                return modules[spec.name]

            def exec_module(self, module):
                pass

        saved_meta = list(sys.meta_path)
        saved_modules = {
            name: sys.modules.get(name) for name in modules}
        try:
            sys.meta_path.insert(0, Finder())
            for name in modules:
                sys.modules.pop(name, None)
            project = {"maya_version": "2027", "renderer": "vray"}
            report = {"status": "in_progress"}
            with self.assertRaises(maya_build.BuildError) as ctx:
                maya_build.build_scene_maya(project, report)
            self.assertIn("version mismatch", str(ctx.exception))
            self.assertIn("target=2027", str(ctx.exception))
            self.assertIn("actual='2024'", str(ctx.exception))
            self.assertEqual(calls, [{"batch": True}, {"version": True}])
            self.assertEqual(report["target_maya_version"], "2027")
            self.assertEqual(report["actual_maya_version"], "2024")
            self.assertFalse(report["maya_version_verified"])
            self.assertEqual(len(uninitialized), 1)
        finally:
            sys.meta_path[:] = saved_meta
            for name, previous in saved_modules.items():
                if previous is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = previous


class ExtractVersionTests(unittest.TestCase):
    def test_extract_oiio_resolution_is_version_scoped_and_overridable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            program_files = _make_fake_install(root / "ProgramFiles", "2024")
            with mock.patch.dict(os.environ, _program_files_env(program_files)):
                res_2027 = extract.resolve_extract_oiio("2027")
                self.assertIsNone(res_2027["path"])
                self.assertEqual(res_2027["source"], "unresolved")
                self.assertEqual(
                    res_2027["display"],
                    "<Autodesk/Arnold/maya2027>/bin/oiiotool.exe")
                res_2024 = extract.resolve_extract_oiio("2024")
                self.assertEqual(res_2024["source"], "auto")
                self.assertTrue(res_2024["exists"])
            _make_fake_install(program_files, "2027")
            with mock.patch.dict(os.environ, _program_files_env(program_files)):
                res_2027 = extract.resolve_extract_oiio("2027")
                self.assertEqual(res_2027["source"], "auto")
                self.assertEqual(
                    Path(res_2027["path"]).resolve(),
                    (program_files / "Autodesk" / "Arnold" / "maya2027" /
                     "bin" / "oiiotool.exe").resolve())
            explicit = root / "custom-oiiotool.exe"
            res_explicit = extract.resolve_extract_oiio(
                "2027", explicit=str(explicit))
            self.assertEqual(res_explicit["source"], "explicit")
            self.assertEqual(res_explicit["path"], str(explicit))
            with self.assertRaises(extract.ExtractError):
                extract.resolve_extract_oiio("2026")

    def test_extract_cli_2027_synthetic_without_oiio_records_version(self):
        meta = specs.validate_texture_meta(
            specs.load_json_strict(specs.bundled_texture_meta_path()),
            require_colors=True)
        layout = specs.build_layout(
            "vray", specs.cases_for_renderer("vray"), 64, 40, meta,
            maya_version="2027")
        colors = meta["colors"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            atlas = root / "atlas.exr"
            _write_solid_atlas(atlas, layout, colors)
            meta_path = root / "layout.json"
            meta_path.write_text(json.dumps(layout), encoding="utf-8")
            program_files = root / "ProgramFiles"
            program_files.mkdir()
            env = os.environ.copy()
            env.update(_program_files_env(program_files))
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["PYTHONPATH"] = str(ROOT)
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "cc_lab.render.extract",
                 "--exr", str(atlas), "--metadata", str(meta_path),
                 "--maya-version", "2027"],
                cwd=str(root), env=env, capture_output=True, text=True,
                timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            cells = json.loads(proc.stdout)
            self.assertEqual(cells["maya_version"], "2027")
            self.assertEqual(cells["renderer"], "vray")
            self.assertEqual(len(cells["cells"]), 72)
            self.assertTrue(cells["all_finite"])
            # Invalid version is rejected by argparse with no write.
            bad = subprocess.run(
                [sys.executable, "-B", "-m", "cc_lab.render.extract",
                 "--exr", str(atlas), "--metadata", str(meta_path),
                 "--maya-version", "2026"],
                cwd=str(root), env=env, capture_output=True, text=True,
                timeout=60)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("invalid choice", bad.stderr)

    def test_resolve_extract_version_layout_precedence_and_conflicts(self):
        self.assertEqual(
            extract.resolve_extract_maya_version({"maya_version": "2027"}),
            "2027")
        self.assertEqual(
            extract.resolve_extract_maya_version(
                {"maya_version": "2027"}, requested="2027"),
            "2027")
        with self.assertRaises(extract.ExtractError) as ctx:
            extract.resolve_extract_maya_version(
                {"maya_version": "2027"}, requested="2024")
        text = str(ctx.exception)
        self.assertIn("explicit Maya version 2024 conflicts", text)
        self.assertIn("layout.maya_version 2027", text)
        self.assertIn("refusing to mislabel", text)
        self.assertEqual(
            extract.resolve_extract_maya_version({}), "2024")
        self.assertEqual(
            extract.resolve_extract_maya_version({}, requested="2027"), "2027")
        self.assertEqual(
            extract.resolve_extract_maya_version(
                {"maya_version": None}, requested="2024"), "2024")
        with self.assertRaises(extract.ExtractError):
            extract.resolve_extract_maya_version(
                {"maya_version": "2026"})
        with self.assertRaises(extract.ExtractError):
            extract.resolve_extract_maya_version(
                {"maya_version": "2027"}, requested="2026")

    def test_extract_api_and_cli_follow_layout_and_reject_mismatch(self):
        meta = specs.validate_texture_meta(
            specs.load_json_strict(specs.bundled_texture_meta_path()),
            require_colors=True)
        layout = specs.build_layout(
            "vray", specs.cases_for_renderer("vray"), 64, 40, meta,
            maya_version="2027")
        legacy = json.loads(json.dumps(layout))
        legacy.pop("maya_version", None)
        colors = meta["colors"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            atlas = root / "atlas.exr"
            _write_solid_atlas(atlas, layout, colors)
            meta_2027 = root / "layout_2027.json"
            meta_2027.write_text(json.dumps(layout), encoding="utf-8")
            meta_legacy = root / "layout_legacy.json"
            meta_legacy.write_text(json.dumps(legacy), encoding="utf-8")

            # API: omitted version inherits layout; legacy missing defaults 2024.
            cells = extract.extract_patches(atlas, layout)
            self.assertEqual(cells["maya_version"], "2027")
            self.assertEqual(len(cells["cells"]), 72)
            cells_same = extract.extract_patches(
                atlas, layout, maya_version="2027")
            self.assertEqual(cells_same["maya_version"], "2027")
            cells_legacy = extract.extract_patches(atlas, legacy)
            self.assertEqual(cells_legacy["maya_version"], "2024")
            cells_legacy_explicit = extract.extract_patches(
                atlas, legacy, maya_version="2027")
            self.assertEqual(cells_legacy_explicit["maya_version"], "2027")
            with self.assertRaises(extract.ExtractError) as ctx:
                extract.extract_patches(
                    atlas, layout, maya_version="2024")
            self.assertIn("conflicts with layout.maya_version 2027",
                          str(ctx.exception))
            # Conflict fails before EXR read: missing EXR still reports conflict.
            with self.assertRaises(extract.ExtractError) as ctx:
                extract.extract_patches(
                    root / "missing.exr", layout, maya_version="2024")
            self.assertIn("conflicts with layout.maya_version 2027",
                          str(ctx.exception))

            # CLI: no --maya-version follows layout (exact mislabel regression).
            no_program_files = root / "NoProgramFiles"
            no_program_files.mkdir()
            with mock.patch.dict(
                    os.environ, _program_files_env(no_program_files)):
                default_out = root / "cells_default.json"
                capture = io.StringIO()
                with contextlib.redirect_stdout(capture):
                    code = extract.main([
                        "--exr", str(atlas), "--metadata", str(meta_2027),
                        "--output", str(default_out)])
                self.assertEqual(code, 0)
                self.assertEqual(
                    json.loads(default_out.read_text(encoding="utf-8"))
                    ["maya_version"], "2027")
                legacy_out = root / "cells_legacy.json"
                capture = io.StringIO()
                with contextlib.redirect_stdout(capture):
                    code = extract.main([
                        "--exr", str(atlas), "--metadata", str(meta_legacy),
                        "--output", str(legacy_out)])
                self.assertEqual(code, 0)
                self.assertEqual(
                    json.loads(legacy_out.read_text(encoding="utf-8"))
                    ["maya_version"], "2024")

                # CLI explicit mismatch fails before write; no partial JSON.
                conflict_out = root / "cells_conflict.json"
                capture = io.StringIO()
                with contextlib.redirect_stdout(capture), \
                        contextlib.redirect_stderr(capture):
                    code = extract.main([
                        "--exr", str(atlas), "--metadata", str(meta_2027),
                        "--maya-version", "2024",
                        "--output", str(conflict_out)])
                self.assertNotEqual(code, 0)
                self.assertIn("conflicts with layout.maya_version 2027",
                              capture.getvalue())
                self.assertFalse(conflict_out.exists())

    def test_extract_explicit_oiio_never_changes_version_source(self):
        meta = specs.validate_texture_meta(
            specs.load_json_strict(specs.bundled_texture_meta_path()),
            require_colors=True)
        layout = specs.build_layout(
            "vray", specs.cases_for_renderer("vray"), 64, 40, meta,
            maya_version="2027")
        colors = meta["colors"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            atlas = root / "atlas.exr"
            _write_solid_atlas(atlas, layout, colors)
            meta_path = root / "layout.json"
            meta_path.write_text(json.dumps(layout), encoding="utf-8")
            width = layout["resolution"]["width"]
            height = layout["resolution"]["height"]
            _, _, values = exr_io.read_rgb_exr(atlas)
            explicit_tool = root / "explicit-oiiotool.exe"

            # Explicit --oiio path is passed through while version stays layout's.
            capture = io.StringIO()
            with mock.patch.object(
                    extract, "load_exr_oiio",
                    return_value=(width, height, values)) as loader:
                with contextlib.redirect_stdout(capture):
                    code = extract.main([
                        "--exr", str(atlas), "--metadata", str(meta_path),
                        "--oiio", str(explicit_tool)])
            self.assertEqual(code, 0)
            parsed = json.loads(capture.getvalue())
            self.assertEqual(parsed["maya_version"], "2027")
            self.assertEqual(loader.call_args[0][0], str(explicit_tool))
            self.assertEqual(loader.call_args[0][1:], (
                str(atlas), width, height))

            # Explicit --oiio plus conflicting --maya-version fails before read.
            capture = io.StringIO()
            conflict_out = root / "conflict.json"
            with mock.patch.object(extract, "load_exr_oiio") as loader:
                with contextlib.redirect_stdout(capture), \
                        contextlib.redirect_stderr(capture):
                    code = extract.main([
                        "--exr", str(atlas), "--metadata", str(meta_path),
                        "--maya-version", "2024", "--oiio", str(explicit_tool),
                        "--output", str(conflict_out)])
            self.assertNotEqual(code, 0)
            self.assertIn("conflicts with layout.maya_version 2027",
                          capture.getvalue())
            loader.assert_not_called()
            self.assertFalse(conflict_out.exists())

            # Auto OIIO resolution also follows layout 2027, not CLI default.
            program_files = _make_fake_install(root / "ProgramFiles", "2024")
            _make_fake_install(program_files, "2027")
            capture = io.StringIO()
            with mock.patch.dict(
                    os.environ, _program_files_env(program_files)):
                with mock.patch.object(
                        extract, "load_exr_oiio",
                        return_value=(width, height, values)) as loader:
                    with contextlib.redirect_stdout(capture):
                        code = extract.main([
                            "--exr", str(atlas), "--metadata", str(meta_path)])
            self.assertEqual(code, 0)
            parsed = json.loads(capture.getvalue())
            self.assertEqual(parsed["maya_version"], "2027")
            self.assertEqual(
                Path(loader.call_args[0][0]).resolve(),
                (program_files / "Autodesk" / "Arnold" / "maya2027" /
                 "bin" / "oiiotool.exe").resolve())

    def test_layout_version_validation_and_default(self):
        meta = specs.load_json_strict(specs.bundled_texture_meta_path())
        layout_default = specs.build_layout(
            "arnold", specs.cases_for_renderer("arnold"), 64, 40, meta)
        self.assertEqual(layout_default["maya_version"], "2024")
        validated = specs.validate_layout(layout_default)
        self.assertEqual(validated["maya_version"], "2024")
        self.assertEqual(
            specs.validate_layout(dict(layout_default, maya_version="2027"))
            ["maya_version"], "2027")
        with self.assertRaises(specs.SpecError):
            specs.validate_layout(dict(layout_default, maya_version="2026"))
        with self.assertRaises(specs.SpecError):
            specs.build_layout(
                "arnold", specs.cases_for_renderer("arnold"), 64, 40, meta,
                maya_version="2026")
        with self.assertRaises(specs.SpecError):
            specs.make_plan("arnold", maya_version="2026")


if __name__ == "__main__":
    unittest.main()
