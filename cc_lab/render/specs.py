#!/usr/bin/env python
"""Renderer specifications, case validation, layout and dry-run planning.

This module is pure stdlib and never imports Maya. It is shared by the offline
CLI, the mayapy scene builder, the 24-patch extractor and the unit tests.
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
from pathlib import Path

from cc_lab import registry
from . import maya_version as maya_version_mod

DEFAULT_TILE_WIDTH = 256
DEFAULT_TILE_HEIGHT = 160
MAX_ATLAS_DIM = 8192
MAX_CASES = 256
PATCH_COUNT = 24
MAX_PATCHES = 4096
CASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")

LAYOUT_SCHEMA = "maya_cc_render_layout_v1"
PLAN_SCHEMA = "maya_cc_render_dry_run_plan_v1"
CELLS_SCHEMA = "maya_cc_render_cells_v1"
SYNTHETIC_META_SCHEMA = "synthetic_cc24_v1"
SYNTHETIC_PALETTE_SCHEMA = "synthetic_cc_palette_v1"
BUILD_REPORT_SCHEMA = "maya_cc_render_build_report_v1"

# Runtime-facing defaults populated from the renderer configuration registry.
# Functions below query the registry on each call so local configuration
# overrides (CC_LAB_RENDERERS_CONFIG) are honored by fresh processes.
_DEFAULT_REGISTRY = registry.get_registry()
RENDERERS = _DEFAULT_REGISTRY.render_ids()
RENDERER_SPECS = _DEFAULT_REGISTRY.render_specs()


class SpecError(ValueError):
    """Invalid input, metadata or layout."""


def _registry():
    return registry.get_registry()


def renderer_ids():
    return _registry().render_ids()


def _renderer_spec(renderer):
    current = _registry()
    if not current.has_capability(renderer, "render"):
        raise SpecError("unsupported renderer: %r" % (renderer,))
    return current.spec(renderer)


def load_json_strict(path):
    """Load JSON while rejecting non-finite NaN/Infinity constants."""

    def reject_constant(token):
        raise SpecError("non-finite JSON constant not allowed: %s" % token)

    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle, parse_constant=reject_constant)
    except SpecError:
        raise
    except Exception as exc:
        raise SpecError("cannot load JSON %s: %s" % (path, exc)) from exc


def _require_int(value, where, minimum=0):
    if isinstance(value, bool) or not isinstance(value, int):
        raise SpecError("%s must be an integer" % where)
    if value < minimum:
        raise SpecError("%s must be >= %d" % (where, minimum))
    return value


def _require_number(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SpecError("%s must be a number" % where)
    value = float(value)
    if not math.isfinite(value):
        raise SpecError("%s must be finite" % where)
    return value


def validate_native_value(value, where):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        if "\x00" in value:
            raise SpecError("%s contains NUL" % where)
        return value
    if isinstance(value, (int, float)):
        number = float(value)
        if not math.isfinite(number):
            raise SpecError("%s must be finite" % where)
        return value
    if isinstance(value, list):
        if len(value) not in (2, 3, 4):
            raise SpecError("%s tuple must have 2-4 numeric entries" % where)
        out = []
        for index, item in enumerate(value):
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise SpecError("%s[%d] must be numeric" % (where, index))
            number = float(item)
            if not math.isfinite(number):
                raise SpecError("%s[%d] must be finite" % (where, index))
            out.append(item)
        return out
    raise SpecError("%s unsupported value type: %s" % (where, type(value).__name__))


def validate_cases(doc, renderer=None):
    if renderer is not None and not _registry().has_capability(renderer, "render"):
        raise SpecError("unsupported renderer: %r" % (renderer,))
    if not isinstance(doc, list) or not doc:
        raise SpecError("cases JSON must be a non-empty ordered list")
    if len(doc) > MAX_CASES:
        raise SpecError("cases list exceeds %d entries" % MAX_CASES)
    cases = []
    seen = set()
    for index, item in enumerate(doc):
        if not isinstance(item, dict):
            raise SpecError("case %d must be an object" % index)
        keys = set(item.keys())
        case_id = item.get("id")
        if not isinstance(case_id, str) or not CASE_ID_RE.match(case_id):
            raise SpecError("case %d id must match %s" % (index, CASE_ID_RE.pattern))
        if case_id in seen:
            raise SpecError("duplicate case id: %s" % case_id)
        if keys == {"id", "bypass"}:
            if item["bypass"] is not True:
                raise SpecError("case %s bypass must be boolean true" % case_id)
            case = {"id": case_id, "bypass": True}
        elif keys == {"id", "attrs"}:
            attrs = item["attrs"]
            if not isinstance(attrs, dict):
                raise SpecError("case %s attrs must be an object" % case_id)
            clean = {}
            for attr_name, value in attrs.items():
                if not isinstance(attr_name, str) or not attr_name or "\x00" in attr_name:
                    raise SpecError("case %s attribute name must be non-empty" % case_id)
                clean[attr_name] = validate_native_value(
                    value, "case %s attr %s" % (case_id, attr_name))
            case = {"id": case_id, "attrs": clean}
        else:
            raise SpecError(
                "case %s must be exactly {id, attrs} or {id, bypass:true}; got %r"
                % (case_id, sorted(keys)))
        seen.add(case_id)
        cases.append(case)
    return cases


def ordered_attrs(renderer, attrs):
    """Return (attr, value) pairs with mode switches first, rest in input order."""
    spec = _renderer_spec(renderer)
    priority = list(spec["mode_priority"])
    names = [name for name in priority if name in attrs]
    names += [name for name in attrs if name not in names]
    return [(name, attrs[name]) for name in names]


def cases_for_renderer(renderer):
    spec = _renderer_spec(renderer)
    cases = []
    for item in spec["experiment"]["cases"]:
        kind = item["kind"]
        if kind == "bypass":
            cases.append({"id": item["id"], "bypass": True})
        elif kind == "neutral":
            cases.append({
                "id": item["id"],
                "attrs": copy.deepcopy(spec["neutral"]),
            })
        else:
            cases.append({
                "id": item["id"],
                "attrs": copy.deepcopy(spec["probe"]),
            })
    return cases


def _native_values_equal(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if (isinstance(a, (int, float)) and isinstance(b, (int, float))
            and not isinstance(a, bool) and not isinstance(b, bool)):
        return float(a) == float(b)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(
            _native_values_equal(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def validate_configured_cases(renderer, cases):
    """Validate cases file content against renderer config (normalized drift check)."""
    actual = validate_cases(cases, renderer=renderer)
    expected = cases_for_renderer(renderer)
    if len(expected) != len(actual):
        raise SpecError(
            "configured cases drift from cases_file for renderer %r: "
            "case count config=%d cases_file=%d" % (
                renderer, len(expected), len(actual)))
    expected_ids = [case["id"] for case in expected]
    actual_ids = [case["id"] for case in actual]
    if expected_ids != actual_ids:
        raise SpecError(
            "configured cases drift from cases_file for renderer %r: "
            "case id/order mismatch config=%r cases_file=%r" % (
                renderer, expected_ids, actual_ids))
    for exp, act in zip(expected, actual):
        case_id = exp["id"]
        exp_bypass = bool(exp.get("bypass", False))
        act_bypass = bool(act.get("bypass", False))
        if exp_bypass != act_bypass:
            raise SpecError(
                "configured cases drift from cases_file for renderer %r: "
                "case %r bypass mismatch config=%r cases_file=%r" % (
                    renderer, case_id, exp_bypass, act_bypass))
        exp_attrs, act_attrs = exp.get("attrs"), act.get("attrs")
        if (exp_attrs is None) != (act_attrs is None):
            raise SpecError(
                "configured cases drift from cases_file for renderer %r: "
                "case %r attrs/control mismatch config=%r cases_file=%r" % (
                    renderer, case_id, exp_attrs, act_attrs))
        if exp_attrs is not None:
            if set(exp_attrs) != set(act_attrs):
                raise SpecError(
                    "configured cases drift from cases_file for renderer %r: "
                    "case %r attrs keys mismatch config=%r cases_file=%r" % (
                        renderer, case_id, sorted(exp_attrs), sorted(act_attrs)))
            for key in sorted(exp_attrs):
                if not _native_values_equal(exp_attrs[key], act_attrs[key]):
                    raise SpecError(
                        "configured cases drift from cases_file for renderer %r: "
                        "case %r attr %r mismatch config=%r cases_file=%r" % (
                            renderer, case_id, key, exp_attrs[key],
                            act_attrs[key]))
    return actual


def validate_texture_meta(meta, require_colors=False):
    if not isinstance(meta, dict):
        raise SpecError("texture metadata must be an object")
    cols = _require_int(meta.get("cols"), "texture cols", 1)
    rows = _require_int(meta.get("rows"), "texture rows", 1)
    total = cols * rows
    if "patch_count" in meta:
        declared = _require_int(meta.get("patch_count"), "texture patch_count", 1)
        if declared != total:
            raise SpecError(
                "patch_count must equal cols*rows (%d); got %d for %dx%d" % (
                    total, declared, cols, rows))
        if total > MAX_PATCHES:
            raise SpecError("patch grid exceeds %d patches: %dx%d" % (
                MAX_PATCHES, cols, rows))
    elif total != PATCH_COUNT:
        raise SpecError(
            "patch grid must total exactly %d patches unless patch_count is "
            "declared; got %dx%d" % (PATCH_COUNT, cols, rows))
    center_fraction = _require_number(meta.get("center_fraction"), "center_fraction")
    if not (0.0 < center_fraction <= 1.0):
        raise SpecError("center_fraction must be in (0, 1]")
    patch_px = meta.get("patch_px", 40)
    patch_px = _require_int(patch_px, "patch_px", 1)
    out = {
        "cols": cols,
        "rows": rows,
        "center_fraction": center_fraction,
        "patch_px": patch_px,
        "patch_count": total,
    }
    colors = meta.get("colors")
    if colors is not None or require_colors:
        if not isinstance(colors, list) or len(colors) != cols * rows:
            raise SpecError("colors must be a list of %d RGB triples" % (cols * rows))
        clean_colors = []
        for index, triple in enumerate(colors):
            if not isinstance(triple, (list, tuple)) or len(triple) != 3:
                raise SpecError("colors[%d] must be an RGB triple" % index)
            clean_colors.append([
                _require_number(value, "colors[%d][%d]" % (index, channel))
                for channel, value in enumerate(triple)
            ])
        out["colors"] = clean_colors
    alphas = meta.get("alphas")
    if alphas is not None:
        if colors is None:
            raise SpecError("alphas require an RGB colors list")
        if not isinstance(alphas, list) or len(alphas) != cols * rows:
            raise SpecError("alphas must be a list of %d numbers" % (cols * rows))
        clean_alphas = []
        for index, value in enumerate(alphas):
            number = _require_number(value, "alphas[%d]" % index)
            if not (0.0 <= number <= 1.0):
                raise SpecError("alphas[%d] must be in [0, 1]" % index)
            clean_alphas.append(number)
        out["alphas"] = clean_alphas
    if "channels" in meta:
        expected_channels = "RGBA" if alphas is not None else "RGB"
        if meta["channels"] != expected_channels:
            raise SpecError("texture channels must be %s" % expected_channels)
    if "schema" in meta:
        if meta["schema"] not in (SYNTHETIC_META_SCHEMA, SYNTHETIC_PALETTE_SCHEMA):
            raise SpecError("unsupported texture metadata schema: %r" % meta["schema"])
    if "color_space" in meta and meta["color_space"] != "ACEScg":
        raise SpecError("texture color_space must be ACEScg")
    out["color_space"] = "ACEScg"
    out["channels"] = "RGBA" if alphas is not None else "RGB"
    return out


def validate_layout(meta):
    if not isinstance(meta, dict):
        raise SpecError("layout metadata must be an object")
    if meta.get("schema") != LAYOUT_SCHEMA:
        raise SpecError("layout schema must be %s" % LAYOUT_SCHEMA)
    if "maya_version" in meta:
        try:
            maya_version_mod.parse_maya_version(meta["maya_version"])
        except maya_version_mod.MayaVersionError as exc:
            raise SpecError(str(exc)) from exc
    renderer = meta.get("renderer")
    if not _registry().has_capability(renderer, "render"):
        raise SpecError("layout renderer must be one of %r" % (
            _registry().render_ids(),))
    resolution = meta.get("resolution")
    if not isinstance(resolution, dict):
        raise SpecError("layout resolution must be an object")
    width = _require_int(resolution.get("width"), "resolution.width", 1)
    height = _require_int(resolution.get("height"), "resolution.height", 1)
    if width > MAX_ATLAS_DIM or height > MAX_ATLAS_DIM:
        raise SpecError("layout resolution exceeds %d" % MAX_ATLAS_DIM)
    patch_grid = meta.get("patch_grid")
    if not isinstance(patch_grid, dict):
        raise SpecError("layout patch_grid must be an object")
    grid_request = {
        "cols": patch_grid.get("cols"),
        "rows": patch_grid.get("rows"),
        "center_fraction": patch_grid.get("center_fraction"),
    }
    if "patch_count" in patch_grid:
        grid_request["patch_count"] = patch_grid["patch_count"]
    grid_meta = validate_texture_meta(grid_request)
    if "patch_count" in patch_grid:
        if (isinstance(patch_grid["patch_count"], bool)
                or patch_grid["patch_count"] != grid_meta["patch_count"]):
            raise SpecError("layout patch_grid.patch_count must be %d" % grid_meta["patch_count"])
    tiles_raw = meta.get("tiles")
    if not isinstance(tiles_raw, list) or not tiles_raw:
        raise SpecError("layout tiles must be a non-empty list")
    if len(tiles_raw) > MAX_CASES:
        raise SpecError("layout tiles exceed %d entries" % MAX_CASES)
    tiles = []
    seen = set()
    for index, tile in enumerate(tiles_raw):
        if not isinstance(tile, dict):
            raise SpecError("tile %d must be an object" % index)
        case_id = tile.get("case_id", tile.get("tile_key"))
        if not isinstance(case_id, str) or not CASE_ID_RE.match(case_id):
            raise SpecError("tile %d case_id invalid" % index)
        if case_id in seen:
            raise SpecError("duplicate tile case_id: %s" % case_id)
        seen.add(case_id)
        bypass = tile.get("bypass", False)
        if not isinstance(bypass, bool):
            raise SpecError("tile %s bypass must be boolean" % case_id)
        attrs = tile.get("attrs")
        if attrs is not None:
            if not isinstance(attrs, dict):
                raise SpecError("tile %s attrs must be an object or null" % case_id)
            for name, value in attrs.items():
                if not isinstance(name, str) or not name:
                    raise SpecError("tile %s attr name invalid" % case_id)
                validate_native_value(value, "tile %s attr %s" % (case_id, name))
        pixel_rect = tile.get("pixel_rect")
        if not isinstance(pixel_rect, dict):
            raise SpecError("tile %s pixel_rect must be an object" % case_id)
        x = _require_int(pixel_rect.get("x"), "tile %s x" % case_id, 0)
        y = _require_int(pixel_rect.get("y"), "tile %s y" % case_id, 0)
        tw = _require_int(pixel_rect.get("width"), "tile %s width" % case_id, 1)
        th = _require_int(pixel_rect.get("height"), "tile %s height" % case_id, 1)
        if tw < grid_meta["cols"] or th < grid_meta["rows"]:
            raise SpecError(
                "tile %s is too small for %dx%d patch grid" % (
                    case_id, grid_meta["cols"], grid_meta["rows"]))
        if x + tw > width or y + th > height:
            raise SpecError("tile %s pixel_rect outside resolution" % case_id)
        for previous in tiles:
            p = previous["pixel_rect"]
            if (x < p["x"] + p["width"] and p["x"] < x + tw
                    and y < p["y"] + p["height"] and p["y"] < y + th):
                raise SpecError("tile %s overlaps tile %s" % (
                    case_id, previous["case_id"]))
        tiles.append({
            "tile_index": _require_int(tile.get("tile_index", index),
                                       "tile %s tile_index" % case_id, 0),
            "case_id": case_id,
            "bypass": bypass,
            "attrs": copy.deepcopy(attrs),
            "pixel_rect": {"x": x, "y": y, "width": tw, "height": th},
        })
    out = copy.deepcopy(meta)
    out.pop("tile_key", None)
    out["renderer"] = renderer
    out["resolution"] = {"width": width, "height": height}
    out["patch_grid"] = {
        "cols": grid_meta["cols"],
        "rows": grid_meta["rows"],
        "center_fraction": grid_meta["center_fraction"],
        "patch_count": grid_meta["patch_count"],
    }
    out["tiles"] = tiles
    return out


def colorchecker_crop(tile_rect, patch_row, patch_col, cols, rows, center_fraction):
    """Center crop inside one patch cell; top-left origin, matching research data."""
    x0 = _require_int(tile_rect["x"], "tile x", 0)
    y0 = _require_int(tile_rect["y"], "tile y", 0)
    tw = _require_int(tile_rect["width"], "tile width", 1)
    th = _require_int(tile_rect["height"], "tile height", 1)
    cols = _require_int(cols, "cols", 1)
    rows = _require_int(rows, "rows", 1)
    patch_row = _require_int(patch_row, "patch_row", 0)
    patch_col = _require_int(patch_col, "patch_col", 0)
    if patch_row >= rows or patch_col >= cols:
        raise SpecError("patch index outside grid")
    center_fraction = _require_number(center_fraction, "center_fraction")
    if not (0.0 < center_fraction <= 1.0):
        raise SpecError("center_fraction must be in (0, 1]")
    cx0 = int(round(patch_col * float(tw) / cols))
    cx1 = int(round((patch_col + 1) * float(tw) / cols))
    cy0 = int(round(patch_row * float(th) / rows))
    cy1 = int(round((patch_row + 1) * float(th) / rows))
    cell_w = max(1, cx1 - cx0)
    cell_h = max(1, cy1 - cy0)
    crop_w = min(cell_w, max(1, int(round(cell_w * center_fraction))))
    crop_h = min(cell_h, max(1, int(round(cell_h * center_fraction))))
    x = x0 + cx0 + (cell_w - crop_w) // 2
    y = y0 + cy0 + (cell_h - crop_h) // 2
    return x, y, crop_w, crop_h


def choose_grid(count, tile_w, tile_h, max_dim=MAX_ATLAS_DIM):
    count = _require_int(count, "count", 1)
    tile_w = _require_int(tile_w, "tile_w", 1)
    tile_h = _require_int(tile_h, "tile_h", 1)
    best = None
    for cols in range(1, count + 1):
        rows = int(math.ceil(float(count) / cols))
        if cols * tile_w > max_dim or rows * tile_h > max_dim:
            continue
        area = cols * rows
        aspect = (cols * tile_w) / float(rows * tile_h)
        score = (area, abs(math.log(aspect / 1.5)) if aspect > 0 else 99.0)
        if best is None or score < best[0]:
            best = (score, cols, rows)
    if best is None:
        raise SpecError(
            "cannot fit %d tiles of %dx%d within %d px" % (
                count, tile_w, tile_h, max_dim))
    return best[1], best[2]


def build_layout(renderer, cases, tile_w, tile_h, patch_meta, tag=None,
                 texture_name="synthetic_cc24.exr", scene_name="scene.ma",
                 maya_version=maya_version_mod.DEFAULT_MAYA_VERSION):
    try:
        target_version = maya_version_mod.parse_maya_version(maya_version)
    except maya_version_mod.MayaVersionError as exc:
        raise SpecError(str(exc)) from exc
    spec = _renderer_spec(renderer)
    cases = validate_cases(cases, renderer=renderer)
    grid_meta = validate_texture_meta(patch_meta)
    tile_w = _require_int(tile_w, "tile_width", 1)
    tile_h = _require_int(tile_h, "tile_height", 1)
    cols, rows = choose_grid(len(cases), tile_w, tile_h)
    width = cols * tile_w
    height = rows * tile_h
    if width > MAX_ATLAS_DIM or height > MAX_ATLAS_DIM:
        raise SpecError("atlas dimensions exceed %d: %dx%d" % (
            MAX_ATLAS_DIM, width, height))
    tiles = []
    for index, case in enumerate(cases):
        use_cc = not bool(case.get("bypass", False))
        tiles.append({
            "tile_index": index,
            "case_id": case["id"],
            "bypass": not use_cc,
            "attrs": copy.deepcopy(case.get("attrs")) if use_cc else None,
            "pixel_rect": {
                "x": (index % cols) * tile_w,
                "y": (index // cols) * tile_h,
                "width": tile_w,
                "height": tile_h,
            },
        })
    return {
        "schema": LAYOUT_SCHEMA,
        "renderer": renderer,
        "maya_version": target_version,
        "tag": tag or ("cc_grid_%s" % renderer),
        "cc_node_type": spec["cc_node"],
        "material_node_type": spec["material_node"],
        "mode_priority": list(spec["mode_priority"]),
        "scene_file": scene_name,
        "texture": {"file": texture_name, "color_space": "ACEScg"},
        "resolution": {
            "width": width,
            "height": height,
            "tile_width": tile_w,
            "tile_height": tile_h,
            "grid_cols": cols,
            "grid_rows": rows,
        },
        "patch_grid": {
            "cols": grid_meta["cols"],
            "rows": grid_meta["rows"],
            "center_fraction": grid_meta["center_fraction"],
            "patch_count": grid_meta["patch_count"],
        },
        "camera": {
            "transform": "cc_ortho",
            "shape": "cc_orthoShape",
            "orthographic": True,
            "orthographicWidth": float(width),
            "orthographicHeight": float(height),
        },
        "tiles": tiles,
    }


def _tail_inside(path, root):
    norm_path = os.path.normcase(os.path.realpath(str(path)))
    norm_root = os.path.normcase(os.path.realpath(str(root)))
    try:
        return os.path.commonpath([norm_root, norm_path]) == norm_root
    except ValueError:
        return False


def repo_root():
    return Path(__file__).resolve().parents[2]


def ensure_allowed_output_path(path, root=None):
    """Allow new generated files only under repo outputs/ or outside the repo."""
    root = Path(root).resolve() if root is not None else repo_root()
    target = Path(path).expanduser().resolve()
    if _tail_inside(target, root):
        outputs = (root / "outputs").resolve()
        if target == outputs or not _tail_inside(target, outputs):
            raise SpecError(
                "refusing generated output inside repository source; "
                "use outputs/ or a caller temporary directory: %s" % target)
    return target


def bundled_data_dir():
    return _registry().render_data_dir()


def bundled_cases_path(renderer):
    _renderer_spec(renderer)
    return _registry().cases_path(renderer)


def bundled_texture_meta_path():
    return bundled_data_dir() / "synthetic_cc24.json"


def load_bundled_cases(renderer):
    return validate_configured_cases(
        renderer, load_json_strict(bundled_cases_path(renderer)))


def _join_names(names):
    if not names:
        return "(none)"
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]


def _describe_case(spec, case):
    experiment_cases = spec["experiment"]["cases"]
    by_id = {item["id"]: item for item in experiment_cases}
    described = by_id.get(case["id"])
    if described is None:
        kind = "bypass" if case.get("bypass") else "probe"
        described = next(
            item for item in experiment_cases if item["kind"] == kind)
    return described["role"], described["note"]


def make_plan(renderer="all", out_dir=None, cases_override=None,
              mayapy=None, render_exe=None, oiiotool=None,
              tile_width=DEFAULT_TILE_WIDTH, tile_height=DEFAULT_TILE_HEIGHT,
              maya_version=maya_version_mod.DEFAULT_MAYA_VERSION):
    """Build a deterministic zero-write dry-run plan (also usable by other tools).

    Tool paths auto-resolve only inside the requested Maya version's Windows
    installation; explicit overrides are kept verbatim and missing tools use
    version-specific placeholders rather than another Maya installation.
    """
    try:
        target_version = maya_version_mod.parse_maya_version(maya_version)
    except maya_version_mod.MayaVersionError as exc:
        raise SpecError(str(exc)) from exc
    current = _registry()
    render_ids = current.render_ids()
    if renderer == "all":
        if not render_ids:
            raise SpecError(
                "no render-capable renderers are configured; cannot plan "
                "renderer 'all' (predict-only entries remain available through "
                "cc_lab.models)")
        selected = list(render_ids)
    else:
        selected = [renderer]
    for item in selected:
        if item not in render_ids:
            raise SpecError("unsupported renderer: %r" % (item,))
    if cases_override is not None and len(selected) != 1:
        raise SpecError("custom cases can only be planned for one renderer")
    tools = maya_version_mod.resolve_maya_tools(
        target_version, mayapy=mayapy, render_exe=render_exe,
        oiiotool=oiiotool)
    mayapy_display = tools["mayapy"]["display"]
    render_exe_display = tools["render_exe"]["display"]
    oiiotool_display = tools["oiio"]["display"]
    patch_meta = validate_texture_meta(
        load_json_strict(bundled_texture_meta_path()), require_colors=False)
    plans = []
    for item in selected:
        spec = current.spec(item)
        if cases_override is not None:
            cases = validate_cases(cases_override, renderer=item)
        else:
            load_bundled_cases(item)
            cases = cases_for_renderer(item)
        layout = build_layout(
            item, cases, tile_width, tile_height, patch_meta,
            maya_version=target_version)
        if out_dir is not None:
            out_text = str(out_dir).replace("\\", "/")
            run_dir = out_text if len(selected) == 1 else "%s/%s" % (out_text, item)
        else:
            run_dir = "<out-dir>" if len(selected) == 1 else "<out-dir>/%s" % item
        detailed_cases = []
        for case in cases:
            role, note = _describe_case(spec, case)
            detailed_cases.append({
                "id": case["id"],
                "role": role,
                "bypass": bool(case.get("bypass", False)),
                "attrs": copy.deepcopy(case.get("attrs")),
                "note": note,
            })
        plans.append({
            "renderer": item,
            "maya_version": target_version,
            "node": {
                "cc": spec["cc_node"],
                "material": spec["material_node"],
                "plugin": spec["plugin"],
                "cc_input": spec["cc_input"],
                "cc_output": spec["cc_output"],
                "material_input": spec["material_input"],
                "material_output": spec["material_output"],
                "mode_priority": list(spec["mode_priority"]),
            },
            "matched_semantics": spec["matched_semantics"],
            "cases": detailed_cases,
            "layout": layout,
            "commands": {
                "build": [
                    "python", "-B", "-m", "cc_lab.render", "--renderer", item,
                    "--build", "--maya-version", target_version,
                    "--mayapy", mayapy_display,
                    "--out-dir", run_dir,
                ],
                "render_batch": [
                    render_exe_display, "-r", item,
                    "-cam", layout["camera"]["shape"],
                    "-s", "1", "-e", "1",
                    "-im", "%s/render/%s_raw" % (run_dir, item),
                    "%s/scene.ma" % run_dir,
                ],
                "extract": [
                    "python", "-B", "-m", "cc_lab.render.extract",
                    "--exr", "<rendered.exr>",
                    "--metadata", "%s/layout.json" % run_dir,
                    "--maya-version", target_version,
                    "--oiio", oiiotool_display,
                    "--output", "%s/cells.json" % run_dir,
                ],
            },
        })
    cc_nodes = [current.spec(rid)["cc_node"] for rid in render_ids]
    return {
        "schema": PLAN_SCHEMA,
        "dry_run": True,
        "live_tested": False,
        "zero_write_by_default": True,
        "maya_version": target_version,
        "maya_tools": {
            "mayapy": maya_version_mod.tool_resolution_summary(tools["mayapy"]),
            "render_exe": maya_version_mod.tool_resolution_summary(tools["render_exe"]),
            "oiiotool": maya_version_mod.tool_resolution_summary(tools["oiio"]),
        },
        "controls": {
            "bypass": "file.outColor -> unlit material input; no CC node created",
            "neutral": "native CC node with explicit neutral/identity attributes",
        },
        "probe_goal": (
            "matched S=.7 L2 plain probes for %s vs both controls"
            % _join_names(cc_nodes)
        ),
        "renderers": plans,
        "instructions": [
            "Dry run is the default; it launches no Maya/renderer and writes nothing.",
            "Maya target version is %s (default 2024); --maya-version chooses 2024 or 2027, "
            "auto-resolving version-scoped Windows installation paths without cross-version "
            "fallback." % target_version,
            "Build a scene explicitly with --build --maya-version %s --mayapy <local mayapy> "
            "--out-dir <outputs/... or caller temp>; an isolated MAYA_APP_DIR with "
            "profile/%s is created inside the output directory." % (
                target_version, target_version),
            "Render with your local Maya %s Render.exe using the printed command and the "
            "build result's isolated render_environment; do not run renderers from this "
            "toolkit." % target_version,
            "If Arnold batch authorization fails, use Maya %s's official Render Sequence "
            "with abortOnLicenseFail=TRUE; never disable license checks or accept "
            "watermarked output." % target_version,
            "Extract 24 patch centers with cc_lab.render.extract, explicit layout.json "
            "metadata, --maya-version %s and optionally a local OIIO executable."
            % target_version,
        ],
    }
