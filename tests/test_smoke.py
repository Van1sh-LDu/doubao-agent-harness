# -*- coding: utf-8 -*-
import ast
import hashlib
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

    def test_timeline_projection_and_filters(self):
        now = 1700000000.0
        archive = [
            {"item": {"content": "A", "created_at": now}, "state": "read", "_seq": 1},
            {"item": {"content": "D"}, "state": "cleared", "_seq": 4},
        ]
        pending = [{"content": "B", "created_at": now}]
        replies = [{"content": "C", "ts": now}]
        rows = self.sp.project_timeline_state(pending, replies, archive, True, [3], [5])
        self.assertEqual([(r[0].get("content"), r[1]) for r in rows], [
            ("A", "read"), ("B", "pending"), ("D", "cleared"), ("C", "reply"),
        ])
        idle_rows = self.sp.project_timeline_state(pending, [], [], False, [3], [])
        self.assertEqual(idle_rows, [(pending[0], "idlequeued")])
        self.assertEqual(
            self.sp.filter_timeline_entries(rows, "pending"),
            [(pending[0], "pending")],
        )
        self.assertEqual(
            [i.get("content") for i, _ in self.sp.filter_timeline_entries(rows, "merged")],
            ["A", "D"],
        )
        self.assertEqual(
            [i.get("content") for i, _ in self.sp.filter_timeline_entries(rows, "host")],
            ["C"],
        )
        self.assertEqual(self.sp.filter_timeline_entries(rows, "all"), rows)
        self.assertRegex(self.sp.item_time_label({"created_at": now}), r"^\d{2}:\d{2}$")
        self.assertEqual(self.sp.item_time_label({"created_at": "bad"}), "")
        self.assertEqual(self.sp.item_time_label("not-a-dict"), "")

    def test_ui_upgrade_markers_and_no_english_button_suffix(self):
        src = (ROOT / "side_panel.py").read_text(encoding="utf-8")
        for old in ("追加需求 add", "单独提问 ask", "停止追加 stop"):
            self.assertNotIn(old, src)
        for marker in (
            "ctx_live_label", "_update_ctx_live_label", "project_timeline_state",
            "_set_timeline_filter", "_skills_group_filter", "_refresh_skill_detail",
            "_copy_diagnostics", "不会停止豆包桌面端里的任务",
        ):
            self.assertIn(marker, src)

    def test_protected_merge_pipeline_ast_unchanged(self):
        src = (ROOT / "side_panel.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        expected = {
            "queue_item_matches_bound": "5526df9ea277621af60c13e5645556c63b6d939a3fd890b8110925c73dee10ee",
            "filter_queue_for_stop": "d2f89c0e82f92983ad88ebbe5757cfa8d9d2836b1110f2e36b91c26e76cc9221",
            "_submit": "47b2217bcde8585445249ea4b1a3ac960c9668499ade526d691085619329f470",
            "_process_next_submit": "870040db3b02651a7abc273411d43e08ab5a6443cab323739c58d2aefd436253",
            "_submit_content": "8da7ccdebe1c18204ef57f74a66a5d9d1158b5eec47be304e2a017c2ec68eb2c",
            "_queue_into_running": "4de15857aaed2b19e110a5b7a0333f1dd62ec1f36bb16edc5d713d5880edaeaa",
            "_stop_appending_to_running": "fe311e9fd1bb3530cd30b072846cbf4872bc25a84b4ebfb851a97e8a12a9f07f",
            "_task_active_for_merge": "776ca2705b5efa52a29991af26af4d0d1b5618e11c988c32d960c7813f11a23c",
            "_cancel_pending_submits_for_stop": "252b6dd8effe7a5c771b9326711853ac8c3c04b8ce4d84770cde060ac6b2fca3",
            "_submit_doubao_real": "2f869ac7f201f5866c9dd4a620ec067aa2e7766aa94a9d9e5f49abbec01f3725",
        }
        got = {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in expected:
                got[node.name] = hashlib.sha256(ast.dump(node, include_attributes=False).encode()).hexdigest()
            elif isinstance(node, ast.ClassDef) and node.name == "SideQueueApp":
                for sub in node.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name in expected:
                        got[sub.name] = hashlib.sha256(ast.dump(sub, include_attributes=False).encode()).hexdigest()
        self.assertEqual(got, expected)
        self.assertEqual(
            hashlib.sha256((ROOT / "harness_core.py").read_bytes()).hexdigest(),
            "7e86fe8d2a1589da21476332724684607603ae163b9c69814674e50ccb6cdb63",
        )
        self.assertEqual(
            hashlib.sha256((ROOT / "side_agent_poll.py").read_bytes()).hexdigest(),
            "d6d1d917b7009b071f1cff0d38e45b43473ec71c7a00a7e9e6ea8f45a8507bee",
        )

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

    def test_live_listener_consumes_immediately_and_writes_heartbeat(self):
        import argparse
        import io
        import tempfile
        import time
        from contextlib import redirect_stdout
        from unittest.mock import patch
        import side_agent_poll as sap

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            queue = base / "side_queue.json"
            replies = base / "side_replies.json"
            feed = base / "side_feed.json"
            cursor = base / "side_feed_cursor.json"
            live_dir = base / "side_live"
            ctx_path = base / "side_context.json"
            queue.write_text(json.dumps([{
                "type": "add", "content": "实时并入测试", "msg_id": "live-test-1",
                "target_key": "id:m_live_test", "agent_id": "m_live_test",
                "thread": "thread-live", "conversation": "实时测试",
            }], ensure_ascii=False), encoding="utf-8")
            ctx = {
                "agent": "MainAgent", "agent_id": "m_live_test", "thread": "thread-live",
                "conversation": "实时测试", "task": "测试任务", "status": "running",
                "heartbeat": time.time(),
            }
            ctx_path.write_text(json.dumps(ctx, ensure_ascii=False), encoding="utf-8")
            args = argparse.Namespace(
                live=0.55, parent_pid=0, status=None, step=None, current=None, total=None,
                percent=None, agent_id=None, thread=None, agent=None, conversation=None,
                context_file="side_context.json",
            )
            with patch.multiple(
                sap, BASE=base, QUEUE=queue, REPLIES=replies, FEED=feed,
                FEED_CURSOR=cursor, LIVE_DIR=live_dir, CONTEXT=ctx_path,
            ), redirect_stdout(io.StringIO()):
                sap.run_live(ctx_path, dict(ctx), sap.build_ctx_keys(ctx, args), args, True)
            self.assertEqual(json.loads(queue.read_text(encoding="utf-8")), [])
            got_replies = json.loads(replies.read_text(encoding="utf-8"))
            self.assertEqual(got_replies[-1]["reply_to"]["msg_id"], "live-test-1")
            got_feed = json.loads(feed.read_text(encoding="utf-8"))
            self.assertEqual(got_feed["events"][-1]["message_id"], "live-test-1")

    def test_live_heartbeat_match_and_no_negative_status_wording(self):
        import side_panel as sp
        item = {"target_key": "id:m1", "agent_id": "m1", "thread": "t1"}
        self.assertTrue(sp.SideQueueApp._live_heartbeat_matches(None, item, [{"key": "id:m1", "_age": 0.3}]))
        self.assertFalse(sp.SideQueueApp._live_heartbeat_matches(None, item, [{"key": "id:m2", "_age": 0.3}]))
        self.assertFalse(sp.SideQueueApp._live_heartbeat_matches(None, item, [{"key": "id:m1", "_age": 9.0}]))

        class DummyLabel:
            text = ""

            def configure(self, **kw):
                self.text = kw.get("text", "")

        class DummyApp:
            status = DummyLabel()

        app = DummyApp()
        sp.SideQueueApp._set_status(app, "已保存你的追加需求 · 未运行，新任务启动后直接并入")
        self.assertNotIn("未运行", app.status.text)
        sp.SideQueueApp._set_status(app, "○ 监听未启动")
        self.assertNotIn("监听未启动", app.status.text)

    def test_live_heartbeat_does_not_lock_active_target(self):
        import side_panel as sp
        old_auto = {
            "agent_id": "old", "status": "running", "_hb": 2000.0, "_age": 0.0,
            "_probe_mtime": 100.0, "auto_session": True,
        }
        current = {
            "agent_id": "current", "status": "running", "_hb": 1500.0, "_age": 10.0,
            "_probe_mtime": 1900.0, "_discovered": True,
        }
        picked = sp.pick_active_context([old_auto, current])
        self.assertEqual(picked.get("agent_id"), "current")
        self.assertGreater(sp._context_freshness(current), sp._context_freshness(old_auto))


if __name__ == "__main__":
    unittest.main()
