# -*- coding: utf-8 -*-
import json
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class SmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import side_panel as sp
        cls.sp = sp
        cls.skills = sp.load_side_skills(ROOT / "side_skills")

    def test_required_release_files(self):
        for rel in [
            "LICENSE", "README.md", "CONTRIBUTING.md", "SECURITY.md", "CODE_OF_CONDUCT.md",
            "CHANGELOG.md", "THIRD_PARTY_NOTICES.md", ".gitignore", ".gitattributes",
            ".editorconfig", "requirements.txt",
            "docs/HOW_IT_WORKS.md", "docs/SKILL_CREDITS.md", "docs/licenses/Apache-2.0.txt",
            "scripts/pre_release_check.py",
            ".github/workflows/ci.yml", ".github/PULL_REQUEST_TEMPLATE.md",
            ".github/ISSUE_TEMPLATE/bug_report.yml", ".github/ISSUE_TEMPLATE/feature_request.yml",
            ".github/ISSUE_TEMPLATE/config.yml",
        ]:
            self.assertTrue((ROOT / rel).is_file(), rel)
            self.assertGreater((ROOT / rel).stat().st_size, 0, rel)

    def test_packaging_files_excluded(self):
        for rel in [
            "build.ps1", "requirements-dev.txt", "installer/AgentHarness.iss",
            "installer/ChineseSimplified.isl", "scripts/build_installer.ps1",
            "scripts/build_release_zip.py",
        ]:
            self.assertFalse((ROOT / rel).exists(), rel)

    def test_skill_counts_and_manifest(self):
        counts = Counter(s.get("group") for s in self.skills)
        self.assertEqual(len(self.skills), 257)
        self.assertEqual(counts["data"], 21)
        self.assertEqual(counts["video"], 27)
        self.assertEqual(counts["uiux"], 62)
        manifest = json.loads((ROOT / "side_skills" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest.get("count"), 257)

    def test_routing_regressions(self):
        cases = {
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
            "VURKIS 界面改动自审": "uiux:vurkis-change-audit",
            "给软件加一个登录页面": "uiux:doubao-coding-develop-frontend-features",
            "把这份数据做成图表": "uiux:doubao-visualization",
        }
        for text, expected in cases.items():
            match = self.sp.auto_pick_skill(text, self.skills)
            got = ((match or {}).get("skill") or {}).get("id")
            self.assertEqual(got, expected, text)

    def test_reviewed_envelope_keeps_four_step_protocol(self):
        import harness_core as hc
        text = "为什么转化率下降了"
        match = self.sp.auto_pick_skill(text, self.skills)
        fields = self.sp.SideQueueApp._fields_from_match(None, match, "add")
        env, info = hc.build_reviewed_envelope(
            {"type": "add", "content": text, **fields},
            skills=self.skills,
            hints=self.sp.SKILL_ROUTING_HINTS,
        )
        self.assertEqual((info.get("skill") or {}).get("decision"), "apply")
        self.assertEqual(env.get("skill_id"), "data:metric-movement-explainer")
        prompt = env.get("final_prompt") or ""
        for phrase in ("复述要求", "自审", "逐步自述", "全过程自述"):
            self.assertIn(phrase, prompt)

    def test_no_personal_paths_in_vurkis_skill(self):
        text = (ROOT / "side_skills" / "uiux" / "vurkis-change-audit" / "SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("C:\\VurkisNative", text)
        self.assertNotIn("E:\\VURKIS", text)
        self.assertIn("<VURKIS_REPO>", text)

    def test_stop_button_is_local_only(self):
        import harness_core as hc
        import side_agent_poll as sap
        from unittest.mock import patch

        items = [
            {"type": "add", "content": "A", "target_key": "id:m1"},
            {"type": "ask", "content": "B", "target_key": "id:m2"},
            {"type": "stop", "content": "停止", "target_key": "id:m1"},
        ]
        kept = self.sp.filter_queue_for_stop(items, {"agent_id": "m1"})
        self.assertEqual(kept, [{"type": "ask", "content": "B", "target_key": "id:m2"}])
        self.assertEqual(self.sp.TYPE_LABEL["stop"], "停止追加")

        req = hc.analyze_request({"type": "stop", "content": "停止"})
        self.assertTrue(req.get("ok"))
        self.assertIn("停止追加", req.get("request_type", ""))
        prompt = hc.build_reviewed_prompt("停止", "stop", req, {"usable": False})
        self.assertNotIn("请立即停止当前任务", prompt)
        self.assertIn("不会作为停止指令发送给宿主任务", prompt)

        self.assertTrue(sap.is_local_stop_entry({"type": "stop"}))
        with patch.object(sap, "read_json", return_value=items):
            self.assertEqual(sap.read_queue(), items[:2])


if __name__ == "__main__":
    unittest.main()
