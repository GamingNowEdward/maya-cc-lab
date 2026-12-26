"""Independent RenderMan real Maya 2027 validation replay (stdlib only).

This extension is intentionally separate from the historical 152-link archive
replay.  It validates the tracked RenderMan validation/cross-render data under
``data/render/``, recomputes every six-direction conversion link from the real
extracted 24-patch cell means with the official ``MaxAE <= 0.05`` rule, and
verifies hashes, counts, finite values, rejected-control expectations and alpha
capability metadata.  Tampered, missing or non-finite data fails closed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

from cc_lab import registry
from cc_lab.renderman_conversion import (
    REJECTED_PARAMETERS,
    SUPPORTED_PARAMETERS,
)
from cc_lab.score import ScoreError, compute_metrics, load_json_file

SCHEMA = "cc_lab_renderman_validation_v1"
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = ROOT / "data" / "render"
THRESHOLD = 0.05
EXPECTED_LINKS = 42
EXPECTED_MAPPED = 34
EXPECTED_REJECTED = 8


class RendermanValidationError(ValueError):
    """Fail-closed RenderMan data validation error."""


def _need(ok, message):
    if not ok:
        raise RendermanValidationError(message)


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _load_json(path, where):
    try:
        return load_json_file(path)
    except (ScoreError, OSError) as exc:
        raise RendermanValidationError("%s: %s" % (where, exc)) from None


def _finite_number(value, where):
    _need(not isinstance(value, bool) and isinstance(value, (int, float))
          and math.isfinite(float(value)), "%s: expected finite number" % where)
    return float(value)


def _data_path(data_dir, recorded_path):
    _need(isinstance(recorded_path, str) and recorded_path,
          "recorded data path must be a non-empty string")
    _need(not recorded_path.startswith(("\\", "/"))
          and ":" not in recorded_path, "absolute recorded path refused")
    base = Path(recorded_path).name
    return Path(data_dir) / base


def _sample_means(cells, case_id, where, expected_cases):
    _need(case_id in expected_cases, "%s: unknown case %r" % (where, case_id))
    results = cells.get("results")
    _need(isinstance(results, dict) and case_id in results,
          "%s: missing case results %r" % (where, case_id))
    samples = results[case_id]
    grid = cells.get("patch_grid") or {}
    cols, rows = grid.get("cols"), grid.get("rows")
    _need(cols == 6 and rows == 4, "%s: expected 6x4 patch grid" % where)
    out = {}
    for row in range(rows):
        for col in range(cols):
            sid = "patch_r%d_c%d" % (row, col)
            _need(sid in samples, "%s: missing sample %s" % (where, sid))
            item = samples[sid]
            rgb = item.get("mean_rgb") if isinstance(item, dict) else None
            _need(isinstance(rgb, list) and len(rgb) == 3,
                  "%s: malformed mean_rgb %s" % (where, sid))
            _need(item.get("finite", True) is True
                  and item.get("nan_count", 0) == 0
                  and item.get("inf_count", 0) == 0,
                  "%s: non-finite cell %s" % (where, sid))
            out[sid] = [_finite_number(v, "%s/%s" % (where, sid)) for v in rgb]
    _need(len(samples) == 24, "%s: expected 24 samples" % where)
    return out


def _validate_cells_dataset(data_dir, entry, index):
    where = "experiment.datasets[%d]" % index
    _need(isinstance(entry, dict), "%s: must be object" % where)
    for key in ("file", "kind", "cases_file", "palette_file", "sha256"):
        _need(isinstance(entry.get(key), str) and entry[key],
              "%s: missing %s" % (where, key))
    cells_path = _data_path(data_dir, entry["file"])
    cases_path = _data_path(data_dir, entry["cases_file"])
    palette_path = _data_path(data_dir, entry["palette_file"])
    for path, label in ((cells_path, "cells"), (cases_path, "cases"),
                        (palette_path, "palette")):
        _need(path.is_file(), "%s: missing %s file %s" % (where, label, path.name))
    _need(_sha256(cells_path) == entry["sha256"],
          "%s: cells sha256 mismatch" % where)
    if "cases_sha256" in entry:
        _need(_sha256(cases_path) == entry["cases_sha256"],
              "%s: cases sha256 mismatch" % where)
    if "palette_sha256" in entry:
        _need(_sha256(palette_path) == entry["palette_sha256"],
              "%s: palette sha256 mismatch" % where)
    cells = _load_json(cells_path, where + ".cells")
    _need(cells.get("schema") == "maya_cc_render_cells_v1",
          "%s: bad cells schema" % where)
    _need(cells.get("renderer") == "renderman", "%s: renderer mismatch" % where)
    _need(cells.get("maya_version") == "2027", "%s: maya version mismatch" % where)
    _need(cells.get("all_finite") is True, "%s: all_finite not true" % where)
    case_ids = cells.get("case_ids")
    _need(isinstance(case_ids, list) and len(case_ids) == entry["case_count"]
          and len(set(case_ids)) == len(case_ids),
          "%s: case count mismatch" % where)
    _need(cells.get("patch_count_per_case") == 24,
          "%s: patch count mismatch" % where)
    _need(len(cells.get("cells") or []) == 24 * len(case_ids),
          "%s: cells array length mismatch" % where)
    max_std = _finite_number(cells.get("max_std"), where + ".max_std")
    _need(math.isclose(max_std, float(entry["max_std"]), rel_tol=1e-12, abs_tol=1e-15),
          "%s: max_std mismatch" % where)
    palette = _load_json(palette_path, where + ".palette")
    _need(palette.get("cols") == 6 and palette.get("rows") == 4
          and len(palette.get("colors") or []) == 24,
          "%s: invalid palette metadata" % where)
    for color in palette["colors"]:
        _need(isinstance(color, list) and len(color) == 3,
              "%s: malformed palette color" % where)
        for value in color:
            _finite_number(value, where + ".palette.color")
    cases_raw = _load_json(cases_path, where + ".cases")
    if isinstance(cases_raw, dict):
        groups = [group for key, group in cases_raw.items()
                  if isinstance(group, list)]
        group_case_ids = set()
        for group in groups:
            for case in group:
                if isinstance(case, dict) and isinstance(case.get("id"), str):
                    group_case_ids.add(case["id"])
        _need(all(cid in group_case_ids for cid in case_ids),
              "%s: cases file missing a case id" % where)
    else:
        _need(isinstance(cases_raw, list), "%s: cases must be list or dict" % where)
        case_id_set = {case.get("id") for case in cases_raw if isinstance(case, dict)}
        _need(all(cid in case_id_set for cid in case_ids),
              "%s: cases file missing a case id" % where)
    for cid in case_ids:
        _sample_means(cells, cid, "%s/%s" % (where, cid), set(case_ids))
    return {
        "file": entry["file"],
        "kind": entry["kind"],
        "sha256": entry["sha256"],
        "case_count": len(case_ids),
        "max_std": max_std,
        "verified": True,
    }


def _validate_mapping(data_dir, experiment):
    mapping_path = data_dir / "renderman_maya2027_mapping.json"
    _need(mapping_path.is_file(), "missing mapping metadata file")
    mapping = _load_json(mapping_path, "mapping")
    _need(mapping.get("schema") == "maya_cc_renderman_mapping_v1",
          "mapping: bad schema")
    _need(mapping.get("score_basis") == "real_maya2027_extracted_cells",
          "mapping: score basis must be real measured cells")
    _need(float(mapping.get("threshold")) == THRESHOLD,
          "mapping: threshold mismatch")
    palette = _load_json(data_dir / "synthetic_cc24.json", "synthetic palette")
    colors = palette.get("colors")
    _need(isinstance(colors, list) and len(colors) == 24,
          "synthetic palette must contain 24 colors")
    _need(all(isinstance(c, list) and len(c) == 3 for c in colors),
          "synthetic palette malformed")
    source_cells = mapping.get("source_cells")
    _need(isinstance(source_cells, dict)
          and set(source_cells) == {"renderman", "arnold", "redshift", "vray"},
          "mapping: source_cells must cover all four renderers")
    loaded_cells = {}
    for renderer, info in sorted(source_cells.items()):
        _need(isinstance(info, dict), "mapping: malformed source_cells entry")
        cells_path = _data_path(data_dir, info.get("cells_file"))
        cases_path = _data_path(data_dir, info.get("cases_file"))
        _need(cells_path.is_file() and cases_path.is_file(),
              "mapping: missing cells/cases for %s" % renderer)
        _need(_sha256(cells_path) == info.get("cells_sha256"),
              "mapping: %s cells sha mismatch" % renderer)
        _need(_sha256(cases_path) == info.get("cases_sha256"),
              "mapping: %s cases sha mismatch" % renderer)
        cells = _load_json(cells_path, "mapping.%s.cells" % renderer)
        _need(cells.get("schema") == "maya_cc_render_cells_v1"
              and cells.get("renderer") == renderer
              and cells.get("maya_version") == "2027"
              and cells.get("all_finite") is True
              and cells.get("resolution") == info.get("resolution")
              and cells.get("case_ids") == info.get("case_ids")
              and math.isclose(float(cells.get("max_std")),
                               float(info.get("max_std")),
                               rel_tol=1e-12, abs_tol=1e-15),
              "mapping: cells metadata mismatch for %s" % renderer)
        loaded_cells[renderer] = cells
        case_ids = set(cells["case_ids"])
        _need("bypass" in case_ids and "neutral" in case_ids,
              "mapping: %s missing bypass/neutral" % renderer)
        bypass = _sample_means(cells, "bypass", "mapping/%s/bypass" % renderer, case_ids)
        neutral = _sample_means(cells, "neutral", "mapping/%s/neutral" % renderer, case_ids)
        bypass_error = 0.0
        for row in range(4):
            for col in range(6):
                sid = "patch_r%d_c%d" % (row, col)
                expected = colors[row * 6 + col]
                for ch in range(3):
                    bypass_error = max(bypass_error, abs(bypass[sid][ch] - float(expected[ch])))
        _need(bypass_error <= 1e-3,
              "mapping: %s bypass differs from palette by %.6g" % (renderer, bypass_error))
        _need(math.isclose(bypass_error,
                           float(info["bypass_max_abs_error_vs_palette"]),
                           rel_tol=1e-9, abs_tol=1e-12),
              "mapping: %s bypass error metadata mismatch" % renderer)
        neutral_error = max(abs(neutral[sid][ch] - bypass[sid][ch])
                            for sid in bypass for ch in range(3))
        _need(neutral_error <= 1e-5,
              "mapping: %s neutral differs from bypass by %.6g" % (renderer, neutral_error))
        _need(math.isclose(neutral_error,
                           float(info["neutral_max_abs_error_vs_bypass"]),
                           rel_tol=1e-9, abs_tol=1e-12),
              "mapping: %s neutral error metadata mismatch" % renderer)
        markers = info.get("render_log_markers")
        _need(isinstance(markers, dict) and markers
              and all(value is False for value in markers.values()),
              "mapping: %s log markers not clean" % renderer)

    links = mapping.get("links")
    _need(isinstance(links, list) and len(links) == EXPECTED_LINKS,
          "mapping: expected %d links" % EXPECTED_LINKS)
    seen_ids = set()
    direction_summary = {}
    mapped_pass = rejected_fail = mapped = rejected = 0
    for index, link in enumerate(links):
        where = "mapping.links[%d]" % index
        _need(isinstance(link, dict), "%s: must be object" % where)
        lid = link.get("id")
        _need(isinstance(lid, str) and lid and lid not in seen_ids,
              "%s: duplicate or missing id" % where)
        seen_ids.add(lid)
        source, target = link.get("source_renderer"), link.get("target_renderer")
        parameter = link.get("parameter")
        _need(source in loaded_cells and target in loaded_cells
              and source != target and "renderman" in (source, target),
              "%s: invalid renderer pair" % where)
        direction = "%s->%s" % (source, target)
        _need(link.get("direction") == direction, "%s: direction mismatch" % where)
        status = link.get("status")
        _need(status in ("mapped", "rejected"), "%s: invalid status" % where)
        if status == "mapped":
            _need(parameter in SUPPORTED_PARAMETERS.get((source, target), ()),
                  "%s: mapped parameter not supported" % where)
            _need((parameter not in REJECTED_PARAMETERS.get((source, target), {})),
                  "%s: mapped parameter is rejected" % where)
            mapped += 1
        else:
            _need(parameter in REJECTED_PARAMETERS.get((source, target), {}),
                  "%s: rejected parameter lacks known reason" % where)
            rejected += 1
        _need(link.get("expected_pass") is (status == "mapped"),
              "%s: expected_pass inconsistent" % where)
        _need("reason" in link if status == "rejected" else True,
              "%s: rejected link missing reason" % where)
        _need(link.get("source_case") in loaded_cells[source]["case_ids"],
              "%s: unknown source case" % where)
        _need(link.get("target_case") in loaded_cells[target]["case_ids"],
              "%s: unknown target case" % where)
        source_obs = _sample_means(
            loaded_cells[source], link["source_case"],
            "%s/source" % where, set(loaded_cells[source]["case_ids"]))
        target_obs = _sample_means(
            loaded_cells[target], link["target_case"],
            "%s/target" % where, set(loaded_cells[target]["case_ids"]))
        metrics = compute_metrics(source_obs, target_obs, THRESHOLD)
        stored = link.get("measured")
        _need(isinstance(stored, dict), "%s: missing measured metrics" % where)
        _need(set(stored) == set(metrics), "%s: measured metric keys differ" % where)
        for key, value in metrics.items():
            got = stored[key]
            if isinstance(value, bool):
                _need(got is value, "%s: %s mismatch" % (where, key))
            elif isinstance(value, int):
                _need(not isinstance(got, bool) and isinstance(got, int)
                      and got == value, "%s: %s mismatch" % (where, key))
            elif isinstance(value, float):
                _need(not isinstance(got, bool)
                      and isinstance(got, (int, float))
                      and math.isclose(float(got), value, rel_tol=1e-12,
                                       abs_tol=1e-15),
                      "%s: %s mismatch" % (where, key))
            elif isinstance(value, list):
                _need(isinstance(got, list) and len(got) == len(value)
                      and all(math.isclose(float(a), float(b), rel_tol=1e-12,
                                           abs_tol=1e-15)
                              for a, b in zip(got, value)),
                      "%s: %s mismatch" % (where, key))
            else:
                _need(got == value, "%s: %s mismatch" % (where, key))
        _need(link.get("measured_pass") is metrics["pass"],
              "%s: measured_pass mismatch" % where)
        _need(link.get("matches_expectation") is True,
              "%s: expectation mismatch" % where)
        if status == "mapped":
            _need(metrics["pass"], "%s: mapped link failed measured scoring" % where)
            mapped_pass += 1
        else:
            _need(not metrics["pass"], "%s: rejected link unexpectedly passed" % where)
            rejected_fail += 1
        bucket = direction_summary.setdefault(direction, {
            "links": [], "mapped": 0, "rejected": 0,
            "measured_pass": 0, "measured_fail": 0})
        bucket["links"].append(lid)
        bucket[status] += 1
        bucket["measured_pass" if metrics["pass"] else "measured_fail"] += 1

    _need(mapped == EXPECTED_MAPPED and rejected == EXPECTED_REJECTED
          and mapped_pass == EXPECTED_MAPPED and rejected_fail == EXPECTED_REJECTED,
          "mapping: expected %d mapped pass and %d rejected fail, got %d/%d"
          % (EXPECTED_MAPPED, EXPECTED_REJECTED, mapped_pass, rejected_fail))
    stored_summary = mapping.get("summary")
    expected_summary = {
        "links": EXPECTED_LINKS, "mapped_links": mapped, "rejected_links": rejected,
        "mapped_pass": mapped_pass, "rejected_fail": rejected_fail,
        "unexpected_results": 0,
    }
    _need(stored_summary == expected_summary, "mapping: summary mismatch")
    stored_directions = mapping.get("directions")
    _need(isinstance(stored_directions, dict)
          and set(stored_directions) == set(direction_summary),
          "mapping: directions mismatch")
    for direction, recomputed in direction_summary.items():
        recorded = stored_directions[direction]
        for key in ("links", "mapped", "rejected", "measured_pass", "measured_fail"):
            _need(recorded.get(key) == recomputed[key],
                  "mapping: direction %s %s mismatch" % (direction, key))
    _need(all(value is False for value in (mapping.get("render_log_markers") or {}).values())
          and len(mapping.get("render_log_markers") or {}) == 4,
          "mapping: log markers not clean")
    _need(len(mapping.get("blockers_and_failures") or []) >= 1,
          "mapping: blockers/failures metadata missing")
    return {
        "links": EXPECTED_LINKS,
        "mapped": mapped,
        "rejected": rejected,
        "mapped_pass": mapped_pass,
        "rejected_fail": rejected_fail,
        "all_measured_match": True,
        "directions": direction_summary,
        "score_basis": mapping["score_basis"],
        "threshold": THRESHOLD,
    }


def _validate_alpha(data_dir, experiment):
    alpha_path = data_dir / "renderman_maya2027_alpha_capability.json"
    _need(alpha_path.is_file(), "missing alpha capability metadata")
    alpha = _load_json(alpha_path, "alpha")
    _need(alpha.get("schema") == "maya_cc_renderman_alpha_capability_v1",
          "alpha: bad schema")
    _need(alpha.get("renderer") == "renderman"
          and alpha.get("maya_version") == "2027", "alpha: identity mismatch")
    _need((alpha.get("capability") or {}).get("supported") is False,
          "alpha: capability must be false")
    _need((alpha.get("capability") or {}).get(
        "public_predict_alpha_supported") is False,
        "alpha: predict alpha support must be false")
    ports = alpha.get("port_checks") or {}
    _need(ports.get("cc_resultA_exists") is False
          and ports.get("cc_inputAlpha_exists") is False
          and ports.get("cc_outAlpha_exists") is False
          and ports.get("file_outAlpha_exists") is True,
          "alpha: port checks inconsistent")
    attempts = alpha.get("connection_attempts") or {}
    for key, expected in (
            ("color_to_cc", True), ("cc_to_mat", True),
            ("alpha_to_cc_inputRGB", False),
            ("alpha_to_cc_nonexistent", False),
            ("alpha_to_mat_emitColor", False),
            ("alpha_to_mat_presence", True)):
        _need((attempts.get(key) or {}).get("connected") is expected,
              "alpha: connection %s mismatch" % key)
    probe = alpha.get("rgba_texture_render_probe") or {}
    _need(probe.get("cells_file") == "data/render/renderman_maya2027_alpha_cells.json",
          "alpha: cells file mismatch")
    alpha_cells = data_dir / "renderman_maya2027_alpha_cells.json"
    _need(_sha256(alpha_cells) == probe.get("cells_sha256"),
          "alpha: cells sha256 mismatch")
    _need((probe.get("rendered_alpha_channel") or {}).get(
        "zero_alpha_pixels_all_on_outer_one_pixel_frame") is True,
        "alpha: border alpha observation missing")
    _need((probe.get("rendered_alpha_channel") or {}).get(
        "interior_non_one_alpha_pixels") == 0,
        "alpha: interior alpha must be 1")
    for cid, constancy in (probe.get("case_rgb_constancy") or {}).items():
        _need(float(constancy.get("max_span", 1.0)) <= 1e-6,
              "alpha: RGB varied across alpha patches in %s" % cid)
    _need(registry.get_registry().supports_alpha("renderman") is False,
          "alpha: registry still declares alpha supported")
    cells = _load_json(alpha_cells, "alpha.cells")
    for cid in cells["case_ids"]:
        _sample_means(cells, cid, "alpha/%s" % cid, set(cells["case_ids"]))
    return {
        "capability_supported": False,
        "public_predict_alpha_supported": False,
        "file_out_alpha_connectable_to_inputMask": True,
        "file_out_alpha_connectable_to_inputRGB": False,
        "rgba_texture_alpha_effect_on_rgb": False,
        "interior_output_alpha": 1.0,
        "border_zero_alpha_pixels": \
            probe["rendered_alpha_channel"]["zero_alpha_pixels"],
        "verified": True,
    }


def validate_renderman_data(data_dir=None):
    """Validate and replay tracked RenderMan real Maya 2027 evidence."""
    data_dir = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
    _need(data_dir.is_dir(), "RenderMan data directory not found: %s" % data_dir)
    experiment_path = data_dir / "renderman_maya2027_experiment.json"
    _need(experiment_path.is_file(), "missing experiment metadata")
    experiment = _load_json(experiment_path, "experiment")
    _need(experiment.get("schema") == "maya_cc_renderman_experiment_v1",
          "experiment: bad schema")
    _need(experiment.get("renderer") == "renderman"
          and experiment.get("maya_version") == "2027"
          and experiment.get("actual_maya_version") == "2027"
          and experiment.get("maya_version_verified") is True,
          "experiment: Maya 2027 verification metadata mismatch")
    _need((experiment.get("license") or {}).get("valid") is True
          and (experiment.get("license") or {}).get("is_ncr") is True,
          "experiment: NCR license metadata missing")
    datasets = experiment.get("datasets")
    _need(isinstance(datasets, list) and len(datasets) == 7,
          "experiment: expected 7 datasets")
    datasets_out = [_validate_cells_dataset(data_dir, entry, index)
                    for index, entry in enumerate(datasets)]
    _need(experiment.get("alpha_capability_file")
          == "data/render/renderman_maya2027_alpha_capability.json"
          and experiment.get("mapping_file")
          == "data/render/renderman_maya2027_mapping.json",
          "experiment: extension metadata links mismatch")
    markers = (experiment.get("checks") or {}).get("render_log_markers")
    _need(isinstance(markers, dict) and markers
          and all(value is False for value in markers.values()),
          "experiment: clean log marker metadata missing")
    mapping = _validate_mapping(data_dir, experiment)
    alpha = _validate_alpha(data_dir, experiment)
    return {
        "schema": SCHEMA,
        "scope": {
            "renderer": "renderman",
            "renderers": ["renderman", "arnold", "redshift", "vray"],
            "maya_version": "2027",
            "threshold": THRESHOLD,
            "pass_rule": "per-patch per-channel absolute error <= 0.05 inclusive on raw unrounded mean_rgb",
            "historical_152_replay_scope_unchanged": True,
            "real_render_cells_only": True,
            "model_predictions_not_used_as_measurements": True,
        },
        "datasets": datasets_out,
        "mapping": mapping,
        "alpha_capability": alpha,
        "experiment_verified": True,
    }


def _write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(obj, handle, indent=2)
        handle.write("\n")


def write_evidence_export(out_dir, data_dir=None):
    """Write independent RenderMan validation artifacts; historical files untouched."""
    data_dir = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
    summary = validate_renderman_data(data_dir)
    out_dir = Path(out_dir)
    _write_json(out_dir / "renderman_validation.json", summary)
    experiment = _load_json(data_dir / "renderman_maya2027_experiment.json", "experiment")
    mapping = _load_json(data_dir / "renderman_maya2027_mapping.json", "mapping")
    names = {
        "renderman_maya2027_experiment.json",
        "renderman_maya2027_mapping.json",
        "renderman_maya2027_alpha_capability.json",
        "synthetic_cc24.json",
    }
    for entry in experiment.get("datasets", []):
        for key in ("file", "cases_file", "palette_file"):
            names.add(Path(entry[key]).name)
    for info in (mapping.get("source_cells") or {}).values():
        for key in ("cells_file", "cases_file"):
            names.add(Path(info[key]).name)
    source_files = []
    for name in sorted(names):
        path = data_dir / name
        _need(path.is_file(), "missing RenderMan source data file %s" % name)
        source_files.append({
            "path": "data/render/" + name,
            "bytes": path.stat().st_size,
            "sha256": _sha256(path),
        })
    output_path = out_dir / "renderman_validation.json"
    manifest = {
        "schema": "cc_lab_renderman_validation_export_v1",
        "scope": "independent RenderMan real Maya 2027 validation extension; leaves historical 5-file export and 152-link manifest untouched",
        "sources": source_files,
        "outputs": [{
            "path": "renderman_validation.json",
            "bytes": output_path.stat().st_size,
            "sha256": _sha256(output_path),
        }],
        "mapping_summary": summary["mapping"],
    }
    _write_json(out_dir / "renderman_validation_manifest.json", manifest)
    return {
        "output": "renderman_validation.json",
        "manifest": "renderman_validation_manifest.json",
        "sources": len(source_files),
        "datasets": len(summary["datasets"]),
        "mapping_links": summary["mapping"]["links"],
        "mapped_pass": summary["mapping"]["mapped_pass"],
        "rejected_fail": summary["mapping"]["rejected_fail"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -B -m cc_lab.renderman_validation",
        description=(
            "Validate tracked RenderMan real Maya 2027 validation/cross-render "
            "evidence and recompute six-direction conversion scores."),
    )
    parser.add_argument("--data-dir", default=None,
                        help="optional RenderMan data directory (default: data/render)")
    parser.add_argument("--json", action="store_true",
                        help="pretty-printed JSON summary")
    args = parser.parse_args(argv)
    try:
        summary = validate_renderman_data(args.data_dir)
    except RendermanValidationError as exc:
        print("cc_lab.renderman_validation: error: %s" % exc, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        print(json.dumps(summary, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
