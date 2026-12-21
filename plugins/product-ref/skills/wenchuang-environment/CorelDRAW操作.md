# CorelDRAW 操作与验收 · 0.8.4

在 Windows 当前用户桌面运行。使用已经注册的本地 MCP 和独立 Python。CorelDRAW 只接受固定的声明式工作单，不能从 MCP 传入脚本、命令或任意文档路径。新建毫米文档，按图层绘制矩形/椭圆/折线，设置 CMYK 描边与填充，另存 master.cdr 与指定的兼容版本，再独立复开核对。只处理本次新建的文件，不保存或关闭用户当前文档。

## 连接

指定一个本地专用工作区（CDR 输出目录）。跨电脑部署时从插件目录运行下列命令，按实际情况替换目录。已部署机器仅在更新服务或更换工作区时需要此操作。

```powershell
pwsh -NoProfile -File ./mcp/register.ps1 -Root "E:/文创运行环境" -CorelDRAWRoot "E:/文创项目/CDR工作区" -Upgrade
```

新客户端首次注册 Codex 可以加 -Codex。其他客户端用生成的 mcp.json。启动服务时设置 WENCHUANG_CDR_ROOT 可临时指定工作区（优先于 cdr_workspace.json）。已有服务进程不会热加载，使用新连接获取新工具。

1. 调用 studio_connect，传 {"app":"CorelDRAW"}。再用 studio_document 确认连接。工作单只新建文档。
2. 调用 studio_cdr_compose，参数为下方工作单。目录已存在、字段非法、坐标越界、CMYK 越界、图层/对象重名、路径退化或自交、刀线未闭合或带填充、烫金/丝印线宽不足都会停止。超时或失败时先查输出和 CorelDRAW 窗口，禁止盲目重放写操作。
3. 调用 studio_cdr_inspect，参数为 {"output":"刀版01"}。逐件复核文件 SHA-256，使用临时副本跨进程重新打开 CDR，比对页面尺寸、图层、形状数、页内相对位置、节点、CMYK 与线宽。用户改过的文件须另做新版本。

## 工作单样例

坐标原点为页面左上，向右、向下为正，单位 mm。图层按从下到上排列。

```json
{
  "output": "刀版01",
  "width_mm": 100, "height_mm": 150, "bleed_mm": 3,
  "version": 20,
  "layers": [
    {"name": "ART", "items": [
      {"kind":"rect","name":"底色","box":[0,0,100,150],"fill":[2,3,9,0]}
    ]},
    {"name": "FOIL", "items": [
      {"kind":"rect","name":"烫金框","box":[5,5,90,140],"stroke":[0,20,60,0],"mm":0.3}
    ]},
    {"name": "CUT", "items": [
      {"kind":"rect","name":"外形","box":[0,0,100,150],"stroke":[0,100,0,0],"mm":0.25},
      {"kind":"path","name":"圆角轮廓","nodes":[[10,10],[90,10],[90,140],[10,140]],"closed":true,"stroke":[0,100,0,0],"mm":0.25}
    ]},
    {"name": "FOLD", "items": [
      {"kind":"path","name":"折线","nodes":[[10,75],[90,75]],"closed":false,"stroke":[0,0,100,0],"mm":0.25}
    ]}
  ]
}
```

- `rect`/`ellipse` 用 `box:[x,y,宽,高]`；`path` 用 `nodes:[[x,y],...]` 与 `closed`（直线段，无贝塞尔）。`version` 取 0（当前版本）/15/20/21/24，非 0 时另存 `master_cdr<版本>.cdr`。
- 颜色为四个 0–100 的 CMYK 数值；描边必须与 `mm` 线宽一起给。
- 图层命名约定：`CUT`/`刀线`/`刀版` 须闭合、无填充、有描边；`FOLD`/`折线` 可开口；`FOIL`/`烫金` 描边须大于 0.2 mm；`SCREEN`/`丝印`、`WHITE`/`白墨` 须达到 0.3 mm；`GUIDE`/`NOTE` 不参与印刷。文字不进入刀线层。
- 每个输出目录含 `master.cdr`、可选的 `master_cdr<版本>.cdr` 和 `verification.json`。`verification.json` 记录页面尺寸、层顺序、每个形状的页内位置/尺寸/节点/CMYK/线宽，以及几何摘要。
- 返回结果区分 `reopened`（文件已复开，几何与摘要一致）与 `deliverable`（可交付，逐件与工作单比对通过）。写操作绝不自动重放，复开失败保留已完成创建，可只重试只读检查。
- 测试尺寸（100×150、出血 3）不是产品定稿。刀版必须以工厂原版或确认实尺重建；无厂方依据的模板须明确标记待核，不得直接投产。工具不提供通用已有 CDR 任意编辑、自动复原生成图或投产保证。

## 其他 Agent 的命令行用法

在已部署的运行环境 mcp/product-ref 目录下执行。使用独立环境 python。cdr_client.py 通过标准输入输出调用同一套 MCP 工具。

```powershell
python -I -B -X utf8 cdr_client.py --compose 工作单.json --report 新建记录.json
python -I -B -X utf8 cdr_client.py --inspect 刀版01 --report 再次验证.json
```

新建测试务必更换工作单 `output` 与报告名，绝不覆盖历史。
