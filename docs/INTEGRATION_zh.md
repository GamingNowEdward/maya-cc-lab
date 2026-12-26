# 渲染器配置与接入

[English](INTEGRATION.md) | [简体中文](INTEGRATION_zh.md)

本文说明渲染器定义如何注册、能力如何筛选工具，以及如何仅通过配置加一个 Maya 适配器和/或预测模型接入新渲染器，而无需修改核心模块。默认注册表为 [config/renderers.json](../config/renderers.json)；加载与能力查询位于 [cc_lab/registry.py](../cc_lab/registry.py)。现有渲染管线见 [RENDERING_zh.md](RENDERING_zh.md)，前向模型方程见 [MODELS_zh.md](MODELS_zh.md)。

## 1. 注册表布局

`config/renderers.json` 按顺序列出渲染器 ID，并指向每个渲染器的一个 JSON 规格文件：

```json
{
  "schema": "maya_cc_renderer_registry_v1",
  "render_data_dir": "data/render",
  "renderers": {
    "arnold": "renderers/arnold.json",
    "redshift": "renderers/redshift.json",
    "vray": "renderers/vray.json",
    "renderman": "renderers/renderman.json"
  }
}
```

- 渲染器配置路径相对于 `config/` 目录；`render_data_dir` 与各渲染器的 `cases_file` 相对于项目根目录（`config/` 的父目录）。绝对路径、`..` 路径穿越与反斜杠均被拒绝。
- 注册表键与各规格 `id` 必须为匹配 `[a-z0-9][a-z0-9_.-]{0,63}` 的小写形式；CLI 保留字 `all` 在键与 ID 中均被拒绝。内置前向模型调用保持既有大小写/空白归一化兼容性。
- 设置环境变量 `CC_LAB_RENDERERS_CONFIG` 为注册表 JSON 路径，可在新进程中加载替代配置（本地扩展与虚拟渲染器测试使用此机制）。`cc_lab.registry.load_registry(path)` 加载显式文件；`cc_lab.registry.clear_cache()` 清除缓存的注册表。
- 重复 JSON 键、非有限常量、未知能力键、重复 ID 与缺失必需字段均以 `RegistryError` fail closed。

## 2. 能力与筛选

每个渲染器规格声明布尔能力：

```json
"capabilities": {"render": true, "predict": true, "replay": true, "evidence": true}
```

| 能力 | 含义 | 使用方 |
|---|---|---|
| `render` | 支持离线规划、布局/提取、场景构建与 Maya 适配器 | `cc_lab.render` CLI 选项/dry-run/build、`cc_lab.render.specs`、`cc_lab.render.maya_build`、`cc_lab.render.extract` 布局校验 |
| `predict` | 已注册前向模型可调用函数 | `cc_lab.models.predict`、`cc_lab.models.SUPPORTED_RENDERERS` |
| `replay` | 渲染器 ID 被历史回放接受 | `cc_lab.replay` manifest/参考表校验 |
| `evidence` | 渲染器参与原生证据导出 | `tools/export_evidence.py` 原生注册表选择 |

默认注册表为 `arnold`、`redshift`、`vray` 启用全部四项能力，为 `renderman` 启用 `render` 与 `predict`（历史 `replay`/`evidence` 仍只覆盖三款历史 ID，因为不存在 RenderMan 的历史归档/原生注册表证据）。独立于这些历史能力，RenderMan 对 `data/render/` 下的真实 Maya 2027 文件提供显式 opt-in 验证/回放扩展（`python -B -m cc_lab.renderman_validation`、`cc_lab.replay --renderman`）与证据导出扩展（`tools/export_evidence.py --renderman`）；它们追加独立字段/文件，保留历史 152 条链接回放与五文件导出。仅渲染渲染器可只启用 `render`；仅预测渲染器可只启用 `predict`。`cc_lab.render.specs.RENDERERS` 与 `RENDERER_SPECS` 只暴露 `render` 条目；`cc_lab.models.SUPPORTED_RENDERERS` 只暴露 `predict` 条目。为保持历史范围，未声明 `replay` 或 `evidence` 的渲染器即使可渲染或可预测，也不进入这些历史流程。当活动注册表含可预测条目但没有任何具备 `render` 能力的渲染器时，`cc_lab.models.predict` 仍正常工作；`specs.make_plan("all")`、CLI 默认/all dry-run 与 `--build --renderer all` 会明确报错指出缺少渲染能力，且不写任何文件或目录。

## 3. 渲染器规格字段

每个 `config/renderers/<id>.json` 的 `schema` 为 `maya_cc_renderer_spec_v1`，`id` 与注册表键一致，并包含 `display_name`、`capabilities` 与 `alpha`：

- `alpha`：必需对象，含布尔 `supported` 与可选 `default` 字符串，用于描述隐式 alpha 约定（V-Ray：`{"supported": true, "default": "rec601_luma"}`；Arnold/Redshift/RenderMan：`{"supported": false}`）。对于不支持 alpha 的渲染器，`cc_lab.models.predict(..., alpha=...)` 拒绝非 `None` 的 alpha；对于支持 alpha 的渲染器，则将 alpha 转发给模型函数。
- 启用 `render` 时，规格必须提供 `plugin`、`cc_node`、`material_node`、`cc_input`、`cc_output`、`material_input`、`material_output`、`mode_priority`（模式开关写入顺序）、`neutral`、`probe`、`matched_semantics`、`experiment`、`cases_file` 与 `adapter`：
  - `experiment.cases` 恰好包含三个条目，kind 为 `bypass`、`neutral`、`probe`；每项含 `id`、`kind`、`role`（bypass/neutral 为 `control`，probe 为 `probe`）与 `note`。`cases_for_renderer()` 与 dry-run 计划使用这些配置 ID、角色与备注；`data/render/cases_<id>.json` 中的内置渲染用例文件使用相同 ID 与 attrs。默认 dry-run 与构建路径会强制校验配置用例与 `cases_file` 的归一化一致性（用例数量、ID/顺序、bypass 标志与属性键/值）；任何漂移都在构建写入前明确失败。显式 `--cases` 覆盖仍受支持用于自定义用例并跳过配置文件比较；配置与文件一致时默认结果保持不变。
  - `adapter` 为 `{"module": "..."}`，指定可导入的 Maya 适配器模块（见第 5 节）。
- 启用 `predict` 时，规格必须提供 `model` `{"module": "...", "function": "predict"}`，指定可导入的预测可调用函数；函数接受 `(rgb, attrs=None)`，或在支持 alpha 时接受 `(rgb, attrs=None, alpha=None)`，返回 `(N, 3)` 浮点数组。
- 启用 `evidence` 时，规格必须提供 `native_export` `{"attribute_count": N}`；原生节点类型取 `cc_node`，且必须已声明。`native_export` 计数必须与历史原生注册表导出一致。

默认规格保留历史节点名、插件与探针语义，并新增 RenderMan：

| 渲染器 | 插件 | CC 节点（输入 → 输出） | 材质节点（输入 → 输出） | 模式优先级 |
|---|---|---|---|---|
| `arnold` | `mtoa` | `aiColorCorrect`（`input` → `outColor`） | `aiFlat`（`color` → `outColor`） | 无 |
| `redshift` | `redshift4maya` | `RedshiftColorCorrection`（`input` → `outColor`） | `RedshiftMaterial`（`emission_color` → `outColor`） | `xsiMode`, `updatedMode` |
| `vray` | `vrayformaya` | `VRayColorCorrection`（`texture_map` → `outColor`） | `VRayLightMtl`（`color` → `outColor`） | `lightness_mode`, `adv_exposure_mode` |
| `renderman` | `RenderMan_for_Maya.py` | `PxrColorCorrect`（`inputRGB` → `resultRGB`） | `PxrConstant`（`emitColor` → `outColor`） | 无 |

## 4. 模型注册

独立数学模型仍位于 `cc_lab/models/arnold.py`、`redshift.py`、`renderman.py` 与 `vray.py`。`cc_lab/models/__init__.py` 不再硬编码渲染器表：它通过注册表解析渲染器 ID，检查 `predict` 能力与 alpha 支持，然后导入配置的模块并调用可调用函数。仅预测规格不需要节点字段或 Maya 适配器：

```json
{
  "schema": "maya_cc_renderer_spec_v1",
  "id": "my_predictor",
  "capabilities": {"predict": true},
  "alpha": {"supported": false},
  "model": {"module": "my_package.model", "function": "predict"}
}
```

模型函数自行拥有方程与属性默认值；配置控制注册、ID 解析、alpha 能力与能力筛选。`cc_lab/models/reference_cases.json` 中 Arnold/Redshift/V-Ray 的历史参考样本保持不变；为第四款模型追加了带明确来源标签的真实 RenderMan Maya 2027 验证 case。RenderMan 模块还导出非注册辅助函数 `texture_transfer` 用于 RfM half-float 文件纹理转换（供验证/模型检查使用），`cc_lab/renderman_conversion.py` 提供 RenderMan↔Arnold/Redshift/V-Ray 六方向参数转换公式/拒绝原因，而不改变 `predict()` 注册契约。

## 5. Maya 适配器注册

通用场景构建仍位于 `cc_lab/render/maya_build.py`；插件特有的 Maya 操作隔离到 [cc_lab/render/adapters/](../cc_lab/render/adapters/)。适配器模块必须可在不导入 Maya 的情况下导入（仅在构建期间调用的函数内部导入 `maya`），并定义：

- `create_material(cmds, key, spec) -> (material, input_attr, output_attr, readback)`：使用 `cmds.shadingNode` 创建配置的 `spec["material_node"]`，校验配置的材质端口并返回回读数据。
- `configure_renderer(cmds, mel, width, height) -> settings_report`：配置插件/渲染设置并返回构建报告字典；对暴露该原生属性的渲染器必须保留 `abortOnLicenseFail` 验证数据（RenderMan 没有该属性，改由 `license_report` 上报 RfM 许可有效性）。
- 可选 `prepare_scene(cmds, mel, report) -> None`：在场景节点之前执行插件初始化（Arnold `mtoa.core.createOptions` 与 imager 断开并设置 `report["arnold_imagers"]`）。
- 可选 `license_guard(settings_report) -> value`：默认读取 `settings_report["settings_readback"]["abortOnLicenseFail"]`；带嵌套守卫（Arnold）或非节点属性许可检查（RenderMan RfM 有效性）的适配器覆盖此函数。
- 可选 `license_report(settings_report) -> dict`：提供时其返回字典替换通用的两字段 `report["license_guard"]`，写入适配器专属许可证据并补充 `guard_passed`；RenderMan 用其记录许可类型/有效性而不虚构 `abortOnLicenseFail` 属性。适配器还可在 `settings_report` 中返回仅本地使用的 `render_environment` 与相机/设置回读；CLI 会把适配器的 `render_environment` 条目合并进构建结果供用户运行渲染。
- 正交相机校准：`cc_lab.render.adapters.common.calibrate_orthographic_cameras(cmds, mode, pixel_width, pixel_height)` 校验回读并返回非敏感记录；Arnold 使用 `film_fit_horizontal`（`filmFit=1`），Redshift 使用 `width_as_height`（把 `orthographicWidth` 按像素高度/宽度缩放），RenderMan 在自己的适配器内实现基于 film aperture 的调整。`build_report.json` 的 `renderer_settings.camera_adjustment` 记录应用值；atlas 宽高比与默认不同时交叉渲染需要此校准。

通用构建器从注册表查询规格与适配器，调用 `adapter.create_material`、`configure_renderer` 及可选 `prepare_scene`/`license_guard`/`license_report`，并保留历史公共包装名 `configure_arnold`、`configure_redshift`、`configure_vray`、`disconnect_arnold_imagers`、`create_unlit_material` 作为对适配器的薄委托。CLI 构建入口通过 `--maya-version` 支持 Maya 2024（默认）与 2027：按版本限定解析 Windows 的 `mayapy.exe`/`Render.exe`、默认 `Documents/maya/<版本>/Maya.env`、隔离 `profile/<版本>` 与 Arnold `maya<版本>/bin/oiiotool.exe`（保留显式 `--mayapy`、`--render-exe`、`--maya-env`、`--no-maya-env` 与 `--oiio` 覆盖，无跨版本回退），默认复制版本匹配的本机 `Maya.env` 准备隔离 profile（保护源文件与已有 profile），在 builder 启动时校验实际 Maya 版本并记录目标/实际版本，为后续用户运行 `Render.exe` 暴露带版本的命令与 `render_environment`，把命令输出前缀统一为正斜杠，并设置帧命名 globals 使所有渲染器输出 `prefix.0001.exr`；见 [RENDERING_zh.md](RENDERING_zh.md)。

## 6. 添加渲染器

1. 添加 `config/renderers/<id>.json`，包含 `id`、`capabilities`、`alpha`，以及带 `adapter` 的渲染字段或带 `model` 的预测字段（或两者兼有）。启用渲染时在 `data/render/` 下添加 `cases_file`。
2. 在 `config/renderers.json` 中注册该 ID 并保持顺序。
3. 若启用 `render`：添加实现第 5 节接口的可导入适配器模块。若启用 `predict`：添加接受 `(rgb, attrs=None[, alpha=None])` 并返回 `(N, 3)` 结果的可导入模型模块/函数。
4. 除非该渲染器具有匹配的历史证据与原生注册表数据，否则保持 `replay` 与 `evidence` 为关闭；启用 `evidence` 必须提供 `native_export.attribute_count`。
5. 运行 `python -B -m unittest discover -s tests` 验证（含 `tests/test_registry.py` 的虚拟渲染器夹具），并确认 dry-run 输出、能力筛选与错误路径符合预期。

## 7. 兼容性与边界

- 公共入口保持名称与返回结构：`cc_lab.render.RENDERERS`、`cc_lab.render.RENDERER_SPECS`、`cases_for_renderer`、`make_plan`、`cc_lab.models.predict`、`cc_lab.models.SUPPORTED_RENDERERS`、`cc_lab.replay.replay` 与 `cc_lab.score.score_fixture`。
- 默认 dry-run 计划、replay 汇总、评分报告、模型参考容差、curated 数据文件与导出证据在结构和语义上与扩展前行为兼容（默认 dry-run 计划新增版本元数据字段 `maya_version`/`maya_tools` 与带版本命令，并在三款历史渲染器之外包含已配置的 RenderMan）；默认注册表保留三款历史渲染器规格/探针/对照语义，并新增具备 render+predict 能力的 RenderMan。`make_plan` 与 profile 辅助函数保持旧式默认 2024 签名与返回结构。
- Replay 的 manifest/状态/数据集常量与证据导出的源路径/基线/计数仍是历史范围；能力筛选只收窄可接受/可导出的渲染器 ID。在没有匹配证据时不要把任意非历史 ID 加入 replay/evidence；RenderMan 保持不进入历史 replay/evidence，其独立的 Maya 2027 验证数据位于 `data/render/`，由独立 opt-in 验证/回放/导出扩展服务（`--renderman` 标志追加独立字段/文件，不触碰历史 152 条链接输出）。RenderMan 真实 alpha 能力为 false（真实 RGBA 探针与节点 schema 记录在 `renderman_maya2027_alpha_capability.json`），渲染器专属相机校准通过 `camera_adjustment` 构建元数据校验。
- 本工具不会自行启动 Maya 或渲染器；真实构建仍使用用户可控的按版本限定 `mayapy`（按 `--maya-version` 从本地安装自动解析或显式 `--mayapy` 覆盖）与隔离 profile，见 [RENDERING_zh.md](RENDERING_zh.md)。
