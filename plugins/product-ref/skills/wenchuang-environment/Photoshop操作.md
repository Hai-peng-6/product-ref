# Photoshop 操作与验收 · 0.8.2

在 Windows 当前用户桌面运行。使用已经注册的本地 MCP 和独立 Python。Photoshop 只接受固定的图层工作单，不能从 MCP 传入脚本、命令或任意文档路径。新建 8 位 RGB 文档，另存分层 PSD，导出画布及各层 PNG，复开检查。只处理副本，不保存当前活动文档。关闭本次创建的临时文档，恢复之前的活动文档、对话框和标尺设置。

## 连接

指定一个本地专用工作区，将输入图片副本放入其中。跨电脑部署时从插件目录运行下列命令，按实际情况替换目录。已部署机器仅在更新服务或更换工作区时需要此操作。

```powershell
pwsh -NoProfile -File ./mcp/register.ps1 -Root "E:/文创运行环境" -PhotoshopRoot "E:/文创项目/PS工作区" -Upgrade
```

新客户端首次注册 Codex 可以加 -Codex。其他客户端用生成的 mcp.json。启动服务时设置 WENCHUANG_PS_ROOT 可临时指定工作区。已有服务进程不会热加载，使用新连接获取新工具。

1. 调用 studio_connect，传 {"app":"Photoshop"}。再用 studio_document 确认连接。工作单只新建文档。操作中不要切换窗口或修改临时文件。
2. 调用 studio_ps_compose，参数为下方工作单。新目录已存在、字段非法、路径越界、文件类型不符、选区自交、空图层或复开不符都会停止。超时或失败时先查输出和 PS 窗口，禁止盲目重放。
3. 调用 studio_ps_inspect，参数为 {"output":"分件01"}。逐件复核已导出文件的 SHA-256，使用临时副本在 PS 中重新打开 PSD，比对画布、分辨率、图层、蒙版、顺序及属性。用户改过的文件须另做新版本，旧报告不会为新内容背书。

## 工作单样例

输入图为 1200 × 800 像素，此例沿中线切分演示。实际生产要先核对已生成的分解图。

```json
{
  "output": "分件01",
  "width": 1200, "height": 800, "ppi": 300, "background": "transparent",
  "layers": [
    {"name":"原图", "source":"分解图.png", "visible":false, "locked":true},
    {"name":"左件", "source":"分解图.png", "rect":[0,0,600,800]},
    {"name":"右件", "source":"分解图.png", "polygon":[[600,0],[1200,0],[1200,800],[600,800]]}
  ],
  "coverage":{"rect":[0,0,1200,800],"layers":["左件","右件"]}
}
```

- layers 按自下而上排列。source 用工作区相对路径和正斜杠。支持方向已校正的单帧 RGB JPEG、RGB 或 RGBA PNG。原像素尺寸导入。x 和 y 是左上角偏移，默认 0。visible、locked、opacity 控制可见性、锁定、不透明度。background 支持 transparent 或 white。
- rect 传左上右下四个像素边界。polygon 传画布像素坐标。两者选一个生成可编辑蒙版。holes 可传多个需要减去的多边形。轮廓由工作单明确指定。最小 1 层，最多 40 层，画布上限 3600 万像素，总像素预算 1.8 亿。建议用明确的件号命名。
- coverage 可选。只对需要无缝拼回的区域启用。以导出图层的非零透明度像素统计指定矩形内缺口和重叠，必须均为零。天然留白、透明零件及有意叠印不应套用。几何检查不能判定图案是否正确。
- 每个输出目录含 project.psd、preview.png、按输入顺序编号的 part_1.png 等，以及 verification.json。各层 PNG 保留原画布大小和对位。隐藏底图也会单独导出，注意筛选交付文件。
- 实际设计按文创设计技能的交付核验执行，先生成并核对分解图，再进 PS。工作单不会自动识别产品结构、补画遮挡部分或完成 CMYK 印前核准。测试概念板不能替代正式分件图。

## 其他 Agent 的命令行用法

在已部署的运行环境 mcp/product-ref 目录下执行。使用独立环境 python。ps_client.py 通过标准输入输出调用同一套 MCP 工具。

```powershell
python -I -B -X utf8 ps_client.py --compose 工作单.json --report 新建记录.json
python -I -B -X utf8 ps_client.py --inspect 分件01 --report 再次验证.json
```

