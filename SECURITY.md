# 安全策略

## 支持范围

当前公开构建接收安全报告；如使用旧构建，请先升级到最新构建后再验证。

## 私密报告漏洞

请不要在公开 Issue 中提交安全漏洞或附带密钥、真实队列、日志、截图。请在 GitHub 仓库的 **Security → Report a vulnerability** 私密提交报告；如果仓库暂未开启 Security Advisory，请先通过维护者的私密联系方式沟通后再公开细节。

报告时尽量包含：

- 受影响的构建时间、Windows 版本与复现步骤；
- 问题影响范围（例如本地文件权限、队列注入、命令执行、密钥泄露）；
- 已做的最小化验证；如涉及密钥，请先撤销或轮换后再提供必要片段。

## 安全边界

- 本工具在本地读写项目目录下的 JSON 队列、回执与 `%LOCALAPPDATA%\SidePanel\` 配置；不会主动上传队列、截图或语音内容。
- 可选联网技能路由只在本地低置信时调用用户配置的兼容接口；API Key 存于 `%LOCALAPPDATA%\SidePanel\skill_router.json` 或环境变量 `SIDE_ROUTER_API_KEY`。请限制该文件的本机访问权限，不要把 Key 提交到仓库或贴到 Issue。
- 宿主任务通过 `side_agent_poll --watch` 以当前用户权限读取队列并执行 `host_text` 中的指令。请只绑定你信任的 Agent 会话与本地环境；不要把队列文件暴露给不受信任的账号或远程共享目录。
- 内置第三方技能只提供说明与脚本，不自动安装宿主依赖（如 FFmpeg、Node 或 Python 库）；执行技能前请自行确认脚本来源与权限。
- 运行中追加/提问分支不会操作豆包主界面；只有空闲新建任务分支使用 Windows UI 自动化，且禁用界面 Steer。

## 依赖与许可

第三方依赖与技能的许可说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。发现第三方技能或依赖存在安全问题，也欢迎按上述私密渠道告知。
