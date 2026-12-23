#!/usr/bin/env python
"""Lightweight Maya version parsing and version-scoped installation paths.

This module is standard-library only and never imports Maya.  Supported target
versions are explicit (``2024`` and ``2027``); resolution only looks at paths
for the requested version and never falls back to another Maya installation.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

DEFAULT_MAYA_VERSION = "2024"
SUPPORTED_MAYA_VERSIONS = ("2024", "2027")
MAYA_ENV_NAME = "Maya.env"
MAYA_VERSION_RE = re.compile(r"^\s*(20(?:24|27))\s*$")
ACTUAL_VERSION_RE = re.compile(r"^\s*(\d{4})(?:[.\s+-].*)?$")


class MayaVersionError(ValueError):
    """Unsupported target version or mismatch between target and running Maya."""


def parse_maya_version(value):
    """Validate a target Maya version (``2024``/``2027``) without fallback."""
    if isinstance(value, bool):
        raise MayaVersionError(
            "unsupported Maya version: %r; supported versions: %s" % (
                value, ", ".join(SUPPORTED_MAYA_VERSIONS)))
    if isinstance(value, int):
        text = str(value)
    elif isinstance(value, str):
        text = value
    else:
        raise MayaVersionError(
            "unsupported Maya version: %r; supported versions: %s" % (
                value, ", ".join(SUPPORTED_MAYA_VERSIONS)))
    match = MAYA_VERSION_RE.match(text)
    if not match:
        raise MayaVersionError(
            "unsupported Maya version: %r; supported versions: %s" % (
                value, ", ".join(SUPPORTED_MAYA_VERSIONS)))
    return match.group(1)


def actual_maya_version_major(actual_version):
    """Extract the four-digit major version from ``maya.cmds.about(version=True)``."""
    if not isinstance(actual_version, (str, int)) or isinstance(actual_version, bool):
        raise MayaVersionError(
            "invalid actual Maya version: %r" % (actual_version,))
    text = str(actual_version)
    match = ACTUAL_VERSION_RE.match(text)
    if not match:
        raise MayaVersionError(
            "cannot parse actual Maya version: %r" % (actual_version,))
    return match.group(1)


def validate_actual_maya_version(actual_version, target_version):
    """Require the running Maya major version to match the target version."""
    target = parse_maya_version(target_version)
    major = actual_maya_version_major(actual_version)
    if major != target:
        raise MayaVersionError(
            "Maya version mismatch: target=%s actual=%r (major=%s); "
            "refusing cross-version build or silent fallback" % (
                target, str(actual_version), major))
    return {
        "target": target,
        "actual": str(actual_version),
        "actual_major": major,
        "match": True,
    }


def default_program_files():
    """Return the Windows Program Files root used for Autodesk installations.

    ``ProgramW6432`` is preferred on 64-bit Windows hosts, then
    ``ProgramFiles``; a conventional fallback is used when neither is set.
    """
    for name in ("ProgramW6432", "ProgramFiles"):
        value = os.environ.get(name)
        if value and value.strip():
            return Path(value.strip())
    if os.name == "nt":
        return Path(r"C:\Program Files")
    return Path("/Program Files")


def maya_install_root(maya_version=DEFAULT_MAYA_VERSION, program_files=None):
    version = parse_maya_version(maya_version)
    base = Path(program_files) if program_files is not None else default_program_files()
    return base / "Autodesk" / ("Maya%s" % version)


def default_mayapy_path(maya_version=DEFAULT_MAYA_VERSION, program_files=None):
    return maya_install_root(maya_version, program_files) / "bin" / "mayapy.exe"


def default_render_exe_path(maya_version=DEFAULT_MAYA_VERSION, program_files=None):
    return maya_install_root(maya_version, program_files) / "bin" / "Render.exe"


def default_maya_env_path(maya_version=DEFAULT_MAYA_VERSION, home=None):
    version = parse_maya_version(maya_version)
    base = Path(home).expanduser() if home is not None else Path.home()
    return base / "Documents" / "maya" / version / MAYA_ENV_NAME


def default_oiio_path(maya_version=DEFAULT_MAYA_VERSION, program_files=None):
    """Return the version-scoped Arnold oiiotool path.

    The documented layout is ``Arnold/maya<version>/bin/oiiotool.exe``.  A
    same-version case variant (``Maya<version>``) is accepted because local
    Windows directories use that spelling; versions are never mixed.
    """
    version = parse_maya_version(maya_version)
    base = Path(program_files) if program_files is not None else default_program_files()
    arnold = base / "Autodesk" / "Arnold"
    candidates = (
        arnold / ("maya%s" % version) / "bin" / "oiiotool.exe",
        arnold / ("Maya%s" % version) / "bin" / "oiiotool.exe",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


def _placeholder(kind, maya_version):
    version = parse_maya_version(maya_version)
    if kind == "mayapy":
        return "<Maya%s>/bin/mayapy.exe" % version
    if kind == "render_exe":
        return "<Maya%s>/bin/Render.exe" % version
    if kind == "oiio":
        return "<Autodesk/Arnold/maya%s>/bin/oiiotool.exe" % version
    raise ValueError("unknown Maya tool kind: %r" % (kind,))


def _expected_tool_path(kind, maya_version, program_files=None):
    if kind == "mayapy":
        return default_mayapy_path(maya_version, program_files)
    if kind == "render_exe":
        return default_render_exe_path(maya_version, program_files)
    if kind == "oiio":
        return default_oiio_path(maya_version, program_files)
    raise ValueError("unknown Maya tool kind: %r" % (kind,))


def resolve_maya_tool(kind, maya_version=DEFAULT_MAYA_VERSION, explicit=None,
                      program_files=None):
    """Resolve one versioned tool path without cross-version fallback.

    Explicit overrides are returned verbatim (expanded for ``~``) and never
    replaced by auto-resolution.  Auto-resolution only checks the requested
    version's installed path; if absent, ``path`` is ``None`` and ``display``
    is a version-specific placeholder.
    """
    version = parse_maya_version(maya_version)
    if explicit is not None:
        text = str(explicit)
        expanded = Path(text).expanduser()
        return {
            "kind": kind,
            "maya_version": version,
            "path": text,
            "display": text,
            "source": "explicit",
            "exists": expanded.is_file(),
            "expected": None,
        }
    expected = _expected_tool_path(kind, version, program_files)
    exists = expected.is_file()
    return {
        "kind": kind,
        "maya_version": version,
        "path": str(expected) if exists else None,
        "display": str(expected) if exists else _placeholder(kind, version),
        "source": "auto" if exists else "unresolved",
        "exists": exists,
        "expected": str(expected),
    }


def resolve_maya_tools(maya_version=DEFAULT_MAYA_VERSION, mayapy=None,
                       render_exe=None, oiiotool=None, program_files=None):
    version = parse_maya_version(maya_version)
    return {
        "maya_version": version,
        "mayapy": resolve_maya_tool(
            "mayapy", version, explicit=mayapy, program_files=program_files),
        "render_exe": resolve_maya_tool(
            "render_exe", version, explicit=render_exe, program_files=program_files),
        "oiio": resolve_maya_tool(
            "oiio", version, explicit=oiiotool, program_files=program_files),
    }


def tool_resolution_summary(resolution):
    """Return a JSON-friendly non-sensitive summary of one tool resolution."""
    return {
        "path": resolution["display"],
        "source": resolution["source"],
        "exists": bool(resolution["exists"]),
        "maya_version": resolution["maya_version"],
    }
