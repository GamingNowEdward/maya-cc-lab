"""Scoring and aggregation for the all-direction CC conversion study.

All measured conversion links are recomputed from unrounded scene-linear RGB
patch means extracted from real Maya 2027 renders.  Forward-model training
predictions live in a separate ``theory_training`` section and are never mixed
into measured pass counts.  stdlib only.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import struct
import sys
from pathlib import Path

from cc_lab.score import ScoreError, compute_metrics, load_json_file

SCHEMA = "maya_cc_cross_scoring_v1"
CELLS_SCHEMA = "maya_cc_cross_render_cells_v1"
CONDITIONS_SCHEMA = "maya_cc_cross_render_conditions_v1"
THRESHOLD = 0.05
RENDERER_IDS = ("arnold", "redshift", "vray", "renderman")
SCENARIO_IDS = (
    "multistage_chain", "order_conflict", "approximate_compensation",
)
DATASETS = ("holdout400", "negative", "hdr")
DIRECTIONS = tuple(
    "%s_to_%s" % (source, target)
    for source in RENDERER_IDS
    for target in RENDERER_IDS
    if source != target
)
MEASURED_BASIS = "real_maya2027_render_cells_separate_source_and_target_renders"
THEORY_BASIS = (
    "forward_model_prediction_on_training_palette_not_render_measurement"
)
DATASET_PALETTE_FILES = {
    "holdout400": "cc_cross_holdout400_palette.json",
    "negative": "cc_cross_negative_palette.json",
    "hdr": "cc_cross_hdr_palette.json",
}
PALETTE_PATCH_COUNTS = {
    "holdout400": 400,
    "negative": 64,
    "hdr": 64,
}


class CrossScoringError(ValueError):
    """Malformed cross-study derived data or scoring mismatch."""


def _need(condition, message):
    if not condition:
        raise CrossScoringError(message)


def _patch_ids(cols, rows):
    return [
        "patch_r%d_c%d" % (row, col)
        for row in range(rows) for col in range(cols)
    ]


def half_float_transfer(value):
    """RenderMan file-texture half-float storage: clamp to +/-65504, binary16."""
    number = float(value)
    _need(math.isfinite(number), "half_float_transfer requires finite input")
    clipped = min(max(number, -65504.0), 65504.0)
    return struct.unpack("<e", struct.pack("<e", clipped))[0]


def observation_from_list(patch_ids, cell_rows):
    _need(len(patch_ids) == len(cell_rows),
          "cells patch count does not match patch ids")
    obs = {}
    for index, sample_id in enumerate(patch_ids):
        rgb = cell_rows[index]
        _need(isinstance(rgb, (list, tuple)) and len(rgb) == 3,
              "cell %s must be an RGB triple" % sample_id)
        clean = []
        for value in rgb:
            _need(not isinstance(value, bool)
                  and isinstance(value, (int, float))
                  and math.isfinite(float(value)),
                  "cell %s has non-finite value" % sample_id)
            clean.append(float(value))
        obs[sample_id] = clean
    return obs


def _max_abs_between(obs_a, obs_b):
    _need(set(obs_a) == set(obs_b), "observation sample sets differ")
    worst = 0.0
    for sample_id in obs_a:
        for a, b in zip(obs_a[sample_id], obs_b[sample_id]):
            worst = max(worst, abs(a - b))
    return worst


def compute_controls(compact_cells, palettes):
    """Recompute bypass/neutral/repeatability controls from measured cells."""
    controls = {}
    for dataset in DATASETS:
        palette_colors = palettes[dataset]["colors"]
        cols, rows = palettes[dataset]["cols"], palettes[dataset]["rows"]
        patch_ids = _patch_ids(cols, rows)
        expected_raw = observation_from_list(patch_ids, palette_colors)
        expected_half = {
            sid: [half_float_transfer(v) for v in rgb]
            for sid, rgb in expected_raw.items()
        }
        controls[dataset] = {}
        for renderer in RENDERER_IDS:
            info = compact_cells[renderer]["datasets"][dataset]
            _need(info["patch_ids"] == patch_ids,
                  "%s/%s patch ids mismatch" % (renderer, dataset))
            cells = info["cells"]
            bypass = observation_from_list(
                patch_ids, cells["bypass"])
            repeat = observation_from_list(
                patch_ids, cells["bypass_repeat"])
            neutral = observation_from_list(
                patch_ids, cells["neutral"])
            raw_error = _max_abs_between(bypass, expected_raw)
            repeat_error = _max_abs_between(bypass, repeat)
            neutral_error = _max_abs_between(neutral, bypass)
            entry = {
                "bypass_vs_palette_max_abs_error": raw_error,
                "bypass_repeat_max_abs_error": repeat_error,
                "neutral_vs_bypass_max_abs_error": neutral_error,
                "bypass_repeat_case_ids": ["bypass", "bypass_repeat"],
                "neutral_case_id": "neutral",
            }
            if renderer == "renderman":
                half_error = _max_abs_between(bypass, expected_half)
                entry["bypass_vs_half_float_transfer_max_abs_error"] = half_error
                entry["bypass_reference"] = (
                    "half-float texture_transfer of palette (saturate "
                    "+/-65504, binary16 including underflow)")
                entry["holdout_bypass_within_calibration_tolerance"] = bool(
                    raw_error <= 2.0e-3 and half_error <= 1.0e-3
                    and repeat_error <= 1.0e-3)
            else:
                entry["bypass_reference"] = (
                    "raw palette values (linear ACEScg, no display transform)")
                entry["holdout_bypass_within_calibration_tolerance"] = bool(
                    raw_error <= 2.0e-3 and neutral_error <= 2.0e-3
                    and repeat_error <= 1.0e-3)
            # Universal in-atlas repeatability control (flat synthetic patches).
            _need(repeat_error <= 1.0e-3,
                  "%s/%s bypass repeat control exceeds 1e-3: %.6g" % (
                      renderer, dataset, repeat_error))
            controls[dataset][renderer] = entry
    return controls


def _analysis_tags(plan_scenario, dataset, target, mode, metrics):
    fit = plan_scenario["fit"]
    flags = set(fit.get("flags") or [])
    dropped = plan_scenario.get("baseline_dropped") or []
    tags = []
    if metrics["pass"]:
        tags.append("within_threshold_measured")
    else:
        tags.append("max_abs_error_above_threshold_measured")
    if mode == "baseline":
        for code in sorted({item["code"] for item in dropped}):
            tags.append("baseline_drop:" + code)
    else:
        for code in sorted({item["code"] for item in dropped}):
            tags.append("source_difficult_parameter:" + code)
        if "at_search_boundary" in flags:
            tags.append("fit_search_boundary")
        if "collapsed_to_neutral" in flags:
            tags.append("fit_collapsed_to_neutral")
        if "effectively_direct_baseline" in flags:
            tags.append("fit_effectively_direct_baseline")
        if not fit["predicted_training_metrics"]["fit"]["pass"]:
            tags.append("fit_predicted_training_above_threshold")
        if fit["predicted_training_metrics"]["strict_baseline"]["pass"]:
            tags.append("strict_baseline_predicted_training_within_threshold")
    if dataset == "negative" and target in ("redshift", "vray", "renderman"):
        tags.append("negative_input_target_native_clamp_or_gate_region")
    if dataset == "hdr" and target == "renderman":
        tags.append("hdr_target_renderman_native_hsv_value_clamp_region")
    if dataset == "hdr" and target == "redshift":
        tags.append("hdr_target_redshift_native_luma_cap_region")
    return tags


def build_measured_links(plan, compact_cells, threshold=THRESHOLD):
    """Recompute every measured baseline/fit conversion link."""
    palettes_obs_cache = {}
    dataset_patch_ids = {}
    for dataset in DATASETS:
        renderer0 = compact_cells["arnold"]["datasets"][dataset]
        dataset_patch_ids[dataset] = renderer0["patch_ids"]
    links = []
    for direction in DIRECTIONS:
        record = plan["directions"][direction]
        source = record["source_renderer"]
        target = record["target_renderer"]
        for scenario in SCENARIO_IDS:
            sc = record["scenarios"][scenario]
            for dataset in DATASETS:
                src_info = compact_cells[source]["datasets"][dataset]
                tgt_info = compact_cells[target]["datasets"][dataset]
                patch_ids = src_info["patch_ids"]
                _need(patch_ids == tgt_info["patch_ids"] ==
                      dataset_patch_ids[dataset],
                      "patch id ordering mismatch")
                ref = observation_from_list(
                    patch_ids, src_info["cells"][sc["source_case_id"]])
                for mode, case_key in (
                        ("baseline", "target_baseline_case_id"),
                        ("fit", "target_fit_case_id")):
                    case_id = sc[case_key]
                    cand = observation_from_list(
                        patch_ids, tgt_info["cells"][case_id])
                    metrics = compute_metrics(ref, cand, threshold)
                    link_id = "%s_%s_%s_%s" % (
                        direction, scenario, dataset, mode)
                    links.append({
                        "id": link_id,
                        "direction": direction,
                        "source_renderer": source,
                        "target_renderer": target,
                        "scenario": scenario,
                        "dataset": dataset,
                        "mode": mode,
                        "basis": MEASURED_BASIS,
                        "source_case_id": sc["source_case_id"],
                        "target_case_id": case_id,
                        "source_cells_file": (
                            "data/render/cc_cross_render_cells_%s.json" % source),
                        "target_cells_file": (
                            "data/render/cc_cross_render_cells_%s.json" % target),
                        "threshold": threshold,
                        "metrics": metrics,
                        "measured_pass": bool(metrics["pass"]),
                        "analysis_tags": _analysis_tags(
                            sc, dataset, target, mode, metrics),
                        "structural_context": {
                            "source_parameter_count": sc["source_parameter_count"],
                            "baseline_mapped_parameters": [
                                item["parameter"] for item in sc["baseline_mapped"]],
                            "baseline_dropped_parameters": [
                                {
                                    "parameter": item["parameter"],
                                    "code": item["code"],
                                }
                                for item in sc["baseline_dropped"]
                            ],
                            "fit_status_predicted_training": sc["fit"]["status"],
                            "fit_flags_predicted_training": list(
                                sc["fit"]["flags"]),
                            "fit_predicted_training_max_abs_error":
                                sc["fit"]["predicted_training_metrics"]["fit"]
                                ["max_abs_error"],
                            "baseline_predicted_training_max_abs_error":
                                sc["fit"]["predicted_training_metrics"]
                                ["strict_baseline"]["max_abs_error"],
                        },
                    })
    return links


def _aggregate_metrics(entries):
    _need(bool(entries), "cannot aggregate empty entries")
    worst = max(entries, key=lambda item: item["metrics"]["max_abs_error"])
    return {
        "count": len(entries),
        "pass_count": sum(1 for item in entries if item["metrics"]["pass"]),
        "fail_count": sum(1 for item in entries if not item["metrics"]["pass"]),
        "pass_ratio": (
            sum(1 for item in entries if item["metrics"]["pass"]) / len(entries)),
        "max_abs_error_max": max(
            item["metrics"]["max_abs_error"] for item in entries),
        "max_abs_error_min": min(
            item["metrics"]["max_abs_error"] for item in entries),
        "mae_mean": sum(item["metrics"]["mae"] for item in entries) / len(entries),
        "rmse_mean": sum(item["metrics"]["rmse"] for item in entries) / len(entries),
        "p95_abs_channel_error_max": max(
            item["metrics"]["p95_abs_channel_error"] for item in entries),
        "over_threshold_ratio_mean": sum(
            item["metrics"]["over_threshold_ratio"] for item in entries) / len(entries),
        "worst_link_id": worst["id"],
        "worst_sample_id": worst["metrics"]["worst_sample_id"],
        "worst_channel_name": worst["metrics"]["worst_channel_name"],
    }


def build_scoring_document(plan, compact_cells, controls, threshold=THRESHOLD):
    """Build the full measured plus clearly separated theory document."""
    links = build_measured_links(plan, compact_cells, threshold)
    _need(len(links) == len(DIRECTIONS) * len(SCENARIO_IDS)
          * len(DATASETS) * 2,
          "unexpected measured link count")

    by_direction = {}
    for link in links:
        by_direction.setdefault(link["direction"], {})
        by_direction[link["direction"]].setdefault(link["dataset"], {})
        by_direction[link["direction"]][link["dataset"]].setdefault(
            link["mode"], []).append(link)
    by_direction_agg = {}
    for direction in DIRECTIONS:
        by_direction_agg[direction] = {}
        for dataset in DATASETS:
            by_direction_agg[direction][dataset] = {}
            for mode in ("baseline", "fit"):
                by_direction_agg[direction][dataset][mode] = _aggregate_metrics(
                    by_direction[direction][dataset][mode])

    def aggregate_group(grouped):
        out = {}
        for key, items in grouped.items():
            out[key] = {}
            for mode in ("baseline", "fit"):
                subset = [item for item in items if item["mode"] == mode]
                if subset:
                    out[key][mode] = _aggregate_metrics(subset)
        return out

    by_dataset = {}
    by_scenario = {}
    by_target = {}
    by_source = {}
    for link in links:
        by_dataset.setdefault(link["dataset"], []).append(link)
        by_scenario.setdefault(link["scenario"], []).append(link)
        by_target.setdefault(link["target_renderer"], []).append(link)
        by_source.setdefault(link["source_renderer"], []).append(link)

    pair_stats = {}
    pair_lookup = {}
    for link in links:
        key = (link["direction"], link["scenario"], link["dataset"])
        pair_lookup.setdefault(key, {})[link["mode"]] = link
    fit_beats_baseline = []
    fit_pass_baseline_fail = []
    fit_fail_baseline_pass = []
    both_pass = []
    both_fail = []
    for key in sorted(pair_lookup):
        pair = pair_lookup[key]
        base = pair["baseline"]["metrics"]
        fit = pair["fit"]["metrics"]
        entry = "%s|%s|%s" % key
        if fit["max_abs_error"] < base["max_abs_error"]:
            fit_beats_baseline.append(entry)
        if fit["pass"] and not base["pass"]:
            fit_pass_baseline_fail.append(entry)
        if base["pass"] and not fit["pass"]:
            fit_fail_baseline_pass.append(entry)
        if base["pass"] and fit["pass"]:
            both_pass.append(entry)
        if not base["pass"] and not fit["pass"]:
            both_fail.append(entry)
    summary = {
        "measured_link_count": len(links),
        "direction_scenario_dataset_pair_count": len(pair_lookup),
        "by_direction": by_direction_agg,
        "by_dataset": aggregate_group(by_dataset),
        "by_scenario": aggregate_group(by_scenario),
        "by_source_renderer": aggregate_group(by_source),
        "by_target_renderer": aggregate_group(by_target),
        "fit_comparison": {
            "pair_count": len(pair_lookup),
            "fit_max_abs_error_lower_than_baseline_count":
                len(fit_beats_baseline),
            "fit_pass_baseline_fail_count": len(fit_pass_baseline_fail),
            "fit_fail_baseline_pass_count": len(fit_fail_baseline_pass),
            "both_pass_count": len(both_pass),
            "both_fail_count": len(both_fail),
            "fit_pass_baseline_fail_links": fit_pass_baseline_fail,
            "fit_fail_baseline_pass_links": fit_fail_baseline_pass,
        },
    }

    theory_links = []
    baseline_train_pass = 0
    fit_train_pass = 0
    for direction in DIRECTIONS:
        record = plan["directions"][direction]
        for scenario in SCENARIO_IDS:
            sc = record["scenarios"][scenario]
            pred = sc["fit"]["predicted_training_metrics"]
            _need(pred["basis"] == THEORY_BASIS,
                  "training prediction basis mismatch")
            baseline_train_pass += int(pred["strict_baseline"]["pass"])
            fit_train_pass += int(pred["fit"]["pass"])
            for mode, key in (
                    ("baseline", "strict_baseline"), ("fit", "fit")):
                theory_links.append({
                    "direction": direction,
                    "scenario": scenario,
                    "mode": mode,
                    "basis": THEORY_BASIS,
                    "metrics": copy.deepcopy(pred[key]),
                })
    theory = {
        "basis": THEORY_BASIS,
        "role": (
            "fitting diagnostics on the fixed 130-patch training palette; "
            "not render measurements; not included in measured pass counts"
        ),
        "training_palette": copy.deepcopy(plan["training_palette"]),
        "link_count": len(theory_links),
        "baseline_training_predicted_pass_count": baseline_train_pass,
        "fit_training_predicted_pass_count": fit_train_pass,
        "links": theory_links,
    }

    return {
        "schema": SCHEMA,
        "description": (
            "All 12 directed conversions x 3 scenarios x 3 evaluation datasets "
            "x baseline/fit scored from real Maya 2027 render cells; theory "
            "training predictions kept separately"
        ),
        "threshold": threshold,
        "pass_rule": (
            "per-patch per-channel absolute error on unrounded scene-linear "
            "ACEScg patch mean_rgb; MaxAE <= 0.05 inclusive; no evaluation-side "
            "clamping; no bypass subtraction"),
        "bases": {
            "measured_conversion": MEASURED_BASIS,
            "predicted_training": THEORY_BASIS,
            "measurement_and_prediction_separated": True,
        },
        "controls": controls,
        "measured": {
            "basis": MEASURED_BASIS,
            "summary": summary,
            "links": links,
        },
        "theory_training": theory,
    }


def verify_scoring_document(document, plan, compact_cells, controls):
    """Recompute and compare every stored measured metric, control and summary."""
    _need(isinstance(document, dict) and document.get("schema") == SCHEMA,
          "scoring document has bad schema")
    _need(float(document.get("threshold")) == THRESHOLD,
          "scoring threshold mismatch")
    links = document.get("measured", {}).get("links")
    _need(isinstance(links, list), "measured links missing")
    recomputed = build_measured_links(plan, compact_cells, THRESHOLD)
    _need(len(links) == len(recomputed),
          "measured link count mismatch")
    stored_by_id = {}
    for item in links:
        _need(isinstance(item, dict) and isinstance(item.get("id"), str),
              "malformed measured link")
        _need(item["id"] not in stored_by_id, "duplicate measured link id")
        _need(item.get("basis") == MEASURED_BASIS,
              "measured link basis must be real render cells: %s" % item["id"])
        stored_by_id[item["id"]] = item
    for expected in recomputed:
        lid = expected["id"]
        _need(lid in stored_by_id, "missing measured link %s" % lid)
        stored = stored_by_id[lid]
        for key in ("direction", "source_renderer", "target_renderer",
                    "scenario", "dataset", "mode", "source_case_id",
                    "target_case_id", "source_cells_file", "target_cells_file",
                    "measured_pass"):
            _need(stored.get(key) == expected[key],
                  "measured link %s field %s mismatch" % (lid, key))
        _need(stored.get("structural_context") == expected["structural_context"],
              "measured link %s structural context mismatch" % lid)
        _need(stored.get("analysis_tags") == expected["analysis_tags"],
              "measured link %s analysis tags mismatch" % lid)
        _compare_metric_objects(stored.get("metrics"), expected["metrics"],
                                "measured link " + lid)
    # Verify summary by recomputing from links.
    freshness_build = build_scoring_document(
        plan, compact_cells, controls, THRESHOLD)
    _compare_objects(document.get("measured", {}).get("summary"),
                     freshness_build["measured"]["summary"],
                     "measured summary")
    _compare_objects(document.get("controls"), freshness_build["controls"],
                     "controls")
    _compare_objects(document.get("theory_training"),
                     freshness_build["theory_training"], "theory_training")
    return {
        "measured_links": len(links),
        "theory_links": len(document["theory_training"]["links"]),
        "measured_basis": MEASURED_BASIS,
        "theory_basis": THEORY_BASIS,
    }


def _compare_metric_objects(stored, expected, where):
    _need(isinstance(stored, dict) and isinstance(expected, dict),
          "%s metrics must be objects" % where)
    _need(set(stored) == set(expected),
          "%s metric keys differ" % where)
    for key, value in expected.items():
        got = stored[key]
        if isinstance(value, bool):
            _need(got is value, "%s metric %s mismatch" % (where, key))
        elif isinstance(value, int):
            _need(not isinstance(got, bool) and isinstance(got, int)
                  and got == value,
                  "%s metric %s mismatch" % (where, key))
        elif isinstance(value, float):
            _need(not isinstance(got, bool) and isinstance(got, (int, float))
                  and math.isclose(float(got), value, rel_tol=1e-12,
                                   abs_tol=1e-15),
                  "%s metric %s mismatch" % (where, key))
        elif isinstance(value, list):
            _need(isinstance(got, list) and len(got) == len(value)
                  and all(math.isclose(float(a), float(b), rel_tol=1e-12,
                                       abs_tol=1e-15)
                          for a, b in zip(got, value)),
                  "%s metric %s mismatch" % (where, key))
        else:
            _need(got == value, "%s metric %s mismatch" % (where, key))


def _compare_objects(stored, expected, where):
    _need(type(stored) is type(expected),
          "%s type mismatch" % where)
    if isinstance(expected, dict):
        _need(set(stored) == set(expected), "%s keys mismatch" % where)
        for key in expected:
            _compare_objects(stored[key], expected[key],
                             "%s.%s" % (where, key))
    elif isinstance(expected, list):
        _need(len(stored) == len(expected), "%s length mismatch" % where)
        for index, (a, b) in enumerate(zip(stored, expected)):
            _compare_objects(a, b, "%s[%d]" % (where, index))
    elif isinstance(expected, bool) or expected is None or \
            isinstance(expected, str):
        _need(stored == expected, "%s mismatch" % where)
    elif isinstance(expected, (int, float)):
        _need(not isinstance(stored, bool)
              and isinstance(stored, (int, float))
              and math.isclose(float(stored), float(expected),
                               rel_tol=1e-12, abs_tol=1e-15),
              "%s numeric mismatch" % where)
    else:
        _need(stored == expected, "%s mismatch" % where)


def load_data_json(path):
    try:
        return load_json_file(path)
    except (ScoreError, OSError) as exc:
        raise CrossScoringError("%s: %s" % (path, exc)) from None


def load_compact_cells(data_dir):
    data_dir = Path(data_dir)
    compact = {}
    for renderer in RENDERER_IDS:
        path = data_dir / ("cc_cross_render_cells_%s.json" % renderer)
        _need(path.is_file(), "missing cell file %s" % path.name)
        doc = load_data_json(path)
        _need(doc.get("schema") == CELLS_SCHEMA
              and doc.get("renderer") == renderer
              and doc.get("maya_version") == "2027",
              "bad cells metadata in %s" % path.name)
        _need(set((doc.get("datasets") or {}).keys()) == set(DATASETS),
              "cells datasets mismatch in %s" % path.name)
        for dataset in DATASETS:
            info = doc["datasets"][dataset]
            _need(info.get("patch_count") == PALETTE_PATCH_COUNTS[dataset],
                  "patch count mismatch %s/%s" % (renderer, dataset))
            _need(set(info.get("cells") or {}) ==
                  set(info.get("case_ids") or []),
                  "case/cell ids mismatch %s/%s" % (renderer, dataset))
        compact[renderer] = doc
    return compact


def load_palettes(data_dir):
    data_dir = Path(data_dir)
    out = {}
    for dataset, filename in DATASET_PALETTE_FILES.items():
        doc = load_data_json(data_dir / filename)
        _need(doc.get("cols", 0) * doc.get("rows", 0) ==
              len(doc.get("colors") or []),
              "palette %s cols/rows/colors mismatch" % filename)
        _need(len(doc["colors"]) == PALETTE_PATCH_COUNTS[dataset],
              "palette %s patch count mismatch" % filename)
        out[dataset] = doc
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -B -m cc_lab.cross_scoring",
        description=(
            "Recompute all measured conversion scores from tracked compact "
            "cells and print the direction/dataset summary."))
    parser.add_argument("--data-dir", default="data/render")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    data_dir = Path(args.data_dir)
    try:
        plan = load_data_json(data_dir / "cc_cross_frozen_plan.json")
        compact = load_compact_cells(data_dir)
        palettes = load_palettes(data_dir)
        controls = compute_controls(compact, palettes)
        doc = build_scoring_document(plan, compact, controls)
        summary = doc["measured"]["summary"]
        out = {
            "measured_links": summary["measured_link_count"],
            "fit_comparison": summary["fit_comparison"],
            "by_dataset": summary["by_dataset"],
        }
    except (CrossScoringError, ScoreError, OSError) as exc:
        print("cc_lab.cross_scoring: error: %s" % exc, file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2 if args.json else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
