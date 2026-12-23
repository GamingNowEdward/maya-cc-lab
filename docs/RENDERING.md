# Maya 2024 CC Render Experiment Toolkit (Portable)

[English](RENDERING.md) | [简体中文](RENDERING_zh.md)

This directory in `maya-cc-lab` is a lightweight render experiment toolkit focused on reproduction: **zero-write dry-run by default**, runnable in a fresh clone without Maya, renderers, OIIO or network; a scene is built only when a local `mayapy` and output directory are explicitly supplied. The toolkit does not launch Maya GUI, `Render.exe` or other renderers, installs no components, never reads or modifies user-open Maya sessions, and does not depend on historical archive directories.

Renderer IDs, plugins, CC/material node I/O, mode-switch order, neutral/probe cases and experiment notes are loaded from [config/renderers.json](../config/renderers.json) and `config/renderers/*.json` through [cc_lab/registry.py](../cc_lab/registry.py); plugin-specific Maya operations live in [cc_lab/render/adapters/](../cc_lab/render/adapters/). Only renderers with `render` capability appear in CLI choices and dry-run/build plans; extension rules are in [INTEGRATION.md](INTEGRATION.md). If a registry has only `predict`-capable entries, `cc_lab.models.predict` still works, but `specs.make_plan("all")`, default/all dry-run and `--build --renderer all` fail clearly and write no files/directories; registry keys/IDs are lowercase and `all` is reserved.

## 1. Current status and boundaries

- **Offline-tested:** pure Python dry-run plans, case and metadata validation, 24-patch synthetic texture EXR read/write, layout and center cropping, uncompressed float EXR extraction without OIIO, path safety and invalid-input guards; configuration-driven renderer extension and capability filtering through virtual renderer fixtures; isolated profile `Maya.env` copy/override/disable/protection and Windows forward-slash path normalization through offline fixtures; test command in section 8.
- **Explicit local execution (not part of automated tests):** real Maya/mayapy scene building, Redshift/V-Ray/Arnold actual rendering, OIIO executable invocation and real EXR reading, Arnold official Render Sequence are not launched by this repository's unit tests; the real workflow below is an executable route and summary of historical conclusions for local environments. Availability depends on local plugin installation, license and environment; failed, watermarked, error-logged or output-absent renders are rejected and never counted as valid evidence.
- Historical conclusions come only from read-only archive research; old scripts are not executed. This toolkit is rewritten as small readable modules and does not reuse old fragile launchers.

## 2. Default dry-run (no Maya needed)

```powershell
python -B -m cc_lab.render --help
python -B -m cc_lab.render
python -B -m cc_lab.render --renderer redshift --json
```

`--dry-run` and `--renderer all` are defaults and only print a plan without writing files. It shows matched probes and real controls for the three configured native CC nodes (the table is defined by `config/renderers/*.json`; renderers without `render` capability are excluded):

| Renderer | Native CC node | Unlit emissive material | Ports (CC in/out; material in/out) | Mode switches (must be written first) |
|---|---|---|---|---|
| Arnold (`mtoa`) | `aiColorCorrect` | `aiFlat` | `input -> outColor`; `color -> outColor` | none |
| Redshift (`redshift4maya`) | `RedshiftColorCorrection` | `RedshiftMaterial` | `input -> outColor`; `emission_color -> outColor` | `xsiMode`, `updatedMode` |
| V-Ray (`vrayformaya`) | `VRayColorCorrection` | `VRayLightMtl` | `texture_map -> outColor`; `color -> outColor` | `lightness_mode`, `adv_exposure_mode` |

Each renderer has 3 cases configured in its `experiment.cases` (default ids `bypass`, `neutral`, `sat_0p7_level_2`), grid 3 `256x160` tiles (default minimal-area grid `1x3`, atlas `256x480`), each tile containing a 6x4 grid of 24 synthetic patches:

1. `bypass`: **real bypass control**, no CC node created, directly `cc_texture.outColor -> material input`.
2. `neutral`: **native CC neutral control**, create native CC node through `maya.cmds.shadingNode` and write identity attributes, read back all written attributes.
3. `sat_0p7_level_2`: **matched S=.7 L2 plain probe**, using only the native CC node with no compensation/helper nodes. Matched meanings:
   - Arnold: `saturation=0.7`, `exposure=1.0` (+1 EV = linear x2 = L2).
   - Redshift: `xsiMode=false, updatedMode=true` first, `level=2.0` (L2), `saturation=0.7`; other explicit neutral attrs `gamma=1.0, contrast=0.5, hue=0.0`.
   - V-Ray: `lightness_mode=1, adv_exposure_mode=0` first, `adv_brightness=2.0` (L2); V-Ray `saturation` is offset semantics, `-0.3` corresponds to S=.7 (`0.0` identity, `-1.0` greyscale).

Full explicit `neutral` parameters are in `data/render/cases_<renderer>.json` and configured in each renderer JSON. All shader/texture nodes (`file`, `place2dTexture`, unlit materials, CC nodes) are created through `maya.cmds.shadingNode`; there are no compensation nodes and no shader/texture creation via `createNode`. Each written CC attribute is read back and verified, mode switches are written in table order first; file color space is explicitly `ACEScg` ignoring filename color rules and scene rendering space is set to `ACEScg`.

## 3. Synthetic scene and case files

- `data/render/cases_arnold.json`, `cases_redshift.json`, `cases_vray.json`: `<id, attrs>` / `<id, bypass:true>` cases for the three renderers, fixed order `bypass`, `neutral`, `sat_0p7_level_2`. Existing `config/renderers/<id>.json` files point to these files via `cases_file` and carry the matching `neutral`, `probe`, `experiment.cases` ids/roles/notes. Default dry-run and build paths validate normalized consistency between configured cases and `cases_file` (count, IDs/order, bypass flags and attribute keys/values); any drift fails clearly before build writes. Explicit `--cases` overrides remain supported for custom cases and skip this config/file comparison.
- `data/render/synthetic_cc24.json`: deterministic 6x4 synthetic ACEScg linear patch table (24 RGB values including chromatic and neutral patches), not an external ColorChecker asset; `center_fraction=0.4`, 40px per patch, synthetic texture `240x160` float EXR.
- The texture is written by `cc_lab/render/exr_io.py` in **pure stdlib as uncompressed 32-bit float OpenEXR** with ACEScg chromaticities metadata; no external customer assets or OIIO are needed to generate the input texture.
- Each tile uses an independent unlit emissive material and (probe/neutral cases) an independent native CC node; all tiles share one `file` node, one `place2dTexture` and the same synthetic texture; orthographic camera `cc_ortho` (shape `cc_orthoShape`) renders only its own grid, and each tile's pixel rectangle is recorded in `layout.json`.

## 4. Real scene build (explicit mayapy + isolated profile)

Use the main CLI's explicit build mode. It validates input and output paths, generates the synthetic texture in the output directory, prepares isolated `profile/2024` and `tmp/`, copies the local Maya 2024 `Maya.env` into the isolated profile by default, sets `MAYA_APP_DIR/TEMP/TMP`, then launches **the `mayapy` you pass**; it never auto-locates Maya and never copies user preferences:

```powershell
python -B -m cc_lab.render --build --renderer redshift `
  --mayapy "<Maya2024>/bin/mayapy.exe" `
  --out-dir "outputs/render/redshift_run"
```

- Building one renderer uses `--out-dir` directly; `--renderer all --build` creates `arnold/`, `redshift/`, `vray/` subdirectories under `--out-dir` for all render-capable renderers.
- Output locations allow only ignored `outputs/` inside the repository or a caller-specified temporary directory outside the repository. The tool refuses writing into source trees, `.git` or any existing target (`scene.ma`, `layout.json`, `build_report.json`, `synthetic_cc24.exr`, `build.log` are never overwritten).
- **Maya.env profile handling:** by default the local `Documents/maya/2024/Maya.env` is copied byte-for-byte into `<out-dir>/profile/2024/Maya.env` (the source file is read-only and never modified). Pass `--maya-env <path>` to copy an explicit local `Maya.env` instead, or `--no-maya-env` to disable copying and use the isolated profile as-is. Copy modes refuse to reuse an existing isolated `profile` directory and never overwrite an existing profile `Maya.env`; disabled mode preserves any existing profile file. Missing local or explicit `Maya.env` fails preflight with an explicit diagnostic naming `--maya-env`/`--no-maya-env`. File contents are never written to stdout/stderr, build logs, result JSON, version control or formal data; JSON records only non-sensitive metadata (`mode`, `copied`, `bytes`, `existing_preserved`). The build result also exposes `isolated_profile` and `render_environment` paths for later user-run rendering.
- If a plugin cannot load by name, explicitly pass `--plugin-path "<path-to-plugin>"`; source contains no hardcoded workstation paths. The copied local `Maya.env` supplies the local plugin/dependency paths needed by Redshift and other plugins.
- On success it writes `scene.ma`, `layout.json` (explicit metadata for subsequent 24-point extraction), `build_report.json` (plugin, ACEScg before/after readback, `file` node readback, per-tile CC attribute write order/requested/readback/verification, connection checks, renderer settings, `abortOnLicenseFail` guard, etc.) and `build.log`.
- You can also pass `cc_lab/render/maya_build.py` as an explicit Maya script to `mayapy -B` in an isolated environment: you must provide explicit `--cases`, `--texture` (ACEScg float EXR), `--texture-meta`, `--out-dir`, and point `MAYA_APP_DIR` to an existing isolated profile subdirectory inside the output directory; otherwise the script refuses to run. Using the CLI above to generate texture/directories/profile with the local `Maya.env` copy is recommended for local plugin dependencies; standalone manual invocation requires a caller-prepared isolated profile.

Scene build settings (same native attribute names and readbacks as historical implementation; plugin-specific parts are in `cc_lab/render/adapters/`):

- Maya 2024 standalone, new scene configured for OCIO `ACEScg` (`cmEnabled=True`, `renderingSpaceName="ACEScg"`, requires `ACEScg` among available input spaces), `file.colorSpace="ACEScg"`, `ignoreColorSpaceFileRules=True`.
- 32-bit float linear EXR, denoise/tonemap/post-effects/auto-exposure disabled; Arnold disconnects `defaultArnoldRenderOptions.imagers` and sets `ignoreImagers=True` if present, `defaultArnoldDriver.aiTranslator="exr"`, `halfPrecision=False`, `colorManagement=0` (Raw, if present); Redshift/V-Ray configure and read back their own settings nodes.
- Generic frame-extension naming globals `defaultRenderGlobals.putFrameBeforeExt=True`, `useFrameExt=True`, `outFormatControl=0` are set and read back before saving the scene, so Arnold/V-Ray/Redshift write `prefix.0001.exr` consistently; the build report records `frame_naming` readbacks.
- `abortOnLicenseFail=True` is written and read-back verified on all applicable native settings; Arnold's `skipLicenseCheck`/`skip_license_check`, if present, are checked read-only and any true value fails the build, **never setting them enabled**.
- All scene changes occur only in a new isolated standalone process; `maya_build.py` refuses to run inside an existing Maya session (`maya.cmds` loaded or non-batch mode) and never run these scripts against a user's active Maya session.

## 5. Local rendering and licensing

The CLI **does not** launch renderers. Build output prints commands runnable locally; replace placeholders with your local tool paths:

```powershell
# Example: non-Arnold or when Arnold batch authorization is available
& "<Maya2024>/bin/Render.exe" -r redshift -cam cc_orthoShape `
  -s 1 -e 1 -im "<out-dir>/render/redshift_raw" "<out-dir>/scene.ma"
```

- **Use the isolated profile for rendering:** before running `Render.exe`, apply the paths in the build result's `render_environment` (`MAYA_APP_DIR=<out-dir>/profile`, `TEMP`/`TMP`/`TMPDIR=<out-dir>/tmp`, `MAYA_PROJECTS_DIR=<out-dir>/project`) so Maya 2024 uses the isolated profile containing the copied local `Maya.env`. Do not overwrite or edit the local `Maya.env` and do not paste its contents into logs or reports.
- **Keep command output prefixes forward-slash:** `specs.make_plan` normalizes Windows `out_dir` values to POSIX slashes, and CLI build commands use forward-slash prefixes and scene paths. `-im` must use forward slashes (not Windows backslashes); backslashes in `-im` can trigger `unterminated string literal` in Arnold/mayabatch and corrupt the output prefix/filename.
- Use the actual camera shape from `layout.json`'s `camera.shape` (normally `cc_orthoShape1` in a newly built scene, or `cc_orthoShape` in dry-run placeholder plans).
- `-im` points to `<out-dir>/render/<renderer>_raw`; with frame naming globals set, expected output is `<out-dir>/render/<renderer>_raw.0001.exr` (or renderer-specific frame suffix if present). Inspect the render log and take the actual generated EXR if needed.
- After rendering inspect logs; if `watermark`, `failed authorization`, `could not checkout a license`, `aborting render` or similar markers appear, reject the output instead of treating it as valid pixels. Never bypass licensing by disabling checks, skipping authorization, using cracks/autoclickers or keeping watermarked results.
- The toolkit bundles/distributes no Maya, Arnold/Redshift/V-Ray plugins, OIIO or vendor plugin files; those external tools and licenses are installed locally by the user under their own terms. Scene building forbids compensation/helper nodes simulating CC; `abortOnLicenseFail=True` and unenabled license-skip attributes are read-only/read-back verified and disable no license checks.

### Arnold and official Render Sequence

Historical read-only research recorded that in some environments standard batch `Render.exe` rendering Arnold hits RLM authorization failures/watermarks, whereas within a fully licensed Maya 2024 session the official Maya **Render Sequence** (`RenderSequence` command/menu) can cleanly render the same synthetic scene. This conclusion is un-re-live-tested historical experience; actual availability depends on local Arnold license status.

If local Arnold batch aborts due to authorization failure, recommended route:

1. Build the Arnold scene per section 4 with isolated `mayapy` (`scene.ma`, `layout.json`, `build_report.json`), confirming report `abortOnLicenseFail` true, 32-bit EXR + Raw driver, disconnected `imagers` and `ignoreImagers` true, color management `ACEScg`.
2. Open that scene in local Maya 2024 and use **official Render Sequence** (official options keep `renderSequenceIgnoreLocalOverrides=0`, no local Render Setup override), output directory set to this experiment's output/temp directory. Operate only on the built synthetic scene, frame 1, single frame output.
3. Keep `abortOnLicenseFail=True`; do not disable/bypass any license checks (`skipLicenseCheck`, `skip_license_check` remain absent or FALSE); do not accept watermarked, authorization-failed or aborted outputs.
4. After rendering confirm a single 32-bit float EXR at `256x480`, logs free of fatal license/watermark markers, official output recording `Sequence rendering completed`, then extract per section 6.

`maya_build.py` only builds scenes, never launches full Maya, drives GUI or modifies user Maya sessions. Official Render Sequence hidden/automatic launch details are brittle across environments/licenses; this repository ships no fragile GUI automation and leaves this step to the user's local official Maya flow.

## 6. 24-point center extraction

```powershell
python -B -m cc_lab.render.extract `
  --exr "<rendered.exr>" `
  --metadata "<out-dir>/layout.json" `
  --oiio "<path-to-oiiotool>" `
  --output "outputs/render/redshift_run/cells.json"
```

- **Explicit metadata:** the build-generated `layout.json` must be passed; strict validation of schema, renderer (must be `render`-capable in the registry), resolution, 24-patch grid (`cols*rows == 24`, `0 < center_fraction <= 1`), tile count/id uniqueness, pixel rects within atlas bounds, etc.; rejects NaN/Infinity, duplicate cases and out-of-bounds crops.
- **EXR input:** real rendered EXR is usually compressed or 4-channel and requires explicit `--oiio <oiiotool>` (tool paths are never auto-discovered); extractor first checks format/resolution via `--info`, converts RGB to float PFM, then uses stdlib float64 accumulation for per-patch mean/population std/min/max. To avoid the historically discovered PFM large-payload rolling issue, OIIO single-pass conversion payloads above `64 MiB - 1` are rejected with guidance to reduce grid/crop.
- **Optional OIIO:** without `--oiio`, only uncompressed 32-bit float RGB OpenEXR in pure Python is supported (such as EXR produced by this toolkit's synthetic texture/offline tests); compressed EXR reports an explicit error suggesting `--oiio`. numpy is not required.
- Per-patch center crop formula matches historical data: each patch cell is divided by `round(col*tile_w/cols)`, center `center_fraction` region taken, coordinates origin at atlas top-left.
- Whole-image per-pixel finiteness check; NaN/Inf fails immediately without silent replacement. Output defaults to JSON stdout (zero-write); with `--output` only new files under `outputs/` or caller temporary directory are allowed and overwriting existing files is refused.
- Output `schema="maya_cc_render_cells_v1"`: top-level `renderer`, `exr_shape`, `resolution`, `patch_grid`, `case_ids`, `patch_ids`, `all_finite`, `max_std`, `results` (case -> sample) and flat `cells` list. Each cell includes `case_id`, `sample_id` (`patch_r{row}_c{col}`), `row`, `col`, `mean_rgb`, `std_rgb`, `max_std`, `min_rgb`, `max_rgb`, `finite`, `nan_count`, `inf_count`, `pixel_count`, `crop`, `input_rgb: null`.

## 7. Data and exit behavior

- `--dry-run` is the default, exit code 0, writes no files; `--json` prints a stable JSON plan (per-renderer node names, mode switch order, cases, layout, example build/render/extract commands and instructions); `--maya-env`/`--no-maya-env` are valid only with `--build`. Default/all dry-run fails clearly with no files when the registry has no render-capable renderer (`all` target) or when configured cases drift from `cases_file`.
- `--build` missing `--mayapy`/`--out-dir`, missing tools, missing local/explicit `Maya.env`, existing isolated profile directory, unsafe output paths, existing target files, invalid inputs, no render-capable renderer for `all`, configured cases/`cases_file` drift or non-zero/timeout `mayapy` exit all return non-zero without launching renderers; Maya.env/profile and cases-drift errors fail in preflight before writes. `mayapy` timeout or error logs are saved in output directory `build.log`.
- Invalid extraction input/metadata/EXR, non-finite pixels, OIIO failure or disallowed output paths return non-zero without writing partial JSON.
- Publishable source, cases and docs contain no workstation absolute paths, user asset paths or historical directory dependencies; cross-platform POSIX/OS path resolution works on Windows and Linux (real Maya/plugins/licenses and local tool paths are explicitly supplied by the user).

## 8. Offline tests

```powershell
python -B -m unittest discover -s tests
```

`tests/test_render.py` uses stdlib only and covers `--help`/default dry-run/JSON plan, three-renderer matched probes/controls and mode switch order, invalid case and metadata validation, synthetic float EXR read/write and deterministic texture, layout and 24-point center extraction (without OIIO), non-finite/out-of-bounds/duplicate/excess input rejection, output path safety, `maya_build` pure functions and "module imports without Maya". `tests/test_registry.py` adds temporary-config fixtures verifying lowercase/reserved-id registry rejection, predict-only prediction plus clear zero-write failure of `make_plan`/dry-run/`build all`, virtual renderer specs/cases/layout, capability filtering across CLI/models/replay, render-only build preflight, predict-only model dispatch and invalid-config failure. `tests/test_profile.py` verifies isolated profile `Maya.env` copy/override/disable/existing-profile protection/missing diagnostics, non-sensitive metadata/logs, CLI build wiring/render_environment, forward-slash path normalization in `specs.make_plan`, frame naming globals readback validation, normalized config/`cases_file` drift detection, zero-write CLI/builder drift failure and preserved custom `--cases` overrides. Tests do not invoke Maya, renderers, network or installs, and generate no artifacts inside the source tree.
