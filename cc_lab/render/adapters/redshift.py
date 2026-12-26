"""Maya adapter for Redshift ``RedshiftColorCorrection`` experiments."""

from __future__ import annotations

from .common import (
    BuildError,
    calibrate_orthographic_cameras,
    normalize_readback,
    readback_attrs,
    set_optional,
    set_value,
    values_match,
)


def configure_renderer(cmds, mel, width=None, height=None):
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
    cameras = calibrate_orthographic_cameras(
        cmds, "width_as_height", width, height)
    return {
        "written_settings": written,
        "camera_adjustment": cameras,
        "missing_optional_settings": missing,
        "settings_readback": settings_readback,
        "default_render_globals": readback_attrs(
            cmds, "defaultRenderGlobals",
            ["currentRenderer", "imageFormat", "imfPluginKey", "imfkey",
             "colorProfileEnabled"]),
    }


def license_guard(settings_report):
    return settings_report.get("settings_readback", {}).get(
        "abortOnLicenseFail")


def create_material(cmds, key, spec):
    node_type = spec["material_node"]
    mat = cmds.shadingNode(
        node_type, asShader=True, name="cc_%s_unlit" % key)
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
            raise BuildError("%s missing %s" % (node_type, attr))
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
                "%s %s readback mismatch: requested=%r actual=%r"
                % (node_type, attr, value, readback.get(attr)))
    readback["optional_written"] = written_optional
    material_input = spec["material_input"]
    material_output = spec["material_output"]
    for plug in (mat + "." + material_input, mat + "." + material_output):
        if not cmds.objExists(plug):
            raise BuildError("%s missing port plug: %s" % (node_type, plug))
    return mat, material_input, material_output, readback
