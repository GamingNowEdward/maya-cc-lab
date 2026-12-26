"""Independent stdlib replay and validation of the 12-direction CC study.

Validates tracked data under ``data/render/cc_cross_*`` (manifest hashes,
fixed disjoint palettes, frozen parameter plan, direct-baseline replay, case
files, compact real render cells, sanitized conditions/license metadata,
control/calibration checks and every measured conversion score).  Measured
real-render scores and forward-model training predictions are checked to be
strictly separated.  Missing, tampered, non-finite or locally pathed data
fails closed.  Historical 152-link archive replay and RenderMan 42-link
validation are separate and untouched.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path

from cc_lab import cross_conversion as conversion
from cc_lab.score import P95_METHOD, ScoreError, load_json_file
from cc_lab import cross_scoring as scoring

SCHEMA = "cc_lab_cross_validation_v1"
DEFAULT_DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "render"
EXPECTED_DIRECTIONS = 12
EXPECTED_SCENARIOS = 3
EXPECTED_DATASETS = 3
EXPECTED_RENDER_CASES = 24
EXPECTED_MEASURED_LINKS = 216
EXPECTED_THEORY_LINKS = 72
MANIFEST_NAME = "cc_cross_manifest.json"
FORBIDDEN_PATH_PATTERNS = (
    re.compile(r"[A-Za-z]:[\\/]"),
    re.compile(r"(^|[\"'\s])outputs/", re.IGNORECASE),
    re.compile(r"maya-cc-lab", re.IGNORECASE),
    re.compile(r"opencode", re.IGNORECASE),
    re.compile(r"/Users/"),
    re.compile(r"\\\\Users\\\\", re.IGNORECASE),
    re.compile(r"/tmp/", re.IGNORECASE),
)


class CrossValidationError(ValueError):
    """Fail-closed cross-study validation error."""


def _need(condition, message):
    if not condition:
        raise CrossValidationError(message)


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load(path, where):
    try:
        return load_json_file(path)
    except (ScoreError, OSError) as exc:
        raise CrossValidationError("%s: %s" % (where, exc)) from None


def _finite(value, where):
    _need(not isinstance(value, bool)
          and isinstance(value, (int, float))
          and math.isfinite(float(value)),
          "%s must be a finite number" % where)
    return float(value)


def _same_numeric(a, b, where, rel_tol=1e-12, abs_tol=1e-15):
    if isinstance(a, bool) or isinstance(b, bool):
        _need(a is b, "%s boolean mismatch: %r != %r" % (where, a, b))
    elif isinstance(a, dict):
        _need(isinstance(b, dict) and set(a) == set(b),
              "%s object keys mismatch" % where)
        for key in a:
            _same_numeric(a[key], b[key], "%s.%s" % (where, key),
                          rel_tol, abs_tol)
    elif isinstance(a, list):
        _need(isinstance(b, list) and len(a) == len(b),
              "%s list length mismatch" % where)
        for index, (x, y) in enumerate(zip(a, b)):
            _same_numeric(x, y, "%s[%d]" % (where, index), rel_tol, abs_tol)
    elif a is None or isinstance(a, str):
        _need(a == b, "%s mismatch: %r != %r" % (where, a, b))
    elif isinstance(a, (int, float)):
        _need(not isinstance(b, bool) and isinstance(b, (int, float))
              and math.isclose(float(a), float(b), rel_tol=rel_tol,
                               abs_tol=abs_tol),
              "%s numeric mismatch: %r != %r" % (where, a, b))
    else:
        _need(a == b, "%s mismatch" % where)


def _check_forbidden_text(text, where):
    for pattern in FORBIDDEN_PATH_PATTERNS:
        match = pattern.search(text)
        _need(match is None,
              "%s contains a local/temp/output path pattern: %r" % (
                  where, match.group(0) if match else None))


def _validate_manifest(data_dir, manifest):
    _need(isinstance(manifest, dict)
          and manifest.get("schema") == "maya_cc_cross_manifest_v1",
          "manifest schema mismatch")
    files = manifest.get("files")
    _need(isinstance(files, list) and files, "manifest files missing")
    seen = set()
    for index, entry in enumerate(files):
        _need(isinstance(entry, dict), "manifest entry %d malformed" % index)
        recorded = entry.get("path")
        _need(isinstance(recorded, str)
              and recorded.startswith("data/render/")
              and "/" not in recorded[len("data/render/"):],
              "manifest path must be data/render/<file>: %r" % recorded)
        _check_forbidden_text(recorded, "manifest path")
        name = recorded[len("data/render/"):]
        _need(name != MANIFEST_NAME, "manifest must not list itself")
        _need(name not in seen, "duplicate manifest file %r" % name)
        seen.add(name)
        path = data_dir / name
        _need(path.is_file(), "manifest file missing: %s" % name)
        _need(not isinstance(entry.get("bytes"), bool)
              and isinstance(entry.get("bytes"), int)
              and entry["bytes"] == path.stat().st_size,
              "manifest byte count mismatch for %s" % name)
        digest = entry.get("sha256")
        _need(isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest),
              "manifest sha256 malformed for %s" % name)
        _need(_sha256(path) == digest, "manifest sha256 mismatch for %s" % name)
    actual = {
        path.name for path in data_dir.glob("cc_cross_*")
        if path.is_file() and path.name != MANIFEST_NAME
    }
    _need(actual == seen,
          "manifest file set differs from tracked cc_cross files; "
          "missing=%r unexpected=%r" % (
              sorted(seen - actual), sorted(actual - seen)))
    return len(seen)


def _validate_palettes(data_dir):
    palettes = {}
    colors_by_dataset = {}
    for dataset, filename in scoring.DATASET_PALETTE_FILES.items():
        path = data_dir / filename
        _need(path.is_file(), "missing palette %s" % filename)
        doc = _load(path, filename)
        _need(doc.get("schema") == "synthetic_cc_palette_v1",
              "palette schema mismatch %s" % filename)
        cols, rows = doc.get("cols"), doc.get("rows")
        _need(isinstance(cols, int) and isinstance(rows, int)
              and cols > 0 and rows > 0, "palette grid invalid %s" % filename)
        colors = doc.get("colors")
        _need(isinstance(colors, list) and len(colors) == cols * rows,
              "palette colors length mismatch %s" % filename)
        _need(doc.get("patch_count") == len(colors)
              and len(colors) == scoring.PALETTE_PATCH_COUNTS[dataset],
              "palette patch count mismatch %s" % filename)
        _need(doc.get("patch_px") == 20
              and doc.get("center_fraction") == 0.4
              and doc.get("color_space") == "ACEScg",
              "palette texture metadata mismatch %s" % filename)
        clean = []
        for index, color in enumerate(colors):
            _need(isinstance(color, list) and len(color) == 3,
                  "palette %s color %d malformed" % (filename, index))
            clean.append(tuple(_finite(v, "%s color %d" % (filename, index))
                               for v in color))
        ids = doc.get("sample_ids")
        _need(isinstance(ids, list) and len(ids) == len(colors)
              and len(set(ids)) == len(ids),
              "palette sample ids mismatch %s" % filename)
        palettes[dataset] = doc
        colors_by_dataset[dataset] = clean
    # Strict dataset-level leakage guard: no palette color may appear in
    # another evaluation/training palette (exact or rounded to 1e-9).
    for first in scoring.DATASETS:
        for second in scoring.DATASETS:
            if first >= second:
                continue
            set_a = set(colors_by_dataset[first])
            set_b = set(colors_by_dataset[second])
            _need(not (set_a & set_b),
                  "palette color overlap between %s and %s" % (first, second))
            rounded_a = {tuple(round(v, 9) for v in c)
                         for c in colors_by_dataset[first]}
            rounded_b = {tuple(round(v, 9) for v in c)
                         for c in colors_by_dataset[second]}
            _need(not (rounded_a & rounded_b),
                  "near-duplicate palette color between %s and %s" % (
                      first, second))
    _need(len(colors_by_dataset["holdout400"]) == 400
          and len(set(colors_by_dataset["holdout400"])) == 400,
          "holdout400 palette must have 400 unique colors")
    return palettes, colors_by_dataset


def _validate_predicted_metric(metrics, where, training_patch_ids):
    _need(isinstance(metrics, dict), "%s missing" % where)
    _need(metrics.get("threshold") == conversion.THRESHOLD,
          "%s threshold mismatch" % where)
    _need(metrics.get("sample_count") == len(training_patch_ids)
          and metrics.get("channel_count") == 3 * len(training_patch_ids),
          "%s sample/channel count mismatch" % where)
    maxae = _finite(metrics.get("max_abs_error"), where + ".max_abs_error")
    worst = _finite(metrics.get("worst_abs_error"), where + ".worst_abs_error")
    _need(math.isclose(maxae, worst, rel_tol=1e-12, abs_tol=1e-15),
          "%s worst_abs_error must equal max_abs_error" % where)
    mae = _finite(metrics.get("mae"), where + ".mae")
    rmse = _finite(metrics.get("rmse"), where + ".rmse")
    p95 = _finite(metrics.get("p95_abs_channel_error"), where + ".p95")
    _need(0.0 <= mae <= worst + 1e-12 and 0.0 <= rmse and 0.0 <= p95,
          "%s metric envelope invalid" % where)
    _need(metrics.get("p95_method") == P95_METHOD,
          "%s p95_method mismatch" % where)
    _need(metrics.get("pass") is (maxae <= conversion.THRESHOLD),
          "%s pass flag must follow MaxAE <= 0.05" % where)
    over = metrics.get("over_threshold_count")
    _need(isinstance(over, int) and not isinstance(over, bool)
          and 0 <= over <= metrics["sample_count"],
          "%s over_threshold_count invalid" % where)
    ratio = _finite(metrics.get("over_threshold_ratio"), where + ".ratio")
    _need(math.isclose(ratio, over / metrics["sample_count"],
                       rel_tol=1e-12, abs_tol=1e-15),
          "%s over_threshold_ratio mismatch" % where)
    ch_over = metrics.get("channel_over_threshold_count")
    _need(isinstance(ch_over, int) and not isinstance(ch_over, bool)
          and 0 <= ch_over <= metrics["channel_count"],
          "%s channel_over_threshold_count invalid" % where)
    ch_ratio = _finite(metrics.get("channel_fraction_gt_threshold"),
                       where + ".channel_fraction")
    _need(math.isclose(ch_ratio, ch_over / metrics["channel_count"],
                       rel_tol=1e-12, abs_tol=1e-15),
          "%s channel fraction mismatch" % where)
    _need(metrics.get("worst_sample_id") in training_patch_ids,
          "%s worst sample id not in training palette" % where)
    _need(metrics.get("worst_channel") in (0, 1, 2)
          and metrics.get("worst_channel_name") == "RGB"[
              metrics["worst_channel"]],
          "%s worst channel invalid" % where)
    for key in ("worst_reference_rgb", "worst_candidate_rgb"):
        value = metrics.get(key)
        _need(isinstance(value, list) and len(value) == 3,
              "%s %s invalid" % (where, key))
        for item in value:
            _finite(item, where + "." + key)


def _validate_plan(plan, palettes, data_dir):
    _need(isinstance(plan, dict)
          and plan.get("schema") == conversion.PLAN_SCHEMA,
          "plan schema mismatch")
    _need(plan.get("state")
          == "parameters_frozen_for_real_render_validation",
          "plan state must be frozen before render validation")
    _need(plan.get("threshold") == conversion.THRESHOLD,
          "plan threshold mismatch")
    training = plan.get("training_palette") or {}
    _need(training.get("file") == conversion.TRAINING_PALETTE_REL
          and training.get("sha256") == _sha256(
              data_dir / "cc_cross_training_palette.json")
          and training.get("used_for_fitting_only") is True
          and training.get("patch_count") == 130,
          "plan training palette metadata mismatch")
    # The frozen plan must reference no evaluation palette file/hash.
    plan_text = json.dumps(plan)
    for filename in scoring.DATASET_PALETTE_FILES.values():
        _need(filename not in plan_text,
              "frozen plan unexpectedly references evaluation palette %s" %
              filename)
    scope = plan.get("scope") or {}
    _need(scope.get("renderer_ids") == list(conversion.RENDERER_IDS),
          "plan renderer ids mismatch")
    _need(scope.get("ordered_direction_count") == EXPECTED_DIRECTIONS
          and scope.get("scenarios_per_direction")
          == list(conversion.SCENARIO_IDS)
          and scope.get("fitted_parameter_source")
          == "training_palette_forward_model"
          and scope.get("evaluation_palettes_not_used_for_fitting") is True,
          "plan scope metadata mismatch")
    training_doc = _load(
        data_dir / "cc_cross_training_palette.json", "training palette")
    training_ids = conversion.palette_arrays(training_doc)[1]
    source_cases = plan.get("source_cases")
    _need(isinstance(source_cases, dict)
          and set(source_cases) == set(conversion.RENDERER_IDS),
          "plan source_cases renderer set mismatch")
    for renderer in conversion.RENDERER_IDS:
        _need(set(source_cases[renderer]) == set(conversion.SCENARIO_IDS),
              "source scenario set mismatch for %s" % renderer)
        for scenario in conversion.SCENARIO_IDS:
            info = source_cases[renderer][scenario]
            expected_attrs = conversion.SOURCE_PROFILES[renderer][scenario]
            _same_numeric(info.get("attrs"), expected_attrs,
                          "plan.source_cases.%s.%s.attrs" % (
                              renderer, scenario))
            _need(info.get("case_id") == "src_%s_%s" % (renderer, scenario),
                  "source case id unexpected for %s/%s" % (renderer, scenario))
            canonical = conversion.decode_source_parameters(
                renderer, expected_attrs)
            _need(len(canonical) >= 4,
                  "scenario %s/%s must be multi-parameter (>=4)" % (
                      renderer, scenario))
            _same_numeric(info.get("canonical"), canonical,
                          "plan canonical %s/%s" % (renderer, scenario))
            _need(info.get("parameter_count") == len(canonical),
                  "source parameter_count mismatch %s/%s" % (
                      renderer, scenario))
            if scenario == "order_conflict":
                keys = set(canonical)
                _need(any(key.startswith("contrast_") for key in keys)
                      and any(key in ("saturation_hsv",
                                      "saturation_midpoint") for key in keys)
                      and any(key in ("gain", "exposure") for key in keys),
                      "order_conflict scenario lacks contrast+HSV+gain/exposure "
                      "for %s" % renderer)

    directions = plan.get("directions")
    _need(isinstance(directions, dict), "plan directions missing")
    expected_direction_names = {
        conversion.direction_id(s, t) for s, t in conversion.DIRECTIONS
    }
    _need(set(directions) == expected_direction_names
          and len(directions) == EXPECTED_DIRECTIONS,
          "plan must cover exactly all 12 directed pairs")
    for direction, record in directions.items():
        source = record.get("source_renderer")
        target = record.get("target_renderer")
        _need("%s_to_%s" % (source, target) == direction
              and source in conversion.RENDERER_IDS
              and target in conversion.RENDERER_IDS and source != target,
              "direction renderer pair mismatch: %s" % direction)
        _need(record.get("scenario_order") == list(conversion.SCENARIO_IDS),
              "scenario order mismatch %s" % direction)
        scenarios = record.get("scenarios")
        _need(isinstance(scenarios, dict)
              and set(scenarios) == set(conversion.SCENARIO_IDS),
              "scenario set mismatch %s" % direction)
        for scenario in conversion.SCENARIO_IDS:
            sc = scenarios[scenario]
            _need(sc.get("scenario") == scenario,
                  "scenario label mismatch %s/%s" % (direction, scenario))
            expected_source = source_cases[source][scenario]
            _need(sc.get("source_case_id") == expected_source["case_id"],
                  "source case id mismatch %s/%s" % (direction, scenario))
            _same_numeric(sc.get("source_attrs"), expected_source["attrs"],
                          "plan source attrs %s/%s" % (direction, scenario))
            _same_numeric(sc.get("source_canonical"),
                          expected_source["canonical"],
                          "plan source canonical %s/%s" % (
                              direction, scenario))
            _need(sc.get("source_parameter_count") >= 4,
                  "scenario must be multi-parameter %s/%s" % (
                      direction, scenario))
            ids = conversion.direction_case_ids(source, target, scenario)
            _need(sc.get("source_case_id") == ids["source"]
                  and sc.get("target_baseline_case_id") == ids["baseline"]
                  and sc.get("target_fit_case_id") == ids["fit"],
                  "case ids mismatch %s/%s" % (direction, scenario))
            recomputed = conversion.build_direct_baseline(
                source, target, expected_source["attrs"])
            _same_numeric(sc.get("target_baseline_attrs"),
                          recomputed["attrs"],
                          "direct baseline attrs %s/%s" % (
                              direction, scenario))
            _same_numeric(sc.get("baseline_mapped"), recomputed["mapped"],
                          "direct baseline mapped %s/%s" % (
                              direction, scenario))
            _same_numeric(sc.get("baseline_dropped"), recomputed["dropped"],
                          "direct baseline dropped %s/%s" % (
                              direction, scenario))
            if scenario == "approximate_compensation":
                _need(bool(recomputed["dropped"]),
                      "approximate_compensation scenario must involve an "
                      "incompatible/dropped parameter for %s" % direction)
            fit = sc.get("fit")
            _need(isinstance(fit, dict), "fit block missing %s/%s" % (
                direction, scenario))
            spec = conversion.fit_space(target)
            stored_space = {
                key: fit.get("fit_space", {}).get(key)
                for key in ("keys", "bounds", "neutral", "fixed")
            }
            _same_numeric(stored_space, spec,
                          "fit space metadata %s/%s" % (direction, scenario))
            _need(isinstance(fit.get("fit_space", {}).get("encoding"), str)
                  and fit["fit_space"]["encoding"],
                  "fit space encoding description missing %s/%s" % (
                      direction, scenario))
            vector = fit.get("optimizer", {}).get("optimized_vector")
            _need(isinstance(vector, list)
                  and len(vector) == len(spec["keys"]),
                  "optimized vector shape mismatch %s/%s" % (
                      direction, scenario))
            for value, key, (lo, hi) in zip(
                    vector, spec["keys"], spec["bounds"]):
                number = _finite(value, "optimized vector %s" % key)
                _need(lo - 1e-12 <= number <= hi + 1e-12,
                      "optimized %s outside bounds for %s/%s" % (
                          key, direction, scenario))
            expected_attrs = conversion.encode_fit_vector(target, vector)
            _same_numeric(fit.get("attrs"), expected_attrs,
                          "fit attrs %s/%s" % (direction, scenario))
            for fixed_key, fixed_value in spec["fixed"].items():
                _need(fit["attrs"].get(fixed_key) == fixed_value,
                      "fit fixed parameter %s mismatch %s/%s" % (
                          fixed_key, direction, scenario))
            _need(fit.get("status") in (
                "improved_over_direct_baseline_predicted",
                "improved_over_neutral_predicted",
                "already_within_threshold_predicted_no_material_improvement",
                "degenerate_no_improvement_predicted"),
                  "fit status unknown %s/%s" % (direction, scenario))
            _need(isinstance(fit.get("flags"), list),
                  "fit flags missing %s/%s" % (direction, scenario))
            _need(fit.get("predicted_training_metrics", {}).get("basis")
                  == conversion.FIT_BASIS,
                  "training prediction basis mismatch %s/%s" % (
                      direction, scenario))
            pred = fit["predicted_training_metrics"]
            for label in ("fit", "strict_baseline", "neutral"):
                _validate_predicted_metric(
                    pred.get(label),
                    "predicted_training_metrics.%s[%s/%s]" % (
                        label, direction, scenario), training_ids)
            for label in ("fit", "strict_baseline", "neutral"):
                _finite(fit.get("predicted_training_loss", {}).get(label),
                        "predicted_training_loss.%s" % label)
            # Recheck status/losses that are deterministically implied.
            losses = fit["predicted_training_loss"]
            fit_loss = float(losses["fit"])
            baseline_loss = float(losses["strict_baseline"])
            neutral_loss = float(losses["neutral"])
            best_seed = min(baseline_loss, neutral_loss)
            if fit["status"] == "improved_over_direct_baseline_predicted":
                _need(fit_loss < baseline_loss - 1e-4 + 1e-12,
                      "baseline-improvement status inconsistent %s/%s" % (
                          direction, scenario))
            elif fit["status"] == "improved_over_neutral_predicted":
                _need(fit_loss < neutral_loss - 1e-4 + 1e-12,
                      "neutral-improvement status inconsistent %s/%s" % (
                          direction, scenario))
            elif fit["status"] == \
                    "already_within_threshold_predicted_no_material_improvement":
                _need(fit_loss >= best_seed - 1e-4 - 1e-12
                      and pred["fit"]["pass"] is True,
                      "no-material-improvement status inconsistent %s/%s" % (
                          direction, scenario))
            else:
                _need(fit_loss >= best_seed - 1e-4 - 1e-12
                      and pred["fit"]["pass"] is False,
                      "degenerate status inconsistent %s/%s" % (
                          direction, scenario))
            if "at_search_boundary" in fit["flags"]:
                _need(bool(fit.get("boundary_parameters")),
                      "boundary flag without boundary_parameters %s/%s" % (
                          direction, scenario))
            if "predicted_training_maxae_within_threshold" in fit["flags"]:
                _need(pred["fit"]["pass"] is True,
                      "fit pass flag inconsistent with predicted metric")
            if "predicted_training_maxae_above_threshold" in fit["flags"]:
                _need(pred["fit"]["pass"] is False,
                      "fit fail flag inconsistent with predicted metric")
    # Recompute cases files and verify exact content.
    cases_files = conversion.build_cases_files(plan)
    for renderer in conversion.RENDERER_IDS:
        path = data_dir / ("cc_cross_cases_%s.json" % renderer)
        stored = _load(path, path.name)
        _same_numeric(stored, cases_files[renderer],
                      "cases file " + path.name, rel_tol=1e-12, abs_tol=1e-15)
        _need(len(stored) == EXPECTED_RENDER_CASES,
              "cases file %s must contain 24 cases" % path.name)
        bypass_count = sum(1 for item in stored if item.get("bypass") is True)
        _need(bypass_count == 2, "cases file must have bypass and bypass_repeat")
    return {
        "directions": EXPECTED_DIRECTIONS,
        "scenarios_per_direction": EXPECTED_SCENARIOS,
        "training_palette_used_for_fitting_only": True,
        "fit_status_counts": conversion._fit_status_counts(plan),
        "direct_baseline_replayed": True,
        "fit_parameters_within_bounds_and_fixed_modes": True,
    }


def _validate_cells_and_conditions(data_dir, compact_cells, controls, plan):
    conditions_path = data_dir / "cc_cross_render_conditions.json"
    _need(conditions_path.is_file(), "missing render conditions metadata")
    conditions = _load(conditions_path, conditions_path.name)
    _need(conditions.get("schema") == scoring.CONDITIONS_SCHEMA,
          "conditions schema mismatch")
    _need(conditions.get("all_render_log_markers_clean") is True
          and conditions.get("non_finite_pixels") == 0
          and conditions.get("remaining_render_gaps") == [],
          "render condition cleanliness/gaps metadata mismatch")
    env = conditions.get("environment") or {}
    _need(env.get("target_maya_version") == "2027"
          and env.get("actual_maya_version") == "2027"
          and env.get("maya_version_verified") is True
          and env.get("standalone_batch_build") is True
          and env.get("renderer_batches_executed_with_isolated_profile") is True
          and env.get("license_checks_not_bypassed") is True,
          "environment metadata mismatch")
    cm = conditions.get("color_management") or {}
    for key in ("working_space_verified",):
        _need(cm.get(key) == "ACEScg", "color management %s mismatch" % key)
    _need(cm.get("file_texture_color_space_verified") == "ACEScg"
          and cm.get("ignore_color_space_file_rules") is True
          and cm.get("raw_linear_float_exr_output") is True
          and cm.get("display_transform_applied") is False
          and cm.get("oc_color_management_verified") is True,
          "color management metadata mismatch")
    datasets = conditions.get("datasets") or {}
    _need(set(datasets) == set(scoring.DATASETS),
          "conditions dataset set mismatch")
    renderers = conditions.get("renderers") or {}
    _need(set(renderers) == set(scoring.RENDERER_IDS),
          "conditions renderer set mismatch")
    max_std = 0.0
    for dataset in scoring.DATASETS:
        ds_meta = datasets[dataset]
        _need(ds_meta.get("palette_file")
              == "data/render/" + scoring.DATASET_PALETTE_FILES[dataset],
              "conditions palette link mismatch")
        _need(ds_meta.get("palette_sha256") == _sha256(
            data_dir / scoring.DATASET_PALETTE_FILES[dataset]),
              "conditions palette sha mismatch")
        expected_res = ds_meta["expected_atlas_resolution"]
        expected_tile = [ds_meta["tile_width"], ds_meta["tile_height"]]
        for renderer in scoring.RENDERER_IDS:
            rinfo = renderers[renderer]
            run = (rinfo.get("runs") or {}).get(dataset)
            _need(isinstance(run, dict),
                  "missing conditions run %s/%s" % (renderer, dataset))
            _need(run.get("scene_build_status") == "built"
                  and run.get("render_status") == "completed"
                  and run.get("maya_version_target") == "2027"
                  and run.get("maya_version_actual") == "2027"
                  and run.get("maya_version_verified") is True,
                  "run status/version mismatch %s/%s" % (renderer, dataset))
            markers = run.get("render_log_markers")
            _need(isinstance(markers, dict) and markers
                  and all(value is False for value in markers.values()),
                  "run log markers not clean %s/%s" % (renderer, dataset))
            _need(run.get("raw_render_resolution") == expected_res
                  and run.get("expected_atlas_resolution") == expected_res,
                  "run atlas resolution mismatch %s/%s" % (renderer, dataset))
            rcm = run.get("color_management") or {}
            _need(rcm.get("cm_enabled") is True
                  and rcm.get("rendering_space") == "ACEScg"
                  and rcm.get("file_color_space") == "ACEScg"
                  and rcm.get("ignore_color_space_file_rules") is True
                  and rcm.get("display_transform_applied_to_output") is False,
                  "run color management mismatch %s/%s" % (renderer, dataset))
            cam = run.get("camera_calibration")
            _need(isinstance(cam, list) and cam
                  and all(isinstance(item, dict) and item.get("renderable")
                          is True and item.get("calibration")
                          for item in cam),
                  "camera calibration missing %s/%s" % (renderer, dataset))
            license_rb = run.get("license_guard_readback") or {}
            if renderer in ("arnold", "redshift"):
                _need(license_rb.get("abortOnLicenseFail") is True,
                      "native abortOnLicenseFail must be true %s/%s" % (
                          renderer, dataset))
            _need(len(run.get("raw_exr_sha256", "")) == 64
                  and re.fullmatch(r"[0-9a-f]{64}",
                                   run.get("raw_exr_sha256", "")) is not None,
                  "raw EXR hash malformed %s/%s" % (renderer, dataset))
            info = compact_cells[renderer]["datasets"][dataset]
            _need(info["render_artifact"]["render_log_markers"] == markers,
                  "cells/conditions markers mismatch %s/%s" % (
                      renderer, dataset))
            _need(info["render_artifact"]["resolution"] == expected_res,
                  "cells resolution mismatch %s/%s" % (renderer, dataset))
            _need(info["cases_file"]
                  == "data/render/cc_cross_cases_%s.json" % renderer
                  and info["cases_sha256"] == _sha256(
                      data_dir / ("cc_cross_cases_%s.json" % renderer)),
                  "cells cases metadata mismatch %s/%s" % (renderer, dataset))
            _need(info["palette_sha256"] == _sha256(
                data_dir / scoring.DATASET_PALETTE_FILES[dataset]),
                  "cells palette sha mismatch %s/%s" % (renderer, dataset))
            _need(info["palette_file"]
                  == "data/render/" + scoring.DATASET_PALETTE_FILES[dataset],
                  "cells palette link mismatch")
            expected_case_ids = [
                item["id"] for item in conversion.build_cases_files(plan)[renderer]
            ]
            _need(info["case_ids"] == expected_case_ids,
                  "case ids order mismatch %s/%s" % (renderer, dataset))
            _need(info["all_finite"] is True,
                  "cells not all finite %s/%s" % (renderer, dataset))
            case_std_max = max(info["case_max_std"].values())
            _need(math.isclose(float(info["max_std"]), float(case_std_max),
                               rel_tol=1e-12, abs_tol=1e-15),
                  "max_std mismatch with case max std %s/%s" % (
                      renderer, dataset))
            _finite(info["max_std"], "max_std")
            max_std = max(max_std, float(case_std_max))
            if renderer in ("arnold", "redshift"):
                lic = rinfo.get("license") or {}
                _need(lic.get("abortOnLicenseFail") is True
                      and lic.get("license_checks_disabled") is False
                      and lic.get("render_log_markers_clean") is True,
                      "license metadata mismatch for %s" % renderer)
    for renderer in scoring.RENDERER_IDS:
        lic = (renderers[renderer].get("license") or {})
        _need(lic.get("license_checks_disabled") is False
              and lic.get("render_log_markers_clean") is True,
              "license metadata not clean for %s" % renderer)
        if renderer == "vray":
            _need(lic.get("native_guard_attribute_present") is False
                  and lic.get("abortOnLicenseFail") is None,
                  "V-Ray native guard metadata mismatch")
        elif renderer == "renderman":
            _need(lic.get("license_valid") is True
                  and lic.get("license_type") == "non-commercial"
                  and lic.get("is_ncr_license") is True
                  and lic.get("is_floating_license") is False,
                  "RenderMan NCR license metadata mismatch")
    recovery = conditions.get("recovery")
    _need(isinstance(recovery, list), "recovery records missing")
    for record in recovery:
        discarded = record.get("discarded_attempt") or {}
        _need(record.get("resolved") is True,
              "unresolved recovery record in final data")
        for item in discarded.get("observed_controls") or []:
            _need(item.get("used_for_scoring") is False,
                  "discarded attempt must not be used for scoring")
    # Holdout calibration and RM texture controls.
    for renderer in scoring.RENDERER_IDS:
        hold = controls["holdout400"][renderer]
        _need(hold.get("holdout_bypass_within_calibration_tolerance") is True,
              "holdout400 bypass calibration tolerance failed for %s" % renderer)
        _need(float(hold["bypass_vs_palette_max_abs_error"]) <= 2.0e-3
              and float(hold["neutral_vs_bypass_max_abs_error"]) <= 2.0e-3
              and float(hold["bypass_repeat_max_abs_error"]) <= 1.0e-3,
              "holdout calibration numeric control failed for %s" % renderer)
        for dataset in scoring.DATASETS:
            entry = controls[dataset][renderer]
            _need(float(entry["bypass_repeat_max_abs_error"]) <= 1.0e-3,
                  "bypass repeat control failed %s/%s" % (renderer, dataset))
            if renderer == "renderman":
                _need(float(entry[
                    "bypass_vs_half_float_transfer_max_abs_error"]) <= 1.0e-3,
                    "RenderMan half-float bypass control failed %s/%s" % (
                        renderer, dataset))
    return {
        "conditions_verified": True,
        "runs_verified": EXPECTED_DATASETS * len(scoring.RENDERER_IDS),
        "all_render_log_markers_clean": True,
        "maya_version_verified": "2027",
        "color_space_verified": "ACEScg linear float EXR",
        "camera_calibration_runs_verified": EXPECTED_DATASETS * len(
            scoring.RENDERER_IDS),
        "license_metadata_verified": True,
        "max_patch_std": max_std,
        "recovery_records": len(recovery),
    }


def validate_cross_data(data_dir=None):
    data_dir = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
    _need(data_dir.is_dir(), "cross data directory not found: %s" % data_dir)
    manifest_path = data_dir / MANIFEST_NAME
    _need(manifest_path.is_file(), "missing cross manifest")
    manifest = _load(manifest_path, MANIFEST_NAME)
    files_verified = _validate_manifest(data_dir, manifest)
    _need(manifest.get("counts") == {
        "directions": EXPECTED_DIRECTIONS,
        "scenarios_per_direction": EXPECTED_SCENARIOS,
        "datasets": EXPECTED_DATASETS,
        "renderers": len(scoring.RENDERER_IDS),
        "render_cases_per_atlas": EXPECTED_RENDER_CASES,
        "measured_links": EXPECTED_MEASURED_LINKS,
        "theory_training_links": EXPECTED_THEORY_LINKS,
    }, "manifest counts mismatch")
    # Scan every manifest-listed formal file for local/temp/output paths.
    for entry in manifest["files"]:
        name = entry["path"][len("data/render/"):]
        path = data_dir / name
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise CrossValidationError("cannot read %s: %s" % (name, exc)) from None
        _check_forbidden_text(text, name)
    # Strictly parse all JSON files (reject non-finite tokens and duplicates).
    for entry in manifest["files"]:
        if entry["path"].endswith(".json"):
            name = entry["path"][len("data/render/"):]
            _load(data_dir / name, name)

    palettes, _colors = _validate_palettes(data_dir)
    plan = _load(data_dir / "cc_cross_frozen_plan.json",
                 "cc_cross_frozen_plan.json")
    plan_summary = _validate_plan(plan, palettes, data_dir)
    try:
        compact = scoring.load_compact_cells(data_dir)
        controls = scoring.compute_controls(compact, palettes)
    except scoring.CrossScoringError as exc:
        raise CrossValidationError(str(exc)) from None

    try:
        document = _load(data_dir / "cc_cross_scoring.json",
                         "cc_cross_scoring.json")
        replay = scoring.verify_scoring_document(
            document, plan, compact, controls)
    except scoring.CrossScoringError as exc:
        raise CrossValidationError(str(exc)) from None
    _need(document.get("bases", {}).get("measurement_and_prediction_separated")
          is True, "measurement/prediction separation flag missing")
    _need(replay["measured_links"] == EXPECTED_MEASURED_LINKS
          and replay["theory_links"] == EXPECTED_THEORY_LINKS,
          "measured/theory link counts mismatch")
    summary = document["measured"]["summary"]
    _need(summary["measured_link_count"] == EXPECTED_MEASURED_LINKS
          and summary["direction_scenario_dataset_pair_count"]
          == EXPECTED_DIRECTIONS * EXPECTED_SCENARIOS * EXPECTED_DATASETS,
          "summary measured link/pair counts mismatch")
    _need(len(summary["by_direction"]) == EXPECTED_DIRECTIONS,
          "summary direction count mismatch")
    # Evidence that measured and theory sections are not conflated.
    for link in document["measured"]["links"]:
        _need(link["basis"] == scoring.MEASURED_BASIS,
              "measured link has theory basis: %s" % link["id"])
        tags = link.get("analysis_tags")
        _need(isinstance(tags, list) and tags,
              "measured link lacks analysis tags: %s" % link["id"])
    for link in document["theory_training"]["links"]:
        _need(link["basis"] == scoring.THEORY_BASIS
              and "max_abs_error" in link["metrics"],
              "theory link malformed")
    _need(document["theory_training"]["basis"] == scoring.THEORY_BASIS
          and "not render measurements" in document["theory_training"]["role"],
          "theory section role/basis mismatch")

    conditions_summary = _validate_cells_and_conditions(
        data_dir, compact, controls, plan)
    return {
        "schema": SCHEMA,
        "scope": {
            "renderers": list(scoring.RENDERER_IDS),
            "directions": EXPECTED_DIRECTIONS,
            "scenarios_per_direction": EXPECTED_SCENARIOS,
            "evaluation_datasets": list(scoring.DATASETS),
            "maya_version": "2027",
            "threshold": scoring.THRESHOLD,
            "pass_rule": (
                "per-patch per-channel absolute error <= 0.05 inclusive on "
                "unrounded scene-linear ACEScg mean_rgb; no clamping; no "
                "bypass subtraction"),
            "historical_152_replay_scope_unchanged": True,
            "renderman_42_link_validation_unchanged": True,
            "real_render_cells_only_for_measured_scores": True,
            "model_predictions_not_used_as_measurements": True,
            "training_and_evaluation_palettes_disjoint": True,
        },
        "files_verified": files_verified,
        "plan": plan_summary,
        "palettes": {
            "training_patches": 130,
            "holdout400_patches": 400,
            "negative_patches": 64,
            "hdr_patches": 64,
            "pairwise_color_overlap": 0,
        },
        "render_cases_per_atlas": EXPECTED_RENDER_CASES,
        "measured": {
            "links": replay["measured_links"],
            "basis": replay["measured_basis"],
            "fit_comparison": summary["fit_comparison"],
            "by_dataset": {
                dataset: {
                    mode: {
                        key: summary["by_dataset"][dataset][mode][key]
                        for key in (
                            "count", "pass_count", "fail_count",
                            "max_abs_error_max", "mae_mean", "rmse_mean",
                            "p95_abs_channel_error_max",
                            "over_threshold_ratio_mean", "worst_link_id")
                    }
                    for mode in ("baseline", "fit")
                }
                for dataset in scoring.DATASETS
            },
        },
        "theory_training": {
            "links": replay["theory_links"],
            "basis": replay["theory_basis"],
            "baseline_predicted_pass_count":
                document["theory_training"][
                    "baseline_training_predicted_pass_count"],
            "fit_predicted_pass_count":
                document["theory_training"][
                    "fit_training_predicted_pass_count"],
            "not_included_in_measured_totals": True,
        },
        "controls_holdout400": {
            renderer: controls["holdout400"][renderer]
            for renderer in scoring.RENDERER_IDS
        },
        "conditions": conditions_summary,
        "verified": True,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -B -m cc_lab.cross_validation",
        description=(
            "Independently validate and replay the tracked 12-direction Maya "
            "2027 cross-render conversion study (manifest hashes, frozen plan, "
            "direct baseline, render controls and all measured scores)."))
    parser.add_argument("--data-dir", default=None,
                        help="optional cross study data directory "
                             "(default: data/render)")
    parser.add_argument("--json", action="store_true",
                        help="pretty-printed JSON summary")
    args = parser.parse_args(argv)
    try:
        summary = validate_cross_data(args.data_dir)
    except (CrossValidationError, ScoreError, ValueError, KeyError) as exc:
        print("cc_lab.cross_validation: error: %s" % exc, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        print(json.dumps(summary, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
