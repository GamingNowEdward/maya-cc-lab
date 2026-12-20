#!/usr/bin/env python
"""Build one portable Maya 2024 CC test-grid scene inside an isolated mayapy.

Run only in a fresh standalone mayapy process started with an explicit binary
and an isolated MAYA_APP_DIR inside the caller-supplied output directory, e.g.::

    <Maya2024>/bin/mayapy.exe -B cc_lab/render/maya_build.py
        --renderer redshift
        --cases data/render/cases_redshift.json
        --texture <run>/synthetic_cc24.exr
        --texture-meta data/render/synthetic_cc24.json
        --out-dir <run>

This script never imports Maya at module import time, never opens a GUI, and
refuses to write outside allowed generated output paths or with an unisolated
profile. Importing this module is safe for offline tests.
"""

from __future__ import annotations

import argparse
import copy
import datetime
import hashlib
import json
import math
import os
import sys
import traceback
from pathlib import Path

if __package__ in (None, ""):
    _repo_root = str(Path(__file__).resolve().parents[2])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)

from cc_lab.render.specs import (
    BUILD_REPORT_SCHEMA,
    CASE_ID_RE,
    RENDERER_SPECS,
    RENDERERS,
    SpecError,
    build_layout,
    ensure_allowed_output_path,
    load_json_strict,
    ordered_attrs,
    validate_cases,
    validate_layout,
    validate_texture_meta,
)

P2D_ATTRS = (
    "coverage", "translateFrame", "rotateFrame", "mirrorU", "mirrorV",
    "stagger", "wrapU", "wrapV", "repeatUV", "offset", "rotateUV", "noiseUV",
)


class BuildError(RuntimeError):
    pass


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def json_safe(value):
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, float):
        if math.isnan(value):
            return "nan"
        if math.isinf(value):
            return "inf" if value > 0 else "-inf"
    return value


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_inside(path, root):
    target = os.path.normcase(os.path.realpath(str(path)))
    base = os.path.normcase(os.path.realpath(str(root)))
    try:
        return os.path.commonpath([base, target]) == base
    except ValueError:
        return False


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


def connect_required(cmds, src_plug, dst_plug, label):
    if not cmds.objExists(src_plug):
        raise BuildError("%s missing source plug: %s" % (label, src_plug))
    if not cmds.objExists(dst_plug):
        raise BuildError("%s missing destination plug: %s" % (label, dst_plug))
    cmds.connectAttr(src_plug, dst_plug, force=True)
    sources = cmds.listConnections(
        dst_plug, source=True, destination=False, plugs=True) or []
    if src_plug not in sources:
        raise BuildError("%s connection verification failed: %s -> %s sources=%r"
                         % (label, src_plug, dst_plug, sources))


def validate_project(args):
    """Pure preflight; runs before Maya initialization and before any writes."""
    if args.renderer not in RENDERERS:
        raise BuildError("unsupported renderer: %r" % (args.renderer,))
    out_dir = ensure_allowed_output_path(args.out_dir)
    app_dir = os.environ.get("MAYA_APP_DIR")
    if not app_dir or not os.path.isdir(app_dir):
        raise BuildError(
            "MAYA_APP_DIR must point to an existing isolated profile directory "
            "created by the caller")
    if not _is_inside(app_dir, out_dir):
        raise BuildError(
            "MAYA_APP_DIR must be inside the caller output directory: %s" % out_dir)
    cases_path = Path(args.cases).resolve()
    texture_path = Path(args.texture).resolve()
    texture_meta_path = Path(args.texture_meta).resolve()
    for label, path in (("cases file", cases_path),
                        ("texture file", texture_path),
                        ("texture metadata", texture_meta_path)):
        if not path.is_file():
            raise BuildError("%s missing: %s" % (label, path))
    if args.plugin_path:
        plugin_path = Path(args.plugin_path).resolve()
        if not plugin_path.is_file():
            raise BuildError("explicit plugin path missing: %s" % plugin_path)
        plugin_path = str(plugin_path)
    else:
        plugin_path = None
    if args.tile_width < 1 or args.tile_height < 1:
        raise BuildError("tile dimensions must be positive")
    tag = args.tag or ("cc_grid_%s" % args.renderer)
    if not CASE_ID_RE.match(tag):
        raise BuildError("tag must match %s" % CASE_ID_RE.pattern)
    if out_dir.exists() and not out_dir.is_dir():
        raise BuildError("out-dir is not a directory: %s" % out_dir)
    scene_path = out_dir / "scene.ma"
    layout_path = out_dir / "layout.json"
    report_path = out_dir / "build_report.json"
    for label, path in (("scene", scene_path), ("layout", layout_path),
                        ("build_report", report_path)):
        if path.exists():
            raise BuildError(
                "refusing to overwrite existing %s file: %s" % (label, path))
    cases = validate_cases(load_json_strict(cases_path), renderer=args.renderer)
    patch_meta = validate_texture_meta(load_json_strict(texture_meta_path))
    layout = build_layout(
        args.renderer, cases, args.tile_width, args.tile_height, patch_meta,
        tag=tag, texture_name=texture_path.name, scene_name=scene_path.name)
    validate_layout(layout)
    return {
        "renderer": args.renderer,
        "out_dir": out_dir,
        "app_dir": Path(app_dir).resolve(),
        "cases": cases,
        "cases_path": cases_path,
        "texture_path": texture_path,
        "patch_meta": patch_meta,
        "plugin_path": plugin_path,
        "tag": tag,
        "scene_path": scene_path,
        "layout_path": layout_path,
        "report_path": report_path,
        "layout": layout,
    }


def load_plugin(cmds, renderer, plugin_path=None):
    plugin = RENDERER_SPECS[renderer]["plugin"]
    info = {"requested_name": plugin, "renderer": renderer}
    try:
        already = bool(cmds.pluginInfo(plugin, query=True, loaded=True))
    except Exception as exc:
        already = False
        info["initial_query_error"] = repr(exc)
    info["loaded_before"] = already
    if not already:
        try:
            cmds.loadPlugin(plugin)
            info["load_via"] = "name"
        except Exception as exc:
            info["load_error_name"] = str(exc)
            if not plugin_path:
                raise BuildError(
                    "plugin load failed for %s: %r; pass explicit --plugin-path "
                    "when the plugin is not on Maya's plugin path" % (plugin, exc)
                ) from exc
            try:
                cmds.loadPlugin(plugin_path)
                info["load_via"] = "explicit-plugin-path"
            except Exception as exc2:
                raise BuildError(
                    "plugin load failed for %s: name=%r explicit=%r" % (
                        plugin, exc, exc2)) from exc2
    info["loaded"] = bool(cmds.pluginInfo(plugin, query=True, loaded=True))
    try:
        info["version"] = cmds.pluginInfo(plugin, query=True, version=True)
        info["path"] = cmds.pluginInfo(plugin, query=True, path=True)
    except Exception as exc:
        info["query_error"] = repr(exc)
    if not info["loaded"]:
        raise BuildError("plugin not loaded: %s" % plugin)
    return info


def configure_color_management(cmds):
    before = {
        "cmEnabled": cmds.colorManagementPrefs(query=True, cmEnabled=True),
        "renderingSpaceName": cmds.colorManagementPrefs(
            query=True, renderingSpaceName=True),
        "configFilePath": cmds.colorManagementPrefs(
            query=True, configFilePath=True),
        "displayName": cmds.colorManagementPrefs(query=True, displayName=True),
        "viewTransformName": cmds.colorManagementPrefs(
            query=True, viewTransformName=True),
    }
    available = list(cmds.colorManagementPrefs(query=True, inputSpaceNames=True) or [])
    if "ACEScg" not in available:
        raise BuildError("ACEScg is not available in the active OCIO config")
    edited = []
    if not before["cmEnabled"]:
        cmds.colorManagementPrefs(edit=True, cmEnabled=True)
        edited.append("cmEnabled=True")
    if before["renderingSpaceName"] != "ACEScg":
        cmds.colorManagementPrefs(edit=True, renderingSpaceName="ACEScg")
        edited.append("renderingSpaceName=ACEScg")
    after = {
        "cmEnabled": cmds.colorManagementPrefs(query=True, cmEnabled=True),
        "renderingSpaceName": cmds.colorManagementPrefs(
            query=True, renderingSpaceName=True),
        "configFilePath": cmds.colorManagementPrefs(
            query=True, configFilePath=True),
        "displayName": cmds.colorManagementPrefs(query=True, displayName=True),
        "viewTransformName": cmds.colorManagementPrefs(
            query=True, viewTransformName=True),
    }
    if not after["cmEnabled"] or after["renderingSpaceName"] != "ACEScg":
        raise BuildError("color management verification failed: %r" % after)
    return {
        "before": before,
        "edited_scene_settings": edited,
        "after": after,
        "acescg_available": True,
    }


def configure_redshift(cmds, mel):
    if not cmds.objExists("redshiftOptions"):
        try:
            mel.eval('createNode -shared -n "redshiftOptions" RedshiftOptions')
        except Exception:
            cmds.createNode("RedshiftOptions", name="redshiftOptions", shared=True)
    opts = "redshiftOptions"
    settings = {
        "imageFormat": 1,
        "exrBits": 32,
        "exrCompression": 4,
        "exrIsTiled": 0,
        "exrForceMultilayer": False,
        "exrMultipart": False,
        "autocrop": False,
        "noSaveImage": False,
        "denoisingEnabled": False,
        "denoisingEnabledLive": False,
        "progressiveRenderingEnabled": False,
        "applyColorManagementToHdrFiles": False,
        "applyColorManagementToLdrFiles": False,
        "applyColorManagementToMaya": False,
        "applyPostEffectsToHdrFiles": False,
        "applyPostEffectsToLdrFiles": False,
        "applyPostEffectsToMaya": False,
        "applyTonemappingToHdrFiles": False,
        "applyTonemappingToLdrFiles": False,
        "applyTonemappingToMaya": False,
        "gammaCorrectColorInputs": False,
        "gammaCorrectColorAttributes": 0,
        "quantizeTo8BitAndDither": False,
        "fileGammaMode": 0,
        "fileGammaValue": 1.0,
        "useOcioFileRules": False,
        "abortOnLicenseFail": True,
        "logLevel": 2,
    }
    written = {}
    missing = []
    for attr, value in settings.items():
        if set_optional(cmds, opts, attr, value):
            written[attr] = value
        else:
            missing.append(attr)
    if "abortOnLicenseFail" in missing:
        raise BuildError("redshiftOptions missing required abortOnLicenseFail")
    set_optional(cmds, "defaultRenderGlobals", "colorProfileEnabled", False)
    set_optional(cmds, "defaultRenderGlobals", "imfkey", "exr")
    cmds.setAttr("defaultRenderGlobals.currentRenderer", "redshift", type="string")
    cmds.setAttr("defaultRenderGlobals.imageFormat", 51)
    cmds.setAttr("defaultRenderGlobals.imfPluginKey", "exr", type="string")
    settings_readback = readback_attrs(cmds, opts, sorted(written))
    if not values_match(True, settings_readback.get("abortOnLicenseFail")):
        raise BuildError("Redshift abortOnLicenseFail readback is not TRUE: %r"
                         % (settings_readback.get("abortOnLicenseFail"),))
    return {
        "written_settings": written,
        "missing_optional_settings": missing,
        "settings_readback": settings_readback,
        "default_render_globals": readback_attrs(
            cmds, "defaultRenderGlobals",
            ["currentRenderer", "imageFormat", "imfPluginKey", "imfkey",
             "colorProfileEnabled"]),
    }


def configure_vray(cmds, mel, width, height):
    if not cmds.objExists("vraySettings"):
        mel.eval("vrayCreateVRaySettingsNode()")
    vs = "vraySettings"
    settings = {
        "imageFormatStr": "exr",
        "imgOpt_exr_bitsPerChannel": 32,
        "width": width,
        "height": height,
        "cmap_type": 0,
        "cmap_darkMult": 1.0,
        "cmap_brightMult": 1.0,
        "cmap_gamma": 1.0,
        "cmap_adaptationOnly": 0,
        "cmap_subpixelMapping": False,
        "cmap_clampOutput": False,
        "cmap_affectBackground": False,
        "cam_autoExposure": False,
        "globopt_ray_maxIntens_on": False,
        "useFixedSampler": True,
        "fixedSubdivs": 1,
        "rtv_denoise": False,
        "imgOpt_exr_compression": 3,
        "imgOpt_exr_autoDataWindow": 0,
        "imgOpt_exr_multiPart": False,
    }
    written = {}
    missing = []
    for attr, value in settings.items():
        if set_optional(cmds, vs, attr, value):
            written[attr] = value
        else:
            missing.append(attr)
    cmds.setAttr("defaultRenderGlobals.currentRenderer", "vray", type="string")
    cmds.setAttr("defaultRenderGlobals.imageFormat", 40)
    cmds.setAttr("defaultRenderGlobals.imfPluginKey", "exr", type="string")
    set_optional(cmds, "defaultRenderGlobals", "imfkey", "exr")
    set_optional(cmds, "defaultRenderGlobals", "colorProfileEnabled", False)
    return {
        "written_settings": written,
        "missing_optional_settings": missing,
        "settings_readback": readback_attrs(cmds, vs, sorted(written)),
        "default_render_globals": readback_attrs(
            cmds, "defaultRenderGlobals",
            ["currentRenderer", "imageFormat", "imfPluginKey", "imfkey",
             "colorProfileEnabled"]),
    }


def disconnect_arnold_imagers(cmds):
    imager_attr = "defaultArnoldRenderOptions.imagers"
    if not cmds.objExists(imager_attr):
        raise BuildError("missing %s after mtoa.core.createOptions" % imager_attr)
    before = cmds.listConnections(
        imager_attr, source=True, destination=True, plugs=True,
        connections=True) or []
    disconnected = []
    for left, right in zip(before[0::2], before[1::2]):
        if left.startswith(imager_attr):
            cmds.disconnectAttr(right, left)
            disconnected.append([right, left])
        elif right.startswith(imager_attr):
            cmds.disconnectAttr(left, right)
            disconnected.append([left, right])
    after = cmds.listConnections(
        imager_attr, source=True, destination=True, plugs=True,
        connections=True) or []
    if after:
        raise BuildError("Arnold imagers still connected after disconnect: %r" % (after,))
    return {
        "attr": imager_attr,
        "connections_before": before,
        "disconnected": disconnected,
        "connections_after": after,
    }


def configure_arnold(cmds):
    opts = "defaultArnoldRenderOptions"
    driver = "defaultArnoldDriver"
    if not cmds.objExists(opts):
        raise BuildError("missing %s after mtoa.core.createOptions" % opts)
    if not cmds.objExists(driver):
        raise BuildError("missing %s after mtoa.core.createOptions" % driver)
    opts_settings = {
        "AASamples": 1,
        "GIDiffuseSamples": 0,
        "GISpecularSamples": 0,
        "GITransmissionSamples": 0,
        "abortOnLicenseFail": True,
    }
    driver_settings = {
        "aiTranslator": "exr",
        "halfPrecision": False,
        "colorManagement": 0,
    }
    written = {}
    missing = []
    for key, value in opts_settings.items():
        if set_optional(cmds, opts, key, value):
            written["%s.%s" % (opts, key)] = value
        else:
            missing.append("%s.%s" % (opts, key))
    for key, value in driver_settings.items():
        if set_optional(cmds, driver, key, value):
            written["%s.%s" % (driver, key)] = value
        else:
            missing.append("%s.%s" % (driver, key))
    if "%s.abortOnLicenseFail" % opts in missing:
        raise BuildError("Arnold options missing required abortOnLicenseFail")
    if "%s.aiTranslator" % driver in missing or "%s.halfPrecision" % driver in missing:
        raise BuildError("Arnold driver missing required EXR translator/precision attrs")

    ignore_imagers_before = None
    ignore_imagers_after = None
    if cmds.objExists(opts + ".ignoreImagers"):
        ignore_imagers_before = normalize_readback(cmds.getAttr(opts + ".ignoreImagers"))
        cmds.setAttr(opts + ".ignoreImagers", True)
        ignore_imagers_after = normalize_readback(cmds.getAttr(opts + ".ignoreImagers"))
        if not values_match(True, ignore_imagers_after):
            raise BuildError("Arnold ignoreImagers readback is not TRUE: %r"
                             % (ignore_imagers_after,))
        written["%s.ignoreImagers" % opts] = True

    opts_attrs = list(cmds.listAttr(opts) or [])
    imager_switch_names = sorted({
        attr.split("[")[0] for attr in opts_attrs
        if "imager" in attr.split("[")[0].lower()
    })
    for name in imager_switch_names:
        if name.lower() in ("enableimagers", "useimagers", "enableimager"):
            if set_optional(cmds, opts, name, False):
                written["%s.%s" % (opts, name)] = False

    skip_values = {}
    for name in ("skipLicenseCheck", "skip_license_check"):
        plug = "%s.%s" % (opts, name)
        if cmds.objExists(plug):
            skip_values[name] = normalize_readback(cmds.getAttr(plug))
            if skip_values[name]:
                raise BuildError(
                    "license check skip attribute is enabled in scene: %s=%r; "
                    "refusing to build render path" % (plug, skip_values[name]))

    cmds.setAttr("defaultRenderGlobals.currentRenderer", "arnold", type="string")
    cmds.setAttr("defaultRenderGlobals.imageFormat", 40)
    cmds.setAttr("defaultRenderGlobals.imfPluginKey", "exr", type="string")
    set_optional(cmds, "defaultRenderGlobals", "imfkey", "exr")
    set_optional(cmds, "defaultRenderGlobals", "colorProfileEnabled", False)
    readback = {}
    for key in opts_settings:
        readback.update(readback_attrs(cmds, opts, [key]))
    for key in driver_settings:
        readback.update(readback_attrs(cmds, driver, [key]))
    if not values_match(True, readback.get("abortOnLicenseFail")):
        raise BuildError("Arnold abortOnLicenseFail readback is not TRUE: %r"
                         % (readback.get("abortOnLicenseFail"),))
    if not values_match("exr", readback.get("aiTranslator")):
        raise BuildError("Arnold driver aiTranslator readback mismatch: %r"
                         % (readback.get("aiTranslator"),))
    if not values_match(False, readback.get("halfPrecision")):
        raise BuildError("Arnold driver halfPrecision readback mismatch: %r"
                         % (readback.get("halfPrecision"),))
    if cmds.objExists(driver + ".colorManagement"):
        if not values_match(0, readback.get("colorManagement")):
            raise BuildError("Arnold driver colorManagement must be Raw(0): %r"
                             % (readback.get("colorManagement"),))
    return {
        "written_settings": written,
        "missing_optional_settings": missing,
        "settings_readback": readback,
        "imager_attr_names": imager_switch_names,
        "ignoreImagers_before": ignore_imagers_before,
        "ignoreImagers_after": ignore_imagers_after,
        "license_guard": {
            "abortOnLicenseFail": readback.get("abortOnLicenseFail"),
            "skip_license_values": skip_values,
            "note": "read-only guard; skip attributes are never enabled",
        },
        "default_render_globals": readback_attrs(
            cmds, "defaultRenderGlobals",
            ["currentRenderer", "imageFormat", "imfPluginKey", "imfkey",
             "colorProfileEnabled"]),
    }


def create_unlit_material(cmds, renderer, key):
    if renderer == "vray":
        mat = cmds.shadingNode(
            "VRayLightMtl", asShader=True, name="cc_%s_lightmtl" % key)
        params = {
            "colorMode": 0,
            "directIllum": False,
            "compensateCameraExposure": False,
            "multiplyColorByOpacity": False,
            "colorMultiplier": 1.0,
            "opacity": (1.0, 1.0, 1.0),
        }
        for attr, value in params.items():
            plug = "%s.%s" % (mat, attr)
            if not cmds.objExists(plug):
                raise BuildError("VRayLightMtl missing %s" % attr)
            set_value(cmds, plug, value)
        readback = readback_attrs(cmds, mat, sorted(params))
        for attr, value in params.items():
            if not values_match(value, readback.get(attr)):
                raise BuildError(
                    "VRayLightMtl %s readback mismatch: requested=%r actual=%r"
                    % (attr, value, readback.get(attr)))
        return mat, "color", "outColor", readback
    if renderer == "arnold":
        mat = cmds.shadingNode("aiFlat", asShader=True, name="cc_%s_flat" % key)
        for plug in (mat + ".color", mat + ".outColor"):
            if not cmds.objExists(plug):
                raise BuildError("aiFlat missing expected plug: %s" % plug)
        readback = readback_attrs(cmds, mat, ["color", "outColor"])
        return mat, "color", "outColor", readback
    mat = cmds.shadingNode(
        "RedshiftMaterial", asShader=True, name="cc_%s_unlit" % key)
    params = {
        "diffuse_weight": 0.0,
        "refl_weight": 0.0,
        "refr_weight": 0.0,
        "transl_weight": 0.0,
        "sheen_weight": 0.0,
        "coat_weight": 0.0,
        "emission_weight": 1.0,
    }
    for attr, value in params.items():
        plug = "%s.%s" % (mat, attr)
        if not cmds.objExists(plug):
            raise BuildError("RedshiftMaterial missing %s" % attr)
        set_value(cmds, plug, value)
    optional = {
        "overall_color": (1.0, 1.0, 1.0),
        "overallAffectsEmission": False,
        "opacity_color": (1.0, 1.0, 1.0),
        "shadow_opacity": 0.0,
    }
    written_optional = []
    for attr, value in optional.items():
        if set_optional(cmds, mat, attr, value):
            written_optional.append(attr)
    readback = readback_attrs(cmds, mat, sorted(params))
    for attr, value in params.items():
        if not values_match(value, readback.get(attr)):
            raise BuildError(
                "RedshiftMaterial %s readback mismatch: requested=%r actual=%r"
                % (attr, value, readback.get(attr)))
    readback["optional_written"] = written_optional
    return mat, "emission_color", "outColor", readback


def create_cc_node(cmds, renderer, key, attrs):
    spec = RENDERER_SPECS[renderer]
    node_type = spec["cc_node"]
    cc = cmds.shadingNode(
        node_type, asUtility=True, name="cc_%s_cc" % key)
    actual_type = cmds.nodeType(cc)
    if actual_type != node_type:
        raise BuildError("CC node type mismatch: expected=%s actual=%s"
                         % (node_type, actual_type))
    ordered = ordered_attrs(renderer, attrs)
    written = []
    for attr, value in ordered:
        plug = "%s.%s" % (cc, attr)
        if not cmds.objExists(plug):
            raise BuildError("CC node %s missing attribute %s" % (node_type, attr))
        try:
            set_value(cmds, plug, value)
        except BuildError:
            raise
        except Exception as exc:
            raise BuildError(
                "CC node %s failed to set %s=%r: %r"
                % (node_type, attr, value, exc)) from exc
        written.append(attr)
    readback = readback_attrs(cmds, cc, written)
    verification = []
    mismatches = []
    for attr, requested in ordered:
        actual = readback.get(attr)
        if isinstance(actual, dict) and "read_error" in actual:
            mismatches.append({"attr": attr, "requested": requested,
                               "readback": actual, "reason": "read_error"})
            continue
        matched = values_match(requested, actual)
        verification.append({
            "attr": attr,
            "requested": requested,
            "readback": actual,
            "match": bool(matched),
        })
        if not matched:
            mismatches.append({"attr": attr, "requested": requested,
                               "readback": actual})
    if mismatches:
        raise BuildError("CC readback verification failed for %s: %r"
                         % (node_type, mismatches))
    for port in (spec["cc_input"], spec["cc_output"]):
        if not cmds.objExists("%s.%s" % (cc, port)):
            raise BuildError("CC node %s missing port %s" % (node_type, port))
    return {
        "node": cc,
        "node_type": node_type,
        "written_attrs": written,
        "readback": readback,
        "verification": verification,
        "input_attr": spec["cc_input"],
        "output_attr": spec["cc_output"],
    }


def build_scene_maya(project, report):
    if "maya.cmds" in sys.modules:
        raise BuildError(
            "refusing to run inside an existing Maya session; start a fresh "
            "standalone mayapy process")
    import maya.standalone
    maya.standalone.initialize(name="python")
    try:
        import maya.cmds as cmds
        import maya.mel as mel

        if not bool(cmds.about(batch=True)):
            raise BuildError(
                "refusing non-standalone/interactive Maya session; scene build "
                "only runs in isolated batch mayapy")
        renderer = project["renderer"]
        layout = project["layout"]
        resolution = layout["resolution"]
        tile_w = resolution["tile_width"]
        tile_h = resolution["tile_height"]
        grid_cols = resolution["grid_cols"]
        grid_rows = resolution["grid_rows"]
        atlas_w = resolution["width"]
        atlas_h = resolution["height"]

        plugin_info = load_plugin(cmds, renderer, project["plugin_path"])
        report["plugin"] = plugin_info
        report["environment"] = {
            "maya_version": cmds.about(version=True),
            "maya_api_version": cmds.about(apiVersion=True),
            "python": sys.version,
            "python_executable": sys.executable,
            "maya_app_dir": os.environ.get("MAYA_APP_DIR"),
            "temp": os.environ.get("TEMP"),
            "ocio_env": os.environ.get("OCIO"),
            "ocio_config": cmds.colorManagementPrefs(
                query=True, configFilePath=True),
        }

        cmds.file(new=True, force=True)
        color_management = configure_color_management(cmds)
        report["color_management"] = color_management

        arnold_imagers = None
        if renderer == "arnold":
            try:
                import mtoa.core
            except Exception as exc:
                raise BuildError(
                    "cannot import mtoa.core for Arnold options: %r" % (exc,)) from exc
            try:
                mtoa.core.createOptions()
            except Exception as exc:
                raise BuildError("mtoa.core.createOptions failed: %r" % (exc,)) from exc
            arnold_imagers = disconnect_arnold_imagers(cmds)
        report["arnold_imagers"] = arnold_imagers

        file_node = cmds.shadingNode("file", asTexture=True, name="cc_texture")
        texture_posix = project["texture_path"].as_posix()
        cmds.setAttr(file_node + ".fileTextureName", texture_posix, type="string")
        set_optional(cmds, file_node, "ignoreColorSpaceFileRules", True)
        cmds.setAttr(file_node + ".colorSpace", "ACEScg", type="string")
        set_optional(cmds, file_node, "alphaIsLuminance", False)
        set_optional(cmds, file_node, "colorGain", (1.0, 1.0, 1.0))
        set_optional(cmds, file_node, "colorOffset", (0.0, 0.0, 0.0))
        file_readback = readback_attrs(
            cmds, file_node,
            ["fileTextureName", "colorSpace", "workingSpace",
             "ignoreColorSpaceFileRules", "colorManagementEnabled",
             "colorGain", "colorOffset", "alphaIsLuminance"])
        if file_readback.get("colorSpace") != "ACEScg":
            raise BuildError("file colorSpace mismatch: %r" % file_readback)
        if not values_match(True, file_readback.get("ignoreColorSpaceFileRules")):
            raise BuildError("file ignoreColorSpaceFileRules not enabled: %r"
                             % file_readback)
        if not values_match(False, file_readback.get("alphaIsLuminance")) and \
                file_readback.get("alphaIsLuminance") is not None:
            raise BuildError("file alphaIsLuminance not false: %r" % file_readback)
        file_name_rb = file_readback.get("fileTextureName")
        if not isinstance(file_name_rb, str) or (
                os.path.normcase(os.path.normpath(file_name_rb))
                != os.path.normcase(os.path.normpath(texture_posix))):
            raise BuildError("fileTextureName mismatch: expected=%s actual=%s"
                             % (texture_posix, file_name_rb))

        p2d = cmds.shadingNode(
            "place2dTexture", asUtility=True, name="cc_p2d")
        for attr in P2D_ATTRS:
            connect_required(cmds, "%s.%s" % (p2d, attr),
                             "%s.%s" % (file_node, attr), "p2d.%s" % attr)
        connect_required(cmds, p2d + ".outUV", file_node + ".uvCoord", "p2d.outUV")
        connect_required(cmds, p2d + ".outUvFilterSize", file_node + ".uvFilterSize",
                         "p2d.outUvFilterSize")

        plane_w = 4.0
        plane_h = plane_w * float(tile_h) / float(tile_w)
        total_w = plane_w * grid_cols
        total_h = plane_h * grid_rows
        cam_transform, cam_shape = cmds.camera(name="cc_ortho")
        cmds.xform(cam_transform, translation=(0.0, 0.0, 10.0),
                   rotation=(0.0, 0.0, 0.0), worldSpace=True)
        cmds.setAttr(cam_shape + ".orthographic", True)
        cmds.setAttr(cam_shape + ".orthographicWidth", total_w)
        cmds.setAttr(cam_shape + ".filmFit", 0)
        cmds.setAttr(cam_shape + ".nearClipPlane", 0.1)
        cmds.setAttr(cam_shape + ".farClipPlane", 100.0)
        for shape in sorted(cmds.ls(type="camera") or []):
            cmds.setAttr(shape + ".renderable", shape == cam_shape)

        removed_lights = []
        for light in (cmds.ls(type="light") or []):
            try:
                cmds.delete(light)
                removed_lights.append(light)
            except Exception as exc:
                print("[render-build] failed to delete preexisting light %s: %r"
                      % (light, exc))

        tile_records = []
        for index, tile in enumerate(layout["tiles"]):
            key = "c%03d" % index
            grid_col = index % grid_cols
            grid_row = index // grid_cols
            x_center = -total_w / 2.0 + (grid_col + 0.5) * plane_w
            y_center = total_h / 2.0 - (grid_row + 0.5) * plane_h
            plane = cmds.polyPlane(
                name="cc_tile_%03d" % index, width=plane_w, height=plane_h,
                axis=(0.0, 0.0, 1.0), sx=1, sy=1, ch=False)[0]
            cmds.xform(plane, translation=(x_center, y_center, 0.0), worldSpace=True)
            sg = cmds.sets(
                renderable=True, noSurfaceShader=True, empty=True,
                name="cc_sg_%03d" % index)
            cmds.sets(plane, edit=True, forceElement=sg)
            mat, mat_input, mat_output, mat_readback = create_unlit_material(
                cmds, renderer, key)
            use_cc = not bool(tile["bypass"])
            cc_info = None
            if use_cc:
                cc_info = create_cc_node(cmds, renderer, key, tile["attrs"])
                connect_required(
                    cmds, file_node + ".outColor",
                    "%s.%s" % (cc_info["node"], cc_info["input_attr"]),
                    "%s file->cc" % tile["case_id"])
                connect_required(
                    cmds, "%s.%s" % (cc_info["node"], cc_info["output_attr"]),
                    "%s.%s" % (mat, mat_input),
                    "%s cc->material" % tile["case_id"])
            else:
                connect_required(cmds, file_node + ".outColor",
                                 "%s.%s" % (mat, mat_input),
                                 "%s file->material" % tile["case_id"])
            connect_required(cmds, "%s.%s" % (mat, mat_output),
                             sg + ".surfaceShader",
                             "%s material->sg" % tile["case_id"])
            sg_sources = cmds.listConnections(
                sg + ".surfaceShader", source=True, destination=False,
                plugs=True) or []
            expected_src = "%s.%s" % (mat, mat_output)
            if expected_src not in sg_sources:
                raise BuildError("%s sg surfaceShader verification failed: %r"
                                 % (tile["case_id"], sg_sources))
            if use_cc:
                chain_sources = cmds.listConnections(
                    "%s.%s" % (cc_info["node"], cc_info["input_attr"]),
                    source=True, destination=False, plugs=True) or []
                if chain_sources != [file_node + ".outColor"]:
                    raise BuildError(
                        "tile %s CC input not driven solely by shared file: %r"
                        % (tile["case_id"], chain_sources))
            tile_records.append({
                "tile_index": index,
                "case_id": tile["case_id"],
                "tile_key": tile["case_id"],
                "node_key": key,
                "use_cc": use_cc,
                "bypass": not use_cc,
                "attrs": copy.deepcopy(tile["attrs"]),
                "plane": plane,
                "shading_engine": sg,
                "material": mat,
                "material_type": cmds.nodeType(mat),
                "material_readback": mat_readback,
                "cc": cc_info["node"] if cc_info else None,
                "cc_type": cc_info["node_type"] if cc_info else None,
                "cc_input_attr": cc_info["input_attr"] if cc_info else None,
                "cc_output_attr": cc_info["output_attr"] if cc_info else None,
                "cc_written_attrs": cc_info["written_attrs"] if cc_info else [],
                "cc_readback": cc_info["readback"] if cc_info else {},
                "cc_verification": cc_info["verification"] if cc_info else [],
                "cc_verified": bool(cc_info and all(
                    item["match"] for item in cc_info["verification"])),
                "pixel_rect": copy.deepcopy(tile["pixel_rect"]),
                "world_center": [x_center, y_center, 0.0],
            })

        cmds.setAttr("defaultRenderGlobals.currentRenderer", renderer, type="string")
        cmds.setAttr("defaultResolution.width", atlas_w)
        cmds.setAttr("defaultResolution.height", atlas_h)
        set_optional(cmds, "defaultResolution", "deviceAspectRatio",
                     float(atlas_w) / float(atlas_h))
        set_optional(cmds, "defaultResolution", "pixelAspect", 1.0)
        cmds.setAttr("defaultRenderGlobals.animation", False)
        cmds.setAttr("defaultRenderGlobals.startFrame", 1)
        cmds.setAttr("defaultRenderGlobals.endFrame", 1)
        cmds.setAttr("defaultRenderGlobals.byFrameStep", 1.0)
        prefix_posix = (project["out_dir"] / "render" /
                        (project["tag"] + "_raw")).as_posix()
        (project["out_dir"] / "render").mkdir(parents=True, exist_ok=True)
        set_optional(cmds, "defaultRenderGlobals", "imageFilePrefix", prefix_posix)
        if renderer == "vray":
            renderer_settings = configure_vray(cmds, mel, atlas_w, atlas_h)
        elif renderer == "redshift":
            renderer_settings = configure_redshift(cmds, mel)
        else:
            renderer_settings = configure_arnold(cmds)
        report["renderer_settings"] = renderer_settings
        report["license_guard"] = {
            "abortOnLicenseFail": report.get("renderer_settings", {}).get(
                "license_guard", {}).get("abortOnLicenseFail")
            if renderer == "arnold" else
            report.get("renderer_settings", {}).get("settings_readback", {}).get(
                "abortOnLicenseFail"),
            "note": "abortOnLicenseFail must be TRUE; no license checks disabled",
        }

        scene_path = project["scene_path"]
        cmds.file(rename=str(scene_path))
        cmds.file(save=True, type="mayaAscii", force=True)
        if not scene_path.is_file():
            raise BuildError("scene save failed: %s" % scene_path)

        layout_out = copy.deepcopy(layout)
        layout_out["scene_file"] = scene_path.name
        layout_out["camera"] = {
            "transform": cam_transform,
            "shape": cam_shape,
            "orthographic": True,
            "orthographicWidth": total_w,
            "orthographicHeight": total_h,
        }
        layout_out["tiles"] = [{
            "tile_index": item["tile_index"],
            "case_id": item["case_id"],
            "bypass": item["bypass"],
            "attrs": copy.deepcopy(item["attrs"]),
            "pixel_rect": copy.deepcopy(item["pixel_rect"]),
        } for item in tile_records]
        validate_layout(layout_out)
        report["layout"] = layout_out
        report["scene_sha256"] = sha256_file(scene_path)
        report["tiles"] = tile_records
        report["file_node"] = {
            "node": file_node,
            "p2d_node": p2d,
            "readback": file_readback,
            "explicit_input_color_space": "ACEScg",
        }
        report["removed_preexisting_lights"] = removed_lights
        report["camera"] = layout_out["camera"]
        report["resolution"] = {
            "width": atlas_w,
            "height": atlas_h,
            "tile_width": tile_w,
            "tile_height": tile_h,
            "grid_cols": grid_cols,
            "grid_rows": grid_rows,
            "pixel_rects": [item["pixel_rect"] for item in tile_records],
        }
        report["texture"] = {
            "file": project["texture_path"].name,
            "color_space": "ACEScg",
            "patch_grid": layout["patch_grid"],
        }
        report["prefs_saved"] = False
        report["status"] = "built"
        return report
    finally:
        try:
            maya.standalone.uninitialize()
        except Exception:
            pass


def _write_new_json(path, data):
    """Write JSON to a target known not to exist; never overwrite source."""
    target = ensure_allowed_output_path(path)
    with open(target, "x", encoding="utf-8") as handle:
        json.dump(json_safe(data), handle, indent=2)
        handle.write("\n")


def write_outputs(project, report):
    layout_path = project["layout_path"]
    report_path = project["report_path"]
    report["layout_file"] = layout_path.name
    report["report_file"] = report_path.name
    report["finished_utc"] = utc_now()
    layout = report.get("layout")
    if not isinstance(layout, dict):
        raise BuildError("layout missing after scene build")
    _write_new_json(layout_path, layout)
    report_copy = copy.deepcopy(report)
    _write_new_json(report_path, report_copy)


def build_parser():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--renderer", required=True, choices=RENDERERS)
    parser.add_argument("--cases", required=True,
                        help="explicit cases JSON file (read-only)")
    parser.add_argument("--texture", required=True,
                        help="explicit ACEScg float EXR texture (read-only)")
    parser.add_argument("--texture-meta", required=True,
                        help="explicit 24-patch grid metadata JSON (read-only)")
    parser.add_argument("--out-dir", required=True,
                        help="new output directory under outputs/ or caller temp")
    parser.add_argument("--tile-width", type=int, default=256)
    parser.add_argument("--tile-height", type=int, default=160)
    parser.add_argument("--tag", default=None)
    parser.add_argument("--plugin-path", default=None,
                        help="optional explicit plugin file if name load fails")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        project = validate_project(args)
    except (BuildError, SpecError, OSError) as exc:
        print("BUILD_ERROR: %s" % exc, file=sys.stderr)
        return 1
    report = {
        "schema": BUILD_REPORT_SCHEMA,
        "renderer": project["renderer"],
        "tag": project["tag"],
        "started_utc": utc_now(),
        "status": "in_progress",
        "script": str(Path(__file__).resolve()),
        "output_dir": str(project["out_dir"]),
        "maya_app_dir_isolated": True,
        "live_scope": "standalone mayapy scene build only; no renderer launched",
    }
    try:
        build_scene_maya(project, report)
        write_outputs(project, report)
        print("BUILD_OK renderer=%s scene=%s layout=%s" % (
            project["renderer"], project["scene_path"], project["layout_path"]))
        return 0
    except Exception as exc:
        report["status"] = "error"
        report["error"] = "%s: %s" % (type(exc).__name__, exc)
        report["traceback"] = traceback.format_exc()
        report["finished_utc"] = utc_now()
        try:
            if not project["report_path"].exists():
                _write_new_json(project["report_path"], report)
        except Exception:
            pass
        print("BUILD_ERROR: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
