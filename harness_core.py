# -*- coding: utf-8 -*-
"""宿主 Harness 内核（host harness core）。

职责：
1. 统一消息信封：规范 type / content / msg_id / target_key / skill / created_at，消息 ID 幂等；
2. 状态机与审计：queued（待并入）→ delivered（已生成旁路回执）→ echoed（主对话已复述）→ done / failed / retracted；
   SQLite 持久化到同目录 harness.db，跨进程安全，供面板与后台监听器共享；
3. Agent Adapter 边界：定义 discover / capabilities / health 契约，内置豆包电脑版旁路文件适配器，
   后续接入其他 Agent 只需注册新的 Adapter，不改宿主核心；
4. 技能宿主清单：输出版本化 manifest，便于界面与诊断核对。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from abc import ABC, abstractmethod
from contextlib import contextmanager
from pathlib import Path

HARNESS_DB_NAME = "harness.db"


@contextmanager
def file_lock(path, timeout: float = 2.0, stale: float = 10.0):
    """跨进程文件互斥锁：side_panel 与 side_agent_poll 共写 side_replies.json / side_feed.json 时防丢更新。"""
    target = Path(path)
    lock = target.with_name(target.name + ".lock")
    deadline = time.time() + max(0.05, float(timeout))
    fd = None
    while True:
        try:
            lock.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, f"{os.getpid()}:{time.time()}".encode())
            except OSError:
                pass
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > stale:
                    lock.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.time() >= deadline:
                raise TimeoutError(f"file lock timeout: {lock}")
            time.sleep(0.01)
        except OSError:
            if time.time() >= deadline:
                raise
            time.sleep(0.01)
    try:
        yield
    finally:
        try:
            if fd is not None:
                os.close(fd)
        except OSError:
            pass
        try:
            lock.unlink(missing_ok=True)
        except OSError:
            pass
VALID_KINDS = ("add", "ask", "stop")
HARNESS_FIELDS = (
    "request_type", "intent_summary", "self_review_summary", "review_json",
    "skill_review_json", "final_prompt", "host_target", "review_decision",
)
STATES = ("queued", "delivered", "echoed", "done", "failed", "retracted")
TERMINAL_STATES = ("done", "failed", "retracted")
ALLOWED_TRANSITIONS = {
    "queued": {"delivered", "echoed", "failed", "retracted", "done"},
    "delivered": {"echoed", "done", "failed"},
    "echoed": {"done", "failed"},
    "done": set(),
    "failed": set(),
    "retracted": set(),
}
SKILL_FIELDS = (
    "skill_mode", "skill_id", "skill_name", "skill_group", "skill_path",
    "skill_reason", "skill_confidence", "skill_score", "skill_fallback",
    "skill_source", "skill_model", "skill_net_error",
    "skill_category", "skill_category_label", "skill_problem", "skill_terms",
)
# 每条提问/追加需求强制附带的宿主执行契约：先复述，再自审，执行中逐步自述，完成后自述全过程。
HOST_WORKFLOW_CONTRACT = (
    "【必须执行 · 每次提问/追加需求默认生效，禁止跳过】\n"
    "收到本条后必须按顺序完整输出以下内容，不得省略、不得合并、不得只回复“收到”；即使问题很简单也必须执行：\n"
    "1. 复述要求：先用你自己的话复述用户要求（不能原样照抄），确认理解。\n"
    "2. 自审：完整自审一遍目标、范围、约束、风险与预判失败点，再确定执行方案。\n"
    "3. 执行并逐步自述：每执行一步都先说明这一步要做什么，再展示操作过程与自审结果（逐步自述每一步操作）。\n"
    "4. 全过程自述：完成后最后自述整个过程（每一步做了什么、验证结果、遗留问题）。\n"
    "以上四段必须直接显示在宿主对话/界面中让用户看到，不能只在软件侧窗显示送达回执或只写日志；未实际输出给用户即视为未完成。"
)


def new_msg_id(now: float | None = None) -> str:
    """生成带时间前缀的唯一消息 ID（信封幂等键）。"""
    stamp = int((now if now is not None else time.time()) * 1000)
    return f"{stamp}-{uuid.uuid4().hex[:8]}"


def _clean_str(value, limit: int = 0) -> str:
    text = str(value or "").strip()
    return text[:limit] if limit else text


def normalize_message(raw, default_id: str | None = None) -> tuple[dict | None, str]:
    """边界校验并规范化消息信封；返回 (envelope, error)。"""
    if isinstance(raw, str):
        raw = {"type": "add", "content": raw}
    if not isinstance(raw, dict):
        return None, "消息必须是 JSON 对象"
    kind = _clean_str(raw.get("type") or raw.get("kind")).lower()
    if kind not in VALID_KINDS:
        return None, f"type 必须是 {'/'.join(VALID_KINDS)}"
    content = str(raw.get("content") if raw.get("content") is not None else "")
    if kind == "stop":
        content = content.strip() or "停止"
    elif not content.strip():
        return None, "content 不能为空"
    msg_id = _clean_str(raw.get("msg_id") or raw.get("id"), 96) or _clean_str(default_id, 96) or new_msg_id()
    created_at = raw.get("created_at")
    try:
        created_at = float(created_at) if created_at is not None else time.time()
    except (TypeError, ValueError):
        created_at = time.time()
    env = {
        "msg_id": msg_id,
        "type": kind,
        "content": content,
        "created_at": created_at,
        "target_key": _clean_str(raw.get("target_key"), 160),
    }
    for key in ("agent_id", "thread", "agent", "conversation", "source"):
        value = _clean_str(raw.get(key), 200)
        if value:
            env[key] = value
    for key in SKILL_FIELDS:
        if raw.get(key) not in (None, ""):
            env[key] = raw.get(key)
    for key in HARNESS_FIELDS:
        if raw.get(key) not in (None, ""):
            env[key] = raw.get(key)
    if raw.get("skill_fallback"):
        env["skill_fallback"] = True
    return env, ""


def _content_points(content: str, limit: int = 5) -> list[str]:
    """把要求拆成可读要点（换行/分号/句号），用于自审复述与提示词组装。"""
    text = str(content or "").strip()
    if not text:
        return []
    raw_parts = []
    for line in text.replace("\r", "\n").split("\n"):
        line = line.strip()
        if not line:
            continue
        raw_parts.extend([p.strip() for p in line.replace("；", "。").replace(";", "。").split("。") if p.strip()])
    points = []
    for p in raw_parts:
        p = p[:120]
        if p and p not in points:
            points.append(p)
        if len(points) >= limit:
            break
    return points


def analyze_request(raw) -> dict:
    """第 1 层自审：判定要求类型、复述意图、列出要点与歧义（本地确定性规则）。"""
    env, err = normalize_message(raw)
    if err:
        return {"ok": False, "error": err}
    kind = env["type"]
    content = env["content"]
    text = content.strip().lower()
    if kind == "stop":
        req_type = "停止追加（本地控制）"
        summary = "停止继续向当前运行任务追加；不向豆包任务发送停止指令。"
        points = ["停止继续追加"]
        ambiguities = []
    elif kind == "ask":
        if any(k in text for k in ("为什么", "为何", "怎么", "如何", "what", "why", "how", "?", "？")):
            req_type = "提问-原因/方法"
        else:
            req_type = "提问"
        points = _content_points(content)
        summary = "用户想了解：" + (points[0] if points else content[:60])
        ambiguities = []
        if len(content.strip()) < 4:
            ambiguities.append("问题过短，可能缺少上下文")
    else:
        if any(k in text for k in ("修复", "排查", "bug", "报错", "崩溃", "闪退", "故障", "不工作", "没反应", "失败", "debug", "fix")):
            req_type = "追加需求-修复/排查"
        elif any(k in text for k in ("优化", "升级", "重构", "精简", "瘦身", "改善", "提升", "性能")):
            req_type = "追加需求-优化/升级"
        elif any(k in text for k in ("自审", "审计", "审查", "检查", "review", "验收")):
            req_type = "追加需求-审查/自审"
        elif any(k in text for k in ("实现", "制作", "做", "开发", "新增", "加上", "接入", "改成", "增加", "写")):
            req_type = "追加需求-实现/制作"
        else:
            req_type = "追加需求"
        points = _content_points(content)
        summary = "用户要求" + req_type.replace("追加需求", "") + "：" + "；".join(points[:2] if points else [content[:60]])
        ambiguities = []
        if len(content.strip()) < 5:
            ambiguities.append("要求过短，可能缺少目标或约束")
        if req_type == "追加需求":
            ambiguities.append("未识别到明确动作词，按一般追加需求处理")
    return {
        "ok": True,
        "request_kind": kind,
        "request_type": req_type,
        "intent_summary": summary,
        "key_points": points,
        "ambiguities": ambiguities,
        "self_review_passed": True,
        "self_review_summary": f"判定为「{req_type}」；要点 {len(points)} 条" + (
            f"；歧义提示：{'；'.join(ambiguities)}" if ambiguities else "；无阻塞歧义"
        ),
    }


def review_skill_fit(skill_fields: dict | None, content: str, kind: str,
                     skills: list[dict] | None = None,
                     hints: dict | None = None) -> dict:
    """第 2 层自审：选中的应用技能是否符合且可用；失败给出回退结论，不阻断发送。"""
    fields = skill_fields if isinstance(skill_fields, dict) else {}
    if kind == "stop":
        return {"applicable": False, "usable": False, "decision": "skip",
                "reason": "停止追加不需要技能", "skill_id": "", "skill_name": ""}
    if not fields or str(fields.get("skill_mode") or "") == "none":
        return {"applicable": False, "usable": False, "decision": "none",
                "reason": "未指定/未匹配到技能，仅使用四段协议发送要求",
                "skill_id": "", "skill_name": ""}
    skill_id = str(fields.get("skill_id") or "").strip()
    skill_name = str(fields.get("skill_name") or "").strip()
    skill_path = str(fields.get("skill_path") or "").strip()
    registry = {str(s.get("id") or ""): s for s in (skills or []) if isinstance(s, dict)}
    sk = registry.get(skill_id)
    if sk is None and skills is not None:
        for cand in skills:
            if skill_name and (cand.get("name") == skill_name or cand.get("folder") == skill_name):
                sk = cand
                break
    if skills is not None and sk is None:
        return {"applicable": False, "usable": False, "decision": "drop",
                "reason": f"技能 {skill_id or skill_name or '未知'} 不在内置技能清单中，已回退为不带技能",
                "skill_id": skill_id, "skill_name": skill_name}
    # 校验实际将下发给宿主的 skill_path（若字段里带了路径，就以它为准；缺失时回退清单路径）
    path_text = str(fields.get("skill_path") or (sk or {}).get("path") or "").strip()
    path = Path(path_text) if path_text else None
    if path is None or not path.is_file():
        return {"applicable": False, "usable": False, "decision": "drop",
                "reason": f"技能 {skill_name or skill_id} 的 SKILL.md 不存在，无法应用，已回退为不带技能",
                "skill_id": skill_id, "skill_name": skill_name}
    try:
        size = path.stat().st_size
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            head = fh.read(400)
    except OSError as exc:
        return {"applicable": False, "usable": False, "decision": "drop",
                "reason": f"技能文件不可读：{str(exc)[:80]}，已回退为不带技能",
                "skill_id": skill_id, "skill_name": skill_name}
    if size < 30 or not head.strip():
        return {"applicable": False, "usable": False, "decision": "drop",
                "reason": f"技能 {skill_name or skill_id} 内容为空或过短，不可用，已回退为不带技能",
                "skill_id": skill_id, "skill_name": skill_name}
    # 适用性：显式命中技能名/目录/路由提示词，或联网模型给出中高置信度与理由
    text = str(content or "").lower()
    names = [n for n in (skill_name.lower(), str((sk or {}).get("folder") or "").lower(),
                         skill_id.split(":")[-1].lower()) if n]
    hit = [n for n in names if n and n in text]
    hint_hits = []
    if isinstance(hints, dict):
        for h in hints.get(str((sk or {}).get("id") or skill_id), []) or []:
            hs = str(h).lower().strip()
            if hs and hs in text and hs not in hint_hits:
                hint_hits.append(str(h))
    src = str(fields.get("skill_source") or "local")
    conf = str(fields.get("skill_confidence") or "").lower()
    reason_text = str(fields.get("skill_reason") or "").strip()
    mode = str(fields.get("skill_mode") or "auto")
    # 新版分类路由透传的命中依据（问题类别 + 具体问题命中词），作为可解释匹配证据
    compact_text = re.sub(r"\s+", "", text)
    for term in re.split(r"[、,，;；]+", str(fields.get("skill_terms") or "")):
        t = str(term or "").strip().lower()
        if t and (t in text or re.sub(r"\s+", "", t) in compact_text) and t not in hint_hits:
            hint_hits.append(t)
    if isinstance(sk, dict):
        desc_low = str(sk.get("desc") or "").lower()
        for tok in re.findall(r"[a-z][a-z0-9-]{3,}", text):
            if tok in desc_low and tok not in hint_hits:
                hint_hits.append(tok)
    applicable = bool(hit or hint_hits)
    if mode == "manual":
        applicable = True  # 用户手动点名技能，文件可用即尊重用户选择
    if not applicable and src == "network" and (conf in ("high", "medium") or reason_text):
        applicable = True
    if not applicable:
        return {"applicable": False, "usable": False, "decision": "drop",
                "reason": f"技能 {skill_name or skill_id} 与本次要求未形成可解释匹配，已回退为不带技能",
                "skill_id": skill_id, "skill_name": skill_name, "matched_terms": []}
    matched = (hit + hint_hits)[:6]
    cat_label = str(fields.get("skill_category_label") or "").strip()
    return {
        "applicable": True, "usable": True, "decision": "apply",
        "reason": f"技能存在且 SKILL.md 可读（{size} B），"
                  + (f"分类「{cat_label}」" if cat_label else "")
                  + f"命中：{'、'.join(matched) if matched else (reason_text or conf or '模型自审')}",
        "skill_id": str((sk or {}).get("id") or skill_id),
        "skill_name": skill_name or str((sk or {}).get("name") or ""),
        "matched_terms": matched,
        "size": size,
    }


def build_reviewed_prompt(content: str, kind: str, request_review: dict,
                           skill_review: dict, skill_fields: dict | None = None) -> str:
    """第 3 层：把自审后的提示词与用户要求组装成可发送给任意宿主的一段文本。"""
    req_type = str(request_review.get("request_type") or "追问")
    summary = str(request_review.get("intent_summary") or "")
    if kind == "stop":
        return "【本地控制】停止向当前运行任务继续追加；本条不会作为停止指令发送给宿主任务。"
    sk_review = skill_review if isinstance(skill_review, dict) else {}
    if sk_review.get("usable"):
        skill_line = f"应用技能：{skill_fields.get('skill_group', '') if skill_fields else ''} / {sk_review.get('skill_name', '')}（自审通过：{sk_review.get('reason', '')}）"
    else:
        skill_line = f"技能自审：不应用技能（{sk_review.get('reason', '未匹配到合适技能')}）"
    return (
        "【宿主 Harness 自审后的提示词】\n"
        f"{HOST_WORKFLOW_CONTRACT}\n\n"
        f"要求判定：{req_type}\n"
        f"意图复述：{summary}\n"
        f"{skill_line}\n"
        f"用户原始要求：{content}"
    )


def build_reviewed_envelope(raw, skills: list[dict] | None = None,
                            hints: dict | None = None,
                            adapter: str = "doubao-file",
                            now: float | None = None) -> tuple[dict | None, dict]:
    """完整自审流水线：要求判定 → 技能适用性复核 → 组装自审后提示词。

    返回 (enriched_envelope, pipeline_info)。若技能复核不通过，则移除技能字段并回退为不带技能。
    """
    env, err = normalize_message(raw)
    if err:
        return None, {"ok": False, "error": err}
    req = analyze_request(env)
    skill_fields = skill_summary(env)
    skill_rev = review_skill_fit(skill_fields, env["content"], env["type"], skills=skills, hints=hints)
    out = dict(env)
    if not skill_rev.get("usable"):
        for key in SKILL_FIELDS:
            out.pop(key, None)
        out["skill_fallback"] = False
    else:
        out["skill_id"] = skill_rev.get("skill_id") or out.get("skill_id", "")
        out["skill_name"] = skill_rev.get("skill_name") or out.get("skill_name", "")
    out["request_type"] = req.get("request_type", "")
    out["intent_summary"] = req.get("intent_summary", "")
    out["self_review_summary"] = req.get("self_review_summary", "")
    out["review_decision"] = skill_rev.get("decision", "")
    out["review_json"] = json.dumps({
        "request": req,
        "skill": skill_rev,
    }, ensure_ascii=False)
    out["final_prompt"] = build_reviewed_prompt(
        env["content"], env["type"], req, skill_rev, skill_fields if skill_rev.get("usable") else None
    )
    out["host_target"] = adapter
    return out, {"ok": True, "request": req, "skill": skill_rev, "final_prompt": out["final_prompt"]}


def skill_summary(raw_or_env: dict | None) -> dict:
    if not isinstance(raw_or_env, dict):
        return {}
    out = {}
    for key in SKILL_FIELDS:
        value = raw_or_env.get(key)
        if value not in (None, ""):
            out[key] = value
    return out


class HarnessStore:
    """SQLite 状态与事件日志存储；所有写操作幂等。"""

    def __init__(self, base_dir):
        self.base = Path(base_dir)
        self.path = self.base / HARNESS_DB_NAME
        self._lock = threading.RLock()

    @contextmanager
    def _db(self):
        self.base.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.path), timeout=4.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=4000")
            self._ensure_schema(conn)
            yield conn
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _ensure_schema(conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                content TEXT NOT NULL DEFAULT '',
                target_key TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT 'queued',
                skill_id TEXT NOT NULL DEFAULT '',
                skill_name TEXT NOT NULL DEFAULT '',
                adapter TEXT NOT NULL DEFAULT 'doubao-file',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                delivered_at REAL,
                echoed_at REAL,
                error TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_messages_state ON messages(state);
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                kind TEXT NOT NULL,
                message_id TEXT NOT NULL DEFAULT '',
                data TEXT NOT NULL DEFAULT '{}'
            );
            CREATE INDEX IF NOT EXISTS idx_events_msg ON events(message_id);
            """
        )
        existing = {str(r[1]) for r in conn.execute("PRAGMA table_info(messages)").fetchall()}
        for col, ddl in (
            ("meta_json", "ALTER TABLE messages ADD COLUMN meta_json TEXT NOT NULL DEFAULT '{}'"),
            ("final_prompt", "ALTER TABLE messages ADD COLUMN final_prompt TEXT NOT NULL DEFAULT ''"),
            ("response", "ALTER TABLE messages ADD COLUMN response TEXT NOT NULL DEFAULT ''"),
        ):
            if col not in existing:
                conn.execute(ddl)

    @staticmethod
    def _meta_json(env: dict) -> str:
        meta = {}
        for key in HARNESS_FIELDS + SKILL_FIELDS:
            if env.get(key) not in (None, ""):
                meta[key] = env.get(key)
        return json.dumps(meta, ensure_ascii=False)

    @staticmethod
    def _event(conn: sqlite3.Connection, kind: str, message_id: str = "", data: dict | None = None) -> None:
        conn.execute(
            "INSERT INTO events(ts, kind, message_id, data) VALUES (?, ?, ?, ?)",
            (time.time(), kind, message_id or "", json.dumps(data or {}, ensure_ascii=False)),
        )

    @staticmethod
    def _row(row) -> dict | None:
        if row is None:
            return None
        out = dict(row)
        out["state"] = str(out.get("state") or "queued")
        return out

    def record_enqueue(self, raw, adapter: str = "doubao-file") -> dict:
        """记录入队；同一 msg_id 只记一次（幂等）。"""
        env, err = normalize_message(raw)
        if err:
            return {"ok": False, "error": err, "created": False}
        now = time.time()
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT id, state FROM messages WHERE id = ?", (env["msg_id"],)).fetchone()
            if row is not None:
                return {"ok": True, "created": False, "duplicate": True, "id": env["msg_id"], "state": row["state"]}
            conn.execute(
                "INSERT INTO messages(id, kind, content, target_key, state, skill_id, skill_name, adapter, created_at, updated_at, meta_json, final_prompt) "
                "VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?)",
                (
                    env["msg_id"], env["type"], env["content"], env.get("target_key", ""),
                    str(env.get("skill_id") or ""), str(env.get("skill_name") or ""),
                    adapter or "doubao-file", env["created_at"], now,
                    self._meta_json(env), str(env.get("final_prompt") or ""),
                ),
            )
            self._event(conn, "message.queued", env["msg_id"], {
                "kind": env["type"], "target_key": env.get("target_key", ""),
                "skill_id": str(env.get("skill_id") or ""),
                "content_preview": env["content"][:120],
            })
            return {"ok": True, "created": True, "duplicate": False, "id": env["msg_id"], "state": "queued"}

    def mark_delivered(self, raw, adapter: str = "doubao-file", now: float | None = None) -> dict:
        """监听器生成回执后标记 delivered；重复投递返回 duplicate，不重复记事件。"""
        env, err = normalize_message(raw)
        if err:
            return {"ok": False, "error": err, "transitioned": False}
        now = time.time() if now is None else float(now)
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (env["msg_id"],)).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO messages(id, kind, content, target_key, state, skill_id, skill_name, adapter, created_at, updated_at, meta_json, final_prompt) "
                    "VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?)",
                    (
                        env["msg_id"], env["type"], env["content"], env.get("target_key", ""),
                        str(env.get("skill_id") or ""), str(env.get("skill_name") or ""),
                        adapter or "doubao-file", env["created_at"], now,
                        self._meta_json(env), str(env.get("final_prompt") or ""),
                    ),
                )
                prev = "queued"
            else:
                prev = str(row["state"] or "queued")
            if prev in ("delivered", "echoed", "done"):
                return {"ok": True, "transitioned": False, "duplicate": True, "id": env["msg_id"], "state": prev}
            if prev not in ALLOWED_TRANSITIONS or "delivered" not in ALLOWED_TRANSITIONS.get(prev, set()):
                return {"ok": False, "transitioned": False, "error": f"状态 {prev} 不能转为 delivered", "id": env["msg_id"], "state": prev}
            conn.execute(
                "UPDATE messages SET state='delivered', updated_at=?, delivered_at=?, error='', "
                "skill_id=?, skill_name=?, meta_json=?, final_prompt=? WHERE id=?",
                (
                    now, now, str(env.get("skill_id") or ""), str(env.get("skill_name") or ""),
                    self._meta_json(env), str(env.get("final_prompt") or ""), env["msg_id"],
                ),
            )
            self._event(conn, "message.delivered", env["msg_id"], {
                "kind": env["type"], "skill_id": str(env.get("skill_id") or ""),
                "skill_name": str(env.get("skill_name") or ""),
                "skill_source": str(env.get("skill_source") or ""),
            })
            return {"ok": True, "transitioned": True, "duplicate": False, "id": env["msg_id"], "state": "delivered"}

    def mark_echoed(self, msg_id: str, raw: dict | None = None, now: float | None = None) -> dict:
        """主对话已读取并复述该回执时标记 echoed，并刷新回执文件里的 echoed 状态。"""
        msg_id = _clean_str(msg_id, 96)
        if not msg_id:
            return {"ok": False, "transitioned": False, "error": "缺少 msg_id"}
        now = time.time() if now is None else float(now)
        raw_dict = raw if isinstance(raw, dict) else {}
        env, _err = normalize_message({
            **raw_dict,
            "msg_id": msg_id,
            "type": raw_dict.get("type") or raw_dict.get("kind") or "add",
            "content": raw_dict.get("content") or "（旁路回执）",
            "created_at": raw_dict.get("ts") or raw_dict.get("created_at") or now,
        })
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (msg_id,)).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO messages(id, kind, content, target_key, state, skill_id, skill_name, adapter, created_at, updated_at, delivered_at, echoed_at) "
                    "VALUES (?, ?, ?, ?, 'echoed', ?, ?, 'doubao-file', ?, ?, ?, ?)",
                    (
                        msg_id, env["type"], env["content"], env.get("target_key", ""),
                        str(env.get("skill_id") or ""), str(env.get("skill_name") or ""),
                        env["created_at"], now, env["created_at"], now,
                    ),
                )
                self._event(conn, "message.echoed", msg_id, {"kind": env["type"], "adopted": True})
                return {"ok": True, "transitioned": True, "id": msg_id, "state": "echoed"}
            prev = str(row["state"] or "queued")
            if prev in ("echoed", "done"):
                return {"ok": True, "transitioned": False, "duplicate": True, "id": msg_id, "state": prev}
            if prev not in ALLOWED_TRANSITIONS or "echoed" not in ALLOWED_TRANSITIONS.get(prev, set()):
                return {"ok": False, "transitioned": False, "error": f"状态 {prev} 不能转为 echoed", "id": msg_id, "state": prev}
            conn.execute(
                "UPDATE messages SET state='echoed', updated_at=?, echoed_at=?, error='' WHERE id=?",
                (now, now, msg_id),
            )
            self._event(conn, "message.echoed", msg_id, {"kind": str(row["kind"] or ""), "echoed_from": prev})
            return {"ok": True, "transitioned": True, "id": msg_id, "state": "echoed"}

    def mark_done(self, msg_id: str, now: float | None = None) -> dict:
        return self._transition_simple(msg_id, "done", "message.done", now)

    def mark_failed(self, msg_id: str, error: str = "", now: float | None = None) -> dict:
        return self._transition_simple(msg_id, "failed", "message.failed", now, error=_clean_str(error, 200))

    def mark_retracted(self, msg_id: str, now: float | None = None) -> dict:
        return self._transition_simple(msg_id, "retracted", "message.retracted", now)

    def _transition_simple(self, msg_id: str, target: str, event_kind: str,
                           now: float | None = None, error: str = "") -> dict:
        msg_id = _clean_str(msg_id, 96)
        if not msg_id:
            return {"ok": False, "transitioned": False, "error": "缺少 msg_id"}
        now = time.time() if now is None else float(now)
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT state FROM messages WHERE id = ?", (msg_id,)).fetchone()
            if row is None:
                return {"ok": False, "transitioned": False, "error": "消息不存在", "id": msg_id}
            prev = str(row["state"] or "queued")
            if prev == target:
                return {"ok": True, "transitioned": False, "duplicate": True, "id": msg_id, "state": prev}
            if prev not in ALLOWED_TRANSITIONS or target not in ALLOWED_TRANSITIONS.get(prev, set()):
                return {"ok": False, "transitioned": False, "error": f"状态 {prev} 不能转为 {target}", "id": msg_id, "state": prev}
            if target == "failed":
                conn.execute("UPDATE messages SET state=?, updated_at=?, error=? WHERE id=?", (target, now, error, msg_id))
            else:
                conn.execute("UPDATE messages SET state=?, updated_at=? WHERE id=?", (target, now, msg_id))
            self._event(conn, event_kind, msg_id, {"from": prev, "error": error} if error else {"from": prev})
            return {"ok": True, "transitioned": True, "id": msg_id, "state": target}

    def append_event(self, kind: str, message_id: str = "", data: dict | None = None) -> None:
        with self._lock, self._db() as conn:
            self._event(conn, _clean_str(kind, 80) or "host.event", message_id or "", data or {})

    def set_result(self, msg_id: str, response: str = "", error: str = "", ok: bool = True) -> dict:
        """记录外部宿主的返回内容或错误（不改变状态机，由调用方 mark_delivered/mark_done/mark_failed）。"""
        msg_id = _clean_str(msg_id, 96)
        if not msg_id:
            return {"ok": False, "error": "缺少 msg_id"}
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT id, state FROM messages WHERE id = ?", (msg_id,)).fetchone()
            if row is None:
                return {"ok": False, "error": "消息不存在", "id": msg_id}
            conn.execute(
                "UPDATE messages SET response=?, updated_at=?, error=? WHERE id=?",
                (_clean_str(response, 4000), time.time(), _clean_str(error, 400), msg_id),
            )
            self._event(conn, "message.result" if ok else "message.result_error", msg_id, {
                "ok": bool(ok),
                "response_preview": _clean_str(response, 200),
                "error": _clean_str(error, 200),
            })
            return {"ok": True, "id": msg_id, "response": _clean_str(response, 4000)}

    def get(self, msg_id: str) -> dict | None:
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (_clean_str(msg_id, 96),)).fetchone()
            return self._row(row)

    def list_messages(self, limit: int = 100) -> list[dict]:
        limit = max(1, min(500, int(limit or 100)))
        with self._lock, self._db() as conn:
            rows = conn.execute(
                "SELECT * FROM messages ORDER BY created_at DESC, id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [self._row(r) for r in rows if r is not None]

    def list_events(self, limit: int = 100, message_id: str | None = None) -> list[dict]:
        limit = max(1, min(1000, int(limit or 100)))
        with self._lock, self._db() as conn:
            if message_id:
                rows = conn.execute(
                    "SELECT seq, ts, kind, message_id, data FROM events WHERE message_id = ? ORDER BY seq DESC LIMIT ?",
                    (message_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT seq, ts, kind, message_id, data FROM events ORDER BY seq DESC LIMIT ?", (limit,)
                ).fetchall()
            out = []
            for r in rows:
                item = dict(r)
                try:
                    item["data"] = json.loads(item.get("data") or "{}")
                except ValueError:
                    item["data"] = {}
                out.append(item)
            return out

    def stats(self) -> dict:
        with self._lock, self._db() as conn:
            counts = {}
            for row in conn.execute("SELECT state, COUNT(*) AS n FROM messages GROUP BY state").fetchall():
                counts[str(row["state"])] = int(row["n"])
            total = sum(counts.values())
            events = int(conn.execute("SELECT COUNT(*) AS n FROM events").fetchone()["n"])
            return {
                "total": total,
                "queued": counts.get("queued", 0),
                "delivered": counts.get("delivered", 0),
                "echoed": counts.get("echoed", 0),
                "done": counts.get("done", 0),
                "failed": counts.get("failed", 0),
                "retracted": counts.get("retracted", 0),
                "events": events,
                "by_state": counts,
            }

    def clear(self) -> dict:
        """清空面板时间线时同步清空消息与事件记录。"""
        with self._lock, self._db() as conn:
            m = conn.execute("DELETE FROM messages").rowcount
            e = conn.execute("DELETE FROM events").rowcount
            return {"messages": int(m), "events": int(e)}


class AgentAdapter(ABC):
    """可插拔 Agent 适配器契约；宿主只依赖此接口，不直接耦合具体 Agent。"""

    name = ""
    display_name = ""
    target_app = ""

    @abstractmethod
    def health(self) -> dict:
        raise NotImplementedError

    @abstractmethod
    def capabilities(self) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def discover(self) -> dict:
        raise NotImplementedError

    def send(self, prompt: str, envelope: dict | None = None) -> dict:
        """把自审后的提示词发送给宿主；默认不支持，具体适配器覆写。"""
        return {"ok": False, "error": f"{self.display_name or self.name} 未实现直接投递"}

    def available(self) -> bool:
        try:
            return bool(self.health().get("ok"))
        except Exception:
            return False

    def describe(self) -> dict:
        try:
            health = self.health()
        except Exception as exc:  # 适配器故障不能拖垮宿主
            health = {"ok": False, "error": str(exc)[:160]}
        try:
            caps = list(self.capabilities())
        except Exception:
            caps = []
        try:
            discovered = self.discover()
        except Exception as exc:
            discovered = {"error": str(exc)[:160]}
        return {
            "name": self.name,
            "display_name": self.display_name,
            "target_app": self.target_app,
            "capabilities": caps,
            "health": health,
            "discover": discovered,
        }


class DoubaoFileAdapter(AgentAdapter):
    """豆包电脑版适配器：复用现有 side_queue / side_replies / side_feed 文件通道，不操作界面。"""

    name = "doubao-file"
    display_name = "豆包电脑版 · 旁路文件通道"
    target_app = "豆包电脑版"

    def __init__(self, base_dir):
        self.base = Path(base_dir)

    def health(self) -> dict:
        return {
            "ok": self.base.is_dir(),
            "available": self.base.is_dir(),
            "transport": "side_queue.json",
            "base": str(self.base),
        }

    def capabilities(self) -> list[str]:
        return [
            "discover_context", "submit_add", "submit_ask", "submit_stop",
            "receipt", "feed", "live_listener", "multi_agent_context",
            "self_review_prompt", "four_step_protocol",
        ]

    def discover(self) -> dict:
        ctx_path = self.base / "side_context.json"
        ctx = {}
        try:
            raw = json.loads(ctx_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                ctx = {k: raw.get(k) for k in ("agent", "agent_id", "thread", "conversation", "status")
                       if raw.get(k) not in (None, "")}
        except (OSError, ValueError):
            pass
        return {
            "adapter": self.name,
            "target_app": self.target_app,
            "base": str(self.base),
            "context_file": ctx_path.name if ctx_path.is_file() else "",
            "context": ctx,
            "queue_file": "side_queue.json",
            "replies_file": "side_replies.json",
            "feed_file": "side_feed.json",
        }


BUILTIN_CLI_HOSTS = (
    {"id": "claude-code", "display_name": "Claude Code · CLI", "target_app": "Claude Code",
     "executable": "claude", "args": ["-p", "{prompt}"]},
    {"id": "codex-cli", "display_name": "OpenAI Codex · CLI", "target_app": "OpenAI Codex CLI",
     "executable": "codex", "args": ["exec", "{prompt}"]},
    {"id": "gemini-cli", "display_name": "Gemini CLI", "target_app": "Gemini CLI",
     "executable": "gemini", "args": ["-p", "{prompt}"]},
    {"id": "cursor-agent", "display_name": "Cursor Agent · CLI", "target_app": "Cursor",
     "executable": "cursor-agent", "args": ["-p", "{prompt}"]},
    {"id": "copilot-cli", "display_name": "GitHub Copilot · CLI", "target_app": "GitHub Copilot CLI",
     "executable": "copilot", "args": ["-p", "{prompt}"]},
    {"id": "qwen-code", "display_name": "Qwen Code · CLI", "target_app": "Qwen Code",
     "executable": "qwen", "args": ["-p", "{prompt}"]},
    {"id": "opencode-cli", "display_name": "OpenCode · CLI", "target_app": "OpenCode",
     "executable": "opencode", "args": ["run", "{prompt}"]},
)


BUILTIN_API_HOSTS = (
    {"id": "openai-api", "display_name": "OpenAI / ChatGPT · API", "target_app": "OpenAI",
     "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini", "api_key_env": "OPENAI_API_KEY"},
    {"id": "deepseek-api", "display_name": "DeepSeek · API", "target_app": "DeepSeek",
     "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat", "api_key_env": "DEEPSEEK_API_KEY"},
    {"id": "qwen-api", "display_name": "通义千问 · API", "target_app": "Qwen",
     "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-plus",
     "api_key_env": "DASHSCOPE_API_KEY"},
    {"id": "kimi-api", "display_name": "Kimi · API", "target_app": "Kimi",
     "base_url": "https://api.moonshot.cn/v1", "model": "moonshot-v1-8k", "api_key_env": "MOONSHOT_API_KEY"},
    {"id": "ark-api", "display_name": "火山方舟 / 豆包 · API", "target_app": "Volc Ark",
     "base_url": "https://ark.cn-beijing.volces.com/api/v3", "model": "", "api_key_env": "ARK_API_KEY"},
)


class CliHostAdapter(AgentAdapter):
    """通用 CLI 宿主适配器：仅在本机检测到可执行文件时可用，真实启动子进程投递自审后的提示词。"""

    def __init__(self, base_dir, host_id: str, display_name: str, executable: str,
                 args: list[str] | None = None, target_app: str = "", timeout: float = 120.0):
        self.base = Path(base_dir)
        self.name = str(host_id)
        self.display_name = str(display_name)
        self.executable = str(executable)
        self.args = list(args or ["{prompt}"])
        self.target_app = target_app or self.display_name
        self.timeout = float(timeout or 120.0)

    def resolve_executable(self) -> str:
        exe = Path(self.executable).expanduser()
        if exe.is_file():
            return str(exe)
        found = shutil.which(self.executable)
        return str(found or "")

    def health(self) -> dict:
        resolved = self.resolve_executable()
        return {
            "ok": bool(resolved),
            "available": bool(resolved),
            "transport": "cli",
            "executable": resolved or self.executable,
            "reason": "已检测到可执行文件" if resolved else f"未在 PATH 检测到 {self.executable}",
        }

    def capabilities(self) -> list[str]:
        return ["submit_add", "submit_ask", "submit_stop", "self_review_prompt",
                "four_step_protocol", "capture_response"]

    def discover(self) -> dict:
        resolved = self.resolve_executable()
        return {
            "adapter": self.name,
            "target_app": self.target_app,
            "transport": "cli",
            "available": bool(resolved),
            "executable": resolved or "",
            "args_template": list(self.args),
        }

    def send(self, prompt: str, envelope: dict | None = None) -> dict:
        resolved = self.resolve_executable()
        if not resolved:
            return {"ok": False, "error": f"未检测到 {self.executable}，无法投递到 {self.display_name}"}
        argv = [resolved] + [str(a).replace("{prompt}", prompt) for a in self.args]
        kwargs = {
            "stdin": subprocess.DEVNULL, "capture_output": True, "text": True,
            "encoding": "utf-8", "errors": "replace", "timeout": self.timeout,
        }
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        try:
            proc = subprocess.run(argv, **kwargs)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": f"{self.display_name} 超时（{int(self.timeout)}s）"}
        except OSError as exc:
            return {"ok": False, "error": f"启动 {self.display_name} 失败：{str(exc)[:160]}"}
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        if proc.returncode != 0:
            return {"ok": False, "error": (err or out or f"退出码 {proc.returncode}")[:400]}
        return {"ok": True, "response": out[:4000], "exit_code": 0}


class OpenAICompatHostAdapter(AgentAdapter):
    """任意 OpenAI 兼容 Chat Completions 宿主适配器（ChatGPT/DeepSeek/Kimi/Qwen/Ollama 等）。"""

    def __init__(self, base_dir, host_id: str, display_name: str, base_url: str,
                 model: str, api_key: str = "", api_key_env: str = "", target_app: str = "",
                 timeout: float = 90.0):
        self.base = Path(base_dir)
        self.name = str(host_id)
        self.display_name = str(display_name or host_id)
        self.base_url = str(base_url or "").strip().rstrip("/")
        self.model = str(model or "").strip()
        self.api_key = str(api_key or "").strip()
        self.api_key_env = str(api_key_env or "").strip()
        self.target_app = target_app or self.display_name
        self.timeout = float(timeout or 90.0)

    def _key(self) -> str:
        return self.api_key or (os.environ.get(self.api_key_env, "").strip() if self.api_key_env else "")

    def _local_or_free(self) -> bool:
        low = self.base_url.lower()
        return any(h in low for h in ("localhost", "127.0.0.1", "pollinations.ai"))

    def health(self) -> dict:
        reasons = []
        if not self.base_url:
            reasons.append("未配置 base_url")
        if not self.model:
            reasons.append("未配置 model")
        if self.base_url and not (self._key() or self._local_or_free()):
            reasons.append("未配置 api_key / api_key_env")
        ok = not reasons
        return {
            "ok": ok, "available": ok, "transport": "openai-compatible",
            "base_url": self.base_url, "model": self.model,
            "reason": "已配置 OpenAI 兼容接口" if ok else "；".join(reasons),
        }

    def capabilities(self) -> list[str]:
        return ["submit_add", "submit_ask", "submit_stop", "self_review_prompt",
                "four_step_protocol", "capture_response", "openai_compatible"]

    def discover(self) -> dict:
        return {
            "adapter": self.name, "target_app": self.target_app, "transport": "openai-compatible",
            "available": self.available(), "base_url": self.base_url, "model": self.model,
        }

    def send(self, prompt: str, envelope: dict | None = None) -> dict:
        if not self.available():
            return {"ok": False, "error": self.health().get("reason", "未配置")}
        url = self.base_url + "/chat/completions"
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "你是接收宿主 Harness 自审后提示词的 AI 宿主，请先复述要求并自审，再执行并逐步自述。"},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        key = self._key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:240]
            except Exception:
                detail = ""
            return {"ok": False, "error": f"HTTP {exc.code} {detail}".strip()}
        except Exception as exc:
            return {"ok": False, "error": f"请求失败：{str(exc)[:200]}"}
        try:
            body = json.loads(raw)
            choice = (body.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            text = str(msg.get("content") or "").strip()
        except Exception:
            return {"ok": False, "error": "返回不是合法 JSON 响应"}
        if not text:
            return {"ok": False, "error": "宿主返回空内容"}
        return {"ok": True, "response": text[:4000]}


def load_host_configs(base_dir) -> list[dict]:
    """读取同目录 host_targets.json 的自定义宿主配置（自定义 CLI / OpenAI 兼容接口）。"""
    path = Path(base_dir) / "host_targets.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    hosts = raw.get("hosts") if isinstance(raw, dict) else raw
    if not isinstance(hosts, list):
        return []
    out = []
    for item in hosts:
        if not isinstance(item, dict):
            continue
        if item.get("disabled"):
            continue
        host_id = str(item.get("id") or "").strip()
        kind = str(item.get("type") or "").strip().lower()
        if not host_id or kind not in ("custom-cli", "cli", "openai", "openai-compatible"):
            continue
        out.append(item)
    return out


class HarnessHost:
    """宿主：持有 Store 与已注册 Adapter，向面板/监听器提供统一入口。"""

    def __init__(self, base_dir):
        self.base = Path(base_dir)
        self.store = HarnessStore(self.base)
        self._adapters: dict[str, AgentAdapter] = {}
        self.register_adapter(DoubaoFileAdapter(self.base))
        self._register_builtin_adapters()

    def _register_builtin_adapters(self) -> None:
        for cfg in BUILTIN_CLI_HOSTS:
            self.register_adapter(CliHostAdapter(
                self.base, cfg["id"], cfg["display_name"], cfg["executable"],
                cfg.get("args"), cfg.get("target_app", ""),
            ))
        for cfg in BUILTIN_API_HOSTS:
            self.register_adapter(OpenAICompatHostAdapter(
                self.base, cfg["id"], cfg["display_name"], cfg["base_url"], cfg["model"],
                api_key_env=cfg.get("api_key_env", ""), target_app=cfg.get("target_app", ""),
            ))
        for cfg in load_host_configs(self.base):
            kind = str(cfg.get("type") or "").lower()
            host_id = str(cfg.get("id") or "").strip()
            display = str(cfg.get("display_name") or cfg.get("name") or host_id)
            # host_targets.json 可覆盖同 id 的内置适配器（例如填 Ark 的 model、改 CLI 参数）
            try:
                if kind in ("custom-cli", "cli"):
                    self.register_adapter(CliHostAdapter(
                        self.base, host_id, display,
                        str(cfg.get("executable") or cfg.get("command") or ""),
                        cfg.get("args") or ["{prompt}"],
                        str(cfg.get("target_app") or display),
                        float(cfg.get("timeout") or 120.0),
                    ))
                else:
                    self.register_adapter(OpenAICompatHostAdapter(
                        self.base, host_id, display,
                        str(cfg.get("base_url") or ""), str(cfg.get("model") or ""),
                        str(cfg.get("api_key") or ""), str(cfg.get("api_key_env") or ""),
                        str(cfg.get("target_app") or display),
                        float(cfg.get("timeout") or 90.0),
                    ))
            except Exception:
                continue

    def register_adapter(self, adapter: AgentAdapter) -> None:
        if not getattr(adapter, "name", ""):
            raise ValueError("adapter.name 不能为空")
        self._adapters[adapter.name] = adapter

    def adapter(self, name: str = "doubao-file") -> AgentAdapter:
        return self._adapters[name]

    def adapters(self) -> list[AgentAdapter]:
        return list(self._adapters.values())

    def enqueue(self, raw, adapter: str = "doubao-file") -> dict:
        return self.store.record_enqueue(raw, adapter=adapter)

    def deliver(self, raw, adapter: str = "doubao-file", now: float | None = None) -> dict:
        return self.store.mark_delivered(raw, adapter=adapter, now=now)

    def echo(self, msg_id: str, raw: dict | None = None, now: float | None = None) -> dict:
        return self.store.mark_echoed(msg_id, raw=raw, now=now)

    def retract(self, msg_id: str, now: float | None = None) -> dict:
        return self.store.mark_retracted(msg_id, now=now)

    def dispatch_external(self, raw, adapter_name: str, skills: list[dict] | None = None,
                          hints: dict | None = None) -> dict:
        """把消息自审、应用技能复核后真实发送到非豆包宿主；同步阻塞，调用方放后台线程。"""
        env, pipeline = build_reviewed_envelope(raw, skills=skills, hints=hints, adapter=adapter_name)
        if env is None:
            return {"ok": False, "error": pipeline.get("error", "消息非法")}
        adapter = self._adapters.get(adapter_name)
        if adapter is None or adapter_name == "doubao-file":
            return {"ok": False, "error": f"未注册的外部宿主：{adapter_name}"}
        self.store.record_enqueue(env, adapter=adapter_name)
        health = adapter.health()
        if not health.get("ok"):
            err = str(health.get("reason") or "宿主不可用")
            self.store.mark_failed(env["msg_id"], err)
            return {"ok": False, "error": err, "envelope": env}
        res = adapter.send(env.get("final_prompt") or env["content"], env)
        if res.get("ok"):
            self.store.set_result(env["msg_id"], str(res.get("response") or ""), ok=True)
            self.store.mark_delivered(env, adapter=adapter_name)
            self.store.mark_done(env["msg_id"])
            return {"ok": True, "response": str(res.get("response") or ""), "envelope": env,
                    "adapter": adapter_name, "pipeline": pipeline}
        err = str(res.get("error") or "投递失败")
        self.store.set_result(env["msg_id"], "", error=err, ok=False)
        self.store.mark_failed(env["msg_id"], err)
        return {"ok": False, "error": err, "envelope": env, "adapter": adapter_name, "pipeline": pipeline}

    def snapshot(self, skills: list[dict] | None = None) -> dict:
        try:
            stats = self.store.stats()
        except Exception as exc:
            stats = {"total": 0, "queued": 0, "delivered": 0, "echoed": 0, "events": 0, "error": str(exc)[:120]}
        descs = [a.describe() for a in self.adapters()]
        return {
            "base": str(self.base),
            "adapters": descs,
            "available_adapters": sum(1 for d in descs if (d.get("health") or {}).get("ok")),
            "store": stats,
            "skills": {"count": len(skills) if skills is not None else 0},
        }


_HOSTS: dict[str, HarnessHost] = {}
_HOSTS_LOCK = threading.RLock()


def get_host(base_dir) -> HarnessHost:
    key = str(Path(base_dir).resolve()).lower()
    with _HOSTS_LOCK:
        host = _HOSTS.get(key)
        if host is None:
            host = HarnessHost(Path(base_dir))
            _HOSTS[key] = host
        return host


def reset_hosts() -> None:
    """测试用：清空宿主缓存。"""
    with _HOSTS_LOCK:
        _HOSTS.clear()


def build_skill_manifest(skills: list[dict]) -> dict:
    groups: dict[str, int] = {}
    items = []
    for sk in skills or []:
        if not isinstance(sk, dict):
            continue
        group = str(sk.get("group") or "")
        groups[group] = groups.get(group, 0) + 1
        items.append({
            "id": str(sk.get("id") or ""),
            "name": str(sk.get("name") or ""),
            "group": group,
            "group_label": str(sk.get("group_label") or ""),
            "path": str(sk.get("path") or ""),
        })
    return {
        "schema": 1,
        "count": len(items),
        "groups": groups,
        "skills": items,
    }


def write_skill_manifest(base_dir, skills: list[dict]) -> Path:
    """把技能宿主清单写入 side_skills/manifest.json（原子替换）。"""
    base = Path(base_dir)
    target_dir = base / "side_skills"
    target_dir.mkdir(parents=True, exist_ok=True)
    manifest = build_skill_manifest(skills)
    path = target_dir / "manifest.json"
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path
