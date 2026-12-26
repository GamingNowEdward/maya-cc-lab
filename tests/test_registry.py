"""Offline tests for renderer registry configuration and capability filtering."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cc_lab import registry


VIRTUAL_MODULE = '''\
import numpy as np


def predict_virtual(rgb, attrs=None, alpha=None):
    arr = np.asarray(rgb, dtype=np.float64)
    gain = float((attrs or {}).get("gain", 1.0))
    scale = gain if alpha is None else gain * float(alpha)
    return arr * scale


def create_material(cmds, key, spec):
    return "virtual_material", spec["material_input"], spec["material_output"], {}


def configure_renderer(cmds, mel, width, height):
    return {"settings_readback": {"abortOnLicenseFail": True}}
'''

VIRTUAL_RENDER_SPEC = {
    "schema": "maya_cc_renderer_spec_v1",
    "id": "virtual_render",
    "display_name": "Virtual Render",
    "capabilities": {
        "render": True,
        "predict": False,
        "replay": False,
        "evidence": False,
    },
    "plugin": "virtual_plugin",
    "cc_node": "VirtualColorCorrect",
    "material_node": "VirtualUnlit",
    "cc_input": "input",
    "cc_output": "outColor",
    "material_input": "color",
    "material_output": "outColor",
    "mode_priority": ["virtualMode"],
    "neutral": {"virtualMode": False, "gain": 1.0},
    "probe": {"virtualMode": True, "gain": 2.0},
    "matched_semantics": "virtual matched S=.7 L2 probe; plain VirtualColorCorrect",
    "experiment": {
        "cases": [
            {
                "id": "pass",
                "kind": "bypass",
                "role": "control",
                "note": "virtual bypass control: no CC node",
            },
            {
                "id": "identity",
                "kind": "neutral",
                "role": "control",
                "note": "virtual identity control: CC node with neutral attrs",
            },
            {
                "id": "probe_x",
                "kind": "probe",
                "role": "probe",
                "note": "virtual matched probe: configured case id and note",
            },
        ]
    },
    "cases_file": "data/render/cases_virtual_render.json",
    "alpha": {"supported": False},
    "adapter": {"module": "virtual_renderer_fixture"},
}

VIRTUAL_PREDICT_SPEC = {
    "schema": "maya_cc_renderer_spec_v1",
    "id": "virtual_predict",
    "display_name": "Virtual Predict",
    "capabilities": {
        "render": False,
        "predict": True,
        "replay": False,
        "evidence": False,
    },
    "alpha": {"supported": True, "default": "constant"},
    "model": {"module": "virtual_renderer_fixture", "function": "predict_virtual"},
}


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def make_virtual_config(root):
    config_dir = root / "config"
    renderer_dir = config_dir / "renderers"
    register = {
        "schema": "maya_cc_renderer_registry_v1",
        "render_data_dir": "data/render",
        "renderers": {
            "virtual_render": "renderers/virtual_render.json",
            "virtual_predict": "renderers/virtual_predict.json",
        },
    }
    write_json(config_dir / "renderers.json", register)
    write_json(renderer_dir / "virtual_render.json", VIRTUAL_RENDER_SPEC)
    write_json(renderer_dir / "virtual_predict.json", VIRTUAL_PREDICT_SPEC)
    data_dir = root / "data" / "render"
    data_dir.mkdir(parents=True)
    shutil.copyfile(
        ROOT / "data" / "render" / "synthetic_cc24.json",
        data_dir / "synthetic_cc24.json",
    )
    write_json(
        data_dir / "cases_virtual_render.json",
        [
            {"id": "pass", "bypass": True},
            {"id": "identity", "attrs": {"virtualMode": False, "gain": 1.0}},
            {"id": "probe_x", "attrs": {"virtualMode": True, "gain": 2.0}},
        ],
    )
    (root / "virtual_renderer_fixture.py").write_text(
        VIRTUAL_MODULE, encoding="utf-8")
    return config_dir / "renderers.json"


def make_predict_only_config(root):
    config_dir = root / "config"
    write_json(
        config_dir / "renderers.json",
        {
            "schema": "maya_cc_renderer_registry_v1",
            "render_data_dir": "data/render",
            "renderers": {
                "virtual_predict": "renderers/virtual_predict.json",
            },
        },
    )
    write_json(config_dir / "renderers" / "virtual_predict.json", {
        "schema": "maya_cc_renderer_spec_v1",
        "id": "virtual_predict",
        "display_name": "Virtual Predict",
        "capabilities": {
            "render": False,
            "predict": True,
            "replay": False,
            "evidence": False,
        },
        "alpha": {"supported": True, "default": "constant"},
        "model": {
            "module": "virtual_renderer_fixture",
            "function": "predict_virtual",
        },
    })
    (root / "virtual_renderer_fixture.py").write_text(
        VIRTUAL_MODULE, encoding="utf-8")
    return config_dir / "renderers.json"


def subprocess_env(root, config_path):
    env = os.environ.copy()
    env["CC_LAB_RENDERERS_CONFIG"] = str(config_path)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = os.pathsep.join(
        [str(root), str(ROOT)] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    env["ProgramW6432"] = os.path.join(
        tempfile.gettempdir(), "cc_lab_offline_no_program_files")
    env["ProgramFiles"] = env["ProgramW6432"]
    return env


def run_python(code, env, cwd):
    return subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=str(cwd), env=env, capture_output=True, text=True, timeout=90)


def run_cli(args, env, cwd):
    return subprocess.run(
        [sys.executable, "-B", "-m", "cc_lab.render"] + list(args),
        cwd=str(cwd), env=env, capture_output=True, text=True, timeout=90)


class RegistryDefaultTests(unittest.TestCase):
    def test_default_registry_capabilities_and_extension_refs(self):
        reg = registry.load_registry(ROOT / "config" / "renderers.json")
        self.assertEqual(reg.ids(),
                         ("arnold", "redshift", "vray", "renderman"))
        for rid in reg.ids():
            self.assertEqual(rid, rid.lower())
            self.assertNotIn(rid, registry.RESERVED_RENDERER_IDS)
        self.assertEqual(reg.capability_ids("render"),
                         ("arnold", "redshift", "vray", "renderman"))
        self.assertEqual(reg.capability_ids("predict"),
                         ("arnold", "redshift", "vray", "renderman"))
        self.assertEqual(reg.capability_ids("replay"),
                         ("arnold", "redshift", "vray"))
        self.assertEqual(reg.capability_ids("evidence"),
                         ("arnold", "redshift", "vray"))
        self.assertTrue(reg.supports_alpha("vray"))
        self.assertFalse(reg.supports_alpha("arnold"))
        self.assertFalse(reg.supports_alpha("redshift"))
        self.assertFalse(reg.supports_alpha("renderman"))
        self.assertEqual(reg.alpha_spec("vray"),
                         {"supported": True, "default": "rec601_luma"})
        self.assertIn("arnold", reg)
        self.assertNotIn("unknown", reg)
        with self.assertRaises(registry.RegistryError):
            reg.spec("unknown")
        for rid in reg.render_ids():
            spec = reg.render_spec(rid)
            self.assertIsInstance(spec["mode_priority"], tuple)
            self.assertEqual(len(spec["experiment"]["cases"]), 3)
            adapter = reg.adapter(rid)
            self.assertTrue(callable(adapter.create_material))
            self.assertTrue(callable(adapter.configure_renderer))
            self.assertTrue(reg.cases_path(rid).is_file())
        for rid in reg.predict_ids():
            ref = reg.model_ref(rid)
            self.assertEqual(ref["function"], "predict")
            self.assertTrue(callable(reg.model_function(rid)))
        for rid in reg.evidence_ids():
            exported = reg.native_export(rid)
            self.assertEqual(
                exported["node_type"], reg.spec(rid)["cc_node"])
            self.assertIn(exported["attribute_count"], (40, 24, 58))
        self.assertEqual(
            {rid: reg.native_export(rid)["attribute_count"]
             for rid in reg.evidence_ids()},
            {"arnold": 40, "redshift": 24, "vray": 58},
        )
        with self.assertRaises(registry.RegistryError):
            reg.native_export("renderman")

    def test_registry_rejects_uppercase_and_reserved_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_path = root / "config" / "renderers.json"
            for mapping, fragment in (
                    ({"Upper": "renderers/upper.json"}, "lowercase"),
                    ({"all": "renderers/all.json"}, "reserved"),
                    ({"bad": "renderers/bad.json"}, "lowercase")):
                write_json(config_path, {
                    "schema": "maya_cc_renderer_registry_v1",
                    "render_data_dir": "data/render",
                    "renderers": mapping,
                })
                if "bad" in mapping:
                    write_json(root / "config" / "renderers" / "bad.json", {
                        "schema": "maya_cc_renderer_spec_v1",
                        "id": "Bad",
                        "capabilities": {"predict": True},
                        "alpha": {"supported": False},
                        "model": {"module": "virtual_renderer_fixture"},
                    })
                with self.subTest(mapping=mapping):
                    with self.assertRaises(registry.RegistryError) as ctx:
                        registry.load_registry(config_path)
                    self.assertIn(fragment, str(ctx.exception).lower())
            write_json(config_path, {
                "schema": "maya_cc_renderer_registry_v1",
                "render_data_dir": "data/render",
                "renderers": {"bad": "renderers/bad.json"},
            })
            write_json(root / "config" / "renderers" / "bad.json", {
                "schema": "maya_cc_renderer_spec_v1",
                "id": "all",
                "capabilities": {"predict": True},
                "alpha": {"supported": False},
                "model": {"module": "virtual_renderer_fixture"},
            })
            with self.assertRaises(registry.RegistryError) as ctx:
                registry.load_registry(config_path)
            self.assertIn("reserved", str(ctx.exception).lower())

    def test_invalid_registry_configs_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_path = make_virtual_config(root)
            base = registry.load_registry(config_path)
            self.assertEqual(base.ids(), ("virtual_render", "virtual_predict"))
            self.assertEqual(base.render_ids(), ("virtual_render",))
            self.assertEqual(base.predict_ids(), ("virtual_predict",))
            self.assertEqual(base.replay_ids(), ())
            self.assertEqual(base.evidence_ids(), ())
            self.assertTrue(base.supports_alpha("virtual_predict"))
            self.assertFalse(base.supports_alpha("virtual_render"))
            spec = base.spec("virtual_render")
            self.assertEqual(spec["cc_node"], "VirtualColorCorrect")
            self.assertEqual(spec["mode_priority"], ("virtualMode",))
            self.assertEqual(
                [c["id"] for c in spec["experiment"]["cases"]],
                ["pass", "identity", "probe_x"])

            bad = root / "bad"
            write_json(
                bad / "config" / "renderers.json",
                {
                    "schema": "maya_cc_renderer_registry_v1",
                    "render_data_dir": "data/render",
                    "renderers": {"bad": "renderers/bad.json"},
                },
            )
            write_json(bad / "config" / "renderers" / "bad.json", {
                "schema": "maya_cc_renderer_spec_v1",
                "id": "bad",
                "capabilities": {"render": False, "predict": True},
                "alpha": {"supported": False},
            })
            with self.assertRaises(registry.RegistryError):
                registry.load_registry(bad / "config" / "renderers.json")

            write_json(
                bad / "config" / "renderers" / "bad.json",
                {
                    "schema": "maya_cc_renderer_spec_v1",
                    "id": "bad",
                    "capabilities": {"render": True, "unknown": True},
                    "alpha": {"supported": False},
                },
            )
            with self.assertRaises(registry.RegistryError):
                registry.load_registry(bad / "config" / "renderers.json")

            duplicate = bad / "config" / "renderers" / "bad.json"
            duplicate.write_text(
                '{"schema": "maya_cc_renderer_spec_v1", "id": "bad", '
                '"id": "bad", "capabilities": {"render": true}}',
                encoding="utf-8",
            )
            with self.assertRaises(registry.RegistryError):
                registry.load_registry(bad / "config" / "renderers.json")

            with self.assertRaises(registry.RegistryError):
                registry.load_registry(bad / "config" / "missing.json")


class PredictOnlyRegistryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.config_path = make_predict_only_config(self.root)
        self.env = subprocess_env(self.root, self.config_path)
        self.cwd = self.root / "empty"
        self.cwd.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def test_only_predict_registry_predicts_but_all_render_targets_fail_cleanly(self):
        code = '''
import numpy as np
from cc_lab import registry
from cc_lab.models import SUPPORTED_RENDERERS, predict
from cc_lab.render import specs
reg = registry.get_registry()
assert reg.ids() == ("virtual_predict",), reg.ids()
assert reg.render_ids() == (), reg.render_ids()
assert reg.predict_ids() == ("virtual_predict",), reg.predict_ids()
assert SUPPORTED_RENDERERS == ("virtual_predict",), SUPPORTED_RENDERERS
assert specs.renderer_ids() == ()
out = predict("virtual_predict", [[0.2, 0.3, 0.4]], {"gain": 2.0})
assert np.allclose(out, [[0.4, 0.6, 0.8]])
out_upper = predict(" VIRTUAL_PREDICT ", [[0.2, 0.3, 0.4]], {"gain": 2.0})
assert np.allclose(out_upper, [[0.4, 0.6, 0.8]])
try:
    specs.make_plan("all")
except specs.SpecError as exc:
    assert "no render-capable" in str(exc), str(exc)
else:
    raise AssertionError("all-target plan must fail without render capability")
print("OK")
'''
        proc = run_python(code, self.env, self.cwd)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("OK", proc.stdout)
        self.assertEqual(list(self.cwd.iterdir()), [])

        dry_out = self.root / "dry_out"
        dry = run_cli(
            ["--dry-run", "--json", "--out-dir", str(dry_out)],
            self.env, self.cwd)
        self.assertNotEqual(dry.returncode, 0)
        self.assertIn("no render-capable", dry.stderr)
        self.assertEqual(dry.stdout, "")
        self.assertFalse(dry_out.exists())
        self.assertEqual(list(self.cwd.iterdir()), [])

        dummy = self.root / "mayapy.exe"
        dummy.write_bytes(b"dummy")
        build_out = self.root / "build_out"
        build = run_cli(
            ["--build", "--renderer", "all", "--mayapy", str(dummy),
             "--out-dir", str(build_out), "--no-maya-env", "--json"],
            self.env, self.cwd)
        self.assertNotEqual(build.returncode, 0)
        self.assertIn("no render-capable", build.stderr)
        self.assertEqual(build.stdout, "")
        self.assertFalse(build_out.exists())
        self.assertEqual(list(self.cwd.iterdir()), [])


class VirtualRendererExtensionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.config_path = make_virtual_config(self.root)
        self.env = subprocess_env(self.root, self.config_path)
        self.cwd = self.root / "empty"
        self.cwd.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def test_dry_run_uses_only_render_capable_virtual_renderer(self):
        proc = run_cli(["--dry-run", "--json"], self.env, self.cwd)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(list(self.cwd.iterdir()), [])
        plan = json.loads(proc.stdout)
        self.assertEqual(
            [entry["renderer"] for entry in plan["renderers"]],
            ["virtual_render"])
        entry = plan["renderers"][0]
        self.assertEqual(entry["node"]["cc"], "VirtualColorCorrect")
        self.assertEqual(entry["node"]["material"], "VirtualUnlit")
        self.assertEqual(entry["node"]["plugin"], "virtual_plugin")
        self.assertEqual(entry["node"]["mode_priority"], ["virtualMode"])
        self.assertEqual(
            [case["id"] for case in entry["cases"]],
            ["pass", "identity", "probe_x"])
        self.assertEqual(
            [case["role"] for case in entry["cases"]],
            ["control", "control", "probe"])
        self.assertEqual(entry["cases"][0]["note"],
                         "virtual bypass control: no CC node")
        self.assertEqual(entry["cases"][2]["note"],
                         "virtual matched probe: configured case id and note")
        self.assertIn("VirtualColorCorrect", plan["probe_goal"])
        self.assertNotIn("virtual_predict", proc.stdout)

        help_proc = run_cli(["--help"], self.env, self.cwd)
        self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
        self.assertIn("virtual_render", help_proc.stdout)
        self.assertNotIn("virtual_predict", help_proc.stdout)
        denied = run_cli(
            ["--dry-run", "--renderer", "virtual_predict"], self.env, self.cwd)
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn("invalid choice", denied.stderr)

    def test_models_and_replay_use_capability_filtering(self):
        code = f'''
import numpy as np
from cc_lab import registry
from cc_lab.models import SUPPORTED_RENDERERS, predict
from cc_lab.replay import RENDERERS as REPLAY_RENDERERS
reg = registry.get_registry()
assert reg.ids() == ("virtual_render", "virtual_predict"), reg.ids()
assert reg.render_ids() == ("virtual_render",), reg.render_ids()
assert reg.predict_ids() == ("virtual_predict",), reg.predict_ids()
assert reg.replay_ids() == (), reg.replay_ids()
assert reg.evidence_ids() == (), reg.evidence_ids()
assert SUPPORTED_RENDERERS == ("virtual_predict",), SUPPORTED_RENDERERS
assert REPLAY_RENDERERS == frozenset(), REPLAY_RENDERERS
out = predict("virtual_predict", [[0.2, 0.3, 0.4]], {{"gain": 2.0}})
assert np.allclose(out, [[0.4, 0.6, 0.8]])
out_alpha = predict("virtual_predict", [[0.2, 0.3, 0.4]], {{"gain": 2.0}}, alpha=1.5)
assert np.allclose(out_alpha, [[0.6, 0.9, 1.2]])
try:
    predict("virtual_render", [[0.2, 0.3, 0.4]])
except ValueError:
    pass
else:
    raise AssertionError("render-only renderer must not predict")
print("OK")
'''
        proc = run_python(code, self.env, self.cwd)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("OK", proc.stdout)

    def test_render_only_virtual_layout_and_build_preflight(self):
        code = f'''
import argparse, os
from pathlib import Path
from cc_lab.render import maya_build, specs
from cc_lab import registry
root = Path({str(self.root)!r})
assert specs.renderer_ids() == ("virtual_render",), specs.renderer_ids()
assert specs.RENDERERS == ("virtual_render",), specs.RENDERERS
assert tuple(specs.RENDERER_SPECS) == ("virtual_render",)
cases = specs.cases_for_renderer("virtual_render")
assert [c["id"] for c in cases] == ["pass", "identity", "probe_x"]
loaded = specs.load_bundled_cases("virtual_render")
assert loaded == cases
meta = specs.load_json_strict(specs.bundled_texture_meta_path())
layout = specs.build_layout("virtual_render", cases, 64, 40, meta, tag="v")
specs.validate_layout(layout)
assert layout["cc_node_type"] == "VirtualColorCorrect"
assert layout["mode_priority"] == ["virtualMode"]
assert [t["case_id"] for t in layout["tiles"]] == ["pass", "identity", "probe_x"]
run_dir = root / "run"
profile = run_dir / "profile"
(profile / "2024").mkdir(parents=True)
texture = root / "texture.exr"
texture.write_bytes(b"placeholder")
ns = argparse.Namespace(
    renderer="virtual_render",
    cases=str(root / "data" / "render" / "cases_virtual_render.json"),
    texture=str(texture),
    texture_meta=str(root / "data" / "render" / "synthetic_cc24.json"),
    out_dir=str(run_dir), tile_width=64, tile_height=40,
    tag=None, plugin_path=None)
old = os.environ.get("MAYA_APP_DIR")
os.environ["MAYA_APP_DIR"] = str(profile)
try:
    project = maya_build.validate_project(ns)
finally:
    if old is None:
        os.environ.pop("MAYA_APP_DIR", None)
    else:
        os.environ["MAYA_APP_DIR"] = old
assert project["renderer"] == "virtual_render"
assert project["layout"]["cc_node_type"] == "VirtualColorCorrect"
adapter = registry.get_registry().adapter("virtual_render")
assert callable(adapter.create_material)
assert callable(adapter.configure_renderer)
print("VIRTUAL_RENDER_OK")
'''
        proc = run_python(code, self.env, self.cwd)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("VIRTUAL_RENDER_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
