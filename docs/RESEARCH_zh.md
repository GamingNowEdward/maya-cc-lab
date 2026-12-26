# 研究进度、剩余问题与复现

[English](RESEARCH.md) | [简体中文](RESEARCH_zh.md)

本文记录研究仓的当前状态、已可复核的证据、仍需产品决策/后续研究的事项，以及离线复现和评估新渲染器版本的工作流。结论与公式见 [FINDINGS_zh.md](FINDINGS_zh.md)，数据字段见 [DATA_zh.md](DATA_zh.md)，评分与模型/渲染工具分别见 [SCORING_zh.md](SCORING_zh.md)、[MODELS_zh.md](MODELS_zh.md)、[RENDERING_zh.md](RENDERING_zh.md)。

## 1. 仓库与证据状态

- **精简直检出不依赖历史归档**：`data/`、`docs/`、`cc_lab/`、`config/`、`tests/`、`examples/`、`tools/` 均为可分享的小体积内容；单元测试、`cc_lab.score examples/saturation.json`、阅读 curated 数据都不需要 `.local/archive`、Maya、渲染器、网络或 numpy。
- **本地历史归档**：`.local/archive/` 是只读的旧研究树子集（old outputs/scripts 只作研究数据，不作为入口执行），`.local/archive-inventory.json` 是本地流程生成的逐文件大小/SHA-256 清单；归档完整性校验与离线迁移见 [ARCHIVE_zh.md](ARCHIVE_zh.md)。Git 通过 `.gitignore` 排除 `/.local/`、`outputs/`、渲染图、Maya profile、日志/转储/密钥类文件；归档包含原始渲染等大体积数据，**不入 Git**，发布文件中不含机器绝对路径或客户资产名。
- **离线复核入口**：`python -B -m cc_lab.replay --archive .local/archive` 与 `python -B tools/export_evidence.py --archive .local/archive --out outputs/export` 仅在拥有本地归档时可用；两者只读归档，只写到忽略的 `outputs/` 或调用方临时目录，缺文件/被污染/非有限数据时 fail closed。
- **无产品运行时依赖**：所有工具仅用 Python 3.10+ 标准库（`cc_lab.models` 可选 numpy），不 import `materialConvert`，不修改产品配置/源码，未做任何 git 写操作。
- **配置驱动的渲染器注册表**：`config/renderers.json` 与 `config/renderers/*.json` 定义渲染器 ID、插件、节点 I/O、实验规格、alpha 与渲染/预测/回放/证据能力以及模型/适配器引用；`cc_lab/registry.py` 负责加载并供工具按能力查询；插件特有的 Maya 操作隔离在 `cc_lab/render/adapters/`，前向模型数学保持独立；扩展规则见 [INTEGRATION_zh.md](INTEGRATION_zh.md)。

## 2. 已完成的可复核证据

- **生产 `planned_ok` 审计**：152 个唯一 production link × 4 数据集 = 608 行全部原始 attrs、规划目标、manifest 准入/哈希与 raw `mean_rgb` 一致核对；24 色卡通过 111/152，400 常规通过 104/152，两者同时通过 104，至少一项失败 48，验证错误 0。数据落地为 `data/production.csv`（见 [DATA_zh.md](DATA_zh.md)）。
- **48 条失败归因**：24 `rs_legacy_hsl_level`、8 `negative_offset_clamp`、6 `negative_gain_clamp`、6 `contrast_negative_clamp`、4 `contrast_clamp_marginal_tolerance`（`MaxAE=0.05000000074505806`）；逐条原因、方向和原始值见 [FINDINGS_zh.md](FINDINGS_zh.md) 与 `data/production.csv`。
- **纯 saturation 原始复核**：独立读取接受 manifest 的 production 原始渲染 `mean_rgb`，重算 A→V、RS→V、RS→A 三对 24 色卡/400 常规数值，6/6 舍入值命中预期、cells 与 results 一致、与 closing accepted 无重叠；结果 `0.18605348/0.29153317`（FAIL）、`0.18615654/0.29134175`（FAIL）、`0.00579536/0.00086688`（PASS）。
- **六方向 MC 重算**：3,928 个 link×dataset 行（ok 3,751、pass 1,499、fail 2,252；unsupported_input 176、missing_source_case 1）；111 个 accepted clean tags（Arnold 24、campaign 71、closing 10、quality exact-fit 6）。旧 cross/finalmatrix 的 4,016 行与 73/107 clean 口径已被 rescore 主口径取代并保留为 legacy 说明；4 个 campaign tag 的旧严格 QC 与主 rescore 接受差异已显式标为 ambiguous。
- **矩阵与兼容表**：`data/mapping.csv` 覆盖 48 个有序跨渲染器模式对，`data/compatibility.csv` 覆盖 790 行 = 336 通用（48×7）+435 非通用源控制 +19 目标特有（源自历史权威 48 行×37 列矩阵与 790 行×38 列兼容表）；`data/native.json` 覆盖三个 Maya 原生 CC 的全部属性、声明/有效默认值、范围/开关/类型/角色。48/48 模式对至少有一种经验对比（38 个 rescore 链接 + 10 个 modebridge 受控 `level`-only 探针），范围边界见 [FINDINGS_zh.md](FINDINGS_zh.md) §7.4。
- **模式桥接**：16/16 新 `mb_*` 标签真实渲染 QC accepted，196/196 真实 case 模型 vs 实测 `MaxAE≤0.05`（最大 `0.005811`）；10 个阻塞模式对在已测网格全部 `not_representable_all_cases_maxAE_gt_0p05`，仅集成 `level`-only 受控对比，额外 `hue90`/`sat0.7` 探针不外推，未回写矩阵/配置。
- **数值模型与边界复核**：三渲染器历史前向模型经 clean chunks 复核（97 chunks、323 keep-out cases/2660 rows；模型域检查与实测分层）；Redshift 边界确认 `Q16` fp16 输入/输出、luma cap≈`21.113`、`updated` 阈值 `1/64` 括在 `(0.0156197,0.0156448]`、legacy `contrast=1` HDR 病态、`xsiMode` 在常规组合休眠、负输入 `abs`；V-Ray 178,506 样本中 79 个 >0.05 全在精确零通道/极端尺度，clean interior/combined 无 >0.05。
- **RenderMan Maya 2027 真实验证与六方向映射**：已接入第四款渲染器（`renderman`，`PxrColorCorrect` → `PxrConstant`，render+predict、离线适配器/模型、NCR 非商业许可有效、RIS 1 采样、ACEScg、无水印/许可标记），在 `data/render/` 入库七个真实数据集：配置对照/探针（3）、属性语义（14）、mask（7）、负值/混合符号/HDR 边界（17）、极端 half-float 溢出/下溢（3）、限制探针（4）与 RGBA alpha 探针（3）。真实 bypass 渲染与显式 `texture_transfer` half-float 饱和/舍入（+/-65504、binary16、下溢）相对误差 `<=4.2e-9`；加入后前向模型 MaxAE 从 `1.22e-3`/`0.01997` 降至配置/语义/mask/边界/极端/alpha 的 `4.68e-8`/`5.12e-5`/`1.10e-7`/`7.74e-4`/`4.87e-7`/`2.45e-8`（零 pivot 限制建模 `2.38e-7`；`gamma_neg_zero_hdr` 实测有限基色但未建模，模型抛 `ValueError`）。Alpha 能力为 false：含 `0..1` 变化 alpha 的真实 RGBA 纹理使 RGB 恒定且所有色块中心输出 alpha `1.0`，节点探针未发现 `PxrColorCorrect` 的 alpha/透明度端口。六方向交叉渲染（42 条有向链接）评分 **34 mapped 通过 / 8 rejected 失败**：RenderMan↔Arnold 6 通过 + 2 被拒（contrast/pivot），RenderMan↔Redshift 4 + 1（contrast），RenderMan↔V-Ray 7 + 1（saturation）；mapped MaxAE 全部 <= `7.37e-4`。Arnold/Redshift 交叉 atlas 相机错位失败与校准修复记录在 `renderman_maya2027_mapping.json`。独立验证/回放/导出扩展（`cc_lab.renderman_validation`、`cc_lab.replay --renderman`、`tools/export_evidence.py --renderman`）保留历史 152 条链接回放（104 通过/48 失败）与五文件导出；见 [FINDINGS_zh.md](FINDINGS_zh.md) §10、[RENDERING_zh.md](RENDERING_zh.md)、[DATA_zh.md](DATA_zh.md) 与 [MODELS_zh.md](MODELS_zh.md)。
- **全方向 Maya 2027 转换研究（独立于 152 条与 RenderMan 42 条基线）：** `data/render/cc_cross_*` 覆盖四种 CC 节点全部 12 个有向组合，每方向 3 个多参数源场景（常规链、显式顺序冲突、不兼容/困难参数补偿），使用真实 Maya 2027 分别渲染的源/目标 cells、独立 400 色常规留出、64 色负值、64 色 HDR 压力集，以及仅用于模型拟合的固定 130 色训练色板。216 条实测链接（12×3×3×2 基线/拟合）：仅 7 条通过（基线 4、拟合 3；双模式均通过 3 对；拟合在 71/108 对中降低 MaxAE，但新增通过 0 对、回退 1 对 HDR）；holdout 每模式通过 2/36，而拟合降低平均 MAE `0.2373→0.0761`、RMSE `0.2703→0.0937`、P95 最大值 `1.2639→0.4774`、超阈比例 `0.8883→0.6623`；negative 两模式均 0/36，HDR 基线 2/36、拟合 1/36。72 条训练预测章节单独保存，不计入实测计数。全部 12 个 renderer×dataset 运行核验 Maya 2027、ACEScg、原始 float EXR、有限 cells、bypass/重复/neutral 对照、相机、许可/日志标记；Redshift 横版相机校准已修复，被丢弃尝试记录为不参与评分。独立离线回放：`python -B -m cc_lab.cross_validation`；可复用核心 `cc_lab.cross_conversion`、评分 `cc_lab.cross_scoring`、渲染运行器 `cc_lab.cross_render`/`tools/run_cross_maya2027.py`、暂存汇集器 `tools/finalize_cross_data.py`；详见 [CROSS_CONVERSION_zh.md](CROSS_CONVERSION_zh.md) 与 [FINDINGS_zh.md](FINDINGS_zh.md) §11。
- **路径与原生属性**：226 个合法原生场景、904 行路径（452 roundtrip + 452 detour），计划写入/回读失败 0；原生属性规模与 fresh vs listDefault 差异已核对（见 `data/native.json`）。
- **渲染补测与排除**：Arnold clean 24 chunks、campaign 71 accepted、closing 10 accepted/2 failed（含 V-Ray HDR `p008` 与 stress `stress_vr_19` 的 native inf 反例）；`p045`/`p046` 仅 Bucket sampler 新进程控制数据 accepted，默认 progressive 约 90% 停滞未解；failed/隔离结果从不进入 pass 计数或均值。

## 3. 待产品决策与剩余研究

### 3.1 待决策（非阻塞，均未实施）

- **Redshift 目标模式策略**：当前生产 `target_modes=["default"]`，fresh 节点实际 `updatedMode=True`；24 条 legacy `level` 失败中 15 条有同值 raw `updated` 控制通过色卡+400，但 9 条无同值控制，且 negative 与高 level HDR 仍受限；`rsrisk` V→RS 反事实 400 常规 default `4/15` vs alternative updated `15/15`。需产品确认是否切换目标模式；若切换要改配置/模式选择并重跑规划、路径、风险、rescore 与独立 clean 像素回归，不得只把 `updated` 加入 `target_modes` 就宣称修复。
- **负参数合同守卫/边界政策**：14 条负 gain/负 offset/brightness 应补源侧范围守卫/合同报告（非补偿节点）；6 条 contrast 负输出夹取（V-Ray 夹 0 vs Arnold 留负）需明确合同/告警；4 条 `contrast_clamp_marginal_tolerance` 需显式决定严格 `0.05` 还是容差规则，若放宽只能改规则与测试，不得静默。
- **未建模额外控制不静默**：Arnold `invert`/`mask`/`alpha*`、V-Ray tint/rewire/`adv_use_*`/`adv_rgb_*`/非 1 `adv_base`/`printer per` 等源端非中性时当前静默丢弃（69 场景/276 行）；应单独检测并 WARN/阻断，不混入 48 条失败；跨渲染保留需扩展通用参数/算法与目标能力，无单 CC 等价时保持拒绝/报告。
- **规划器/通用代码**：目标模式平手/计数按实际可写参数集与损失权重选择并暴露备选 issue（4 LOST_GAIN、5 LOST_HUE、381 次平手）；gamma 派生增加 provenance/联合重解码（当前二次转换把 gain2+gamma1.5 折叠为 gain≈2.828）；源 raw 范围在规划器侧预检；固定 `contrast_pivot` 不计独立支持；未建模控制扫描与周期 hue 归一。

### 3.2 剩余研究/未验证限制

- **保持已确认拒绝**：不同 saturation 算法族（HSV max vs midpoint）不互通；RS S 曲线 contrast vs 线性/幂 contrast 不放开；V-Ray `advanced_printer` 目标无配置/不支持；V-Ray `advanced_fstops` 若未来作为目标，需先补目标渲染验证与 pow2 UI 语义；不新增补偿/辅助节点。
- **V-Ray HDR 溢出**：`p008`/`stress_vr_19` 的 `adv_contrast=0.01` 原生 float32 inf 仍无有限渲染结果；归档为 failed/missing，不报 pass。
- **Progressive sampler**：`p045`/`p046` 仅 Bucket 新进程控制数据；默认 progressive 停滞/超时未解，不外推。
- **模型/域空白**：Redshift legacy `contrast=1` HDR 近白/近原色病态（无稳定光滑函数）、updated `S≈1/64` ±`~1e-4` 高风险窗口、Q16 输出格点与 luma cap、负输入 0.5 阈值 ±half-ULP 窗口；V-Ray 精确零通道 crosstalk `~1e-9..2.7e-7` 易被幂/offset 放大、`(0,1e-4)` 非零通道无 clean 覆盖、极端尺度须按相对误差；Arnold 负 exposure 约 `1.0000229` 偏差可被高 gamma/contrast 放大；alpha 仅验证到 emission/标量 sink，未覆盖真实材质 opacity/coverage 合成路径；`xsiMode` 仅在已测 fit/extra/edge 组合中休眠，不推广到所有输入。
- **全方向转换限制**：12 方向研究仅合成色板、仅标量 RGB 原生参数（不含逐通道向量、rewire/tint/mask/invert/alpha、legacy Redshift 或其它 V-Ray 模式族），无辅助节点；拟合仅在固定训练色板的前向模型预测上进行，真实渲染前冻结参数。它不建立通用多参数等价：随机 400 色留出上每模式仅 2/36 链接通过，negative 压力 0/36，HDR 基线 2/36、拟合 1/36；HDR 绝对误差只作域限制证据。压力色板的 bypass/neutral 差异反映原生夹取/门控/HSV 上界行为；Redshift 横版 atlas 校准仅对已测 3:2/方版布局为方向感知。
- **外部环境空白**：历史证据仅合成场景/合成色板；未使用客户场景/资产，未在客户渲染管线验证色彩管理与采样噪声；历史 Arnold/Redshift/V-Ray 结论未在新 Maya/插件版本重新验证。RenderMan 28.0 on Maya 2027 在 `data/render/` 下有独立真实验证数据与限制：NCR 非商业许可范围（仅本地合成非商业研究）、half-float 纹理转换（`±65504` 饱和/binary16 下溢；均匀色块中心之外的空间缩放/mip 滤波未建模）、alpha 无通道/端口能力（capability false；标量 `inputMask` 连线未做真实渲染）、零 pivot 返回 0（已建模）、`gamma<=0` HDR 溢出原生给出有限饱和基色但未建模且模型抛错、NaN/Inf 输入不支持；交叉渲染映射仅验证于非负 24 色板与单参数 case，Redshift legacy/其它 V-Ray 模式与逐通道向量 gain 不在范围。见 §5 流程与 [FINDINGS_zh.md](FINDINGS_zh.md) §10。

## 4. 复现工作流

所有命令在仓库根目录执行，`python -B` 不写字节码；Windows PowerShell 与 POSIX shell 通用，离线、无网络、无安装要求。

### 4.1 一次性/日常检查

```powershell
python -B -m unittest discover -s tests
python -B -m cc_lab.score --help
python -B -m cc_lab.score examples/saturation.json
python -B -m cc_lab.render --help
python -B -m cc_lab.render --dry-run
python -B -m cc_lab.renderman_validation
python -B -m cc_lab.cross_validation
python -B -m cc_lab.cross_scoring --json
```

- `unittest discover -s tests`：标准库测试；在无 `.local/archive`、无 Maya、无 numpy 的干净检出中也应通过（模型测试在 numpy 缺失时按约定跳过）。它验证 curated 数据一致性与工具行为，并通过 `tests/test_registry.py`、`tests/test_profile.py`、`tests/test_renderman.py` 与 `tests/test_models.py` 覆盖渲染器注册表扩展/能力筛选、小写与保留字 ID 拒绝、仅预测 all 目标零写入失败、配置用例/`cases_file` 漂移预检、相机校准辅助函数、七个 RenderMan 真实数据集/模型/alpha/转换/映射检查以及独立验证回放/导出篡改 fail-closed 行为。
- `cc_lab.renderman_validation`（标准库，无需归档）：校验追踪的 RenderMan 数据哈希/计数/有限性/alpha 元数据并重算全部 42 条真实交叉渲染映射链接（34 mapped 通过/8 rejected 失败），篡改 fail closed；schema 见 [SCORING_zh.md](SCORING_zh.md)。
- `cc_lab.cross_validation`（标准库，无需归档/Maya/numpy）：校验入库 12 方向研究的 manifest、无交集色板、冻结计划/直接基线重放、24-case 渲染 cells、对照、条件/许可/相机与全部 216 条实测链接（篡改 fail closed）；`cc_lab.cross_scoring --json` 从紧凑 cells 重算实测汇总并单独保留理论训练链接；详见 [CROSS_CONVERSION_zh.md](CROSS_CONVERSION_zh.md)。
- `cc_lab.score examples/saturation.json`：对小型真实 raw 对照 fixture 计算逐通道 MaxAE/MAE/RMSE/P95/超限比例，严格输入校验、无裁剪、含等号 `<=0.05`；输出/选项见 [SCORING_zh.md](SCORING_zh.md)。
- `cc_lab.render --dry-run`：离线生成合成原生 CC 探针计划（含 matched `S=0.7, L=2` 与 controls/bypass），不启动 Maya 或渲染器；安全默认模式与真实渲染说明见 [RENDERING_zh.md](RENDERING_zh.md)。渲染器规格/能力来自注册表，扩展见 [INTEGRATION_zh.md](INTEGRATION_zh.md)。

### 4.2 需要本地历史归档的复核

```powershell
python -B -m cc_lab.replay --archive .local/archive
python -B -m cc_lab.replay --archive .local/archive --renderman
python -B -m cc_lab.renderman_validation
python -B tools/export_evidence.py --archive .local/archive --out outputs/export
python -B tools/export_evidence.py --archive .local/archive --out outputs/export --renderman
```

- **Replay**：只读 `.local/archive` 的 accepted/clean manifests 与原始渲染 `mean_rgb`，从 24 色卡与 400 常规原始 cells 重算 152 个唯一 production `planned_ok` 链接，核对六方向总数及 104 通过/48 失败，并 fail closed 处理被污染、缺失或非有限数据；不依赖客户端路径或 `materialConvert`，不写归档。细节见 [SCORING_zh.md](SCORING_zh.md)。带 `--renderman` 时历史字段保持一致，追加独立 `renderman_validation` 字段，从 `data/render/` 校验/回放七个 RenderMan 数据集与全部 42 条真实交叉链接（34 mapped 通过/8 rejected 失败，无需归档/numpy；也可独立运行 `cc_lab.renderman_validation`）。
- **Export**：从归档重建 curated 数据到 `outputs/export`（参数默认 `--archive .local/archive --out outputs/export`）；可重复运行并与已跟踪 `data/` 比较，确认 curated CSV/JSON 未漂移。脚本默认不写 `data/`、源码或归档；更新 `data/` 属于人工审阅后的显式动作。带 `--renderman` 时历史五文件与 `manifest.json` 逐字节不变，另行校验/写出两个独立文件（`renderman_validation.json`、`renderman_validation_manifest.json`）。字段与比较方式见 [DATA_zh.md](DATA_zh.md)。

### 4.3 模型预测（可选 numpy）

```powershell
# 安装可选依赖（仅在需要前向模型预测时）
python -B -m pip install -r requirements-models.txt
```

```python
from cc_lab.models import predict
from cc_lab.models.renderman import texture_transfer
# predict(renderer, rgb, attrs=None, *, alpha=None) -> numpy.ndarray (N, 3)
# renderer 为具备 predict 能力的注册 ID；默认配置为 "arnold" / "redshift" / "vray" / "renderman"；rgb 形状 (N,3) 或单色 (3,)
# RenderMan 文件纹理渲染实验：predict("renderman", texture_transfer(source_rgb), attrs)
# 复现实测的 half-float（+/-65504 饱和/binary16）纹理路径。
```

模型是数值预测，不是实测验收；保持公式/顺序/默认值/模式开关，并明确标注未支持/未验证包络，见 [MODELS_zh.md](MODELS_zh.md) 与 [FINDINGS_zh.md](FINDINGS_zh.md) §5–§10。RenderMan 零 pivot 现返回 0（实测），`gamma<=0` 溢出抛 `ValueError`（未建模），alpha 被拒（`capability=false`）。

### 4.4 在干净检出中复现的约束

- 单元测试、`cc_lab.score`、`cc_lab.render --dry-run`、`cc_lab.renderman_validation`、`cc_lab.cross_validation` 与 `cc_lab.cross_scoring` 不依赖 `.local/archive`；若把仓库复制到无 `.local/` 的新目录，它们仍应运行。缺失 `.local/archive` 时历史 `replay`/`export` 应明确报错，不回退到猜测或旧结果；RenderMan 验证/导出扩展与全方向研究校验只读已跟踪的 `data/render/`。用 `cc_lab.cross_conversion` 重新生成全方向冻结计划需要可选 numpy；回放实测链接不需要。
- 所有生成结果只写 `outputs/` 或调用方临时位置；不写 `.local/archive`、不写 `data/`、不写源码。
- 归档中的旧脚本不作为本仓库执行入口；本仓库工具全部为可读的标准库/可选 numpy 实现。

## 5. 如何评估新渲染器版本

建议把新版本（Maya、Arnold/MtoA、Redshift、V-Ray 或 RenderMan 任一变化）当作全新受控实验，不覆盖旧证据：

1. **冻结环境与来源**：记录 Maya 版本、插件版本（适用时加 RenderMan/RfM）、颜色空间（场景线性 ACEScg）、渲染采样/进程设置、节点原生属性默认值与有效默认值、探针网格说明；只用合成场景/色板，不把客户资产或机器路径写入可发布文件。
2. **生成探针计划**：用 `python -B -m cc_lab.render --dry-run --maya-version <版本>` 生成/演示网格（含 24 色卡、400 常规、HDR、negative、matched `S=0.7, L=2` 裸对照、bypass/controls 与显式模式开关）；真实构建使用用户可控的目标版本 `mayapy`（按版本限定自动解析或显式覆盖）与隔离 `profile/<版本>`，逐次执行、避免并发 Render，安全细节见 [RENDERING_zh.md](RENDERING_zh.md)。新渲染器 ID/配置通过 [INTEGRATION_zh.md](INTEGRATION_zh.md) 接入。
3. **提取与质检**：仅接受通过 QC 且有限（finite）的原始渲染，记录 manifest、tag、SHA-256 与原始 cells；失败/隔离结果单独标记，永不进入 pass 计数或均值。逐 patch 取未裁剪线性 ACEScg `mean_rgb`，不在评估端裁剪负值。通过 CLI 隔离 profile 构建场景（默认复制版本匹配的本机 `Maya.env`，内容不写入日志），核对记录的实际 Maya 版本与目标一致，并使用版本匹配的 `Render.exe` 与构建结果中的 `render_environment` 运行渲染。
4. **按同一口径评分**：对原始 cells 使用与 [SCORING_zh.md](SCORING_zh.md) 相同的逐通道绝对误差和 `MaxAE <= 0.05` 含等号规则；分数据集报告（24 色卡、400 常规、HDR、negative 不混算），并保留最差色块/通道与未舍入 MaxAE。
5. **重新检查模型**：用 `cc_lab.models.predict` 对比新版本实测，记录最大误差、p95 与边界窗口；若版本变化导致已有方程/范围/默认值失效，先更新模型或明确降级为未验证，再用于任何转换判断，见 [MODELS_zh.md](MODELS_zh.md)。
6. **回归关键结论与守卫**：至少复验纯 saturation（A/RS→V-Ray 拒绝、RS updated→Arnold 通过）、Redshift `default` vs `updated`、gamma/gain 白名单、负参数/夹取/阈值边界、额外控制非中性、V-Ray 零通道/溢出边界；结果保存到 `outputs/` 并生成新 hash 清单，不修改 `.local/archive`。
7. **变更决策**：任何配置/规划器/算法改动须经产品评审与完整像素回归；不能仅靠改 JSON 放开已确认的算法不匹配，也不能静默放宽阈值或删除守卫；导出/curated 数据仅经 `outputs/export` 复核后人工更新。

RenderMan Maya 2027 验证（`data/render/renderman_maya2027_*`）为新接入渲染器示范了该流程：隔离 profile、实际 Maya 版本核验、适配器上报 RfM NCR 非商业许可有效性与范围、真实渲染日志/输出标记检查、记录 SHA-256 的原始 cells、相机/纹理校准说明、纹理路径与着色器分离（`texture_transfer`）、负值/HDR/极端输入、alpha 能力 false 证据、零 pivot/溢出限制探针、六方向真实交叉渲染转换评分（42 条链接：34 mapped 通过/8 rejected 失败）与明确限制，且不改历史归档证据或 152 条链接基线。

全方向研究（`data/render/cc_cross_*`）把同一受控流程扩展到全部 12 个有向组合 × 3 个多参数场景 × 3 个数据集，比较严格直接基线与有界拟合转换；真实渲染前冻结参数，每个渲染器/色板复用一张 24-case atlas，分离 216 条实测链接与 72 条理论训练链接，记录不可表示/退化拟合与压力域限制，并由 `cc_lab.cross_validation` 独立回放，不修改 152 条或 RenderMan 42 条基线；见 [CROSS_CONVERSION_zh.md](CROSS_CONVERSION_zh.md)。
