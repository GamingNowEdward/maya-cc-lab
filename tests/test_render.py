#!/usr/bin/env python
"""Offline tests for the portable CC render toolkit (stdlib only)."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cc_lab.render import extract as extract_mod
from cc_lab.render import exr_io
from cc_lab.render import maya_build
from cc_lab.render import specs
from cc_lab.render.cli import _json_dump


def _run_cli(args, cwd=None, extra_env=None):
    import subprocess

    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = str(ROOT) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["ProgramW6432"] = os.path.join(
        tempfile.gettempdir(), "cc_lab_offline_no_program_files")
    env["ProgramFiles"] = env["ProgramW6432"]
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-B", "-m", "cc_lab.render"] + list(args),
        cwd=str(cwd or ROOT), env=env, capture_output=True, text=True,
        timeout=60)


def _write_solid_atlas(path, layout, colors):
    width = layout["resolution"]["width"]
    height = layout["resolution"]["height"]
    cols = layout["patch_grid"]["cols"]
    rows = layout["patch_grid"]["rows"]
    tiles = layout["tiles"]
    color_tuples = [tuple(color) for color in colors]
    out_rows = []
    for y in range(height):
        row = []
        for x in range(width):
            tile = None
            for candidate in tiles:
                rect = candidate["pixel_rect"]
                if (rect["x"] <= x < rect["x"] + rect["width"]
                        and rect["y"] <= y < rect["y"] + rect["height"]):
                    tile = candidate
                    break
            if tile is None:
                row.extend((0.0, 0.0, 0.0))
                continue
            rect = tile["pixel_rect"]
            rx = x - rect["x"]
            ry = y - rect["y"]
            patch_col = min(cols - 1, int(rx * cols / rect["width"]))
            patch_row = min(rows - 1, int(ry * rows / rect["height"]))
            row.extend(color_tuples[patch_row * cols + patch_col])
        out_rows.append(row)
    exr_io.write_rgb_exr(path, width, height, out_rows)


class DryRunTests(unittest.TestCase):
    def test_help_lists_safe_default(self):
        proc = _run_cli(["--help"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("python -B -m cc_lab.render", proc.stdout)
        self.assertIn("--dry-run", proc.stdout)
        self.assertIn("default", proc.stdout.lower())
        self.assertIn("cc_lab.render.extract", proc.stdout)

    def test_default_dry_run_json_zero_write_and_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_cli(["--json"], cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(list(Path(tmp).iterdir()), [])
        plan = json.loads(proc.stdout)
        self.assertEqual(plan["schema"], specs.PLAN_SCHEMA)
        self.assertTrue(plan["dry_run"])
        self.assertTrue(plan["zero_write_by_default"])
        self.assertFalse(plan["live_tested"])
        by_renderer = {entry["renderer"]: entry for entry in plan["renderers"]}
        self.assertEqual(sorted(by_renderer), sorted(specs.RENDERERS))
        expected_nodes = {
            "arnold": ("aiColorCorrect", "aiFlat", []),
            "redshift": ("RedshiftColorCorrection", "RedshiftMaterial",
                         ["xsiMode", "updatedMode"]),
            "vray": ("VRayColorCorrection", "VRayLightMtl",
                     ["lightness_mode", "adv_exposure_mode"]),
            "renderman": ("PxrColorCorrect", "PxrConstant", []),
        }
        for renderer, (cc_node, material, modes) in expected_nodes.items():
            entry = by_renderer[renderer]
            self.assertEqual(entry["node"]["cc"], cc_node)
            self.assertEqual(entry["node"]["material"], material)
            self.assertEqual(entry["node"]["mode_priority"], modes)
            self.assertEqual([case["id"] for case in entry["cases"]],
                             ["bypass", "neutral", "sat_0p7_level_2"])
            self.assertEqual([case["role"] for case in entry["cases"]],
                             ["control", "control", "probe"])
            self.assertTrue(entry["cases"][0]["bypass"])
            self.assertIsNone(entry["cases"][0]["attrs"])
            self.assertIn("no CC node", entry["cases"][0]["note"])
            layout = entry["layout"]
            self.assertEqual(layout["resolution"]["width"], 256)
            self.assertEqual(layout["resolution"]["height"], 480)
            self.assertEqual(layout["patch_grid"]["patch_count"], 24)
            commands = entry["commands"]
            self.assertEqual(commands["render_batch"][1:2], ["-r"])
            self.assertEqual(commands["render_batch"][2], renderer)
            self.assertIn("cc_orthoShape", commands["render_batch"])
            self.assertIn("--metadata", commands["extract"])
            self.assertIn("--oiio", commands["extract"])
        self.assertIn("Render Sequence", " ".join(plan["instructions"]))
        self.assertIn("abortOnLicenseFail", " ".join(plan["instructions"]))

    def test_default_human_demonstrates_nodes_and_controls(self):
        proc = _run_cli([])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for text in ("DRY RUN (default)", "aiColorCorrect", "aiFlat",
                     "RedshiftColorCorrection", "RedshiftMaterial",
                     "VRayColorCorrection", "VRayLightMtl",
                     "PxrColorCorrect", "PxrConstant",
                     "sat_0p7_level_2", "bypass", "neutral",
                     "xsiMode, updatedMode", "lightness_mode, adv_exposure_mode",
                     "S=.7 L2", "Render Sequence"):
            self.assertIn(text, proc.stdout)
        self.assertIn("No Maya, renderer, OIIO", proc.stdout)

    def test_custom_cases_override_single_renderer(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cases.json"
            path.write_text(json.dumps([
                {"id": "bypass", "bypass": True},
                {"id": "probe", "attrs": {"saturation": 0.7, "exposure": 1.0}},
            ]), encoding="utf-8")
            proc = _run_cli(["--renderer", "arnold", "--cases", str(path),
                             "--json"], cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            plan = json.loads(proc.stdout)
            self.assertEqual(len(plan["renderers"][0]["cases"]), 2)
            multi = _run_cli(["--renderer", "all", "--cases", str(path)],
                             cwd=tmp)
            self.assertNotEqual(multi.returncode, 0)
            self.assertIn("single renderer", multi.stderr)

    def test_build_preflight_requires_explicit_tools_without_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "run"
            proc = _run_cli(["--build", "--renderer", "redshift",
                             "--out-dir", str(target)], cwd=tmp)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("--mayapy", proc.stderr)
            self.assertFalse(target.exists())
            proc = _run_cli(["--build", "--renderer", "redshift",
                             "--mayapy", str(Path(tmp) / "missing-mayapy"),
                             "--out-dir", str(target)], cwd=tmp)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("mayapy", proc.stderr)
            self.assertFalse(target.exists())


class CaseAndLayoutTests(unittest.TestCase):
    def test_bundled_cases_match_renderer_specs_and_mode_order(self):
        for renderer in specs.RENDERERS:
            spec = specs.RENDERER_SPECS[renderer]
            doc = specs.load_json_strict(specs.bundled_cases_path(renderer))
            cases = specs.validate_cases(doc, renderer=renderer)
            self.assertEqual(cases, specs.cases_for_renderer(renderer))
            self.assertEqual([case["id"] for case in cases],
                             ["bypass", "neutral", "sat_0p7_level_2"])
            self.assertTrue(cases[0].get("bypass"))
            self.assertNotIn("attrs", cases[0])
            neutral = cases[1]["attrs"]
            probe = cases[2]["attrs"]
            self.assertNotIn("bypass", cases[1])
            if renderer == "arnold":
                self.assertIn("saturation", neutral)
                self.assertIn("saturation", probe)
                self.assertIn("exposure", neutral)
                self.assertEqual(probe, {"saturation": 0.7, "exposure": 1.0})
                self.assertEqual(spec["mode_priority"], ())
            elif renderer == "redshift":
                self.assertIn("saturation", neutral)
                self.assertIn("saturation", probe)
                self.assertEqual(neutral["level"], 1.0)
                self.assertEqual(neutral["updatedMode"], True)
                self.assertEqual(probe["level"], 2.0)
                self.assertEqual(probe["saturation"], 0.7)
                reversed_attrs = dict(reversed(list(probe.items())))
                ordered_names = [name for name, _ in specs.ordered_attrs(
                    "redshift", reversed_attrs)]
                self.assertEqual(ordered_names[:2], ["xsiMode", "updatedMode"])
                self.assertEqual(set(ordered_names[2:]), set(
                    ["level", "gamma", "contrast", "saturation", "hue"]))
            elif renderer == "vray":
                self.assertIn("saturation", neutral)
                self.assertIn("saturation", probe)
                self.assertEqual(neutral["adv_brightness"], 1.0)
                self.assertEqual(neutral["saturation"], 0.0)
                self.assertEqual(probe["adv_brightness"], 2.0)
                self.assertEqual(probe["saturation"], -0.3)
                reversed_attrs = dict(reversed(list(probe.items())))
                ordered_names = [name for name, _ in specs.ordered_attrs(
                    "vray", reversed_attrs)]
                self.assertEqual(ordered_names[:2],
                                 ["lightness_mode", "adv_exposure_mode"])
                self.assertEqual(set(ordered_names[2:]),
                                 {"adv_brightness", "saturation"})
            else:
                self.assertEqual(neutral["hsv"], [0.0, 1.0, 1.0])
                self.assertEqual(neutral["gamma"], [1.0, 1.0, 1.0])
                self.assertEqual(neutral["contrast"], [0.0, 0.0, 0.0])
                self.assertEqual(neutral["inputMask"], 1.0)
                self.assertEqual(neutral["mixMask"], 1.0)
                self.assertEqual(probe, {"hsv": [0.0, 0.7, 1.0], "exposure": 1.0})
                self.assertEqual(spec["mode_priority"], ())
                reversed_attrs = dict(reversed(list(probe.items())))
                ordered_names = [name for name, _ in specs.ordered_attrs(
                    "renderman", reversed_attrs)]
                self.assertEqual(ordered_names, ["exposure", "hsv"])
            self.assertIn(spec["cc_node"], ("aiColorCorrect",
                                            "RedshiftColorCorrection",
                                            "VRayColorCorrection",
                                            "PxrColorCorrect"))

    def test_validate_cases_rejects_invalid_data(self):
        good = [{"id": "bypass", "bypass": True}]
        self.assertEqual(specs.validate_cases(good), good)
        invalid_docs = [
            [],
            [{"id": "a", "bypass": False}],
            [{"id": "a", "bypass": True, "attrs": {}}],
            [{"id": "a", "attrs": {"saturation": float("nan")}}],
            [{"id": "a", "attrs": {"saturation": float("inf")}}],
            [{"id": "a", "attrs": {"saturation": {"nested": 1}}}],
            [{"id": "a", "attrs": {"saturation": "bad\x00"}}],
            [{"id": "a", "attrs": {"saturation": [1.0]}}],
            [{"id": "a", "attrs": {"saturation": [1.0, 2.0, 3.0, 4.0, 5.0]}}],
            [{"id": "a", "attrs": {"saturation": [1.0, True, 3.0]}}],
            [{"id": "bad id", "bypass": True}],
            [{"id": "dup", "bypass": True}, {"id": "dup", "bypass": True}],
            [{"id": "a"}],
        ]
        for bad in invalid_docs:
            with self.assertRaises(specs.SpecError):
                specs.validate_cases(bad)

    def test_json_strict_rejects_nonfinite_constants(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            path.write_text('[{"id": "x", "attrs": {"a": NaN}}]', encoding="utf-8")
            with self.assertRaises(specs.SpecError):
                specs.load_json_strict(path)

    def test_layout_grid_crops_and_validation(self):
        meta = specs.load_json_strict(specs.bundled_texture_meta_path())
        cases = specs.cases_for_renderer("redshift")
        layout = specs.build_layout(
            "redshift", cases, specs.DEFAULT_TILE_WIDTH,
            specs.DEFAULT_TILE_HEIGHT, meta, tag="unit_test")
        self.assertEqual(layout["resolution"]["grid_cols"], 1)
        self.assertEqual(layout["resolution"]["grid_rows"], 3)
        self.assertEqual(layout["resolution"]["width"], 256)
        self.assertEqual(layout["resolution"]["height"], 480)
        validated = specs.validate_layout(layout)
        self.assertEqual(len(validated["tiles"]), 3)
        seen_crops = set()
        for tile in validated["tiles"]:
            rect = tile["pixel_rect"]
            self.assertGreaterEqual(rect["x"], 0)
            self.assertGreaterEqual(rect["y"], 0)
            self.assertLessEqual(rect["x"] + rect["width"], 256)
            self.assertLessEqual(rect["y"] + rect["height"], 480)
            for row in range(4):
                for col in range(6):
                    x, y, w, h = specs.colorchecker_crop(
                        rect, row, col, 6, 4, 0.4)
                    self.assertGreater(w, 0)
                    self.assertGreater(h, 0)
                    self.assertGreaterEqual(x, rect["x"])
                    self.assertGreaterEqual(y, rect["y"])
                    self.assertLessEqual(x + w, rect["x"] + rect["width"])
                    self.assertLessEqual(y + h, rect["y"] + rect["height"])
                    key = (tile["case_id"], row, col)
                    self.assertNotIn(key, seen_crops)
                    seen_crops.add(key)
        self.assertEqual(len(seen_crops), 72)
        self.assertEqual(specs.choose_grid(3, 256, 160), (1, 3))
        self.assertEqual(specs.choose_grid(2, 256, 160), (1, 2))

    def test_validate_layout_rejects_invalid_metadata(self):
        meta = specs.load_json_strict(specs.bundled_texture_meta_path())
        layout = specs.build_layout(
            "vray", specs.cases_for_renderer("vray"), 64, 40, meta)

        def check_mutation(mutator):
            candidate = json.loads(json.dumps(layout))
            mutator(candidate)
            with self.assertRaises(specs.SpecError):
                specs.validate_layout(candidate)

        check_mutation(lambda doc: doc.update(schema="wrong"))
        check_mutation(lambda doc: doc.update(renderer="unknown"))
        check_mutation(lambda doc: doc["resolution"].update(width="64"))
        check_mutation(lambda doc: doc["patch_grid"].update(cols=5))
        check_mutation(lambda doc: doc["patch_grid"].update(patch_count=23))
        check_mutation(lambda doc: doc["patch_grid"].update(center_fraction=0.0))
        check_mutation(lambda doc: doc["tiles"][0]["pixel_rect"].update(x=-1))
        check_mutation(lambda doc: doc["tiles"][0]["pixel_rect"].update(
            width=10000))
        check_mutation(lambda doc: doc["tiles"][1].update(
            case_id=doc["tiles"][0]["case_id"]))
        check_mutation(lambda doc: doc["tiles"][1]["attrs"].update(
            saturation=float("nan")))
        check_mutation(lambda doc: doc.update(tiles=[]))

    def test_texture_meta_validation(self):
        meta = specs.load_json_strict(specs.bundled_texture_meta_path())
        clean = specs.validate_texture_meta(meta, require_colors=True)
        self.assertEqual(len(clean["colors"]), 24)
        with self.assertRaises(specs.SpecError):
            specs.validate_texture_meta(dict(meta, cols=5, rows=4),
                                        require_colors=True)
        with self.assertRaises(specs.SpecError):
            specs.validate_texture_meta(dict(meta, color_space="linear"))
        bad_colors = json.loads(json.dumps(meta))
        bad_colors["colors"][0][0] = float("nan")
        with self.assertRaises(specs.SpecError):
            specs.validate_texture_meta(bad_colors, require_colors=True)

    def test_output_path_safety(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = specs.ensure_allowed_output_path(Path(tmp) / "run" / "x.json")
            self.assertEqual(str(outside), str((Path(tmp) / "run" / "x.json").resolve()))
        allowed = specs.ensure_allowed_output_path(ROOT / "outputs" / "render" / "x")
        self.assertIn("outputs", str(allowed))
        for bad in (ROOT / "docs" / "x.json", ROOT / "cc_lab" / "x.py",
                    ROOT / "data" / "render" / "x.json", ROOT):
            with self.assertRaises(specs.SpecError):
                specs.ensure_allowed_output_path(bad)


class ExrAndExtractTests(unittest.TestCase):
    def setUp(self):
        self.meta_doc = specs.load_json_strict(specs.bundled_texture_meta_path())
        self.meta = specs.validate_texture_meta(self.meta_doc, require_colors=True)

    def test_exr_roundtrip_and_validation(self):
        rows = [
            [0.1, 0.2, 0.3, 0.4, 0.5, 0.6],
            [0.7, 0.8, 0.9, 1.0, 1.1, 1.2],
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tiny.exr"
            exr_io.write_rgb_exr(path, 2, 2, rows)
            raw = path.read_bytes()
            self.assertTrue(raw.startswith(exr_io.EXR_MAGIC))
            width, height, values = exr_io.read_rgb_exr(path)
            self.assertEqual((width, height), (2, 2))
            for expected, actual in zip(
                    [v for row in rows for v in row], values):
                self.assertAlmostEqual(expected, actual, places=6)
            bad = Path(tmp) / "bad.exr"
            bad.write_bytes(b"not an exr")
            with self.assertRaises(exr_io.ExrError):
                exr_io.read_rgb_exr(bad)
            with self.assertRaises(exr_io.ExrError):
                exr_io.write_rgb_exr(Path(tmp) / "short.exr", 2, 2, rows[:1])
            with self.assertRaises(exr_io.ExrError):
                exr_io.write_rgb_exr(
                    Path(tmp) / "nan.exr", 1, 1, [[float("nan"), 0.0, 0.0]])
            compressed = bytearray(raw)
            marker = b"compression\x00compression\x00"
            pos = compressed.find(marker)
            self.assertGreaterEqual(pos, 0)
            payload = pos + len(marker) + 4
            self.assertEqual(compressed[payload], 0)
            compressed[payload] = 1
            comp_path = Path(tmp) / "compressed.exr"
            comp_path.write_bytes(bytes(compressed))
            with self.assertRaises(exr_io.ExrError) as ctx:
                exr_io.read_rgb_exr(comp_path)
            self.assertIn("oiio", str(ctx.exception).lower())

    def test_synthetic_texture_deterministic_and_colors_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            path1 = Path(tmp) / "tex1.exr"
            path2 = Path(tmp) / "tex2.exr"
            exr_io.write_synthetic_texture(path1, self.meta, patch_px=4)
            exr_io.write_synthetic_texture(path2, self.meta, patch_px=4)
            self.assertEqual(path1.read_bytes(), path2.read_bytes())
            width, height, values = exr_io.read_rgb_exr(path1)
            self.assertEqual((width, height), (24, 16))
            colors = self.meta["colors"]
            for row in range(4):
                for col in range(6):
                    cx = col * 4 + 1
                    cy = row * 4 + 1
                    base = 3 * (cy * width + cx)
                    expected = colors[row * 6 + col]
                    for channel in range(3):
                        self.assertAlmostEqual(
                            expected[channel], values[base + channel], places=6)

    def test_extract_end_to_end_without_oiio(self):
        layout = specs.build_layout(
            "redshift", specs.cases_for_renderer("redshift"),
            specs.DEFAULT_TILE_WIDTH, specs.DEFAULT_TILE_HEIGHT,
            self.meta, tag="extract_test")
        colors = self.meta["colors"]
        with tempfile.TemporaryDirectory() as tmp:
            atlas = Path(tmp) / "atlas.exr"
            _write_solid_atlas(atlas, layout, colors)
            cells = extract_mod.extract_patches(atlas, layout)
            self.assertEqual(cells["schema"], specs.CELLS_SCHEMA)
            self.assertEqual(cells["exr_shape"], [480, 256, 3])
            self.assertEqual(cells["case_ids"],
                             ["bypass", "neutral", "sat_0p7_level_2"])
            self.assertEqual(cells["patch_count_per_case"], 24)
            self.assertEqual(len(cells["patch_ids"]), 24)
            self.assertEqual(len(cells["cells"]), 72)
            self.assertTrue(cells["all_finite"])
            self.assertEqual(cells["max_std"], 0.0)
            first = cells["results"]["bypass"]["patch_r0_c0"]
            for channel in range(3):
                self.assertAlmostEqual(
                    first["mean_rgb"][channel], colors[0][channel], places=6)
            self.assertEqual(first["input_rgb"], None)
            self.assertEqual(first["row"], 0)
            self.assertEqual(first["col"], 0)
            self.assertEqual(first["nan_count"], 0)
            self.assertEqual(first["inf_count"], 0)
            self.assertGreater(first["pixel_count"], 0)
            # stdlib extractor CLI prints JSON and writes nothing by default.
            meta_path = Path(tmp) / "layout.json"
            meta_path.write_text(json.dumps(layout), encoding="utf-8")
            import subprocess
            env = os.environ.copy()
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["PYTHONPATH"] = str(ROOT)
            no_tools = os.path.join(
                tempfile.gettempdir(), "cc_lab_offline_no_program_files")
            env["ProgramW6432"] = no_tools
            env["ProgramFiles"] = no_tools
            cli = subprocess.run(
                [sys.executable, "-B", "-m", "cc_lab.render.extract",
                 "--exr", str(atlas), "--metadata", str(meta_path)],
                cwd=str(tmp), env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(cli.returncode, 0, cli.stderr)
            parsed = json.loads(cli.stdout)
            self.assertEqual(len(parsed["cells"]), 72)
            self.assertEqual(set(Path(tmp).iterdir()), {atlas, meta_path})
            out_path = Path(tmp) / "cells.json"
            capture = io.StringIO()
            with mock.patch.dict(os.environ, {
                    "ProgramW6432": no_tools, "ProgramFiles": no_tools}):
                with contextlib.redirect_stdout(capture), contextlib.redirect_stderr(capture):
                    code = extract_mod.main([
                        "--exr", str(atlas), "--metadata", str(meta_path),
                        "--output", str(out_path)])
                self.assertEqual(code, 0, capture.getvalue())
                self.assertTrue(out_path.is_file())
                self.assertEqual(
                    len(json.loads(out_path.read_text(encoding="utf-8"))["cells"]), 72)
                # Existing output must not be overwritten.
                capture = io.StringIO()
                with contextlib.redirect_stdout(capture), contextlib.redirect_stderr(capture):
                    code = extract_mod.main([
                        "--exr", str(atlas), "--metadata", str(meta_path),
                        "--output", str(out_path)])
                self.assertNotEqual(code, 0)
                self.assertIn("File exists", capture.getvalue())

    def test_extract_rejects_nonfinite_mismatch_and_invalid_metadata(self):
        layout = specs.build_layout(
            "arnold", specs.cases_for_renderer("arnold"), 64, 40, self.meta)
        colors = self.meta["colors"]
        with tempfile.TemporaryDirectory() as tmp:
            atlas = Path(tmp) / "atlas.exr"
            _write_solid_atlas(atlas, layout, colors)
            # Overwrite first scanline pixel with NaN (B channel first in file).
            raw = bytearray(atlas.read_bytes())
            height = layout["resolution"]["height"]
            width = layout["resolution"]["width"]
            row_bytes = width * 3 * 4
            block_bytes = 8 + row_bytes
            data_start = len(raw) - height * block_bytes
            first_payload = data_start + 8
            raw[first_payload:first_payload + 4] = struct.pack("<f", float("nan"))
            nan_atlas = Path(tmp) / "nan_atlas.exr"
            nan_atlas.write_bytes(bytes(raw))
            with self.assertRaises(extract_mod.ExtractError) as ctx:
                extract_mod.extract_patches(nan_atlas, layout)
            self.assertIn("non-finite", str(ctx.exception))

            wrong_layout = json.loads(json.dumps(layout))
            wrong_layout["resolution"]["width"] += 1
            with self.assertRaises(extract_mod.ExtractError):
                extract_mod.extract_patches(atlas, wrong_layout)
            with self.assertRaises(extract_mod.ExtractError):
                extract_mod.extract_patches(Path(tmp) / "missing.exr", layout)
            with self.assertRaises(extract_mod.ExtractError):
                extract_mod.load_exr_oiio(
                    Path(tmp) / "missing-oiio", atlas,
                    width, height)
            with self.assertRaises((extract_mod.SpecError, extract_mod.ExtractError)):
                extract_mod.extract_patches(atlas, dict(layout, schema="wrong"))
            with self.assertRaises(extract_mod.SpecError):
                extract_mod.extract_patches(atlas, {
                    "schema": specs.LAYOUT_SCHEMA,
                    "renderer": "arnold",
                    "resolution": {"width": 1, "height": 1},
                    "patch_grid": {"cols": 5, "rows": 4,
                                   "center_fraction": 0.4},
                    "tiles": [{"case_id": "a", "bypass": True,
                               "pixel_rect": {"x": 0, "y": 0,
                                              "width": 1, "height": 1}}],
                })
            self.assertLess(extract_mod.MAX_OIIO_PFM_PAYLOAD, 64 * 1024 * 1024)

    def test_extract_cli_output_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta_path = Path(tmp) / "meta.json"
            bad_exr = Path(tmp) / "bad.exr"
            bad_exr.write_bytes(b"bad")
            meta_path.write_text("{}", encoding="utf-8")
            capture = io.StringIO()
            no_tools = os.path.join(
                tempfile.gettempdir(), "cc_lab_offline_no_program_files")
            with mock.patch.dict(os.environ, {
                    "ProgramW6432": no_tools, "ProgramFiles": no_tools}):
                with contextlib.redirect_stdout(capture), contextlib.redirect_stderr(capture):
                    code = extract_mod.main([
                        "--exr", str(bad_exr), "--metadata", str(meta_path),
                        "--output", str(Path(tmp) / "out.json")])
            self.assertNotEqual(code, 0)
            self.assertIn("schema", capture.getvalue())
            self.assertFalse((Path(tmp) / "out.json").exists())


class MayaBuildOfflineTests(unittest.TestCase):
    def test_maya_build_imports_without_maya_and_uses_shading_node(self):
        self.assertNotIn("maya", sys.modules)
        source = Path(maya_build.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import maya.cmds as cmds\n", source[:2000])
        self.assertIn("cmds.shadingNode(", source)
        adapter_dir = Path(maya_build.__file__).with_name("adapters")
        adapter_source = "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted(adapter_dir.glob("*.py")))
        self.assertEqual({spec["cc_node"] for spec in specs.RENDERER_SPECS.values()},
                         {"aiColorCorrect", "RedshiftColorCorrection",
                          "VRayColorCorrection", "PxrColorCorrect"})
        self.assertEqual({spec["material_node"] for spec in specs.RENDERER_SPECS.values()},
                         {"aiFlat", "RedshiftMaterial", "VRayLightMtl",
                          "PxrConstant"})
        for node in ("file", "place2dTexture"):
            self.assertIn(node, source)
        # Renderer-specific node type names live in config JSON, not in generic builder/adapter code.
        for renderer, spec in specs.RENDERER_SPECS.items():
            config_text = (ROOT / "config" / "renderers" /
                           ("%s.json" % renderer)).read_text(encoding="utf-8")
            self.assertIn(spec["cc_node"], config_text)
            self.assertIn(spec["material_node"], config_text)
            self.assertNotIn('"%s"' % spec["cc_node"], source)
            self.assertNotIn('"%s"' % spec["material_node"], source)
            self.assertNotIn('"%s"' % spec["cc_node"], adapter_source)
            self.assertNotIn('"%s"' % spec["material_node"], adapter_source)
        combined = source + "\n" + adapter_source
        for spec in specs.RENDERER_SPECS.values():
            self.assertNotIn('cmds.createNode("%s' % spec["cc_node"], combined)
            self.assertNotIn('cmds.createNode("%s' % spec["material_node"], combined)
        self.assertIn("abortOnLicenseFail", adapter_source)
        self.assertIn("abortOnLicenseFail", adapter_source)
        self.assertIn("ignoreImagers", adapter_source)
        self.assertIn("cmds.colorManagementPrefs", source)
        self.assertIn("ACEScg", source)

    def test_values_match_and_readback_normalization(self):
        self.assertTrue(maya_build.values_match(True, 1))
        self.assertTrue(maya_build.values_match(False, 0))
        self.assertFalse(maya_build.values_match(True, 0))
        self.assertTrue(maya_build.values_match(0.7, 0.7000001))
        self.assertTrue(maya_build.values_match([1.0, 0.0, 0.0], [1, 0, 0]))
        self.assertFalse(maya_build.values_match([1.0, 0.0], [1.0]))
        self.assertEqual(
            maya_build.normalize_readback([[(1.0, 1.0, 1.0)]]),
            [1.0, 1.0, 1.0])
        self.assertEqual(maya_build.normalize_readback([0.7]), 0.7)

    def test_validate_project_isolated_profile_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run"
            profile = run_dir / "profile"
            (profile / "2024").mkdir(parents=True)
            texture = Path(tmp) / "synthetic.exr"
            texture.write_bytes(b"placeholder read-only input")
            cases_path = specs.bundled_cases_path("redshift")
            meta_path = specs.bundled_texture_meta_path()
            ns = argparse.Namespace(
                renderer="redshift", cases=str(cases_path),
                texture=str(texture), texture_meta=str(meta_path),
                out_dir=str(run_dir), tile_width=64, tile_height=40,
                tag=None, plugin_path=None)
            old_app = os.environ.get("MAYA_APP_DIR")
            try:
                os.environ["MAYA_APP_DIR"] = str(profile)
                project = maya_build.validate_project(ns)
                self.assertEqual(project["renderer"], "redshift")
                self.assertEqual(len(project["layout"]["tiles"]), 3)
                self.assertEqual(project["layout"]["resolution"]["width"], 64)
                self.assertEqual(project["layout"]["resolution"]["height"], 120)
                self.assertFalse(project["layout_path"].exists())
                # Existing output target must be refused, not overwritten.
                project["scene_path"].write_text("existing", encoding="utf-8")
                with self.assertRaises(maya_build.BuildError):
                    maya_build.validate_project(ns)
                project["scene_path"].unlink()
                # Profile outside out-dir must be refused.
                os.environ["MAYA_APP_DIR"] = str(Path(tmp))
                with self.assertRaises(maya_build.BuildError):
                    maya_build.validate_project(ns)
                os.environ.pop("MAYA_APP_DIR", None)
                with self.assertRaises(maya_build.BuildError):
                    maya_build.validate_project(ns)
            finally:
                if old_app is None:
                    os.environ.pop("MAYA_APP_DIR", None)
                else:
                    os.environ["MAYA_APP_DIR"] = old_app
            # Unsafe output directory inside the source tree must be refused.
            ns.out_dir = str(ROOT / "docs" / "should-not-write")
            ns.texture = str(texture)
            with self.assertRaises((specs.SpecError, maya_build.BuildError)):
                maya_build.validate_project(ns)

    def test_json_dump_rejects_nan(self):
        with self.assertRaises(ValueError):
            _json_dump({"value": float("nan")})


if __name__ == "__main__":
    unittest.main()
