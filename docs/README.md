# Maya CC Lab Documentation

[English](README.md) | [简体中文](README_zh.md)

This repository is an independent research lab for **Color Correct mapping and measurement** across three renderers:

- Arnold `aiColorCorrect`
- Redshift `RedshiftColorCorrection` (`default` / `updated` / `xsi`)
- V-Ray `VRayColorCorrection` (`standard` / `advanced_gain` / `advanced_fstops` / `advanced_printer`)

The scope covers six-direction mappings, seven common parameters, native extra controls, controlled synthetic render measurements, mode conflicts, round-trip paths and boundary conditions. The product `materialConvert` at baseline `ee28f4c` is untouched and this repository does not depend on `materialConvert` at runtime. All render evidence comes from synthetic scenes and synthetic charts; no customer assets are included. The Chinese overview is [README_zh.md](../README_zh.md).

## Documentation navigation

| Document | Content |
|---|---|
| [FINDINGS.md](FINDINGS.md) | Key findings: 152-row `planned_ok` six-direction table, 48 failure causes, pure saturation controls, formulas/ranges, mode bridge and boundaries |
| [RESEARCH.md](RESEARCH.md) | Completed evidence, pending product decisions/remaining research, reproduction workflows and steps for evaluating new renderer versions |
| [DATA.md](DATA.md) | Fields, sources, evidence levels and update workflow of curated CSV/JSON files under `data/` |
| [SCORING.md](SCORING.md) | Scoring definitions, threshold, CLI and offline verification for `cc_lab.score` / `cc_lab.replay` |
| [MODELS.md](MODELS.md) | Optional numpy forward models for the three CC nodes, formulas, order, validated envelopes and distinction between prediction and measurement |
| [RENDERING.md](RENDERING.md) | `cc_lab.render` safe offline dry-run, synthetic probe grids, real Maya render steps and limitations |
| [INTEGRATION.md](INTEGRATION.md) | Renderer registry configuration, capabilities, alpha/model/adapter registration and how to add render-only or predict-only renderers |
| [ARCHIVE.md](ARCHIVE.md) | Local `.local/archive/` subset and inventory verification, offline storage/migration notes |
| [evidence/sources.md](../evidence/sources.md) | Vendor documentation links, falsifiable hypotheses and measurement boundaries |

## Quick start

Run from the repository root with PowerShell or POSIX shell; commands use English Python and `-B` avoids bytecode writes:

```powershell
python -B -m unittest discover -s tests
python -B -m cc_lab.score --help
python -B -m cc_lab.score examples/saturation.json
python -B -m cc_lab.replay --archive .local/archive
python -B -m cc_lab.render --help
python -B -m cc_lab.render --dry-run
python -B tools/export_evidence.py --archive .local/archive --out outputs/export
```

- Unit tests do not require Maya, renderers, network, numpy or `.local/archive`; model tests are skipped by convention when numpy is absent.
- `cc_lab.replay --archive .local/archive` offline recomputes 24-patch chart and 400-patch regular results for all 152 production `planned_ok` unique links and compares direction totals plus 104 pass/48 fail.
- `tools/export_evidence.py` reads `.local/archive` read-only and defaults to ignored `outputs/export`; it never writes `data/`, source or the archive.
- `cc_lab.render --dry-run` is the safe default mode: it prints only synthetic probe and native node plans and never launches Maya; `--maya-version 2024|2027` (default `2024`) scopes auto-resolution of Windows `mayapy.exe`, `Render.exe`, `Documents/maya/<version>/Maya.env`, isolated `profile/<version>` and Arnold `maya<version>/bin/oiiotool.exe`, with explicit `--mayapy`/`--render-exe`/`--maya-env`/`--no-maya-env`/`--oiio` overrides and no cross-version fallback. Real builds use target-version `mayapy` and an isolated profile prepared by the CLI; the version-matched local `Maya.env` is copied into that profile by default (`--maya-env <path>` override, `--no-maya-env` disable, protected source/existing profile, content never logged), actual Maya version is verified at startup and recorded, and later `Render.exe`/extraction runs use version-resolved commands, `render_environment` paths and version-scoped OIIO (extraction follows `layout.maya_version` when `--maya-version` is omitted, defaults to 2024 only for legacy layouts lacking it, and rejects explicit version conflicts before EXR read/output write; explicit `--oiio` does not change the version source); see [RENDERING.md](RENDERING.md).
- `cc_lab.models.predict(renderer, rgb, attrs=None, *, alpha=None)` returns `(N, 3)` as an optional numpy forward model for predictions only, not measurement acceptance; dependency in [requirements-models.txt](../requirements-models.txt).
- Renderer specs and capabilities are configuration-driven through [config/renderers.json](../config/renderers.json); registry keys/ids must be lowercase (`all` reserved); `CC_LAB_RENDERERS_CONFIG` can load an alternate registry. `render`, `predict`, `replay` and `evidence` capabilities filter CLI/model/replay/export entry points; predict-only registries still predict but all-target plan/build fail clearly without writes, and default dry-run/build enforce configured cases vs `cases_file` normalized consistency (drift fails before writes); see [INTEGRATION.md](INTEGRATION.md) and [RENDERING.md](RENDERING.md).

## Reproduction and evaluating new renderer versions

- A compact checkout can run `python -B -m unittest discover -s tests` and `python -B -m cc_lab.score examples/saturation.json` without the archive, Maya or network.
- Raw render verification uses `python -B -m cc_lab.replay --archive .local/archive`; rebuilding curated data uses `python -B tools/export_evidence.py --archive .local/archive --out outputs/export`. Both read the archive only, write only generated ignored directories and fail closed on corrupt/missing/non-finite data.
- When evaluating new Maya/plugin versions, use `python -B -m cc_lab.render --dry-run --maya-version <version>` to prepare synthetic probes; real building uses target-version `mayapy` (auto-resolved or explicit override) and an isolated profile; score unclamped raw linear ACEScg cells with the same inclusive `MaxAE <= 0.05` rule; re-check model residuals and boundaries with `cc_lab.models`; regression-check pure saturation, Redshift `default`/`updated`, gamma/gain guards, clamps and extra controls; make a reviewed product decision last. Detailed steps are in [RESEARCH.md](RESEARCH.md); never overwrite the archive or silently relax thresholds.
- New renderer ids are added by configuration plus an adapter or model; see [INTEGRATION.md](INTEGRATION.md) and the virtual-renderer regression tests in [tests/test_registry.py](../tests/test_registry.py).

## Minimal directory structure

```text
README.md                 English overview and documentation entry (README_zh.md is Chinese)
docs/                     Bilingual documentation (this file is the English entry; README_zh.md is Chinese)
cc_lab/                   stdlib scoring/replay, optional numpy models, offline render dry-run toolkit
cc_lab/render/adapters/   Plugin-specific Maya operations for building synthetic scenes
cc_lab/render/maya_version.py Maya 2024/2027 version parsing and version-scoped Windows path resolution
cc_lab/render/profile.py  Isolated Maya 2024/2027 profile/Maya.env copy and render-environment helpers
cc_lab/registry.py        Renderer registry loader, capability queries and model/adapter lookup
config/                   Registry JSON and per-renderer specs
data/                     Curated mapping matrix, parameter compatibility, native attributes, 152 production links, caveats/manifest and render cases
examples/saturation.json  Minimal input sample for cc_lab.score
tools/export_evidence.py  Reproducible export of curated data from the local historical archive
tests/                    Standard unittest suite (including virtual renderer extension tests)
evidence/sources.md       Vetted vendor documentation links and evidence boundaries (sources_zh.md is Chinese)
outputs/                  Generated temporary/test results (ignored)
.local/archive/           Local-only read-only historical research subset (ignored)
.local/archive-inventory.json  Size and SHA-256 inventory of that subset (local only)
```

## Key findings summary

- **Acceptance rule:** per-channel absolute error on unrounded scene-linear ACEScg patch-mean RGB (`mean_rgb`); **`MaxAE <= 0.05` inclusive passes**; HDR and negative datasets are reported separately and not mixed into the 24-patch chart/400 regular main table.
- **152 production `planned_ok` links:** 24-patch chart passes 111/152; 400 regular passes 104/152; both pass **104**, at least one fails **48**. This is a selected production-audit slice, not an overall user failure rate.
- **48 failures:** `rs_legacy_hsl_level` 24, negative-parameter guard gaps 14 (negative gain 6 + negative offset/brightness 8), `contrast_negative_clamp` 6, threshold boundary `contrast_clamp_marginal_tolerance` 4 (`MaxAE=0.05000000074505806`). Semantic differences 30 + guard gaps 14 + numeric boundary 4; the strict rule still records 48 failures.
- **Pure saturation (A/RS S=0.7, L=2 vs V-Ray):** direct raw render controls fail for both A→V and RS updated→V (about `0.186/0.292` on 24 chart/400 regular), while only RS updated→Arnold passes (`0.0058/0.00087`). V-Ray `midpoint_scale` and Arnold/RS `hsv_scale` use different pivots; keep rejection and do not add compensation nodes.
- **48 ordered mode pairs:** each pair has at least one empirical probe (38 pairs with primary rescore conversion links + 10 with controlled native `level`-only modebridge supplements); this **does not mean** all parameters/inputs are supported. The 10 modebridge cells only performed `level` scalar gain comparison on the tested grid and are `not_representable_all_cases_maxAE_gt_0p05` overall, not a production support claim.

Detailed tables, formulas, gamma range guards and reporting semantics are in [FINDINGS.md](FINDINGS.md).

## Compact checkout and local historical archive

- **Git keeps compact content only:** code, docs, tests, examples, configuration and small curated data. Raw renders, Maya profiles, logs, dumps, secrets and large binaries/archives are excluded, with `.gitignore` guards.
- **`.local/` is always ignored and local-only:** `.local/archive/` is a read-only historical subset of the old research tree kept for `replay`/export verification; `.local/archive-inventory.json` records file sizes and SHA-256 for that subset, generated by local workflows. Published files contain no machine absolute paths, customer asset names or secrets.
- **Compact checkout works independently:** reading docs, using `data/`, running `unittest` and `cc_lab.score examples/saturation.json` do not need `.local/archive`. Only `cc_lab.replay --archive .local/archive` and `tools/export_evidence.py --archive .local/archive` need it.
- **Archive is read-only:** all regenerated outputs go only to ignored `outputs/` or caller temporary locations; never overwrite source, `data/` or the archive. Old scripts in the archive are research data only, not executed as entry points of this repository.

## Recommended reading path

- Understand findings and decisions quickly: this file → [FINDINGS.md](FINDINGS.md) → [data/production.csv](../data/production.csv).
- Verify numbers: [SCORING.md](SCORING.md) → `python -B -m cc_lab.replay --archive .local/archive`.
- Check mapping/parameters/native attributes: [DATA.md](DATA.md) → `data/mapping.csv`, `data/compatibility.csv`, `data/native.json`.
- Formulas and boundaries: [MODELS.md](MODELS.md) → the formula and limitations sections of [FINDINGS.md](FINDINGS.md).
- New renderer/version verification: [RENDERING.md](RENDERING.md) → the "evaluating new renderer versions" workflow in [RESEARCH.md](RESEARCH.md).
- Extend renderer registration/model/adapter: [INTEGRATION.md](INTEGRATION.md) → [config/renderers.json](../config/renderers.json).

## Boundaries and licensing

- All conclusions cover only tested synthetic scenes, synthetic charts and declared parameter envelopes; no customer scenes/assets were used, customer render pipeline color management or sampling noise was not verified, and real material opacity/coverage alpha compositing paths are not covered.
- Missing/failed/quarantined renders never count as passing; untested combinations are explicitly listed as unverified/unsupported rather than "tested failures".
- This repository asserts no license; external vendor documentation and links are in [evidence/sources.md](../evidence/sources.md) and remain subject to their own terms.
