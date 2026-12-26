# Key Findings: Arnold / Redshift / V-Ray / RenderMan Color Correction

[English](FINDINGS.md) | [简体中文](FINDINGS_zh.md)

This document summarizes the core conclusions of the standalone research repository. All measurements come from synthetic scenes and synthetic long charts; the product `materialConvert` baseline `ee28f4c` is untouched and this repository does not depend on it at runtime. Data fields and export are in [DATA.md](DATA.md), scoring/replay in [SCORING.md](SCORING.md), models and render tooling in [MODELS.md](MODELS.md) and [RENDERING.md](RENDERING.md), and vendor source boundaries in [evidence/sources.md](../evidence/sources.md).

## 1. Scope and experimental boundaries

- **Error definition:** scene-linear ACEScg (linear, not display-encoded) patch sampling-area mean RGB (`mean_rgb`, with no evaluation-side clamping) per-channel absolute error; per patch worst channel **`MaxAE <= 0.05` inclusive passes** (unrounded float comparison). `>0.05` counts only strictly greater than threshold. Redshift/V-Ray renderer output clamping is native behavior, not evaluation-side clamping.
- **Datasets:** 24-patch chart (`colorchecker`), 400 regular (`validation_regular`), high dynamic range (`hdr`), negative/low-saturation stress (`negative`). The main table summarizes only the first two; HDR/NEG are reported separately, never mixed or averaged.
- **Boundaries:** synthetic scenes/charts only; no customer scenes or assets; color management/sampling noise not verified in customer render pipelines; no color compensation or helper nodes; alpha verified only on file→CC→emission/scalar sink paths, not real material opacity/coverage compositing.
- **RenderMan scope:** the 152-link / 48-failure conclusions here cover the three historical renderers only. The separate RenderMan `PxrColorCorrect` Maya 2027 real validation (seven datasets: configured, semantics, masks, negative/HDR boundary, extreme half-float, limit probe and RGBA alpha probe), texture-path corrections, six-direction cross-render mapping with real scores, license scope and limits are in section 10, [RENDERING.md](RENDERING.md), [DATA.md](DATA.md), [MODELS.md](MODELS.md) and `data/render/renderman_maya2027_*`; they do not alter historical mapping/compatibility/native tables or the 152-link baseline.

## 2. Production `planned_ok` measurements: 152 links

Selected scope: `source_group=production`, `link_variant=production`, `source_plan_status=planned_ok`, aggregated by unique `link_id` gives **608 rows = 152 links × 4 datasets**, all with `eval_status=ok`, no missing/unsupported. Outside these 152 (`planned_with_issues`, `transfer`, `rsrisk` counterfactual, `alternative`, `exact_match` diagnostics) are not in this table.

| Direction | links | 24 chart pass/fail | 400 regular pass/fail | both pass | at least one fail | HDR pass/fail | NEG pass/fail |
|---|---:|---:|---:|---:|---:|---:|---:|
| arnold->redshift | 14 | 4 / 10 | 3 / 11 | 3 | 11 | 0 / 14 | 0 / 14 |
| arnold->vray | 38 | 34 / 4 | 32 / 6 | 32 | 6 | 32 / 6 | 0 / 38 |
| redshift->arnold | 23 | 17 / 6 | 17 / 6 | 17 | 6 | 14 / 9 | 2 / 21 |
| redshift->vray | 18 | 15 / 3 | 15 / 3 | 15 | 3 | 13 / 5 | 4 / 14 |
| vray->arnold | 45 | 32 / 13 | 30 / 15 | 30 | 15 | 30 / 15 | 3 / 42 |
| vray->redshift | 14 | 9 / 5 | 7 / 7 | 7 | 7 | 4 / 10 | 4 / 10 |
| **Total** | **152** | **111 / 41** | **104 / 48** | **104** | **48** | **93 / 59** | **13 / 139** |

- **104 pass, 48 fail** means passing both 24 chart and 400 regular; the 24 chart alone passes 111/152 and 400 regular alone passes 104/152.
- This is a selected audit slice that the planner marked `planned_ok` during production acceptance, **not an overall user failure rate**. The 48 "not both pass" links happen to equal the 48 failures of 400 regular (41 also fail the 24 chart, 7 pass chart but exceed threshold on 400 regular).

## 3. Attribution of the 48 failures

All 48 failures were `planned_ok` with readable/writable attributes and empty `issues=[]` at planning time; original attrs, planning targets, manifest admission/hashes and raw `mean_rgb` were checked consistently across all rows (608 rows, 0 verification errors).

| Cause code | Count | Direction distribution (AI→RS / AI→VR / RS→AI / RS→VR / VR→AI / VR→RS) | Class / contract |
|---|---:|---|---|
| `rs_legacy_hsl_level` | 24 | 10 / 0 / 4 / 3 / 0 / 7 | Semantic difference; positive parameters, within contract |
| `negative_gain_clamp` | 6 | 1 / 1 / 2 / 0 / 2 / 0 | Guard gap; negative gain violates non-negative output contract |
| `negative_offset_clamp` | 8 | 0 / 1 / 0 / 0 / 7 / 0 | Guard gap; negative offset/brightness |
| `contrast_negative_clamp` | 6 | 0 / 2 / 0 / 0 / 4 / 0 | Semantic difference; negative output clamping (strong violation) |
| `contrast_clamp_marginal_tolerance` | 4 | 0 / 2 / 0 / 0 / 2 / 0 | Numerical threshold boundary (barely over `0.05`) |
| **Total** | **48** | **11 / 6 / 6 / 3 / 15 / 7** | 30 semantic + 14 guard gaps + 4 boundary |

Failures by direction:

| Direction | failures | Cause codes (count) |
|---|---:|---|
| arnold->redshift | 11 | `rs_legacy_hsl_level`=10; `negative_gain_clamp`=1 |
| arnold->vray | 6 | `contrast_clamp_marginal_tolerance`=2; `contrast_negative_clamp`=2; `negative_gain_clamp`=1; `negative_offset_clamp`=1 |
| redshift->arnold | 6 | `rs_legacy_hsl_level`=4; `negative_gain_clamp`=2 |
| redshift->vray | 3 | `rs_legacy_hsl_level`=3 |
| vray->arnold | 15 | `negative_offset_clamp`=7; `contrast_negative_clamp`=4; `contrast_clamp_marginal_tolerance`=2; `negative_gain_clamp`=2 |
| vray->redshift | 7 | `rs_legacy_hsl_level`=7 |

### 3.1 Redshift `default` legacy `level` (24, primary risk)

- Redshift `updatedMode=false` (`default`/legacy) `level` first clips RGB to `[0,1]`, then multiplies HSL lightness `L*=level` (no upper clamp); `updatedMode=true` is linear RGB multiplication. Current config maps `gain` in both modes to scalar `level` without an `algorithm` field, so the planner treats legacy `level` as linear RGB gain and outputs `planned_ok`.
- All 24 are normal positive `level` (0.5, 2, 10, 12, 1024, 1.25, etc.) failing on clean chart and 400 regular. Example: `vray:p056 -> redshift:p111` (`adv_brightness=2 -> level=2, updatedMode=false`) 24 chart `MaxAE=0.464003`, 400 regular `1.000243`, HDR `14.999985`.
- **Same-signal `updated` plain render controls** (not planner-written, production raw cases) exist for 15 of the 24 (`p112`:8, `p099`:3, `p102`:3, `p105`:1), chart and 400 regular 15/15 ≤0.05; the remaining 9 lack same-value plain controls, so `updated` cannot be claimed proven to fix them. `updated` controls still fail all NEG and level 10/12 HDR, so do not extrapolate to all-dataset fixes.
- **`rsrisk` V-Ray→Redshift counterfactual** (`alternative updated` policy hypothesis only, not current production write): 24 chart 6/15 → 15/15; 400 regular 4/15 → 15/15; HDR 1/15 → 10/15; NEG 1/15 → 1/15. Regular/chart improve significantly, but HDR/negative still fail.
- **Status:** current production `target_modes=["default"]`, but fresh node is actually `updatedMode=True`; switching target is a pending product decision. Switching requires config/mode-selection strategy changes and full pixel regression; adding `updated` to `target_modes` alone is not a claimed fix.

### 3.2 Negative-parameter guard gaps (14) and contrast negative-output clamp (10)

- **Negative gain 6 cases:** `multiply`/`level`/`adv_brightness` negative (such as `-1`, `-0.5`, `-10`), beyond non-negative gain contract; Arnold keeps negative outputs while V-Ray/Redshift finally clamp to 0. Example CC white patch Arnold output `-0.879` vs target `0` (MaxAE 0.883789). `updated` also lower-clamps and cannot fix the sign.
- **Negative offset/brightness 8 cases:** Arnold `add=-0.2` vs V-Ray `adv_offset=-0.2`, or V-Ray negative `adv_offset`/`brightness` vs Arnold; source outputs negative while target clamps 0. Example dark patch source `-0.168536` vs 0 (CC 0.168536), 400 regular minimum about `0.2`. This is a contract guard/reporting gap; add source-side range guard/blocking, not compensation nodes.
- **`contrast_negative_clamp` 6 cases:** linear contrast (pivot=0.5) equations agree, non-negative output samples error about `1e-6`; failures come from V-Ray Standard output `max(z,0)` clipping negative values whereas Arnold keeps negative intermediates. Strong counterexamples CC `0.202805`–`0.437073`, 400 regular `0.25`–`0.5` (dark patch/zero-channel inputs).
- **`contrast_clamp_marginal_tolerance` 4 cases:** `AI p014/p016 (add=0.2, contrast=1.5 [+hue90]) ↔ VR p087/p089`; 400 regular `MaxAE = 0.05000000074505806`, only `7.45e-10` over `0.05` (float32 boundary). Strict rule still counts failures; explicitly adopting tolerance would reduce substantive failures to 44, but must be written into acceptance rules and tests, never silently relaxed.

### 3.3 Difference from extra controls

Arnold `invert`/`mask`/`alpha*`, V-Ray `hue_tint`/`tint_strength`/`rewire_*`/`adv_use_*`/`adv_rgb_*`/non-1 `adv_base`/`printer per`, etc. are outside the seven-parameter config; when source-side non-neutral they are currently **silently dropped** (path experiments: 69 unique scenarios/276 rows). They are **not** within the 48 `planned_ok` failures because the planner never treated them as convertible parameters; they need separate non-neutral detection + WARN/blocking and should not be mixed into the 48 bug count.

## 4. Pure saturation comparison: A/RS S=0.7, L=2 vs V-Ray

Independent recomputation from accepted production raw render cell `mean_rgb` for direct plain controls (not reading score results, not planner-written):

| Comparison | Source native settings | Target native settings | 24 chart MaxAE | 400 regular MaxAE | Result |
|---|---|---|---:|---:|---|
| arnold->vray | `p113` Arnold: `multiply=[2,2,2], saturation=0.7` | `p055` V-Ray: `advanced_gain`, `adv_brightness=2`, `saturation=-0.3` (plus-one nominal S=0.7) | 0.18605348 | 0.29153317 | FAIL |
| redshift->vray | `p108` Redshift: `updatedMode=true`, `level=2`, `saturation=0.7` | `p055` V-Ray same as above | 0.18615654 | 0.29134175 | FAIL |
| redshift->arnold | `p108` Redshift same as above | `p113` Arnold same as above | 0.00579536 | 0.00086688 | PASS |

- The first two pairs are "simple matched direct substitution" plain render controls: V-Ray `midpoint_scale` pivots at `(max+min)/2`, Arnold/Redshift-updated `hsv_scale` pivots at `V=max`; even nominal `S=0.7` and gain 2 differ by `0.186/0.292`, far above `0.05`. Only same-pivot `Redshift(updated) → Arnold` (`S∈[0,1]`) passes (`0.00580/0.00087`).
- The current planner reports `unsupported_algorithm` and skips non-neutral Arnold/Redshift→V-Ray saturation (`planned_with_issues`), a measurement-backed rejection; JSON edits cannot open it without generic algorithm conversion code and new render/chart acceptance. **Do not use extra compensation nodes.**
- Only 3 pure saturation links were written as `planned_ok`, all `redshift->arnold` (`p108→p113`, `p117→p118`, `p118→p119`), both chart/400 pass; mixed hue/gamma/contrast probes (such as `tr_mixed_l2_s0p7_h90`, `p078→p056`, `p057/p058`) are separated from pure saturation evidence and not used for this conclusion.
- **Reverse solvability ≠ forward pixel equivalence:** inverse recipes/parameter recovery in the model domain only determine representable domains and rejection reasons, not cross-renderer forward pixel equivalence or bidirectional losslessness.

## 5. Formulas, order and valid ranges

Full executable models are in [MODELS.md](MODELS.md); below are compact formulas used to determine mapping ranges. All color math operates in scene-linear RGB.

### 5.1 Arnold `aiColorCorrect` (no mode switches)

```
1. invert:     x = 1 - x                               (default False; no clamp)
2. gamma:      x = x > 0 ? x ** (1/gamma) : x          (default 1; non-positive pass through)
3. saturation: HSV: V=max, S'=clamp(S*saturation,0,1)  (default 1; keep H)
4. hueShift:   HSV hue rotation in turns (+1=360°)     (default 0)
5. contrast:   x = contrast * (x - P) + P              (default 1; P=contrastPivot, fresh≈0.180000007)
6. gain:       x = x * (2 ** exposure) * multiply      (default exposure=0, multiply=[1,1,1])
7. add:        x = x + add                             (default [0,0,0], per channel)
8. mask:       out = original + mask * (x - original)  (default 1; original is input before invert)
```

Measured order is saturation → hue; contrast does not clamp negatives; add after gain does not clamp. Model validated envelope: `gamma∈[0.25,4]`, `contrast∈[0,3]`, `contrastPivot∈[0,1]`, `saturation∈[0,2]`, `hueShift∈[-1,1]`, `exposure∈[-4,4]`, `mask∈[0,1]`, per-channel `multiply∈[-0.5,8]`, `add∈[-1,1]`; outside envelope, `gamma<=0`, negative saturation and NaN/Inf are unvalidated. Negative exposure's tiny bias near `1.0000229` can be amplified by high gamma/contrast. Alpha order is (`alphaIsLuminance` or `invertAlpha`) → `alphaMultiply` → `alphaAdd`; `alphaIsLuminance` overrides `invertAlpha`, does not change RGB; verified only to scalar sink.

### 5.2 Redshift `RedshiftColorCorrection` (`updatedMode` × `xsiMode`)

Fresh actual defaults: `updatedMode=True` (hidden, `listDefault` reports 0), `xsiMode=False`, `level=1`, `gamma=1`, `contrast=0.5`, `saturation=1`, `hue=0`.

```
Preprocessing (all modes):
  y = abs(rgb)
  y = max(y,0) ** (1/gamma)
  c_eff = min(contrast, 1 - 1e-5)
  t = 2*y - 1
  C(y) = 0.5 + 0.5 * c_eff * t / ((1-c_eff) + (2*c_eff-1)*|t|)
  y = max(C(y), 0)

updated (updatedMode=True):
  1. if mx=max(y)>0 and HSV S=(mx-mn)/mx < 1/64: y=(mx+mn)/2 (near-neutral collapse)
  2. HSV H += hue/360 (period 1)
  3. V=max(R,G,B); y = max(V + saturation*(y-V), 0)   # max pivot, no upper clamp
  4. y = max(level*y, 0)

legacy / default / xsi (updatedMode=False):
  gamma → S-curve above → clip(y,0,1) → single HSL(H+=hue/360, S*=saturation, L*=level)
  → HSL→RGB (extrapolation allowed) → max(y,0)

Output luma cap (all modes):
  luma = 0.2126*R + 0.7152*G + 0.0722*B
  if luma > 21.113: y *= 21.113 / luma
```

Boundary details: CC takes `abs` of negative inputs first, while bypass without CC clamps negative values downstream to ≥0; `xsiMode` is mostly dormant across tested normal/threshold/negative combinations (difference about `3e-7–1.4e-6`), but can change branches on pathological legacy `contrast=1` boundaries. `contrast=1` has ULP/fp16 pathological branches in HDR/near-white/near-primary regions and no stable smooth forward function (see §7.1). Native effective model also includes input/output binary16 quantization (`Q16`) and downstream fixed channel bias about `[1.000015,1.000055,1.000015]` / zero floor `~1e-4`; `S≈1/64` threshold bracketed in `(0.0156197,0.0156448]`.

### 5.3 V-Ray `VRayColorCorrection` (`lightness_mode` × `adv_exposure_mode`)

Fresh defaults: `lightness_mode=0` (0 Standard / 1 Advanced), `adv_exposure_mode=0` (0 Gain / 1 F-Stops / 2 Printer), `brightness=0` hard `[-1,1]`, `contrast=1` hard `[0,2]`, `saturation=0` hard `[-1,1]` (plus-one raw 0 neutral), `hue_shift=0` hard `[-180,180]`, `adv_brightness=1` hard `[-10,10]`, `adv_offset=0` hard `[-2,2]`, `adv_contrast=1` (hard min≈0.01, no max), `adv_base=1`, `adv_printer_lights_per=0`.

```
Color stage (all modes):
  x = rewire(rgb)                       # per-channel enum; Monochrome=(R+G+B)/3
  mid_pre = (max(x)+min(x))/2
  if mid_pre < -1e-9: whole pixel x <- FLOOR = -1e-4
  else:
    mid = (max(x)+min(x))/2
    y = mid + (1 + saturation)*(x - mid)      # midpoint_scale; plus-one
    hue_shift != 0: HSV H += hue_shift (mod 360), keep S,V
    tint_strength != 0: H += (H(hue_tint)-H)*tint_strength
    y = max(y, FLOOR)                          # per-channel floor

Standard (lightness_mode=0):
  z = 0.5 + (y - 0.5)*contrast + brightness     # contrast then brightness
  out = max(z, 0)

Advanced (lightness_mode=1):
  factor = v (Gain) / 2**v (F-Stops) / per**v (Printer; per=0 → 0)
  y = y * factor
  y = curve(y, adv_base, adv_contrast)          # contrast==1 identity; else base*(y/base)**(1/contrast)
  y = y + adv_offset                            # v<0 non-integer power → NaN (swallows later offset)
  per-channel (only when adv_use_{red,green,blue}[c]=True):
    y[c] *= mode_factor(adv_rgb_brightness[c], mode, per)
    y[c] = curve(y[c], adv_rgb_base[c], adv_rgb_contrast[c])
    y[c] += adv_rgb_offset[c]
  out = 0 where NaN else max(y, 0)
```

V-Ray Standard ignores advanced attributes (tested subset); `saturation` uses `midpoint_scale` (raw offset, not `hsv_scale`); `hue` is in degrees, hue before tint; Advanced exposure is before curve, `adv_offset` after curve and plain addition; matched F-Stop/Printer factors are `2**b`, `per**b`; `advanced_printer` defaults `per=0` all black and probes must explicitly write non-zero `per`.

## 6. Exact guards, gamma range limits and reporting semantics

### 6.1 Gamma and level guards

- **Gamma config whitelist:** Arnold accepts only `gamma ∈ {1.5, 2.0}` and requires `gain ∈ {1, 1.25, 2}`, `saturation=1`, `offset=0`, `contrast=1`, `hue=0`. Redshift `updated` accepts only `{1.5,2}` with `gain∈{1,1.25,2}` and non-negative `level`; Redshift `default` gamma source `writable:false` (positive gamma rejected), target also not writable. V-Ray has no native independent gamma attribute and derives only when `gamma∈{1.5,2}`, `gain∈{1,1.25,2}`, `offset=0` using `adv_contrast=G`, `adv_base=1`, `adv_brightness=gain**G` (`adv_base`/`adv_brightness` are derived outputs consuming gain writes).
- **Native ranges vs config guards:** Arnold `gamma` hard min 0, soft `[0,10]`; Redshift `gamma` hard `[0,100]`, soft `[0,4]`; V-Ray only has `adv_contrast` (hard min≈0.01, no max). Out-of-range/non-grid values or unmet dependencies report `out_of_scope`, `gamma_non_positive`, `unsupported_combination`, `not_writable` respectively; do not reverse-read V-Ray source non-neutral `adv_contrast` as gamma (only `contrast approximate_rule`).
- **Derived re-decoding defect:** a V-Ray `advanced_gain` gamma-derived node used again as source only decodes folded gain (such as `gain2 + gamma1.5 → gain≈2.828427`) and `contrast approximate_rule`, losing gamma identity; second conversion writes wrong gain (28 valid source pairs triggered in path experiments). Needs provenance/joint re-decoding, not parameter tweaks.
- **Level and gain:** Redshift `level` has no Maya hard limit (soft `[0,1]` not enforced)—default is legacy HSL `L*=level` (root cause of 24 failures), updated is linear multiply. Crossing to V-Ray writes `adv_brightness` hard `[-10,10]`, `level>10` (such as 12/16) reports `out_of_range`, writes nothing, stays neutral; crossing to Arnold writes `multiply` (can be >10, resetting `exposure=0`).
- **Other rejected combinations:** Redshift `contrast` is a native nonlinear rational S-curve; config labels `algorithm:linear` but historical/synthetic measurements fail, so default/updated contrast source and target are both `writable:false`; `contrast_pivot` usable only at pivot 0.5, other pivots report `pivot_mismatch`, and fixed pivot should not count as independently supported parameter; different saturation algorithm families (HSV max vs midpoint) do not interoperate; V-Ray `advanced_fstops` source decode only, target disabled; `advanced_printer` has no target parameter/unsupported; no added compensation nodes.

### 6.2 Issue reporting and expected escalation (product semantics)

- Unknown/unsupported mode in config → WARN `no_mode_match` / `unsupported_mode`; target node may still be created with neutral parameters, **not conversion success**.
- Target exceeds hard range → WARN `out_of_range`, retain neutral value; source out-of-range raw ranges are not pre-blocked by the current planner (only fails at target hard range), a deficiency where source-side guards are recommended.
- Source parameter non-neutral but not writable/no mapping/algorithm mismatch/combination unmet → per-parameter WARN/issue: `not_writable`, `not_mapped`, `algorithm_mismatch`, `unsupported_algorithm`, `approximate_rule`, `pivot_mismatch`, `unsupported_combination`, `out_of_scope`, keeping representable parameters.
- **Only critical failures** (mode switch, node creation, input/output connection, derived recovery failure) are critical and block SG commit; ordinary mapping degradation must not masquerade as passing and must not be silently swallowed.
- Known current reporting defects (recommended fixes, not implemented): extra native controls non-neutral have no report at all; target mode ties/counts may lose writable parameters (`LOST_GAIN` 4, `LOST_HUE` 5, 381 ties) and hide alternative issues; multi-hop path issues do not accumulate per stage, `A→B→C` vs `A→C` issues may migrate or disappear.

## 7. Experimental boundaries, matrix coverage and model bridge

### 7.1 Redshift boundaries

- Output is binary16 (`Q16`) quantized with tiny channel bias added, then Rec.709 luma cap `≈21.113` applied on the float32 path (observed plateau about `21.112–21.1135`); capped output no longer sits on the fp16 grid.
- Updated near-neutral collapse threshold `1/64` bracketed in `(0.0156197,0.0156448]`; `|S-1/64| ≲ 1e-4` is high risk, output may jump between about `0.008` color difference and collapsed grey.
- Legacy `contrast=1` on HDR/near-white/near-primary boundaries has discrete ULP/fp16 pathological branches (same nominal input across renders/positions can differ about 100×), no stable smooth forward function; safe practice uses `updated` or legacy `contrast ≤ 0.9999` and avoids these regions.
- Negative inputs pass through CC internal `abs`; only when `|Q16(x)|` falls within ±half-ULP (about `4.88e-4`) around contrast=1's 0.5 threshold do 0/0.5/1 branches jump; bypass negative values becoming zero is downstream clamping.
- `xsiMode` is dormant in tested fit/extra/edge combinations (difference about `3e-7–1.4e-6`), not generalized to all inputs; one legacy `contrast=1` pathological point attribution has not been re-verified.

### 7.2 V-Ray boundaries

- 42 clean/legacy clean tags reviewed over 178,506 samples: nonzero-channel samples have no >0.05; completely clean interior (`obs_scale≤100`, 7,773 samples) max error `2.89e-5`, normal-scale 149,856 samples max absolute error `0.009067` only from `stress_vr_20` large-value amplification (relative error `2.4e-6`), extreme scale (`>1e4`) relative error max `1.72e-6` (absolute 0.05 criterion loses meaning above output magnitude `1e4`).
- All 79 archived samples with absolute error >0.05 come from exact-zero input channels with non-unit powers/offsets; exact-zero/cross-zero channels have hidden crosstalk about `1.7e-9..2.7e-7`, amplified by powers above >0.05 under `adv_contrast≠1`, per-channel contrast or nonzero offset (`c=2` about `1.3e-4`, `c=4` about `0.019`, `c=5` up to `0.048`; negative ε + non-integer power NaN swallowing offset can cause larger error).
- Safety envelope: avoid exact-zero channels with non-unit powers/nonzero offsets; recommend key channels ≥`1e-3`; `(0,1e-4)` nonzero channel has no clean coverage (unvalidated gap); for HDR input max 8 conservative `adv_contrast≥0.05` recommended; for absolute error ≤0.05 keep output magnitude preferably ≲`1e4`, otherwise evaluate relative error.
- Production HDR `p008` and stress HDR `stress_vr_19` with `adv_contrast=0.01` (exponent 100) trigger native float32 overflow inf and strict finite check failure; archived failed/missing, not counted pass, still no finite render results.

### 7.3 Arnold and general boundaries

- Arnold negative exposure has tiny bias about `1.0000229` amplified by high gamma/contrast; outside validated envelope not guaranteed.
- Alpha validated only on file→CC→emission/scalar sink, not real material opacity/coverage compositing paths; `alphaIsLuminance` weight fit in §5.1.
- `p045`/`p046` only have new-experiment-process Bucket sampler control data (accepted/QC pass); default progressive sampler still stalls/times out around 90%, cannot extrapolate to default progressive.
- All conclusions cover synthetic scenes/charts only; customer render pipelines, real assets, sampling noise and color management not validated.

### 7.4 Mapping matrix and 48 ordered mode pairs

- `data/mapping.csv` aggregates **48 ordered cross-renderer mode pairs** (from historical authoritative 48-row × 37-column matrix): Arnold `default`; Redshift `default/updated/xsi/both`; V-Ray `standard/advanced_gain/advanced_fstops/advanced_printer`. `data/compatibility.csv` covers **790 rows** = 336 common parameter rows (48×7: gain/offset/gamma/contrast/contrast_pivot/saturation/hue) + 435 non-common source native control rows + 19 target-only rows (from 790-row × 38-column compatibility table; curated tables compress display but preserve formulas/guards/causes/evidence). Fields in [DATA.md](DATA.md).
- **48/48 mode pairs have at least one empirical comparison:** 38 cells have primary rescore conversion link measurements (mixed production/transfer/rsrisk/alternative/exact diagnostic, rows>0 and scored>0); 10 blocked cells have historical modebridge controlled native `level`-only scalar gain probes. **This never means all parameters, controls or inputs are supported**, nor a production conversion claim.
- The 10 modebridge mode pairs (Redshift default/xsi/both ↔ V-Ray Printer/FStops) on 16 new `mb_*` tags: 16/16 QC accepted, 196/196 real cases model vs measurement `MaxAE≤0.05` (max `0.005811`); but on the tested grid all are `not_representable_all_cases_maxAE_gt_0p05`: legacy default/xsi and V-Ray Printer/FStops each cell level-only only `3/20` pass (worst MaxAE≈31.0), Redshift both ↔ V-Ray each cell `14/20` (worst≈10.8876, HDR L4 triggers luma cap); `hue90`/`sat0.7` additional probe rows are not counted in mapping or parameter evidence, not written back to matrix/production config, and not extrapolated to other parameters.
- Native attribute counts: `aiColorCorrect` 40 attributes (4 hidden, 0 keyable); `RedshiftColorCorrection` 24 (8 hidden, 11 keyable); `VRayColorCorrection` 58 (3 hidden, 47 keyable, 4 swatch); see `data/native.json` and [DATA.md](DATA.md).

## 8. Recommended decisions (none implemented)

1. **Keep confirmed rejections:** different saturation algorithm families do not interoperate (A/RS→V-Ray non-neutral saturation stays skipped/rejected); Redshift S-curve contrast is not mapped to linear/power contrast; V-Ray `advanced_printer` stays unsupported; V-Ray `advanced_fstops` target remains disabled until target render and round-trip acceptance are added; no compensation nodes.
2. **Product decides Redshift target mode `default` vs `updated`:** evaluate config/mode-selection policy and full pixel regression; do not remove guards before decision, and do not claim all-dataset fix by merely adding `updated` to `target_modes`.
3. **Add contract and boundaries:** source-side range guards/blocking for negative gain/offset/brightness (14 cases); explicit contract/reporting for V-Ray vs Arnold negative-output clamp (6 strong differences); explicit tolerance policy for the 4 `0.05` threshold boundary cases (keep strict 48 or explicitly relax to 44, never silently).
4. **Do not silence extra controls:** at least detect and WARN/block source non-neutral unmodeled controls (69 scenarios/276 rows), not mixed into the 48 failure count.
5. **Planner/common code fixes:** choose target mode by actual writable parameter sets and loss weights, expose alternative issues; gamma-derived provenance/joint re-decoding; source raw range pre-check; fixed pivot not counted as independent support; periodic hue normalization.

## 9. Vendor documentation and evidence boundaries

The following links have been checked and recorded in [evidence/sources.md](../evidence/sources.md); they are used only to propose falsifiable hypotheses, and page descriptions do not replace comparison against plugin versions, actual Maya values, renderer outputs and linear EXR measurements:

- [Maxon · Redshift for Maya · Color Correct](https://help.maxon.net/r3d/maya/en-us/Content/html/Color%2BCorrect.html): Gamma neutral 1, Contrast neutral 0.5; Hue described as 0–1 per turn while examples use degrees, unit determined by measurements.
- [Autodesk · Maya 2024 · MtoA Color shaders](https://help.autodesk.com/cloudhelp/2024/ENU/AR-Maya/files/am-Arnold_for_Maya_User_Guide/shaders/arnold_for_maya_shaders_Color_shaders_html.html): Color Correct parameter order description; attribute enum/JSON array order does not equal pixel computation order, non-commutative combinations are needed.
- [Chaos · V-Ray for Maya · VRayColorCorrection](https://docs.chaos.com/display/VMAYA/VRayColorCorrection): channel rewiring, Standard/Advanced adjustments, per-channel Gamma/Base/Printer Lights; documentation's stop brightness doubling must be cross-checked against current plugin stops and negative-stop measurements.
- [Chaos · V-Ray App SDK node index](https://docs.chaos.com/vray_app_sdk/doc/nodejs_plugins/index.html): TexColorCorrect underlying naming; Maya-exposed ranges subject to live queries.

Experimental boundaries: all measurements cover synthetic scenes/synthetic charts only; no customer assets or customer render pipeline used; product config/source not modified; historical evidence copies read-only. Detailed progress, pending decisions and reproduction steps are in [RESEARCH.md](RESEARCH.md).

## 10. RenderMan `PxrColorCorrect` Maya 2027 validation and six-direction mapping

### 10.1 Negative RGB, HDR, extreme inputs and texture path separation

- **Real conditions:** local Maya 2027 / RenderMan for Maya `28.0 @ 2437931` (RIS CPU, 1 sample, pixel variance 0, ACEScg, `d_openexr` 32-bit float zip RGBA), isolated profile, calibrated orthographic camera, NCR non-commercial license verified valid (`is_ncr_license=true`, `is_floating=false`, features `PhotoRealistic-RenderMan` and `RPS-XPU` available, `RPS-Stylized` unavailable). Real render logs contain no watermark/authorization/license-checkout/abort markers; no license file contents or local paths enter formal data. All work is local synthetic-chart non-commercial research; no commercial use or license bypass.
- **Seven tracked real datasets (all finite, 24 patches/case):** configured controls/probe (3 cases, `max_std=4.15e-8`), attribute semantics (14), masks (7), negative/mixed-sign/HDR boundary (17; palette from `-1000` to `60000`), extreme half-float overflow/underflow (3; `±70000`, `±1e6`, `±1e10`, `±65000`, `±65504`, `1e-12`, `1e-6`), limit probe (4; zero pivot and `gamma<=0` HDR) and RGBA alpha probe (3). Exact files/counts/hashes are in [DATA.md](DATA.md).
- **Texture path:** RfM converts the `240x160` source EXR with `rmanoiiotool -d half` into a `256x256` half-float mipmapped periodic Catmull-Rom `.tex` before shading. The measured bypass cells match `texture_transfer` (saturate finite values to `±65504`, round to binary16 including underflow) within `<=4.2e-9` relative: boundary values show half-float quantization (`-0.1 -> -0.09997559`, `4.2e-1`-scale values rounded); extreme show `70000/1e6/1e10 -> 65504`, `-1e10 -> -65504`, `65000 -> 64992`, `1e-12 -> 0`, `1e-6 -> 1.013279e-6`. Thus earlier residual attribution to generic resize/half conversion is superseded by an explicit measured half-float saturation/rounding model.
- **Neutral on out-of-range inputs:** neutral equals bypass (`4.49e-8`) only on `[0,1]`; for negative/HDR boundary/extreme palettes neutral differs from bypass (up to `59999.000014`) because native input/HSV/output clamping applies: HSV clamps `V` to `[0,1]`, negative-channel HSV mixing and output range behavior match measured bypass inputs. This is shader behavior, not texture error.
- **Corrected forward-model residuals from source inputs with `texture_transfer`:** configured `4.68e-8`, semantics `5.12e-5` (worst `combo_order`), masks `1.10e-7`, boundary `7.74e-4` abs (`1.2e-7` relative at `60000`-scale mask output), extreme `4.87e-7`, alpha `2.45e-8`, modeled zero pivot `2.38e-7`. Without the half-float transfer: semantics `1.21e-3`, extreme up to `0.01997` (clamped `>65504` inputs). From measured bypass inputs the shader function matches within `~5e-6` absolute on normal outputs (`~1e-7` relative at large masked outputs).

### 10.2 Model corrections, limit probe and Alpha capability

- **Corrections:** `cc_lab.models.renderman.texture_transfer` adds the measured half-float texture path; `contrast_scalar` now returns 0 for a zero `contrastPivot` with non-zero contrast (real boundary renders return 0 in that channel for all tested finite inputs; matches all 24 patches to `2.38e-7`) instead of the earlier `ValueError`; non-finite attributes are rejected.
- **Measured but unmodeled overflow limit:** `gamma=[-1,0,1]` on HDR inputs `>1` produces finite native saturated primaries (`[1,0,0]` when R overflows, `[0,1,0]` when G overflows) with no NaN/Inf in the EXR; the overflow saturation rule is not modeled and this case is excluded from tolerance claims; `predict()` now raises `ValueError` instead of returning NaN.
- **Alpha capability is false:** `PxrColorCorrect` has no alpha/transparency/compositing ports (RGB-only `float3` `inputRGB/resultRGB` plus scalar `resultR/G/B`; `PxrConstant` has no `outAlpha`). A real RGBA texture with 24 varying file alpha values `0..1` left RGB constant per case (`<=7e-9`) and output alpha `1.0` at every patch center; 198 zero-alpha pixels are all on the outer 1-pixel frame (1-sample coverage, no interior transparency or watermark). Node probe: file `outAlpha` cannot connect to `inputRGB`/`emitColor` (type mismatch) or nonexistent `inputAlpha`; it can connect only to scalar `inputMask`/`PxrConstant.presence` (probe only, not claimed as rendered alpha); public `predict(..., alpha=...)` rejects non-`None`.
- **Remaining limits:** NaN/Inf inputs unsupported; spatial resize/mip filtering beyond uniform patch centers unmodeled; `inputMin==inputMax` edge not real-render validated; output scalar ports not modeled; NCR license restricts use to non-commercial local research; alpha compositing/mask wiring not rendered.

### 10.3 Six-direction parameter conversion mapping with real cross-render scores

- **Measured basis:** real Maya 2027 cross renders (Arnold `7.5.4.0`/MtoA `5.6.4`, Redshift `2027.1.0`, V-Ray, RenderMan 28.0) on synthetic 24-patch non-negative palette; 4 cross case files and 4 real extracted cell files; 42 directed links scored with `cc_lab.score.compute_metrics` (`real_maya2027_extracted_cells`, no model substitution; model predictions cross-checked separately). **Summary: 34 mapped links pass, 8 rejected links fail, 0 unexpected.**

| Direction | mapped pass/total | rejected fail/total | Rejected parameters |
|---|---:|---:|---|
| `renderman->arnold` | 6/6 | 2/2 | contrast, contrast_pivot (linear vs power curve) |
| `arnold->renderman` | 6/6 | 2/2 | contrast, contrast_pivot |
| `renderman->redshift` | 4/4 | 1/1 | contrast (Redshift curve vs power curve) |
| `redshift->renderman` | 4/4 | 1/1 | contrast |
| `renderman->vray` | 7/7 | 1/1 | saturation (V-Ray midpoint vs HSV `V=max` pivot; real MaxAE `0.0987378`) |
| `vray->renderman` | 7/7 | 1/1 | saturation |

- **Mapped parameters (measured values => mapped MaxAE):** gain `g=1.5`: RM `rgbGain=[g]*3` ↔ Arnold `multiply=[g]*3` ↔ Redshift updated `level=g` ↔ V-Ray advanced gain `adv_brightness=g` (pass values `1.18e-4`–`2.77e-4`); offset `o=0.1`: RM `outputMin=[o]*3/outputMax=[1+o]*3` ↔ Arnold `add=[o]*3` ↔ V-Ray `adv_offset=o` (pass `1.17e-4`–`1.18e-4`), Redshift not representable; gamma `g=2`: RM `gamma=[g]*3` ↔ Arnold `gamma=g` ↔ Redshift updated `gamma=g` ↔ V-Ray `adv_brightness=1, adv_contrast=g, adv_base=1` (pass `9.51e-5`–`2.10e-4`); saturation `s=0.5`: RM `hsv=[0,s,1]` ↔ Arnold `saturation=s` ↔ Redshift updated `saturation=s` (pass `1.17e-4`–`1.45e-4`), rejected for V-Ray; hue `h=0.1` (36°): RM `hsv=[h,1,1]` ↔ Arnold `hueShift=h` ↔ Redshift updated `hue=360h` ↔ V-Ray `hue_shift=360h` (pass `7.90e-5`–`2.39e-4`); exposure `e=1`: RM `exposure=1` ↔ Arnold `exposure=1` ↔ V-Ray `adv_exposure_mode=1` F-Stops `adv_brightness=1` (pass `2.34e-4`), Redshift not representable.
- **RenderMan↔V-Ray contrast/pivot:** analytic conversion `C=min(clamp(rm_contrast,-1,1)*0.5+0.5,0.999)`, `P=log(1-C)/F_LOGDOTFIVE`; RM→V-Ray `adv_contrast=1/P`, `adv_base=rm_pivot`; V-Ray→RM `P=1/adv_contrast`, `rm_contrast=2*(1-exp(P*F_LOGDOTFIVE))-1`, `contrastPivot=adv_base`; real measured pass for RM contrast `.5/.5` → V-Ray `0.2171472409487541/.5` (`2.02e-4`), RM pivot `.3/.3` → V-Ray `0.28674380986564846/.3` (`7.37e-4`), V-Ray `2.0/.5` → RM `-0.7205296556100369/.5` (`6.77e-5`), V-Ray `1.5/.25` → RM `-0.6363375066085084/.25` (`6.89e-5`). Scope is positive inputs and positive pivot; negative signed-pivot behavior differs and is not mapped. Arnold/Redshift contrast algorithms differ and stay rejected.
- **Blockers and failures recorded:** exploratory Arnold (`512x640`) and Redshift (`256x1120`) cross-atlas renders were spatially misaligned (Arnold film-aperture projection zoom/crop; Redshift maps `orthographicWidth` to height); those cells were rejected and not used. Adapters now calibrate cameras (Arnold `filmFit=1` horizontal; Redshift `orthographicWidth *= pixel_height/pixel_width`) and fresh renders give bypass-vs-palette `<=4.2e-8` Arnold and `<=1.31e-4` Redshift, neutral-vs-bypass `<=1.0e-8`/`3.3e-10`; all 42 scores above use fresh calibrated real renders. Unsupported/not measured: Redshift legacy/default/XSI modes, other V-Ray mode families, per-channel vector gain cross-mapping (scalar only), negative/HDR cross-renderer mapping, multi-parameter interactions, alpha mapping; all recorded in `renderman_maya2027_mapping.json`.

### 10.4 Replay/evidence extension and preserved historical baseline

- RenderMan `replay`/`evidence` capabilities stay false and the historical 152-link replay remains **104 both-pass, 48 failed-any, 41 failed-both, reference_match=true**; the historical five curated data files and manifest re-export byte-identically.
- Independent opt-in extension: `python -B -m cc_lab.renderman_validation` validates seven datasets/hashes/alpha compatibility and recomputes all 42 real cross links (34 mapped pass/8 rejected fail) with tamper fail-closed; `python -B -m cc_lab.replay --archive .local/archive --renderman` adds a separate `renderman_validation` key without changing historical fields; `python -B tools/export_evidence.py --archive .local/archive --out outputs/export --renderman` leaves historical files/manifest byte-identical and adds `renderman_validation.json` + `renderman_validation_manifest.json`.

## 11. All-direction Maya 2027 conversion study (12 directed pairs)

- **Scope and separation:** independent Maya 2027 real-render study under `data/render/cc_cross_*` covering all 12 directed pairs among Arnold/Redshift-updated/V-Ray-Advanced-Gain/RenderMan, 3 multi-parameter scenarios per direction (ordinary multi-stage chain, explicit contrast+HSV+gain/exposure order conflict, and incompatible/difficult-parameter approximation) × 3 evaluation datasets (independent 400-patch regular holdout, 64-patch negative, 64-patch HDR stress). Fixed 130-patch training palette (disjoint colors) is used only for forward-model parameter fitting; parameters were frozen before real renders. 216 measured links (baseline/fit) are scored from real cells with the unchanged inclusive `MaxAE <= 0.05` rule; a separate 72-link `theory_training` section holds predictions and is excluded from measured totals. Historical 152-link audit and RenderMan 42-link baseline remain unchanged.
- **Direct baseline vs fitted conversion:** strict semantic direct translation maps exact native operations and drops incompatible/unrepresentable ones (contrast-curve mismatch 20, saturation-pivot mismatch 18, Redshift offset 9, Redshift exposure 6, V-Ray single-exposure slot 4, V-Ray single-curve slot 2 records; 32/36 cases drop ≥1 parameter). Bounded fitting on training predictions (35/36 predicted improvement, 1 effectively direct baseline, 9 touching search bounds, 0 collapsed to neutral) sharply reduces average holdout error but does not make the random 400-color multi-stage conflicts truly equivalent.
- **Measured results:** holdout400 baseline/fit both pass **2/36** links; fit cuts mean MAE `0.2373→0.0761`, RMSE `0.2703→0.0937`, P95 max `1.2639→0.4774`, over-threshold ratio `0.8883→0.6623`, and MaxAE max `1.3578→0.5595`, lowering MaxAE in **71/108** pairs but adding **0** new passing pairs and regressing 1 HDR pair. Overall only **7/216** links pass (4 baseline, 3 fit; both modes pass 3 pairs; `arnold_to_redshift`/`redshift_to_arnold` multistage chains). Negative stress passes **0/36** in both modes; HDR passes **2/36** baseline and **1/36** fit. Stress failures reflect native negative clamp/gate, RenderMan HSV `V` clamp and Redshift luma-cap behavior; absolute HDR errors (worst `34.8` baseline, `48.4` fit) are domain-limit evidence, never mixed with holdout.
- **Render/controls/licensing:** all 12 renderer×dataset runs verify Maya 2027, isolated profiles, ACEScg working/file color spaces, raw 32-bit float EXR, finite pixels (`max_std=6.47e-5`), clean log markers, Arnold/Redshift `abortOnLicenseFail=true`, V-Ray no native guard attribute with clean real batch logs, and RenderMan valid NCR non-commercial license. Holdout bypass vs palette max errors are `1.40e-7` Arnold, `2.73e-4` Redshift, `4.19e-8` V-Ray, `2.44e-4` RenderMan (vs half-float transfer `3.57e-5`); bypass repeat and neutral controls are at most `4.43e-7` and `4.26e-6` on holdout. Redshift's landscape-atlas camera mismatch from the portrait-only calibration was fixed with orientation-aware calibration, all 12 runs were repeated fresh, and the discarded attempt is recorded unused in conditions.
- **Replay/tools:** `python -B -m cc_lab.cross_validation` independently verifies manifest hashes, disjoint palettes, frozen plan/direct-baseline replay, case files, controls, conditions/licenses/cameras, all 216 measured metrics/summaries and theory separation with tamper fail-closed; `python -B -m cc_lab.cross_scoring --json` recomputes the measured summary; `cc_lab.cross_conversion` + `tools/run_cross_maya2027.py` + `tools/finalize_cross_data.py` reproduce plan, live render and staged data. Full tables, worst samples, limitations and file list are in [CROSS_CONVERSION.md](CROSS_CONVERSION.md).
