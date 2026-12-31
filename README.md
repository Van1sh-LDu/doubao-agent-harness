# 豆包的 Agent 实时旁路输入工具（Agent Harness）

面向 Windows 的独立旁路工作台：在豆包电脑版 Agent 任务运行期间，从侧边窗把「追加需求 / 单独提问 / 停止任务」写入后台队列，由正在运行的任务在步骤边界直接并入当前任务。运行中**不打开豆包窗口、不粘贴输入框、不点击发送、不打断、不暂停、不重启**。

每条追加与提问默认携带四步强制协议：**复述要求 → 自审 → 逐步自述 → 全过程自述**，并要求宿主在豆包主对话中真实输出四步内容，而不是只在侧窗显示回执。

## 功能特性

- **后台旁路并入**：运行中只写 `side_queue.json`，由宿主在步骤边界调用 `side_agent_poll --watch` 消费并继续当前任务；不操作豆包主界面。
- **四步协议随消息下发**：`host_content` 内含四步流程、`no_interrupt=true` 与目标 Agent 绑定信息；队列消息按 `target_key / agent_id / thread` 定向，不被抢读。
- **257 个内置技能与自动路由**：覆盖工程、写作、UI、数据分析（21）与视频制作（27）等分组；来源开发者、数量与许可见 [docs/SKILL_CREDITS.md](docs/SKILL_CREDITS.md)。先理解问题类别与具体诉求再按适配度评分，无合适专项技能时明确返回“不带技能”，不硬套兜底技能。
- **发送前自审复核**：`harness_core.build_reviewed_envelope()` 复核技能适配证据，把最终技能路径与执行要求写入宿主指令。
- **图片与语音输入**：支持拖入、粘贴图片（≤25 MB、最多 6 张）和 Windows 本机听写回填。
- **本地优先与单实例**：桌面工作台含工作台 / 技能库 / 运行日志 / 设置四页；本地数据与可选联网路由配置均保存在本机。

## 工作原理

```text
侧边窗（side_panel.py）
  ├─ 任务运行中 → 只写 side_queue.json（host_content 四步协议 + 不打断约束）
  │                 不操作豆包界面，等待宿主任务调用 side_agent_poll --watch 并入
  └─ 无任务空闲 → 才切到豆包界面，在已绑定会话新建任务

运行中的宿主任务（每个步骤边界）
  └─ side_agent_poll.exe --watch <秒> --context-file <上下文> --agent-id <id> --thread <thread>
       ├─ 匹配到自己的条目 → 原子清理队列，写 side_replies.json / side_feed.json
       └─ 输出 NEW JSON（含 content 与 host_text 完整四步协议）
            宿主在当前对话输出 复述 → 自审 → 逐步自述 → 全过程自述，然后继续当前任务
```

- 只有**空闲新建任务**分支会使用 Windows 界面自动化；运行中分支不点击「引导/Steer」，不调用 `doubao --resume`。
- 目标 Agent 未调用 `side_agent_poll --watch` 时，消息会安全留在 `side_queue.json`，不会丢失，侧窗也不会伪造“已并入”。
- 完整架构、数据流与字段说明见 [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md)。

## 环境要求

- Windows 10 / 11
- Python 3.12+（源码运行）
- [Pillow](https://python-pillow.org/) ≥ 10（图片处理）
- [PyInstaller](https://pyinstaller.org/) 6.x（仅打包时需要）
- 语音输入使用系统自带 .NET `System.Speech`，由 `WinRtSpeech.cs` 编译出辅助程序；音频不上传

## 快速开始

```powershell
# 1. 安装运行依赖（打包时再安装 requirements-dev.txt）
python -m pip install -r requirements.txt

# 可选：启用语音输入时编译本机听写辅助程序
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:exe /out:WinRtSpeech.exe /r:System.Speech.dll WinRtSpeech.cs

# 2. 直接运行侧边窗
python side_panel.py
```

打包为单文件 exe（产物在 `dist\`，加 `-Deploy` 会同时复制到项目根目录）：

```powershell
python -m pip install -r requirements-dev.txt
powershell -ExecutionPolicy Bypass -File .\build.ps1 -Python "C:\Path\To\python.exe" -Deploy
```

打包产物：

- `实时 agent 旁路输入工具.exe`：侧边窗主程序（单文件，内嵌图标、技能库与语音组件）
- `side_agent_poll.exe`：宿主侧旁路读取器（控制台程序）
- `dist\AgentHarness-SidePanel-win64.zip`：发布压缩包（含两个 exe、文档与许可文件）

重新生成发布压缩包：

```powershell
python scripts\build_release_zip.py
```

生成 Windows 安装包（需要先安装 [Inno Setup 6](https://jrsoftware.org/isinfo.php)，并已执行上面的 `build.ps1 -Deploy`）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build_installer.ps1
```

- 产物：`dist\AgentHarness-Setup-win64.exe`。
- 安装向导支持简体中文与英文；默认按当前用户安装到 `%LOCALAPPDATA%\Programs\AgentHarness`，无需管理员权限。
- 安装后创建开始菜单快捷方式与卸载器，可选创建桌面快捷方式；卸载时保留 `side_queue.json`、`harness.db` 等本地运行数据。

## 运行中并入（宿主任务用法）

在宿主任务的步骤边界，用目标上下文文件阻塞等待新的追加或提问：

```powershell
.\side_agent_poll.exe --watch 20 `
  --context-file "agent_contexts\auto_session_xxx.json" `
  --agent-id m_xxx --thread 1234567890
```

- 有匹配消息时输出 `NEW [{...}]`，其中 `host_text` 是应带入当前任务执行的完整指令（四步协议 + 用户原文 + 适配技能路径）。
- 宿主必须在当前对话可见地输出四步内容，然后继续当前任务；不得暂停、中断、重启或另起任务。
- 其他命令：`--drain` 读取 `side_feed.json` 新事件；`--echo <msg_id>` / `--host-echo <msg_id> <text>` 把回执写回侧窗。

## 项目结构

| 路径 | 说明 |
| --- | --- |
| `side_panel.py` | 侧边窗桌面应用（Tkinter 多页面：工作台 / 技能库 / 运行日志 / 设置） |
| `side_agent_poll.py` | 宿主侧旁路读取器：`--watch` 阻塞消费队列、`--drain` 读 feed、`--echo` / `--host-echo` 回写侧窗 |
| `harness_core.py` | 四步契约 `HOST_WORKFLOW_CONTRACT`、发送前复核、本地存储与适配器 |
| `skill_router.py` | 问题分类 → 具体问题抽取 → 技能适配度评分与无技能判定 |
| `WinRtSpeech.cs` | Windows 本机语音听写辅助程序源码（生成 `WinRtSpeech.exe`） |
| `side_skills/` | 内置技能库（257 个，按来源分组，随附各组许可文件） |
| `app_icon.ico` / `app_icon.png` | 应用图标 |
| `build.ps1` | 可复现的 PyInstaller 打包脚本 |
| `installer/AgentHarness.iss` | Inno Setup 6 安装包脚本（附简体中文语言文件） |
| `tests/` | 路由、契约与发布前检查回归测试 |
| `scripts/pre_release_check.py` | 开源发布前一键自检脚本 |
| `scripts/build_release_zip.py` | 把 `dist\` 产物与文档打为发布压缩包 |
| `scripts/build_installer.ps1` | 生成 Windows 安装包 `AgentHarness-Setup-win64.exe` |
| `docs/` | 实现说明与第三方许可文件 |
| 运行时 JSON / DB / 备份 | 本机数据，已被 `.gitignore` 排除，不入库 |

## 数据与隐私

- 运行时文件（队列、回执、feed、会话上下文、历史、`harness.db`、`agent_contexts/`、`side_live/`、备份目录等）保存在本机项目目录或 `%LOCALAPPDATA%\SidePanel\`，已通过 `.gitignore` 排除。
- 技能路由默认在本地完成“问题分类 → 具体问题 → 适配度打分”，高/中置信直接采用；仅低置信且有对应任务类别时调用可选的联网复核兜底。联网配置与 API Key 只存于 `%LOCALAPPDATA%\SidePanel\skill_router.json`（或环境变量 `SIDE_ROUTER_API_KEY`），不写入源码与仓库。
- 语音识别使用本机 Windows `System.Speech`，不上传音频。
- 安全漏洞请按 [SECURITY.md](SECURITY.md) 私密报告，不要在公开 issue 中粘贴密钥或完整日志。

## 已知边界

1. **实时并入依赖宿主任务合作**：后台队列不会强行中断宿主；需要运行中的宿主任务在步骤边界调用 `side_agent_poll --watch`。未调用时消息留在队列中，不自动出现在主对话。
2. 无任务空闲时的新建任务仍通过 Windows 界面自动化把首条提示词交给豆包（仅在空闲分支，且已禁用界面 Steer）。
3. 应用仅面向 Windows 10/11 与豆包电脑版。
4. `side_skills/` 内含多来源公开技能与项目专用示例技能；逐开发者归属见 [docs/SKILL_CREDITS.md](docs/SKILL_CREDITS.md)，许可说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。豆包官方 7 个技能权利归原权利人，公开再分发前需确认授权或移除。部分视频/数据技能的执行依赖宿主环境（如 FFmpeg、Node/npx、Python 数据分析库）。

## 参与贡献

欢迎提交问题与改进，请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 和 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。提交前建议运行：

```powershell
python scripts/pre_release_check.py
python -m unittest discover -s tests -v
```

## 文档

- [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) — 架构、消息链路、技能路由、构建与边界
- [docs/SKILL_CREDITS.md](docs/SKILL_CREDITS.md) — 257 个内置技能的开发者、来源、数量与许可清单
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) — 第三方技能、依赖与许可说明
- [CHANGELOG.md](CHANGELOG.md) — 变更日志
- [SECURITY.md](SECURITY.md) — 安全策略与漏洞报告
- [CONTRIBUTING.md](CONTRIBUTING.md) — 贡献指南
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) — 社区行为准则

## 许可

本项目源代码采用 MIT License，见 [LICENSE](LICENSE)。内置第三方技能与依赖遵循各自许可，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
