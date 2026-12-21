---
name: wenchuang-environment
description: 连接文创软件 MCP，查验或补齐 Windows 文创工程环境，优先适配 Antigravity 并支持与其他 Agent 及现有 MCP/插件能力协同使用。检测 Python、PDF 与图像依赖、Blender、CorelDRAW、Adobe 和 PowerPoint，按用户选定的目录下载和安装。适用于首次配置、迁移、缺失依赖或用户要求复查环境。
---

# 文创环境查验与补齐

本插件优先适配 Antigravity 宿主，并支持与其他 Agent 及已安装的 MCP 服务、生图/工作流工具、插件与技能协同使用；在多客户端环境中通过标准本地 stdio MCP 与通用脚本接入，不抢占或覆盖其他插件配置。

脚本位于本文件同级的 scripts 目录。使用 Windows x64 上可用的 64 位 PowerShell，优先 `pwsh`，本机未安装 `pwsh` 时改用 `powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File ...`（所有含中文 `.ps1` 均须保留 UTF-8 BOM）。保留执行策略，无法运行时报告具体原因。换到其他系统只报告兼容性，不套用 Windows 安装命令。

> **跨宿主与 Antigravity 主环境适配说明（v0.8.6）**：
> - 在 Antigravity 宿主下，通过 `mcp/register.ps1 -Root "<独立运行环境>" -PhotoshopRoot "<项目工作区>/studio_workspaces/ps" -IllustratorRoot "<项目工作区>/studio_workspaces/ai" -CorelDRAWRoot "<项目工作区>/studio_workspaces/cdr" -Antigravity -Upgrade` 一键生成运行目录 `mcp.json` 并自动回写插件根目录 `mcp_config.json`（含 `WENCHUANG_BLENDER` 与三个工作区环境变量），同时自动扫描 `~/.gemini/config/plugins/` 拦截会导致正式插件被静默丢弃的同名备份目录（备份一律放至 `plugins_backup/` 等外部目录）。
> - 所有含中文的 `.ps1` 脚本均统一保留 UTF-8 BOM，确保无 `pwsh` 机器回退至 Windows PowerShell 5.1（`powershell.exe`）时零语法错误。
> - `mcp/cdr.py` 与 `mcp/worker.py` 动态解析注册表 `CorelDRAW.Application\CurVer`（自动适配 CorelDRAW 20–27+）；针对不进入 ROT 的 CorelDRAW OEM 版本，`studio_status` 报 `idle` 属正常现象，`studio_connect` 已提供 78 秒冷启动窗口与已运行实例的 `validate` COM 附着恢复。
> - 如宿主当前旧会话尚未刷新出新增的 `studio_ps_*` / `studio_ai_*` / `studio_cdr_*` 工具名，可直接使用本机独立虚拟环境调用已部署的 `mcp/ps_client.py`、`mcp/ai_client.py`、`mcp/cdr_client.py` 完成完全等价的 stdio MCP 制作与复开核验。

1. 首先运行 `pwsh -NoProfile -File "<技能目录>\scripts\environment.ps1" -Mode Check -Json`。Check 不写文件、不下载。只检查指定路径时加 `-Root "<目录>"`。使用当前机器的实际结果，不能沿用别的设备的路径。机器未记录位置时 Runtime 待处理表示独立环境尚未定位。用户只要查验安装环境就停在结果。仅查 MCP 连接时直接用 studio_status。
2. 按用途选择 -Profile。Runtime 仅运行依赖，Model 增加 Blender，Design 增加 CorelDRAW 和 Adobe，CorelDRAW 或 Adobe 仅增加该组，All 为全部。所有配置均报告五款软件的安装线索。PowerPoint 可选，未纳入安装。找到可执行文件只能证明有安装线索，不能代表试用已激活。registered_only 先询问或查找实际程序路径，不要直接重装。可指定 -PythonPath 与 -SoftwareRoot。
3. 列出缺项、可用盘空间，并询问本次安装位置。给出建议目录和自填选项，区分独立环境与下载缓存、软件目录、仅下载和安装。已有明确位置和范围时直接沿用。拒绝或未回答时不下载。位置明确后先带路径复查，pending 为空时不要重复安装。复查仍缺项时，按用户选定范围自动拉取，不能把仅检查扩大到安装。
4. 使用相同脚本和 -Profile，传入 `-Mode Fetch -Root "<绝对路径>"` 仅准备缺失安装文件，或 `-Mode Apply -Root "<绝对路径>"` 下载、校验并部署。可加 -SoftwareRoot 指定 Blender 便携版位置，默认与 Root 相同。首次部署后可用 -Remember 在当前用户家目录 .product-ref/location.json 记录两条路径用于后续检查。无写权限时用显式路径。脚本从 python.org、PyPI、Blender、Corel 或 WinGet 拉取文件，校验失败停止该项。安装仅限用户授权；不要更改系统 Python、全局 PATH 或脚本执行策略。
5. CorelDRAW 和 Adobe 默认只准备签名有效的安装器。仅用户明确要求安装且平台允许时，Apply 加 -OpenVendorSetup 启动厂商向导。已有 Creative Cloud 时直接用现有管理器。向导的安装位置需在厂商界面确认，不把缓存路径当作实际安装位置。如无法自选路径，先告知用户。授权、试用、登录和付费由用户决定。向导关闭后再次 Check，核对实际路径。安装器失效时查厂商官网，禁止绕过签名、校验或权限。
6. 最终给出已检测到的版本及路径、实际执行的操作、未完成项和运行环境自测结果。Check 退出 0 表示检查执行完成；须看 pending。Apply 退出 1 代表有失败，2 表示仍待处理。Fetch 成功不代表安装成功。跳过已满足项，网络错误最多重试一次，报告剩余阻塞。后续任务使用 runtime.executable 和 apps 中的实际路径。


## 第二步 · 自动连接软件

- 当用户要求查验连接时，优先调用 product-ref 的 studio_status。它不启动商业软件。明确要连接或需要某款软件时，若未连接，按实际任务调用 studio_connect，参数 app 只接受 Blender、CorelDRAW、Photoshop、Illustrator、PowerPoint。只连接需要的应用。用户明确要联测全部时才逐个启动五款。每次实际制作前先连接要用的软件，读取 studio_document 验证目标，再做下一步。服务在请求内对短暂断线进行一次有限重试，status 和 document 只重挂已有会话。若仍失败，读取 category、hint、hresult 和 retry_state，检查软件启动、弹窗或许可，不循环启动，不强关应用。
- 仅在用户需要查看对应文档或场景时调用 studio_document。studio_document 仅只读。Photoshop、Illustrator 与 CorelDRAW 的新建与验证请按下节使用专用接口。不要把后台 Blender 默认场景当成用户已打开的工程。不要把 idle 或注册成功当成应用已连接。版本响应不代表授权确认。
- 新机器首次配置或迁移先执行第一步。按用户指定位置完成 Apply 后，在当前技能目录运行 `pwsh -NoProfile -File "../../mcp/register.ps1" -Root "<运行环境>" -Antigravity`（Antigravity 主环境自动回写插件 `mcp_config.json` 并执行自检；另选的 Blender 父目录用 `-SoftwareRoot` 传入，工作区用 `-PhotoshopRoot` / `-IllustratorRoot` / `-CorelDRAWRoot` 传入）。若需注册到 Codex 则改加 `-Codex`；其他通用客户端去掉宿主参数，按程序打印的 `mcp.json` 路径合并 `mcpServers` 中的 `product-ref` 项，保留原有配置。升级旧版服务时加 `-Upgrade` 备份后更新。客户端已载入的旧进程不会热替换，新会话建立服务连接后核对版本。只检查或仅下载不能注册。
- 也可用 -TestAll 做明确要求的五应用联测，产生 mcp/product-ref 目录下的 connections.json。未加载新工具的当前客户端可用注册脚本的自检和报告核验，并提示用户新会话加载。仅在用户登录的 Windows 桌面会话实测 COM。其他客户端必须能在该 Windows 电脑运行本地 stdio 命令。安装依赖和开启试用是不同操作。
- 读取连接结果时注意 session 是当前服务进程中的适配器代次，断线恢复后必须重新核对文档和场景。Blender 新后台场景不继承旧会话。连接成功只说明版本及文档数可读，授权和编辑能力另行核验。没有常驻轮询，也不会自动应答登录或付费弹窗。
- 在已配置的运行目录 mcp/product-ref 下，可用独立环境的 python -I -B verify.py mcp.json --connect all --hold 60 --report 连接复查.json 逐个测五软件，间隔约 10 秒复读一次。没有全量联测需求时用单个应用名替换 all。

## Photoshop 操作

创建分层 PSD、选区蒙版、分件图层或检查导出结果前读 [Photoshop 操作与验收](Photoshop操作.md)。先连接 Photoshop，用 studio_ps_compose 在配置的专用工作区创建新文件，再用 studio_ps_inspect 独立复开。禁止覆盖已有文件，超时不得自动重放。若宿主暂未加载新工具，使用独立 Python 调用已部署的 ps_client.py。不得跳过设计技能中的生图、分件和复装核验。

## Illustrator 操作

新建 CMYK 矢量稿、毫米坐标构图、布尔运算、文字转曲或按出血导出印刷 PDF/SVG 前读 [Illustrator 操作与验收](Illustrator操作.md)。先连接 Illustrator，用 studio_ai_compose 在配置的专用工作区创建新文件，再用 studio_ai_inspect 独立复开。禁止覆盖已有文件，写操作绝不自动重放，RPC 中断会记录阶段与错误码，复开失败保留已完成创建。若宿主暂未加载新工具，使用独立 Python 调用已部署的 ai_client.py。测试尺寸不是产品定稿，不得把测试稿当厂版。

## CorelDRAW 操作

新建毫米刀版、工艺分版图层、CMYK 描边填充或保存兼容版本 CDR 前读 [CorelDRAW 操作与验收](CorelDRAW操作.md)。先连接 CorelDRAW，用 studio_cdr_compose 在配置的专用工作区新建文件，再用 studio_cdr_inspect 独立复开。禁止覆盖已有文件，写操作绝不自动重放。若宿主暂未加载新工具，使用独立 Python 调用已部署的 cdr_client.py。无厂方依据的刀版模板须标记待核，不得直接投产。

## Blender 与 PowerPoint（自研只读探测与本机后台执行）

本插件的 `studio_connect` / `studio_document` 对 Blender 与 PowerPoint 仅做隔离只读探测，不依赖任何第三方外部插件，实际产物按本插件门禁与交付链路回填：

- **Blender**：直接使用环境查验或 `WENCHUANG_BLENDER` 指向的本机便携版 `<Blender路径>\blender.exe --background --factory-startup --python <脚本>` 在项目工作区执行参数化建模、白模/材质渲染与 `.obj`/`.glb` 导出（不抢占用户已打开的 Blender GUI），导出后通过 `design.py selfcheck`（内置 `inspect_obj_mesh`）校验流形、闭合、尺寸与壁厚。
- **PowerPoint / 汇报与可视化看板**：使用宿主内置 `generative_ui` 技能、HTML 可视化汇报页或 Python 脚本在项目工作区生成高可读看板与汇报产物；需要检测本机 Office PowerPoint 状态时使用只读 `studio_status` / `studio_connect` / `studio_document`。
- 所有建模与汇报产物同样回填本插件的 `selfcheck` 与 `publish`；严禁向 `assets/设计资源库` 写入生成物或上传原件。
