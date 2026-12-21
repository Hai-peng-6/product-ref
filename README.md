# Product Ref 0.8.6（产品参考 · Antigravity 主环境适配版）

> **授权与商业使用声明（Non-Commercial License）**
> 本项目仅授权用于**个人学习、研究与非商业用途**，**禁止任何个人、团队或机构未经作者同意将本项目及其衍生作品用于商业用途**（含付费接单生产、企业内部商用部署、SaaS/API 服务、二次打包收费或转售等）。如需商业使用，**必须提前联系作者声明使用场景并取得作者书面同意**。详情见仓库根目录 [LICENSE](LICENSE)。
>
> **第三方软件与资料声明**：Photoshop / Illustrator / CorelDRAW / PowerPoint 商业软件授权及 Blender 官方程序均由使用者自行从厂商官方渠道获取；本公开仓库**不包含**任何第三方创作者插件代码，亦**不包含**受限版权的内部设计规范 Word/PPT 原件（ssets/设计资源库/ 已改为开源自备模式，开箱按内置通用规则运行，可按需放入自有规范或用 
eindex 接入）。

## v0.8.6 Antigravity 深度适配与修复摘要（基于 0.8.5 融合版）

1. **Antigravity 宿主一键配置与命名冲突拦截（mcp/register.ps1 -Antigravity）**：
   - 新增 -Antigravity / -AntigravityPluginDir 参数，自动将核验通过的 python.exe、server.py、WENCHUANG_BLENDER 与 PS/AI/CDR 三个工作区环境变量写入插件 mcp_config.json 并调用 
erify.py 实测，解决每次解压升级被 <独立运行环境> 占位符覆盖的问题；同时自动检测 plugins/ 下是否存在同名 .bak 冲突目录，防止正式插件被宿主静默丢弃。
   - 补回 mcp/register.ps1 的 UTF-8 BOM，确保无 pwsh 机器回退至 Windows PowerShell 5.1（powershell.exe）时零语法错误。
2. **CorelDRAW OEM 冷启动与无 ROT 会话附着优化（mcp/server.py & mcp/worker.py）**：
   - 针对 CorelDRAW 2025 OEM 冷启动耗时约 50–70 秒且不注册进 ROT 的特性，将 studio_connect 对 CorelDRAW 的单次等待窗口放宽至 78 秒（总预算 92 秒），并在 
alidate 阶段支持对当前会话已运行的 CorelDRW.exe 通过 COM 类工厂安全附着，兼顾 studio_status 不误启动未运行软件的安全边界。
3. **市场选品分级阈值统一与 om 命令行补齐（wenchuang-market）**：
   - 统一 plugin.json、SKILL.md、market_eval.py 与 18 大赛道基准表阈值为 S≥90 / A≥83 / B≥72 / C≥60（校准 M09=B 级、M14=C 级，18 赛道得分与梯队 100% 自洽），并补齐 market_eval.py bom（支持单批与 --compare 多批量首单/补单对比核算）。
4. **Antigravity 主环境协同对齐与文档断链清零**：
   - 清理全部第三方插件引用，聚焦本插件自研能力：Blender 通过本机 `blender.exe` --background + selfcheck OBJ 网格核验与只读探测执行，汇报看板通过宿主 generative_ui / HTML / Python 渲染生成；修复 wenchuang-environment/SKILL.md 章节错位与插件目录 README.md 全部 7 处相对链接断链。

## v0.8.5 迭代升级摘要（基于 0.8.4 + 市场模块深度融合）

1. **完整合入 0.8.4 生产核验与三大桌面软件写操作 MCP**：
   - 新增 `studio_ps_compose` / `studio_ps_inspect`（Photoshop 可编辑蒙版分件 PSD 与无缝覆盖率核验）、`studio_ai_compose` / `studio_ai_inspect`（Illustrator CMYK 毫米矢量、布尔运算、转曲与含出血 PDF/SVG 导出复检）、`studio_cdr_compose` / `studio_cdr_inspect`（CorelDRAW 毫米刀版、CUT/FOLD/FOIL/SCREEN/WHITE 分层与多版本兼容保存复检）。
   - 新增 `geometry.py`、`production.py`、`split.jsx.in` 及 `design.py` 的 `ps-split`、`clean-cuts`、`cut-dxf`、`selfcheck --proof`，以及 v0.8.4 的两个合法门禁出口（**多尺寸成品 `参数.分件尺寸`** 与 **工艺分层核验 `核验模式: 工艺分层`**）。
2. **修复 2 项本机实测兼容性缺陷（v0.8.4 → v0.8.5）**：
   - **`mcp/cdr.py` 动态 ProgID 解析**：修复原版硬编码 `CorelDRAW.Application.27` 导致在本机 CorelDRAW 2025（`CorelDRAW.Application.26`）及 CDR 20–26 环境报 `0x800401F3` 无法连接的问题，现自动从注册表 `CurVer` 动态识别并带安全回退。
   - **`mcp/register.ps1` 参数作用域修复**：修复 `-CorelDRAWRoot` 校验块误嵌套在 `if($IllustratorRoot)` 内导致单独配置 CDR 工作区失败的括号错位问题。
3. **保留并打通 `wenchuang-market` 商业选品与成本测算技能**：
   - 内置 2025–2026 中国全品类 18 大文创赛道 S/A/B/C/D 分级基准、五大 App 生态策略及 `market_eval.py`（`benchmark` / `rank` / `profit`），实现「商业可行性验证 → 策划路由 → PS/AI/CDR 工程制版与复开核验 → 自检归档」全闭环。

---
## 02-4 CorelDRAW 操作

新增 studio_cdr_compose 和 studio_cdr_inspect。支持毫米文档、图层化绘制矩形/椭圆/折线与 CMYK 描边填充、按 CUT/FOLD/FOIL/SCREEN/WHITE 分层、保存当前版本与指定兼容版本（15/20/21/24）、独立复开逐件核对。详见 [部署与工作单](plugins/product-ref/skills/wenchuang-environment/CorelDRAW操作.md)。Blender、PowerPoint 仍为只读连接。

## 02-3 Illustrator 操作

新增 studio_ai_compose 和 studio_ai_inspect。支持在专用目录中从工作单建立 CMYK 文档、绘制矩形/椭圆/路径与布尔运算、文字转曲、按毫米坐标与出血导出印刷 PDF、SVG 与预览 PNG，并独立复开核对几何与交付预检。详见 [部署与工作单](plugins/product-ref/skills/wenchuang-environment/Illustrator操作.md)。Blender、PowerPoint 仍为只读连接。

## 02-2 Photoshop 操作

新增 studio_ps_compose 和 studio_ps_inspect。支持在专用目录中从工作单建立画布、导入图片、创建可编辑蒙版、调整图层、另存 PSD、导出各层 PNG、检查分区和复开。详见 [部署与工作单](plugins/product-ref/skills/wenchuang-environment/Photoshop操作.md)。

## 02-1 软件连接检测与恢复

每次制作前调用 studio_connect，再用 studio_document 核实目标。优先挂接，连接时读取版本和文档数。非启动查询不会打开应用。遇到短暂错误，服务最多再试一次。若返回 recovered，重新核对目标，禁止自动重放写操作。会话恢复不代表文档恢复。

升级原版 0.8.0 / 0.8.1 / 0.8.2 / 0.8.3 时在本目录运行以下命令。脚本会校验旧文件并保留备份，拒绝覆盖自定义版本。已运行的客户端用新会话加载更新。

```powershell
pwsh -NoProfile -File ./plugins/product-ref/mcp/register.ps1 -Root "已配置的运行环境绝对路径" -Upgrade
```


## 交付选择与核验

使用新生成的评审页追加分解图、分层 PSD、刀版图、包装和指定格式。沿用旧项目时重跑 route 与 selfcheck。已有自检和审批须更新。请阅读 [制作与操作说明](plugins/product-ref/skills/wenchuang-design/references/交付核验.md)。

- 先对照原图生分解图，再在 PS 内逐件分层。刀版预览独立生图，以核准尺寸建立矢量母版。
- 新增 ps-split、clean-cuts、cut-dxf 及 selfcheck --proof。生图依赖宿主或图生图工作流。PS 脚本辅助初分，人工完成精修、回拼、装配和套准验证。
- 按声明格式检查文件内容，拦截自检未通过、无实际文件、跨项目审批和核验后更换文件。

## 跨 Agent 能力协同

本插件面向多 Agent 与多客户端运行场景设计，**支持与其他 Agent 及宿主客户端的已有能力协同使用**：

- 可直接结合宿主或协作 Agent 的**联网查证**能力（用于 S3、T3/T4 最终校验与 T6 专业网站核查，要求真实可信并标注网址）、**生图与本地工作流 / 第三方 API** 能力（用于 T1、T2 无成品图、T5 效果图与三视图），以及其他已安装的 **MCP 服务、插件、技能或子 Agent** 共同完成任务。
- 本插件负责统一文创规范口径、设计资源库比对、S1–S5 门禁与 S4 库外重索引新编号、T1–T7 执行路由、自检与用户检查回环，以及通过成果的独立资料库归档；外部协同不得改写或外传 `assets/设计资源库` 原件。

## 最终输出与注入成果资料库

当用户检查结论为 **「通过」** 时，使用 `publish` 输出正式成果报告、清单与安全过滤后的正式交付压缩包，并同步注入独立成果资料库（`--vault`）：

- **严格准入与隔离**：仅放行用户检查「通过」的结果；成果资料库与插件内置的 `assets/设计资源库` 严格隔离，原件目录始终仅保留两份授权原件。
- **案例编号与可检索索引**：自动分配 `CASE-001` 起递增的案例编号，归档成果档案、项目快照、正式交付文件与 SHA-256，更新 `资料库索引.json` 与 `资料库目录.md`；可用 `vault --query` 检索复用历史通过案例。
- **可选回流扩展索引**：传入 `--sync-index` 时，可将本次已通过案例的品类工艺经验同步登记进库外扩展索引并分配新专项编号（`SPEC-xxx`），直接反哺后续项目的资源库比对与执行路由。

```powershell
$d = "./plugins/product-ref/skills/wenchuang-design"
python -I -B -X utf8 "$d/scripts/design.py" publish --input "最终交付_v02/检查流转.json" --project "项目.json" --selfcheck "自检_v02/自检与检查单.json" --out "正式输出_v02" --vault "项目资料库"
python -I -B -X utf8 "$d/scripts/design.py" vault --vault "项目资料库" --query "帆布袋"
python -I -B -X utf8 tests/publish_flow_test.py
```

## 自检、用户检查与回退重定位

在执行路由与产出交付物后，使用 `selfcheck` 完成自动自检与用户检查单生成，再使用 `feedback` 处理用户检查结论：

- **自动自检（`selfcheck`）**：核对门禁一致性与专业网站网址格式，并整合前期独立工具箱的 PDF/SVG 预检规则（PDF 成品框、出血、RGB/复合黑/未转曲文字/非 CMYK 位图，依赖 venv 中的 `pypdf`，无 `pypdf` 时自动降级提示；SVG 刀线闭合/重复/对齐、烫金 > 0.2 mm、丝印 ≥ 0.3 mm；拦截含「参考」「禁止投产」的禁投稿及指定交付格式缺件）。
- **用户检查与不通过回退（`feedback`）**：
  - 用户 **通过** 时可加 `--pack` 执行交付区安全打包，排除参考稿与临时/脚本文件后输出本地待复核 ZIP；
  - 用户 **不通过** 时，若未指定处理方式或流程定位，先输出正式询问单，询问 **「修改」或「重做」** 并给出基于不通过原因与自检阻断推荐的流程位置（覆盖 `STEP-03` 至 `T7` 共 11 个标准节点）；
  - 收到用户的选择后，明确区分「修改（保留未受影响资产局部返工）」与「重做（旧版归档新建版本从定位点重来）」，输出续跑步骤、递增检查轮次与完整历史记录，便于回到定位点继续流程。
- **当前边界**：专有格式（CDR/AI/PSD/OBJ）内部图层与视觉效果仍需原软件及人工复核；Photoshop、Illustrator、CorelDRAW 已支持工作区新建及独立复开，Blender 通过本机 `blender.exe` --background 执行并由 selfcheck 核验 OBJ 网格；严禁向 `assets/设计资源库` 写入检查或打包产物。

```powershell
$d = "./plugins/product-ref/skills/wenchuang-design"
python -I -B -X utf8 "$d/scripts/design.py" selfcheck --input "$d/references/方案示例.json" --id C --out "示例自检"
python -I -B -X utf8 "$d/scripts/design.py" feedback --input "示例自检/自检与检查单.json" --verdict 不通过 --reason "印刷出血不足" --out "示例询问"
python -I -B -X utf8 "$d/scripts/design.py" feedback --input "示例自检/自检与检查单.json" --verdict 不通过 --action 修改 --stage T2 --reason "印刷出血不足" --out "示例重定位"
python -I -B -X utf8 tests/check_flow_test.py
```

## 执行路由、门禁编排与重新索引

在第 05 步「设计资源库比对」之后，可使用 `route` 对当前项目自动判定前置门禁（S1–S5），并生成按制作类型分流的执行任务单（T1–T7）；遇到资源库新增原件或品类无专项覆盖（S4）时，可使用 `reindex` 在库外重新索引并分配新编号（`LIB-xxx` / `SPEC-xxx`）。

- **S1–S5 门禁**：S1 未选方案请使用者提新方案并重新验证；S2 硬性冲突/风险直接询问使用者并给出解决选项；S3 待确认/缺工厂原件/差异从专业网站确认或由用户给方案；S4 无专项覆盖或未索引文件执行库外重索引并给新编号；S5 条件齐备直接放行。
- **T1–T7 执行路由**：T1 询问五类出图方式并拉取工具出图后在 PS 抠图分层；T2 区分有无成品图后各软件独立操作出稿；T3/T4 先问独立要求，无则按专业网站 + Wiki + 资源库制作，最终校验以真实可信的专业网站为主并标注网址；T5 先按 T1 出效果图（跳过 PS），不复杂则问白模/材质渲染/2D+3D 混合后出 OBJ 与渲染图，结构圆润或复杂则直接出三视图并结束（不再过问）；T6 有原版按原版、无原版查专业网站；T7 汇总合规交付并规划整合前期独立工具箱的预检与打包能力。
- **当前边界**：本版已完成门禁判定、库外重索引编号、T1–T7 任务单编排、PS/AI/CDR 专用工作区写操作及 PDF/SVG/OBJ/高清图预检与安全打包闭环；严禁将索引或输出写入 `assets/设计资源库` 原件目录。

```powershell
$d = "./plugins/product-ref/skills/wenchuang-design"
python -I -B "$d/scripts/design.py" route --input "$d/references/方案示例.json" --id C --out "示例执行计划"
python -I -B "$d/scripts/design.py" reindex --out "扩展索引.json"
python -I -B tests/route_test.py
```

## 设计资源库与制作清单

[本地设计资源库](plugins/product-ref/skills/wenchuang-design/assets/设计资源库)在公开仓库中默认不随包分发受限原件，开箱按内置通用规则运行；用户可在本地放入自有 Word/PPT/PDF 规范原件，并通过 design.py reindex 在库外建立扩展索引后参与比对。校验及匹配逻辑在资源库之外。更换原件要重新审核索引和图示。当前版本不会自动学习新增文件。

可以直接要求「按本项目参数比对设计资源库，确定制作范围」。独立运行时把已整理的参数或选定方向 JSON 作为输入，未选定时分方向列出，不能相加作为交付总量。使用 --id B 可只核对 B 方案。生成的制作清单.md 适合人读，制作清单.json 包括匹配来源和 Word 原文摘录。build 与 select 也自动比对，评审页第 06 节可切换查看。仅列项目规划与部分数值差异，尚未检查真实成品文件。

```powershell
$d = "./plugins/product-ref/skills/wenchuang-design"
python -I -B "$d/scripts/design.py" scope --input "$d/references/方案示例.json" --out "示例规范核对"
python -I -B tests/scope_test.py
```
## 从需求到设计方向

在 Agent 里直接描述项目。例如「为渡口做一款给年轻人的纪念品，偏老版画，不要卡通。先梳理参数，再给三个方向。」也可以附上图文、厂版或上一版导出的 JSON。独立技能 [文创需求与创意设计](plugins/product-ref/skills/wenchuang-design/SKILL.md) 负责这一阶段。

1. 脚本从文字中提取候选项，Agent 结合上下文和参考资料校正，区分明确参数、资料约束、建议与待核信息。
2. Agent 记录元素的来源、识别特征、设计转译和使用边界，提出色板、线条、字体、构图与禁用项，创作有不同工艺取舍的方案。
3. 脚本检查字段、来源引用、方案数量、保留项和禁用词，生成离线评审页、Markdown 提案和可再读的 JSON。自动检查不能核实史实、报价、设计效果或实际工艺可行性。
4. 在评审页选定方向并导出 JSON，或在对话中直接说明选择与调整。建议与选择不同，选定后仍保留待确认参数。

本地只需 Python 3.11+ 即可运行以下示例。输出使用新目录。第二条命令使用随包的完整策划示例，真实项目请换成 Agent 根据初筛结果整理的项目文件。

```powershell
$d = "./plugins/product-ref/skills/wenchuang-design"
python -I -B "$d/scripts/design.py" intake --input "$d/references/需求示例.txt" --out "初筛.json"
python -I -B "$d/scripts/design.py" build --input "$d/references/方案示例.json" --out "示例评审"
python -I -B tests/design_test.py
```

## 环境与连接
本版可查验并补齐环境，通过本地 MCP 接入五款桌面应用。已适配 Windows x64、64 位 PowerShell、标准 CPython 3.11–3.14。请在支持脚本运行的 PowerShell 7 环境使用。下载依赖互联网，商业软件可能需要许可、账号及管理员权限。

## 使用

双击「文创环境助手.cmd」查看本机软件及磁盘余量。按回车只读退出。输入 1 只下载，输入 2 部署并配置 MCP，输入 3 直接配置已有运行环境的 MCP。再选范围，输入环境路径。可为 Blender 另选父目录。先核对目标盘，不要选择不可信文件夹或他人项目的 venv。机器切换后重新检查，不复制虚拟环境。

在 Codex 新会话里可以说「用文创工程工作室检查环境，缺什么先列出来，问我安装位置再补齐」。其他支持本地命令的 Agent 可先读根目录 AGENTS.md。插件不依赖原对话，不含原项目、商业安装包、登录信息或本机绝对路径。

## 迁移

在新电脑将完整目录解压至长期保留的位置。使用支持本地插件的 Codex CLI，在本目录运行以下命令。若插件源已注册，先核实源路径，避免重复注册。

```powershell
codex plugin marketplace add .
codex plugin add product-ref@product-ref-local
codex plugin list --marketplace product-ref-local --json
```

不能安装 Codex 插件的平台可从 [技能入口](plugins/product-ref/skills/wenchuang-environment/SKILL.md) 读取各参数。在插件目录下运行以下只读检查。

```powershell
pwsh -NoProfile -File ./plugins/product-ref/skills/wenchuang-environment/scripts/environment.ps1 -Mode Check -Json
```

## 检查范围

- 运行环境包含 Python、Tcl、Pillow、ReportLab、pypdf 、字符编码依赖和 pywin32。只在所选路径的 venv 内安装库。缓存目录为 wheels 和 downloads。依赖按文件名及 SHA256 校验，版本锁定在脚本目录。全局 pip 不参与运行。环境报告位于安装目录，包含本机路径，分享前请审阅。
- 缺少 Python 时尝试下载并安装签名有效的 Python 3.14 x64，缺少 Blender 时获取官网 4.5 LTS 便携包并比对官方哈希。已有可执行文件默认保留。软件目录参数作用于 Blender，CorelDRAW 与 Adobe 的真实安装目录由厂商向导决定。
- 缺少 CorelDRAW 时准备官方 2026 安装器。PS 和 AI 共用 Creative Cloud，下载管理器需要可用的 WinGet 源。商业安装器需有效发布者签名。用户明确选择运行时，Agent 可按技能说明启动向导。脚本不代办购买、试用注册或账号登录。PowerPoint 只检测。厂商安装器可能随时间变动，失效时请核对官方渠道。
- 只读检查不会打开这些设计软件，安装线索不代表授权、插件兼容性、项目文件读写通过。脚本不会修改原文创工程工具箱入口。
- 记住路径时在用户主目录 .product-ref/location.json 存储 root 与 softwareRoot。更换位置时再次指定目录并选择记住。只下载时不会改写位置。
- 自测入口 tests/verify.ps1 需要指定已部署环境的 -Root，测试错误路径拦截、缓存、版本匹配、重复部署和 PDF 读写。Python 与 Blender 的发布列表在测试中使用固定样本。



## 软件连接

MCP 由本插件的本地进程提供。它通过标准输入输出通信，无需网络监听、云端账号或第三方端口。程序接口保留到客户端断开为止。应用是否继续运行由软件自行决定，插件不会主动关闭用户的文档。

迁移时，在目标电脑上先配置运行环境。通过环境助手的选项 3 生成客户端配置，或在本目录运行以下命令。仅在明确需要时加 -TestAll，这会启动未运行的应用。已选定独立路径但未记住时，添加 -Root 和该路径。

```powershell
# Antigravity 主环境（自动写入插件 mcp_config.json 并执行 verify.py 自检；备份目录请移至 plugins_backup/）
pwsh -NoProfile -File ./plugins/product-ref/mcp/register.ps1 -Root "<独立运行环境>" -PhotoshopRoot "<项目工作区>/studio_workspaces/ps" -IllustratorRoot "<项目工作区>/studio_workspaces/ai" -CorelDRAWRoot "<项目工作区>/studio_workspaces/cdr" -Antigravity -Upgrade

# Codex 客户端（可选）
pwsh -NoProfile -File ./plugins/product-ref/mcp/register.ps1 -Codex
codex mcp get product-ref --json
```

其他本地客户端去掉 -Codex，合并生成的 mcp.json 中的单个服务条目，保留原配置。绝对路径由注册脚本按该机器生成。只生成配置不会替客户端加载。Codex 在新的会话中加载用户级服务，禁用或卸载工作流插件不会自动移除这个独立注册项。只移除本服务可运行 `codex mcp remove product-ref`。

| 工具 | 功能 |
| --- | --- |
| studio_status | 查询五款应用。未取得活动对象时显示 idle，可能是应用未运行或当前桌面会话不可访问。 |
| studio_connect | 传入 app 名称，复用已有连接或按需创建一个。不会修改项目或打开用户文件。 |
| studio_document | 传入 app 名称，读取文档数及当前文档的名称和基本属性。数据会返回调用方，联测报告省略名称。 |

四款桌面软件使用 Windows COM。Blender 使用独立的后台进程和默认场景，不接管已有窗口。Photoshop、Illustrator 与 CorelDRAW 通过固定工作单在工作区新建与复开，不提供任意脚本、自由编辑或打开用户工程；其余应用保持只读连接。其他平台需要能运行此本机进程，纯云端聊天不具备直接访问本机的能力。
## 02-5 Blender 与 02-6 PowerPoint（自研只读探测与本机后台执行）

本插件不捆绑、不依赖任何第三方创作者的外部 Blender / PPT 插件：

- **Blender**：本插件自带官方便携版检测/拉取与只读 MCP 探测；T5 3D 建模、白模/材质渲染与 OBJ 导出通过本机 `blender.exe --background --factory-startup --python <脚本>` 执行，并由 selfcheck（inspect_obj_mesh）自动校验网格。
- **PowerPoint / 汇报看板**：本插件自带本机 PowerPoint 只读探测；演示与工程看板结合宿主 generative_ui / HTML / Python 渲染能力生成。

所有产物统一回填本插件的 selfcheck 与 publish；ssets/设计资源库 目录严禁写入生成物。
