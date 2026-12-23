"""Offline tests for isolated Maya.env profiles, POSIX paths and frame naming."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cc_lab.render import cli, maya_build, profile, specs

SENTINEL = "SENSITIVE_MAYA_ENV_SENTINEL_DO_NOT_LOG_7f31"


def _write_dummy_mayapy(path):
    path.write_bytes(b"dummy mayapy placeholder")
    return path


class ProfileHelperTests(unittest.TestCase):
    def test_copy_default_source_is_exact_and_metadata_is_nonsensitive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source_Maya.env"
            payload = (
                "REDSHIFT_PLUG_IN_PATH=C:/example/redshift\n"
                "%s=1\n" % SENTINEL
            ).encode("utf-8")
            source.write_bytes(payload)
            before = source.read_bytes()
            profile_dir = root / "run" / "profile"
            info = profile.prepare_isolated_profile(
                profile_dir, mode="default", default_source=source)
            self.assertEqual(info, {
                "mode": "default",
                "copied": True,
                "bytes": len(payload),
                "existing_preserved": False,
            })
            self.assertEqual(profile.profile_maya_env_target(profile_dir),
                             profile_dir / "2024" / "Maya.env")
            self.assertEqual(profile.profile_maya_env_target(profile_dir).read_bytes(),
                             payload)
            self.assertEqual(source.read_bytes(), before)
            self.assertNotIn(SENTINEL, json.dumps(info))
            self.assertEqual(
                sorted(p.name for p in (profile_dir / "2024").iterdir()),
                ["Maya.env"])

    def test_explicit_source_and_process_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "custom.env"
            payload = ("MAYA_PLUG_IN_PATH=C:/example/plugins\n%s=1\n" % SENTINEL).encode("utf-8")
            source.write_bytes(payload)
            profile_dir = root / "profile"
            info = profile.prepare_isolated_profile(
                profile_dir, mode="explicit", source_path=source)
            self.assertEqual(info["mode"], "explicit")
            self.assertTrue(info["copied"])
            self.assertEqual(
                profile.profile_maya_env_target(profile_dir).read_bytes(), payload)
            temp_dir = root / "tmp"
            project_dir = root / "project"
            env = profile.isolated_process_env(
                profile_dir, temp_dir, project_dir, base_env={"KEEP_ME": "1"})
            self.assertEqual(env["KEEP_ME"], "1")
            self.assertEqual(env["MAYA_APP_DIR"], str(profile_dir.resolve()))
            self.assertEqual(env["MAYA_PROJECTS_DIR"], str(project_dir.resolve()))
            for key in ("TEMP", "TMP", "TMPDIR"):
                self.assertEqual(env[key], str(temp_dir.resolve()))
            self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")
            self.assertEqual(env["MAYA_SKIP_USERSETUP_PY"], "1")
            self.assertNotIn(SENTINEL, json.dumps(env))
            render_env = profile.render_environment(
                profile_dir, temp_dir, project_dir)
            self.assertEqual(render_env["MAYA_APP_DIR"], str(profile_dir.resolve()))
            self.assertEqual(render_env["MAYA_PROJECTS_DIR"], str(project_dir.resolve()))
            self.assertNotIn(SENTINEL, json.dumps(render_env))

    def test_missing_sources_have_explicit_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing_default = root / "missing" / "Maya.env"
            with self.assertRaises(profile.ProfileError) as ctx:
                profile.resolve_maya_env_source(
                    "default", default_source=missing_default)
            text = str(ctx.exception)
            self.assertIn("local Maya 2024 Maya.env not found", text)
            self.assertIn("--maya-env", text)
            self.assertIn("--no-maya-env", text)
            self.assertIsNone(profile.resolve_maya_env_source("disabled"))
            with self.assertRaises(profile.ProfileError) as ctx:
                profile.resolve_maya_env_source(
                    "explicit", explicit_path=root / "absent.env")
            self.assertIn("explicit Maya.env file not found", str(ctx.exception))

    def test_existing_profile_is_preserved_for_copy_and_disable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.env"
            source.write_bytes(b"NEW_CONTENT=1\n")
            profile_dir = root / "profile"
            target = profile.profile_maya_env_target(profile_dir)
            target.parent.mkdir(parents=True)
            target.write_bytes(b"EXISTING_PROFILE_SENTINEL=1\n")
            original = target.read_bytes()
            with self.assertRaises(profile.ProfileError) as ctx:
                profile.prepare_isolated_profile(
                    profile_dir, mode="explicit", source_path=source)
            self.assertIn("existing isolated profile", str(ctx.exception))
            self.assertEqual(target.read_bytes(), original)
            with self.assertRaises(profile.ProfileError):
                profile.validate_isolated_profile(
                    profile_dir, mode="explicit", source_path=source)
            self.assertEqual(target.read_bytes(), original)
            info = profile.prepare_isolated_profile(profile_dir, mode="disabled")
            self.assertEqual(info, {
                "mode": "disabled",
                "copied": False,
                "bytes": None,
                "existing_preserved": True,
            })
            self.assertEqual(target.read_bytes(), original)
            fresh_disabled = root / "fresh_disabled"
            info = profile.prepare_isolated_profile(fresh_disabled, mode="disabled")
            self.assertFalse(info["existing_preserved"])
            self.assertFalse(fresh_disabled.exists())

    def test_copy_refuses_existing_profile_dir_even_without_maya_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.env"
            source.write_bytes(b"NEW_CONTENT=1\n")
            profile_dir = root / "profile"
            (profile_dir / "2024" / "prefs").mkdir(parents=True)
            marker = profile_dir / "2024" / "prefs" / "keep.txt"
            marker.write_text("keep", encoding="utf-8")
            with self.assertRaises(profile.ProfileError):
                profile.prepare_isolated_profile(
                    profile_dir, mode="default", default_source=source)
            self.assertEqual(marker.read_text(encoding="utf-8"), "keep")
            self.assertFalse(profile.profile_maya_env_target(profile_dir).exists())


class BuildCliProfileTests(unittest.TestCase):
    def _args(self, tmp_root, *extra):
        mayapy = _write_dummy_mayapy(tmp_root / "mayapy.exe")
        out_dir = tmp_root / "out"
        return cli.build_parser().parse_args(
            ["--build", "--renderer", "arnold", "--mayapy", str(mayapy),
             "--out-dir", str(out_dir), "--tile-width", "64",
             "--tile-height", "40", "--json"] + list(extra))

    def _fake_run_factory(self, calls):
        def fake_run(command, cwd=None, env=None, stdout=None, stderr=None,
                     timeout=None):
            calls.append({"command": command, "cwd": cwd, "env": env})
            out_dir = Path(command[command.index("--out-dir") + 1])
            (out_dir / "scene.ma").write_text("// fake scene\n", encoding="utf-8")
            (out_dir / "layout.json").write_text(
                json.dumps({"camera": {"shape": "cc_orthoShape1"}}),
                encoding="utf-8")
            (out_dir / "build_report.json").write_text(
                json.dumps({
                    "status": "built",
                    "target_maya_version": "2024",
                    "environment": {"maya_version": "2024"},
                }),
                encoding="utf-8")
            if stdout is not None:
                stdout.write(b"FAKE_BUILD_OK\n")
            return SimpleNamespace(returncode=0)
        return fake_run

    def test_run_build_copies_maya_env_without_leaking_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "local.env"
            payload = (
                "MAYA_PLUG_IN_PATH=C:/example/plugins\n"
                "REDSHIFT_RENDER_DESC_PATH=C:/example/renderdesc\n"
                "%s=1\n" % SENTINEL
            ).encode("utf-8")
            source.write_bytes(payload)
            args = self._args(root, "--maya-env", str(source))
            calls = []
            capture = io.StringIO()
            with mock.patch.object(cli.subprocess, "run", side_effect=self._fake_run_factory(calls)):
                with contextlib.redirect_stdout(capture):
                    rc = cli.run_build(args)
            self.assertEqual(rc, 0)
            self.assertEqual(len(calls), 1)
            result = json.loads(capture.getvalue())
            run = result["runs"][0]
            self.assertEqual(run["maya_env"], {
                "mode": "explicit",
                "copied": True,
                "bytes": len(payload),
                "existing_preserved": False,
            })
            out_dir = Path(args.out_dir)
            target = profile.profile_maya_env_target(out_dir / "profile")
            self.assertEqual(target.read_bytes(), payload)
            self.assertEqual(source.read_bytes(), payload)
            self.assertEqual(
                run["isolated_profile"], str(out_dir / "profile"))
            render_env = run["render_environment"]
            self.assertEqual(render_env["MAYA_APP_DIR"], str((out_dir / "profile").resolve()))
            self.assertEqual(render_env["TEMP"], str((out_dir / "tmp").resolve()))
            self.assertEqual(render_env["TMPDIR"], str((out_dir / "tmp").resolve()))
            self.assertEqual(
                render_env["MAYA_PROJECTS_DIR"], str((out_dir / "project").resolve()))
            self.assertEqual(
                calls[0]["env"]["MAYA_APP_DIR"], str((out_dir / "profile").resolve()))
            self.assertEqual(
                calls[0]["env"]["MAYA_PROJECTS_DIR"],
                str((out_dir / "project").resolve()))
            self.assertNotIn(SENTINEL, json.dumps(result))
            self.assertNotIn(SENTINEL, capture.getvalue())
            log_text = (out_dir / "build.log").read_text(encoding="utf-8")
            self.assertNotIn(SENTINEL, log_text)
            self.assertNotIn("REDSHIFT_RENDER_DESC_PATH", log_text)
            commands = run["commands"]
            self.assertEqual(commands["build"][-1], out_dir.as_posix())
            self.assertEqual(
                commands["render_batch"][-2],
                "%s/render/arnold_raw" % out_dir.as_posix())
            self.assertEqual(
                commands["render_batch"][-1], "%s/scene.ma" % out_dir.as_posix())

    def test_disabled_option_leaves_existing_profile_file_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = self._args(root, "--no-maya-env")
            out_dir = Path(args.out_dir)
            target = profile.profile_maya_env_target(out_dir / "profile")
            target.parent.mkdir(parents=True)
            target.write_bytes(b"PREEXISTING_PROFILE=1\n")
            original = target.read_bytes()
            calls = []
            capture = io.StringIO()
            with mock.patch.object(cli.subprocess, "run", side_effect=self._fake_run_factory(calls)):
                with contextlib.redirect_stdout(capture):
                    rc = cli.run_build(args)
            self.assertEqual(rc, 0)
            result = json.loads(capture.getvalue())
            self.assertEqual(result["runs"][0]["maya_env"], {
                "mode": "disabled",
                "copied": False,
                "bytes": None,
                "existing_preserved": True,
            })
            self.assertEqual(target.read_bytes(), original)

    def test_preflight_rejects_missing_env_and_existing_profile_without_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = self._args(root, "--no-maya-env")
            args.no_maya_env = False
            args.maya_env = None
            missing_default = root / "absent-local-Maya.env"
            with mock.patch.object(
                    profile, "default_local_maya_env", return_value=missing_default):
                with self.assertRaises(cli.CliError) as ctx:
                    cli._preflight_build(args, ["arnold"])
                self.assertIn("local Maya 2024 Maya.env not found", str(ctx.exception))
                self.assertIn("--maya-env", str(ctx.exception))
                self.assertIn("--no-maya-env", str(ctx.exception))
                self.assertFalse(Path(args.out_dir).exists())

            args.maya_env = str(root / "missing-explicit.env")
            with self.assertRaises(cli.CliError) as ctx:
                cli._preflight_build(args, ["arnold"])
            self.assertIn("explicit Maya.env file not found", str(ctx.exception))
            self.assertFalse(Path(args.out_dir).exists())

            source = root / "source.env"
            source.write_bytes(b"NEW=1\n")
            args.maya_env = str(source)
            out_dir = Path(args.out_dir)
            target = profile.profile_maya_env_target(out_dir / "profile")
            target.parent.mkdir(parents=True)
            target.write_bytes(b"KEEP_EXISTING=1\n")
            with self.assertRaises(cli.CliError) as ctx:
                cli._preflight_build(args, ["arnold"])
            self.assertIn("existing isolated profile", str(ctx.exception))
            self.assertEqual(target.read_bytes(), b"KEEP_EXISTING=1\n")
            self.assertEqual(
                sorted(p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*")),
                ["profile", "profile/2024", "profile/2024/Maya.env"])

    def test_dry_run_rejects_maya_env_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = cli.build_parser().parse_args(
                ["--renderer", "arnold", "--no-maya-env"])
            with self.assertRaises(cli.CliError):
                cli.run_dry_run(args)
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    cli.build_parser().parse_args(
                        ["--build", "--maya-env", "a", "--no-maya-env"])
            self.assertIn("--maya-env", cli.build_parser().format_help())
            self.assertIn("--no-maya-env", cli.build_parser().format_help())


class PathAndFrameNamingTests(unittest.TestCase):
    def test_make_plan_normalizes_windows_paths_to_forward_slashes(self):
        plan = specs.make_plan(
            "arnold", out_dir=r"C:\Example\run\outputs",
            mayapy=r"C:\Maya\bin\mayapy.exe",
            render_exe=r"C:\Maya\bin\Render.exe",
            oiiotool=r"C:\tools\oiiotool.exe")
        commands = plan["renderers"][0]["commands"]
        self.assertEqual(commands["build"][-1], "C:/Example/run/outputs")
        self.assertEqual(
            commands["render_batch"][-2],
            "C:/Example/run/outputs/render/arnold_raw")
        self.assertEqual(
            commands["render_batch"][-1], "C:/Example/run/outputs/scene.ma")
        self.assertEqual(
            commands["extract"][commands["extract"].index("--metadata") + 1],
            "C:/Example/run/outputs/layout.json")
        self.assertEqual(
            commands["extract"][commands["extract"].index("--output") + 1],
            "C:/Example/run/outputs/cells.json")
        for item in ("render_batch", "extract"):
            output_paths = [arg for arg in commands[item] if "/run/outputs" in arg]
            self.assertTrue(output_paths)
            for arg in output_paths:
                self.assertNotIn("\\", arg)

        multi = specs.make_plan(
            "all", out_dir=r"C:\Example\run\outputs")
        for entry in multi["renderers"]:
            renderer = entry["renderer"]
            expected = (
                "C:/Example/run/outputs/%s/render/%s_raw"
                % (renderer, renderer))
            self.assertEqual(entry["commands"]["render_batch"][-2], expected)
            self.assertNotIn("\\", entry["commands"]["build"][-1])
            self.assertNotIn("\\", entry["commands"]["render_batch"][-1])

    def test_configure_frame_naming_sets_and_verifies_globals(self):
        class FakeCmds:
            def __init__(self, ignore_sets=False, missing=None):
                self.values = {
                    "defaultRenderGlobals.putFrameBeforeExt": False,
                    "defaultRenderGlobals.useFrameExt": False,
                    "defaultRenderGlobals.outFormatControl": 1,
                }
                self.ignore_sets = ignore_sets
                if missing:
                    del self.values["defaultRenderGlobals.%s" % missing]

            def objExists(self, plug):
                return plug in self.values

            def setAttr(self, plug, value):
                if not self.ignore_sets:
                    self.values[plug] = value

            def getAttr(self, plug):
                return self.values[plug]

        cmds = FakeCmds()
        result = maya_build.configure_frame_naming(cmds)
        self.assertEqual(result, {
            "putFrameBeforeExt": True,
            "useFrameExt": True,
            "outFormatControl": 0,
        })
        self.assertTrue(cmds.values["defaultRenderGlobals.putFrameBeforeExt"])
        self.assertTrue(cmds.values["defaultRenderGlobals.useFrameExt"])
        self.assertEqual(cmds.values["defaultRenderGlobals.outFormatControl"], 0)
        with self.assertRaises(maya_build.BuildError):
            maya_build.configure_frame_naming(FakeCmds(missing="useFrameExt"))
        with self.assertRaises(maya_build.BuildError):
            maya_build.configure_frame_naming(FakeCmds(ignore_sets=True))


def _write_cases_config(root, cases_payload):
    config_dir = root / "config"
    renderer_dir = config_dir / "renderers"
    renderer_dir.mkdir(parents=True)
    data_dir = root / "data" / "render"
    data_dir.mkdir(parents=True)
    (renderer_dir / "arnold.json").write_bytes(
        (ROOT / "config" / "renderers" / "arnold.json").read_bytes())
    (data_dir / "synthetic_cc24.json").write_bytes(
        (ROOT / "data" / "render" / "synthetic_cc24.json").read_bytes())
    (data_dir / "cases_arnold.json").write_text(
        json.dumps(cases_payload, indent=2) + "\n", encoding="utf-8")
    config_path = config_dir / "renderers.json"
    config_path.write_text(json.dumps({
        "schema": "maya_cc_renderer_registry_v1",
        "render_data_dir": "data/render",
        "renderers": {"arnold": "renderers/arnold.json"},
    }, indent=2) + "\n", encoding="utf-8")
    return config_path


def _cases_env(root, config_path):
    env = os.environ.copy()
    env["CC_LAB_RENDERERS_CONFIG"] = str(config_path)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = os.pathsep.join(
        [str(ROOT)] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    return env


def _run_cli(args, env, cwd):
    env = dict(env)
    env.setdefault("ProgramW6432", os.path.join(
        tempfile.gettempdir(), "cc_lab_offline_no_program_files"))
    env.setdefault("ProgramFiles", env["ProgramW6432"])
    return subprocess.run(
        [sys.executable, "-B", "-m", "cc_lab.render"] + list(args),
        cwd=str(cwd), env=env, capture_output=True, text=True, timeout=90)


def _run_python(code, env, cwd):
    return subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=str(cwd), env=env, capture_output=True, text=True, timeout=90)


class CasesConsistencyTests(unittest.TestCase):
    def test_validate_configured_cases_detects_normalized_drift(self):
        base = specs.cases_for_renderer("arnold")
        self.assertEqual(
            specs.validate_configured_cases("arnold", copy.deepcopy(base)), base)
        self.assertEqual(specs.load_bundled_cases("arnold"), base)

        def expect_drift(renderer, cases, fragment):
            with self.assertRaises(specs.SpecError) as ctx:
                specs.validate_configured_cases(renderer, cases)
            text = str(ctx.exception)
            self.assertIn("configured cases drift from cases_file", text)
            self.assertIn(renderer, text)
            self.assertIn(fragment, text)

        expect_drift("arnold", [base[0], base[2], base[1]], "id/order")
        extra = copy.deepcopy(base) + [{"id": "extra", "bypass": True}]
        expect_drift("arnold", extra, "case count")
        bypass = copy.deepcopy(base)
        bypass[1] = {"id": "neutral", "bypass": True}
        expect_drift("arnold", bypass, "bypass mismatch")
        extra_attr = copy.deepcopy(base)
        extra_attr[1]["attrs"]["extra_attr"] = 1.0
        expect_drift("arnold", extra_attr, "attrs keys mismatch")
        changed_attr = copy.deepcopy(base)
        changed_attr[1]["attrs"]["gamma"] = 0.9
        expect_drift("arnold", changed_attr, "attr 'gamma' mismatch")
        redshift = specs.cases_for_renderer("redshift")
        redshift[1]["attrs"]["xsiMode"] = 0
        expect_drift("redshift", redshift, "attr 'xsiMode' mismatch")

    def test_cli_drift_fails_before_writes_and_custom_cases_are_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            drifted = copy.deepcopy(specs.cases_for_renderer("arnold"))
            drifted[1]["attrs"]["gamma"] = 0.9
            config_path = _write_cases_config(root, drifted)
            env = _cases_env(root, config_path)
            cwd = root / "empty"
            cwd.mkdir()

            dry_out = root / "dry_out"
            dry = _run_cli(
                ["--dry-run", "--json", "--out-dir", str(dry_out)],
                env, cwd)
            self.assertNotEqual(dry.returncode, 0)
            self.assertIn("configured cases drift from cases_file", dry.stderr)
            self.assertEqual(dry.stdout, "")
            self.assertFalse(dry_out.exists())
            self.assertEqual(list(cwd.iterdir()), [])

            dummy = root / "mayapy.exe"
            dummy.write_bytes(b"dummy")
            build_out = root / "build_out"
            build = _run_cli(
                ["--build", "--renderer", "all", "--mayapy", str(dummy),
                 "--out-dir", str(build_out), "--no-maya-env", "--json"],
                env, cwd)
            self.assertNotEqual(build.returncode, 0)
            self.assertIn("configured cases drift from cases_file", build.stderr)
            self.assertEqual(build.stdout, "")
            self.assertFalse(build_out.exists())
            self.assertEqual(list(cwd.iterdir()), [])

            custom = root / "custom_cases.json"
            custom.write_text(json.dumps([
                {"id": "bypass", "bypass": True},
                {"id": "custom_probe", "attrs": {"saturation": 0.5, "exposure": 0.0}},
            ]), encoding="utf-8")
            dry_custom = _run_cli(
                ["--renderer", "arnold", "--cases", str(custom), "--json"],
                env, cwd)
            self.assertEqual(dry_custom.returncode, 0, dry_custom.stderr)
            plan = json.loads(dry_custom.stdout)
            self.assertEqual(
                [case["id"] for case in plan["renderers"][0]["cases"]],
                ["bypass", "custom_probe"])

            custom_out = root / "custom_build_out"
            code = f'''
from cc_lab.render import cli
from pathlib import Path
args = cli.build_parser().parse_args([
    "--build", "--renderer", "arnold", "--cases", {str(custom)!r},
    "--mayapy", {str(dummy)!r}, "--out-dir", {str(custom_out)!r},
    "--no-maya-env", "--json",
])
pre = cli._preflight_build(args, ["arnold"])
assert [c["id"] for c in pre["entries"][0]["cases"]] == ["bypass", "custom_probe"]
assert not Path({str(custom_out)!r}).exists()
print("CUSTOM_PREFLIGHT_OK")
'''
            proc = _run_python(code, env, cwd)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("CUSTOM_PREFLIGHT_OK", proc.stdout)
            self.assertFalse(custom_out.exists())

            builder_code = f'''
import argparse, os
from pathlib import Path
from cc_lab.render import maya_build, specs
root = Path({str(root)!r})
out = root / "builder_out"
profile = out / "profile" / "2024"
profile.mkdir(parents=True)
texture = root / "builder_texture.exr"
texture.write_bytes(b"placeholder")
old = os.environ.get("MAYA_APP_DIR")
os.environ["MAYA_APP_DIR"] = str(profile)
try:
    ns = argparse.Namespace(
        renderer="arnold",
        cases=str(root / "data" / "render" / "cases_arnold.json"),
        texture=str(texture),
        texture_meta=str(root / "data" / "render" / "synthetic_cc24.json"),
        out_dir=str(out), tile_width=64, tile_height=40,
        tag=None, plugin_path=None)
    try:
        maya_build.validate_project(ns)
    except specs.SpecError as exc:
        assert "configured cases drift from cases_file" in str(exc), str(exc)
    else:
        raise AssertionError("builder preflight must reject drifted bundled cases")
finally:
    if old is None:
        os.environ.pop("MAYA_APP_DIR", None)
    else:
        os.environ["MAYA_APP_DIR"] = old
assert not (out / "scene.ma").exists()
assert not (out / "layout.json").exists()
assert not (out / "build_report.json").exists()
print("BUILDER_DRIFT_OK")
'''
            proc = _run_python(builder_code, env, cwd)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("BUILDER_DRIFT_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
