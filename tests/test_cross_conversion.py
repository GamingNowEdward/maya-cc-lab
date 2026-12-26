"""Tests for the all-direction Maya 2027 conversion study and tooling."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import shutil
import tempfile
import unittest
from pathlib import Path

from cc_lab import cross_conversion as conversion
from cc_lab import cross_render as render
from cc_lab import cross_scoring as scoring
from cc_lab import cross_validation as validation
from cc_lab.render import specs, exr_io, extract as extract_mod
from cc_lab.render.adapters import common as cam_common

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "render"


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _json_dump_new(path, doc, compact=False):
    with open(path, "x", encoding="utf-8", newline="\n") as handle:
        if compact:
            json.dump(doc, handle, ensure_ascii=True, separators=(",", ":"))
        else:
            json.dump(doc, handle, indent=1, ensure_ascii=True)
        handle.write("\n")


def _copy_cross_files(dest):
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    for path in DATA_DIR.glob("cc_cross_*"):
        if path.is_file():
            shutil.copy2(path, dest / path.name)
    return dest


def _rehash_manifest_entry(data_dir, filename):
    manifest_path = data_dir / "cc_cross_manifest.json"
    manifest = _load(manifest_path)
    path = data_dir / filename
    for entry in manifest["files"]:
        if entry["path"] == "data/render/" + filename:
            entry["bytes"] = path.stat().st_size
            entry["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            break
    else:
        raise AssertionError("manifest entry not found for " + filename)
    manifest_path.write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def _write_manifest_entry(data_dir, filename):
    """Add/update an entry for tests that tamper tracked formal data."""
    manifest_path = data_dir / "cc_cross_manifest.json"
    manifest = _load(manifest_path)
    path = data_dir / filename
    entry = {
        "path": "data/render/" + filename,
        "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    for index, existing in enumerate(manifest["files"]):
        if existing["path"] == entry["path"]:
            manifest["files"][index] = entry
            break
    else:
        manifest["files"].append(entry)
        manifest["files"].sort(key=lambda item: item["path"])
    manifest_path.write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


class CrossConversionScenarioTests(unittest.TestCase):
    def test_all_twelve_directions_have_three_multiparameter_scenarios(self):
        self.assertEqual(len(conversion.DIRECTIONS), 12)
        self.assertEqual(
            set(conversion.DIRECTIONS),
            {(source, target)
             for source in conversion.RENDERER_IDS
             for target in conversion.RENDERER_IDS
             if source != target})
        for source in conversion.RENDERER_IDS:
            for scenario in conversion.SCENARIO_IDS:
                attrs = conversion.SOURCE_PROFILES[source][scenario]
                params = conversion.decode_source_parameters(source, attrs)
                self.assertGreaterEqual(len(params), 4, (source, scenario))
                if scenario == "order_conflict":
                    keys = set(params)
                    self.assertTrue(any(k.startswith("contrast_") for k in keys))
                    self.assertTrue(
                        {"saturation_hsv", "saturation_midpoint"} & keys)
                    self.assertTrue({"gain", "exposure"} & keys)

    def test_direct_baseline_semantics_and_drop_reasons(self):
        baseline = conversion.build_direct_baseline(
            "arnold", "redshift",
            conversion.SOURCE_PROFILES["arnold"]["multistage_chain"])
        self.assertEqual(baseline["attrs"]["gamma"], 1.8)
        self.assertEqual(baseline["attrs"]["level"], 1.3)
        self.assertIn("unrepresentable_offset_redshift",
                      {item["code"] for item in baseline["dropped"]})

        baseline = conversion.build_direct_baseline(
            "arnold", "vray",
            conversion.SOURCE_PROFILES["arnold"]["multistage_chain"])
        self.assertIn("adv_contrast", baseline["attrs"])
        self.assertIn("algorithm_mismatch_saturation_pivot",
                      {item["code"] for item in baseline["dropped"]})

        baseline = conversion.build_direct_baseline(
            "renderman", "vray",
            conversion.SOURCE_PROFILES["renderman"]["order_conflict"])
        codes = {item["code"] for item in baseline["dropped"]}
        self.assertIn("curve_slot_conflict", codes)
        self.assertIn("algorithm_mismatch_saturation_pivot", codes)
        self.assertIn("single_exposure_slot_conflict", codes)
        self.assertNotIn("offset", {item["parameter"] for item in baseline["dropped"]})

        baseline = conversion.build_direct_baseline(
            "vray", "renderman",
            conversion.SOURCE_PROFILES["vray"]["order_conflict"])
        self.assertEqual(baseline["attrs"]["exposure"], 0.5)
        self.assertAlmostEqual(baseline["attrs"]["contrast"][0],
                               conversion.vray_contrast_to_renderman(0.80))
        self.assertIn("algorithm_mismatch_saturation_pivot",
                      {item["code"] for item in baseline["dropped"]})

    def test_every_approximate_scenario_has_a_difficult_dropped_parameter(self):
        for source, target in conversion.DIRECTIONS:
            attrs = conversion.SOURCE_PROFILES[source][
                "approximate_compensation"]
            baseline = conversion.build_direct_baseline(source, target, attrs)
            self.assertTrue(baseline["dropped"], (source, target))

    def test_cases_files_recomputed_and_frozen_plan_consistent(self):
        plan = _load(DATA_DIR / "cc_cross_frozen_plan.json")
        files = conversion.build_cases_files(plan)
        for renderer in conversion.RENDERER_IDS:
            stored = _load(DATA_DIR / ("cc_cross_cases_%s.json" % renderer))
            self.assertEqual(stored, files[renderer])
            self.assertEqual(len(stored), 24)
            self.assertEqual(sum(1 for case in stored if case.get("bypass")), 2)
            self.assertEqual(stored[0]["id"], "bypass")
            self.assertEqual(stored[-1]["id"], "bypass_repeat")
        for direction, record in plan["directions"].items():
            source = record["source_renderer"]
            target = record["target_renderer"]
            for scenario in conversion.SCENARIO_IDS:
                sc = record["scenarios"][scenario]
                baseline = conversion.build_direct_baseline(
                    source, target, sc["source_attrs"])
                self.assertEqual(sc["target_baseline_attrs"], baseline["attrs"])
                self.assertEqual(sc["baseline_dropped"], baseline["dropped"])
                vector = sc["fit"]["optimizer"]["optimized_vector"]
                self.assertEqual(sc["fit"]["attrs"],
                                 conversion.encode_fit_vector(target, vector))
                self.assertEqual(
                    sc["fit"]["predicted_training_metrics"]["basis"],
                    conversion.FIT_BASIS)

    def test_training_and_evaluation_palettes_are_disjoint(self):
        plan = _load(DATA_DIR / "cc_cross_frozen_plan.json")
        training = _load(DATA_DIR / "cc_cross_training_palette.json")
        self.assertEqual(
            hashlib.sha256(
                (DATA_DIR / "cc_cross_training_palette.json").read_bytes()
            ).hexdigest(),
            plan["training_palette"]["sha256"])
        sets = {}
        for name, filename in (
                ("training", "cc_cross_training_palette.json"),
                ("holdout", "cc_cross_holdout400_palette.json"),
                ("negative", "cc_cross_negative_palette.json"),
                ("hdr", "cc_cross_hdr_palette.json")):
            doc = _load(DATA_DIR / filename)
            sets[name] = {tuple(round(v, 9) for v in c) for c in doc["colors"]}
        for first in sets:
            for second in sets:
                if first < second:
                    self.assertFalse(sets[first] & sets[second], (first, second))
        plan_text = json.dumps(plan)
        for filename in scoring.DATASET_PALETTE_FILES.values():
            self.assertNotIn(filename, plan_text)

    def test_fit_parameters_small_optional_numpy(self):
        try:
            import numpy as np  # noqa: F401
        except Exception:
            self.skipTest("numpy not installed; optional forward models skipped")
        palette = {
            "schema": "synthetic_cc_palette_v1",
            "cols": 4, "rows": 3, "patch_count": 12,
            "patch_px": 1, "center_fraction": 0.4, "color_space": "ACEScg",
            "colors": [
                [0.02, 0.03, 0.04], [0.2, 0.1, 0.05], [0.4, 0.2, 0.1],
                [0.6, 0.3, 0.2], [0.8, 0.4, 0.3], [0.95, 0.5, 0.4],
                [0.1, 0.3, 0.2], [0.2, 0.6, 0.3], [0.1, 0.4, 0.8],
                [0.5, 0.1, 0.6], [0.3, 0.3, 0.3], [0.7, 0.7, 0.7],
            ],
        }
        source_attrs = conversion.SOURCE_PROFILES["redshift"]["multistage_chain"]
        baseline = conversion.build_direct_baseline(
            "redshift", "arnold", source_attrs)
        fit = conversion.fit_parameters(
            "redshift", "arnold", "multistage_chain", source_attrs,
            palette, baseline)
        self.assertIn(fit["status"], {
            "improved_over_direct_baseline_predicted",
            "improved_over_neutral_predicted",
            "already_within_threshold_predicted_no_material_improvement",
            "degenerate_no_improvement_predicted",
        })
        self.assertEqual(fit["attrs"],
                         conversion.encode_fit_vector(
                             "arnold", fit["optimizer"]["optimized_vector"]))
        self.assertEqual(fit["predicted_training_metrics"]["basis"],
                         conversion.FIT_BASIS)
        self.assertLessEqual(
            fit["predicted_training_loss"]["fit"],
            fit["predicted_training_loss"]["neutral"] + 1e-9)
        self.assertEqual(fit["predicted_training_metrics"]["fit"]["sample_count"], 12)


class CrossRenderToolingTests(unittest.TestCase):
    def test_half_float_transfer_values(self):
        self.assertEqual(scoring.half_float_transfer(70000.0), 65504.0)
        self.assertEqual(scoring.half_float_transfer(-1000000.0), -65504.0)
        self.assertEqual(scoring.half_float_transfer(1e-12), 0.0)
        self.assertAlmostEqual(scoring.half_float_transfer(1e-6), 1.01327896e-6,
                               places=14)

    def test_log_marker_detection_and_paths(self):
        clean = render.log_marker_hits("rendering completed normally")
        self.assertFalse(any(clean.values()))
        dirty = render.log_marker_hits("Watermark detected; aborting render")
        self.assertTrue(dirty["watermark"])
        self.assertTrue(dirty["aborting_render"])
        self.assertEqual(render.run_directory("outputs/x", "hdr", "vray"),
                         Path("outputs/x") / "hdr" / "vray")

    def test_redshift_camera_calibration_landscape_and_portrait(self):
        class FakeCmds:
            def __init__(self, attrs):
                self.attrs = attrs

            def ls(self, type=None):  # noqa: A002 - Maya-style API
                return sorted({name.split(".")[0] for name in self.attrs})

            def getAttr(self, plug):
                return self.attrs[plug]

            def setAttr(self, plug, value, **kwargs):
                self.attrs[plug] = value

        base = {
            "cc_orthoShape1.orthographic": True,
            "cc_orthoShape1.renderable": True,
            "cc_orthoShape1.orthographicWidth": 4.0,
            "cc_orthoShape1.filmFit": 0,
        }
        portrait = FakeCmds(dict(base))
        records = cam_common.calibrate_orthographic_cameras(
            portrait, "width_as_height", 256, 1120)
        self.assertAlmostEqual(
            portrait.attrs["cc_orthoShape1.orthographicWidth"], 17.5)
        self.assertEqual(records[0]["calibration"], "width_as_height")
        landscape = FakeCmds(dict(base))
        records = cam_common.calibrate_orthographic_cameras(
            landscape, "width_as_height", 2400, 1600)
        self.assertAlmostEqual(
            landscape.attrs["cc_orthoShape1.orthographicWidth"], 4.0)
        self.assertEqual(records[0]["calibration"],
                         "horizontal_width_landscape")
        self.assertAlmostEqual(
            records[0]["redshift_ortho_height_expected"], 4.0 * 1600 / 2400)
        square = FakeCmds(dict(base))
        records = cam_common.calibrate_orthographic_cameras(
            square, "width_as_height", 800, 800)
        self.assertAlmostEqual(
            square.attrs["cc_orthoShape1.orthographicWidth"], 4.0)
        self.assertEqual(records[0]["calibration"],
                         "horizontal_width_landscape")

    def test_400_patch_texture_layout_and_extraction(self):
        palette_path = DATA_DIR / "cc_cross_holdout400_palette.json"
        meta_doc = specs.load_json_strict(palette_path)
        meta = specs.validate_texture_meta(meta_doc, require_colors=True)
        self.assertEqual(meta["patch_count"], 400)
        small_meta = dict(meta_doc)
        small_meta["patch_px"] = 1
        clean_small = specs.validate_texture_meta(small_meta, require_colors=True)
        cases = [{"id": "bypass", "bypass": True}]
        layout = specs.build_layout(
            "arnold", cases, 20, 20, clean_small, tag="palette_400_test",
            maya_version="2027")
        self.assertEqual(layout["patch_grid"]["patch_count"], 400)
        specs.validate_layout(layout)
        colors = clean_small["colors"]
        rows = [colors[row * 20:(row + 1) * 20] for row in range(20)]
        rows = [[value for color in row for value in color] for row in rows]
        with tempfile.TemporaryDirectory() as tmp:
            atlas = Path(tmp) / "atlas.exr"
            exr_io.write_rgb_exr(atlas, 20, 20, rows)
            cells = extract_mod.extract_patches(atlas, layout)
        self.assertEqual(cells["patch_count_per_case"], 400)
        self.assertEqual(len(cells["patch_ids"]), 400)
        self.assertEqual(len(cells["cells"]), 400)
        first = cells["results"]["bypass"]["patch_r0_c0"]
        self.assertAlmostEqual(first["mean_rgb"][0], colors[0][0], places=6)
        last = cells["results"]["bypass"]["patch_r19_c19"]
        self.assertAlmostEqual(last["mean_rgb"][2], colors[399][2], places=6)
        with self.assertRaises(specs.SpecError):
            specs.validate_texture_meta(dict(meta_doc, cols=19),
                                        require_colors=True)


class CrossStudyReplayTests(unittest.TestCase):
    def test_full_tracked_validation_replay(self):
        summary = validation.validate_cross_data(DATA_DIR)
        self.assertTrue(summary["verified"])
        self.assertEqual(summary["files_verified"], 15)
        self.assertEqual(summary["plan"]["directions"], 12)
        self.assertEqual(summary["plan"]["scenarios_per_direction"], 3)
        self.assertEqual(summary["measured"]["links"], 216)
        self.assertEqual(summary["theory_training"]["links"], 72)
        self.assertEqual(summary["render_cases_per_atlas"], 24)
        self.assertTrue(summary["conditions"]["conditions_verified"])
        self.assertTrue(summary["conditions"]["all_render_log_markers_clean"])
        self.assertEqual(summary["conditions"]["runs_verified"], 12)
        self.assertEqual(summary["scope"]["renderers"],
                         list(scoring.RENDERER_IDS))
        self.assertEqual(summary["scope"]["evaluation_datasets"],
                         list(scoring.DATASETS))
        for renderer in scoring.RENDERER_IDS:
            self.assertTrue(
                summary["controls_holdout400"][renderer][
                    "holdout_bypass_within_calibration_tolerance"])
        self.assertTrue(summary["theory_training"][
            "not_included_in_measured_totals"])

    def test_cli_validation_outputs_json(self):
        import subprocess
        proc = subprocess.run(
            ["python", "-B", "-m", "cc_lab.cross_validation"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr[-1000:])
        parsed = json.loads(proc.stdout)
        self.assertTrue(parsed["verified"])
        self.assertEqual(parsed["measured"]["links"], 216)

    def test_manifest_hash_tamper_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = _copy_cross_files(Path(tmp) / "render")
            cells_path = data_dir / "cc_cross_render_cells_arnold.json"
            cells = json.loads(cells_path.read_text(encoding="utf-8"))
            original = cells["datasets"]["holdout400"]["cells"]["src_arnold_multistage_chain"][0][0]
            cells["datasets"]["holdout400"]["cells"]["src_arnold_multistage_chain"][0][0] = original + 1.0
            cells_path.write_text(json.dumps(cells, separators=(",", ":")) + "\n",
                                  encoding="utf-8")
            with self.assertRaises(validation.CrossValidationError) as ctx:
                validation.validate_cross_data(data_dir)
            self.assertIn("manifest", str(ctx.exception))
            self.assertIn("mismatch", str(ctx.exception))

    def test_rehashed_cell_tamper_fails_score_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = _copy_cross_files(Path(tmp) / "render")
            name = "cc_cross_render_cells_arnold.json"
            cells_path = data_dir / name
            cells = json.loads(cells_path.read_text(encoding="utf-8"))
            cells["datasets"]["holdout400"]["cells"]["src_arnold_multistage_chain"][0][0] += 1.0
            cells_path.write_text(json.dumps(cells, separators=(",", ":")) + "\n",
                                  encoding="utf-8")
            _rehash_manifest_entry(data_dir, name)
            with self.assertRaises(validation.CrossValidationError) as ctx:
                validation.validate_cross_data(data_dir)
            self.assertIn("measured link", str(ctx.exception))

    def test_rehashed_plan_baseline_tamper_fails_direct_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = _copy_cross_files(Path(tmp) / "render")
            name = "cc_cross_frozen_plan.json"
            plan_path = data_dir / name
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            scenario = plan["directions"]["arnold_to_redshift"]["scenarios"][
                "multistage_chain"]
            scenario["target_baseline_attrs"]["gamma"] = 2.5
            plan_path.write_text(json.dumps(plan, indent=1) + "\n",
                                 encoding="utf-8")
            _rehash_manifest_entry(data_dir, name)
            with self.assertRaises(validation.CrossValidationError) as ctx:
                validation.validate_cross_data(data_dir)
            self.assertIn("direct baseline attrs", str(ctx.exception))

    def test_prediction_basis_in_measured_section_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = _copy_cross_files(Path(tmp) / "render")
            name = "cc_cross_scoring.json"
            scoring_path = data_dir / name
            doc = json.loads(scoring_path.read_text(encoding="utf-8"))
            doc["measured"]["links"][0]["basis"] = scoring.THEORY_BASIS
            scoring_path.write_text(json.dumps(doc, indent=1) + "\n",
                                    encoding="utf-8")
            _rehash_manifest_entry(data_dir, name)
            with self.assertRaises(validation.CrossValidationError) as ctx:
                validation.validate_cross_data(data_dir)
            self.assertIn("measured link basis", str(ctx.exception))

    def test_unexpected_extra_cross_file_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = _copy_cross_files(Path(tmp) / "render")
            (data_dir / "cc_cross_unexpected.json").write_text(
                "{}\n", encoding="utf-8")
            with self.assertRaises(validation.CrossValidationError) as ctx:
                validation.validate_cross_data(data_dir)
            self.assertIn("manifest file set differs", str(ctx.exception))

    def test_conditions_license_and_log_marker_tamper_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = _copy_cross_files(Path(tmp) / "render")
            name = "cc_cross_render_conditions.json"
            path = data_dir / name
            doc = json.loads(path.read_text(encoding="utf-8"))
            doc["renderers"]["arnold"]["license"]["abortOnLicenseFail"] = False
            path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
            _rehash_manifest_entry(data_dir, name)
            with self.assertRaises(validation.CrossValidationError):
                validation.validate_cross_data(data_dir)


if __name__ == "__main__":
    unittest.main()
