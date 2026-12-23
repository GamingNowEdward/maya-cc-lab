# Maya CC Lab

[English](README.md) | [简体中文](README_zh.md)

独立研究仓库：覆盖三款 Maya 着色节点的 **Color Correction 映射与实测**：

- Arnold `aiColorCorrect`
- Redshift `RedshiftColorCorrection`（`default` / `updated` / `xsi`）
- V-Ray `VRayColorCorrection`（`standard` / `advanced_gain` / `advanced_fstops` / `advanced_printer`）

本仓库是独立研究仓。产品 `materialConvert` 基线 `ee28f4c` 完全未改动，本仓库也不在运行时依赖 `materialConvert`。仓库包含紧凑的 curated 数据、便携 Python 工具和双语研究文档。全部渲染证据来自合成场景与合成色板；不含客户场景或资产。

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
- [厂商资料与证据边界](evidence/sources_zh.md)（[English](evidence/sources.md)）

## 核心结论速览

- **判定口径**：场景线性 ACEScg 色块均值（未裁剪 `mean_rgb`）逐通道绝对误差，未舍入浮点 **`MaxAE <= 0.05` 含等号即通过**；`0.05` 以上才严格大于；不做评估端裁剪。
- **生产 `planned_ok` 审计（24 色卡 + 400 常规）**：152 个唯一有向链接。24 色卡通过 111/152；400 常规通过 104/152；两者同时通过 **104**，至少一项失败 **48**。这是生产验收选定写入的审计切片，不是用户总体失败率；HDR 与 negative 数据集单独报告。
- **48 条失败**：24 条 `rs_legacy_hsl_level`（Redshift `default` legacy `level` 被当作线性 gain）、14 条负参数守卫缺口（6 条负 gain + 8 条负 offset/brightness）、6 条 `contrast_negative_clamp`（V-Ray 将负输出夹到 0，Arnold 保留负值）、4 条 `contrast_clamp_marginal_tolerance`（`MaxAE = 0.05000000074505806`）。严格口径仍为 48 条失败。
- **纯 saturation A/RS S=0.7、L=2 对 V-Ray**：裸渲染直接对照在 24 色卡/400 常规均失败（`0.186/0.292`），因为 V-Ray 使用中点枢轴，而 Arnold/Redshift-updated 使用 HSV `V=max`；仅 Redshift-updated → Arnold 通过（`0.0058/0.00087`）。保持算法不匹配拒绝，不新增补偿节点。
- **48 个有序模式对**：每对至少有 1 种经验探针（38 对含 rescore 转换链接 + 10 对受控原生 `level`-only modebridge 探针）。这只是**部分**已测网格的覆盖，**不表示**所有模式对支持所有参数或所有输入；10 个 modebridge 模式对在全部已测用例上不可表示，也不是生产映射。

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
python -B tools/export_evidence.py --archive .local/archive --out outputs/export
```

- `unittest` 不依赖 Maya、渲染器、网络或本地归档。
- `cc_lab.score` 与 `cc_lab.replay` 是离线标准库验证工具。Replay 需要被忽略的历史归档，并为全部 152 条 production 链接重算 24 色卡与 400 常规结果。
- `cc_lab.render` 默认输出离线 dry-run 计划，不会自行启动 Maya。`--maya-version 2024|2027`（默认 `2024`）按版本限定自动解析 Windows 的 `mayapy.exe`/`Render.exe`、`Documents/maya/<版本>/Maya.env`、隔离 `profile/<版本>` 目录与 Arnold `maya<版本>/bin/oiiotool.exe`；显式 `--mayapy`、`--render-exe`、`--maya-env`/`--no-maya-env` 与 `--oiio` 覆盖继续受支持，且不会跨版本静默回退。显式 `--build` 会在目标版本的隔离 profile 中启动对应 `mayapy`，默认把版本匹配的本机 `Maya.env` 逐字节复制到该 profile（保护源文件与已有 profile、缺失时预检报错、内容不写入日志），并在启动时校验实际 Maya 版本与目标一致、记录目标/实际版本。构建结果包含带版本的 `render_batch`/`extract` 命令与 `render_environment`，供后续用户显式运行 `Render.exe`；提取省略 `--maya-version` 时沿用 `layout.maya_version`（旧布局缺失该字段时默认 2024），显式版本冲突在读取 EXR/写出结果前拒绝，显式 `--oiio` 不改变版本来源；见 [docs/RENDERING_zh.md](docs/RENDERING_zh.md)。
- `tools/export_evidence.py` 从本地归档重新生成 curated 数据到被忽略的 `outputs/export`；它从不写源码、已跟踪数据或归档。
- `cc_lab.models` 中的前向模型是可选 numpy 辅助工具：`predict(renderer, rgb, attrs=None, *, alpha=None)` → `(N, 3)`；`from cc_lab.models import predict`。仅在需要时安装 [requirements-models.txt](requirements-models.txt)。
- 能力筛选：`cc_lab.render` 只规划/构建具备渲染能力的 ID，`cc_lab.models` 只暴露具备预测能力的 ID，回放/证据导出只选择注册表中具备回放/证据能力的 ID。注册表键/ID 必须为小写且 `all` 为保留字；仅预测注册表仍支持 `predict`，而 all 目标 dry-run/`build all` 会明确失败且不写文件。可设置 `CC_LAB_RENDERERS_CONFIG` 加载替代注册表用于本地渲染器扩展；见 [docs/INTEGRATION_zh.md](docs/INTEGRATION_zh.md)。

## 最小目录结构

```text
cc_lab/                  标准库评分/回放、可选 numpy 模型、渲染 dry-run 工具
cc_lab/render/adapters/  插件特有的 Maya 操作（材质创建、渲染器设置、许可守卫）
cc_lab/render/maya_version.py Maya 2024/2027 版本解析与按版本限定的 Windows 路径解析
cc_lab/render/profile.py 隔离 Maya 2024/2027 profile/Maya.env 复制与渲染环境辅助
cc_lab/registry.py       配置加载、能力查询与模型/适配器注册查询
config/renderers.json    渲染器注册表：ID、渲染数据目录与各渲染器 JSON 路径
config/renderers/        各渲染器规格：ID、插件、节点 I/O、用例、alpha、能力、模型/适配器引用
data/                    curated 映射矩阵、参数兼容表、原生属性、生产实测、caveats/manifest 与渲染用例
examples/saturation.json cc_lab.score 的最小输入样例
tools/export_evidence.py 从本地历史归档可复现导出 curated 数据
tests/                   标准 unittest 套件（含虚拟渲染器扩展测试）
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
- **新渲染器 ID**：在 `config/renderers.json` / `config/renderers/<id>.json` 中声明能力与规格，为渲染能力提供 Maya 适配器模块，或为预测能力提供模型模块/函数，并用 `tests/test_registry.py` 的模式验证；见 [docs/INTEGRATION_zh.md](docs/INTEGRATION_zh.md)。历史回放/证据仍限定在声明这些能力的条目范围内。
- 详细公式、限制与剩余决策见 [docs/FINDINGS_zh.md](docs/FINDINGS_zh.md) 与 [docs/RESEARCH_zh.md](docs/RESEARCH_zh.md)。

## 精简检出与本地历史归档

- **Git 中只保留紧凑内容**：代码、文档、测试、示例、配置和小体积 curated CSV/JSON 文件。原始渲染图、Maya profile、日志、转储、密钥或大型归档均不入库。
- **`.local/` 始终被忽略且仅限本地**：`.local/archive/` 是旧研究树的只读历史子集，发布文件已去除机器特定上下文。`.local/archive-inventory.json` 记录本地文件大小与 SHA-256。单元测试与使用 curated 数据/文档都不需要它们。
- **回放/导出为显式选择**：只有这些工作流需要 `.local/archive`；它们对缺失、污染或非有限数据 fail closed，且从不修改归档。
- **本仓库未声明任何许可证。** 第三方厂商文档受其自身条款约束；见 [evidence/sources_zh.md](evidence/sources_zh.md)。

实验范围与限制在 [docs/FINDINGS_zh.md](docs/FINDINGS_zh.md) 与 [docs/RESEARCH_zh.md](docs/RESEARCH_zh.md) 中明确说明。
