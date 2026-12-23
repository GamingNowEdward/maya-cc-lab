# 主要发现：Arnold / Redshift / V-Ray Color Correction

[English](FINDINGS.md) | [简体中文](FINDINGS_zh.md)

本文汇总独立研究仓的核心结论。全部实测来自合成场景与合成长色板；产品 `materialConvert` 基线 `ee28f4c` 未被修改，本仓库不依赖其运行。数据字段与导出方式见 [DATA_zh.md](DATA_zh.md)，评分/回放见 [SCORING_zh.md](SCORING_zh.md)，模型与渲染工具见 [MODELS_zh.md](MODELS_zh.md) 与 [RENDERING_zh.md](RENDERING_zh.md)，厂商资料边界见 [evidence/sources_zh.md](../evidence/sources_zh.md)。

## 1. 口径与实验边界

- **误差定义**：场景线性 ACEScg（线性、非显示编码）色块采样区均值 RGB（`mean_rgb`，未做评估端裁剪）的逐通道绝对误差；逐色块取最差通道 **`MaxAE <= 0.05` 含等号即通过**（未舍入浮点比较）。`>0.05` 只统计严格大于阈值。Redshift/V-Ray 渲染器自身的输出夹取是原生行为，不是评估端裁剪。
- **数据集**：24 色卡（`colorchecker`）、400 常规（`validation_regular`）、高动态（`hdr`）、负值/低饱和压力（`negative`）。主表只汇总前两者；HDR/NEG 单列，不混算、不取平均。
- **边界**：只用合成场景/色板；未使用客户场景或资产；未在客户渲染管线验证色彩管理/采样噪声；不添加色彩补偿或辅助节点；alpha 仅在 file→CC→emission/标量 sink 路径验证，不覆盖真实材质 opacity/coverage 合成。

## 2. 生产 `planned_ok` 实测：152 条链接

选定范围：`source_group=production`、`link_variant=production`、`source_plan_status=planned_ok`，按唯一 `link_id` 聚合得 **608 行 = 152 link × 4 数据集**，四者 `eval_status=ok`，无 missing/unsupported。该 152 条之外（`planned_with_issues`、`transfer`、`rsrisk` 反事实、`alternative`、`exact_match` 诊断）不在本表内。

| 方向 | links | 24 色卡 通过/失败 | 400 常规 通过/失败 | 两者同时通过 | 至少一项失败 | HDR 通过/失败 | NEG 通过/失败 |
|---|---:|---:|---:|---:|---:|---:|---:|
| arnold->redshift | 14 | 4 / 10 | 3 / 11 | 3 | 11 | 0 / 14 | 0 / 14 |
| arnold->vray | 38 | 34 / 4 | 32 / 6 | 32 | 6 | 32 / 6 | 0 / 38 |
| redshift->arnold | 23 | 17 / 6 | 17 / 6 | 17 | 6 | 14 / 9 | 2 / 21 |
| redshift->vray | 18 | 15 / 3 | 15 / 3 | 15 | 3 | 13 / 5 | 4 / 14 |
| vray->arnold | 45 | 32 / 13 | 30 / 15 | 30 | 15 | 30 / 15 | 3 / 42 |
| vray->redshift | 14 | 9 / 5 | 7 / 7 | 7 | 7 | 4 / 10 | 4 / 10 |
| **合计** | **152** | **111 / 41** | **104 / 48** | **104** | **48** | **93 / 59** | **13 / 139** |

- **104 通过、48 失败**是指同时通过 24 色卡与 400 常规；24 色卡单独通过 111/152，400 常规单独通过 104/152。
- 这是生产验收中规划器已标记 `planned_ok` 的选定审计切片，**不是用户总体失败率**。48 个“不同时通过”恰好等于 400 常规的 48 个失败（其中 41 个 24 色卡也失败，7 个色卡通过但 400 常规超阈值）。

## 3. 48 条失败的归因

48 条失败在读取属性、写入属性与规划阶段均为 `planned_ok`、`issues=[]`，统一复核了原始 attrs、规划目标、manifest 准入/哈希与原始 `mean_rgb`（608 行，验证错误 0）。

| 原因代码 | 数量 | 方向分布（AI→RS / AI→VR / RS→AI / RS→VR / VR→AI / VR→RS） | 类别 / 合同 |
|---|---:|---|---|
| `rs_legacy_hsl_level` | 24 | 10 / 0 / 4 / 3 / 0 / 7 | 语义差异；正参数、合同内 |
| `negative_gain_clamp` | 6 | 1 / 1 / 2 / 0 / 2 / 0 | 守卫缺口；负 gain 超非负输出合同 |
| `negative_offset_clamp` | 8 | 0 / 1 / 0 / 0 / 7 / 0 | 守卫缺口；负 offset/brightness |
| `contrast_negative_clamp` | 6 | 0 / 2 / 0 / 0 / 4 / 0 | 语义差异；负输出夹取（强超限） |
| `contrast_clamp_marginal_tolerance` | 4 | 0 / 2 / 0 / 0 / 2 / 0 | 数值阈值边界（仅超 `0.05` 极小量） |
| **合计** | **48** | **11 / 6 / 6 / 3 / 15 / 7** | 30 语义 + 14 守卫缺口 + 4 边界 |

按方向汇总失败原因：

| 方向 | 失败 | 原因代码（数量） |
|---|---:|---|
| arnold->redshift | 11 | `rs_legacy_hsl_level`=10; `negative_gain_clamp`=1 |
| arnold->vray | 6 | `contrast_clamp_marginal_tolerance`=2; `contrast_negative_clamp`=2; `negative_gain_clamp`=1; `negative_offset_clamp`=1 |
| redshift->arnold | 6 | `rs_legacy_hsl_level`=4; `negative_gain_clamp`=2 |
| redshift->vray | 3 | `rs_legacy_hsl_level`=3 |
| vray->arnold | 15 | `negative_offset_clamp`=7; `contrast_negative_clamp`=4; `contrast_clamp_marginal_tolerance`=2; `negative_gain_clamp`=2 |
| vray->redshift | 7 | `rs_legacy_hsl_level`=7 |

### 3.1 Redshift `default` legacy `level`（24 条，主风险）

- Redshift `updatedMode=false`（`default`/legacy）的 `level` 先把 RGB 夹到 `[0,1]`，再在 HSL 空间乘亮度 `L*=level`（无上界夹取）；`updatedMode=true` 是线性 RGB 乘法。当前配置把两种模式的 `gain` 都映射为 `level` 标量，没有 `algorithm` 字段，规划器因此把 legacy `level` 当线性 RGB gain 并输出 `planned_ok`。
- 24 条均为正常正 `level`（0.5、2、10、12、1024、1.25 等）在干净色卡与 400 常规上失败。例：`vray:p056 -> redshift:p111`（`adv_brightness=2 -> level=2, updatedMode=false`）24 色卡 `MaxAE=0.464003`、400 常规 `1.000243`、HDR `14.999985`。
- **同信号 `updated` 裸渲染控制**（非规划器写入，production 原始 case）在 24 条中有 15 条存在（`p112`:8、`p099`:3、`p102`:3、`p105`:1），色卡与 400 常规 15/15 ≤0.05；其余 9 条无同值裸控制，不能声称 `updated` 已证明可修。`updated` 控制仍在 NEG 全部失败，且 level 10/12 的 HDR 失败，不能外推为全数据集修复。
- **`rsrisk` V-Ray→Redshift 反事实**（`alternative updated` 仅策略假设，非当前生产写入）：24 色卡 6/15 → 15/15；400 常规 4/15 → 15/15；HDR 1/15 → 10/15；NEG 1/15 → 1/15。常规/色卡显著改善，但 HDR/negative 仍失败。
- **状态**：当前生产 `target_modes=["default"]`，但 fresh 节点实为 `updatedMode=True`；是否切换目标是待产品决策项。切换必须改配置/模式选择策略并做完整像素回归，不能只把 `updated` 加入 `target_modes` 就宣称修复。

### 3.2 负参数守卫缺口（14 条）与 contrast 负输出夹取（10 条）

- **负 gain 6 条**：`multiply`/`level`/`adv_brightness` 为负（如 `-1`、`-0.5`、`-10`），超出非负 gain 合同；Arnold 保留负输出，V-Ray/Redshift 最终夹到 0。例 CC 白块 Arnold 输出 `-0.879` 对目标 `0`（MaxAE 0.883789）。`updated` 也夹下界，不能修复负号。
- **负 offset/brightness 8 条**：Arnold `add=-0.2` 对 V-Ray `adv_offset=-0.2`，或 V-Ray 负 `adv_offset`/`brightness` 对 Arnold；源输出负值，目标夹 0。例暗块源 `-0.168536` 对 0（CC 0.168536），400 常规最低 `0.2` 量级。属于合同守卫/上报缺口，应补源侧范围守卫/阻断，不是补偿节点。
- **`contrast_negative_clamp` 6 条**：线性 contrast（pivot=0.5）公式本身一致，非负输出样本误差约 `1e-6`；失败来自 V-Ray Standard 输出端 `max(z,0)` 夹掉负值，而 Arnold 保留负中间值。强反例 CC `0.202805`–`0.437073`、400 常规 `0.25`–`0.5`（暗块/零通道输入）。
- **`contrast_clamp_marginal_tolerance` 4 条**：`AI p014/p016 (add=0.2, contrast=1.5 [+hue90]) ↔ VR p087/p089`；400 常规 `MaxAE = 0.05000000074505806`，仅比 `0.05` 大 `7.45e-10`（float32 边界）。严格规则仍计失败；若显式采用容差则实质失败降为 44，但必须写入验收规则与测试，不得静默放宽。

### 3.3 与额外控制的区别

Arnold `invert`/`mask`/`alpha*`、V-Ray `hue_tint`/`tint_strength`/`rewire_*`/`adv_use_*`/`adv_rgb_*`/非 1 `adv_base`/`printer per` 等不在七参数配置内，源端非中性时当前**静默丢弃**（路径实验统计 69 个唯一场景/276 行）。它们**不在** 48 条 `planned_ok` 失败内，因为规划器从未把它们当作可转换参数；应单独做非中性检测 + WARN/阻断，不应混入这 48 条的 bug 计数。

## 4. 纯 saturation 对照：A/RS S=0.7、L=2 对 V-Ray

以下是从接受的 production 原始渲染单元 `mean_rgb` 独立重算的直接裸渲染对照（未读取评分结果，也非规划器写入）：

| 对比 | 源端原生设置 | 目标端原生设置 | 24 色卡 MaxAE | 400 常规 MaxAE | 结论 |
|---|---|---|---:|---:|---|
| arnold->vray | `p113` Arnold: `multiply=[2,2,2], saturation=0.7` | `p055` V-Ray: `advanced_gain`, `adv_brightness=2`, `saturation=-0.3`（plus-one 名义 S=0.7） | 0.18605348 | 0.29153317 | FAIL |
| redshift->vray | `p108` Redshift: `updatedMode=true`, `level=2`, `saturation=0.7` | `p055` V-Ray 同上 | 0.18615654 | 0.29134175 | FAIL |
| redshift->arnold | `p108` Redshift 同上 | `p113` Arnold 同上 | 0.00579536 | 0.00086688 | PASS |

- 前两对是“简单匹配直接替代”的裸渲染对照：V-Ray `midpoint_scale` 以 `(max+min)/2` 为枢轴，Arnold/Redshift-updated 的 `hsv_scale` 以 `V=max` 为枢轴；即使名义 `S=0.7`、增益 2 也差 `0.186/0.292` 量级，远超 `0.05`。只有同枢轴的 `Redshift(updated) → Arnold`（`S∈[0,1]`）通过（`0.00580/0.00087`）。
- 当前规划器对 Arnold/Redshift→V-Ray 的非中性 saturation 报 `unsupported_algorithm` 并跳过（`planned_with_issues`），这是有实测依据的拒绝；不能通过改 JSON 放开写入，除非有通用算法换算代码及新渲染/色卡验收。**不得使用额外补偿节点。**
- 已写入 `planned_ok` 的纯 saturation 链接共 3 条，全部为 `redshift->arnold`（`p108→p113`、`p117→p118`、`p118→p119`），色卡/400 均通过；混合 hue/gamma/contrast 探针（如 `tr_mixed_l2_s0p7_h90`、`p078→p056`、`p057/p058`）已从纯 saturation 证据中剥离，不作为该结论依据。
- **反向可解 ≠ 前向像素等价**：模型域的逆向配方/参数恢复只用于确定可表示域与拒绝理由，不代表跨渲染器前向像素等价或双向无损。

## 5. 公式、顺序与取值范围

完整可执行模型见 [MODELS_zh.md](MODELS_zh.md)；以下为用于判定映射范围的紧凑公式。所有颜色计算在场景线性 RGB 上进行。

### 5.1 Arnold `aiColorCorrect`（无模式开关）

```
1. invert:     x = 1 - x                               (默认 False；不裁剪)
2. gamma:      x = x > 0 ? x ** (1/gamma) : x          (默认 1；非正通道直通)
3. saturation: HSV: V=max, S'=clamp(S*saturation,0,1)  (默认 1；保留 H)
4. hueShift:   HSV 色相旋转，单位 turn（+1=360°）        (默认 0)
5. contrast:   x = contrast * (x - P) + P              (默认 1；P=contrastPivot，fresh≈0.180000007)
6. gain:       x = x * (2 ** exposure) * multiply      (默认 exposure=0, multiply=[1,1,1])
7. add:        x = x + add                             (默认 [0,0,0]，逐通道)
8. mask:       out = original + mask * (x - original)  (默认 1；original 为 invert 前输入)
```

实测顺序为 saturation → hue；contrast 不钳负；add 在 gain 后不钳。模型验证包络：`gamma∈[0.25,4]`、`contrast∈[0,3]`、`contrastPivot∈[0,1]`、`saturation∈[0,2]`、`hueShift∈[-1,1]`、`exposure∈[-4,4]`、`mask∈[0,1]`、逐通道 `multiply∈[-0.5,8]`、`add∈[-1,1]`；超出包络、`gamma<=0`、负 saturation、NaN/Inf 未验证。负 exposure 约 `1.0000229` 的微小偏差可被高 gamma/contrast 放大。Alpha 顺序为（`alphaIsLuminance` 或 `invertAlpha`）→ `alphaMultiply` → `alphaAdd`；`alphaIsLuminance` 覆盖 `invertAlpha`，不改 RGB；仅验证到标量 sink。

### 5.2 Redshift `RedshiftColorCorrection`（`updatedMode` × `xsiMode`）

fresh 真实默认：`updatedMode=True`（hidden，`listDefault` 报 0）、`xsiMode=False`、`level=1`、`gamma=1`、`contrast=0.5`、`saturation=1`、`hue=0`。

```
预处理（所有模式）:
  y = abs(rgb)
  y = max(y,0) ** (1/gamma)
  c_eff = min(contrast, 1 - 1e-5)
  t = 2*y - 1
  C(y) = 0.5 + 0.5 * c_eff * t / ((1-c_eff) + (2*c_eff-1)*|t|)
  y = max(C(y), 0)

updated (updatedMode=True):
  1. 若 mx=max(y)>0 且 HSV S=(mx-mn)/mx < 1/64：y=(mx+mn)/2（近中性塌缩）
  2. HSV H += hue/360（周期 1）
  3. V=max(R,G,B); y = max(V + saturation*(y-V), 0)   # max 枢轴，无上界
  4. y = max(level*y, 0)

legacy / default / xsi (updatedMode=False):
  gamma → 上述 S 曲线 → clip(y,0,1) → 单次 HSL(H+=hue/360, S*=saturation, L*=level)
  → HSL→RGB（允许外推）→ max(y,0)

输出亮度上限（所有模式）:
  luma = 0.2126*R + 0.7152*G + 0.0722*B
  若 luma > 21.113：y *= 21.113 / luma
```

边界细节：CC 对负输入先取 `abs`，而无 CC 的 bypass 负值被下游夹到 ≥0；`xsiMode` 在常规/阈值/负输入已测组合中基本休眠（差约 `3e-7–1.4e-6`），但在 legacy `contrast=1` 病态边界可改变分支。`contrast=1` 在 HDR/近白/近原色存在 ULP/fp16 病态分支，不存在稳定光滑前向函数（见 §7.1）。原生 effective 模型还包含输入/输出 binary16 量化（`Q16`）与下游固定通道偏置约 `[1.000015,1.000055,1.000015]` / 零底噪 `~1e-4`；`S≈1/64` 阈值夹在 `(0.0156197,0.0156448]`。

### 5.3 V-Ray `VRayColorCorrection`（`lightness_mode` × `adv_exposure_mode`）

fresh 默认：`lightness_mode=0`（0 Standard / 1 Advanced）、`adv_exposure_mode=0`（0 Gain / 1 F-Stops / 2 Printer）、`brightness=0` 硬 `[-1,1]`、`contrast=1` 硬 `[0,2]`、`saturation=0` 硬 `[-1,1]`（plus-one raw 0 中性）、`hue_shift=0` 硬 `[-180,180]`、`adv_brightness=1` 硬 `[-10,10]`、`adv_offset=0` 硬 `[-2,2]`、`adv_contrast=1`（硬 min≈0.01 无 max）、`adv_base=1`、`adv_printer_lights_per=0`。

```
颜色阶段（所有模式）:
  x = rewire(rgb)                       # 逐通道 enum；Monochrome=(R+G+B)/3
  mid_pre = (max(x)+min(x))/2
  若 mid_pre < -1e-9：整像素 x <- FLOOR = -1e-4
  否则：
    mid = (max(x)+min(x))/2
    y = mid + (1 + saturation)*(x - mid)      # midpoint_scale；plus-one
    hue_shift != 0: HSV H += hue_shift（mod 360），保持 S,V
    tint_strength != 0: H += (H(hue_tint)-H)*tint_strength
    y = max(y, FLOOR)                          # 逐通道下限

Standard (lightness_mode=0):
  z = 0.5 + (y - 0.5)*contrast + brightness     # 先 contrast 后 brightness
  out = max(z, 0)

Advanced (lightness_mode=1):
  factor = v (Gain) / 2**v (F-Stops) / per**v (Printer；per=0 → 0)
  y = y * factor
  y = curve(y, adv_base, adv_contrast)          # contrast==1 恒等；否则 base*(y/base)**(1/contrast)
  y = y + adv_offset                            # v<0 且非整数幂 → NaN（吞后续 offset）
  逐通道（仅 adv_use_{red,green,blue}[c]=True）：
    y[c] *= mode_factor(adv_rgb_brightness[c], mode, per)
    y[c] = curve(y[c], adv_rgb_base[c], adv_rgb_contrast[c])
    y[c] += adv_rgb_offset[c]
  out = 0 where NaN else max(y, 0)
```

V-Ray Standard 忽略高级属性（已测子集）；`saturation` 使用 `midpoint_scale`（raw 偏移，非 `hsv_scale`）；`hue` 单位度，先 hue 后 tint；Advanced 曝光在曲线前、`adv_offset` 在曲线后且为普通加法；F-Stop/Printer 的匹配倍率分别为 `2**b`、`per**b`；`advanced_printer` 默认 `per=0` 全黑，探针需显式写入非零 `per`。

## 6. 精确守卫、gamma 范围限制与上报语义

### 6.1 Gamma 与 level 守卫

- **Gamma 配置白名单**：Arnold 仅接受 `gamma ∈ {1.5, 2.0}`，且要求 `gain ∈ {1, 1.25, 2}`、`saturation=1`、`offset=0`、`contrast=1`、`hue=0`。Redshift `updated` 仅接受 `{1.5,2}` 且 `gain∈{1,1.25,2}`、非负 `level`；Redshift `default` 的 gamma 源 `writable:false`（正 gamma 拒绝），目标同样不可写。V-Ray 无原生独立 gamma 属性，仅在 `gamma∈{1.5,2}`、`gain∈{1,1.25,2}`、`offset=0` 时由 `adv_contrast=G`、`adv_base=1`、`adv_brightness=gain**G` 派生（`adv_base`/`adv_brightness` 为派生输出，会消费 gain 写入）。
- **原生范围 vs 配置守卫**：Arnold `gamma` 硬 min 0、软 `[0,10]`；Redshift `gamma` 硬 `[0,100]`、软 `[0,4]`；V-Ray 仅有 `adv_contrast`（硬 min≈0.01，无 max）。越界/非网格值或不满足依赖分别报 `out_of_scope`、`gamma_non_positive`、`unsupported_combination`、`not_writable`；不得把 V-Ray 源非中性 `adv_contrast` 反读为 gamma（只报 `contrast approximate_rule`）。
- **派生重解码缺陷**：V-Ray `advanced_gain` 的 gamma 派生节点再次作为源时，只能解出折叠后的 gain（如 `gain2 + gamma1.5 → gain≈2.828427`）与 contrast `approximate_rule`，gamma 身份丢失；二次转换会写错 gain（路径实验触发 28 个合法源对）。需要 provenance/联合重解码，不能只靠调整参数。
- **Level 与 gain**：Redshift `level` 无 Maya 硬界（软 `[0,1]` 不强制）——default 是 legacy HSL `L*=level`（24 条失败根因），updated 才是线性乘。跨到 V-Ray 仅写 `adv_brightness` 硬 `[-10,10]`，`level>10`（如 12/16）报 `out_of_range` 不写、保留中性；跨到 Arnold 写 `multiply`（可 >10，reset `exposure=0`）。
- **其他保持拒绝的组合**：Redshift `contrast` 原生为非线性有理 S 曲线，配置标 `algorithm:linear` 但历史/合成实测均失败，故 default/updated 的 contrast 源与目标均 `writable:false`；`contrast_pivot` 仅当 pivot 0.5 可用，其他 pivot 报 `pivot_mismatch`，且固定 pivot 不应计为独立支持参数；不同 saturation 算法族（HSV max vs midpoint）不互通；V-Ray `advanced_fstops` 仅源解码、目标禁用；`advanced_printer` 无目标参数/不支持；不新增补偿节点。

### 6.2 问题上报与预期升级（产品语义）

- 配置未知/不支持模式 → WARN `no_mode_match` / `unsupported_mode`；仍可创建目标节点但参数保持中性，**不是转换成功**。
- 目标超出硬范围 → WARN `out_of_range`，保留中性值；源侧越界 raw 范围当前规划器不先拦截（仅在目标硬范围时失败），属于建议补源侧守卫的缺陷。
- 源参数非中性但不可写/无映射/算法不匹配/组合不满足 → 逐参数 WARN/issue：`not_writable`、`not_mapped`、`algorithm_mismatch`、`unsupported_algorithm`、`approximate_rule`、`pivot_mismatch`、`unsupported_combination`、`out_of_scope`，保留可表示参数。
- **只有关键失败**（模式切换、节点创建、输入输出接线、derived 恢复失败）才是 critical 并阻止 SG 提交；普通映射降级不应伪装成通过，也不应被静默吞掉。
- 当前已知上报缺陷（建议修复、尚未实施）：额外原生控制非中性时完全无报告；目标模式平手/计数可能丢可写参数（`LOST_GAIN` 4、`LOST_HUE` 5、平手 381 次）且备选 issue 隐藏；多程路径的 issue 不在各 stage 累积，`A→B→C` 与 `A→C` 的 issue 可迁移或消失。

## 7. 实验边界、矩阵覆盖与模型桥接

### 7.1 Redshift 边界

- 输出经 binary16（`Q16`）量化并叠加微小通道偏置后，再在 float32 路径应用 Rec.709 luma cap `≈21.113`（观测平台约 `21.112–21.1135`）；capped 输出不再在 fp16 网格上。
- updated 近中性塌缩阈值 `1/64` 夹在 `(0.0156197, 0.0156448]`；`|S-1/64| ≲ 1e-4` 视为高风险，输出可在约 `0.008` 色差与折叠灰间跳变。
- legacy `contrast=1` 在 HDR/近白/近原色边界为离散 ULP/fp16 病态分支（同 nominal 输入不同渲染/位置可差约 100×），无稳定光滑前向函数；安全做法是使用 `updated` 或 legacy `contrast ≤ 0.9999` 并避开这些区域。
- 负输入经 CC 内部 `abs`；仅当 `|Q16(x)|` 落在 `contrast=1` 的 0.5 阈值 ±half-ULP（约 `4.88e-4`）窗口时会在 0/0.5/1 分支跳变；bypass 负值归零属下游夹取。
- `xsiMode` 在已测 fit/extra/edge 组合中休眠（差约 `3e-7–1.4e-6`），不推广到所有输入；有一个 legacy `contrast=1` 病态单点的归因仍未重复验证。

### 7.2 V-Ray 边界

- 42 个 clean/旧 clean 标签共 178,506 样本复核：非零通道样本无 >0.05；其中完全 clean interior（`obs_scale≤100`，7,773 样本）最大误差 `2.89e-5`，正常尺度 149,856 样本最大绝对误差 `0.009067` 仅来自 `stress_vr_20` 大值放大（相对误差 `2.4e-6`），极端尺度（`>1e4`）相对误差最大 `1.72e-6`（绝对 0.05 判据在输出量级 `1e4` 以上失去意义）。
- 79 个绝对误差 >0.05 的归档样本**全部**来自精确零输入通道叠加非单位幂/offset；精确零/跨零通道存在约 `1.7e-9..2.7e-7` 的隐藏 crosstalk，可在 `adv_contrast≠1`、逐通道 contrast、非零 offset 下被幂指数放大为 >0.05（`c=2` 约 `1.3e-4`，`c=4` 约 `0.019`，`c=5` 可达 `0.048`；负 ε + 非整数幂 NaN 吞掉 offset 可造成更大误差）。
- 安全包络：避免精确零通道叠加非单位幂/非零 offset；建议关键通道保持 ≥`1e-3`；`(0,1e-4)` 非零通道无 clean 覆盖（未验证空白）；HDR 输入最大 8 时推荐 `adv_contrast≥0.05`（保守），要求绝对误差 ≤0.05 时输出量级宜 ≲`1e4`，否则按相对误差评估。
- 生产 HDR `p008` 与 stress HDR `stress_vr_19` 的 `adv_contrast=0.01`（指数 100）触发原生 float32 溢出 inf，严格 finite 检查失败；归档为 failed/missing，不计通过，仍无有限渲染结果。

### 7.3 Arnold 与通用边界

- Arnold 负 exposure 约 `1.0000229` 微小偏差经高 gamma/contrast 放大；模型验证包络外未保证。
- Alpha 仅验证 file→CC→emission/标量 sink，未验证真实材质 opacity/coverage 合成路径；`alphaIsLuminance` 权重拟合见 §5.1。
- `p045`/`p046` 仅有新实验进程内 Bucket sampler 控制数据（accepted/QC 通过）；默认 progressive sampler 仍约 90% 停滞/超时，不能外推到默认 progressive。
- 所有结论仅覆盖合成场景/色板；客户渲染管线、真实资产、采样噪声与色彩管理未验证。

### 7.4 映射矩阵与 48 个有序模式对

- `data/mapping.csv` 汇总 **48 个有序跨渲染器模式对**（源自历史权威矩阵 48 行 × 37 列）：Arnold `default`；Redshift `default/updated/xsi/both`；V-Ray `standard/advanced_gain/advanced_fstops/advanced_printer`。`data/compatibility.csv` 覆盖 **790 行** = 336 通用参数行（48×7：gain/offset/gamma/contrast/contrast_pivot/saturation/hue）+ 435 非通用源原生控制行 + 19 目标特有行（源自 790 行 × 38 列兼容表，curated 表压缩展示但保留公式/守卫/原因与证据）。字段见 [DATA_zh.md](DATA_zh.md)。
- **48/48 个模式对至少有一种经验对比**：38 个单元有主 rescore 转换链接实测（含 production/transfer/rsrisk/alternative/exact 诊断混合，rows>0 且 scored>0）；10 个被阻塞单元有历史 modebridge 受控原生 `level`-only 标量增益探针。**这绝不表示所有参数、所有控制或所有输入都受支持**，也不是生产转换声明。
- 10 个 modebridge 模式对（Redshift default/xsi/both ↔ V-Ray Printer/FStops）在 16 个新 `mb_*` 标签上 16/16 QC accepted，196/196 真实 case 模型 vs 实测 `MaxAE≤0.05`（最大 `0.005811`）；但已测网格上全部 `not_representable_all_cases_maxAE_gt_0p05`：legacy default/xsi 与 V-Ray Printer/FStops 每单元 level-only 仅 `3/20` 通过（最差 MaxAE≈31.0），Redshift both ↔ V-Ray 每单元 `14/20`（最差≈10.8876，HDR L4 触发亮度上限）；`hue90`/`sat0.7` 附加探针行不计入映射或参数证据，未写回矩阵/生产配置，也未外推其他参数。
- 原生属性规模：`aiColorCorrect` 40 属性（4 hidden，0 keyable）；`RedshiftColorCorrection` 24（8 hidden，11 keyable）；`VRayColorCorrection` 58（3 hidden，47 keyable，4 swatch）；详见 `data/native.json` 与 [DATA_zh.md](DATA_zh.md)。

## 8. 建议决策（均未实施）

1. **保持已确认的拒绝**：不同 saturation 算法族不互通（A/RS→V-Ray 非中性饱和度保持跳过/拒绝）；Redshift S 曲线 contrast 不映射为线性/幂 contrast；V-Ray `advanced_printer` 保持不支持；V-Ray `advanced_fstops` 目标暂不启用，先补目标渲染与往返验收；不使用补偿节点。
2. **产品决定 Redshift 目标模式 `default` vs `updated`**：评估配置/模式选择策略与完整像素回归；不得在决定前删守卫，也不得仅把 `updated` 加入 `target_modes` 后宣称全数据集修复。
3. **补合同与边界**：负 gain/负 offset/brightness 的源侧范围守卫/阻断（14 条）；V-Ray vs Arnold 负输出夹取的明确合同/告警（6 条强差异）；`0.05` 阈值 4 条边界的显式容差政策（保持严格 48 或显式放宽为 44，不得静默）。
4. **额外控制不静默**：对源端非中性但未建模控制至少检测并 WARN/阻断（69 场景/276 行），不混入 48 条失败计数。
5. **规划器/通用代码修复**：目标模式选择按实际可写参数集与损失权重、暴露备选 issue；gamma 派生 provenance/联合重解码；源 raw 范围预检；固定 pivot 不计独立支持；周期 hue 归一。

## 9. 厂商资料与证据边界

以下链接已核对并记录在 [evidence/sources_zh.md](../evidence/sources_zh.md)，只用于提出可证伪假设；页面描述不替代插件版本、Maya 实体值、渲染器输出及线性 EXR 的对比：

- [Maxon · Redshift for Maya · Color Correct](https://help.maxon.net/r3d/maya/en-us/Content/html/Color%2BCorrect.html)：Gamma 中性值 1、Contrast 中性值 0.5；Hue 以 0–1 描述一周但图例用度，单位按实测定。
- [Autodesk · Maya 2024 · MtoA Color shaders](https://help.autodesk.com/cloudhelp/2024/ENU/AR-Maya/files/am-Arnold_for_Maya_User_Guide/shaders/arnold_for_maya_shaders_Color_shaders_html.html)：Color Correct 参数顺序说明；属性枚举/JSON 数组顺序不等同像素计算顺序，需非交换组合检查。
- [Chaos · V-Ray for Maya · VRayColorCorrection](https://docs.chaos.com/display/VMAYA/VRayColorCorrection)：通道重排、Standard/Advanced 调整、逐通道 Gamma/Base/Printer Lights；文档点数对应亮度翻倍需与当前插件点数及负档实测交叉验证。
- [Chaos · V-Ray App SDK 节点索引](https://docs.chaos.com/vray_app_sdk/doc/nodejs_plugins/index.html)：TexColorCorrect 底层命名；Maya 暴露范围以现场查询为准。

实验边界：全部实测仅合成场景/合成色板；未使用客户资产或客户渲染管线；未修改产品配置/源码；历史证据副本只读。详细进度、待决策与复现步骤见 [RESEARCH_zh.md](RESEARCH_zh.md)。
