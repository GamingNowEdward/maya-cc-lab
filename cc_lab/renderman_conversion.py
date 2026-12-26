"""Declarative parameter conversions between RenderMan and Arnold/Redshift/V-Ray.

Each supported entry converts one scene-linear color-correction operation
through native attribute values of ``PxrColorCorrect`` and one of the three
other renderers.  The mapped values were measured with real Maya 2027 builds
and renders on the synthetic 24-patch chart (see
``data/render/renderman_maya2027_mapping.json``); the rejected entries are
negative controls whose native algorithms cannot be represented by the
counterpart parameter and which fail the scoring rule in real renders.

Scope and limits:
- RenderMan ``PxrColorCorrect`` is paired with Arnold ``aiColorCorrect``,
  Redshift ``RedshiftColorCorrection`` in ``xsiMode=false, updatedMode=true``
  and V-Ray ``VRayColorCorrection`` in ``lightness_mode=1`` advanced gain mode.
  Legacy Redshift modes and other V-Ray mode families are out of scope.
- Conversions are single-parameter mappings (or the RenderMan/V-Ray contrast
  pair) on non-negative synthetic inputs; stage-order interactions across
  multiple simultaneous parameters and negative/HDR behavior across renderers
  are not claimed.
- RenderMan contrast is a per-channel power curve around ``contrastPivot``
  with signed-pivot handling for negative values.  Arnold/Redshift contrast
  algorithms differ and are rejected.  V-Ray's ``curve`` has the same positive
  power form when its base equals the pivot, so contrast and pivot convert
  analytically for positive inputs; V-Ray's negative-value curve behavior can
  differ from RenderMan's signed pivot and is not covered by the measured
  palette.
- RenderMan/Arnold/Redshift saturation share the HSV ``V=max`` pivot; V-Ray
  saturation uses the ``mid=(max+min)/2`` pivot, so saturation is rejected.
"""

from __future__ import annotations

import math
from numbers import Real

F_LOGDOTFIVE = -0.30102999566
SUPPORTED_RENDERERS = ("renderman", "arnold", "redshift", "vray")
RENDERMAN = "renderman"
REDSHIFT_UPDATED = {"xsiMode": False, "updatedMode": True}
VRAY_ADVANCED_GAIN = {"lightness_mode": 1, "adv_exposure_mode": 0}
VRAY_ADVANCED_FSTOPS = {"lightness_mode": 1, "adv_exposure_mode": 1}

# Supported parameter names per directed pair.
SUPPORTED_PARAMETERS = {
    ("renderman", "arnold"): (
        "gain", "offset", "gamma", "contrast", "contrast_pivot",
        "saturation", "hue", "exposure",
    ),
    ("arnold", "renderman"): (
        "gain", "offset", "gamma", "contrast", "contrast_pivot",
        "saturation", "hue", "exposure",
    ),
    ("renderman", "redshift"): ("gain", "gamma", "saturation", "hue"),
    ("redshift", "renderman"): ("gain", "gamma", "saturation", "hue"),
    ("renderman", "vray"): (
        "gain", "offset", "gamma", "contrast", "contrast_pivot",
        "hue", "exposure",
    ),
    ("vray", "renderman"): (
        "gain", "offset", "gamma", "contrast", "contrast_pivot",
        "hue", "exposure",
    ),
}

REJECTED_PARAMETERS = {
    ("renderman", "arnold"): {
        "contrast": (
            "algorithm_mismatch: PxrColorCorrect is a per-channel power curve "
            "around contrastPivot; aiColorCorrect uses a linear contrast around "
            "contrastPivot"),
        "contrast_pivot": (
            "algorithm_mismatch: contrast algorithms differ between "
            "PxrColorCorrect and aiColorCorrect"),
    },
    ("arnold", "renderman"): {
        "contrast": "algorithm_mismatch: linear vs power contrast curve",
        "contrast_pivot": "algorithm_mismatch: linear vs power contrast curve",
    },
    ("renderman", "redshift"): {
        "contrast": (
            "algorithm_mismatch: PxrColorCorrect power contrast vs "
            "RedshiftColorCorrection updated contrast curve"),
        "contrast_pivot": "algorithm_mismatch: contrast algorithms differ",
    },
    ("redshift", "renderman"): {
        "contrast": "algorithm_mismatch: Redshift contrast vs PxrColorCorrect power contrast",
        "contrast_pivot": "algorithm_mismatch: contrast algorithms differ",
    },
    ("renderman", "vray"): {
        "saturation": (
            "algorithm_mismatch: PxrColorCorrect HSV saturation uses V=max "
            "pivot; V-Ray saturation uses midpoint pivot"),
    },
    ("vray", "renderman"): {
        "saturation": (
            "algorithm_mismatch: V-Ray midpoint saturation vs PxrColorCorrect "
            "HSV V=max saturation"),
    },
}

UNREPRESENTABLE_PARAMETERS = {
    ("renderman", "redshift"): {
        "offset": "RedshiftColorCorrection updated mode has no additive offset parameter",
        "exposure": "RedshiftColorCorrection updated mode has no exposure-stop parameter (use gain/level for 2x stops)",
    },
    ("redshift", "renderman"): {
        "offset": "RedshiftColorCorrection updated mode has no additive offset parameter",
        "exposure": "RedshiftColorCorrection updated mode has no exposure-stop parameter (use gain/level for 2x stops)",
    },
}

CONTRAST_PAIRS = {
    ("renderman", "vray"), ("vray", "renderman"),
}


class UnsupportedConversionError(ValueError):
    """Raised for rejected or unrepresentable parameter conversions."""

    def __init__(self, source, target, parameter, reason):
        self.source = source
        self.target = target
        self.parameter = parameter
        self.reason = reason
        super().__init__(
            "cannot convert %s.%s to %s: %s" % (
                source, parameter, target, reason))


def _finite_number(value, label="value"):
    if isinstance(value, bool) or not isinstance(value, Real):
        raise TypeError("%s must be a real number" % label)
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("%s must be finite" % label)
    return number


def renderman_contrast_power(raw_contrast):
    """Return the native PxrColorCorrect positive-input power exponent."""
    raw = _finite_number(raw_contrast, "contrast")
    c = min(max(raw, -1.0), 1.0) * 0.5 + 0.5
    c = min(c, 0.999)
    return math.log(1.0 - c) / F_LOGDOTFIVE


def renderman_contrast_to_vray(raw_contrast):
    """Convert RenderMan raw contrast to V-Ray advanced curve contrast."""
    power = renderman_contrast_power(raw_contrast)
    if power <= 0.0:
        raise ValueError("RenderMan contrast produced a non-positive power")
    return 1.0 / power


def vray_contrast_to_renderman(vray_contrast):
    """Convert V-Ray advanced curve contrast to RenderMan raw contrast."""
    contrast = _finite_number(vray_contrast, "vray_contrast")
    if contrast <= 0.0:
        raise ValueError("V-Ray adv_contrast must be positive")
    power = 1.0 / contrast
    c = 1.0 - math.exp(power * F_LOGDOTFIVE)
    return 2.0 * c - 1.0


def _check_pair(source, target):
    if source not in SUPPORTED_RENDERERS or target not in SUPPORTED_RENDERERS:
        raise ValueError("unsupported renderer pair: %r -> %r"
                         % (source, target))
    if source == target:
        raise ValueError("source and target renderers must differ")
    if source != RENDERMAN and target != RENDERMAN:
        raise ValueError("one side of the conversion must be renderman")
    return (source, target)


def convert_parameter(source, target, parameter, value, *, pivot=None):
    """Convert one parameter into native target renderer attributes.

    Parameters and canonical values:
      gain              scalar linear gain multiplier g
      offset            scalar additive offset o
      gamma             scalar power g > 0 (output = input ** (1/g))
      contrast          RenderMan raw contrast (renderman source) or V-Ray
                        adv_contrast (vray source), both scalar
      contrast_pivot    scalar positive pivot/base
      saturation        scalar HSV saturation multiplier / offset value
      hue               hue shift in turns (0.1 = 36 degrees)
      exposure          scalar exposure stops (2**stops multiplier)

    Returns a dict of native target attributes including required mode
    switches.  Raises UnsupportedConversionError for rejected or
    unrepresentable conversions.
    """
    source, target = _check_pair(source, target)
    if parameter in REJECTED_PARAMETERS.get((source, target), {}):
        raise UnsupportedConversionError(
            source, target, parameter,
            REJECTED_PARAMETERS[(source, target)][parameter])
    if parameter in UNREPRESENTABLE_PARAMETERS.get((source, target), {}):
        raise UnsupportedConversionError(
            source, target, parameter,
            UNREPRESENTABLE_PARAMETERS[(source, target)][parameter])
    if parameter not in SUPPORTED_PARAMETERS[(source, target)]:
        raise UnsupportedConversionError(
            source, target, parameter, "parameter not in conversion scope")
    number = _finite_number(value, parameter)
    to_renderman = target == RENDERMAN
    if parameter == "gain":
        g = number
        if to_renderman:
            return {"rgbGain": [g, g, g]}
        if target == "arnold":
            return {"multiply": [g, g, g], "exposure": 0.0}
        if target == "redshift":
            return dict(REDSHIFT_UPDATED, level=g)
        return dict(VRAY_ADVANCED_GAIN, adv_brightness=g)
    if parameter == "offset":
        o = number
        if to_renderman:
            return {"outputMin": [o, o, o], "outputMax": [1.0 + o, 1.0 + o, 1.0 + o]}
        if target == "arnold":
            return {"add": [o, o, o]}
        # redshift offset is listed as unrepresentable above
        return dict(VRAY_ADVANCED_GAIN, adv_offset=o)
    if parameter == "gamma":
        g = number
        if g <= 0.0:
            raise ValueError("gamma mapping requires a positive value")
        if to_renderman:
            return {"gamma": [g, g, g]}
        if target == "arnold":
            return {"gamma": g}
        if target == "redshift":
            return dict(REDSHIFT_UPDATED, gamma=g)
        return dict(VRAY_ADVANCED_GAIN, adv_brightness=1.0,
                    adv_contrast=g, adv_base=1.0)
    if parameter == "contrast":
        if (source, target) not in CONTRAST_PAIRS:
            raise UnsupportedConversionError(
                source, target, parameter,
                "contrast conversion is supported only between renderman and vray")
        if source == "renderman":
            vray_c = renderman_contrast_to_vray(number)
            return dict(VRAY_ADVANCED_GAIN, adv_contrast=vray_c)
        raw = vray_contrast_to_renderman(number)
        return {"contrast": [raw, raw, raw]}
    if parameter == "contrast_pivot":
        p = number
        if p <= 0.0:
            raise ValueError("contrast pivot/base must be positive")
        if (source, target) not in CONTRAST_PAIRS:
            raise UnsupportedConversionError(
                source, target, parameter,
                "contrast pivot conversion is supported only between renderman and vray")
        if source == "renderman":
            return dict(VRAY_ADVANCED_GAIN, adv_base=p)
        return {"contrastPivot": [p, p, p]}
    if parameter == "saturation":
        s = number
        if to_renderman:
            return {"hsv": [0.0, s, 1.0]}
        if target == "arnold":
            return {"saturation": s}
        if target == "redshift":
            return dict(REDSHIFT_UPDATED, saturation=s)
        raise UnsupportedConversionError(
            source, target, parameter,
            REJECTED_PARAMETERS[(source, target)][parameter])
    if parameter == "hue":
        h = number
        if to_renderman:
            return {"hsv": [h, 1.0, 1.0]}
        if target == "arnold":
            return {"hueShift": h}
        if target == "redshift":
            return dict(REDSHIFT_UPDATED, hue=360.0 * h)
        return dict(VRAY_ADVANCED_GAIN, hue_shift=360.0 * h)
    if parameter == "exposure":
        e = number
        if to_renderman:
            return {"exposure": e}
        if target == "arnold":
            return {"exposure": e}
        return dict(VRAY_ADVANCED_FSTOPS, adv_brightness=e)
    raise UnsupportedConversionError(
        source, target, parameter, "unknown parameter conversion")


__all__ = [
    "F_LOGDOTFIVE", "SUPPORTED_RENDERERS", "SUPPORTED_PARAMETERS",
    "REJECTED_PARAMETERS", "UNREPRESENTABLE_PARAMETERS",
    "UnsupportedConversionError", "renderman_contrast_power",
    "renderman_contrast_to_vray", "vray_contrast_to_renderman",
    "convert_parameter",
]
