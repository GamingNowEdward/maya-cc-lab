# 证据数据集说明（data/）

[English](DATA.md) | [简体中文](DATA_zh.md)

本目录把只读历史归档（`.local/archive/`，基线 `ee28f4c`）中的权威证据整理为可读、完整、可复现的英文 CSV/JSON 数据集。`data/render/` 收录供 `cc_lab.render` 使用的渲染实验用例与色板元数据，详见 [RENDERING_zh.md](RENDERING_zh.md)；本数据集不写归档、不写基线产品代码、不调用 Maya/渲染/网络。

## 文件与规模

| 文件 | 规模 | 内容 |
|---|---:|---|
| `mapping.csv` | 48 行 | 48 个唯一有序模式对（6 方向：4+4+4+16+4+16），含 10 个 modebridge 受控补测单元；文本字段完整保留 |
| `compatibility.csv` | 790 行 | 336 个通用参数行（48×7：gain/offset/gamma/contrast/contrast_pivot/saturation/hue）+ 435 个源额外控制行 + 19 个目标特有行；完整文本或 `ref:D####` 共享定义引用 |
| `native.json` | 3 节点 / 122 属性 | `aiColorCorrect` 40 + `RedshiftColorCorrection` 24 + `VRayColorCorrection` 58；Maya 2024 原生属性只读清单 |
| `production.csv` | 152 行 | 全部 production `planned_ok` 链接，608 条 link×dataset 行均为 `eval_status=ok`；chart/validation 及 HDR/negative 的 MaxAE 与 `<=0.05` 含等号 yes/no、失败原因 |
| `caveats.json` | — | 证据口径、caveat code 图例（`A`–`H`）、`definition_refs` 说明与 484 条共享定义 `definitions` |
| `manifest.json` | — | 基线、导出说明、只读归档输入相对路径/SHA-256/字节数、输出文件哈希/字节数/计数（含共享定义数） |

数据文件合计约 1.95 MB（1,948,239 字节，不含测试/脚本/文档），全部 UTF-8、英文内容、LF 换行；发布文件不含本地绝对路径、用户路径或仓库根/产物路径前缀。归档目录/文件名仅作为证据引用名称保留在文本中（如 `aimath`、`rescore/out/link_dataset_metrics.csv`）；权威输入的相对路径、字节数和 SHA-256 记录在 `manifest.json.inputs`。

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

## 溯源、复现与测试

- 权威只读输入（`manifest.json.inputs` 记录相对路径、字节数、SHA-256）：`CC_MAPPING_MATRIX.csv`、`CC_PARAMETER_COMPATIBILITY.csv`、`CC_NATIVE_ATTRIBUTES.json`、`rescore/out/link_dataset_metrics.csv`、`audit48/failures.csv`。`manifest.json.outputs` 记录 `mapping.csv`、`compatibility.csv`、`native.json`、`production.csv`、`caveats.json` 的哈希、字节数和计数，并记录 `export_notes`（完整字段、路径归一化、共享定义引用规则）。
- 导出命令（默认只读 `.local/archive`，默认输出 `outputs/export`，不写归档/基线）：
  ```powershell
  python -B tools/export_evidence.py
  python -B tools/export_evidence.py --archive <archive-dir> --out <output-dir>
  ```
  脚本为 Python 3.10+ 标准库，输出确定性 LF/UTF-8；若 `--out` 位于归档目录内会拒绝写入；导出时内置断言校验 48/790(336+435+19)/122/152(104 pass + 48 fail) 等计数、失败集一致性与非空完整字段，并生成共享定义 `definitions`。完整字段导出使用源字段映射与空白/路径前缀归一化，不在导出流程中做句子/数字截断或删括号筛选。
- 重新导出到临时位置并与 `data/` 比较：运行 `--out <temp-dir>` 后比较 `mapping.csv`、`compatibility.csv`、`native.json`、`production.csv`、`caveats.json`、`manifest.json` 的 SHA-256/字节；已验证与 `data/` 中对应文件逐字节相同（`manifest.json` 的输出哈希也与 `data/` 文件一致）。
- 测试（无需归档）：`python -B -m unittest discover -s tests -p "test_evidence.py"`（或 `python -B -m unittest tests.test_evidence`）；共 8 个 unittest 测试，验证映射 48 行/10 modebridge/完整交互 witness、兼容表 790 行与 336+435+19、完整字段非空且无尾部 `...`/非公式省略号截断、`ref:D####` 全部可解析且无未使用定义、target/source 公式保留括号与 `R/G/B` 记号、caveat code 合法、原生 122 属性与关键默认值/开关/范围、production 104/152 通过/48 失败及原因计数、manifest 哈希/计数与禁止路径模式。

## 已知限制

- 本数据集是归档证据的**确定性精选导出**：文本字段保留完整内容，但会做空白归一化、归档路径前缀归一化（移除仓库根/归档根前缀，保留相对证据名称）以及重复长文本的显式定义引用去重；逐字原文仍在只读归档中，未重新渲染、未启动 Maya、未做客户资产验证。
- 归档文本中标记为未穷尽验证、约略或疑点的表述（例如 `formula symbolic`、`not exhaustively verified`、`?` 等）按原文保留，不应视为生产转换承诺；目标特有/阻塞/未建模语义在对应列和 `caveats.json` 中保留。
- `primary_scope` 中 4 个 QC 差异 tag 的歧义同时保留，不静默提升或隐藏；旧 pre-rescore 数字仅作审计背景，不可作主口径。
- `data/render/` 不在本证据数据集范围内，证据导出流程不会修改它。
