#!/usr/bin/env python
"""Explicit local Maya 2027 runner for the all-direction CC render study.

This launches Maya 2027 ``mayapy`` scene builds, ``Render.exe`` and OIIO
extraction into fresh directories under ``outputs/`` or a caller temporary
directory.  It is intentionally not part of the offline unit test suite and
never writes ``data/``.  Does not implement retry logic; failures are recorded
in ``runs_summary.json`` and can be retried into a new run directory.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from cc_lab.cross_render import (
    CrossRenderError,
    DATASETS,
    RENDERER_IDS,
    run_cross_plan,
)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "Build, render and extract all four renderers over the fixed "
            "all-direction conversion cases on a Maya 2027 installation."))
    parser.add_argument("--out-root", required=True,
                        help="fresh output root under outputs/ or caller temp")
    parser.add_argument("--cases-dir", default="data/render")
    parser.add_argument("--palettes-dir", default="data/render")
    parser.add_argument("--renderer", action="append", choices=RENDERER_IDS,
                        help="restrict to one renderer (repeatable)")
    parser.add_argument("--dataset", action="append", choices=list(DATASETS),
                        help="restrict to one palette dataset (repeatable)")
    parser.add_argument("--mayapy", default=None)
    parser.add_argument("--render-exe", default=None)
    parser.add_argument("--oiio", default=None)
    parser.add_argument("--timeout-build", type=float, default=1800.0)
    parser.add_argument("--timeout-render", type=float, default=1800.0)
    parser.add_argument("--timeout-extract", type=float, default=1800.0)
    args = parser.parse_args(argv)
    try:
        summary = run_cross_plan(
            args.out_root, args.cases_dir, args.palettes_dir,
            renderers=args.renderer, datasets=args.dataset,
            mayapy=args.mayapy, render_exe=args.render_exe,
            oiiotool=args.oiio, timeout_build=args.timeout_build,
            timeout_render=args.timeout_render,
            timeout_extract=args.timeout_extract)
    except (CrossRenderError, OSError, ValueError) as exc:
        print("run_cross_maya2027: error: %s" % exc, file=sys.stderr)
        return 2
    print(json.dumps({
        "out_root": summary["out_root"],
        "maya_version": summary["maya_version"],
        "ok": sum(
            1 for ds in summary["runs"].values()
            for item in ds.values() if item.get("status") == "ok"),
        "failed": summary.get("failure_count", 0),
    }, indent=2))
    return 0 if summary.get("failure_count", 0) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
