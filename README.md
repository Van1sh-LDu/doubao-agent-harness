# 豆包的 Agent 实时旁路输入工具（Agent Harness）

如果你每天都在高强度用豆包干活、做东西，这个软件就是专门给你准备的辅助工具：**只要豆包电脑版里已经有一个正在运行的任务，你就可以在侧边窗里把临时想到的新要求、新问题实时并进当前任务，不打断、不暂停、不重启，也不用另起一个任务。** 它是日常高强度使用豆包进行工作与制作场景下最适配、最适合的实时并行追加辅助工具。

## 使用前提

- **豆包电脑版里已经有一个正在运行的任务**，并且该任务支持在步骤边界调用 `side_agent_poll --watch`。
- 本软件用于把**追加需求和提问实时并行追加到当前正在运行的任务**，不是任务启动器。
- 如果没有正在运行的任务可接入，消息不会伪造为“已并入”，只会安全留在本地队列中。

## 快速开始

```powershell
# 1. 安装运行依赖（Python 3.12+，Windows 10 / 11）
python -m pip install -r requirements.txt

# 可选：启用语音输入时编译本机听写辅助程序
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:exe /out:WinRtSpeech.exe /r:System.Speech.dll WinRtSpeech.cs

# 2. 启动侧边窗
python side_panel.py
```

## 三个按钮怎么用

| 按钮 | 作用 | 会不会发给正在运行的任务 | 会不会影响豆包任务 |
| --- | --- | --- | --- |
| **追加需求** | 把文字/图片需求实时并行并进当前运行任务，消息自带复述要求、自审、逐步自述、全过程自述四步协议 | 会，写入 `side_queue.json`，由当前任务在步骤边界读取 | 不打断、不暂停、不重启 |
| **单独提问** | 把一个问题实时并行送进当前运行任务，同样自带四步协议，由当前任务在步骤边界回答 | 会，写入 `side_queue.json` | 不打断、不暂停、不重启 |
| **停止追加**（原“停止任务”按钮） | 只停止侧边窗继续向当前运行任务追加：取消尚未发出的内容并回填输入框，撤回当前任务还没被读取的队列消息 | 不会，不写入任务停止指令 | **不会停止、暂停或中断豆包桌面端里的任务，任务继续运行** |

> “停止追加”只作用于侧边窗和本地推送队列；已经并入宿主任务、正在执行的内容无法撤回。它不会操作豆包窗口，也不会停止豆包任务。

## 怎么用

### 1. 确认任务正在运行，在侧边窗提交追加需求或提问

- 先确认豆包电脑版中已有正在运行的任务；这是使用本工具进行实时并行追加的前提。
- 打开侧边窗后，目标 Agent 默认自动跟随当前活跃任务，也可以在顶部手动选择正在运行的 Agent / 线程。
- 在输入区填写需求或问题，点击「追加需求」或「单独提问」。运行中的任务只走后台旁路队列，不触碰豆包主界面，不打断当前任务。
- 每条追加/提问都会自动携带四步协议；提交前会先做需求自审与技能自动匹配，命中技能的路径随消息一起写入任务指令。
- 支持拖入、粘贴或选择图片（≤25 MB、最多 6 张）；语音输入需先按上方命令编译 `WinRtSpeech.exe` 并放在侧边窗同目录。
- 想中止继续追加时点「停止追加」：侧边窗会取消待发送内容，并撤回当前任务尚未被读取的追加消息；**豆包任务本身不受影响**。

### 2. 让正在运行的任务接入实时并行追加

正在运行的任务在每个步骤边界运行一次阻塞读取（把参数替换为当前任务自己的上下文）：

```powershell
python side_agent_poll.py --watch 20 `
  --context-file "agent_contexts\auto_session_xxx.json" `
  --agent-id m_xxx --thread 1234567890
```

- 有匹配消息时输出 `NEW [{...}]`，其中 `host_text` 是应带入当前任务执行的完整指令（四步协议 + 用户原文 + 适配技能路径）。
- 宿主必须在当前对话可见地输出四步内容，然后继续当前任务；不得暂停、中断、重启或另起任务。
- 其他命令：`--drain` 读取 `side_feed.json` 新事件；`--echo <msg_id>` / `--host-echo <msg_id> <text>` 把回执写回侧窗。

### 3. 技能库、运行日志与设置

- **技能库**：浏览 257 个内置技能，支持按分组筛选与手动指定技能。
- **运行日志**：查看后台队列、宿主回执与错误信息，便于排查接入状态。
- **设置**：配置可选的联网复核、数据清理与界面选项；API Key 只保存在本机 `%LOCALAPPDATA%\SidePanel\skill_router.json`。

## 专业说明

本软件是面向 Windows 的实时并行追加工作台（Agent Harness），核心术语定义如下：

- **实时并行追加（并入运行中任务）**：前提是已有一个正在运行的任务；侧边窗提交的追加需求和提问在不打断、不暂停、不重启当前任务的前提下，由当前任务在步骤边界接收并继续执行。它是同一个运行中任务的实时并入，不是另起新任务，也不是多开任务并行。
- **后台旁路队列**：实现机制，通过 `side_queue.json` 把追加消息交给正在运行的任务，不操作豆包界面；“旁路”仅指通信通道。
- **四步强制协议**：每条追加/提问默认要求宿主在豆包主对话中可见地输出 `复述要求 → 自审 → 逐步自述 → 全过程自述`，而不是只在侧窗显示回执。
- **停止追加**：本地控制操作，仅取消侧边窗尚未发出的内容和当前任务尚未读取的队列条目，不向宿主任务发送停止指令，不停止豆包桌面端任务。

### 工作原理

```text
已有正在运行的任务
  └─ 侧边窗（side_panel.py）
       ├─ 追加需求 / 单独提问 → 写 side_queue.json（host_content 四步协议 + 不打断约束）
       │                        不操作豆包界面，等待当前任务调用 side_agent_poll --watch 并入
       └─ 停止追加 → 只清理本地待发送内容与当前任务未读队列，不向豆包任务发指令

运行中的宿主任务（每个步骤边界）
  └─ side_agent_poll --watch <秒> --context-file <上下文> --agent-id <id> --thread <thread>
       ├─ 匹配到自己的条目 → 原子清理队列，写 side_replies.json / side_feed.json
       └─ 输出 NEW JSON（含 content 与 host_text 完整四步协议）
            宿主在当前对话输出 复述 → 自审 → 逐步自述 → 全过程自述，然后继续当前任务
```

完整架构、数据流与字段说明见 [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md)。

### 功能特性

- **实时并行追加**：追加需求与单独提问通过后台旁路队列并入当前运行任务，不操作豆包主界面。
- **四步协议随消息下发**：`host_content` 内含四步流程、`no_interrupt=true` 与目标 Agent 绑定信息；队列消息按 `target_key / agent_id / thread` 定向，不被抢读。
- **257 个内置技能与自动路由**：覆盖工程、写作、UI、数据分析（21）与视频制作（27）等分组；来源开发者、数量与许可见 [docs/SKILL_CREDITS.md](docs/SKILL_CREDITS.md)。先理解问题类别与具体诉求再按适配度评分，无合适专项技能时明确返回“不带技能”，不硬套兜底技能。
- **发送前自审复核**：`harness_core.build_reviewed_envelope()` 复核技能适配证据，把最终技能路径与执行要求写入任务指令。
- **图片与语音输入**：支持拖入、粘贴图片（≤25 MB、最多 6 张）和 Windows 本机听写回填。
- **本地优先与单实例**：桌面工作台含工作台 / 技能库 / 运行日志 / 设置四页；本地数据与可选联网路由配置均保存在本机。

### 数据与隐私

- 运行时文件（队列、回执、feed、会话上下文、历史、`harness.db`、`agent_contexts/`、`side_live/`、备份目录等）保存在本机项目目录或 `%LOCALAPPDATA%\SidePanel\`，已通过 `.gitignore` 排除。
- 技能路由默认在本地完成“问题分类 → 具体问题 → 适配度打分”，高/中置信直接采用；仅低置信且有对应任务类别时调用可选的联网复核兜底。联网配置与 API Key 只存于 `%LOCALAPPDATA%\SidePanel\skill_router.json`（或环境变量 `SIDE_ROUTER_API_KEY`），不写入源码与仓库。
- 语音识别使用本机 Windows `System.Speech`，不上传音频。
- 安全漏洞请按 [SECURITY.md](SECURITY.md) 私密报告，不要在公开 issue 中粘贴密钥或完整日志。

### 已知边界

1. **实时并入依赖正在运行的任务**：后台队列不会强行中断宿主；需要当前正在运行的任务在步骤边界调用 `side_agent_poll --watch`。未调用或没有运行中任务时，消息会安全留在队列中，不自动出现在主对话。
2. 已在运行任务中执行的步骤无法由「停止追加」撤回；「停止追加」只影响尚未发出的本地内容和尚未被宿主读取的队列条目。
3. 应用面向 Windows 10/11 与豆包电脑版。
4. `side_skills/` 内含多来源公开技能与项目专用示例技能；逐开发者归属见 [docs/SKILL_CREDITS.md](docs/SKILL_CREDITS.md)，许可说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。豆包官方 7 个技能权利归原权利人，公开再分发前需确认授权或移除。部分视频/数据技能的执行依赖宿主环境（如 FFmpeg、Node/npx、Python 数据分析库）。

### 项目结构

| 路径 | 说明 |
| --- | --- |
| `side_panel.py` | 侧边窗桌面应用（Tkinter 多页面：工作台 / 技能库 / 运行日志 / 设置） |
| `side_agent_poll.py` | 宿主侧旁路读取器：`--watch` 阻塞消费队列、`--drain` 读 feed、`--echo` / `--host-echo` 回写侧窗 |
| `harness_core.py` | 四步契约 `HOST_WORKFLOW_CONTRACT`、发送前复核、本地存储与适配器 |
| `skill_router.py` | 问题分类 → 具体问题抽取 → 技能适配度评分与无技能判定 |
| `WinRtSpeech.cs` | Windows 本机语音听写辅助程序源码（生成 `WinRtSpeech.exe`） |
| `side_skills/` | 内置技能库（257 个，按来源分组，随附各组许可文件） |
| `app_icon.ico` / `app_icon.png` | 应用图标 |
| `tests/` | 路由、契约与发布前检查回归测试 |
| `scripts/pre_release_check.py` | 开源发布前一键自检脚本 |
| `docs/` | 实现说明与第三方许可文件 |
| 运行时 JSON / DB / 备份 | 本机数据，已被 `.gitignore` 排除，不入库 |

### 参与贡献

欢迎提交问题与改进，请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 和 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。提交前建议运行：

```powershell
python scripts/pre_release_check.py
python -m unittest discover -s tests -v
```

### 文档

- [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) — 架构、消息链路、技能路由与使用边界
- [docs/SKILL_CREDITS.md](docs/SKILL_CREDITS.md) — 257 个内置技能的开发者、来源、数量与许可清单
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) — 第三方技能、依赖与许可说明
- [CHANGELOG.md](CHANGELOG.md) — 变更日志
- [SECURITY.md](SECURITY.md) — 安全策略与漏洞报告
- [CONTRIBUTING.md](CONTRIBUTING.md) — 贡献指南
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) — 社区行为准则

## 许可

本项目源代码采用 MIT License，见 [LICENSE](LICENSE)。内置第三方技能与依赖遵循各自许可，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
