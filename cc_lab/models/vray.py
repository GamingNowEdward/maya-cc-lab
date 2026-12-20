"""Forward RGB model for Maya ``VRayColorCorrection``.

Native Maya node defaults:
    lightness_mode=0 (Standard), adv_exposure_mode=0 (Gain), brightness=0,
    contrast=1, saturation=0 (this is the plus_one neutral), hue_shift=0,
    hue_tint=[0,0,0], tint_strength=0,
    rewire_red=0, rewire_green=1, rewire_blue=2, rewire_alpha=3,
    adv_brightness=1, adv_offset=0, adv_contrast=1, adv_base=1,
    adv_printer_lights_per=0,
    adv_use_red/green/blue=False,
    adv_rgb_brightness=[1,1,1], adv_rgb_contrast=[1,1,1],
    adv_rgb_base=[1,1,1], adv_rgb_offset=[0,0,0].

The two mode families are separate:
  * Standard (lightness_mode == 0) ignores all adv_* attributes:
        z = 0.5 + (y - 0.5) * contrast + brightness; out = max(z, 0)
  * Advanced (lightness_mode != 0) ignores Standard contrast/brightness.

Color stage (all modes), in order:
  1. rewire x from enum codes:
     0 R, 1 G, 2 B, 3 Alpha, 4 1-R, 5 1-G, 6 1-B, 7 1-Alpha,
     8 arithmetic mean (R+G+B)/3, 9 One, 10 Zero.
     When alpha is not supplied, RGB-only file textures use implicit
     Alpha = Rec.601 luma 0.3 R + 0.59 G + 0.11 B (verified on accepted
     probes).  Caller may pass alpha= explicitly for stored file alpha or a
     constant texture_map (alpha=1).  rewire_alpha selects the alpha output
     and has no effect on modeled RGB.
  2. mid = (max(x) + min(x)) / 2.  If mid < -1e-9 (float tolerance), the
     pixel's color stage is forced to FLOOR = -1e-4 in every channel.
  3. saturation (plus_one encoding): y = mid + (1 + saturation) * (x - mid),
     automatically using mid from the (possibly gated) x.
  4. hue_shift != 0: unbounded HSV H <- (H + hue_shift) mod 360, keep S, V.
  5. tint_strength != 0: H_t = HSV hue of hue_tint; H <- H + (H_t - H) *
     tint_strength (direct linear interpolation, not shortest arc), keep S, V.
  6. floor: y = max(y, FLOOR) per channel; gated pixels stay FLOOR.

Advanced mode (lightness_mode == 1), in order:
    factor = exposure_factor(adv_brightness, adv_exposure_mode,
                             adv_printer_lights_per)
    y = y * factor
    y = curve(y, adv_base, adv_contrast)
    y = y + adv_offset                       # plain add, NaN propagates
    for c in R,G,B where adv_use_{red,green,blue} is true:
        y[c] = y[c] * exposure_factor(adv_rgb_brightness[c], mode, per)
        y[c] = curve(y[c], adv_rgb_base[c], adv_rgb_contrast[c])
        y[c] = y[c] + adv_rgb_offset[c]      # plain add
    out = 0 where NaN else max(y, 0)         # floor at 0, no upper clamp

    exposure_factor(value, mode, per):
        Gain (0): value; F-Stops (1): 2 ** value; Printer Lights (2): per ** value
        per == 0 -> 0.  A negative per with a non-integer value is unresolved
        and raises ValueError (integer exponents follow signed power).
    curve(v, base, contrast):
        contrast == 1 -> v; else base * (v / base) ** (1 / contrast)
        v == 0 -> 0; v < 0 with non-integer exponent -> NaN (later turned into
        0 after offsets, so offsets are lost); v < 0 with integer exponent
        (e.g. contrast 0.5 -> power 2) is positive following IEEE power.
        base <= 0 or contrast <= 0 raises ValueError.

Evidence and limits:
- The FLOOR, mid<0 gate, plain additive offsets, Standard no pre-clamp, and
  negative/integer-power behavior are supported by fit plus accepted history
  and stress evidence.  Mode isolation, F-Stop/Printer units, per-channel
  order, and implicit Rec.601 Alpha are confirmed by accepted extra probes.
- Not modeled: hidden V-Ray float crosstalk on exact-zero / intermediate-zero
  channels (about 1e-8..2.7e-7).  Through non-unit powers or plain offsets this
  can amplify or drop an offset when a color-stage channel lands on 0 or the
  negative floor; exact-zero channels with contrast != 1 or non-zero offsets
  are a known unpredictable boundary.  Safe envelope: all color-stage channels
  >= ~1e-3 before powers/offsets; extreme powers (e.g. adv_contrast 0.01 on HDR
  8) overflow float32 and fail natively; large outputs are validated only by
  relative error.
- Inputs with NaN/Inf, negative adv_base/adv_contrast, negative per with
  non-integer exponents, and non-enum rewire/mode codes are unsupported and
  raise or are unvalidated as noted.  Unknown attribute names are ignored.
"""

from __future__ import annotations

from collections.abc import Mapping
from numbers import Real

import numpy as np

from ._common import as_nx3

FLOOR = -1.0e-4
MID_GATE_EPS = 1.0e-9

DEFAULTS = {
    "lightness_mode": 0,
    "adv_exposure_mode": 0,
    "brightness": 0.0,
    "contrast": 1.0,
    "saturation": 0.0,
    "hue_shift": 0.0,
    "hue_tint": [0.0, 0.0, 0.0],
    "tint_strength": 0.0,
    "rewire_red": 0,
    "rewire_green": 1,
    "rewire_blue": 2,
    "rewire_alpha": 3,
    "adv_brightness": 1.0,
    "adv_offset": 0.0,
    "adv_contrast": 1.0,
    "adv_base": 1.0,
    "adv_printer_lights_per": 0.0,
    "adv_use_red": False,
    "adv_use_green": False,
    "adv_use_blue": False,
    "adv_rgb_brightness": [1.0, 1.0, 1.0],
    "adv_rgb_contrast": [1.0, 1.0, 1.0],
    "adv_rgb_base": [1.0, 1.0, 1.0],
    "adv_rgb_offset": [0.0, 0.0, 0.0],
}

_VECTOR_ATTRS = ("hue_tint", "adv_rgb_brightness", "adv_rgb_contrast",
                 "adv_rgb_base", "adv_rgb_offset")
_ENUM_ATTRS = ("lightness_mode", "adv_exposure_mode", "rewire_red",
               "rewire_green", "rewire_blue", "rewire_alpha")
_BOOL_ATTRS = ("adv_use_red", "adv_use_green", "adv_use_blue")


def _coerce_vector(value):
    if isinstance(value, (list, tuple)) and len(value) == 1 and isinstance(value[0], (list, tuple)):
        value = value[0]
    if np.isscalar(value) and not isinstance(value, (str, bytes, bool)):
        return np.array([float(value)] * 3, dtype=float)
    arr = np.asarray(value, dtype=float).reshape(-1)
    if arr.size != 3:
        raise ValueError("Expected 3-vector, got %r" % (value,))
    return arr


def normalize_attrs(attrs=None):
    out = {}
    for key, default in DEFAULTS.items():
        out[key] = _coerce_vector(default) if key in _VECTOR_ATTRS else default
    if attrs is None:
        return out
    if not isinstance(attrs, Mapping):
        raise TypeError("attrs must be a mapping or None")
    for key, value in attrs.items():
        if key not in out:
            continue
        if key in _VECTOR_ATTRS:
            out[key] = _coerce_vector(value)
        elif key in _ENUM_ATTRS:
            out[key] = int(value)
        elif key in _BOOL_ATTRS:
            out[key] = bool(value)
        else:
            if isinstance(value, bool) or not isinstance(value, Real):
                raise TypeError("%s must be numeric" % key)
            out[key] = float(value)
    return out


def hsv_from_rgb(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    maxc = np.max(rgb, axis=-1)
    minc = np.min(rgb, axis=-1)
    delta = maxc - minc
    hue = np.zeros_like(maxc, dtype=float)
    nz = delta != 0.0
    mr = nz & (maxc == r)
    mg = nz & (maxc == g) & ~mr
    mb = nz & (maxc == b) & ~mr & ~mg
    hue[mr] = (((g[mr] - b[mr]) / delta[mr]) % 6.0) * 60.0
    hue[mg] = (((b[mg] - r[mg]) / delta[mg]) + 2.0) * 60.0
    hue[mb] = (((r[mb] - g[mb]) / delta[mb]) + 4.0) * 60.0
    hue = np.mod(hue, 360.0)
    sat = np.zeros_like(maxc, dtype=float)
    nonzero = maxc != 0.0
    sat[nonzero] = delta[nonzero] / maxc[nonzero]
    return hue, sat, maxc


def rgb_from_hsv(hue, sat, val):
    hue = np.mod(hue, 360.0)
    sat = np.asarray(sat, dtype=float)
    val = np.asarray(val, dtype=float)
    c = val * sat
    hp = hue / 60.0
    x = c * (1.0 - np.abs(np.mod(hp, 2.0) - 1.0))
    z = np.zeros_like(c)
    r = np.zeros_like(c)
    g = np.zeros_like(c)
    b = np.zeros_like(c)
    sections = [
        ((hp >= 0.0) & (hp < 1.0), (c, x, z)),
        ((hp >= 1.0) & (hp < 2.0), (x, c, z)),
        ((hp >= 2.0) & (hp < 3.0), (z, c, x)),
        ((hp >= 3.0) & (hp < 4.0), (z, x, c)),
        ((hp >= 4.0) & (hp < 5.0), (x, z, c)),
        ((hp >= 5.0) & (hp < 6.0), (c, z, x)),
    ]
    for cond, (sr, sg, sb) in sections:
        r[cond] = sr[cond]
        g[cond] = sg[cond]
        b[cond] = sb[cond]
    m = val - c
    return np.stack([r + m, g + m, b + m], axis=-1)


def _rewire_samples(rgb, attrs, alpha=None):
    r = rgb[..., 0]
    g = rgb[..., 1]
    b = rgb[..., 2]
    if alpha is None:
        # RGB-only V-Ray file textures expose an implicit Rec.601-luma alpha.
        alpha = 0.3 * r + 0.59 * g + 0.11 * b
    else:
        alpha = np.broadcast_to(np.asarray(alpha, dtype=float), r.shape)
    mean = (r + g + b) / 3.0
    table = {
        0: r, 1: g, 2: b, 3: alpha,
        4: 1.0 - r, 5: 1.0 - g, 6: 1.0 - b, 7: 1.0 - alpha,
        8: mean, 9: np.ones_like(r), 10: np.zeros_like(r),
    }
    codes = [int(attrs["rewire_red"]), int(attrs["rewire_green"]),
             int(attrs["rewire_blue"])]
    if any(code not in table for code in codes):
        raise ValueError("Invalid rewire code in %r" % (codes,))
    return np.stack([table[code] for code in codes], axis=-1)


def color_stage(rgb, attrs, alpha=None):
    x = _rewire_samples(rgb, attrs, alpha)
    mid_pre = (np.max(x, axis=-1, keepdims=True) + np.min(x, axis=-1, keepdims=True)) / 2.0
    gate = mid_pre[..., 0] < -MID_GATE_EPS
    if np.any(gate):
        x = np.where(gate[..., None], FLOOR, x)
    sat_raw = float(attrs["saturation"])
    mid = (np.max(x, axis=-1, keepdims=True) + np.min(x, axis=-1, keepdims=True)) / 2.0
    y = mid + (1.0 + sat_raw) * (x - mid)
    hue_shift = float(attrs["hue_shift"])
    tint_strength = float(attrs["tint_strength"])
    if (hue_shift != 0.0 or tint_strength != 0.0) and not np.all(gate):
        h, s, v = hsv_from_rgb(y)
        if hue_shift != 0.0:
            h = np.mod(h + hue_shift, 360.0)
        if tint_strength != 0.0:
            tint = np.asarray(attrs["hue_tint"], dtype=float)
            th, _, _ = hsv_from_rgb(tint.reshape(1, 3))
            h = h + (float(th[0]) - h) * tint_strength
        y = rgb_from_hsv(h, s, v)
    y = np.maximum(y, FLOOR)
    if np.any(gate):
        y = np.where(gate[..., None], FLOOR, y)
    return y


def exposure_factor(value, exposure_mode, printer_per):
    mode = int(exposure_mode)
    value = float(value)
    if mode == 0:
        return value
    if mode == 1:
        return 2.0 ** value
    if mode == 2:
        per = float(printer_per)
        if per > 0.0:
            return per ** value
        if per == 0.0:
            return 0.0
        if not value.is_integer():
            raise ValueError("Negative per with non-integer brightness unresolved")
        return per ** int(value)
    raise ValueError("Invalid adv_exposure_mode: %r" % exposure_mode)


def curve(value, base, contrast):
    base = float(base)
    contrast = float(contrast)
    if base <= 0.0:
        raise ValueError("Base pivot must be positive, got %r" % base)
    if contrast <= 0.0:
        raise ValueError("Contrast exponent must be positive, got %r" % contrast)
    value = np.asarray(value, dtype=float)
    if contrast == 1.0:
        return value.copy()
    with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
        return base * np.power(value / base, 1.0 / contrast)


def predict(rgb, attrs=None, alpha=None):
    """Predict (N, 3) linear RGB for native VRayColorCorrection attrs."""
    arr = as_nx3(rgb)
    a = normalize_attrs(attrs)
    y = color_stage(arr, a, alpha)
    if int(a["lightness_mode"]) == 0:
        z = 0.5 + (y - 0.5) * float(a["contrast"]) + float(a["brightness"])
        return np.maximum(z, 0.0)
    emode = int(a["adv_exposure_mode"])
    per = float(a["adv_printer_lights_per"])
    factor = exposure_factor(a["adv_brightness"], emode, per)
    y = y * factor
    y = curve(y, a["adv_base"], a["adv_contrast"])
    y = y + float(a["adv_offset"])
    use = [bool(a["adv_use_red"]), bool(a["adv_use_green"]),
           bool(a["adv_use_blue"])]
    rgb_brightness = np.asarray(a["adv_rgb_brightness"], dtype=float)
    rgb_contrast = np.asarray(a["adv_rgb_contrast"], dtype=float)
    rgb_base = np.asarray(a["adv_rgb_base"], dtype=float)
    rgb_offset = np.asarray(a["adv_rgb_offset"], dtype=float)
    for c in range(3):
        if not use[c]:
            continue
        y[..., c] = y[..., c] * exposure_factor(rgb_brightness[c], emode, per)
        y[..., c] = curve(y[..., c], rgb_base[c], rgb_contrast[c])
        y[..., c] = y[..., c] + rgb_offset[c]
    return np.where(np.isnan(y), 0.0, np.maximum(y, 0.0))
