"""Standalone raw scene-linear RGB scoring."""
from __future__ import annotations
import argparse, json, math, sys
from pathlib import Path

THRESHOLD = 0.05
P95_QUANTILE = 0.95
P95_METHOD = "linear interpolation between closest ranks over flattened abs RGB channel errors"
SCHEMA = "cc_lab_score_v1"
TOP_KEYS = {"description", "threshold", "observations", "comparisons"}
COMP_KEYS = {"name", "reference", "candidate"}


class ScoreError(ValueError):
    """Malformed input or invalid scoring request."""


def _need(ok, msg):
    if not ok:
        raise ScoreError(msg)


def _reject_constant(token):
    raise ScoreError(f"non-standard JSON constant {token!r}")


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ScoreError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def strict_loads(text):
    """Parse JSON rejecting duplicate keys and NaN/Infinity tokens."""
    _need(isinstance(text, str), "JSON input must be text")
    try:
        return json.loads(text, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except ScoreError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise ScoreError(f"malformed JSON: {exc}") from None


def load_json_file(path):
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        raise ScoreError(f"cannot read JSON file: {exc}") from None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ScoreError(f"JSON file is not UTF-8: {exc}") from None
    return strict_loads(text)


def _real(value, where):
    _need(not isinstance(value, bool) and isinstance(value, (int, float)), f"{where} must be a JSON number")
    result = float(value)
    _need(math.isfinite(result), f"{where} must be finite")
    return result


def validate_threshold(value):
    threshold = _real(value, "threshold")
    _need(threshold >= 0.0, "threshold must be non-negative")
    return threshold


def _rgb3(value, where):
    _need(isinstance(value, (list, tuple)) and len(value) == 3, f"{where} must be an RGB array of length 3")
    return (_real(value[0], f"{where}[0]"), _real(value[1], f"{where}[1]"), _real(value[2], f"{where}[2]"))


def validate_observation(value, name="observation"):
    _need(isinstance(value, dict) and value, f"{name} must be a non-empty object keyed by sample_id")
    samples = {}
    for sample_id, rgb in value.items():
        _need(isinstance(sample_id, str) and sample_id, f"{name} has an invalid sample_id")
        _need(sample_id not in samples, f"{name} has duplicate sample_id {sample_id!r}")
        samples[sample_id] = _rgb3(rgb, f"{name}[{sample_id!r}]")
    return samples


def percentile_linear(sorted_values, quantile=P95_QUANTILE):
    _need(bool(sorted_values), "percentile requires at least one value")
    count = len(sorted_values)
    if count == 1:
        return sorted_values[0]
    rank = quantile * (count - 1)
    lower, upper = int(math.floor(rank)), int(math.ceil(rank))
    if lower == upper:
        return sorted_values[lower]
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * (rank - lower)


def compute_metrics(reference, candidate, threshold=THRESHOLD):
    """Score raw RGB patch means: no clamping, bypass subtraction, or rounding."""
    threshold = validate_threshold(threshold)
    ref, cand = validate_observation(reference, "reference"), validate_observation(candidate, "candidate")
    if set(ref) != set(cand):
        only_ref, only_cand = sorted(set(ref) - set(cand)), sorted(set(cand) - set(ref))
        raise ScoreError(
            "sample_id sets differ" + (f"; missing candidate={only_ref[:3]}" if only_ref else "")
            + (f"; extra candidate={only_cand[:3]}" if only_cand else "")
        )
    errors, patch_errors = [], []
    worst_sample, worst_channel, worst_ae, worst_ref, worst_cand = None, 0, -1.0, None, None
    for sample_id in sorted(ref):
        patch_max = -1.0
        for channel, (a, b) in enumerate(zip(ref[sample_id], cand[sample_id])):
            ae = abs(b - a)
            errors.append(ae)
            patch_max = max(patch_max, ae)
            if ae > worst_ae:
                worst_ae, worst_sample, worst_channel = ae, sample_id, channel
                worst_ref, worst_cand = ref[sample_id], cand[sample_id]
        patch_errors.append(patch_max)
    channel_count, sample_count = len(errors), len(ref)
    ordered = sorted(errors)
    max_ae = ordered[-1]
    over_channels = sum(value > threshold for value in errors)
    over_patches = sum(value > threshold for value in patch_errors)
    return {
        "threshold": threshold, "sample_count": sample_count, "channel_count": channel_count,
        "max_abs_error": max_ae, "mae": sum(errors) / channel_count,
        "rmse": math.sqrt(sum(value * value for value in errors) / channel_count),
        "p95_abs_channel_error": percentile_linear(ordered), "p95_method": P95_METHOD,
        "over_threshold_count": over_patches, "over_threshold_ratio": over_patches / sample_count,
        "channel_over_threshold_count": over_channels,
        "channel_fraction_gt_threshold": over_channels / channel_count,
        "pass": max_ae <= threshold, "worst_sample_id": worst_sample,
        "worst_channel": worst_channel, "worst_channel_name": "RGB"[worst_channel],
        "worst_abs_error": worst_ae, "worst_reference_rgb": list(worst_ref),
        "worst_candidate_rgb": list(worst_cand),
    }


def validate_fixture(data, threshold_override=None):
    _need(isinstance(data, dict), "fixture root must be a JSON object")
    unknown = sorted(set(data) - TOP_KEYS)
    _need(not unknown, f"unknown fixture field(s): {unknown}")
    _need("description" not in data or isinstance(data["description"], str), "description must be a string")
    source_threshold = validate_threshold(data["threshold"]) if "threshold" in data else THRESHOLD
    threshold = validate_threshold(threshold_override) if threshold_override is not None else source_threshold
    raw_obs = data.get("observations")
    _need(isinstance(raw_obs, dict) and raw_obs, "observations must be a non-empty object")
    observations = {}
    for name, value in raw_obs.items():
        _need(isinstance(name, str) and name and name not in observations, "observation names must be unique non-empty strings")
        observations[name] = validate_observation(value, f"observations[{name!r}]")
    raw_comps = data.get("comparisons")
    _need(isinstance(raw_comps, list) and raw_comps, "comparisons must be a non-empty array")
    comparisons, names = [], set()
    for index, item in enumerate(raw_comps):
        _need(isinstance(item, dict) and set(item) == COMP_KEYS, f"comparisons[{index}] must have fields name, reference, candidate")
        name, ref_name, cand_name = item["name"], item["reference"], item["candidate"]
        _need(all(isinstance(v, str) and v for v in (name, ref_name, cand_name)), f"comparisons[{index}] names must be non-empty strings")
        _need(name not in names and ref_name in observations and cand_name in observations and ref_name != cand_name,
              f"comparison {name!r} has duplicate name or invalid observations")
        names.add(name)
        comparisons.append((name, ref_name, cand_name))
    return {"description": data.get("description"), "threshold": threshold, "observations": observations, "comparisons": comparisons}


def score_fixture(path, threshold_override=None):
    fixture = validate_fixture(load_json_file(path), threshold_override)
    results = []
    for name, ref_name, cand_name in fixture["comparisons"]:
        metrics = compute_metrics(fixture["observations"][ref_name], fixture["observations"][cand_name], fixture["threshold"])
        results.append({"name": name, "reference": ref_name, "candidate": cand_name, **metrics})
    return {
        "schema": SCHEMA, "threshold": fixture["threshold"],
        "pass_rule": "max_abs_error <= threshold inclusive on unrounded raw RGB patch means",
        "no_clamping": True, "no_bypass_subtraction": True,
        "comparison_count": len(results), "comparisons": results,
        "all_pass": all(item["pass"] for item in results),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -B -m cc_lab.score",
        description="Score raw scene-linear RGB patch observations against a reference.",
    )
    parser.add_argument("fixture", help="JSON fixture containing observations and comparisons")
    parser.add_argument("--threshold", type=float, default=None, help="Override the inclusive MaxAE limit (default: fixture threshold or 0.05)")
    args = parser.parse_args(argv)
    try:
        report = score_fixture(args.fixture, args.threshold)
    except ScoreError as exc:
        print(f"cc_lab.score: error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
