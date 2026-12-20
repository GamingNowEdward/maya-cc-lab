# Maya CC Lab

Independent research repository for **Color Correction mapping and measurement** across three Maya shading nodes:

- Arnold `aiColorCorrect`
- Redshift `RedshiftColorCorrection` (`default`/`updated`/`xsi`)
- V-Ray `VRayColorCorrection` (`standard`/`advanced_gain`/`advanced_fstops`/`advanced_printer`)

This is a standalone research lab. The product `materialConvert` at baseline `ee28f4c` is untouched and is **not a runtime dependency**. The repository contains compact curated data, portable Python tools and Chinese research documentation. All render evidence comes from synthetic scenes and synthetic charts/palettes; no customer scenes or assets are included.

## Chinese documentation

- [中文入口 (docs/README_zh.md)](docs/README_zh.md)
- [主要发现 (docs/FINDINGS_zh.md)](docs/FINDINGS_zh.md)
- [研究进度、剩余问题与复现 (docs/RESEARCH_zh.md)](docs/RESEARCH_zh.md)
- [数据说明 (docs/DATA_zh.md)](docs/DATA_zh.md)
- [评分与回放 (docs/SCORING_zh.md)](docs/SCORING_zh.md)
- [前向模型 (docs/MODELS_zh.md)](docs/MODELS_zh.md)
- [渲染实验工具 (docs/RENDERING_zh.md)](docs/RENDERING_zh.md)
- [归档完整性与离线迁移 (docs/ARCHIVE_zh.md)](docs/ARCHIVE_zh.md)
- [厂商资料与证据边界 (evidence/sources_zh.md)](evidence/sources_zh.md)

## Key findings at a glance

- **Acceptance rule:** per-patch, per-channel absolute error on unrounded scene-linear ACEScg patch-mean RGB (`mean_rgb`); `MaxAE <= 0.05` inclusive. Values above `0.05` are strictly greater; no evaluation-side clamping.
- **Production `planned_ok` audit (24-patch chart + 400-patch regular):** 152 unique directed links. Chart passes 111/152; 400 regular passes 104/152; both pass **104**, at least one fails **48**. This is a selected production-audit slice, not an overall user failure rate; HDR and negative datasets are reported separately.
- **48 failures:** 24 `rs_legacy_hsl_level` (Redshift `default` legacy `level` treated as linear gain), 14 negative-parameter guard gaps (6 negative gain + 8 negative offset/brightness), 6 `contrast_negative_clamp` (V-Ray clamps negative output to 0, Arnold keeps it), and 4 `contrast_clamp_marginal_tolerance` (`MaxAE = 0.05000000074505806`). The strict result remains 48 failures.
- **Pure saturation A/RS S=0.7, L=2 vs V-Ray:** direct raw controls fail in both directions (`0.186/0.292` chart/regular) because V-Ray uses a midpoint pivot while Arnold/Redshift-updated use HSV `V=max`. Only Redshift-updated → Arnold passes (`0.0058/0.00087`). Keep the algorithm-mismatch rejection; no compensation nodes.
- **48 ordered mode pairs:** every pair has at least one empirical probe (38 with rescore conversion links + 10 controlled native `level`-only modebridge probes). This is coverage of *some* tested grids, **not** a claim that all pairs support all parameters or all inputs; the 10 modebridge pairs are not representable over all tested cases and are not production mappings.

Full details, formulas, ranges, escalation rules and limits: [docs/FINDINGS_zh.md](docs/FINDINGS_zh.md).

## Quick start

Run from the repository root (Windows PowerShell or POSIX shell):

```powershell
python -B -m unittest discover -s tests
python -B -m cc_lab.score --help
python -B -m cc_lab.score examples/saturation.json
python -B -m cc_lab.replay --archive .local/archive
python -B -m cc_lab.render --help
python -B -m cc_lab.render --dry-run
python -B tools/export_evidence.py --archive .local/archive --out outputs/export
```

- `unittest` runs without Maya, renderers, network or the local archive.
- `cc_lab.score` and `cc_lab.replay` are offline stdlib verification tools. Replay needs the ignored historical archive and recomputes 24-patch chart and 400-patch regular results for all 152 production links.
- `cc_lab.render` defaults to an offline dry-run plan; it never launches Maya by itself. Real renders require explicit user-run `mayapy` and an isolated profile (see [docs/RENDERING_zh.md](docs/RENDERING_zh.md)).
- `tools/export_evidence.py` regenerates curated data from the local archive into `outputs/export` (ignored); it never writes source, tracked data or archive.
- Forward models in `cc_lab.models` are optional numpy-only helpers: `predict(renderer, rgb, attrs=None, *, alpha=None)` → `(N, 3)`; `from cc_lab.models import predict`. Install [requirements-models.txt](requirements-models.txt) only if needed.

## Minimal tree

```text
cc_lab/                  stdlib scoring/replay, optional numpy models, render dry-run toolkit
data/                    curated mapping, compatibility, native attributes, production audit, caveats/manifest and render cases
examples/saturation.json small reference input for cc_lab.score
tools/export_evidence.py reproducible export from the local historical archive
tests/                   stdlib unittest suite
docs/                    Chinese documentation (this README links the entry points)
evidence/sources_zh.md   vetted vendor documentation links and evidence boundaries
outputs/                 generated results (ignored)
.local/archive/          ignored local-only historical research subset (read-only)
.local/archive-inventory.json  local hash/size inventory of that subset
```

## Reproducing workflows and evaluating new renderer versions

- **Curated data and tests** work from a compact checkout: `python -B -m unittest discover -s tests` and `python -B -m cc_lab.score examples/saturation.json` need no archive, Maya or network.
- **Raw evidence** is re-derived offline with `cc_lab.replay --archive .local/archive` (152 production links, 24-patch chart + 400-patch regular, 104 pass / 48 fail) and `tools/export_evidence.py --archive .local/archive --out outputs/export` (rebuild curated data for comparison). Both are read-only on the archive and fail closed on tainted, missing or non-finite data.
- **New Maya/plugin versions:** use the step-by-step protocol in [docs/RESEARCH_zh.md](docs/RESEARCH_zh.md): freeze Maya/plugin versions and effective defaults; generate synthetic grids with `python -B -m cc_lab.render --dry-run`; render only with explicit user-run `mayapy` and an isolated profile; score unclamped raw linear ACEScg cells with the same inclusive `MaxAE <= 0.05` rule; re-validate `cc_lab.models` margins; regression-check saturation pivot rejection, Redshift `default`/`updated`, gamma/gain guards, clamps and extra controls; then make a reviewed product decision. Never overwrite `.local/archive` or silently relax thresholds.
- Long-form formulas, limits and remaining decisions are in [docs/FINDINGS_zh.md](docs/FINDINGS_zh.md) and [docs/RESEARCH_zh.md](docs/RESEARCH_zh.md).

## Compact checkout vs local archive

- **Git-tracked content is compact and shareable:** code, docs, tests, examples and small curated CSV/JSON files. No raw render images, Maya profiles, logs, dumps, secrets or large archives are tracked.
- **`.local/` is ignored and local-only:** `.local/archive/` is a read-only historical subset of the prior research tree, with machine-specific context stripped from publishable files. `.local/archive-inventory.json` is the local file hash/size inventory. Neither is required for unit tests or for using curated data/docs.
- **Replay/export are opt-in:** only those workflows need `.local/archive`; they fail closed on missing, tainted or non-finite data and never modify the archive.
- **No license is asserted by this repository.** Third-party vendor documentation remains under its own terms; see [evidence/sources_zh.md](evidence/sources_zh.md).

Experimental scope and limitations are stated explicitly in [docs/FINDINGS_zh.md](docs/FINDINGS_zh.md) and [docs/RESEARCH_zh.md](docs/RESEARCH_zh.md).
