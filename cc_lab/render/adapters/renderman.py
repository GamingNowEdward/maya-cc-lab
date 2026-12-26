"""Maya adapter for RenderMan color-correct experiments.

The node type names and ports are supplied by the renderer registry spec; this
module contains only plugin-specific Maya operations.  Importing it never
imports Maya or the RenderMan for Maya Python modules (``rfm2`` is imported
inside functions called during a standalone build).
"""

from __future__ import annotations

import copy
import os
from pathlib import Path

from .common import (
    BuildError,
    normalize_readback,
    readback_attrs,
    set_optional,
    set_value,
    values_match,
)


def _rman_config():
    try:
        import rfm2.config as rfm_config
    except Exception as exc:
        raise BuildError(
            "cannot import rfm2.config after loading RenderMan for Maya: %r"
            % (exc,)) from exc
    return rfm_config


def _rman_nodes():
    try:
        import rfm2.api.nodes as rman_nodes
    except Exception as exc:
        raise BuildError(
            "cannot import rfm2.api.nodes after loading RenderMan for Maya: %r"
            % (exc,)) from exc
    return rman_nodes


def _configure_orthographic_cameras(cmds, cel):
    """Compensate RfM's film-aperture orthographic projection for our layout.

    The generic builder sets Maya's logical ``orthographicWidth`` to the atlas
    world width and leaves film fit at Fill.  RfM translates orthographic
    cameras through the film aperture, which shrinks the screen window for the
    portrait atlas.  Switching to Horizontal fit and scaling the Maya
    orthographic width by ``horizontalFilmAperture / 2`` produces a RenderMan
    screen window equal to the configured atlas world extent.  This is a
    camera calibration only; no CC/helper shading nodes are added.
    """
    cameras = []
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
            "horizontalFilmAperture": normalize_readback(
                cmds.getAttr("%s.horizontalFilmAperture" % cam)),
            "verticalFilmAperture": normalize_readback(
                cmds.getAttr("%s.verticalFilmAperture" % cam)),
        }
        if not is_renderable:
            cameras.append(record)
            continue
        desired_width = float(record["orthographicWidth_logical"])
        aperture = float(record["horizontalFilmAperture"])
        if desired_width <= 0.0 or aperture <= 0.0:
            raise BuildError(
                "camera %s has invalid orthographicWidth/film aperture: %r"
                % (cam, record))
        corrected_width = desired_width * aperture / 2.0
        cmds.setAttr("%s.filmFit" % cam, 1)
        cmds.setAttr("%s.orthographicWidth" % cam, corrected_width)
        actual_fit = normalize_readback(cmds.getAttr("%s.filmFit" % cam))
        actual_width = normalize_readback(
            cmds.getAttr("%s.orthographicWidth" % cam))
        if not values_match(1, actual_fit) or not values_match(
                corrected_width, actual_width):
            raise BuildError(
                "camera %s orthographic adjustment readback mismatch: "
                "expected fit=1 width=%r actual fit=%r width=%r" % (
                    cam, corrected_width, actual_fit, actual_width))
        record.update({
            "filmFit_after": actual_fit,
            "orthographicWidth_applied": actual_width,
            "render_man_screenwindow_width": desired_width,
        })
        cameras.append(record)
    return cameras


def _plugin_environment(cfg):
    root = Path(str(cfg.root_dir)).resolve()
    renderxml = Path(str(cfg.renderxml_dir)).resolve()
    plugin_dirs = [
        str(root / "plug-ins"),
        str(root / "scripts" / "rfm2"),
    ]
    return {
        "MAYA_RENDER_DESC_PATH": str(renderxml),
        "MAYA_PLUG_IN_PATH": os.pathsep.join(plugin_dirs),
    }


def _license_status():
    rfm_config = _rman_config()
    try:
        license_info = rfm_config.cfg().license
    except Exception as exc:
        raise BuildError(
            "cannot query RenderMan license status from RfM: %r" % (exc,)) from exc
    valid = bool(getattr(license_info, "is_valid_license", False))
    ncr = bool(getattr(license_info, "is_ncr_license", False))
    floating = bool(getattr(license_info, "is_floating", False))
    can_connect = bool(getattr(license_info, "can_connect", False))
    if ncr:
        license_type = "non-commercial"
    elif valid and floating:
        license_type = "floating"
    elif valid:
        license_type = "node-locked"
    else:
        license_type = "none"
    return {
        "license_valid": valid,
        "license_type": license_type,
        "is_ncr_license": ncr,
        "is_floating_license": floating,
        "can_connect": can_connect,
        "rman_version": str(getattr(license_info, "rman_version", "") or ""),
        "abortOnLicenseFail": None,
        "native_abortOnLicenseFail": False,
        "note": (
            "RenderMan for Maya validates its own license and exposes no "
            "abortOnLicenseFail node attribute; license status is read from RfM "
            "and a real render log/output is still required"
        ),
    }


def _set_required(cmds, node, attr, value, written, missing):
    if set_optional(cmds, node, attr, value):
        written["%s.%s" % (node, attr)] = value
        return True
    missing.append("%s.%s" % (node, attr))
    return False


def configure_renderer(cmds, mel, width=None, height=None):
    cmds.setAttr("defaultRenderGlobals.currentRenderer", "renderman",
                 type="string")
    cmds.setAttr("defaultRenderGlobals.imageFormat", 40)
    cmds.setAttr("defaultRenderGlobals.imfPluginKey", "exr", type="string")
    set_optional(cmds, "defaultRenderGlobals", "imfkey", "exr")
    set_optional(cmds, "defaultRenderGlobals", "colorProfileEnabled", False)

    rman_nodes = _rman_nodes()
    try:
        globals_node = rman_nodes.rman_globals(create=True)
    except Exception as exc:
        raise BuildError(
            "cannot create RenderMan globals node: %r" % (exc,)) from exc
    globals_name = globals_node or "rmanGlobals"

    try:
        prefix = normalize_readback(
            cmds.getAttr("defaultRenderGlobals.imageFilePrefix"))
    except Exception as exc:
        raise BuildError(
            "cannot read defaultRenderGlobals.imageFilePrefix: %r"
            % (exc,)) from exc
    if not isinstance(prefix, str) or not prefix.strip():
        raise BuildError(
            "defaultRenderGlobals.imageFilePrefix must be a non-empty string "
            "for RenderMan image output configuration")
    prefix_posix = prefix.replace("\\", "/")
    parent, _, base = prefix_posix.rpartition("/")
    if not base or "/" in base or "\\" in base:
        raise BuildError(
            "cannot derive RenderMan output directory/filename from "
            "imageFilePrefix: %r" % prefix)
    image_output_dir = parent or "."
    image_file_format = base + ".<f4>.<ext>"

    written = {}
    missing = []
    globals_settings = {
        "renderVariant": "ris",
        "hider_maxSamples": 1,
        "hider_minSamples": 1,
        "ri_pixelVariance": 0.0,
        "ri_hider_adaptAll": False,
        "enableImagePlaneFilter": False,
        "enableStylizedLooks": False,
        "ocioConfig": 0,
        "imageOutputDir": image_output_dir,
        "imageFileFormat": image_file_format,
    }
    for attr, value in globals_settings.items():
        _set_required(cmds, globals_name, attr, value, written, missing)
    required_globals = {
        "renderVariant", "hider_maxSamples", "hider_minSamples",
        "ri_pixelVariance", "imageOutputDir", "imageFileFormat",
    }
    missing_required = [
        plug for plug in missing
        if plug.rsplit(".", 1)[-1] in required_globals
    ]
    if missing_required:
        raise BuildError(
            "rmanGlobals missing required settings: %r" % missing_required)

    default_display = "rmanDefaultDisplay"
    if not cmds.objExists(default_display):
        raise BuildError("missing %s after RenderMan globals creation"
                         % default_display)
    driver_plug = cmds.connectionInfo(
        "%s.displayType" % default_display, sourceFromDestination=True)
    if not driver_plug or "." not in driver_plug:
        raise BuildError(
            "%s.displayType has no connected display driver" % default_display)
    driver_node = driver_plug.split(".", 1)[0]
    driver_type = cmds.nodeType(driver_node)
    driver_settings = {
        "exrpixeltype": "float",
        "compression": "zip",
        "autocrop": "false",
        "asrgba": True,
        "storage": "scanline",
    }
    for attr, value in driver_settings.items():
        _set_required(cmds, driver_node, attr, value, written, missing)
    required_driver = {"exrpixeltype", "compression", "autocrop", "asrgba"}
    missing_driver = [
        plug for plug in missing
        if plug.rsplit(".", 1)[-1] in required_driver
    ]
    if missing_driver:
        raise BuildError(
            "RenderMan display driver %s missing required settings: %r"
            % (driver_type, missing_driver))

    globals_readback = readback_attrs(
        cmds, globals_name, sorted(globals_settings))
    driver_readback = readback_attrs(
        cmds, driver_node, sorted(driver_settings))
    settings_readback = {}
    settings_readback.update({
        "rmanGlobals.%s" % key: value
        for key, value in globals_readback.items()
    })
    settings_readback.update({
        "%s.%s" % (driver_type, key): value
        for key, value in driver_readback.items()
    })

    for attr, expected in globals_settings.items():
        actual = globals_readback.get(attr)
        if not values_match(expected, actual):
            raise BuildError(
                "rmanGlobals.%s readback mismatch: expected=%r actual=%r"
                % (attr, expected, actual))
    for attr, expected in driver_settings.items():
        actual = driver_readback.get(attr)
        if not values_match(expected, actual):
            raise BuildError(
                "RenderMan display driver %s readback mismatch: "
                "expected=%r actual=%r" % (attr, expected, actual))

    cameras = _configure_orthographic_cameras(cmds, mel)
    cfg = _rman_config().cfg()
    plugin_environment = _plugin_environment(cfg)
    license_guard = _license_status()
    if not license_guard["license_valid"]:
        raise BuildError(
            "RenderMan license is not valid according to RfM: %r"
            % (license_guard,))
    if license_guard["is_floating_license"] and not license_guard["can_connect"]:
        raise BuildError(
            "RenderMan floating license server is unreachable: %r"
            % (license_guard,))

    return {
        "written_settings": written,
        "missing_optional_settings": missing,
        "settings_readback": settings_readback,
        "globals_node": globals_name,
        "display_node": default_display,
        "display_driver": {
            "node": driver_node,
            "type": driver_type,
            "readback": driver_readback,
        },
        "image_output": {
            "directory": image_output_dir,
            "format": image_file_format,
            "expected_pattern": "%s/<frame>.<ext>" % image_output_dir,
        },
        "camera_adjustment": cameras,
        "render_environment": plugin_environment,
        "license_guard": license_guard,
        "default_render_globals": readback_attrs(
            cmds, "defaultRenderGlobals",
            ["currentRenderer", "imageFormat", "imfPluginKey", "imfkey",
             "colorProfileEnabled", "imageFilePrefix"]),
    }


def license_guard(settings_report):
    return bool(settings_report.get("license_guard", {}).get(
        "license_valid"))


def license_report(settings_report):
    return copy.deepcopy(settings_report.get("license_guard"))


def create_material(cmds, key, spec):
    node_type = spec["material_node"]
    mat = cmds.shadingNode(
        node_type, asShader=True, name="cc_%s_constant" % key)
    params = {"presence": 1.0}
    for attr, value in params.items():
        plug = "%s.%s" % (mat, attr)
        if not cmds.objExists(plug):
            raise BuildError("%s missing %s" % (node_type, attr))
        set_value(cmds, plug, value)
    material_input = spec["material_input"]
    material_output = spec["material_output"]
    for plug in (mat + "." + material_input, mat + "." + material_output):
        if not cmds.objExists(plug):
            raise BuildError("%s missing port plug: %s" % (node_type, plug))
    readback = readback_attrs(cmds, mat, [material_input, material_output,
                                          "presence"])
    if not values_match(1.0, readback.get("presence")):
        raise BuildError(
            "%s presence readback mismatch: %r"
            % (node_type, readback.get("presence")))
    return mat, material_input, material_output, readback
