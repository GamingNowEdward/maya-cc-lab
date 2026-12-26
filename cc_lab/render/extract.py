#!/usr/bin/env python
"""Extract 24-patch default or declared patch-count float64 statistics from a CC test atlas EXR.

Metadata is the explicit layout.json written by :mod:`cc_lab.render.maya_build`.
Use ``--oiio`` for real renderer EXR files (compressed, 4-channel, etc.).
Without ``--oiio`` only uncompressed 32-bit float RGB EXR is read directly,
which keeps offline tests and the synthetic EXR route dependency-free.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from array import array
from pathlib import Path

from . import maya_version as maya_version_mod
from .exr_io import ExrError, read_rgb_exr
from .specs import (
    CELLS_SCHEMA,
    SpecError,
    colorchecker_crop,
    ensure_allowed_output_path,
    load_json_strict,
    validate_layout,
)

MAX_OIIO_PFM_PAYLOAD = 64 * 1024 * 1024 - 1


class ExtractError(RuntimeError):
    """Invalid EXR, metadata, or extraction failure."""


def _run_oiio(command, timeout):
    try:
        return subprocess.run(
            command, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise ExtractError("OIIO executable not found: %s" % command[0]) from exc
    except subprocess.TimeoutExpired as exc:
        raise ExtractError("OIIO timed out: %s" % command[0]) from exc
    except OSError as exc:
        raise ExtractError("cannot run OIIO %s: %s" % (command[0], exc)) from exc


def _read_pfm_rgb(path, expected_w, expected_h):
    try:
        with open(path, "rb") as handle:
            magic = handle.readline().strip()
            dims = handle.readline().split()
            scale_line = handle.readline().strip()
            if magic != b"PF" or len(dims) != 2 or not scale_line:
                raise ExtractError("invalid 3-channel float PFM header")
            width, height = int(dims[0]), int(dims[1])
            scale = float(scale_line)
            payload = handle.read()
    except ExtractError:
        raise
    except Exception as exc:
        raise ExtractError("cannot read PFM: %s" % exc) from exc
    if width != expected_w or height != expected_h:
        raise ExtractError(
            "PFM resolution %dx%d != expected %dx%d" % (
                width, height, expected_w, expected_h))
    if scale == 0.0 or not math.isfinite(scale):
        raise ExtractError("invalid PFM scale")
    expected_bytes = width * height * 3 * 4
    if len(payload) != expected_bytes:
        raise ExtractError(
            "PFM payload size %d != expected %d" % (len(payload), expected_bytes))
    values = array("f")
    values.frombytes(payload)
    data_is_little = scale < 0.0
    native_is_little = sys.byteorder == "little"
    if data_is_little != native_is_little:
        values.byteswap()
    if scale < 0.0:
        row_len = width * 3
        ordered = array("f")
        for y in range(height - 1, -1, -1):
            ordered.extend(values[y * row_len:(y + 1) * row_len])
        values = ordered
    return width, height, values


def load_exr_oiio(oiio, exr_path, expected_w, expected_h):
    """Read EXR as RGB float via explicit OIIO executable, guarding PFM limits."""
    oiio = os.path.abspath(oiio)
    exr_path = os.path.abspath(exr_path)
    if not os.path.isfile(oiio):
        raise ExtractError("OIIO executable not found: %s" % oiio)
    if not os.path.isfile(exr_path):
        raise ExtractError("EXR file not found: %s" % exr_path)
    info = _run_oiio([oiio, "--info", "-v", exr_path], timeout=120)
    info_text = (info.stdout or "") + "\n" + (info.stderr or "")
    if info.returncode != 0:
        raise ExtractError("OIIO --info failed on %s: %s" % (
            exr_path, info_text.strip()[:800]))
    match = re.search(
        r"(\d+)\s*x\s*(\d+),\s*(\d+)\s+channel,\s+(\w+)\s+(\w+)",
        info_text, re.IGNORECASE)
    if not match:
        raise ExtractError("cannot parse OIIO EXR info header: %s" % info_text[:400])
    width, height = int(match.group(1)), int(match.group(2))
    channels = int(match.group(3))
    storage = match.group(4).lower()
    fmt = match.group(5).lower()
    if width != expected_w or height != expected_h:
        raise ExtractError(
            "EXR resolution %dx%d != expected %dx%d" % (
                width, height, expected_w, expected_h))
    if storage != "float" or fmt != "openexr" or channels not in (3, 4):
        raise ExtractError(
            "EXR must be 32-bit float OpenEXR RGB(A): %s" % match.group(0))
    payload_bytes = width * height * 3 * 4
    if payload_bytes > MAX_OIIO_PFM_PAYLOAD:
        raise ExtractError(
            "EXR too large for single-pass OIIO PFM conversion "
            "(%d payload bytes > %d safety limit); reduce grid/tile size" % (
                payload_bytes, MAX_OIIO_PFM_PAYLOAD))
    with tempfile.TemporaryDirectory(prefix="cc_render_extract_") as tmp_dir:
        pfm_path = os.path.join(tmp_dir, "rgb.pfm")
        proc = _run_oiio(
            [oiio, exr_path, "--ch", "R,G,B", "-d", "float", "-o", pfm_path],
            timeout=300)
        if proc.returncode != 0:
            raise ExtractError("OIIO EXR->PFM failed: %s" % (
                ((proc.stderr or "") + (proc.stdout or "")).strip()[:800]))
        if not os.path.isfile(pfm_path):
            raise ExtractError("OIIO did not create PFM output")
        return _read_pfm_rgb(pfm_path, expected_w, expected_h)


def _load_exr(exr_path, expected_w, expected_h, oiio=None):
    if oiio:
        return load_exr_oiio(oiio, exr_path, expected_w, expected_h)
    try:
        width, height, values = read_rgb_exr(exr_path)
    except (ExrError, OSError) as exc:
        raise ExtractError(
            "cannot read EXR without --oiio (%s); pass --oiio with the path "
            "to a local oiiotool executable for compressed/real EXR files" % exc
        ) from exc
    if width != expected_w or height != expected_h:
        raise ExtractError(
            "EXR resolution %dx%d != expected %dx%d" % (
                width, height, expected_w, expected_h))
    return width, height, values


def _sample_crop(values, width, height, crop):
    x, y, w, h = crop
    if w < 1 or h < 1 or x < 0 or y < 0 or x + w > width or y + h > height:
        raise ExtractError(
            "sample crop outside EXR bounds: crop=%r exr=%dx%d" % (
                list(crop), width, height))
    channels = ([], [], [])
    for py in range(y, y + h):
        base = 3 * (py * width + x)
        for px in range(w):
            index = base + 3 * px
            channels[0].append(float(values[index]))
            channels[1].append(float(values[index + 1]))
            channels[2].append(float(values[index + 2]))
    count = w * h
    means, stds, mins, maxs = [], [], [], []
    for channel in channels:
        if len(channel) != count:
            raise ExtractError("internal pixel count mismatch")
        mean = math.fsum(channel) / count
        variance = math.fsum((value - mean) ** 2 for value in channel) / count
        means.append(mean)
        stds.append(math.sqrt(max(0.0, variance)))
        mins.append(min(channel))
        maxs.append(max(channel))
    return {
        "mean_rgb": means,
        "std_rgb": stds,
        "max_std": max(stds),
        "min_rgb": mins,
        "max_rgb": maxs,
        "finite": True,
        "nan_count": 0,
        "inf_count": 0,
        "pixel_count": int(count),
        "crop": [int(x), int(y), int(w), int(h)],
    }


def resolve_extract_oiio(maya_version=maya_version_mod.DEFAULT_MAYA_VERSION,
                         explicit=None):
    """Select explicit --oiio or auto-resolve the version-scoped Arnold tool.

    Auto-resolution never uses another Maya version's OIIO; when the requested
    version's tool is absent, ``path`` is ``None`` so the dependency-free
    uncompressed EXR reader can still be used.
    """
    try:
        target = maya_version_mod.parse_maya_version(maya_version)
    except maya_version_mod.MayaVersionError as exc:
        raise ExtractError(str(exc)) from exc
    if explicit is not None:
        return {
            "maya_version": target,
            "path": str(explicit),
            "source": "explicit",
            "exists": Path(explicit).expanduser().is_file(),
            "display": str(explicit),
        }
    resolution = maya_version_mod.resolve_maya_tool("oiio", target)
    return {
        "maya_version": target,
        "path": resolution["path"],
        "source": resolution["source"],
        "exists": resolution["exists"],
        "display": resolution["display"],
    }


def resolve_extract_maya_version(layout, requested=None):
    """Resolve the extraction version from layout with explicit-conflict guards.

    When ``requested`` is omitted, the layout's ``maya_version`` is preferred;
    only legacy layouts lacking the field default to 2024.  An explicit
    version that disagrees with a present layout version fails before EXR read
    or any output write so cells can never be mislabeled.
    """
    layout_version = None
    if isinstance(layout, dict) and layout.get("maya_version") is not None:
        try:
            layout_version = maya_version_mod.parse_maya_version(
                layout["maya_version"])
        except maya_version_mod.MayaVersionError as exc:
            raise ExtractError(str(exc)) from exc
    if requested is not None:
        try:
            requested_version = maya_version_mod.parse_maya_version(requested)
        except maya_version_mod.MayaVersionError as exc:
            raise ExtractError(str(exc)) from exc
        if layout_version is not None and requested_version != layout_version:
            raise ExtractError(
                "explicit Maya version %s conflicts with layout.maya_version %s; "
                "refusing to mislabel extraction" % (
                    requested_version, layout_version))
        return requested_version
    if layout_version is not None:
        return layout_version
    return maya_version_mod.DEFAULT_MAYA_VERSION


def extract_patches(exr_path, metadata, oiio=None, maya_version=None):
    layout = validate_layout(metadata)
    resolved_version = resolve_extract_maya_version(layout, maya_version)
    width = layout["resolution"]["width"]
    height = layout["resolution"]["height"]
    actual_w, actual_h, values = _load_exr(exr_path, width, height, oiio=oiio)
    if actual_w != width or actual_h != height or len(values) != width * height * 3:
        raise ExtractError("EXR RGB payload shape does not match metadata")
    nan_count = 0
    inf_count = 0
    for value in values:
        if math.isnan(value):
            nan_count += 1
        elif math.isinf(value):
            inf_count += 1
    if nan_count or inf_count:
        raise ExtractError(
            "non-finite pixels in rendered EXR: nan=%d inf=%d" % (
                nan_count, inf_count))

    grid = layout["patch_grid"]
    cols, rows = grid["cols"], grid["rows"]
    center_fraction = grid["center_fraction"]
    patch_count = cols * rows
    if grid.get("patch_count") != patch_count:
        raise ExtractError("metadata patch_count must equal cols*rows (%d)" % patch_count)
    patch_ids = ["patch_r%d_c%d" % (row, col)
                 for row in range(rows) for col in range(cols)]
    results = {}
    cells = []
    max_std = 0.0
    for tile in layout["tiles"]:
        case_id = tile["case_id"]
        case_results = {}
        for row in range(rows):
            for col in range(cols):
                crop = colorchecker_crop(
                    tile["pixel_rect"], row, col, cols, rows, center_fraction)
                stats = _sample_crop(values, width, height, crop)
                sample_id = "patch_r%d_c%d" % (row, col)
                stats.update({
                    "case_id": case_id,
                    "sample_id": sample_id,
                    "row": row,
                    "col": col,
                    "input_rgb": None,
                })
                case_results[sample_id] = stats
                cells.append(stats)
                max_std = max(max_std, stats["max_std"])
        results[case_id] = case_results
    document = {
        "schema": CELLS_SCHEMA,
        "renderer": layout["renderer"],
        "maya_version": resolved_version,
        "exr_shape": [height, width, 3],
        "resolution": [width, height],
        "patch_grid": {
            "cols": cols,
            "rows": rows,
            "center_fraction": center_fraction,
            "patch_count": patch_count,
        },
        "patch_count_per_case": patch_count,
        "case_ids": [tile["case_id"] for tile in layout["tiles"]],
        "patch_ids": patch_ids,
        "all_finite": True,
        "max_std": max_std,
        "results": results,
        "cells": cells,
    }
    return document


def build_parser():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--exr", required=True,
                        help="float EXR atlas rendered from the built scene")
    parser.add_argument("--metadata", required=True,
                        help="explicit layout.json written alongside the scene")
    parser.add_argument(
        "--maya-version", choices=maya_version_mod.SUPPORTED_MAYA_VERSIONS,
        default=None,
        help="explicit target Maya version override; when omitted, follow the "
             "layout's maya_version and default to 2024 only for legacy layouts "
             "without it; an explicit version conflicting with the layout fails")
    parser.add_argument("--oiio", default=None,
                        help="explicit local oiiotool executable override; it does "
                             "not change the resolved version label. When omitted, "
                             "auto-resolve Arnold maya<maya-version>/bin/oiiotool.exe "
                             "for the resolved version and fall back to the "
                             "uncompressed float RGB EXR reader if absent")
    parser.add_argument("--output", default=None,
                        help="optional new JSON file under outputs/ or caller "
                             "temp; default prints JSON to stdout")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        metadata = load_json_strict(args.metadata)
        layout = validate_layout(metadata)
        target_version = resolve_extract_maya_version(
            layout, requested=args.maya_version)
        if not os.path.isfile(args.exr):
            raise ExtractError("EXR file not found: %s" % args.exr)
        oiio_resolution = resolve_extract_oiio(
            target_version, explicit=args.oiio)
        oiio = oiio_resolution["path"]
        cells = extract_patches(
            args.exr, layout, oiio=oiio, maya_version=target_version)
        payload = json.dumps(cells, indent=2, allow_nan=False)
        if args.output:
            target = ensure_allowed_output_path(args.output)
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "x", encoding="utf-8") as handle:
                handle.write(payload + "\n")
            print("EXTRACT_OK cases=%d patches_per_case=%d maya_version=%s "
                  "output=%s" % (
                      len(cells["case_ids"]), cells["patch_count_per_case"],
                      target_version, target))
        else:
            print(payload)
        return 0
    except (SpecError, ExtractError, OSError) as exc:
        print("EXTRACT_ERROR: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
