# 全方向颜色校正转换研究（Maya 2027）

[English](CROSS_CONVERSION.md) | [简体中文](CROSS_CONVERSION_zh.md)

本文记录四种 Maya 颜色校正节点全部 12 个有向组合的受控多参数转换研究：Arnold `aiColorCorrect`、Redshift `RedshiftColorCorrection`（`updatedMode=true`、`xsiMode=false`）、V-Ray `VRayColorCorrection`（拟合目标固定使用 Advanced Gain 模式）与 RenderMan `PxrColorCorrect`。本研究是独立扩展，与历史 152 条归档链接审计及 RenderMan 42 条六方向基线并列；本研究不修改、也不重新分类这两个基线。

## 1. 问题、数据隔离与验收口径

- **问题：** 对每个有向 source→target 渲染器组合，在三个多参数场景上比较严格语义的**直接基线**与有界**拟合转换**：常规多阶段链、显式阶段顺序冲突链（contrast + HSV + gain/exposure）以及不兼容/困难参数近似补偿场景。记录哪些参数不可表示、拟合在哪些情况下退化或触及边界，并分析在独立常规留出色板及负值/HDR 压力色板上失败的原因。
- **实测验收口径：** 未舍入的场景线性 ACEScg 色块均值 RGB（`mean_rgb`）逐色块、逐通道绝对误差，**`MaxAE <= 0.05` 含等号即通过**，`0.05` 以上才严格大于。评估端不做裁剪，不做 bypass 相减。全部评估链接都由真实渲染 cells 评分；模型预测绝不进入实测通过计数或实测均值。
- **`data/render/` 下四个固定色板**（普通 ACEScg 线性 RGB、20 px 色块、`center_fraction=0.4`）：
  - `cc_cross_training_palette.json`：130 个色块（13×10，127 个不同颜色，取值 `[0, 1.1]`），导出自历史 `fit` 色卡。**仅**用于基于前向模型的参数拟合。
  - `cc_cross_holdout400_palette.json`：400 个独立常规颜色（20×20，取值 `[0, 1]`），导出自历史 `validation_regular`。独立 400 色留出集；拟合步骤从不读取。
  - `cc_cross_negative_palette.json`：64 个负值/低饱和压力颜色（8×8，取值 `[-0.75, 1.0]`）。
  - `cc_cross_hdr_palette.json`：64 个高动态范围压力颜色（8×8，取值 `[0, 8]`）。
- **泄漏防护：** 所有色板两两之间在浮点精确相等和 RGB 舍入到 9 位小数后均无交集；冻结计划只引用训练色板，并在 `cc_cross_frozen_plan.json` 记录其 SHA-256；留出/负值/HDR 色板文件名与哈希不出现在冻结计划中。参数拟合在任何评估渲染前完成；冻结计划与各渲染器 case 文件在真实 Maya 渲染前复制入 `data/`，此后未再修改参数。
- **证据等级：** `cc_cross_scoring.json` 在独立章节中以显式 basis 分别保存 `measured`（真实 Maya 2027 渲染 cells，216 条链接）与 `theory_training`（仅训练色板上的前向模型预测，72 条链接）。`cc_lab.cross_validation` 独立回放全部实测链接并断言两者分离。

## 2. 实验设计

### 2.1 源场景

每个源渲染器有三个固定原生参数场景，复用于它的三个出向目标；这样每个渲染器每个色板的渲染矩阵保持紧凑（每张 atlas 24 个 case），同时每个方向仍覆盖三个不同的多参数组合。全部场景至少含 4 个非中性参数；`order_conflict` 场景始终包含非中性 contrast 曲线、饱和度阶段（HSV 或 midpoint）以及 gain 或 exposure。

| 源渲染器 | 场景 | 非中性原生参数 | 非中性数量 | 作用 / 顺序 / 困难点 |
|---|---|---|---:|---|
| Arnold | `multistage_chain` | `gamma=1.8`, `saturation=0.65`, `hueShift=0.08`, `multiply=[1.3,1.3,1.3]`, `add=[0.04,0.04,0.04]` | 5 | 常规多阶段链 |
| Arnold | `order_conflict` | `contrast=1.35`, `contrastPivot=0.35`, `saturation=0.7`, `hueShift=0.12`, `multiply=[1.25,1.25,1.25]`, `add=[0.03,0.03,0.03]` | 5 | HSV 在线性 contrast 前、gain 在 contrast 后；顺序冲突 |
| Arnold | `approximate_compensation` | `gamma=1.4`, `contrast=1.5`, `contrastPivot=0.32`, `saturation=0.58`, `hueShift=0.14`, `multiply=[1.35,1.35,1.35]`, `exposure=0.5`, `add=[0.06,0.06,0.06]` | 7 | 线性 contrast + gain + exposure + offset 对目标产生困难 |
| Redshift | `multistage_chain` | `gamma=1.8`, `saturation=0.65`, `hue=28.8`, `level=1.3` | 4 | 常规多阶段链（`updated`） |
| Redshift | `order_conflict` | `gamma=1.5`, `contrast=0.78`, `saturation=0.68`, `hue=20`, `level=1.35` | 5 | S 曲线 contrast 在 HSV 前、level 在 HSV 后；顺序冲突 |
| Redshift | `approximate_compensation` | `gamma=1.35`, `contrast=0.88`, `saturation=1.35`, `hue=330`, `level=1.45` | 5 | 强 S 曲线、saturation >1 与环绕 hue 对目标产生困难 |
| V-Ray | `multistage_chain` | `saturation=-0.30`, `hue_shift=28.8`, `adv_brightness=1.30`（Gain）, `adv_offset=0.04` | 4 | Advanced Gain 模式；midpoint saturation 与 HSV 目标不兼容 |
| V-Ray | `order_conflict` | `adv_exposure_mode=1`, `adv_brightness=0.50`（F-Stop）, `adv_contrast=0.80`, `adv_base=0.50`, `saturation=-0.35`, `hue_shift=30`, `adv_offset=0.03` | 5 | HSV→gain→power curve；与曝光组合形成顺序冲突 |
| V-Ray | `approximate_compensation` | `adv_exposure_mode=1`, `adv_brightness=0.60`（F-Stop）, `adv_contrast=0.75`, `adv_base=0.45`, `saturation=-0.42`, `hue_shift=20`, `adv_offset=0.05` | 5 | F-Stop 曝光、midpoint saturation、非单位曲线 base、offset |
| RenderMan | `multistage_chain` | `gamma=1.8`, `rgbGain=1.3`, `hsv=[0.08,0.65,1.0]`, `exposure=0.5`, `outputMin=0.04`, `outputMax=1.04` | 6 | gain 在 HSV 前 / output-range offset 链 |
| RenderMan | `order_conflict` | `gamma=1.5`, `contrast=0.20`, `contrastPivot=0.35`, `rgbGain=1.25`, `hsv=[0.12,0.68,1.0]`, `exposure=0.25`, `outputMin=0.03`, `outputMax=1.03` | 7 | power contrast 在 gain 前、gain 在 HSV 前；顺序冲突 |
| RenderMan | `approximate_compensation` | `gamma=1.6`, `contrast=-0.35`, `contrastPivot=0.45`, `rgbGain=1.4`, `hsv=[0.07,0.55,1.0]`, `exposure=0.6`, `outputMin=0.07`, `outputMax=1.07` | 7 | 亚单位 power contrast、gain、exposure、offset 与 HSV 夹取交互 |

### 2.2 直接基线

直接基线是严格语义直译，逐参数转换，不做多参数补偿。它只写入与原生语义一致的操作；无法表示或算法不一致的项保持目标中性并记录机器可读原因：

| 操作 | 精确直接映射 | 丢弃及原因 |
|---|---|---|
| gain | Arnold `multiply=[g]*3`；Redshift `level=g`；V-Ray Gain `adv_brightness=g`；RenderMan `rgbGain=[g]*3` | 基线不把 exposure 折叠进 Redshift `level`（`unrepresentable_exposure_redshift`） |
| exposure | Arnold `exposure=e`；RenderMan `exposure=e`；V-Ray 单独使用时 F-Stop `adv_exposure_mode=1, adv_brightness=e` | Redshift 无曝光属性（`unrepresentable_exposure_redshift`）；V-Ray 同时有 gain 与 exposure 时保留 gain、丢弃 exposure（`single_exposure_slot_conflict`） |
| offset | Arnold `add=[o]*3`；V-Ray `adv_offset=o`；RenderMan `outputMin=[o]*3, outputMax=[1+o]*3` | Redshift 无加性 offset（`unrepresentable_offset_redshift`） |
| gamma | Arnold `gamma`；Redshift `gamma`；RenderMan `gamma=[g]*3`；V-Ray `adv_contrast=g, adv_base=1` | V-Ray 的 power-curve 槽已被源 contrast/gamma 占用（`curve_slot_conflict`） |
| saturation | Arnold `saturation`；Redshift `saturation`；RenderMan `hsv[1]`（仅 HSV `V=max` 家族） | V-Ray midpoint 枢轴 saturation 对 HSV `V=max`（`algorithm_mismatch_saturation_pivot`） |
| hue | Arnold `hueShift=turns`；Redshift `hue=degrees mod 360`；V-Ray `hue_shift` 归一到 `[-180,180]`；RenderMan `hsv[0]=turns mod 1` | 非中性 hue 不丢弃 |
| contrast + pivot | RenderMan power contrast ↔ V-Ray `adv_contrast`/`adv_base` 在正 pivot 上解析转换；`contrastPivot` 属该参数对，不计独立参数 | Arnold 线性 contrast、Redshift 有理 S 曲线及跨族 power contrast（`algorithm_mismatch_contrast_curve`）；V-Ray 单 curve 槽冲突；非正 pivot 不支持 |

36 个方向×场景组合中，32 个至少有 1 个被丢弃的直接基线参数；被丢弃参数记录总数为：contrast 曲线算法不匹配 20、saturation 枢轴不匹配 18、Redshift offset 9、Redshift exposure 6、V-Ray 单曝光槽冲突 4、V-Ray 单 curve 槽冲突 2。

### 2.3 拟合转换与冻结

拟合参数只在 130 色训练色板的前向模型预测上优化（沿用 [MODELS_zh.md](MODELS_zh.md) 所记录的模型，包含 RenderMan `texture_transfer`），绝不使用留出或压力色板的真实渲染 cells。每个方向/场景独立拟合，目标使用有界原生默认参数及以下搜索空间；模式开关固定为本研究目标模式：

| 目标 | 搜索维度（边界） | 固定模式/守卫 |
|---|---|---|
| Arnold | `gamma` [0.25,4]、`saturation` [0,2]、`hueShift` [-0.5,0.5]、`contrast` [0,3]、`contrastPivot` [0.05,0.95]、`multiply` 标量 [0.05,8]、`add` 标量 [-0.5,0.5] | `invert=false`、`exposure=0`、`mask=1`；标量展开为均匀 RGB 向量 |
| Redshift | `gamma` [0.25,4]、`contrast` [0.05,0.98]、`saturation` [0,2]、`hue_turns` [-0.5,0.5]（原生角度 mod 360）、`level` [0.05,8] | `updatedMode=true`、`xsiMode=false` |
| V-Ray | `saturation` [-0.95,0.95]、`hue_shift` [-180,180]、`adv_brightness` [0.05,8]、`adv_contrast` [0.25,4]、`adv_base` [0.05,2]、`adv_offset` [-0.5,0.5] | `lightness_mode=1`、`adv_exposure_mode=0`（Advanced Gain） |
| RenderMan | `gamma` [0.25,4]、`contrast` [-0.6,0.45]、`contrastPivot` [0.05,1]、`rgbGain` [0.05,8]、`hsv_hue` [-0.5,0.5]、`hsv_saturation` [0,2]、`hsv_value` [0.1,1]、`exposure` [-4,4]、`outputMin` [-0.5,0.5]、`outputMax` [0.05,8] | `inputMask=1`、`invertMask=false`、`mixMask=1`、中性输入范围、`clampOutput=false` |

优化器为确定性实现（每个方向/场景由 SHA-256 派生种子）：差分进化（`DE/rand/1/bin`，种群 `max(16, min(36, 4*dim))`，48 代，交叉率 0.85）后接 12 轮有界坐标模式搜索与微小中性距离正则。目标函数为训练预测上的 `MaxAE + 0.5*RMSE + 0.25*MAE + 1e-4*mean(normalized distance from neutral squared)`。每个 case 的拟合状态与标记记录在 `cc_cross_frozen_plan.json`：

- 预测优于直接基线：**35/36** 个 case；`already_within_threshold_predicted_no_material_improvement`：**1/36**（`redshift_to_arnold`/`multistage_chain`；拟合属性实际仍接近直接基线，仅对 Q16 残余作微小调整）。
- `collapsed_to_neutral`：**0**；`effectively_direct_baseline`：**1**；`at_search_boundary`：**9** 个 case（触及边界的参数次数：`hsv_value` 5 次，`adv_offset` 2 次，`contrast`、`contrastPivot`、`rgbGain`、`exposure`、`add`、`adv_contrast`、`adv_base` 各 1 次）；训练预测 MaxAE 高于 0.05：**34/36**；训练预测在 0.05 内：**2/36**（`arnold_to_redshift`/`multistage_chain`、`redshift_to_arnold`/`multistage_chain`）。
- 训练预测只存于 `cc_cross_scoring.json` 的 `theory_training` 与冻结计划的 `fit.predicted_training_metrics`；它们不是实测。

### 2.4 真实渲染矩阵与复用

每个渲染器 × 3 个评估色板（共 12 个 renderer×dataset 运行）只构建并渲染一张 24-case atlas：`bypass`、`neutral`、3 个共享源 case、3 个入向方向 × 3 场景对应的 18 个基线/拟合目标 case，以及 `bypass_repeat`。因此每个 renderer/dataset 只需一次构建与一次渲染；400 色留出集 atlas 为 2400×1600，64 色压力集为 960×640（6×4 个 400×400 或 160×160 tile）。每条链接的源 cells 与目标 cells 分别来自源渲染器和目标渲染器各自真实渲染，对比同一色块网格。

## 3. Maya 2027 真实渲染验证与对照

- **环境：** 全部 12 次构建/渲染均使用 Maya 2027（`actual=target=2027`、`maya_version_verified=true`、API 20270300）、隔离 profile、独立 `mayapy` 场景构建及 `Render.exe` 批处理；合成 ACEScg 场景设置 `cmEnabled=true`、`renderingSpaceName=ACEScg`、`file.colorSpace=ACEScg`、`ignoreColorSpaceFileRules=true`，输出原始 32-bit float EXR，不做显示变换。全部渲染日志的水印/授权失败/许可检出/abort 标记均为空；全部提取像素/cells 有限（`non_finite_pixels=0`、`max_std=6.47e-5`）。
- **许可元数据：** Arnold 与 Redshift 构建报告回读 `abortOnLicenseFail=true`，未启用任何跳过许可检查的属性；V-Ray 所检查的 `vraySettings` 未暴露 `abortOnLicenseFail` 属性（如实记录 `native_guard_attribute_present=false`，未禁用许可检查），真实 `Render.exe` 批处理完成且日志无标记；RenderMan for Maya 28.0 报告有效的非商业节点锁定 NCR 许可（`license_valid=true`、`is_ncr_license=true`、`is_floating=false`、`can_connect=true`），仅用于本地合成非商业研究且日志无标记。未把许可文件内容读入数据。
- **相机校准与恢复：** Arnold 水平 film fit、RenderMan 水平 fit 加 film-aperture 缩放、V-Ray 通用 Fill 相机都得到正确的 bypass cells。Redshift 原先面向竖版 atlas 的校准（`orthographicWidth *= height/width`）在首次运行中导致 3:2 横版 atlas 错位（`holdout400` bypass 对色板最大误差 1.1509、repeat 1.9410、max std 1.1061；`negative` 1.6981/1.3848；`hdr` 9.4822/10.3956、max std 17.2706）。适配器已改为方向感知（横版/方版保留逻辑宽度；竖版保留 `width_as_height`），全部 12 个 renderer×dataset 对重新以全新场景构建与渲染，被丢弃首次尝试记录在 `cc_cross_render_conditions.json` 且 `used_for_scoring=false`。最终全部色板的 bypass 对照通过。
- **Bypass/neutral/重复性对照（所有色块最大绝对误差）：**

| 数据集 | 渲染器 | bypass 对色板 | bypass 重复 | neutral 对 bypass | RenderMan bypass 对 half-float 转换 |
|---|---|---:|---:|---:|---:|
| holdout400 | Arnold | 1.40e-7 | 1.04e-7 | 1.08e-7 | — |
| holdout400 | Redshift | 2.73e-4 | 1.12e-8 | 1.77e-8 | — |
| holdout400 | V-Ray | 4.19e-8 | 2.70e-8 | 4.62e-7 | — |
| holdout400 | RenderMan | 2.44e-4 | 4.43e-7 | 4.26e-6 | 3.57e-5 |
| negative | Arnold | 1.44e-7 | 4.28e-8 | 5.96e-8 | — |
| negative | Redshift | 0.7500 | 7.45e-9 | 0.7500 | — |
| negative | V-Ray | 3.75e-8 | 2.14e-8 | 0.7500 | — |
| negative | RenderMan | 2.41e-4 | 1.12e-8 | 0.7500 | 9.31e-9 |
| hdr | Arnold | 4.77e-7 | 9.69e-8 | 5.96e-8 | — |
| hdr | Redshift | 8.62e-4 | 1.49e-8 | 1.49e-8 | — |
| hdr | V-Ray | 1.21e-7 | 6.71e-8 | 2.31e-6 | — |
| hdr | RenderMan | 8.39e-4 | 2.61e-8 | 7.0000 | 7.98e-9 |

  压力色板差异是原生着色行为，不是错位：负输入被 Redshift/V-Ray/RenderMan CC 路径以不同方式夹取/门控（`0.75` 差异），RenderMan neutral 将 HDR `V` 夹到 1（输入 8 处差 `7.0`），RenderMan bypass 与实测 half-float 纹理转换（`±65504` 饱和、binary16 舍入/下溢）相对误差在 `3e-8` 内。Redshift holdout bypass 误差 `2.73e-4` 与其 binary16 传输及固定通道偏置一致；RenderMan holdout bypass 对原始色板 `2.44e-4` 是 half-float 舍入，对 `texture_transfer` `3.57e-5` 是空间/滤波残余。

## 4. 实测结果

以下表格全部来自真实 Maya 2027 实测 cells（216 条实测链接 = 12 个方向 × 3 个场景 × 3 个数据集 × 基线/拟合）。通过口径为含等号 `MaxAE <= 0.05`；MAE/RMSE 是聚合链接全部通道误差的均值；P95 为各链接线性插值展平通道 P95 的最大值；超阈比例为含任一通道 >0.05 的色块比例均值。完整逐链接指标对象与最坏样本见 [cc_cross_scoring.json](../data/render/cc_cross_scoring.json)。

### 4.1 数据集汇总

| 数据集 | 模式 | 通过 | MaxAE 最大值 | MAE 均值 | RMSE 均值 | P95 最大值 | 超阈比例均值 |
|---|---|---:|---:|---:|---:|---:|---:|
| holdout400 | baseline | 2/36 | 1.3578 | 0.2373 | 0.2703 | 1.2639 | 0.8883 |
| holdout400 | fit | 2/36 | 0.5595 | 0.0761 | 0.0937 | 0.4774 | 0.6623 |
| negative | baseline | 0/36 | 1.6840 | 0.3270 | 0.4148 | 1.3660 | 0.9900 |
| negative | fit | 0/36 | 2.3412 | 0.3232 | 0.4285 | 1.9596 | 0.9905 |
| hdr | baseline | 2/36 | 34.8373 | 1.1550 | 1.9296 | 19.6026 | 0.9253 |
| hdr | fit | 1/36 | 48.4422 | 0.8530 | 1.6554 | 26.5688 | 0.8481 |

- 108 个方向×场景×数据集配对中，拟合 MaxAE 低于直接基线的有 **71** 对，相等或更高 37 对；拟合通过而基线失败 **0** 对；拟合失败而基线通过 **1** 对（`arnold_to_redshift`/`multistage_chain`/`hdr`：基线 MaxAE `0.0474` 通过，拟合 `0.156` 失败；训练预测拟合 MaxAE `0.040` 对基线 `0.0406`）；两者都通过 **3** 对；两者都失败 **104** 对。
- 在独立 holdout400 上，拟合把平均 MAE 从 `0.2373` 降到 `0.0761`（-67.9%）、RMSE 从 `0.2703` 降到 `0.0937`、平均超阈比例从 `0.8883` 降到 `0.6623`、最差 MaxAE 从 `1.3578` 降到 `0.5595`，但基线与拟合均只有 **2/36** 条链接通过。拟合只是近似，不是无损转换；其参数已在训练色板上冻结。
- 压力集单独报告，不混入留出统计：negative 两种模式均 **0/36** 通过；HDR 基线 **2/36**、拟合 **1/36**。拟合后部分方向 HDR MaxAE 与 RMSE 变大（例如 `vray_to_redshift`/`multistage_chain` HDR 拟合最差 `48.442` 对基线 `28.403` 的极端尺度参考），确认在训练域外进行绝对误差拟合的适用范围限制。

### 4.2 场景汇总

| 数据集 | 场景 | 模式 | 通过 | MaxAE 最大值 | MAE 均值 | RMSE 均值 | P95 最大值 | 超阈比例均值 |
|---|---|---|---:|---:|---:|---:|---:|---:|
| holdout400 | multistage_chain | baseline | 2/12 | 0.5828 | 0.1387 | 0.1585 | 0.5041 | 0.7058 |
| holdout400 | multistage_chain | fit | 2/12 | 0.2818 | 0.0313 | 0.0389 | 0.1553 | 0.3831 |
| holdout400 | order_conflict | baseline | 0/12 | 0.7859 | 0.1739 | 0.2050 | 0.6576 | 0.9729 |
| holdout400 | order_conflict | fit | 0/12 | 0.5317 | 0.0813 | 0.1007 | 0.3445 | 0.7633 |
| holdout400 | approximate_compensation | baseline | 0/12 | 1.3578 | 0.3994 | 0.4475 | 1.2639 | 0.9863 |
| holdout400 | approximate_compensation | fit | 0/12 | 0.5595 | 0.1157 | 0.1414 | 0.4774 | 0.8404 |
| negative | multistage_chain | baseline | 0/12 | 1.3921 | 0.2859 | 0.3695 | 1.0701 | 0.9844 |
| negative | multistage_chain | fit | 0/12 | 1.3921 | 0.2803 | 0.3734 | 1.0764 | 0.9883 |
| negative | order_conflict | baseline | 0/12 | 1.3076 | 0.2951 | 0.3746 | 1.2389 | 0.9896 |
| negative | order_conflict | fit | 0/12 | 1.4277 | 0.2950 | 0.3905 | 1.3533 | 0.9883 |
| negative | approximate_compensation | baseline | 0/12 | 1.6840 | 0.3999 | 0.5004 | 1.3660 | 0.9961 |
| negative | approximate_compensation | fit | 0/12 | 2.3412 | 0.3944 | 0.5218 | 1.9596 | 0.9948 |
| hdr | multistage_chain | baseline | 2/12 | 9.4000 | 0.5357 | 0.8120 | 6.6470 | 0.7839 |
| hdr | multistage_chain | fit | 1/12 | 48.4422 | 0.5095 | 1.0386 | 15.3141 | 0.6706 |
| hdr | order_conflict | baseline | 0/12 | 23.2612 | 1.1713 | 2.0405 | 15.0879 | 0.9961 |
| hdr | order_conflict | fit | 0/12 | 24.7054 | 1.0386 | 2.0505 | 15.0970 | 0.9128 |
| hdr | approximate_compensation | baseline | 0/12 | 34.8373 | 1.7582 | 2.9363 | 19.6026 | 0.9961 |
| hdr | approximate_compensation | fit | 0/12 | 36.4030 | 1.0109 | 1.8771 | 26.5688 | 0.9609 |

### 4.3 各方向结果（独立 400 色 holdout）

列含义：通过数 / 3、三个场景中 MaxAE 最大值、MAE 均值、RMSE 均值、P95 最大值、超阈比例均值。

| 方向 | 模式 | 通过 | MaxAE 最大值 | MAE 均值 | RMSE 均值 | P95 最大值 | 超阈比例均值 |
|---|---|---:|---:|---:|---:|---:|---:|
| arnold_to_redshift | baseline | 1/3 | 1.2687 | 0.3155 | 0.3458 | 1.2119 | 0.6550 |
| arnold_to_redshift | fit | 1/3 | 0.1958 | 0.0132 | 0.0189 | 0.0614 | 0.0833 |
| arnold_to_vray | baseline | 0/3 | 1.3578 | 0.4176 | 0.4451 | 1.2639 | 0.9767 |
| arnold_to_vray | fit | 0/3 | 0.2848 | 0.0695 | 0.0838 | 0.1962 | 0.7400 |
| arnold_to_renderman | baseline | 0/3 | 1.1441 | 0.2652 | 0.3228 | 1.0464 | 0.8783 |
| arnold_to_renderman | fit | 0/3 | 0.3975 | 0.0193 | 0.0302 | 0.1145 | 0.2100 |
| redshift_to_arnold | baseline | 1/3 | 0.5891 | 0.0923 | 0.1123 | 0.3866 | 0.6625 |
| redshift_to_arnold | fit | 1/3 | 0.5595 | 0.0840 | 0.1048 | 0.3918 | 0.6442 |
| redshift_to_vray | baseline | 0/3 | 0.7187 | 0.2184 | 0.2382 | 0.4460 | 0.9983 |
| redshift_to_vray | fit | 0/3 | 0.5567 | 0.1241 | 0.1484 | 0.4774 | 0.7708 |
| redshift_to_renderman | baseline | 0/3 | 0.7134 | 0.1891 | 0.2302 | 0.5215 | 0.8908 |
| redshift_to_renderman | fit | 0/3 | 0.5512 | 0.1138 | 0.1318 | 0.4098 | 0.6333 |
| vray_to_arnold | baseline | 0/3 | 0.6389 | 0.1253 | 0.1566 | 0.5062 | 0.8725 |
| vray_to_arnold | fit | 0/3 | 0.3802 | 0.0706 | 0.0867 | 0.2540 | 0.7650 |
| vray_to_redshift | baseline | 0/3 | 1.1987 | 0.3027 | 0.3425 | 0.9902 | 0.9683 |
| vray_to_redshift | fit | 0/3 | 0.3633 | 0.0619 | 0.0828 | 0.2697 | 0.6442 |
| vray_to_renderman | baseline | 0/3 | 0.6717 | 0.1294 | 0.1603 | 0.4678 | 0.8958 |
| vray_to_renderman | fit | 0/3 | 0.3627 | 0.0699 | 0.0878 | 0.2475 | 0.7892 |
| renderman_to_arnold | baseline | 0/3 | 0.6127 | 0.2128 | 0.2567 | 0.5591 | 0.8700 |
| renderman_to_arnold | fit | 0/3 | 0.4832 | 0.0971 | 0.1171 | 0.2914 | 0.9350 |
| renderman_to_redshift | baseline | 0/3 | 0.6852 | 0.2383 | 0.2697 | 0.5913 | 0.9950 |
| renderman_to_redshift | fit | 0/3 | 0.5317 | 0.0964 | 0.1171 | 0.3445 | 0.8350 |
| renderman_to_vray | baseline | 0/3 | 0.7213 | 0.3413 | 0.3639 | 0.6488 | 0.9967 |
| renderman_to_vray | fit | 0/3 | 0.4482 | 0.0933 | 0.1142 | 0.3002 | 0.8975 |

### 4.4 各方向结果（negative 压力 64 色）

| 方向 | 模式 | 通过 | MaxAE 最大值 | MAE 均值 | RMSE 均值 | P95 最大值 | 超阈比例均值 |
|---|---|---:|---:|---:|---:|---:|---:|
| arnold_to_redshift | baseline | 0/3 | 1.5010 | 0.4547 | 0.5583 | 1.2751 | 0.9948 |
| arnold_to_redshift | fit | 0/3 | 2.3412 | 0.4786 | 0.6533 | 1.9596 | 0.9948 |
| arnold_to_vray | baseline | 0/3 | 1.6840 | 0.3366 | 0.4265 | 1.2787 | 0.9948 |
| arnold_to_vray | fit | 0/3 | 1.6840 | 0.2275 | 0.3364 | 1.2171 | 0.9948 |
| arnold_to_renderman | baseline | 0/3 | 1.1141 | 0.2325 | 0.2811 | 0.8994 | 0.9896 |
| arnold_to_renderman | fit | 0/3 | 1.2707 | 0.2300 | 0.3177 | 1.0139 | 0.9792 |
| redshift_to_arnold | baseline | 0/3 | 1.4482 | 0.3749 | 0.5241 | 1.3075 | 1.0000 |
| redshift_to_arnold | fit | 0/3 | 1.4479 | 0.3870 | 0.5434 | 1.3533 | 1.0000 |
| redshift_to_vray | baseline | 0/3 | 1.4482 | 0.4967 | 0.6346 | 1.3660 | 0.9948 |
| redshift_to_vray | fit | 0/3 | 1.4482 | 0.4785 | 0.6284 | 1.3620 | 0.9948 |
| redshift_to_renderman | baseline | 0/3 | 1.4482 | 0.3173 | 0.4218 | 1.1818 | 1.0000 |
| redshift_to_renderman | fit | 0/3 | 1.3146 | 0.2757 | 0.3768 | 1.0903 | 0.9896 |
| vray_to_arnold | baseline | 0/3 | 0.9220 | 0.1726 | 0.2481 | 0.5876 | 0.9792 |
| vray_to_arnold | fit | 0/3 | 1.0092 | 0.2066 | 0.2747 | 0.6974 | 0.9688 |
| vray_to_redshift | baseline | 0/3 | 0.9738 | 0.2957 | 0.3781 | 0.8905 | 0.9844 |
| vray_to_redshift | fit | 0/3 | 1.3516 | 0.4231 | 0.5297 | 1.2330 | 0.9896 |
| vray_to_renderman | baseline | 0/3 | 0.9962 | 0.1836 | 0.2626 | 0.6593 | 0.9688 |
| vray_to_renderman | fit | 0/3 | 1.0047 | 0.2442 | 0.2972 | 0.6409 | 0.9896 |
| renderman_to_arnold | baseline | 0/3 | 1.0322 | 0.2351 | 0.2977 | 0.6639 | 0.9896 |
| renderman_to_arnold | fit | 0/3 | 0.8968 | 0.2096 | 0.2663 | 0.5877 | 1.0000 |
| renderman_to_redshift | baseline | 0/3 | 0.8003 | 0.2639 | 0.3189 | 0.6434 | 1.0000 |
| renderman_to_redshift | fit | 0/3 | 1.0182 | 0.2715 | 0.3515 | 0.8619 | 1.0000 |
| renderman_to_vray | baseline | 0/3 | 1.5857 | 0.5600 | 0.6265 | 1.1310 | 0.9844 |
| renderman_to_vray | fit | 0/3 | 1.5857 | 0.4467 | 0.5672 | 1.1310 | 0.9844 |

### 4.5 各方向结果（HDR 压力 64 色）

| 方向 | 模式 | 通过 | MaxAE 最大值 | MAE 均值 | RMSE 均值 | P95 最大值 | 超阈比例均值 |
|---|---|---:|---:|---:|---:|---:|---:|
| arnold_to_redshift | baseline | 1/3 | 6.4412 | 0.8934 | 1.1896 | 5.9991 | 0.6667 |
| arnold_to_redshift | fit | 0/3 | 4.6326 | 0.3756 | 0.7549 | 4.2469 | 0.5312 |
| arnold_to_vray | baseline | 0/3 | 6.8699 | 1.2244 | 1.5818 | 6.5810 | 1.0000 |
| arnold_to_vray | fit | 0/3 | 8.6998 | 0.7041 | 1.2543 | 7.3713 | 0.9010 |
| arnold_to_renderman | baseline | 0/3 | 12.3469 | 1.9071 | 2.9150 | 10.7450 | 0.9635 |
| arnold_to_renderman | fit | 0/3 | 11.5507 | 1.2584 | 2.3119 | 10.0723 | 0.6250 |
| redshift_to_arnold | baseline | 1/3 | 5.5799 | 0.5080 | 0.9108 | 5.2170 | 0.6562 |
| redshift_to_arnold | fit | 1/3 | 6.2205 | 0.5733 | 1.0267 | 5.7975 | 0.6615 |
| redshift_to_vray | baseline | 0/3 | 5.6245 | 0.5735 | 0.9471 | 4.5956 | 1.0000 |
| redshift_to_vray | fit | 0/3 | 2.7826 | 0.3408 | 0.5478 | 2.1481 | 0.9062 |
| redshift_to_renderman | baseline | 0/3 | 3.1291 | 0.4865 | 0.6542 | 2.7831 | 0.9635 |
| redshift_to_renderman | fit | 0/3 | 6.7048 | 0.6447 | 1.0990 | 5.5934 | 0.8698 |
| vray_to_arnold | baseline | 0/3 | 24.2273 | 1.3305 | 2.6672 | 11.5985 | 0.9583 |
| vray_to_arnold | fit | 0/3 | 11.0399 | 0.4530 | 1.0765 | 4.9593 | 0.9479 |
| vray_to_redshift | baseline | 0/3 | 28.4029 | 1.8115 | 3.3720 | 14.8205 | 0.9740 |
| vray_to_redshift | fit | 0/3 | 48.4422 | 3.4614 | 7.2087 | 26.5688 | 0.9062 |
| vray_to_renderman | baseline | 0/3 | 34.8373 | 2.5683 | 5.1202 | 19.6026 | 0.9896 |
| vray_to_renderman | fit | 0/3 | 20.1624 | 1.0599 | 2.5088 | 12.0797 | 0.9323 |
| renderman_to_arnold | baseline | 0/3 | 6.2678 | 1.2593 | 1.8035 | 5.5079 | 0.9740 |
| renderman_to_arnold | fit | 0/3 | 7.0161 | 0.7286 | 1.2121 | 5.5518 | 0.9740 |
| renderman_to_redshift | baseline | 0/3 | 3.8180 | 0.7072 | 1.0924 | 3.3175 | 0.9740 |
| renderman_to_redshift | fit | 0/3 | 1.0863 | 0.2339 | 0.3105 | 1.0103 | 0.9583 |
| renderman_to_vray | baseline | 0/3 | 3.4893 | 0.5908 | 0.9014 | 2.9884 | 0.9844 |
| renderman_to_vray | fit | 0/3 | 1.7403 | 0.4024 | 0.5534 | 1.6014 | 0.9635 |

### 4.6 通过链接与最坏样本

- **216 条实测链接中仅 7 条通过**（基线 4 条、拟合 3 条），对应配对级两者都通过 3 对：`arnold_to_redshift`/`multistage_chain` holdout 基线（MaxAE `0.0482`）与拟合（`0.0281`）；`redshift_to_arnold`/`multistage_chain` holdout 基线（`0.0082`）与拟合（`0.0083`）；`redshift_to_arnold`/`multistage_chain` HDR 基线（`0.0074`）与拟合（`0.0074`）；`arnold_to_redshift`/`multistage_chain` HDR 基线（`0.0474`）。
- **每个数据集与模式的全局最坏实测样本（跨方向/场景）：**

| 数据集 | 模式 | 最坏链接 | 最坏样本/通道 | MaxAE | 参考 RGB | 候选 RGB | 原因上下文 |
|---|---|---|---|---:|---|---|---|
| holdout400 | baseline | `arnold_to_vray`/`approximate_compensation` | `patch_r16_c3` B | 1.3578 | `[1.1342, 2.6039, 2.6043]` | `[0.1963, 1.2930, 1.2465]` | 亮色块上 V-Ray midpoint saturation 丢弃 + 曲线/线性不匹配 |
| holdout400 | fit | `redshift_to_arnold`/`approximate_compensation` | `patch_r10_c0` R | 0.5595 | `[0.8516, 0.0000, 1.4443]` | `[1.4111, 0.2473, 1.3938]` | S 曲线 contrast + saturation >1 无法由 Arnold 线性 contrast 无残差匹配 |
| negative | baseline | `arnold_to_vray`/`approximate_compensation` | `patch_r7_c0` R | 1.6840 | `[1.6840, -0.2455, 1.5723]` | `[0.0000, 0.0000, 0.0000]` | V-Ray 负值/midpoint 门控强制为零；Arnold 保留混合符号值 |
| negative | fit | `arnold_to_redshift`/`approximate_compensation` | `patch_r1_c6` R | 2.3412 | `[-0.2455, 0.1276, 2.0864]` | `[2.0957, 2.0958, 2.0957]` | 拟合 Redshift 灰度塌缩/夹取无法表示负输入与大正通道 |
| hdr | baseline | `vray_to_renderman`/`approximate_compensation` | `patch_r0_c3` R | 34.8373 | `[36.403, 36.403, 36.403]` | `[1.5657, 1.5657, 1.5657]` | RenderMan 原生 HSV `V` 夹到 [0,1] 限制 HDR 输出；V-Ray 源输出被放大 |
| hdr | fit | `vray_to_redshift`/`multistage_chain` | `patch_r1_c7` B | 48.4422 | `[8.8800, 1.6000, 1.7456]` | `[28.9697, 9.3365, 50.1878]` | 在 `[0,1.1]` 训练域优化的拟合放大了 HDR 彩色块；Redshift 输出尺度不同 |

每条链接的最坏样本/通道/参考/候选值完整保留在 `cc_cross_scoring.json`。

## 5. 失败分析、不可表示与退化情形

- **直接基线失败原因（holdout 34/36、HDR 34/36、negative 36/36）：** 失败 holdout 链接上基线丢弃参数标签计数与 32 个源-目标不匹配 case 对应：contrast 曲线算法不匹配 20、saturation 枢轴不匹配 18、Redshift offset 9、Redshift exposure 6、V-Ray 单曝光槽 4、V-Ray 单 curve 槽 2（部分 case 有多个标签）。代表性反例：`arnold_to_vray` holdout approximate 色块 `[1.1342,2.6039,2.6043]` → 目标 `[0.1963,1.2930,1.2465]`，因为 midpoint saturation 被丢弃且线性对 power contrast 不同；`arnold_to_redshift` holdout approximate 色块 `[2.6183,2.5219,2.3436]` → `[1.3496,1.3048,1.2207]`，因为 Redshift 无加性 offset/power contrast 且会夹取/门控输出；RenderMan→V-Ray 丢弃 saturation 并出现 curve/exposure 槽冲突。
- **拟合改善与剩余问题：** 拟合在 71/108 个实测配对中降低 MaxAE，并显著降低 holdout 平均误差（MAE `0.2373`→`0.0761`、RMSE `0.2703`→`0.0937`、超阈比例 `0.8883`→`0.6623`），但在本矩阵中**没有新增超越基线的通过配对**（`fit_pass_baseline_fail=0`），且有 1 例回退（`arnold_to_redshift` HDR）。拟合后 34/36 条 holdout 链接仍失败；34/36 条失败链接带有 `fit_predicted_training_above_threshold` 与相同的源结构标签。目标拟合算子无法创造缺失操作或改变着色器夹取语义：Redshift 无 offset/exposure 且采用有理 S 曲线；Arnold 线性 contrast 无法在随机 400 色域上表示 power/S 曲线；V-Ray midpoint saturation 无法变成 HSV `V=max`；RenderMan HSV 阶段始终把 `S` 和 `V` 夹到 `[0,1]`。
- **退化 / 有界拟合：** 1 个 case（`redshift_to_arnold`/`multistage_chain`）记录为 `already_within_threshold_predicted_no_material_improvement` 与 `effectively_direct_baseline`；没有拟合塌缩到中性；9 个 case 至少触及 1 个参数边界（主要是 RenderMan `hsv_value` 5 次），标记 `fit_search_boundary`。拟合状态是在训练色板上的预测，不是实测通过标签。
- **负值/HDR 压力失败原因（与 holdout 分开）：** 负输入暴露了原生语义分歧，即使参数原本可直译：Redshift `abs()`/夹取、V-Ray `mid` 地板/门控与最终 `max(...,0)`、RenderMan HSV 夹取/signed-pivot 行为、Arnold 保留有符号中间值。全部 36 条方向×场景链接在两种模式都失败（baseline 0/36、fit 0/36）；目标 Redshift/V-Ray/RenderMan 链接带有已记录的 `negative_input_target_native_clamp_or_gate_region` 标签；上面最坏样本显示原生零/灰/夹取输出。HDR 上，RenderMan 目标链接（基线 9 条/拟合 9 条）带 `hdr_target_renderman_native_hsv_value_clamp_region` 标签（原生 V 夹取上界），Redshift 目标链接带 `hdr_target_redshift_native_luma_cap_region`；输入 8 时绝对误差很大（基线最差 `34.8`、拟合最差 `48.4`），只能作为域限制证据，不能当作 holdout 转换精度。在 `[0,1.1]` 上拟合不能泛化到 HDR，且可能放大误差。
- **本实验适用范围限制：** 仅合成色板；仅标量等 RGB 参数（不含逐通道向量 gain/offset、rewire、tint、mask、invert、alpha、legacy Redshift `default`/`xsi`、V-Ray Standard/F-Stop 目标及其它 V-Ray 模式族）；无辅助/补偿节点，只写原生 CC 参数值；RenderMan 均匀色块中心之外的空间纹理滤波未建模；alpha 不支持且不在范围；仅无噪声 1 采样合成渲染。本研究不覆盖独立的 152 条历史审计或 RenderMan 28.0 42 条映射基线；它刻画的是多参数直接映射在随机 400 色留出集上为何失败，以及模型驱动的目标参数拟合能近似到什么程度或为何失败。

## 6. 复现与工具

```powershell
# 离线：单元测试与从入库数据独立验证/回放
python -B -m unittest discover -s tests
python -B -m cc_lab.cross_validation
python -B -m cc_lab.cross_scoring --json

# 从固定训练色板重新生成冻结计划与各渲染器 case 文件
python -B -m cc_lab.cross_conversion `
  --training-palette data/render/cc_cross_training_palette.json `
  --out outputs/cross_plan_example/cc_cross_frozen_plan.json `
  --cases-dir outputs/cross_plan_example

# 显式本地 Maya 2027 渲染（使用全新输出根目录；需要本地 Maya/渲染器/OIIO）
python -B tools/run_cross_maya2027.py --out-root outputs/cross_run_example
# 汇集成紧凑 cells、脱敏条件、评分与 manifest 到新的暂存目录（不直接写 data/）
python -B tools/finalize_cross_data.py --run-root outputs/cross_run_example `
  --data-dir data/render --out-dir outputs/cross_stage_example
```

- `cc_lab.cross_conversion` 是可复用转换/拟合核心：固定源场景、canonical 解码、严格直接基线重放、有界拟合、确定性计划与 24-case 各渲染器 case 生成。`cc_lab.cross_scoring` 从紧凑 cells 重算实测对照/链接/汇总，并单独保留理论训练指标。`cc_lab.cross_validation` 是独立标准库离线校验器与篡改 fail-closed 回放。`cc_lab.cross_render` + `tools/run_cross_maya2027.py` 执行显式实时 Maya 2027 构建/渲染（每个渲染器/色板一张 atlas、不联网、不自动写 data）；`tools/finalize_cross_data.py` 从全新运行根目录暂存派生数据。
- `cc_lab.cross_validation` 校验 15 个 manifest 文件（哈希/大小）、色板 schema/无交集、冻结计划语义、直接基线重放、case 文件、12 个渲染条件/日志标记/许可/相机/色彩、24-case cell 结构、bypass/neutral/repeat/half-float 对照、全部 216 条实测链接指标与汇总，以及 72 条理论训练链接的分离；篡改时 fail closed。
- 全部实验数据位于 `data/render/cc_cross_*.json`；字段见 [DATA_zh.md](DATA_zh.md)，评分/回放命令见 [SCORING_zh.md](SCORING_zh.md)，相机校准修复见 [RENDERING_zh.md](RENDERING_zh.md)。
- 历史 152 条链接回放与 RenderMan 42 条验证保持未改动；可用 `python -B -m cc_lab.renderman_validation` 以及（当本地归档可用）`python -B -m cc_lab.replay --archive .local/archive --renderman` 验证。新数据文件为增量添加，不修改 `data/mapping.csv`、`data/compatibility.csv`、`data/native.json`、`data/production.csv`、`data/caveats.json`、`data/manifest.json` 或 `data/render/renderman_maya2027_*`。

## 7. 文件清单

| 文件 | 作用 |
|---|---|
| `data/render/cc_cross_training_palette.json` | 130 色固定训练色板（仅用于拟合） |
| `data/render/cc_cross_holdout400_palette.json` | 独立 400 色常规留出色板 |
| `data/render/cc_cross_negative_palette.json` | 64 色负值压力色板 |
| `data/render/cc_cross_hdr_palette.json` | 64 色 HDR 压力色板 |
| `data/render/cc_cross_frozen_plan.json` | 冻结源/基线/拟合参数、优化元数据与训练预测指标 |
| `data/render/cc_cross_cases_{arnold,redshift,vray,renderman}.json` | 各渲染器 24-case 渲染 atlas（对照、共享源、基线/拟合目标） |
| `data/render/cc_cross_render_cells_{arnold,redshift,vray,renderman}.json` | 各渲染器/数据集紧凑真实渲染 cell 均 RGB 与产物哈希 |
| `data/render/cc_cross_render_conditions.json` | 脱敏环境、相机、色彩管理、许可/日志标记与已恢复尝试元数据 |
| `data/render/cc_cross_scoring.json` | 216 条实测链接评分、对照、汇总、最坏样本与单独 72 条理论训练章节 |
| `data/render/cc_cross_manifest.json` | 全部 `cc_cross_*` 数据文件的哈希/字节清单 |
| `cc_lab/cross_conversion.py` | 全方向场景/基线/拟合/计划/case 核心 |
| `cc_lab/cross_scoring.py` | 标准库对照/指标聚合与评分校验 |
| `cc_lab/cross_validation.py` | 独立 fail-closed 回放校验器（`python -B -m cc_lab.cross_validation`） |
| `cc_lab/cross_render.py`、`tools/run_cross_maya2027.py` | 显式 Maya 2027 运行编排 |
| `tools/finalize_cross_data.py` | 运行根目录到暂存数据的汇集工具 |
| `tests/test_cross_conversion.py` | 场景/基线/400 色/相机/校验器/篡改测试 |
| `docs/CROSS_CONVERSION.md`、`docs/CROSS_CONVERSION_zh.md` | 本双语技术报告 |
