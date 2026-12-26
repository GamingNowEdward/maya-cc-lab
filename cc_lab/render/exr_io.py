#!/usr/bin/env python
"""Tiny stdlib OpenEXR helper for synthetic inputs and offline tests.

Only uncompressed scanline, 32-bit float RGB OpenEXR is supported directly.
Real renderer outputs are normally compressed and should go through OIIO in
:mod:`cc_lab.render.extract`. Files written here are valid OpenEXR with ACEScg
chromaticities metadata.
"""

from __future__ import annotations

import struct
import sys
from array import array
from pathlib import Path

from .specs import SpecError, validate_texture_meta

EXR_MAGIC = b"\x76\x2f\x31\x01"
ACESCG_CHROMATICITIES = (
    (0.713, 0.293), (0.165, 0.83), (0.128, 0.044), (0.32168, 0.33767),
)
_ATTR_CHROMATICITIES = struct.pack(
    "<8f", *[value for pair in ACESCG_CHROMATICITIES for value in pair])


class ExrError(ValueError):
    """Unsupported or malformed EXR data."""


def _cstring(text):
    data = str(text).encode("ascii")
    if b"\x00" in data:
        raise ExrError("EXR header string contains NUL")
    return data + b"\x00"


def _finite_float32(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExrError("%s must be numeric" % where)
    value = float(value)
    if value != value or value in (float("inf"), float("-inf")):
        raise ExrError("%s must be finite" % where)
    try:
        struct.pack("<f", value)
    except (OverflowError, struct.error) as exc:
        raise ExrError("%s out of float32 range" % where) from exc
    return value


def _normalize_row(row, width, where):
    if not isinstance(row, (list, tuple)):
        raise ExrError("%s must be a list/tuple" % where)
    if len(row) == width * 3:
        flat = list(row)
    elif len(row) == width and all(
            isinstance(pixel, (list, tuple)) and len(pixel) == 3 for pixel in row):
        flat = [value for pixel in row for value in pixel]
    else:
        raise ExrError("%s must contain width*3 floats or width RGB triples" % where)
    return [_finite_float32(value, "%s entry" % where) for value in flat]


def _write_float_scanline_exr(path, width, height, channel_names,
                              channel_rows, chromaticities=True,
                              max_pixels=16_000_000):
    """Write uncompressed 32-bit float scanline EXR with given channel planes."""
    width = int(width)
    height = int(height)
    if width < 1 or height < 1 or width > 8192 or height > 8192:
        raise ExrError("invalid EXR dimensions: %dx%d" % (width, height))
    if width * height > int(max_pixels):
        raise ExrError("EXR pixel count exceeds safety limit: %dx%d" % (width, height))
    n_channels = len(channel_names)
    if n_channels not in (3, 4):
        raise ExrError("unsupported EXR channel count: %d" % n_channels)
    planes = {}
    for name in channel_names:
        rows = channel_rows[name]
        if len(rows) != height:
            raise ExrError("%s channel has %d rows, expected %d" % (
                name, len(rows), height))
        clean = []
        for y, row in enumerate(rows):
            if len(row) != width:
                raise ExrError("%s row %d has %d pixels, expected %d" % (
                    name, y, len(row), width))
            clean.append([
                _finite_float32(value, "%s row %d" % (name, y))
                for value in row
            ])
        planes[name] = clean

    channel_list = b""
    for name in channel_names:
        channel_list += _cstring(name) + struct.pack("<iB3xii", 2, 0, 1, 1)
    channel_list += b"\x00"

    def attr(name, type_name, payload):
        return _cstring(name) + _cstring(type_name) + struct.pack("<i", len(payload)) + payload

    box = struct.pack("<4i", 0, 0, width - 1, height - 1)
    attr_chunks = [
        attr("channels", "chlist", channel_list),
        attr("compression", "compression", b"\x00"),
        attr("dataWindow", "box2i", box),
        attr("displayWindow", "box2i", box),
        attr("lineOrder", "lineOrder", b"\x00"),
        attr("pixelAspectRatio", "float", struct.pack("<f", 1.0)),
        attr("screenWindowCenter", "v2f", struct.pack("<2f", 0.0, 0.0)),
        attr("screenWindowWidth", "float", struct.pack("<f", 1.0)),
    ]
    if chromaticities:
        attr_chunks.append(attr("chromaticities", "chromaticities", _ATTR_CHROMATICITIES))
    header = b"".join(attr_chunks)
    header_end = b"\x00"

    row_bytes = width * n_channels * 4
    block_bytes = 8 + row_bytes
    header_size = len(EXR_MAGIC) + 4 + len(header) + len(header_end) + height * 8
    blocks = []
    offsets = []
    cursor = header_size
    for y in range(height):
        payload = b"".join(
            struct.pack("<%df" % width, *planes[name][y])
            for name in channel_names)
        if len(payload) != row_bytes:
            raise ExrError("internal scanline size mismatch")
        blocks.append(struct.pack("<ii", y, row_bytes) + payload)
        offsets.append(cursor)
        cursor += block_bytes

    target = Path(path)
    with open(target, "wb") as handle:
        handle.write(EXR_MAGIC)
        handle.write(struct.pack("<I", 2))
        handle.write(header)
        handle.write(header_end)
        handle.write(struct.pack("<%dQ" % height, *offsets))
        for block in blocks:
            handle.write(block)
    return target


def write_rgb_exr(path, width, height, rows, chromaticities=True,
                  max_pixels=16_000_000):
    """Write uncompressed 32-bit float RGB scanline EXR, top-left origin."""
    width = int(width)
    height = int(height)
    if width < 1 or height < 1 or width > 8192 or height > 8192:
        raise ExrError("invalid EXR dimensions: %dx%d" % (width, height))
    if width * height > int(max_pixels):
        raise ExrError("EXR pixel count exceeds safety limit: %dx%d" % (width, height))
    normalized = []
    for y, row in enumerate(rows):
        if y >= height:
            raise ExrError("too many rows for height %d" % height)
        normalized.append(_normalize_row(row, width, "row %d" % y))
    if len(normalized) != height:
        raise ExrError("expected %d rows, got %d" % (height, len(normalized)))
    channel_rows = {
        name: [
            [flat[3 * x + index] for x in range(width)]
            for flat in normalized
        ]
        for name, index in (("R", 0), ("G", 1), ("B", 2))
    }
    return _write_float_scanline_exr(
        path, width, height, ("B", "G", "R"), channel_rows,
        chromaticities=chromaticities, max_pixels=max_pixels)


def write_rgba_exr(path, width, height, rows, alpha_rows, chromaticities=True,
                   max_pixels=16_000_000):
    """Write uncompressed 32-bit float RGBA scanline EXR, top-left origin.

    ``rows`` accepts the same RGB row forms as :func:`write_rgb_exr`;
    ``alpha_rows`` is a list of height rows, each containing ``width`` finite
    numbers.  Channel storage order is alphabetical (A, B, G, R) as expected
    by OpenEXR readers.
    """
    width = int(width)
    height = int(height)
    if width < 1 or height < 1 or width > 8192 or height > 8192:
        raise ExrError("invalid EXR dimensions: %dx%d" % (width, height))
    if width * height > int(max_pixels):
        raise ExrError("EXR pixel count exceeds safety limit: %dx%d" % (width, height))
    normalized = []
    for y, row in enumerate(rows):
        if y >= height:
            raise ExrError("too many rows for height %d" % height)
        normalized.append(_normalize_row(row, width, "row %d" % y))
    if len(normalized) != height:
        raise ExrError("expected %d rows, got %d" % (height, len(normalized)))
    if len(alpha_rows) != height:
        raise ExrError("expected %d alpha rows, got %d" % (
            height, len(alpha_rows)))
    channel_rows = {
        name: [
            [flat[3 * x + index] for x in range(width)]
            for flat in normalized
        ]
        for name, index in (("R", 0), ("G", 1), ("B", 2))
    }
    channel_rows["A"] = [
        [_finite_float32(value, "A row %d" % y) for value in row]
        for y, row in enumerate(alpha_rows)
    ]
    return _write_float_scanline_exr(
        path, width, height, ("A", "B", "G", "R"), channel_rows,
        chromaticities=chromaticities, max_pixels=max_pixels)


def _read_cstring(handle, limit=256):
    data = bytearray()
    while True:
        char = handle.read(1)
        if not char:
            raise ExrError("truncated EXR header string")
        if char == b"\x00":
            break
        data.extend(char)
        if len(data) > limit:
            raise ExrError("EXR header string too long")
    try:
        return bytes(data).decode("ascii")
    except UnicodeDecodeError as exc:
        raise ExrError("non-ASCII EXR header string") from exc


def read_rgb_exr(path, max_pixels=16_000_000):
    """Read uncompressed 32-bit float RGB EXR; return (width, height, flat array)."""
    target = Path(path)
    size = target.stat().st_size
    if size < 16:
        raise ExrError("file too small to be EXR")
    with open(target, "rb") as handle:
        if handle.read(4) != EXR_MAGIC:
            raise ExrError("not an OpenEXR file (bad magic)")
        version = struct.unpack("<I", handle.read(4))[0]
        if (version & 0xFF) != 2 or (version & ~0xFF) != 0:
            raise ExrError("unsupported EXR version/flags: 0x%08x" % version)
        attrs = {}
        while True:
            name = _read_cstring(handle)
            if not name:
                break
            type_name = _read_cstring(handle)
            raw_size = handle.read(4)
            if len(raw_size) != 4:
                raise ExrError("truncated EXR attribute size")
            attr_size = struct.unpack("<i", raw_size)[0]
            if attr_size < 0 or attr_size > 1_000_000:
                raise ExrError("invalid EXR attribute size for %s" % name)
            payload = handle.read(attr_size)
            if len(payload) != attr_size:
                raise ExrError("truncated EXR attribute %s" % name)
            attrs[name] = (type_name, payload)
        header_end = handle.tell()

    def need(name, expected_type):
        if name not in attrs:
            raise ExrError("EXR missing required attribute: %s" % name)
        type_name, payload = attrs[name]
        if type_name != expected_type:
            raise ExrError("EXR attribute %s has type %s, expected %s" % (
                name, type_name, expected_type))
        return payload

    channels_raw = need("channels", "chlist")
    channels = []
    pos = 0
    while pos < len(channels_raw):
        end = channels_raw.find(b"\x00", pos)
        if end < 0:
            raise ExrError("malformed EXR channel list")
        if end == pos:
            break
        try:
            cname = channels_raw[pos:end].decode("ascii")
        except UnicodeDecodeError as exc:
            raise ExrError("invalid EXR channel name") from exc
        entry = channels_raw[end + 1:end + 17]
        if len(entry) != 16:
            raise ExrError("truncated EXR channel entry")
        pixel_type, _p_linear, x_samp, y_samp = struct.unpack("<iB3xii", entry)
        channels.append((cname, pixel_type, x_samp, y_samp))
        pos = end + 17
    if len(channels) != 3 or {item[0] for item in channels} != {"R", "G", "B"}:
        raise ExrError(
            "direct EXR reader requires exactly R,G,B channels; pass --oiio "
            "for other channel layouts")
    if any(item[1] != 2 or item[2] != 1 or item[3] != 1 for item in channels):
        raise ExrError(
            "direct EXR reader requires float32 full-resolution channels; "
            "pass --oiio for other EXR types")

    compression = need("compression", "compression")
    if len(compression) != 1 or compression[0] != 0:
        raise ExrError(
            "EXR compression is not supported without --oiio (compression byte=%r)"
            % (compression[0] if compression else None))
    line_order = need("lineOrder", "lineOrder")
    if len(line_order) != 1 or line_order[0] != 0:
        raise ExrError("unsupported EXR lineOrder")
    box = need("dataWindow", "box2i")
    if len(box) != 16:
        raise ExrError("invalid EXR dataWindow")
    xmin, ymin, xmax, ymax = struct.unpack("<4i", box)
    if xmin != 0 or ymin != 0 or xmax < 0 or ymax < 0:
        raise ExrError("direct EXR reader requires a 0-origin dataWindow")
    width, height = xmax + 1, ymax + 1
    if width * height > int(max_pixels):
        raise ExrError("EXR pixel count exceeds safety limit: %dx%d" % (width, height))
    channel_order = [item[0] for item in channels]
    row_bytes = width * 3 * 4
    flat = array("f", [0.0]) * (width * height * 3)
    seen = set()
    with open(target, "rb") as handle:
        handle.seek(header_end)
        offset_data = handle.read(height * 8)
        if len(offset_data) != height * 8:
            raise ExrError("truncated EXR offset table")
        offsets = struct.unpack("<%dQ" % height, offset_data)
        for offset in offsets:
            if offset < header_end + height * 8 or offset + 8 > size:
                raise ExrError("EXR scanline offset outside file")
            handle.seek(offset)
            y, data_size = struct.unpack("<ii", handle.read(8))
            if y < 0 or y >= height or y in seen or data_size != row_bytes:
                raise ExrError("invalid EXR scanline y/size: %r/%r" % (y, data_size))
            payload = handle.read(data_size)
            if len(payload) != data_size:
                raise ExrError("truncated EXR scanline payload")
            seen.add(y)
            planes = {}
            for p_index, cname in enumerate(channel_order):
                begin = p_index * width * 4
                planes[cname] = struct.unpack(
                    "<%df" % width, payload[begin:begin + width * 4])
            base = y * width * 3
            for x in range(width):
                flat[base + 3 * x] = planes["R"][x]
                flat[base + 3 * x + 1] = planes["G"][x]
                flat[base + 3 * x + 2] = planes["B"][x]
    if len(seen) != height:
        raise ExrError("EXR is missing scanlines")
    return width, height, flat


def synthetic_texture_meta_from_doc(meta):
    return validate_texture_meta(meta, require_colors=True)


def write_synthetic_texture(path, meta, patch_px=None):
    """Write a deterministic synthetic ACEScg patch-grid texture as EXR."""
    clean = validate_texture_meta(meta, require_colors=True)
    colors = clean["colors"]
    cols, rows = clean["cols"], clean["rows"]
    px = clean["patch_px"] if patch_px is None else int(patch_px)
    if px < 1:
        raise SpecError("patch_px must be positive")
    width, height = cols * px, rows * px
    if width > 8192 or height > 8192 or width * height > 16_000_000:
        raise SpecError("synthetic texture dimensions exceed safety limits")
    color_tuples = [tuple(color) for color in colors]

    def row_iter():
        for y in range(height):
            patch_row = y // px
            row = []
            for x in range(width):
                patch_col = x // px
                row.extend(color_tuples[patch_row * cols + patch_col])
            yield row

    alphas = clean.get("alphas")
    if alphas is not None:
        def alpha_row_iter():
            for y in range(height):
                patch_row = y // px
                yield [
                    alphas[patch_row * cols + (x // px)]
                    for x in range(width)
                ]
        alpha_rows = []
        try:
            alpha_iter = alpha_row_iter()
            for _ in range(height):
                alpha_rows.append(next(alpha_iter))
        except StopIteration:
            raise ExrError("internal alpha row generator ended early") from None
        return write_rgba_exr(path, width, height, row_iter(), alpha_rows)
    return write_rgb_exr(path, width, height, row_iter())
