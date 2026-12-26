# All-Directional Color-Correction Conversion Study (Maya 2027)

[English](CROSS_CONVERSION.md) | [简体中文](CROSS_CONVERSION_zh.md)

This document reports the controlled multi-parameter conversion study across all 12 directed pairs of the four Maya color-correction nodes: Arnold `aiColorCorrect`, Redshift `RedshiftColorCorrection` (`updatedMode=true`, `xsiMode=false`), V-Ray `VRayColorCorrection` (Advanced Gain mode for fitted targets) and RenderMan `PxrColorCorrect`. It is an extension separate from the historical 152-link archive audit and the RenderMan 42-link six-direction baseline; neither baseline is modified or reclassified by this study.

## 1. Question, data separation and acceptance rule

- **Question:** for each directed source→target renderer pair, compare a strict semantic **direct baseline** with a bounded **fitted conversion** on three multi-parameter scenarios: an ordinary multi-stage chain, an explicit stage-order conflict chain (contrast + HSV + gain/exposure), and an incompatible/difficult-parameter approximation scenario. Record what cannot be represented, where fitting degenerates or reaches bounds, and why failures occur on held-out regular colors and on negative/HDR stress palettes.
- **Measured acceptance rule:** per patch and channel absolute error on unrounded scene-linear ACEScg patch mean RGB (`mean_rgb`), **`MaxAE <= 0.05` inclusive passes**; values above `0.05` are strictly greater. No evaluation-side clamping and no bypass subtraction. All evaluation links are scored from real rendered cells; model predictions never enter measured pass counts or measured averages.
- **Four fixed palettes under `data/render/`** (plain ACEScg linear RGB, 20 px patches, `center_fraction=0.4`):
  - `cc_cross_training_palette.json`: 130 patches (13×10, 127 distinct colors, values in `[0, 1.1]`), exported from the historical `fit` chart. Used **only** for forward-model based parameter fitting.
  - `cc_cross_holdout400_palette.json`: 400 unique regular colors (20×20, values in `[0, 1]`), exported from historical `validation_regular`. The 400-patch independent holdout; never read by the fitting step.
  - `cc_cross_negative_palette.json`: 64 negative/low-saturation stress colors (8×8, values in `[-0.75, 1.0]`).
  - `cc_cross_hdr_palette.json`: 64 high-dynamic-range stress colors (8×8, values in `[0, 8]`).
- **Leakage guards:** all palette pairs are disjoint at exact float equality and after rounding RGB to 9 decimal places; the training palette is the only palette referenced by the frozen plan, with its SHA-256 recorded in `cc_cross_frozen_plan.json`; the holdout/negative/HDR palette filenames and hashes do not appear in the frozen plan. Parameter fitting finished before any evaluation render; the frozen plan and per-renderer case files were copied into `data/` before real Maya renders, and no parameter was changed afterward.
- **Evidence levels:** `cc_cross_scoring.json` has `measured` (real Maya 2027 render cells, 216 links) and `theory_training` (forward-model predictions on the training palette only, 72 links) in separate sections with explicit bases. `cc_lab.cross_validation` independently replays all measured links and asserts the separation.

## 2. Study design

### 2.1 Source scenarios

Each source renderer has three fixed native-parameter scenarios, reused for its three outgoing target directions; this keeps the render matrix compact (24 cases per atlas per renderer per palette) while still evaluating every direction with three distinct multi-parameter combinations. All scenarios have at least 4 non-neutral parameters; the `order_conflict` scenario always includes a non-neutral contrast curve, a saturation stage (HSV or midpoint) and gain or exposure.

| Source renderer | Scenario | Native non-neutral parameters | Non-neutral count | Role / order / difficulty |
|---|---|---|---:|---|
| Arnold | `multistage_chain` | `gamma=1.8`, `saturation=0.65`, `hueShift=0.08`, `multiply=[1.3,1.3,1.3]`, `add=[0.04,0.04,0.04]` | 5 | Ordinary multi-stage chain |
| Arnold | `order_conflict` | `contrast=1.35`, `contrastPivot=0.35`, `saturation=0.7`, `hueShift=0.12`, `multiply=[1.25,1.25,1.25]`, `add=[0.03,0.03,0.03]` | 5 | HSV before linear contrast before gain; order conflict |
| Arnold | `approximate_compensation` | `gamma=1.4`, `contrast=1.5`, `contrastPivot=0.32`, `saturation=0.58`, `hueShift=0.14`, `multiply=[1.35,1.35,1.35]`, `exposure=0.5`, `add=[0.06,0.06,0.06]` | 7 | Linear contrast + gain + exposure + offset against targets |
| Redshift | `multistage_chain` | `gamma=1.8`, `saturation=0.65`, `hue=28.8`, `level=1.3` | 4 | Ordinary multi-stage chain (`updated`) |
| Redshift | `order_conflict` | `gamma=1.5`, `contrast=0.78`, `saturation=0.68`, `hue=20`, `level=1.35` | 5 | S-curve contrast before HSV before level; order conflict |
| Redshift | `approximate_compensation` | `gamma=1.35`, `contrast=0.88`, `saturation=1.35`, `hue=330`, `level=1.45` | 5 | Strong S-curve, saturation >1 and wrapped hue against targets |
| V-Ray | `multistage_chain` | `saturation=-0.30`, `hue_shift=28.8`, `adv_brightness=1.30` (Gain), `adv_offset=0.04` | 4 | Advanced Gain mode; midpoint saturation is incompatible with HSV targets |
| V-Ray | `order_conflict` | `adv_exposure_mode=1`, `adv_brightness=0.50` (F-Stop), `adv_contrast=0.80`, `adv_base=0.50`, `saturation=-0.35`, `hue_shift=30`, `adv_offset=0.03` | 5 | HSV then gain then power curve; order conflict with exposure |
| V-Ray | `approximate_compensation` | `adv_exposure_mode=1`, `adv_brightness=0.60` (F-Stop), `adv_contrast=0.75`, `adv_base=0.45`, `saturation=-0.42`, `hue_shift=20`, `adv_offset=0.05` | 5 | F-Stop exposure, midpoint saturation, off-unit curve base, offset |
| RenderMan | `multistage_chain` | `gamma=1.8`, `rgbGain=1.3`, `hsv=[0.08,0.65,1.0]`, `exposure=0.5`, `outputMin=0.04`, `outputMax=1.04` | 6 | Gain before HSV / output-range offset chain |
| RenderMan | `order_conflict` | `gamma=1.5`, `contrast=0.20`, `contrastPivot=0.35`, `rgbGain=1.25`, `hsv=[0.12,0.68,1.0]`, `exposure=0.25`, `outputMin=0.03`, `outputMax=1.03` | 7 | Power contrast before gain before HSV; order conflict |
| RenderMan | `approximate_compensation` | `gamma=1.6`, `contrast=-0.35`, `contrastPivot=0.45`, `rgbGain=1.4`, `hsv=[0.07,0.55,1.0]`, `exposure=0.6`, `outputMin=0.07`, `outputMax=1.07` | 7 | Sub-unit power contrast, gain, exposure, offset and HSV clamp interactions |

### 2.2 Direct baseline

The direct baseline is a strict semantic translation, one parameter at a time, without multi-parameter compensation. It maps only operations with the same native meaning and leaves the target attribute neutral for anything it cannot represent, recording a machine-readable reason:

| Operation | Exact direct mapping | Dropped with reason |
|---|---|---|
| gain | Arnold `multiply=[g]*3`; Redshift `level=g`; V-Ray Gain `adv_brightness=g`; RenderMan `rgbGain=[g]*3` | Exposure is not folded into Redshift `level` in the baseline (`unrepresentable_exposure_redshift`) |
| exposure | Arnold `exposure=e`; RenderMan `exposure=e`; V-Ray F-Stop `adv_exposure_mode=1, adv_brightness=e` when used alone | Redshift has no exposure attribute (`unrepresentable_exposure_redshift`); V-Ray with both gain and exposure keeps gain and drops exposure (`single_exposure_slot_conflict`) |
| offset | Arnold `add=[o]*3`; V-Ray `adv_offset=o`; RenderMan `outputMin=[o]*3, outputMax=[1+o]*3` | Redshift has no additive offset (`unrepresentable_offset_redshift`) |
| gamma | Arnold `gamma`; Redshift `gamma`; RenderMan `gamma=[g]*3`; V-Ray `adv_contrast=g, adv_base=1` | V-Ray power-curve slot already occupied by source contrast/gamma (`curve_slot_conflict`) |
| saturation | Arnold `saturation`; Redshift `saturation`; RenderMan `hsv[1]` (HSV `V=max` family only) | V-Ray midpoint-pivot saturation vs HSV `V=max` (`algorithm_mismatch_saturation_pivot`) |
| hue | Arnold `hueShift=turns`; Redshift `hue=degrees mod 360`; V-Ray `hue_shift` wrapped to `[-180,180]`; RenderMan `hsv[0]=turns mod 1` | none for non-neutral hue |
| contrast + pivot | RenderMan power contrast ↔ V-Ray `adv_contrast`/`adv_base` analytic conversion on positive pivot; `contrastPivot` is part of the pair, not independent | Arnold linear contrast, Redshift rational S-curve and cross-family power contrast (`algorithm_mismatch_contrast_curve`); V-Ray one-curve slot conflict; unsupported non-positive pivot |

Across the 36 direction×scenario combinations, 32 have at least one dropped baseline parameter; total dropped parameter records are: contrast-curve algorithm mismatch 20, saturation-pivot mismatch 18, Redshift offset 9, Redshift exposure 6, V-Ray single-exposure-slot conflict 4, V-Ray one-curve-slot conflict 2.

### 2.3 Fitted conversion and freeze

Fitted parameters are optimized only on forward-model predictions of the 130-patch training palette (the same models documented in [MODELS.md](MODELS.md), including RenderMan `texture_transfer`), never on rendered holdout or stress cells. For each direction/scenario independently, the target uses bounded native defaults and the following search space; mode switches are fixed to the study's target modes:

| Target | Search dimensions (bounds) | Fixed mode/guard |
|---|---|---|
| Arnold | `gamma` [0.25,4], `saturation` [0,2], `hueShift` [-0.5,0.5], `contrast` [0,3], `contrastPivot` [0.05,0.95], `multiply` scalar [0.05,8], `add` scalar [-0.5,0.5] | `invert=false`, `exposure=0`, `mask=1`; scalars expanded to uniform RGB vectors |
| Redshift | `gamma` [0.25,4], `contrast` [0.05,0.98], `saturation` [0,2], `hue_turns` [-0.5,0.5] (native degrees mod 360), `level` [0.05,8] | `updatedMode=true`, `xsiMode=false` |
| V-Ray | `saturation` [-0.95,0.95], `hue_shift` [-180,180], `adv_brightness` [0.05,8], `adv_contrast` [0.25,4], `adv_base` [0.05,2], `adv_offset` [-0.5,0.5] | `lightness_mode=1`, `adv_exposure_mode=0` (Advanced Gain) |
| RenderMan | `gamma` [0.25,4], `contrast` [-0.6,0.45], `contrastPivot` [0.05,1], `rgbGain` [0.05,8], `hsv_hue` [-0.5,0.5], `hsv_saturation` [0,2], `hsv_value` [0.1,1], `exposure` [-4,4], `outputMin` [-0.5,0.5], `outputMax` [0.05,8] | `inputMask=1`, `invertMask=false`, `mixMask=1`, neutral input range, `clampOutput=false` |

The optimizer is deterministic (SHA-256-derived seed per direction/scenario): differential evolution (`DE/rand/1/bin`, population `max(16, min(36, 4*dim))`, 48 generations, crossover 0.85) followed by 12 rounds of bounded coordinate pattern search and a tiny neutral-distance regularizer. The objective is `MaxAE + 0.5*RMSE + 0.25*MAE + 1e-4*mean(normalized distance from neutral squared)` over training predictions. Fitting status and flags are recorded per case in `cc_cross_frozen_plan.json`:

- Predicted improvement over direct baseline: **35/36** cases; `already_within_threshold_predicted_no_material_improvement`: **1/36** (`redshift_to_arnold`/`multistage_chain`; the fitted attributes remain effectively the direct baseline, with a tiny Q16-residual adjustment).
- `collapsed_to_neutral`: **0**; `effectively_direct_baseline`: **1**; `at_search_boundary`: **9** cases (boundary parameter hits: `hsv_value` 5, `adv_offset` 2, `contrast`, `contrastPivot`, `rgbGain`, `exposure`, `add`, `adv_contrast`, `adv_base` once each); predicted training MaxAE above 0.05: **34/36**; predicted training within 0.05: **2/36** (`arnold_to_redshift`/`multistage_chain`, `redshift_to_arnold`/`multistage_chain`).
- Training predictions are stored only in `theory_training` of `cc_cross_scoring.json` and in `fit.predicted_training_metrics` of the frozen plan; they are not measurements.

### 2.4 Real render matrix and reuse

For each of the 4 renderers and 3 evaluation palettes (12 renderer×dataset runs), one 24-case atlas is built and rendered: `bypass`, `neutral`, 3 shared source cases, 18 baseline/fit target cases for the 3 incoming directions × 3 scenarios, and `bypass_repeat`. Each renderer/dataset therefore uses one build and one render; atlases are 2400×1600 for 400-patch holdout and 960×640 for 64-patch stress palettes (6×4 tiles of 400×400 or 160×160). Source and target cells in each link come from separate real renders of the respective renderer's source/target parameter case and are compared on the same patch grid.

## 3. Real Maya 2027 render verification and controls

- **Environment:** all 12 builds/renders use Maya 2027 (`actual=target=2027`, `maya_version_verified=true`, API 20270300), isolated profiles, standalone `mayapy` scene builds and `Render.exe` batches, synthetic ACEScg scenes with `cmEnabled=true`, `renderingSpaceName=ACEScg`, `file.colorSpace=ACEScg`, `ignoreColorSpaceFileRules=true`, raw 32-bit float EXR output and no display transform. All render logs have zero watermark/failed-authorization/license-checkout/abort markers; all extracted pixels/cells are finite (`non_finite_pixels=0`, `max_std=6.47e-5`).
- **License metadata:** Arnold and Redshift build reports read back `abortOnLicenseFail=true` and no license-skip attributes enabled; V-Ray's inspected `vraySettings` exposed no `abortOnLicenseFail` attribute (recorded as `native_guard_attribute_present=false`, no checks disabled) and completed real `Render.exe` batches with clean logs; RenderMan for Maya 28.0 reported a valid non-commercial node-locked NCR license (`license_valid=true`, `is_ncr_license=true`, `is_floating=false`, `can_connect=true`), used only for local synthetic non-commercial research with clean logs. No license file contents were read into data.
- **Camera calibration and recovery:** Arnold horizontal film fit, RenderMan horizontal fit with film-aperture scaling and V-Ray generic Fill camera produced correct bypass cells. The Redshift portrait-oriented calibration (`orthographicWidth *= height/width`) misaligned the landscape 3:2 atlas in the first run (`holdout400` bypass vs palette max error 1.1509, repeat 1.9410, max std 1.1061; `negative` 1.6981/1.3848; `hdr` 9.4822/10.3956, max std 17.2706). The adapter was made orientation-aware (landscape/square keep the logical width; portrait keeps `width_as_height`), all 12 renderer×dataset pairs were rebuilt and re-rendered from fresh scenes, and the discarded attempt is recorded in `cc_cross_render_conditions.json` with `used_for_scoring=false`. Final bypass controls pass all palettes.
- **Bypass/neutral/repeat controls (max absolute error over all patches):**

| Dataset | Renderer | bypass vs palette | bypass repeat | neutral vs bypass | RenderMan bypass vs half-float transfer |
|---|---|---:|---:|---:|---:|
| holdout400 | Arnold | 1.40e-7 | 1.04e-7 | 1.08e-7 | — |
| holdout400 | Redshift | 2.73e-4 | 1.12e-8 | 1.77e-8 | — |
| holdout400 | V-Ray | 4.19e-8 | 2.70e-8 | 4.62e-7 | — |
| holdout400 | RenderMan | 2.44e-4 | 4.43e-7 | 4.26e-6 | 3.57e-5 |
| negative | Arnold | 1.44e-7 | 4.28e-8 | 5.96e-8 | — |
| negative | Redshift | 0.7500 | 7.45e-9 | 0.7500 | — |
| negative | V-Ray | 3.75e-8 | 2.14e-8 | 0.7500 | — |
| negative | RenderMan | 2.41e-4 | 1.12e-8 | 0.7500 | 9.31e-9 |
| hdr | Arnold | 4.77e-7 | 9.69e-8 | 5.96e-8 | — |
| hdr | Redshift | 8.62e-4 | 1.49e-8 | 1.49e-8 | — |
| hdr | V-Ray | 1.21e-7 | 6.71e-8 | 2.31e-6 | — |
| hdr | RenderMan | 8.39e-4 | 2.61e-8 | 7.0000 | 7.98e-9 |

  Stress-palette differences are native shader behavior, not misalignment: negative inputs are clamped/gated differently by Redshift/V-Ray/RenderMan CC paths (`0.75` differences), RenderMan neutral clamps HDR `V` to 1 (difference `7.0` at input 8), and RenderMan bypass matches the measured half-float texture transfer (`±65504` saturate, binary16 round/underflow) within `3e-8` relative. Redshift holdout bypass error `2.73e-4` is consistent with its binary16 transport and fixed channel bias; RenderMan holdout bypass vs raw palette is `2.44e-4` half-float rounding and vs `texture_transfer` `3.57e-5` spatial/filter residual.

## 4. Measured results

All tables below are real Maya 2027 measured cells (216 measured links = 12 directions × 3 scenarios × 3 datasets × baseline/fit). Pass is inclusive `MaxAE <= 0.05`; MAE/RMSE are means over all channel errors of the aggregated links; P95 is the max across links of each link's linearly interpolated flattened-channel P95; over-threshold ratio is the mean patch fraction with any channel >0.05. The complete per-link metric objects and worst samples are in [cc_cross_scoring.json](../data/render/cc_cross_scoring.json).

### 4.1 Dataset aggregate

| Dataset | Mode | Pass | MaxAE max | MAE mean | RMSE mean | P95 max | Over-threshold ratio mean |
|---|---|---:|---:|---:|---:|---:|---:|
| holdout400 | baseline | 2/36 | 1.3578 | 0.2373 | 0.2703 | 1.2639 | 0.8883 |
| holdout400 | fit | 2/36 | 0.5595 | 0.0761 | 0.0937 | 0.4774 | 0.6623 |
| negative | baseline | 0/36 | 1.6840 | 0.3270 | 0.4148 | 1.3660 | 0.9900 |
| negative | fit | 0/36 | 2.3412 | 0.3232 | 0.4285 | 1.9596 | 0.9905 |
| hdr | baseline | 2/36 | 34.8373 | 1.1550 | 1.9296 | 19.6026 | 0.9253 |
| hdr | fit | 1/36 | 48.4422 | 0.8530 | 1.6554 | 26.5688 | 0.8481 |

- Across the 108 direction×scenario×dataset pairs, fitted MaxAE is lower than direct-baseline MaxAE in **71** pairs, equal/higher in 37; fitted pass while baseline fails: **0**; fitted fail while baseline passes: **1** (`arnold_to_redshift`/`multistage_chain`/`hdr`: baseline MaxAE `0.0474` passes, fit `0.156` fails; training-prediction fit MaxAE `0.040` vs baseline `0.0406`); both pass: **3** pairs; both fail: **104** pairs.
- On independent holdout400, fitting cuts mean MAE from `0.2373` to `0.0761` (-67.9%), RMSE from `0.2703` to `0.0937`, mean over-threshold ratio from `0.8883` to `0.6623`, and worst MaxAE from `1.3578` to `0.5595`, while both baseline and fit pass only **2/36** links. Fitting is an approximation, not a lossless conversion, and its parameters were frozen on the training palette.
- Stress sets are reported separately and are not mixed into holdout statistics: negative passes **0/36** for both modes; HDR passes **2/36** baseline and **1/36** fit. HDR MaxAE and RMSE increase after fitting on some directions (e.g. `vray_to_redshift`/`multistage_chain` HDR fit worst `48.442` vs baseline `28.403` extreme-scale reference), confirming the scope limit of absolute-error fitting outside the training domain.

### 4.2 Scenario aggregate

| Dataset | Scenario | Mode | Pass | MaxAE max | MAE mean | RMSE mean | P95 max | Over-threshold ratio mean |
|---|---|---|---:|---:|---:|---:|---:|---:|
| holdout400 | multistage_chain | baseline | 2/12 | 0.5828 | 0.1387 | 0.1585 | 0.5041 | 0.7058 |
| holdout400 | multistage_chain | fit | 2/12 | 0.2818 | 0.0313 | 0.0389 | 0.1553 | 0.3831 |
| holdout400 | order_conflict | baseline | 0/12 | 0.7859 | 0.1739 | 0.2050 | 0.6576 | 0.9729 |
| holdout400 | order_conflict | fit | 0/12 | 0.5317 | 0.0813 | 0.1007 | 0.3445 | 0.7633 |
| holdout400 | approximate_compensation | baseline | 0/12 | 1.3578 | 0.3994 | 0.4475 | 1.2639 | 0.9863 |
| holdout400 | approximate_compensation | fit | 0/12 | 0.5595 | 0.1157 | 0.1414 | 0.4774 | 0.8404 |
| negative | multistage_chain | baseline | 0/12 | 1.3921 | 0.2859 | 0.3695 | 1.0701 | 0.9844 |
| negative | multistage_chain | fit | 0/12 | 1.3921 | 0.2803 | 0.3734 | 1.0764 | 0.9883 |
| negative | order_conflict | baseline | 0/12 | 1.3076 | 0.2951 | 0.3746 | 1.2389 | 0.9896 |
| negative | order_conflict | fit | 0/12 | 1.4277 | 0.2950 | 0.3905 | 1.3533 | 0.9883 |
| negative | approximate_compensation | baseline | 0/12 | 1.6840 | 0.3999 | 0.5004 | 1.3660 | 0.9961 |
| negative | approximate_compensation | fit | 0/12 | 2.3412 | 0.3944 | 0.5218 | 1.9596 | 0.9948 |
| hdr | multistage_chain | baseline | 2/12 | 9.4000 | 0.5357 | 0.8120 | 6.6470 | 0.7839 |
| hdr | multistage_chain | fit | 1/12 | 48.4422 | 0.5095 | 1.0386 | 15.3141 | 0.6706 |
| hdr | order_conflict | baseline | 0/12 | 23.2612 | 1.1713 | 2.0405 | 15.0879 | 0.9961 |
| hdr | order_conflict | fit | 0/12 | 24.7054 | 1.0386 | 2.0505 | 15.0970 | 0.9128 |
| hdr | approximate_compensation | baseline | 0/12 | 34.8373 | 1.7582 | 2.9363 | 19.6026 | 0.9961 |
| hdr | approximate_compensation | fit | 0/12 | 36.4030 | 1.0109 | 1.8771 | 26.5688 | 0.9609 |

### 4.3 Per-direction results on independent 400-patch holdout

Columns: pass count / 3, MaxAE max across the three scenarios, MAE mean, RMSE mean, P95 max, over-threshold ratio mean.

| Direction | Mode | Pass | MaxAE max | MAE mean | RMSE mean | P95 max | Over ratio mean |
|---|---|---:|---:|---:|---:|---:|---:|
| arnold_to_redshift | baseline | 1/3 | 1.2687 | 0.3155 | 0.3458 | 1.2119 | 0.6550 |
| arnold_to_redshift | fit | 1/3 | 0.1958 | 0.0132 | 0.0189 | 0.0614 | 0.0833 |
| arnold_to_vray | baseline | 0/3 | 1.3578 | 0.4176 | 0.4451 | 1.2639 | 0.9767 |
| arnold_to_vray | fit | 0/3 | 0.2848 | 0.0695 | 0.0838 | 0.1962 | 0.7400 |
| arnold_to_renderman | baseline | 0/3 | 1.1441 | 0.2652 | 0.3228 | 1.0464 | 0.8783 |
| arnold_to_renderman | fit | 0/3 | 0.3975 | 0.0193 | 0.0302 | 0.1145 | 0.2100 |
| redshift_to_arnold | baseline | 1/3 | 0.5891 | 0.0923 | 0.1123 | 0.3866 | 0.6625 |
| redshift_to_arnold | fit | 1/3 | 0.5595 | 0.0840 | 0.1048 | 0.3918 | 0.6442 |
| redshift_to_vray | baseline | 0/3 | 0.7187 | 0.2184 | 0.2382 | 0.4460 | 0.9983 |
| redshift_to_vray | fit | 0/3 | 0.5567 | 0.1241 | 0.1484 | 0.4774 | 0.7708 |
| redshift_to_renderman | baseline | 0/3 | 0.7134 | 0.1891 | 0.2302 | 0.5215 | 0.8908 |
| redshift_to_renderman | fit | 0/3 | 0.5512 | 0.1138 | 0.1318 | 0.4098 | 0.6333 |
| vray_to_arnold | baseline | 0/3 | 0.6389 | 0.1253 | 0.1566 | 0.5062 | 0.8725 |
| vray_to_arnold | fit | 0/3 | 0.3802 | 0.0706 | 0.0867 | 0.2540 | 0.7650 |
| vray_to_redshift | baseline | 0/3 | 1.1987 | 0.3027 | 0.3425 | 0.9902 | 0.9683 |
| vray_to_redshift | fit | 0/3 | 0.3633 | 0.0619 | 0.0828 | 0.2697 | 0.6442 |
| vray_to_renderman | baseline | 0/3 | 0.6717 | 0.1294 | 0.1603 | 0.4678 | 0.8958 |
| vray_to_renderman | fit | 0/3 | 0.3627 | 0.0699 | 0.0878 | 0.2475 | 0.7892 |
| renderman_to_arnold | baseline | 0/3 | 0.6127 | 0.2128 | 0.2567 | 0.5591 | 0.8700 |
| renderman_to_arnold | fit | 0/3 | 0.4832 | 0.0971 | 0.1171 | 0.2914 | 0.9350 |
| renderman_to_redshift | baseline | 0/3 | 0.6852 | 0.2383 | 0.2697 | 0.5913 | 0.9950 |
| renderman_to_redshift | fit | 0/3 | 0.5317 | 0.0964 | 0.1171 | 0.3445 | 0.8350 |
| renderman_to_vray | baseline | 0/3 | 0.7213 | 0.3413 | 0.3639 | 0.6488 | 0.9967 |
| renderman_to_vray | fit | 0/3 | 0.4482 | 0.0933 | 0.1142 | 0.3002 | 0.8975 |

### 4.4 Per-direction results on negative stress (64 patches)

| Direction | Mode | Pass | MaxAE max | MAE mean | RMSE mean | P95 max | Over ratio mean |
|---|---|---:|---:|---:|---:|---:|---:|
| arnold_to_redshift | baseline | 0/3 | 1.5010 | 0.4547 | 0.5583 | 1.2751 | 0.9948 |
| arnold_to_redshift | fit | 0/3 | 2.3412 | 0.4786 | 0.6533 | 1.9596 | 0.9948 |
| arnold_to_vray | baseline | 0/3 | 1.6840 | 0.3366 | 0.4265 | 1.2787 | 0.9948 |
| arnold_to_vray | fit | 0/3 | 1.6840 | 0.2275 | 0.3364 | 1.2171 | 0.9948 |
| arnold_to_renderman | baseline | 0/3 | 1.1141 | 0.2325 | 0.2811 | 0.8994 | 0.9896 |
| arnold_to_renderman | fit | 0/3 | 1.2707 | 0.2300 | 0.3177 | 1.0139 | 0.9792 |
| redshift_to_arnold | baseline | 0/3 | 1.4482 | 0.3749 | 0.5241 | 1.3075 | 1.0000 |
| redshift_to_arnold | fit | 0/3 | 1.4479 | 0.3870 | 0.5434 | 1.3533 | 1.0000 |
| redshift_to_vray | baseline | 0/3 | 1.4482 | 0.4967 | 0.6346 | 1.3660 | 0.9948 |
| redshift_to_vray | fit | 0/3 | 1.4482 | 0.4785 | 0.6284 | 1.3620 | 0.9948 |
| redshift_to_renderman | baseline | 0/3 | 1.4482 | 0.3173 | 0.4218 | 1.1818 | 1.0000 |
| redshift_to_renderman | fit | 0/3 | 1.3146 | 0.2757 | 0.3768 | 1.0903 | 0.9896 |
| vray_to_arnold | baseline | 0/3 | 0.9220 | 0.1726 | 0.2481 | 0.5876 | 0.9792 |
| vray_to_arnold | fit | 0/3 | 1.0092 | 0.2066 | 0.2747 | 0.6974 | 0.9688 |
| vray_to_redshift | baseline | 0/3 | 0.9738 | 0.2957 | 0.3781 | 0.8905 | 0.9844 |
| vray_to_redshift | fit | 0/3 | 1.3516 | 0.4231 | 0.5297 | 1.2330 | 0.9896 |
| vray_to_renderman | baseline | 0/3 | 0.9962 | 0.1836 | 0.2626 | 0.6593 | 0.9688 |
| vray_to_renderman | fit | 0/3 | 1.0047 | 0.2442 | 0.2972 | 0.6409 | 0.9896 |
| renderman_to_arnold | baseline | 0/3 | 1.0322 | 0.2351 | 0.2977 | 0.6639 | 0.9896 |
| renderman_to_arnold | fit | 0/3 | 0.8968 | 0.2096 | 0.2663 | 0.5877 | 1.0000 |
| renderman_to_redshift | baseline | 0/3 | 0.8003 | 0.2639 | 0.3189 | 0.6434 | 1.0000 |
| renderman_to_redshift | fit | 0/3 | 1.0182 | 0.2715 | 0.3515 | 0.8619 | 1.0000 |
| renderman_to_vray | baseline | 0/3 | 1.5857 | 0.5600 | 0.6265 | 1.1310 | 0.9844 |
| renderman_to_vray | fit | 0/3 | 1.5857 | 0.4467 | 0.5672 | 1.1310 | 0.9844 |

### 4.5 Per-direction results on HDR stress (64 patches)

| Direction | Mode | Pass | MaxAE max | MAE mean | RMSE mean | P95 max | Over ratio mean |
|---|---|---:|---:|---:|---:|---:|---:|
| arnold_to_redshift | baseline | 1/3 | 6.4412 | 0.8934 | 1.1896 | 5.9991 | 0.6667 |
| arnold_to_redshift | fit | 0/3 | 4.6326 | 0.3756 | 0.7549 | 4.2469 | 0.5312 |
| arnold_to_vray | baseline | 0/3 | 6.8699 | 1.2244 | 1.5818 | 6.5810 | 1.0000 |
| arnold_to_vray | fit | 0/3 | 8.6998 | 0.7041 | 1.2543 | 7.3713 | 0.9010 |
| arnold_to_renderman | baseline | 0/3 | 12.3469 | 1.9071 | 2.9150 | 10.7450 | 0.9635 |
| arnold_to_renderman | fit | 0/3 | 11.5507 | 1.2584 | 2.3119 | 10.0723 | 0.6250 |
| redshift_to_arnold | baseline | 1/3 | 5.5799 | 0.5080 | 0.9108 | 5.2170 | 0.6562 |
| redshift_to_arnold | fit | 1/3 | 6.2205 | 0.5733 | 1.0267 | 5.7975 | 0.6615 |
| redshift_to_vray | baseline | 0/3 | 5.6245 | 0.5735 | 0.9471 | 4.5956 | 1.0000 |
| redshift_to_vray | fit | 0/3 | 2.7826 | 0.3408 | 0.5478 | 2.1481 | 0.9062 |
| redshift_to_renderman | baseline | 0/3 | 3.1291 | 0.4865 | 0.6542 | 2.7831 | 0.9635 |
| redshift_to_renderman | fit | 0/3 | 6.7048 | 0.6447 | 1.0990 | 5.5934 | 0.8698 |
| vray_to_arnold | baseline | 0/3 | 24.2273 | 1.3305 | 2.6672 | 11.5985 | 0.9583 |
| vray_to_arnold | fit | 0/3 | 11.0399 | 0.4530 | 1.0765 | 4.9593 | 0.9479 |
| vray_to_redshift | baseline | 0/3 | 28.4029 | 1.8115 | 3.3720 | 14.8205 | 0.9740 |
| vray_to_redshift | fit | 0/3 | 48.4422 | 3.4614 | 7.2087 | 26.5688 | 0.9062 |
| vray_to_renderman | baseline | 0/3 | 34.8373 | 2.5683 | 5.1202 | 19.6026 | 0.9896 |
| vray_to_renderman | fit | 0/3 | 20.1624 | 1.0599 | 2.5088 | 12.0797 | 0.9323 |
| renderman_to_arnold | baseline | 0/3 | 6.2678 | 1.2593 | 1.8035 | 5.5079 | 0.9740 |
| renderman_to_arnold | fit | 0/3 | 7.0161 | 0.7286 | 1.2121 | 5.5518 | 0.9740 |
| renderman_to_redshift | baseline | 0/3 | 3.8180 | 0.7072 | 1.0924 | 3.3175 | 0.9740 |
| renderman_to_redshift | fit | 0/3 | 1.0863 | 0.2339 | 0.3105 | 1.0103 | 0.9583 |
| renderman_to_vray | baseline | 0/3 | 3.4893 | 0.5908 | 0.9014 | 2.9884 | 0.9844 |
| renderman_to_vray | fit | 0/3 | 1.7403 | 0.4024 | 0.5534 | 1.6014 | 0.9635 |

### 4.6 Passing links and worst samples

- **Only 7 of 216 measured links pass** (4 baseline, 3 fit), as pair-level both-pass = 3: `arnold_to_redshift`/`multistage_chain` holdout baseline (MaxAE `0.0482`) and fit (`0.0281`); `redshift_to_arnold`/`multistage_chain` holdout baseline (`0.0082`) and fit (`0.0083`); `redshift_to_arnold`/`multistage_chain` HDR baseline (`0.0074`) and fit (`0.0074`); `arnold_to_redshift`/`multistage_chain` HDR baseline (`0.0474`).
- **Worst measured sample per dataset and mode (global over directions/scenarios):**

| Dataset | Mode | Worst link | Worst sample/channel | MaxAE | Reference RGB | Candidate RGB | Context |
|---|---|---|---|---:|---|---|---|
| holdout400 | baseline | `arnold_to_vray`/`approximate_compensation` | `patch_r16_c3` B | 1.3578 | `[1.1342, 2.6039, 2.6043]` | `[0.1963, 1.2930, 1.2465]` | V-Ray midpoint saturation drop + curve/linear mismatch on bright patch |
| holdout400 | fit | `redshift_to_arnold`/`approximate_compensation` | `patch_r10_c0` R | 0.5595 | `[0.8516, 0.0000, 1.4443]` | `[1.4111, 0.2473, 1.3938]` | S-curve contrast + saturation >1 cannot be matched by Arnold linear contrast without residuals |
| negative | baseline | `arnold_to_vray`/`approximate_compensation` | `patch_r7_c0` R | 1.6840 | `[1.6840, -0.2455, 1.5723]` | `[0.0000, 0.0000, 0.0000]` | V-Ray negative/midpoint gate forces zero; Arnold keeps mixed-sign values |
| negative | fit | `arnold_to_redshift`/`approximate_compensation` | `patch_r1_c6` R | 2.3412 | `[-0.2455, 0.1276, 2.0864]` | `[2.0957, 2.0958, 2.0957]` | Fitted Redshift grey collapse / clamp cannot represent negative input and large positive channel |
| hdr | baseline | `vray_to_renderman`/`approximate_compensation` | `patch_r0_c3` R | 34.8373 | `[36.403, 36.403, 36.403]` | `[1.5657, 1.5657, 1.5657]` | RenderMan native HSV `V` clamp to [0,1] limits HDR output; V-Ray source output amplified |
| hdr | fit | `vray_to_redshift`/`multistage_chain` | `patch_r1_c7` B | 48.4422 | `[8.8800, 1.6000, 1.7456]` | `[28.9697, 9.3365, 50.1878]` | Fit optimized on `[0,1.1]` training domain amplifies HDR chromatic patch; Redshift output differs in scale |

Full per-link worst sample/channel/reference/candidate values are retained in `cc_cross_scoring.json`.

## 5. Failure analysis and unrepresentable/degraded cases

- **Why direct baseline fails (34/36 holdout, 34/36 HDR, 36/36 negative):** count of baseline dropped-parameter tags over failed holdout links equals the 32 source-vs-target mismatch cases: contrast-curve algorithm mismatch 20, saturation-pivot mismatch 18, Redshift offset 9, Redshift exposure 6, V-Ray single exposure slot 4, V-Ray single curve slot 2 (some cases have multiple tags). Representative counterexamples: `arnold_to_vray` holdout approximate patch `[1.1342,2.6039,2.6043]` → target `[0.1963,1.2930,1.2465]` because midpoint saturation is dropped and linear vs power contrast differs; `arnold_to_redshift` holdout approximate patch `[2.6183,2.5219,2.3436]` → `[1.3496,1.3048,1.2207]` because Redshift lacks additive offset/power contrast and caps/gates outputs; RenderMan→V-Ray drops saturation plus curve/exposure slot conflicts.
- **What fitting fixes and what remains:** fitting lowers MaxAE in 71/108 measured pairs and greatly reduces holdout average error (MAE `0.2373`→`0.0761`, RMSE `0.2703`→`0.0937`, over ratio `0.8883`→`0.6623`), but **adds no new passing pair beyond baseline in this matrix** (`fit_pass_baseline_fail=0`) and causes one regression (`arnold_to_redshift` HDR). After fit, 34/36 holdout links still fail; 34/36 fail links carry `fit_predicted_training_above_threshold` and the same source structural tags. The fitted target operators cannot create missing operations or change shader clamp semantics: Redshift lacks offset/exposure and uses a rational S-curve; Arnold linear contrast cannot represent power/S-curves over a random 400-color domain; V-Ray midpoint saturation cannot become HSV `V=max`; RenderMan's HSV stage always clamps `S` and `V` to `[0,1]`.
- **Degenerate / bounded fits:** one case (`redshift_to_arnold`/`multistage_chain`) is recorded as `already_within_threshold_predicted_no_material_improvement` and `effectively_direct_baseline`; no fit collapsed to neutral; 9 cases hit at least one parameter boundary (notably RenderMan `hsv_value` 5 times), flagged `fit_search_boundary`. Fit statuses are predictions on the training palette, not measured pass labels.
- **Negative/HDR stress failure causes (separate from holdout):** negative inputs expose divergent native semantics even for otherwise direct-mapped parameters: Redshift `abs()`/clamp, V-Ray `mid` floor/gate and final `max(...,0)`, RenderMan HSV clamp/signed-pivot behavior, Arnold keeping signed intermediates. All 36 direction×scenario links fail in both modes (0/36 baseline and 0/36 fit); target Redshift/V-Ray/RenderMan links carry the recorded `negative_input_target_native_clamp_or_gate_region` tag; worst samples above show native zero/grey/clamp outputs. On HDR, RenderMan target links (9 baseline/9 fit) carry the `hdr_target_renderman_native_hsv_value_clamp_region` tag (native V clamp upper bound), Redshift target links carry `hdr_target_redshift_native_luma_cap_region`; absolute errors become very large at input 8 (`34.8` baseline worst, `48.4` fit worst) and should be interpreted only as domain-limit evidence, not as holdout conversion accuracy. Fitting on `[0,1.1]` does not generalize to HDR and can amplify errors.
- **Scope limits of this experiment:** synthetic charts only; scalar equal-RGB parameters only (no per-channel vector gains/offsets, rewire, tint, mask, invert, alpha, legacy Redshift `default`/`xsi`, V-Ray Standard/F-Stop target or other V-Ray mode families); no helper/compensation nodes, only native CC parameter values; RenderMan spatial texture filtering beyond uniform patch centers unmodeled; alpha is unsupported/out of scope; synthetic noiseless 1-sample renders only. Results do not override the separate 152-link historical audit or RenderMan 28.0 42-link mapping baseline; they characterize why multi-parameter direct mappings fail on random 400-color holdout and how model-fitted target parameters can approximate or fail.

## 6. Reproduction and tools

```powershell
# Offline: tests and full independent validation/replay from tracked data
python -B -m unittest discover -s tests
python -B -m cc_lab.cross_validation
python -B -m cc_lab.cross_scoring --json

# Regenerate frozen plan + per-renderer case files from the fixed training palette
python -B -m cc_lab.cross_conversion `
  --training-palette data/render/cc_cross_training_palette.json `
  --out outputs/cross_plan_example/cc_cross_frozen_plan.json `
  --cases-dir outputs/cross_plan_example

# Explicit local Maya 2027 renders (fresh output root; requires local Maya/renderers/OIIO)
python -B tools/run_cross_maya2027.py --out-root outputs/cross_run_example
# Assemble compact cells, sanitized conditions, scoring and manifest into a new staging dir (never writes data/ directly)
python -B tools/finalize_cross_data.py --run-root outputs/cross_run_example `
  --data-dir data/render --out-dir outputs/cross_stage_example
```

- `cc_lab.cross_conversion` is the reusable conversion/fitting core: fixed source scenarios, canonical decode, strict direct baseline replay, bounded fitting, deterministic plan and 24-case per-renderer case-file builder. `cc_lab.cross_scoring` recomputes measured controls/links/summaries from compact cells and keeps theory training metrics separate. `cc_lab.cross_validation` is the independent stdlib offline validator and tamper fail-closed replay. `cc_lab.cross_render` + `tools/run_cross_maya2027.py` perform explicit live Maya 2027 builds/renders (one atlas per renderer/palette, no network, no auto data writes); `tools/finalize_cross_data.py` stages derived data from a fresh run root.
- `cc_lab.cross_validation` verifies 15 manifest files (hashes/sizes), palette schema/disjointness, frozen plan semantics, direct-baseline replay, case files, 12 renderer conditions/log markers/licenses/cameras/colors, 24-case cell structures, bypass/neutral/repeat/half-float controls, all 216 measured link metrics and summaries, and the separation of 72 theory training links; errors on tampering are fail-closed.
- All experiment data live under `data/render/cc_cross_*.json`; fields are documented in [DATA.md](DATA.md), scoring/replay commands in [SCORING.md](SCORING.md), and the camera calibration fix in [RENDERING.md](RENDERING.md).
- Historical 152-link replay and RenderMan 42-link validation remain untouched; verify with `python -B -m cc_lab.renderman_validation` and, when the local archive is available, `python -B -m cc_lab.replay --archive .local/archive --renderman`. New data files are additive and do not change `data/mapping.csv`, `data/compatibility.csv`, `data/native.json`, `data/production.csv`, `data/caveats.json`, `data/manifest.json` or `data/render/renderman_maya2027_*`.

## 7. File list

| File | Role |
|---|---|
| `data/render/cc_cross_training_palette.json` | 130-patch fixed training palette (fitted only) |
| `data/render/cc_cross_holdout400_palette.json` | independent 400-patch regular holdout palette |
| `data/render/cc_cross_negative_palette.json` | 64-patch negative stress palette |
| `data/render/cc_cross_hdr_palette.json` | 64-patch HDR stress palette |
| `data/render/cc_cross_frozen_plan.json` | frozen source/baseline/fit parameters, optimization metadata and predicted training metrics |
| `data/render/cc_cross_cases_{arnold,redshift,vray,renderman}.json` | 24-case render atlases per renderer (controls, shared sources, baseline/fit targets) |
| `data/render/cc_cross_render_cells_{arnold,redshift,vray,renderman}.json` | compact real rendered cell mean RGB and artifact hashes per renderer/dataset |
| `data/render/cc_cross_render_conditions.json` | sanitized environment, camera, color management, license/log markers and recovered-attempt metadata |
| `data/render/cc_cross_scoring.json` | measured 216-link scoring, controls, summaries, worst samples and separate 72-link theory training section |
| `data/render/cc_cross_manifest.json` | hash/byte inventory for all `cc_cross_*` data files |
| `cc_lab/cross_conversion.py` | all-direction scenario/baseline/fit/plan/case core |
| `cc_lab/cross_scoring.py` | stdlib control/metric aggregation and scoring verification |
| `cc_lab/cross_validation.py` | independent fail-closed replay validator (`python -B -m cc_lab.cross_validation`) |
| `cc_lab/cross_render.py`, `tools/run_cross_maya2027.py` | explicit Maya 2027 run orchestrator |
| `tools/finalize_cross_data.py` | run-root to staged data assembler |
| `tests/test_cross_conversion.py` | scenario/baseline/400-patch/camera/validator/tamper tests |
| `docs/CROSS_CONVERSION.md`, `docs/CROSS_CONVERSION_zh.md` | this bilingual technical report |
