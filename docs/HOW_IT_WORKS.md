# 软件如何运作 · 功能实现说明

本文说明 DBAgent Harness 侧窗的模块、运行中实时注入链路、宿主回写与核验流程，以及与豆包桌面端的边界。实时链路的发现过程与接口细节另见 [REALTIME_PIPELINE.md](REALTIME_PIPELINE.md)。

## 1. 总体结构

```text
┌──────────────────────────── 侧边窗 side_panel.py ────────────────────────────┐
│ 工作台 / 技能库 / 运行日志 / 设置                                             │
│  ├─ _direct_steer_submit()：生成消息与提示词，调用 _enqueue_inject_item()     │
│  ├─ InjectBridgeServer：127.0.0.1:47831 内存队列（pending → served → done）   │
│  ├─ _poll_inject_events()：消费 queued / served / done / error 事件           │
│  ├─ _consume_injected_item() → 回执、时间线、投递阶段                          │
│  └─ 四步核验 _audit_host_echo_compliance() + 缺项补提 _send_protocol_reminder │
└──────────────────────────────────────────────────────────────────────────────┘
        ▲ GET /ah_inject/next | /ah_inject/ack | /ah_inject/error | /ah_inject/status
        │ （仅回环 HTTP，不写队列、不操作豆包界面、不发送新消息）
┌───────┴──────────────── 豆包桌面端当前运行任务 ──────────────────────────────┐
│ entry-moa/main.js（JSRuntime_Service_Moa worker）                            │
│  ├─ 普通工具结果上传 y4：AGWUploadToolCallResultV1                             │
│  └─ v2 工具结果上传 _3：AGWUploadToolCallResult                                │
│      上传前拉取待注入项 → 追加“用户追加要求（非工具输出）”文本块到 content 末尾  │
│      上传当前工具结果 → 成功后 ack（失败 ok=0 回队） → 模型继续同一个任务      │
└──────────────────────────────────────────────────────────────────────────────┘
```

核心设计原则：

- **运行中不碰豆包界面**：不聚焦窗口、不向输入框粘贴、不点击发送、不调用 `sendMode=steer`、不调用 `doubao --resume`。
- **不新建用户消息**：追加要求作为工具结果附加上下文进入当前任务，模型在同一个运行任务中直接看到，不产生新 completion，不暂停、不重启。
- **跨进程只通过本机回环注入桥**：侧窗内存队列是运行中追加的入口；`side_queue.json` 只保留为旧的兼容/空闲路径，不参与运行中实时注入。
- **每条消息可追溯**：稳定 `msg_id`、`【实时并入编号】`、`【防重复执行约定】`、投递事件、宿主回写与 `protocol_audit.json` 一一对应。

## 2. 启动与界面

- 入口 `side_panel.py` 的 `main()`：DPI 感知 → 单实例互斥体 → 创建 Tk 主窗口 `SideQueueApp` → 启动 `InjectBridgeServer`（默认端口 47831）。
- 页面：工作台（当前会话卡、投递阶段、时间线、输入区、附件、语音、停止追加）、技能库（257 项技能筛选与手动选择）、运行日志、设置（主题切换、自动技能路由与数据清理）。
- 主题：浅色暖纸（`BG #EDE9DF` / `CARD #FBF9F4` / `ACCENT #B84A2A`）与深色暖墨（`BG #1D1A17` / `CARD #292521` / `ACCENT #D97757`），偏好写入 `%LOCALAPPDATA%\SidePanel\config.json`，切换时原地重建界面，不重启进程。
- 定时器 `_tick()` 刷新注入桥事件、回执、`side_feed.json`、会话活动探测、投递阶段与四步核验状态。

## 3. Agent 发现与上下文绑定

- `load_contexts()` 聚合 `side_context.json`、其 `agents` 数组与 `agent_contexts/*.json`；同一 Agent 取心跳最新者。
- `discover_session_agents()` 只读扫描豆包 `.sessions/<thread>/agents/<agent_id>` 下的 `assignment.md` / `trajectory.jsonl` 活跃时间，派生或更新运行上下文。
- `probe_session_activity()` 读取当前绑定会话文件的 mtime，用于投递阶段在宿主未回写时提示“已开始执行 · 等待四步回写”，只对最新一条消息启用。
- 目标绑定信息包含 `agent / agent_id / thread / conversation / target_key`。

## 4. 发送前处理：自审、技能路由、图片

- `skill_router.py`：问题分类 → 具体问题抽取 → 适配度评分；协议流程词（复述、自审、自述）不参与分类；证据不足返回“不带技能”，不硬套兜底技能。
- `_review_before_send()` 调用 `harness_core.build_reviewed_envelope()` 复核需求与技能证据；命中技能写入 `skill_mode / skill_id / skill_name / skill_group / skill_path / skill_reason ...`。
- `save_image_attachment()` 把图片规范化为 ASCII 文件名 `image_<token>.png` 存到 `%LOCALAPPDATA%\SidePanel\attachments\`；`format_image_manifest()` 写入数量、显示名、尺寸、本地路径，并要求宿主先用本地图片读取工具打开每张图。`_item_copy()` 保留 `images` 与全部 `skill_*` 字段。

## 5. 运行中实时注入链路（重点）

### 5.1 侧窗入队

1. `_direct_steer_submit(kind)` 读取输入与 `_pending_images`；生成 `msg_id`、`host_content`（四步协议 + 运行中并入约束 + 用户原文 + 图片清单 + 必须输出四步的强提示）。
2. `_steer_prompt_text(item)` 组装最终提示词：硬保证四步标题齐全、前置 `【实时并入编号】` 与 `【防重复执行约定】`、附加命中技能路径、四步自动核验说明与 `--host-echo` 命令；最后经 `apply_global_rules()` 幂等前置内置工程规范 `【全局工程规范 · 当前生效】`。
3. `_enqueue_inject_item()` 调用 `InjectBridgeServer.enqueue()`，只写内存队列；`_inject_items[mid]` 保存副本用于后续重送。此路径不写 `side_queue.json`、不调用 `STEER_MESSAGE`、不触碰豆包窗口。

### 5.2 注入桥接口

`InjectBridgeServer` 在 `127.0.0.1:47831` 提供：

| 接口 | 调用方 | 作用 |
| --- | --- | --- |
| `GET /ah_inject/next?via=&tool_call_id=&tool_name=&sandbox_id=` | `main.js` 补丁 | 取走全部 pending 项并标记为 served；同一 `tool_call_id` 重试时连同该次已取走未确认项一起返回 |
| `GET /ah_inject/ack?ids=&ok=&via=&tool_call_id=&tool_name=&sandbox_id=&error=` | `main.js` 补丁 | `ok=1` 时移入 done 并推送 `done` 事件；`ok=0` 时重新放回 pending 等待下一次工具结果回传 |
| `GET /ah_inject/error?stage=&msg=` | `main.js` 补丁 | 上报补丁侧拉取或上报异常，进入侧窗事件流 |
| `GET /ah_inject/status` | 运维/自检 | 返回 `ok/port/pending/served/done/pending_ids/served_ids/last_error` |
| `GET /ah_inject/dev_enqueue` | 仅调试 | 只有 `AH_INJECT_DEV=1` 时开放测试入队 |

桥内部状态：`_pending → _served → _done_ids`；`_item_copy()` 保留 `msg_id/type/content/thread/agent/conversation/host_content/images/skill_*` 等字段；事件队列通过 `_poll_inject_events()` 交给主线程。

### 5.3 客户端入口补丁

- 目标文件：豆包客户端安装目录下 `local_webcontents/apps/entry-moa/main.js`（运行在 `JSRuntime_Service_Moa` worker）。
- 两个上传入口：普通工具结果 `y4`（`AGWUploadToolCallResultV1`）与 v2 工具结果 `_3`（`AGWUploadToolCallResult`）。
- 补丁行为：上传前以 `neotix.webFetch.fetch`（失败时回退 `fetch`）请求 `/ah_inject/next`；有返回时把
  `【用户追加要求（侧窗实时并入 · 非工具输出）】` 文本块追加到 `tool_result.content` 数组末尾；随后执行原上传；上传成功后请求 `/ah_inject/ack?ok=1`，失败则 `ok=0` 并把原异常继续抛出。
- `main.js` 补丁只在文件末尾锚点替换上述两个函数，不改其他逻辑；修改后需要结束 `JSRuntime_Service_Moa` 进程让下一次工具调用重建 worker 并加载补丁。
- 备份、检查、重打与恢复使用仓库 `scripts/patch_entrymoa.py`，详细说明见 [REALTIME_PIPELINE.md](REALTIME_PIPELINE.md)。

### 5.4 模型如何在同一个任务中看到追加要求

工具结果上传后，豆包服务端把当前工具结果作为当前回合的工具返回交给模型；模型在继续当前任务的下一步直接读到追加块，无需新用户消息、无需新 completion，因此不会触发暂停/重启。注入块明确标注“非工具输出”，并附带不得暂停、中断、重启、另起任务的约束与四步协议。

### 5.5 回执、投递阶段与重送

- `_poll_inject_events()` 收到 `served` 事件：记录“豆包已收到”，显示“等待工具结果上传确认”。
- 收到 `done` 事件：调用 `_consume_injected_item()` → `_consume_steered_item()`，写 `rep-<msg_id>` 回执与 `side_feed` 事件（`delivered_via=tool_result_inject`、`injected=true`），时间线显示原始用户追加内容与“已随工具回传实时并入（未暂停未重启）”。
- `latest_delivery_status()` 归纳四个投递阶段：等待豆包接收 → 豆包已收到 → 已并入当前任务 → 已开始执行（宿主回写优先，否则仅对最新一条用会话文件活动时间提示）。
- `_retry_unconfirmed_injects()`：进程启动后发出、已进入实时通道、45 秒内无 `host_echo/echo` 且回执未 `echoed` 的消息，按同一 `msg_id` 调用 `bridge.requeue()` 重送，最多 2 次；提示词内的防重复执行约定要求宿主看到重复编号时只作确认、不重复执行。

### 5.6 宿主回写与四步自动核验

- 宿主在豆包主对话输出四步后运行 `side_agent_poll.exe --host-echo <msg_id> "<四步原文>"`，或简短回 `--echo <msg_id>`；侧窗 `refresh_from_disk()` 读取回执并触发 `_audit_host_echo_compliance()`。
- `check_four_step_compliance(text)` 按行识别四段标题（复述要求 / 自审 / 逐步自述 / 全过程自述），要求顺序正确、每段标题后有足够实质字符，且四段中不能只是名词罗列；结果写入 `protocol_audit.json`（`ok/missing/steps/score/chars/sig/reminded`）。
- 齐全：时间线与当前会话卡显示“四步核验 ✓ 复述·自审·逐步·全过程 齐全”。
- 缺项：`_send_protocol_reminder()` 生成 `msg_id = <mid>-p1 / -p2` 的补提消息，走同一注入桥，要求宿主在主对话补齐缺项且不要重复执行原需求；同一消息最多补提 2 次，冷却 3 秒；`-p\d+$` 的补提消息不再递归核验。

### 5.7 停止追加

`_submit("stop")` 只取消侧窗待发送任务并通过 `_stop_appending_to_running()` 撤回注入桥中还没被消费的条目；不发送任何任务停止指令，不停止、不暂停、不中断豆包桌面端任务。

## 6. 技能路由与回显字段

- 自动/手动技能：`_fields_for_content()` → `skill_router.pick_skill()`（或可选联网复核）→ `_review_before_send()` → `_fields_from_match()`。
- `_item_copy()`、`_consume_steered_item()`、`_consume_injected_item()` 与 `_append_feed_event()` 透传全部 `skill_*` 字段与 `images`；时间线显示“自动技能：组 / 名称”，失败回执也保留技能与原因字段。

## 7. 图片与语音

- 图片：拖入/粘贴/选择 ≤25 MB、最多 6 张，保存 PNG 到 `%LOCALAPPDATA%\SidePanel\attachments\` 并以 ASCII 文件名缓存；注入提示词附图片清单与本地路径，要求宿主读取每张原图。
- 语音：`VoiceInputController` 启动同目录 `WinRtSpeech.exe`（`WinRtSpeech.cs` 基于 .NET `System.Speech` 本机听写），识别文本回填输入框，不依赖豆包桌面端、不上传音频。

## 8. 文件与存储

| 文件 | 作用 |
| --- | --- |
| `side_replies.json` | 投递回执、宿主 `--host-echo` 回写记录 |
| `side_feed.json` | 时间线事件流（含投递字段、技能与图片元数据） |
| `protocol_audit.json` | 四步核验记录（通过/缺项/补提次数/文本签名） |
| `side_context.json`、`agent_contexts/*.json` | Agent 运行上下文与心跳 |
| `history.json`、`harness.db` | 本地时间线与 SQLite 状态 |
| `%LOCALAPPDATA%\SidePanel\config.json` | 主题偏好等窗口配置 |
| `%LOCALAPPDATA%\SidePanel\skill_router.json` | 可选联网技能路由配置（含 API Key） |
| `%LOCALAPPDATA%\SidePanel\attachments\` | 图片附件缓存 |

## 9. 开发与自检

- 依赖见 `requirements.txt`（Python 3.12+、Pillow ≥ 10）；源码入口 `python side_panel.py`。
- 回归测试：`python -m unittest discover -s tests -v`；发布自检：`python scripts/pre_release_check.py`。
- 实时链路自检：侧窗运行后访问 `http://127.0.0.1:47831/ah_inject/status`，确认 `ok=true` 且 `pending/served/done` 合理；`entry-moa/main.js` 补丁后需重建 `JSRuntime_Service_Moa` worker。

## 10. 已知边界

1. 实时注入挂在工具结果上传路径上：当前任务必须发生下一次工具调用并回传结果；纯文本收尾或长时间无工具调用时消息留在桥内等待，不伪造回执。
2. `main.js` 补丁依赖豆包客户端当前版本的上传入口函数锚点；客户端升级覆盖文件后需重新检查锚点并打补丁，再重建 `JSRuntime_Service_Moa` worker。
3. 宿主是否实际输出四步由宿主执行决定；侧窗负责阶段提示、回写核验与缺项自动补提。
4. 注入桥只监听 `127.0.0.1`；侧窗退出后桥与内存队列消失，未消费条目不会跨进程持久化。
5. `side_skills/` 为多来源技能合集，各组许可与归属见 `THIRD_PARTY_NOTICES.md`；部分技能执行依赖 FFmpeg、Node/npx 或 Python 数据分析库。
