# -*- coding: utf-8 -*-
"""Agent 实时旁路监听器：把桌面「实时 agent 旁路输入工具」发来的追加直接交给正在运行的任务，不走排队语义。

三种用法：
1. 运行中常驻监听（由旁路输入工具后台自动拉起）：
   python side_agent_poll.py --live 600 --context-file side_context.json
   - 每 0.15s 检查目标交接文件，收到消息立即取出、写回执、写 side_feed.json，并刷新 side_live/*.json 心跳；
   - 任务上下文变成 done/stopped/idle 或父进程退出时自动结束；不停止、不重启任务。
2. 单步监听（手动步骤边界）：
   python side_agent_poll.py --watch 90 --status running --step "当前步骤"
   - 一出现发给当前 Agent 的消息就消费并返回 NEW（仍是步骤边界，不是新的对话轮次）。
3. 读取实时插入记录（主对话自述用）：
   python side_agent_poll.py --drain
   - 打印上次读取后新插入的消息（JSON），并推进游标；只读不消费。

目标匹配：带 target_key 的消息只有目标 Agent 才消费；不匹配的原样保留。
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import sys
import time
from pathlib import Path

# 宿主工具链按 UTF-8 读取命令输出；冻结 exe 默认用系统代码页（GBK）会把中文 NEW 打成乱码。
try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
import harness_core as hc

BASE = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
QUEUE = BASE / "side_queue.json"
CONTEXT = BASE / "side_context.json"
REPLIES = BASE / "side_replies.json"
LIVE_DIR = BASE / "side_live"
FEED = BASE / "side_feed.json"
FEED_CURSOR = BASE / "side_feed_cursor.json"

TYPE_LABEL = {"add": "追加需求", "ask": "单独提问", "stop": "停止追加"}
TERMINAL_STATUS = {
    "done", "completed", "stopped", "idle", "error", "failed",
    "已完成", "已停止", "空闲", "出错",
}


def atomic_write(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.{time.time_ns()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    last = None
    for _ in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as exc:
            last = exc
            time.sleep(0.03)
    try:
        tmp.unlink(missing_ok=True)
    except OSError:
        pass
    raise last


def read_json(path: Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return default


def is_local_stop_entry(raw) -> bool:
    """旧版停止追加是本地控制项，绝不作为指令交给宿主任务。"""
    return isinstance(raw, dict) and str(raw.get("type") or raw.get("kind") or "").strip().lower() == "stop"


def read_queue() -> list:
    queue = read_json(QUEUE, [])
    if not isinstance(queue, list):
        return []
    return [item for item in queue if not is_local_stop_entry(item)]


def normalize(item):
    if isinstance(item, dict):
        return str(item.get("type") or "add"), str(item.get("content") or "").strip()
    return "add", str(item).strip()


def build_ctx_keys(ctx: dict, args) -> set[str]:
    aid = args.agent_id or ctx.get("agent_id") or ""
    thread = args.thread or ctx.get("thread") or ""
    name = args.agent or ctx.get("agent") or ""
    conv = args.conversation or ctx.get("conversation") or ""
    keys: set[str] = set()
    if str(aid).strip():
        keys.add("id:" + str(aid).strip())
    if str(thread).strip():
        keys.add("thread:" + str(thread).strip())
    if str(name).strip():
        keys.add("agent:" + str(name).strip())
    if str(conv).strip():
        keys.add("conv:" + str(conv).strip())
    return keys


def primary_key(ctx: dict) -> str:
    aid = str(ctx.get("agent_id") or "").strip()
    if aid:
        return "id:" + aid
    thread = str(ctx.get("thread") or "").strip()
    if thread:
        return "thread:" + thread
    name = str(ctx.get("agent") or ctx.get("conversation") or "").strip()
    return "name:" + (name or "anon")


def item_matches(item, keys: set[str], accept_untargeted: bool = True) -> bool:
    """有目标必须严格匹配；桌面旧协议无目标时只由主 Agent 监听消费。"""
    if not isinstance(item, dict):
        return accept_untargeted
    target_key = str(item.get("target_key") or "").strip()
    if target_key:
        return target_key in keys
    has_target = any(str(item.get(k) or "").strip() for k in ("agent_id", "thread", "agent", "conversation"))
    if not has_target:
        return accept_untargeted
    aid = str(item.get("agent_id") or "").strip()
    if aid:
        return ("id:" + aid) in keys
    thread = str(item.get("thread") or "").strip()
    if thread:
        return ("thread:" + thread) in keys
    conv = str(item.get("conversation") or "").strip()
    if conv:
        return ("conv:" + conv) in keys
    name = str(item.get("agent") or "").strip()
    return ("agent:" + name) in keys


def apply_identity(ctx: dict, args) -> dict:
    if not isinstance(ctx, dict):
        ctx = {}
    if args.agent_id:
        ctx["agent_id"] = args.agent_id
    if args.thread:
        ctx["thread"] = args.thread
    if args.agent:
        ctx["agent"] = args.agent
    if args.conversation:
        ctx["conversation"] = args.conversation
    return ctx


def resolve_ctx_path(args) -> Path:
    path = (BASE / args.context_file).resolve()
    try:
        path.relative_to(BASE.resolve())
    except ValueError:
        return CONTEXT
    return path


def parent_alive(pid: int | None) -> bool:
    if not pid:
        return True
    try:
        if os.name == "nt":
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return False
            try:
                code = ctypes.c_ulong(0)
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return False
                return code.value == 259  # STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError):
        return False


def feed_append(new_events: list[dict]) -> None:
    if not new_events:
        return
    with hc.file_lock(FEED):
        raw = read_json(FEED, {})
        events = raw.get("events", []) if isinstance(raw, dict) else []
        if not isinstance(events, list):
            events = []
        seq = 0
        for ev in events:
            try:
                seq = max(seq, int(ev.get("seq") or 0))
            except (TypeError, ValueError):
                pass
        now = time.time()
        for ev in new_events:
            seq += 1
            out = dict(ev)
            out["seq"] = seq
            out.setdefault("ts", now)
            events.append(out)
        atomic_write(FEED, json.dumps({"events": events[-150:]}, ensure_ascii=False, indent=2) + "\n")


def drain_feed() -> None:
    raw = read_json(FEED, {})
    events = raw.get("events", []) if isinstance(raw, dict) else []
    if not isinstance(events, list):
        events = []
    cur_raw = read_json(FEED_CURSOR, {})
    try:
        last_seq = int(cur_raw.get("last_seq") or 0) if isinstance(cur_raw, dict) else 0
    except (TypeError, ValueError):
        last_seq = 0
    fresh = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        try:
            seq = int(ev.get("seq") or 0)
        except (TypeError, ValueError):
            continue
        if seq > last_seq:
            fresh.append(ev)
            last_seq = max(last_seq, seq)
    echoed = _echo_feed_events(fresh) if fresh else []
    if fresh:
        atomic_write(FEED_CURSOR, json.dumps({"last_seq": last_seq, "ts": time.time()}, ensure_ascii=False))
    print(json.dumps({"events": fresh, "count": len(fresh), "echoed": echoed}, ensure_ascii=False), flush=True)


def _host():
    return hc.get_host(BASE)


def _mark_replies_echoed(msg_ids: set[str], now: float) -> bool:
    """把回执文件里对应消息标记 echoed，面板据此显示“已复述”。"""
    if not msg_ids:
        return False
    with hc.file_lock(REPLIES):
        replies = read_json(REPLIES, [])
        if not isinstance(replies, list):
            return False
        changed = False
        for reply in replies:
            if not isinstance(reply, dict):
                continue
            rid = str(reply.get("id") or "")
            rmid = str((reply.get("reply_to") or {}).get("msg_id") or "")
            mid = rid[4:] if rid.startswith("rep-") else rmid
            if mid in msg_ids or rmid in msg_ids:
                if not reply.get("echoed"):
                    reply["echoed"] = True
                    reply["echoed_at"] = now
                    reply["delivery_state"] = "echoed"
                    changed = True
        if changed:
            atomic_write(REPLIES, json.dumps(replies[-30:], ensure_ascii=False, indent=2))
        return changed


def _echo_feed_events(events: list[dict], now: float | None = None) -> list[dict]:
    now = time.time() if now is None else float(now)
    echoed, msg_ids = [], set()
    for ev in events or []:
        if not isinstance(ev, dict):
            continue
        mid = str(ev.get("message_id") or "").strip()
        if not mid:
            continue
        info = {
            "type": ev.get("type") or "add",
            "content": ev.get("content") or "",
            "target_key": ev.get("target_key") or "",
            "ts": ev.get("ts"),
        }
        if isinstance(ev.get("skill"), dict):
            info.update(ev["skill"])
        try:
            res = _host().echo(mid, info, now=now)
        except Exception as exc:
            res = {"ok": False, "transitioned": False, "error": str(exc)[:120]}
        msg_ids.add(mid)
        echoed.append({
            "message_id": mid,
            "transitioned": bool(res.get("transitioned")),
            "state": str(res.get("state") or ""),
        })
    if msg_ids:
        try:
            _mark_replies_echoed(msg_ids, now)
        except Exception:
            pass
    return echoed


def echo_message(msg_id: str) -> None:
    """主对话已复述指定消息后，显式标记 echoed（供主 Agent 单条回写）。"""
    msg_id = str(msg_id or "").strip()
    now = time.time()
    info = {"type": "add", "content": "（旁路回执）", "ts": now}
    replies = read_json(REPLIES, [])
    if isinstance(replies, list):
        for reply in replies:
            if not isinstance(reply, dict):
                continue
            rid = str(reply.get("id") or "")
            rmid = str((reply.get("reply_to") or {}).get("msg_id") or "")
            if msg_id and (rid == "rep-" + msg_id or rmid == msg_id):
                rt = reply.get("reply_to") if isinstance(reply.get("reply_to"), dict) else {}
                info = {
                    "type": rt.get("type") or "add",
                    "content": rt.get("content") or "",
                    "target_key": rt.get("target_key") or "",
                    "ts": reply.get("ts") or now,
                }
                if isinstance(reply.get("skill"), dict):
                    info.update(reply["skill"])
                break
    try:
        res = _host().echo(msg_id, info, now=now) if msg_id else {"ok": False, "error": "缺少 msg_id"}
    except Exception as exc:
        res = {"ok": False, "transitioned": False, "error": str(exc)[:120]}
    if msg_id:
        try:
            _mark_replies_echoed({msg_id}, now)
        except Exception:
            pass
    print(json.dumps({"message_id": msg_id, "echoed": res}, ensure_ascii=False), flush=True)


def host_echo_output(msg_id: str, text: str) -> None:
    """宿主已在对话中实际输出复述/自审/全过程后，把原文同步回软件时间线单独展示。"""
    msg_id = str(msg_id or "").strip()
    text = str(text or "").strip()
    now = time.time()
    if not msg_id or not text:
        print(json.dumps({"ok": False, "error": "缺少 msg_id 或复述/自审/过程文本"}, ensure_ascii=False), flush=True)
        return
    with hc.file_lock(REPLIES):
        replies = read_json(REPLIES, [])
        if not isinstance(replies, list):
            replies = []
        rt = {"msg_id": msg_id, "type": "add", "content": ""}
        for reply in replies:
            if not isinstance(reply, dict):
                continue
            rid = str(reply.get("id") or "")
            rmid = str((reply.get("reply_to") or {}).get("msg_id") or "")
            if rid == "rep-" + msg_id or rmid == msg_id:
                if isinstance(reply.get("reply_to"), dict):
                    rt = dict(reply["reply_to"])
                if not reply.get("echoed"):
                    reply["echoed"] = True
                    reply["echoed_at"] = now
                    reply["delivery_state"] = "echoed"
                break
        record = {
            "id": "echo-" + msg_id, "msg_id": msg_id, "type": "host_echo",
            "content": text, "ts": now, "source": "host_echo", "host_echo": True,
            "echoed": True, "reply_to": {"msg_id": msg_id, "type": rt.get("type", "add"),
                                          "content": rt.get("content", "")},
        }
        replies = [r for r in replies if not (isinstance(r, dict) and str(r.get("id") or "") == record["id"])]
        replies.append(record)
        atomic_write(REPLIES, json.dumps(replies[-30:], ensure_ascii=False, indent=2))
    try:
        info = {"type": rt.get("type") or "add", "content": rt.get("content") or "", "ts": now}
        _host().echo(msg_id, info, now=now)
    except Exception:
        pass
    print(json.dumps({"ok": True, "msg_id": msg_id, "host_echo": True, "chars": len(text)}, ensure_ascii=False), flush=True)


HARNESS_PROTOCOL = (
    hc.HOST_WORKFLOW_CONTRACT + "\n"
    "默认每次都必须执行，无需用户再次提醒："
    "①先用自己的话复述用户要求；②完整自审一遍（目标/范围/约束/风险/预判失败点）；"
    "③执行中逐步自述操作并自审整个过程；④完成后最后自述整个过程（做了什么、验证结果、遗留）。"
    "以上内容必须直接显示在宿主对话的可见回复里，不能只写回执；"
    "宿主实际输出后，用 `side_agent_poll.py --host-echo <msg_id> \"<复述、自审、全过程原文>\"` 同步给侧窗展示。"
    "收到后先在豆包主对话实时自述，然后继续执行；全程不打断、不暂停、不停止、不重启当前任务。"
)

MERGE_LIVE_NOTE = (
    "【运行中并入约束】本条是当前任务的实时追加，只能在当前任务的步骤边界无缝并入并继续执行；"
    "禁止暂停、中断、中止、结束或重新开始当前任务，禁止新建或重跑任务。"
)


def image_manifest(images) -> str:
    """旁路直插时把附带图片清单传给宿主任务（本地缓存原图路径）。"""
    if not isinstance(images, list) or not images:
        return ""
    lines = [f"【附带图片】共 {len(images)} 张（已随本条旁路消息一并传入，请按顺序查看；需要时可用本地缓存路径读取原图）："]
    for idx, im in enumerate(images, 1):
        if isinstance(im, dict):
            fp = str(im.get("path") or "").strip()
            name = str(im.get("name") or (Path(fp).name if fp else "image"))
            dims = ""
            if im.get("width") and im.get("height"):
                dims = f"{im.get('width')}×{im.get('height')}"
        else:
            fp = str(im or "").strip()
            name = Path(fp).name if fp else "image"
            dims = ""
        meta = "，".join(x for x in (dims, fp) if x)
        lines.append(f"{idx}. {name}" + (f"（{meta}）" if meta else ""))
    return "\n".join(lines)


def make_reply_and_event(raw, idx: int, now: float, ctx: dict):
    kind, content = normalize(raw)
    if kind == "stop":
        content = "停止"
    label = TYPE_LABEL.get(kind, "旁路消息")
    images = []
    if kind != "stop" and isinstance(raw, dict) and isinstance(raw.get("images"), list):
        images = [im for im in raw.get("images") if isinstance(im, dict) and str(im.get("path") or "").strip()]
    manifest = image_manifest(images)
    msg_id = str((raw.get("msg_id") if isinstance(raw, dict) else "") or f"{int(now * 1000)}-{idx}")
    target_key = str((raw.get("target_key") if isinstance(raw, dict) else "") or "")
    reply_to = {
        "msg_id": msg_id,
        "type": kind,
        "content": content,
        "target_key": target_key,
    }
    if isinstance(raw, dict):
        for k in ("agent_id", "thread", "agent", "conversation", "source", "ts"):
            if raw.get(k) not in (None, ""):
                reply_to[k] = raw.get(k)
    skill = {}
    if isinstance(raw, dict):
        for k in ("skill_id", "skill_name", "skill_group", "skill_path",
                  "skill_mode", "skill_reason", "skill_confidence",
                  "skill_source", "skill_model", "skill_net_error"):
            if raw.get(k) not in (None, ""):
                skill[k] = str(raw.get(k))
        if raw.get("skill_fallback"):
            skill["skill_fallback"] = "1"
    if kind == "stop":
        skill = {}
    if skill:
        reply_to["skill"] = skill
    if images:
        reply_to["images"] = images
    if kind == "stop":
        reply_text = f"旧版本地控制项「{label}」已忽略；不会向豆包任务发送停止指令。"
    else:
        reply_text = (
            f"已收到你最新的{label}：{content}。已直接并入当前任务，不打断、不暂停、不停止、不重启；"
            "接下来默认先用自己的话复述新要求，再完整自审一遍，执行中逐步自审并自述每一步操作，"
            "最后再自述整个过程，然后继续执行。"
        )
        if images:
            reply_text += f" 附带图片 {len(images)} 张：" + "、".join(
                str(im.get('name') or Path(str(im.get('path') or '')).name or 'image') for im in images
            ) + "。"
        if skill.get("skill_name"):
            if skill.get("skill_mode") == "auto":
                src = skill.get("skill_source") or ""
                if src == "network":
                    src_note = f"（联网·{skill.get('skill_model') or '自审'}）"
                elif src == "local_fallback":
                    src_note = "（本地回退）"
                else:
                    src_note = ""
                reply_text += (
                    f" 自动自审技能{src_note}：{skill.get('skill_group', '')} / {skill.get('skill_name', '')}"
                    f"（依据：{skill.get('skill_reason', '')}；先读取 {skill.get('skill_path', '')} 的 SKILL.md 并按其执行）。"
                )
            else:
                reply_text += (
                    f" 附带技能：{skill.get('skill_group', '')} / {skill.get('skill_name', '')}"
                    f"（先读取 {skill.get('skill_path', '')} 的 SKILL.md 并按其执行）。"
                )
    reply = {
        "id": "rep-" + msg_id,
        "content": reply_text,
        "ts": now,
        "target_key": target_key,
        "reply_to": reply_to,
        "harness_required": kind in ("add", "ask"),
    }
    body = content + (("\n\n" + manifest) if (manifest and kind in ("add", "ask")) else "")
    feed_event = {
        "id": "rep-" + msg_id,
        "message_id": msg_id,
        "type": kind,
        "type_label": label,
        "content": (
            hc.HOST_WORKFLOW_CONTRACT + "\n\n" + MERGE_LIVE_NOTE + "\n\n【用户原始要求】\n" + body
            if kind in ("add", "ask") else content
        ),
        "raw_content": content,
        "images": images,
        "image_manifest": manifest,
        "no_interrupt": True,
        "target_key": target_key,
        "request_type": str((raw.get("request_type") if isinstance(raw, dict) else "") or ""),
        "intent_summary": str((raw.get("intent_summary") if isinstance(raw, dict) else "") or ""),
        "reviewed_prompt": str((raw.get("final_prompt") if isinstance(raw, dict) else "") or "") or (
            HARNESS_PROTOCOL + "\n\n" + MERGE_LIVE_NOTE + "\n\n用户原始要求：" + body if kind in ("add", "ask") else ""
        ),
        "agent": str(ctx.get("agent") or ""),
        "agent_id": str(ctx.get("agent_id") or ""),
        "thread": str(ctx.get("thread") or ""),
        "conversation": str(ctx.get("conversation") or ""),
        "harness_required": kind in ("add", "ask"),
        "harness_protocol": HARNESS_PROTOCOL if kind in ("add", "ask") else "",
        "skill_required": bool(skill.get("skill_path")) and kind in ("add", "ask"),
        "skill_instruction": (
            "先完整阅读 skill_path 指向的 SKILL.md，并按该技能执行本条追加需求/提问"
            if skill.get("skill_path") and kind in ("add", "ask") else ""
        ),
        "skill": skill,
        "skill_mode": skill.get("skill_mode", ""),
        "skill_id": skill.get("skill_id", ""),
        "skill_name": skill.get("skill_name", ""),
        "skill_group": skill.get("skill_group", ""),
        "skill_path": skill.get("skill_path", ""),
        "skill_reason": skill.get("skill_reason", ""),
        "skill_confidence": skill.get("skill_confidence", ""),
        "skill_fallback": skill.get("skill_fallback", ""),
        "skill_source": skill.get("skill_source", ""),
        "skill_model": skill.get("skill_model", ""),
        "skill_net_error": skill.get("skill_net_error", ""),
        "ts": now,
    }
    if skill:
        reply["skill"] = skill
    consumed = {"type": kind, "content": content, "target_key": target_key, "msg_id": msg_id}
    host_text = ""
    if isinstance(raw, dict):
        host_text = str(raw.get("host_content") or "").strip()
    if not host_text:
        host_text = str(feed_event.get("content") or content)
    if skill.get("skill_path") and kind in ("add", "ask"):
        host_text += (
            f"\n【本次适配技能】{skill.get('skill_group', '')} / {skill.get('skill_name', '')}"
            f"；先读取 {skill.get('skill_path', '')} 的 SKILL.md 并按其执行。"
        )
    consumed["host_text"] = host_text
    if images:
        consumed["images"] = images
    return reply, feed_event, consumed


def write_replies(replies: list) -> None:
    with hc.file_lock(REPLIES):
        atomic_write(REPLIES, json.dumps(replies[-30:], ensure_ascii=False, indent=2))


def commit_matches(matches: list, now: float, ctx: dict) -> list:
    """原子提交已消费消息：写回队列前重读，只移除本批仍存在的条目，保留并发新追加。

    返回真正提交（仍在队列中）的消息列表；已被撤回/清空的不再生成回执。
    """
    current = read_queue()
    remaining = list(current)
    taken = []
    for raw in matches:
        for i, item in enumerate(remaining):
            if item == raw:
                taken.append(remaining.pop(i))
                break
    if not taken:
        return []
    atomic_write(QUEUE, json.dumps(remaining, ensure_ascii=False, indent=2))
    new_replies = []
    consumed, feed_events = [], []
    for i, raw in enumerate(taken):
        env, err = hc.normalize_message(raw, default_id=f"{int(now * 1000)}-{i}")
        if err:
            try:
                _host().store.append_event("message.invalid", "", {"error": err, "raw": str(raw)[:160]})
            except Exception:
                pass
            continue
        raw_for_reply = dict(raw) if isinstance(raw, dict) else {"type": env["type"], "content": env["content"]}
        raw_for_reply["msg_id"] = env["msg_id"]
        raw_for_reply["type"] = env["type"]
        raw_for_reply["content"] = env["content"]
        try:
            delivery = _host().deliver(raw_for_reply, now=now)
        except Exception:
            delivery = {"ok": False, "transitioned": False}
        if delivery.get("duplicate"):
            continue
        reply, feed_event, item = make_reply_and_event(raw_for_reply, i, now, ctx)
        new_replies.append(reply)
        feed_events.append(feed_event)
        consumed.append(item)
    if new_replies:
        with hc.file_lock(REPLIES):
            replies = read_json(REPLIES, [])
            if not isinstance(replies, list):
                replies = []
            known = {str(r.get("id") or "") for r in replies if isinstance(r, dict)}
            for nr in new_replies:
                nid = str(nr.get("id") or "")
                if not nid or nid not in known:
                    replies.append(nr)
                    known.add(nid)
            atomic_write(REPLIES, json.dumps(replies[-30:], ensure_ascii=False, indent=2))
    if feed_events:
        feed_append(feed_events)
    return consumed


def apply_progress(ctx: dict, args) -> None:
    if args.step is not None or args.current is not None or args.total is not None or args.percent is not None:
        prog = ctx.get("progress")
        if not isinstance(prog, dict):
            prog = {}
        if args.current is not None:
            prog["current"] = args.current
        if args.total is not None:
            prog["total"] = args.total
        if args.percent is not None:
            prog["percent"] = args.percent
        if args.step is not None:
            prog["step"] = args.step
        ctx["progress"] = prog


def touch_ctx_preserving_progress(ctx_path: Path, fallback: dict, now: float, mark_running: bool = False) -> dict:
    """只刷新心跳（必要时标记运行中），保留任务刚写入的最新进度/步骤，绝不回写旧进度。"""
    latest = read_json(ctx_path, None)
    base = latest if isinstance(latest, dict) else (fallback if isinstance(fallback, dict) else {})
    base = dict(base)
    cur_status = str(base.get("status") or "").strip()
    if cur_status.lower() in TERMINAL_STATUS or cur_status in TERMINAL_STATUS:
        # 任务已收尾：绝不再写 running，也不回写旧进度
        return base
    base["heartbeat"] = now
    if mark_running:
        base["status"] = "running"
    ctx_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(ctx_path, json.dumps(base, ensure_ascii=False))
    return base


def run_one_shot(ctx_path: Path, ctx: dict, keys: set[str], args, accept_untargeted: bool) -> None:
    deadline = time.time() + (args.watch if args.watch and args.watch > 0 else 0.0)
    matches: list = []
    remaining: list = []
    while True:
        queue = read_queue()
        matches, remaining = [], []
        for raw in queue:
            if item_matches(raw, keys, accept_untargeted=accept_untargeted):
                matches.append(raw)
            else:
                remaining.append(raw)
        if matches or not (args.watch and args.watch > 0) or time.time() >= deadline:
            break
        time.sleep(0.18)

    now = time.time()
    ctx["heartbeat"] = now
    if matches:
        ctx["status"] = "running"
    elif args.status:
        ctx["status"] = args.status
    apply_progress(ctx, args)
    ctx_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(ctx_path, json.dumps(ctx, ensure_ascii=False))

    if matches:
        consumed = commit_matches(matches, now, ctx)
        if consumed:
            print("NEW " + json.dumps(consumed, ensure_ascii=False), flush=True)
        else:
            print("NO_NEW", flush=True)
    else:
        print("NO_NEW", flush=True)


def run_live(ctx_path: Path, ctx: dict, keys: set[str], args, accept_untargeted: bool) -> None:
    LIVE_DIR.mkdir(parents=True, exist_ok=True)
    hb_name = "live_" + hashlib.sha1(str(ctx_path).encode("utf-8")).hexdigest()[:10] + ".json"
    hb_path = LIVE_DIR / hb_name
    started = time.time()
    deadline = started + args.live
    last_hb = 0.0
    last_ctx = 0.0
    try:
        while time.time() < deadline:
            if not parent_alive(args.parent_pid):
                break
            now = time.time()
            fresh = read_json(ctx_path, None)
            if isinstance(fresh, dict):
                ctx = fresh
            else:
                ctx = dict(ctx) if isinstance(ctx, dict) else {}
            apply_identity(ctx, args)
            status = str(ctx.get("status") or "").strip()
            if status.lower() in TERMINAL_STATUS or status in TERMINAL_STATUS:
                break
            queue = read_queue()
            matches, remaining = [], []
            for raw in queue:
                if item_matches(raw, keys, accept_untargeted=accept_untargeted):
                    matches.append(raw)
                else:
                    remaining.append(raw)
            if matches:
                latest = read_json(ctx_path, None)
                latest_status = str(latest.get("status") or "").strip() if isinstance(latest, dict) else ""
                if latest_status.lower() in TERMINAL_STATUS or latest_status in TERMINAL_STATUS:
                    break
                now = time.time()
                ctx = touch_ctx_preserving_progress(ctx_path, ctx, now, mark_running=True)
                consumed = commit_matches(matches, now, ctx)
                last_ctx = now
                if consumed:
                    print("NEW " + json.dumps(consumed, ensure_ascii=False), flush=True)
            elif now - last_ctx >= 1.0:
                ctx = touch_ctx_preserving_progress(ctx_path, ctx, now, mark_running=False)
                last_ctx = now
            if now - last_hb >= 0.25:
                try:
                    ctx_rel = str(ctx_path.resolve().relative_to(BASE.resolve())).replace("\\", "/")
                except ValueError:
                    ctx_rel = args.context_file
                info = {
                    "pid": os.getpid(),
                    "parent_pid": args.parent_pid,
                    "listener_id": hb_name[:-5],
                    "key": primary_key(ctx),
                    "agent": str(ctx.get("agent") or ""),
                    "agent_id": str(ctx.get("agent_id") or ""),
                    "thread": str(ctx.get("thread") or ""),
                    "conversation": str(ctx.get("conversation") or ""),
                    "ctx_file": ctx_rel,
                    "started": started,
                    "heartbeat": now,
                }
                try:
                    atomic_write(hb_path, json.dumps(info, ensure_ascii=False, indent=2) + "\n")
                except OSError:
                    pass
                last_hb = now
            time.sleep(0.15)
    finally:
        try:
            hb_path.unlink(missing_ok=True)
        except OSError:
            pass
        print("LIVE_END", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", default=None)
    ap.add_argument("--step", default=None)
    ap.add_argument("--current", type=float, default=None)
    ap.add_argument("--total", type=float, default=None)
    ap.add_argument("--percent", type=float, default=None)
    ap.add_argument("--agent-id", default=None)
    ap.add_argument("--thread", default=None)
    ap.add_argument("--agent", default=None)
    ap.add_argument("--conversation", default=None)
    ap.add_argument("--context-file", default="side_context.json",
                    help="该 Agent 自己的上下文文件；多 Agent 可写 agent_contexts/<id>.json")
    ap.add_argument("--watch", type=float, default=0.0,
                    help="单步监听：无消息时最多等待多少秒；一出现立即消费并返回")
    ap.add_argument("--live", type=float, default=0.0,
                    help="运行中常驻监听秒数：持续消费并写 side_feed.json 与 side_live 心跳；不退出当前任务")
    ap.add_argument("--parent-pid", type=int, default=None, help="父进程退出时自动结束监听")
    ap.add_argument("--no-untargeted", action="store_true", help="只接收带目标的消息（子 Agent 用）")
    ap.add_argument("--drain", action="store_true", help="读取并打印上次读取后新插入的消息（JSON），并把对应消息标记为已复述 echoed")
    ap.add_argument("--echo", default=None, metavar="MSG_ID", help="主对话已复述某条旁路消息后，标记该 msg_id 为 echoed")
    ap.add_argument("--host-echo", nargs=2, default=None, metavar=("MSG_ID", "TEXT"),
                    help="宿主在对话中实际输出复述/自审/全过程后，把原文同步回软件时间线展示")
    args = ap.parse_args()

    if args.host_echo:
        host_echo_output(args.host_echo[0], args.host_echo[1])
        return
    if args.echo:
        echo_message(args.echo)
        return
    if args.drain:
        drain_feed()
        return

    ctx_path = resolve_ctx_path(args)
    ctx = read_json(ctx_path, {})
    if not isinstance(ctx, dict):
        ctx = {}
    apply_identity(ctx, args)
    keys = build_ctx_keys(ctx, args)
    accept_untargeted = not args.no_untargeted

    if args.live and args.live > 0:
        run_live(ctx_path, ctx, keys, args, accept_untargeted)
    else:
        run_one_shot(ctx_path, ctx, keys, args, accept_untargeted)


if __name__ == "__main__":
    main()
