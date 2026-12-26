#!/usr/bin/env python
"""Build one portable Maya 2024/2027 CC test-grid scene inside an isolated mayapy.

Run only in a fresh standalone mayapy process started with an explicit binary,
an explicit matching ``--maya-version`` (``2024`` or ``2027``) and an isolated
``MAYA_APP_DIR`` containing the matching ``<version>`` profile subdirectory
inside the caller-supplied output directory, e.g.::

    <Maya2027>/bin/mayapy.exe -B cc_lab/render/maya_build.py
        --renderer vray --maya-version 2027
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

from cc_lab import registry
from cc_lab.render import maya_version as maya_version_mod
from cc_lab.render.adapters.common import (
    BuildError,
    normalize_readback,
    readback_attrs,
    set_optional,
    set_value,
    values_match,
)
from cc_lab.render.specs import (
    BUILD_REPORT_SCHEMA,
    CASE_ID_RE,
    RENDERER_SPECS,
    RENDERERS,
    SpecError,
    build_layout,
    bundled_cases_path,
    ensure_allowed_output_path,
    load_json_strict,
    ordered_attrs,
    renderer_ids,
    validate_cases,
    validate_configured_cases,
    validate_layout,
    validate_texture_meta,
)

FRAME_NAMING_GLOBALS = (
    ("putFrameBeforeExt", True),
    ("useFrameExt", True),
    ("outFormatControl", 0),
)

P2D_ATTRS = (
    "coverage", "translateFrame", "rotateFrame", "mirrorU", "mirrorV",
    "stagger", "wrapU", "wrapV", "repeatUV", "offset", "rotateUV", "noiseUV",
)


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


def _render_spec(renderer):
    current = registry.get_registry()
    if not current.has_capability(renderer, "render"):
        raise BuildError("unsupported renderer: %r" % (renderer,))
    return current.spec(renderer)


def _adapter(renderer):
    try:
        return registry.get_registry().adapter(renderer)
    except registry.RegistryError as exc:
        raise BuildError(str(exc)) from exc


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
    if not registry.get_registry().has_capability(args.renderer, "render"):
        raise BuildError("unsupported renderer: %r" % (args.renderer,))
    _adapter(args.renderer)
    try:
        target_version = maya_version_mod.parse_maya_version(
            getattr(args, "maya_version", maya_version_mod.DEFAULT_MAYA_VERSION))
    except maya_version_mod.MayaVersionError as exc:
        raise BuildError(str(exc)) from exc
    out_dir = ensure_allowed_output_path(args.out_dir)
    app_dir = os.environ.get("MAYA_APP_DIR")
    if not app_dir or not os.path.isdir(app_dir):
        raise BuildError(
            "MAYA_APP_DIR must point to an existing isolated profile directory "
            "created by the caller")
    if not _is_inside(app_dir, out_dir):
        raise BuildError(
            "MAYA_APP_DIR must be inside the caller output directory: %s" % out_dir)
    app_dir_path = Path(app_dir).resolve()
    if (app_dir_path / target_version).is_dir():
        profile_version_dir = app_dir_path / target_version
    elif app_dir_path.name == target_version and app_dir_path.is_dir():
        # Legacy direct version-directory invocation remains accepted.
        profile_version_dir = app_dir_path
    else:
        raise BuildError(
            "MAYA_APP_DIR missing isolated profile version directory for "
            "Maya %s: %s" % (target_version, app_dir_path / target_version))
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
    loaded_cases = load_json_strict(cases_path)
    cases = validate_cases(loaded_cases, renderer=args.renderer)
    try:
        configured_cases_path = bundled_cases_path(args.renderer).resolve()
    except SpecError:
        configured_cases_path = None
    if configured_cases_path is not None and cases_path == configured_cases_path:
        cases = validate_configured_cases(args.renderer, loaded_cases)
    patch_meta = validate_texture_meta(load_json_strict(texture_meta_path))
    layout = build_layout(
        args.renderer, cases, args.tile_width, args.tile_height, patch_meta,
        tag=tag, texture_name=texture_path.name, scene_name=scene_path.name,
        maya_version=target_version)
    validate_layout(layout)
    return {
        "renderer": args.renderer,
        "maya_version": target_version,
        "profile_version_dir": profile_version_dir,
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
    plugin = _render_spec(renderer)["plugin"]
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
    """Compatibility wrapper around the Redshift Maya adapter."""
    return _adapter("redshift").configure_renderer(cmds, mel, None, None)


def configure_vray(cmds, mel, width, height):
    """Compatibility wrapper around the V-Ray Maya adapter."""
    return _adapter("vray").configure_renderer(cmds, mel, width, height)


def disconnect_arnold_imagers(cmds):
    """Compatibility wrapper around the Arnold Maya adapter."""
    return _adapter("arnold").disconnect_imagers(cmds)


def configure_arnold(cmds):
    """Compatibility wrapper around the Arnold Maya adapter."""
    return _adapter("arnold").configure_renderer(cmds, None, None, None)


def create_unlit_material(cmds, renderer, key):
    """Create the configured unlit material via the renderer adapter."""
    return _adapter(renderer).create_material(cmds, key, _render_spec(renderer))


def configure_frame_naming(cmds):
    """Set and verify frame-extension naming shared by configured renderers."""
    written = {}
    for attr, expected in FRAME_NAMING_GLOBALS:
        plug = "defaultRenderGlobals.%s" % attr
        if not cmds.objExists(plug):
            raise BuildError(
                "defaultRenderGlobals missing required frame naming attribute: %s"
                % plug)
        set_optional(cmds, "defaultRenderGlobals", attr, expected)
        actual = normalize_readback(cmds.getAttr(plug))
        if not values_match(expected, actual):
            raise BuildError(
                "defaultRenderGlobals.%s readback mismatch: expected=%r actual=%r"
                % (attr, expected, actual))
        written[attr] = actual
    return written


def create_cc_node(cmds, renderer, key, attrs):
    spec = _render_spec(renderer)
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


def check_runtime_maya_version(cmds, target_version):
    """Verify the running Maya major version at startup before scene writes."""
    try:
        target = maya_version_mod.parse_maya_version(target_version)
    except maya_version_mod.MayaVersionError as exc:
        raise BuildError(str(exc)) from exc
    try:
        actual = cmds.about(version=True)
    except Exception as exc:
        raise BuildError(
            "cannot query running Maya version: %r" % (exc,)) from exc
    try:
        return maya_version_mod.validate_actual_maya_version(actual, target)
    except maya_version_mod.MayaVersionError as exc:
        error = BuildError(str(exc))
        error.actual_maya_version = str(actual)
        error.target_maya_version = target
        raise error from exc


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
        try:
            version_info = check_runtime_maya_version(
                cmds, project["maya_version"])
        except BuildError as exc:
            report["target_maya_version"] = project["maya_version"]
            report["actual_maya_version"] = getattr(
                exc, "actual_maya_version", None)
            report["maya_version_verified"] = False
            raise
        report["target_maya_version"] = version_info["target"]
        report["actual_maya_version"] = version_info["actual"]
        report["maya_version_verified"] = True
        renderer = project["renderer"]
        layout = project["layout"]
        resolution = layout["resolution"]
        tile_w = resolution["tile_width"]
        tile_h = resolution["tile_height"]
        grid_cols = resolution["grid_cols"]
        grid_rows = resolution["grid_rows"]
        atlas_w = resolution["width"]
        atlas_h = resolution["height"]
        spec = _render_spec(renderer)
        adapter = _adapter(renderer)

        plugin_info = load_plugin(cmds, renderer, project["plugin_path"])
        report["plugin"] = plugin_info
        report["environment"] = {
            "maya_version": version_info["actual"],
            "maya_version_target": version_info["target"],
            "maya_version_major": version_info["actual_major"],
            "maya_version_match": True,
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

        report["arnold_imagers"] = None
        prepare = getattr(adapter, "prepare_scene", None)
        if callable(prepare):
            prepare(cmds, mel, report)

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
            mat, mat_input, mat_output, mat_readback = adapter.create_material(
                cmds, key, spec)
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
        renderer_settings = adapter.configure_renderer(
            cmds, mel, atlas_w, atlas_h)
        report["renderer_settings"] = renderer_settings
        report["frame_naming"] = configure_frame_naming(cmds)
        guard = getattr(adapter, "license_guard", None)
        if callable(guard):
            abort_on_license_fail = guard(renderer_settings)
        else:
            abort_on_license_fail = renderer_settings.get(
                "settings_readback", {}).get("abortOnLicenseFail")
        license_report_hook = getattr(adapter, "license_report", None)
        adapter_license_report = None
        if callable(license_report_hook):
            adapter_license_report = license_report_hook(renderer_settings)
        if isinstance(adapter_license_report, dict):
            report["license_guard"] = copy.deepcopy(adapter_license_report)
            report["license_guard"]["guard_passed"] = bool(
                abort_on_license_fail)
            report["license_guard"].setdefault(
                "note", "license guard verified by renderer adapter")
        else:
            report["license_guard"] = {
                "abortOnLicenseFail": abort_on_license_fail,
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
            "channels": project["patch_meta"].get("channels", "RGB"),
            "patch_grid": layout["patch_grid"],
        }
        if "alphas" in project["patch_meta"]:
            report["texture"]["alpha_values"] = list(
                project["patch_meta"]["alphas"])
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
    parser.add_argument("--renderer", required=True, choices=renderer_ids())
    parser.add_argument(
        "--maya-version", choices=maya_version_mod.SUPPORTED_MAYA_VERSIONS,
        default=maya_version_mod.DEFAULT_MAYA_VERSION,
        help="target Maya version (default: 2024); runtime Maya must match")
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
    except (BuildError, SpecError, OSError,
            maya_version_mod.MayaVersionError) as exc:
        print("BUILD_ERROR: %s" % exc, file=sys.stderr)
        return 1
    report = {
        "schema": BUILD_REPORT_SCHEMA,
        "renderer": project["renderer"],
        "target_maya_version": project["maya_version"],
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
