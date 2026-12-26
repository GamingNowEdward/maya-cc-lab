# Maya 颜色校正节点前向模型（`cc_lab.models`）

[English](MODELS.md) | [简体中文](MODELS_zh.md)

本文件说明新独立研究仓库中 `cc_lab/models/` 的数值 RGB 前向模型：公式、默认值、阶段顺序、已验证范围、参考样本以及**模型预测与实际渲染证据的区别**。模型只依赖 Python 3.10+ 标准库与 `numpy`，不导入产品代码、不读取归档目录、不写任何文件。

## 1. 范围与公开 API

```python
from cc_lab.models import predict

out = predict(renderer, rgb, attrs=None, *, alpha=None)  # -> numpy.ndarray, shape (N, 3), float64
```

- `renderer`：渲染器注册表中声明了 `predict` 能力的 ID；默认配置为 `"arnold"`（`aiColorCorrect`）、`"redshift"`（`RedshiftColorCorrection`）、`"vray"`（`VRayColorCorrection`）与 `"renderman"`（`PxrColorCorrect`）。注册表键/规格 ID 必须小写（CLI 保留字 `all` 被拒绝），预测调用对内置与已配置 ID 保持大小写/空白归一化兼容；其它值抛 `ValueError`。模型模块/函数与 alpha 支持来自 [config/renderers.json](../config/renderers.json) 与 `config/renderers/<id>.json`；运行时扩展见 [INTEGRATION_zh.md](INTEGRATION_zh.md)。仅预测注册表在没有任何可渲染 ID 时仍保持 `predict` 可用；all 目标渲染规划/构建明确失败且零写入。
- `rgb`：scene-linear RGB，形状 `(N, 3)` 或单个 `(3,)`；单个颜色也返回 `(1, 3)`，任何输入都返回 `(N, 3) float64`。其它形状抛 `ValueError`。
- `attrs`：原生属性字典/映射；缺失键取原生默认值，未知键忽略；非映射抛 `TypeError`。各模型对已知属性做类型校验。
- `alpha`：仅对配置声明支持 alpha 的渲染器使用（V-Ray rewire 枚举 3/7 的 Alpha 选择）；传给不支持 alpha 的渲染器会抛 `ValueError`。省略时按 RGB-only 文件贴图的隐式 `Alpha = 0.3 R + 0.59 G + 0.11 B`（Rec.601 亮度）处理。
- 模块布局：`__init__.py`（公开入口，经 `cc_lab.registry` 完成能力/alpha 分派）、`_common.py`（形状校验）、`arnold.py`、`redshift.py`、`renderman.py`（同时导出 half-float 文件纹理辅助 `texture_transfer`）、`vray.py`、`reference_cases.json`（嵌入的已接受参考样本）。注册信息位于 `config/renderers/*.json`，注册表加载位于 `cc_lab/registry.py`。

模型是**前向数值预测**（给定输入 RGB 与属性预测输出 RGB），不修改输入，不建模输出 Alpha/透明度通道，不包含 CLI，也不做文件/资产 I/O。

## 2. 模型预测 ≠ 实际渲染证据

- **实际证据**：历史已接受（accepted/clean）渲染结果中提取的线性 RGB 单元格均值（`mean_rgb`），以及对应的属性回读。它们被当作只读观测值；`cc_lab/models/reference_cases.json` 中保存的是其中一小部分真实观测样本（输入、观测输出、来源标签、容差），不包含资产路径或绝对路径。
- **模型预测**：本包公式计算出的确定性输出。测试只比较“预测 vs 历史观测”是否落在已知容差内；预测本身不是新的渲染实验，通过容差也不等于新增验证批次。需要新证据时必须另做受控渲染，不能在模型内部生成。
- **规则来源标签**：
  - Arnold：阶段顺序、公式与包络由 clean 拟合数据判别；holdout（validation_regular、colorchecker）与 stress（hdr、negative）仅作独立验证，不参与拟合。
  - Redshift：对比度端点 `1-1e-5` 与 updated 近中性塌缩来自 fit 数据；`abs(负输入)` 与 Rec.709 亮度上限来自 stress 证据（在这两类 stress 上属于**拟合/非独立**）；binary16 输入/输出舍入与通道增益来自已接受的 edge 探针（用于闭合残差），并在 holdout 与 stress 上复核。holdout 验证集未用于选取这些规则。
  - V-Ray：基础公式与默认值由 fit 板拟合；`FLOOR=-1e-4`、`mid<0` 门控、普通加法 offset、Standard 无 pre-clamp、负值整数/非整数幂来自 fit 与已批准的历史探针；已接受的 fit extra 探针确认了模式隔离、F-Stop/Printer 逐通道顺序/单位与 RGB-only 隐式 Alpha；stress negative 属于**拟合/非独立**复核。
  - RenderMan：方程/顺序取自本机安装的 RenderMan 28.0 `PxrColorCorrect.oso` 内嵌着色器逻辑，并用七个真实 Maya 2027 RIS 合成 24 色块数据集验证（配置对照/探针 3、属性语义 14、mask 7、负值/HDR 边界 17、极端 half-float 溢出/下溢 3、溢出/零 pivot 限制探针 4、RGBA alpha 探针 3）以及六方向交叉渲染 cells；half-float `texture_transfer` 路径与零 pivot 返回 0 由这些真实测量修正，而 `gamma<=0` HDR 溢出仍明确未建模。这些是新的受控验证数据，不是历史归档证据。
  - **排除项**：ColorChecker 两个 split 结果（Redshift/V-Ray）因质量审计 invalid 不进入证据结论；V-Ray HDR stress 运行失败且无非有限结果，不纳入验证；Arnold 失败/水印运行未使用。本包没有使用这些被排除数据。
  - **全方向研究（单独证据）**：`cc_lab.cross_conversion` 仅用这些前向模型预测训练色板输出以拟合有界目标原生参数；训练预测指标以 basis `forward_model_prediction_on_training_palette_not_render_measurement` 存于 `cc_cross_scoring.json` 的 `theory_training` 与冻结计划中，绝不用作实测评分。全方向研究的 216 条实测链接只来自 `data/render/cc_cross_*` 下的独立真实 Maya 2027 源/目标渲染，并由 `cc_lab.cross_validation` 独立回放；见 [CROSS_CONVERSION_zh.md](CROSS_CONVERSION_zh.md)。

## 3. 参考样本与容差

`cc_lab/models/reference_cases.json` 嵌入 66 个真实 case、132 个样本（每个 case 2 个样本）：53 个历史 case/106 个样本保持不变，另有 13 个 RenderMan case/26 个样本来自真实 Maya 2027/RenderMan 28.0 验证运行：

- Arnold 15 case：holdout validation_regular 11、stress negative 3、stress hdr 1。
- Redshift 18 case：holdout validation_regular 12、stress negative 2、stress hdr 1、fit extra 3（近中性对比度与 legacy default/XSI 配对）。
- V-Ray 20 case：holdout validation_regular 14、stress negative 2、fit extra 4（隐式 Alpha 选择、无彩色 tint、Printer `per=0`、饱和端点零通道 crosstalk）。
- RenderMan 13 case：`renderman_maya2027_semantics` 10 个（探针、gamma、contrast、contrastPivot、rgbGain、HSV hue/sat/value、input range、output range、clamp output、组合阶段顺序）与 `renderman_maya2027_masks` 3 个（mask mix、mask invert、负 hue 配合 saturation/value）。边界、极端、限制探针、alpha 与六方向交叉渲染的完整真实 cells 单独入库于 `data/render/`，不重复写入嵌入参考子集。

每个 case 的 `attrs` 省去了等于原生默认值的键；`tolerance` 是覆盖该 case **全部样本**的逐通道绝对误差预算（由实测最大误差留约 2 倍余量、下限 `2e-5` 后向上取整），不是对嵌入的 2 个样本单独放宽。嵌入样本优先包含该 case 的最大误差样本及输入差异最大的另一个样本；亮度上限 case 额外包含超限样本。

## 4. Arnold `aiColorCorrect`

原生默认值：`invert=False, invertAlpha=False, alphaIsLuminance=False, gamma=1.0, hueShift=0, saturation=1.0, contrast=1.0, contrastPivot=0.18, exposure=0, multiply=[1,1,1], add=[0,0,0], mask=1.0, alphaMultiply=1.0, alphaAdd=0.0`。

阶段顺序（判别证据拒绝重排）：

```
1. invert      x = 1 - x                                     (仅 invert=True)
2. gamma       x = x ** (1/gamma) 对 x>0；x<=0 通道原样直通
3. saturation  HSV: S' = clamp(S * saturation, 0, 1), V = max(R,G,B)
4. hueShift    HSV 色相按 hueShift turn 旋转 (1.0 = 360°)，回程 S clamp 到 [0,1]
5. contrast    x = contrast * (x - contrastPivot) + contrastPivot   （不 clamp 输出）
6. gain        x = x * (2 ** exposure) * multiply
7. add         x = x + add
8. mask        x = original + mask * (x - original)，original 是 invert 前的原始输入
```

- 顺序要点：saturation 在 hue 之前；在色域内 S≤1 时二者可交换，但负输入/invert 后 S>1 时 saturation 先做（再做 hue 的 S clamp）才能匹配 stress negative 证据。contrast 不做输出裁剪，默认值 `contrast=1` 时 skip；`contrast=0` 输出恒为 pivot。`multiply` 可不等/为零/负，`add` 可负；`mask=0` 返回原输入，`mask=1` 返回处理结果。
- Alpha 属性：`invertAlpha`、`alphaIsLuminance`、`alphaMultiply`、`alphaAdd` 在接受验证的 RGB 数据上均不改变 RGB，模型接受并忽略它们；`outAlpha`/`outTransparency`/`inputA` 与 alpha 输出数学**不支持**。
- 已验证范围：`gamma∈[0.25,4]`、`contrast∈[0,3]`、`contrastPivot∈[0,1]`、`saturation∈[0,2]`、`hueShift∈[-1,1]`、`exposure∈[-4,4]`、`mask∈[0,1]`、`multiply` 每通道 `[-0.5,8]`、`add` 每通道 `[-1,1]`；输入 RGB 覆盖 `[0,1]` 拟合域和 stress 的 `[-0.75, 8]`。负 saturation、`gamma<=0`（显式抛 `ValueError`）、越界 `mask`、NaN/Inf 未验证。
- 限制：负 exposure 处原生存在约 `1.0000229` 的固定近似增益偏差，模型用精确 `2**exposure`，在极高 gamma/contrast/HDR 放大下残差最大约 `4.1e-4`；其余验证样本在 float32/float64 精度内。

## 5. Redshift `RedshiftColorCorrection`

原生默认值：`updatedMode=True, xsiMode=False, level=1, gamma=1, contrast=0.5, saturation=1, hue=0`。`updatedMode=True` 时 `xsiMode` 休眠；`updatedMode=False` 为 legacy/default/XSI 模式。

有效管线（全模式）：

```
x_cc = Q16(rgb)                       # IEEE binary16 最近偶数舍入
y_cc = F(x_cc; attrs)                 # 下面两个模式之一
z    = Q16(y_cc) * [1.000015, 1.000055, 1.000015]
out  = z * min(1, 21.113 / luma709(z))  # 超过 Rec.709 亮度上限时等比缩放
```

`Q16` 是 binary16 舍入；本实现把超出有限范围的输入/输出饱和到 ±65504（原生在该域未验证，只影响验证包络外）。公式未包含 `float32` 最终舍入与下游约 `1e-4` 的零通道底噪。

预处理（两模式相同）：`y = abs(rgb)`；`y = max(y,0) ** (1/gamma)`（`gamma<=0` 抛 `ValueError`）；当 `contrast != 0.5` 时取 `c_eff = min(contrast, 1 - 1e-5)` 并逐通道计算

```
t = 2x - 1
C_c(x) = 0.5 + 0.5 * (c * t) / ((1 - c) + (2c - 1) * |t|)
c <= 0: x==0 -> 0, x==1 -> 1, 其它 -> 0.5
```

Updated 模式（`updatedMode=True`，操作顺序）：

```
1. 近中性塌缩：mx=max(y), mn=min(y), S=(mx-mn)/mx (mx==0 时 S=0)
   若 S < 1/64：y 替换为灰色 L=(mx+mn)/2
2. hue: HSV 色相旋转 H <- H + hue/360 (仅 hue != 0)
3. saturation: V=max(R,G,B); y = max(V + saturation * (y - V), 0)   # V 锚点，无上界
4. level: y = level * y; 最终 max(y, 0)
```

Legacy / default / XSI 模式（`updatedMode=False`，操作顺序）：

```
gamma -> contrast（同上 c_eff） -> clip(y, 0, 1)
-> 单次 HSL 阶段：H += hue/360, S *= saturation, L *= level
-> 标准 HSL->RGB（允许 L 外推） -> max(y, 0)
```

差异与语义：

- Updated 用 HSV 饱和度（锚在 `V=max`、下限 0、无上界），legacy 用 HSL 乘 S/L；例如 `sat=0` 时 updated 得 `V=max` 灰，legacy 得 HSL 中点 `L=(max+min)/2` 灰。
- `abs` 负输入语义：两种模式都先取绝对值，负输入符号本身不会造成分支；唯一阈值敏感区是 `|Q16(x)|` 落在 contrast=1 的 0.5 阈值 ±半个 half-ULP 内。
- `xsiMode` 在常规映射、updated 塌缩阈值和负输入下均为休眠开关（模型忽略它）；legacy `contrast=1` 的病态点除外（原生可见 xsi 改变分支）。
- 近中性塌缩用 **post-contrast HSV S** 判定，阈值 1/64 由 fit 证据夹在 `(0.0156197, 0.0156448]`；`|S-1/64| ≲ 1e-4` 为高不确定窗口（输出可能跳约 0.008 级色差）。
- 亮度上限 `21.113` 对全模式生效、保色度，输出单通道仍可超过 21.113；该规则由 stress HDR 推导（对 stress 非独立），holdout 输入上不激活。
- 已接受 edge 探针证实 binary16 输入/输出量化与通道增益把 fit/stress 残差从约 `1e-4` 降至约 `1e-5–1e-3`，并闭合负值 `contrast=1` 的 0.5 阈值反例。

限制与安全包络：

- 已接受验证覆盖的参数范围：`contrast∈[0,1]`（含 0 与 1 端点）、`gamma∈[0.25,100]`、`level∈[0,8]`（含 level=0/8）、`saturation∈[0,2]`、`hue∈[0,360]`（含 0/360 回绕），`updatedMode`/`xsiMode` 四种组合均有覆盖；输入非负至约 8、负值至约 -0.75。超出该范围（如负 contrast、负 level、NaN/Inf）未验证。
- **legacy `contrast=1` 的 HDR 近白/近原色病态分支**：原生在接近 `[1,1,1]` 或仅单通道接近/超过 0.5 等区域会按 ULP/level/gamma/saturation/xsi 跳到 0、p 灰或整个亮度上限灰/黄色平台；不存在同时匹配这些观测的单一光滑公式。生产使用 `updatedMode=True`，或 legacy `contrast <= 0.9999`；不要依赖 legacy `contrast=1` 的 HDR 输出。
- 极端 poles（如 `gamma=100` 放大上游零通道约 `1e-4` 采样值、steep contrast）与阈值附近对输入量化敏感；属于数值限制。HDR 输入最高约 8、负输入最低约 -0.75、`gamma` 到 100、`level` 到 8 等已覆盖，但包络外不保证。

## 6. V-Ray `VRayColorCorrection`

原生默认值：`lightness_mode=0`（Standard）、`adv_exposure_mode=0`（Gain）、`brightness=0, contrast=1, saturation=0`（plus_one 中性）、`hue_shift=0, hue_tint=[0,0,0], tint_strength=0`、`rewire_red=0, rewire_green=1, rewire_blue=2, rewire_alpha=3`、`adv_brightness=1, adv_offset=0, adv_contrast=1, adv_base=1, adv_printer_lights_per=0`、`adv_use_red/green/blue=False`、`adv_rgb_brightness/contrast/base=[1,1,1]`、`adv_rgb_offset=[0,0,0]`。注意 `adv_brightness=1` 是 Gain 的中性值；切到 F-Stop 或 Printer 模式而不改 `adv_brightness` 时原生按 `2**1` 或 `per**1` 计算（`per=0` 时结果为 0）。

颜色阶段（全模式，顺序固定）：

```
1. rewire x：0 R, 1 G, 2 B, 3 Alpha, 4 1-R, 5 1-G, 6 1-B, 7 1-Alpha,
             8 (R+G+B)/3, 9 One, 10 Zero
   Alpha 未显式传入时 = 0.3R + 0.59G + 0.11B；rewire_alpha 不影响建模的 RGB
2. mid = (max(x) + min(x)) / 2；若 mid < -1e-9（浮点容差）则整像素 x <- FLOOR=-1e-4
3. y = mid + (1 + saturation) * (x - mid)         # plus_one 编码
4. hue_shift != 0: 无界 HSV H <- (H + hue_shift) mod 360，保持 S,V
5. tint_strength != 0: H_t = hue(hue_tint)；H <- H + (H_t - H) * tint_strength（直接线性，不取最短弧）
6. y <- max(y, FLOOR)；被门控像素保持 FLOOR
```

Standard（`lightness_mode==0`，忽略全部 `adv_*`）：`z = 0.5 + (y - 0.5) * contrast + brightness; out = max(z, 0)`。contrast 前没有 pre-clamp，因此保留 `FLOOR=-1e-4` 的偏移；无上界。

Advanced（`lightness_mode!=0`，忽略 Standard 的 `contrast/brightness`）：

```
factor = exposure_factor(adv_brightness, adv_exposure_mode, adv_printer_lights_per)
y = y * factor
y = curve(y, adv_base, adv_contrast)          # contrast==1 恒等；否则 base * (y/base)**(1/contrast)
y = y + adv_offset                            # 普通加法，NaN 向下传播
for c in R,G,B 且 adv_use_* 为真:
    y[c] = y[c] * exposure_factor(adv_rgb_brightness[c], mode, per)
    y[c] = curve(y[c], adv_rgb_base[c], adv_rgb_contrast[c])
    y[c] = y[c] + adv_rgb_offset[c]           # 普通加法
out = 0（y 为 NaN 处），否则 max(y, 0)
```

- `exposure_factor`：Gain(0)`=value`；F-Stop(1)`=2**value`；Printer Lights(2)`=per**value`，`per==0` 恒为 0，`per<0` 仅整数指数有定义（非整数抛 `ValueError`）；`curve` 要求 `base>0`、`contrast>0`（否则 `ValueError`），`v==0 -> 0`，`v<0` 非整数指数得 NaN（吞掉后续 offset 后写成 0），`v<0` 整数指数（如 `contrast=0.5` 的平方）按 IEEE power 为正。
- `tint_strength` 对无彩色 `hue_tint=[0,0,0]` 的目标色相为 0，表现为向红色相线性移动，不做无彩跳过；`hue_shift` 与 `tint_strength` 的顺序是先 hue_shift 后 tint。
- Rewire/Alpha：代码 3/7 在 `alpha=None` 时使用 Rec.601 隐式亮度（已接受 extra 探针误差 `3.2e-7`）；传入 `alpha=` 可模拟文件 alpha 或常量 texture_map 的 `alpha=1`。`rewire_alpha` 只影响未建模的 alpha 输出通道。

限制与安全包络：

- **隐藏零通道 crosstalk**：V-Ray 在颜色阶段输出为精确 0 或负值/FLOOR 的通道上存在约 `1.7e-9..2.7e-7` 的带符号浮点串扰，无法从 clean RGB 预测其符号/逐样本幅值。在 `contrast≠1`（全局或逐通道）或非零 offset 下会被幂放大（例如 `c=2` 得约 `1.3e-4`，`c=4` 得约 `0.019`），负 ε 经非整数幂变 NaN 还会丢失 offset（最大约 1.06 的误差）。安全域：颜色阶段后各通道保持 `>=1e-3`（建议值；已验证非零最小样本约 `7.5e-4`）时功率/offset 可靠；精确 0 通道或 `saturation=+1` 的 `max=3min` 精确零通道 + 非单位幂/非零 offset 应避免或按误差预算处理。
- `(0, 1e-4)` 的非零中间通道区间没有 clean 样本，属于未验证空白；`saturation=-1` 在非单位幂下本身安全，但不要假设 `sat=+1` 与 `sat=-1` 对称。
- HDR 极端幂：如 `adv_contrast=0.01` 对输入 8 约 `8^100` 超出 float32 会在原生失败/溢出；保守要求 `adv_contrast>=0.05`。大输出在约 `1e4–1e18` 范围绝对误差随量级变大（ULP 本身大于 0.05），只应按相对误差（约 `≤2e-6`）评估。
- 负 `per` 非整数亮度、`adv_base<=0`、`adv_contrast<=0`、非法 rewire 枚举（非 0..10）、非法曝光模式（非 0/1/2）与 NaN/Inf 输入不支持（多数显式抛 `ValueError`）。

## 7. RenderMan `PxrColorCorrect`

原生默认值：`inputMask=1.0, invertMask=False, mixMask=1.0, inputMin=[0,0,0], inputMax=[1,1,1], gamma=[1,1,1], contrast=[0,0,0], contrastPivot=[0.5,0.5,0.5], rgbGain=[1,1,1], hsv=[0,1,1], exposure=0.0, outputMin=[0,0,0], outputMax=[1,1,1], clampOutput=False, clampMin=[0,0,0], clampMax=[1,1,1]`。它没有独立 saturation 属性；饱和度和明度是 `hsv=[hue_offset, saturation, value]` 里的 HSV 乘数。

操作顺序（来自本机安装的 RenderMan 28.0 着色器逻辑，并已用真实 Maya 2027 渲染确认）：

```
1. maskValue = inputMask；invertMask 为真时改为 1 - inputMask
   maskValue = mix(0, maskValue, mixMask) = maskValue * mixMask
2. 若 maskValue > 0：
   a. input range  (f - inputMin) / (inputMax - inputMin)；中性 0..1
   b. gamma        max(f, 0) ** (1 / max(gamma, 1e-5))；中性 1
   c. contrast     C = min(clamp(contrast,-1,1)*0.5 + 0.5, 0.999)
                   power = log(1-C) / F_LOGDOTFIVE（-0.30102999566，自然对数）
                   signedPivot = f 与 pivot 异号时为 -pivot，否则 pivot
                   result = abs(f / pivot) ** power * signedPivot
   d. rgbGain      result *= rgbGain
   e. HSV          标准 RGB->HSV；hue = fmod(hue + hsv[0], 1)；
                   S = clamp(S * hsv[1], 0, 1)；
                   V = clamp(V * hsv[2], 0, 1)；HSV->RGB
   f. exposure     result *= 2 ** exposure
   g. output range (outputMax - outputMin) * f + outputMin；中性 0..1
   h. clampOutput  启用时 clamp(result, clampMin, clampMax)
3. 最终混合 = inputRGB + maskValue * (resultRGB - inputRGB)
```

证据与限制：

- 真实 Maya 2027 / RenderMan 28.0（RIS、1 最大采样、pixel variance 0）合成 24 色块数据验证了七个数据集：配置对照/探针（3 个 case）、属性语义（14）、mask（7）、负值/混合符号/HDR 边界输入（17；数值低至 `-1000`、高至 `60000`）、极端 half-float 溢出/下溢输入（3；数值高至 `1e10`、亚正规 `1e-12`）、溢出/零 pivot 限制探针（4）以及 RGBA alpha 纹理探针（3）。
- **纹理路径分离：** RfM 在着色前用 `rmanoiiotool -d half` 把 `240x160` 源 EXR 转成 `256x256` half-float mipmap `.tex`。`cc_lab.models.renderman.texture_transfer(rgb)` 建模了实测存储步骤：有限值先饱和到 `+/-65504`，再舍入为 binary16（含亚正规下溢；例如 `70000 -> 65504`、`1e6 -> 65504`、`1e10 -> 65504`、`-1e10 -> -65504`、`65000 -> 64992`、`1e-12 -> 0`、`1e-6 -> 1.01327896e-6`）。它把实测 bypass cells 复现到相对 `<=4.2e-9`（空间缩放/mip 滤波未建模，仅测均匀色块中心区域）。把 `texture_transfer(source_rgb)` 输入 `predict()` 后与实测 cells 的最大绝对误差为：配置 `4.68e-8`、语义 `5.12e-5`（最差组合 `combo_order`）、mask `1.10e-7`、边界 `7.74e-4` 绝对值（`60000` 量级 mask 输出相对 `1.2e-7`）、极端 `4.87e-7`、alpha 探针 `2.45e-8`、零 pivot 建模探针 `2.38e-7`。若不使用 half-float 转换，极端源输入残差可达 `0.01997`，因为 `>65504` 值会被纹理路径夹取。直接以实测 bypass 输入计算时，着色器模型自身在普通输出上误差 `~5e-6` 以内（大数值 mask 输出相对 `~1e-7`）。
- contrast 是围绕逐通道 `contrastPivot` 的幂曲线（不是 S 曲线）；`contrast=0` 严格恒等。非零 contrast 配零 pivot 是原生除零边界：真实边界渲染中该通道对所有有限输入（含负值与 HDR）都返回 `0`，因此 `contrast_scalar` 在此返回 0；这取代了早先的 `ValueError`，并与全部 24 个边界色块匹配到 `2.38e-7`。
- HSV 每次都会执行（包括中性默认值）并把 `S`、`V` clamp 到 `[0,1]`，因此 contrast/gain 产生的 1 以上或 0 以下中间值会像实测原生行为一样在 HSV 中被夹取/耦合。中性默认值在 `[0,1]` 输入上是恒等（bypass/neutral 差 `4.5e-8` 内）；在故意超出范围的边界/极端色板上，中性结果与 bypass 因原生 range/HSV/输出夹取而不同——这是着色器行为，从实测 bypass 输入可匹配，不是纹理误差。
- `gamma <= 0` 在 `<=1` 输入（含 `f=0`）上遵循 `max(gamma,1e-5)`。对 `f>1` 指数可能溢出：真实边界色板渲染返回有限的饱和基色（R 溢出时 `[1,0,0]`、G 溢出时 `[0,1,0]`；EXR 中没有 NaN/Inf），但该溢出规则**未建模**，对应 case 不纳入容差声明；`predict()` 现在对溢出现象抛出 `ValueError` 而不是返回 NaN。
- **Alpha 能力为 false：** `PxrColorCorrect` 不暴露 alpha/透明度/合成输入或输出（仅有 RGB-only `float3` 端口和标量 `resultR/G/B`）；真实 RGBA 纹理含 24 个 `0..1` 变化的 alpha 值时，逐 case RGB 保持恒定（`<=7e-9`），渲染输出在每个色块中心 alpha 均为 `1.0`（零 alpha 像素只出现在外圈 1 像素边框，来自 1 采样覆盖）。文件 `outAlpha` 不能连到 `inputRGB`/`emitColor`（类型不匹配）或不存在的 `inputAlpha`；它只能连到标量 `inputMask` 或 `PxrConstant.presence`（仅节点探针，不作为真实渲染 alpha 结论）。公开 `predict(..., alpha=...)` 拒绝非 `None` 的 alpha。
- 不支持 NaN/Inf 输入；非有限属性抛 `ValueError`。未知属性忽略。输出 R/G/B 标量端口、`inputMin==inputMax` 超出公式的边界行为与补偿节点均未建模。

## 8. 已接受验证汇总（本包重算）

`model` 列为模型预测，`observed` 为已接受渲染数据；误差为逐通道绝对误差，`通过` 指单 case `MaxAE <= 0.05`（历史行使用历史归档；RenderMan 行使用 `data/render/` 下真实 Maya 2027 数据）：

| 渲染器 | 数据集（角色） | case 通过/总 | MaxAE | 说明/标签 |
|---|---|---:|---:|---|
| Arnold | holdout validation_regular（独立） | 32/32 | 2.57e-5 | 全通过 |
| Arnold | holdout colorchecker（独立） | 32/32 | 2.52e-5 | 仅 24 patch，clean accepted |
| Arnold | stress hdr（独立） | 31/31 | 4.12e-4 | 最大来自 `gamma=0.25` 高 HDR 放大 |
| Arnold | stress negative（独立） | 31/31 | 1.13e-5 | saturation→hue 顺序判别 |
| Arnold | fit（拟合参考） | 206/206 | 3.14e-5 | 3 个 clean chunk 合计 |
| Redshift | holdout validation_regular（独立） | 32/32 | 3.90e-3 | 最大 `holdout_rs_01`（高 level 误差放大） |
| Redshift | stress negative（拟合规则） | 36/36 | 1.53e-3 | 边界反例闭合 |
| Redshift | stress hdr（拟合规则） | 33/36 | 22.56 | 3 个失败均为已知病态：legacy contrast=1 两个 + gamma=100 一个 |
| Redshift | fit extra 探针（拟合） | 8/8 | 2.94e-5 | 近中性/legacy 顺序/XSI 配对 |
| V-Ray | holdout validation_regular（独立） | 34/34 | 6.00e-5 | 最大 `holdout_vr_11` 高增益 |
| V-Ray | stress negative（拟合复核） | 43/43 | 1.27e-2 | 最大 `stress_vr_21` printer/power 端点 |
| V-Ray | fit extra 探针（拟合） | 18/20（两例仅零通道超阈） | 1.06（已知零通道） | 非零通道全部通过；`x_fstop_rgb_order`/`x_printer_rgb_order` 零输入通道 crosstalk 误差 1.06/0.65；`x_gain_sat_p1_offset_c2` 为已知饱和端点零通道 crosstalk，1.29e-4 |
| RenderMan | 配置对照 + 探针（真实 Maya 2027，应用 texture_transfer） | 3/3 | 4.68e-8 | 未做 half-float 转换为 `2.34e-4`；bypass/neutral/probe |
| RenderMan | 属性语义验证（真实） | 14/14 | 5.12e-5 | 最大 `combo_order`；未做 texture_transfer 为 `1.21e-3` |
| RenderMan | mask 与边界验证（真实） | 7/7 | 1.10e-7 | mask mix/invert、负 hue、`< 1` 输入的 gamma <= 0 |
| RenderMan | 负值/混合符号/HDR 边界（真实） | 17/17 | 7.74e-4 | `60000` 量级 mask 输出相对 `1.2e-7`；应用 texture_transfer |
| RenderMan | 极端 half-float 溢出/下溢（真实） | 3/3 | 4.87e-7 | `70000/1e6/1e10 -> 65504`、`1e-12 -> 0`；未做 texture_transfer 为 `0.01997` |
| RenderMan | 零 pivot 限制探针（真实） | 1/1 已建模 | 2.38e-7 | `contrast_zero_pivot`；`gamma_neg_zero_hdr` 实测有限基色但未建模（模型抛 ValueError） |
| RenderMan | RGBA alpha 纹理探针（真实） | 3/3 | 2.45e-8 | 变化的文件 alpha 被忽略；alpha 能力 false |

未纳入：V-Ray HDR stress（运行失败，无有效结果）；两个 ColorChecker split（质量审计 invalid，仅诊断）；已知坏的隔离拟合运行；RenderMan `gamma_neg_zero_hdr` 溢出 case 是真实实测数据，但因原生有限饱和规则未建模而不纳入模型容差声明。历史表数值由本包在只读归档数据上重算，仅作说明；RenderMan 数值由入库的真实验证 cells 重算。嵌入参考样本见 `reference_cases.json`。

独立的全方向研究（`data/render/cc_cross_*`，[CROSS_CONVERSION_zh.md](CROSS_CONVERSION_zh.md)）用这些前向模型仅在固定 130 色训练色板上拟合，预测存于单独的 `theory_training` 章节（72 条链接；basis `forward_model_prediction_on_training_palette_not_render_measurement`），不计入实测总数。其 216 条实测链接是真实 Maya 2027 渲染 cells，按同一 `MaxAE <= 0.05` 规则评分并由 `cc_lab.cross_validation` 独立回放；不以模型预测替代实测。

## 9. 测试与复现

```powershell
python -B -m unittest discover -s tests -p "test_models.py" -v
python -B -m unittest discover -s tests
```

- 测试仅使用 `unittest`；唯一的 skip 条件是 `numpy` 不可用（模型测试全部 skip）。`tests/test_cross_conversion.py` 另在可选 numpy 路径检查有界拟合输出与分离的理论 basis，而标准库全方向回放/校验与篡改测试不依赖 numpy。无需其它第三方依赖、无需归档目录、无需环境变量或 `sys.path` 修改。`tests/test_registry.py` 另通过临时配置验证仅预测渲染器、能力筛选与 alpha 分派；`tests/test_renderman.py` 另验证 RenderMan 配置、七个真实数据集、texture_transfer/零 pivot/溢出行为、alpha 能力、六方向转换映射、真实交叉渲染评分、相机校准辅助函数以及独立验证回放/导出与篡改 fail closed 检查。独立标准库校验命令为 `python -B -m cc_lab.renderman_validation`；replay/evidence 以 `--renderman` 显式追加，保留历史 152 条基线。12 方向交叉研究校验命令为 `python -B -m cc_lab.cross_validation`（篡改 fail-closed，无需归档/Maya/numpy）。
- `test_models.py` 覆盖：嵌入真实参考样本与逐 case 容差；公共 API 形状/错误/未知属性/alpha 限制；Arnold 阶段顺序与 mask/add/gain/contrast/alpha 忽略；Redshift updated/legacy 差异、XSI 休眠、binary16 量化、亮度上限、近中性塌缩、对比度曲线端点；V-Ray 模式隔离、mid<0 门控与 FLOOR、三套曝光单位、curve/幂/NaN/offset、rewire、hue/tint、隐式/显式 Alpha 及非法输入；RenderMan 逐通道 pivot 幂曲线 contrast、HSV 夹取、range、输出 clamp、mask mix/invert、零 pivot 返回 0、溢出 `ValueError`、texture_transfer half-float 饱和/舍入与非有限属性拒绝。
- 已另外验证：把 `cc_lab/models/` 与 `tests/test_models.py` 单独复制到不含归档数据的干净目录（无 `cc_lab/__init__.py` 也可作为 namespace package）后运行测试全部通过；模拟 `numpy` 不可用时全部 skip。

## 10. 文件清单

| 文件 | 作用 |
|---|---|
| `cc_lab/models/__init__.py` | `predict()` 入口与经注册表的渲染器能力/alpha 分派及校验 |
| `cc_lab/models/_common.py` | `(N,3)` 形状归一化 |
| `cc_lab/models/arnold.py` | `aiColorCorrect` 前向模型 |
| `cc_lab/models/redshift.py` | `RedshiftColorCorrection` 前向模型（含 binary16/增益/亮度上限） |
| `cc_lab/models/renderman.py` | `PxrColorCorrect` 前向模型（range/gamma/幂曲线 contrast/HSV/exposure/mask）与 `texture_transfer` half-float 纹理路径辅助函数 |
| `cc_lab/models/vray.py` | `VRayColorCorrection` 前向模型（Standard/Advanced/rewire） |
| `cc_lab/models/reference_cases.json` | 66 个已接受参考 case、132 个真实样本及整 case 容差（53 个历史 + 13 个 RenderMan） |
| `cc_lab/renderman_conversion.py` | RenderMan↔Arnold/Redshift/V-Ray 六方向参数转换公式与被拒/不可表示原因 |
| `cc_lab/renderman_validation.py` | 独立标准库 RenderMan 真实数据校验与交叉渲染评分回放；篡改 fail closed |
| `cc_lab/cross_conversion.py` | 全方向 12 组合场景、严格直接基线、仅训练色板有界拟合、冻结计划/case 生成器 |
| `cc_lab/cross_scoring.py` | 全方向真实渲染研究的标准库对照/指标聚合与评分回放 |
| `cc_lab/cross_validation.py` | 12 方向真实渲染研究的独立标准库校验/回放；篡改 fail closed |
| `cc_lab/registry.py` | 渲染器注册表加载、`predict`/alpha 能力查询与模型模块/函数解析 |
| `config/renderers/*.json` | 各渲染器能力、alpha 与模型注册 |
| `tests/test_models.py` | `unittest` 验证与行为测试 |
| `tests/test_renderman.py` | `unittest` RenderMan 配置、真实数据/模型校验与适配器辅助函数测试 |
| `tests/test_cross_conversion.py` | `unittest` 全方向场景/基线/拟合、400 色/patch 网格、相机校准与校验器篡改测试 |
| `tests/test_registry.py` | `unittest` 虚拟渲染器扩展与能力筛选测试 |
| `docs/MODELS_zh.md` | 本说明 |
