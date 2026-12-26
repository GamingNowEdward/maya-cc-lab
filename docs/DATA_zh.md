# 证据数据集说明（data/）

[English](DATA.md) | [简体中文](DATA_zh.md)

本目录把只读历史归档（`.local/archive/`，基线 `ee28f4c`）中的权威证据整理为可读、完整、可复现的英文 CSV/JSON 数据集。`data/render/` 收录供 `cc_lab.render` / `cc_lab.models` 使用的渲染实验用例、色板元数据以及真实 RenderMan Maya 2027 验证数据集，详见 [RENDERING_zh.md](RENDERING_zh.md)；本数据集不写归档、不写基线产品代码、不调用 Maya/渲染/网络。

## 文件与规模

| 文件 | 规模 | 内容 |
|---|---:|---|
| `mapping.csv` | 48 行 | 48 个唯一有序模式对（6 方向：4+4+4+16+4+16），含 10 个 modebridge 受控补测单元；文本字段完整保留 |
| `compatibility.csv` | 790 行 | 336 个通用参数行（48×7：gain/offset/gamma/contrast/contrast_pivot/saturation/hue）+ 435 个源额外控制行 + 19 个目标特有行；完整文本或 `ref:D####` 共享定义引用 |
| `native.json` | 3 节点 / 122 属性 | `aiColorCorrect` 40 + `RedshiftColorCorrection` 24 + `VRayColorCorrection` 58；Maya 2024 原生属性只读清单 |
| `production.csv` | 152 行 | 全部 production `planned_ok` 链接，608 条 link×dataset 行均为 `eval_status=ok`；chart/validation 及 HDR/negative 的 MaxAE 与 `<=0.05` 含等号 yes/no、失败原因 |
| `caveats.json` | — | 证据口径、caveat code 图例（`A`–`H`）、`definition_refs` 说明与 484 条共享定义 `definitions` |
| `manifest.json` | — | 基线、导出说明、只读归档输入相对路径/SHA-256/字节数、输出文件哈希/字节数/计数（含共享定义数） |
| `render/renderman_maya2027_*.json` | 7 个数据集（3/14/7/17/3/4/3 case）+ 4 个交叉渲染映射 cell 文件 | 真实 RenderMan 28.0 / Maya 2027 验证 cells、色板/用例、实验 + alpha 能力 + 六方向映射元数据，以及真实 Arnold/Redshift/V-Ray/RenderMan 交叉渲染 cells（真实渲染，非历史归档证据） |
| `render/cc_cross_*.json` | 16 个文件（4.38 MB）：4 个色板（130/400/64/64 色块）、冻结计划（12 方向 × 3 场景）、4 个 24-case atlas、4 个紧凑 cells 文件、渲染条件、评分（216 实测 + 72 理论链接）与 manifest | 四种 CC 节点全部 12 个有向组合的独立 Maya 2027 真实渲染研究：固定训练/400 留出/负值/HDR 色板、严格直接基线与拟合转换、对照/相机/色彩/许可/日志检查、最坏样本与独立回放（真实渲染，非历史归档证据） |

数据文件合计约 10.12 MB（10,123,410 字节，不含测试/脚本/文档），全部 UTF-8、LF 换行；发布文件不含本地绝对路径、用户路径或仓库根/产物路径前缀。归档目录/文件名仅作为证据引用名称保留在文本中（如 `aimath`、`rescore/out/link_dataset_metrics.csv`）；权威输入的相对路径、字节数和 SHA-256 记录在 `manifest.json.inputs`。

## mapping.csv

列包含模式/开关/状态、`applicability_class`、通用参数接收/拒绝/disposition、公式与边界、原生模式语义、交互与模式冲突、推荐动作，以及结构化经验指标：

- 文本字段保留归档 `CC_MAPPING_MATRIX.csv` 对应列的完整内容（仅做空白归一化与路径前缀归一化），不再删除任何交互段落；每行 `pair_triple_interactions_order` 均保留完整的 roundtrip/detour witness 段。
- `primary_rescore_rows/scored/pass/fail/non_scored/unsupported_input/missing_source`：主 rescore 口径计数（38 个单元有记录；10 个 modebridge 单元为 0）。另有 `primary_rescore_worst_fail_*` / `worst_pass_*`（仅存在对应行时填写）。
- `modebridge_*`：10 个受控原生 `level`-only 标量 gain/level 补测单元，含 `level_only_pass/total`（3/20 或 14/20）、`worst_maxae`、`matched_readback_verified`、`extra_only_excluded`、`levels_tested`、`datasets_tested`、`by_level`、`scope_note`。`modebridge_supplement=yes` 恰好 10 行。
- `evidence_caveats`：逐行携带精确证据边界：
  - 主口径：111 个 accepted clean tags（campaign 71 + arnold 24 + closing 10 + quality_exact_fit 6）；3928 条 link×dataset 行 = 3751 scored（1499 pass / 2252 fail）+ 176 `unsupported_input` + 1 `missing_source_case`；`link_summary_rows=1114`。
  - 非评分行（`unsupported_input` / `missing_source_case`）永不计 pass/fail；`exact_match` 行仅 fit 参数诊断，不是生产验收。
  - 旧 pre-rescore 口径已标记为 superseded（107 tags / 4016 rows），仅审计保留，不作为主标签。
  - QC 门禁差异标记为 ambiguous：4 个 tag（`cm_h_transfer_rs_e5ebd8_c01`、`cm_h_production_rs_10768b_c01`、`cm_n_production_rs_300a00_c01`、`cm_pr_fix5_rs_reg_612281_c01`）主 rescore 接受，但旧严格 `std>0.001` 门禁隔离（`max_std` 0.001690423 / 0.004228485 / 0.002536771 / 0.001689598；`soft_rows_above_0p001` 1/2/2/1，均低于数据集门限）；两套标签均保留，失败 tag 从未批准。
  - 10 个 modebridge 行额外注明：受控原生 level-only 标量 gain 补测（levels 0.5,1,1.25,2,4 × 4 数据集；每单元 20 行；readback 已验证；仅 accepted QC tags；hue90/sat0p7 探针行被排除），**不是生产转换**，不改变配置阻塞状态，无 Arnold、不夹取、不外推到未测控制；部分 level 实测失败。

## compatibility.csv

按 `compat_id`（`C0001`–`C0790`）唯一；`row_kind` 三类的行数严格为 336 / 435 / 19。每对每个通用参数恰好一行（336 个唯一四元组）。所有行（通用参数、源额外控制、目标特有）均提供完整字段，不存在句尾/数字截断或人为 `...` 截断（仅归档公式自身的 `max(curve(...),0)` 等合法数学省略号保留）：

- 公式与条件：`source_formula`（完整 `source_decode_formula`）、`target_formula`（完整 `target_encode_formula`）、`formula_and_conditions`（完整 `mathematical_candidate_formula_and_conditions`）、`boundaries_short`（完整 `approximations_and_boundaries`）。`target_formula` 已逐行核对与归档一致：额外控制的括号语义（如 `Standard clamp vs Advanced preclamp`）与 TARGET_SIDE 说明均保留，不再经正则删括号/筛分句；路径清洗仅归一化归档目录前缀并保留通道记号 `R/G/B`。
- 守卫与拒绝原因：`current_config_status`、`issue_codes`（完整 `current_config_issue_codes`）、`guards_and_rejection_reasons`（完整 `rejection_reasons`）、`mathematical_candidate_status`。
- 范围与域：`source_native_name`、`source_native_type_and_domain`、`target_native_name`、`target_native_type_and_domain`、`valid_range_short`（完整 `valid_range`，含 SOURCE/TARGET/CFG_SRC/CFG_TGT/MEASURED_ENVELOPE/OUTSIDE_VERIFIED 等全部段落）。
- 证据与测量：`evidence_short`（完整 `evidence_level`）、`empirical_scoring_short`（完整 `empirical_cross_scoring`）、`measured_errors_short`（完整 `measured_errors`）、`recommended_action_short`（完整 `recommended_action`，保留 `Keep current config action:` 前缀）。通用参数行的经验计数来自主 rescore；额外控制行明确“conversion 只评通用参数，不评 extra control”，不伪造 pass/fail；10 个 modebridge 单元的 70 个通用参数行保留 `direct_mode_gain_supplement` 记录（其中 10 个 gain 行带 `level_only_pass=3/20` 或 `14/20`），`caveat_codes` 含 `F`。
- `caveat_codes`：分号分隔的短代码，映射到 `caveats.json.codes`：`A` 主口径、`B` 旧口径 superseded、`C` QC 歧义、`D` 非评分中性、`E` exact 诊断、`F` modebridge 仅 level-only 非生产、`G` extra 控制未建模/未评分、`H` target-only 能力非链接单元。

共享定义去重：为避免 790 行中的重复长文本形成样板，长度 ≥ 80 且重复次数 ≥ 4 的完整文本值只在 `caveats.json.definitions` 中按 `D0001`–`D0484` 存一份；`compatibility.csv` 对应单元格填写显式引用 `ref:D####`（当前共 7231 个引用单元格）。其余单元格为完整内联文本。`caveats.json.definition_refs` 记录前缀、格式、解析位置、规则与适用字段列表；引用解析后的文本与归档源字段完全一致（经空白/路径前缀归一化）。`manifest.json.outputs` 记录 `definitions` 计数。

## native.json

`schema=maya_cc_native_registry_v1`，`baseline_commit=ee28f4c`，记录 Maya 2024 三节点全部 122 个属性（含继承属性）。每个属性固定字段：

- `query_type` / `getattr_type`、`flags`（`is_inherited_base`、`is_swatch_control`、`readable`、`writable`、`connectable`、`keyable`、`hidden`、`used_as_color`、`used_as_filename`、`multi`、`storable`、`internal`）、`range`（`hard_min`/`hard_max`/`soft_min`/`soft_max`，无则为 `null`）、`enum`（`id_to_label`/`labels`/`contiguous_from_zero`/`raw_list`，无则 `null`）、`parent`/`children`。
- 默认值明确区分：`default_effective`（fresh 节点实测 getAttr 值）与 `default_declared`（`listDefault`）；`default_mismatch=true` 表示两者不一致。关键例子：Redshift `updatedMode` effective `true` vs declared `0.0`；VRay `outColor` effective `[0,0,0]` vs declared `[0.5,0.5,0.5]`；Arnold `contrastPivot` effective/declared `0.18000000715255737`。
- 角色与 config 引用：`role`、`config_references`（来自原生角色分类与配置引用）。节点级另有插件/版本、配置文件 basename、`mode_switch_groups` / `mode_switch_attributes`（Redshift：`xsiMode`、`updatedMode`；VRay：`lightness_mode`、`adv_exposure_mode`、`rgb_flags`→`adv_use_red/green/blue`；Arnold 无开关）、模式组合数、`config_contract`（declared renderer/input/output/target_modes）。
- 顶层包含 Maya/API 版本、插件版本、`common_parameters_config`、enum 解析说明与证据政策：仅为 Maya 属性元数据/readback，不是渲染或像素证据。

## production.csv

- 覆盖全部 152 个唯一 `link_id`（`source_group=production`、`link_variant=production`、`source_plan_status=planned_ok`），按唯一 ID 排序；含 `pair_id`、`direction`、源/目标 renderer/id/mode/attrs、`common_params`、`threshold=0.05`。
- 数值列为未舍入线性 ACEScg `mean_rgb` 的 `MaxAE`（保留源字符串精度）：`colorchecker_max_abs_error`、`validation_regular_max_abs_error`，并附 `hdr_*`、`negative_*`。
- yes/no 判定为 `MaxAE <= 0.05`（含等号）：`colorchecker_pass_0p05`、`validation_regular_pass_0p05`、`hdr_pass_0p05`、`negative_pass_0p05`、`both_cc_and_reg_pass_0p05`；`outcome` 为 `pass`/`fail`。
- 计数（与 `audit48/failures.csv` 逐值核对一致，误差 0）：CC 111 yes / 41 no；validation 104 / 48；HDR 93 / 59；negative 13 / 139；**CC+validation 同时通过 104，失败 48**。
- 仅失败行填写 `cause_code`、`cause_class`、`contract_class`、`cause`、`trigger_values`、`alt_control`、`alt_*_max_abs_error`、`proposed_option`；通过行这些字段为空。失败原因计数：`rs_legacy_hsl_level` 24、`negative_offset_clamp` 8、`negative_gain_clamp` 6、`contrast_negative_clamp` 6、`contrast_clamp_marginal_tolerance` 4。最后 4 条 REG MaxAE 为 `0.05000000074505806`，严格超出阈值（含等号规则仍计失败），CC 通过，属 float32 数值边界，不应与强语义失败混同。

## RenderMan Maya 2027 真实验证数据（`data/render/`）

- **配置对照/探针：** `cases_renderman.json` 是 `config/renderers/renderman.json` 的配置用例（`bypass` / `neutral` / `sat_0p7_level_2`）：`PxrColorCorrect` → `PxrConstant`，端口 `inputRGB -> resultRGB` 与 `emitColor -> outColor`。neutral 写入全部显式恒等属性；probe 设置 `hsv=[0,0.7,1.0]` 与 `exposure=1.0`。`renderman_maya2027_cells.json` 是真实 Maya 2027 / RenderMan 28.0 配置运行提取器的未修改输出：`schema=maya_cc_render_cells_v1`、`renderer=renderman`、`maya_version=2027`、`exr_shape=[480,256,3]`、3 case × 24 patch、`all_finite=true`、`max_std=4.146455169544776e-08`；每个 cell 保留均值/标准差/最小最大/有限性计数/crop/像素数。
- **属性语义与 mask：** `renderman_maya2027_validation_cases.json` 记录两个额外真实渲染的输入属性：`semantics`（14 case：probe、gamma、contrast/contrastPivot、rgbGain、HSV hue/saturation/value、input/output range、clamp output、mask、多阶段组合顺序）与 `masks`（7 case：mask mix/invert/zero、仅 inputMask、负 hue、gamma <= 0 边界）；`renderman_maya2027_semantics_cells.json`（14 case，`max_std=1.4274768754447956e-07`）与 `renderman_maya2027_masks_cells.json`（7 case，`max_std=3.207442990605053e-08`）是对应真实提取器输出，均 `all_finite=true`。
- **负值/混合符号/HDR 边界：** `renderman_maya2027_boundary_palette.json` 定义 24 个 ACEScg 色块，数值低至 `-1000`、高至 `60000`（纯负、混合符号、小于 1、HDR、`±1` exposure、gamma、contrast/pivot、输入/输出 range、clamp、mask 与组合阶段 case）；`cases_renderman_boundary.json`（17 case）与 `renderman_maya2027_boundary_cells.json`（17 × 24，`max_std=0.001657896174786716`）为真实输出。bypass 与原始色板差 `4.89e-5` 内，与 half-float `texture_transfer` 差 `1.44e-5` 绝对值（相对 `2.0e-9`）；由于原生 range/HSV/输出夹取在超范围输入上生效，neutral 与 bypass 最大差可达 `59999.000014`（有效着色器行为，不是纹理伪影）。在模型前应用 `texture_transfer` 后全部 17 case 最大误差 `7.74e-4` 绝对值（`60000` 量级 mask 输出相对 `1.2e-7`）。
- **极端 half-float 溢出/下溢：** `renderman_maya2027_extreme_palette.json` 覆盖 `±70000`、`±1e6`、`±1e10`、`±65000`、`±65504`、`1e-12` 与 `1e-6`；`cases_renderman_extreme.json`（3 case）与 `renderman_maya2027_extreme_cells.json`（`max_std=0.0024953408698603122`）为真实输出。bypass 显示 RfM 纹理路径把 `±70000`/`±1e6`/`±1e10` 饱和到 `±65504`，把 `65000` 舍入为 `64992`，把 `1e-12` 下溢为 `0`（`1e-6 -> 1.013279e-6`）；bypass 与 `texture_transfer` 最大差 `2.73e-4` 绝对值（相对 `4.2e-9`）。带 `texture_transfer` 的模型对全部 case 误差 `4.87e-7`；不做转换的源输入预测偏差达 `0.01997`。
- **限制探针（零 pivot 与溢出）：** `cases_renderman_limit_probe.json`（边界色板上的 4 case）与 `renderman_maya2027_limit_probe_cells.json`（`max_std=0.0017383594613251392`）记录真实 `contrast_zero_pivot` 输出（所有已测边界输入在该通道为 0；模型已修正为返回 0，匹配到 `2.38e-7`）与 `gamma_neg_zero_hdr` 输出（原生 `gamma=[-1,0,1]` 在 HDR 输入上给出有限饱和基色 `[1,0,0]`/`[0,1,0]`，EXR 无 NaN/Inf；溢出规则未建模，不纳入容差声明，`predict()` 抛 `ValueError` 而非 NaN）。两项行为记录在 `experiment.json` 的 `checks.model_limits`。
- **Alpha 能力：** `renderman_maya2027_alpha_palette.json` 是 24 色块 RGBA ACEScg 纹理，RGB 恒为 `[0.4,0.25,0.1]`，24 个文件 alpha 在 `0..1` 变化；`cases_renderman_alpha.json` / `renderman_maya2027_alpha_cells.json` 是真实 3 case 渲染 cells（`max_std=3.08e-08`；逐 case RGB 恒定在 `7e-9` 内）。`renderman_maya2027_alpha_capability.json` 记录真实独立节点探针与渲染证据：`PxrColorCorrect` 无 alpha/透明度/resultA/inputAlpha/outAlpha 端口（仅 RGB-only `float3` 端口和标量 `resultR/G/B`），文件 `outAlpha` 不能连到 `inputRGB`/`emitColor`，只能连到标量 `inputMask`/`PxrConstant.presence`，渲染输出在所有色块中心 alpha 为 `1.0`，198 个零 alpha 像素全部位于外圈 1 像素边框（1 采样覆盖）；能力保持 false，公开 `predict(alpha=...)` 抛错。
- **六方向转换映射：** `renderman_maya2027_mapping.json`（`schema=maya_cc_renderman_mapping_v1`、`score_basis=real_maya2027_extracted_cells`）记录 RenderMan 与 Arnold/Redshift/V-Ray 之间（6 方向）的 42 条有向链接、转换规则/被拒原因/不支持阻塞项。真实交叉用例位于 `cases_{renderman,arnold,redshift,vray}_mapping.json`；真实提取 cells 位于 `renderman_maya2027_mapping_cells.json`、`arnold_maya2027_mapping_cells.json`、`redshift_maya2027_mapping_cells.json`、`vray_maya2027_mapping_cells.json`（全部有限，`max_std` 6.4e-8–1.6e-7）。实测评分：**34 条 mapped 链接通过，8 条 rejected 链接失败**（无意外）：每个方向 RenderMan↔Arnold 6 通过 + 2 被拒（contrast/contrast_pivot），RenderMan↔Redshift 4 通过 + 1 被拒（contrast），RenderMan↔V-Ray 7 通过 + 1 被拒（saturation）；mapped MaxAE ≤ `7.37e-4`。阻塞与失败记录探索阶段 Arnold/Redshift 交叉 atlas 相机错位、被拒算法不匹配、Redshift 不可表示的 offset/exposure、范围外的 legacy/其他模式以及仅非负单参数范围。
- **实验元数据：** `renderman_maya2027_experiment.json` 记录全部七个数据集的非敏感来源/条件：Maya 2027 校验、RfM `28.0 @ 2437931`、RenderMan 28.0 RIS CPU 1 采样/pixel variance 0、ACEScg、`d_openexr` float zip RGBA、RfM/相机/Arnold/Redshift 相机校准说明、NCR `non-commercial` 许可字段/特性状态与已核实的本地合成非商业范围、数据集/用例/色板 SHA-256/字节数、纹理路径转换测量/示例、模型残差/限制、alpha 扫描与渲染日志标记检查（无水印/授权/许可 checkout/abort 标记；不含本地工具路径、时间戳或许可内容）。
- **实测结果与限制：** 配合 `texture_transfer` 后向前模型 MaxAE 为 `4.68e-8`（配置）、`5.12e-5`（语义）、`1.10e-7`（mask）、`7.74e-4`（边界，`60000` 量级相对 `1.2e-7`）、`4.87e-7`（极端）、`2.45e-8`（alpha）与 `2.38e-7`（已建模零 pivot）；`gamma_neg_zero_hdr` 为真实实测但未建模。RfM 把 `240x160` 源 EXR 转为 `256x256` half-float mipmap `.tex`；`-im` 写出精确 EXR 路径而不追加帧号/扩展名。RenderMan 仍不纳入历史 replay/evidence；独立扩展命令为 `python -B -m cc_lab.renderman_validation`、`python -B -m cc_lab.replay --archive .local/archive --renderman` 与 `python -B tools/export_evidence.py --archive .local/archive --out outputs/export --renderman`（保留历史 152 条链接结果并追加 RenderMan 验证/导出产物）。

## 全方向交叉渲染研究数据（`data/render/cc_cross_*.json`）

- **范围与证据等级：** 16 个文件（4,376,905 字节），来自一项独立的受控 Maya 2027 研究，覆盖 Arnold/Redshift-updated/V-Ray-Advanced-Gain/RenderMan 全部 12 个有向组合、每方向 3 个多参数源场景（常规链、显式顺序冲突、不兼容/困难参数补偿）与 3 个评估数据集。`measured` 链接只来自真实提取的渲染 cells；训练色板上的前向模型预测单独存于 `theory_training`，绝不进入实测计数。历史 152 条数据与 RenderMan 42 条文件保持未改动。
- **固定色板：** `cc_cross_training_palette.json`（130 色，13×10，取值 `[0,1.1]`，历史 `fit` 来源）、`cc_cross_holdout400_palette.json`（400 个唯一常规色，20×20，`[0,1]`，历史 `validation_regular`）、`cc_cross_negative_palette.json`（64，8×8，`[-0.75,1]`，历史 `negative`）、`cc_cross_hdr_palette.json`（64，8×8，`[0,8]`，历史 `hdr`）。schema 为 `synthetic_cc_palette_v1`；字段含 `cols`、`rows`、`patch_count`、`patch_px=20`、`center_fraction=0.4`、`color_space=ACEScg`、`colors`、`sample_ids`、`source_dataset`、`source_sha256`。色板两两颜色在精确相等与 9 位小数舍入后均无交集；冻结计划只引用训练色板。
- **冻结计划：** `cc_cross_frozen_plan.json`（`maya_cc_cross_conversion_plan_v1`）记录状态 `parameters_frozen_for_real_render_validation`、阈值 0.05 与判定规则、训练色板 SHA-256、`used_for_fitting_only=true`、每渲染器三个源 case 的完整原生 attrs/canonical 参数/参数个数，以及逐方向场景的源 attrs、基线目标 attrs 与映射/丢弃原因、拟合目标 attrs、搜索空间边界/中性值/固定模式、确定性优化器元数据、训练预测损失/指标（basis `forward_model_prediction_on_training_palette_not_render_measurement`）、状态与标记（如 `at_search_boundary`、`effectively_direct_baseline`、`collapsed_to_neutral`）。不含任何评估色板文件名/哈希。
- **Case atlas：** `cc_cross_cases_{arnold,redshift,vray,renderman}.json` 各含 24 个有序 case：`bypass`、`neutral`、3 个共享源 case（`src_<renderer>_<scenario>`）、3 个入向方向 × 3 场景对应的 18 个基线/拟合目标 case，以及 `bypass_repeat`。每项严格为 `{id, attrs}` 或 `{id, bypass:true}`；case 文件可由冻结计划重现。
- **紧凑实测 cells：** `cc_cross_render_cells_{arnold,redshift,vray,renderman}.json`（`maya_cc_cross_render_cells_v1`）含 `datasets.holdout400/negative/hdr`，每数据集有 palette/cases 路径与 SHA-256、`case_ids`、`patch_ids`、`patch_count`（400/64/64）、`all_finite`、`max_std`、逐 case `case_max_std`、紧凑 `cells`（case id → 按行主序的均值 RGB 三元组；每渲染器 24 case × 400/64/64 = 57,600/9,216/9,216 个 cell 均值，总计 50,688 个）以及 `render_artifact` 哈希/字节/分辨率/EXR 形状/日志标记。未舍入原始值，评估端不裁剪；全部有限；总体 `max_std=6.47e-5`。
- **脱敏条件：** `cc_cross_render_conditions.json`（`maya_cc_cross_render_conditions_v1`）记录 Maya 2027 目标/实际/已验证/API 20270300、隔离 profile 批处理策略、ACEScg 工作/文件色彩空间与原始 float EXR 标志、逐数据集色板/tile/atlas 元数据、逐渲染器插件版本与逐运行构建/渲染状态、渲染日志标记（全 false）、期望/实际原始分辨率、产物 SHA-256、引擎设置、相机校准（Arnold 水平 film fit / Redshift 横版保留宽度 / RenderMan 水平 fit 加孔径缩放 / V-Ray 通用 Fill）、许可回读/元数据（Arnold 与 Redshift `abortOnLicenseFail=true`；V-Ray 记录无原生守卫属性且日志干净；RenderMan 有效 NCR 非商业许可）、`non_finite_pixels=0`、记录被丢弃 Redshift 横版相机错位尝试且 `used_for_scoring=false` 的 `recovery`，以及 `remaining_render_gaps=[]`。不含本地绝对路径、许可内容或 `outputs/` 路径。
- **评分：** `cc_cross_scoring.json`（`maya_cc_cross_scoring_v1`）含 bases、`controls`（逐数据集/渲染器 bypass 对色板、bypass 重复、neutral 对 bypass、RenderMan bypass 对 half-float 转换）、`measured`（basis `real_maya2027_render_cells_separate_source_and_target_renders`，216 条链接，带完整 `cc_lab.score.compute_metrics` 字段 MaxAE/MAE/RMSE/P95/超阈计数/比例、最坏样本/通道/参考/候选、分析标签、结构上下文；按方向/数据集/场景/源/目标汇总及拟合对比）以及 `theory_training`（basis `forward_model_prediction_on_training_palette_not_render_measurement`，72 条链接，明确不是实测且不计入实测计数）。
- **Manifest：** `cc_cross_manifest.json`（`maya_cc_cross_manifest_v1`）列出其余全部 `cc_cross_*` 文件的 `path`（`data/render/<file>`）、`bytes` 与 SHA-256、计数（12 方向、3 场景、3 数据集、4 渲染器、每 atlas 24 case、216 实测链接、72 理论链接）并说明历史基线未改变；不包含 manifest 自身哈希。
- **回放/校验：** `python -B -m cc_lab.cross_validation`（标准库，无需归档/Maya/numpy）校验 manifest 哈希/大小、色板 schema/无交集、计划状态/直接基线重放、case 文件、紧凑 cells、对照、条件/许可/相机/日志标记、全部 216 条实测指标/汇总与理论分离；篡改/缺失/非有限/本地路径数据均 fail closed。`python -B -m cc_lab.cross_scoring --json` 从 cells 重算实测汇总。详细报告见 [CROSS_CONVERSION_zh.md](CROSS_CONVERSION_zh.md)。
- **实验结果摘要（真实渲染实测）：** 7/216 条链接通过（基线 4、拟合 3；双模式均通过 3 个方向×场景×数据集配对）；拟合在 71/108 对中降低 MaxAE，并把 holdout400 平均 MAE `0.2373→0.0761`、RMSE `0.2703→0.0937`、P95 最大值 `1.2639→0.4774`、超阈比例 `0.8883→0.6623` 降低，但新增通过 0 对、回退 1 对 HDR；negative 压力两模式均 0/36；HDR 基线 2/36、拟合 1/36。细节与最坏样本见 [CROSS_CONVERSION_zh.md](CROSS_CONVERSION_zh.md)。

## 溯源、复现与测试

- 权威只读输入（`manifest.json.inputs` 记录相对路径、字节数、SHA-256）：`CC_MAPPING_MATRIX.csv`、`CC_PARAMETER_COMPATIBILITY.csv`、`CC_NATIVE_ATTRIBUTES.json`、`rescore/out/link_dataset_metrics.csv`、`audit48/failures.csv`。`manifest.json.outputs` 记录 `mapping.csv`、`compatibility.csv`、`native.json`、`production.csv`、`caveats.json` 的哈希、字节数和计数，并记录 `export_notes`（完整字段、路径归一化、共享定义引用规则）。
- 导出命令（默认只读 `.local/archive`，默认输出 `outputs/export`，不写归档/基线）：
  ```powershell
  python -B tools/export_evidence.py
  python -B tools/export_evidence.py --archive <archive-dir> --out <output-dir>
  python -B tools/export_evidence.py --archive .local/archive --out outputs/export --renderman
  python -B -m cc_lab.renderman_validation
  python -B -m cc_lab.replay --archive .local/archive --renderman
  python -B -m cc_lab.cross_validation
  python -B -m cc_lab.cross_scoring --json
  ```
  脚本为 Python 3.10+ 标准库，输出确定性 LF/UTF-8；若 `--out` 位于归档目录内会拒绝写入；导出时内置断言校验 48/790(336+435+19)/122/152(104 pass + 48 fail) 等计数、失败集一致性与非空完整字段，并生成共享定义 `definitions`。完整字段导出使用源字段映射与空白/路径前缀归一化，不在导出流程中做句子/数字截断或删括号筛选。带 `--renderman` 时，同一 5 个历史文件和 manifest 与 `data/` 逐字节一致，校验/重算全部 7 个 RenderMan 数据集与全部 42 条交叉链接（34 mapped 通过 / 8 rejected 失败）后追加两个独立文件（`renderman_validation.json`、`renderman_validation_manifest.json`）；replay `--renderman` 追加独立的 `renderman_validation` 字段，历史 152 条链接字段（`links=152`、`both_pass=104`、`failed_any=48`、`reference_match=true`）保持不变。
- 重新导出到临时位置并与 `data/` 比较：运行 `--out <temp-dir>` 后比较 `mapping.csv`、`compatibility.csv`、`native.json`、`production.csv`、`caveats.json`、`manifest.json` 的 SHA-256/字节；已验证与 `data/` 中对应文件逐字节相同（`manifest.json` 的输出哈希也与 `data/` 文件一致），含传入 `--renderman` 时。
- 测试（无需归档）：`python -B -m unittest discover -s tests -p "test_evidence.py"`（或 `python -B -m unittest tests.test_evidence`）；共 8 个 unittest 测试，验证映射 48 行/10 modebridge/完整交互 witness、兼容表 790 行与 336+435+19、完整字段非空且无尾部 `...`/非公式省略号截断、`ref:D####` 全部可解析且无未使用定义、target/source 公式保留括号与 `R/G/B` 记号、caveat code 合法、原生 122 属性与关键默认值/开关/范围、production 104/152 通过/48 失败及原因计数、manifest 哈希/计数与禁止路径模式。RenderMan 真实数据完整性（7 数据集、哈希、有限 cells、模型/纹理检查、alpha 能力、42 转换链接与真实实测评分）、相机校准、回放/证据扩展与篡改 fail-closed 由 `tests/test_renderman.py`、`tests/test_models.py` 及其余 `tests/` 覆盖。全方向研究校验器、回放、对照/相机/条件检查、400 色布局/提取与篡改 fail-closed 由 `tests/test_cross_conversion.py` 覆盖。

## 已知限制

- 本数据集是归档证据的**确定性精选导出**：文本字段保留完整内容，但会做空白归一化、归档路径前缀归一化（移除仓库根/归档根前缀，保留相对证据名称）以及重复长文本的显式定义引用去重；逐字原文仍在只读归档中，未重新渲染、未启动 Maya、未做客户资产验证。
- 归档文本中标记为未穷尽验证、约略或疑点的表述（例如 `formula symbolic`、`not exhaustively verified`、`?` 等）按原文保留，不应视为生产转换承诺；目标特有/阻塞/未建模语义在对应列和 `caveats.json` 中保留。
- `primary_scope` 中 4 个 QC 差异 tag 的歧义同时保留，不静默提升或隐藏；旧 pre-rescore 数字仅作审计背景，不可作主口径。
- `data/render/` 不在历史归档证据数据集范围内，其历史五文件导出逐字节不变。其 RenderMan 验证/交叉渲染文件是本地 Maya 2027/RenderMan/Arnold/Redshift/V-Ray 在合成色板上的真实实验（本地许可下，RenderMan 为 NCR 非商业许可），不是历史归档回放数据；它们不改变三节点历史 native/mapping/compatibility 数据集或 152 条 production 表。RenderMan alpha 无通道能力，`gamma<=0` HDR 溢出为实测原生行为但未建模，交叉渲染映射仅验证于非负 24 色板与单参数 case，legacy Redshift 与其它 V-Ray 模式不在范围内。新增的 `cc_cross_*` 全方向研究文件是独立的 Maya 2027 真实渲染，使用固定 130 色训练/独立 400 色留出/64 色负值/64 色 HDR 色板；拟合参数只在训练色板前向模型预测上求解并在真实渲染前冻结，实测链接只使用真实 cells（与 72 条理论训练链接分离），压力集绝对误差反映原生夹取/门控/HSV 上界限制，而非通用转换精度。
