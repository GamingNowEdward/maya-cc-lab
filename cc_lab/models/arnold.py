"""Forward RGB model for Maya Arnold ``aiColorCorrect``.

Derived from clean official Maya Render Sequence evidence (fit plus accepted
holdout/stress validation).  The model works in scene-linear ACEScg RGB and
does not desaturate/clamp final output.

Stage order (order-discrimination evidence rejects reordering):
    1. invert        x = 1 - x                       (only if invert)
    2. gamma         x ** (1 / gamma) for x > 0; non-positive x pass through
    3. saturation    HSV: S' = clamp(S * saturation, 0, 1), V = max(R, G, B)
    4. hueShift      HSV hue rotation by hueShift turns (1.0 == 360 degrees),
                     clamping S to [0, 1] for the HSV round trip
                     (saturation precedes hue: S > 1 with negative values
                     makes the two orders observably different)
    5. contrast      contrast * (x - contrastPivot) + contrastPivot
    6. gain          x * (2 ** exposure) * multiply
    7. add           x + add
    8. mask          original + mask * (x - original); original is the raw input

Alpha attributes (invertAlpha, alphaIsLuminance, alphaMultiply, alphaAdd) do
not affect RGB in the measured data and are accepted but ignored.  Output
alpha and transparency channels are not modeled (alpha output unsupported).

Attribute names found in attrs but not listed in DEFAULTS are ignored.  The
validated attribute envelope is gamma [0.25, 4], contrast [0, 3],
contrastPivot [0, 1], saturation [0, 2], hueShift [-1, 1], exposure [-4, 4],
mask [0, 1], multiply per channel [-0.5, 8], add per channel [-1, 1].
Negative saturation, gamma <= 0, NaN/Inf and extrapolated mask values are
unvalidated.
"""

from __future__ import annotations

from collections.abc import Mapping
from numbers import Real

import numpy as np

from ._common import as_nx3

DEFAULTS = {
    "invert": False,
    "invertAlpha": False,
    "alphaIsLuminance": False,
    "gamma": 1.0,
    "hueShift": 0.0,
    "saturation": 1.0,
    "contrast": 1.0,
    "contrastPivot": 0.18,
    "exposure": 0.0,
    "multiply": [1.0, 1.0, 1.0],
    "add": [0.0, 0.0, 0.0],
    "mask": 1.0,
    "alphaMultiply": 1.0,
    "alphaAdd": 0.0,
}

_BOOL_ATTRS = ("invert", "invertAlpha", "alphaIsLuminance")
_VECTOR_ATTRS = ("multiply", "add")


def normalize_attrs(attrs=None):
    """Merge attrs with native defaults and validate supported attribute types."""
    merged = {}
    for key, default in DEFAULTS.items():
        if isinstance(default, list):
            merged[key] = [float(v) for v in default]
        elif isinstance(default, bool):
            merged[key] = bool(default)
        else:
            merged[key] = float(default)
    if attrs is None:
        return merged
    if not isinstance(attrs, Mapping):
        raise TypeError("attrs must be a mapping or None")
    for key, value in attrs.items():
        if key not in DEFAULTS:
            continue
        if key in _VECTOR_ATTRS:
            if isinstance(value, Real) and not isinstance(value, bool):
                vals = [float(value)] * 3
            else:
                vals = [float(v) for v in value]
                if len(vals) != 3:
                    raise ValueError("%s must have 3 components" % key)
            merged[key] = vals
        elif key in _BOOL_ATTRS:
            if not isinstance(value, bool):
                raise TypeError("%s must be bool" % key)
            merged[key] = value
        else:
            if isinstance(value, bool) or not isinstance(value, Real):
                raise TypeError("%s must be numeric" % key)
            merged[key] = float(value)
    return merged


def rgb_to_hsv(rgb):
    """Vectorized RGB->HSV with V=max(rgb), S=(max-min)/max for max>0.

    Negative max returns S=0 (observed all-nonpositive branch).  H is in turns
    [0, 1); delta==0 or max<=0 gives H=0.
    """
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    maxc = np.maximum(np.maximum(r, g), b)
    minc = np.minimum(np.minimum(r, g), b)
    delta = maxc - minc
    v = maxc
    pos = maxc > 0.0
    nz = delta > 0.0
    s = np.where(pos & nz, delta / np.where(pos, maxc, 1.0), 0.0)
    rmax = (maxc == r) & nz
    gmax = (maxc == g) & nz & ~rmax
    bmax = (maxc == b) & nz & ~rmax & ~gmax
    safe_delta = np.where(delta > 0.0, delta, 1.0)
    h_r = (((g - b) / safe_delta) % 6.0) / 6.0
    h_g = (((b - r) / safe_delta) + 2.0) / 6.0
    h_b = (((r - g) / safe_delta) + 4.0) / 6.0
    h = np.where(rmax, h_r, 0.0)
    h = np.where(gmax, h_g, h)
    h = np.where(bmax, h_b, h)
    h = np.mod(h, 1.0)
    h = np.where(nz & (maxc > 0.0), h, 0.0)
    return h, s, v


def hsv_to_rgb(h, s, v):
    """Vectorized HSV->RGB (S in [0, 1], also used for S > 1 round trips)."""
    h = np.mod(np.asarray(h, dtype=np.float64), 1.0)
    s = np.asarray(s, dtype=np.float64)
    v = np.asarray(v, dtype=np.float64)
    c = v * s
    hp = h * 6.0
    x = c * (1.0 - np.abs(np.mod(hp, 2.0) - 1.0))
    m = v - c
    z = np.zeros_like(v)
    region = np.floor(hp).astype(np.int64) % 6
    r = np.select([region == 0, region == 1, region == 4, region == 5], [c, x, x, c], default=z)
    g = np.select([region == 0, region == 1, region == 2, region == 3], [x, c, c, x], default=z)
    b = np.select([region == 2, region == 3, region == 4, region == 5], [x, c, c, x], default=z)
    return np.stack([r + m, g + m, b + m], axis=-1)


def _apply_hsv_saturation(rgb, saturation):
    if saturation == 1.0:
        return rgb
    h, s, v = rgb_to_hsv(rgb)
    s2 = np.clip(s * saturation, 0.0, 1.0)
    # All-nonpositive RGB has s=0 and v=max<=0, so it collapses to [v, v, v].
    return hsv_to_rgb(h, s2, v)


def _apply_hue_shift(rgb, hue_shift):
    if hue_shift == 0.0:
        return rgb
    h, s, v = rgb_to_hsv(rgb)
    h2 = np.mod(h + hue_shift, 1.0)
    # Hue rotation clamps S to [0, 1]; this is observable when invert yields S > 1.
    return hsv_to_rgb(h2, np.clip(s, 0.0, 1.0), v)


def predict(rgb, attrs=None):
    """Predict (N, 3) linear RGB for native aiColorCorrect attrs."""
    arr = as_nx3(rgb)
    p = normalize_attrs(attrs)
    original = arr.copy()
    x = arr.copy()

    if p["invert"]:
        x = 1.0 - x

    gamma = p["gamma"]
    if gamma != 1.0:
        if gamma <= 0.0:
            raise ValueError("gamma must be > 0")
        pos = x > 0.0
        safe = np.where(pos, x, 1.0)
        x = np.where(pos, np.power(safe, 1.0 / gamma), x)

    if p["saturation"] != 1.0:
        x = _apply_hsv_saturation(x, p["saturation"])
    if p["hueShift"] != 0.0:
        x = _apply_hue_shift(x, p["hueShift"])

    if p["contrast"] != 1.0 or p["contrastPivot"] != 0.18:
        x = p["contrast"] * (x - p["contrastPivot"]) + p["contrastPivot"]

    multiply = np.asarray(p["multiply"], dtype=np.float64)
    if p["exposure"] != 0.0 or np.any(multiply != 1.0):
        gain = 2.0 ** p["exposure"] if p["exposure"] != 0.0 else 1.0
        x = x * gain * multiply

    add = np.asarray(p["add"], dtype=np.float64)
    if np.any(add != 0.0):
        x = x + add

    if p["mask"] != 1.0:
        x = original + p["mask"] * (x - original)
    return x
