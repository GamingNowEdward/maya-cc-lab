"""Maya adapter for Arnold ``aiColorCorrect`` experiments."""

from __future__ import annotations

from .common import (
    BuildError,
    calibrate_orthographic_cameras,
    normalize_readback,
    readback_attrs,
    set_optional,
    values_match,
)


def disconnect_imagers(cmds):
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


def prepare_scene(cmds, mel, report):
    try:
        import mtoa.core
    except Exception as exc:
        raise BuildError(
            "cannot import mtoa.core for Arnold options: %r" % (exc,)) from exc
    try:
        mtoa.core.createOptions()
    except Exception as exc:
        raise BuildError("mtoa.core.createOptions failed: %r" % (exc,)) from exc
    report["arnold_imagers"] = disconnect_imagers(cmds)


def configure_renderer(cmds, mel, width=None, height=None):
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
    cameras = calibrate_orthographic_cameras(cmds, "film_fit_horizontal")
    return {
        "written_settings": written,
        "camera_adjustment": cameras,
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


def license_guard(settings_report):
    return settings_report.get("license_guard", {}).get("abortOnLicenseFail")


def create_material(cmds, key, spec):
    node_type = spec["material_node"]
    mat = cmds.shadingNode(node_type, asShader=True, name="cc_%s_flat" % key)
    material_input = spec["material_input"]
    material_output = spec["material_output"]
    for plug in (mat + "." + material_input, mat + "." + material_output):
        if not cmds.objExists(plug):
            raise BuildError("%s missing expected plug: %s" % (node_type, plug))
    readback = readback_attrs(cmds, mat, [material_input, material_output])
    return mat, material_input, material_output, readback
