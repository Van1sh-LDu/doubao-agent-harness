# Third-party notices

本项目源代码采用 MIT License（见 `LICENSE`）。内置第三方技能与依赖保留原作者权利，遵循各自许可。**逐开发者、逐技能的完整归属、数量与本地许可文件见 [docs/SKILL_CREDITS.md](docs/SKILL_CREDITS.md)。**

## 内置技能（`side_skills/`，共 257 个）

| 分组 | 数量 | 开发者 / 来源 | 许可 |
| --- | ---: | --- | --- |
| `potato/` | 60 | Lauren Tan（[backnotprop/pstack](https://github.com/backnotprop/pstack)） | MIT（`side_skills/potato/LICENSE`） |
| `matt/` | 39 | Matt Pocock（[mattpocock/skills](https://github.com/mattpocock/skills)） | MIT（`side_skills/matt/LICENSE`） |
| `addy/` | 26 | Addy Osmani（[addyosmani/agent-skills](https://github.com/addyosmani/agent-skills)） | MIT（`side_skills/addy/LICENSE`） |
| `superpowers/` | 15 | Jesse Vincent（[obra/superpowers](https://github.com/obra/superpowers)） | MIT（`side_skills/superpowers/LICENSE`） |
| `ponytail/` | 7 | Dietrich Gebert（[DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail)） | MIT（`side_skills/ponytail/LICENSE`） |
| `data/` | 21 | K-Dense Inc.（3，[K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills)）与 Nimrod Fisher（18，[nimrodfisher/data-analytics-skills](https://github.com/nimrodfisher/data-analytics-skills)） | MIT（`side_skills/data/LICENSE-K-Dense-AI.md`、`LICENSE-nimrodfisher.txt`） |
| `video/` | 27 | kajisho5（1，[kajisho5/ffmpeg-skill](https://github.com/kajisho5/ffmpeg-skill)）与 iamaanahmad（26，[iamaanahmad/agents-video-editing-skills](https://github.com/iamaanahmad/agents-video-editing-skills)） | MIT（`side_skills/video/LICENSE-kajisho5-ffmpeg-skill.txt`、`LICENSE-iamaanahmad.txt`） |
| `uiux/` | 62 | 15 个来源，见下表 | MIT / Apache-2.0 / BSD-3-Clause / CC-BY-4.0 / 官方权利保留 |

### `uiux/` 来源与许可

| 开发者 / 来源 | 数量 | 许可 | 许可 / 告知文件 |
| --- | ---: | --- | --- |
| Emil Kowalski（[emilkowalski/skills](https://github.com/emilkowalski/skills)） | 20 | MIT | `side_skills/uiux/LICENSE-emilkowalski.txt` |
| Google Labs — Stitch Skills（[google-labs-code/stitch-skills](https://github.com/google-labs-code/stitch-skills)） | 15 | Apache-2.0 | `LICENSE-Apache-2.0.txt`、`NOTICE-APACHE-SOURCES.md` |
| Claudekit（按 frontmatter `author: claudekit`；[技能文档](https://docs.claudekit.cc/docs/marketing/skills/design)） | 6 | MIT；`ui-styling/` 另附 Apache-2.0 | `LICENSE-claudekit.txt`、`ui-styling/LICENSE.txt` |
| ChromeDevTools / The Chromium Authors（[ChromeDevTools/chrome-devtools-mcp](https://github.com/ChromeDevTools/chrome-devtools-mcp)） | 3 | BSD-3-Clause | `LICENSE-chromedevtools-chrome-devtools-mcp.txt` |
| Google Gemini — DemoLab（[google-gemini/demolab](https://github.com/google-gemini/demolab)） | 2 | Apache-2.0 | `LICENSE-Apache-2.0.txt`、`NOTICE-APACHE-SOURCES.md` |
| GoogleChrome（[GoogleChrome/modern-web-guidance](https://github.com/GoogleChrome/modern-web-guidance)） | 1 | Apache-2.0 | 同上 |
| Google Labs — DESIGN.md（[google-labs-code/design.md](https://github.com/google-labs-code/design.md)） | 1 | Apache-2.0 | 同上 |
| Paul Bakaus（[pbakaus/impeccable](https://github.com/pbakaus/impeccable)） | 1 | Apache-2.0 | 同上 |
| Next Level Builder（[NextLevelBuilder/ui-ux-pro-max-skill](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill)） | 1 | MIT | `side_skills/uiux/LICENSE` |
| Bilal Abdullah Gürşen（[bilalgursen/liquid-glass](https://github.com/bilalgursen/liquid-glass)） | 1 | MIT | `LICENSE-bilalgursen.txt` |
| VoltAgent（[awesome-design-md](https://github.com/VoltAgent/awesome-design-md)） | 1 | MIT | `awesome-design-md/LICENSE` |
| Hallmark contributors | 1 | MIT | `hallmark/LICENSE` |
| Damir Sokolovsky（[unslop](https://heydamir.design/unslop)） | 1 | CC-BY-4.0 | `NOTICE-CC-BY-4.0-unslop.md`（署名保留在 `unslop/SKILL.md`） |
| 豆包官方（权利归原权利人） | 7 | 不随本项目 MIT 授权 | `NOTICE-doubao-official.md` |
| VURKIS / 本项目 | 1 | MIT | 项目 `LICENSE` |

- `doubao-ui-design/assets/phosphor/LICENSE`：Phosphor Icons，MIT（Copyright 2020-2024 Phosphor Icons），不计入技能数量。
- `uiux/unslop`（Damir Sokolovsky）与 `potato/unslop`（pstack）同名但来源不同。
- 豆包官方 7 个技能当前随仓库保留用于本地兼容；公开再分发前需确认授权或移除。

## 运行与构建依赖

- **Pillow** — HPND License，<https://python-pillow.org/>（运行时图片处理）。
- **PyInstaller** — GPLv2 with a special exception for bootloader，<https://pyinstaller.org/>（仅打包构建时使用）。
- **.NET `System.Speech`** — Windows / .NET Framework 系统组件；`WinRtSpeech.cs` 编译出的辅助程序调用系统听写，不随仓库分发第三方语音服务。
- **Inno Setup 6** — 仅构建 Windows 安装包时使用，版权归 Jordan Russell 与 Martijn Laan，许可信息见 <https://jrsoftware.org/isinfo.php>；`installer/ChineseSimplified.isl` 为社区简体中文翻译（维护者 Zhenghan Yang / Kira，<https://github.com/kira-96/Inno-Setup-Chinese-Simplified-Translation>）。

## 不随仓库分发的候选技能

筛选时未引入部分许可受限或依赖不可用外部服务的技能仓库（例如自定义限制性许可的 Remotion 技能、依赖 Scenario MCP 与账号密钥的技能）；这些内容不包含在本仓库中，相关测试与运行也不依赖它们。
