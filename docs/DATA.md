# Evidence Dataset Guide (data/)

[English](DATA.md) | [简体中文](DATA_zh.md)

This directory organizes authoritative evidence from the read-only historical archive (`.local/archive/`, baseline `ee28f4c`) into readable, complete and reproducible English CSV/JSON datasets. `data/render/` contains render experiment cases and palette metadata used by `cc_lab.render` (see [RENDERING.md](RENDERING.md)); the curated datasets below do not write the archive, do not write baseline product code, and do not invoke Maya/rendering/network.

## Files and scale

| File | Scale | Content |
|---|---:|---|
| `mapping.csv` | 48 rows | 48 unique ordered mode pairs (6 directions: 4+4+4+16+4+16), including 10 modebridge controlled supplement cells; text fields preserved completely |
| `compatibility.csv` | 790 rows | 336 common parameter rows (48×7: gain/offset/gamma/contrast/contrast_pivot/saturation/hue) + 435 source extra control rows + 19 target-only rows; complete text or `ref:D####` shared definition references |
| `native.json` | 3 nodes / 122 attributes | `aiColorCorrect` 40 + `RedshiftColorCorrection` 24 + `VRayColorCorrection` 58; Maya 2024 native attribute read-only inventory |
| `production.csv` | 152 rows | All production `planned_ok` links, 608 link×dataset rows all with `eval_status=ok`; chart/validation and HDR/negative MaxAE, `<=0.05` inclusive yes/no flags and failure causes |
| `caveats.json` | — | Evidence scope, caveat code legend (`A`–`H`), `definition_refs` notes and 484 shared `definitions` |
| `manifest.json` | — | Baseline, export notes, read-only archive input relative paths/SHA-256/byte counts and output file hashes/bytes/counts (including shared definition count) |

Data files total about 1.95 MB (1,948,239 bytes, excluding tests/scripts/docs), all UTF-8, English content, LF line endings; published files contain no local absolute paths, user paths or repository root/output path prefixes. Archive directory/file names remain only as evidence reference names in text (such as `aimath`, `rescore/out/link_dataset_metrics.csv`); authoritative input relative paths, byte counts and SHA-256 are recorded in `manifest.json.inputs`.

## mapping.csv

Columns cover modes/switches/status, `applicability_class`, common parameter acceptance/rejection/disposition, formulas and boundaries, native mode semantics, interactions and mode conflicts, recommended actions, plus structured empirical metrics:

- Text fields preserve the complete archive `CC_MAPPING_MATRIX.csv` columns (only whitespace normalization and path-prefix normalization), no interaction paragraphs removed; every row's `pair_triple_interactions_order` retains the complete roundtrip/detour witness section.
- `primary_rescore_rows/scored/pass/fail/non_scored/unsupported_input/missing_source`: primary rescore scope counts (38 cells have rows; 10 modebridge cells have 0). Also `primary_rescore_worst_fail_*` / `worst_pass_*` (filled only when corresponding rows exist).
- `modebridge_*`: 10 controlled native `level`-only scalar gain/level supplement cells with `level_only_pass/total` (3/20 or 14/20), `worst_maxae`, `matched_readback_verified`, `extra_only_excluded`, `levels_tested`, `datasets_tested`, `by_level`, `scope_note`. Exactly 10 rows have `modebridge_supplement=yes`.
- `evidence_caveats`: each row carries exact evidence boundaries:
  - Primary scope: 111 accepted clean tags (campaign 71 + arnold 24 + closing 10 + quality_exact_fit 6); 3928 link×dataset rows = 3751 scored (1499 pass / 2252 fail) + 176 `unsupported_input` + 1 `missing_source_case`; `link_summary_rows=1114`.
  - Non-scored rows (`unsupported_input` / `missing_source_case`) never count as pass/fail; `exact_match` rows are fit parameter diagnostics only, not production acceptance.
  - Legacy pre-rescore scope is marked superseded (107 tags / 4016 rows), retained for audit only, not primary labels.
  - QC gate discrepancy is marked ambiguous: 4 tags (`cm_h_transfer_rs_e5ebd8_c01`, `cm_h_production_rs_10768b_c01`, `cm_n_production_rs_300a00_c01`, `cm_pr_fix5_rs_reg_612281_c01`) were accepted by primary rescore but quarantined by the legacy stricter `std>0.001` gate (`max_std` 0.001690423 / 0.004228485 / 0.002536771 / 0.001689598; `soft_rows_above_0p001` 1/2/2/1, all below dataset gates); both labels are preserved and failed tags were never approved.
  - The 10 modebridge rows additionally note: controlled native level-only scalar gain supplement (levels 0.5,1,1.25,2,4 × 4 datasets; 20 rows/cell; readback verified; accepted QC tags only; hue90/sat0p7 probe rows excluded), **not production conversion**, does not change blocked configuration status, no Arnold, no clamping, not extrapolated to untested controls; some levels measured fail.

## compatibility.csv

Unique by `compat_id` (`C0001`–`C0790`); `row_kind` counts are strictly 336 / 435 / 19. Every pair has exactly one row per common parameter (336 unique quadruples). All rows (common parameters, source extra controls, target-only capabilities) provide complete fields with no sentence/number/trailing `...` truncation (only legitimate mathematical ellipses in archived formulas such as `max(curve(...),0)` remain):

- Formulas and conditions: `source_formula` (complete `source_decode_formula`), `target_formula` (complete `target_encode_formula`), `formula_and_conditions` (complete `mathematical_candidate_formula_and_conditions`), `boundaries_short` (complete `approximations_and_boundaries`). `target_formula` has been checked row by row against the archive: parenthetical semantics of extra controls (such as `Standard clamp vs Advanced preclamp`) and TARGET_SIDE notes are retained without regex bracket stripping/sentence filtering; path cleaning only normalizes archive directory prefixes and preserves channel notation `R/G/B`.
- Guards and rejection reasons: `current_config_status`, `issue_codes` (complete `current_config_issue_codes`), `guards_and_rejection_reasons` (complete `rejection_reasons`), `mathematical_candidate_status`.
- Range and domain: `source_native_name`, `source_native_type_and_domain`, `target_native_name`, `target_native_type_and_domain`, `valid_range_short` (complete `valid_range`, including all SOURCE/TARGET/CFG_SRC/CFG_TGT/MEASURED_ENVELOPE/OUTSIDE_VERIFIED sections).
- Evidence and measurements: `evidence_short` (complete `evidence_level`), `empirical_scoring_short` (complete `empirical_cross_scoring`), `measured_errors_short` (complete `measured_errors`), `recommended_action_short` (complete `recommended_action`, retaining the `Keep current config action:` prefix). Common parameter row empirical counts come from primary rescore; extra control rows explicitly state conversion scores only common parameters, not extra controls, without fabricating pass/fail; the 70 common parameter rows of the 10 modebridge cells retain `direct_mode_gain_supplement` records (10 gain rows carry `level_only_pass=3/20` or `14/20`) and `caveat_codes` include `F`.
- `caveat_codes`: semicolon-separated short codes mapping to `caveats.json.codes`: `A` primary scope, `B` legacy superseded, `C` QC ambiguous, `D` non-scored neutral, `E` exact diagnostic, `F` modebridge level-only non-production, `G` extra control unmodeled/non-scored, `H` target-only capability not link cell.

Shared definition deduplication: to avoid boilerplate from repeated long text across 790 rows, complete text values with length ≥ 80 and occurrence ≥ 4 are stored once in `caveats.json.definitions` as `D0001`–`D0484`; corresponding `compatibility.csv` cells contain explicit `ref:D####` references (currently 7231 reference cells). Other cells carry complete inline text. `caveats.json.definition_refs` records prefix, format, resolution location, rule and applicable fields; resolved reference text equals archive source fields exactly (after whitespace/path-prefix normalization). `manifest.json.outputs` records the `definitions` count.

## native.json

`schema=maya_cc_native_registry_v1`, `baseline_commit=ee28f4c`, records all 122 attributes of the three Maya 2024 nodes (including inherited attributes). Each attribute has fixed fields:

- `query_type` / `getattr_type`, `flags` (`is_inherited_base`, `is_swatch_control`, `readable`, `writable`, `connectable`, `keyable`, `hidden`, `used_as_color`, `used_as_filename`, `multi`, `storable`, `internal`), `range` (`hard_min`/`hard_max`/`soft_min`/`soft_max`, or `null`), `enum` (`id_to_label`/`labels`/`contiguous_from_zero`/`raw_list`, or `null`), `parent`/`children`.
- Defaults are explicitly separated: `default_effective` (fresh node actual getAttr value) versus `default_declared` (`listDefault`); `default_mismatch=true` means they differ. Key examples: Redshift `updatedMode` effective `true` vs declared `0.0`; VRay `outColor` effective `[0,0,0]` vs declared `[0.5,0.5,0.5]`; Arnold `contrastPivot` effective/declared `0.18000000715255737`.
- Roles and config references: `role`, `config_references` (from native role classification and config references). Node level also has plugin/version, config file basename, `mode_switch_groups` / `mode_switch_attributes` (Redshift: `xsiMode`, `updatedMode`; VRay: `lightness_mode`, `adv_exposure_mode`, `rgb_flags`→`adv_use_red/green/blue`; Arnold none), mode combination count and `config_contract` (declared renderer/input/output/target_modes).
- Top level contains Maya/API versions, plugin versions, `common_parameters_config`, enum parsing note and evidence policy: native attribute metadata/readback only, not render or pixel evidence.

## production.csv

- Covers all 152 unique `link_id` (`source_group=production`, `link_variant=production`, `source_plan_status=planned_ok`) sorted by unique id; includes `pair_id`, `direction`, source/target renderer/id/mode/attrs, `common_params`, `threshold=0.05`.
- Numeric columns are unrounded linear ACEScg `mean_rgb` `MaxAE` (source string precision retained): `colorchecker_max_abs_error`, `validation_regular_max_abs_error`, plus `hdr_*`, `negative_*`.
- yes/no flags use `MaxAE <= 0.05` inclusive: `colorchecker_pass_0p05`, `validation_regular_pass_0p05`, `hdr_pass_0p05`, `negative_pass_0p05`, `both_cc_and_reg_pass_0p05`; `outcome` is `pass`/`fail`.
- Counts (verified value-by-value against `audit48/failures.csv`, zero error): CC 111 yes / 41 no; validation 104 / 48; HDR 93 / 59; negative 13 / 139; **CC+validation both pass 104, fail 48**.
- Only failing rows populate `cause_code`, `cause_class`, `contract_class`, `cause`, `trigger_values`, `alt_control`, `alt_*_max_abs_error`, `proposed_option`; passing rows leave them empty. Failure cause counts: `rs_legacy_hsl_level` 24, `negative_offset_clamp` 8, `negative_gain_clamp` 6, `contrast_negative_clamp` 6, `contrast_clamp_marginal_tolerance` 4. The final 4 REG MaxAE values are `0.05000000074505806`, strictly above threshold (inclusive rule still counts failures) while CC passes, a float32 numeric boundary not to be conflated with strong semantic failures.

## Provenance, reproduction and tests

- Authoritative read-only inputs (`manifest.json.inputs` records relative paths, byte counts, SHA-256): `CC_MAPPING_MATRIX.csv`, `CC_PARAMETER_COMPATIBILITY.csv`, `CC_NATIVE_ATTRIBUTES.json`, `rescore/out/link_dataset_metrics.csv`, `audit48/failures.csv`. `manifest.json.outputs` records hashes, byte counts and counts of `mapping.csv`, `compatibility.csv`, `native.json`, `production.csv`, `caveats.json`, plus `export_notes` (complete fields, path normalization, shared definition reference rule).
- Export command (defaults to reading `.local/archive`, writing `outputs/export`, never archive/baseline):
  ```powershell
  python -B tools/export_evidence.py
  python -B tools/export_evidence.py --archive <archive-dir> --out <output-dir>
  ```
  Script uses Python 3.10+ stdlib and writes deterministic LF/UTF-8; refuses writing when `--out` is inside the archive; export assertions verify 48/790(336+435+19)/122/152(104 pass + 48 fail) counts, failure set consistency and non-empty complete fields, and generate shared `definitions`. Complete-field export maps source fields with whitespace/path-prefix normalization and performs no sentence/number truncation or bracket-stripping filtering in the export pipeline.
- Re-exporting to a temporary location and comparing with `data/`: after running `--out <temp-dir>`, compare SHA-256/bytes of `mapping.csv`, `compatibility.csv`, `native.json`, `production.csv`, `caveats.json`, `manifest.json`; verified byte-identical to corresponding `data/` files (`manifest.json` output hashes also match `data/` files).
- Tests (no archive needed): `python -B -m unittest discover -s tests -p "test_evidence.py"` (or `python -B -m unittest tests.test_evidence`); 8 unittest tests verify mapping 48 rows/10 modebridge/complete interaction witness, compatibility 790 rows and 336+435+19, complete non-empty fields without trailing `...`/non-formula ellipsis truncation, all `ref:D####` resolvable with no unused definitions, target/source formulas retaining parentheses and `R/G/B` notation, valid caveat codes, native 122 attributes and key defaults/switches/ranges, production 104/152 pass/48 fail and cause counts, manifest hashes/counts and forbidden path patterns.

## Known limitations

- The datasets are a **deterministic curated export** of archive evidence: text fields retain complete content but apply whitespace normalization, archive path-prefix normalization (removing repository root/archive root prefixes, retaining relative evidence names) and explicit shared definition references for repeated long text; verbatim originals remain in the read-only archive. No re-rendering, no Maya launch and no customer asset validation were performed.
- Archive texts marked as non-exhaustively verified, approximate or questionable (such as `formula symbolic`, `not exhaustively verified`, `?`) are preserved verbatim and must not be treated as production conversion commitments; target-only/blocked/unmodeled semantics remain in corresponding columns and `caveats.json`.
- The 4 QC discrepancy tags' ambiguity in `primary_scope` is preserved without silently promoting or hiding; legacy pre-rescore numbers are audit background only and not primary scope.
- `data/render/` is outside this evidence dataset scope and is not modified by the evidence export workflow.
