"""Offline tests for RenderMan registry, adaptation, real data, model and extension."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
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
from cc_lab import renderman_validation
from cc_lab.render import specs
from cc_lab.render.adapters import renderman as renderman_adapter
from cc_lab.renderman_conversion import (
    REJECTED_PARAMETERS,
    UNREPRESENTABLE_PARAMETERS,
    UnsupportedConversionError,
    convert_parameter,
    renderman_contrast_power,
    renderman_contrast_to_vray,
    vray_contrast_to_renderman,
)
from cc_lab.score import compute_metrics

try:
    import numpy as np
except ImportError:  # pragma: no cover - exercised only without numpy
    np = None

if np is not None:
    from cc_lab.models import predict
    from cc_lab.models.renderman import texture_transfer

DATA_RENDER = ROOT / "data" / "render"
CELLS_FILE = DATA_RENDER / "renderman_maya2027_cells.json"
SEMANTICS_FILE = DATA_RENDER / "renderman_maya2027_semantics_cells.json"
MASKS_FILE = DATA_RENDER / "renderman_maya2027_masks_cells.json"
BOUNDARY_FILE = DATA_RENDER / "renderman_maya2027_boundary_cells.json"
EXTREME_FILE = DATA_RENDER / "renderman_maya2027_extreme_cells.json"
LIMIT_FILE = DATA_RENDER / "renderman_maya2027_limit_probe_cells.json"
ALPHA_FILE = DATA_RENDER / "renderman_maya2027_alpha_cells.json"
EXPERIMENT_FILE = DATA_RENDER / "renderman_maya2027_experiment.json"
VALIDATION_CASES_FILE = DATA_RENDER / "renderman_maya2027_validation_cases.json"
ALPHA_CAP_FILE = DATA_RENDER / "renderman_maya2027_alpha_capability.json"
MAPPING_FILE = DATA_RENDER / "renderman_maya2027_mapping.json"
SYNTHETIC_META_FILE = DATA_RENDER / "synthetic_cc24.json"


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _case_means(cells, case_id, cols, rows):
    result = {}
    for row in range(rows):
        for col in range(cols):
            sid = "patch_r%d_c%d" % (row, col)
            result[(row, col)] = cells["results"][case_id][sid]["mean_rgb"]
    return result


def _obs(cells, case_id, cols=6, rows=4):
    return {sid: cells["results"][case_id][sid]["mean_rgb"]
            for row in range(rows) for col in range(cols)
            for sid in ["patch_r%d_c%d" % (row, col)]}


class RenderManConfigAndAdapterTests(unittest.TestCase):
    def test_spec_capabilities_and_cases_are_wired(self):
        reg = registry.load_registry(ROOT / "config" / "renderers.json")
        spec = reg.render_spec("renderman")
        self.assertEqual(spec["id"], "renderman")
        self.assertEqual(spec["display_name"], "RenderMan")
        self.assertEqual(spec["plugin"], "RenderMan_for_Maya.py")
        self.assertEqual(spec["cc_node"], "PxrColorCorrect")
        self.assertEqual(spec["material_node"], "PxrConstant")
        self.assertEqual(spec["cc_input"], "inputRGB")
        self.assertEqual(spec["cc_output"], "resultRGB")
        self.assertEqual(spec["material_input"], "emitColor")
        self.assertEqual(spec["material_output"], "outColor")
        self.assertEqual(spec["mode_priority"], ())
        self.assertEqual(spec["capabilities"], {
            "render": True, "predict": True, "replay": False, "evidence": False})
        self.assertEqual(spec["model"]["module"], "cc_lab.models.renderman")
        self.assertEqual(spec["adapter"]["module"],
                         "cc_lab.render.adapters.renderman")
        self.assertFalse(reg.supports_alpha("renderman"))
        self.assertEqual(reg.cases_path("renderman"),
                         (DATA_RENDER / "cases_renderman.json").resolve())
        cases = specs.load_bundled_cases("renderman")
        self.assertEqual([case["id"] for case in cases],
                         ["bypass", "neutral", "sat_0p7_level_2"])
        self.assertTrue(cases[0]["bypass"])
        self.assertEqual(cases[1]["attrs"], spec["neutral"])
        self.assertEqual(cases[2]["attrs"], spec["probe"])
        self.assertEqual(cases[2]["attrs"],
                         {"hsv": [0.0, 0.7, 1.0], "exposure": 1.0})
        self.assertIn("PxrColorCorrect", spec["matched_semantics"])

    def test_dry_run_plan_and_commands_include_renderman_2027(self):
        plan = specs.make_plan("renderman", maya_version="2027")
        self.assertTrue(plan["dry_run"])
        self.assertEqual(plan["maya_version"], "2027")
        entry = plan["renderers"][0]
        self.assertEqual(entry["renderer"], "renderman")
        self.assertEqual(entry["node"]["cc"], "PxrColorCorrect")
        self.assertEqual(entry["node"]["material"], "PxrConstant")
        self.assertEqual(entry["node"]["cc_input"], "inputRGB")
        self.assertEqual(entry["node"]["material_input"], "emitColor")
        self.assertEqual([c["id"] for c in entry["cases"]],
                         ["bypass", "neutral", "sat_0p7_level_2"])
        self.assertEqual(entry["layout"]["maya_version"], "2027")
        self.assertEqual(entry["layout"]["cc_node_type"], "PxrColorCorrect")
        self.assertEqual(entry["commands"]["render_batch"][1:3],
                         ["-r", "renderman"])
        self.assertIn("--maya-version", entry["commands"]["build"])
        self.assertIn("2027", entry["commands"]["build"])
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["PYTHONPATH"] = str(ROOT)
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "cc_lab.render",
                 "--maya-version", "2027", "--renderer", "renderman", "--json"],
                cwd=tmp, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(list(Path(tmp).iterdir()), [])
        cli_plan = json.loads(proc.stdout)
        self.assertEqual(cli_plan["renderers"][0]["renderer"], "renderman")

    def test_adapter_imports_without_maya_and_helpers(self):
        self.assertNotIn("maya", sys.modules)
        self.assertTrue(callable(renderman_adapter.create_material))
        self.assertTrue(callable(renderman_adapter.configure_renderer))
        self.assertTrue(callable(renderman_adapter.license_guard))
        self.assertTrue(callable(renderman_adapter.license_report))
        source = Path(renderman_adapter.__file__).read_text(encoding="utf-8")
        for node_type in ("PxrColorCorrect", "PxrConstant"):
            self.assertNotIn('"%s"' % node_type, source)
        self.assertIn("MAYA_RENDER_DESC_PATH", source)
        self.assertIn("MAYA_PLUG_IN_PATH", source)
        self.assertIn("license_report", source)
        self.assertIn("abortOnLicenseFail", source)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "RenderManForMaya-28.0"
            (root / "etc").mkdir(parents=True)
            cfg = type("Cfg", (), {
                "root_dir": root,
                "renderxml_dir": root / "etc",
            })()
            env = renderman_adapter._plugin_environment(cfg)
        self.assertEqual(set(env), {"MAYA_RENDER_DESC_PATH",
                                    "MAYA_PLUG_IN_PATH"})
        self.assertTrue(env["MAYA_RENDER_DESC_PATH"].endswith("etc"))
        plug_dirs = env["MAYA_PLUG_IN_PATH"].split(os.pathsep)
        self.assertTrue(any(p.endswith("plug-ins") for p in plug_dirs))
        self.assertTrue(any(p.endswith(os.path.join("scripts", "rfm2"))
                            for p in plug_dirs))

        report = {
            "license_guard": {
                "license_valid": True,
                "license_type": "non-commercial",
                "is_ncr_license": True,
                "abortOnLicenseFail": None,
            }
        }
        self.assertTrue(renderman_adapter.license_guard(report))
        self.assertFalse(renderman_adapter.license_guard(
            {"license_guard": {"license_valid": False}}))
        copied = renderman_adapter.license_report(report)
        self.assertEqual(copied, report["license_guard"])
        self.assertIsNot(copied, report["license_guard"])
        report["license_guard"]["license_valid"] = False
        self.assertTrue(copied["license_valid"])
        self.assertFalse(renderman_adapter.license_guard(
            {"license_guard": {"license_valid": False}}))

    def test_adapters_calibrate_orthographic_cameras_for_renderers(self):
        from cc_lab.render.adapters import arnold as arnold_adapter
        from cc_lab.render.adapters import common
        from cc_lab.render.adapters import redshift as redshift_adapter

        class FakeCmds:
            def __init__(self, attrs):
                self.attrs = attrs

            def ls(self, type=None):  # noqa: A002 - Maya-style API
                return sorted({name.split(".")[0] for name in self.attrs})

            def getAttr(self, plug):
                return self.attrs[plug]

            def setAttr(self, plug, value, **kwargs):
                self.attrs[plug] = value

            def objExists(self, plug):
                return plug in self.attrs

        attrs = {
            "cc_orthoShape1.orthographic": True,
            "cc_orthoShape1.renderable": True,
            "cc_orthoShape1.orthographicWidth": 4.0,
            "cc_orthoShape1.filmFit": 0,
            "frontShape.orthographic": True,
            "frontShape.renderable": False,
            "frontShape.orthographicWidth": 30.0,
            "frontShape.filmFit": 1,
        }
        cmds = FakeCmds(dict(attrs))
        records = common.calibrate_orthographic_cameras(cmds, "film_fit_horizontal")
        self.assertEqual(cmds.attrs["cc_orthoShape1.filmFit"], 1)
        self.assertEqual(cmds.attrs["cc_orthoShape1.orthographicWidth"], 4.0)
        self.assertEqual(cmds.attrs["frontShape.filmFit"], 1)
        self.assertEqual(records[0]["calibration"], "horizontal_film_fit")
        self.assertEqual(records[0]["filmFit_after"], 1)
        self.assertEqual(records[1]["renderable"], False)

        cmds = FakeCmds(dict(attrs))
        records = common.calibrate_orthographic_cameras(
            cmds, "width_as_height", 256, 1120)
        self.assertAlmostEqual(cmds.attrs["cc_orthoShape1.orthographicWidth"],
                               17.5)
        self.assertEqual(records[0]["calibration"], "width_as_height")
        self.assertEqual(records[0]["expected_screen_width"], 4.0)
        self.assertAlmostEqual(records[0]["orthographicWidth_applied"], 17.5)
        self.assertAlmostEqual(records[0]["orthographicHeight_for_redshift"],
                               17.5)
        with self.assertRaises(common.BuildError):
            common.calibrate_orthographic_cameras(cmds, "unknown")
        with self.assertRaises(common.BuildError):
            common.calibrate_orthographic_cameras(cmds, "width_as_height")
        for module in (arnold_adapter, redshift_adapter):
            text = Path(module.__file__).read_text(encoding="utf-8")
            self.assertIn("calibrate_orthographic_cameras", text)
        self.assertIn('"film_fit_horizontal"',
                      Path(arnold_adapter.__file__).read_text(encoding="utf-8"))
        self.assertIn('"width_as_height"',
                      Path(redshift_adapter.__file__).read_text(encoding="utf-8"))


class RenderManExperimentDataTests(unittest.TestCase):
    def test_experiment_manifest_and_real_cells_hashes(self):
        experiment = _load(EXPERIMENT_FILE)
        self.assertEqual(experiment["schema"], "maya_cc_renderman_experiment_v1")
        self.assertEqual(experiment["renderer"], "renderman")
        self.assertEqual(experiment["maya_version"], "2027")
        self.assertEqual(experiment["actual_maya_version"], "2027")
        self.assertTrue(experiment["maya_version_verified"])
        self.assertEqual(experiment["plugin"]["name"], "RenderMan_for_Maya.py")
        self.assertEqual(experiment["engine"]["version"], "28.0")
        self.assertEqual(experiment["engine"]["variant"], "ris")
        self.assertTrue(experiment["license"]["valid"])
        self.assertEqual(experiment["license"]["type"], "non-commercial")
        self.assertTrue(experiment["license"]["is_ncr"])
        self.assertTrue(experiment["license"]["scope_verified"]["no_license_bypass"])
        self.assertTrue(experiment["license"]["scope_verified"]["no_watermark_markers"])
        self.assertEqual(experiment["node_contract"]["cc_node"],
                         "PxrColorCorrect")
        self.assertEqual(experiment["node_contract"]["material_node"],
                         "PxrConstant")
        self.assertFalse(experiment["node_contract"]["helper_nodes"])
        self.assertEqual(experiment["alpha_capability_file"],
                         "data/render/renderman_maya2027_alpha_capability.json")
        self.assertEqual(experiment["mapping_file"],
                         "data/render/renderman_maya2027_mapping.json")
        self.assertEqual(experiment["checks"]["interior_pixel_scan"][
            "pixels_outside_tolerance"], 0)
        self.assertGreaterEqual(experiment["checks"]["interior_pixel_scan"][
            "pixels_checked"], 100000)
        self.assertFalse(any(experiment["checks"]["render_log_markers"].values()))
        self.assertLess(
            experiment["checks"]["configured_bypass_neutral_max_abs_difference"],
            1e-6)
        self.assertEqual(experiment["datasets"][0]["file"],
                         "data/render/renderman_maya2027_cells.json")
        self.assertEqual(len(experiment["datasets"]), 7)
        self.assertEqual(
            [d["kind"] for d in experiment["datasets"]],
            ["configured_controls_and_probe", "attribute_semantics_validation",
             "mask_and_edge_validation",
             "negative_mixed_sign_hdr_boundary_validation",
             "extreme_half_float_overflow_underflow_validation",
             "overflow_and_zero_pivot_limit_probe",
             "rgba_texture_alpha_capability_validation"])
        raw_text = EXPERIMENT_FILE.read_text(encoding="utf-8")
        self.assertNotRegex(raw_text, r"[A-Za-z]:[\\/]")
        for dataset in experiment["datasets"]:
            path = ROOT / dataset["file"]
            self.assertTrue(path.is_file(), dataset["file"])
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(digest, dataset["sha256"], dataset["file"])
            self.assertEqual(path.stat().st_size, dataset["bytes"])
            for key, value in (("cases_file", dataset["cases_file"]),
                               ("palette_file", dataset["palette_file"])):
                target = ROOT / value
                self.assertTrue(target.is_file(), value)
            self.assertEqual(
                hashlib.sha256((ROOT / dataset["cases_file"]).read_bytes()).hexdigest(),
                dataset["cases_sha256"])
            self.assertEqual(
                hashlib.sha256((ROOT / dataset["palette_file"]).read_bytes()).hexdigest(),
                dataset["palette_sha256"])
            cells = _load(path)
            self.assertEqual(cells["schema"], "maya_cc_render_cells_v1")
            self.assertEqual(cells["renderer"], "renderman")
            self.assertEqual(cells["maya_version"], "2027")
            self.assertTrue(cells["all_finite"])
            self.assertLess(cells["max_std"], 0.003)
            self.assertEqual(len(cells["case_ids"]), dataset["case_count"])
            self.assertEqual(len(cells["cells"]),
                             dataset["case_count"] * 24)
            self.assertEqual(cells["patch_count_per_case"], 24)
            for case_id in cells["case_ids"]:
                self.assertEqual(len(cells["results"][case_id]), 24)
                for sample in cells["results"][case_id].values():
                    self.assertTrue(sample["finite"])
                    self.assertEqual(sample["nan_count"], 0)
                    self.assertEqual(sample["inf_count"], 0)
                    for value in sample["mean_rgb"]:
                        self.assertTrue(math.isfinite(value))
        validation_cases = _load(VALIDATION_CASES_FILE)
        self.assertEqual(validation_cases["schema"],
                         "maya_cc_renderman_validation_cases_v1")
        self.assertEqual(validation_cases["renderer"], "renderman")
        self.assertEqual(len(validation_cases["semantics"]), 14)
        self.assertEqual(len(validation_cases["masks"]), 7)
        semantics_cells = _load(SEMANTICS_FILE)
        masks_cells = _load(MASKS_FILE)
        self.assertEqual(semantics_cells["case_ids"],
                         [c["id"] for c in validation_cases["semantics"]])
        self.assertEqual(masks_cells["case_ids"],
                         [c["id"] for c in validation_cases["masks"]])
        self.assertEqual([d["case_count"] for d in experiment["datasets"]],
                         [3, 14, 7, 17, 3, 4, 3])
        limit = experiment["datasets"][5]
        self.assertEqual(limit["model_unmodeled_cases"],
                         ["gamma_neg_zero_hdr"])
        self.assertFalse(limit["model_supported_cases"]["gamma_neg_zero_hdr"])
        self.assertTrue(limit["model_supported_cases"]["contrast_zero_pivot"])
        model_limits = experiment["checks"]["model_limits"]
        self.assertEqual({entry["case"] for entry in model_limits},
                         {"gamma_neg_zero_hdr", "contrast_zero_pivot"})
        alpha_cap = _load(ALPHA_CAP_FILE)
        self.assertEqual(alpha_cap["schema"],
                         "maya_cc_renderman_alpha_capability_v1")
        self.assertTrue(alpha_cap["rgba_texture_render_probe"][
            "rendered_alpha_channel"][
            "zero_alpha_pixels_all_on_outer_one_pixel_frame"])
        mapping = _load(MAPPING_FILE)
        self.assertEqual(mapping["schema"],
                         "maya_cc_renderman_mapping_v1")
        self.assertEqual(mapping["summary"], {
            "links": 42, "mapped_links": 34, "rejected_links": 8,
            "mapped_pass": 34, "rejected_fail": 8,
            "unexpected_results": 0})

    def test_configured_real_measurements_match_controls_and_probe_relation(self):
        cells = _load(CELLS_FILE)
        meta = _load(SYNTHETIC_META_FILE)
        cols, rows, colors = meta["cols"], meta["rows"], meta["colors"]
        bypass = _case_means(cells, "bypass", cols, rows)
        neutral = _case_means(cells, "neutral", cols, rows)
        probe = _case_means(cells, "sat_0p7_level_2", cols, rows)
        max_bypass_neutral = 0.0
        max_probe_expected = 0.0
        max_expected_input = 0.0
        for row in range(rows):
            for col in range(cols):
                expected = colors[row * cols + col]
                b = bypass[(row, col)]
                n = neutral[(row, col)]
                p = probe[(row, col)]
                max_expected_input = max(
                    max_expected_input,
                    max(abs(b[k] - expected[k]) for k in range(3)))
                max_bypass_neutral = max(
                    max_bypass_neutral,
                    max(abs(b[k] - n[k]) for k in range(3)))
                mx = max(expected)
                probe_expected = [2.0 * (mx + 0.7 * (v - mx))
                                  for v in expected]
                max_probe_expected = max(
                    max_probe_expected,
                    max(abs(p[k] - probe_expected[k]) for k in range(3)))
        self.assertLess(max_expected_input, 0.001)
        self.assertLess(max_bypass_neutral, 1e-6)
        self.assertLess(max_probe_expected, 0.001)
        self.assertEqual(cells["case_ids"],
                         ["bypass", "neutral", "sat_0p7_level_2"])

    @unittest.skipIf(np is None, "numpy is unavailable")
    def test_real_validation_cells_match_model(self):
        meta = _load(SYNTHETIC_META_FILE)
        cols, rows, colors = meta["cols"], meta["rows"], meta["colors"]
        inputs = np.asarray(colors, dtype=np.float64)
        validation_cases = _load(VALIDATION_CASES_FILE)
        for group, cells_path in (("semantics", SEMANTICS_FILE),
                                  ("masks", MASKS_FILE)):
            cells = _load(cells_path)
            group_cases = {case["id"]: case
                           for case in validation_cases[group]}
            self.assertEqual(set(cells["case_ids"]), set(group_cases))
            for case_id in cells["case_ids"]:
                attrs = group_cases[case_id].get("attrs") or {}
                prediction = predict("renderman", inputs, attrs)
                means = _case_means(cells, case_id, cols, rows)
                observed = np.asarray(
                    [means[(r, c)] for r in range(rows) for c in range(cols)],
                    dtype=np.float64)
                maxerr = float(np.max(np.abs(prediction - observed)))
                self.assertLessEqual(maxerr, 0.002, case_id)

        configured = _load(CELLS_FILE)
        configured_cases = {case["id"]: case
                            for case in _load(DATA_RENDER /
                                              "cases_renderman.json")}
        for case_id in configured["case_ids"]:
            case = configured_cases[case_id]
            attrs = case.get("attrs") or {}
            prediction = predict("renderman", inputs, attrs)
            means = _case_means(configured, case_id, cols, rows)
            observed = np.asarray(
                [means[(r, c)] for r in range(rows) for c in range(cols)],
                dtype=np.float64)
            maxerr = float(np.max(np.abs(prediction - observed)))
            self.assertLessEqual(maxerr, 0.001, case_id)

    @unittest.skipIf(np is None, "numpy is unavailable")
    def test_boundary_extreme_limit_and_alpha_cells_match_texture_model(self):
        specs = [
            ("boundary", BOUNDARY_FILE,
             "renderman_maya2027_boundary_palette.json",
             "cases_renderman_boundary.json", 0.001),
            ("extreme", EXTREME_FILE,
             "renderman_maya2027_extreme_palette.json",
             "cases_renderman_extreme.json", 1e-5),
            ("alpha", ALPHA_FILE,
             "renderman_maya2027_alpha_palette.json",
             "cases_renderman_alpha.json", 1e-5),
        ]
        for label, cells_path, palette_name, cases_name, tol in specs:
            cells = _load(cells_path)
            meta = _load(DATA_RENDER / palette_name)
            colors = np.asarray(meta["colors"], dtype=np.float64)
            transfer = texture_transfer(colors)
            bypass = np.asarray(
                [cells["results"]["bypass"]["patch_r%d_c%d" % (r, c)]["mean_rgb"]
                 for r in range(4) for c in range(6)], dtype=np.float64)
            rel = float(np.max(np.abs(bypass - transfer)
                               / np.maximum(1.0, np.abs(bypass))))
            self.assertLessEqual(rel, 1e-8, label)
            cases = {c["id"]: c for c in _load(DATA_RENDER / cases_name)}
            for cid in cells["case_ids"]:
                if cid == "bypass":
                    continue
                attrs = cases[cid].get("attrs") or {}
                prediction = predict("renderman", transfer, attrs)
                observed = np.asarray(
                    [cells["results"][cid]["patch_r%d_c%d" % (r, c)]["mean_rgb"]
                     for r in range(4) for c in range(6)], dtype=np.float64)
                self.assertLessEqual(
                    float(np.max(np.abs(prediction - observed))), tol,
                    "%s/%s" % (label, cid))
            if label == "alpha":
                for cid in cells["case_ids"]:
                    values = np.asarray(
                        [cells["results"][cid]["patch_r%d_c%d" % (r, c)]["mean_rgb"]
                         for r in range(4) for c in range(6)], dtype=np.float64)
                    self.assertLessEqual(float(np.ptp(values, axis=0).max()),
                                         1e-6, cid)
            if label == "extreme":
                ext_meta = meta
                patch = ext_meta["colors"].index([1000000.0, 1000.0, 100.0])
                row, col = divmod(patch, 6)
                cell = cells["results"]["bypass"][
                    "patch_r%d_c%d" % (row, col)]["mean_rgb"]
                self.assertAlmostEqual(cell[0], 65504.0, delta=1e-3)
                self.assertAlmostEqual(cell[1], 1000.0, delta=1e-3)
                self.assertAlmostEqual(cell[2], 100.0, delta=1e-3)

        # Limit probe: zero pivot is modeled; gamma<=0 HDR overflow raises.
        cells = _load(LIMIT_FILE)
        meta = _load(DATA_RENDER / "renderman_maya2027_boundary_palette.json")
        colors = np.asarray(meta["colors"], dtype=np.float64)
        transfer = texture_transfer(colors)
        cases = {c["id"]: c for c in _load(DATA_RENDER /
                                           "cases_renderman_limit_probe.json")}
        obs = np.asarray(
            [cells["results"]["contrast_zero_pivot"][
                "patch_r%d_c%d" % (r, c)]["mean_rgb"]
             for r in range(4) for c in range(6)], dtype=np.float64)
        pred = predict("renderman", transfer,
                       cases["contrast_zero_pivot"]["attrs"])
        self.assertLessEqual(float(np.max(np.abs(pred - obs))), 1e-6)
        with self.assertRaises(ValueError):
            predict("renderman", transfer,
                    cases["gamma_neg_zero_hdr"]["attrs"])
        gamma_obs = np.asarray(
            [cells["results"]["gamma_neg_zero_hdr"][
                "patch_r%d_c%d" % (r, c)]["mean_rgb"]
             for r in range(4) for c in range(6)], dtype=np.float64)
        self.assertTrue(np.all(np.isfinite(gamma_obs)))
        self.assertIn([1.0, 0.0, 0.0], gamma_obs.tolist())
        self.assertIn([0.0, 1.0, 0.0], gamma_obs.tolist())

    def test_renderman_reference_cases_are_real_validation_samples(self):
        reference = _load(ROOT / "cc_lab" / "models" / "reference_cases.json")
        rm_cases = [c for c in reference["cases"]
                    if c["renderer"] == "renderman"]
        self.assertGreaterEqual(len(rm_cases), 10)
        sources = {c["source"] for c in rm_cases}
        self.assertIn("renderman_maya2027_semantics", sources)
        self.assertIn("renderman_maya2027_masks", sources)
        semantics = _load(SEMANTICS_FILE)
        masks = _load(MASKS_FILE)
        validation = _load(VALIDATION_CASES_FILE)
        case_attrs = {}
        for group, cells in (("semantics", semantics), ("masks", masks)):
            for case in validation[group]:
                case_attrs[("renderman_maya2027_" + group,
                            "renderman_maya2027_" + case["id"])] = (
                    case.get("attrs") or {}, cells["results"])
        for case in rm_cases:
            key = (case["source"], case["case_id"])
            self.assertIn(key, case_attrs)
            attrs, results_by_case = case_attrs[key]
            source_case_id = case["case_id"][len("renderman_maya2027_"):]
            for sample in case["samples"]:
                observed = results_by_case[source_case_id][sample["id"]]["mean_rgb"]
                self.assertEqual(sample["observed"], observed)
                inputs = np.asarray([sample["input"]], dtype=np.float64)
                predicted = predict("renderman", inputs, attrs)
                error = float(np.max(np.abs(predicted[0] - observed)))
                self.assertAlmostEqual(error, sample["abs_error"], places=9)
                self.assertLessEqual(error, case["tolerance"])

    def test_renderman_conversion_module_six_directions(self):
        # Mapped attribute dictionaries match the native cross cases.
        self.assertEqual(convert_parameter("renderman", "arnold", "gain", 1.5),
                         {"multiply": [1.5, 1.5, 1.5], "exposure": 0.0})
        self.assertEqual(convert_parameter("arnold", "renderman", "gain", 1.5),
                         {"rgbGain": [1.5, 1.5, 1.5]})
        self.assertEqual(
            convert_parameter("renderman", "arnold", "offset", 0.1),
            {"add": [0.1, 0.1, 0.1]})
        self.assertEqual(
            convert_parameter("arnold", "renderman", "offset", 0.1),
            {"outputMin": [0.1, 0.1, 0.1],
             "outputMax": [1.1, 1.1, 1.1]})
        self.assertEqual(convert_parameter("renderman", "arnold", "gamma", 2.0),
                         {"gamma": 2.0})
        self.assertEqual(convert_parameter("renderman", "redshift", "gamma", 2.0),
                         {"xsiMode": False, "updatedMode": True, "gamma": 2.0})
        self.assertEqual(
            convert_parameter("renderman", "vray", "gamma", 2.0),
            {"lightness_mode": 1, "adv_exposure_mode": 0,
             "adv_brightness": 1.0, "adv_contrast": 2.0, "adv_base": 1.0})
        self.assertEqual(convert_parameter("renderman", "arnold", "saturation", 0.5),
                         {"saturation": 0.5})
        self.assertEqual(
            convert_parameter("renderman", "redshift", "saturation", 0.5),
            {"xsiMode": False, "updatedMode": True, "saturation": 0.5})
        self.assertEqual(convert_parameter("renderman", "arnold", "hue", 0.1),
                         {"hueShift": 0.1})
        self.assertEqual(
            convert_parameter("renderman", "redshift", "hue", 0.1),
            {"xsiMode": False, "updatedMode": True, "hue": 36.0})
        self.assertEqual(
            convert_parameter("renderman", "vray", "hue", 0.1),
            {"lightness_mode": 1, "adv_exposure_mode": 0,
             "hue_shift": 36.0})
        self.assertEqual(
            convert_parameter("renderman", "vray", "gain", 1.5),
            {"lightness_mode": 1, "adv_exposure_mode": 0,
             "adv_brightness": 1.5})
        self.assertEqual(
            convert_parameter("renderman", "vray", "offset", 0.1),
            {"lightness_mode": 1, "adv_exposure_mode": 0,
             "adv_offset": 0.1})
        self.assertEqual(
            convert_parameter("renderman", "vray", "exposure", 1.0),
            {"lightness_mode": 1, "adv_exposure_mode": 1,
             "adv_brightness": 1.0})
        self.assertEqual(
            convert_parameter("vray", "renderman", "exposure", 1.0),
            {"exposure": 1.0})
        self.assertEqual(
            convert_parameter("arnold", "renderman", "exposure", 1.0),
            {"exposure": 1.0})

        # Contrast/pivot conversion matches the real cross case attributes.
        cases_rm = {c["id"]: c for c in
                    _load(DATA_RENDER / "cases_renderman_mapping.json")}
        cases_vr = {c["id"]: c for c in
                    _load(DATA_RENDER / "cases_vray_mapping.json")}
        self.assertAlmostEqual(renderman_contrast_power(0.5),
                               math.log(0.25) / -0.30102999566, places=12)
        self.assertAlmostEqual(renderman_contrast_to_vray(0.5),
                               0.2171472409487541, places=12)
        self.assertAlmostEqual(renderman_contrast_to_vray(0.3),
                               0.28674380986564846, places=12)
        self.assertAlmostEqual(vray_contrast_to_renderman(2.0),
                               -0.7205296556100369, places=12)
        self.assertAlmostEqual(vray_contrast_to_renderman(1.5),
                               -0.6363375066085084, places=12)
        self.assertAlmostEqual(
            convert_parameter("renderman", "vray", "contrast", 0.5)["adv_contrast"],
            cases_vr["contrast_renderman"]["attrs"]["adv_contrast"], places=12)
        self.assertEqual(
            convert_parameter("renderman", "vray", "contrast_pivot", 0.5)["adv_base"],
            cases_vr["contrast_renderman"]["attrs"]["adv_base"])
        self.assertAlmostEqual(
            convert_parameter("vray", "renderman", "contrast", 2.0)["contrast"][0],
            cases_rm["contrast_from_vray"]["attrs"]["contrast"][0], places=12)
        self.assertEqual(
            convert_parameter("vray", "renderman", "contrast_pivot", 0.25)
            ["contrastPivot"],
            cases_rm["pivot_from_vray"]["attrs"]["contrastPivot"])

        # Rejected and unrepresentable conversions fail with explicit reasons.
        for source, target, parameter in (
                ("renderman", "arnold", "contrast"),
                ("renderman", "arnold", "contrast_pivot"),
                ("arnold", "renderman", "contrast"),
                ("renderman", "redshift", "contrast"),
                ("redshift", "renderman", "contrast"),
                ("renderman", "vray", "saturation"),
                ("vray", "renderman", "saturation")):
            with self.assertRaises(UnsupportedConversionError) as ctx:
                convert_parameter(source, target, parameter, 1.0)
            self.assertIn("algorithm_mismatch", ctx.exception.reason)
            self.assertIn(parameter, REJECTED_PARAMETERS[(source, target)])
        for source, target, parameter in (
                ("renderman", "redshift", "offset"),
                ("renderman", "redshift", "exposure"),
                ("redshift", "renderman", "offset")):
            with self.assertRaises(UnsupportedConversionError) as ctx:
                convert_parameter(source, target, parameter, 1.0)
            self.assertIn(parameter, UNREPRESENTABLE_PARAMETERS[(source, target)])
        with self.assertRaises(ValueError):
            convert_parameter("arnold", "vray", "gain", 1.5)
        with self.assertRaises(ValueError):
            convert_parameter("renderman", "redshift", "gamma", 0.0)
        with self.assertRaises(ValueError):
            convert_parameter("vray", "renderman", "contrast", 0.0)
        with self.assertRaises(ValueError):
            convert_parameter("renderman", "vray", "contrast_pivot", 0.0)
        with self.assertRaises(ValueError):
            renderman_contrast_to_vray(float("nan"))

    @unittest.skipIf(np is None, "numpy is unavailable")
    def test_mapping_metadata_real_cross_render_scores(self):
        mapping = _load(MAPPING_FILE)
        self.assertEqual(mapping["schema"], "maya_cc_renderman_mapping_v1")
        self.assertEqual(mapping["score_basis"],
                         "real_maya2027_extracted_cells")
        self.assertEqual(mapping["threshold"], 0.05)
        self.assertEqual(mapping["summary"], {
            "links": 42, "mapped_links": 34, "rejected_links": 8,
            "mapped_pass": 34, "rejected_fail": 8,
            "unexpected_results": 0})
        self.assertEqual(set(mapping["directions"]),
                         {"renderman->arnold", "arnold->renderman",
                          "renderman->redshift", "redshift->renderman",
                          "renderman->vray", "vray->renderman"})
        cells_by_renderer = {}
        for renderer, info in mapping["source_cells"].items():
            path = ROOT / info["cells_file"]
            self.assertTrue(path.is_file())
            self.assertEqual(
                hashlib.sha256(path.read_bytes()).hexdigest(),
                info["cells_sha256"])
            cells_by_renderer[renderer] = _load(path)
            self.assertEqual(set(info["render_log_markers"].values()), {False})
            self.assertLessEqual(
                info["bypass_max_abs_error_vs_palette"], 1e-3, renderer)
            self.assertLessEqual(
                info["neutral_max_abs_error_vs_bypass"], 1e-5, renderer)
        links = mapping["links"]
        self.assertEqual(len(links), 42)
        self.assertEqual(len({link["id"] for link in links}), 42)
        mapped = rejected = mapped_pass = rejected_fail = 0
        for link in links:
            self.assertFalse(link["measured"]["pass"] and link["status"] == "rejected")
            source = cells_by_renderer[link["source_renderer"]]
            target = cells_by_renderer[link["target_renderer"]]
            metrics = compute_metrics(
                _obs(source, link["source_case"]),
                _obs(target, link["target_case"]), 0.05)
            stored = link["measured"]
            self.assertEqual(stored["pass"], metrics["pass"])
            self.assertEqual(stored["worst_sample_id"], metrics["worst_sample_id"])
            self.assertAlmostEqual(stored["max_abs_error"],
                                   metrics["max_abs_error"], places=12)
            self.assertEqual(link["measured_pass"], metrics["pass"])
            self.assertTrue(link["matches_expectation"])
            if link["status"] == "mapped":
                mapped += 1
                self.assertTrue(link["expected_pass"])
                self.assertTrue(metrics["pass"], link["id"])
                mapped_pass += 1
            else:
                rejected += 1
                self.assertFalse(link["expected_pass"])
                self.assertFalse(metrics["pass"], link["id"])
                self.assertEqual(link["reason"],
                                 REJECTED_PARAMETERS[
                                     (link["source_renderer"],
                                      link["target_renderer"])][link["parameter"]])
                rejected_fail += 1
        self.assertEqual((mapped, rejected, mapped_pass, rejected_fail),
                         (34, 8, 34, 8))
        self.assertEqual(mapping["blockers_and_failures"][0]["status"],
                         "failed_then_fixed")
        self.assertEqual(
            mapping["blockers_and_failures"][0]["id"],
            "initial_cross_atlas_camera_misalignment")

    @unittest.skipIf(np is None, "numpy is unavailable")
    def test_model_cross_check_matches_real_link_expectations(self):
        mapping = _load(MAPPING_FILE)
        meta = _load(SYNTHETIC_META_FILE)
        palette = np.asarray(meta["colors"], dtype=np.float64)
        attrs_by_renderer = {}
        for renderer, name in (
                ("renderman", "cases_renderman_mapping.json"),
                ("arnold", "cases_arnold_mapping.json"),
                ("redshift", "cases_redshift_mapping.json"),
                ("vray", "cases_vray_mapping.json")):
            attrs_by_renderer[renderer] = {
                c["id"]: (c.get("attrs") or {}) for c in
                _load(DATA_RENDER / name)}
        for link in mapping["links"]:
            if link["status"] != "mapped":
                continue
            src_attrs = attrs_by_renderer[link["source_renderer"]][
                link["source_case"]]
            tgt_attrs = attrs_by_renderer[link["target_renderer"]][
                link["target_case"]]
            src_pred = predict(link["source_renderer"], palette, src_attrs)
            tgt_pred = predict(link["target_renderer"], palette, tgt_attrs)
            src = {"p%d" % i: src_pred[i].tolist() for i in range(24)}
            tgt = {"p%d" % i: tgt_pred[i].tolist() for i in range(24)}
            metrics = compute_metrics(src, tgt, 0.05)
            self.assertTrue(metrics["pass"], link["id"])

    @unittest.skipIf(np is None, "numpy is unavailable")
    def test_renderman_alpha_capability_metadata(self):
        alpha = _load(ALPHA_CAP_FILE)
        self.assertEqual(alpha["schema"],
                         "maya_cc_renderman_alpha_capability_v1")
        self.assertEqual(alpha["renderer"], "renderman")
        self.assertEqual(alpha["maya_version"], "2027")
        self.assertFalse(alpha["capability"]["supported"])
        self.assertFalse(alpha["capability"]["public_predict_alpha_supported"])
        self.assertTrue(alpha["license"]["fields"]["is_ncr_license"])
        self.assertEqual(alpha["plugin"]["name"], "RenderMan_for_Maya.py")
        ports = alpha["port_checks"]
        self.assertFalse(ports["cc_resultA_exists"])
        self.assertFalse(ports["cc_inputAlpha_exists"])
        self.assertFalse(ports["cc_outAlpha_exists"])
        self.assertTrue(ports["file_outAlpha_exists"])
        self.assertEqual(ports["cc_resultRGB_type"], "float3")
        attempts = alpha["connection_attempts"]
        self.assertTrue(attempts["color_to_cc"]["connected"])
        self.assertTrue(attempts["alpha_to_cc_inputMask"]["connected"])
        self.assertTrue(attempts["alpha_to_mat_presence"]["connected"])
        self.assertFalse(attempts["alpha_to_cc_inputRGB"]["connected"])
        self.assertFalse(attempts["alpha_to_cc_nonexistent"]["connected"])
        self.assertFalse(attempts["alpha_to_mat_emitColor"]["connected"])
        probe = alpha["rgba_texture_render_probe"]
        self.assertEqual(len(probe["texture_alpha_values"]), 24)
        self.assertEqual(min(probe["texture_alpha_values"]), 0.0)
        self.assertEqual(max(probe["texture_alpha_values"]), 1.0)
        self.assertEqual(probe["rendered_alpha_channel"]["zero_alpha_pixels"], 198)
        self.assertTrue(probe["rendered_alpha_channel"][
            "zero_alpha_pixels_all_on_outer_one_pixel_frame"])
        self.assertEqual(probe["rendered_alpha_channel"][
            "interior_non_one_alpha_pixels"], 0)
        for constancy in probe["case_rgb_constancy"].values():
            self.assertLessEqual(constancy["max_span"], 1e-6)
        self.assertEqual(
            hashlib.sha256(ALPHA_FILE.read_bytes()).hexdigest(),
            probe["cells_sha256"])
        with self.assertRaises(ValueError):
            predict("renderman", [0.2, 0.3, 0.4], {}, alpha=1.0)
        # Mismatched RGBA texture half-float values match model predictions.
        cells = _load(ALPHA_FILE)
        palette = _load(DATA_RENDER / "renderman_maya2027_alpha_palette.json")
        transfer = texture_transfer(np.asarray(palette["colors"], float))
        cases = {c["id"]: c for c in _load(DATA_RENDER /
                                           "cases_renderman_alpha.json")}
        for cid in cells["case_ids"]:
            if cid == "bypass":
                continue
            attrs = cases[cid].get("attrs") or {}
            obs = np.asarray(
                [cells["results"][cid]["patch_r%d_c%d" % (r, c)]["mean_rgb"]
                 for r in range(4) for c in range(6)], dtype=np.float64)
            pred = predict("renderman", transfer, attrs)
            self.assertLessEqual(float(np.max(np.abs(pred - obs))), 1e-5)

    def test_validation_replay_and_independent_evidence_export(self):
        summary = renderman_validation.validate_renderman_data()
        self.assertEqual(summary["schema"],
                         "cc_lab_renderman_validation_v1")
        self.assertTrue(summary["experiment_verified"])
        self.assertEqual(len(summary["datasets"]), 7)
        self.assertTrue(all(d["verified"] for d in summary["datasets"]))
        self.assertEqual(summary["mapping"]["links"], 42)
        self.assertEqual(summary["mapping"]["mapped"], 34)
        self.assertEqual(summary["mapping"]["rejected"], 8)
        self.assertEqual(summary["mapping"]["mapped_pass"], 34)
        self.assertEqual(summary["mapping"]["rejected_fail"], 8)
        self.assertTrue(summary["mapping"]["all_measured_match"])
        self.assertTrue(summary["alpha_capability"]["verified"])
        self.assertEqual(summary["scope"]["threshold"], 0.05)
        self.assertTrue(summary["scope"][
            "historical_152_replay_scope_unchanged"])
        self.assertTrue(summary["scope"][
            "model_predictions_not_used_as_measurements"])

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            preview = tmp_path / "export"
            info = renderman_validation.write_evidence_export(preview, DATA_RENDER)
            self.assertEqual(info["datasets"], 7)
            self.assertEqual(info["mapping_links"], 42)
            self.assertTrue((preview / "renderman_validation.json").is_file())
            self.assertTrue((preview / "renderman_validation_manifest.json").is_file())
            self.assertEqual(
                sorted(p.name for p in preview.iterdir()),
                ["renderman_validation.json",
                 "renderman_validation_manifest.json"])
            manifest = _load(preview / "renderman_validation_manifest.json")
            self.assertEqual(manifest["schema"],
                             "cc_lab_renderman_validation_export_v1")
            self.assertIn("152-link", manifest["scope"])
            self.assertGreaterEqual(info["sources"], 20)
            source_names = {Path(rec["path"]).name for rec in manifest["sources"]}
            for dataset in _load(EXPERIMENT_FILE)["datasets"]:
                self.assertIn(Path(dataset["file"]).name, source_names)
                self.assertIn(Path(dataset["cases_file"]).name, source_names)
                self.assertIn(Path(dataset["palette_file"]).name, source_names)
            for rec in manifest["outputs"]:
                digest = hashlib.sha256(
                    (preview / rec["path"]).read_bytes()).hexdigest()
                self.assertEqual(digest, rec["sha256"])
            for rec in manifest["sources"]:
                path = ROOT / rec["path"]
                self.assertEqual(
                    hashlib.sha256(path.read_bytes()).hexdigest(), rec["sha256"])
                self.assertEqual(path.stat().st_size, rec["bytes"])

            # Tampered cells file fails closed on hash mismatch.
            data_copy = tmp_path / "render_data"
            shutil.copytree(DATA_RENDER, data_copy)
            (data_copy / "renderman_maya2027_extreme_cells.json").write_text(
                (data_copy / "renderman_maya2027_extreme_cells.json").read_text(
                    encoding="utf-8") + " ", encoding="utf-8")
            with self.assertRaises(renderman_validation.RendermanValidationError):
                renderman_validation.validate_renderman_data(data_copy)

            # Tampered mapping measured flag fails closed after recomputation.
            data_copy2 = tmp_path / "render_data2"
            shutil.copytree(DATA_RENDER, data_copy2)
            mapping = _load(data_copy2 / "renderman_maya2027_mapping.json")
            mapping["links"][0]["measured"]["pass"] = not mapping["links"][0][
                "measured"]["pass"]
            (data_copy2 / "renderman_maya2027_mapping.json").write_text(
                json.dumps(mapping, indent=2) + "\n", encoding="utf-8")
            with self.assertRaises(renderman_validation.RendermanValidationError):
                renderman_validation.validate_renderman_data(data_copy2)

            # Tampered alpha capability flag fails closed.
            data_copy3 = tmp_path / "render_data3"
            shutil.copytree(DATA_RENDER, data_copy3)
            alpha = _load(data_copy3 /
                          "renderman_maya2027_alpha_capability.json")
            alpha["capability"]["supported"] = True
            (data_copy3 / "renderman_maya2027_alpha_capability.json").write_text(
                json.dumps(alpha, indent=2) + "\n", encoding="utf-8")
            with self.assertRaises(renderman_validation.RendermanValidationError):
                renderman_validation.validate_renderman_data(data_copy3)

            # CLI prints the validation summary; bad data dir exits non-zero.
            env = os.environ.copy()
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["PYTHONPATH"] = str(ROOT)
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "cc_lab.renderman_validation"],
                cwd=str(ROOT), env=env, capture_output=True, text=True,
                timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            cli_summary = json.loads(proc.stdout)
            self.assertEqual(cli_summary["mapping"]["links"], 42)
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "cc_lab.renderman_validation",
                 "--data-dir", str(tmp_path / "missing")],
                cwd=str(ROOT), env=env, capture_output=True, text=True,
                timeout=60)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("error", proc.stderr)

    def test_formal_data_contains_no_local_or_temporary_paths(self):
        patterns = (r"[A-Za-z]:[\\/]", r"outputs/", r"\.local",
                    r"C:\\\\", r"\\\\Users\\\\")
        formal_files = [
            EXPERIMENT_FILE, ALPHA_CAP_FILE, MAPPING_FILE,
            CELLS_FILE, SEMANTICS_FILE, MASKS_FILE, BOUNDARY_FILE,
            EXTREME_FILE, LIMIT_FILE, ALPHA_FILE,
            DATA_RENDER / "renderman_maya2027_mapping_cells.json",
            DATA_RENDER / "arnold_maya2027_mapping_cells.json",
            DATA_RENDER / "redshift_maya2027_mapping_cells.json",
            DATA_RENDER / "vray_maya2027_mapping_cells.json",
            DATA_RENDER / "cases_renderman_boundary.json",
            DATA_RENDER / "cases_renderman_extreme.json",
            DATA_RENDER / "cases_renderman_limit_probe.json",
            DATA_RENDER / "cases_renderman_alpha.json",
            DATA_RENDER / "cases_renderman_mapping.json",
            DATA_RENDER / "cases_arnold_mapping.json",
            DATA_RENDER / "cases_redshift_mapping.json",
            DATA_RENDER / "cases_vray_mapping.json",
            DATA_RENDER / "renderman_maya2027_boundary_palette.json",
            DATA_RENDER / "renderman_maya2027_extreme_palette.json",
            DATA_RENDER / "renderman_maya2027_alpha_palette.json",
            ALPHA_CAP_FILE,
        ]
        for path in formal_files:
            text = path.read_text(encoding="utf-8")
            for pattern in patterns:
                self.assertNotRegex(path.name, pattern)
                self.assertNotRegex(text, pattern)
        source = Path(renderman_adapter.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(source, r"[A-Za-z]:[\\/]")
        self.assertNotIn("outputs/", source)
        self.assertNotIn(".local", source)

    def test_adapter_does_not_depend_on_temporary_work_paths(self):
        source = Path(renderman_adapter.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(source, r"[A-Za-z]:[\\/]")
        self.assertNotIn("outputs/", source)
        self.assertNotIn(".local", source)
        experiment = EXPERIMENT_FILE.read_text(encoding="utf-8")
        self.assertNotRegex(experiment, r"[A-Za-z]:[\\/]")
        for path in (CELLS_FILE, SEMANTICS_FILE, MASKS_FILE):
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"[A-Za-z]:[\\/]")


if __name__ == "__main__":
    unittest.main()
