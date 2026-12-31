# 软件如何运作 · 功能实现说明

本文说明 Agent Harness 豆包旁路输入工具的完整工作链路、每个功能模块的实现方式，以及当前架构边界。

## 1. 总体结构

```
┌──────────────────────────┐      写入 side_queue.json        ┌────────────────────────────┐
│ 侧边窗侧边工作台          │ ───────────────────────────────▶ │ 运行中的宿主 Agent 任务      │
│ side_panel.py            │  (host_content 四步协议+不打断)   │ 每步调用 side_agent_poll   │
│ 工作台/技能库/日志/设置    │                                    │ --watch 阻塞读取并入当前任务 │
│                          │ ◀─────────────────────────────── │ 打印 NEW JSON（含 host_text）│
│ 读 replies/feed/queue    │   side_replies.json / side_feed   └────────────────────────────┘
└────────────┬─────────────┘
             │ 仅当无运行中任务（空闲）
             ▼
   豆包桌面窗口新建任务（Windows UI 自动化，绝不点击引导/Steer）
```

核心设计原则：

- **运行中不碰豆包界面**：不聚焦窗口、不粘贴输入框、不点击发送、不点击「引导/Steer」、不调用 `doubao --resume`。
- **消息以文件为总线**：`side_queue.json` 是唯一写入队列；`side_replies.json` / `side_feed.json` 是宿主回写通道。
- **四步协议随消息一起投递**：每条追加/提问都带 `host_content`，要求宿主在当前任务中按顺序输出 复述要求 → 自审 → 逐步自述 → 全过程自述。
- **只追加并入，不打断**：队列条目带 `no_interrupt=true` 与运行中并入约束；宿主读取后继续当前任务。

## 2. 启动与界面

- 入口 `side_panel.py` 的 `main()`：开启 DPI 感知 → `acquire_single_instance()` 使用 Windows 命名互斥体保证全局单实例（已有实例时聚焦旧窗口）→ 创建 Tk 主窗口 `SideQueueApp`。
- 页面：工作台（对话 / Agent / 线程 / 任务绑定、时间线、输入区、右侧控制栏）、技能库（257 项技能、筛选与手动选择）、运行日志、设置（联网自审与数据）。
- 主题资源集中在顶部颜色常量；图标、技能库、语音组件由 `resource_path()` 从 PyInstaller 解包目录或脚本目录读取；`ensure_side_skills()` 首次运行及版本升级时把内嵌 `side_skills/` 释放到 exe 同目录。
- 定时器 `_tick()` 每 `POLL_MS` 刷新磁盘队列、回执、上下文与页面状态。

## 3. Agent 发现与上下文绑定

- `load_contexts()` 聚合三处上下文：`side_context.json` 顶层、其 `agents` 数组、`agent_contexts/*.json`；同一 Agent 以心跳最新者为准。
- `discover_session_agents()` 只读扫描豆包 `.sessions/<thread>/agents/<agent_id>` 下的 `assignment.md` / `trajectory.jsonl` 活跃时间，发现真实 Agent；`probe_session_activity()` 进一步探测会话 workspace 活跃度，并在心跳过期时派生 `agent_contexts/auto_session_*.json` 运行上下文。
- 目标选择：自动跟随当前活跃 Agent，或用户手动选择 `_manual_agent_key`；绑定信息含 `agent / agent_id / thread / conversation / target_key`。
- `_task_active_for_merge()` 判断是否走运行中旁路：运行中/暂停/等待或状态不明一律视为活跃（宁可排队也不碰窗口）；只有明确 done/stopped/error/idle 才认为空闲。

## 4. 发送前自审与技能路由

- 技能库 `load_side_skills()` 扫描 `side_skills/<group>/**/SKILL.md` 的 frontmatter（name/description），按组和偏好排序。
- `skill_router.py` 先分类问题（故障修复、发布打包、UI 打磨、前端功能、文档写作、数据分析/指标分析、视频剪辑/视频制作、科研绘图等对象类别），再抽取具体问题与命中词，按类别先验（主/次/备选技能）+ 直接证据 + 描述词义给全部 257 个技能打分；显式点名优先。命中证据不足或无适配类别时返回“不带技能”，不再兜底 `potato:poteto-mode`；“复述/自审/自述/逐步自述”等流程协议词不参与任务分类。
- 可选联网路由 `route_skill_network()`：本地高/中置信直接采用；仅本地低置信且属于有专项技能的任务类别时，联网复核候选技能兜底；联网返回 `none` 或不可用时回退本地分类结果，不阻塞发送。API Key 只存 `%LOCALAPPDATA%\SidePanel\skill_router.json` 或环境变量 `SIDE_ROUTER_API_KEY`。
- `_review_before_send()` 调用 `harness_core.build_reviewed_envelope()` 做需求自审与技能适用性复核；复核把分类命中词 `skill_terms` 与问题类别作为可解释证据，无证据的不合适技能自动清空。选中技能路径会写进队列条目并在 `host_text` 末尾追加“先读取 SKILL.md 并按其执行”。

## 5. 运行中追加/提问：后台队列链路（重点）

1. 侧窗提交 `_submit_content()` → 先做发送前自审与技能路由 → `_task_active_for_merge()` 为真时直接调用 `_queue_into_running()` 并返回，**不调用任何豆包窗口自动化**。
2. `_queue_into_running()` 生成条目：
   - 基础字段：`type`（add/ask/stop）、`content`、`msg_id`、`created_at`、`target_key`、`agent_id`、`agent`、`thread`、`conversation`；
   - 协议与约束：`host_content`（`harness_core.HOST_WORKFLOW_CONTRACT` 四步协议 + 运行中并入约束“禁止暂停、中断、中止、结束或重新开始当前任务，禁止另起新任务” + 用户原文/图片清单 + 必须实际输出四步的强提示）、`no_interrupt=true`、`harness_required=true`、`source=side_panel_queue`；
   - 技能与复核字段、图片清单可选。
3. `append_item()` 重新读取磁盘队列后尾部追加并原子保存 `side_queue.json`；侧窗立即刷新并把条目显示在时间线，状态提示“后台旁路已投递”。
4. 运行中的宿主任务在自身步骤边界运行：
   ```powershell
   side_agent_poll.exe --watch 20 --context-file <自己的上下文json> --agent-id <id> --thread <thread>
   ```
   `run_one_shot()` 每 0.18s 读取队列，`item_matches()` 按 `target_key` / `agent_id` / `thread` 匹配本 Agent 条目，其他 Agent 的条目不会被取走。
5. 命中后 `commit_matches()` 重新加锁式读写队列，只移除匹配条目，同时写：
   - `side_replies.json`：回执（包含“已直接并入当前任务，不打断、不暂停、不停止、不重启”以及四步要求）；
   - `side_feed.json`：事件（含 `harness_required`、`no_interrupt`、四步字段）；
   - 更新上下文心跳，保持任务运行状态。
6. `make_reply_and_event()` 为每条 `NEW` 结果附加 `host_text`：**优先使用侧窗写入的 `raw.host_content`**（完整四步协议 + 不打断约束），若带技能路径再追加技能指令；没有 `host_content` 时回退到内置契约文本。
7. `--watch` 以 UTF-8 输出 `NEW [...]`（已修复冻结 exe 默认 GBK 导致宿主读到中文乱码的问题），宿主读取 `host_text`，在主对话按顺序输出 复述要求 → 自审 → 逐步自述 → 全过程自述，并继续执行原任务，不暂停、不重启。
8. 侧窗 `_tick()` → `refresh_from_disk()` 发现队列条目被消费后，把它归档到时间线（`history.json` 同步），并显示宿主回执；`--echo` / `--host-echo` 可把宿主输出写回 `side_replies.json` 与 feed。

### 停止与继续

- `stop` 条目同样只写队列；`host_content` 要求宿主在当前任务内安全停止后续步骤、不重启不另起任务。若用户在停止后又在主对话继续下一条指令，宿主按最新主对话指令处理，不会因为旧停止条目中断新请求。

## 6. 无任务空闲：新建任务（唯一使用窗口自动化的分支）

- `_submit_content()` 仅在 `active_task == False` 且存在豆包窗口与已绑定目标对话时调用 `_submit_doubao_real()`。
- `_submit_doubao_real()` 首先再次检查 `_task_active_for_merge()`，运行中直接拒绝并提示“只允许旁路队列直插”。
- 它用 `harness_core.build_reviewed_envelope()` 组装带四步协议的 `final_prompt`，通过 `run_doubao_bridge()` 启动一次 PowerShell UI Automation 脚本（`BRIDGE_PS` 常量）：按窗口句柄与标题定位豆包窗口 → 确认目标会话 → 聚焦输入框 → 粘贴文本/图片 → 点击发送 → 校验输入框清空。
- 调用参数固定 `steer=False`：不寻找“排队消息”chip、不点击「引导/Steer」；避免在判断误差或竞态下对运行中任务做界面并入。旧版 UI Steer、`--live` 监听、CLI resume 已从代码移除。

## 7. 图片与语音输入

- 图片：`save_image_attachment()` 把拖入/粘贴/选择的图片规范化保存为 `attachments/` 下 PNG（≤25 MB、最多 6 张），生成 `{id,name,path,width,height}` 列表；发送时由 `format_image_manifest()` 生成清单附加到 `host_content`，条目同时保存 `images` 字段。
- 语音：`VoiceInputController` 启动同目录 `WinRtSpeech.exe`（`WinRtSpeech.cs` 基于 .NET `System.Speech` 的 Windows 本机听写），通过输出文件不断读取中间/最终识别文本并回填输入框，实现边说边显示；不依赖豆包桌面端，不上传音频。

## 8. 文件与存储

| 文件 | 作用 |
| --- | --- |
| `side_queue.json` | 待宿主消费的后台队列（唯一跨进程写入口） |
| `side_replies.json` | 宿主回执 / 侧窗回显 |
| `side_feed.json` | 宿主事件流（含四步字段、目标任务等） |
| `side_feed_cursor.json` | 侧窗/宿主读取 feed 的游标 |
| `side_context.json`、`agent_contexts/*.json` | 各 Agent 的运行上下文与心跳 |
| `history.json` | 侧窗时间线归档（按 `_seq` 排序） |
| `harness.db` | Harness 本地 SQLite 存储（消息、技能、适配器等状态） |
| `%LOCALAPPDATA%\SidePanel\*` | 窗口配置、技能路由配置（含 API Key）、历史等本地数据 |

## 9. 打包

- `build.ps1` 使用 PyInstaller 6 单文件模式打包两个程序：
  - `side_agent_poll.exe`：控制台程序，内嵌 `harness_core`；
  - `实时 agent 旁路输入工具.exe`：窗口程序，内嵌 `app_icon.ico`、`side_skills/`、`WinRtSpeech.exe`、`harness_core` 与 Pillow 图像模块。
- 脚本源码、`side_skills/` 与 `WinRtSpeech.cs` 位于项目根目录；`-Deploy` 将产物复制到根目录替换旧 exe。源码不含硬编码个人路径或密钥，运行时生成的 JSON/数据库/备份已加入 `.gitignore`。
- 开发与发布检查：安装 `requirements-dev.txt` 后可运行 `python scripts/pre_release_check.py` 与 `python -m unittest discover -s tests -v`；发布压缩包由 `dist/` 产物与根目录文档重新打包，详见 `README.md`。
- Windows 安装包：`scripts/build_installer.ps1` 调用 Inno Setup 6 编译 `installer/AgentHarness.iss`，把两个 exe 与文档、许可打入 `dist\AgentHarness-Setup-win64.exe`；默认按当前用户安装到 `%LOCALAPPDATA%\Programs\AgentHarness`，创建开始菜单快捷方式与卸载器，卸载时清理解包的 `side_skills\` 缓存并保留本地运行数据。

## 10. 已知边界（如实说明）

1. **实时并入依赖宿主任务调用 `side_agent_poll --watch`**：软件无法强制外部正在运行的 Agent 执行某个命令；若任务未在步骤边界调用该命令，消息会安全留在 `side_queue.json`，不会丢失，但不会自动出现在主对话。侧窗不会伪造已并入回执。
2. 空闲新建任务仍使用 Windows 界面自动化（仅在确认空闲后），非 Windows 平台不可用；且仅面向豆包电脑版。
3. 停止指令需要宿主在其步骤边界读取并遵守；若同时存在更新的主对话请求，以主对话最新指令为准。
4. `side_skills/` 为多来源技能合集，各组许可与归属见 `THIRD_PARTY_NOTICES.md`；部分技能的执行依赖宿主环境（如 FFmpeg、Node/npx、Python 数据分析库）。
