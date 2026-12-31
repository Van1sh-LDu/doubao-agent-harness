# 参与贡献

感谢你花时间改进 Agent Harness。提交 Issue 或 Pull Request 前，请先确认以下几点。

## 开发环境

- Windows 10 / 11
- Python 3.12+
- 安装依赖：`python -m pip install -r requirements.txt`
- 需要打包时再安装：`python -m pip install -r requirements-dev.txt`

```powershell
python side_panel.py
```

## 提交前检查

```powershell
python scripts/pre_release_check.py
python -m unittest discover -s tests -v
python -m py_compile side_panel.py skill_router.py harness_core.py side_agent_poll.py
```

- 涉及界面或交互的改动，请在本机启动侧边窗确认没有布局截断、按钮错位或异常弹窗。
- 涉及路由规则的改动，请同时更新 `tests/test_smoke.py` 中的回归用例，并确认没有误伤“复述/自审/自述”流程协议词。
- 涉及打包配置的改动，请运行 `build.ps1` 验证两个 exe 都能生成；涉及安装包配置的改动，请运行 `scripts/build_installer.ps1` 验证安装包能生成。

## 代码约定

- 保持现有分层：`side_panel.py` 负责界面与队列投递，`skill_router.py` 只做问题分类与技能评分，`harness_core.py` 放契约、存储与复核。
- 不恢复对豆包主界面的运行中 Steer/粘贴发送；运行中只允许后台队列通道。
- 新增技能或修改技能说明时，不要写入个人绝对路径、密钥、真实会话内容或截图。
- 新增第三方技能必须携带来源与许可证信息，并同步更新 `THIRD_PARTY_NOTICES.md` 与 `docs/SKILL_CREDITS.md`；许可证不清晰或限制再分发的技能不要合并。
- 修改用户可见行为时同步更新 `README.md`、`docs/HOW_IT_WORKS.md` 或 `CHANGELOG.md` 中对应的一处，不要重复堆叠说明。

## Pull Request 说明

请在 PR 描述中写清：

1. 解决什么问题，改动范围是什么；
2. 关键实现思路或取舍；
3. 实际运行过的检查与结果；
4. 尚未覆盖的边界或风险。

## 安全与隐私

- 不要在 Issue、日志或截图中公开 API Key、个人路径、会话内容或未打码的屏幕截图。
- 安全问题按 [SECURITY.md](SECURITY.md) 私密报告。

## 行为准则

参与本项目即表示同意遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
