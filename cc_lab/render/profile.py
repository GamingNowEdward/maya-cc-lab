#!/usr/bin/env python
"""Isolated Maya 2024 profile helpers for builds and later user-run renders.

The local Maya.env is read-only input.  When enabled it is copied byte-for-byte
into a fresh isolated profile under the generated output directory; its
contents are never logged, serialized into build results or written outside
that isolated output tree.  Existing source and profile files are preserved.
"""

from __future__ import annotations

import os
from pathlib import Path

MAYA_VERSION_DIR = "2024"
MAYA_ENV_NAME = "Maya.env"
PROFILE_DIR_NAME = "profile"
TEMP_DIR_NAME = "tmp"
PROJECT_DIR_NAME = "project"

_MODES = ("default", "explicit", "disabled")


class ProfileError(RuntimeError):
    """Invalid Maya.env source, protected profile target or copy failure."""


def default_local_maya_env():
    """Return the conventional local Maya 2024 Maya.env path (never modified)."""
    return Path.home() / "Documents" / "maya" / MAYA_VERSION_DIR / MAYA_ENV_NAME


def profile_maya_env_target(profile_dir):
    return Path(profile_dir) / MAYA_VERSION_DIR / MAYA_ENV_NAME


def resolve_maya_env_source(mode="default", explicit_path=None,
                            default_source=None):
    """Resolve and validate a Maya.env source without reading its contents."""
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
            else default_local_maya_env()).expanduser()
        label = "local Maya 2024 Maya.env"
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
                              default_source=None):
    """Preflight without writes; protects existing profiles and validates source."""
    profile_dir = Path(profile_dir)
    target = profile_maya_env_target(profile_dir)
    if mode == "disabled":
        return {
            "mode": "disabled",
            "copied": False,
            "bytes": None,
            "existing_preserved": target.exists(),
        }
    source = resolve_maya_env_source(
        mode, explicit_path=source_path, default_source=default_source)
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
                             default_source=None):
    """Create profile/2024 and (when enabled) copy Maya.env byte-for-byte.

    Never writes to the source file, never overwrites an existing profile
    directory/file when copying, and returns only non-sensitive metadata.
    """
    profile_dir = Path(profile_dir)
    target = profile_maya_env_target(profile_dir)
    if mode == "disabled":
        return {
            "mode": "disabled",
            "copied": False,
            "bytes": None,
            "existing_preserved": target.exists(),
        }
    source = resolve_maya_env_source(
        mode, explicit_path=source_path, default_source=default_source)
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
