# Renderer Configuration and Integration

[English](INTEGRATION.md) | [简体中文](INTEGRATION_zh.md)

This guide describes how renderer definitions are registered, how capabilities filter tools, and how to add a new renderer through configuration plus a Maya adapter and/or a prediction model without changing core modules. The default registry is [config/renderers.json](../config/renderers.json); loader and capability queries live in [cc_lab/registry.py](../cc_lab/registry.py). For the existing render pipeline see [RENDERING.md](RENDERING.md), and for forward-model equations see [MODELS.md](MODELS.md).

## 1. Registry layout

`config/renderers.json` lists renderer ids in order and points to one JSON spec per renderer:

```json
{
  "schema": "maya_cc_renderer_registry_v1",
  "render_data_dir": "data/render",
  "renderers": {
    "arnold": "renderers/arnold.json",
    "redshift": "renderers/redshift.json",
    "vray": "renderers/vray.json"
  }
}
```

- Renderer config paths are relative to the `config/` directory; `render_data_dir` and each renderer's `cases_file` are relative to the project root (the parent of `config/`). Absolute paths, `..` traversal and backslashes are rejected.
- Registry keys and each spec `id` must be lowercase matching `[a-z0-9][a-z0-9_.-]{0,63}`; the CLI reserved word `all` is rejected for both. Built-in forward-model calls keep their existing case/whitespace normalization compatibility.
- Set the environment variable `CC_LAB_RENDERERS_CONFIG` to a registry JSON path to load an alternate configuration in a fresh process (used by local extensions and the virtual-renderer tests). `cc_lab.registry.load_registry(path)` loads an explicit file; `cc_lab.registry.clear_cache()` drops cached registries.
- Duplicate JSON keys, non-finite constants, unknown capability keys, duplicate ids and missing required fields fail closed with `RegistryError`.

## 2. Capabilities and filtering

Each renderer spec declares boolean capabilities:

```json
"capabilities": {"render": true, "predict": true, "replay": true, "evidence": true}
```

| Capability | Meaning | Consumers |
|---|---|---|
| `render` | Offline planning, layout/extraction, scene builder and Maya adapter are available | `cc_lab.render` CLI choices/dry-run/build, `cc_lab.render.specs`, `cc_lab.render.maya_build`, `cc_lab.render.extract` layout validation |
| `predict` | A forward-model callable is registered | `cc_lab.models.predict`, `cc_lab.models.SUPPORTED_RENDERERS` |
| `replay` | Renderer ids are accepted by historical replay | `cc_lab.replay` manifest/reference validation |
| `evidence` | Renderer participates in native evidence export | `tools/export_evidence.py` native registry selection |

The default registry enables all four capabilities for `arnold`, `redshift` and `vray`. A render-only renderer can enable only `render`; a predict-only renderer can enable only `predict`. `cc_lab.render.specs.RENDERERS` and `RENDERER_SPECS` expose only `render` entries; `cc_lab.models.SUPPORTED_RENDERERS` exposes only `predict` entries. Accounting for historical scope, a renderer without `replay` or `evidence` is excluded from those workflows even if it is renderable or predictable. When the active registry has predict-capable entries but no `render`-capable renderer, `cc_lab.models.predict` still works; `specs.make_plan("all")`, default/all CLI dry-run and `--build --renderer all` fail clearly with an error naming the missing render capability and write no files/directories.

## 3. Renderer spec fields

Each `config/renderers/<id>.json` has `schema` `maya_cc_renderer_spec_v1`, an `id` matching the registry key, `display_name`, `capabilities` and `alpha`:

- `alpha`: required object with boolean `supported` and optional `default` string describing the implicit alpha convention (for V-Ray: `{"supported": true, "default": "rec601_luma"}`; Arnold/Redshift: `{"supported": false}`). `cc_lab.models.predict(..., alpha=...)` rejects non-`None` alpha for renderers without alpha support and forwards alpha to the model function for alpha-supporting renderers.
- When `render` is enabled the spec supplies `plugin`, `cc_node`, `material_node`, `cc_input`, `cc_output`, `material_input`, `material_output`, `mode_priority` (write order for mode switches), `neutral`, `probe`, `matched_semantics`, `experiment`, `cases_file` and `adapter`:
  - `experiment.cases` contains exactly three entries with kinds `bypass`, `neutral`, `probe`; each entry has `id`, `kind`, `role` (`control` for bypass/neutral, `probe` for probe) and `note`. `cases_for_renderer()` and dry-run plans use these configured ids, roles and notes; bundled render case files in `data/render/cases_<id>.json` use the same ids and attrs. Default dry-run and build paths enforce normalized consistency between the configured cases and `cases_file` (case count, IDs/order, bypass flags and attribute keys/values); any drift fails clearly before build writes. Explicit `--cases` overrides stay supported for custom cases and bypass the configured-file comparison, and default results stay unchanged when config/file are consistent.
  - `adapter` is `{"module": "..."}` naming an importable Maya adapter module (see section 5).
- When `predict` is enabled the spec supplies `model` `{"module": "...", "function": "predict"}` naming an importable prediction callable; the function accepts `(rgb, attrs=None)` or, when alpha is supported, `(rgb, attrs=None, alpha=None)` and returns an `(N, 3)` float array.
- When `evidence` is enabled the spec supplies `native_export` `{"attribute_count": N}`; the native node type is taken from `cc_node`, which must be declared. `native_export` coordinates must match the historical native registry export.

The three default specs preserve the historical node names, plugins and probe semantics:

| Renderer | Plugin | CC node (input → output) | Material node (input → output) | Mode priority |
|---|---|---|---|---|
| `arnold` | `mtoa` | `aiColorCorrect` (`input` → `outColor`) | `aiFlat` (`color` → `outColor`) | none |
| `redshift` | `redshift4maya` | `RedshiftColorCorrection` (`input` → `outColor`) | `RedshiftMaterial` (`emission_color` → `outColor`) | `xsiMode`, `updatedMode` |
| `vray` | `vrayformaya` | `VRayColorCorrection` (`texture_map` → `outColor`) | `VRayLightMtl` (`color` → `outColor`) | `lightness_mode`, `adv_exposure_mode` |

## 4. Model registration

The independent mathematical models remain in `cc_lab/models/arnold.py`, `redshift.py` and `vray.py`. `cc_lab/models/__init__.py` no longer hardcodes a renderer table: it resolves the renderer id through the registry, checks `predict` capability and alpha support, then imports the configured module and calls the callable. A predict-only spec needs no renderer node fields or Maya adapter:

```json
{
  "schema": "maya_cc_renderer_spec_v1",
  "id": "my_predictor",
  "capabilities": {"predict": true},
  "alpha": {"supported": false},
  "model": {"module": "my_package.model", "function": "predict"}
}
```

Model functions own their equations and attribute defaults; configuration controls registration, id resolution, alpha capability and capability filtering. Historical reference samples in `cc_lab/models/reference_cases.json` are unchanged.

## 5. Maya adapter registration

Generic scene building stays in `cc_lab/render/maya_build.py`; plugin-specific Maya operations live in [cc_lab/render/adapters/](../cc_lab/render/adapters/). An adapter module must be importable without Maya (import `maya` only inside functions called during a build) and define:

- `create_material(cmds, key, spec) -> (material, input_attr, output_attr, readback)`: creates the configured `spec["material_node"]` with `cmds.shadingNode`, validates configured material ports and returns readback data.
- `configure_renderer(cmds, mel, width, height) -> settings_report`: configures plugin/render settings and returns the build report dictionary; it must leave `abortOnLicenseFail` verification data available.
- optional `prepare_scene(cmds, mel, report) -> None`: plugin initialization before scene nodes (Arnold `mtoa.core.createOptions` and imager disconnect set `report["arnold_imagers"]`).
- optional `license_guard(settings_report) -> value`: default reads `settings_report["settings_readback"]["abortOnLicenseFail"]`; adapters with a nested guard (Arnold) override it.

The generic builder queries the registry for specs and adapters, calls `adapter.create_material`, `configure_renderer` and optional `prepare_scene`/`license_guard`, and retains the historical public wrapper names `configure_arnold`, `configure_redshift`, `configure_vray`, `disconnect_arnold_imagers`, `create_unlit_material` as thin delegations to adapters. The CLI build entry supports Maya 2024 (default) and 2027 via `--maya-version`: it resolves version-scoped Windows `mayapy.exe`/`Render.exe`, default `Documents/maya/<version>/Maya.env`, isolated `profile/<version>` and Arnold `maya<version>/bin/oiiotool.exe` (explicit `--mayapy`, `--render-exe`, `--maya-env`, `--no-maya-env` and `--oiio` overrides retained, no cross-version fallback), prepares the isolated versioned profile with the version-matched `Maya.env` copy by default (protected source/existing profile), verifies the running Maya version at builder startup and records target/actual versions, exposes version-resolved commands and `render_environment` for later user-run `Render.exe`, normalizes command output prefixes to forward slashes, and sets frame naming globals so all renderers write `prefix.0001.exr`; see [RENDERING.md](RENDERING.md).

## 6. Adding a renderer

1. Add `config/renderers/<id>.json` with `id`, `capabilities`, `alpha`, and either render fields with `adapter` or predict fields with `model` (or both). Add `cases_file` under `data/render/` when render is enabled.
2. Register the id in `config/renderers.json` and keep its order.
3. For `render`: add an importable adapter module implementing the interface in section 5. For `predict`: add an importable model module/function accepting `(rgb, attrs=None[, alpha=None])` and returning an `(N, 3)` result.
4. Keep `replay` and `evidence` disabled unless the renderer has matching historical evidence and native-registry data; enabling `evidence` requires `native_export.attribute_count`.
5. Verify with `python -B -m unittest discover -s tests` (including virtual-renderer fixtures in `tests/test_registry.py`) and check that dry-run output, capability filters and error paths behave as intended.

## 7. Compatibility and boundaries

- Public entry points keep their names and return shapes: `cc_lab.render.RENDERERS`, `cc_lab.render.RENDERER_SPECS`, `cases_for_renderer`, `make_plan`, `cc_lab.models.predict`, `cc_lab.models.SUPPORTED_RENDERERS`, `cc_lab.replay.replay` and `cc_lab.score.score_fixture`.
- Default dry-run plans, replay summaries, scoring reports, model reference tolerances, curated data files and exported evidence remain compatible in structure and semantics with the pre-extension behavior (default dry-run plans add version metadata fields `maya_version`/`maya_tools` and versioned commands); the default registry preserves the three historical renderers and their probe/control semantics. `make_plan` and profile helpers keep their legacy 2024-default signatures and return shapes.
- Replay manifest/status/dataset constants and evidence-export source paths/baseline/counts remain historical scope; capability filtering only narrows which renderer ids are accepted/exported. Do not add arbitrary non-historical ids to replay/evidence without matching evidence.
- This toolkit never launches Maya or renderers by itself; real builds still use a user-controlled version-scoped `mayapy` (auto-resolved from the local installation for `--maya-version` or explicit `--mayapy` override) and an isolated profile as described in [RENDERING.md](RENDERING.md).
