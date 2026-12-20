"""Forward RGB model for Maya ``RedshiftColorCorrection``.

Implements the smooth fit/stress-derived ColorCorrection equations plus the
binary16 transport structure identified by the accepted edge audit.  The
default effective pipeline is::

    x_cc = Q16(rgb)                       # Redshift binary16 input rounding
    y_cc = F(x_cc; attrs)                 # stage equations below
    z    = Q16(y_cc) * OUTPUT_GAIN        # binary16 output rounding + path bias
    out  = z * min(1, LUMA_CAP / luma(z)) # Rec.709 luma cap, chroma preserving

Q16 is IEEE-754 binary16 round-to-nearest-even.  Values beyond the finite
binary16 range are saturated to +/-65504 by this implementation because native
behaviour there is outside the validated envelope; that guard only affects
values outside tested evidence.

Native defaults: updatedMode=True, xsiMode=False, level=1, gamma=1,
contrast=0.5, saturation=1, hue=0.  Missing keys take these defaults; unknown
keys are ignored.  ``xsiMode`` is dormant in the smooth model (including the
updated near-neutral branch); it can only matter at the native legacy
contrast=1 singularity, which is not representable by a smooth function.

Preprocessing (both modes):
    y = abs(rgb)
    y = max(y, 0) ** (1 / gamma)
    if contrast != 0.5:  c_eff = min(contrast, 1 - 1e-5)
        t = 2x - 1
        C_c(x) = 0.5 + 0.5 * (c * t) / ((1 - c) + (2c - 1) * |t|)
        c <= 0: 0 at x==0, 1 at x==1, else 0.5

Updated mode (updatedMode is true), operation order:
    1. near-neutral chroma collapse: mx=max(y), mn=min(y),
       S=(mx-mn)/mx (0 if mx==0); if S < 1/64 replace RGB by grey
       L=(mx+mn)/2.  The threshold is fit-derived and bracketed tightly by
       edge probes; treat |S - 1/64| < ~1e-4 as an uncertain boundary.
    2. hue: HSV hue rotation by hue degrees (only if hue != 0).
    3. saturation: V=max(R,G,B); y = max(V + saturation*(y - V), 0).
    4. level: y = level*y; clamp to >= 0.

Legacy / default / XSI mode (updatedMode is false), operation order:
    1. clip RGB to [0, 1] after gamma/contrast.
    2. single HSL stage: H += hue/360, S *= saturation, L *= level, then
       standard HSL->RGB evaluated for extrapolated L; clamp final RGB >= 0.
       (Updated uses HSV saturation anchored at V=max; legacy uses HSL with
       multiplied S and L, so the two modes are not interchangeable.)

Luma cap (all modes): luma = 0.2126 R + 0.7152 G + 0.0722 B; when luma > 21.113
scale all channels by 21.113/luma (chroma preserved; single channels may still
exceed 21.113).  No per-channel upper clamp exists.

Evidence and limits:
- Fit-derived: contrast curve at c=1 (1e-5 floor) and updated near-neutral
  collapse.  Stress-derived (fitted/non-independent on that evidence): abs()
  for negative input and the Rec.709 luma cap.  Binary16 input/output rounding
  and OUTPUT_GAIN come from accepted edge probes; banks of accepted holdout and
  stress cases are reproduced well within tolerance.
- Not modeled: downstream zero-channel floor (~1e-4) and small board-dependent
  gain drift; legacy contrast=1 in HDR near-white / near-primary regions has
  native discrete pathologies (0, grey, or luma-capped branches depending on
  ULP/level/gamma/saturation/xsiMode) that no single smooth formula can match;
  avoid legacy contrast=1 for HDR inputs (use updatedMode or contrast<=0.9999).
- Near updated-chroma threshold and steep contrast/gamma poles amplify tiny
  upstream sampling noise; values outside the validated input range or with
  NaN/Inf are unvalidated.  gamma must be > 0.
"""

from __future__ import annotations

from collections.abc import Mapping
from numbers import Real

import numpy as np

from ._common import as_nx3

DEFAULTS = {
    "xsiMode": False,
    "updatedMode": True,
    "level": 1.0,
    "gamma": 1.0,
    "contrast": 0.5,
    "saturation": 1.0,
    "hue": 0.0,
}

CONTRAST_EPS = 1.0e-5
CHROMA_COLLAPSE_THRESHOLD = 1.0 / 64.0
LUMA_CAP = 21.113
LUMA_WEIGHTS = np.array([0.2126, 0.7152, 0.0722], dtype=np.float64)
OUTPUT_GAIN = np.array([1.000015, 1.000055, 1.000015], dtype=np.float64)
HALF_MAX = 65504.0

_BOOL_ATTRS = ("xsiMode", "updatedMode")


def normalize_attrs(attrs=None):
    out = {key: (list(value) if isinstance(value, list) else value) for key, value in DEFAULTS.items()}
    if attrs is None:
        return out
    if not isinstance(attrs, Mapping):
        raise TypeError("attrs must be a mapping or None")
    for key, value in attrs.items():
        if key not in out:
            continue
        if key in _BOOL_ATTRS:
            out[key] = bool(value)
        else:
            if isinstance(value, bool) or not isinstance(value, Real):
                raise TypeError("%s must be numeric" % key)
            out[key] = float(value)
    return out


def quantize_binary16(values):
    """Round values to IEEE binary16 (nearest-even); saturate finite overflow."""
    arr = np.asarray(values, dtype=np.float64)
    limited = np.clip(arr, -HALF_MAX, HALF_MAX)
    with np.errstate(over="ignore", invalid="ignore"):
        return limited.astype(np.float16).astype(np.float64)


def contrast_scalar(x, c):
    """Per-channel rational contrast curve with endpoint handling."""
    x = np.asarray(x, dtype=np.float64)
    c = float(c)
    if c <= 0.0:
        return np.where(x == 0.0, 0.0, np.where(x == 1.0, 1.0, 0.5))
    if c >= 1.0:
        return np.where(x < 0.5, 0.0, np.where(x > 0.5, 1.0, 0.5))
    t = 2.0 * x - 1.0
    den = (1.0 - c) + (2.0 * c - 1.0) * np.abs(t)
    return 0.5 + 0.5 * (c * t) / den


def _rgb_to_hsv(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.max(rgb, axis=-1)
    mn = np.min(rgb, axis=-1)
    d = mx - mn
    safe_d = np.where(d > 0.0, d, 1.0)
    hr = ((g - b) / safe_d) % 6.0
    hg = ((b - r) / safe_d) + 2.0
    hb = ((r - g) / safe_d) + 4.0
    h = np.where(mx == r, hr, np.where(mx == g, hg, hb))
    h = np.where(d > 0.0, h / 6.0, 0.0) % 1.0
    s = np.where(mx > 0.0, d / np.where(mx > 0.0, mx, 1.0), 0.0)
    return h, s, mx


def _hsv_to_rgb(h, s, v):
    hp = (h % 1.0) * 6.0
    c = v * s
    x = c * (1.0 - np.abs(hp % 2.0 - 1.0))
    m = v - c
    z = np.zeros_like(v)
    conds = [hp < 1.0, hp < 2.0, hp < 3.0, hp < 4.0, hp < 5.0,
             np.ones_like(hp, dtype=bool)]
    r = np.select(conds, [c, x, z, z, x, c]) + m
    g = np.select(conds, [x, c, c, x, z, z]) + m
    b = np.select(conds, [z, z, x, c, c, x]) + m
    return np.stack([r, g, b], axis=-1)


def _rgb_to_hsl(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.max(rgb, axis=-1)
    mn = np.min(rgb, axis=-1)
    d = mx - mn
    l = 0.5 * (mx + mn)
    denom = 1.0 - np.abs(2.0 * l - 1.0)
    s = np.where(denom > 0.0, d / np.where(denom > 0.0, denom, 1.0), 0.0)
    safe_d = np.where(d > 0.0, d, 1.0)
    hr = ((g - b) / safe_d) % 6.0
    hg = ((b - r) / safe_d) + 2.0
    hb = ((r - g) / safe_d) + 4.0
    h = np.where(mx == r, hr, np.where(mx == g, hg, hb))
    h = np.where(d > 0.0, h / 6.0, 0.0) % 1.0
    return h, s, l


def _hsl_to_rgb(h, s, l):
    hp = (h % 1.0) * 6.0
    c = (1.0 - np.abs(2.0 * l - 1.0)) * s
    x = c * (1.0 - np.abs(hp % 2.0 - 1.0))
    m = l - 0.5 * c
    z = np.zeros_like(l)
    conds = [hp < 1.0, hp < 2.0, hp < 3.0, hp < 4.0, hp < 5.0,
             np.ones_like(hp, dtype=bool)]
    r = np.select(conds, [c, x, z, z, x, c]) + m
    g = np.select(conds, [x, c, c, x, z, z]) + m
    b = np.select(conds, [z, z, x, c, c, x]) + m
    return np.stack([r, g, b], axis=-1)


def _hue_rotate_hsv(rgb, degrees):
    if float(degrees) == 0.0:
        return rgb
    h, s, v = _rgb_to_hsv(rgb)
    return _hsv_to_rgb(h + float(degrees) / 360.0, s, v)


def _predict_updated(rgb, a):
    y = np.abs(rgb)
    gamma = float(a["gamma"])
    if gamma != 1.0:
        if gamma <= 0.0:
            raise ValueError("gamma must be > 0")
        y = np.power(np.maximum(y, 0.0), 1.0 / gamma)
    contrast = float(a["contrast"])
    if contrast != 0.5:
        y = contrast_scalar(y, min(contrast, 1.0 - CONTRAST_EPS))
        y = np.maximum(y, 0.0)
    # 1. near-neutral chroma collapse (post-contrast HSV saturation)
    mx = np.max(y, axis=-1)
    mn = np.min(y, axis=-1)
    delta = mx - mn
    sat_ratio = np.where(mx > 0.0, delta / np.where(mx > 0.0, mx, 1.0), 0.0)
    collapse = sat_ratio < CHROMA_COLLAPSE_THRESHOLD
    if np.any(collapse):
        gray = 0.5 * (mx + mn)
        y = np.where(collapse[..., None], gray[..., None], y)
    # 2. hue (HSV rotation)
    hue = float(a["hue"])
    if hue != 0.0:
        y = _hue_rotate_hsv(y, hue)
    # 3. saturation anchored at V=max, clamped below at 0, no upper clamp
    saturation = float(a["saturation"])
    if saturation != 1.0:
        v = np.max(y, axis=-1, keepdims=True)
        y = v + saturation * (y - v)
        y = np.maximum(y, 0.0)
    # 4. level
    level = float(a["level"])
    if level != 1.0:
        y = y * level
    return np.maximum(y, 0.0)


def _predict_legacy(rgb, a):
    y = np.abs(rgb)
    gamma = float(a["gamma"])
    if gamma != 1.0:
        if gamma <= 0.0:
            raise ValueError("gamma must be > 0")
        y = np.power(np.maximum(y, 0.0), 1.0 / gamma)
    contrast = float(a["contrast"])
    if contrast != 0.5:
        y = contrast_scalar(y, min(contrast, 1.0 - CONTRAST_EPS))
    y = np.clip(y, 0.0, 1.0)
    h, s, l = _rgb_to_hsl(y)
    hue = float(a["hue"])
    if hue != 0.0:
        h = (h + hue / 360.0) % 1.0
    saturation = float(a["saturation"])
    if saturation != 1.0:
        s = s * saturation
    level = float(a["level"])
    if level != 1.0:
        l = l * level
    y = _hsl_to_rgb(h, s, l)
    return np.maximum(y, 0.0)


def predict(rgb, attrs=None):
    """Predict (N, 3) linear RGB for native RedshiftColorCorrection attrs."""
    arr = as_nx3(rgb)
    a = normalize_attrs(attrs)
    x = quantize_binary16(arr)
    if bool(a["updatedMode"]):
        y = _predict_updated(x, a)
    else:
        y = _predict_legacy(x, a)
    y = quantize_binary16(y) * OUTPUT_GAIN
    luma = y @ LUMA_WEIGHTS
    scale = np.where(luma > LUMA_CAP, LUMA_CAP / np.where(luma > 0.0, luma, 1.0), 1.0)
    return y * scale[..., None]
