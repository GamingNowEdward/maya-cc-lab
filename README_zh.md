# Maya CC Lab

[English](README.md) | [简体中文](README_zh.md)

独立研究仓库：覆盖四款 Maya 着色节点的 **Color Correction 映射与实测**：

- Arnold `aiColorCorrect`
- Redshift `RedshiftColorCorrection`（`default` / `updated` / `xsi`）
- V-Ray `VRayColorCorrection`（`standard` / `advanced_gain` / `advanced_fstops` / `advanced_printer`）
- RenderMan `PxrColorCorrect`（Maya 2027 / RenderMan 28.0 真实验证数据集，覆盖负值/HDR/极端输入、alpha 能力与六方向交叉渲染映射；支持渲染与前向模型；历史回放/证据仍为独立 opt-in 扩展）

本仓库是独立研究仓。产品 `materialConvert` 基线 `ee28f4c` 完全未改动，本仓库也不在运行时依赖 `materialConvert`。仓库包含紧凑的 curated 数据、便携 Python 工具和双语研究文档。全部渲染证据来自合成场景与合成色板；不含客户场景或资产。另有一项独立的 Maya 2027 全方向研究，覆盖四种 CC 节点全部 **12 个有向组合**（每方向 3 个多参数场景，含顺序冲突与困难参数近似补偿、严格直接基线与拟合转换、固定训练色板、独立 400 色常规留出及负值/HDR 压力集、真实渲染与独立回放）；见 [docs/CROSS_CONVERSION_zh.md](docs/CROSS_CONVERSION_zh.md)。

渲染器定义（ID、插件、CC/材质节点输入输出、实验用例、alpha 支持、渲染/预测/回放/证据能力、模型与 Maya 适配器引用）均由 [config/renderers.json](config/renderers.json) 与 `config/renderers/*.json` 配置驱动；扩展契约见 [docs/INTEGRATION_zh.md](docs/INTEGRATION_zh.md)。

## 文档

- [文档入口](docs/README_zh.md)（[English](docs/README.md)）
- [主要发现](docs/FINDINGS_zh.md)（[English](docs/FINDINGS.md)）
- [研究进度、剩余问题与复现](docs/RESEARCH_zh.md)（[English](docs/RESEARCH.md)）
- [数据说明](docs/DATA_zh.md)（[English](docs/DATA.md)）
- [评分与回放](docs/SCORING_zh.md)（[English](docs/SCORING.md)）
- [前向模型](docs/MODELS_zh.md)（[English](docs/MODELS.md)）
- [渲染实验工具](docs/RENDERING_zh.md)（[English](docs/RENDERING.md)）
- [渲染器配置与接入](docs/INTEGRATION_zh.md)（[English](docs/INTEGRATION.md)）
- [归档完整性与离线迁移](docs/ARCHIVE_zh.md)（[English](docs/ARCHIVE.md)）
- [全方向转换研究（Maya 2027，12 个有向组合）](docs/CROSS_CONVERSION_zh.md)（[English](docs/CROSS_CONVERSION.md)）
- [厂商资料与证据边界](evidence/sources_zh.md)（[English](evidence/sources.md)）

## 核心结论速览

- **判定口径**：场景线性 ACEScg 色块均值（未裁剪 `mean_rgb`）逐通道绝对误差，未舍入浮点 **`MaxAE <= 0.05` 含等号即通过**；`0.05` 以上才严格大于；不做评估端裁剪。
- **生产 `planned_ok` 审计（24 色卡 + 400 常规）**：152 个唯一有向链接。24 色卡通过 111/152；400 常规通过 104/152；两者同时通过 **104**，至少一项失败 **48**。这是生产验收选定写入的审计切片，不是用户总体失败率；HDR 与 negative 数据集单独报告。
- **48 条失败**：24 条 `rs_legacy_hsl_level`（Redshift `default` legacy `level` 被当作线性 gain）、14 条负参数守卫缺口（6 条负 gain + 8 条负 offset/brightness）、6 条 `contrast_negative_clamp`（V-Ray 将负输出夹到 0，Arnold 保留负值）、4 条 `contrast_clamp_marginal_tolerance`（`MaxAE = 0.05000000074505806`）。严格口径仍为 48 条失败。
- **纯 saturation A/RS S=0.7、L=2 对 V-Ray**：裸渲染直接对照在 24 色卡/400 常规均失败（`0.186/0.292`），因为 V-Ray 使用中点枢轴，而 Arnold/Redshift-updated 使用 HSV `V=max`；仅 Redshift-updated → Arnold 通过（`0.0058/0.00087`）。保持算法不匹配拒绝，不新增补偿节点。
- **48 个有序模式对**：每对至少有 1 种经验探针（38 对含 rescore 转换链接 + 10 对受控原生 `level`-only modebridge 探针）。这只是**部分**已测网格的覆盖，**不表示**所有模式对支持所有参数或所有输入；10 个 modebridge 模式对在全部已测用例上不可表示，也不是生产映射。
- **RenderMan `PxrColorCorrect`（Maya 2027，RenderMan 28.0，已核实 NCR 非商业范围）**：真实渲染使用裸 `PxrColorCorrect`（`inputRGB -> resultRGB`）接入 `PxrConstant`（`emitColor -> outColor`），无辅助节点、RIS 1 采样、ACEScg 与有效非商业 RfM 许可；未观察到水印/许可/abort 标记。`data/render/renderman_maya2027_*` 下七个真实数据集覆盖配置对照/探针（bypass/neutral 差 `4.49e-8`；探针对 `S=.7`、2 倍增益差 `2.34e-4`）、14 个语义 case、7 个 mask、17 个负值/混合符号/HDR 边界 case、3 个极端 half-float 溢出/下溢 case、4 个限制探针 case 与 3 个 RGBA alpha 探针 case。RfM 把 `240x160` 源 EXR 转为 `256x256` half-float mipmap `.tex`；bypass 渲染与显式 `texture_transfer`（`±65504` 饱和、binary16 舍入/下溢）相对误差 `4.2e-9` 内，在模型前应用后残差降至配置/语义/mask/边界/极端/alpha 的 `4.68e-8`/`5.12e-5`/`1.10e-7`/`7.74e-4`/`4.87e-7`/`2.45e-8`（零 pivot 建模 `2.38e-7`；`gamma<=0` HDR 溢出实测有限基色但未建模，模型抛 `ValueError`）。Alpha 能力为 false：真实变化文件 alpha `0..1` 使 RGB 恒定且内部输出 alpha `1.0`；CC 节点无 alpha/透明度端口。六方向交叉渲染（42 条链接）评分 **34 mapped 通过 / 8 rejected 失败**（每个方向 RenderMan↔Arnold 6+2、RenderMan↔Redshift 4+1、RenderMan↔V-Ray 7+1）；`renderman_maya2027_mapping.json` 记录公式、阻塞项以及被丢弃的 Arnold/Redshift 相机错位失败/修复。历史 152 条链接回放/五文件导出逐字节不变；`cc_lab.renderman_validation`、`replay --renderman` 与 `export_evidence.py --renderman` 追加独立验证/回放/导出产物；见 [docs/FINDINGS_zh.md](docs/FINDINGS_zh.md) §10、[docs/RENDERING_zh.md](docs/RENDERING_zh.md)、[docs/DATA_zh.md](docs/DATA_zh.md) 与 [docs/MODELS_zh.md](docs/MODELS_zh.md)。

- **全方向研究（独立 Maya 2027 真实渲染，12 个方向 × 3 个多参数场景 × 3 个数据集）：** 固定色板（130 色训练、独立 400 色常规留出、64 色负值与 64 色 HDR 压力，两两颜色交集为 0）上由分别渲染的源/目标真实 cells 构成 216 条实测链接。严格直接基线只映射精确原生语义并丢弃不兼容/不可表示参数（32/36 个 case 至少丢弃 1 项）；拟合转换只在训练色板的模型预测上优化有界原生目标参数（35/36 预测改善、9 个触及搜索边界、1 个实际等同直接基线）。实测仅 7/216 条链接通过（基线 4、拟合 3；双模式均通过 3 对；拟合新增通过 0 对、回退 1 对 HDR）；拟合把 holdout400 平均 MAE 从 `0.2373` 降至 `0.0761`、RMSE `0.2703` 降至 `0.0937`、P95 最大值 `1.2639` 降至 `0.4774`、超阈比例 `0.8883` 降至 `0.6623`，在 71/108 对中降低 MaxAE，但 holdout 每模式通过仍为 2/36；negative 两模式均 0/36，HDR 基线 2/36、拟合 1/36；压力失败源于原生夹取/门控/HSV 上界行为，而非评分伪影。全部 12 个 renderer/dataset 运行均核验 Maya 2027、ACEScg、原始 float EXR、bypass/重复/neutral 对照、相机校准、许可元数据与干净日志标记；Redshift 横版 atlas 相机校准错位已修复，被丢弃尝试记录为不参与评分。见 [docs/CROSS_CONVERSION_zh.md](docs/CROSS_CONVERSION_zh.md)。

完整细节、公式、范围、上报规则与限制见 [docs/FINDINGS_zh.md](docs/FINDINGS_zh.md)。

## 快速开始

在仓库根目录运行（Windows PowerShell 或 POSIX shell 通用）：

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

- `unittest` 不依赖 Maya、渲染器、网络或本地归档。
- `cc_lab.score` 与 `cc_lab.replay` 是离线标准库验证工具。Replay 需要被忽略的历史归档，并为全部 152 条 production 链接重算 24 色卡与 400 常规结果；`--renderman` 追加独立 `renderman_validation` 字段而历史字段保持不变。`cc_lab.renderman_validation` 无需归档即可校验/回放入库的 RenderMan 七个数据集与全部 42 条真实交叉渲染映射链接（34 mapped 通过/8 rejected 失败），篡改时 fail closed。`cc_lab.cross_validation` 无需归档、Maya 或 numpy 即可校验/回放 `data/render/cc_cross_*` 下的独立 12 方向 Maya 2027 研究（216 条实测链接 = 12 方向 × 3 场景 × 3 数据集 × 基线/拟合，另含对照、许可、相机、日志标记、色板泄漏守卫与单独 72 条理论训练章节），篡改 fail closed；`cc_lab.cross_scoring --json` 从紧凑 cells 重算同一实测汇总。见 [docs/CROSS_CONVERSION_zh.md](docs/CROSS_CONVERSION_zh.md)。
- `cc_lab.render` 默认输出离线 dry-run 计划，不会自行启动 Maya。`--maya-version 2024|2027`（默认 `2024`）按版本限定自动解析 Windows 的 `mayapy.exe`/`Render.exe`、`Documents/maya/<版本>/Maya.env`、隔离 `profile/<版本>` 目录与 Arnold `maya<版本>/bin/oiiotool.exe`；显式 `--mayapy`、`--render-exe`、`--maya-env`/`--no-maya-env` 与 `--oiio` 覆盖继续受支持，且不会跨版本静默回退。显式 `--build` 会在目标版本的隔离 profile 中启动对应 `mayapy`，默认把版本匹配的本机 `Maya.env` 逐字节复制到该 profile（保护源文件与已有 profile、缺失时预检报错、内容不写入日志），并在启动时校验实际 Maya 版本与目标一致、记录目标/实际版本。构建结果包含带版本的 `render_batch`/`extract` 命令与 `render_environment`，供后续用户显式运行 `Render.exe`；提取省略 `--maya-version` 时沿用 `layout.maya_version`（旧布局缺失该字段时默认 2024），显式版本冲突在读取 EXR/写出结果前拒绝，显式 `--oiio` 不改变版本来源；见 [docs/RENDERING_zh.md](docs/RENDERING_zh.md)。
- `tools/export_evidence.py` 从本地归档重新生成 curated 数据到被忽略的 `outputs/export`；它从不写源码、已跟踪数据或归档。带 `--renderman` 时历史五文件与 `manifest.json` 逐字节不变，另行追加两个独立文件（`renderman_validation.json`、`renderman_validation_manifest.json`）。
- `cc_lab.models` 中的前向模型是可选 numpy 辅助工具：`predict(renderer, rgb, attrs=None, *, alpha=None)` → `(N, 3)`；`from cc_lab.models import predict`；RenderMan 还导出 `texture_transfer(rgb)` 用于实测 half-float 文件纹理路径，`cc_lab.renderman_conversion` 提供六方向参数转换公式。仅在需要时安装 [requirements-models.txt](requirements-models.txt)。
- 能力筛选：`cc_lab.render` 只规划/构建具备渲染能力的 ID，`cc_lab.models` 只暴露具备预测能力的 ID，回放/证据导出只选择注册表中具备回放/证据能力的 ID。注册表键/ID 必须为小写且 `all` 为保留字；仅预测注册表仍支持 `predict`，而 all 目标 dry-run/`build all` 会明确失败且不写文件。可设置 `CC_LAB_RENDERERS_CONFIG` 加载替代注册表用于本地渲染器扩展；见 [docs/INTEGRATION_zh.md](docs/INTEGRATION_zh.md)。

## 最小目录结构

```text
cc_lab/                  标准库评分/回放、可选 numpy 模型、渲染 dry-run 工具
cc_lab/renderman_conversion.py RenderMan↔Arnold/Redshift/V-Ray 六方向参数转换公式与拒绝原因
cc_lab/renderman_validation.py RenderMan 真实数据集与交叉渲染链接独立标准库校验/回放
cc_lab/cross_conversion.py 全方向 12 方向场景、严格直接基线、有界拟合、计划/case 核心
cc_lab/cross_scoring.py 交叉研究的标准库对照/指标聚合与评分回放
cc_lab/cross_validation.py 12 方向 Maya 2027 交叉研究的独立标准库校验/回放
cc_lab/cross_render.py、tools/run_cross_maya2027.py 显式 Maya 2027 24-case atlas 渲染运行器
tools/finalize_cross_data.py 运行根目录到暂存紧凑 cells/条件/评分/manifest 汇集器
cc_lab/render/adapters/  插件特有的 Maya 操作（材质创建、渲染器设置、许可守卫、相机校准）
cc_lab/render/maya_version.py Maya 2024/2027 版本解析与按版本限定的 Windows 路径解析
cc_lab/render/profile.py 隔离 Maya 2024/2027 profile/Maya.env 复制与渲染环境辅助
cc_lab/registry.py       配置加载、能力查询与模型/适配器注册查询
config/renderers.json    渲染器注册表：ID、渲染数据目录与各渲染器 JSON 路径
config/renderers/        各渲染器规格：ID、插件、节点 I/O、用例、alpha、能力、模型/适配器引用
data/                    curated 映射矩阵、参数兼容表、原生属性、生产实测、caveats/manifest、渲染用例、RenderMan Maya 2027 验证数据与 cc_cross_* 全方向研究数据
examples/saturation.json cc_lab.score 的最小输入样例
tools/export_evidence.py 从本地历史归档可复现导出 curated 数据
tests/                   标准 unittest 套件（含虚拟渲染器与 RenderMan 数据/模型测试）
docs/                    双语文档（英文主文件与 *_zh.md 对应版）
evidence/sources.md      已核对厂商资料链接与证据边界（中文对应版 sources_zh.md）
outputs/                 生成的临时/测试结果（已忽略）
.local/archive/          仅本地的只读历史研究子集（已忽略）
.local/archive-inventory.json  该子集的大小与 SHA-256 清单（仅本地）
```

## 复现与新渲染器版本评估

- **Curated 数据与测试**可在 compact 检出中运行：`python -B -m unittest discover -s tests` 与 `python -B -m cc_lab.score examples/saturation.json` 不需要归档、Maya 或网络。
- **原始证据**用 `cc_lab.replay --archive .local/archive` 离线重算（152 条 production 链接、24 色卡 + 400 常规、104 通过 / 48 失败），用 `tools/export_evidence.py --archive .local/archive --out outputs/export` 重建 curated 数据用于比较。两者只读归档，对污染、缺失或非有限数据 fail closed。
- **新 Maya/插件版本**：按 [docs/RESEARCH_zh.md](docs/RESEARCH_zh.md) 的逐步流程执行：冻结 Maya/插件版本与有效默认值；用 `python -B -m cc_lab.render --dry-run --maya-version <版本>` 生成合成网格；仅用目标版本的 `mayapy`（按版本自动解析或显式覆盖）与 CLI 准备的隔离 `profile/<版本>` 构建场景（默认复制版本匹配的本机 `Maya.env`）；仅使用构建结果中的隔离 `render_environment` 运行 `Render.exe`；对未裁剪原始线性 ACEScg cells 沿用含等号 `MaxAE <= 0.05` 规则评分；重新验证 `cc_lab.models` 余量；回归检查 saturation 枢轴拒绝、Redshift `default`/`updated`、gamma/gain 守卫、夹取和额外控制；最后经评审做产品决策。不覆盖 `.local/archive`，不静默放宽阈值。
- **RenderMan：** `python -B -m cc_lab.render --maya-version 2027 --renderer renderman --json` 输出离线 `PxrColorCorrect` 计划；真实 Maya 2027/RenderMan 28.0 验证数据（七个数据集 + alpha 能力 + 六方向映射/交叉 cells）位于 `data/render/renderman_maya2027_*.json` 与 `{arnold,redshift,vray}_maya2027_*.json`（见 [docs/DATA_zh.md](docs/DATA_zh.md) 与 [docs/RENDERING_zh.md](docs/RENDERING_zh.md)）。无需 Maya 的复测：`python -B -m cc_lab.renderman_validation`；带独立扩展的历史回放/导出：`python -B -m cc_lab.replay --archive .local/archive --renderman` 与 `python -B tools/export_evidence.py --archive .local/archive --out outputs/export --renderman`。
- **全方向研究：** 离线回放/评分为 `python -B -m cc_lab.cross_validation` 与 `python -B -m cc_lab.cross_scoring --json`（标准库，无需归档/Maya/numpy）。可用 `python -B -m cc_lab.cross_conversion --training-palette data/render/cc_cross_training_palette.json --out <new-plan.json> --cases-dir <new-dir>` 从固定 130 色训练色板重新生成冻结计划/case（可选前向模型需要 numpy）。显式实时渲染由 `python -B tools/run_cross_maya2027.py --out-root <fresh-output-dir>` 编排（每个渲染器/色板一张 24-case atlas，需要 Maya 2027 与四渲染器）；`python -B tools/finalize_cross_data.py --run-root <fresh-output-dir> --out-dir <new-staging-dir>` 在不写 `data/` 的前提下汇集紧凑 cells、脱敏条件、评分与 manifest。见 [docs/CROSS_CONVERSION_zh.md](docs/CROSS_CONVERSION_zh.md)。
- **新渲染器 ID**：在 `config/renderers.json` / `config/renderers/<id>.json` 中声明能力与规格，为渲染能力提供 Maya 适配器模块，或为预测能力提供模型模块/函数，并用 `tests/test_registry.py` 的模式验证；见 [docs/INTEGRATION_zh.md](docs/INTEGRATION_zh.md)。历史回放/证据仍限定在声明这些能力的条目范围内。
- 详细公式、限制与剩余决策见 [docs/FINDINGS_zh.md](docs/FINDINGS_zh.md) 与 [docs/RESEARCH_zh.md](docs/RESEARCH_zh.md)。

## 推荐阅读路径

- 快速了解结论与决策：本文件 → [FINDINGS_zh.md](docs/FINDINGS_zh.md) → [data/production.csv](data/production.csv)。
- 复核数字：[SCORING_zh.md](docs/SCORING_zh.md) → `python -B -m cc_lab.replay --archive .local/archive`。
- 检查映射/参数/原生属性：[DATA_zh.md](docs/DATA_zh.md) → `data/mapping.csv`、`data/compatibility.csv`、`data/native.json`。
- 公式与边界：[MODELS_zh.md](docs/MODELS_zh.md) → [FINDINGS_zh.md](docs/FINDINGS_zh.md) 的公式与限制章节。
- 全方向 12 组合转换研究：[CROSS_CONVERSION_zh.md](docs/CROSS_CONVERSION_zh.md) → `data/render/cc_cross_*` → `python -B -m cc_lab.cross_validation`。
- 新渲染器/新版本复验：[RENDERING_zh.md](docs/RENDERING_zh.md) → [RESEARCH_zh.md](docs/RESEARCH_zh.md) 的“评估新渲染器版本”流程。
- 扩展渲染器注册/模型/适配器：[INTEGRATION_zh.md](docs/INTEGRATION_zh.md) → [config/renderers.json](config/renderers.json)。

## 精简检出与本地历史归档

- **Git 中只保留紧凑内容**：代码、文档、测试、示例、配置和小体积 curated CSV/JSON 文件。原始渲染图、Maya profile、日志、转储、密钥或大型归档均不入库。
- **`.local/` 始终被忽略且仅限本地**：`.local/archive/` 是旧研究树的只读历史子集，发布文件已去除机器特定上下文。`.local/archive-inventory.json` 记录本地文件大小与 SHA-256。单元测试与使用 curated 数据/文档都不需要它们。
- **回放/导出为显式选择**：只有这些工作流需要 `.local/archive`；它们对缺失、污染或非有限数据 fail closed，且从不修改归档。
- **本仓库未声明任何许可证。** 第三方厂商文档受其自身条款约束；见 [evidence/sources_zh.md](evidence/sources_zh.md)。

实验范围与限制在 [docs/FINDINGS_zh.md](docs/FINDINGS_zh.md) 与 [docs/RESEARCH_zh.md](docs/RESEARCH_zh.md) 中明确说明。
