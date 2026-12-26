# 厂商说明与实测边界

[English](sources.md) | [简体中文](sources_zh.md)

资料用于提出可证伪的假设。页面描述不替代插件版本、Maya 实体值、渲染器输出及线性 EXR 的对比；文档与实测不一致时以可复现实验和原生查询为准。以下链接已核对并记录。

- [Maxon · Redshift for Maya · Color Correct](https://help.maxon.net/r3d/maya/en-us/Content/html/Color%2BCorrect.html) 说明 Gamma 的中性值为 1、Contrast 的中性值为 0.5。Hue 段落以 0 到 1 描述一周，但图例使用度；原生注册表与实测显示 `hue` 硬范围为 0–360，模型按度/360 旋转。页面没有为四种开关状态给出完整计算式，而实测显示 `updated` 与 `default`/legacy 在饱和度、`level` 语义与钳制上不同，不能互推；此外 `updatedMode` 声明默认 `0.0`，fresh 节点实读 `true`。
- [Autodesk · Maya 2024 · MtoA Color shaders](https://help.autodesk.com/cloudhelp/2024/ENU/AR-Maya/files/am-Arnold_for_Maya_User_Guide/shaders/arnold_for_maya_shaders_Color_shaders_html.html) 的 Color Correct 段提及参数顺序。不能把 Maya 属性枚举顺序、JSON 数组顺序等同于像素计算顺序；需用非交换组合检查，例如负输入或反相后 `S > 1` 的边界可判别 saturation 先于 hue，前向模型顺序由这类实测证据确定。
- [Chaos · V-Ray for Maya · VRayColorCorrection](https://docs.chaos.com/display/VMAYA/VRayColorCorrection) 说明通道重排、Standard 和 Advanced 调整，包含逐通道 Gamma、Base 及 Printer Lights。文档称每档点数对应亮度翻倍，但实测曝光因子为 Gain `value`、F-Stop `2**value`、Printer Lights `per**value`（`per=0` 恒为 0，`per<0` 仅整数指数有定义），并非恒定 2 倍；`adv_brightness=1` 对 Gain 中性，切到 F-Stop 或 Printer 而不改该值时原生按 `2**1` 或 `per**1` 计算。Standard 输出端 `max(z,0)` 且忽略 `adv_*`；`outColor` 声明默认 `[0.5,0.5,0.5]`，节点实读 `[0,0,0]`。
- [Chaos · V-Ray App SDK 节点索引](https://docs.chaos.com/vray_app_sdk/doc/nodejs_plugins/index.html) 可在 TexColorCorrect 节核对底层命名。Maya 插件 `VRayColorCorrection` 实际暴露的属性名、枚举与范围以现场查询为准，不能直接由 SDK 文档推出。
- [RenderMan · PxrColorCorrect](https://rmanwiki-28.pixar.com/space/REN28/1390226599/PxrColorCorrect) 与 [RenderMan 27 PxrColorCorrect](https://renderman.atlassian.net/wiki/spaces/REN27/pages/542223036/PxrColorCorrect) 说明 mask、输入/输出 range、gamma、contrast/pivot、RGB gain、HSV 乘数与 exposure stops；本机 Maya 2027/RfM 28.0 节点（`inputRGB -> resultRGB`）、真实默认值、输出端口与像素行为已用现场查询和真实 RIS 渲染核对。`inputMask`/`invertMask`/`mixMask` 组合与 HSV 夹取耦合取自安装的着色器逻辑并在真实 mask/组合 case 中确认。`data/render/` 下七个真实数据集另外验证了负值/HDR 与极端输入（真实纹理路径 = `texture_transfer` 建模的 half-float `+/-65504` 饱和/binary16 舍入，区别于着色器逻辑）、零 pivot 返回 0、原生 `gamma<=0` HDR 溢出有限饱和基色（未建模规则，模型抛 `ValueError`）、无 alpha/透明度端口（RGBA 变化 alpha 不改变 RGB/内部 alpha）以及六方向转换链接（42 条真实链接：34 mapped 通过/8 rejected 失败）。本机 NCR 许可有效且为非商业（`is_ncr_license=true`、非浮动）；已核实范围为隔离的本地合成非商业研究，真实日志无水印/授权/许可 checkout/abort 标记，但真实渲染日志/输出检查仍必需。
- [RenderMan 28 API · RixColorUtils.h source](https://renderman.pixar.com/resources/rman28/RixColorUtils_8h_source.html) 可作为 HSV/contrast/exposure/range 辅助公式与 `PxrColorCorrect` 颜色管线参考；安装的 OSO 内嵌 contrast/HSV 源码在若干处不同于独立 helper header（逐通道 pivot 幂曲线与 `transformc` HSV 夹取），因此入库模型遵循安装着色器逻辑与真实测量，而非仅凭 API 参考。

先验与新证据分别列出。此前 Redshift updated 到 V-Ray 的去饱和误差不能直接移作 Arnold 与 V-Ray 的对照数据。数学上相同的目标输出可供多条有向边复用，反向仍须按反向的原生输入、可选模式、可恢复信息和属性范围独立判定。
