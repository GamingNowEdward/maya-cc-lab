"""Shared Maya command helpers used by renderer adapters and the builder.

This module is standard-library only and never imports Maya at import time.
"""

from __future__ import annotations

import math


class BuildError(RuntimeError):
    """Invalid build request or failed scene verification."""


def normalize_readback(value):
    if isinstance(value, (list, tuple)):
        items = list(value)
        if len(items) == 1 and isinstance(items[0], (list, tuple)):
            inner = list(items[0])
            if len(inner) == 1:
                return normalize_readback(inner[0])
            return [normalize_readback(item) for item in inner]
        if len(items) == 1:
            return normalize_readback(items[0])
        return [normalize_readback(item) for item in items]
    return value


def readback_attrs(cmds, node, attrs):
    out = {}
    for attr in attrs:
        plug = "%s.%s" % (node, attr)
        if not cmds.objExists(plug):
            out[attr] = None
            continue
        try:
            out[attr] = normalize_readback(cmds.getAttr(plug))
        except Exception as exc:
            out[attr] = {"read_error": repr(exc)}
    return out


def values_match(requested, actual):
    if isinstance(requested, bool):
        if isinstance(actual, bool):
            return actual == requested
        if isinstance(actual, (int, float)) and not isinstance(actual, bool):
            value = float(actual)
            return value in (0.0, 1.0) and bool(int(value)) == requested
        return False
    if isinstance(requested, str):
        return isinstance(actual, str) and actual == requested
    if isinstance(requested, (int, float)) and not isinstance(requested, bool):
        if isinstance(actual, bool) or not isinstance(actual, (int, float)):
            return False
        return math.isclose(float(requested), float(actual),
                            rel_tol=1e-5, abs_tol=1e-6)
    if isinstance(requested, (list, tuple)):
        if not isinstance(actual, (list, tuple)) or len(actual) != len(requested):
            return False
        return all(values_match(a, b) for a, b in zip(requested, actual))
    return False


def set_optional(cmds, node, attr, value):
    plug = "%s.%s" % (node, attr)
    if not cmds.objExists(plug):
        return False
    if isinstance(value, str):
        cmds.setAttr(plug, value, type="string")
    elif isinstance(value, bool):
        cmds.setAttr(plug, value)
    elif isinstance(value, (list, tuple)):
        if len(value) == 3:
            cmds.setAttr(plug, value[0], value[1], value[2], type="double3")
        else:
            cmds.setAttr(plug, *[float(item) for item in value])
    else:
        cmds.setAttr(plug, value)
    return True


def calibrate_orthographic_cameras(cmds, mode, pixel_width=None,
                                    pixel_height=None):
    """Calibrate renderable orthographic cameras for renderer projection.

    The generic builder sets Maya's logical ``orthographicWidth`` to the
    atlas world width with Fill film fit.  Renderers project that attribute
    differently for non-square atlases:

    * ``film_fit_horizontal`` (Arnold): Horizontal film fit makes the logical
      orthographicWidth the horizontal view extent for any atlas aspect.
    * ``width_as_height`` (Redshift): this exporter interprets Maya's
      ``orthographicWidth`` as the vertical extent for portrait atlases
      (height > width), so the logical horizontal world width is scaled by
      ``pixel_height / pixel_width``.  For landscape or square atlases
      (width >= height) it interprets the value as the horizontal extent, so
      the logical width is kept unchanged.  Both branches expose the full
      atlas world extent with Fill film fit.

    Only renderable orthographic cameras are changed; readbacks are verified
    and returned as non-sensitive build metadata.
    """
    if mode == "width_as_height":
        if (pixel_width is None or pixel_height is None
                or isinstance(pixel_width, bool) or isinstance(pixel_height, bool)):
            raise BuildError(
                "pixel_width and pixel_height are required for width_as_height")
        pixel_width = float(pixel_width)
        pixel_height = float(pixel_height)
        if pixel_width <= 0.0 or pixel_height <= 0.0:
            raise BuildError(
                "pixel_width and pixel_height must be positive: %r x %r"
                % (pixel_width, pixel_height))
    elif mode != "film_fit_horizontal":
        raise BuildError("unknown orthographic camera calibration mode: %r"
                         % (mode,))
    adjustments = []
    for cam in sorted(cmds.ls(type="camera") or []):
        try:
            is_ortho = bool(cmds.getAttr("%s.orthographic" % cam))
            is_renderable = bool(cmds.getAttr("%s.renderable" % cam))
        except Exception as exc:
            raise BuildError(
                "cannot inspect camera %s: %r" % (cam, exc)) from exc
        if not is_ortho:
            continue
        record = {
            "camera": cam,
            "renderable": is_renderable,
            "orthographicWidth_logical": normalize_readback(
                cmds.getAttr("%s.orthographicWidth" % cam)),
            "filmFit_before": normalize_readback(
                cmds.getAttr("%s.filmFit" % cam)),
        }
        if not is_renderable:
            adjustments.append(record)
            continue
        logical_width = float(record["orthographicWidth_logical"])
        if logical_width <= 0.0:
            raise BuildError(
                "camera %s has invalid orthographicWidth: %r"
                % (cam, record["orthographicWidth_logical"]))
        if mode == "film_fit_horizontal":
            cmds.setAttr("%s.filmFit" % cam, 1)
            actual_fit = normalize_readback(cmds.getAttr("%s.filmFit" % cam))
            if not values_match(1, actual_fit):
                raise BuildError(
                    "camera %s filmFit readback mismatch: expected=1 actual=%r"
                    % (cam, actual_fit))
            record.update({
                "filmFit_after": actual_fit,
                "orthographicWidth_after": normalize_readback(
                    cmds.getAttr("%s.orthographicWidth" % cam)),
                "calibration": "horizontal_film_fit",
            })
        elif pixel_width >= pixel_height:
            # Landscape or square atlas: Redshift interprets the numeric
            # value as horizontal width (ortho height follows from aspect).
            applied = logical_width
            cmds.setAttr("%s.orthographicWidth" % cam, applied)
            actual_width = normalize_readback(
                cmds.getAttr("%s.orthographicWidth" % cam))
            if not values_match(applied, actual_width):
                raise BuildError(
                    "camera %s orthographicWidth readback mismatch: "
                    "expected=%r actual=%r" % (cam, applied, actual_width))
            record.update({
                "resolution": [pixel_width, pixel_height],
                "orthographicWidth_applied": actual_width,
                "redshift_ortho_height_expected": logical_width * pixel_height
                / pixel_width,
                "expected_screen_width": logical_width,
                "calibration": "horizontal_width_landscape",
            })
        else:
            applied = logical_width * pixel_height / pixel_width
            cmds.setAttr("%s.orthographicWidth" % cam, applied)
            actual_width = normalize_readback(
                cmds.getAttr("%s.orthographicWidth" % cam))
            if not values_match(applied, actual_width):
                raise BuildError(
                    "camera %s orthographicWidth readback mismatch: "
                    "expected=%r actual=%r" % (cam, applied, actual_width))
            record.update({
                "resolution": [pixel_width, pixel_height],
                "orthographicWidth_applied": actual_width,
                "orthographicHeight_for_redshift": logical_width * pixel_height
                / pixel_width,
                "expected_screen_width": logical_width,
                "calibration": "width_as_height",
            })
        adjustments.append(record)
    return adjustments


def set_value(cmds, plug, value):
    if not cmds.objExists(plug):
        raise BuildError("missing Maya attribute: %s" % plug)
    if isinstance(value, bool):
        cmds.setAttr(plug, value)
    elif isinstance(value, str):
        cmds.setAttr(plug, value, type="string")
    elif isinstance(value, (list, tuple)):
        values = list(value)
        if len(values) == 3:
            cmds.setAttr(plug, values[0], values[1], values[2], type="double3")
        elif len(values) == 2:
            cmds.setAttr(plug, values[0], values[1], type="double2")
        elif len(values) == 4:
            try:
                cmds.setAttr(plug, values[0], values[1], values[2], values[3])
            except Exception as exc:
                raise BuildError(
                    "cannot set 4-tuple attribute %s: %r" % (plug, exc)) from exc
        else:
            cmds.setAttr(plug, *values)
    else:
        cmds.setAttr(plug, value)
