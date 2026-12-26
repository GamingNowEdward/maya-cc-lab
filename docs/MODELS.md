# Forward Models for Maya Color Correction Nodes (`cc_lab.models`)

[English](MODELS.md) | [简体中文](MODELS_zh.md)

This document describes the numerical RGB forward models in `cc_lab/models/` of the standalone research repository: equations, defaults, stage order, validated range, reference samples and **the distinction between model prediction and actual render evidence**. Models depend only on Python 3.10+ stdlib and `numpy`, import no product code, do not read the archive directory and write no files.

## 1. Scope and public API

```python
from cc_lab.models import predict

out = predict(renderer, rgb, attrs=None, *, alpha=None)  # -> numpy.ndarray, shape (N, 3), float64
```

- `renderer`: ids registered with `predict` capability in the renderer registry; in the default configuration `"arnold"` (`aiColorCorrect`), `"redshift"` (`RedshiftColorCorrection`), `"vray"` (`VRayColorCorrection`) and `"renderman"` (`PxrColorCorrect`). Registry keys/spec ids must be lowercase (CLI reserved word `all` rejected), while prediction calls keep case/whitespace normalization compatibility for built-in and configured ids; other values raise `ValueError`. Model module/function and alpha support come from [config/renderers.json](../config/renderers.json) and `config/renderers/<id>.json`; for runtime extension see [INTEGRATION.md](INTEGRATION.md). Predict-only registries keep `predict` usable even when no render-capable id exists; all-target render planning/building fails clearly with zero writes.
- `rgb`: scene-linear RGB, shape `(N, 3)` or single `(3,)`; a single color also returns `(1, 3)` and every input returns `(N, 3) float64`. Other shapes raise `ValueError`.
- `attrs`: native attribute dict/mapping; missing keys take native defaults, unknown keys are ignored; non-mappings raise `TypeError`. Each model validates types of known attributes.
- `alpha`: used only for renderers whose config declares alpha support (V-Ray rewire enum 3/7 alpha selection); passing it for an unsupported renderer raises `ValueError`. When omitted, RGB-only file textures use implicit `Alpha = 0.3 R + 0.59 G + 0.11 B` (Rec.601 luma).
- Module layout: `__init__.py` (public entry and capability/alpha dispatch through `cc_lab.registry`), `_common.py` (shape validation), `arnold.py`, `redshift.py`, `renderman.py` (also exports the `texture_transfer` half-float file-texture helper), `vray.py`, `reference_cases.json` (embedded accepted reference samples). Registration lives in `config/renderers/*.json`; registry loading lives in `cc_lab/registry.py`.

Models are **forward numerical predictions** (predict output RGB given input RGB and attributes), do not mutate input, do not model output alpha/transparency channels, have no CLI and perform no file/asset I/O.

## 2. Model prediction ≠ actual render evidence

- **Actual evidence:** linear RGB cell means (`mean_rgb`) extracted from historically accepted (accepted/clean) render results and corresponding attribute readbacks. They are treated as read-only observations; `cc_lab/models/reference_cases.json` stores a small subset of real observed samples (input, observed output, source labels, tolerances) without asset paths or absolute paths.
- **Model prediction:** deterministic output computed by this package's equations. Tests compare only whether "prediction vs historical observation" falls within known tolerances; prediction itself is not a new render experiment, and passing tolerance is not a new validation batch. New evidence requires separate controlled renders and cannot be generated inside models.
- **Rule source labels:**
  - Arnold: stage order, equations and envelope are identified by clean fit data; holdout (validation_regular, colorchecker) and stress (hdr, negative) are independent validation only, not fit inputs.
  - Redshift: contrast endpoint `1-1e-5` and updated near-neutral collapse come from fit data; `abs(negative input)` and Rec.709 luma cap come from stress evidence (**fit/non-independent** on those stress sets); binary16 input/output rounding and channel gains come from accepted edge probes (closing residuals), cross-checked on holdout and stress. Holdout validation was not used to select these rules.
  - V-Ray: base equations and defaults are fit from fit charts; `FLOOR=-1e-4`, `mid<0` gate, plain additive offset, Standard without pre-clamp, negative integer/non-integer powers come from fit and approved historical probes; accepted fit extra probes confirmed mode isolation, F-Stop/Printer per-channel order/units and RGB-only implicit Alpha; stress negative is **fit/non-independent** review.
  - RenderMan: equations/order follow the installed RenderMan 28.0 `PxrColorCorrect.oso` embedded shader logic and are checked against seven real Maya 2027 RIS synthetic 24-patch datasets (configured controls/probe 3, attribute semantics 14, masks 7, negative/HDR boundary 17, extreme half-float overflow/underflow 3, overflow/zero-pivot limit probe 4, RGBA alpha probe 3) plus six-direction cross-render cells; the half-float `texture_transfer` path and zero-pivot zero output were corrected from these real measurements while `gamma<=0` HDR overflow remains explicitly unmodeled. These are new controlled validation data, not historical archive evidence.
  - **Exclusions:** ColorChecker two split results (Redshift/V-Ray) are invalid by quality audit and excluded from evidence conclusions; V-Ray HDR stress run failed with no finite results and is not included in validation; Arnold failed/watermarked runs were not used. This package uses none of the excluded data.
  - **All-direction study (separate evidence):** `cc_lab.cross_conversion` uses these forward models only to predict training-palette outputs while fitting bounded target native parameters; predicted training metrics are stored under `theory_training` in `cc_cross_scoring.json` and in the frozen plan with basis `forward_model_prediction_on_training_palette_not_render_measurement`, and are never used as measured scores. The 216 measured links in the all-direction study come exclusively from separate real Maya 2027 source/target renders under `data/render/cc_cross_*` and are independently replayed by `cc_lab.cross_validation`; see [CROSS_CONVERSION.md](CROSS_CONVERSION.md).

## 3. Reference samples and tolerances

`cc_lab/models/reference_cases.json` embeds 66 real cases and 132 samples (2 samples per case): the 53 historical cases/106 samples remain unchanged, and 13 RenderMan cases/26 samples come from the real Maya 2027/RenderMan 28.0 validation run:

- Arnold 15 cases: holdout validation_regular 11, stress negative 3, stress hdr 1.
- Redshift 18 cases: holdout validation_regular 12, stress negative 2, stress hdr 1, fit extra 3 (near-neutral contrast and legacy default/XSI pairing).
- V-Ray 20 cases: holdout validation_regular 14, stress negative 2, fit extra 4 (implicit Alpha selection, achromatic tint, Printer `per=0`, saturation endpoint zero-channel crosstalk).
- RenderMan 13 cases: `renderman_maya2027_semantics` 10 (probe, gamma, contrast, contrast pivot, rgb gain, HSV hue/sat/value, input range, output range, clamp output, combined stage order) and `renderman_maya2027_masks` 3 (mask mix, mask invert, negative hue with saturation/value). The full real cells for boundary, extreme, limit-probe, alpha and six-direction cross mapping are tracked separately under `data/render/` and are not duplicated into the embedded reference subset.

Each case's `attrs` omits keys equal to native defaults; `tolerance` is the per-channel absolute error budget covering **all samples** of that case (rounded up after about 2× margin over measured max error, floor `2e-5`), not relaxed just for the 2 embedded samples. Embedded samples prefer the case's worst-error sample plus another sample with largest input difference; luma cap cases additionally include the over-limit sample.

## 4. Arnold `aiColorCorrect`

Native defaults: `invert=False, invertAlpha=False, alphaIsLuminance=False, gamma=1.0, hueShift=0, saturation=1.0, contrast=1.0, contrastPivot=0.18, exposure=0, multiply=[1,1,1], add=[0,0,0], mask=1.0, alphaMultiply=1.0, alphaAdd=0.0`.

Stage order (discriminating evidence rejects reordering):

```
1. invert      x = 1 - x                                     (only if invert=True)
2. gamma       x = x ** (1/gamma) for x>0; x<=0 channels pass through
3. saturation  HSV: S' = clamp(S * saturation, 0, 1), V = max(R,G,B)
4. hueShift    HSV hue rotation by hueShift turns (1.0 = 360°), S clamp to [0,1] on return
5. contrast    x = contrast * (x - contrastPivot) + contrastPivot   (no output clamp)
6. gain        x = x * (2 ** exposure) * multiply
7. add         x = x + add
8. mask        x = original + mask * (x - original), original is raw input before invert
```

- Order points: saturation precedes hue; in-gamut S≤1 makes them interchangeable, but with negative inputs/invert resulting S>1, saturation must run first (then hue's S clamp) to match stress negative evidence. Contrast does not clamp output; skipped at default `contrast=1`; `contrast=0` always outputs pivot. `multiply` may be unequal/zero/negative and `add` may be negative; `mask=0` returns raw input, `mask=1` returns processed result.
- Alpha attributes: `invertAlpha`, `alphaIsLuminance`, `alphaMultiply`, `alphaAdd` do not alter RGB on accepted validated RGB data; the model accepts and ignores them; `outAlpha`/`outTransparency`/`inputA` and alpha output math are **not supported**.
- Validated range: `gamma∈[0.25,4]`, `contrast∈[0,3]`, `contrastPivot∈[0,1]`, `saturation∈[0,2]`, `hueShift∈[-1,1]`, `exposure∈[-4,4]`, `mask∈[0,1]`, `multiply` per channel `[-0.5,8]`, `add` per channel `[-1,1]`; input RGB covers the `[0,1]` fit domain and stress `[-0.75, 8]`. Negative saturation, `gamma<=0` (raises `ValueError`), out-of-range mask, NaN/Inf are unvalidated.
- Limitations: native behavior at negative exposure has an approximately `1.0000229` fixed gain bias, while the model uses exact `2**exposure`, producing max residual about `4.1e-4` under high gamma/contrast/HDR amplification; all other validation samples are within float32/float64 precision.

## 5. Redshift `RedshiftColorCorrection`

Native defaults: `updatedMode=True, xsiMode=False, level=1, gamma=1, contrast=0.5, saturation=1, hue=0`. When `updatedMode=True`, `xsiMode` is dormant; `updatedMode=False` is legacy/default/XSI mode.

Effective pipeline (all modes):

```
x_cc = Q16(rgb)                       # IEEE binary16 round-to-nearest-even
y_cc = F(x_cc; attrs)                 # one of the two modes below
z    = Q16(y_cc) * [1.000015, 1.000055, 1.000015]
out  = z * min(1, 21.113 / luma709(z))  # scale all channels if above Rec.709 luma cap
```

`Q16` is binary16 rounding; this implementation saturates finite overflows at ±65504 (native behavior there is unvalidated, only affects outside the validated envelope). The formula does not include float32 final rounding or downstream zero-channel floor near `1e-4`.

Preprocessing (both modes): `y = abs(rgb)`; `y = max(y,0) ** (1/gamma)` (`gamma<=0` raises `ValueError`); when `contrast != 0.5`, use `c_eff = min(contrast, 1 - 1e-5)` and compute per channel

```
t = 2x - 1
C_c(x) = 0.5 + 0.5 * (c * t) / ((1 - c) + (2c - 1) * |t|)
c <= 0: x==0 -> 0, x==1 -> 1, other -> 0.5
```

Updated mode (`updatedMode=True`, operation order):

```
1. near-neutral collapse: mx=max(y), mn=min(y), S=(mx-mn)/mx (S=0 if mx==0)
   if S < 1/64: y replaced by grey L=(mx+mn)/2
2. hue: HSV hue rotation H <- H + hue/360 (only if hue != 0)
3. saturation: V=max(R,G,B); y = max(V + saturation * (y - V), 0)   # V anchor, no upper clamp
4. level: y = level * y; final max(y, 0)
```

Legacy / default / XSI mode (`updatedMode=False`, operation order):

```
gamma -> contrast (same c_eff) -> clip(y, 0, 1)
-> single HSL stage: H += hue/360, S *= saturation, L *= level
-> standard HSL->RGB (allows L extrapolation) -> max(y, 0)
```

Differences and semantics:

- Updated uses HSV saturation (anchored at `V=max`, lower bound 0, no upper clamp), legacy multiplies S/L in HSL; for example `sat=0` gives updated `V=max` grey, while legacy gives HSL midpoint `L=(max+min)/2` grey.
- `abs` negative-input semantics: both modes take absolute value first so negative sign itself causes no branch; the only threshold-sensitive region is `|Q16(x)|` within half a half-ULP around contrast=1's 0.5 threshold.
- `xsiMode` is dormant across normal mappings, updated collapse threshold and negative inputs (model ignores it); except pathological legacy `contrast=1` points (native visible xsi changes branch).
- Near-neutral collapse uses **post-contrast HSV S**, threshold 1/64 bracketed by fit evidence in `(0.0156197, 0.0156448]`; `|S-1/64| ≲ 1e-4` is a high-uncertainty window (output may jump about `0.008` color difference).
- Luma cap `21.113` applies to all modes and preserves chroma; single output channels may still exceed 21.113; the rule is derived from stress HDR (non-independent on stress) and does not activate on holdout inputs.
- Accepted edge probes confirm binary16 input/output quantization and channel gains reduce fit/stress residual from about `1e-4` to about `1e-5–1e-3`, and close the negative `contrast=1` 0.5 threshold counterexample.

Limitations and safety envelope:

- Accepted validation covers parameter ranges: `contrast∈[0,1]` (including endpoints 0 and 1), `gamma∈[0.25,100]`, `level∈[0,8]` (including level=0/8), `saturation∈[0,2]`, `hue∈[0,360]` (including 0/360 wrap), all four `updatedMode`/`xsiMode` combinations covered; input non-negative up to about 8, negative down to about -0.75. Outside this range (such as negative contrast, negative level, NaN/Inf) is unvalidated.
- **Pathological legacy `contrast=1` HDR near-white/near-primary branches:** native behavior in regions near `[1,1,1]` or where only one channel approaches/exceeds 0.5 jumps among 0, p grey, or whole luma-capped grey/yellow plateaus depending on ULP/level/gamma/saturation/xsi; no single smooth formula matches all observations. Production uses `updatedMode=True`, or legacy `contrast <= 0.9999`; do not rely on legacy `contrast=1` HDR output.
- Extreme poles (such as `gamma=100` amplifying about `1e-4` upstream zero-channel samples, steep contrast) and near thresholds are input-quantization sensitive; these are numerical limitations. HDR inputs up to about 8, negative down to about -0.75, `gamma` up to 100 and `level` up to 8 are covered, but outside-envelope behavior is not guaranteed.

## 6. V-Ray `VRayColorCorrection`

Native defaults: `lightness_mode=0` (Standard), `adv_exposure_mode=0` (Gain), `brightness=0, contrast=1, saturation=0` (plus_one neutral), `hue_shift=0, hue_tint=[0,0,0], tint_strength=0`, `rewire_red=0, rewire_green=1, rewire_blue=2, rewire_alpha=3`, `adv_brightness=1, adv_offset=0, adv_contrast=1, adv_base=1, adv_printer_lights_per=0`, `adv_use_red/green/blue=False`, `adv_rgb_brightness/contrast/base=[1,1,1]`, `adv_rgb_offset=[0,0,0]`. Note `adv_brightness=1` is Gain neutral; switching to F-Stop or Printer without changing it makes native evaluate `2**1` or `per**1` (`per=0` gives 0).

Color stage (all modes, fixed order):

```
1. rewire x: 0 R, 1 G, 2 B, 3 Alpha, 4 1-R, 5 1-G, 6 1-B, 7 1-Alpha,
             8 (R+G+B)/3, 9 One, 10 Zero
   alpha omitted -> 0.3R + 0.59G + 0.11B; rewire_alpha does not affect modeled RGB
2. mid = (max(x) + min(x)) / 2; if mid < -1e-9 (float tolerance) pixel x <- FLOOR=-1e-4
3. y = mid + (1 + saturation) * (x - mid)         # plus_one encoding
4. hue_shift != 0: unbounded HSV H <- (H + hue_shift) mod 360, keep S,V
5. tint_strength != 0: H_t = hue(hue_tint); H <- H + (H_t - H) * tint_strength (linear, not shortest arc)
6. y <- max(y, FLOOR); gated pixels stay FLOOR
```

Standard (`lightness_mode==0`, ignores all `adv_*`): `z = 0.5 + (y - 0.5) * contrast + brightness; out = max(z, 0)`. No pre-clamp before contrast, so the `FLOOR=-1e-4` offset is preserved; no upper bound.

Advanced (`lightness_mode!=0`, ignores Standard `contrast/brightness`):

```
factor = exposure_factor(adv_brightness, adv_exposure_mode, adv_printer_lights_per)
y = y * factor
y = curve(y, adv_base, adv_contrast)          # contrast==1 identity; else base * (y/base)**(1/contrast)
y = y + adv_offset                            # plain add, NaN propagates
for c in R,G,B where adv_use_* is true:
    y[c] = y[c] * exposure_factor(adv_rgb_brightness[c], mode, per)
    y[c] = curve(y[c], adv_rgb_base[c], adv_rgb_contrast[c])
    y[c] = y[c] + adv_rgb_offset[c]           # plain add
out = 0 where y is NaN else max(y, 0)
```

- `exposure_factor`: Gain(0)`=value`; F-Stop(1)`=2**value`; Printer Lights(2)`=per**value`, `per==0` always 0, `per<0` defined only for integer exponents (non-integer raises `ValueError`); `curve` requires `base>0`, `contrast>0` (else `ValueError`), `v==0 -> 0`, `v<0` non-integer exponent yields NaN (swallowed offset then written 0), `v<0` integer exponent (such as `contrast=0.5` squared) is positive following IEEE power.
- `tint_strength` targets hue 0 for achromatic `hue_tint=[0,0,0]`, moving linearly toward red hue without achromatic skip; order is hue_shift then tint.
- Rewire/Alpha: codes 3/7 use implicit Rec.601 luma when `alpha=None` (accepted extra probe error `3.2e-7`); passing `alpha=` simulates file alpha or constant `alpha=1` texture_map. `rewire_alpha` affects only the unmodeled alpha output channel.

Limitations and safety envelope:

- **Hidden zero-channel crosstalk:** V-Ray has signed float crosstalk about `1.7e-9..2.7e-7` on channels that are exactly 0 or negative/FLOOR after the color stage; its sign/per-sample magnitude cannot be predicted from clean RGB. Under `contrast≠1` (global or per-channel) or non-zero offset it is amplified by powers (for example `c=2` gives about `1.3e-4`, `c=4` about `0.019`), and negative ε becoming NaN under non-integer powers also loses offset (max error about 1.06). Safe domain: keep channels `>=1e-3` (recommended; smallest validated nonzero sample about `7.5e-4`) after the color stage for reliable powers/offsets; avoid exact-zero channels or `saturation=+1` `max=3min` exact-zero channels with non-unit powers/non-zero offsets, or account for the error budget.
- Nonzero intermediate channel interval `(0, 1e-4)` has no clean samples and is an unvalidated gap; `saturation=-1` under non-unit powers is itself safe, but do not assume `sat=+1` and `sat=-1` are symmetric.
- Extreme HDR powers: `adv_contrast=0.01` on input 8 is about `8^100`, exceeding float32 and failing/overflowing natively; conservatively require `adv_contrast>=0.05`. Absolute error grows with magnitude for outputs around `1e4–1e18` (ULP itself can exceed 0.05); evaluate by relative error only (about `≤2e-6`).
- Negative `per` with non-integer brightness, `adv_base<=0`, `adv_contrast<=0`, invalid rewire enum (outside 0..10), invalid exposure mode (outside 0/1/2) and NaN/Inf inputs are unsupported (most raise `ValueError` explicitly).

## 7. RenderMan `PxrColorCorrect`

Native defaults: `inputMask=1.0, invertMask=False, mixMask=1.0, inputMin=[0,0,0], inputMax=[1,1,1], gamma=[1,1,1], contrast=[0,0,0], contrastPivot=[0.5,0.5,0.5], rgbGain=[1,1,1], hsv=[0,1,1], exposure=0.0, outputMin=[0,0,0], outputMax=[1,1,1], clampOutput=False, clampMin=[0,0,0], clampMax=[1,1,1]`. There is no independent saturation attribute; saturation and value are HSV multipliers in `hsv=[hue_offset, saturation, value]`.

Operation order (from the installed RenderMan 28.0 shader logic and confirmed by real Maya 2027 renders):

```
1. maskValue = inputMask; if invertMask: 1 - inputMask
   maskValue = mix(0, maskValue, mixMask) = maskValue * mixMask
2. if maskValue > 0:
   a. input range  (f - inputMin) / (inputMax - inputMin); neutral 0..1
   b. gamma        max(f, 0) ** (1 / max(gamma, 1e-5)); neutral 1
   c. contrast     C = min(clamp(contrast,-1,1)*0.5 + 0.5, 0.999)
                   power = log(1-C) / F_LOGDOTFIVE (-0.30102999566, natural log)
                   signedPivot = -pivot when f and pivot have opposite signs, else pivot
                   result = abs(f / pivot) ** power * signedPivot
   d. rgbGain      result *= rgbGain
   e. HSV          standard RGB->HSV; hue = fmod(hue + hsv[0], 1);
                   S = clamp(S * hsv[1], 0, 1);
                   V = clamp(V * hsv[2], 0, 1); HSV->RGB
   f. exposure     result *= 2 ** exposure
   g. output range (outputMax - outputMin) * f + outputMin; neutral 0..1
   h. clampOutput  clamp(result, clampMin, clampMax) when enabled
3. final mix = inputRGB + maskValue * (resultRGB - inputRGB)
```

Evidence and limits:

- Real Maya 2027 / RenderMan 28.0 (RIS, 1 max sample, pixel variance 0) synthetic 24-patch data validate seven datasets: configured controls/probe (3 cases), attribute semantics (14), masks (7), negative/mixed-sign/HDR boundary inputs (17; values down to `-1000` and up to `60000`), extreme half-float overflow/underflow inputs (3; values up to `1e10` and subnormal `1e-12`), an overflow/zero-pivot limit probe (4) and an RGBA alpha-texture probe (3).
- **Texture path separation:** RfM converts the `240x160` source EXR with `rmanoiiotool -d half` into a `256x256` half-float mipmapped `.tex` before shading. `cc_lab.models.renderman.texture_transfer(rgb)` models the observed storage step: finite values saturate to `+/-65504`, then round to binary16 (including subnormal underflow; e.g. `70000 -> 65504`, `1e6 -> 65504`, `1e10 -> 65504`, `-1e10 -> -65504`, `65000 -> 64992`, `1e-12 -> 0`, `1e-6 -> 1.01327896e-6`). It reproduces measured bypass cells to `<=4.2e-9` relative (spatial resize/mip filtering is not modeled beyond uniform patch-center crops). Feeding `texture_transfer(source_rgb)` into `predict()` matches real cells: configured `4.68e-8`, semantics `5.12e-5` (worst combined `combo_order`), masks `1.10e-7`, boundary `7.74e-4` absolute (`1.2e-7` relative at `60000`-scale mask output), extreme `4.87e-7`, alpha probe `2.45e-8` and modeled zero-pivot limit probe `2.38e-7`. Without the half-float transfer, extreme source-input residuals reach `0.01997` because `>65504` values are clamped by the texture path. From measured bypass inputs the shader model itself matches within `~5e-6` absolute on normal outputs (relative `~1e-7` at large masked outputs).
- Contrast is a per-channel power curve (not an S-curve) around each `contrastPivot`; `contrast=0` is exact identity. A zero pivot with non-zero contrast is the native division-by-zero edge: real boundary renders returned `0` in that channel for all finite inputs (including negative/HDR values), so `contrast_scalar` returns zero there; this replaced the earlier `ValueError` and matches all 24 boundary patches to `2.38e-7`.
- HSV runs every time (including neutral defaults) and clamps `S` and `V` to `[0,1]`, so intermediate contrast/gain values above 1 or below 0 are clamped/coupled through HSV exactly as in the measured native behavior. Neutral defaults are identity on `[0,1]` inputs (bypass/neutral within `4.5e-8`); on deliberately out-of-range boundary/extreme palettes neutral differs from bypass because native range/HSV/output clamping applies — that is shader behavior, matched from measured bypass inputs, not texture error.
- `gamma <= 0` follows `max(gamma,1e-5)` on inputs `<=1` (including `f=0`). For `f>1` the exponent can overflow: real boundary-palette renders returned finite saturated primaries (`[1,0,0]` when R overflows, `[0,1,0]` when G overflows; no NaN/Inf reached the EXR), but this overflow rule is **not modeled** and that case is excluded from tolerance claims; `predict()` now raises `ValueError` on overflow instead of returning NaN.
- **Alpha capability is false:** `PxrColorCorrect` exposes no alpha/transparency/compositing input or output (RGB-only `float3` ports plus scalar `resultR/G/B`); a real RGBA texture with 24 varying alpha values `0..1` left RGB constant per case (`<=7e-9`) and output alpha `1.0` at every patch center (zero-alpha pixels exist only on the outer 1-pixel frame from 1-sample coverage). File `outAlpha` cannot connect to `inputRGB`/`emitColor` (type mismatch) or nonexistent `inputAlpha`; it can connect only to scalar `inputMask` or `PxrConstant.presence` (node probe only, not a real-render alpha claim). Public `predict(..., alpha=...)` rejects non-`None` alpha.
- NaN/Inf inputs are unsupported; non-finite attributes raise `ValueError`. Unknown attrs are ignored. Output R/G/B scalar ports, `inputMin==inputMax` edge behavior beyond the formula and compensation nodes are not modeled.

## 8. Accepted validation summary (recomputed by this package)

The `model` column is model prediction, `observed` is accepted render data; error is per-channel absolute error, `pass` means single-case `MaxAE <= 0.05` (historical rows use the historical archive; RenderMan rows use the real Maya 2027 datasets under `data/render/`):

| Renderer | Dataset (role) | cases pass/total | MaxAE | Notes/labels |
|---|---|---:|---:|---|
| Arnold | holdout validation_regular (independent) | 32/32 | 2.57e-5 | all pass |
| Arnold | holdout colorchecker (independent) | 32/32 | 2.52e-5 | 24 patch only, clean accepted |
| Arnold | stress hdr (independent) | 31/31 | 4.12e-4 | max from `gamma=0.25` high HDR amplification |
| Arnold | stress negative (independent) | 31/31 | 1.13e-5 | saturation→hue order discrimination |
| Arnold | fit (fit reference) | 206/206 | 3.14e-5 | 3 clean chunks total |
| Redshift | holdout validation_regular (independent) | 32/32 | 3.90e-3 | max `holdout_rs_01` (high level error amplification) |
| Redshift | stress negative (fit rule) | 36/36 | 1.53e-3 | boundary counterexample closed |
| Redshift | stress hdr (fit rule) | 33/36 | 22.56 | 3 failures all known pathologies: 2 legacy contrast=1 + 1 gamma=100 |
| Redshift | fit extra probes (fit) | 8/8 | 2.94e-5 | near-neutral/legacy order/XSI pairing |
| V-Ray | holdout validation_regular (independent) | 34/34 | 6.00e-5 | max `holdout_vr_11` high gain |
| V-Ray | stress negative (fit review) | 43/43 | 1.27e-2 | max `stress_vr_21` printer/power endpoint |
| V-Ray | fit extra probes (fit) | 18/20 (two only zero-channel over threshold) | 1.06 (known zero channel) | all nonzero channels pass; `x_fstop_rgb_order`/`x_printer_rgb_order` zero-input-channel crosstalk errors 1.06/0.65; `x_gain_sat_p1_offset_c2` known saturation-endpoint zero-channel crosstalk, 1.29e-4 |
| RenderMan | configured controls + probe (real Maya 2027, with texture_transfer) | 3/3 | 4.68e-8 | `2.34e-4` without half-float transfer; bypass/neutral/probe |
| RenderMan | attribute semantics validation (real) | 14/14 | 5.12e-5 | max `combo_order`; `1.21e-3` without texture_transfer |
| RenderMan | mask and edge validation (real) | 7/7 | 1.10e-7 | mask mix/invert, negative hue, gamma <= 0 on `< 1` inputs |
| RenderMan | negative/mixed-sign/HDR boundary (real) | 17/17 | 7.74e-4 | relative `1.2e-7` at `60000`-scale masked output; texture_transfer applied |
| RenderMan | extreme half-float overflow/underflow (real) | 3/3 | 4.87e-7 | `70000/1e6/1e10 -> 65504`, `1e-12 -> 0`; `0.01997` without texture_transfer |
| RenderMan | zero-pivot limit probe (real) | 1/1 modeled | 2.38e-7 | `contrast_zero_pivot`; `gamma_neg_zero_hdr` measured finite primaries but unmodeled (model raises ValueError) |
| RenderMan | RGBA alpha texture probe (real) | 3/3 | 2.45e-8 | varying file alpha ignored; alpha capability false |

Excluded: V-Ray HDR stress (run failed, no valid results); two ColorChecker splits (quality audit invalid, diagnostic only); known-bad quarantined fit runs; RenderMan `gamma_neg_zero_hdr` overflow case is real measured data but excluded from model tolerance claims because its native finite saturation rule is not modeled. Historical table values were recomputed by this package on read-only archive data for explanation only; RenderMan values were recomputed from the tracked real validation cells. Embedded reference samples are in `reference_cases.json`.

The separate all-direction study (`data/render/cc_cross_*`, [CROSS_CONVERSION.md](CROSS_CONVERSION.md)) uses these forward models for training-palette-only fitting on a fixed 130-patch palette and stores predictions in its own `theory_training` section (72 links; basis `forward_model_prediction_on_training_palette_not_render_measurement`), excluded from measured totals. Its 216 measured links are real Maya 2027 render cells scored with the same `MaxAE <= 0.05` rule and independently replayed by `cc_lab.cross_validation`; no model prediction is substituted for measurement.

## 9. Tests and reproduction

```powershell
python -B -m unittest discover -s tests -p "test_models.py" -v
python -B -m unittest discover -s tests
```

- Models tests use only `unittest`; the only skip condition is missing `numpy` (all model tests skip). `tests/test_cross_conversion.py` additionally checks the optional numpy fitting path with bounded output and separated theory basis, while the stdlib cross-study replay/validator and tamper tests do not require numpy. No other third-party dependency, archive directory, environment variable or `sys.path` modification is needed; `tests/test_registry.py` additionally exercises predict-only/capability-filtering and alpha dispatch through a temporary configuration; `tests/test_renderman.py` additionally checks RenderMan configuration, seven real datasets, texture_transfer/zero-pivot/overflow behavior, alpha capability, six-direction conversion mapping, real cross-render scores, camera calibration helpers and independent validation replay/export with tamper fail-closed checks. The standalone stdlib validator is `python -B -m cc_lab.renderman_validation`; replay/evidence opt in with `--renderman` while preserving the historical 152-link baseline. The 12-direction cross-study validator is `python -B -m cc_lab.cross_validation` (tamper fail-closed, no archive/Maya/numpy).
- `test_models.py` covers: embedded real reference samples and per-case tolerances; public API shape/errors/unknown attributes/alpha limits; Arnold stage order and mask/add/gain/contrast/alpha ignore; Redshift updated/legacy difference, XSI dormancy, binary16 quantization, luma cap, near-neutral collapse, contrast curve endpoints; V-Ray mode isolation, mid<0 gate and FLOOR, three exposure units, curve/power/NaN/offset, rewire, hue/tint, implicit/explicit Alpha and invalid inputs; RenderMan power contrast around a per-channel pivot, HSV clamps, ranges, clamp output, mask mix/invert, zero-pivot zero output, overflow `ValueError`, texture_transfer half-float saturation/rounding and non-finite attribute rejection.
- Additionally verified: copying `cc_lab/models/` and `tests/test_models.py` alone into a clean directory without archive data (works as a namespace package without `cc_lab/__init__.py`) and running tests passes completely; all tests skip when `numpy` is unavailable.

## 10. File list

| File | Role |
|---|---|
| `cc_lab/models/__init__.py` | `predict()` entry, registry capability/alpha dispatch and validation |
| `cc_lab/models/_common.py` | `(N,3)` shape normalization |
| `cc_lab/models/arnold.py` | `aiColorCorrect` forward model |
| `cc_lab/models/redshift.py` | `RedshiftColorCorrection` forward model (binary16/gain/luma cap) |
| `cc_lab/models/renderman.py` | `PxrColorCorrect` forward model (ranges/gamma/power contrast/HSV/exposure/mask) plus `texture_transfer` half-float texture path helper |
| `cc_lab/models/vray.py` | `VRayColorCorrection` forward model (Standard/Advanced/rewire) |
| `cc_lab/models/reference_cases.json` | 66 accepted reference cases, 132 real samples and per-case tolerances (53 historical + 13 RenderMan) |
| `cc_lab/renderman_conversion.py` | Six-direction RenderMan↔Arnold/Redshift/V-Ray parameter conversion formulas and rejected/unrepresentable reasons |
| `cc_lab/renderman_validation.py` | Independent stdlib RenderMan real-data validation and cross-render score replay; tamper fail-closed |
| `cc_lab/cross_conversion.py` | All-direction 12-pair scenarios, strict direct baseline, training-only bounded fitting, frozen plan/case builder |
| `cc_lab/cross_scoring.py` | Stdlib controls/metrics aggregation and scoring replay for the all-direction real-render study |
| `cc_lab/cross_validation.py` | Independent stdlib validation/replay of the 12-direction real-render study; tamper fail-closed |
| `cc_lab/registry.py` | Renderer registry loading, `predict`/alpha capability queries and model module/function lookup |
| `config/renderers/*.json` | Per-renderer capability, alpha and model registration |
| `tests/test_models.py` | `unittest` model verification and behavior tests |
| `tests/test_renderman.py` | `unittest` RenderMan config, real-data/model validation and adapter helper tests |
| `tests/test_cross_conversion.py` | `unittest` all-direction scenario/baseline/fitting, 400-patch/patch-grid, camera calibration and validator tamper tests |
| `tests/test_registry.py` | `unittest` virtual renderer extension and capability filtering tests |
| `docs/MODELS.md` | This document |
