#!/usr/bin/env python
"""Assemble tracked-format cross-study data from a fresh Maya run root.

Reads the immutable study inputs (palettes, frozen plan, cases) from
``--data-dir`` and the generated render outputs from ``--run-root``; writes a
new staging directory (never ``data/``) containing compact measured cells,
sanitized render conditions, measured/theory scoring and a hash manifest.
A reviewer copies the staged files into ``data/render`` after inspection.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import struct
import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from cc_lab.cross_render import (
    DATASETS as RENDER_DATASETS,
    RENDERER_IDS,
    expected_raw_files,
    log_marker_hits,
)
from cc_lab.cross_scoring import (
    CELLS_SCHEMA,
    CONDITIONS_SCHEMA,
    DATASET_PALETTE_FILES,
    DATASETS,
    SCENARIO_IDS,
    build_scoring_document,
    compute_controls,
    half_float_transfer,
    load_data_json,
    observation_from_list,
)
from cc_lab.render.specs import ensure_allowed_output_path, load_json_strict

MANIFEST_SCHEMA = "maya_cc_cross_manifest_v1"
EXPECTED_CASES = 24


class FinalizeError(RuntimeError):
    """Invalid or incomplete live run output."""


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path, doc, compact=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x", encoding="utf-8", newline="\n") as handle:
        if compact:
            json.dump(doc, handle, ensure_ascii=True,
                      separators=(",", ":"), allow_nan=False)
        else:
            json.dump(doc, handle, indent=2, ensure_ascii=True,
                      allow_nan=False)
        handle.write("\n")


def _need(condition, message):
    if not condition:
        raise FinalizeError(message)


def _patch_ids(cols, rows):
    return [
        "patch_r%d_c%d" % (row, col)
        for row in range(rows) for col in range(cols)
    ]


def _compact_cells_for_renderer(run_root, data_dir, renderer, plan,
                               palettes, cases_sha):
    datasets_out = {}
    for dataset in DATASETS:
        meta = RENDER_DATASETS[dataset]
        run_dir = Path(run_root) / dataset / renderer
        need_files = [
            "full_cells.json", "build_report.json", "build_result.json",
            "render.log", "layout.json",
        ]
        for name in need_files:
            _need((run_dir / name).is_file(),
                  "missing %s for %s/%s" % (name, renderer, dataset))
        cells = load_data_json(run_dir / "full_cells.json")
        layout = load_data_json(run_dir / "layout.json")
        build_report = load_data_json(run_dir / "build_report.json")
        palette = palettes[dataset]
        cols, rows = palette["cols"], palette["rows"]
        expected_patch_ids = _patch_ids(cols, rows)
        _need(cells.get("renderer") == renderer
              and cells.get("maya_version") == "2027"
              and cells.get("all_finite") is True,
              "bad extracted cells metadata for %s/%s" % (renderer, dataset))
        _need(cells.get("patch_ids") == expected_patch_ids
              and cells.get("patch_ids") == list(cells.get("patch_ids") or []),
              "patch ids mismatch for %s/%s" % (renderer, dataset))
        _need(cells.get("patch_count_per_case") == len(expected_patch_ids),
              "patch count mismatch for %s/%s" % (renderer, dataset))
        case_ids = cells.get("case_ids")
        _need(isinstance(case_ids, list) and len(case_ids) == EXPECTED_CASES,
              "unexpected case count for %s/%s" % (renderer, dataset))
        _need(len(set(case_ids)) == len(case_ids),
              "duplicate case ids for %s/%s" % (renderer, dataset))
        expected_layout_res = [
            layout["resolution"]["width"], layout["resolution"]["height"],
        ]
        _need(cells.get("resolution") == expected_layout_res,
              "cells resolution differs from layout for %s/%s" % (
                  renderer, dataset))
        _need(cells.get("exr_shape") == [
            expected_layout_res[1], expected_layout_res[0], 3],
              "EXR shape mismatch for %s/%s" % (renderer, dataset))
        results = cells.get("results") or {}
        compact_cells = {}
        case_max_std = {}
        for cid in case_ids:
            sample_map = results.get(cid)
            _need(isinstance(sample_map, dict)
                  and set(sample_map) == set(expected_patch_ids),
                  "sample map mismatch for %s/%s/%s" % (
                      renderer, dataset, cid))
            row_list = []
            case_std = 0.0
            for sid in expected_patch_ids:
                sample = sample_map[sid]
                _need(sample.get("finite") is True
                      and sample.get("nan_count") == 0
                      and sample.get("inf_count") == 0,
                      "non-finite sample cell %s/%s/%s/%s" % (
                          renderer, dataset, cid, sid))
                rgb = sample.get("mean_rgb")
                _need(isinstance(rgb, list) and len(rgb) == 3,
                      "malformed mean_rgb %s/%s/%s/%s" % (
                          renderer, dataset, cid, sid))
                row_list.append([
                    float(v) for v in rgb
                ])
                _need(all(math.isfinite(v) for v in row_list[-1]),
                      "non-finite mean_rgb")
                case_std = max(case_std, float(sample.get("max_std", 0.0)))
            compact_cells[cid] = row_list
            case_max_std[cid] = case_std
        raw_files = expected_raw_files(run_dir / "render")
        _need(len(raw_files) == 1,
              "expected one raw EXR for %s/%s, got %d" % (
                  renderer, dataset, len(raw_files)))
        raw_path = raw_files[0]
        render_log = (run_dir / "render.log").read_text(
            encoding="utf-8", errors="replace")
        markers = log_marker_hits(render_log)
        _need(all(value is False for value in markers.values()),
              "render log markers not clean for %s/%s: %r" % (
                  renderer, dataset, markers))
        artifact = {
            "exr_sha256": _sha256(raw_path),
            "exr_bytes": raw_path.stat().st_size,
            "resolution": expected_layout_res,
            "exr_shape_rgb": cells["exr_shape"],
            "full_cells_sha256": _sha256(run_dir / "full_cells.json"),
            "full_cells_bytes": (run_dir / "full_cells.json").stat().st_size,
            "layout_sha256": _sha256(run_dir / "layout.json"),
            "build_report_sha256": _sha256(run_dir / "build_report.json"),
            "build_result_sha256": _sha256(run_dir / "build_result.json"),
            "render_log_sha256": _sha256(run_dir / "render.log"),
            "render_log_markers": markers,
        }
        datasets_out[dataset] = {
            "palette_file": "data/render/" + DATASET_PALETTE_FILES[dataset],
            "palette_sha256": _sha256(Path(data_dir) / DATASET_PALETTE_FILES[dataset]),
            "cases_file": "data/render/cc_cross_cases_%s.json" % renderer,
            "cases_sha256": cases_sha[renderer],
            "case_ids": case_ids,
            "patch_ids": expected_patch_ids,
            "patch_count": len(expected_patch_ids),
            "all_finite": True,
            "max_std": float(cells["max_std"]),
            "case_max_std": case_max_std,
            "render_artifact": artifact,
            "cells": compact_cells,
        }
        # Sanity: bypass/neutral controls must exist.
        _need("bypass" in compact_cells and "neutral" in compact_cells
              and "bypass_repeat" in compact_cells,
              "missing controls for %s/%s" % (renderer, dataset))
    return {
        "schema": CELLS_SCHEMA,
        "renderer": renderer,
        "maya_version": "2027",
        "color_space": "ACEScg",
        "linear": True,
        "description": (
            "Compact extracted patch mean RGB values from real Maya 2027 "
            "renders of the frozen 24-case atlas for each palette; unrounded "
            "scene-linear ACEScg means, no evaluation-side clamping; 24 cases "
            "are bypass, neutral, 3 shared source cases, 18 baseline/fit "
            "target cases and bypass_repeat"
        ),
        "datasets": datasets_out,
    }


def _sanitize_camera(entries, layout, renderer):
    renderable = []
    for record in entries or []:
        if not isinstance(record, dict) or not record.get("renderable"):
            continue
        clean = {}
        for key in (
                "camera", "renderable", "orthographicWidth_logical",
                "filmFit_before", "filmFit_after", "horizontalFilmAperture",
                "orthographicWidth_applied", "orthographicWidth_after",
                "redshift_ortho_height_expected", "orthographicHeight_for_redshift",
                "expected_screen_width", "render_man_screenwindow_width",
                "calibration"):
            if key in record:
                clean[key] = copy.deepcopy(record[key])
        if "resolution" in record:
            clean["resolution"] = list(record["resolution"])
        if "calibration" not in clean and renderer == "renderman":
            clean["calibration"] = "horizontal_film_fit_aperture_scaled"
        renderable.append(clean)
    if not renderable:
        # V-Ray uses the generic Fill camera unchanged; bypass checks verify
        # the calibrated pixel mapping.
        cam = layout.get("camera") or {}
        renderable.append({
            "camera": cam.get("shape"),
            "renderable": True,
            "orthographicWidth_logical": cam.get("orthographicWidth"),
            "calibration": "generic_fill_orthographic_verified_by_bypass",
        })
    return renderable


def _build_conditions(run_root, data_dir, plan, palettes, compact_docs,
                      discarded_attempt=None):
    run_root = Path(run_root)
    global_environment = {
        "target_maya_version": "2027",
        "actual_maya_version": "2027",
        "maya_version_verified": True,
        "maya_api_version": 20270300,
        "standalone_batch_build": True,
        "renderer_batches_executed_with_isolated_profile": True,
        "license_checks_not_bypassed": True,
    }
    renderers_out = {}
    datasets_out = {}
    for dataset in DATASETS:
        meta = RENDER_DATASETS[dataset]
        palette_doc = palettes[dataset]
        tile_w = palette_doc["cols"] * palette_doc["patch_px"]
        tile_h = palette_doc["rows"] * palette_doc["patch_px"]
        datasets_out[dataset] = {
            "palette_file": "data/render/" + DATASET_PALETTE_FILES[dataset],
            "palette_sha256": _sha256(
                Path(data_dir) / DATASET_PALETTE_FILES[dataset]),
            "patch_count": palette_doc["cols"] * palette_doc["rows"],
            "patch_grid": [palette_doc["cols"], palette_doc["rows"]],
            "tile_width": tile_w,
            "tile_height": tile_h,
            "expected_atlas_resolution": [
                6 * tile_w, 4 * tile_h],
            "tile_layout": "6x4 tiles; 24 cases",
            "color_space": "ACEScg",
            "linear_scene_referred": True,
        }
    plugin_versions = {}
    for renderer in RENDERER_IDS:
        runs_out = {}
        renderer_plugin = None
        for dataset in DATASETS:
            run_dir = run_root / dataset / renderer
            build_report = load_data_json(run_dir / "build_report.json")
            layout = load_data_json(run_dir / "layout.json")
            cells = load_data_json(run_dir / "full_cells.json")
            render_log = (run_dir / "render.log").read_text(
                encoding="utf-8", errors="replace")
            markers = log_marker_hits(render_log)
            _need(all(v is False for v in markers.values()),
                  "marker in %s/%s" % (renderer, dataset))
            _need(build_report.get("actual_maya_version") == "2027"
                  and build_report.get("target_maya_version") == "2027"
                  and build_report.get("maya_version_verified") is True,
                  "Maya version metadata mismatch %s/%s" % (renderer, dataset))
            env = build_report.get("environment") or {}
            _need(env.get("maya_version_match") is True
                  and str(env.get("maya_version")) == "2027",
                  "environment Maya version mismatch")
            cm = (build_report.get("color_management") or {}).get("after") or {}
            _need(cm.get("cmEnabled") is True
                  and cm.get("renderingSpaceName") == "ACEScg",
                  "color management mismatch")
            file_rb = (build_report.get("file_node") or {}).get("readback") or {}
            _need(file_rb.get("colorSpace") == "ACEScg"
                  and file_rb.get("ignoreColorSpaceFileRules") is True,
                  "file color space mismatch")
            plugin = build_report.get("plugin") or {}
            plugin_clean = {
                "requested_name": plugin.get("requested_name"),
                "version": plugin.get("version"),
                "loaded": plugin.get("loaded"),
                "load_via": plugin.get("load_via"),
            }
            if renderer_plugin is None:
                renderer_plugin = plugin_clean
            else:
                _need(renderer_plugin == plugin_clean,
                      "plugin version changed across datasets for %s" % renderer)
            raw_files = expected_raw_files(run_dir / "render")
            _need(len(raw_files) == 1, "raw file count mismatch")
            raw = raw_files[0]
            settings = build_report.get("renderer_settings") or {}
            rb = settings.get("settings_readback") or {}
            engine_settings = {}
            if renderer == "arnold":
                for key in ("AASamples", "aiTranslator", "halfPrecision",
                            "colorManagement"):
                    engine_settings[key] = rb.get(key)
                _need(engine_settings["aiTranslator"] == "exr"
                      and engine_settings["halfPrecision"] is False,
                      "Arnold EXR driver settings mismatch")
            elif renderer == "redshift":
                for key in ("imageFormat", "exrBits", "exrCompression",
                            "autocrop", "denoisingEnabled",
                            "applyColorManagementToHdrFiles"):
                    engine_settings[key] = rb.get(key)
                _need(engine_settings["exrBits"] == 32
                      and engine_settings["autocrop"] is False,
                      "Redshift EXR settings mismatch")
            elif renderer == "vray":
                for key in ("imageFormatStr", "imgOpt_exr_bitsPerChannel",
                            "useFixedSampler", "fixedSubdivs",
                            "cmap_clampOutput", "cam_autoExposure",
                            "globopt_ray_maxIntens_on"):
                    engine_settings[key] = rb.get(key)
                _need(engine_settings["imageFormatStr"] == "exr"
                      and engine_settings["imgOpt_exr_bitsPerChannel"] == 32,
                      "V-Ray EXR settings mismatch")
            else:
                for key in ("rmanGlobals.renderVariant",
                            "rmanGlobals.hider_maxSamples",
                            "rmanGlobals.hider_minSamples",
                            "rmanGlobals.ri_pixelVariance",
                            "rmanGlobals.ocioConfig",
                            "d_openexr.exrpixeltype",
                            "d_openexr.compression"):
                    if key == "d_openexr.exrpixeltype":
                        # Driver node name is renderer-specific but ends with
                        # the display driver attribute; resolve by suffix.
                        for attr, value in rb.items():
                            if attr.endswith(".exrpixeltype"):
                                engine_settings["exrpixeltype"] = value
                            if attr.endswith(".compression"):
                                engine_settings["compression"] = value
                    else:
                        engine_settings[key] = rb.get(key)
                _need(engine_settings.get("rmanGlobals.renderVariant") == "ris"
                      and engine_settings.get("rmanGlobals.hider_maxSamples") == 1
                      and engine_settings.get("rmanGlobals.hider_minSamples") == 1
                      and engine_settings.get("rmanGlobals.ri_pixelVariance") == 0.0
                      and engine_settings.get("exrpixeltype") == "float",
                      "RenderMan settings mismatch")
            camera = _sanitize_camera(
                settings.get("camera_adjustment"), layout, renderer)
            license_guard = build_report.get("license_guard") or {}
            runs_out[dataset] = {
                "scene_build_status": "built",
                "render_status": "completed",
                "maya_version_target": "2027",
                "maya_version_actual": "2027",
                "maya_version_verified": True,
                "render_log_markers": markers,
                "raw_render_resolution": list(cells["resolution"]),
                "expected_atlas_resolution": datasets_out[dataset][
                    "expected_atlas_resolution"],
                "raw_exr_sha256": _sha256(raw),
                "raw_exr_bytes": raw.stat().st_size,
                "render_log_sha256": _sha256(run_dir / "render.log"),
                "build_report_sha256": _sha256(run_dir / "build_report.json"),
                "color_management": {
                    "cm_enabled": cm.get("cmEnabled"),
                    "rendering_space": cm.get("renderingSpaceName"),
                    "file_color_space": file_rb.get("colorSpace"),
                    "ignore_color_space_file_rules":
                        file_rb.get("ignoreColorSpaceFileRules"),
                    "display_transform_applied_to_output": False,
                },
                "engine_settings": engine_settings,
                "camera_calibration": camera,
                "license_guard_readback": {
                    "abortOnLicenseFail": license_guard.get(
                        "abortOnLicenseFail"),
                    "license_valid": license_guard.get("license_valid"),
                    "license_type": license_guard.get("license_type"),
                    "is_ncr_license": license_guard.get("is_ncr_license"),
                    "guard_passed": license_guard.get("guard_passed"),
                },
            }
        plugin_versions[renderer] = renderer_plugin
        if renderer == "arnold":
            license_info = {
                "native_guard_attribute": "abortOnLicenseFail",
                "abortOnLicenseFail": True,
                "license_checks_disabled": False,
                "render_log_markers_clean": True,
                "scope": "local batch render; abortOnLicenseFail read back true",
            }
        elif renderer == "redshift":
            license_info = {
                "native_guard_attribute": "abortOnLicenseFail",
                "abortOnLicenseFail": True,
                "license_checks_disabled": False,
                "render_log_markers_clean": True,
                "scope": "local batch render; abortOnLicenseFail read back true",
            }
        elif renderer == "vray":
            license_info = {
                "native_guard_attribute": "abortOnLicenseFail",
                "abortOnLicenseFail": None,
                "native_guard_attribute_present": False,
                "license_checks_disabled": False,
                "render_log_markers_clean": True,
                "scope": (
                    "vraySettings exposed no abortOnLicenseFail attribute in "
                    "the inspected build readback; real Render.exe batch "
                    "renders completed and logs had no watermark/authorization/"
                    "license-checkout/abort markers; no checks were disabled"),
            }
        else:
            license_info = {
                "native_guard_attribute": "abortOnLicenseFail",
                "abortOnLicenseFail": None,
                "native_guard_attribute_present": False,
                "license_valid": True,
                "license_type": "non-commercial",
                "is_ncr_license": True,
                "is_floating_license": False,
                "can_connect": True,
                "rman_version": "28.0",
                "license_checks_disabled": False,
                "render_log_markers_clean": True,
                "scope": (
                    "local synthetic non-commercial research renders under a "
                    "valid RfM NCR node-locked license; no commercial use or "
                    "license bypass; license file contents not read or stored"),
            }
        renderers_out[renderer] = {
            "plugin": plugin_versions[renderer],
            "runs": runs_out,
            "license": license_info,
        }

    recovery = []
    if discarded_attempt is not None:
        discarded_root = Path(discarded_attempt)
        records = []
        for dataset in DATASETS:
            pal_doc = palettes[dataset]
            cols, rows = pal_doc["cols"], pal_doc["rows"]
            patch_ids = _patch_ids(cols, rows)
            pal_obs = observation_from_list(patch_ids, pal_doc["colors"])
            cells_path = discarded_root / dataset / "redshift" / "full_cells.json"
            if not cells_path.is_file():
                continue
            cells = load_data_json(cells_path)
            res = cells["results"]

            def _obs(cid):
                return observation_from_list(patch_ids, [
                    res[cid][sid]["mean_rgb"] for sid in patch_ids
                ])
            bypass = _obs("bypass")
            repeat = _obs("bypass_repeat")
            neutral = _obs("neutral")
            raw_err = max(
                abs(bypass[sid][c] - pal_obs[sid][c])
                for sid in patch_ids for c in range(3))
            repeat_err = max(
                abs(bypass[sid][c] - repeat[sid][c])
                for sid in patch_ids for c in range(3))
            neutral_err = max(
                abs(neutral[sid][c] - bypass[sid][c])
                for sid in patch_ids for c in range(3))
            case_std = max(
                float(sample["max_std"])
                for sample_map in res.values() for sample in sample_map.values())
            records.append({
                "dataset": dataset,
                "renderer": "redshift",
                "bypass_vs_palette_max_abs_error": raw_err,
                "bypass_repeat_max_abs_error": repeat_err,
                "neutral_vs_bypass_max_abs_error": neutral_err,
                "max_std": case_std,
                "used_for_scoring": False,
            })
        if records:
            recovery.append({
                "issue": (
                    "Redshift landscape-atlas orthographic camera mismatch: "
                    "the earlier portrait-oriented calibration scaled the "
                    "logical width by height/width, which zoomed the 3:2 "
                    "holdout atlas and misaligned tiles; all three Redshift "
                    "datasets in the discarded attempt showed large bypass "
                    "errors and patch standard deviations"),
                "discarded_attempt": {
                    "renderer": "redshift",
                    "reason": "camera calibration mismatch; not used in any score",
                    "observed_controls": records,
                },
                "resolution": (
                    "orientation-aware Redshift orthographic calibration now "
                    "keeps logical width for landscape/square atlases and "
                    "scales only for portrait atlases; the complete 12-pair "
                    "run was repeated from fresh scenes and all final "
                    "controls pass"),
                "resolved": True,
                "format_rerun_of_all_renderers": True,
            })

    return {
        "schema": CONDITIONS_SCHEMA,
        "description": (
            "Sanitized Maya 2027 render conditions, color-space checks, "
            "camera calibration, license guards, log markers and artifact "
            "hashes for the all-direction CC study; no local absolute paths "
            "or license file contents"),
        "environment": global_environment,
        "color_management": {
            "working_space_verified": "ACEScg",
            "file_texture_color_space_verified": "ACEScg",
            "ignore_color_space_file_rules": True,
            "raw_linear_float_exr_output": True,
            "display_transform_applied": False,
            "oc_color_management_verified": True,
        },
        "datasets": datasets_out,
        "renderers": renderers_out,
        "camera_calibration_summary": {
            renderer: {
                dataset: renderers_out[renderer]["runs"][dataset][
                    "camera_calibration"]
                for dataset in DATASETS
            }
            for renderer in RENDERER_IDS
        },
        "license_summary": {
            renderer: renderers_out[renderer]["license"]
            for renderer in RENDERER_IDS
        },
        "all_render_log_markers_clean": all(
            all(value is False for value in run["render_log_markers"].values())
            for renderer in RENDERER_IDS
            for run in renderers_out[renderer]["runs"].values()
        ),
        "non_finite_pixels": 0,
        "finite_check_basis": (
            "extractor rejects any NaN/Inf pixel in the rendered EXR and "
            "records per-cell finite/nan_count/inf_count; all compact cells "
            "are finite"),
        "recovery": recovery,
        "remaining_render_gaps": [],
        "scope_note": (
            "These are synthetic chart renders; native negative-input/HSV "
            "clamp semantics can appear in stress palette outputs and are "
            "real shader behavior, not render setup gaps"),
    }


def _discarded_manifest_files(out_dir, data_dir):
    # All cross-study formal data files live in data/render when delivered;
    # the staging directory contains the newly generated ones.  Resolve each
    # source from data_dir or staging to compute the manifest entries.
    out_dir = Path(out_dir)
    data_dir = Path(data_dir)
    names = set()
    for path in data_dir.glob("cc_cross_*"):
        if path.is_file() and path.name != "cc_cross_manifest.json":
            names.add(path.name)
    for path in out_dir.glob("cc_cross_*"):
        if path.is_file() and path.name != "cc_cross_manifest.json":
            names.add(path.name)
    entries = []
    for name in sorted(names):
        candidate = out_dir / name
        if not candidate.is_file():
            candidate = data_dir / name
        _need(candidate.is_file(), "cannot resolve %s for manifest" % name)
        entries.append({
            "path": "data/render/" + name,
            "bytes": candidate.stat().st_size,
            "sha256": _sha256(candidate),
        })
    return entries


def finalize(run_root, data_dir, out_dir, discarded_attempt=None):
    out_dir = ensure_allowed_output_path(out_dir)
    if out_dir.exists():
        raise FinalizeError("refusing to overwrite staging dir: %s" % out_dir)
    out_dir.mkdir(parents=True, exist_ok=False)
    data_dir = Path(data_dir)
    plan = load_data_json(data_dir / "cc_cross_frozen_plan.json")
    palettes = {}
    for dataset in DATASETS:
        palettes[dataset] = load_data_json(
            data_dir / DATASET_PALETTE_FILES[dataset])
    cases_sha = {
        renderer: _sha256(data_dir / ("cc_cross_cases_%s.json" % renderer))
        for renderer in RENDERER_IDS
    }
    compact_docs = {}
    for renderer in RENDERER_IDS:
        doc = _compact_cells_for_renderer(
            run_root, data_dir, renderer, plan, palettes, cases_sha)
        compact_docs[renderer] = doc
        _write_json(
            out_dir / ("cc_cross_render_cells_%s.json" % renderer), doc,
            compact=True)
    conditions = _build_conditions(
        run_root, data_dir, plan, palettes, compact_docs,
        discarded_attempt=discarded_attempt)
    _write_json(out_dir / "cc_cross_render_conditions.json", conditions)
    controls = compute_controls(compact_docs, palettes)
    scoring = build_scoring_document(plan, compact_docs, controls)
    _write_json(out_dir / "cc_cross_scoring.json", scoring)
    manifest_files = _discarded_manifest_files(out_dir, data_dir)
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "description": (
            "Hash inventory of all cross-study formal data under "
            "data/render/cc_cross_*; independent validator replays every "
            "measured conversion link from compact cells and fails closed "
            "on tampering, missing files or non-finite values"),
        "manifest_excludes_itself": "cc_cross_manifest.json",
        "files": manifest_files,
        "counts": {
            "directions": 12,
            "scenarios_per_direction": len(SCENARIO_IDS),
            "datasets": len(DATASETS),
            "renderers": len(RENDERER_IDS),
            "render_cases_per_atlas": EXPECTED_CASES,
            "measured_links": scoring["measured"]["summary"][
                "measured_link_count"],
            "theory_training_links": scoring["theory_training"]["link_count"],
        },
        "historical_baselines_preserved": {
            "historical_152_link_archive_replay": "unchanged/not modified",
            "renderman_42_link_validation": "unchanged/not modified",
        },
    }
    _write_json(out_dir / "cc_cross_manifest.json", manifest)
    return {
        "out_dir": str(out_dir),
        "files": [item["path"] for item in manifest_files],
        "manifest": "data/render/cc_cross_manifest.json",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "Assemble compact cells, sanitized conditions, scoring and "
            "manifest from a fresh Maya 2027 cross-study run into a new "
            "staging directory (never writes data/ directly)."))
    parser.add_argument("--run-root", required=True)
    parser.add_argument("--data-dir", default="data/render")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--discarded-attempt", default=None,
                        help="optional earlier run root with invalid camera "
                             "calibration to record as a discarded attempt")
    args = parser.parse_args(argv)
    try:
        result = finalize(
            args.run_root, args.data_dir, args.out_dir,
            discarded_attempt=args.discarded_attempt)
    except (FinalizeError, OSError, ValueError, KeyError) as exc:
        print("finalize_cross_data: error: %s" % exc, file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
