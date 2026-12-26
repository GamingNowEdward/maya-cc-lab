# Archive Integrity and Offline Migration

[English](ARCHIVE.md) | [简体中文](ARCHIVE_zh.md)

The private research archive in this repository lives at `.local/archive/` with inventory `.local/archive-inventory.json`. The archive is an optional local evidence directory not distributed with the repository. The verification tool `tools/verify_archive.py` is read-only, offline and uses only Python 3.10+ stdlib; it renders nothing, does not load Maya and imports no module outside `tools/verify_archive.py`. The independent RenderMan validation/replay/export extension operates only on tracked files under `data/render/` and never reads or modifies the archive.

## Command-line usage

Run from any directory in or outside the repository; default paths resolve relative to the **project root** (the parent of `tools/`), independent of the current working directory:

```text
python -B tools/verify_archive.py
python -B tools/verify_archive.py --archive .local/archive --inventory .local/archive-inventory.json
```

Explicitly passed paths: relative paths also resolve against the project root; absolute paths are used as given.

```text
python -B tools/verify_archive.py --archive <archive-dir> --inventory <inventory.json>
```

Behavior:

- Verifies each inventoried file's byte count and SHA-256 against the inventory; SHA-256 is computed in streaming 1 MiB chunks, never loaded fully into memory.
- Inventory entries require canonical relative POSIX paths; rejects absolute paths, `..`, `.`, empty segments, backslashes, Windows drive/UNC prefixes, `:` and non-portable characters such as `<>"|?*` and control characters; rejects case-insensitive duplicate paths and conflicting file/directory paths.
- Scanning does not follow symlinks, junctions or reparse points; any link object inside the archive is recorded as `UNSAFE` and its target content is never read. Inventory paths traversing links are also rejected.
- Reports `MISSING`, `CHANGED` (size or hash differs, non-regular file), `UNEXPECTED` (extra regular files in archive), `UNSAFE` (links/reparse points) and `ERROR` (read or scan failure). On success prints `OK: N files, M bytes verified ...`.
- Writes no files, creates no output directories/caches/reports, does not copy or modify the archive, inventory or other project files, does not use the network and downloads nothing.
- Exit codes: `0` verified; `1` integrity/security issue; `2` archive or inventory unavailable or invalid format.
- When the private archive is absent (for example a fresh clone or migration package without `.local/archive/`), explicitly prints `optional private archive is not available` and returns `2`, never treating it as success or throwing a traceback. Restore the archive from a trusted offline copy or pass `--archive` to another location.

Running the script with `python -B` avoids generating `__pycache__`/`.pyc`; `PYTHONDONTWRITEBYTECODE` is not required.

## Inventory format and current scale

```json
{
  "files": [
    ["relative/posix/path", 123, "<64-hex SHA-256>"]
  ],
  "excluded": {".log": 1359, "": 458}
}
```

- `files` is required: each entry is strictly `[relative POSIX path, byte count, hex SHA-256]`, where byte count is a non-negative integer (booleans rejected); paths must be unique (including case-only duplicates).
- `excluded` records **not-inventoried** suffix counts (`""` means no extension); it must map strings to non-negative integers. It is audit information only, not part of file verification and not a list of files to restore. The key may be omitted from the inventory, though this repository's inventory includes it.
- The verification tool treats both inventory and archive as read-only inputs; it never writes back, repairs or regenerates the inventory.

Current inventory (matching this repository's archive baseline):

- `files`: **2659** files totaling **5,739,215,788** bytes (about 5.35 GiB); suffixes include `.json` 1734, `.py` 239, `.exr` 186, `.ma` 181, `.png` 103, `.md` 88, `.csv` 72, `.pfm` 48, `.ps1` 8.
- `excluded`: **4110** counts distributed by suffix below. No `.env`, log/session log, crash dump, MEL or temporary lock files enter `files` (they are not hashed, cannot be verified by this tool, and should not be distributed with public packages).

| Suffix | Excluded count | Description/category |
| --- | ---: | --- |
| `.log` | 1359 | Run/session logs |
| `.mel` | 1343 | Maya MEL scripts |
| `""` | 458 | Files without extension |
| `.txt` | 412 | Plain text miscellany |
| `.env` | 359 | Environment/secret configuration |
| `.err` | 38 | Error output/logs |
| `.jsonl` | 38 | Line-delimited JSON session logs |
| `.lock` | 33 | Lock files |
| `.json` | 33 | Excluded JSON miscellany |
| `.runlog` | 16 | Run logs |
| `.tx` | 8 | Texture/temporary data |
| `.vrt` | 3 | Volume/intermediate files |
| `.vry` | 3 | Render intermediates |
| `.tmp` | 2 | Temporary files |
| `.dmp` | 2 | Crash dumps |
| `.cfl` | 1 | Cache/intermediate files |
| `.opt` | 1 | Option/tool files |
| `.ma` | 1 | One excluded Maya scene |

`excluded` aggregates only by suffix and contains no specific file names; whether a file should be inventoried must follow the rules used to generate the inventory, not guesswork from this table.

## Offline storage and safe migration

The archive is not under version control (`.local/` is ignored by `.gitignore`), and must not be committed, uploaded to cloud storage/public repositories or packed into release distributions. Keep it with its inventory on controlled offline media or an encrypted read-only copy, and always **copy byte-for-byte**:

1. **Stay offline:** keep complete copies from trusted sources; do not format, convert line endings, unpack/repack or edit `.ma`/`.py`/`.ps1` files in the archive. Any byte change produces `CHANGED`. Sync tools that convert line endings, ignore case or rewrite symlinks are unsuitable for migration.
2. **Same-machine/in-repository migration:** copy `.local/archive/` and `.local/archive-inventory.json` together preserving relative layout, then run the default verification; if placed elsewhere, keep the inventory and pass `--archive`/`--inventory`. After passing, the inventory need not be updated; the verifier itself moves or writes no data.
3. **Migration to another machine:** the target machine needs only Python 3.10+; no Maya, renderer, third-party packages or network. Copy archive and inventory and run the same command. Relative paths resolve from project root; on cross-platform moves note that the inventory rejects Windows-invalid names, backslashes, drive letters and case-only duplicates; symlinks/junctions are not followed and are reported as `UNSAFE`.
4. **On verification failure:** recopy the affected files from a trusted offline copy; do not edit the inventory to make the check pass. If the archive was intentionally replaced, regenerate and review the inventory before distribution, but this tool neither generates nor updates inventories.

## Difference from a directory/snapshot and from an independent checkout

`.local/archive/` is a **read-only directory snapshot** accompanied by an independent hash inventory for verification; it is not a Git repository, submodule or standalone checkout. It has no `.git`, branches, remotes or history; do not `git pull`, commit or develop in place inside it. Updating it means replacing the snapshot wholesale from a trusted source and re-verifying bytes, not merging commits.

An independent checkout has its own `.git`, working-tree state and history and can run `git diff/commit/pull` and similar version operations. The archive snapshot does not belong to that workflow: initializing it as a repository or committing changes would break inventory consistency and exceed this repository's "read-only evidence" contract.

## Legacy logs, scripts and read-only principle

The archive comes from an earlier research environment; old logs, scenes and scripts **may contain workstation absolute paths, usernames, temporary directories, environment or session clues**. They are research evidence data only:

- **Do not execute any script inside the archive** (`.py`, `.ps1`, `.mel`, etc.), and do not let tools load them; the verifier only reads raw bytes of inventoried files and never decodes/parses/imports/runs their contents.
- Do not publish logs, archive contents or inventory excerpts containing workstation paths; sensitive/temporary categories such as `.env` and session logs are excluded from `files` as shown in the table above.
- The verifier is a pure read-only tool: reads archive and inventory, writes only stdout/stderr, creates no files; launches no Maya/render, downloads nothing, modifies neither the `materialConvert` baseline nor other repository files, and requires no administrator privileges.

## Tests

Negative tests use `unittest` and small fixtures in the system temporary directory, never touching the real `.local/archive` and writing no repository files:

```text
python -B -m unittest discover -s tests -v
python -B tests/test_archive.py -v
```

Coverage: valid archive passes with no new files; missing/size change/same-size hash change/extra file/expected path becoming a directory; invalid or escaping paths (Windows style, drive letters, UNC, `..`, control characters, etc.); duplicate and case-conflict paths; malformed inventory; clear errors for missing archive or inventory; symlink file and directory escapes (automatically skipped on platforms without symlink permissions). Tests spawn subprocesses from a temporary working directory, verifying independence from the current directory.
