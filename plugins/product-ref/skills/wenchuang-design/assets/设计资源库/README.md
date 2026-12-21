# 设计资源库（开源版 · 本地自备目录）

本公开仓库出于版权与仓库体积考量，**不随包分发**内部授权的 Word 规范原件与 PPT 工程交付示意原件（合计约 22 MB）。

## 开箱即用说明

- **默认开源模式**：即使本目录为空（仅含本 `README.md`），`design.py` 的 `scope` / `build` / `route` / `selfcheck` / `publish` 仍可按内置通用文创工程规则完整离线运行。
- **接入自有企业/工厂规范**：
  1. 如需使用企业内部规范、工厂刀版指南或客户原件，可将自有文档放入本目录（本目录已配置 `.gitignore` 防止误提交 `.docx` / `.pptx` 原件），并在库外运行：
     ```powershell
     python -I -B -X utf8 scripts/design.py reindex --out 扩展索引.json
     ```
  2. 或将项目原件存放在项目工作区外部目录，通过 `--trusted-vault <资料索引.json>` 接入比对。

> **严禁向本目录写入任何生成物、项目输出、临时文件或扩展索引 JSON。**
