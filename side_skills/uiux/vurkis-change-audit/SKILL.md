---
name: vurkis-change-audit
description: VURKIS 概念版需求改动、实机自审与安全边界。涉及 VURKIS 界面、交互、远程控制、ICC、内存整理、HUD 等改动或验收时使用。
---

# VURKIS 改动与自审

工程：`<VURKIS_REPO>`（概念版，net10.0-windows）；部署目录：`<VURKIS_DEPLOY_DIR>`。开始前由使用者填写本机路径，不要把个人绝对路径提交到仓库。

## 1. 对象与范围
- 用户附截图或引用时，先用一句话确认“改的是截图里的哪一页、哪个控件/状态”，再动代码；不沿用上一轮的对象。
- 同一句要求可能指向两个控件时，先问清楚；先声明本轮对象是概念版还是正式版。
- 需求含“默认开启/默认关闭”时，明确是“启动默认”还是“当前状态”，并说明重启后的行为差异。

## 2. 最小方案与自审
- 改前查现有实现和偏好键，不重复造开关；不覆盖用户 `%APPDATA%\Vurkis\*.json`（尤其 `icc.json`、`game-hub.json`、`concept-prefs.json`）。
- 方案只列 2–4 条改动面（文件 / 行为 / 持久化），自审：是否超范围、是否影响自建预设、是否留下测试态。

## 3. 真实机器操作红线
- 禁止全局鼠标/键盘模拟（`SetCursorPos`、`mouse_event`、`SendInput`、`keybd_event` 等），不能抢占用户桌面；只认当前构建的 `PrintWindow(hwnd, hdc, 2)` 只读截图，不用 `CopyFromScreen` 或旧截图。
- 系统级写入（注册表、NVIDIA/DRS、服务、计划任务、文件替换）前必须先导出目标键/文件快照；写入后逐项回读；失败立即回滚；不得批量清理或写入 `SystemProfile`、`Tasks` 等共享系统键。
- 测试临时改写的偏好和系统值结束前必须恢复；未恢复前不得报告完成。

## 4. 构建与部署
- 构建：`dotnet build "<VURKIS_REPO>\VurkisNative.csproj" -c Release -v q --nologo`，必须 0 错误；确认没有新增 warning。
- 部署前先关闭旧 `VurkisConcept,PresentMon`，复制 `VurkisConcept.dll/.exe/.pdb` 到 `<VURKIS_DEPLOY_DIR>`。
- 更新 `payload.sha256` 对应行（TAB 分隔、UTF-8 无 BOM）并逐行校验 0 异常，再启动。
- 安装包必须从当前源码重新构建并核对时间/哈希；不得把旧安装包当当前包。

## 5. 实机验收与结论
- 功能至少覆盖：默认态、切换后状态、重启后是否保持；定时类用缩短间隔验证一次，再恢复正常间隔。
- 验收结论分三级：`已实测` / `已部署未点按` / `仅源码`；不得把“已部署”写成“已验收”。
- 只写改动文件、实测证据、未覆盖项；排版/尺寸/配色按 `DESIGN.md` 当前基线与源码，不复制已归档的旧方案。