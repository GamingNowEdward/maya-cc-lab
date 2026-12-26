# Maya 2024/2027 CC 渲染实验工具（便携版）

[English](RENDERING.md) | [简体中文](RENDERING_zh.md)

本目录是 `maya-cc-lab` 中面向复现的轻量渲染实验工具：**默认零写入 dry-run**，可在没有 Maya、渲染器、OIIO 或网络的全新克隆中运行；只有提供本地 `mayapy` 和输出目录时才会构建场景。目标 Maya 版本通过 `--maya-version 2024|2027` 选择，默认 `2024`；工具与 profile 路径仅按请求版本解析，绝不回退到另一版本安装。工具不启动 Maya GUI、不启动 `Render.exe` 或其他渲染器、不自动安装任何组件、不读取或改写用户打开的 Maya 会话，也不依赖历史归档目录。

渲染器 ID、插件、CC/材质节点输入输出、模式开关顺序、中性/探针用例与实验备注由 [config/renderers.json](../config/renderers.json) 与 `config/renderers/*.json` 经 [cc_lab/registry.py](../cc_lab/registry.py) 加载；插件特有的 Maya 操作隔离在 [cc_lab/render/adapters/](../cc_lab/render/adapters/)。只有声明 `render` 能力的渲染器会出现在 CLI 选项与 dry-run/构建计划中；扩展规则见 [INTEGRATION_zh.md](INTEGRATION_zh.md)。若注册表仅含 `predict` 能力条目，`cc_lab.models.predict` 仍正常工作，但 `specs.make_plan("all")`、默认/all dry-run 与 `--build --renderer all` 会明确失败且不写任何文件或目录；注册表键/ID 必须小写且 `all` 为保留字。

## 1. 当前状态与边界

- **已离线测试**：纯 Python dry-run 计划、用例与元数据校验、24 点合成纹理 EXR（RGB/RGBA）读写、布局与中心裁剪、无 OIIO 的未压缩 float EXR 提取、路径安全与异常输入保护；通过虚拟渲染器夹具验证配置驱动的渲染器扩展与能力筛选；通过 `tests/test_renderman.py` 验证 RenderMan 配置、适配器导入/辅助函数、相机校准辅助函数、七个真实 Maya 2027 验证数据集/模型一致性、alpha 能力、六方向转换映射、真实交叉渲染评分与独立验证回放/导出篡改检查；通过离线夹具验证 Maya `2024`/`2027` 版本解析与按版本限定的 Windows 路径解析（`mayapy.exe`、`Render.exe`、`Documents/maya/<版本>/Maya.env`、隔离 `profile/<版本>` 与 Arnold `maya<版本>/bin/oiiotool.exe`）、显式工具覆盖、无跨版本静默回退、运行时版本校验、隔离 profile 的 `Maya.env` 复制/覆盖/禁用/保护与 Windows 正斜杠路径统一；测试命令见第 8 节。
- **需本地显式执行（不在自动测试内）**：真实 Maya/mayapy 场景构建、Redshift/V-Ray/Arnold/RenderMan 实际渲染、OIIO 可执行文件调用和真实 EXR 读取、Arnold 官方 Render Sequence 不由本仓库单元测试启动；下文真实流程是给本地环境使用的可执行路线与历史结论，以及本地 RenderMan/边界/极端/限制/alpha 与六方向交叉渲染验证记录。可用性取决于本地插件安装、许可与环境；失败、水印、日志报错或未产出文件的渲染均拒绝，且不计为有效证据（含相机校准前被丢弃的 Arnold/Redshift 交叉 atlas 探索渲染）。
- 历史结论只来自只读归档研究，不执行旧脚本；本工具重写为可读的小模块，不复用旧的脆弱启动器。

## 2. 默认 dry-run（无需 Maya）

```powershell
python -B -m cc_lab.render --help
python -B -m cc_lab.render
python -B -m cc_lab.render --renderer redshift --json
python -B -m cc_lab.render --maya-version 2027 --renderer vray --json
python -B -m cc_lab.render --maya-version 2027 --renderer renderman --json
```

默认 `--dry-run` 且 `--renderer all`，只打印计划、不写任何文件。`--maya-version` 选择 `2024`（默认）或 `2027`；未显式给出的工具路径只在请求版本的 Windows 安装内自动解析（例如 `<ProgramFiles>\Autodesk\Maya<版本>\bin\mayapy.exe`、`...\bin\Render.exe` 与 `<ProgramFiles>\Autodesk\Arnold\maya<版本>\bin\oiiotool.exe`），显式 `--mayapy`/`--render-exe`/`--oiio` 覆盖保持原样，缺失工具使用带版本的占位符而非另一 Maya 版本。JSON 计划记录 `maya_version`、`maya_tools` 解析元数据、各渲染器/布局的 `maya_version` 与带版本的命令。它展示已配置的原生 CC 节点的匹配探针与真实对照（当前四个；表格由 `config/renderers/*.json` 定义；未声明 `render` 能力的渲染器被排除）：

| 渲染器 | 原生 CC 节点 | 纯发射材质 | 端口（CC 输入/输出；材质输入/输出） | 模式开关（必须先写） |
|---|---|---|---|---|
| Arnold (`mtoa`) | `aiColorCorrect` | `aiFlat` | `input -> outColor`；`color -> outColor` | 无 |
| Redshift (`redshift4maya`) | `RedshiftColorCorrection` | `RedshiftMaterial` | `input -> outColor`；`emission_color -> outColor` | `xsiMode`, `updatedMode` |
| V-Ray (`vrayformaya`) | `VRayColorCorrection` | `VRayLightMtl` | `texture_map -> outColor`；`color -> outColor` | `lightness_mode`, `adv_exposure_mode` |
| RenderMan (`RenderMan_for_Maya.py`) | `PxrColorCorrect` | `PxrConstant` | `inputRGB -> resultRGB`；`emitColor -> outColor` | 无 |

每个渲染器在各自 `experiment.cases` 中配置 3 个用例（默认 ID 为 `bypass`、`neutral`、`sat_0p7_level_2`），网格为 3 个 `256x160` tile（默认算法最小面积网格 `1x3`，atlas `256x480`），每个 tile 包含 6x4 共 24 个合成色块：

1. `bypass`：**真实 bypass 对照**，不创建 CC 节点，直接 `cc_texture.outColor -> 材质输入`。
2. `neutral`：**原生 CC 中性对照**，通过 `maya.cmds.shadingNode` 创建原生 CC 节点并写入恒等参数，回读全部写入属性。
3. `sat_0p7_level_2`：**匹配 S=.7 L2 纯探针**，只用原生 CC 节点，不加任何补偿/辅助节点。匹配含义：
   - Arnold：`saturation=0.7`、`exposure=1.0`（+1 EV = 线性 x2 = L2）。
   - Redshift：`xsiMode=false, updatedMode=true` 先行，`level=2.0`（L2）、`saturation=0.7`；其余显式中性参数 `gamma=1.0, contrast=0.5, hue=0.0`。
   - V-Ray：`lightness_mode=1, adv_exposure_mode=0` 先行，`adv_brightness=2.0`（L2）；V-Ray 的 `saturation` 是偏移语义，`-0.3` 对应 S=.7（`0.0` 为恒等，`-1.0` 为灰度）。
   - RenderMan：`hsv=[0.0, 0.7, 1.0]`（HSV saturation 乘数 0.7）与 `exposure=1.0`（+1 stop = 线性 2 倍 = L2）。

`neutral` 的完整显式参数见 `data/render/cases_<renderer>.json` 与各渲染器 JSON 配置。所有 shader/texture 节点（`file`、`place2dTexture`、纯发射材质、CC 节点）都通过 `maya.cmds` 的 `shadingNode`（`maya.cmds.shadingNode`）创建；没有补偿节点、没有用 `createNode` 创建 shader/texture。写 CC 属性后逐项回读校验，模式开关按上表顺序先写；文件颜色空间显式设为 `ACEScg` 且忽略文件名颜色规则，场景渲染空间设为 `ACEScg`。

## 3. 合成场景与用例文件

- `data/render/cases_arnold.json`、`cases_redshift.json`、`cases_vray.json`、`cases_renderman.json`：四种渲染器的 `<id, attrs>` / `<id, bypass:true>` 用例，顺序固定为 `bypass`、`neutral`、`sat_0p7_level_2`。现有 `config/renderers/<id>.json` 通过 `cases_file` 指向这些文件，并在 `neutral`、`probe`、`experiment.cases` 中提供一致的 ID/角色/备注。默认 dry-run 与构建路径强制校验配置用例与 `cases_file` 的归一化一致性（数量、ID/顺序、bypass 标志与属性键/值）；任何漂移均在构建写入前明确失败。显式 `--cases` 覆盖仍受支持用于自定义用例并跳过该配置/文件比较。
- `data/render/synthetic_cc24.json`：确定性 6x4 合成 ACEScg 线性色块表（24 个 RGB，含彩色与中性色），不是某一外部 ColorChecker 资产；`center_fraction=0.4`，每个色块 40px，合成纹理为 `240x160` float EXR。
- 显式 patch 数量色板：`validate_texture_meta` 接受带显式 `patch_count == cols*rows`（最多 4096 色块）与任意 `patch_px` 的 `synthetic_cc_palette_v1` 元数据；没有 `patch_count` 的旧元数据仍严格要求 24 色块。`build_layout` 与 `extract` 传递 `patch_grid.patch_count` 与 `patch_count_per_case`；全方向研究色板使用 130/400/64/64 色块并渲染 24-case 6×4 atlas（400 色留出为 2400×1600，64 色压力集为 960×640）。见 [CROSS_CONVERSION_zh.md](CROSS_CONVERSION_zh.md)。
- `data/render/renderman_maya2027_*.json`：真实 RenderMan 验证/交叉渲染数据（见第 5 节与 [DATA_zh.md](DATA_zh.md)）；它们属于输入/证据，而不是 dry-run 的用例。其他真实渲染用例文件包括 `cases_renderman_boundary.json`（17 个负值/混合符号/HDR case，配 `renderman_maya2027_boundary_palette.json`）、`cases_renderman_extreme.json`（3 个 half-float 溢出/下溢 case，配 `renderman_maya2027_extreme_palette.json`）、`cases_renderman_limit_probe.json`（4 个溢出/零 pivot case，使用边界色板）、`cases_renderman_alpha.json`（3 个 case，配 RGBA `renderman_maya2027_alpha_palette.json`），以及六方向转换渲染用的 `cases_renderman_mapping.json` / `cases_arnold_mapping.json` / `cases_redshift_mapping.json` / `cases_vray_mapping.json`；通过显式 `--cases` 和（自定义色板时）`--texture-meta` 传入。
- 纹理由 `cc_lab/render/exr_io.py` **纯标准库写出未压缩 32-bit float OpenEXR**（当色板元数据含 `alphas` 时为 RGB 或 RGBA），带 ACEScg chromaticities 元数据；不需要外部客户资产或 OIIO 生成输入纹理。
- 每个 tile 使用独立的纯发射材质和（探针/中性用例）独立原生 CC 节点；所有 tile 共享一个 `file` 节点、一个 `place2dTexture` 和同一张合成纹理；正交相机 `cc_ortho`（shape `cc_orthoShape`）只渲染自己的网格，每个 tile 的像素区域写入 `layout.json`；布局同时记录目标 `maya_version`。

## 4. 真实构建场景（按版本自动解析或显式覆盖 + 隔离 profile）

推荐直接使用主 CLI 的显式构建模式。`--maya-version` 选择 `2024`（默认）或 `2027`。未显式覆盖时，`mayapy.exe` 仅从 `<ProgramFiles>\Autodesk\Maya<maya-version>\bin\mayapy.exe` 自动解析；同样按版本限定的还有 `Render.exe`、默认 `Documents/maya/<maya-version>/Maya.env`、隔离 `profile/<maya-version>` 目录以及 Arnold 的 `maya<maya-version>\bin\oiiotool.exe`，绝不回退到另一 Maya 版本。显式 `--mayapy`、`--render-exe`、`--maya-env`/`--no-maya-env` 与 `--oiio` 覆盖继续受支持。CLI 会校验输入与输出路径、在输出目录内生成合成纹理、准备隔离的 `profile/<maya-version>` 与 `tmp/`、默认把版本匹配的本机 `Maya.env` 复制到隔离 profile、设置 `MAYA_APP_DIR/TEMP/TMP`、校验实际运行的 Maya 主版本与目标一致后构建场景：

```powershell
# 默认 Maya 2024（保留旧工作流的显式 --mayapy 覆盖）
python -B -m cc_lab.render --build --renderer redshift `
  --mayapy "<Maya2024>/bin/mayapy.exe" `
  --out-dir "outputs/render/redshift_run"

# Maya 2027 使用按版本自动解析（需要时可用 --mayapy 覆盖）
python -B -m cc_lab.render --build --maya-version 2027 --renderer vray `
  --out-dir "outputs/render/vray_2027_run"

# RenderMan Maya 2027 (RfM 28.0)；运行 Render.exe 时使用构建结果的 render_environment
python -B -m cc_lab.render --build --maya-version 2027 --renderer renderman `
  --out-dir "outputs/render/renderman_2027_run"
```

- 一次只构建一个渲染器时输出目录直接使用 `--out-dir`；`--renderer all --build` 会在 `--out-dir` 下为所有具备 `render` 能力的渲染器分别建立 `arnold/`、`redshift/`、`vray/`、`renderman/` 子目录。
- 输出位置仅允许：仓库内被忽略的 `outputs/` 下，或仓库外由调用者指定的临时目录。工具拒绝写入源码树、`.git` 或任意已有目标文件（不覆盖已有 `scene.ma`、`layout.json`、`build_report.json`、`synthetic_cc24.exr`、`build.log`）。
- **按版本的 Maya.env profile 处理**：默认把本机 `Documents/maya/<maya-version>/Maya.env` 逐字节复制到 `<out-dir>/profile/<maya-version>/Maya.env`（源文件只读且永不修改）。可用 `--maya-env <path>` 复制指定的本地 `Maya.env`，或用 `--no-maya-env` 禁用复制并保持隔离 profile 原样。复制模式拒绝复用已存在的隔离 `profile` 目录，且永不覆盖已有 profile `Maya.env`；禁用模式保留已有 profile 文件不变。默认或显式 `Maya.env` 缺失时在预检阶段明确报错并提示 `--maya-env`/`--no-maya-env`；缺少 `Documents/maya/2027/Maya.env` 时绝不回退到 2024 文件。文件内容绝不写入标准输出/错误、构建日志、结果 JSON、版本库或正式数据；JSON 仅记录非敏感元数据（`mode`、`copied`、`bytes`、`existing_preserved`）。构建结果同时暴露 `maya_version`、`actual_maya_version`、`maya_version_verified`、`mayapy_source`、`profile_version_dir`、`isolated_profile` 与 `render_environment`，供后续用户渲染使用。
- CLI 打印的示例 build/render/extract 命令包含 `--maya-version <版本>`、按版本解析的工具路径与正斜杠输出前缀；`--render-exe` 与 `--oiio` 覆盖按原样写入。
- 如果插件按名称加载失败，可显式传入插件文件：`--plugin-path "<path-to-plugin>"`；源码中没有硬编码的工作站路径。复制到隔离 profile 的本机 `Maya.env` 提供 Redshift 等插件所需的本地插件与依赖路径。
- 成功后输出 `scene.ma`、`layout.json`（后续 24 点提取的显式 metadata，含目标 `maya_version`）、`build_report.json`（目标与实际 Maya 版本、插件、ACEScg 前后回读、`file` 节点回读、每个 tile 的 CC 属性写入顺序/请求值/回读值/校验结果、连接检查、渲染设置、`abortOnLicenseFail` 守卫等）及 `build.log`。
- 也可以把 `cc_lab/render/maya_build.py` 作为显式 Maya 脚本手动交给隔离环境中的 `mayapy -B` 执行：必须自行提供显式 `--renderer`、`--maya-version`、`--cases`、`--texture`（ACEScg float EXR）、`--texture-meta`、`--out-dir`，并把 `MAYA_APP_DIR` 指向输出目录内已存在且包含匹配 `<maya-version>` 目录的隔离 profile 根目录（旧式直接传入版本目录的行为仍兼容）；否则脚本拒绝运行。推荐使用上面的 CLI 生成纹理、目录与含本机 `Maya.env` 副本的隔离 profile 以加载本地插件依赖；独立手动执行需要调用者自备隔离 profile。

场景构建设置要点（与历史实现保持同名原生属性和回读；插件特有部分位于 `cc_lab/render/adapters/`）：

- Maya 2024 或 2027 standalone（由 `--maya-version` 选择），新场景内配置 OCIO `ACEScg`（`cmEnabled=True`、`renderingSpaceName="ACEScg"`，要求 `ACEScg` 在可用 input space 中），`file.colorSpace="ACEScg"`、`ignoreColorSpaceFileRules=True`。
- **启动时版本校验**：standalone 初始化后、任何场景改动前，`maya_build.py` 比较实际运行的 `cmds.about(version=True)` 主版本与目标版本；任何不一致（例如使用 2024 `mayapy` 搭配 `--maya-version 2027`）都会明确报错中止，并在错误报告中记录 `target_maya_version`/`actual_maya_version`/`maya_version_verified=false`。成功构建记录 `target_maya_version`、`actual_maya_version`、`maya_version_verified=true`，以及 `environment.maya_version`/`maya_version_target`/`maya_version_major`/`maya_version_match`；CLI 在判定构建成功前还会独立复核报告中的实际版本与目标一致。
- 32-bit float 线性 EXR，关闭降噪/色调映射/后处理/自动曝光；Arnold 断开 `defaultArnoldRenderOptions.imagers` 并设 `ignoreImagers=True`（若属性存在），`defaultArnoldDriver.aiTranslator="exr"`、`halfPrecision=False`、`colorManagement=0`（Raw，若存在）；Redshift/V-Ray 使用各自设置节点并回读；RenderMan 配置 `rmanGlobals`（RIS CPU `renderVariant="ris"`、最小/最大采样 1、`ri_pixelVariance=0.0`、关闭 OCIO、`imageOutputDir`/`imageFileFormat`）与 `d_openexr` display driver（32-bit float `exrpixeltype="float"`、`zip` 压缩、RGBA、`asrgba=true`、scanline）。任意 atlas 宽高比需要**正交相机校准**：Arnold 设置 Horizontal film fit（`filmFit=1`，逻辑 `orthographicWidth` 变为水平范围）；Redshift 在竖版 atlas（高 > 宽）中把数值 `orthographicWidth` 解释为垂直范围，在横版/方版 atlas 中解释为水平宽度，因此适配器仅在 `pixel_height > pixel_width` 时按 `pixel_height / pixel_width` 缩放，横版/方版保留逻辑宽度并维持 Fill fit；RenderMan 的 RfM 通过 film aperture 投影逻辑 `orthographicWidth`，故适配器设置 `filmFit=1` 且 `orthographicWidth = logicalWidth * horizontalFilmAperture / 2`；V-Ray 保持通用相机。所有适配器调整均回读校验并记录在 `build_report.json` 的 `renderer_settings.camera_adjustment`（显示像素回归最初暴露 Arnold 512x640 与 Redshift 256x1120 交叉 atlas 的缩放/错位；重新校准构建后 bypass 对色板误差 Arnold `<=4.2e-8`、Redshift `<=1.31e-4`）。
- 保存场景前设置并回读通用帧扩展命名 globals `defaultRenderGlobals.putFrameBeforeExt=True`、`useFrameExt=True`、`outFormatControl=0`，使 Arnold/V-Ray/Redshift 一致输出 `prefix.0001.exr`；构建报告记录 `frame_naming` 回读值。RenderMan 的 RfM 显示路径由 `-im`/`rmanGlobals` 控制（见第 5 节）。
- `abortOnLicenseFail=True` 对所有适用的原生设置写入并回读校验；Arnold 的 `skipLicenseCheck`/`skip_license_check` 若存在则只读检查，任何为真的值直接使构建失败，**从不把它们设为开启**。RenderMan for Maya 28.0 没有原生 `abortOnLicenseFail` 属性；其适配器通过 `license_guard`/`license_report` 记录 RfM 报告的许可有效性与类型，并在许可无效或浮动许可不可连接时拒绝构建；真实渲染仍需第 5 节的 `Render.exe` 日志/输出检查。
- 所有场景改动只发生在新建的隔离 standalone 进程中；`maya_build.py` 拒绝在已有 Maya 会话（`maya.cmds` 已加载或非 batch 模式）中执行，永远不应对用户正在使用的 Maya 会话运行这些脚本。

## 5. 本地渲染与许可

CLI **不会**启动渲染器。构建输出会打印可直接在本地执行的命令；dry-run 中未解析的占位符带明确版本，可替换为显式本地工具覆盖：

```powershell
# 示例：Maya 2027 使用按版本解析的 Render.exe；先应用 render_environment
& "<ProgramFiles>\Autodesk\Maya2027\bin\Render.exe" -r vray -cam cc_orthoShape `
  -s 1 -e 1 -im "<out-dir>/render/vray_raw" "<out-dir>/scene.ma"

# 示例：Maya 2024 非 Arnold 或 Arnold 批处理授权可用时
& "<Maya2024>/bin/Render.exe" -r redshift -cam cc_orthoShape `
  -s 1 -e 1 -im "<out-dir>/render/redshift_raw" "<out-dir>/scene.ma"
```

- **渲染时使用隔离 profile**：运行 `Render.exe` 前先应用构建结果中的 `render_environment` 路径（`MAYA_APP_DIR=<out-dir>/profile`、`TEMP`/`TMP`/`TMPDIR=<out-dir>/tmp`、`MAYA_PROJECTS_DIR=<out-dir>/project`；对 RenderMan，适配器还会加入指向本机已安装 RfM `etc`、`plug-ins` 与 `scripts/rfm2` 目录的 `MAYA_RENDER_DESC_PATH` 与 `MAYA_PLUG_IN_PATH`，使 `Render.exe -r renderman` 能解析渲染器描述与场景所需插件），使匹配的 Maya 2024/2027 安装使用含 `profile/<maya-version>/Maya.env` 副本的隔离 profile。使用版本匹配的 `Render.exe`（构建结果的 `commands.render_batch[0]` 或显式 `--render-exe` 覆盖）；不要因为本机装有另一版本就改用不同 Maya 版本。不要修改本机 `Maya.env`，也不要把其内容写入日志或报告。
- **命令输出前缀保持正斜杠**：`specs.make_plan` 会把 Windows `out_dir` 统一转为 POSIX 正斜杠，CLI 构建命令也使用正斜杠前缀与场景路径。`-im` 必须使用正斜杠而非 Windows 反斜杠；`-im` 中的反斜杠可能在 Arnold/mayabatch 触发 `unterminated string literal` 并破坏输出前缀/文件名。
- 相机的实际 shape 名以 `layout.json` 的 `camera.shape` 为准（新构建场景通常为 `cc_orthoShape1`，dry-run 占位计划为 `cc_orthoShape`）。
- `-im` 指向 `<out-dir>/render/<renderer>_raw`；设置帧命名 globals 后预期输出为 `<out-dir>/render/<renderer>_raw.0001.exr`（若存在渲染器特有帧后缀则以实际为准）。RenderMan 是精确路径例外：RfM 把 `-im` 映射为 `-imageFile`，并把实际 32-bit float EXR 写到 `-im` 指定的精确路径（例如 `<out-dir>/render/renderman_raw`，不追加帧号/扩展名）；提取时传入这个实际文件。适配器仍配置并记录 `imageOutputDir`/`imageFileFormat` 回退格式（`<prefix>.<f4>.<ext>`）于 `build_report.json`。
- 渲染后先检查日志，若出现 `watermark`、`failed authorization`、`could not checkout a license`、`aborting render` 等标记，应拒绝该输出而不是当作有效像素。不得通过关闭许可检查、跳过授权、使用破解/自动点击或保留水印结果来“通过”。
- 本工具不附带也不分发 Maya、Arnold/Redshift/V-Ray/RenderMan 插件、OIIO 或任何厂商插件文件；这些外部软件及其许可由使用者本地安装并受各自条款约束。场景构建中禁止使用补偿/辅助节点模拟 CC；`abortOnLicenseFail=True` 与未开启的许可跳过属性都只读/回读校验，不关闭任何许可检查（RenderMan 无该原生属性，使用 RfM 许可有效性回读与真实渲染日志检查）。

### Arnold 与官方 Render Sequence

历史只读研究记录表明：在部分环境中，标准批处理 `Render.exe` 渲染 Arnold 会出现 RLM 授权失败/水印；而在具备有效许可的完整 Maya 2024 会话内，通过 Maya **官方 Render Sequence**（`RenderSequence`命令/菜单）可以干净地渲染同一合成场景。该结论是本工具未重新 live 测试的历史经验，具体可用性取决于本地 Arnold 许可状态。同一官方 Render Sequence 路线适用于所选目标 Maya 版本（`2024` 或 `2027`）。

如果本地 Arnold 批处理因授权失败中止，建议路线：

1. 按第 4 节由隔离的匹配版本 `mayapy` 构建 Arnold 场景（`scene.ma`、`layout.json`、`build_report.json`），确认报告中 `abortOnLicenseFail` 为真、目标/实际 Maya 版本匹配、驱动为 32-bit EXR + Raw、`imagers` 已断开且 `ignoreImagers` 为真、颜色管理为 `ACEScg`。
2. 在本地与构建目标版本匹配的 Maya（`2024` 或 `2027`）中打开该场景，使用**官方 Render Sequence**功能（官方选项保持 `renderSequenceIgnoreLocalOverrides=0`，不启用本地 Render Setup 覆盖），输出目录设为本次实验的输出/临时目录。只对构建出的合成场景、帧 1、单帧输出操作。
3. 保持 `abortOnLicenseFail=True`，不要禁用/绕过任何许可检查（`skipLicenseCheck`、`skip_license_check` 保持不存在或为 FALSE）；不要接受带水印、授权失败或中止日志的输出。
4. 渲染后确认输出为单个 32-bit float EXR、分辨率为 `256x480`、日志无致命许可/水印标记、官方输出记录包含 `Sequence rendering completed`，再用第 6 节提取。

`maya_build.py` 只负责构建场景，不自动启动完整 Maya、不驱动 GUI、不修改用户 Maya 会话。官方 Render Sequence 的隐藏/自动启动细节易受环境与许可影响，本仓库不打包脆弱的 GUI 自动化，把这一步留给用户本地 Maya 官方流程。

### RenderMan 28.0 on Maya 2027（本地实测）

在本机 Maya 2027 / RenderMan for Maya 28.0（`28.0 @ 2437931`）环境中，使用隔离 profile 与构建结果 `render_environment` 实测了真实 RfM 渲染：

1. **许可范围已核实：** RfM 报告有效的 `non-commercial`（NCR）节点锁定许可（`license_valid=true`、`is_ncr_license=true`、`is_floating=false`、`can_connect=true`、`rman_version=28.0`）；特性探针报告 `PhotoRealistic-RenderMan` 与 `RPS-XPU` 可用、`RPS-Stylized` 不可用。没有原生 `abortOnLicenseFail` 属性。所有渲染都是隔离的本地合成色板非商业研究实验；不做商业使用、许可绕过或 RenderMan 软件/资产再分发，也不把许可文件/内容读入数据。真实 `Render.exe` 日志已检查 watermark、authorization failure、license checkout 与 abort 标记（均未出现）。
2. **配置对照/探针：** `cc_lab.render --build --maya-version 2027 --renderer renderman --out-dir <dir>` 生成 `scene.ma`/`layout.json`/`build_report.json`：实际 Maya 2027 校验通过、RIS CPU（`renderVariant="ris"`）、1 采样、pixel variance 0、ACEScg、`d_openexr` float EXR、正交 screen width 校准为 4.0。应用 `render_environment`（含适配器 `MAYA_RENDER_DESC_PATH`/`MAYA_PLUG_IN_PATH`），执行 `Render.exe -r renderman -cam <shape> -s 1 -e 1 -im <dir>/render/renderman_raw <dir>/scene.ma` 返回退出码 0，写出精确路径的 `256x480` RGBA float EXR。RfM 非致命设置警告（`rfm_volume_aggregate_set.py` 已加载、缺少 `xgmDescription` 扩展、`PxrPathTracer` 的 `lightSelectionMethod` 警告）不是 watermark/authorization/license/abort 标记。bypass 与 neutral 差 `4.49e-8`；探针与 `S=.7`、2 倍增益预期差 `2.34e-4`；整图内部扫描（5px 边界余量，122880 像素）0 超差像素。
3. **纹理路径与着色器分离：** RfM 纹理管理器在着色前用 `rmanoiiotool -d half` 把 `240x160` 源 EXR 转成 `256x256` half-float mipmap 周期 Catmull-Rom `.tex`。真实 bypass 渲染与 `cc_lab.models.renderman.texture_transfer`（饱和到 `+/-65504`、binary16 舍入/下溢）相对误差 `<=4.2e-9`：边界负值/HDR 值（`-1000..60000`）显示 half-float 量化；极端值显示 `±70000/±1e6/±1e10 -> ±65504`、`65000 -> 64992`、`1e-12 -> 0`、`1e-6 -> 1.013279e-6`。中性仅在 `[0,1]` 上是恒等；超范围色板上中性因原生 range/HSV/输出夹取而不同于 bypass（从实测 bypass 输入可验证）。带 `texture_transfer` 的前向模型匹配 7 个真实数据集：配置 `4.68e-8`、语义 `5.12e-5`、mask `1.10e-7`、边界 `7.74e-4` 绝对值（`60000` 量级 mask 相对 `1.2e-7`）、极端 `4.87e-7`、alpha `2.45e-8`、已建模零 pivot `2.38e-7`；不做该转换时极端源输入残差可达 `0.01997`。
4. **真实验证数据集与命令：** 除配置/语义/mask cells 外，真实 Maya 2027 构建/渲染产出 `renderman_maya2027_boundary_cells.json`（17 case）、`renderman_maya2027_extreme_cells.json`（3）、`renderman_maya2027_limit_probe_cells.json`（4）与 `renderman_maya2027_alpha_cells.json`（3）。重建命令沿用同一 CLI 并传入自定义输入，例如：
   ```powershell
   python -B -m cc_lab.render --build --maya-version 2027 --renderer renderman `
     --cases data/render/cases_renderman_boundary.json `
     --texture-meta data/render/renderman_maya2027_boundary_palette.json `
     --out-dir "outputs/render/renderman_boundary_run"
   python -B -m cc_lab.render --build --maya-version 2027 --renderer renderman `
     --cases data/render/cases_renderman_extreme.json `
     --texture-meta data/render/renderman_maya2027_extreme_palette.json `
     --out-dir "outputs/render/renderman_extreme_run"
   python -B -m cc_lab.render --build --maya-version 2027 --renderer renderman `
     --cases data/render/cases_renderman_limit_probe.json `
     --texture-meta data/render/renderman_maya2027_boundary_palette.json `
     --out-dir "outputs/render/renderman_limit_run"
   python -B -m cc_lab.render --build --maya-version 2027 --renderer renderman `
     --cases data/render/cases_renderman_alpha.json `
     --texture-meta data/render/renderman_maya2027_alpha_palette.json `
     --out-dir "outputs/render/renderman_alpha_run"
   ```
   然后用构建结果的 `render_environment`/`render_batch` 渲染，用 `cc_lab.render.extract --maya-version 2027 --metadata <layout.json> --oiio <oiiotool> --output <new-cells.json>` 提取每个 EXR，并按 [DATA_zh.md](DATA_zh.md) 比对/入库。
5. **限制探针与 alpha 能力：** 零 `contrastPivot` 配非零 contrast 是原生除零边界：真实边界渲染对全部有限输入在该通道返回 0；模型现返回 0 并与全部 24 patch 匹配到 `2.38e-7`（取代早先 `ValueError`）。`gamma=[-1,0,1]` 在 HDR 输入（>1）上返回有限饱和基色（`[1,0,0]`/`[0,1,0]`），EXR 无 NaN/Inf；该溢出规则未建模且不纳入容差声明，`predict()` 抛 `ValueError` 而非 NaN。alpha 方面，含 24 个 `0..1` 变化文件 alpha 的真实 RGBA 纹理使逐 case RGB 保持恒定（`<=7e-9`），每个色块中心输出 alpha 为 `1.0`；198 个零 alpha 像素全部位于外圈 1 像素边框（1 采样覆盖）。节点探针（`alpha_capability.json`）显示 `PxrColorCorrect` 无 alpha/透明度/resultA/inputAlpha/outAlpha 端口，文件 `outAlpha` 不能连到 `inputRGB`/`emitColor`（类型不匹配）或不存在的 `inputAlpha`，只能连到标量 `inputMask` 或 `PxrConstant.presence`（临时只读连接探针，不作为真实渲染 alpha 结论）；alpha 能力保持 false，`predict(..., alpha=...)` 拒绝非 `None`。
6. **六方向转换映射（真实交叉渲染）：** 真实交叉用例 `cases_{renderman,arnold,redshift,vray}_mapping.json` 在 Maya 2027 下用重新校准构建/渲染（Arnold `7.5.4.0`/MtoA `5.6.4`、Redshift `2027.1.0`、V-Ray、RenderMan 28.0）；提取 cells 为 `{renderman,arnold,redshift,vray}_maya2027_mapping_cells.json`。`renderman_maya2027_mapping.json` 中由 `cc_lab.score.compute_metrics` 重算的真实评分为 **42 条有向链接 = 34 mapped 通过 + 8 rejected 失败**（全部符合预期）：每个方向 RenderMan↔Arnold 6 通过 + 2 被拒（contrast/contrast_pivot），RenderMan↔Redshift 4 通过 + 1 被拒（contrast），RenderMan↔V-Ray 7 通过 + 1 被拒（saturation；中点对 V=max 枢轴，实测 `0.0987378`）；mapped MaxAE <= `7.37e-4`。转换辅助位于 `cc_lab/renderman_conversion.py`；`renderman_maya2027_mapping.json` 记录公式、不支持项（Redshift offset/exposure、legacy 模式、逐通道增益、负值/HDR 交叉映射未测、多参数交互未测、alpha 不支持）以及探索阶段 Arnold/Redshift 相机错位失败/修复。
7. **回放/证据边界与独立扩展：** RenderMan `replay`/`evidence` 能力保持 false，历史 `mapping.csv`/`compatibility.csv`/`native.json`/production 表与 152 条回放（104 通过/48 失败）不变。独立显式命令校验/回放 7 个数据集与全部 42 条真实交叉链接，不用模型预测替代实测：`python -B -m cc_lab.renderman_validation`（标准库，篡改 fail-closed）、`python -B -m cc_lab.replay --archive .local/archive --renderman`（追加独立 `renderman_validation` 字段；历史字段不变）与 `python -B tools/export_evidence.py --archive .local/archive --out outputs/export --renderman`（历史 5 文件 + manifest 逐字节不变，另加 `renderman_validation.json` 与 `renderman_validation_manifest.json`）。真实 `PxrColorCorrect` 前向模型见 [MODELS_zh.md](MODELS_zh.md)。

### 全方向 12 组合研究运行器（24-case atlas）

- `tools/run_cross_maya2027.py --out-root <fresh-output-dir>` 从 `data/render/cc_cross_cases_<renderer>.json` 与固定 `cc_cross_*_palette.json` 显式启动全部 4 渲染器 × 3 评估色板的 Maya 2027 构建、`Render.exe` 批处理与 `cc_lab.render.extract`。每个 renderer/dataset 一张 24-case atlas 复用一次构建/渲染（对照 `bypass`、`neutral`、`bypass_repeat`、3 个共享源 case、18 个基线/拟合目标 case）；要求全新运行目录，不联网、不写 `data/`。运行器把 `runs_summary.json` 与原始输出写到指定输出根目录；`tools/finalize_cross_data.py --run-root <fresh-output-dir> --out-dir <new-staging-dir>` 把真实 cell 均值与脱敏条件/评分/manifest 紧凑汇集到暂存区，供审阅后复制入 `data/render/`。
- 全部 12 个运行核验 Maya 2027 实际/目标/API、ACEScg 工作/文件色彩空间、原始 32-bit float EXR、有限像素、干净渲染日志标记、许可元数据（Arnold/Redshift `abortOnLicenseFail=true`，V-Ray 无原生守卫属性且真实批处理日志干净，RenderMan 有效 NCR 非商业许可）、bypass/重复/neutral 对照与相机校准。首次全方向尝试发现 Redshift 原仅面向竖版的校准在 3:2 横版 atlas 上错位（holdout bypass 误差 `1.1509`、repeat `1.9410`、max std `1.1061`；HDR bypass `9.4822`、max std `17.2706`）；适配器已改为方向感知校准，全部 12 对从全新场景重跑，被丢弃尝试在 `data/render/cc_cross_render_conditions.json` 中记录为 `used_for_scoring=false`。
- 离线检查：`python -B -m cc_lab.cross_validation` 与 `python -B -m cc_lab.cross_scoring --json` 无需 Maya/归档/numpy 即可回放入库全方向研究数据；实时运行永不进入单元测试。完整结果见 [CROSS_CONVERSION_zh.md](CROSS_CONVERSION_zh.md)。

## 6. 中心提取（24 点默认与显式 patch 数量）

```powershell
python -B -m cc_lab.render.extract `
  --exr "<rendered.exr>" `
  --metadata "<out-dir>/layout.json" `
  --maya-version 2027 `
  --oiio "<path-to-oiiotool>" `
  --output "outputs/render/redshift_run/cells.json"
```

- **显式 metadata 与目标版本**：必须传入构建生成的 `layout.json`，严格校验 schema、渲染器（须在注册表中声明 `render` 能力）、分辨率、patch 网格（`cols*rows == patch_count`，旧格式默认 24 或声明的 `patch_count` 至多 4096、`0 < center_fraction <= 1`）、tile 数量/ID 唯一性、像素矩形在 atlas 边界内等；拒绝 NaN/Infinity、重复用例、越界裁剪等无效数据。`patch_count_per_case` 与 `patch_grid.patch_count` 沿用布局（旧布局报告 24，400 色留出报告 400）。`--maya-version` 接受 `2024`/`2027` 但可省略：省略时优先沿用 `layout.maya_version`，仅当旧布局缺少该字段时才默认 `2024`。显式 `--maya-version` 若与布局中已有的 `layout.maya_version` 冲突，会在读取 EXR 或写入输出前失败（`extract_patches` API 同样受此保护），因此提取结果绝不会被错标版本。
- **EXR 输入与 OIIO 选择**：真实渲染 EXR 通常为压缩或 4 通道，需要 OIIO。不传 `--oiio` 时，提取器仅按已解析的目标版本（来自布局或显式指定）自动解析 `<ProgramFiles>\Autodesk\Arnold\maya<maya-version>\bin\oiiotool.exe`；若该版本工具不存在，则回退到无依赖的未压缩 float RGB 读取，绝不使用另一 Maya 版本的 OIIO。显式 `--oiio <oiiotool>` 始终覆盖自动解析的工具选择，但绝不改变已解析的 `maya_version` 标签或绕过布局冲突校验。提取器先做 `--info` 格式/分辨率检查，再把 RGB 转为 float PFM，用 Python 标准库以 float64 累加计算每块均值/总体标准差/最小最大。为避免历史中发现的 PFM 大载荷滚动问题，OIIO 单次转换载荷超过 `64 MiB - 1` 时直接拒绝并提示缩小网格/裁切。
- **无 OIIO 时的回退**：当既无版本匹配工具也无显式 OIIO 时，仅在纯 Python 支持未压缩 32-bit float RGB OpenEXR（例如本工具合成纹理/离线测试产生的 EXR）；遇到压缩 EXR 会明确报错并提示传 `--oiio`。不需要 numpy。
- 逐块中心裁剪公式与历史数据一致：每个色块 cell 先按 `round(col*tile_w/cols)` 等分，取中央 `center_fraction` 区域，坐标以 atlas 左上角为原点。
- 全图逐像素检查有限性；出现 NaN/Inf 直接失败，不静默替换。输出默认打印 JSON 到 stdout（零写入）；给出 `--output` 时只允许新文件位于 `outputs/` 或调用者临时目录，且拒绝覆盖已有文件。
- 输出 `schema="maya_cc_render_cells_v1"`：顶层 `renderer`、`maya_version`、`exr_shape`、`resolution`、`patch_grid`、`case_ids`、`patch_ids`、`all_finite`、`max_std`、`results`（case -> sample）与 `cells` 扁平列表。每个 cell 包含 `case_id`、`sample_id`（`patch_r{row}_c{col}`）、`row`、`col`、`mean_rgb`、`std_rgb`、`max_std`、`min_rgb`、`max_rgb`、`finite`、`nan_count`、`inf_count`、`pixel_count`、`crop`、`input_rgb: null`。

## 7. 数据与退出行为

- `--dry-run` 是默认，退出码 0，不写文件；`--json` 输出稳定 JSON 计划（含每个渲染器节点名、模式开关顺序、用例、布局、`maya_version`、`maya_tools` 解析结果、带版本的示例 build/render/extract 命令及说明）；`--maya-version` 选择 `2024`/`2027`（默认 `2024`，其它值被 argparse 拒绝）；`--maya-env`/`--no-maya-env` 仅可与 `--build` 一起使用。当注册表无 `render` 能力渲染器（`all` 目标）或配置用例与 `cases_file` 漂移时，默认/all dry-run 明确失败且不写文件。
- `--build` 缺少目标版本的 `mayapy`（自动解析绝不使用另一 Maya 版本）、缺少 `--out-dir`、工具不存在、默认或显式 `Maya.env` 缺失（按版本查找且不回退）、已有隔离 profile 目录、输出路径不安全、覆盖已有文件、输入校验失败、`all` 目标无 `render` 能力渲染器、配置用例/`cases_file` 漂移、运行中的 Maya 版本与目标不一致（在 builder 启动写场景前校验，并由 CLI 从 `build_report.environment.maya_version` 独立复核）或 `mayapy` 非零/超时退出时返回非零，不启动渲染器；Maya.env/profile、版本与 cases 漂移错误在写入场景前预检或启动阶段失败。`mayapy` 超时或错误日志保存在输出目录 `build.log`。
- 提取输入/metadata/EXR 无效、`--maya-version` 不受支持、显式 `--maya-version` 与 `layout.maya_version` 冲突、非有限像素、OIIO 失败或输出路径不允许时返回非零且不写出部分 JSON；版本冲突在读取 EXR 像素前失败。
- 所有可发布源码、用例和文档不含工作站绝对路径、用户资产路径或历史目录依赖；Windows 安装路径由 `ProgramFiles`/`ProgramW6432` 加显式目标版本推导，跨平台使用 POSIX/OS 路径解析，Windows 与 Linux 均可运行（真实 Maya/插件/许可与本地工具路径仍由用户在本地提供）。`data/render/` 下 RenderMan/Arnold/Redshift/V-Ray 本地验证与交叉渲染文件只包含色块统计、用例/色板定义、映射/alpha/限制元数据、哈希与非敏感实验条件，不保存本地工具路径或许可内容。

## 8. 离线测试

```powershell
python -B -m unittest discover -s tests
```

`tests/test_render.py` 只使用标准库，覆盖：`--help`/默认 dry-run/JSON 计划、三款历史渲染器加 RenderMan 的匹配探针/对照及模式开关顺序、用例与 metadata 非法数据校验、合成 float EXR（RGB/RGBA）读写与确定性纹理、布局与 24 点中心提取（无 OIIO）、非有限像素/越界/重复/超限输入拒绝、输出路径安全、`maya_build` 纯函数及“不导入 Maya 也可导入模块”等离线行为。`tests/test_renderman.py` 验证 RenderMan 规格/适配器注册、2027 dry-run 计划、不导入 Maya 的适配器辅助函数、Arnold/Redshift/RenderMan 正交相机校准辅助函数行为、七个真实验证数据集哈希/schema/数值、带 `texture_transfer` 的边界/极端/限制/alpha 模型检查、零 pivot/溢出行为、alpha 能力元数据、六方向转换公式与被拒项、42 条真实交叉渲染链接评分、回放/校验/导出篡改 fail-closed 行为，以及正式数据不含本地/临时路径；`tests/test_models.py` 覆盖 RenderMan 模型逻辑（含 `texture_transfer` 与属性有限性校验）；`tests/test_registry.py` 另用临时配置夹具验证小写/保留字 ID 拒绝、仅预测注册表仍可预测且 `make_plan`/dry-run/`build all` 明确零写入失败、配置驱动的规格/用例/布局、CLI/模型/回放能力筛选、仅渲染构建预检、仅预测模型分派与非法配置失败。`tests/test_profile.py` 验证隔离 profile 的 `Maya.env` 复制/覆盖/禁用/已有 profile 保护/缺失诊断、非敏感元数据与日志、CLI 构建接线与 `render_environment`、`specs.make_plan` 正斜杠路径统一、帧命名 globals 回读校验、配置与 `cases_file` 归一化漂移检测、CLI/builder 零写入漂移失败及自定义 `--cases` 覆盖保留。`tests/test_maya_version.py` 验证 `--maya-version` 解析与默认值、按版本限定的 `mayapy.exe`/`Render.exe`/`Documents/maya/<版本>/Maya.env`/`profile/<版本>`/Arnold `maya<版本>/bin/oiiotool.exe` 解析、显式覆盖、无跨版本回退、2027 profile 复制/保护、旧式直接版本目录兼容、CLI/计划/构建版本接线与实际版本记录/校验、builder 启动写场景前拒绝版本不匹配、提取的按版本 OIIO 解析、未指定版本时沿用布局版本、旧布局缺失版本时默认 2024、显式版本与布局冲突在读取/写入前拒绝，以及显式 `--oiio` 不改变版本来源。`tests/test_cross_conversion.py` 覆盖显式 400 色纹理/布局/提取、横/方/竖版 Redshift 相机校准、12 方向场景/直接基线/冻结计划/篡改 fail-closed 校验器与可选 numpy 拟合；交叉运行器/汇集器通过纯辅助函数测试，单元测试中绝不调用。测试不调用 Maya、渲染器、网络或安装，也不在源码树内生成产物。
