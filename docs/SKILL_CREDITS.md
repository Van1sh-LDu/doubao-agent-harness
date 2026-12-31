# 内置技能开发者清单

`side_skills/` 共 **257** 个技能，分 8 组。下表按开发者/上游仓库列明数量、许可与技能名；本项目源代码的 MIT License 不覆盖第三方技能，第三方技能保留各自作者权利。

## 分组总览

| 分组 | 数量 | 开发者 / 来源 | 许可 |
| --- | ---: | --- | --- |
| `potato/` | 60 | Lauren Tan（[backnotprop/pstack](https://github.com/backnotprop/pstack)） | MIT |
| `matt/` | 39 | Matt Pocock（[mattpocock/skills](https://github.com/mattpocock/skills)） | MIT |
| `addy/` | 26 | Addy Osmani（[addyosmani/agent-skills](https://github.com/addyosmani/agent-skills)） | MIT |
| `superpowers/` | 15 | Jesse Vincent（[obra/superpowers](https://github.com/obra/superpowers)） | MIT |
| `ponytail/` | 7 | Dietrich Gebert（[DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail)） | MIT |
| `data/` | 21 | K-Dense Inc.（3）+ Nimrod Fisher（18） | MIT |
| `video/` | 27 | kajisho5（1）+ iamaanahmad（26） | MIT |
| `uiux/` | 62 | 15 个来源，详见下表 | MIT / Apache-2.0 / BSD-3-Clause / CC-BY-4.0 / 官方权利保留 |

## 工程与通用技能（165）

| 开发者 | 上游仓库 | 数量 | 许可与本地文件 | 技能 |
| --- | --- | ---: | --- | --- |
| Lauren Tan（Poteto） | [backnotprop/pstack](https://github.com/backnotprop/pstack) | 60 | MIT；`side_skills/potato/LICENSE`（Copyright 2026 Lauren Tan） | `architect`、`arena`、`automate-me`、`benchmark-checklist`、`blast-radius`、`bro`、`correct`、`create-formal-verification-skill`、`create-verification-skill`、`figure-it-out`、`how`、`in-your-own-words`、`interrogate`、`ketchup`、`ketchup-video`、`maintain-formal-verification-skill`、`maintain-verification-skill`、`make-bot-ui`、`no-comments`、`no-prose`、`poteto-help`、`poteto-mode`、`principle-attack-the-premise`、`principle-boundary-discipline`、`principle-build-the-lever`、`principle-encode-lessons-in-structure`、`principle-exhaust-the-design-space`、`principle-experience-first`、`principle-explain-the-number`、`principle-fix-root-causes`、`principle-foundational-thinking`、`principle-guard-the-context-window`、`principle-laziness-protocol`、`principle-make-operations-idempotent`、`principle-migrate-callers-then-delete-legacy-apis`、`principle-minimize-reader-load`、`principle-model-the-domain`、`principle-never-block-on-the-human`、`principle-outcome-oriented-execution`、`principle-prove-it-works`、`principle-redesign-from-first-principles`、`principle-separate-before-serializing-shared-state`、`principle-sequence-verifiable-units`、`principle-subtract-before-you-add`、`principle-test-behavior-not-implementation`、`principle-type-system-discipline`、`recall`、`reflect`、`reframe`、`setup-pstack`、`sharpen`、`show-me-your-work`、`statechart`、`swarm`、`tdd`、`teach`、`technical-writing`、`typescript-best-practices`、`unslop`、`why` |
| Matt Pocock | [mattpocock/skills](https://github.com/mattpocock/skills) | 39 | MIT；`side_skills/matt/LICENSE`（Copyright 2026 Matt Pocock） | `ask-matt`、`claude-handoff`、`code-review`、`codebase-design`、`diagnosing-bugs`、`domain-modeling`、`ea`、`git-guardrails-claude-code`、`grill-me`、`grill-with-docs`、`grilling`、`handoff`、`implement`、`implement-spec`、`improve-codebase-architecture`、`loop-me`、`migrate-to-shoehorn`、`perfect-docs`、`pr`、`prototype`、`research`、`retro`、`scaffold-exercises`、`setup-matt-pocock-skills`、`setup-ts-deep-modules`、`software-factory`、`tdd`、`teach`、`to-questionnaire`、`to-spec`、`to-tickets`、`triage`、`wait-what`、`wayfinder`、`wizard`、`writing-beats`、`writing-for-agents`、`writing-fragments`、`writing-shape` |
| Addy Osmani | [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) | 26 | MIT；`side_skills/addy/LICENSE`（Copyright 2025 Addy Osmani） | `accessibility-engineering`、`api-and-interface-design`、`browser-testing-with-devtools`、`ci-cd-and-automation`、`code-review-and-quality`、`code-simplification`、`constraint-driven-development`、`context-engineering`、`debugging-and-error-recovery`、`deprecation-and-migration`、`documentation-and-adrs`、`doubt-driven-development`、`frontend-ui-engineering`、`git-workflow-and-versioning`、`idea-refine`、`incremental-implementation`、`interview-me`、`observability-and-instrumentation`、`performance-optimization`、`planning-and-task-breakdown`、`security-and-hardening`、`shipping-and-launch`、`source-driven-development`、`spec-driven-development`、`test-driven-development`、`using-agent-skills` |
| Jesse Vincent | [obra/superpowers](https://github.com/obra/superpowers) | 15 | MIT；`side_skills/superpowers/LICENSE`（Copyright 2025 Jesse Vincent） | `brainstorming`、`diagnosing-superpowers`、`dispatching-parallel-agents`、`executing-plans`、`finishing-a-development-branch`、`receiving-code-review`、`requesting-code-review`、`subagent-driven-development`、`systematic-debugging`、`test-driven-development`、`using-git-worktrees`、`using-superpowers`、`verification-before-completion`、`writing-plans`、`writing-skills` |
| Dietrich Gebert | [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) | 7 | MIT；`side_skills/ponytail/LICENSE`（Copyright 2026 DietrichGebert） | `ponytail`、`ponytail-audit`、`ponytail-debt`、`ponytail-gain`、`ponytail-help`、`ponytail-review`、`ponytail-task-to-pr` |
| K-Dense Inc. | [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills) | 3 | MIT；`side_skills/data/LICENSE-K-Dense-AI.md`（Copyright 2025 K-Dense Inc.） | `exploratory-data-analysis`、`scientific-visualization`、`statistical-analysis` |
| Nimrod Fisher | [nimrodfisher/data-analytics-skills](https://github.com/nimrodfisher/data-analytics-skills) | 18 | MIT；`side_skills/data/LICENSE-nimrodfisher.txt`（Copyright 2026 Nimrod Fisher） | `ab-test-analysis`、`analysis-planning`、`analysis-qa`、`business-metrics-calculator`、`cohort-analysis`、`dashboard-specification`、`data-quality-audit`、`data-storytelling`、`experiment-design`、`funnel-analysis`、`metric-movement-explainer`、`metric-reconciliation`、`programmatic-eda`、`recurring-report`、`segmentation-analysis`、`sql-review`、`time-series-analysis`、`visualization-builder` |
| kajisho5 | [kajisho5/ffmpeg-skill](https://github.com/kajisho5/ffmpeg-skill) | 1 | MIT；`side_skills/video/LICENSE-kajisho5-ffmpeg-skill.txt`（Copyright 2026 kajisho5） | `ffmpeg-skill` |
| iamaanahmad | [iamaanahmad/agents-video-editing-skills](https://github.com/iamaanahmad/agents-video-editing-skills) | 26 | MIT；`side_skills/video/LICENSE-iamaanahmad.txt`（Copyright 2026 agents-video-editing-skills contributors） | `audio-mixing`、`audiocraft-audio-generation`、`blender-video-production`、`captions-subtitles`、`comfyui-ai-video`、`demucs-stem-separation`、`desktop-video-editing`、`ffmpeg-essentials`、`hyperframes-html-video`、`manim-technical-animation`、`motion-canvas-video`、`motion-design-craft`、`moviepy-python-video`、`platform-export`、`rembg-background-cutouts`、`remotion-programmatic-video`、`screen-recording-demos`、`threejs-video-scenes`、`thumbnails`、`tonejs-programmatic-audio`、`vertical-shorts`、`video-editing-router`、`video-footage-sourcing`、`video-planning`、`video-qa`、`voiceover-tts` |

## UI / UX 技能（62）

| 开发者 | 上游仓库 / 来源 | 数量 | 许可与随附文件 | 技能 |
| --- | --- | ---: | --- | --- |
| Emil Kowalski | [emilkowalski/skills](https://github.com/emilkowalski/skills) | 20 | MIT；`side_skills/uiux/LICENSE-emilkowalski.txt` | `animate`、`animate-expo`、`animation-performance`、`animation-vocabulary`、`apple-design`、`ask-sonner`、`break-ui`、`choreograph`、`emil-design-eng`、`find-animation-opportunities`、`fix-layout-shift`、`gestures`、`improve-animations`、`interrupt-ui`、`learn-taste`、`mobile-native`、`pick-ui-library`、`remove-animations`、`review-animations`、`ui-prototype` |
| Google Labs — Stitch Skills | [google-labs-code/stitch-skills](https://github.com/google-labs-code/stitch-skills) | 15 | Apache-2.0；`LICENSE-Apache-2.0.txt`、`NOTICE-APACHE-SOURCES.md` | `stitch::code-to-design`、`design-md`、`enhance-prompt`、`stitch::extract-design-md`、`stitch::extract-static-html`、`stitch::generate-design`、`stitch::manage-design-system`、`stitch::react-components`、`stitch::react-native`、`react-vite-dashboard`、`shadcn-ui`、`site-md`、`stitch-loop`、`taste-design`、`stitch::upload-to-stitch` |
| Claudekit | [ClaudeKit 技能文档](https://docs.claudekit.cc/docs/marketing/skills/design)（按 frontmatter `author: claudekit`） | 6 | MIT；`side_skills/uiux/LICENSE-claudekit.txt`；`ui-styling/LICENSE.txt` 另为 Apache-2.0 | `design`、`banner-design`、`design-system`、`brand`、`slides`、`ui-styling` |
| ChromeDevTools（The Chromium Authors） | [ChromeDevTools/chrome-devtools-mcp](https://github.com/ChromeDevTools/chrome-devtools-mcp) | 3 | BSD-3-Clause；`side_skills/uiux/LICENSE-chromedevtools-chrome-devtools-mcp.txt` | `a11y-debugging`、`debug-optimize-lcp`、`inspect-in-devtools` |
| Google Gemini — DemoLab | [google-gemini/demolab](https://github.com/google-gemini/demolab) | 2 | Apache-2.0；`LICENSE-Apache-2.0.txt`、`NOTICE-APACHE-SOURCES.md` | `gemini-frontend-design`、`nano-banana-parallax` |
| GoogleChrome | [GoogleChrome/modern-web-guidance](https://github.com/GoogleChrome/modern-web-guidance) | 1 | Apache-2.0；`LICENSE-Apache-2.0.txt`、`NOTICE-APACHE-SOURCES.md` | `modern-web-guidance` |
| Google Labs — DESIGN.md | [google-labs-code/design.md](https://github.com/google-labs-code/design.md) | 1 | Apache-2.0；`LICENSE-Apache-2.0.txt`、`NOTICE-APACHE-SOURCES.md` | `google-design-md`（规范与 `atmospheric-glass` 示例，入口为本项目包装） |
| Paul Bakaus | [pbakaus/impeccable](https://github.com/pbakaus/impeccable) | 1 | Apache-2.0；`LICENSE-Apache-2.0.txt`、`NOTICE-APACHE-SOURCES.md` | `impeccable` |
| Next Level Builder | [nextlevelbuilder/ui-ux-pro-max-skill](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) | 1 | MIT；`side_skills/uiux/LICENSE`（Copyright 2024 Next Level Builder） | `ui-ux-pro-max` |
| Bilal Abdullah Gürşen（bilalgursen） | [bilalgursen/liquid-glass](https://github.com/bilalgursen/liquid-glass) | 1 | MIT；`side_skills/uiux/LICENSE-bilalgursen.txt` | `liquid-glass` |
| VoltAgent | [VoltAgent/awesome-design-md](https://github.com/VoltAgent/awesome-design-md) | 1 | MIT；`side_skills/uiux/awesome-design-md/LICENSE`（Copyright 2026 VoltAgent） | `awesome-design-md` |
| Hallmark contributors | Hallmark 技能（随附许可文件） | 1 | MIT；`side_skills/uiux/hallmark/LICENSE`（Copyright 2026 Hallmark contributors） | `hallmark` |
| Damir Sokolovsky | [heydamir.design/unslop](https://heydamir.design/unslop)（[@heydamir](https://x.com/heydamir)） | 1 | CC-BY-4.0；`side_skills/uiux/NOTICE-CC-BY-4.0-unslop.md`；署名保留在 `unslop/SKILL.md` | `unslop` |
| 豆包官方（权利归原权利人） | 豆包官方内置技能包 | 7 | 不随本项目 MIT 授权；`side_skills/uiux/NOTICE-doubao-official.md` | `doubao-coding-develop-frontend-features`、`doubao-creative-design`、`doubao-rta-visualization`、`doubao-ui-design`、`doubao-visual-creative`、`doubao-visualization`、`html` |
| VURKIS / 本项目 | 项目专用示例技能 | 1 | MIT（与本项目源码一致） | `vurkis-change-audit` |

补充：

- 技能名按 `side_skills/manifest.json` 的 ID 列出；`stitch::` 前缀对应 `side_skills/uiux/<目录名>/`（例如 `stitch::code-to-design` 位于 `uiux/code-to-design/`）。
- `doubao-ui-design/assets/phosphor/LICENSE` 单独授权其中的 Phosphor Icons 图标资源（MIT，Copyright 2020-2024 Phosphor Icons），不计入技能数量。
- `uiux/unslop` 与 `potato/unslop` 同名但来源不同：前者属 Damir Sokolovsky（CC-BY-4.0），后者属 pstack（MIT）。
- Claudekit 6 个技能按本地 frontmatter 记录；同一套技能在公开镜像 `nextlevelbuilder/ui-ux-pro-max-skill` 的 `.claude/skills/` 也可见，若再分发请同时核对 `ui-styling/LICENSE.txt` 的 Apache-2.0 正文。
- 豆包官方 7 个技能当前随仓库保留用于本地兼容；公开仓库再分发前需确认授权或移除。

## 上游许可核验（2026-12-31）

- 已核对上游 `LICENSE` 原文：`emilkowalski/skills`（MIT，2026 Emil Kowalski）、`bilalgursen/liquid-glass`（MIT，2026 Bilal Abdullah Gürşen）、`google-labs-code/stitch-skills`（Apache-2.0）、`GoogleChrome/modern-web-guidance`（Apache-2.0）、`pbakaus/impeccable`（Apache-2.0）、`google-gemini/demolab`（Apache-2.0）、`google-labs-code/design.md`（Apache-2.0）。
- `ChromeDevTools/chrome-devtools-mcp` 上游为 **BSD-3-Clause**（Copyright 2026 The Chromium Authors），不是 Apache-2.0；已按 BSD-3-Clause 原文随附。
- `ui-ux-pro-max`：上游 MIT，Copyright 2024 Next Level Builder。
- 其余分组许可文件与版权行以 `side_skills/` 各分组随附 `LICENSE*` 文件为准。
