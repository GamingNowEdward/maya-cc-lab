# 原始线性 RGB 评分与离线复算说明

[English](SCORING.md) | [简体中文](SCORING_zh.md)

## 范围

`cc_lab.score` 与 `cc_lab.replay` 使用 Python 3.10+ 标准库实现，不导入 product 代码，不执行旧研究脚本，不写归档或源码树。`score` 对任意两份场景线性（scene-linear）RGB 采样均值做逐通道误差评分；`replay` 从只读归档的原始 `cells` 中复算生产链接在 24 色卡与 400 样本常规集上的指标，并与参考 CSV 对照。官方评分口径是未取整、未裁剪、未减去 bypass 的原始 RGB 值：逐通道绝对误差的 MaxAE `<= 0.05` 为通过（含等号）。

## 命令行

```text
python -B -m cc_lab.score --help
python -B -m cc_lab.score examples/saturation.json
python -B -m cc_lab.score examples/saturation.json --threshold 0.05
python -B -m cc_lab.replay --archive .local/archive
python -B -m cc_lab.replay --archive .local/archive --csv outputs/replay.csv
python -B -m cc_lab.replay --archive .local/archive --renderman
python -B -m cc_lab.renderman_validation
python -B -m cc_lab.cross_validation
python -B -m cc_lab.cross_scoring --json
python -B -m unittest discover -s tests
```

`--archive` 默认 `.local/archive`。`--csv` 仅在调用方显式给出时写出，默认不产生文件；拒绝写入归档目录内部，`outputs/` 已由仓库忽略。成功时 `score` 输出 `cc_lab_score_v1` JSON，`replay` 输出单行紧凑 `cc_lab_replay_v1` JSON；带 `--renderman` 时追加独立 `renderman_validation` 字段而历史字段保持完全一致。`cc_lab.renderman_validation` 是追踪的 RenderMan 真实 Maya 2027 数据集与六方向交叉渲染 cells 的独立标准库校验/回放器（无需归档，fail closed）。输入错误、缺失、篡改或非有限数据写入 stderr 并返回非零；不向 stdout 输出噪声。正常评分即使未通过阈值也返回 0，通过与否见 `pass` / `all_pass`。

## score 输入文件格式

UTF-8 JSON（允许 BOM），严格解析：拒绝重复键、`NaN`/`Infinity` 常量、解析后溢出的非有限数、布尔值冒充数字、字符串数字、错误长度、空采样集。顶层只允许以下字段：

| 字段 | 必填 | 含义 |
| --- | --- | --- |
| `description` | 否 | 字符串说明 |
| `threshold` | 否 | 非负有限阈值，默认 `0.05`；`--threshold` 可覆盖 |
| `observations` | 是 | 非空对象，名称到观测的映射 |
| `comparisons` | 是 | 非空数组，每项只含 `name`、`reference`、`candidate` |

每个观测是“样本 ID 到 `[R, G, B]` 三通道数值”的非空对象。样本 ID 必须是非空字符串，三通道值必须是有限实数（不限制在 `[0,1]`，不做裁剪）。比较中的 `name` 不得重复，`reference`/`candidate` 必须指向已有观测且不能用同一观测自比；两份观测的样本 ID 集合必须完全一致。

`examples/saturation.json` 取自实际通过的原始 production `cells`：Arnold p113 与 Redshift p108 分别对比 VRay p055（0.7 饱和度、level 2 直接替代），24 个 ColorChecker patch 的原始 `mean_rgb`，未做任何取整或处理。按归档内 `recheck_raw_pairs.py` 的独立参考，两项 MaxAE 精确值为 `0.18605348382607784` 与 `0.1861565402568945`（8 位小数 `0.18605348`、`0.18615654`），最差样本均为 `patch_r2_c3` 的第 2 通道（B），在 0.05 阈值下均不通过。400 样本常规集由 `replay` 单独覆盖，其对应参考 MaxAE 为 `0.29153317166492343` 与 `0.2913417504169047`。

## score 指标与输出

对每个样本、每个通道计算 `abs(candidate - reference)`，展平全部 `channel_count = sample_count * 3` 个绝对误差：

- `max_abs_error`：最大绝对通道误差；`pass = max_abs_error <= threshold`（含等号）。
- `mae`：绝对误差算术平均；`rmse`：平方误差均值开方。
- `p95_abs_channel_error`：排序后按 `rank = 0.95 * (n - 1)` 在相邻秩间线性插值。
- `over_threshold_count` / `over_threshold_ratio`：任一通道严格大于阈值的 patch 数及其占 `sample_count` 比例。
- `channel_over_threshold_count` / `channel_fraction_gt_threshold`：严格大于阈值的通道数及其占 `channel_count` 比例。
- `worst_sample_id`、`worst_channel`（0/1/2）、`worst_channel_name`（R/G/B）：按样本 ID 及通道升序遍历时首次达到最大误差的位置；同时给出 `worst_abs_error`、`worst_reference_rgb`、`worst_candidate_rgb`。

每个比较输出 `name`、`reference`、`candidate` 与上述字段及 `threshold`、`sample_count`、`channel_count`、`p95_method`。顶层含 `schema`、`threshold`、`pass_rule`、`no_clamping`、`no_bypass_subtraction`、`comparison_count`、`comparisons`、`all_pass`。

## replay 输入与校验

`replay` 只读归档根目录，默认 `.local/archive`，要求以下文件存在且结构严格：

1. `campaign/manifest.json`、`arncampaign/manifest.json`、`closing/manifest.json`：JSON 数组，每项包含字符串 `path`、`tag`、`renderer`、`dataset`、`group`、`status`。所有清单路径全局去重；只有 `group == "production"` 且 `status` 为 `accepted` 或 `clean`、且数据集属于本次两个目标集的条目参与原始文件读取。缺失、结构错误、重复路径、未知 renderer 直接失败。可接受的渲染器 ID 由渲染器注册表的 `replay` 能力查询；默认配置保留三个历史 ID `arnold`、`redshift`、`vray`（RenderMan 仅配置 render+predict，因此不参与历史归档 replay；独立扩展见下文）。
2. 归档内 `rescore/out/link_dataset_metrics.csv`：仅使用 `source_group == "production"`、`link_variant == "production"`、`source_plan_status == "planned_ok"` 的 `colorchecker`（24 样本）与 `validation_regular`（400 样本）行。校验每行 `direction == source_renderer->target_renderer`、`issue_reasons` 为空、`eval_status == "ok"`、阈值 `0.05`、样本/通道数一致、计数范围与有限数值合法；每个链接必须同时具备两个数据集且元数据一致，同一链接同一数据集不得重复。`source_files_json` / `target_files_json` 必须各含恰好一个文件对象，提供 `path` 与 64 位十六进制 `sha256`，且同一路径的引用信息不得冲突。
3. 原始文件：从清单路径解析到归档内实际文件。路径前缀归一化仅在归档内部进行：拒绝绝对路径、空段、`.`、`..`、驱动器盘符及越界路径；依次去掉开头路径段，取首个在归档内存在且为普通文件的相对后缀。不硬编码历史项目前缀或本机绝对路径。校验 CSV 引用路径确实对应通过的 production 清单条目且 renderer/dataset 一致；校验原始文件字节 SHA-256 与 CSV 一致；校验原始 JSON 的 `renderer`、`dataset_name`、`tag` 与清单条目一致；校验 `all_finite` 与每个 cell 的 `finite`、`nan_count`、`inf_count` 标记及 `mean_rgb` 三通道为有限实数。重复清单路径、重复规范化文件、重复已接受 case、重复样本或缺失必需 case 均失败。文件按清单顺序逐文件顺序读取，只保留必需 case 的采样均值，其余大对象在读完后释放，不一次性加载全部归档。

## replay 复算与结果

对 152 个唯一 planned_ok 生产链接逐一复算 `colorchecker` 与 `validation_regular`（共 304 个链接-数据集行），直接使用 `score.compute_metrics` 与上述公式，不裁剪、不减去 bypass、不对原始值取整。随后与参考 CSV 的 `max_abs_error`、`mae`、`rmse`、`p95_abs_channel_error`、`over_threshold_ratio`、`channel_fraction_gt_threshold` 比较（相对/绝对容差 `1e-12 * max(1, |a|, |b|) + 1e-15`），并精确比较 patch/channel/超限计数、`pass` 标记；参考的 worst 样本与通道须在原始采样中存在且其误差等于复算 MaxAE。任何偏差、缺失、非有限、被篡改或计数不符都 fail closed。

当前归档的实际复算结果：`colorchecker` 152 行中 111 通过、41 失败；`validation_regular` 152 行中 104 通过、48 失败。按链接统计，两个数据集同时通过（`both_pass`）为 104；至少一个数据集失败（`failed_any = links - both_pass`）为 48；两个数据集同时失败（`failed_both`，逐链接显式统计两个数据集均失败）为 41；其余 7 条为混合结果（`colorchecker` 通过而 `validation_regular` 失败）。注意 48 表示“至少一项失败”，不是“双失败”：`validation_regular` 的 48 条失败恰好包含全部 41 条 `colorchecker` 失败与 7 条混合失败，因此其失败数与 `failed_any` 相同只是集合包含关系，不能据此把 `validation_regular` 的 48 条失败误读为两个数据集同时失败。六个方向（`arnold->redshift` 14、`arnold->vray` 38、`redshift->arnold` 23、`redshift->vray` 18、`vray->arnold` 45、`vray->redshift` 14）的逐数据集通过/失败、`both_pass`/`failed_both`/`failed_any` 总数均与参考一致，`delta` 全为 0，所有指标相对参考的最大绝对差为 0。输出 JSON 包含：

- `schema`、`scope`（两个数据集样本数、阈值、P95 分位、含等号的逐通道 MaxAE 规则、不裁剪/不减去 bypass 标志）、`score_schema`。
- 总体 `links`、`both_pass`、`failed_both`、`failed_any`、`reference` 对应值及 `delta`（链接数、双通过、双失败、至少一项失败的差值）。
- `datasets`：每个数据集的行数、`pass`/`fail`、`reference` 与 `delta`。
- `directions`：每个方向的链接数、各数据集 `pass`/`fail`、`both_pass`/`failed_both`/`failed_any`、`reference` 总数及 `delta`。
- `max_metric_abs_delta`（六个浮点指标相对参考的最大绝对差）、`reference_match`、`csv_written`。

可选 CSV 每行对应一个链接-数据集，列依次为 `link_id, direction, dataset, source_renderer, source_id, target_renderer, target_id, sample_count, channel_count, max_abs_error, mae, rmse, p95_abs_channel_error, over_threshold_count, over_threshold_ratio, channel_over_threshold_count, channel_fraction_gt_threshold, pass, worst_sample_id, worst_channel` 以及六个浮点指标的 `delta_*`（复算值减参考值）。

CLI 默认强制校验 152 个唯一链接、104 个双通过、48 个至少一项失败；`replay()` 保留 `expected_fail` 参数名用于校验 `failed_any`，可传入期望值用于测试或复用。

### 独立 RenderMan 验证回放（`--renderman` / `cc_lab.renderman_validation`）

`python -B -m cc_lab.renderman_validation` 是独立标准库工具，无需 `.local/archive` 或 numpy 即可校验 `data/render/` 下的 RenderMan 真实 Maya 2027 扩展：校验七个数据集文件的 SHA-256/case 数/24 色块有限 cells/max_std、用例/色板哈希、实验许可/Maya 2027/日志标记元数据、alpha 能力元数据以及 `renderman_maya2027_mapping.json` 交叉渲染映射。它用 `cc_lab.score.compute_metrics` 与同一含等号 `MaxAE <= 0.05` 规则从 `{renderman,arnold,redshift,vray}_maya2027_mapping_cells.json` 的真实提取交叉 cells 重算全部 **42 条有向链接**，逐项比较存储实测评分的指标字段/worst 样本/pass 标记，并强制 **34 条 mapped 链接通过、8 条 rejected 链接失败**（每个方向 RenderMan↔Arnold 6 通过 + 2 被拒，RenderMan↔Redshift 4 + 1，RenderMan↔V-Ray 7 + 1）。任何缺失/篡改/非有限/预期不符数据均 fail closed 并返回非零。输出 schema 为 `cc_lab_renderman_validation_v1`，含 `datasets`（7 个已验证）、`mapping`（42/34/8、`all_measured_match=true`、各方向）、`alpha_capability`、`experiment_verified` 与 `scope`（仅真实渲染 cells，不用模型预测充当测量，历史 152 条基线不变）。

`python -B -m cc_lab.replay --archive .local/archive --renderman` 先执行不变的历史 152 条链接回放（104 双通过、48 至少一项失败、41 双失败、`reference_match=true`、`delta=0`），再把验证摘要作为顶层 `"renderman_validation"` 字段追加；历史字段与 CSV 写出不受影响。模型预测 cells 从不替代真实观测交叉渲染 cells。

### 独立 12 方向交叉研究回放（`cc_lab.cross_validation` / `cc_lab.cross_scoring`）

`python -B -m cc_lab.cross_validation` 是 `data/render/cc_cross_*` 的独立标准库校验/回放器（无需归档、Maya、numpy 或 `outputs/`）。它校验 15 个文件的哈希/字节 manifest、130/400/64/64 色板的 schema/计数与两两颜色无交集、冻结计划状态（`parameters_frozen_for_real_render_validation`）、仅训练色板引用/无评估色板泄漏、从源 attrs 直接基线重放、各渲染器 24-case 用例文件重新生成、紧凑 cell 计数/有限值/产物元数据、holdout bypass/重复/neutral 校准与 RenderMan half-float 对照、脱敏渲染条件（Maya 2027 校验、ACEScg/原始 float EXR、相机校准、许可元数据/回读、干净日志标记、记录为不参与评分的已恢复 Redshift 相机尝试），并用 `cc_lab.score.compute_metrics` 与同一含等号 `MaxAE <= 0.05` 规则重算全部 **216 条实测链接**（12 方向 × 3 场景 × 3 数据集 基线/拟合：MaxAE/MAE/RMSE/P95/超阈计数/比例、最坏样本/通道/参考/候选）。实测指标 basis 为 `real_maya2027_render_cells_separate_source_and_target_renders`；单独 72 条 `theory_training` 章节（`forward_model_prediction_on_training_palette_not_render_measurement`）只与冻结计划预测指标对照，绝不计入实测汇总。缺失、篡改、非有限、含本地路径或预测冒充的实测数据均 fail closed 并返回非零；`--json` 美化输出 `cc_lab_cross_validation_v1` 摘要。

`python -B -m cc_lab.cross_scoring --json` 是可复用标准库评分入口：读取入库紧凑 cells/冻结计划/色板，重算对照与每条实测链接/汇总，输出 `fit_comparison` 与按数据集聚合，并与校验器共享同一计算/校验辅助（`compute_controls`、`build_measured_links`、`build_scoring_document`、`verify_scoring_document`、`half_float_transfer`）。结果见 [CROSS_CONVERSION_zh.md](CROSS_CONVERSION_zh.md)，字段见 [DATA_zh.md](DATA_zh.md)。

## 限制与测试

测试不依赖归档存在：`tests/test_score.py` 使用跟踪的 24 patch 样例与合成边界数据；`tests/test_replay.py` 在临时目录构造含三种 renderer、两个数据集（24 与 400 样本）、三种清单状态及失败/非生产干扰条目的最小归档，覆盖正常复算、可选 CSV、混合通过/失败回归（区分 `failed_any` 与 `failed_both`）、路径前缀归一化与逃逸拒绝、缺失/篡改/SHA 不符/身份不符/非有限/缺样本/重复路径/重复 case/参考不符/行缺失/计数不符/归档内写 CSV 拒绝等 fail-closed 路径。`tests/test_renderman.py` 覆盖独立 RenderMan 验证回放/导出扩展，包括篡改 fail-closed（哈希、实测字段、alpha 能力）与导出 manifest 哈希。`tests/test_cross_conversion.py` 覆盖 12 方向研究的场景/基线/直接丢弃规则、400 色布局/提取、Redshift 横/竖版相机校准、完整入库回放、CLI 输出与 fail-closed 篡改情形（manifest 哈希/字节、重哈希 cells、重哈希基线计划、预测 basis 写入实测节、额外文件、许可元数据）。`replay` 范围限定归档内的两个历史数据集与参考 CSV 中 planned_ok 生产链接加上可选 RenderMan 与全方向交叉研究扩展；不渲染、不调用 Maya、不联网、不修改基线或归档；结果依赖归档清单状态/参考标签或入库交叉研究数据，若数据缺失、变动或被篡改应按错误处理而非静默忽略。
