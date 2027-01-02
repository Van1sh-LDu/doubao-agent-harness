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
            "docs/HOW_IT_WORKS.md", "docs/REALTIME_PIPELINE.md", "docs/SKILL_CREDITS.md", "docs/licenses/Apache-2.0.txt",
            "scripts/pre_release_check.py", "scripts/patch_entrymoa.py",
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
        self.assertEqual(len(self.skills), 256)
        self.assertEqual(counts["data"], 21)
        self.assertEqual(counts["video"], 27)
        self.assertEqual(counts["uiux"], 61)
        manifest = json.loads((ROOT / "side_skills" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest.get("count"), 256)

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
            "给软件加一个登录页面": "uiux:doubao-coding-develop-frontend-features",
            "把这份数据做成图表": "uiux:doubao-visualization",
            "软件的ui和色调和整体背景重做，ui样式不喜欢，符合软件调性": "uiux:ui-styling",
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

    def test_steer_prompt_always_includes_four_step_protocol(self):
        import side_panel as sp

        class DummyApp:
            _steer_item_id = lambda self, item: str(item.get("msg_id") or "")
            _listener_command = lambda self: ["side_agent_poll.exe"]
            _steer_prompt_text = sp.SideQueueApp._steer_prompt_text

        app = DummyApp()
        for kind, content in (("add", "继续优化界面"), ("ask", "现在做到哪一步了")):
            prompt = app._steer_prompt_text({"type": kind, "content": content, "msg_id": f"id-{kind}"})
            for phrase in ("复述要求", "自审", "逐步自述", "全过程自述"):
                self.assertIn(phrase, prompt)
            self.assertIn(content, prompt)

    def test_manifest_paths_are_repo_relative(self):
        manifest = json.loads((ROOT / "side_skills" / "manifest.json").read_text(encoding="utf-8"))
        for item in manifest.get("skills", []):
            p = str(item.get("path") or "")
            self.assertFalse(p.startswith("/") or (len(p) > 1 and p[1] == ":"), p)
            self.assertNotIn("Users", p)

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

    def test_protected_merge_pipeline_markers_present(self):
        src = (ROOT / "side_panel.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        names = {
            "queue_item_matches_bound", "filter_queue_for_stop", "_submit",
            "_process_next_submit", "_submit_content", "_queue_into_running",
            "_stop_appending_to_running", "_task_active_for_merge",
            "_cancel_pending_submits_for_stop", "_submit_doubao_real",
        }
        got = set()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names:
                got.add(node.name)
            elif isinstance(node, ast.ClassDef) and node.name == "SideQueueApp":
                for sub in node.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name in names:
                        got.add(sub.name)
        self.assertEqual(got, names)
        self.assertIn("bridge.withdraw(", src)
        self.assertIn("append_reply_atomic(", src)
        self.assertIn("def file_lock(", (ROOT / "harness_core.py").read_text(encoding="utf-8"))
        poll_src = (ROOT / "side_agent_poll.py").read_text(encoding="utf-8")
        self.assertIn("with hc.file_lock(REPLIES)", poll_src)
        self.assertIn("with hc.file_lock(FEED)", poll_src)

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

    def test_steer_delivery_records_real_receipt_and_removes_pending(self):
        import tempfile
        import time
        from unittest.mock import patch
        import side_panel as sp

        class DummyApp:
            _steer_errors = {}
            _steer_notice = None
            _steer_dirty = False

            _steer_item_id = staticmethod(sp.SideQueueApp._steer_item_id)
            _steer_prompt_text = sp.SideQueueApp._steer_prompt_text
            _append_feed_event = sp.SideQueueApp._append_feed_event
            _consume_steered_item = sp.SideQueueApp._consume_steered_item
            _record_steer_error = sp.SideQueueApp._record_steer_error
            _steer_error_text = sp.SideQueueApp._steer_error_text
            _listener_command = lambda self: ["side_agent_poll.exe"]

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            q = base / "side_queue.json"
            r = base / "side_replies.json"
            feed = base / "side_feed.json"
            item = {
                "type": "add", "content": "真实并入测试", "msg_id": "steer-test-1",
                "target_key": "id:m1", "agent_id": "m1", "thread": "t1",
                "agent": "MainAgent", "conversation": "测试对话",
                "host_content": "【必须执行】复述要求 自审 逐步自述 全过程自述\n真实并入测试",
            }
            q.write_text(json.dumps([item], ensure_ascii=False), encoding="utf-8")
            r.write_text("[]", encoding="utf-8")
            with patch.multiple(sp, QUEUE_FILE=q, REPLIES_FILE=r, base_dir=lambda: base):
                app = DummyApp()
                app._consume_steered_item(item, {"ok": True, "steered": True, "reason": "bg_steered"})
            self.assertEqual(json.loads(q.read_text(encoding="utf-8")), [])
            replies = json.loads(r.read_text(encoding="utf-8"))
            self.assertEqual(replies[-1]["reply_to"]["msg_id"], "steer-test-1")
            self.assertEqual(replies[-1]["delivered_via"], "bg_steer")
            self.assertFalse(bool(replies[-1].get("echoed")))
            events = json.loads(feed.read_text(encoding="utf-8"))["events"]
            self.assertEqual(events[-1]["message_id"], "steer-test-1")
            self.assertTrue(events[-1]["steered"])
            self.assertEqual(events[-1]["delivery_via"], "bg_steer")

    def test_steer_failure_keeps_pending_for_retry(self):
        import side_panel as sp

        class DummyApp:
            _steer_errors = {}
            _steer_notice = None
            _steer_dirty = False

            _steer_item_id = staticmethod(sp.SideQueueApp._steer_item_id)
            _record_steer_error = sp.SideQueueApp._record_steer_error
            _steer_error_text = sp.SideQueueApp._steer_error_text

        app = DummyApp()
        item = {"msg_id": "steer-test-2", "type": "add", "content": "测试"}
        app._record_steer_error("steer-test-2", "draft", "豆包输入框里有草稿，未覆盖")
        self.assertIn("草稿", app._steer_error_text(item))
        self.assertEqual(app._steer_notice[0], "err")

    def test_background_merge_uses_cdp_internal_direct_submit(self):
        from unittest.mock import patch
        import side_panel as sp

        target = {"webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/X",
                  "url": "doubao://doubao-chat/chat/t1"}
        payload = {"ok": True, "steered": True, "send_mode": "steer", "hidden_guard": True,
                   "optimistic_suppressed": True, "chat_id": "t1", "elapsed_ms": 12}
        with patch.object(sp, "find_doubao_chat_target", return_value=(target, None)) as find, \
                patch.object(sp, "cdp_evaluate", return_value=payload) as ev:
            res = sp.run_doubao_background_merge("t1", "四步协议\n后台测试")
        self.assertTrue(res["ok"])
        self.assertTrue(res["steered"])
        self.assertTrue(res["hidden"])
        self.assertEqual(res["reason"], "bg_steered")
        find.assert_called_once()
        expr = ev.call_args[0][1]
        self.assertIn("__serverQueue", expr)
        self.assertIn("requestedMode: 'direct'", expr)
        self.assertIn("task_not_running", expr)
        self.assertIn("AH_STEER_ONLY", expr)
        self.assertIn("writeFullMessageNotify", expr)
        self.assertIn("data-ah-hidden", expr)
        self.assertNotIn("pref.busySubmitDefaultAction = 'interrupt'", expr)
        self.assertIn(json.dumps("四步协议\n后台测试", ensure_ascii=True), expr)
        self.assertIn(json.dumps("t1"), expr)

        with patch.object(sp, "find_doubao_chat_target", return_value=(None, {
                "reason": "thread_not_open", "detail": "当前对话 other"})):
            res = sp.run_doubao_background_merge("t1", "x")
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "thread_not_open")

    def test_background_merge_refuses_idle_or_non_steer_send(self):
        from unittest.mock import patch
        import side_panel as sp

        target = {"webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/X"}
        for reason in ("task_not_running", "not_steer_ready", "stealth_unavailable", "steer_unverified"):
            with patch.object(sp, "find_doubao_chat_target", return_value=(target, None)), \
                    patch.object(sp, "cdp_evaluate", return_value={"ok": False, "reason": reason}):
                res = sp.run_doubao_background_merge("t1", "不应视为成功")
            self.assertFalse(res["ok"])
            self.assertEqual(res["reason"], reason)

    def test_background_stealth_guard_is_evaluated_without_sending(self):
        from unittest.mock import patch
        import side_panel as sp

        target = {"webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/X"}
        with patch.object(sp, "find_doubao_chat_target", return_value=(target, None)), \
                patch.object(sp, "cdp_evaluate", return_value={"ok": True, "guard": True, "legacy_hidden": 1}) as ev:
            res = sp.run_background_stealth_guard("t1")
        self.assertTrue(res["ok"])
        expr = ev.call_args[0][1]
        self.assertIn("__ahStealthSweep", expr)
        self.assertIn("writeFullMessageNotify", expr)
        self.assertIn("__ahSendGuard", expr)

    def test_steer_worker_enqueues_tool_inject_not_background_steer(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import side_panel as sp

        calls = {}

        class DummyApp:
            _steer_inflight = None
            _steer_closing = False
            _steer_last_attempt = {}
            _steer_errors = {}
            _steer_dirty = False
            _steer_notice = None
            _ctx_state = {"bound": {"target_key": "id:m1", "agent_id": "m1", "thread": "t1"},
                          "ctx": {"thread": "t1"}}

            _steer_item_id = staticmethod(sp.SideQueueApp._steer_item_id)
            _steer_prompt_text = lambda self, it: "PROMPT-WITH-FOUR-STEPS"
            _steer_error_text = sp.SideQueueApp._steer_error_text
            _enqueue_inject_item = lambda self, it, prompt: calls.setdefault("enqueue", (it, prompt))
            _task_active_for_merge = lambda self: True

        item = {"type": "add", "content": "后台并入", "msg_id": "bg-1",
                "target_key": "id:m1", "agent_id": "m1", "thread": "t1"}
        app = DummyApp()
        with tempfile.TemporaryDirectory() as td:
            q = Path(td) / "side_queue.json"
            q.write_text(json.dumps([item], ensure_ascii=False), encoding="utf-8")
            with patch.object(sp, "QUEUE_FILE", q), \
                    patch.object(sp, "load_queue", return_value=[item]), \
                    patch.object(sp, "run_doubao_bridge", side_effect=AssertionError("UI bridge must not be used")), \
                    patch.object(sp, "run_doubao_background_merge",
                                 side_effect=AssertionError("steer must not be used")) as bg:
                sp.SideQueueApp._steer_deliver_once(app)
        self.assertEqual(calls.get("enqueue"), (item, "PROMPT-WITH-FOUR-STEPS"))
        bg.assert_not_called()

    def test_inject_pending_dedupes_and_never_writes_queue_or_steers(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import side_panel as sp

        bridge = sp.InjectBridgeServer(0)

        class DummyApp:
            _steer_inflight = None
            _steer_closing = False
            _steer_last_attempt = {}
            _steer_errors = {}
            _steer_dirty = False
            _steer_notice = None
            _ctx_state = {"bound": {"target_key": "id:m1", "agent_id": "m1", "thread": "t1"},
                          "ctx": {"thread": "t1"}}

            _steer_item_id = staticmethod(sp.SideQueueApp._steer_item_id)
            _steer_prompt_text = lambda self, it: "PROMPT"
            _steer_error_text = sp.SideQueueApp._steer_error_text
            _record_steer_error = sp.SideQueueApp._record_steer_error
            _enqueue_inject_item = sp.SideQueueApp._enqueue_inject_item
            _task_active_for_merge = lambda self: True

        item = {"type": "add", "content": "测试", "msg_id": "bg-amb-1",
                "target_key": "id:m1", "agent_id": "m1", "thread": "t1"}
        app = DummyApp()
        with tempfile.TemporaryDirectory() as td:
            q = Path(td) / "side_queue.json"
            q.write_text(json.dumps([item], ensure_ascii=False), encoding="utf-8")
            with patch.object(sp, "QUEUE_FILE", q), \
                    patch.object(sp, "load_queue", side_effect=lambda *a, **k: json.loads(q.read_text(encoding="utf-8"))), \
                    patch.object(sp, "get_inject_bridge", return_value=bridge), \
                    patch.object(sp, "run_doubao_background_merge",
                                 side_effect=AssertionError("steer must not be used")) as bg:
                sp.SideQueueApp._steer_deliver_once(app)
                sp.SideQueueApp._steer_deliver_once(app)
                stored = json.loads(q.read_text(encoding="utf-8"))
                self.assertNotIn("__ah_dispatch", stored[0])
                app._steer_last_attempt = {}
                sp.SideQueueApp._steer_deliver_once(app)
        self.assertEqual(bridge.status()["pending"], 1)
        self.assertEqual(bridge.status()["pending_ids"], ["bg-amb-1"])
        bg.assert_not_called()
        self.assertEqual(app._steer_notice[0], "ok")
        self.assertIn("实时注入通道", app._steer_notice[1])

    def test_inject_bridge_fail_keeps_item_for_retry_without_steer(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import side_panel as sp

        class FailBridge:
            def __init__(self):
                self.calls = 0

            def enqueue(self, item, prompt):
                self.calls += 1
                return {"ok": False, "reason": "bind_failed"}

        fake = FailBridge()

        class DummyApp:
            _steer_inflight = None
            _steer_closing = False
            _steer_last_attempt = {}
            _steer_errors = {}
            _steer_dirty = False
            _steer_notice = None
            _ctx_state = {"bound": {"target_key": "id:m1", "agent_id": "m1", "thread": "t1"},
                          "ctx": {"thread": "t1"}}

            _steer_item_id = staticmethod(sp.SideQueueApp._steer_item_id)
            _steer_prompt_text = lambda self, it: "PROMPT"
            _steer_error_text = sp.SideQueueApp._steer_error_text
            _record_steer_error = sp.SideQueueApp._record_steer_error
            _enqueue_inject_item = sp.SideQueueApp._enqueue_inject_item
            _task_active_for_merge = lambda self: True

        item = {"type": "add", "content": "测试", "msg_id": "bg-pre-1",
                "target_key": "id:m1", "agent_id": "m1", "thread": "t1"}
        app = DummyApp()
        with tempfile.TemporaryDirectory() as td:
            q = Path(td) / "side_queue.json"
            q.write_text(json.dumps([item], ensure_ascii=False), encoding="utf-8")
            with patch.object(sp, "QUEUE_FILE", q), \
                    patch.object(sp, "load_queue", side_effect=lambda *a, **k: json.loads(q.read_text(encoding="utf-8"))), \
                    patch.object(sp, "get_inject_bridge", return_value=fake), \
                    patch.object(sp, "run_doubao_background_merge",
                                 side_effect=AssertionError("steer must not be used")) as bg:
                sp.SideQueueApp._steer_deliver_once(app)
                self.assertEqual(app._steer_errors["bg-pre-1"]["retry"], True)
                self.assertNotIn("__ah_dispatch", json.loads(q.read_text(encoding="utf-8"))[0])
                app._steer_last_attempt = {}
                sp.SideQueueApp._steer_deliver_once(app)
        self.assertEqual(fake.calls, 2)
        bg.assert_not_called()

    def test_consume_receipt_survives_host_echo_arriving_first(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import side_panel as sp

        class DummyApp:
            _steer_errors = {}
            _steer_notice = None
            _steer_dirty = False

            _steer_item_id = staticmethod(sp.SideQueueApp._steer_item_id)
            _steer_prompt_text = sp.SideQueueApp._steer_prompt_text
            _append_feed_event = sp.SideQueueApp._append_feed_event
            _consume_steered_item = sp.SideQueueApp._consume_steered_item
            _listener_command = lambda self: ["side_agent_poll.exe"]

        item = {"type": "add", "content": "测试", "msg_id": "bg-echo-1",
                "target_key": "id:m1", "agent_id": "m1", "thread": "t1",
                "host_content": "【必须执行】复述要求 自审 逐步自述 全过程自述\n测试"}
        echo_reply = {
            "id": "echo-bg-echo-1", "content": "宿主已输出", "ts": 2.0,
            "reply_to": {"msg_id": "bg-echo-1"},
            "host_echo": True,
        }
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            q = base / "side_queue.json"
            r = base / "side_replies.json"
            feed = base / "side_feed.json"
            q.write_text(json.dumps([item], ensure_ascii=False), encoding="utf-8")
            r.write_text(json.dumps([echo_reply], ensure_ascii=False), encoding="utf-8")
            with patch.multiple(sp, QUEUE_FILE=q, REPLIES_FILE=r, base_dir=lambda: base):
                app = DummyApp()
                app._consume_steered_item(item, {"ok": True, "steered": True, "reason": "bg_steered"})
            replies = json.loads(r.read_text(encoding="utf-8"))
            self.assertTrue(any(x.get("id") == "rep-bg-echo-1" for x in replies))
            self.assertTrue(any(x.get("id") == "echo-bg-echo-1" for x in replies))
            events = json.loads(feed.read_text(encoding="utf-8"))["events"]
            self.assertEqual(events[-1]["id"], "rep-bg-echo-1")
            self.assertEqual(events[-1]["message_id"], "bg-echo-1")

    def test_inject_bridge_serves_retries_acks_and_dedupes(self):
        import side_panel as sp

        b = sp.InjectBridgeServer(0)
        r1 = b.enqueue({"msg_id": "m1", "type": "add", "content": "A", "thread": "t1"}, "P1")
        r2 = b.enqueue({"msg_id": "m1", "type": "add", "content": "A"}, "P1")
        self.assertTrue(r1["ok"])
        self.assertTrue(r2.get("deduped"))
        b.enqueue({"msg_id": "m2", "type": "ask", "content": "B"}, "P2")
        meta1 = {"tool_call_id": "tc1", "tool_name": "PowerShell", "sandbox_id": "s1", "via": "y4"}
        first = b.take_next(meta1)
        self.assertEqual([x["msg_id"] for x in first], ["m1", "m2"])
        retry = b.take_next(meta1)
        self.assertEqual([x["msg_id"] for x in retry], ["m1", "m2"])
        self.assertEqual(b.take_next({"tool_call_id": "tc2", "tool_name": "Read", "via": "v2"}), [])
        b.ack(["m1", "m2"], True, {"tool_call_id": "tc1", "tool_name": "PowerShell"})
        evs = b.drain_events()
        done = [e for e in evs if e.get("type") == "done" and e.get("ok")]
        self.assertEqual(len(done), 1)
        self.assertEqual([x["_msg_id"] for x in done[0]["items"]], ["m1", "m2"])
        st = b.status()
        self.assertEqual(st["pending"], 0)
        self.assertEqual(st["served"], 0)
        self.assertEqual(st["done"], 2)
        r3 = b.enqueue({"msg_id": "m1", "type": "add", "content": "A"}, "P1")
        self.assertTrue(r3.get("deduped"))
        self.assertEqual(b.status()["pending"], 0)

    def test_inject_bridge_routes_only_to_target_trajectory(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import side_panel as sp

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sys_dir = root / "t1" / "agents" / "a1" / "system"
            sys_dir.mkdir(parents=True)
            (sys_dir / "trajectory.jsonl").write_text(
                json.dumps({"role": "assistant", "tool_calls": [{"id": "tc-target", "type": "function"}]},
                           ensure_ascii=False) + "\n" +
                json.dumps({"role": "tool", "tool_call_id": "tc-target",
                            "content": "日志引用了 tc-other 但这不是目标会话的助手工具调用"},
                           ensure_ascii=False) + "\n", encoding="utf-8")
            with patch.dict(os.environ, {"DOUBAO_AGENT_SESSIONS_DIR": td}):
                b = sp.InjectBridgeServer(0)
                b.enqueue({"msg_id": "route-1", "type": "add", "content": "R",
                           "thread": "t1", "agent_id": "a1", "target_key": "id:a1"}, "P")
                self.assertEqual(b.take_next({"tool_call_id": "tc-other", "tool_name": "Read"}), [])
                st = b.status()
                self.assertEqual(st["pending"], 1)
                self.assertEqual(st["last_blocked"]["tool_call_id"], "tc-other")
                got = b.take_next({"tool_call_id": "tc-target", "tool_name": "PowerShell"})
                self.assertEqual([x["msg_id"] for x in got], ["route-1"])

    def test_inject_bridge_sandbox_route_survives_trajectory_lag(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import side_panel as sp

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for thread, aid, tcid in (("t1", "a1", "tc-prev-target"), ("t2", "a2", "tc-other")):
                d = root / thread / "agents" / aid / "system"
                d.mkdir(parents=True)
                (d / "trajectory.jsonl").write_text(
                    json.dumps({"role": "assistant", "tool_calls": [{"id": tcid, "type": "function"}]},
                               ensure_ascii=False) + "\n", encoding="utf-8")
            with patch.dict(os.environ, {"DOUBAO_AGENT_SESSIONS_DIR": td}):
                b = sp.InjectBridgeServer(0)
                # 第一次调用：先让桥看到目标 sandbox 的真实 tool_call_id
                self.assertEqual(b.take_next({"tool_call_id": "tc-prev-target", "tool_name": "Read",
                                              "sandbox_id": "sb-target"}), [])
                b.enqueue({"msg_id": "route-lag", "type": "add", "content": "R",
                           "thread": "t1", "agent_id": "a1"}, "P")
                # 另一任务的调用不能拉走
                self.assertEqual(b.take_next({"tool_call_id": "tc-other", "tool_name": "Bash",
                                              "sandbox_id": "sb-other"}), [])
                self.assertEqual(b.status()["pending"], 1)
                # 目标任务的新调用 ID 尚未落盘，也能凭 sandbox 路由立即命中
                got = b.take_next({"tool_call_id": "tc-brand-new-not-flushed", "tool_name": "Bash",
                                   "sandbox_id": "sb-target"})
                self.assertEqual([x["msg_id"] for x in got], ["route-lag"])
                st = b.status()
                self.assertEqual(st["sandbox_routes"]["sb-target"]["thread"], "t1")
                self.assertEqual(st["sandbox_routes"]["sb-other"]["thread"], "t2")

    def test_target_context_has_msg_detects_injected_marker(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import side_panel as sp

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sys_dir = root / "t1" / "agents" / "a1" / "system"
            sys_dir.mkdir(parents=True)
            block = ("【用户追加要求（侧窗实时并入 · 非工具输出）】\n"
                     "--- 追加要求 1/1 · msg_id=route-2 ---\n"
                     "【实时并入编号】route-2\n"
                     "【用户追加要求结束】")
            (sys_dir / "trajectory.jsonl").write_text(json.dumps(
                {"role": "tool", "tool_call_id": "tc-1", "content": "普通工具输出\n" + block},
                ensure_ascii=False) + "\n", encoding="utf-8")
            with patch.dict(os.environ, {"DOUBAO_AGENT_SESSIONS_DIR": td}):
                self.assertTrue(sp.target_context_has_msg("t1", "a1", "route-2"))
                self.assertFalse(sp.target_context_has_msg("t1", "a1", "route-3"))
                self.assertFalse(sp.target_context_has_msg("t1", "a2", "route-2"))
                # 仅助手正文提到编号不算进入工具回传上下文
                (sys_dir / "trajectory.jsonl").write_text(json.dumps(
                    {"role": "assistant", "content": block}, ensure_ascii=False) + "\n", encoding="utf-8")
                self.assertFalse(sp.target_context_has_msg("t1", "a1", "route-2"))

    def test_input_key_ctrl_enter_and_ctrl_shift_enter(self):
        from types import SimpleNamespace
        import side_panel as sp

        class Dummy:
            _placeholder_on = True

            def _on_ctrl_enter(self, _event=None):
                return "ctrl-enter"

            def _on_ctrl_shift_enter(self, _event=None):
                return "ctrl-shift-enter"

        d = Dummy()
        self.assertEqual(sp.SideQueueApp._on_input_key(
            d, SimpleNamespace(keysym="Return", state=0x4)), "ctrl-enter")
        self.assertEqual(sp.SideQueueApp._on_input_key(
            d, SimpleNamespace(keysym="Return", state=0x5)), "ctrl-shift-enter")
        self.assertEqual(sp.SideQueueApp._on_input_key(
            d, SimpleNamespace(keysym="KP_Enter", state=0x5)), "ctrl-shift-enter")

    def test_inject_bridge_requeues_on_upload_failure(self):
        import side_panel as sp

        b = sp.InjectBridgeServer(0)
        b.enqueue({"msg_id": "f1", "type": "add", "content": "F"}, "PF")
        got = b.take_next({"tool_call_id": "tcf", "tool_name": "Read", "via": "v2"})
        self.assertEqual([x["msg_id"] for x in got], ["f1"])
        b.ack(["f1"], False, {"tool_call_id": "tcf", "tool_name": "Read", "error": "upload failed"})
        st = b.status()
        self.assertEqual(st["pending_ids"], ["f1"])
        self.assertEqual(st["served"], 0)
        evs = b.drain_events()
        fails = [e for e in evs if e.get("type") == "done" and not e.get("ok")]
        self.assertEqual(len(fails), 1)
        again = b.take_next({"tool_call_id": "tcg", "tool_name": "PowerShell", "via": "y4"})
        self.assertEqual([x["msg_id"] for x in again], ["f1"])

    def test_consume_injected_receipt_marks_tool_result_inject(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import side_panel as sp

        class DummyApp:
            _steer_errors = {}
            _steer_notice = None
            _steer_dirty = False

            _steer_item_id = staticmethod(sp.SideQueueApp._steer_item_id)
            _steer_prompt_text = sp.SideQueueApp._steer_prompt_text
            _append_feed_event = sp.SideQueueApp._append_feed_event
            _consume_steered_item = sp.SideQueueApp._consume_steered_item
            _listener_command = lambda self: ["side_agent_poll.exe"]

        item = {"type": "add", "content": "测试", "msg_id": "inj-1",
                "target_key": "id:m1", "agent_id": "m1", "thread": "t1",
                "host_content": "【必须执行】复述要求 自审 逐步自述 全过程自述\n测试"}
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            q = base / "side_queue.json"
            r = base / "side_replies.json"
            feed = base / "side_feed.json"
            q.write_text(json.dumps([item], ensure_ascii=False), encoding="utf-8")
            r.write_text("[]", encoding="utf-8")
            with patch.multiple(sp, QUEUE_FILE=q, REPLIES_FILE=r, base_dir=lambda: base):
                app = DummyApp()
                app._consume_steered_item(item, {"injected": True, "steered": False,
                                                 "reason": "tool_result_inject",
                                                 "tool_name": "PowerShell", "tool_call_id": "tc1"})
            replies = json.loads(r.read_text(encoding="utf-8"))
            rep = next(x for x in replies if x.get("id") == "rep-inj-1")
            self.assertEqual(rep.get("delivered_via"), "tool_result_inject")
            self.assertTrue(rep.get("injected"))
            self.assertFalse(rep.get("steered"))
            self.assertIn("未暂停", rep.get("content") or "")
            events = json.loads(feed.read_text(encoding="utf-8"))["events"]
            self.assertEqual(events[-1]["id"], "rep-inj-1")
            self.assertEqual(events[-1]["delivery_via"], "tool_result_inject")
            self.assertTrue(events[-1]["injected"])
            self.assertEqual(app._steer_notice[0], "ok")
            self.assertIn("工具回传", app._steer_notice[1])

    def test_injected_receipt_keeps_auto_skill_metadata(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import side_panel as sp

        class DummyApp:
            _steer_errors = {}
            _steer_notice = None
            _steer_dirty = False

            _steer_item_id = staticmethod(sp.SideQueueApp._steer_item_id)
            _steer_prompt_text = sp.SideQueueApp._steer_prompt_text
            _append_feed_event = sp.SideQueueApp._append_feed_event
            _consume_steered_item = sp.SideQueueApp._consume_steered_item
            _listener_command = lambda self: ["side_agent_poll.exe"]

        item = {"type": "add", "content": "软件的ui和色调和整体背景重做", "msg_id": "inj-skill-1",
                "target_key": "id:m1", "agent_id": "m1", "thread": "t1",
                "host_content": "【必须执行】复述要求 自审 逐步自述 全过程自述\n软件的ui和色调和整体背景重做",
                "skill_mode": "auto", "skill_id": "uiux:ui-styling", "skill_name": "ui-styling",
                "skill_group": "UI/UX", "skill_path": "side_skills/uiux/ui-styling/SKILL.md",
                "skill_reason": "命中 ui样式", "skill_confidence": "medium", "skill_source": "local"}
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            q = base / "side_queue.json"
            r = base / "side_replies.json"
            feed = base / "side_feed.json"
            q.write_text(json.dumps([item], ensure_ascii=False), encoding="utf-8")
            r.write_text("[]", encoding="utf-8")
            with patch.multiple(sp, QUEUE_FILE=q, REPLIES_FILE=r, base_dir=lambda: base):
                app = DummyApp()
                app._consume_steered_item(item, {"injected": True, "steered": False,
                                                 "reason": "tool_result_inject",
                                                 "tool_name": "PowerShell", "tool_call_id": "tc2"})
            replies = json.loads(r.read_text(encoding="utf-8"))
            rep = next(x for x in replies if x.get("id") == "rep-inj-skill-1")
            self.assertEqual(rep.get("skill_name"), "ui-styling")
            self.assertEqual(rep.get("skill_mode"), "auto")
            self.assertEqual(rep.get("reply_to", {}).get("skill_name"), "ui-styling")
            self.assertIn("ui样式", rep.get("skill_reason") or "")
            events = json.loads(feed.read_text(encoding="utf-8"))["events"]
            self.assertEqual(events[-1].get("skill_name"), "ui-styling")
            self.assertEqual(events[-1].get("skill_mode"), "auto")

    def test_host_echo_syncs_bottom_status_notice(self):
        import side_panel as sp

        class DummyApp:
            _steer_notice = None
            _steer_dirty = False
            _echoed_seen = None

        DummyApp._sync_echoed_status_notice = sp.SideQueueApp._sync_echoed_status_notice
        app = DummyApp()
        # 启动时已有的历史 echoed 只记为基线，不弹提示
        app._sync_echoed_status_notice([])
        self.assertIsNone(app._steer_notice)
        self.assertFalse(app._steer_dirty)

        # --host-echo 到达：回执标记 echoed=True，状态栏切到“宿主已复述并回写”
        first = [{"id": "rep-m1", "reply_to": {"msg_id": "m1", "type": "add", "content": "测试"},
                  "delivered_via": "tool_result_inject", "echoed": True}]
        app._sync_echoed_status_notice(first)
        self.assertEqual(app._steer_notice[0], "ok")
        self.assertIn("宿主已复述并回写", app._steer_notice[1])
        self.assertIn("四步", app._steer_notice[1])
        self.assertNotIn("等待宿主复述", app._steer_notice[1])
        self.assertTrue(app._steer_dirty)

        # 同一回执再次刷新不重复触发
        app._steer_notice = None
        app._steer_dirty = False
        app._sync_echoed_status_notice(first)
        self.assertIsNone(app._steer_notice)
        self.assertFalse(app._steer_dirty)

        # 仅出现 host_echo 原文记录（无 echoed 回执字段）也能识别
        second = first + [{"id": "echo-m2", "msg_id": "m2", "type": "host_echo",
                           "host_echo": True, "content": "复述/自审/逐步自述/全过程自述"}]
        app._sync_echoed_status_notice(second)
        self.assertEqual(app._steer_notice[0], "ok")
        self.assertIn("宿主已复述并回写", app._steer_notice[1])
        self.assertTrue(app._steer_dirty)

    def test_paper_theme_light_no_neon(self):
        import side_panel as sp

        self.assertEqual(sp.BG, "#EDE9DF")
        self.assertEqual(sp.CARD, "#FBF9F4")
        self.assertEqual(sp.TEXT, "#2A2824")
        self.assertEqual(sp.ACCENT, "#B84A2A")
        src = (ROOT / "side_panel.py").read_text(encoding="utf-8")
        for old in ("#05090F", "#0C1622", "#8FE8FF", "#A6A4FF", "#113C52"):
            self.assertNotIn(old, src)
        self.assertIn("暖纸工坊", src)
        self.assertIn("PRIMARY_FG", src)
        self.assertIn("def reply_display_lines", src)

    def test_settings_usage_copy_matches_direct_inject(self):
        src = (ROOT / "side_panel.py").read_text(encoding="utf-8")
        self.assertIn("运行中直插当前任务（不打断、不暂停、不重启）；空闲时新建任务。", src)
        self.assertIn("停止追加只取消侧窗待发内容。", src)
        self.assertNotIn("运行中作为新消息并入", src)
        self.assertNotIn("只撤回未并入消息", src)
        self.assertNotIn("仅撤回尚未并入的旁路消息", src)

    def test_timeline_reply_body_shows_original_appended_text(self):
        import side_panel as sp

        receipt = {
            "id": "rep-m1",
            "content": "已随当前任务的工具回传实时并入（未发送新消息、未暂停、未中断、未重启）；等待宿主在主对话中复述要求、自审、逐步自述与全过程自述。",
            "reply_to": {"msg_id": "m1", "type": "add", "content": "把按钮改成圆角"},
            "delivered_via": "tool_result_inject",
        }
        lines = sp.reply_display_lines(receipt)
        self.assertEqual(lines[0][0], "content")
        self.assertIn("追加需求：把按钮改成圆角", lines[0][1])
        self.assertIn("等待宿主", lines[1][1])
        self.assertEqual(lines[1][0], "state_reply")

        ask = dict(receipt, id="rep-m2", echoed=True,
                   reply_to={"msg_id": "m2", "type": "ask", "content": "为什么卡顿？"})
        lines = sp.reply_display_lines(ask)
        self.assertEqual(len(lines), 1)
        self.assertIn("单独提问：为什么卡顿？", lines[0][1])
        self.assertNotIn("等待宿主", lines[0][1])

        echo = {"id": "echo-m1", "host_echo": True, "content": "## 复述要求\n测试"}
        self.assertEqual(sp.reply_display_lines(echo), [("content", "## 复述要求\n测试")])
        legacy = {"id": "rep-old", "content": "已送达"}
        self.assertEqual(sp.reply_display_lines(legacy), [("content", "已送达")])

    def test_background_merge_marks_ambiguous_submit_as_dispatched(self):
        from unittest.mock import patch
        import side_panel as sp

        target = {"webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/X"}
        with patch.object(sp, "find_doubao_chat_target", return_value=(target, None)), \
                patch.object(sp, "cdp_evaluate", return_value={
                    "ok": False, "reason": "steer_unverified", "attempted": True}):
            res = sp.run_doubao_background_merge("t1", "x", dispatch_token="tok-1")
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "steer_unverified")
        self.assertTrue(res["dispatched"])

        with patch.object(sp, "find_doubao_chat_target", return_value=(target, None)), \
                patch.object(sp, "cdp_evaluate", return_value={
                    "ok": False, "reason": "task_not_running", "attempted": False}):
            res = sp.run_doubao_background_merge("t1", "x", dispatch_token="tok-1")
        self.assertFalse(res["ok"])
        self.assertFalse(res["dispatched"])

    def test_inject_bridge_done_event_keeps_images_and_skills(self):
        import side_panel as sp

        br = sp.InjectBridgeServer(0)
        item = {
            "msg_id": "br-img-1", "type": "add", "content": "看这张图",
            "host_content": "四步协议\n看这张图\n【附带图片】",
            "images": [{"id": "i1", "name": "截图.png", "path": "C:\\tmp\\image_1.png",
                        "width": 100, "height": 80}],
            "skill_mode": "auto", "skill_name": "ui-styling", "skill_group": "UI/UX",
            "skill_path": "side_skills/uiux/ui-styling/SKILL.md", "skill_reason": "命中 ui样式",
        }
        self.assertTrue(br.enqueue(item, item["host_content"])["ok"])
        got = br.take_next({"tool_call_id": "tc-img", "tool_name": "Read"})
        self.assertEqual(len(got), 1)
        br.ack(["br-img-1"], True, {"tool_call_id": "tc-img", "tool_name": "Read"})
        events = br.drain_events()
        done = [e for e in events if e.get("type") == "done" and e.get("ok")]
        self.assertEqual(len(done), 1)
        carried = done[0]["items"][0]
        self.assertEqual(carried["skill_name"], "ui-styling")
        self.assertEqual(carried["skill_mode"], "auto")
        self.assertEqual(carried["images"][0]["path"], "C:\\tmp\\image_1.png")

    def test_inject_bridge_requeue_after_ack(self):
        import side_panel as sp

        br = sp.InjectBridgeServer(0)
        item = {"msg_id": "br-retry-1", "type": "add", "content": "重试", "host_content": "四步协议\n重试"}
        br.enqueue(item, "四步协议\n重试")
        self.assertEqual(len(br.take_next({"tool_call_id": "tc-1"})), 1)
        br.ack(["br-retry-1"], True, {"tool_call_id": "tc-1"})
        self.assertEqual(br.status()["done"], 1)
        self.assertTrue(br.requeue("br-retry-1", "四步协议\n重试", item))
        st = br.status()
        self.assertEqual(st["pending"], 1)
        self.assertIn("br-retry-1", st["pending_ids"])
        again = br.take_next({"tool_call_id": "tc-2"})
        self.assertEqual(again[0]["msg_id"], "br-retry-1")

    def test_image_cache_is_ascii_and_manifest_requires_reading(self):
        import os
        import tempfile
        from unittest.mock import patch
        import side_panel as sp

        try:
            from PIL import Image
        except Exception:
            self.skipTest("Pillow unavailable")
        with tempfile.TemporaryDirectory() as td:
            with patch.dict(os.environ, {"SIDE_PANEL_ATTACH_DIR": td}):
                img = Image.new("RGB", (8, 6), (180, 90, 60))
                rec = sp.save_image_attachment(pil_image=img, display_name="中文截图.png")
            self.assertEqual(Path(rec["path"]).parent.resolve(), Path(td).resolve())
            self.assertTrue(Path(rec["path"]).name.startswith("image_"))
            self.assertTrue(Path(rec["path"]).name.isascii())
            manifest = sp.format_image_manifest([rec])
            self.assertIn("【附带图片】", manifest)
            self.assertIn(rec["path"], manifest)
            self.assertIn("请务必先用本地图片读取工具", manifest)

    def test_latest_context_task_progress_tracks_latest_message(self):
        import side_panel as sp

        replies = [
            {"id": "rep-1", "delivered_via": "tool_result_inject", "ts": 10,
             "reply_to": {"msg_id": "m1", "type": "add", "content": "旧任务文字"}},
            {"id": "rep-2", "delivered_via": "tool_result_inject", "ts": 20, "context_verified": True,
             "reply_to": {"msg_id": "m2", "type": "add", "content": "最新追加：让会话卡片更新"}},
        ]
        task, step = sp.latest_context_task_progress([], replies)
        self.assertEqual(task, "最新追加：让会话卡片更新")
        self.assertEqual(step, "已实时并入任务 · 等待四步回写")
        replies.append({"id": "echo-m2", "msg_id": "m2", "host_echo": True, "content": "四步"})
        task, step = sp.latest_context_task_progress([], replies)
        self.assertEqual(step, "宿主已复述并回写四步")
        task, step = sp.latest_context_task_progress(
            [{"type": "add", "content": "等待工具回传的消息", "created_at": 30}], replies)
        self.assertEqual(task, "等待工具回传的消息")
        self.assertIn("工具回传", step)

    def test_steer_prompt_has_dedup_marker_for_retry(self):
        import side_panel as sp

        class Dummy:
            _steer_item_id = staticmethod(sp.SideQueueApp._steer_item_id)
            _listener_command = lambda self: ["side_agent_poll.exe"]

        text = sp.SideQueueApp._steer_prompt_text(Dummy(), {
            "msg_id": "dedup-1", "type": "add", "content": "不要重复执行",
            "host_content": "复述要求 自审 逐步自述 全过程自述\n不要重复执行",
        })
        self.assertIn("【实时并入编号】dedup-1", text)
        self.assertIn("禁止重复执行", text)
        self.assertIn("重复副本只作确认", text)
        self.assertEqual(text.count("【实时并入编号】"), 1)

    def test_theme_palettes_light_and_dark(self):
        import side_panel as sp
        try:
            sp.apply_theme_palette("light")
            self.assertEqual(sp.CURRENT_THEME, "light")
            self.assertEqual(sp.BG, "#EDE9DF")
            sp.apply_theme_palette("dark")
            self.assertEqual(sp.CURRENT_THEME, "dark")
            self.assertEqual(sp.BG, "#1D1A17")
            self.assertNotEqual(sp.CARD, "#FBF9F4")
            # 深色仍是暖墨炭底，不是旧深色极光/蓝紫霓虹
            self.assertNotIn(sp.ACCENT.upper(), ("#8EC5FF", "#7C86F0", "#8FE8FF"))
            self.assertFalse(sp.BG.upper().startswith("#04"))
        finally:
            sp.apply_theme_palette("light")

    def test_latest_delivery_status_stages(self):
        import side_panel as sp
        st = sp.latest_delivery_status([{"type": "add", "content": "待发", "created_at": 1}], [])
        self.assertEqual(st["stage"], 0)
        self.assertIn("等待豆包", st["detail_line"])
        rep = {"id": "rep-m1", "ts": 100.0, "delivered_via": "tool_result_inject",
               "reply_to": {"msg_id": "m1", "type": "add", "content": "追加"}}
        st = sp.latest_delivery_status([], [rep], activity_mtime=90.0)
        self.assertEqual(st["stage"], 1)
        self.assertIn("等待进入当前任务上下文", st["detail_line"])
        rep_ctx = dict(rep, context_verified=True)
        st = sp.latest_delivery_status([], [rep_ctx], activity_mtime=90.0)
        self.assertEqual(st["stage"], 2)
        self.assertIn("豆包已收到", st["detail_line"])
        self.assertIn("已并入当前任务", st["detail_line"])
        st = sp.latest_delivery_status([], [rep_ctx], activity_mtime=101.0)
        self.assertEqual(st["stage"], 3)
        self.assertIn("已开始执行", st["detail_line"])
        echo = {"id": "echo-m1", "msg_id": "m1", "host_echo": True, "content": "四步"}
        st = sp.latest_delivery_status([], [dict(rep, echoed=True), echo], activity_mtime=90.0)
        self.assertEqual(st["stage"], 3)
        self.assertTrue(st["echoed"])
        self.assertEqual(st["short_line"], "投递 收到✓ 并入✓ 执行✓")

    def test_four_step_compliance_detects_complete_and_incomplete(self):
        import side_panel as sp

        good = (
            "1. 复述要求：用户希望软件核验豆包桌面端是否真的按四步输出，不完整就自动补提要求。\n"
            "2. 自审：目标是核验四步齐全，范围仅限当前回写文本，风险是误判名词罗列，因此要求每段有实质内容。\n"
            "3. 执行并逐步自述：第一步读取回写原文，第二步检查四步标题与段落内容，第三步记录核验结果并触发补提。\n"
            "4. 全过程自述：已完成四步核验逻辑、提示词补提、界面显示和回归测试，验证通过。"
        )
        res = sp.check_four_step_compliance(good)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["missing"], [])
        self.assertEqual(res["score"], 4)
        # 只在句子里罗列四个名词，不能算完成四步
        bad = "收到，已按四步协议（复述/自审/逐步自述/全过程自述）输出，请查收。"
        res = sp.check_four_step_compliance(bad)
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["missing"]), 4)
        # 缺全过程自述（或内容过短）必须识别为缺项
        partial = "\n".join(good.splitlines()[:3])
        res = sp.check_four_step_compliance(partial)
        self.assertFalse(res["ok"])
        self.assertIn("全过程自述", res["missing"])
        line = sp.format_protocol_audit_line({"ok": False, "missing": ["全过程自述"], "reminded": 1})
        self.assertIn("缺少 全过程自述", line)
        self.assertIn("第1次", line)
        okline = sp.format_protocol_audit_line({"ok": True})
        self.assertIn("四步核验 ✓", okline)

    def test_protocol_audit_auto_reminds_then_accepts_fixed_echo(self):
        import tempfile
        import side_panel as sp

        class Dummy:
            _protocol_audit_state = sp.SideQueueApp._protocol_audit_state
            _save_protocol_audit = sp.SideQueueApp._save_protocol_audit
            _audit_host_echo_compliance = sp.SideQueueApp._audit_host_echo_compliance

            def __init__(self):
                self._protocol_audit = {}
                self.reminders = []
                self.statuses = []

            def _send_protocol_reminder(self, mid, res, n, orig):
                self.reminders.append((mid, list(res.get("missing") or []), n))
                return True

            def _set_status(self, text, error=False):
                self.statuses.append((text, error))

        old_base = sp.base_dir
        with tempfile.TemporaryDirectory() as td:
            try:
                sp.base_dir = lambda: sp.Path(td)
                d = Dummy()
                echo_bad = {"id": "echo-m9", "msg_id": "m9", "host_echo": True, "ts": 50.0,
                            "reply_to": {"msg_id": "m9", "type": "add", "content": "测试四步核验"},
                            "content": "收到，已按四步（复述/自审/逐步自述/全过程自述）处理。"}
                d._audit_host_echo_compliance([echo_bad])
                self.assertEqual(len(d.reminders), 1)
                self.assertEqual(d.reminders[0][0], "m9")
                self.assertEqual(d.reminders[0][2], 1)
                self.assertFalse(d._protocol_audit["m9"]["ok"])
                # 同一份不达标文本不会反复补提
                d._audit_host_echo_compliance([echo_bad])
                self.assertEqual(len(d.reminders), 1)
                good = ("1. 复述要求：核验四步并自动补提。\n"
                        "2. 自审：检查四段标题与实质内容，避免误判。\n"
                        "3. 执行并逐步自述：读取回写、检查四段、记录结果并补提。\n"
                        "4. 全过程自述：完成核验、补提、显示与测试，全部通过。")
                echo_ok = dict(echo_bad, content=good, ts=60.0)
                d._audit_host_echo_compliance([echo_ok])
                self.assertTrue(d._protocol_audit["m9"]["ok"])
                self.assertEqual(len(d.reminders), 1)
                self.assertTrue(sp._protocol_audit_path().is_file())
            finally:
                sp.base_dir = old_base

    def test_builtin_global_rules_always_applied_and_idempotent(self):
        import side_panel as sp

        self.assertIn("MODIFIED", sp.BUILTIN_RULES)
        self.assertIn("VERIFICATION", sp.BUILTIN_RULES)
        self.assertIn("ROLLBACK", sp.BUILTIN_RULES)
        self.assertIn("NOT RUN", sp.BUILTIN_RULES)
        self.assertIn("不提供或协助绕过安全限制", sp.BUILTIN_RULES)
        out = sp.apply_global_rules("【旁路追加需求】测试内容")
        self.assertIn(sp.GLOBAL_RULES_MARKER, out)
        self.assertIn("【全局工程规范 · 内置版】", out)
        self.assertTrue(out.endswith("【旁路追加需求】测试内容"))
        self.assertEqual(out.count(sp.GLOBAL_RULES_MARKER), 1)
        self.assertEqual(sp.apply_global_rules(out), out)
        self.assertFalse(hasattr(sp, "GLOBAL_RULES_FILE"))
        self.assertFalse(hasattr(sp, "load_global_rules"))


    def test_entry_skill_line_shows_hit_or_miss(self):
        import side_panel as sp
        hit = {"reply_to": {"type": "add", "skill_mode": "auto", "skill_group": "potato",
                            "skill_name": "how", "skill_reason": "架构梳理"}, "content": "x"}
        line = sp.entry_skill_line(hit)
        self.assertIn("命中技能：自动识别", line)
        self.assertIn("potato / how", line)
        self.assertIn("架构梳理", line)
        miss = {"reply_to": {"type": "ask", "content": "x"}, "content": "x"}
        self.assertIn("命中技能：未命中", sp.entry_skill_line(miss))
        echo = {"host_echo": True, "reply_to": {"type": "add"}, "content": "x"}
        self.assertEqual(sp.entry_skill_line(echo), "")

    def test_inject_bridge_persists_sandbox_routes(self):
        import side_panel as sp, tempfile
        old_base = sp.base_dir
        with tempfile.TemporaryDirectory() as td:
            try:
                sp.base_dir = lambda: sp.Path(td)
                b1 = sp.InjectBridgeServer(47831)
                b1._sandbox_routes["sandbox-x"] = {"thread": "t1", "agent_id": "a1", "learned_at": sp.time.time()}
                b1._save_routes()
                b2 = sp.InjectBridgeServer(47831)
                self.assertEqual(b2._sandbox_routes.get("sandbox-x", {}).get("thread"), "t1")
                self.assertEqual(b2._sandbox_routes.get("sandbox-x", {}).get("agent_id"), "a1")
            finally:
                sp.base_dir = old_base


    def test_inject_bridge_withdraw_and_prune_served(self):
        import side_panel as sp, time as _time
        b = sp.InjectBridgeServer(0)
        b.enqueue({"msg_id": "m1", "type": "add", "content": "a", "thread": "t1"}, "p1")
        b.enqueue({"msg_id": "m2", "type": "add", "content": "b", "thread": "t2"}, "p2")
        gone = b.withdraw(thread="t1")
        self.assertEqual([x["msg_id"] for x in gone], ["m1"])
        self.assertEqual([x["msg_id"] for x in b._pending], ["m2"])
        b._served["old"] = {"served_at": 0.0}
        b._served["new"] = {"served_at": _time.time()}
        b._prune_served()
        self.assertNotIn("old", b._served)
        self.assertIn("new", b._served)

    def test_get_inject_bridge_raises_when_start_fails(self):
        import side_panel as sp
        old = sp._INJECT_BRIDGE
        try:
            b = sp.InjectBridgeServer(0)
            b._httpd = None
            b.start = lambda: False
            sp._INJECT_BRIDGE = b
            with self.assertRaises(RuntimeError):
                sp.get_inject_bridge()
        finally:
            sp._INJECT_BRIDGE = old

    def test_file_lock_and_attachment_cache_prune(self):
        import harness_core as hc, side_panel as sp, tempfile, os as _os, time as _time
        with tempfile.TemporaryDirectory() as td:
            p = sp.Path(td) / "x.json"
            with hc.file_lock(p):
                with self.assertRaises(TimeoutError):
                    with hc.file_lock(p, timeout=0.05):
                        pass
            self.assertFalse((sp.Path(td) / "x.json.lock").exists())
            old_env = _os.environ.get("SIDE_PANEL_ATTACH_DIR")
            try:
                _os.environ["SIDE_PANEL_ATTACH_DIR"] = td
                for i in range(5):
                    f = sp.Path(td) / f"image_{i}.png"
                    f.write_bytes(b"x")
                    _os.utime(f, (1000 + i, 1000 + i))
                sp._ATTACH_PRUNE_LAST = 0.0
                removed = sp.prune_attachment_cache(max_files=2, max_age_days=30)
                self.assertGreaterEqual(removed, 3)
                left = list(sp.Path(td).glob("image_*.png"))
                self.assertLessEqual(len(left), 2)
            finally:
                if old_env is None:
                    _os.environ.pop("SIDE_PANEL_ATTACH_DIR", None)
                else:
                    _os.environ["SIDE_PANEL_ATTACH_DIR"] = old_env


if __name__ == "__main__":
    unittest.main()
