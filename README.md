# DBAgent Harness

豆包的 Agent 实时旁路输入工具（Agent Harness）。面向 Windows 的豆包电脑版旁路工作台：在侧边窗提交追加需求或提问，内容随当前运行任务的下一次工具结果回传实时并入同一个任务，不打断、不暂停、不重启，也不另起任务。

## 界面

![DBAgent Harness 工作台 · 浅色暖纸主题](docs/screenshots/workbench-light.png)

*工作台初始化界面：等待当前运行任务接入，消息时间线为空。*

![DBAgent Harness 工作台 · 深色暖墨主题](docs/screenshots/workbench-dark.png)

*深色暖墨主题：初始化界面与空消息时间线。*

![DBAgent Harness 技能库](docs/screenshots/skills-dark.png)

*技能库：内置 256 个技能，自动识别与手动指定共用一套路由。*

以上截图取自空数据初始化状态，不包含任何历史任务、投递记录或本机路径。

## 使用前提

- **豆包电脑版中已经有一个正在运行的任务**；本软件用于实时并行追加到当前运行任务，不是任务启动器。
- 首次使用需为豆包客户端 `entry-moa/main.js` 应用工具结果注入补丁并重建 `JSRuntime_Service_Moa` worker，详见 [docs/REALTIME_PIPELINE.md](docs/REALTIME_PIPELINE.md)。
- 没有正在运行的任务可接入时，消息留在本机实时注入桥等待下一次工具回传，不会伪造“已并入”。

## 下载与运行

- **Release 下载**：从 [GitHub Releases](https://github.com/Van1sh-LDu/doubao-agent-harness/releases/latest) 下载 `DBAgent-Harness-Setup-win64.exe`，支持 Windows 10/11 x64 与豆包电脑版。
- **源码运行**：

```powershell
python -m pip install -r requirements.txt
python side_panel.py
```

- **实时通道接入**：侧边窗启动后在本机 `127.0.0.1:47831` 提供实时注入桥；豆包桌面端本地工具运行时入口 `entry-moa/main.js` 在工具结果上传前接入 `/ah_inject/next` 与 `/ah_inject/ack`，并重建 `JSRuntime_Service_Moa` worker 使补丁生效。补丁脚本与接口说明见 [docs/REALTIME_PIPELINE.md](docs/REALTIME_PIPELINE.md)。

## 使用方式

1. 确认豆包电脑版里已有正在运行的任务，打开侧边窗并绑定当前任务。
2. 输入文字或添加图片（每张 ≤25 MB、最多 6 张），点击「追加需求」或「单独提问」。
3. 时间线展示投递阶段：等待豆包接收 → 豆包已收到 → 已并入当前任务 → 已开始执行 → 已执行完毕；宿主在主对话输出四步后回写 `--host-echo`，侧边窗同步核验结果。
4. 点击「停止追加」只取消侧边窗待发内容与尚未被消费的实时通道条目；它不会停止、暂停或中断豆包桌面端里的任务，任务继续运行。

| 按钮 | 作用 | 是否影响当前豆包任务 |
| --- | --- | --- |
| **追加需求** | 把文字/图片需求送入实时注入桥，随当前任务下一次工具结果回传并入同一任务 | 不打断、不暂停、不重启 |
| **单独提问** | 把问题送入同一实时通道，不另起任务 | 不打断、不暂停、不重启 |
| **停止追加** | 只取消侧边窗待发内容并撤回未消费条目 | 不会停止、暂停或中断豆包桌面端里的任务 |

附加能力：浅色暖纸 / 深色暖墨主题；本地技能路由（256 个内置技能，无匹配时不硬套兜底技能）；图片清单透传并要求宿主读取原图；内置工程规范；四步自述自动核验与缺项自动补提。

## 实时链路

```text
侧边窗（side_panel.py）
  └─ _direct_steer_submit() 生成 msg_id、四步协议、防重编号、图片清单、技能字段
       └─ InjectBridgeServer（127.0.0.1:47831，内存队列）
            ├─ GET /ah_inject/next   ← entry-moa main.js 在工具结果上传前拉取
            ├─ 追加文本块到 tool_result.content 末尾
            ├─ 上传当前工具结果（模型在同一个运行任务中直接看到）
            └─ GET /ah_inject/ack    → 成功写 done 事件；失败 ok=0 回队
                 └─ 侧边窗消费事件，写入 side_replies.json / side_feed.json 并刷新投递阶段
```

- 运行中追加不写 `side_queue.json`、不调用 `sendMode=steer`、不操作豆包窗口输入框。
- 实时并入发生在当前任务的下一次工具结果回传；没有正在进行的工具调用时消息留在注入桥内存中等待，不会伪造“已并入”。
- 宿主回写 `--host-echo` 后，侧边窗核验“复述要求 / 自审 / 逐步自述 / 全过程自述”四段标题与实质内容；缺项自动补提，同一消息最多 2 次，补提消息不递归触发核验。
- 45 秒未回写时按同一 `msg_id` 自动重送，最多 2 次；提示词带“实时并入编号 + 防重复执行约定”，同编号重复副本只作确认、不重复执行。

### 链路探索过程

1. 先确认“任务被重启”的来源：通过外部发送、引导或后台提交进入对话的路径都会创建新 completion 或改变回合边界，桌面端显示“继续处理任务中”，因此不能挂在发送接口上。
2. 跟随运行中任务的模型 ↔ 工具循环，定位到“本地工具运行时上传工具结果 → 服务端把工具结果交回模型”这一当前任务必经、且不创建新用户消息的时机。
3. 在豆包客户端 `entry-moa/main.js` 的 `JSRuntime_Service_Moa` worker 中找到两条工具结果上传函数：`y4`（`AGWUploadToolCallResultV1`）与 `_3`（`AGWUploadToolCallResult`）；两者入参 `tool_result.content` 都是数组，可在末尾追加上下文文本块。
4. 用仅监听回环地址的 HTTP 桥连接独立侧窗与豆包进程：上传前拉取 `next`，上传后按结果 `ack`；失败 `ok=0` 回队，同一 `tool_call_id` 重试返回同批条目，避免丢失。
5. 补齐消息协议、投递回执、`--host-echo` 回写、四步核验与缺项补提，形成从提交到确认的完整闭环。

完整接口契约、补丁锚点与部署校验步骤见 [docs/REALTIME_PIPELINE.md](docs/REALTIME_PIPELINE.md)；模块级架构见 [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md)。

## 自动技能与四步核验

- 本地路由按“问题分类 → 具体问题抽取 → 适配度评分”为 256 个内置技能打分；协议流程词（复述、自审、自述）不参与分类；无合适专项技能时明确返回“不带技能”。
- 命中技能时把 `skill_group / skill_name / skill_path` 写入注入提示词并在时间线展示；`skill_path` 指向的 `SKILL.md` 要求宿主先读取再执行。
- 每条追加要求统一带四步协议；宿主回写后 `protocol_audit.json` 记录核验结果，时间线显示“四步核验 ✓/✗ + 缺项 + 补提次数”。
- 内置工程规范随每次注入提示词自动前置：先四步自述、缺失参数用大写占位符、只写真实执行结果、失败先引用确切错误再等价重试、修改交付 `MODIFIED/DIFF/VERIFICATION/ROLLBACK`。

## 数据与隐私

- 运行时数据（`side_replies.json`、`side_feed.json`、`protocol_audit.json`、`agent_contexts/`、`history.json`、`harness.db`、附件缓存等）只保存在本机，已通过 `.gitignore` 排除，不入仓库。
- 注入桥只监听回环地址 `127.0.0.1:47831`；`/ah_inject/dev_enqueue` 仅在环境变量 `AH_INJECT_DEV=1` 时开放。
- 技能路由默认本地完成；联网复核仅在低置信且存在对应任务类别时启用，配置与 API Key 只保存在 `%LOCALAPPDATA%\SidePanel\skill_router.json`（或环境变量 `SIDE_ROUTER_API_KEY`）。
- 语音输入使用本机 Windows `System.Speech`，不上传音频。

## 已知边界

1. 实时并入依赖当前运行任务发起下一次工具调用；任务处于纯文本收尾或长时间没有工具结果回传时，注入桥会保留消息直到下一次回传。
2. 豆包桌面端升级覆盖 `entry-moa/main.js` 后需要重新打补丁并重建 `JSRuntime_Service_Moa` worker；补丁前先备份原文件。
3. 宿主是否在主对话实际输出四步由宿主决定，侧边窗负责投递阶段提示、回写核验与缺项自动补提。
4. `side_skills/` 为多来源技能合集，逐开发者归属与许可见 [docs/SKILL_CREDITS.md](docs/SKILL_CREDITS.md) 与 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)；部分视频/数据技能依赖 FFmpeg、Node/npx 或 Python 库。

## 项目结构

| 路径 | 说明 |
| --- | --- |
| `side_panel.py` | 侧边窗桌面应用：工作台、技能库、运行日志、设置、注入桥 `InjectBridgeServer`、投递阶段、四步核验 |
| `side_agent_poll.py` | 宿主回写工具：`--host-echo` / `--echo` 把主对话四步原文回写侧窗；保留 `--drain` 等读取命令 |
| `harness_core.py` | 四步契约 `HOST_WORKFLOW_CONTRACT`、发送前复核、本地存储与适配器 |
| `skill_router.py` | 问题分类 → 具体问题抽取 → 技能适配度评分与无技能判定 |
| `WinRtSpeech.cs` | Windows 本机语音听写辅助程序源码（生成 `WinRtSpeech.exe`） |
| `side_skills/` | 内置技能库（256 个，按来源分组，随附各组许可文件） |
| `scripts/` | 发布前自检脚本与入口补丁脚本 `patch_entrymoa.py` |
| `docs/` | 实时链路与探索过程、架构说明、截图、许可证与技能归属 |
| `tests/` | 注入桥、实时链路、四步核验、主题、路由与发布前检查回归测试 |

## 验证与贡献

```powershell
python scripts/pre_release_check.py
python -m unittest discover -s tests -v
```

提交前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。文档索引：[实时链路与探索过程](docs/REALTIME_PIPELINE.md) · [架构说明](docs/HOW_IT_WORKS.md) · [技能归属](docs/SKILL_CREDITS.md) · [更新日志](CHANGELOG.md) · [安全策略](SECURITY.md)。

## 许可

创作者：**Van1sh-LDu**。本项目源代码采用 MIT License，见 [LICENSE](LICENSE)；该许可仅覆盖本项目自身源码与原创内容，不覆盖任何第三方技能、商标或未包含在本仓库中的其他项目。内置第三方技能与依赖遵循各自许可，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
