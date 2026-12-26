# Maya CC Lab Documentation

[English](README.md) | [简体中文](README_zh.md)

This repository is an independent research lab for **Color Correct mapping and measurement** across four renderers:

- Arnold `aiColorCorrect`
- Redshift `RedshiftColorCorrection` (`default` / `updated` / `xsi`)
- V-Ray `VRayColorCorrection` (`standard` / `advanced_gain` / `advanced_fstops` / `advanced_printer`)
- RenderMan `PxrColorCorrect` (Maya 2027 / RenderMan 28.0 real validation datasets for negative/HDR/extreme inputs, alpha capability and six-direction cross-render mapping; render + forward model; historical replay/evidence remain separate opt-in extensions)

The scope covers six-direction mappings, seven common parameters, native extra controls, controlled synthetic render measurements, mode conflicts, round-trip paths and boundary conditions. A separate Maya 2027 all-direction study covers all 12 directed pairs among the four CC nodes with three multi-parameter scenarios each, strict direct baseline vs bounded fitted conversion, fixed training palette, independent 400-patch regular holdout and negative/HDR stress, real renders and independent fail-closed replay; see [CROSS_CONVERSION.md](CROSS_CONVERSION.md). The product `materialConvert` at baseline `ee28f4c` is untouched and this repository does not depend on `materialConvert` at runtime. All render evidence comes from synthetic scenes and synthetic charts; no customer assets are included. The Chinese overview is [README_zh.md](../README_zh.md).

## Documentation navigation

| Document | Content |
|---|---|
| [FINDINGS.md](FINDINGS.md) | Key findings: 152-row `planned_ok` six-direction table, 48 failure causes, pure saturation controls, formulas/ranges, mode bridge, boundaries and RenderMan §10 validation/mapping |
| [RESEARCH.md](RESEARCH.md) | Completed evidence, pending product decisions/remaining research, reproduction workflows and steps for evaluating new renderer versions |
| [DATA.md](DATA.md) | Fields, sources, evidence levels and update workflow of curated CSV/JSON files under `data/`, plus real RenderMan Maya 2027 validation data under `data/render/` |
| [SCORING.md](SCORING.md) | Scoring definitions, threshold, CLI and offline verification for `cc_lab.score` / `cc_lab.replay`, plus independent RenderMan `--renderman` validation replay |
| [MODELS.md](MODELS.md) | Optional numpy forward models for the four CC nodes, formulas, order, validated envelopes and distinction between prediction and measurement |
| [RENDERING.md](RENDERING.md) | `cc_lab.render` safe offline dry-run, synthetic probe grids, real Maya render steps and limitations (including RenderMan Maya 2027 validation) |
| [INTEGRATION.md](INTEGRATION.md) | Renderer registry configuration, capabilities, alpha/model/adapter registration and how to add render-only or predict-only renderers |
| [ARCHIVE.md](ARCHIVE.md) | Local `.local/archive/` subset and inventory verification, offline storage/migration notes |
| [CROSS_CONVERSION.md](CROSS_CONVERSION.md) | Maya 2027 all-direction (12 directed pairs) real-render study: three multi-parameter scenarios per direction, strict direct baseline vs fitted conversion, fixed palettes/holdout400/negative/HDR, controls/licenses/cameras, unified measured metrics, worst samples, failure analysis and independent replay |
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
python -B -m cc_lab.render --maya-version 2027 --renderer renderman --json
python -B -m cc_lab.renderman_validation
python -B -m cc_lab.cross_validation
python -B -m cc_lab.cross_scoring --json
python -B tools/export_evidence.py --archive .local/archive --out outputs/export
python -B tools/export_evidence.py --archive .local/archive --out outputs/export --renderman
```

- Unit tests do not require Maya, renderers, network, numpy or `.local/archive`; model tests are skipped by convention when numpy is absent.
- `cc_lab.replay --archive .local/archive` offline recomputes 24-patch chart and 400-patch regular results for all 152 production `planned_ok` unique links and compares direction totals plus 104 pass/48 fail; `--renderman` appends an independent `renderman_validation` section while historical fields remain identical. `cc_lab.renderman_validation` validates/replays the tracked RenderMan seven datasets and all 42 real cross-render mapping links (34 mapped pass/8 rejected fail) without the archive and fails closed on tampering. `cc_lab.cross_validation` independently validates/replays the 12-direction Maya 2027 study under `data/render/cc_cross_*` (216 measured links, controls, conditions and 72 separate theory-training links); `cc_lab.cross_scoring --json` recomputes its measured summary offline. See [CROSS_CONVERSION.md](CROSS_CONVERSION.md).
- `tools/export_evidence.py` reads `.local/archive` read-only and defaults to ignored `outputs/export`; it never writes `data/`, source or the archive. With `--renderman`, historical files and `manifest.json` remain byte-identical and two independent RenderMan validation files are added.
- `cc_lab.render --dry-run` is the safe default mode: it prints only synthetic probe and native node plans and never launches Maya; `--maya-version 2024|2027` (default `2024`) scopes auto-resolution of Windows `mayapy.exe`, `Render.exe`, `Documents/maya/<version>/Maya.env`, isolated `profile/<version>` and Arnold `maya<version>/bin/oiiotool.exe`, with explicit `--mayapy`/`--render-exe`/`--maya-env`/`--no-maya-env`/`--oiio` overrides and no cross-version fallback. Real builds use target-version `mayapy` and an isolated profile prepared by the CLI; the version-matched local `Maya.env` is copied into that profile by default (`--maya-env <path>` override, `--no-maya-env` disable, protected source/existing profile, content never logged), actual Maya version is verified at startup and recorded, and later `Render.exe`/extraction runs use version-resolved commands, `render_environment` paths and version-scoped OIIO (extraction follows `layout.maya_version` when `--maya-version` is omitted, defaults to 2024 only for legacy layouts lacking it, and rejects explicit version conflicts before EXR read/output write; explicit `--oiio` does not change the version source); see [RENDERING.md](RENDERING.md).
- `cc_lab.models.predict(renderer, rgb, attrs=None, *, alpha=None)` returns `(N, 3)` as an optional numpy forward model for predictions only, not measurement acceptance; dependency in [requirements-models.txt](../requirements-models.txt). RenderMan also exports `texture_transfer` for the measured half-float texture path; `cc_lab.renderman_conversion` provides six-direction parameter conversion formulas/rejection reasons.
- Renderer specs and capabilities are configuration-driven through [config/renderers.json](../config/renderers.json); registry keys/ids must be lowercase (`all` reserved); `CC_LAB_RENDERERS_CONFIG` can load an alternate registry. `render`, `predict`, `replay` and `evidence` capabilities filter CLI/model/replay/export entry points; predict-only registries still predict but all-target plan/build fail clearly without writes, and default dry-run/build enforce configured cases vs `cases_file` normalized consistency (drift fails before writes); see [INTEGRATION.md](INTEGRATION.md) and [RENDERING.md](RENDERING.md).

## Reproduction and evaluating new renderer versions

- A compact checkout can run `python -B -m unittest discover -s tests` and `python -B -m cc_lab.score examples/saturation.json` without the archive, Maya or network.
- Raw render verification uses `python -B -m cc_lab.replay --archive .local/archive`; rebuilding curated data uses `python -B tools/export_evidence.py --archive .local/archive --out outputs/export`. Both read the archive only, write only generated ignored directories and fail closed on corrupt/missing/non-finite data.
- When evaluating new Maya/plugin versions, use `python -B -m cc_lab.render --dry-run --maya-version <version>` to prepare synthetic probes; real building uses target-version `mayapy` (auto-resolved or explicit override) and an isolated profile; score unclamped raw linear ACEScg cells with the same inclusive `MaxAE <= 0.05` rule; re-check model residuals and boundaries with `cc_lab.models`; regression-check pure saturation, Redshift `default`/`updated`, gamma/gain guards, clamps and extra controls; make a reviewed product decision last. Detailed steps are in [RESEARCH.md](RESEARCH.md); never overwrite the archive or silently relax thresholds.
- New renderer ids are added by configuration plus an adapter or model; see [INTEGRATION.md](INTEGRATION.md) and the virtual-renderer regression tests in [tests/test_registry.py](../tests/test_registry.py); RenderMan real-data/model/alpha/conversion/camera/replay-extension tests are in [tests/test_renderman.py](../tests/test_renderman.py).
- RenderMan Maya 2027 real validation data (`data/render/renderman_maya2027_*.json` and `{arnold,redshift,vray}_maya2027_mapping_cells.json`) documents its own conditions, NCR non-commercial scope, RIS settings, texture-transfer model, camera calibration, alpha capability, limit probes, six-direction real scores (42 links: 34 mapped pass/8 rejected fail) and blockers/failures; it is separate from the three-node historical archive evidence and its historical replay/evidence outputs, with opt-in `--renderman` extension.

## Minimal directory structure

```text
README.md                 English overview and documentation entry (README_zh.md is Chinese)
docs/                     Bilingual documentation (this file is the English entry; README_zh.md is Chinese)
cc_lab/                   stdlib scoring/replay, optional numpy models, offline render dry-run toolkit
cc_lab/renderman_conversion.py six-direction RenderMan↔Arnold/Redshift/V-Ray parameter conversion formulas and rejection reasons
cc_lab/renderman_validation.py independent stdlib validation/replay of RenderMan real datasets and cross-render links
cc_lab/render/adapters/   Plugin-specific Maya operations for building synthetic scenes (including camera calibration)
cc_lab/render/maya_version.py Maya 2024/2027 version parsing and version-scoped Windows path resolution
cc_lab/render/profile.py  Isolated Maya 2024/2027 profile/Maya.env copy and render-environment helpers
cc_lab/registry.py        Renderer registry loader, capability queries and model/adapter lookup
config/                   Registry JSON and per-renderer specs
data/                     Curated mapping matrix, parameter compatibility, native attributes, 152 production links, caveats/manifest, render cases and RenderMan Maya 2027 validation data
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
- **RenderMan Maya 2027 real validation (separate from 152-link history):** 7 tracked real datasets (configured 3, semantics 14, masks 7, negative/HDR boundary 17, extreme half-float 3, limit probe 4, RGBA alpha 3); `texture_transfer` half-float saturation/rounding explains bypass to `4.2e-9` relative and model residuals `4.68e-8`/`5.12e-5`/`1.10e-7`/`7.74e-4`/`4.87e-7`/`2.45e-8` (zero pivot modeled `2.38e-7`; `gamma<=0` HDR overflow unmodeled, raises `ValueError`); alpha capability false (no channel/ports, varying file alpha no effect); six-direction real cross-render mapping 42 links = 34 mapped pass / 8 rejected fail (`0.00074` max mapped MaxAE; rejected saturation/contrast controls fail); NCR non-commercial scope verified; independent validation/replay/export preserves historical 104/48 baseline.

Detailed tables, formulas, gamma range guards and reporting semantics are in [FINDINGS.md](FINDINGS.md).

## Compact checkout and local historical archive

- **Git keeps compact content only:** code, docs, tests, examples, configuration and small curated data. Raw renders, Maya profiles, logs, dumps, secrets and large binaries/archives are excluded, with `.gitignore` guards.
- **`.local/` is always ignored and local-only:** `.local/archive/` is a read-only historical subset of the old research tree kept for `replay`/export verification; `.local/archive-inventory.json` records file sizes and SHA-256 for that subset, generated by local workflows. Published files contain no machine absolute paths, customer asset names or secrets.
- **Compact checkout works independently:** reading docs, using `data/`, running `unittest`, `cc_lab.score examples/saturation.json` and `cc_lab.renderman_validation` do not need `.local/archive`. Only `cc_lab.replay --archive .local/archive` and `tools/export_evidence.py --archive .local/archive` need it; their RenderMan `--renderman` extensions add independent artifacts from tracked `data/render/` while leaving the historical baseline unchanged.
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
