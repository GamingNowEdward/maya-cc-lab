# Raw Linear RGB Scoring and Offline Replay

[English](SCORING.md) | [简体中文](SCORING_zh.md)

## Scope

`cc_lab.score` and `cc_lab.replay` are implemented with Python 3.10+ stdlib, import no product code, execute no legacy research scripts and write neither the archive nor the source tree. `score` scores any two scene-linear RGB sample means per channel; `replay` recomputes production link metrics on the 24-patch chart and 400-sample regular datasets from raw `cells` in the read-only archive and compares them against the reference CSV. The official scoring rule is unrounded, unclamped raw RGB without bypass subtraction: per-channel absolute error `MaxAE <= 0.05` passes inclusively.

## Command line

```text
python -B -m cc_lab.score --help
python -B -m cc_lab.score examples/saturation.json
python -B -m cc_lab.score examples/saturation.json --threshold 0.05
python -B -m cc_lab.replay --archive .local/archive
python -B -m cc_lab.replay --archive .local/archive --csv outputs/replay.csv
python -B -m cc_lab.replay --archive .local/archive --renderman
python -B -m cc_lab.renderman_validation
python -B -m cc_lab.cross_validation
python -B -m cc_lab.cross_scoring --json
python -B -m unittest discover -s tests
```

`--archive` defaults to `.local/archive`. `--csv` is written only when explicitly supplied; nothing is written by default, writing inside the archive directory is refused, and `outputs/` is already ignored by the repository. On success `score` prints `cc_lab_score_v1` JSON and `replay` prints a single-line compact `cc_lab_replay_v1` JSON; with `--renderman` it adds a separate `renderman_validation` key while all historical fields stay identical. `cc_lab.renderman_validation` is an independent stdlib validator/replayer for the tracked RenderMan real Maya 2027 datasets and six-direction cross-render cells (no archive needed; fails closed). Input errors, missing data, tampering or non-finite data are written to stderr with non-zero exit; stdout stays clean. Normal scoring returns 0 even when the threshold is not met; pass/fail is reported by `pass` / `all_pass`.

## score input file format

UTF-8 JSON (BOM allowed), strictly parsed: duplicate keys, `NaN`/`Infinity` constants, post-parse overflow non-finite numbers, booleans masquerading as numbers, numeric strings, wrong lengths and empty observation sets are rejected. Top-level fields are restricted to:

| Field | Required | Meaning |
| --- | --- | --- |
| `description` | No | String description |
| `threshold` | No | Non-negative finite threshold, default `0.05`; overridable by `--threshold` |
| `observations` | Yes | Non-empty object mapping names to observations |
| `comparisons` | Yes | Non-empty array; each item has only `name`, `reference`, `candidate` |

Each observation is a non-empty object mapping sample ids to `[R, G, B]` channel values. Sample ids must be non-empty strings and values finite real numbers (not restricted to `[0,1]`, no clamping). Comparison `name` values must be unique; `reference`/`candidate` must point to existing observations and cannot compare an observation with itself; both observations must have identical sample id sets.

`examples/saturation.json` comes from actual accepted raw production `cells`: Arnold p113 and Redshift p108 each compared against VRay p055 (0.7 saturation, level 2 direct substitution), raw `mean_rgb` for 24 ColorChecker patches with no rounding or processing. Against the archive's independent `recheck_raw_pairs.py` reference, the exact MaxAE values are `0.18605348382607784` and `0.1861565402568945` (8 decimal places `0.18605348`, `0.18615654`), both worst at sample `patch_r2_c3` channel 2 (B), and both fail under the 0.05 threshold. The 400-sample regular dataset is covered separately by `replay`, with corresponding reference MaxAE values `0.29153317166492343` and `0.2913417504169047`.

## score metrics and output

For every sample and channel compute `abs(candidate - reference)` and flatten all `channel_count = sample_count * 3` absolute errors:

- `max_abs_error`: maximum absolute channel error; `pass = max_abs_error <= threshold` inclusive.
- `mae`: arithmetic mean of absolute errors; `rmse`: square root of mean squared error.
- `p95_abs_channel_error`: after sorting, linear interpolation between adjacent ranks at `rank = 0.95 * (n - 1)`.
- `over_threshold_count` / `over_threshold_ratio`: patches with any channel strictly greater than threshold and their fraction of `sample_count`.
- `channel_over_threshold_count` / `channel_fraction_gt_threshold`: channels strictly greater than threshold and their fraction of `channel_count`.
- `worst_sample_id`, `worst_channel` (0/1/2), `worst_channel_name` (R/G/B): first position reaching maximum error while iterating sample ids and channels in ascending order; also `worst_abs_error`, `worst_reference_rgb`, `worst_candidate_rgb`.

Each comparison includes `name`, `reference`, `candidate` plus the fields above and `threshold`, `sample_count`, `channel_count`, `p95_method`. Top level includes `schema`, `threshold`, `pass_rule`, `no_clamping`, `no_bypass_subtraction`, `comparison_count`, `comparisons`, `all_pass`.

## replay input and validation

`replay` reads the archive root only, default `.local/archive`, and requires the following files to exist with strict structure:

1. `campaign/manifest.json`, `arncampaign/manifest.json`, `closing/manifest.json`: JSON arrays; each item has string `path`, `tag`, `renderer`, `dataset`, `group`, `status`. All manifest paths are globally unique; only entries with `group == "production"`, `status` in `accepted` or `clean`, and dataset in the two target datasets participate in raw file reads. Missing files, structural errors, duplicate paths and unknown renderer ids fail immediately. Acceptable renderer ids are queried from the renderer registry `replay` capability; the default configuration preserves the three historical ids `arnold`, `redshift`, `vray` (RenderMan is configured for render+predict only and is therefore excluded from historical archive replay; the independent extension is described below).
2. Archive `rescore/out/link_dataset_metrics.csv`: only rows with `source_group == "production"`, `link_variant == "production"`, `source_plan_status == "planned_ok"` and datasets `colorchecker` (24 samples) or `validation_regular` (400 samples) are used. Each row validates `direction == source_renderer->target_renderer`, empty `issue_reasons`, `eval_status == "ok"`, threshold `0.05`, consistent sample/channel counts, count ranges and finite numeric validity; each link must have both datasets with consistent metadata and no duplicate link/dataset row. `source_files_json` / `target_files_json` must each contain exactly one file object with `path` and 64-hex `sha256`; references for the same path must not conflict.
3. Raw files: resolve manifest paths to actual files under the archive. Path-prefix normalization happens only inside the archive: absolute paths, empty segments, `.`, `..`, drive letters and escapes are rejected; leading path segments are dropped in order and the first relative suffix that exists as a regular file inside the archive is used. No historical project prefix or machine absolute path is hardcoded. Validate CSV-referenced paths correspond to accepted production manifest entries with matching renderer/dataset; validate raw file byte SHA-256 matches the CSV; validate raw JSON `renderer`, `dataset_name`, `tag` match the manifest entry; validate `all_finite` and each cell's `finite`, `nan_count`, `inf_count` flags and three finite real `mean_rgb` channels. Duplicate manifest paths, duplicate normalized files, duplicate accepted cases, duplicate samples or missing required cases all fail. Files are read sequentially in manifest order; only required case sample means are retained and other large objects are released after reading, never loading the full archive at once.

## replay recomputation and results

For all 152 unique planned_ok production links, recompute `colorchecker` and `validation_regular` (304 link-dataset rows total) directly with `score.compute_metrics` and the formulas above, without clamping, bypass subtraction or rounding raw values. Then compare `max_abs_error`, `mae`, `rmse`, `p95_abs_channel_error`, `over_threshold_ratio`, `channel_fraction_gt_threshold` against the reference CSV (relative/absolute tolerance `1e-12 * max(1, |a|, |b|) + 1e-15`) and compare patch/channel/over-threshold counts and `pass` flags exactly; the reference worst sample and channel must exist in raw samples and their error must equal recomputed MaxAE. Any deviation, missing data, non-finite value, tampering or count mismatch fails closed.

Actual recomputation on the current archive: `colorchecker` has 111 pass and 41 fail out of 152; `validation_regular` has 104 pass and 48 fail out of 152. By link, both-pass (`both_pass`) is 104; at least one fails (`failed_any = links - both_pass`) is 48; both fail (`failed_both`, explicitly counted per link for both datasets) is 41; the remaining 7 are mixed (`colorchecker` passes while `validation_regular` fails). Note 48 means "at least one fails", not "both fail": the 48 `validation_regular` failures happen to contain all 41 `colorchecker` failures plus 7 mixed failures, so its failure count equaling `failed_any` is only set inclusion and must not be read as both datasets failing for all 48. All six directions (`arnold->redshift` 14, `arnold->vray` 38, `redshift->arnold` 23, `redshift->vray` 18, `vray->arnold` 45, `vray->redshift` 14) match reference for per-dataset pass/fail, `both_pass`/`failed_both`/`failed_any` totals, all `delta` values are 0, and maximum absolute metric difference from reference is 0. Output JSON contains:

- `schema`, `scope` (sample counts of both datasets, threshold, P95 quantile, inclusive per-channel MaxAE rule, no-clamping/no-bypass flags) and `score_schema`.
- Overall `links`, `both_pass`, `failed_both`, `failed_any`, matching `reference` values and `delta` (differences for links, both-pass, both-fail, failed-any).
- `datasets`: per-dataset row counts, `pass`/`fail`, `reference` and `delta`.
- `directions`: per-direction link counts, per-dataset `pass`/`fail`, `both_pass`/`failed_both`/`failed_any`, `reference` totals and `delta`.
- `max_metric_abs_delta` (max absolute difference of six float metrics against reference), `reference_match`, `csv_written`.

Optional CSV rows correspond one per link-dataset; columns in order are `link_id, direction, dataset, source_renderer, source_id, target_renderer, target_id, sample_count, channel_count, max_abs_error, mae, rmse, p95_abs_channel_error, over_threshold_count, over_threshold_ratio, channel_over_threshold_count, channel_fraction_gt_threshold, pass, worst_sample_id, worst_channel` plus `delta_*` for the six float metrics (recomputed minus reference).

CLI enforces validation of 152 unique links, 104 both-pass and 48 failed-any by default; `replay()` keeps the `expected_fail` parameter name for validating `failed_any`, which can be passed expected values for tests or reuse.

### Independent RenderMan validation replay (`--renderman` / `cc_lab.renderman_validation`)

`python -B -m cc_lab.renderman_validation` is a standalone stdlib tool that validates the tracked RenderMan real Maya 2027 extension under `data/render/` without needing `.local/archive` or numpy: it verifies seven dataset files' SHA-256/case counts/24-patch finite cells/max_std, cases/palette hashes, experiment license/Maya 2027/log-marker metadata, alpha capability metadata and the `renderman_maya2027_mapping.json` cross-render mapping. It recomputes all **42 directed links** from the real extracted cross-render cells in `{renderman,arnold,redshift,vray}_maya2027_mapping_cells.json` with `cc_lab.score.compute_metrics` using the same inclusive `MaxAE <= 0.05` rule, compares every metric field/worst sample/pass flag against the stored measured scores, and enforces **34 mapped links pass and 8 rejected links fail** (RenderMan↔Arnold 6 pass + 2 rejected, RenderMan↔Redshift 4 + 1, RenderMan↔V-Ray 7 + 1 per direction). Any missing/tampered/non-finite/expected-mismatch data fails closed with non-zero exit. Its output schema is `cc_lab_renderman_validation_v1` with `datasets` (7 verified), `mapping` (42/34/8, `all_measured_match=true`, directions), `alpha_capability`, `experiment_verified` and `scope` (real render cells only, model predictions not used as measurements, historical 152 baseline unchanged).

`python -B -m cc_lab.replay --archive .local/archive --renderman` first performs the unchanged historical 152-link replay (104 both-pass, 48 failed-any, 41 failed-both, `reference_match=true`, `delta=0`) and then appends the validated summary as a top-level `"renderman_validation"` key; historical fields and CSV writing are unaffected. Model-predicted cells are never substituted for the real observed cross-render cells.

### Independent 12-direction cross-study replay (`cc_lab.cross_validation` / `cc_lab.cross_scoring`)

`python -B -m cc_lab.cross_validation` is an independent stdlib validator/replayer for `data/render/cc_cross_*` (no archive, Maya, numpy or `outputs/` needed). It checks the hash/byte manifest of 15 files, schema/counts and pairwise disjoint colors of the 130/400/64/64 palettes, frozen-plan state (`parameters_frozen_for_real_render_validation`), training-only palette reference/no evaluation-palette leakage, direct-baseline replay from source attrs, 24-case per-renderer case-file regeneration, compact cell counts/finite values/artifact metadata, holdout bypass/repeat/neutral calibration and RenderMan half-float controls, sanitized render conditions (Maya 2027 verification, ACEScg/raw float EXR, camera calibration, license metadata/readbacks, clean log markers, recovered Redshift camera attempt marked unused), and recomputes all **216 measured links** (12 directions × 3 scenarios × 3 datasets baseline/fit) with `cc_lab.score.compute_metrics` and the same inclusive `MaxAE <= 0.05` rule (MaxAE/MAE/RMSE/P95/over-threshold counts/ratios, worst sample/channel/reference/candidate). Measured metrics carry basis `real_maya2027_render_cells_separate_source_and_target_renders`; the separate 72-link `theory_training` section (`forward_model_prediction_on_training_palette_not_render_measurement`) is compared against the frozen plan's predicted metrics and is never included in measured summaries. Missing, tampered, non-finite, locally pathed or prediction-substituted measured data fail closed with non-zero exit; `--json` pretty-prints the `cc_lab_cross_validation_v1` summary.

`python -B -m cc_lab.cross_scoring --json` is the reusable stdlib scoring entry point: it loads the tracked compact cells/frozen plan/palettes, recomputes controls and every measured link/summary, prints `fit_comparison` and per-dataset aggregates, and shares the same computation/verification helpers (`compute_controls`, `build_measured_links`, `build_scoring_document`, `verify_scoring_document`, `half_float_transfer`) with the validator. See [CROSS_CONVERSION.md](CROSS_CONVERSION.md) for results and [DATA.md](DATA.md) for fields.

## Limits and tests

Tests do not depend on archive presence: `tests/test_score.py` uses the tracked 24-patch example and synthetic boundary data; `tests/test_replay.py` constructs a minimal archive in a temporary directory containing all three renderers, both datasets (24 and 400 samples), three manifest states and failed/non-production distractor entries, covering normal recomputation, optional CSV, mixed pass/fail regression (distinguishing `failed_any` from `failed_both`), path-prefix normalization and escape rejection, missing/tampered/SHA mismatch/identity mismatch/non-finite/missing samples/duplicate paths/duplicate cases/reference mismatch/missing rows/count mismatch/CSV-write-inside-archive rejection and other fail-closed paths. `tests/test_renderman.py` covers the independent RenderMan validation replay/export extension, including tamper fail-closed (hashes, measured flags, alpha capability) and export manifest hashes. `tests/test_cross_conversion.py` covers the 12-direction study's scenario/baseline/direct-drop rules, 400-patch layout/extraction, landscape/portrait Redshift camera calibration, full tracked replay, CLI output and fail-closed tamper cases (manifest hash/byte, rehashed cells, rehashed baseline plan, prediction basis substituted into measured section, extra file, license metadata). Replay scope is limited to the two historical datasets and planned_ok production links in the reference CSV plus the optional RenderMan and all-direction cross-study extensions; it does not render, invoke Maya, use the network, modify the baseline or archive; results depend on archive manifest states/reference labels or tracked cross-study data, and missing/changed/tampered data must be treated as errors rather than silently ignored.
