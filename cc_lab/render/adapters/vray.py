"""Maya adapter for V-Ray ``VRayColorCorrection`` experiments."""

from __future__ import annotations

from .common import (
    BuildError,
    readback_attrs,
    set_optional,
    set_value,
    values_match,
)


def configure_renderer(cmds, mel, width, height):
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


def license_guard(settings_report):
    return settings_report.get("settings_readback", {}).get(
        "abortOnLicenseFail")


def create_material(cmds, key, spec):
    node_type = spec["material_node"]
    mat = cmds.shadingNode(node_type, asShader=True, name="cc_%s_lightmtl" % key)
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
            raise BuildError("%s missing %s" % (node_type, attr))
        set_value(cmds, plug, value)
    readback = readback_attrs(cmds, mat, sorted(params))
    for attr, value in params.items():
        if not values_match(value, readback.get(attr)):
            raise BuildError(
                "%s %s readback mismatch: requested=%r actual=%r"
                % (node_type, attr, value, readback.get(attr)))
    material_input = spec["material_input"]
    material_output = spec["material_output"]
    for plug in (mat + "." + material_input, mat + "." + material_output):
        if not cmds.objExists(plug):
            raise BuildError("%s missing port plug: %s" % (node_type, plug))
    return mat, material_input, material_output, readback
