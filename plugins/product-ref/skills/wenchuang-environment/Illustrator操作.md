# Illustrator 操作与验收 · 0.8.3

在 Windows 当前用户桌面运行。使用已经注册的本地 MCP 和独立 Python。Illustrator 只接受固定的声明式工作单，不能从 MCP 传入脚本、命令或任意文档路径。新建 CMYK 文档，按毫米坐标绘制矩形/椭圆/路径/文字/布尔运算，文字自动转曲，另存 master.ai，导出印刷 PDF、SVG 与预览 PNG，再独立复开核对。只处理临时副本，不保存用户当前活动文档，恢复之前的活动文档、对话框和坐标设置。

## 连接

指定一个本地专用工作区（AI 输出目录）。跨电脑部署时从插件目录运行下列命令，按实际情况替换目录。已部署机器仅在更新服务或更换工作区时需要此操作。

```powershell
pwsh -NoProfile -File ./mcp/register.ps1 -Root "E:/文创运行环境" -IllustratorRoot "E:/文创项目/AI工作区" -Upgrade
```

新客户端首次注册 Codex 可以加 -Codex。其他客户端用生成的 mcp.json。启动服务时设置 WENCHUANG_AI_ROOT 可临时指定工作区（优先于 ai_workspace.json）。已有服务进程不会热加载，使用新连接获取新工具。

1. 调用 studio_connect，传 {"app":"Illustrator"}。再用 studio_document 确认连接。工作单只新建文档，操作中不要切换窗口或修改临时文件。
2. 调用 studio_ai_compose，参数为下方工作单。目录已存在、字段非法、坐标越界、CMYK 越界、图层/对象重名、路径退化或自交、刀线未闭合或文字误入刀线都会停止。超时或失败时先查输出和 Illustrator 窗口，禁止盲目重放写操作。
3. 调用 studio_ai_inspect，参数为 {"output":"矢量稿01"}。逐件复核已导出文件的 SHA-256，使用临时副本在 Illustrator 中重新打开 AI，比对画板、图层、路径锚点与控制点、CMYK、布尔面积与尺寸。用户改过的文件须另做新版本，旧报告不会为新内容背书。

## 工作单样例

坐标原点为画板左上，向右、向下为正，单位 mm。图元按从下到上排列。

```json
{
  "output": "矢量稿01",
  "width_mm": 100, "height_mm": 150, "bleed_mm": 3,
  "layers": [
    {"name": "底纹", "items": [
      {"kind":"rect","name":"纸色","box":[-3,-3,106,156],"fill":[2,3,9,0]},
      {"kind":"path","name":"云纹","nodes":[[8,33],[26,33]],"closed":false,"stroke":[4,12,35,0],"mm":0.28}
    ]},
    {"name": "CUT", "items": [
      {"kind":"path","name":"裁切","nodes":[[0,0],[100,0],[100,150],[0,150]],"closed":true,"stroke":[0,100,0,0],"mm":0.25}
    ]}
  ]
}
```

- `rect`/`ellipse` 用 `box:[x,y,宽,高]`，rect 可选 `radius` 圆角。`path` 用 `nodes`，节点为 `[x,y]` 或 `[x,y,左柄x,左柄y,右柄x,右柄y]`（三次贝塞尔），`closed` 必填。`text` 用 `at:[x,y]`、`text`、`font`（PostScript 字体名）、`size`（pt）。
- `boolean` 为 Pathfinder 运算，`op` 取 union/subtract/intersect/exclude，`inputs` 两图元，从底到顶（subtract 为底减顶）。仅轴对齐矩形有闭式面积真值，非矩形无通用真值。
- 颜色为四个 0–100 的 CMYK 数值。描边必须与 `mm` 线宽一起给。图层名以 CUT/刀线/刀版 开头为刀线层，须闭合、无填充、有描边；FOIL/烫金 描边须大于 0.2 mm，SCREEN/丝印 须达到 0.3 mm；GUIDE/NOTE 层不进印刷 PDF。文字不得放入刀线层。
- 每个输出目录含 master.ai、print.pdf、paths.svg、preview.png 和 verification.json。SVG 由真实复开的路径与控制点重建，颜色为近似屏幕色，CMYK 以 AI 和 PDF 为准。print.pdf 不含刀线和技术层，成品框与出血框由脚本设置，满版内容是否延伸到出血范围需人工按设计口径复核。
- 返回结果区分 `reopened`（文件已复开，几何与哈希一致）与 `deliverable`（可交付，独立 SVG + PDF 复检无发现），`svg_findings`/`pdf.findings` 列出复检发现。写操作绝不自动重放，RPC 中断会记录最后阶段与错误码，复开失败保留已完成创建，可仅重试只读检查。
- 测试尺寸（100×150、圆角 4、出血 3）不是产品定稿。不得把测试稿当厂版，工具不提供通用已有 AI 任意编辑、自动复原生成图、任意 DXF 导出或投产保证。

## 其他 Agent 的命令行用法

在已部署的运行环境 mcp/product-ref 目录下执行。使用独立环境 python。ai_client.py 通过标准输入输出调用同一套 MCP 工具。

```powershell
python -I -B -X utf8 ai_client.py --compose 工作单.json --report 新建记录.json
python -I -B -X utf8 ai_client.py --inspect 矢量稿01 --report 再次验证.json
```

新建测试务必更换工作单 `output` 与报告名，绝不覆盖历史。保留 PDF、SVG、AI、PNG、JSON 和实测摘要。
