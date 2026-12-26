"""Explicit Maya 2027 render orchestration for the all-direction CC study.

The functions here launch Maya only when called from the CLI runner with an
explicit output directory.  ``cc_lab.cross_validation`` and normal unit tests
never import or execute Maya.  One 24-case atlas is built and rendered for
each renderer/dataset pair, reusing a single atlas per renderer and palette to
keep disk and render cost low.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from cc_lab.render import maya_version as maya_version_mod
from cc_lab.render.specs import ensure_allowed_output_path, load_json_strict

ROOT = Path(__file__).resolve().parents[1]
MAYA_VERSION = "2027"
RENDERER_IDS = ("arnold", "redshift", "vray", "renderman")
DATASETS = {
    "holdout400": {
        "palette_file": "cc_cross_holdout400_palette.json",
        "tile_width": 400,
        "tile_height": 400,
        "patch_count": 400,
    },
    "negative": {
        "palette_file": "cc_cross_negative_palette.json",
        "tile_width": 160,
        "tile_height": 160,
        "patch_count": 64,
    },
    "hdr": {
        "palette_file": "cc_cross_hdr_palette.json",
        "tile_width": 160,
        "tile_height": 160,
        "patch_count": 64,
    },
}
EXPECTED_CASES = 24
LOG_MARKERS = {
    "watermark": ("watermark",),
    "failed_authorization": ("failed authorization", "authorization failed"),
    "license_checkout_failure": (
        "could not checkout", "could not check out", "license checkout",
    ),
    "aborting_render": ("aborting render",),
}


class CrossRenderError(RuntimeError):
    """Preflight or executed-step failure for a live render run."""


def log_marker_hits(text):
    """Return a marker -> boolean map for renderer log text."""
    lower = (text or "").lower()
    return {
        name: any(token in lower for token in tokens)
        for name, tokens in LOG_MARKERS.items()
    }


def run_directory(out_root, dataset, renderer):
    return Path(out_root) / dataset / renderer


def expected_raw_files(render_dir):
    render_dir = Path(render_dir)
    if not render_dir.is_dir():
        return []
    return [
        path for path in sorted(render_dir.iterdir())
        if path.is_file() and "raw" in path.name.lower()
    ]


def _run_subprocess(command, env, timeout, cwd=None):
    try:
        proc = subprocess.run(
            command, cwd=str(cwd or ROOT), env=env, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return proc.returncode, (proc.stdout or ""), (proc.stderr or "")
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) \
            else (exc.stdout or "")
        err = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) \
            else (exc.stderr or "")
        return 124, out, err + "\n[TIMEOUT after %.1fs]" % timeout
    except OSError as exc:
        return 125, "", "[SPAWN_ERROR] %r" % (exc,)


def _write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text or "", encoding="utf-8", newline="\n")


def _write_json(path, doc):
    _write_text(path, json.dumps(doc, indent=2, ensure_ascii=True) + "\n")


def run_pair(renderer, dataset, out_root, cases_dir, palettes_dir,
             mayapy=None, render_exe=None, oiiotool=None,
             timeout_build=1800, timeout_render=1800, timeout_extract=1800):
    """Build, render and extract one renderer/palette pair into a fresh dir."""
    if renderer not in RENDERER_IDS:
        raise CrossRenderError("unsupported renderer: %r" % (renderer,))
    if dataset not in DATASETS:
        raise CrossRenderError("unsupported dataset: %r" % (dataset,))
    meta = DATASETS[dataset]
    out_root = ensure_allowed_output_path(out_root)
    cases_path = Path(cases_dir) / ("cc_cross_cases_%s.json" % renderer)
    palette_path = Path(palettes_dir) / meta["palette_file"]
    if not cases_path.is_file():
        raise CrossRenderError("cases file not found: %s" % cases_path)
    if not palette_path.is_file():
        raise CrossRenderError("palette file not found: %s" % palette_path)
    run_dir = run_directory(out_root, dataset, renderer)
    if run_dir.exists():
        raise CrossRenderError(
            "refusing to overwrite existing run directory: %s" % run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    tag = "ccx_%s_%s" % (renderer, dataset)
    build_cmd = [
        sys.executable, "-B", "-m", "cc_lab.render", "--build",
        "--maya-version", MAYA_VERSION, "--renderer", renderer,
        "--out-dir", run_dir.as_posix(),
        "--cases", Path(cases_path).as_posix(),
        "--texture-meta", Path(palette_path).as_posix(),
        "--tile-width", str(meta["tile_width"]),
        "--tile-height", str(meta["tile_height"]),
        "--json",
    ]
    if mayapy:
        build_cmd.extend(["--mayapy", str(mayapy)])
    if render_exe:
        build_cmd.extend(["--render-exe", str(render_exe)])
    if oiiotool:
        build_cmd.extend(["--oiio", str(oiiotool)])
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    rc, stdout, stderr = _run_subprocess(
        build_cmd, env, timeout=timeout_build)
    _write_text(run_dir / "build_stdout.json", stdout)
    _write_text(run_dir / "build_stderr.log", stderr)
    if rc != 0:
        raise CrossRenderError(
            "Maya build failed for %s/%s rc=%s: %s" % (
                renderer, dataset, rc, stderr[-1200:]))
    try:
        build_result = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise CrossRenderError(
            "Maya build JSON unreadable for %s/%s: %s" % (
                renderer, dataset, exc)) from exc
    _write_json(run_dir / "build_result.json", build_result)
    runs = build_result.get("runs") or []
    if len(runs) != 1:
        raise CrossRenderError("expected one build run")
    run_info = runs[0]
    if (run_info.get("actual_maya_version") != MAYA_VERSION
            or run_info.get("maya_version_verified") is not True):
        raise CrossRenderError("Maya version verification failed in build result")
    render_cmd = list(run_info["commands"]["render_batch"])
    render_env = os.environ.copy()
    render_env.update(run_info.get("render_environment") or {})
    rc, stdout, stderr = _run_subprocess(
        render_cmd, render_env, timeout=timeout_render)
    render_log = (stdout or "") + "\n" + (stderr or "")
    _write_text(run_dir / "render.log", render_log)
    markers = log_marker_hits(render_log)
    if rc != 0:
        raise CrossRenderError(
            "Render.exe failed for %s/%s rc=%s markers=%r: %s" % (
                renderer, dataset, rc, markers, render_log[-1200:]))
    if any(markers.values()):
        raise CrossRenderError(
            "render log markers not clean for %s/%s: %r" % (
                renderer, dataset, markers))
    raw_files = expected_raw_files(run_dir / "render")
    if len(raw_files) != 1:
        raise CrossRenderError(
            "expected exactly one raw output in %s, found %r" % (
                run_dir / "render", [p.name for p in raw_files]))
    raw = raw_files[0]
    # Resolve OIIO for the target Maya version without cross-version fallback.
    resolved = maya_version_mod.resolve_maya_tools(
        MAYA_VERSION, mayapy=mayapy, render_exe=render_exe, oiiotool=oiiotool)
    oiio_path = resolved["oiio"].get("path")
    extract_cmd = [
        sys.executable, "-B", "-m", "cc_lab.render.extract",
        "--exr", raw.as_posix(),
        "--metadata", (run_dir / "layout.json").as_posix(),
        "--maya-version", MAYA_VERSION,
        "--output", (run_dir / "full_cells.json").as_posix(),
    ]
    if oiio_path:
        extract_cmd.extend(["--oiio", str(oiio_path)])
    rc, stdout, stderr = _run_subprocess(
        extract_cmd, env, timeout=timeout_extract)
    _write_text(run_dir / "extract.log",
                (stdout or "") + "\n" + (stderr or ""))
    if rc != 0 or not (run_dir / "full_cells.json").is_file():
        raise CrossRenderError(
            "EXR extraction failed for %s/%s rc=%s: %s" % (
                renderer, dataset, rc, stderr[-1000:]))
    cells = load_json_strict(run_dir / "full_cells.json")
    if (cells.get("all_finite") is not True
            or cells.get("patch_count_per_case") != meta["patch_count"]
            or len(cells.get("case_ids") or []) != EXPECTED_CASES):
        raise CrossRenderError(
            "extracted cells metadata mismatch for %s/%s" % (
                renderer, dataset))
    return {
        "renderer": renderer,
        "dataset": dataset,
        "status": "ok",
        "run_dir": str(run_dir.resolve()),
        "raw_file": str(raw.resolve()),
        "raw_bytes": raw.stat().st_size,
        "case_ids": cells["case_ids"],
        "patch_count_per_case": cells["patch_count_per_case"],
        "max_std": cells["max_std"],
        "all_finite": cells["all_finite"],
        "render_log_markers": markers,
        "oiio_path": oiio_path,
    }


def run_cross_plan(out_root, cases_dir, palettes_dir, renderers=None,
                   datasets=None, mayapy=None, render_exe=None, oiiotool=None,
                   timeout_build=1800, timeout_render=1800,
                   timeout_extract=1800):
    """Run all selected renderer/dataset pairs; never overwrites a run dir."""
    out_root = ensure_allowed_output_path(out_root)
    renderers = list(renderers or RENDERER_IDS)
    datasets = list(datasets or DATASETS.keys())
    for renderer in renderers:
        if renderer not in RENDERER_IDS:
            raise CrossRenderError("unsupported renderer: %r" % (renderer,))
    for dataset in datasets:
        if dataset not in DATASETS:
            raise CrossRenderError("unsupported dataset: %r" % (dataset,))
    for renderer in renderers:
        for dataset in datasets:
            target = run_directory(out_root, dataset, renderer)
            if target.exists():
                raise CrossRenderError(
                    "refusing to overwrite existing run directory: %s" % target)
    out_root.mkdir(parents=True, exist_ok=True)
    summary = {
        "schema": "maya_cc_cross_render_runs_v1",
        "maya_version": MAYA_VERSION,
        "out_root": str(out_root.resolve()),
        "runs": {},
    }
    failures = 0
    for dataset in datasets:
        summary["runs"][dataset] = {}
        for renderer in renderers:
            print("RUN %s/%s" % (dataset, renderer), flush=True)
            try:
                info = run_pair(
                    renderer, dataset, out_root, cases_dir, palettes_dir,
                    mayapy=mayapy, render_exe=render_exe, oiiotool=oiiotool,
                    timeout_build=timeout_build, timeout_render=timeout_render,
                    timeout_extract=timeout_extract)
            except Exception as exc:
                failures += 1
                info = {
                    "renderer": renderer,
                    "dataset": dataset,
                    "status": "failed",
                    "error": "%s: %s" % (type(exc).__name__, exc),
                    "run_dir": str(run_directory(out_root, dataset, renderer)),
                }
                print("FAILED %s/%s: %s" % (dataset, renderer, info["error"]),
                      flush=True)
            summary["runs"][dataset][renderer] = info
            _write_json(out_root / "runs_summary.json", summary)
            if info["status"] == "ok":
                print("OK %s/%s cases=%d max_std=%s" % (
                    dataset, renderer, len(info["case_ids"]), info["max_std"]),
                    flush=True)
    summary["failure_count"] = failures
    _write_json(out_root / "runs_summary.json", summary)
    return summary


__all__ = [
    "RENDERER_IDS", "DATASETS", "EXPECTED_CASES", "LOG_MARKERS",
    "CrossRenderError", "log_marker_hits", "run_directory",
    "expected_raw_files", "run_pair", "run_cross_plan",
]
