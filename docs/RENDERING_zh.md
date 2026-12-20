# Maya 2024 CC 渲染实验工具（R/render 便携版）

本目录是 `maya-cc-lab` 中面向复现的轻量渲染实验工具：**默认零写入 dry-run**，可在没有 Maya、渲染器、OIIO 或网络的全新克隆中运行；只有显式传入本地 `mayapy` 和输出目录时才会构建场景。工具不启动 Maya GUI、不启动 `Render.exe` 或其他渲染器、不自动安装任何组件、不读取或改写用户打开的 Maya 会话，也不依赖历史归档目录。

## 1. 当前状态与边界

- **已离线测试**：纯 Python dry-run 计划、用例与元数据校验、24 点合成纹理 EXR 读写、布局与中心裁剪、无 OIIO 的未压缩 float EXR 提取、路径安全与异常输入保护；测试命令见第 8 节。
- **未在本仓库内实测**：真实 Maya/mayapy 场景构建、Redshift/V-Ray/Arnold 实际渲染、OIIO 可执行文件调用和真实 EXR 读取、Arnold 官方 Render Sequence。本仓库没有执行这些外部程序；下文真实流程是给本地环境使用的可执行路线与历史结论整理，不能视为当前环境 live-tested。
- 历史结论只来自只读归档研究，不执行旧脚本；本工具重写为可读的小模块，不复用旧的脆弱启动器。

## 2. 默认 dry-run（无需 Maya）

```powershell
python -B -m cc_lab.render --help
python -B -m cc_lab.render
python -B -m cc_lab.render --renderer redshift --json
```

默认 `--dry-run` 且 `--renderer all`，只打印计划、不写任何文件。它展示三种原生 CC 节点的匹配探针与真实对照：

| 渲染器 | 原生 CC 节点 | 纯发射材质 | 端口（CC 输入/输出；材质输入/输出） | 模式开关（必须先写） |
|---|---|---|---|---|
| Arnold (`mtoa`) | `aiColorCorrect` | `aiFlat` | `input -> outColor`；`color -> outColor` | 无 |
| Redshift (`redshift4maya`) | `RedshiftColorCorrection` | `RedshiftMaterial` | `input -> outColor`；`emission_color -> outColor` | `xsiMode`, `updatedMode` |
| V-Ray (`vrayformaya`) | `VRayColorCorrection` | `VRayLightMtl` | `texture_map -> outColor`；`color -> outColor` | `lightness_mode`, `adv_exposure_mode` |

每个渲染器都有 3 个用例，网格为 3 个 `256x160` tile（默认算法最小面积网格 `1x3`，atlas `256x480`），每个 tile 包含 6x4 共 24 个合成色块：

1. `bypass`：**真实 bypass 对照**，不创建 CC 节点，直接 `cc_texture.outColor -> 材质输入`。
2. `neutral`：**原生 CC 中性对照**，通过 `maya.cmds.shadingNode` 创建原生 CC 节点并写入恒等参数，回读全部写入属性。
3. `sat_0p7_level_2`：**匹配 S=.7 L2 纯探针**，只用原生 CC 节点，不加任何补偿/辅助节点。匹配含义：
   - Arnold：`saturation=0.7`、`exposure=1.0`（+1 EV = 线性 x2 = L2）。
   - Redshift：`xsiMode=false, updatedMode=true` 先行，`level=2.0`（L2）、`saturation=0.7`；其余显式中性参数 `gamma=1.0, contrast=0.5, hue=0.0`。
   - V-Ray：`lightness_mode=1, adv_exposure_mode=0` 先行，`adv_brightness=2.0`（L2）；V-Ray 的 `saturation` 是偏移语义，`-0.3` 对应 S=.7（`0.0` 为恒等，`-1.0` 为灰度）。

`neutral` 的完整显式参数见 `data/render/cases_<renderer>.json`。所有 shader/texture 节点（`file`、`place2dTexture`、纯发射材质、CC 节点）都通过 `maya.cmds` 的 `shadingNode`（`maya.cmds.shadingNode`）创建；没有补偿节点、没有用 `createNode` 创建 shader/texture。写 CC 属性后逐项回读校验，模式开关按上表顺序先写；文件颜色空间显式设为 `ACEScg` 且忽略文件名颜色规则，场景渲染空间设为 `ACEScg`。

## 3. 合成场景与用例文件

- `data/render/cases_arnold.json`、`cases_redshift.json`、`cases_vray.json`：三种渲染器的 `<id, attrs>` / `<id, bypass:true>` 用例，顺序固定为 `bypass`、`neutral`、`sat_0p7_level_2`。
- `data/render/synthetic_cc24.json`：确定性 6x4 合成 ACEScg 线性色块表（24 个 RGB，含彩色与中性色），不是某一外部 ColorChecker 资产；`center_fraction=0.4`，每个色块 40px，合成纹理为 `240x160` float EXR。
- 纹理由 `cc_lab/render/exr_io.py` **纯标准库写出未压缩 32-bit float OpenEXR**，带 ACEScg chromaticities 元数据；不需要外部客户资产或 OIIO 生成输入纹理。
- 每个 tile 使用独立的纯发射材质和（探针/中性用例）独立原生 CC 节点；所有 tile 共享一个 `file` 节点、一个 `place2dTexture` 和同一张合成纹理；正交相机 `cc_ortho`（shape `cc_orthoShape`）只渲染自己的网格，每个 tile 的像素区域写入 `layout.json`。

## 4. 真实构建场景（显式 mayapy + 隔离 profile）

推荐直接使用主 CLI 的显式构建模式。它会校验输入与输出路径、在输出目录内生成合成纹理、准备隔离的 `profile/2024` 与 `tmp/`、设置 `MAYA_APP_DIR/TEMP/TMP` 后启动**你传入的** `mayapy`，不会自动查找 Maya，也不会复制用户的 Maya.env 或用户偏好：

```powershell
python -B -m cc_lab.render --build --renderer redshift `
  --mayapy "<Maya2024>/bin/mayapy.exe" `
  --out-dir "outputs/render/redshift_run"
```

- 一次只构建一个渲染器时输出目录直接使用 `--out-dir`；`--renderer all --build` 会在 `--out-dir` 下分别建立 `arnold/`、`redshift/`、`vray/` 子目录。
- 输出位置仅允许：仓库内被忽略的 `outputs/` 下，或仓库外由调用者指定的临时目录。工具拒绝写入源码树、`.git` 或任意已有目标文件（不覆盖已有 `scene.ma`、`layout.json`、`build_report.json`、`synthetic_cc24.exr`、`build.log`）。
- 如果插件按名称加载失败，可显式传入插件文件：`--plugin-path "<path-to-plugin>"`；源码中没有硬编码的工作站路径。
- 成功后输出 `scene.ma`、`layout.json`（后续 24 点提取的显式 metadata）、`build_report.json`（包含插件、ACEScg 前后回读、`file` 节点回读、每个 tile 的 CC 属性写入顺序/请求值/回读值/校验结果、连接检查、渲染设置、`abortOnLicenseFail` 守卫等）及 `build.log`。
- 也可以把 `cc_lab/render/maya_build.py` 作为显式 Maya 脚本手动交给隔离环境中的 `mayapy -B` 执行：必须自行提供显式 `--cases`、`--texture`（ACEScg float EXR）、`--texture-meta`、`--out-dir`，并把 `MAYA_APP_DIR` 指向输出目录内已存在的隔离 profile 子目录；否则脚本拒绝运行。建议先用上面的 CLI 生成合成纹理与目录，或传入本地已有的合法纹理/metadata。

场景构建设置要点（与历史实现保持同名原生属性和回读）：

- Maya 2024 standalone，新场景内配置 OCIO `ACEScg`（`cmEnabled=True`、`renderingSpaceName="ACEScg"`，要求 `ACEScg` 在可用 input space 中），`file.colorSpace="ACEScg"`、`ignoreColorSpaceFileRules=True`。
- 32-bit float 线性 EXR，关闭降噪/色调映射/后处理/自动曝光；Arnold 断开 `defaultArnoldRenderOptions.imagers` 并设 `ignoreImagers=True`（若属性存在），`defaultArnoldDriver.aiTranslator="exr"`、`halfPrecision=False`、`colorManagement=0`（Raw，若存在）；Redshift/V-Ray 使用各自设置节点并回读。
- `abortOnLicenseFail=True` 对所有适用的原生设置写入并回读校验；Arnold 的 `skipLicenseCheck`/`skip_license_check` 若存在则只读检查，任何为真的值直接使构建失败，**从不把它们设为开启**。
- 所有场景改动只发生在新建的隔离 standalone 进程中；`maya_build.py` 拒绝在已有 Maya 会话（`maya.cmds` 已加载或非 batch 模式）中执行，永远不应对用户正在使用的 Maya 会话运行这些脚本。

## 5. 本地渲染与许可

CLI **不会**启动渲染器。构建输出会打印可直接在本地执行的命令；把占位符替换成你的本地工具路径即可：

```powershell
# 示例：非 Arnold 或 Arnold 批处理授权可用时
& "<Maya2024>/bin/Render.exe" -r redshift -cam cc_orthoShape `
  -s 1 -e 1 -im "<out-dir>/render/redshift_raw" "<out-dir>/scene.ma"
```

- 相机的实际 shape 名以 `layout.json` 的 `camera.shape` 为准（新建场景下为 `cc_orthoShape`）。
- `-im` 指向 `<out-dir>/render/<renderer>_raw`；实际输出可能是该前缀的 `.exr` 或带帧号文件，取实际生成的那个 EXR 交给提取器。
- 渲染后先检查日志，若出现 `watermark`、`failed authorization`、`could not checkout a license`、`aborting render` 等标记，应拒绝该输出而不是当作有效像素。不得通过关闭许可检查、跳过授权、使用破解/自动点击或保留水印结果来“通过”。
- 本工具不附带也不分发 Maya、Arnold/Redshift/V-Ray 插件、OIIO 或任何厂商插件文件；这些外部软件及其许可由使用者本地安装并受各自条款约束。场景构建中禁止使用补偿/辅助节点模拟 CC；`abortOnLicenseFail=True` 与未开启的许可跳过属性都只读/回读校验，不关闭任何许可检查。

### Arnold 与官方 Render Sequence

历史只读研究记录表明：在部分环境中，标准批处理 `Render.exe` 渲染 Arnold 会出现 RLM 授权失败/水印；而在具备有效许可的完整 Maya 2024 会话内，通过 Maya **官方 Render Sequence**（`RenderSequence`命令/菜单）可以干净地渲染同一合成场景。该结论是本工具未重新 live 测试的历史经验，具体可用性取决于本地 Arnold 许可状态。

如果本地 Arnold 批处理因授权失败中止，建议路线：

1. 按第 4 节由隔离 `mayapy` 构建 Arnold 场景（`scene.ma`、`layout.json`、`build_report.json`），确认报告中 `abortOnLicenseFail` 为真、驱动为 32-bit EXR + Raw、`imagers` 已断开且 `ignoreImagers` 为真、颜色管理为 `ACEScg`。
2. 在本地 Maya 2024 中打开该场景，使用**官方 Render Sequence**功能（官方选项保持 `renderSequenceIgnoreLocalOverrides=0`，不启用本地 Render Setup 覆盖），输出目录设为本次实验的输出/临时目录。只对构建出的合成场景、帧 1、单帧输出操作。
3. 保持 `abortOnLicenseFail=True`，不要禁用/绕过任何许可检查（`skipLicenseCheck`、`skip_license_check` 保持不存在或为 FALSE）；不要接受带水印、授权失败或中止日志的输出。
4. 渲染后确认输出为单个 32-bit float EXR、分辨率为 `256x480`、日志无致命许可/水印标记、官方输出记录包含 `Sequence rendering completed`，再用第 6 节提取。

`maya_build.py` 只负责构建场景，不自动启动完整 Maya、不驱动 GUI、不修改用户 Maya 会话。官方 Render Sequence 的隐藏/自动启动细节易受环境与许可影响，本仓库不打包脆弱的 GUI 自动化，把这一步留给用户本地 Maya 官方流程。

## 6. 24 点中心提取

```powershell
python -B -m cc_lab.render.extract `
  --exr "<rendered.exr>" `
  --metadata "<out-dir>/layout.json" `
  --oiio "<path-to-oiiotool>" `
  --output "outputs/render/redshift_run/cells.json"
```

- **显式 metadata**：必须传入构建生成的 `layout.json`，严格校验 schema、渲染器、分辨率、24 点网格（`cols*rows == 24`、`0 < center_fraction <= 1`）、tile 数量/ID 唯一性、像素矩形在 atlas 边界内等；拒绝 NaN/Infinity、重复用例、越界裁剪等无效数据。
- **EXR 输入**：真实渲染 EXR 通常为压缩或 4 通道，必须显式传 `--oiio <oiiotool>`（不会自动查找工具路径）；提取器先做 `--info` 格式/分辨率检查，再把 RGB 转为 float PFM，用 Python 标准库以 float64 累加计算每块均值/总体标准差/最小最大。为避免历史中发现的 PFM 大载荷滚动问题，OIIO 单次转换载荷超过 `64 MiB - 1` 时直接拒绝并提示缩小网格/裁切。
- **可选 OIIO**：不传 `--oiio` 时仅在纯 Python 支持未压缩 32-bit float RGB OpenEXR（例如本工具合成纹理/离线测试产生的 EXR）；遇到压缩 EXR 会明确报错并提示传 `--oiio`。不需要 numpy。
- 逐块中心裁剪公式与历史数据一致：每个色块 cell 先按 `round(col*tile_w/cols)` 等分，取中央 `center_fraction` 区域，坐标以 atlas 左上角为原点。
- 全图逐像素检查有限性；出现 NaN/Inf 直接失败，不静默替换。输出默认打印 JSON 到 stdout（零写入）；给出 `--output` 时只允许新文件位于 `outputs/` 或调用者临时目录，且拒绝覆盖已有文件。
- 输出 `schema="maya_cc_render_cells_v1"`：顶层 `renderer`、`exr_shape`、`resolution`、`patch_grid`、`case_ids`、`patch_ids`、`all_finite`、`max_std`、`results`（case -> sample）与 `cells` 扁平列表。每个 cell 包含 `case_id`、`sample_id`（`patch_r{row}_c{col}`）、`row`、`col`、`mean_rgb`、`std_rgb`、`max_std`、`min_rgb`、`max_rgb`、`finite`、`nan_count`、`inf_count`、`pixel_count`、`crop`、`input_rgb: null`。

## 7. 数据与退出行为

- `--dry-run` 是默认，退出码 0，不写文件；`--json` 输出稳定 JSON 计划（含每个渲染器节点名、模式开关顺序、用例、布局、示例 build/render/extract 命令及说明）。
- `--build` 缺少 `--mayapy`/`--out-dir`、工具不存在、输出路径不安全、覆盖已有文件、输入校验失败或 `mayapy` 非零/超时退出时返回非零，不启动渲染器。`mayapy` 超时或错误日志保存在输出目录 `build.log`。
- 提取输入/metadata/EXR 无效、非有限像素、OIIO 失败或输出路径不允许时返回非零且不写出部分 JSON。
- 所有可发布源码、用例和文档不含工作站绝对路径、用户资产路径或历史目录依赖；跨平台使用 POSIX/OS 路径解析，Windows 与 Linux 均可运行（真实 Maya/插件/许可与本地工具路径由用户显式提供）。

## 8. 离线测试

```powershell
python -B -m unittest discover -s tests
```

`tests/test_render.py` 只使用标准库，覆盖：`--help`/默认 dry-run/JSON 计划、三渲染器匹配探针与对照及模式开关顺序、用例与 metadata 非法数据校验、合成 float EXR 读写与确定性纹理、布局与 24 点中心提取（无 OIIO）、非有限像素/越界/重复/超限输入拒绝、输出路径安全、`maya_build` 纯函数及“不导入 Maya 也可导入模块”等离线行为。测试不调用 Maya、渲染器、网络或安装，也不在源码树内生成产物。
