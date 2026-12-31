#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""开源发布前自检：文档完整性、隐私/密钥、技能清单、路由回归与许可归属。"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

REQUIRED_FILES = [
    "LICENSE", "README.md", "CONTRIBUTING.md", "SECURITY.md", "CODE_OF_CONDUCT.md",
    "CHANGELOG.md", "THIRD_PARTY_NOTICES.md", ".gitignore", ".gitattributes", ".editorconfig",
    "requirements.txt",
    "docs/HOW_IT_WORKS.md", "docs/REALTIME_PIPELINE.md", "docs/SKILL_CREDITS.md", "docs/licenses/Apache-2.0.txt",
    "scripts/pre_release_check.py", "scripts/patch_entrymoa.py", "tests/test_smoke.py",
    ".github/workflows/ci.yml", ".github/PULL_REQUEST_TEMPLATE.md",
    ".github/ISSUE_TEMPLATE/bug_report.yml", ".github/ISSUE_TEMPLATE/feature_request.yml",
    ".github/ISSUE_TEMPLATE/config.yml",
]

# 打包、安装包制作与发布压缩包脚本只保留在本地，不进入开源仓库。
FORBIDDEN_REPO_FILES = [
    "build.ps1", "requirements-dev.txt", "installer/AgentHarness.iss",
    "installer/ChineseSimplified.isl", "scripts/build_installer.ps1",
    "scripts/build_release_zip.py",
]

REQUIRED_UIUX_ATTRIBUTION_FILES = [
    "side_skills/uiux/LICENSE",
    "side_skills/uiux/LICENSE-Apache-2.0.txt",
    "side_skills/uiux/LICENSE-emilkowalski.txt",
    "side_skills/uiux/LICENSE-bilalgursen.txt",
    "side_skills/uiux/LICENSE-claudekit.txt",
    "side_skills/uiux/LICENSE-chromedevtools-chrome-devtools-mcp.txt",
    "side_skills/uiux/NOTICE-APACHE-SOURCES.md",
    "side_skills/uiux/NOTICE-CC-BY-4.0-unslop.md",
    "side_skills/uiux/NOTICE-doubao-official.md",
    "side_skills/uiux/awesome-design-md/LICENSE",
    "side_skills/uiux/hallmark/LICENSE",
    "side_skills/uiux/ui-styling/LICENSE.txt",
]

REQUIRED_IGNORES = [
    "side_queue.json", "harness.db", "agent_contexts/", "side_live/",
    "skill_router.json", "host_targets.json", "backup_*/", ".env", "*.key", "*.exe",
]

EXPECTED_GROUPS = {
    "potato": 60, "matt": 39, "addy": 26, "superpowers": 15,
    "ponytail": 7, "data": 21, "video": 27, "uiux": 61,
}

SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"Authorization:\s*Bearer\s+[A-Za-z0-9._-]{20,}", re.I),
]
PERSONAL_PATH_PATTERNS = [
    re.compile(r"C:\\Users\\[^\\\s\"`]+", re.I),
]
SKIP_DIRS = {".git", "backup_20261231_pre_agent_discovery", "dist", "build", "side_live", "agent_contexts", "__pycache__"}
SKIP_DIR_PREFIX = "backup_"
SCAN_SUFFIXES = {".py", ".md", ".txt", ".json", ".yml", ".yaml", ".ps1", ".cs", ".toml", ".cfg", ".ini"}


def main() -> int:
    errors: list[str] = []
    notes: list[str] = []

    # 1. 必备文档
    for rel in REQUIRED_FILES:
        p = ROOT / rel
        if not p.is_file() or p.stat().st_size == 0:
            errors.append(f"缺少或为空：{rel}")
    for rel in FORBIDDEN_REPO_FILES:
        if (ROOT / rel).exists():
            errors.append(f"打包/安装包文件不应纳入开源仓库：{rel}")

    # 2. .gitignore 与版本文件
    gi = (ROOT / ".gitignore").read_text(encoding="utf-8") if (ROOT / ".gitignore").is_file() else ""
    gi_lines = {line.strip() for line in gi.splitlines() if line.strip() and not line.strip().startswith("#")}
    for pat in REQUIRED_IGNORES:
        if pat not in gi_lines:
            errors.append(f".gitignore 缺少规则：{pat}")
    if "side_skills/skills_version.txt" in gi_lines or "side_skills/" in gi_lines:
        errors.append(".gitignore 不应忽略 side_skills/skills_version.txt 或整个 side_skills/")

    # 3. 密钥与个人绝对路径扫描（核心源码、文档、技能库）
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(SKIP_DIR_PREFIX)]
        for name in filenames:
            p = Path(dirpath) / name
            if p.suffix.lower() not in SCAN_SUFFIXES:
                continue
            try:
                if p.stat().st_size > 8 * 1024 * 1024:
                    continue
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            scanned += 1
            rel = p.relative_to(ROOT).as_posix()
            for rx in SECRET_PATTERNS:
                if rx.search(text):
                    errors.append(f"疑似密钥/私钥：{rel}")
            for rx in PERSONAL_PATH_PATTERNS:
                m = rx.search(text)
                if m:
                    errors.append(f"个人绝对路径：{rel} :: {m.group(0)[:60]}")

    # 4. 技能清单与许可文件
    import side_panel as sp
    skills = sp.load_side_skills(ROOT / "side_skills")
    counts = Counter(s.get("group") for s in skills)
    for group, expected in EXPECTED_GROUPS.items():
        if counts.get(group, 0) != expected:
            errors.append(f"技能组 {group} 数量异常：{counts.get(group, 0)} != {expected}")
    if len(skills) != sum(EXPECTED_GROUPS.values()):
        errors.append(f"技能总数异常：{len(skills)} != {sum(EXPECTED_GROUPS.values())}")
    manifest_path = ROOT / "side_skills" / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("count") != len(skills):
            errors.append(f"manifest.count={manifest.get('count')} 与技能数 {len(skills)} 不一致")
        for item in manifest.get("skills", []):
            mpath = str(item.get("path") or "")
            if re.match(r"^[A-Za-z]:[\\/]", mpath) or mpath.startswith("\\\\") or mpath.startswith("/"):
                errors.append(f"manifest.skills 含绝对路径：{item.get('id')}")
    except Exception as exc:
        errors.append(f"manifest.json 无法读取：{exc}")
    for group in EXPECTED_GROUPS:
        gdir = ROOT / "side_skills" / group
        if not gdir.is_dir():
            errors.append(f"缺少技能目录：side_skills/{group}")
            continue
        has_license = any(p.name.upper().startswith("LICEN") for p in gdir.rglob("*") if p.is_file())
        if not has_license:
            errors.append(f"side_skills/{group} 缺少许可文件")

    for rel in REQUIRED_UIUX_ATTRIBUTION_FILES:
        p = ROOT / rel
        if not p.is_file() or p.stat().st_size == 0:
            errors.append(f"缺少或为空的技能归属/许可文件：{rel}")

    credits = (ROOT / "docs" / "SKILL_CREDITS.md").read_text(encoding="utf-8") if (ROOT / "docs" / "SKILL_CREDITS.md").is_file() else ""
    if credits:
        if "256" not in credits:
            errors.append("docs/SKILL_CREDITS.md 未写明 256 个技能总数")
        missing_names = [s.get("name") for s in skills if f"`{s.get('name')}`" not in credits]
        if missing_names:
            errors.append("docs/SKILL_CREDITS.md 未列出技能：" + "、".join(sorted(set(missing_names))[:10]))
        for group, expected in EXPECTED_GROUPS.items():
            if f"`{group}/`" not in credits:
                errors.append(f"docs/SKILL_CREDITS.md 缺少分组：{group}/")
            if f"| `{group}/` | {expected} |" not in credits:
                errors.append(f"docs/SKILL_CREDITS.md 分组数量未对齐：{group}/ {expected}")

    # 5. 路由关键回归
    routing_cases = {
        "复述我的要求，复述自审，还有自述过程。": None,
        "验证好，再次自审": None,
        "分析一下这个数据表格": "data:programmatic-eda",
        "为什么转化率下降了": "data:metric-movement-explainer",
        "这个 SQL 查询结果对不上，帮我审查": "data:sql-review",
        "帮我写一份数据周报": "data:recurring-report",
        "帮我画论文用的图表": "data:scientific-visualization",
        "给我这段视频做封面图": "video:thumbnails",
        "帮我做视频自检看看有没有黑帧": "video:video-qa",
        "用 Remotion 做一个数据驱动的产品视频": "video:remotion-programmatic-video",
        "帮我修一下这个崩溃报错": "matt:diagnosing-bugs",
        "给软件加一个登录页面": "uiux:doubao-coding-develop-frontend-features",
        "把这份数据做成图表": "uiux:doubao-visualization",
    }
    for text, expected in routing_cases.items():
        match = sp.auto_pick_skill(text, skills)
        got = ((match or {}).get("skill") or {}).get("id")
        if got != expected:
            errors.append(f"路由回归失败：{text} -> {got}，期望 {expected}")

    # 6. 第三方声明与文档互链
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for needle in [
        "potato", "matt", "addy", "superpowers", "ponytail", "data", "video", "uiux",
        "backnotprop/pstack", "mattpocock/skills", "addyosmani/agent-skills",
        "obra/superpowers", "DietrichGebert/ponytail", "K-Dense-AI/scientific-agent-skills",
        "nimrodfisher/data-analytics-skills", "kajisho5/ffmpeg-skill",
        "iamaanahmad/agents-video-editing-skills", "NextLevelBuilder/ui-ux-pro-max-skill",
        "Emil Kowalski", "google-labs-code/stitch-skills", "Claudekit",
        "ChromeDevTools/chrome-devtools-mcp", "GoogleChrome/modern-web-guidance",
        "bilalgursen/liquid-glass", "pbakaus/impeccable", "google-gemini/demolab",
        "google-labs-code/design.md", "Damir Sokolovsky", "VoltAgent", "Hallmark",
        "豆包官方", "Phosphor Icons", "Pillow",
    ]:
        if needle not in notices:
            errors.append(f"THIRD_PARTY_NOTICES.md 缺少归属：{needle}")
    for forbidden in ("PyInstaller", "Inno Setup"):
        if forbidden in notices:
            errors.append(f"THIRD_PARTY_NOTICES.md 不应包含打包工具：{forbidden}")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    if "docs/SKILL_CREDITS.md" not in readme:
        errors.append("README.md 未链接 docs/SKILL_CREDITS.md")
    for needle in ("使用前提", "实时并行追加", "正在运行的任务", "实时注入桥", "docs/REALTIME_PIPELINE.md", "停止追加"):
        if needle not in readme:
            errors.append(f"README.md 未说明使用前提/用法：{needle}")
    if "不会停止、暂停或中断豆包桌面端里的任务" not in readme:
        errors.append("README.md 未说明停止按钮不会停止豆包任务")
    for forbidden in ("PyInstaller", "Inno Setup", "build.ps1", "build_installer", "build_release_zip", "requirements-dev", "打包为", "安装包"):
        if forbidden in readme:
            errors.append(f"README.md 不应包含打包过程说明：{forbidden}")
    for rel in ("side_panel.py", "harness_core.py", "side_agent_poll.py"):
        src_text = (ROOT / rel).read_text(encoding="utf-8")
        for bad in ("停止当前正在执行的任务", "请立即停止当前任务", "停止当前任务"):
            if bad in src_text:
                errors.append(f"{rel} 残留停止豆包任务的旧语义：{bad}")
    notices_text = notices
    if "docs/SKILL_CREDITS.md" not in notices_text:
        errors.append("THIRD_PARTY_NOTICES.md 未链接 docs/SKILL_CREDITS.md")
    for target in re.findall(r"\]\(([^)]+)\)", readme):
        if target.startswith(("http://", "https://", "#", "mailto:")):
            continue
        if not (ROOT / target.split("#")[0]).exists():
            errors.append(f"README 本地链接不存在：{target}")

    if errors:
        print("PRE_RELEASE_CHECK: FAIL")
        for e in errors:
            print(" -", e)
        return 1
    print("PRE_RELEASE_CHECK: PASS")
    print(f" scanned_text_files={scanned}")
    print(f" skills={len(skills)} groups={dict(sorted(counts.items()))}")
    print(f" required_docs={len(REQUIRED_FILES)} routing_cases={len(routing_cases)}")
    for n in notes:
        print(" note:", n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
