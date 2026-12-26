#!/usr/bin/env python
"""Command line entry point for ``python -B -m cc_lab.render``.

Default mode is a zero-write dry-run that works in a clean clone without Maya,
a renderer, or OIIO. ``--build`` explicitly runs the bundled Maya scene builder
through a caller-supplied mayapy binary inside an isolated profile. This
toolkit never launches Render.exe, maya.exe or any GUI/renderer.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import maya_version as maya_version_mod
from . import profile as profile_mod
from .exr_io import write_synthetic_texture
from .specs import (
    DEFAULT_TILE_HEIGHT,
    DEFAULT_TILE_WIDTH,
    SpecError,
    bundled_cases_path,
    bundled_texture_meta_path,
    ensure_allowed_output_path,
    load_bundled_cases,
    load_json_strict,
    make_plan,
    renderer_ids,
    validate_cases,
    validate_texture_meta,
)

BUILDER_SCRIPT = Path(__file__).with_name("maya_build.py")


class CliError(RuntimeError):
    pass


def build_parser():
    parser = argparse.ArgumentParser(
        prog="python -B -m cc_lab.render",
        description=(
            "Portable Maya 2024/2027 CC render experiment planner/builder.\n"
            "Default: safe dry-run (no Maya, renderer, network or file writes)."
        ),
        epilog=(
            "Examples:\n"
            "  python -B -m cc_lab.render\n"
            "  python -B -m cc_lab.render --maya-version 2027 --renderer vray --json\n"
            "  python -B -m cc_lab.render --build --maya-version 2027 --renderer vray "
            "--out-dir outputs/render/vray_2027\n"
            "  python -B -m cc_lab.render.extract --exr <render.exr> "
            "--metadata <out-dir>/layout.json --maya-version 2027 "
            "--output <out-dir>/cells.json\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run", action="store_true",
        help="print the deterministic plan and write nothing (default)")
    mode.add_argument(
        "--build", action="store_true",
        help="explicitly launch mayapy to build scene(s); requires --out-dir; "
             "--mayapy falls back to version-scoped auto-resolution")
    parser.add_argument(
        "--maya-version", choices=maya_version_mod.SUPPORTED_MAYA_VERSIONS,
        default=maya_version_mod.DEFAULT_MAYA_VERSION,
        help="target Maya version (default: 2024; supported: 2024, 2027); "
             "tool and profile paths are resolved for this version only")
    maya_env = parser.add_mutually_exclusive_group()
    maya_env.add_argument(
        "--maya-env", default=None, metavar="PATH",
        help="explicit local Maya.env source copied into the isolated profile "
             "(default: ~/Documents/maya/<maya-version>/Maya.env)")
    maya_env.add_argument(
        "--no-maya-env", action="store_true",
        help="disable copying the local Maya.env into the isolated profile")
    parser.add_argument(
        "--renderer", choices=("all",) + renderer_ids(), default="all",
        help="renderer plan/build target (default: all for dry-run)")
    parser.add_argument(
        "--json", action="store_true",
        help="print machine-readable JSON plan or build result")
    parser.add_argument(
        "--mayapy", default=None,
        help="explicit local mayapy executable override; otherwise auto-resolve "
             "<ProgramFiles>/Autodesk/Maya<version>/bin/mayapy.exe")
    parser.add_argument(
        "--out-dir", default=None,
        help="generated output directory under ignored outputs/ or caller temp")
    parser.add_argument(
        "--cases", default=None,
        help="optional custom cases JSON for a single renderer (read-only)")
    parser.add_argument(
        "--texture-meta", default=None, metavar="PATH",
        help="optional custom synthetic patch-grid texture metadata JSON "
             "(read-only; declared patch_count allows non-24 grids; default: "
             "data/render/synthetic_cc24.json)")
    parser.add_argument(
        "--plugin-path", default=None,
        help="optional explicit renderer plugin file if load by name fails")
    parser.add_argument(
        "--render-exe", default=None,
        help="explicit Render.exe override; otherwise auto-resolve the requested "
             "Maya version's bin/Render.exe")
    parser.add_argument(
        "--oiio", default=None,
        help="explicit oiiotool override; otherwise auto-resolve Arnold "
             "maya<version>/bin/oiiotool.exe for --maya-version")
    parser.add_argument(
        "--tile-width", type=int, default=DEFAULT_TILE_WIDTH)
    parser.add_argument(
        "--tile-height", type=int, default=DEFAULT_TILE_HEIGHT)
    parser.add_argument(
        "--timeout", type=float, default=600.0,
        help="mayapy build timeout in seconds (default: 600)")
    return parser


def _json_dump(doc):
    return json.dumps(doc, indent=2, allow_nan=False)


def _print_plan_human(plan):
    print("Maya CC render toolkit - DRY RUN (default)")
    print("No Maya, renderer, OIIO, network or installation is used here; "
          "nothing is written.")
    print("Live testing scope: offline planning/tests only; real rendering is "
          "performed by the user.")
    print("Maya target version: %s" % plan["maya_version"])
    print("Goal: matched S=.7 L2 plain probes on %d native CC nodes vs controls "
          "(bypass: no CC; neutral: identity CC)." % len(plan["renderers"]))
    for entry in plan["renderers"]:
        node = entry["node"]
        layout = entry["layout"]
        res = layout["resolution"]
        print("")
        print("Renderer: %s" % entry["renderer"])
        print("  native CC: %s (%s -> %s); material: %s (%s -> %s)" % (
            node["cc"], node["cc_input"], node["cc_output"],
            node["material"], node["material_input"], node["material_output"]))
        print("  mode switches (written first): %s" % (
            ", ".join(node["mode_priority"]) or "(none)"))
        print("  matched probe: %s" % entry["matched_semantics"])
        for case in entry["cases"]:
            attrs = case["attrs"]
            attr_text = ("(no CC node; bypass=true)" if case["bypass"]
                         else json.dumps(attrs, separators=(", ", ": ")))
            print("  case %-16s %-7s %s" % (
                case["id"], case["role"], attr_text))
        print("  grid: %d cases, %dx%d tiles of %dx%d, atlas %dx%d, 24 patches"
              % (len(entry["cases"]), res["grid_cols"], res["grid_rows"],
                 res["tile_width"], res["tile_height"],
                 res["width"], res["height"]))
        commands = entry["commands"]
        print("  build:   %s" % " ".join(commands["build"]))
        print("  render:  %s" % " ".join(commands["render_batch"]))
        print("  extract: %s" % " ".join(commands["extract"]))
    print("")
    for line in plan["instructions"]:
        print("- %s" % line)


def _resolve_cases_override(args):
    if not args.cases:
        return None
    path = Path(args.cases).resolve()
    if not path.is_file():
        raise CliError("custom cases file missing: %s" % path)
    return load_json_strict(path)


def run_dry_run(args):
    if getattr(args, "maya_env", None) or getattr(args, "no_maya_env", False):
        raise CliError("--maya-env and --no-maya-env are only valid with --build")
    if getattr(args, "texture_meta", None):
        raise CliError("--texture-meta is only valid with --build")
    if args.renderer == "all" and not renderer_ids():
        raise CliError(
            "no render-capable renderers are configured; cannot plan renderer "
            "'all' (predict-only entries remain available through cc_lab.models)")
    cases_override = _resolve_cases_override(args)
    if cases_override is not None and args.renderer == "all":
        raise CliError("--cases requires a single renderer choice")
    out_label = args.out_dir.replace("\\", "/") if args.out_dir else None
    plan = make_plan(
        renderer=args.renderer,
        out_dir=out_label,
        cases_override=cases_override,
        mayapy=args.mayapy,
        render_exe=args.render_exe,
        oiiotool=args.oiio,
        tile_width=args.tile_width,
        tile_height=args.tile_height,
        maya_version=args.maya_version,
    )
    if args.json:
        print(_json_dump(plan))
    else:
        _print_plan_human(plan)
    return 0


def _resolve_build_version(args):
    value = getattr(args, "maya_version", maya_version_mod.DEFAULT_MAYA_VERSION)
    try:
        return maya_version_mod.parse_maya_version(value)
    except maya_version_mod.MayaVersionError as exc:
        raise CliError(str(exc)) from exc


def _preflight_build(args, selected):
    target_version = _resolve_build_version(args)
    if args.mayapy is not None:
        mayapy = Path(args.mayapy).expanduser().resolve()
        mayapy_source = "explicit"
        if not mayapy.is_file():
            raise CliError("mayapy executable not found: %s" % mayapy)
    else:
        try:
            resolved_mayapy = maya_version_mod.resolve_maya_tool(
                "mayapy", target_version)
        except maya_version_mod.MayaVersionError as exc:
            raise CliError(str(exc)) from exc
        if not resolved_mayapy["exists"]:
            raise CliError(
                "mayapy executable for Maya %s not found: %s; pass --mayapy "
                "<path> or install Maya %s (no cross-version fallback)" % (
                    target_version, resolved_mayapy["expected"], target_version))
        mayapy = Path(resolved_mayapy["path"]).resolve()
        mayapy_source = "auto"
    if not args.out_dir:
        raise CliError("--build requires --out-dir (outputs/... or caller temp)")
    if args.tile_width < 1 or args.tile_height < 1:
        raise CliError("tile dimensions must be positive")
    if args.timeout <= 0:
        raise CliError("--timeout must be positive")
    if args.cases and len(selected) != 1:
        raise CliError("--cases requires a single renderer choice")
    plugin_path = None
    if args.plugin_path:
        plugin_path = Path(args.plugin_path).resolve()
        if not plugin_path.is_file():
            raise CliError("explicit plugin path missing: %s" % plugin_path)
    out_root = ensure_allowed_output_path(args.out_dir)
    if out_root.exists() and not out_root.is_dir():
        raise CliError("--out-dir is not a directory: %s" % out_root)
    if getattr(args, "no_maya_env", False):
        profile_mode, profile_source = "disabled", None
    elif getattr(args, "maya_env", None):
        profile_mode, profile_source = "explicit", args.maya_env
    else:
        profile_mode, profile_source = "default", None
    cases_override = None
    if args.cases:
        cases_path = Path(args.cases).resolve()
        if not cases_path.is_file():
            raise CliError("custom cases file missing: %s" % cases_path)
        cases_override = load_json_strict(cases_path)
    if getattr(args, "texture_meta", None):
        meta_path = Path(args.texture_meta).resolve()
        if not meta_path.is_file():
            raise CliError("custom texture metadata file missing: %s" % meta_path)
    else:
        meta_path = bundled_texture_meta_path().resolve()
    meta_doc = load_json_strict(meta_path)
    validate_texture_meta(meta_doc, require_colors=True)
    entries = []
    for renderer in selected:
        run_dir = out_root if len(selected) == 1 else out_root / renderer
        ensure_allowed_output_path(run_dir)
        if run_dir.exists() and not run_dir.is_dir():
            raise CliError("run output is not a directory: %s" % run_dir)
        cases_path = (Path(args.cases).resolve() if args.cases
                      else bundled_cases_path(renderer).resolve())
        if args.cases:
            cases = validate_cases(cases_override, renderer=renderer)
        else:
            cases = load_bundled_cases(renderer)
        targets = {
            "scene": run_dir / "scene.ma",
            "layout": run_dir / "layout.json",
            "report": run_dir / "build_report.json",
            "texture": run_dir / "synthetic_cc24.exr",
            "log": run_dir / "build.log",
        }
        for label, target in targets.items():
            if target.exists():
                raise CliError(
                    "refusing to overwrite existing %s: %s" % (label, target))
        profile_dir = run_dir / profile_mod.PROFILE_DIR_NAME
        tmp_dir = run_dir / profile_mod.TEMP_DIR_NAME
        project_dir = run_dir / profile_mod.PROJECT_DIR_NAME
        try:
            profile_mod.validate_isolated_profile(
                profile_dir, profile_mode, source_path=profile_source,
                maya_version=target_version)
        except profile_mod.ProfileError as exc:
            raise CliError(str(exc)) from exc
        entries.append({
            "renderer": renderer,
            "maya_version": target_version,
            "run_dir": run_dir,
            "cases_path": cases_path,
            "cases": cases,
            "meta_path": meta_path,
            "meta_doc": meta_doc,
            "targets": targets,
            "plugin_path": plugin_path,
            "profile_dir": profile_dir,
            "tmp_dir": tmp_dir,
            "project_dir": project_dir,
            "profile_mode": profile_mode,
            "profile_source": profile_source,
        })
    tools = {
        "mayapy": {
            "path": str(mayapy),
            "display": str(mayapy),
            "source": mayapy_source,
            "exists": True,
            "maya_version": target_version,
        },
        "render_exe": maya_version_mod.resolve_maya_tool(
            "render_exe", target_version, explicit=args.render_exe),
        "oiiotool": maya_version_mod.resolve_maya_tool(
            "oiio", target_version, explicit=args.oiio),
    }
    return {
        "maya_version": target_version,
        "mayapy": mayapy,
        "mayapy_source": mayapy_source,
        "tools": tools,
        "out_root": out_root,
        "entries": entries,
    }


def _tail(path, limit=2400):
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[-limit:]


def _commands_for_run(run_dir, renderer, mayapy, args, camera_shape,
                      maya_version, render_exe_display, oiiotool_display):
    run_posix = run_dir.as_posix()
    build_command = [
        "python", "-B", "-m", "cc_lab.render",
        "--renderer", renderer, "--build",
        "--maya-version", maya_version,
    ]
    if getattr(args, "no_maya_env", False):
        build_command.append("--no-maya-env")
    elif getattr(args, "maya_env", None):
        build_command.extend(["--maya-env", str(args.maya_env)])
    build_command.extend([
        "--mayapy", str(mayapy),
        "--out-dir", run_posix,
    ])
    return {
        "build": build_command,
        "render_batch": [
            render_exe_display, "-r", renderer, "-cam", camera_shape,
            "-s", "1", "-e", "1",
            "-im", "%s/render/%s_raw" % (run_posix, renderer),
            "%s/scene.ma" % run_posix,
        ],
        "extract": [
            "python", "-B", "-m", "cc_lab.render.extract",
            "--exr", "<rendered.exr>",
            "--metadata", "%s/layout.json" % run_posix,
            "--maya-version", maya_version,
            "--oiio", oiiotool_display,
            "--output", "%s/cells.json" % run_posix,
        ],
    }


def run_build(args):
    available = renderer_ids()
    if args.renderer == "all":
        if not available:
            raise CliError(
                "no render-capable renderers are configured; cannot build "
                "renderer 'all' (predict-only entries remain available "
                "through cc_lab.models)")
        selected = list(available)
    else:
        if args.renderer not in available:
            raise CliError("unsupported renderer: %r" % (args.renderer,))
        selected = [args.renderer]
    try:
        preflight = _preflight_build(args, selected)
    except SpecError as exc:
        raise CliError(str(exc)) from exc
    mayapy = preflight["mayapy"]
    target_version = preflight["maya_version"]
    tools = preflight["tools"]
    built = []
    for entry in preflight["entries"]:
        run_dir = entry["run_dir"]
        renderer = entry["renderer"]
        targets = entry["targets"]
        try:
            run_dir.mkdir(parents=True, exist_ok=True)
            profile_dir = entry["profile_dir"]
            tmp_dir = entry["tmp_dir"]
            project_dir = entry["project_dir"]
            try:
                maya_env_info = profile_mod.prepare_isolated_profile(
                    profile_dir, entry["profile_mode"],
                    source_path=entry["profile_source"],
                    maya_version=target_version)
            except profile_mod.ProfileError as exc:
                raise CliError(str(exc)) from exc
            profile_version_dir = profile_dir / target_version
            profile_version_dir.mkdir(parents=True, exist_ok=True)
            tmp_dir.mkdir(parents=True, exist_ok=True)
            project_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "render").mkdir(parents=True, exist_ok=True)
            write_synthetic_texture(targets["texture"], entry["meta_doc"])
            env = profile_mod.isolated_process_env(
                profile_dir, tmp_dir, project_dir)
            command = [
                str(mayapy), "-B", str(BUILDER_SCRIPT.resolve()),
                "--renderer", renderer,
                "--maya-version", target_version,
                "--cases", str(entry["cases_path"]),
                "--texture", str(targets["texture"].resolve()),
                "--texture-meta", str(entry["meta_path"]),
                "--out-dir", str(run_dir.resolve()),
                "--tile-width", str(args.tile_width),
                "--tile-height", str(args.tile_height),
            ]
            if entry["plugin_path"] is not None:
                command.extend(["--plugin-path", str(entry["plugin_path"])])
            timed_out = False
            spawn_error = None
            returncode = None
            with open(targets["log"], "xb") as log_handle:
                log_handle.write(("COMMAND " + json.dumps(command) + "\n").encode("utf-8"))
                try:
                    proc = subprocess.run(
                        command, cwd=str(run_dir), env=env,
                        stdout=log_handle, stderr=subprocess.STDOUT,
                        timeout=float(args.timeout))
                    returncode = proc.returncode
                except subprocess.TimeoutExpired:
                    timed_out = True
                    log_handle.write(b"\n[TIMEOUT]\n")
                except OSError as exc:
                    spawn_error = repr(exc)
                    log_handle.write(("\n[SPAWN_ERROR] %r\n" % (exc,)).encode("utf-8"))
            if timed_out or spawn_error or returncode != 0:
                raise CliError(
                    "mayapy build failed renderer=%s rc=%r timed_out=%s "
                    "spawn=%r log=%s tail=%s" % (
                        renderer, returncode, timed_out, spawn_error,
                        targets["log"], _tail(targets["log"])))
            for label in ("scene", "layout", "report"):
                if not targets[label].is_file():
                    raise CliError(
                        "builder did not create %s: %s" % (label, targets[label]))
            build_report = load_json_strict(targets["report"])
            if build_report.get("status") != "built":
                raise CliError(
                    "build_report status is not built: %r" % (
                        build_report.get("status"),))
            environment_doc = build_report.get("environment")
            raw_actual_version = (
                environment_doc.get("maya_version")
                if isinstance(environment_doc, dict) else None)
            if not isinstance(raw_actual_version, (str, int)) or not str(
                    raw_actual_version).strip():
                raise CliError(
                    "build_report missing actual Maya version in environment")
            try:
                version_info = maya_version_mod.validate_actual_maya_version(
                    raw_actual_version, target_version)
            except maya_version_mod.MayaVersionError as exc:
                raise CliError(
                    "mayapy build version verification failed renderer=%s: %s"
                    % (renderer, exc)) from exc
            report_target = build_report.get("target_maya_version")
            if report_target is not None and str(report_target) != target_version:
                raise CliError(
                    "build_report target Maya version mismatch: expected=%s "
                    "reported=%s" % (target_version, report_target))
            layout_doc = load_json_strict(targets["layout"])
            layout_version = layout_doc.get("maya_version")
            if layout_version is not None and str(layout_version) != target_version:
                raise CliError(
                    "layout Maya version mismatch: expected=%s reported=%s" % (
                        target_version, layout_version))
            camera_shape = (layout_doc.get("camera") or {}).get(
                "shape", "cc_orthoShape")
            commands = _commands_for_run(
                run_dir, renderer, mayapy, args, camera_shape,
                target_version, tools["render_exe"]["display"],
                tools["oiiotool"]["display"])
            render_environment = profile_mod.render_environment(
                profile_dir, tmp_dir, project_dir)
            renderer_settings = build_report.get("renderer_settings")
            if isinstance(renderer_settings, dict):
                adapter_environment = renderer_settings.get(
                    "render_environment")
                if isinstance(adapter_environment, dict):
                    render_environment.update({
                        str(key): str(value)
                        for key, value in adapter_environment.items()
                    })
            built.append({
                "renderer": renderer,
                "maya_version": target_version,
                "actual_maya_version": version_info["actual"],
                "maya_version_verified": True,
                "mayapy_source": preflight["mayapy_source"],
                "out_dir": str(run_dir),
                "scene": str(targets["scene"]),
                "layout": str(targets["layout"]),
                "build_report": str(targets["report"]),
                "synthetic_texture": str(targets["texture"]),
                "build_log": str(targets["log"]),
                "isolated_profile": str(profile_dir),
                "profile_version_dir": str(profile_version_dir.resolve()),
                "maya_env": maya_env_info,
                "render_environment": render_environment,
                "returncode": returncode,
                "commands": commands,
            })
        except CliError:
            raise
        except (SpecError, OSError) as exc:
            raise CliError("build failed renderer=%s: %s" % (renderer, exc)) from exc
    result = {
        "dry_run": False,
        "live_scope": "standalone mayapy scene build only; no renderer launched",
        "isolated_profile": True,
        "maya_version": target_version,
        "runs": built,
        "instructions": [
            "Run the printed render_batch command locally with your Maya %s "
            "Render.exe and explicit paths; this toolkit does not launch it."
            % target_version,
            "Before running render_batch, apply the paths in render_environment "
            "so Maya %s uses the isolated profile and its copied Maya.env in "
            "profile/%s; never log or publish Maya.env contents. RenderMan "
            "additionally supplies local MAYA_RENDER_DESC_PATH/MAYA_PLUG_IN_PATH "
            "entries, and its -im writes the exact EXR file path." % (
                target_version, target_version),
            "For Arnold license authorization failures, use Maya %s official "
            "Render Sequence while keeping abortOnLicenseFail=TRUE and license "
            "checks enabled; never accept watermarked output." % target_version,
            "After rendering, run the printed extract command with the actual "
            "EXR path, --maya-version %s and resolved --oiio executable for "
            "real renderer EXR." % target_version,
        ],
    }
    if args.json:
        print(_json_dump(result))
    else:
        print("BUILD COMPLETE (scene build only; no renderer launched)")
        for item in built:
            print("renderer=%s maya_version=%s actual_maya_version=%s" % (
                item["renderer"], item["maya_version"],
                item["actual_maya_version"]))
            print("  scene:  %s" % item["scene"])
            print("  layout: %s" % item["layout"])
            print("  report: %s" % item["build_report"])
            print("  profile: %s" % item["isolated_profile"])
            print("  maya_env: mode=%s copied=%s" % (
                item["maya_env"]["mode"], item["maya_env"]["copied"]))
            print("  render:  %s" % " ".join(item["commands"]["render_batch"]))
            print("  extract: %s" % " ".join(item["commands"]["extract"]))
        print("")
        for line in result["instructions"]:
            print("- %s" % line)
    return 0


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.build:
            return run_build(args)
        return run_dry_run(args)
    except (CliError, SpecError, OSError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1
    except ValueError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
