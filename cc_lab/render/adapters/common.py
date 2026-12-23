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
