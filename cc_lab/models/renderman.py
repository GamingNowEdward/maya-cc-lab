"""Forward RGB model for RenderMan ``PxrColorCorrect``.

Derived from the shader logic exposed by the installed RenderMan 28.0
``PxrColorCorrect.oso`` and validated against real Maya 2027/RIS renders of
synthetic ACEScg charts.

Operation order (all steps are per channel except HSV and mask mixing):

    1. mask      maskValue = inputMask; invertMask flips to 1 - inputMask;
                 mixMask blends from 0: maskValue = mix(0, maskValue, mixMask)
    2. if maskValue > 0:
         a. input range  (f - inputMin) / (inputMax - inputMin); neutral 0..1
         b. gamma        max(f, 0) ** (1 / max(gamma, 1e-5)); neutral 1
         c. contrast     power curve around contrastPivot:
                         C = min(clamp(contrast,-1,1)*0.5 + 0.5, 0.999)
                         power = log(1-C) / F_LOGDOTFIVE
                         signedPivot flips with the sign of f relative to pivot
                         result = abs(f / pivot) ** power * signedPivot
         d. rgbGain      result *= rgbGain
         e. HSV          RGB->HSV, hue = fmod(hue + hsv.hue, 1),
                         S = clamp(S * hsv.saturation, 0, 1),
                         V = clamp(V * hsv.value, 0, 1), HSV->RGB
         f. exposure     result *= 2 ** exposure
         g. output range (outputMax - outputMin) * f + outputMin; neutral 0..1
         h. clampOutput  clamp(result, clampMin, clampMax) when enabled
    3. final mix    inputRGB + maskValue * (resultRGB - inputRGB)

The mask multiplies into a single scalar; native defaults are inputMask=1,
invertMask=False, mixMask=1, inputMin=[0,0,0], inputMax=[1,1,1],
gamma=[1,1,1], contrast=[0,0,0], contrastPivot=[0.5,0.5,0.5],
rgbGain=[1,1,1], hsv=[0,1,1], exposure=0, outputMin=[0,0,0],
outputMax=[1,1,1], clampOutput=False, clampMin=[0,0,0], clampMax=[1,1,1].
Missing keys take these defaults; unknown keys are ignored.

Evidence and limits:
- Validated on real Maya 2027 / RenderMan 28.0 RIS synthetic 24-patch datasets:
  configured controls/probe, attribute semantics, masks, negative/mixed-sign/
  HDR boundary inputs (down to -1000 and up to 60000), extreme half-float
  overflow/underflow inputs (up to 1e10 and subnormal 1e-12), an overflow/
  zero-pivot limit probe and an RGBA-alpha texture probe (all real cells under
  data/render/renderman_maya2027_*).  Per-channel gamma, contrast/pivot, gain,
  HSV hue/saturation/value, input/output range, clamp output, mask/mix/invert,
  combined multi-stage order and zero contrastPivot semantics were exercised.
- Texture path separation: RenderMan for Maya converts the source EXR with
  rmanoiiotool -d half into a 256x256 half-float mipmapped .tex before shading.
  Applying :func:`texture_transfer` (saturate to +/-65504, binary16 rounding
  including underflow) to the raw palette reproduces measured bypass cells to
  <=4.2e-9 relative and lets :func:`predict` match all normal/negative/HDR/
  extreme validation cells from source inputs: <=5.12e-5 absolute on
  semantics/combined stages, <=4.87e-7 on extreme inputs and <=7.74e-4
  absolute (relative <=1.2e-7 at 60000-scale outputs) on boundary mask cases.
  Spatial resize/mip filtering is not modeled beyond uniform patch-center crops.
- Neutral defaults are identity on [0,1] inputs (bypass/neutral agree within
  4.5e-8); on deliberately out-of-range negative/HDR/extreme palettes neutral
  differs from bypass because native range/HSV/output clamping applies.  That
  is shader behavior, not texture error, and is matched from measured bypass
  inputs.
- HSV runs every time (including neutral defaults) and clamps S and V to
  [0,1], so intermediate contrast/gain values above 1 or below 0 are clamped
  and coupled through HSV exactly as in the measured native behavior.
- contrastPivot=0 with non-zero contrast is the native division-by-zero edge:
  real boundary-palette renders returned 0 in that channel for all finite
  inputs (residual 2.38e-7); contrast=0 remains exact identity for any pivot.
- gamma <= 0 follows max(gamma, 1e-5) on inputs <=1 (including f=0).  For f>1
  the exponent can overflow: real renders returned finite saturated primaries
  (e.g. [1,0,0] / [0,1,0]) without NaN/Inf, but that overflow rule is not
  modeled; this model raises ValueError instead of returning non-finite values.
  NaN/Inf inputs are unsupported; non-finite attributes raise ValueError.
- No alpha channel/transparency/compositing is modeled: PxrColorCorrect is
  RGB-only (no alpha/transparency ports), real RGBA texture alpha variation
  left RGB and interior output alpha unchanged, and the public API rejects
  alpha.  File outAlpha is only a scalar source connectable to inputMask or
  material presence in the node probe; that scalar-mask wiring is not a color
  alpha channel and is not part of the measured alpha validation.
- Output R/G/B scalar ports, inputMin==inputMax edge behavior beyond the
  formula and compensation nodes are not modeled; unknown attrs are ignored.
"""

from __future__ import annotations

from collections.abc import Mapping
from numbers import Real

import numpy as np

from ._common import as_nx3

F_LOGDOTFIVE = -0.30102999566

DEFAULTS = {
    "inputMask": 1.0,
    "invertMask": False,
    "mixMask": 1.0,
    "inputMin": [0.0, 0.0, 0.0],
    "inputMax": [1.0, 1.0, 1.0],
    "gamma": [1.0, 1.0, 1.0],
    "contrast": [0.0, 0.0, 0.0],
    "contrastPivot": [0.5, 0.5, 0.5],
    "rgbGain": [1.0, 1.0, 1.0],
    "hsv": [0.0, 1.0, 1.0],
    "exposure": 0.0,
    "outputMin": [0.0, 0.0, 0.0],
    "outputMax": [1.0, 1.0, 1.0],
    "clampOutput": False,
    "clampMin": [0.0, 0.0, 0.0],
    "clampMax": [1.0, 1.0, 1.0],
}

_VECTOR_ATTRS = (
    "inputMin", "inputMax", "gamma", "contrast", "contrastPivot",
    "rgbGain", "hsv", "outputMin", "outputMax", "clampMin", "clampMax",
)
_BOOL_ATTRS = ("invertMask", "clampOutput")


def _coerce_vector(value, name):
    if isinstance(value, (list, tuple)) and len(value) == 1 and isinstance(
            value[0], (list, tuple)):
        value = value[0]
    if isinstance(value, Real) and not isinstance(value, bool):
        numeric = float(value)
        if not np.isfinite(numeric):
            raise ValueError("%s must have 3 finite components" % name)
        return np.array([numeric] * 3, dtype=np.float64)
    try:
        arr = np.asarray(value, dtype=np.float64).reshape(-1)
    except (TypeError, ValueError):
        raise TypeError("%s must be numeric" % name) from None
    if arr.size != 3 or not np.all(np.isfinite(arr)):
        raise ValueError("%s must have 3 finite components" % name)
    return arr


def normalize_attrs(attrs=None):
    """Merge attrs with native defaults and validate supported attribute types."""
    out = {}
    for key, default in DEFAULTS.items():
        if key in _VECTOR_ATTRS:
            out[key] = np.array(default, dtype=np.float64)
        elif key in _BOOL_ATTRS:
            out[key] = bool(default)
        else:
            out[key] = float(default)
    if attrs is None:
        return out
    if not isinstance(attrs, Mapping):
        raise TypeError("attrs must be a mapping or None")
    for key, value in attrs.items():
        if key not in DEFAULTS:
            continue
        if key in _VECTOR_ATTRS:
            out[key] = _coerce_vector(value, key)
        elif key in _BOOL_ATTRS:
            out[key] = bool(value)
        else:
            if isinstance(value, bool) or not isinstance(value, Real):
                raise TypeError("%s must be numeric" % key)
            numeric = float(value)
            if not np.isfinite(numeric):
                raise ValueError("%s must be finite" % key)
            out[key] = numeric
    return out


# RenderMan for Maya's texture manager converts the source EXR to half-float
# before shading (observed command: rmanoiiotool ... -d half ...).  Half-float
# storage saturates finite float32 values to +/-65504 and rounds them to binary16
# (including underflow to zero / subnormals).
TEXTURE_HALF_MAX = 65504.0


def texture_transfer(rgb):
    """Model the RenderMan file-texture half-float conversion seen by shading.

    ``rgb`` is the source synthetic texture RGB (shape (N, 3) or (3,)).
    The RfM texture manager stores it as a half-float mipmapped texture, so
    finite values outside the binary16 range saturate to +/-65504 and values
    round to nearest binary16 (subnormal underflow included).  Spatial
    resize/mip filtering is not modeled; this transform is exact at patch
    centers of uniform synthetic patches and was measured with the real
    boundary/extreme input render cells.  Feed the returned (N, 3) array to
    :func:`predict` to predict rendered cells from raw source palette values.
    """
    arr = as_nx3(rgb)
    clipped = np.clip(arr, -TEXTURE_HALF_MAX, TEXTURE_HALF_MAX)
    with np.errstate(over="ignore", under="ignore", invalid="ignore"):
        return np.asarray(clipped, dtype=np.float16).astype(np.float64)


def _rgb_to_hsv(rgb):
    """Vectorized RGB->HSV matching the shader's transformc behavior for >=0 RGB."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.max(rgb, axis=-1)
    mn = np.min(rgb, axis=-1)
    delta = mx - mn
    safe = np.where(delta > 0.0, delta, 1.0)
    h_r = ((g - b) / safe) % 6.0
    h_g = ((b - r) / safe) + 2.0
    h_b = ((r - g) / safe) + 4.0
    h = np.where(mx == r, h_r, np.where(mx == g, h_g, h_b))
    h = np.where(delta > 0.0, h / 6.0, 0.0) % 1.0
    safe_mx = np.where(mx > 0.0, mx, 1.0)
    s = np.where((mx > 0.0) & (delta > 0.0), delta / safe_mx, 0.0)
    h = np.where((mx > 0.0) & (delta > 0.0), h, 0.0)
    return h, s, mx


def _hsv_to_rgb(h, s, v):
    h = np.mod(np.asarray(h, dtype=np.float64), 1.0)
    s = np.asarray(s, dtype=np.float64)
    v = np.asarray(v, dtype=np.float64)
    hp = h * 6.0
    i = np.floor(hp).astype(np.int64) % 6
    f = hp - np.floor(hp)
    p = v * (1.0 - s)
    q = v * (1.0 - s * f)
    t = v * (1.0 - s * (1.0 - f))
    zeros = np.zeros_like(v)
    r = np.select([i == 0, i == 1, i == 2, i == 3, i == 4, i == 5],
                  [v, q, p, p, t, v], default=zeros)
    g = np.select([i == 0, i == 1, i == 2, i == 3, i == 4, i == 5],
                  [t, v, v, q, p, p], default=zeros)
    b = np.select([i == 0, i == 1, i == 2, i == 3, i == 4, i == 5],
                  [p, p, t, v, v, q], default=zeros)
    return np.stack([r, g, b], axis=-1)


def _apply_hsv(rgb, hsv):
    h, s, v = _rgb_to_hsv(rgb)
    h2 = np.mod(h + hsv[0], 1.0)
    s2 = np.clip(s * hsv[1], 0.0, 1.0)
    v2 = np.clip(v * hsv[2], 0.0, 1.0)
    return _hsv_to_rgb(h2, s2, v2)


def _apply_input_range(rgb, lower, upper):
    out = rgb.copy()
    for c in range(3):
        mn, mx = float(lower[c]), float(upper[c])
        if mn == 0.0 and mx == 1.0:
            continue
        if mn == mx:
            out[..., c] = np.where(rgb[..., c] < mn, 0.0, 1.0)
        else:
            out[..., c] = (rgb[..., c] - mn) / (mx - mn)
    return out


def _apply_output_range(rgb, lower, upper):
    out = rgb.copy()
    for c in range(3):
        mn, mx = float(lower[c]), float(upper[c])
        if mn == 0.0 and mx == 1.0:
            continue
        out[..., c] = (mx - mn) * rgb[..., c] + mn
    return out


def _apply_gamma(rgb, gamma):
    out = rgb.copy()
    for c in range(3):
        g = float(gamma[c])
        if g == 1.0:
            continue
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            values = np.power(
                np.maximum(rgb[..., c], 0.0), 1.0 / max(g, 1e-5))
        if not np.all(np.isfinite(values)):
            raise ValueError(
                "gamma <= 0 exponent overflow for inputs > 1 is not modeled "
                "as finite; measured native output is finite primary saturation "
                "(see rendering docs)")
        out[..., c] = values
    return out


def contrast_scalar(value, contrast, pivot):
    """Per-channel PxrColorCorrect contrast power curve.

    C = min(clamp(contrast,-1,1)*0.5+0.5, 0.999);
    power = log(1-C)/F_LOGDOTFIVE;
    signedPivot = -pivot when f and pivot have opposite signs, else pivot;
    result = abs(f/pivot)**power * signedPivot.

    A zero pivot with non-zero contrast is the native division-by-zero edge:
    real Maya 2027 renders on the negative/HDR boundary palette returned 0 in
    that channel for every finite input, so the model returns zero there.
    Contrast 0 remains exact identity for any pivot.
    """
    f = np.asarray(value, dtype=np.float64)
    contrast = float(contrast)
    pivot = float(pivot)
    if contrast == 0.0:
        return f.copy()
    if pivot == 0.0:
        return np.zeros_like(f)
    C = min(max(contrast, -1.0), 1.0) * 0.5 + 0.5
    C = min(C, 0.999)
    power = np.log(1.0 - C) / F_LOGDOTFIVE
    signed_pivot = np.where(
        ((f < 0.0) & (pivot > 0.0)) | ((f > 0.0) & (pivot < 0.0)),
        -pivot, pivot)
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        result = np.power(np.abs(f / pivot), power) * signed_pivot
    return np.where(f == pivot, f, result)


def _apply_contrast(rgb, contrast, pivot):
    out = rgb.copy()
    for c in range(3):
        if float(contrast[c]) == 0.0:
            continue
        out[..., c] = contrast_scalar(rgb[..., c], contrast[c], pivot[c])
    return out


def predict(rgb, attrs=None):
    """Predict (N, 3) linear RGB for native PxrColorCorrect attrs."""
    arr = as_nx3(rgb)
    a = normalize_attrs(attrs)
    original = arr.copy()
    result = arr.copy()

    mask = float(a["inputMask"])
    if a["invertMask"]:
        mask = 1.0 - mask
    mask = mask * float(a["mixMask"])
    if mask > 0.0:
        result = _apply_input_range(result, a["inputMin"], a["inputMax"])
        result = _apply_gamma(result, a["gamma"])
        result = _apply_contrast(result, a["contrast"], a["contrastPivot"])
        result = result * np.asarray(a["rgbGain"], dtype=np.float64)
        result = _apply_hsv(result, np.asarray(a["hsv"], dtype=np.float64))
        exposure = float(a["exposure"])
        if exposure != 0.0:
            result = result * (2.0 ** exposure)
        result = _apply_output_range(result, a["outputMin"], a["outputMax"])
        if a["clampOutput"]:
            lower = np.asarray(a["clampMin"], dtype=np.float64)
            upper = np.asarray(a["clampMax"], dtype=np.float64)
            result = np.clip(result, lower, upper)
    return original + mask * (result - original)
