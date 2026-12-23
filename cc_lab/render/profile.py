#!/usr/bin/env python
"""Isolated Maya profile helpers for builds and later user-run renders.

Supports target Maya versions 2024 (default) and 2027.  The local Maya.env is
read-only input.  When enabled it is copied byte-for-byte into a fresh
isolated profile under ``profile/<version>/`` in the generated output
directory; its contents are never logged, serialized into build results or
written outside that isolated output tree.  Existing source and profile files
are preserved, and lookup never falls back to another Maya version.
"""

from __future__ import annotations

import os
from pathlib import Path

from . import maya_version as maya_version_mod

MAYA_VERSION_DIR = "2024"
MAYA_ENV_NAME = maya_version_mod.MAYA_ENV_NAME
PROFILE_DIR_NAME = "profile"
TEMP_DIR_NAME = "tmp"
PROJECT_DIR_NAME = "project"
DEFAULT_MAYA_VERSION = maya_version_mod.DEFAULT_MAYA_VERSION
SUPPORTED_MAYA_VERSIONS = maya_version_mod.SUPPORTED_MAYA_VERSIONS

_MODES = ("default", "explicit", "disabled")


class ProfileError(RuntimeError):
    """Invalid Maya.env source, protected profile target or copy failure."""


def _version_dir(maya_version):
    try:
        return maya_version_mod.parse_maya_version(maya_version)
    except maya_version_mod.MayaVersionError as exc:
        raise ProfileError(str(exc)) from exc


def profile_version_dir(profile_dir, maya_version=DEFAULT_MAYA_VERSION):
    return Path(profile_dir) / _version_dir(maya_version)


def default_local_maya_env(maya_version=DEFAULT_MAYA_VERSION):
    """Return the conventional local Maya.env path (never modified)."""
    try:
        return maya_version_mod.default_maya_env_path(maya_version)
    except maya_version_mod.MayaVersionError as exc:
        raise ProfileError(str(exc)) from exc


def profile_maya_env_target(profile_dir, maya_version=DEFAULT_MAYA_VERSION):
    return profile_version_dir(profile_dir, maya_version) / MAYA_ENV_NAME


def resolve_maya_env_source(mode="default", explicit_path=None,
                            default_source=None,
                            maya_version=DEFAULT_MAYA_VERSION):
    """Resolve and validate a Maya.env source without reading its contents."""
    version = _version_dir(maya_version)
    if mode not in _MODES:
        raise ProfileError("unsupported Maya.env mode: %r" % (mode,))
    if mode == "disabled":
        return None
    if mode == "explicit":
        if not explicit_path:
            raise ProfileError("explicit Maya.env source path is required")
        source = Path(explicit_path).expanduser()
        label = "explicit Maya.env file"
    else:
        source = Path(
            default_source if default_source is not None
            else default_local_maya_env(version)).expanduser()
        label = "local Maya %s Maya.env" % version
    try:
        resolved = source.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        if mode == "explicit":
            raise ProfileError(
                "explicit Maya.env file not found: %s" % source) from None
        raise ProfileError(
            "%s not found: %s; pass --maya-env <path> to override it or "
            "--no-maya-env to build without copying it" % (
                label, source)) from None
    try:
        with resolved.open("rb") as handle:
            handle.read(1)
    except OSError as exc:
        raise ProfileError("cannot read Maya.env source: %s" % exc) from None
    if not resolved.is_file():
        raise ProfileError("%s is not a regular file: %s" % (label, source))
    return resolved


def validate_isolated_profile(profile_dir, mode="default", source_path=None,
                              default_source=None,
                              maya_version=DEFAULT_MAYA_VERSION):
    """Preflight without writes; protects existing profiles and validates source."""
    profile_dir = Path(profile_dir)
    version = _version_dir(maya_version)
    target = profile_maya_env_target(profile_dir, version)
    if mode == "disabled":
        return {
            "mode": "disabled",
            "copied": False,
            "bytes": None,
            "existing_preserved": target.exists(),
        }
    source = resolve_maya_env_source(
        mode, explicit_path=source_path, default_source=default_source,
        maya_version=version)
    if profile_dir.exists():
        raise ProfileError(
            "refusing to reuse existing isolated profile directory: %s; "
            "use a fresh --out-dir or --no-maya-env" % profile_dir)
    if target.exists():
        raise ProfileError(
            "refusing to overwrite existing isolated profile Maya.env: %s" % target)
    return {
        "mode": mode,
        "copied": False,
        "bytes": source.stat().st_size,
        "existing_preserved": False,
    }


def prepare_isolated_profile(profile_dir, mode="default", source_path=None,
                             default_source=None,
                             maya_version=DEFAULT_MAYA_VERSION):
    """Create ``profile/<version>`` and (when enabled) copy Maya.env byte-for-byte.

    Never writes to the source file, never overwrites an existing profile
    directory/file when copying, and returns only non-sensitive metadata.
    """
    profile_dir = Path(profile_dir)
    version = _version_dir(maya_version)
    target = profile_maya_env_target(profile_dir, version)
    if mode == "disabled":
        return {
            "mode": "disabled",
            "copied": False,
            "bytes": None,
            "existing_preserved": target.exists(),
        }
    source = resolve_maya_env_source(
        mode, explicit_path=source_path, default_source=default_source,
        maya_version=version)
    if profile_dir.exists():
        raise ProfileError(
            "refusing to reuse existing isolated profile directory: %s; "
            "use a fresh --out-dir or --no-maya-env" % profile_dir)
    if target.exists():
        raise ProfileError(
            "refusing to overwrite existing isolated profile Maya.env: %s" % target)
    try:
        data = source.read_bytes()
    except OSError as exc:
        raise ProfileError("cannot read Maya.env source: %s" % exc) from None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "xb") as handle:
            handle.write(data)
    except FileExistsError:
        raise ProfileError(
            "refusing to overwrite existing isolated profile Maya.env: %s"
            % target) from None
    except OSError as exc:
        raise ProfileError("cannot copy Maya.env into isolated profile: %s"
                           % exc) from None
    return {
        "mode": mode,
        "copied": True,
        "bytes": len(data),
        "existing_preserved": False,
    }


def isolated_process_env(profile_dir, temp_dir, project_dir=None, base_env=None):
    """Build a child-process environment pointing at the isolated profile/temp."""
    env = dict(os.environ if base_env is None else base_env)
    env["MAYA_APP_DIR"] = str(Path(profile_dir).resolve())
    if project_dir is not None:
        env["MAYA_PROJECTS_DIR"] = str(Path(project_dir).resolve())
    for key in ("TEMP", "TMP", "TMPDIR"):
        env[key] = str(Path(temp_dir).resolve())
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["MAYA_SKIP_USERSETUP_PY"] = "1"
    return env


def render_environment(profile_dir, temp_dir, project_dir=None):
    """Non-sensitive environment overrides for a later user-run Render.exe."""
    env = {
        "MAYA_APP_DIR": str(Path(profile_dir).resolve()),
        "TEMP": str(Path(temp_dir).resolve()),
        "TMP": str(Path(temp_dir).resolve()),
        "TMPDIR": str(Path(temp_dir).resolve()),
        "PYTHONDONTWRITEBYTECODE": "1",
        "MAYA_SKIP_USERSETUP_PY": "1",
    }
    if project_dir is not None:
        env["MAYA_PROJECTS_DIR"] = str(Path(project_dir).resolve())
    return env
