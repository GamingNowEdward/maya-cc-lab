"""All-direction color-correction conversion study (Maya 2027).

This module defines the fixed, reproducible source scenarios used to evaluate
all 12 directed conversions among Arnold ``aiColorCorrect``, Redshift
``RedshiftColorCorrection`` (``updatedMode=true``), V-Ray
``VRayColorCorrection`` (advanced gain mode) and RenderMan
``PxrColorCorrect``.

Two conversion strategies are compared for every source scenario and target
renderer:

* **Direct baseline** - semantic, one-parameter-at-a-time translation.  Only
  parameters with the same native operation may be written; operations with a
  different algorithm family (contrast curves, midpoint vs HSV saturation
  pivots) or attributes absent on the target (Redshift offset/exposure) are
  dropped with a machine-readable reason and the target attribute stays
  neutral.  No multi-parameter compensation is performed.
* **Fitted conversion** - bounded optimization of target native parameters on
  the fixed training palette using the forward models in ``cc_lab.models``.
  Parameters are frozen before any holdout or stress render and never fitted
  on those palettes.

The fitting/prediction functions require numpy (the same optional dependency
as ``cc_lab.models``); the scenario definitions, direct baseline builder and
case-file builder are pure stdlib.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import re
import sys
from pathlib import Path

from cc_lab.renderman_conversion import (
    renderman_contrast_to_vray,
    vray_contrast_to_renderman,
)
from cc_lab.score import ScoreError, compute_metrics

RENDERER_IDS = ("arnold", "redshift", "vray", "renderman")
SCENARIO_IDS = (
    "multistage_chain",
    "order_conflict",
    "approximate_compensation",
)
DIRECTIONS = tuple(
    (source, target)
    for source in RENDERER_IDS
    for target in RENDERER_IDS
    if source != target
)
THRESHOLD = 0.05
PLAN_SCHEMA = "maya_cc_cross_conversion_plan_v1"
PALETTE_SCHEMA = "synthetic_cc_palette_v1"
TRAINING_PALETTE_REL = "data/render/cc_cross_training_palette.json"
FIT_BASIS = (
    "forward_model_prediction_on_training_palette_not_render_measurement"
)
CASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


class ConversionError(ValueError):
    """Invalid scenario, conversion request or palette input."""


def _neutral_attrs():
    return {
        "arnold": {
            "invert": False,
            "gamma": 1.0,
            "saturation": 1.0,
            "hueShift": 0.0,
            "contrast": 1.0,
            "contrastPivot": 0.18,
            "exposure": 0.0,
            "multiply": [1.0, 1.0, 1.0],
            "add": [0.0, 0.0, 0.0],
            "mask": 1.0,
        },
        "redshift": {
            "xsiMode": False,
            "updatedMode": True,
            "level": 1.0,
            "gamma": 1.0,
            "contrast": 0.5,
            "saturation": 1.0,
            "hue": 0.0,
        },
        "vray": {
            "lightness_mode": 1,
            "adv_exposure_mode": 0,
            "saturation": 0.0,
            "hue_shift": 0.0,
            "adv_brightness": 1.0,
            "adv_offset": 0.0,
            "adv_contrast": 1.0,
            "adv_base": 1.0,
        },
        "renderman": {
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
        },
    }


NEUTRAL_ATTRS = _neutral_attrs()


def make_neutral(renderer):
    _check_renderer(renderer)
    return copy.deepcopy(NEUTRAL_ATTRS[renderer])


def _check_renderer(renderer):
    if renderer not in RENDERER_IDS:
        raise ConversionError("unsupported renderer: %r" % (renderer,))


def merge_neutral(renderer, changes):
    """Return a full explicit native attribute dict with selected overrides."""
    attrs = make_neutral(renderer)
    for key, value in changes.items():
        if key not in attrs:
            raise ConversionError(
                "unknown %s native attribute: %r" % (renderer, key))
        attrs[key] = copy.deepcopy(value)
    return attrs


def _build_source_profiles():
    profiles = {
        "arnold": {
            "multistage_chain": merge_neutral("arnold", {
                "gamma": 1.8,
                "saturation": 0.65,
                "hueShift": 0.08,
                "multiply": [1.3, 1.3, 1.3],
                "add": [0.04, 0.04, 0.04],
            }),
            "order_conflict": merge_neutral("arnold", {
                "contrast": 1.35,
                "contrastPivot": 0.35,
                "saturation": 0.7,
                "hueShift": 0.12,
                "multiply": [1.25, 1.25, 1.25],
                "add": [0.03, 0.03, 0.03],
            }),
            "approximate_compensation": merge_neutral("arnold", {
                "gamma": 1.4,
                "contrast": 1.5,
                "contrastPivot": 0.32,
                "saturation": 0.58,
                "hueShift": 0.14,
                "multiply": [1.35, 1.35, 1.35],
                "exposure": 0.5,
                "add": [0.06, 0.06, 0.06],
            }),
        },
        "redshift": {
            "multistage_chain": merge_neutral("redshift", {
                "gamma": 1.8,
                "saturation": 0.65,
                "hue": 28.8,
                "level": 1.3,
            }),
            "order_conflict": merge_neutral("redshift", {
                "gamma": 1.5,
                "contrast": 0.78,
                "saturation": 0.68,
                "hue": 20.0,
                "level": 1.35,
            }),
            "approximate_compensation": merge_neutral("redshift", {
                "gamma": 1.35,
                "contrast": 0.88,
                "saturation": 1.35,
                "hue": 330.0,
                "level": 1.45,
            }),
        },
        "vray": {
            "multistage_chain": merge_neutral("vray", {
                "saturation": -0.30,
                "hue_shift": 28.8,
                "adv_brightness": 1.30,
                "adv_offset": 0.04,
            }),
            "order_conflict": merge_neutral("vray", {
                "adv_exposure_mode": 1,
                "adv_brightness": 0.50,
                "adv_contrast": 0.80,
                "adv_base": 0.50,
                "saturation": -0.35,
                "hue_shift": 30.0,
                "adv_offset": 0.03,
            }),
            "approximate_compensation": merge_neutral("vray", {
                "adv_exposure_mode": 1,
                "adv_brightness": 0.60,
                "adv_contrast": 0.75,
                "adv_base": 0.45,
                "saturation": -0.42,
                "hue_shift": 20.0,
                "adv_offset": 0.05,
            }),
        },
        "renderman": {
            "multistage_chain": merge_neutral("renderman", {
                "gamma": [1.8, 1.8, 1.8],
                "rgbGain": [1.3, 1.3, 1.3],
                "hsv": [0.08, 0.65, 1.0],
                "exposure": 0.5,
                "outputMin": [0.04, 0.04, 0.04],
                "outputMax": [1.04, 1.04, 1.04],
            }),
            "order_conflict": merge_neutral("renderman", {
                "gamma": [1.5, 1.5, 1.5],
                "contrast": [0.20, 0.20, 0.20],
                "contrastPivot": [0.35, 0.35, 0.35],
                "rgbGain": [1.25, 1.25, 1.25],
                "hsv": [0.12, 0.68, 1.0],
                "exposure": 0.25,
                "outputMin": [0.03, 0.03, 0.03],
                "outputMax": [1.03, 1.03, 1.03],
            }),
            "approximate_compensation": merge_neutral("renderman", {
                "gamma": [1.6, 1.6, 1.6],
                "contrast": [-0.35, -0.35, -0.35],
                "contrastPivot": [0.45, 0.45, 0.45],
                "rgbGain": [1.4, 1.4, 1.4],
                "hsv": [0.07, 0.55, 1.0],
                "exposure": 0.6,
                "outputMin": [0.07, 0.07, 0.07],
                "outputMax": [1.07, 1.07, 1.07],
            }),
        },
    }
    return profiles


SOURCE_PROFILES = _build_source_profiles()


SCENARIO_DESCRIPTIONS = {
    "multistage_chain": (
        "Multi-parameter chain using the source renderer's ordinary stage "
        "combination without a non-neutral contrast-curve family; exercises "
        "direct translation and target-specific dropped parameters."
    ),
    "order_conflict": (
        "Multi-parameter chain containing a non-neutral contrast curve, HSV "
        "hue/saturation and a gain or exposure stage whose relative stage "
        "orders differ between source and target renderers."
    ),
    "approximate_compensation": (
        "Multi-parameter chain emphasizing incompatible or difficult native "
        "parameters for the target renderer; the fitted conversion may use "
        "available target parameters in combination to approximate them."
    ),
}


def _normalize_turns(turns):
    """Wrap hue turns into (-0.5, 0.5]."""
    value = (float(turns) + 0.5) % 1.0 - 0.5
    if value <= -0.5 + 1e-15:
        value = 0.5
    return value


def _wrap_degrees(degrees):
    """Wrap hue degrees into [-180, 180]."""
    value = (float(degrees) + 180.0) % 360.0 - 180.0
    if value <= -180.0 + 1e-12:
        value = 180.0
    return value


def _wrap_degrees_positive(degrees):
    """Wrap hue degrees into [0, 360)."""
    value = float(degrees) % 360.0
    if abs(value - 360.0) < 1e-12:
        value = 0.0
    return value


def _scalar_vector(renderer, attrs, key, where):
    value = attrs[key]
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ConversionError("%s.%s must be a 3-vector" % (where, key))
    numbers = [float(v) for v in value]
    if max(numbers) - min(numbers) > 1e-12:
        raise ConversionError(
            "only uniform RGB %s.%s is supported in this study: %r" % (
                where, key, value))
    return numbers[0]


def _nonneutral(value, neutral, tol=1e-12):
    return abs(float(value) - float(neutral)) > tol


def decode_source_parameters(renderer, attrs):
    """Decode a source native attribute dict into canonical parameter units."""
    _check_renderer(renderer)
    if not isinstance(attrs, dict):
        raise ConversionError("source attrs must be an object")
    merged = merge_neutral(renderer, {})
    for key, value in attrs.items():
        if key not in merged:
            raise ConversionError(
                "unknown %s native attribute: %r" % (renderer, key))
        merged[key] = copy.deepcopy(value)
    p = {}
    if renderer == "arnold":
        gamma = float(merged["gamma"])
        if _nonneutral(gamma, 1.0):
            p["gamma"] = gamma
        saturation = float(merged["saturation"])
        if _nonneutral(saturation, 1.0):
            p["saturation_hsv"] = saturation
        hue = float(merged["hueShift"])
        if _nonneutral(hue, 0.0):
            p["hue_turns"] = _normalize_turns(hue)
        contrast = float(merged["contrast"])
        if _nonneutral(contrast, 1.0):
            p["contrast_linear"] = {
                "contrast": contrast,
                "pivot": float(merged["contrastPivot"]),
            }
        gain = _scalar_vector(renderer, merged, "multiply", "arnold")
        if _nonneutral(gain, 1.0):
            p["gain"] = gain
        exposure = float(merged["exposure"])
        if _nonneutral(exposure, 0.0):
            p["exposure"] = exposure
        offset = _scalar_vector(renderer, merged, "add", "arnold")
        if _nonneutral(offset, 0.0):
            p["offset"] = offset
        if merged["invert"] is not False or _nonneutral(merged["mask"], 1.0):
            raise ConversionError(
                "source Arnold invert/mask are outside this study's scope")
    elif renderer == "redshift":
        if bool(merged["updatedMode"]) is not True or bool(merged["xsiMode"]):
            raise ConversionError(
                "source Redshift must use updatedMode=true, xsiMode=false")
        gamma = float(merged["gamma"])
        if _nonneutral(gamma, 1.0):
            p["gamma"] = gamma
        contrast = float(merged["contrast"])
        if _nonneutral(contrast, 0.5):
            p["contrast_scurve"] = contrast
        saturation = float(merged["saturation"])
        if _nonneutral(saturation, 1.0):
            p["saturation_hsv"] = saturation
        hue = float(merged["hue"])
        if _nonneutral(hue, 0.0):
            p["hue_turns"] = _normalize_turns(hue / 360.0)
        level = float(merged["level"])
        if _nonneutral(level, 1.0):
            p["gain"] = level
    elif renderer == "vray":
        if int(merged["lightness_mode"]) != 1:
            raise ConversionError("source V-Ray must use Advanced mode")
        mode = int(merged["adv_exposure_mode"])
        brightness = float(merged["adv_brightness"])
        if mode == 0:
            if _nonneutral(brightness, 1.0):
                p["gain"] = brightness
        elif mode == 1:
            if _nonneutral(brightness, 0.0):
                p["exposure"] = brightness
        else:
            raise ConversionError(
                "source V-Ray scenario uses Gain or F-Stop exposure only")
        saturation = float(merged["saturation"])
        if _nonneutral(saturation, 0.0):
            p["saturation_midpoint"] = saturation
        hue = float(merged["hue_shift"])
        if _nonneutral(hue, 0.0):
            p["hue_turns"] = _normalize_turns(hue / 360.0)
        curve_contrast = float(merged["adv_contrast"])
        curve_base = float(merged["adv_base"])
        if _nonneutral(curve_contrast, 1.0):
            p["contrast_vray"] = {
                "contrast": curve_contrast,
                "base": curve_base,
            }
        elif _nonneutral(curve_base, 1.0):
            raise ConversionError(
                "source V-Ray non-neutral adv_base with identity curve is "
                "outside the study profiles")
        offset = float(merged["adv_offset"])
        if _nonneutral(offset, 0.0):
            p["offset"] = offset
    elif renderer == "renderman":
        gamma = _scalar_vector(renderer, merged, "gamma", "renderman")
        if _nonneutral(gamma, 1.0):
            p["gamma"] = gamma
        contrast = _scalar_vector(renderer, merged, "contrast", "renderman")
        pivot = _scalar_vector(
            renderer, merged, "contrastPivot", "renderman")
        if _nonneutral(contrast, 0.0):
            p["contrast_renderman"] = {
                "raw_contrast": contrast,
                "pivot": pivot,
            }
        gain = _scalar_vector(renderer, merged, "rgbGain", "renderman")
        if _nonneutral(gain, 1.0):
            p["gain"] = gain
        hsv = merged["hsv"]
        if not isinstance(hsv, (list, tuple)) or len(hsv) != 3:
            raise ConversionError("renderman.hsv must be a 3-vector")
        if _nonneutral(hsv[0], 0.0):
            p["hue_turns"] = _normalize_turns(hsv[0])
        if _nonneutral(hsv[1], 1.0):
            p["saturation_hsv"] = float(hsv[1])
        if _nonneutral(hsv[2], 1.0):
            raise ConversionError(
                "source RenderMan non-neutral hsv value is outside the study "
                "profiles")
        exposure = float(merged["exposure"])
        if _nonneutral(exposure, 0.0):
            p["exposure"] = exposure
        out_min = _scalar_vector(
            renderer, merged, "outputMin", "renderman")
        out_max = _scalar_vector(
            renderer, merged, "outputMax", "renderman")
        if _nonneutral(out_min, 0.0) or _nonneutral(out_max, 1.0):
            if abs((out_max - out_min) - 1.0) > 1e-9:
                raise ConversionError(
                    "source RenderMan output range must be a pure offset "
                    "(outputMax - outputMin == 1)")
            p["offset"] = out_min
        if merged["inputMask"] != 1.0 or bool(merged["invertMask"]) or \
                merged["mixMask"] != 1.0:
            raise ConversionError(
                "source RenderMan mask controls are outside this study")
        for key in ("gamma", "contrastPivot", "rgbGain", "outputMin",
                    "outputMax"):
            _scalar_vector(renderer, merged, key, "renderman")
    return p


def _drop(dropped, parameter, code, reason):
    dropped.append({
        "parameter": parameter,
        "code": code,
        "reason": reason,
    })


def _map(mapped, parameter, target_attrs):
    mapped.append({
        "parameter": parameter,
        "target_attributes": copy.deepcopy(target_attrs),
    })


def build_direct_baseline(source, target, source_attrs):
    """Strict semantic direct translation without multi-parameter fitting."""
    _check_renderer(source)
    _check_renderer(target)
    if source == target:
        raise ConversionError("source and target renderer must differ")
    p = decode_source_parameters(source, source_attrs)
    attrs = make_neutral(target)
    mapped, dropped = [], []
    curve_slot = None
    has_gain = "gain" in p
    has_exposure = "exposure" in p

    if "gamma" in p:
        g = float(p["gamma"])
        if target == "arnold":
            attrs["gamma"] = g
            _map(mapped, "gamma", {"gamma": g})
        elif target == "redshift":
            attrs["gamma"] = g
            _map(mapped, "gamma", {"gamma": g})
        elif target == "renderman":
            attrs["gamma"] = [g, g, g]
            _map(mapped, "gamma", {"gamma": [g, g, g]})
        elif target == "vray":
            attrs["adv_contrast"] = g
            attrs["adv_base"] = 1.0
            curve_slot = "gamma"
            _map(mapped, "gamma", {"adv_contrast": g, "adv_base": 1.0})

    for key, family in (
            ("contrast_linear", "linear"),
            ("contrast_scurve", "scurve"),
            ("contrast_renderman", "renderman_power"),
            ("contrast_vray", "vray_power")):
        if key not in p:
            continue
        if family == "linear":
            _drop(dropped, "contrast", "algorithm_mismatch_contrast_curve",
                  "Arnold linear contrast is not the target's native contrast "
                  "curve family; strict direct baseline leaves target contrast "
                  "neutral")
        elif family == "scurve":
            _drop(dropped, "contrast", "algorithm_mismatch_contrast_curve",
                  "Redshift rational S-curve contrast has no equivalent "
                  "native curve on the target; strict direct baseline drops it")
        elif family == "renderman_power":
            raw = float(p[key]["raw_contrast"])
            pivot = float(p[key]["pivot"])
            if target == "vray":
                if curve_slot is not None:
                    _drop(dropped, "contrast", "curve_slot_conflict",
                          "V-Ray has one power-curve slot (adv_contrast/"
                          "adv_base) already used by source gamma; strict "
                          "direct baseline keeps gamma and drops contrast")
                elif pivot <= 0.0 or raw <= -1.0 or raw >= 1.0:
                    _drop(dropped, "contrast", "unsupported_contrast_domain",
                          "RenderMan positive-argument contrast conversion "
                          "requires a positive pivot and raw contrast in "
                          "(-1, 1)")
                else:
                    vray_c = renderman_contrast_to_vray(raw)
                    attrs["adv_contrast"] = vray_c
                    attrs["adv_base"] = pivot
                    curve_slot = "contrast"
                    _map(mapped, "contrast", {
                        "adv_contrast": vray_c,
                        "adv_base": pivot,
                    })
            else:
                _drop(dropped, "contrast",
                      "algorithm_mismatch_contrast_curve",
                      "RenderMan power contrast is not the target's native "
                      "contrast curve family; strict direct baseline drops it")
        elif family == "vray_power":
            contrast = float(p[key]["contrast"])
            base = float(p[key]["base"])
            if target == "renderman":
                if contrast <= 0.0 or base <= 0.0:
                    _drop(dropped, "contrast", "unsupported_contrast_domain",
                          "V-Ray positive-argument power curve conversion "
                          "requires positive adv_contrast and adv_base")
                else:
                    raw = vray_contrast_to_renderman(contrast)
                    attrs["contrast"] = [raw, raw, raw]
                    attrs["contrastPivot"] = [base, base, base]
                    _map(mapped, "contrast", {
                        "contrast": [raw, raw, raw],
                        "contrastPivot": [base, base, base],
                    })
            else:
                _drop(dropped, "contrast",
                      "algorithm_mismatch_contrast_curve",
                      "V-Ray power curve is not the target's native contrast "
                      "curve family; strict direct baseline drops it")

    if "saturation_hsv" in p:
        s = float(p["saturation_hsv"])
        if target == "arnold":
            attrs["saturation"] = s
            _map(mapped, "saturation", {"saturation": s})
        elif target == "redshift":
            attrs["saturation"] = s
            _map(mapped, "saturation", {"saturation": s})
        elif target == "renderman":
            attrs["hsv"][1] = s
            _map(mapped, "saturation", {"hsv[1]": s})
        else:
            _drop(dropped, "saturation",
                  "algorithm_mismatch_saturation_pivot",
                  "V-Ray saturation is a midpoint-pivot offset (plus_one), "
                  "not an HSV V=max multiplier; strict direct baseline leaves "
                  "it neutral")
    elif "saturation_midpoint" in p:
        raw = float(p["saturation_midpoint"])
        _drop(dropped, "saturation",
              "algorithm_mismatch_saturation_pivot",
              "V-Ray midpoint-pivot saturation (raw %r) has no equivalent "
              "HSV V=max saturation parameter on the target; strict direct "
              "baseline leaves target saturation neutral" % raw)

    if "hue_turns" in p:
        turns = _normalize_turns(p["hue_turns"])
        if target == "arnold":
            attrs["hueShift"] = turns
            _map(mapped, "hue", {"hueShift": turns})
        elif target == "redshift":
            degrees = _wrap_degrees_positive(turns * 360.0)
            attrs["hue"] = degrees
            _map(mapped, "hue", {"hue": degrees})
        elif target == "vray":
            degrees = _wrap_degrees(turns * 360.0)
            attrs["hue_shift"] = degrees
            _map(mapped, "hue", {"hue_shift": degrees})
        else:
            value = turns % 1.0
            attrs["hsv"][0] = value
            _map(mapped, "hue", {"hsv[0]": value})

    if target == "arnold":
        if has_gain:
            gain = float(p["gain"])
            attrs["multiply"] = [gain, gain, gain]
            _map(mapped, "gain", {"multiply": [gain, gain, gain]})
        if has_exposure:
            exposure = float(p["exposure"])
            attrs["exposure"] = exposure
            _map(mapped, "exposure", {"exposure": exposure})
    elif target == "renderman":
        if has_gain:
            gain = float(p["gain"])
            attrs["rgbGain"] = [gain, gain, gain]
            _map(mapped, "gain", {"rgbGain": [gain, gain, gain]})
        if has_exposure:
            exposure = float(p["exposure"])
            attrs["exposure"] = exposure
            _map(mapped, "exposure", {"exposure": exposure})
    elif target == "redshift":
        if has_gain:
            gain = float(p["gain"])
            attrs["level"] = gain
            _map(mapped, "gain", {"level": gain})
        if has_exposure:
            _drop(dropped, "exposure", "unrepresentable_exposure_redshift",
                  "RedshiftColorCorrection updated mode has no exposure-stop "
                  "parameter; strict direct baseline does not fold it into "
                  "level")
    elif target == "vray":
        if has_gain and has_exposure:
            gain = float(p["gain"])
            attrs["adv_exposure_mode"] = 0
            attrs["adv_brightness"] = gain
            _map(mapped, "gain", {
                "adv_exposure_mode": 0,
                "adv_brightness": gain,
            })
            _drop(dropped, "exposure", "single_exposure_slot_conflict",
                  "V-Ray has one exposure slot (adv_exposure_mode/"
                  "adv_brightness); strict direct baseline keeps gain in Gain "
                  "mode and drops exposure instead of combining them")
        elif has_gain:
            gain = float(p["gain"])
            attrs["adv_exposure_mode"] = 0
            attrs["adv_brightness"] = gain
            _map(mapped, "gain", {
                "adv_exposure_mode": 0,
                "adv_brightness": gain,
            })
        elif has_exposure:
            exposure = float(p["exposure"])
            attrs["adv_exposure_mode"] = 1
            attrs["adv_brightness"] = exposure
            _map(mapped, "exposure", {
                "adv_exposure_mode": 1,
                "adv_brightness": exposure,
            })

    if "offset" in p:
        offset = float(p["offset"])
        if target == "arnold":
            attrs["add"] = [offset, offset, offset]
            _map(mapped, "offset", {"add": [offset, offset, offset]})
        elif target == "vray":
            attrs["adv_offset"] = offset
            _map(mapped, "offset", {"adv_offset": offset})
        elif target == "renderman":
            out_min = [offset, offset, offset]
            out_max = [1.0 + offset, 1.0 + offset, 1.0 + offset]
            attrs["outputMin"] = out_min
            attrs["outputMax"] = out_max
            _map(mapped, "offset", {
                "outputMin": out_min,
                "outputMax": out_max,
            })
        elif target == "redshift":
            _drop(dropped, "offset", "unrepresentable_offset_redshift",
                  "RedshiftColorCorrection updated mode has no additive "
                  "offset; strict direct baseline leaves level/gain neutral "
                  "with respect to offset")

    return {
        "attrs": attrs,
        "mapped": mapped,
        "dropped": dropped,
        "source_canonical": p,
    }


# Bounded target search spaces used by the fitted conversion.  Values stay in
# the validated envelopes of the forward models and native hard ranges.
_FIT_SPACES = {
    "arnold": {
        "keys": (
            "gamma", "saturation", "hueShift", "contrast", "contrastPivot",
            "multiply", "add",
        ),
        "bounds": (
            (0.25, 4.0), (0.0, 2.0), (-0.5, 0.5), (0.0, 3.0), (0.05, 0.95),
            (0.05, 8.0), (-0.5, 0.5),
        ),
        "neutral": (1.0, 1.0, 0.0, 1.0, 0.18, 1.0, 0.0),
        "fixed": {
            "invert": False,
            "exposure": 0.0,
            "mask": 1.0,
        },
    },
    "redshift": {
        "keys": ("gamma", "contrast", "saturation", "hue_turns", "level"),
        "bounds": (
            (0.25, 4.0), (0.05, 0.98), (0.0, 2.0), (-0.5, 0.5), (0.05, 8.0),
        ),
        "neutral": (1.0, 0.5, 1.0, 0.0, 1.0),
        "fixed": {"xsiMode": False, "updatedMode": True},
    },
    "vray": {
        "keys": (
            "saturation", "hue_shift", "adv_brightness", "adv_contrast",
            "adv_base", "adv_offset",
        ),
        "bounds": (
            (-0.95, 0.95), (-180.0, 180.0), (0.05, 8.0), (0.25, 4.0),
            (0.05, 2.0), (-0.5, 0.5),
        ),
        "neutral": (0.0, 0.0, 1.0, 1.0, 1.0, 0.0),
        "fixed": {"lightness_mode": 1, "adv_exposure_mode": 0},
    },
    "renderman": {
        "keys": (
            "gamma", "contrast", "contrastPivot", "rgbGain", "hsv_hue",
            "hsv_saturation", "hsv_value", "exposure", "outputMin",
            "outputMax",
        ),
        "bounds": (
            (0.25, 4.0), (-0.6, 0.45), (0.05, 1.0), (0.05, 8.0),
            (-0.5, 0.5), (0.0, 2.0), (0.1, 1.0), (-4.0, 4.0),
            (-0.5, 0.5), (0.05, 8.0),
        ),
        "neutral": (
            1.0, 0.0, 0.5, 1.0, 0.0, 1.0, 1.0, 0.0, 0.0, 1.0,
        ),
        "fixed": {
            "inputMask": 1.0,
            "invertMask": False,
            "mixMask": 1.0,
            "inputMin": [0.0, 0.0, 0.0],
            "inputMax": [1.0, 1.0, 1.0],
            "clampOutput": False,
        },
    },
}


def fit_space(renderer):
    _check_renderer(renderer)
    spec = _FIT_SPACES[renderer]
    return {
        "keys": list(spec["keys"]),
        "bounds": [list(pair) for pair in spec["bounds"]],
        "neutral": list(spec["neutral"]),
        "fixed": copy.deepcopy(spec["fixed"]),
    }


def encode_fit_vector(renderer, vector):
    """Encode an optimizer vector into full native target attributes."""
    _check_renderer(renderer)
    spec = _FIT_SPACES[renderer]
    if len(vector) != len(spec["keys"]):
        raise ConversionError(
            "%s fit vector has %d entries, expected %d" % (
                renderer, len(vector), len(spec["keys"])))
    values = {}
    for index, key in enumerate(spec["keys"]):
        value = float(vector[index])
        lo, hi = spec["bounds"][index]
        if not math.isfinite(value) or value < lo - 1e-12 or value > hi + 1e-12:
            raise ConversionError(
                "%s fit parameter %s=%r outside bounds [%r, %r]" % (
                    renderer, key, value, lo, hi))
        values[key] = min(max(value, lo), hi)
    attrs = make_neutral(renderer)
    if renderer == "arnold":
        attrs["gamma"] = values["gamma"]
        attrs["saturation"] = values["saturation"]
        attrs["hueShift"] = values["hueShift"]
        attrs["contrast"] = values["contrast"]
        attrs["contrastPivot"] = values["contrastPivot"]
        attrs["multiply"] = [values["multiply"]] * 3
        attrs["add"] = [values["add"]] * 3
        for key, value in spec["fixed"].items():
            attrs[key] = copy.deepcopy(value)
    elif renderer == "redshift":
        attrs["gamma"] = values["gamma"]
        attrs["contrast"] = values["contrast"]
        attrs["saturation"] = values["saturation"]
        attrs["hue"] = _wrap_degrees_positive(values["hue_turns"] * 360.0)
        attrs["level"] = values["level"]
        attrs["xsiMode"] = False
        attrs["updatedMode"] = True
    elif renderer == "vray":
        attrs["lightness_mode"] = 1
        attrs["adv_exposure_mode"] = 0
        attrs["saturation"] = values["saturation"]
        attrs["hue_shift"] = values["hue_shift"]
        attrs["adv_brightness"] = values["adv_brightness"]
        attrs["adv_contrast"] = values["adv_contrast"]
        attrs["adv_base"] = values["adv_base"]
        attrs["adv_offset"] = values["adv_offset"]
    elif renderer == "renderman":
        attrs["gamma"] = [values["gamma"]] * 3
        attrs["contrast"] = [values["contrast"]] * 3
        attrs["contrastPivot"] = [values["contrastPivot"]] * 3
        attrs["rgbGain"] = [values["rgbGain"]] * 3
        attrs["hsv"] = [
            values["hsv_hue"] % 1.0,
            values["hsv_saturation"],
            values["hsv_value"],
        ]
        attrs["exposure"] = values["exposure"]
        attrs["outputMin"] = [values["outputMin"]] * 3
        attrs["outputMax"] = [values["outputMax"]] * 3
        for key, value in spec["fixed"].items():
            attrs[key] = copy.deepcopy(value)
    return attrs


def decode_attrs_to_fit_vector(renderer, attrs):
    """Project native target attrs (for example a direct baseline) onto the
    bounded fit vector; values are clamped into the fit bounds."""
    _check_renderer(renderer)
    spec = _FIT_SPACES[renderer]
    merged = merge_neutral(renderer, {})
    for key, value in attrs.items():
        if key in merged:
            merged[key] = copy.deepcopy(value)
    if renderer == "arnold":
        raw = [
            merged["gamma"], merged["saturation"], merged["hueShift"],
            merged["contrast"], merged["contrastPivot"],
            _scalar_vector(renderer, merged, "multiply", "arnold"),
            _scalar_vector(renderer, merged, "add", "arnold"),
        ]
    elif renderer == "redshift":
        raw = [
            merged["gamma"], merged["contrast"], merged["saturation"],
            _normalize_turns(float(merged["hue"]) / 360.0), merged["level"],
        ]
    elif renderer == "vray":
        mode = int(merged["adv_exposure_mode"])
        brightness = float(merged["adv_brightness"])
        if mode == 0:
            gain = brightness
        elif mode == 1:
            gain = 2.0 ** brightness
        else:
            gain = 1.0
        raw = [
            merged["saturation"], merged["hue_shift"], gain,
            merged["adv_contrast"], merged["adv_base"], merged["adv_offset"],
        ]
    else:
        raw = [
            _scalar_vector(renderer, merged, "gamma", "renderman"),
            _scalar_vector(renderer, merged, "contrast", "renderman"),
            _scalar_vector(renderer, merged, "contrastPivot", "renderman"),
            _scalar_vector(renderer, merged, "rgbGain", "renderman"),
            _normalize_turns(float(merged["hsv"][0])),
            float(merged["hsv"][1]),
            float(merged["hsv"][2]),
            float(merged["exposure"]),
            _scalar_vector(renderer, merged, "outputMin", "renderman"),
            _scalar_vector(renderer, merged, "outputMax", "renderman"),
        ]
    out = []
    for value, (lo, hi) in zip(raw, spec["bounds"]):
        number = float(value)
        if not math.isfinite(number):
            raise ConversionError("non-finite target fit seed value")
        out.append(min(max(number, lo), hi))
    return out


def _numpy():
    try:
        import numpy as np
    except Exception as exc:  # pragma: no cover - optional dependency guard
        raise ConversionError(
            "numpy is required for model fitting/prediction "
            "(install requirements-models.txt)") from exc
    return np


def predict_renderer(renderer, rgb, attrs):
    """Forward-model prediction including the measured RenderMan texture path."""
    _check_renderer(renderer)
    np = _numpy()
    from cc_lab.models import predict
    arr = np.asarray(rgb, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr.reshape(1, 3)
    if renderer == "renderman":
        from cc_lab.models.renderman import texture_transfer
        arr = texture_transfer(arr)
    return np.asarray(predict(renderer, arr, attrs), dtype=np.float64)


def palette_arrays(palette_doc):
    """Validate a palette doc and return (colors numpy array, patch ids)."""
    if not isinstance(palette_doc, dict):
        raise ConversionError("palette must be a JSON object")
    cols = palette_doc.get("cols")
    rows = palette_doc.get("rows")
    colors = palette_doc.get("colors")
    if (isinstance(cols, bool) or isinstance(rows, bool)
            or not isinstance(cols, int) or not isinstance(rows, int)
            or cols < 1 or rows < 1):
        raise ConversionError("palette cols/rows must be positive integers")
    if not isinstance(colors, list) or len(colors) != cols * rows:
        raise ConversionError("palette colors must match cols*rows")
    if "patch_count" in palette_doc and palette_doc["patch_count"] != len(colors):
        raise ConversionError("palette patch_count must equal cols*rows")
    np = _numpy()
    arr = []
    for index, color in enumerate(colors):
        if (not isinstance(color, (list, tuple)) or len(color) != 3):
            raise ConversionError("palette color %d must be RGB" % index)
        row = []
        for value in color:
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(float(value))):
                raise ConversionError("palette color %d is non-finite" % index)
            row.append(float(value))
        arr.append(row)
    patch_ids = [
        "patch_r%d_c%d" % (row, col)
        for row in range(rows) for col in range(cols)
    ]
    return np.asarray(arr, dtype=np.float64), patch_ids


def metrics_for_prediction(reference_rgb, candidate_rgb, patch_ids, threshold=THRESHOLD):
    ref = {
        pid: [float(v) for v in reference_rgb[i]]
        for i, pid in enumerate(patch_ids)
    }
    cand = {
        pid: [float(v) for v in candidate_rgb[i]]
        for i, pid in enumerate(patch_ids)
    }
    return compute_metrics(ref, cand, threshold)


def _objective_from_outputs(target_rgb, reference_rgb, neutral_vec, vector,
                            bounds, regular_weight=1e-4):
    np = _numpy()
    if not np.all(np.isfinite(target_rgb)):
        return 1.0e9
    errors = np.abs(target_rgb - reference_rgb)
    max_ae = float(np.max(errors))
    mae = float(np.mean(errors))
    rmse = float(np.sqrt(np.mean(errors * errors)))
    reg = 0.0
    if regular_weight:
        total = 0.0
        for value, mid, (lo, hi) in zip(vector, neutral_vec, bounds):
            span = float(hi) - float(lo)
            if span > 0.0:
                total += ((float(value) - float(mid)) / span) ** 2
        reg = regular_weight * total / max(1, len(vector))
    return max_ae + 0.5 * rmse + 0.25 * mae + reg


def _predict_target_vector(renderer, palette_rgb, vector):
    attrs = encode_fit_vector(renderer, vector)
    return predict_renderer(renderer, palette_rgb, attrs)


def _objective_for_vector(renderer, palette_rgb, reference_rgb, vector,
                          bounds, neutral_vec):
    np = _numpy()
    try:
        out = _predict_target_vector(renderer, palette_rgb, vector)
    except Exception:
        return 1.0e9, None
    if out.shape != reference_rgb.shape or not np.all(np.isfinite(out)):
        return 1.0e9, None
    loss = _objective_from_outputs(
        out, reference_rgb, neutral_vec, vector, bounds)
    return float(loss), out


def fit_parameters(source, target, scenario, source_attrs, palette_doc,
                   baseline_result, seed_key=None):
    """Fit target native attributes on the training palette predictions."""
    np = _numpy()
    _check_renderer(source)
    _check_renderer(target)
    if source == target:
        raise ConversionError("source and target renderer must differ")
    colors, patch_ids = palette_arrays(palette_doc)
    reference = predict_renderer(source, colors, source_attrs)
    if not np.all(np.isfinite(reference)):
        raise ConversionError("source prediction is non-finite on training palette")
    baseline = baseline_result if baseline_result is not None else \
        build_direct_baseline(source, target, source_attrs)
    spec = _FIT_SPACES[target]
    keys = list(spec["keys"])
    bounds = [tuple(pair) for pair in spec["bounds"]]
    neutral_vec = [float(v) for v in spec["neutral"]]
    dim = len(keys)
    lo = np.array([b[0] for b in bounds], dtype=np.float64)
    hi = np.array([b[1] for b in bounds], dtype=np.float64)
    span = hi - lo
    seed_bytes = hashlib.sha256(
        (seed_key or ("%s->%s:%s" % (source, target, scenario))).encode("utf-8")
    ).digest()
    seed = int.from_bytes(seed_bytes[:8], "big") % (2 ** 32 - 1)
    rng = np.random.default_rng(seed)
    baseline_seed = decode_attrs_to_fit_vector(target, baseline["attrs"])
    neutral_arr = np.array(neutral_vec, dtype=np.float64)
    baseline_arr = np.array(baseline_seed, dtype=np.float64)

    pop_size = max(16, min(36, 4 * dim))
    generations = 48
    local_rounds = 12
    pop = lo + rng.random((pop_size, dim)) * (hi - lo)
    pop[0] = neutral_arr
    pop[1] = baseline_arr
    if pop_size > 2:
        pop[2] = np.clip(0.5 * (neutral_arr + baseline_arr), lo, hi)
    evaluations = 0
    scores = np.empty(pop_size, dtype=np.float64)
    outputs_cache = {}
    for i in range(pop_size):
        loss, out = _objective_for_vector(
            target, colors, reference, pop[i], bounds, neutral_vec)
        scores[i] = loss
        outputs_cache[i] = out
        evaluations += 1
    best_idx = int(np.argmin(scores))
    best_vec = pop[best_idx].copy()
    best_loss = float(scores[best_idx])
    best_out = outputs_cache[best_idx]

    # Deterministic differential evolution (DE/rand/1/bin).
    for _generation in range(generations):
        for i in range(pop_size):
            choices = [idx for idx in range(pop_size) if idx != i]
            r1, r2, r3 = rng.choice(choices, size=3, replace=False)
            mutant = pop[r1] + 0.65 * (pop[r2] - pop[r3])
            mutant = np.clip(mutant, lo, hi)
            cross = rng.random(dim) < 0.85
            cross[int(rng.integers(0, dim))] = True
            trial = np.where(cross, mutant, pop[i])
            loss, out = _objective_for_vector(
                target, colors, reference, trial, bounds, neutral_vec)
            evaluations += 1
            if loss < scores[i]:
                pop[i] = trial
                scores[i] = loss
                if loss < best_loss:
                    best_loss = float(loss)
                    best_vec = trial.copy()
                    best_out = out

    # Bounded coordinate/pattern search polishing around the best candidate.
    steps = (hi - lo) * 0.12
    for _round in range(local_rounds):
        moved = False
        for d in range(dim):
            for direction in (1.0, -1.0):
                trial = best_vec.copy()
                trial[d] = min(max(trial[d] + direction * steps[d], lo[d]), hi[d])
                if trial[d] == best_vec[d]:
                    continue
                loss, out = _objective_for_vector(
                    target, colors, reference, trial, bounds, neutral_vec)
                evaluations += 1
                if loss < best_loss:
                    best_loss = float(loss)
                    best_vec = trial.copy()
                    best_out = out
                    moved = True
        steps *= 0.55 if moved else 0.45

    fit_attrs = encode_fit_vector(target, best_vec)
    if best_out is None:
        best_out = _predict_target_vector(target, colors, best_vec)
    baseline_out = predict_renderer(target, colors, baseline["attrs"])
    neutral_out = predict_renderer(target, colors, make_neutral(target))
    baseline_loss = _objective_from_outputs(
        baseline_out, reference, neutral_vec, baseline_arr, bounds)
    neutral_loss = _objective_from_outputs(
        neutral_out, reference, neutral_vec, neutral_arr, bounds)

    def metrics(ref, cand):
        return metrics_for_prediction(ref, cand, patch_ids)

    baseline_metrics = metrics(reference, baseline_out)
    fit_metrics = metrics(reference, best_out)
    neutral_metrics = metrics(reference, neutral_out)
    boundary_parameters = []
    for index, (name, value) in enumerate(zip(keys, best_vec)):
        width = float(hi[index] - lo[index])
        edge = min(abs(float(value) - float(lo[index])),
                   abs(float(hi[index]) - float(value))) / max(width, 1e-30)
        if edge <= 0.002:
            boundary_parameters.append({
                "parameter": name,
                "value": float(value),
                "bound": float(lo[index]) if abs(float(value) - float(lo[index]))
                <= abs(float(hi[index]) - float(value)) else float(hi[index]),
            })
    normalized_neutral_distance = 0.0
    for value, mid, width in zip(best_vec, neutral_arr, span):
        normalized_neutral_distance = max(
            normalized_neutral_distance,
            abs(float(value) - float(mid)) / max(float(width), 1e-30))
    normalized_baseline_distance = 0.0
    for value, base, width in zip(best_vec, baseline_arr, span):
        normalized_baseline_distance = max(
            normalized_baseline_distance,
            abs(float(value) - float(base)) / max(float(width), 1e-30))
    if float(best_loss) < min(float(baseline_loss), float(neutral_loss)) - 1e-4:
        if float(best_loss) < float(baseline_loss) - 1e-4:
            status = "improved_over_direct_baseline_predicted"
        else:
            status = "improved_over_neutral_predicted"
    elif fit_metrics["pass"]:
        status = "already_within_threshold_predicted_no_material_improvement"
    else:
        status = "degenerate_no_improvement_predicted"
    flags = []
    if normalized_neutral_distance < 1e-4:
        flags.append("collapsed_to_neutral")
    if normalized_baseline_distance < 1e-3:
        flags.append("effectively_direct_baseline")
    if boundary_parameters:
        flags.append("at_search_boundary")
    if not fit_metrics["pass"]:
        flags.append("predicted_training_maxae_above_threshold")
    if not baseline_metrics["pass"]:
        flags.append("strict_baseline_predicted_training_failed")
    if baseline["dropped"]:
        flags.append("baseline_dropped_parameters")
    if fit_metrics["max_abs_error"] <= THRESHOLD:
        flags.append("predicted_training_maxae_within_threshold")
    return {
        "attrs": fit_attrs,
        "fit_space": {
            "keys": keys,
            "bounds": [list(pair) for pair in bounds],
            "neutral": neutral_vec,
            "fixed": copy.deepcopy(spec["fixed"]),
            "encoding": (
                "bounded native target parameters; wrapper switches fixed for "
                "the specified mode; scalar parameters expanded to uniform RGB "
                "vectors where native attributes are RGB triples"
            ),
        },
        "optimizer": {
            "algorithm": (
                "deterministic differential_evolution_rand1bin plus "
                "bounded coordinate pattern search"
            ),
            "seed": seed,
            "population_size": pop_size,
            "generations": generations,
            "local_rounds": local_rounds,
            "evaluations": evaluations,
            "optimized_vector": [float(v) for v in best_vec],
        },
        "objective": (
            "max_abs_error + 0.5*rmse + 0.25*mae + 1e-4*mean normalized "
            "squared distance from neutral over training palette predictions"
        ),
        "predicted_training_loss": {
            "fit": float(best_loss),
            "strict_baseline": float(baseline_loss),
            "neutral": float(neutral_loss),
        },
        "predicted_training_metrics": {
            "basis": FIT_BASIS,
            "fit": fit_metrics,
            "strict_baseline": baseline_metrics,
            "neutral": neutral_metrics,
        },
        "status": status,
        "flags": flags,
        "boundary_parameters": boundary_parameters,
        "normalized_distance_from_neutral": normalized_neutral_distance,
        "normalized_distance_from_direct_baseline": normalized_baseline_distance,
    }


def direction_id(source, target):
    return "%s_to_%s" % (source, target)


def direction_case_ids(source, target, scenario):
    direction = direction_id(source, target)
    return {
        "source": "src_%s_%s" % (source, scenario),
        "baseline": "base_%s_%s" % (direction, scenario),
        "fit": "fit_%s_%s" % (direction, scenario),
    }


def _sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_palette_file(path):
    try:
        raw = Path(path).read_bytes()
        doc = json.loads(raw.decode("utf-8-sig"))
    except Exception as exc:
        raise ConversionError("cannot read palette %s: %s" % (path, exc)) from exc
    return doc, hashlib.sha256(raw).hexdigest()


def build_plan(training_palette_path):
    """Build the complete frozen parameter plan using the training palette."""
    palette_doc, palette_sha = load_palette_file(training_palette_path)
    if palette_doc.get("schema") not in (PALETTE_SCHEMA, None):
        raise ConversionError("training palette has unexpected schema")
    colors, _patch_ids = palette_arrays(palette_doc)
    if "patch_count" not in palette_doc:
        raise ConversionError("training palette must declare patch_count")

    source_cases = {}
    for source in RENDERER_IDS:
        source_cases[source] = {}
        for scenario in SCENARIO_IDS:
            attrs = copy.deepcopy(SOURCE_PROFILES[source][scenario])
            canonical = decode_source_parameters(source, attrs)
            if len(canonical) < 4:
                raise ConversionError(
                    "source scenario %s/%s must have at least four non-neutral "
                    "parameters" % (source, scenario))
            source_cases[source][scenario] = {
                "case_id": "src_%s_%s" % (source, scenario),
                "attrs": attrs,
                "canonical": canonical,
                "parameter_count": len(canonical),
                "description": SCENARIO_DESCRIPTIONS[scenario],
            }

    directions_out = {}
    for source, target in DIRECTIONS:
        direction = direction_id(source, target)
        scenarios_out = {}
        for scenario in SCENARIO_IDS:
            source_info = source_cases[source][scenario]
            source_attrs = source_info["attrs"]
            baseline = build_direct_baseline(source, target, source_attrs)
            fit = fit_parameters(
                source, target, scenario, source_attrs, palette_doc, baseline)
            ids = direction_case_ids(source, target, scenario)
            if ids["source"] != source_info["case_id"]:
                raise ConversionError("source case id mismatch")
            if not all(CASE_ID_RE.match(ids[key])
                       for key in ("source", "baseline", "fit")):
                raise ConversionError("generated case id is invalid")
            scenarios_out[scenario] = {
                "scenario": scenario,
                "description": SCENARIO_DESCRIPTIONS[scenario],
                "source_case_id": ids["source"],
                "source_attrs": copy.deepcopy(source_attrs),
                "source_canonical": copy.deepcopy(source_info["canonical"]),
                "source_parameter_count": source_info["parameter_count"],
                "target_baseline_case_id": ids["baseline"],
                "target_baseline_attrs": baseline["attrs"],
                "baseline_mapped": baseline["mapped"],
                "baseline_dropped": baseline["dropped"],
                "target_fit_case_id": ids["fit"],
                "fit": fit,
            }
        directions_out[direction] = {
            "source_renderer": source,
            "target_renderer": target,
            "scenario_order": list(SCENARIO_IDS),
            "scenarios": scenarios_out,
        }

    plan = {
        "schema": PLAN_SCHEMA,
        "description": (
            "Frozen source scenarios and direct-baseline / fitted target "
            "parameter sets for all 12 directed renderer conversions; fitted "
            "only on the fixed training palette via forward-model predictions"
        ),
        "state": "parameters_frozen_for_real_render_validation",
        "threshold": THRESHOLD,
        "pass_rule": (
            "per-patch per-channel absolute error on unrounded scene-linear "
            "ACEScg patch mean_rgb; MaxAE <= 0.05 inclusive; no evaluation-side "
            "clamping; no bypass subtraction"
        ),
        "training_palette": {
            "file": TRAINING_PALETTE_REL,
            "sha256": palette_sha,
            "patch_count": len(palette_doc["colors"]),
            "cols": palette_doc["cols"],
            "rows": palette_doc["rows"],
            "used_for_fitting_only": True,
        },
        "source_cases": source_cases,
        "directions": directions_out,
        "scope": {
            "renderer_ids": list(RENDERER_IDS),
            "ordered_direction_count": len(DIRECTIONS),
            "scenarios_per_direction": list(SCENARIO_IDS),
            "fitted_parameter_source": "training_palette_forward_model",
            "evaluation_palettes": [
                "holdout400", "negative", "hdr",
            ],
            "evaluation_palettes_not_used_for_fitting": True,
        },
    }
    return plan


def build_cases_files(plan):
    """Return ordered per-renderer case lists derived from a frozen plan."""
    if plan.get("schema") != PLAN_SCHEMA:
        raise ConversionError("unexpected plan schema")
    files = {}
    for renderer in RENDERER_IDS:
        cases = [
            {"id": "bypass", "bypass": True},
            {"id": "neutral", "attrs": make_neutral(renderer)},
        ]
        for scenario in SCENARIO_IDS:
            info = plan["source_cases"][renderer][scenario]
            cases.append({
                "id": info["case_id"],
                "attrs": copy.deepcopy(info["attrs"]),
            })
        for source, target in DIRECTIONS:
            if target != renderer:
                continue
            direction = direction_id(source, target)
            record = plan["directions"][direction]
            for scenario in SCENARIO_IDS:
                sc = record["scenarios"][scenario]
                cases.append({
                    "id": sc["target_baseline_case_id"],
                    "attrs": copy.deepcopy(sc["target_baseline_attrs"]),
                })
                cases.append({
                    "id": sc["target_fit_case_id"],
                    "attrs": copy.deepcopy(sc["fit"]["attrs"]),
                })
        # A second bypass tile gives an in-atlas repeatability control and makes
        # the tile count 24 (a 6x4 grid with 3:2 aspect for both palette sizes).
        cases.append({"id": "bypass_repeat", "bypass": True})
        seen = set()
        for case in cases:
            cid = case["id"]
            if cid in seen:
                raise ConversionError("duplicate case id %s" % cid)
            if not CASE_ID_RE.match(cid):
                raise ConversionError("invalid case id %s" % cid)
            seen.add(cid)
        if len(cases) != 24:
            raise ConversionError(
                "expected 24 render cases for %s, got %d" % (renderer, len(cases)))
        files[renderer] = cases
    return files


def _write_new_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -B -m cc_lab.cross_conversion",
        description=(
            "Generate the frozen all-direction conversion parameter plan and "
            "per-renderer Maya case files from the fixed training palette."),
    )
    parser.add_argument(
        "--training-palette",
        default=str(Path(__file__).resolve().parents[1] / TRAINING_PALETTE_REL),
        help="fixed training palette JSON (default: tracked data/render palette)")
    parser.add_argument("--out", required=True,
                        help="new output path for the frozen plan JSON")
    parser.add_argument("--cases-dir", default=None,
                        help="optional new directory for per-renderer case JSON files")
    args = parser.parse_args(argv)
    try:
        plan = build_plan(args.training_palette)
        _write_new_text(args.out, json.dumps(plan, indent=2) + "\n")
        written_cases = []
        if args.cases_dir:
            cases_files = build_cases_files(plan)
            for renderer in RENDERER_IDS:
                path = Path(args.cases_dir) / ("cc_cross_cases_%s.json" % renderer)
                _write_new_text(path, json.dumps(cases_files[renderer], indent=2) + "\n")
                written_cases.append(str(path))
        summary = {
            "plan": str(args.out),
            "directions": len(plan["directions"]),
            "scenarios_per_direction": len(SCENARIO_IDS),
            "training_palette_sha256": plan["training_palette"]["sha256"],
            "cases_files": written_cases,
            "fit_status_counts": _fit_status_counts(plan),
        }
        print(json.dumps(summary, indent=2))
        return 0
    except (ConversionError, ScoreError, OSError, FileExistsError) as exc:
        print("cc_lab.cross_conversion: error: %s" % exc, file=sys.stderr)
        return 2


def _fit_status_counts(plan):
    counts = {}
    for direction in plan["directions"].values():
        for scenario in direction["scenarios"].values():
            status = scenario["fit"]["status"]
            counts[status] = counts.get(status, 0) + 1
    return counts


if __name__ == "__main__":
    raise SystemExit(main())
