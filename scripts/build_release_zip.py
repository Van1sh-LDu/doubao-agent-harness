#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 dist/ 中的两个 exe 与根目录文档打包为发布压缩包。"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = [
    "app_icon.ico",
    "app_icon.png",
    "build.ps1",
    "LICENSE",
    "README.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "CODE_OF_CONDUCT.md",
    "CHANGELOG.md",
    "THIRD_PARTY_NOTICES.md",
    "requirements.txt",
    "requirements-dev.txt",
    "side_agent_poll.exe",
    "实时 agent 旁路输入工具.exe",
    "docs/HOW_IT_WORKS.md",
    "docs/SKILL_CREDITS.md",
    "docs/licenses/Apache-2.0.txt",
]


def main() -> int:
    missing = [f for f in FILES if not (ROOT / f).is_file()]
    if missing:
        print("缺少打包文件：")
        for f in missing:
            print(" -", f)
        return 1
    out = ROOT / "dist" / "AgentHarness-SidePanel-win64.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in FILES:
            zf.write(ROOT / rel, rel)
    with zipfile.ZipFile(out) as zf:
        bad = zf.testzip()
        if bad:
            print("压缩包校验失败：", bad)
            return 1
        print(f"built {out} ({out.stat().st_size:,} bytes, {len(zf.infolist())} entries)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
