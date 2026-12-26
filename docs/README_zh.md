# Maya CC Lab 中文入口

[English](README.md) | [简体中文](README_zh.md)

本仓库是独立的四渲染器 **Color Correct 映射与实测研究仓**，覆盖：

- Arnold `aiColorCorrect`
- Redshift `RedshiftColorCorrection`（`default` / `updated` / `xsi`）
- V-Ray `VRayColorCorrection`（`standard` / `advanced_gain` / `advanced_fstops` / `advanced_printer`）
- RenderMan `PxrColorCorrect`（Maya 2027 / RenderMan 28.0 真实验证数据集，覆盖负值/HDR/极端输入、alpha 能力与六方向交叉渲染映射；支持渲染与前向模型；历史回放/证据仍为独立 opt-in 扩展）

研究范围为六向映射、七个通用参数、原生额外控制、受控合成渲染实测、模式冲突、往返路径与边界条件。另有一项独立的 Maya 2027 全方向研究，覆盖四种 CC 节点全部 12 个有向组合，每方向 3 个多参数场景、严格直接基线与有界拟合转换、固定训练色板、独立 400 色常规留出及负值/HDR 压力、真实渲染与独立 fail-closed 回放；见 [CROSS_CONVERSION_zh.md](CROSS_CONVERSION_zh.md)。产品 `materialConvert` 基线 `ee28f4c` 完全未改动，本仓库也不在运行时依赖 `materialConvert`。全部渲染证据来自合成场景与合成色板；不含客户资产。英文总览见 [README.md](../README.md)。

## 文档导航

| 文档 | 内容 |
|---|---|
| [FINDINGS_zh.md](FINDINGS_zh.md) | 主要发现：152 条 `planned_ok` 六向表、48 条失败归因、纯 saturation 对照、公式/范围、模式桥接、边界与 RenderMan §10 验证/映射 |
| [RESEARCH_zh.md](RESEARCH_zh.md) | 已完成证据、待产品决策/剩余研究、复现工作流、评估新渲染器版本的步骤 |
| [DATA_zh.md](DATA_zh.md) | `data/` 下 curated CSV/JSON 的字段、来源、证据等级和更新方式，以及 `data/render/` 下真实 RenderMan Maya 2027 验证数据 |
| [SCORING_zh.md](SCORING_zh.md) | `cc_lab.score` / `cc_lab.replay` 的评分定义、阈值、CLI 与离线复核，以及独立 RenderMan `--renderman` 验证回放 |
| [MODELS_zh.md](MODELS_zh.md) | 四个 CC 的可选 numpy 前向模型、公式、顺序、适用包络与预测/实测区别 |
| [RENDERING_zh.md](RENDERING_zh.md) | `cc_lab.render` 安全离线 dry-run、合成测试网格、真实 Maya 渲染步骤与限制（含 RenderMan Maya 2027 验证） |
| [INTEGRATION_zh.md](INTEGRATION_zh.md) | 渲染器注册表配置、能力、alpha/模型/适配器注册，以及接入仅渲染或仅预测渲染器 |
| [ARCHIVE_zh.md](ARCHIVE_zh.md) | 本地 `.local/archive/` 子集与清单校验、离线保存/迁移说明 |
| [CROSS_CONVERSION_zh.md](CROSS_CONVERSION_zh.md) | Maya 2027 全方向（12 个有向组合）真实渲染研究：每方向 3 个多参数场景、严格直接基线与拟合转换、固定色板/holdout400/negative/HDR、对照/许可/相机、统一实测指标、最坏样本、失败分析与独立回放 |
| [evidence/sources_zh.md](../evidence/sources_zh.md) | 厂商文档链接、可证伪假设与实测边界 |

## 快速开始

在仓库根目录使用 PowerShell 或 POSIX shell 均可；命令为英文 Python，`-B` 不写字节码：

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

- 单元测试不依赖 Maya、渲染器、网络、numpy 或 `.local/archive`；模型测试在缺少 numpy 时按测试约定跳过。
- `cc_lab.replay --archive .local/archive` 离线重算 24 色卡与 400 常规、152 个 production `planned_ok` 唯一链接，并对照各方向总数与 104 通过/48 失败；`--renderman` 追加独立 `renderman_validation` 字段而历史字段保持不变。`cc_lab.renderman_validation` 无需归档即可校验/回放入库的 RenderMan 七个数据集与全部 42 条真实交叉渲染映射链接（34 mapped 通过/8 rejected 失败），篡改 fail closed。`cc_lab.cross_validation` 独立校验/回放 `data/render/cc_cross_*` 下 12 方向 Maya 2027 研究（216 条实测链接、对照、条件与 72 条单独理论训练链接）；`cc_lab.cross_scoring --json` 离线重算其实测汇总。见 [CROSS_CONVERSION_zh.md](CROSS_CONVERSION_zh.md)。
- `tools/export_evidence.py` 只读 `.local/archive`，默认输出到忽略目录 `outputs/export`，不写 `data/`、源码或归档；带 `--renderman` 时历史文件与 `manifest.json` 逐字节不变，另行追加两个独立 RenderMan 验证文件。
- `cc_lab.render --dry-run` 是默认安全模式，仅输出合成探针与原生节点计划，不启动 Maya；`--maya-version 2024|2027`（默认 `2024`）按版本限定自动解析 Windows 的 `mayapy.exe`、`Render.exe`、`Documents/maya/<版本>/Maya.env`、隔离 `profile/<版本>` 与 Arnold `maya<版本>/bin/oiiotool.exe`，支持显式 `--mayapy`/`--render-exe`/`--maya-env`/`--no-maya-env`/`--oiio` 覆盖且不跨版本回退。真实构建使用目标版本 `mayapy` 与 CLI 准备的隔离 profile；默认复制版本匹配的本机 `Maya.env`（`--maya-env <path>` 显式覆盖、`--no-maya-env` 禁用、保护源文件与已有 profile、内容不写入日志），启动时校验并记录实际 Maya 版本；后续 `Render.exe`/提取使用带版本的命令、`render_environment` 路径与按版本限定的 OIIO（提取省略 `--maya-version` 时沿用 `layout.maya_version`，仅旧布局缺失该字段时默认 2024；显式版本与布局冲突在读取 EXR/写出结果前失败；显式 `--oiio` 不改变版本来源）；见 [RENDERING_zh.md](RENDERING_zh.md)。
- `cc_lab.models.predict(renderer, rgb, attrs=None, *, alpha=None)` 返回 `(N, 3)`，为可选 numpy 前向模型，仅用于模型预测，不等同于实测验收；依赖见 [requirements-models.txt](../requirements-models.txt)。RenderMan 还导出 `texture_transfer` 用于实测 half-float 纹理路径；`cc_lab/renderman_conversion` 提供六方向参数转换公式/拒绝原因。
- 渲染器规格与能力由 [config/renderers.json](../config/renderers.json) 配置驱动；注册表键/ID 必须为小写（`all` 保留）；`CC_LAB_RENDERERS_CONFIG` 可加载替代注册表。`render`、`predict`、`replay`、`evidence` 能力筛选 CLI/模型/回放/导出入口；仅预测注册表仍可预测但 all 目标规划/构建明确失败且不写文件，默认 dry-run/构建还强制校验配置用例与 `cases_file` 归一化一致（漂移在写入前失败）；见 [INTEGRATION_zh.md](INTEGRATION_zh.md) 与 [RENDERING_zh.md](RENDERING_zh.md)。

## 复现与新渲染器版本评估

- compact 检出即可运行 `python -B -m unittest discover -s tests` 与 `python -B -m cc_lab.score examples/saturation.json`，不需要归档、Maya 或网络。
- 原始渲染复核用 `python -B -m cc_lab.replay --archive .local/archive`；重建 curated 数据用 `python -B tools/export_evidence.py --archive .local/archive --out outputs/export`。两者只读归档，输出只写忽略目录，异常/缺失/非有限数据直接报错。
- 评估新 Maya/插件版本时，用 `python -B -m cc_lab.render --dry-run --maya-version <版本>` 准备合成探针；真实构建使用目标版本 `mayapy`（自动解析或显式覆盖）与隔离 profile；对未裁剪线性 ACEScg 原始 cells 沿用含等号 `MaxAE <= 0.05` 评分；用 `cc_lab.models` 复核模型残差与边界；复验纯 saturation、Redshift `default`/`updated`、gamma/gain 守卫、夹取和额外控制；最后经产品评审与完整像素回归决定是否改配置。详细步骤见 [RESEARCH_zh.md](RESEARCH_zh.md)；不覆盖归档、不静默放宽阈值。
- 新渲染器 ID 通过配置加适配器或模型接入；见 [INTEGRATION_zh.md](INTEGRATION_zh.md) 与 [tests/test_registry.py](../tests/test_registry.py) 中的虚拟渲染器回归测试；RenderMan 真实数据/模型/alpha/转换/相机/回放扩展测试位于 [tests/test_renderman.py](../tests/test_renderman.py)。
- RenderMan Maya 2027 真实验证数据（`data/render/renderman_maya2027_*.json` 与 `{arnold,redshift,vray}_maya2027_mapping_cells.json`）记录自身条件、NCR 非商业范围、RIS 设置、纹理转换模型、相机校准、alpha 能力、限制探针、六方向真实评分（42 条链接：34 mapped 通过/8 rejected 失败）与阻塞/失败项；它与三节点历史归档证据及其历史 replay/evidence 输出相互独立，以 opt-in `--renderman` 扩展接入。

## 最小目录结构

```text
README.md                英文总览与文档入口（README_zh.md 为中文）
docs/                    双语文档（本文件为中文主入口；README.md 为英文）
cc_lab/                  标准库评分/回放、可选 numpy 模型、离线渲染 dry-run 工具
cc_lab/renderman_conversion.py RenderMan↔Arnold/Redshift/V-Ray 六方向参数转换公式与拒绝原因
cc_lab/renderman_validation.py RenderMan 真实数据集与交叉渲染链接独立标准库校验/回放
cc_lab/render/adapters/  构建合成场景的插件特有 Maya 操作（含相机校准）
cc_lab/render/maya_version.py Maya 2024/2027 版本解析与按版本限定的 Windows 路径解析
cc_lab/render/profile.py 隔离 Maya 2024/2027 profile/Maya.env 复制与渲染环境辅助
cc_lab/registry.py       渲染器注册表加载、能力查询与模型/适配器查询
config/                  注册表 JSON 与各渲染器规格
data/                    curated 映射矩阵、参数兼容表、原生属性、152 条生产链接、caveats/manifest、渲染用例与 RenderMan Maya 2027 验证数据
examples/saturation.json cc_lab.score 的最小输入样例
tools/export_evidence.py 从本地历史归档可复现导出 curated 数据
tests/                   标准 unittest 套件（含虚拟渲染器扩展测试）
evidence/sources_zh.md   已核对厂商资料链接与证据边界（sources.md 为英文）
outputs/                 生成的临时/测试结果（已忽略）
.local/archive/          仅本地的只读历史研究子集（已忽略）
.local/archive-inventory.json  该子集的大小与 SHA-256 清单（仅本地）
```

## 核心结论速览

- **判定口径**：场景线性 ACEScg 色块均值（未裁剪 `mean_rgb`）逐通道绝对误差，未舍入浮点 **`MaxAE <= 0.05` 含等号即通过**；HDR 与 negative 单独报告，不混入 24 色卡/400 常规主表。
- **152 条 production `planned_ok`**：24 色卡通过 111/152；400 常规通过 104/152；两者同时通过 **104**，至少一项失败 **48**。这是生产验收选定写入的审计切片，不是用户总体失败率。
- **48 条失败**：`rs_legacy_hsl_level` 24、负参数守卫缺口 14（负 gain 6 + 负 offset/brightness 8）、`contrast_negative_clamp` 6、阈值边界 `contrast_clamp_marginal_tolerance` 4（`MaxAE=0.05000000074505806`）。语义差异 30 + 守卫缺口 14 + 数值边界 4；严格口径仍记 48 失败。
- **纯 saturation（A/RS S=0.7、L=2 对 V-Ray）**：裸渲染直接对照在 A→V 与 RS updated→V 均失败（24 色卡/400 常规 `0.186/0.292` 量级），仅 RS updated→Arnold 通过（`0.0058/0.00087`）。V-Ray `midpoint_scale` 与 Arnold/RS `hsv_scale` 枢轴不同，保持拒绝，不新增补偿节点。
- **48 个有序模式对**：每对至少有 1 种经验探针（38 对为主要 rescore 转换链接 + 10 对为受控原生 `level`-only modebridge 补测）；这 **不表示** 所有参数/所有输入都受支持。10 个 modebridge 单元只在已测网格上做了 `level` 标量增益对照且整体 `not_representable_all_cases_maxAE_gt_0p05`，不是生产支持声明。
- **RenderMan Maya 2027 真实验证（独立于 152 条历史）：** 7 个入库真实数据集（配置 3、语义 14、mask 7、负值/HDR 边界 17、极端 half-float 3、限制探针 4、RGBA alpha 3）；`texture_transfer` half-float 饱和/舍入以相对 `4.2e-9` 解释 bypass，模型残差契约/语义/mask/边界/极端/alpha 为 `4.68e-8`/`5.12e-5`/`1.10e-7`/`7.74e-4`/`4.87e-7`/`2.45e-8`（零 pivot 建模 `2.38e-7`；`gamma<=0` HDR 溢出未建模并抛 `ValueError`）；alpha 能力 false（无通道/端口，变化文件 alpha 无影响）；六方向真实交叉渲染映射 42 条链接 = 34 mapped 通过 / 8 rejected 失败（mapped 最大 MaxAE `0.00074`；被拒 saturation/contrast 对照失败）；NCR 非商业范围已核实；独立验证/回放/导出保留历史 104/48 基线。

详细表格、公式、gamma 范围守卫与上报语义见 [FINDINGS_zh.md](FINDINGS_zh.md)。

## 精简检出与本地历史归档

- **Git 中只保留紧凑内容**：代码、文档、测试、示例、配置和小体积 curated 数据。原始渲染图、Maya profile、日志、转储、密钥、大型二进制/归档均不入库，`.gitignore` 已做防护。
- **`.local/` 始终被忽略且仅限本地**：`.local/archive/` 是旧研究树的只读历史子集，保留供 `replay`/导出复核；`.local/archive-inventory.json` 记录该子集文件大小与 SHA-256，由本地流程生成。发布文件不包含机器绝对路径、客户资产名或密钥。
- **compact checkout 可独立使用**：阅读文档、使用 `data/`、运行 `unittest`、`cc_lab.score examples/saturation.json` 与 `cc_lab.renderman_validation` 都不需要 `.local/archive`。只有 `cc_lab.replay --archive .local/archive` 与 `tools/export_evidence.py --archive .local/archive` 需要它；其 RenderMan `--renderman` 扩展从已跟踪 `data/render/` 追加独立产物并保持历史基线不变。
- **归档只读**：所有重新生成结果只写到忽略的 `outputs/` 或调用方临时路径；不覆盖源码、`data/` 或归档。旧归档中的脚本仅作为研究数据，不作为本仓库入口执行。

## 推荐阅读路径

- 快速了解结论与决策：本文件 → [FINDINGS_zh.md](FINDINGS_zh.md) → [data/production.csv](../data/production.csv)。
- 复核数字：[SCORING_zh.md](SCORING_zh.md) → `python -B -m cc_lab.replay --archive .local/archive`。
- 检查映射/参数/原生属性：[DATA_zh.md](DATA_zh.md) → `data/mapping.csv`、`data/compatibility.csv`、`data/native.json`。
- 公式与边界：[MODELS_zh.md](MODELS_zh.md) → [FINDINGS_zh.md](FINDINGS_zh.md) 的公式与限制章节。
- 新渲染器/新版本复验：[RENDERING_zh.md](RENDERING_zh.md) → [RESEARCH_zh.md](RESEARCH_zh.md) 的“评估新渲染器版本”流程。
- 扩展渲染器注册/模型/适配器：[INTEGRATION_zh.md](INTEGRATION_zh.md) → [config/renderers.json](../config/renderers.json)。

## 边界与许可

- 所有结论仅覆盖已测合成场景、合成色板与已声明的参数包络；未使用客户场景/资产，未验证客户渲染管线的色彩管理与采样噪声，未覆盖真实材质 opacity/coverage 的 alpha 合成路径。
- 缺失/失败/隔离渲染永不记作通过；未测组合明确列为未验证/不支持，而非“已测失败”。
- 本仓库未声明任何许可证；外部厂商文档与链接见 [evidence/sources_zh.md](../evidence/sources_zh.md)，受其各自条款约束。
