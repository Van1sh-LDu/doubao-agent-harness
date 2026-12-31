# 实时链路实现与探索过程

本文记录 DBAgent Harness 当前运行中实时追加链路的实现方式、探索出这条链路的过程、接口契约与部署校验方法。目标是让读者明确：追加要求和提问如何在**不发送新消息、不暂停、不重启、不另起任务**的前提下进入豆包桌面端当前运行任务。

## 1. 目标与约束

- 已有豆包桌面端任务正在运行；追加需求/提问必须在同一个任务内被模型看到并继续执行。
- 不操作豆包窗口输入框、不点击发送、不触发新会话或新 completion。
- 追加要在当前任务的下一步立即生效，模型能区分“用户追加要求”和“工具执行结果”。
- 成功、失败、重试、重复副本都可追踪、可去重；侧窗不能伪造“已并入”。

## 2. 探索过程

### 2.1 先找“任务为什么会重启”

对豆包桌面端与本地运行时的调用链逐层检查后确认：任何通过外部“发送消息/引导/后台提交”进入对话的路径，都会走新的 completion 或改变回合边界，桌面端会显示“继续处理任务中”。因此实时链路不能挂在这类发送接口上，必须找**当前运行任务自身必然经过、且不会创建新消息的时机**。

### 2.2 定位当前任务下一次模型输入

运行中任务由模型 ↔ 工具循环推进：模型发起工具调用 → 本地工具运行时执行 → 上传工具结果 → 服务端把工具结果作为工具消息交回模型 → 模型继续当前回合。比对外部发送路径后，确定把追加要求放进**工具结果上传**：它不会创建新的用户消息，也不会结束当前回合，模型只是在本回合下一步多看到一段文本。

### 2.3 定位工具结果上传入口

检查豆包桌面端安装目录的本地前端资源目录：

```text
<豆包安装目录>/app/local_webcontents/apps/entry-moa/main.js
```

在该文件中确认两条工具结果上传路径，均运行在 `JSRuntime_Service_Moa` worker：

- 普通工具结果：`y4` 函数调用 `ot.Go.AGWUploadToolCallResultV1({ sandbox_id, device_id, tool_result })`。
- v2 工具结果：`_3` 函数调用 `ot.Go.AGWUploadToolCallResult({ sandbox_id, device_id, tool_result })`。

两处的入参 `tool_result` 都包含 `content`；在 `content` 数组末尾追加一个 `{type:"text", text:"..."}` 文本块，原工具输出不受影响，模型能同时看到工具结果与追加要求。

### 2.4 设计跨进程注入桥

`main.js` 运行在豆包进程内，侧窗是独立的 Python 桌面程序。选本机回环 HTTP 作为两者通道：

1. 侧窗启动 `InjectBridgeServer`，仅监听 `127.0.0.1:47831`，内存中维护待注入列表 `pending`、已取走待确认 `served`、已完成 `done`。
2. 补丁在上传工具结果前调用 `GET /ah_inject/next` 拉取全部待注入项；返回项包括 `msg_id` 与完整 `prompt`。
3. 补丁把返回项拼成“用户追加要求（侧窗实时并入 · 非工具输出）”文本块，追加到 `tool_result.content` 数组末尾。
4. 调用原上传函数上传工具结果；上传成功后调用 `GET /ah_inject/ack?ok=1`，桥把对应项移入 done 并生成 `done` 事件；若上传失败调用 `ack?ok=0`，桥把项放回 pending，等待下一次工具结果上传重试。
5. 同一工具调用 `tool_call_id` 上传重试时，`/ah_inject/next` 返回该工具调用已取走但尚未确认的同一批条目，保证不丢失。
6. 补丁侧拉取失败会调用 `/ah_inject/error` 上报并短暂退避；错误通过桥事件流在侧窗运行日志可见。

### 2.5 定义消息协议

侧窗为每条追加生成稳定 `msg_id`，`_steer_prompt_text()` 在提示词中强制加入：

- `【实时并入编号】<msg_id>` 与 `【防重复执行约定】`：同编号重复副本只作确认，不重复执行、不重复修改、不重复输出四步。
- 四步强制协议：`复述要求 → 自审 → 逐步自述 → 全过程自述`，必须在主对话正文可见。
- 运行中并入约束：禁止暂停、中断、重启、另起任务。
- 命中技能时的 `skill_group / skill_name / skill_path`。
- 图片清单与本地缓存路径（要求宿主读取原图）。
- 内置工程规范（每次前置、幂等）。
- 四步自动核验说明与 `--host-echo` 回写命令。

### 2.6 补齐回执与闭环

- 侧窗 `_poll_inject_events()` 消费桥事件：`queued` → `served` → `done/error`；收到 `done` 后 `_consume_injected_item()` 写 `rep-<msg_id>` 回执与 `side_feed` 事件，`delivered_via=tool_result_inject`。
- 宿主输出四步后运行 `side_agent_poll.exe --host-echo <msg_id> "<四步原文>"` 回写；侧窗读取后核验四步并写 `protocol_audit.json`。
- 缺项时 `_send_protocol_reminder()` 生成 `<msg_id>-p1` / `-p2` 沿同一注入桥补提，最多 2 次、补提项不递归核验。
- 45 秒未回写时 `_retry_unconfirmed_injects()` 使用同一 `msg_id` 重送，最多 2 次，靠提示词内防重复约定防止重复执行。
- 投递阶段由 `latest_delivery_status()` 生成：等待豆包接收 → 豆包已收到 → 已并入当前任务 → 已开始执行。

## 3. 实时链路时序

```text
用户点击「追加需求/单独提问」
  │
  ▼
side_panel.py::_direct_steer_submit()
  ├─ 技能路由/自审/图片清单
  ├─ 生成 msg_id 与 host_content
  └─ _steer_prompt_text() → _enqueue_inject_item()
        │
        ▼
InjectBridgeServer.enqueue()  [127.0.0.1:47831, pending]
        │
        ▼（当前任务下一次工具调用）
entry-moa/main.js y4 或 _3
  ├─ GET /ah_inject/next → [msg_id, prompt]
  ├─ 追加文本块到 tool_result.content
  ├─ AGWUploadToolCallResultV1 / AGWUploadToolCallResult
  └─ GET /ah_inject/ack?ok=1                 （失败 ok=0 回队）
        │
        ▼
服务端把工具结果交回模型 → 模型在同一个运行任务中看到追加要求
  ├─ 在主对话输出：复述要求 / 自审 / 逐步自述 / 全过程自述
  └─ side_agent_poll.exe --host-echo <msg_id> "<四步原文>"
        │
        ▼
side_panel.py::refresh_from_disk()
  ├─ _audit_host_echo_compliance() 核验四步
  ├─ 通过 → protocol_audit.json 记录 ✓
  └─ 缺项 → _send_protocol_reminder() 经注入桥补提（≤2 次）
```

## 4. 接口参考

### 4.1 注入桥（仅本机回环）

| 方法与路径 | 参数 | 返回/行为 |
| --- | --- | --- |
| `GET /ah_inject/next` | `via`（`y4`/`v2`）、`tool_call_id`、`tool_name`、`sandbox_id` | `{"ok":true,"items":[{"msg_id","prompt"}],"port":47831}`；无待注入返回空数组 |
| `GET /ah_inject/ack` | `ids`（逗号分隔）、`ok`（`1`/`0`）、`via`、`tool_call_id`、`tool_name`、`sandbox_id`、`error` | `ok=1` 标记 delivered 并发 `done`；`ok=0` 重新入 pending 并发失败事件 |
| `GET /ah_inject/error` | `stage`、`msg` | 记录补丁侧错误事件 |
| `GET /ah_inject/status` | 无 | `ok/port/pending/served/done/pending_ids/served_ids/last_error` |
| `GET /ah_inject/dev_enqueue` | `msg_id`、`prompt` | 仅 `AH_INJECT_DEV=1` 时可用 |

### 4.2 客户端补丁锚点

`entry-moa/main.js` 中需要匹配并替换的两个函数入口：

```text
,y4=async(e,t)=>{let r=gh("deviceId")?.trim(),i=r&&/^\d+$/.test(r)?r:void 0;_2(await ot.Go.AGWUploadToolCallResultV1({sandbox_id:e.sandboxId,device_id:i,tool_result:{...t,id:e.id,name:e.name}}))};class y6{
```

```text
let _3=async(e,t)=>{let r=gh("deviceId")?.trim(),i=await ot.Go.AGWUploadToolCallResult({sandbox_id:e.sandboxId,device_id:r&&/^\d+$/.test(r)?r:void 0,tool_result:t});return _2(i),i},_5=
```

匹配成功时，补丁把两处替换为等价的增强函数：上传前拉取注入项、把文本块追加到 `tool_result.content`、上传后按结果 ack。补丁包含 `__ahInjectBase = "http://127.0.0.1:47831"` 等标记；已含标记时 `apply` 直接返回 `ALREADY_PATCHED`，不重复修改。

### 4.3 侧窗与宿主回写

- 侧窗写 `side_replies.json`（`rep-<msg_id>` 投递回执、`echo-<msg_id>` / `host-echo` 回写记录）与 `side_feed.json`（事件流）。
- 四步核验结果写 `protocol_audit.json`，字段含 `mid/ok/missing/steps/score/chars/sig/reminded/status`。
- `side_agent_poll.exe --host-echo <msg_id> "<原文>"` 把宿主四步回写；`--echo <msg_id>` 为简短确认回写。

## 5. 关键文件与符号

| 文件 | 职责 |
| --- | --- |
| `side_panel.py` | `InjectBridgeServer`（HTTP 桥与 pending/served/done 状态）、`_direct_steer_submit()`、`_steer_prompt_text()`、`_enqueue_inject_item()`、`_poll_inject_events()`、`_consume_injected_item()`、`_consume_steered_item()`、`_retry_unconfirmed_injects()`、`latest_delivery_status()`、`check_four_step_compliance()`、`_audit_host_echo_compliance()`、`_send_protocol_reminder()` |
| `scripts/patch_entrymoa.py` | 通用入口补丁脚本：`check` / `apply` / `revert`，自动备份原 `main.js`，提供锚点检查与恢复 |
| `<豆包安装目录>/app/local_webcontents/apps/entry-moa/main.js` | 本地客户端入口；补丁位于普通/v2 工具结果上传前，运行于 `JSRuntime_Service_Moa` worker |
| `side_agent_poll.py` | 宿主回写 CLI（`--host-echo` / `--echo`），把主对话四步原文写回侧窗 |
| `tests/test_smoke.py` | 注入桥拉取/确认/失败回队/同 tool_call_id 重放、投递回执、四步核验与补提、主题与发布检查回归 |

## 6. 部署与生效步骤

1. 启动侧窗（或运行安装包），确认 `GET http://127.0.0.1:47831/ah_inject/status` 返回 `ok=true`。
2. 定位豆包客户端入口文件，先 `check` 再 `apply` 补丁：

```powershell
python scripts/patch_entrymoa.py --target "<豆包安装目录>\app\local_webcontents\apps\entry-moa\main.js" --check
python scripts/patch_entrymoa.py --target "<豆包安装目录>\app\local_webcontents\apps\entry-moa\main.js" --apply
```

3. 结束 `JSRuntime_Service_Moa` worker 进程（或重启豆包桌面端），让下一次工具调用加载打过补丁的 `main.js`。
4. 发起一个会调用工具的运行中任务；在侧窗点击「追加需求」，观察状态从“等待下一步工具回传并入”到“已随工具回传并入当前运行任务”，并核对 `/ah_inject/status` 中 `done` 计数增加。
5. 宿主回写 `--host-echo` 后检查 `protocol_audit.json`；需要恢复原状时运行：

```powershell
python scripts/patch_entrymoa.py --target "<豆包安装目录>\app\local_webcontents\apps\entry-moa\main.js" --revert "<备份文件路径>"
```

6. 豆包客户端升级后重新执行 `--check`；若锚点失配，按第 4.2 节的两处上传函数在实际 `main.js` 中重新定位，再更新补丁锚点并重新 `apply`。

## 7. 验证清单

- `python -m unittest discover -s tests -v`：注入桥、回执、重送、四步核验、主题、路由与发布检查回归通过。
- `GET /ah_inject/status`：`ok=true`、`port=47831`、`last_error` 为空、`pending_ids` 在工具回传后清空、`done` 增加。
- 时间线：追加需求显示原始内容与“自动技能”；收到 `done` 后显示 `delivered_via=tool_result_inject` 与投递阶段；宿主回写后显示四步核验结果。
- 日志：`main.js` 补丁异常写入 `/ah_inject/error` 并进入侧窗事件流；上传失败自动回队，下一轮工具结果重新携带同编号消息。

## 8. 边界

- 注入只在当前任务的下一次工具结果上传时发生；没有工具调用或任务已结束时，消息留在注入桥内存等待，不会伪造“已并入”。
- 注入桥只存在于侧窗进程生命周期内，侧窗退出后未消费条目消失。
- 补丁有效性依赖豆包客户端 `entry-moa/main.js` 的当前上传入口锚点；客户端更新后需重新检查并应用补丁。
