---
name: google-design-md
description: Google DESIGN.md 视觉规范格式（design tokens YAML + 设计理由 prose）与 atmospheric-glass 液态玻璃示例。用于创建/校验 DESIGN.md、定义颜色/字体/间距/圆角/层级/动效 token，或按 Google 的 Design.md 规范统一界面视觉语言。
---

# Google DESIGN.md

本技能是 VURKIS 之前实际用过的 Google DESIGN.md 规范包，入口说明由这份 `SKILL.md` 提供，完整规范与示例都在本目录内。

## 何时使用
- 需要创建、重写或校验 `DESIGN.md`；
- 需要把现有界面的颜色、字体、间距、圆角、层级、动效沉淀成可执行的设计规范；
- 需要参考 Google `atmospheric-glass`（氛围玻璃）的 token 与视觉写法。

## 必读文件
1. `README.md`：DESIGN.md 的格式总览与 lint 用法。
2. `docs/spec.md`：完整的 token schema、章节顺序和字段约束。
3. `PHILOSOPHY.md`：这套格式背后的设计理念。
4. `examples/atmospheric-glass/DESIGN.md`、`design_tokens.json`、`tailwind.config.js`：可借鉴的玻璃质感示例。

## 执行规则
- 写 `DESIGN.md` 时同时包含机器可读的 YAML front matter（颜色、字体、间距、圆角等 token）与人类可读的设计理由；字段名、章节顺序以 `docs/spec.md` 为准，不自行编造。
- 写之前先核对当前项目源码与实际界面；已有 `DESIGN.md` 可能与代码漂移，以源码和实机截图为准，再更新文档。
- 完成后可运行格式与对比度校验：`npx @google/design.md lint DESIGN.md`；把报错修到通过，或说明无法执行的校验项。
- 不要把 React 组件或 Tailwind 配置直接套到原生桌面工程；只迁移 token、材质参数与规则。
