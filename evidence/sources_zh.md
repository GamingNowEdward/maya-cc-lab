# 厂商说明与实测边界

[English](sources.md) | [简体中文](sources_zh.md)

资料用于提出可证伪的假设。页面描述不替代插件版本、Maya 实体值、渲染器输出及线性 EXR 的对比；文档与实测不一致时以可复现实验和原生查询为准。以下链接已核对并记录。

- [Maxon · Redshift for Maya · Color Correct](https://help.maxon.net/r3d/maya/en-us/Content/html/Color%2BCorrect.html) 说明 Gamma 的中性值为 1、Contrast 的中性值为 0.5。Hue 段落以 0 到 1 描述一周，但图例使用度；原生注册表与实测显示 `hue` 硬范围为 0–360，模型按度/360 旋转。页面没有为四种开关状态给出完整计算式，而实测显示 `updated` 与 `default`/legacy 在饱和度、`level` 语义与钳制上不同，不能互推；此外 `updatedMode` 声明默认 `0.0`，fresh 节点实读 `true`。
- [Autodesk · Maya 2024 · MtoA Color shaders](https://help.autodesk.com/cloudhelp/2024/ENU/AR-Maya/files/am-Arnold_for_Maya_User_Guide/shaders/arnold_for_maya_shaders_Color_shaders_html.html) 的 Color Correct 段提及参数顺序。不能把 Maya 属性枚举顺序、JSON 数组顺序等同于像素计算顺序；需用非交换组合检查，例如负输入或反相后 `S > 1` 的边界可判别 saturation 先于 hue，前向模型顺序由这类实测证据确定。
- [Chaos · V-Ray for Maya · VRayColorCorrection](https://docs.chaos.com/display/VMAYA/VRayColorCorrection) 说明通道重排、Standard 和 Advanced 调整，包含逐通道 Gamma、Base 及 Printer Lights。文档称每档点数对应亮度翻倍，但实测曝光因子为 Gain `value`、F-Stop `2**value`、Printer Lights `per**value`（`per=0` 恒为 0，`per<0` 仅整数指数有定义），并非恒定 2 倍；`adv_brightness=1` 对 Gain 中性，切到 F-Stop 或 Printer 而不改该值时原生按 `2**1` 或 `per**1` 计算。Standard 输出端 `max(z,0)` 且忽略 `adv_*`；`outColor` 声明默认 `[0.5,0.5,0.5]`，节点实读 `[0,0,0]`。
- [Chaos · V-Ray App SDK 节点索引](https://docs.chaos.com/vray_app_sdk/doc/nodejs_plugins/index.html) 可在 TexColorCorrect 节核对底层命名。Maya 插件 `VRayColorCorrection` 实际暴露的属性名、枚举与范围以现场查询为准，不能直接由 SDK 文档推出。

先验与新证据分别列出。此前 Redshift updated 到 V-Ray 的去饱和误差不能直接移作 Arnold 与 V-Ray 的对照数据。数学上相同的目标输出可供多条有向边复用，反向仍须按反向的原生输入、可选模式、可恢复信息和属性范围独立判定。
