# Maya CC Lab

[English](README.md) | [简体中文](README_zh.md)

Independent research repository for **Color Correction mapping and measurement** across four Maya shading nodes:

- Arnold `aiColorCorrect`
- Redshift `RedshiftColorCorrection` (`default`/`updated`/`xsi`)
- V-Ray `VRayColorCorrection` (`standard`/`advanced_gain`/`advanced_fstops`/`advanced_printer`)
- RenderMan `PxrColorCorrect` (Maya 2027 / RenderMan 28.0 real validation datasets for negative/HDR/extreme inputs, alpha capability and six-direction cross-render mapping; render + forward model support; historical replay/evidence remain separate opt-in extensions)

This is a standalone research lab. The product `materialConvert` at baseline `ee28f4c` is untouched and is **not a runtime dependency**. The repository contains compact curated data, portable Python tools and bilingual research documentation. All render evidence comes from synthetic scenes and synthetic charts/palettes; no customer scenes or assets are included. A separate Maya 2027 all-direction study covers all **12 directed pairs** among the four CC nodes (3 multi-parameter scenarios per direction including order conflicts and difficult-parameter compensation, strict direct baseline vs fitted conversion, fixed training palette, independent 400-patch regular holdout and negative/HDR stress sets, real renders and independent replay); see [docs/CROSS_CONVERSION.md](docs/CROSS_CONVERSION.md).

Renderer definitions (IDs, plugin, CC/material node I/O, experiment cases, alpha support, render/predict/replay/evidence capabilities, model and Maya adapter references) are configuration-driven through [config/renderers.json](config/renderers.json) and `config/renderers/*.json`; see [docs/INTEGRATION.md](docs/INTEGRATION.md) for the extension contract.

## Documentation

- [Documentation index](docs/README.md) ([中文](docs/README_zh.md))
- [Key findings](docs/FINDINGS.md) ([中文](docs/FINDINGS_zh.md))
- [Research status, open questions and reproduction](docs/RESEARCH.md) ([中文](docs/RESEARCH_zh.md))
- [Data guide](docs/DATA.md) ([中文](docs/DATA_zh.md))
- [Scoring and replay](docs/SCORING.md) ([中文](docs/SCORING_zh.md))
- [Forward models](docs/MODELS.md) ([中文](docs/MODELS_zh.md))
- [Render experiment toolkit](docs/RENDERING.md) ([中文](docs/RENDERING_zh.md))
- [Renderer configuration and integration](docs/INTEGRATION.md) ([中文](docs/INTEGRATION_zh.md))
- [Archive integrity and offline migration](docs/ARCHIVE.md) ([中文](docs/ARCHIVE_zh.md))
- [All-direction conversion study (Maya 2027, 12 directed pairs)](docs/CROSS_CONVERSION.md) ([中文](docs/CROSS_CONVERSION_zh.md))
- [Vendor sources and evidence boundaries](evidence/sources.md) ([中文](evidence/sources_zh.md))

## Key findings at a glance

- **Acceptance rule:** per-patch, per-channel absolute error on unrounded scene-linear ACEScg patch-mean RGB (`mean_rgb`); `MaxAE <= 0.05` inclusive. Values above `0.05` are strictly greater; no evaluation-side clamping.
- **Production `planned_ok` audit (24-patch chart + 400-patch regular):** 152 unique directed links. Chart passes 111/152; 400 regular passes 104/152; both pass **104**, at least one fails **48**. This is a selected production-audit slice, not an overall user failure rate; HDR and negative datasets are reported separately.
- **48 failures:** 24 `rs_legacy_hsl_level` (Redshift `default` legacy `level` treated as linear gain), 14 negative-parameter guard gaps (6 negative gain + 8 negative offset/brightness), 6 `contrast_negative_clamp` (V-Ray clamps negative output to 0, Arnold keeps it), and 4 `contrast_clamp_marginal_tolerance` (`MaxAE = 0.05000000074505806`). The strict result remains 48 failures.
- **Pure saturation A/RS S=0.7, L=2 vs V-Ray:** direct raw controls fail in both directions (`0.186/0.292` chart/regular) because V-Ray uses a midpoint pivot while Arnold/Redshift-updated use HSV `V=max`. Only Redshift-updated → Arnold passes (`0.0058/0.00087`). Keep the algorithm-mismatch rejection; no compensation nodes.
- **48 ordered mode pairs:** every pair has at least one empirical probe (38 with rescore conversion links + 10 controlled native `level`-only modebridge probes). This is coverage of *some* tested grids, **not** a claim that all pairs support all parameters or all inputs; the 10 modebridge pairs are not representable over all tested cases and are not production mappings.
- **RenderMan `PxrColorCorrect` (Maya 2027, RenderMan 28.0, NCR non-commercial scope verified):** real renders use plain `PxrColorCorrect` (`inputRGB -> resultRGB`) into `PxrConstant` (`emitColor -> outColor`) with no helper nodes, RIS 1 sample, ACEScg, and a valid non-commercial RfM license; no watermark/license/abort markers were observed. Seven real datasets under `data/render/renderman_maya2027_*` cover configured controls/probe (bypass/neutral agree `4.49e-8`; probe vs `S=.7`, 2x gain `2.34e-4`), 14 semantics cases, 7 masks, 17 negative/mixed-sign/HDR boundary cases, 3 extreme half-float overflow/underflow cases, 4 limit-probe cases and 3 RGBA alpha-probe cases. RfM converts the `240x160` source EXR to a `256x256` half-float mipmapped `.tex`; bypass renders match explicit `texture_transfer` (saturate `±65504`, binary16 rounding/underflow) within `4.2e-9` relative, and applying it before the model reduces residuals to `4.68e-8`/`5.12e-5`/`1.10e-7`/`7.74e-4`/`4.87e-7`/`2.45e-8` (configured/semantics/masks/boundary/extreme/alpha; zero pivot modeled `2.38e-7`; `gamma<=0` HDR overflow measured finite primaries but unmodeled, model raises `ValueError`). Alpha capability is false: real varying file alpha `0..1` left RGB constant and interior output alpha `1.0`; no alpha/transparency ports exist on the CC node. Six-direction cross renders (42 links) score **34 mapped pass / 8 rejected fail** (RenderMan↔Arnold 6+2, RenderMan↔Redshift 4+1, RenderMan↔V-Ray 7+1 per direction); `renderman_maya2027_mapping.json` records formulas, blockers and the discarded Arnold/Redshift camera-misalignment failure/fix. Historical 152-link replay/5-file export stays byte-identical; `cc_lab.renderman_validation`, `replay --renderman` and `export_evidence.py --renderman` add independent validation/replay/export artifacts; see [docs/FINDINGS.md](docs/FINDINGS.md) §10, [docs/RENDERING.md](docs/RENDERING.md), [docs/DATA.md](docs/DATA.md) and [docs/MODELS.md](docs/MODELS.md).

- **All-direction study (separate Maya 2027 real renders, 12 directions × 3 multi-parameter scenarios × 3 datasets):** 216 measured links from real renders (source/target rendered separately) on fixed palettes with 130-patch training, independent 400-patch regular holdout, 64-patch negative and 64-patch HDR stress (pairwise color overlap 0). Strict direct baseline maps exact native semantics and drops incompatible/unrepresentable parameters (32/36 cases drop at least one); fitted conversion optimizes bounded native target parameters only on training-palette model predictions (35/36 predicted improvement, 9 at search boundary, 1 effectively direct baseline). Measured: only 7/216 links pass (4 baseline, 3 fit; both modes pass 3 pairs; fit adds 0 new passing pairs and regresses 1 HDR pair); fit reduces holdout400 mean MAE `0.2373→0.0761`, RMSE `0.2703→0.0937`, P95 max `1.2639→0.4774`, over-threshold ratio `0.8883→0.6623` and improves MaxAE in 71/108 pairs, yet holdout passes stay 2/36 per mode; negative passes 0/36 both, HDR 2/36 baseline and 1/36 fit; stress failures are native clamp/gate/HSV-cap behavior, not scoring artifacts. All 12 renderer/dataset runs verify Maya 2027, ACEScg, raw float EXR, bypass/repeat/neutral controls, camera calibration, license metadata and clean log markers; Redshift landscape-atlas camera calibration mismatch was fixed and the discarded attempt is recorded unused. See [docs/CROSS_CONVERSION.md](docs/CROSS_CONVERSION.md).

Full details, formulas, ranges, escalation rules and limits: [docs/FINDINGS.md](docs/FINDINGS.md).

## Quick start

Run from the repository root (Windows PowerShell or POSIX shell):

```powershell
python -B -m unittest discover -s tests
python -B -m cc_lab.score --help
python -B -m cc_lab.score examples/saturation.json
python -B -m cc_lab.replay --archive .local/archive
python -B -m cc_lab.render --help
python -B -m cc_lab.render --dry-run
python -B -m cc_lab.renderman_validation
python -B -m cc_lab.cross_validation
python -B -m cc_lab.cross_scoring --json
python -B tools/export_evidence.py --archive .local/archive --out outputs/export
python -B tools/export_evidence.py --archive .local/archive --out outputs/export --renderman
```

- `unittest` runs without Maya, renderers, network or the local archive.
- `cc_lab.score` and `cc_lab.replay` are offline stdlib verification tools. Replay needs the ignored historical archive and recomputes 24-patch chart and 400-patch regular results for all 152 production links; `--renderman` adds an independent `renderman_validation` section while historical fields stay identical. `cc_lab.renderman_validation` validates/replays the tracked RenderMan seven datasets and all 42 real cross-render mapping links (34 mapped pass/8 rejected fail) without the archive and fails closed on tampering.
- `cc_lab.cross_validation` validates/replays the independent 12-direction Maya 2027 study under `data/render/cc_cross_*` (216 measured links = 12 directions × 3 scenarios × 3 datasets × baseline/fit, plus controls, licenses, cameras, log markers, palette leakage guards and a separated 72-link theory-training section) without the archive, Maya or numpy, and fails closed on tampering; `cc_lab.cross_scoring --json` recomputes the same measured summary from compact cells. See [docs/CROSS_CONVERSION.md](docs/CROSS_CONVERSION.md).
- `cc_lab.render` defaults to an offline dry-run plan; it never launches Maya by itself. `--maya-version 2024|2027` (default `2024`) scopes auto-resolution of the Windows `mayapy.exe`/`Render.exe`, `Documents/maya/<version>/Maya.env`, isolated `profile/<version>` directory and Arnold `maya<version>/bin/oiiotool.exe`; explicit `--mayapy`, `--render-exe`, `--maya-env`/`--no-maya-env` and `--oiio` overrides remain supported and no cross-version fallback is attempted. Explicit `--build` launches the target-version `mayapy` in its isolated profile, copies the version-matched local `Maya.env` byte-for-byte by default (existing profiles/source are protected, missing files fail preflight, contents are never logged), and verifies the running Maya version matches the target at startup while recording target/actual versions. Build results include version-resolved `render_batch`/`extract` commands and `render_environment` for later user-run `Render.exe`; extraction follows `layout.maya_version` when `--maya-version` is omitted (legacy layouts without it default to 2024), rejects explicit version conflicts before EXR read/output write, and explicit `--oiio` does not change the version source; see [docs/RENDERING.md](docs/RENDERING.md).
- `tools/export_evidence.py` regenerates curated data from the local archive into `outputs/export` (ignored); it never writes source, tracked data or archive. With `--renderman` the historical five files and `manifest.json` remain byte-identical and two independent files (`renderman_validation.json`, `renderman_validation_manifest.json`) are added.
- Forward models in `cc_lab.models` are optional numpy-only helpers: `predict(renderer, rgb, attrs=None, *, alpha=None)` → `(N, 3)`; `from cc_lab.models import predict`; RenderMan also exports `texture_transfer(rgb)` for the measured half-float file-texture path, and `cc_lab.renderman_conversion` exposes the six-direction parameter conversion formulas. Install [requirements-models.txt](requirements-models.txt) only if needed.
- Capability filtering: `cc_lab.render` plans/builds only render-capable ids, `cc_lab.models` exposes predict-capable ids, and replay/evidence export select replay/evidence-capable ids from the registry. Registry keys/ids must be lowercase and `all` is reserved; a predict-only registry still supports `predict`, while all-target dry-run/`build all` fail clearly without writing. Set `CC_LAB_RENDERERS_CONFIG` to load an alternate registry for a local renderer extension; see [docs/INTEGRATION.md](docs/INTEGRATION.md).

## Minimal tree

```text
cc_lab/                  stdlib scoring/replay, optional numpy models, render dry-run toolkit
cc_lab/renderman_conversion.py six-direction RenderMan↔Arnold/Redshift/V-Ray parameter conversion formulas and rejection reasons
cc_lab/renderman_validation.py independent stdlib validation/replay of RenderMan real datasets and cross-render links
cc_lab/cross_conversion.py all-direction 12-direction scenarios, strict direct baseline, bounded fitting, plan/case core
cc_lab/cross_scoring.py stdlib control/metric aggregation and scoring replay for the cross study
cc_lab/cross_validation.py independent stdlib validation/replay of the 12-direction Maya 2027 cross study
cc_lab/cross_render.py, tools/run_cross_maya2027.py explicit Maya 2027 24-case atlas render runner
tools/finalize_cross_data.py run-root to staged compact cells/conditions/scoring/manifest assembler
cc_lab/render/adapters/  plugin-specific Maya operations (material creation, renderer settings, license guards, camera calibration)
cc_lab/render/maya_version.py Maya 2024/2027 version parsing and version-scoped Windows path resolution
cc_lab/render/profile.py isolated Maya 2024/2027 profile/Maya.env copy and render-environment helpers
cc_lab/registry.py       configuration loader, capability queries and model/adapter registration lookup
config/renderers.json    renderer registry: ids, render data directory and per-renderer JSON paths
config/renderers/        per-renderer specs: IDs, plugin, node I/O, cases, alpha, capabilities, model/adapter refs
data/                    curated mapping, compatibility, native attributes, production audit, caveats/manifest, render cases, RenderMan Maya 2027 validation data and cc_cross_* all-direction study data
examples/saturation.json small reference input for cc_lab.score
tools/export_evidence.py reproducible export from the local historical archive
tests/                   stdlib unittest suite (including virtual renderer and RenderMan data/model tests)
docs/                    bilingual documentation (English main files and *_zh.md counterparts)
evidence/sources.md      vetted vendor documentation links and evidence boundaries (and sources_zh.md)
outputs/                 generated results (ignored)
.local/archive/          ignored local-only historical research subset (read-only)
.local/archive-inventory.json  local hash/size inventory of that subset
```

## Reproducing workflows and evaluating new renderer versions

- **Curated data and tests** work from a compact checkout: `python -B -m unittest discover -s tests` and `python -B -m cc_lab.score examples/saturation.json` need no archive, Maya or network.
- **Raw evidence** is re-derived offline with `cc_lab.replay --archive .local/archive` (152 production links, 24-patch chart + 400-patch regular, 104 pass / 48 fail) and `tools/export_evidence.py --archive .local/archive --out outputs/export` (rebuild curated data for comparison). Both are read-only on the archive and fail closed on tainted, missing or non-finite data.
- **New Maya/plugin versions:** use the step-by-step protocol in [docs/RESEARCH.md](docs/RESEARCH.md): freeze Maya/plugin versions and effective defaults; generate synthetic grids with `python -B -m cc_lab.render --dry-run --maya-version <version>`; build scenes only with target-version `mayapy` (version-scoped auto-resolution or explicit override) and an isolated `profile/<version>` prepared by the CLI (which copies the version-matched local `Maya.env` by default); run `Render.exe` only with the build result's isolated `render_environment`; score unclamped raw linear ACEScg cells with the same inclusive `MaxAE <= 0.05` rule; re-validate `cc_lab.models` margins; regression-check saturation pivot rejection, Redshift `default`/`updated`, gamma/gain guards, clamps and extra controls; then make a reviewed product decision. Never overwrite `.local/archive` or silently relax thresholds.
- **RenderMan:** `python -B -m cc_lab.render --maya-version 2027 --renderer renderman --json` prints the offline `PxrColorCorrect` plan; real Maya 2027/RenderMan 28.0 validation data (seven datasets + alpha capability + six-direction mapping/cross cells) live in `data/render/renderman_maya2027_*.json` and `{arnold,redshift,vray}_maya2027_*.json` (see [docs/DATA.md](docs/DATA.md) and [docs/RENDERING.md](docs/RENDERING.md)). Retest without Maya: `python -B -m cc_lab.renderman_validation`; historical replay/export with independent extension: `python -B -m cc_lab.replay --archive .local/archive --renderman` and `python -B tools/export_evidence.py --archive .local/archive --out outputs/export --renderman`.
- **All-direction study:** offline replay/scoring is `python -B -m cc_lab.cross_validation` and `python -B -m cc_lab.cross_scoring --json` (stdlib, no archive/Maya/numpy). The frozen plan/cases can be regenerated from the fixed 130-patch training palette with `python -B -m cc_lab.cross_conversion --training-palette data/render/cc_cross_training_palette.json --out <new-plan.json> --cases-dir <new-dir>` (requires numpy for the optional forward models). Explicit live renders are orchestrated by `python -B tools/run_cross_maya2027.py --out-root <fresh-output-dir>` (one 24-case atlas per renderer/palette, Maya 2027 + four renderers required), and `python -B tools/finalize_cross_data.py --run-root <fresh-output-dir> --out-dir <new-staging-dir>` assembles compact cells, sanitized conditions, scores and manifest without writing `data/`. See [docs/CROSS_CONVERSION.md](docs/CROSS_CONVERSION.md).
- **New renderer ids:** declare capabilities and specs in `config/renderers.json` / `config/renderers/<id>.json`, supply a Maya adapter module for render capability or a model module/function for predict capability, and validate with `tests/test_registry.py` patterns; see [docs/INTEGRATION.md](docs/INTEGRATION.md). Historical replay/evidence stay scoped to entries that advertise those capabilities.
- Long-form formulas, limits and remaining decisions are in [docs/FINDINGS.md](docs/FINDINGS.md) and [docs/RESEARCH.md](docs/RESEARCH.md).

## Recommended reading path

- Understand findings and decisions quickly: this file → [FINDINGS.md](docs/FINDINGS.md) → [data/production.csv](data/production.csv).
- Verify numbers: [SCORING.md](docs/SCORING.md) → `python -B -m cc_lab.replay --archive .local/archive`.
- Check mapping/parameters/native attributes: [DATA.md](docs/DATA.md) → `data/mapping.csv`, `data/compatibility.csv`, `data/native.json`.
- Formulas and boundaries: [MODELS.md](docs/MODELS.md) → the formula and limitations sections of [FINDINGS.md](docs/FINDINGS.md).
- All-direction 12-pair conversion study: [CROSS_CONVERSION.md](docs/CROSS_CONVERSION.md) → `data/render/cc_cross_*` → `python -B -m cc_lab.cross_validation`.
- New renderer/version verification: [RENDERING.md](docs/RENDERING.md) → the "evaluating new renderer versions" workflow in [RESEARCH.md](docs/RESEARCH.md).
- Extend renderer registration/model/adapter: [INTEGRATION.md](docs/INTEGRATION.md) → [config/renderers.json](config/renderers.json).

## Compact checkout vs local archive

- **Git-tracked content is compact and shareable:** code, docs, tests, examples, configuration and small curated CSV/JSON files. No raw render images, Maya profiles, logs, dumps, secrets or large archives are tracked.
- **`.local/` is ignored and local-only:** `.local/archive/` is a read-only historical subset of the prior research tree, with machine-specific context stripped from publishable files. `.local/archive-inventory.json` is the local file hash/size inventory. Neither is required for unit tests or for using curated data/docs.
- **Replay/export are opt-in:** only those workflows need `.local/archive`; they fail closed on missing, tainted or non-finite data and never modify the archive.
- **No license is asserted by this repository.** Third-party vendor documentation remains under its own terms; see [evidence/sources.md](evidence/sources.md).

Experimental scope and limitations are stated explicitly in [docs/FINDINGS.md](docs/FINDINGS.md) and [docs/RESEARCH.md](docs/RESEARCH.md).
