# -*- coding: utf-8 -*-
"""Agent Harness 豆包专属旁路工作台（多页面桌面应用，深色主题，不贴靠、不置顶）

作用：左侧导航 + 多页面（工作台 / 技能库 / 运行日志 / 设置），只服务豆包电脑版：
- 任务运行中：不触碰豆包窗口/输入框，只把追加入口写入 side_queue.json 后台队列（条目自带四步协议
  与不打断约束），由运行中任务在自身步骤边界调用 side_agent_poll --watch 阻塞读取并入当前任务，
  不打断、不暂停、不重启、不另起任务；
- 无任务空闲时：才切到豆包界面，在目标会话新建任务。
支持文字与图片（拖入或粘贴）；追加内容默认携带四步协议（复述要求 → 自审 → 逐步自述 → 全过程自述）。

协同文件（均在脚本同目录）：
- side_queue.json   旁路消息数组。基础字段 {"type": ..., "content": ...}，可附带 target_key / agent_id / thread /
    agent / conversation 定向字段，以及 skill_mode / skill_id / skill_name / skill_group / skill_path /
    skill_reason / skill_confidence 等技能字段。
    type: add=追加需求并入当前任务 / ask=单独提问 / stop=停止追加（仅本地取消尚未并入的追加，不停止豆包任务，content 固定 "停止"）
- side_context.json 运行上下文（由正在执行任务的 Agent 每个步骤刷新）：
    {"agent": "MainAgent", "agent_id": "m_xxx", "thread": "会话/线程ID",
     "conversation": "豆包对话标题", "task": "当前任务",
     "status": "running|paused|done|stopped|error|idle",
     "progress": {"current": 2, "total": 5, "percent": 40, "step": "当前步骤说明"},
     "heartbeat": 1700000000}
    progress 也可简写为 "2/5"、"40%" 或直接数字百分比；current_step 可作为步骤说明的别名。
    多 Agent 自动切换：可选 "active_agent_id": "m_xxx" 指向当前 Agent，并在 "agents": [...] 列出各 Agent；
    或在同目录 agent_contexts/*.json 每个文件写一个 Agent 上下文。面板每轮聚合全部上下文，
    按 active_agent_id → active:true → 最新活跃心跳 自动切换当前 Agent。
    会话 workspace 文件活跃时还会自动派生运行上下文（不改 Agent 自己的 side_context）。
- side_replies.json 可选旁路回执数组，每项 {"content": "..."}，侧边窗显示“Agent 回复 · 待主对话复述”
- side_skills/      内置技能库（257 个）：potato（Potato / pstack 60）、matt（Matt Pocock 39）、addy（Addy Osmani 26）、
    superpowers（Superpowers 15）、ponytail（Ponytail 7）、data（数据分析 21：K-Dense 科学数据分析 + nimrodfisher 数据指标分析）、
    video（视频制作 27：kajisho5 ffmpeg-skill + iamaanahmad 视频制作全流程）、uiux（UI 设计 62：豆包官方 UI + UI/UX Pro Max + 设计系统 + 动效/字体/间距/液态玻璃/VURKIS 自审）；
    默认自动识别模式会自审需求并匹配技能，也可手动指定或设为不使用。

窗口能力：桌面工作台（默认 1180×780 居中、不贴靠、不置顶、随其他窗口正常遮挡）；工作台显示 对话 / Agent / 线程 / 任务
绑定信息、时间线、输入区与右侧控制栏；运行中提交只写后台队列并显示“后台旁路已投递”，由宿主侧 side_agent_poll
消费后回写回执（side_replies.json / side_feed.json）并归档到时间线，最新追加与回复排在最下面；
技能库、运行日志、设置分页面可查；单实例；配置记忆；右键复制/回填；可打包为独立 exe。
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import queue as queue_mod
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
from collections import Counter
from ctypes import wintypes
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
import harness_core as hc
import skill_router as skill_router_mod


APP_TITLE = "实时 agent 旁路输入工具"
QUEUE_NAME = "side_queue.json"
CONTEXT_NAME = "side_context.json"
REPLIES_NAME = "side_replies.json"
AGENT_DIR_NAME = "agent_contexts"   # 可选：同目录 agent_contexts/*.json 每文件一个 Agent 上下文
AGENT_POLL_NAME = "side_agent_poll.py"
AGENT_POLL_EXE_NAME = "side_agent_poll.exe"
APP_ICON_NAME = "app_icon.ico"
LIVE_TIMEOUT = 600
LIVE_LOG_NAME = "side_live_listener.log"
LIVE_CHECK_SEC = 1.0
MUTEX_PREFIX = "Local\\Doubao_SidePanel_"
CONFIG_VERSION = 5            # v5：正式桌面工作台（左侧导航 + 多页面），旧窄侧窗尺寸配置作废
DOUBAO_EXE_PREFIX = "doubao"   # 电脑版豆包客户端进程名 Doubao.exe
CONTEXT_TTL = 300              # 运行上下文心跳超过 5 分钟视为过期
CONTEXT_CACHE_SEC = 1.2        # 界面轮询的上下文扫描缓存；队列/回执仍 500ms 实时轮询
BRIDGE_RETRY_SEC = 8.0         # 直达豆包失败后的自动重试间隔（草稿/对话不一致不自动重试）
BRIDGE_COOLDOWN_SEC = 3.0      # 直达消息被消费后的宽限期，避免新轮次启动瞬间误注入第二条
BRIDGE_TIMEOUT_SEC = 60
PAGE_HEADER_H = 90             # 页头高度：容纳 15pt 标题 + 9pt 副标题，避免底部字形被裁切
PAGE_HEADER_PAD_Y = 4
PAGE_BODY_Y = 110              # 12px 顶边距 + 90px 页头 + 8px 间距


def base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resource_path(name: str) -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / name
    return base_dir() / name


def config_file() -> Path:
    root = os.environ.get("LOCALAPPDATA")
    base = Path(root) / "SidePanel" if root else Path.home() / ".config" / "side_panel"
    return base / "config.json"


QUEUE_FILE = base_dir() / QUEUE_NAME
CONTEXT_FILE = base_dir() / CONTEXT_NAME
REPLIES_FILE = base_dir() / REPLIES_NAME
CONFIG_FILE = config_file()
HISTORY_FILE = config_file().with_name("history.json")  # 已读取/已清除归档，重启后仍可查

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
MAX_PENDING_IMAGES = 6
MAX_IMAGE_FILE_BYTES = 25 * 1024 * 1024


def attachment_dir() -> Path:
    """图片缓存目录（随消息发给豆包时使用；可被环境变量覆盖以便隔离测试）。"""
    override = os.environ.get("SIDE_PANEL_ATTACH_DIR")
    base = Path(override) if override else (config_file().parent / "attachments")
    base.mkdir(parents=True, exist_ok=True)
    return base


def _safe_image_stem(name: str) -> str:
    stem = Path(str(name or "image")).stem
    stem = re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fff]+", "_", stem).strip("_")
    return (stem[:24] or "image")


def save_image_attachment(source_path=None, pil_image=None, display_name: str = "") -> dict:
    """把拖入/选择的图片或剪贴板位图规范化为 PNG 缓存，返回 {id,name,path,width,height}。"""
    try:
        from PIL import Image
    except Exception as exc:
        raise ValueError("当前环境缺少图片处理组件 Pillow") from exc
    src_path = Path(source_path).resolve() if source_path else None
    orig_name = str(display_name or (src_path.name if src_path else ("粘贴图片_" + time.strftime("%H%M%S") + ".png")))
    if src_path is not None:
        if not src_path.is_file():
            raise ValueError("图片文件不存在")
        if src_path.suffix.lower() not in IMAGE_EXTS:
            raise ValueError("不是支持的图片格式")
        if src_path.stat().st_size > MAX_IMAGE_FILE_BYTES:
            raise ValueError("单张图片不能超过 25 MB")
    img = None
    close_img = False
    try:
        if pil_image is not None:
            img = pil_image.copy()
        else:
            img = Image.open(src_path)
            close_img = True
            img.load()
        w, h = img.size
        if w <= 0 or h <= 0:
            raise ValueError("图片尺寸无效")
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA" if ("A" in img.getbands() or img.mode == "P") else "RGB")
        token = f"{time.time_ns()}_{hashlib.md5(os.urandom(8)).hexdigest()[:6]}"
        out = attachment_dir() / f"{token}_{_safe_image_stem(orig_name)}.png"
        img.save(out, format="PNG")
        return {
            "id": token,
            "name": orig_name,
            "path": str(out),
            "width": int(w),
            "height": int(h),
        }
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"无法读取图片：{exc}") from exc
    finally:
        try:
            if img is not None and close_img:
                img.close()
        except Exception:
            pass


TYPE_LABEL = {"add": "追加需求", "ask": "单独提问", "stop": "停止追加", "reply": "Agent 回复"}
TIMELINE_FILTERS = (
    ("all", "全部"),
    ("pending", "待并入"),
    ("merged", "已并入"),
    ("host", "宿主输出"),
)

# ---- 暖霞极光玻璃主题（VURKIS 概念版同源）：暖米褐→驼→蜜橙极光 + 暖灰霜玻璃 ----
BG = "#05090F"            # 深空墨蓝底（VURKIS 深色极光）
CARD = "#0C1622"          # 深蓝黑玻璃卡片
SURFACE = "#0F1D2C"       # 输入框/内嵌控件
BORDER = "#24425A"        # 冷青发丝描边
BORDER_STRONG = "#345D78" # 输入框/控件描边
TEXT = "#D9E7F2"          # 主文字（冷瓷白）
TEXT_BRIGHT = "#F2FAFF"   # 标题
TEXT_MUTED = "#9FB6C9"    # 次要文字
TEXT_DIM = "#70899E"      # 占位/弱文字
ACCENT = "#8FE8FF"        # 冰青强调（克制）
ACCENT_TEXT = "#A9EEFF"   # 深底上的冰青文字
ACCENT_BG = "#103246"     # 冰青淡玻璃胶囊底
ACCENT_BORDER = "#3B7F9E" # 冰青胶囊描边
ACCENT_HOVER = "#16425A"
STOP_TEXT = "#FF8E98"     # 停止语义红
OK_TEXT = "#7FE3BD"       # 已完成/在线
AMBER = "#FFD18A"         # 等待/未刷新
BAR_IDLE = "#1E3649"      # 暗轨道
SELECT_BG = "#173C52"
PLACEHOLDER_FG = "#6E899F"
TOP_BG = "#08111B"        # 侧栏回退底色
TOP_HOVER = "#12283A"
TOP_ACTIVE = "#F3F5F9"    # 瓷白选中胶囊
FOOT_BG = "#08111A"       # 底部状态条
BTN_HOVER = "#122B3E"
FOCUS_BORDER = "#8FE8FF"
AURORA_VIOLET = "#A6A4FF"
PRIMARY_FILL = "#113C52"  # 冰青深色主按钮
PRIMARY_HOVER = "#18526E"
PRIMARY_BORDER = "#4FA6C4"

TYPE_COLOR = {"add": ACCENT_TEXT, "ask": TEXT, "stop": STOP_TEXT}

# 任务状态 → (显示文字, 文字色, 进度条色)；英文键不区分大小写
STATUS_META = {
    "running": ("进行中", ACCENT_TEXT, ACCENT),
    "in_progress": ("进行中", ACCENT_TEXT, ACCENT),
    "working": ("进行中", ACCENT_TEXT, ACCENT),
    "进行中": ("进行中", ACCENT_TEXT, ACCENT),
    "执行中": ("进行中", ACCENT_TEXT, ACCENT),
    "paused": ("已暂停", AMBER, AMBER),
    "已暂停": ("已暂停", AMBER, AMBER),
    "waiting": ("等待中", AMBER, AMBER),
    "等待中": ("等待中", AMBER, AMBER),
    "done": ("已完成", OK_TEXT, OK_TEXT),
    "completed": ("已完成", OK_TEXT, OK_TEXT),
    "已完成": ("已完成", OK_TEXT, OK_TEXT),
    "stopped": ("已停止", STOP_TEXT, STOP_TEXT),
    "已停止": ("已停止", STOP_TEXT, STOP_TEXT),
    "error": ("出错", STOP_TEXT, STOP_TEXT),
    "failed": ("出错", STOP_TEXT, STOP_TEXT),
    "出错": ("出错", STOP_TEXT, STOP_TEXT),
    "idle": ("空闲", TEXT_MUTED, BAR_IDLE),
    "空闲": ("空闲", TEXT_MUTED, BAR_IDLE),
}
ACTIVE_STATUS_LABELS = {"进行中", "已暂停", "等待中"}

SESSION_ACTIVE_WINDOW = 3600.0    # 初次自动识别的回看窗口：workspace 文件最近活跃过就认为该对话仍在运行
AUTO_STICKY_GRACE = 600.0         # 自动识别已启动后台监听后：监听心跳新鲜则任务视为持续运行，不因长任务无文件更新而误停
AUTO_SESSION_PREFIX = "auto_session_"
ROLE_AGENT_NAMES = {
    "main": "MainAgent",
    "organizer": "OrganizerAgent",
    "subagent": "SubAgent",
    "sub-agent": "SubAgent",
}


def _to_float(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num:  # NaN
        return None
    return num


def _short(text, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _mix_hex(color: str, other: str, t: float) -> str:
    try:
        a = color.lstrip("#"); b = other.lstrip("#")
        if len(a) == 6 and len(b) == 6:
            ra, ga, ba = int(a[0:2], 16), int(a[2:4], 16), int(a[4:6], 16)
            rb, gb, bb = int(b[0:2], 16), int(b[2:4], 16), int(b[4:6], 16)
            return "#%02X%02X%02X" % (
                int(ra + (rb - ra) * t), int(ga + (gb - ga) * t), int(ba + (bb - ba) * t)
            )
    except Exception:
        pass
    return color


def _round_rect_points(x1: float, y1: float, x2: float, y2: float, r: float):
    r = max(0.0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    return [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]


# ---------------------------------------------------------------- 队列 / 上下文 / 配置读写
def read_text_raw(path: Path | None) -> str | None:
    try:
        return (path or QUEUE_FILE).read_text(encoding="utf-8")
    except OSError:
        return None


def read_queue_raw(path: Path | None = None) -> str | None:
    return read_text_raw(path or QUEUE_FILE)


def parse_queue(raw: str | None) -> list:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    return data if isinstance(data, list) else []


def load_queue(path: Path | None = None) -> list:
    return parse_queue(read_queue_raw(path))


def save_queue(items: list, path: Path | None = None) -> None:
    """UTF-8 写入，先写临时文件再原子替换，遇占用短暂重试。"""
    path = path or QUEUE_FILE
    payload = json.dumps(items, ensure_ascii=False, indent=2) + "\n"
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(payload, encoding="utf-8")
    last_err: OSError | None = None
    for _ in range(8):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as exc:
            last_err = exc
            time.sleep(0.05)
    try:
        tmp.unlink(missing_ok=True)
    except OSError:
        pass
    raise last_err


def save_replies(items: list) -> None:
    """原子写回 side_replies.json（清空列表时用）。"""
    payload = json.dumps(list(items)[-30:], ensure_ascii=False, indent=2)
    tmp = REPLIES_FILE.with_name(f"{REPLIES_FILE.name}.{os.getpid()}.tmp")
    tmp.write_text(payload, encoding="utf-8")
    last_err: OSError | None = None
    for _ in range(8):
        try:
            os.replace(tmp, REPLIES_FILE)
            return
        except PermissionError as exc:
            last_err = exc
            time.sleep(0.05)
    try:
        tmp.unlink(missing_ok=True)
    except OSError:
        pass
    raise last_err


def append_item(kind: str, content: str, path: Path | None = None, extra: dict | None = None) -> list:
    """重新读取磁盘队列 → 末尾追加 → 保存，返回写入后的完整队列。

    若现有文件不是合法 JSON 数组，先把原文备份为 side_queue.json.bak 再重建。
    extra 可附带 target_key / agent_id / thread / agent / conversation 等定向字段。
    """
    path = path or QUEUE_FILE
    raw = read_queue_raw(path)
    items = []
    if raw and raw.strip():
        try:
            data = json.loads(raw)
            items = data if isinstance(data, list) else []
        except ValueError:
            try:
                path.with_name(path.name + ".bak").write_text(raw, encoding="utf-8")
            except OSError:
                pass
    item = {"type": kind, "content": content}
    if isinstance(extra, dict):
        for k, v in extra.items():
            if k not in ("type", "content") and v not in (None, ""):
                item[k] = v
    items.append(item)
    save_queue(items, path)
    return items


def load_context(path: Path | None = None) -> dict | None:
    path = path or CONTEXT_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    hb = data.get("heartbeat")
    data["_age"] = max(0.0, time.time() - hb) if isinstance(hb, (int, float)) else None
    return data


def _normalize_ctx_entry(raw: dict, now: float) -> dict | None:
    if not isinstance(raw, dict):
        return None
    if not any(raw.get(k) not in (None, "") for k in ("agent", "agent_id", "heartbeat", "task", "thread")):
        return None
    entry = dict(raw)
    hb = entry.get("heartbeat")
    has_hb = isinstance(hb, (int, float)) and not isinstance(hb, bool)
    entry["_hb"] = float(hb) if has_hb else 0.0
    entry["_age"] = max(0.0, now - entry["_hb"]) if has_hb else None
    return entry


def _context_key(entry: dict) -> str:
    aid = str(entry.get("agent_id") or "").strip()
    if aid:
        return "id:" + aid
    name = str(entry.get("agent") or "").strip()
    return "name:" + (name or "anon")


def _context_freshness(entry: dict) -> float:
    """选活跃目标用真实 workspace 活跃时间，避免监听心跳把旧会话永久排到最前。"""
    pm = entry.get("_probe_mtime")
    if isinstance(pm, (int, float)) and not isinstance(pm, bool):
        return float(pm)
    hb = entry.get("_hb")
    if isinstance(hb, (int, float)) and not isinstance(hb, bool):
        return float(hb)
    return 0.0


def queue_item_matches_bound(item, bound: dict) -> bool:
    """判断队列条目是否属于当前绑定的运行中任务（用于本地停止追加时撤回尚未并入的消息）。"""
    if not isinstance(item, dict) or not isinstance(bound, dict) or not bound:
        return False
    target = _context_key(bound)
    item_target = str(item.get("target_key") or "").strip()
    if item_target and target and item_target == target:
        return True
    for key in ("agent_id", "thread", "conversation", "agent"):
        want = str(bound.get(key) or "").strip()
        got = str(item.get(key) or "").strip()
        if want and got and want == got:
            return True
    return False


def filter_queue_for_stop(items: list, bound: dict) -> list:
    """返回移除当前任务待并入条目后的队列；不影响其他 Agent 的条目。"""
    return [it for it in items if not queue_item_matches_bound(it, bound)]


def project_timeline_state(pending: list, replies: list, archive: list, active: bool,
                           pending_orders: list | None = None,
                           reply_orders: list | None = None) -> list:
    """只读投影时间线（纯函数）：归档/待并入/回复按统一序号排序，不读写文件。"""
    rows = []
    for idx, a in enumerate(archive or []):
        if not isinstance(a, dict) or "item" not in a:
            continue
        seq = a.get("_seq")
        if not isinstance(seq, int):
            seq = 10 ** 12 + idx
        rows.append((seq, 0, idx, a["item"], a.get("state", "read")))
    orders = list(pending_orders or [])
    for idx, it in enumerate(pending or []):
        seq = orders[idx] if idx < len(orders) else 10 ** 12 + 100000 + idx
        rows.append((seq, 1, idx, it, "pending" if active else "idlequeued"))
    reply_orders = list(reply_orders or [])
    for idx, it in enumerate(replies or []):
        seq = reply_orders[idx] if idx < len(reply_orders) else 10 ** 12 + 200000 + idx
        rows.append((seq, 2, idx, it, "reply"))
    rows.sort(key=lambda r: (r[0], r[1], r[2]))
    return [(r[3], r[4]) for r in rows]


def filter_timeline_entries(entries: list, mode: str = "all") -> list:
    """按界面筛选状态过滤时间线条目（纯函数，不改变原始数据）。"""
    if mode == "all":
        return list(entries or [])
    pending_states = {"pending", "idlequeued", "sending", "relayed", "relayfail", "hosting"}
    merged_states = {"read", "cleared"}
    out = []
    for item, state in entries or []:
        if mode == "pending" and state in pending_states:
            out.append((item, state))
        elif mode == "merged" and state in merged_states:
            out.append((item, state))
        elif mode == "host" and state == "reply":
            out.append((item, state))
    return out


def item_time_label(item) -> str:
    """返回消息的本地时刻 HH:MM；没有时间字段时返回空串（纯展示）。"""
    if not isinstance(item, dict):
        return ""
    ts = item.get("created_at") or item.get("ts") or item.get("time")
    try:
        return time.strftime("%H:%M", time.localtime(float(ts)))
    except (TypeError, ValueError, OSError):
        return ""


def _context_phase(entry: dict) -> str:
    """任务阶段：active（运行/暂停/等待）/ idle / terminal。"""
    raw = entry.get("status")
    key = str(raw).strip() if isinstance(raw, str) else ""
    if not key:
        return "active"
    meta = STATUS_META.get(key) or STATUS_META.get(key.lower())
    if meta:
        if meta[0] == "空闲":
            return "idle"
        return "active" if meta[0] in ACTIVE_STATUS_LABELS else "terminal"
    return "active"


def load_contexts(path: Path | None = None) -> tuple[list[dict], dict]:
    """聚合所有 Agent 上下文并返回 (entries, 指针)。

    来源：side_context.json 顶层、其 agents 数组、同目录 agent_contexts/*.json。
    同一 Agent 以心跳最新的一条为准。
    """
    path = path or CONTEXT_FILE
    now = time.time()
    raw_entries: list[dict] = []
    pointer: dict = {}
    data = None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if isinstance(data, dict):
        pointer = {"active_agent_id": data.get("active_agent_id"), "active_agent": data.get("active_agent")}
        base = {k: v for k, v in data.items() if k != "agents"}
        base["_ctx_path"] = CONTEXT_NAME
        raw_entries.append(base)
        if isinstance(data.get("agents"), list):
            for sub in data["agents"]:
                if isinstance(sub, dict):
                    merged = dict(sub)
                    for inherit in ("conversation", "thread"):
                        if not merged.get(inherit) and data.get(inherit):
                            merged[inherit] = data.get(inherit)
                    merged["_ctx_path"] = ""
                    raw_entries.append(merged)
    cdir = path.parent / AGENT_DIR_NAME
    if cdir.is_dir():
        for fp in sorted(cdir.glob("*.json")):
            try:
                obj = json.loads(fp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            rel = f"{AGENT_DIR_NAME}/{fp.name}"
            if isinstance(obj, dict):
                if isinstance(obj.get("agents"), list):
                    for sub in obj["agents"]:
                        if isinstance(sub, dict):
                            item = dict(sub)
                            item.setdefault("_source", fp.name)
                            item["_ctx_path"] = rel
                            raw_entries.append(item)
                else:
                    item = dict(obj)
                    item.setdefault("_source", fp.name)
                    item["_ctx_path"] = rel
                    raw_entries.append(item)
            elif isinstance(obj, list):
                for sub in obj:
                    if isinstance(sub, dict):
                        item = dict(sub)
                        item["_ctx_path"] = rel
                        raw_entries.append(item)
    entries: dict[str, dict] = {}
    for raw in raw_entries:
        entry = _normalize_ctx_entry(raw, now)
        if not entry:
            continue
        key = _context_key(entry)
        prev = entries.get(key)
        if prev is None or entry["_hb"] >= prev["_hb"]:
            entries[key] = entry
    # 实时扫描真实豆包会话 workspace：只读发现最近活跃的全部 Agent，不依赖手工上下文文件
    try:
        discovered = discover_session_agents(now, list(entries.values()))
    except Exception:
        discovered = []
    for raw in discovered:
        entry = _normalize_ctx_entry(raw, now)
        if not entry:
            continue
        key = _context_key(entry)
        prev = entries.get(key)
        if prev is None:
            entries[key] = entry
            continue
        for field in ("agent", "thread", "conversation", "task"):
            if not prev.get(field) and entry.get(field):
                prev[field] = entry[field]
    return list(entries.values()), pointer


def _read_assignment_meta(assign_path: Path) -> tuple[str, str]:
    """读取 assignment.md 头部 Agent ID / Role；文件不存在或旧格式时返回空串。"""
    try:
        with assign_path.open("r", encoding="utf-8", errors="replace") as fh:
            head = fh.read(4096)
    except OSError:
        return "", ""
    aid = ""
    role = ""
    m = re.search(r"^-\s*Agent ID:\s*(\S+)", head, re.M)
    if m:
        aid = m.group(1).strip()
    m = re.search(r"^-\s*Role:\s*(\S+)", head, re.M)
    if m:
        role = m.group(1).strip().lower()
    return aid, role


_CONV_TITLE_CACHE: dict = {"key": None, "at": 0.0, "map": {}}


def _read_level_varint(buf: bytes, pos: int) -> tuple[int, int]:
    val = 0
    shift = 0
    while pos < len(buf) and shift < 35:
        x = buf[pos]
        pos += 1
        val |= (x & 0x7F) << shift
        if not (x & 0x80):
            break
        shift += 7
    return val, pos


def _parse_conversation_title_records(raw: bytes) -> dict[str, str]:
    out: dict[str, str] = {}
    marker = b'schema"'
    pos = 0
    while True:
        i = raw.find(marker, pos)
        if i < 0:
            break
        j = raw.find(b"conversation-list-data-", i, i + 80)
        if j < 0:
            pos = i + len(marker)
            continue
        chunk = raw[j:j + 12000]
        nxt = chunk.find(b"conversation-list-data-", 10)
        if nxt > 0:
            chunk = chunk[:nxt]
        m = __import__("re").search(rb'(?:id|_id)"\x11(\d{17})"', chunk)
        if m:
            limit = m.start() + 3000 if m.start() < 3000 else len(chunk)
            for nm in __import__("re").finditer(rb"name\x00?c", chunk[:limit]):
                ln, p2 = _read_level_varint(chunk, nm.end())
                if 0 < ln < 2000 and p2 + ln <= len(chunk):
                    seg = chunk[p2:p2 + ln]
                    if len(seg) % 2:
                        seg = seg[:len(seg) // 2 * 2]
                    title = seg.decode("utf-16le", errors="ignore").strip("\x00").strip()
                    if title:
                        out[m.group(1).decode()] = title
                        break
        pos = j + 10
    return out


def read_doubao_conversation_titles(max_age: float = 6.0) -> dict[str, str]:
    """只读解析豆包聊天 IndexedDB LevelDB 中的 conversation-list 记录，返回 {thread_id: 真实对话标题}。"""
    root_local = os.environ.get("LOCALAPPDATA")
    if not root_local:
        return {}
    db_dir = (Path(root_local) / "Doubao" / "User Data" / "Default" / "IndexedDB"
              / "chrome_doubao-chat_0.indexeddb.leveldb")
    try:
        files = [f for f in db_dir.iterdir()
                 if f.is_file() and f.suffix in (".log", ".ldb") and f.stat().st_size <= 90_000_000]
        files.sort(key=lambda f: f.stat().st_mtime)
    except OSError:
        return {}
    key = tuple((f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in files)
    now = time.time()
    cache = _CONV_TITLE_CACHE
    if cache.get("key") == key and now - float(cache.get("at") or 0.0) <= max_age:
        return dict(cache.get("map") or {})
    found: dict[str, str] = {}
    for fp in files:
        try:
            found.update(_parse_conversation_title_records(fp.read_bytes()))
        except Exception:
            continue
    cache.update({"key": key, "at": now, "map": dict(found)})
    return found


def _persisted_conversation_titles() -> dict[str, str]:
    try:
        data = json.loads(HISTORY_FILE.with_name("conversation_titles.json").read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): str(v).strip() for k, v in data.items() if str(v).strip()}
    except (OSError, ValueError):
        pass
    return {}


def _save_persisted_title(thread: str, title: str) -> None:
    if not thread or not title:
        return
    data = _persisted_conversation_titles()
    if data.get(thread) == title:
        return
    data[thread] = title
    path = HISTORY_FILE.with_name("conversation_titles.json")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _target_conversation_title(bound: dict | None) -> str:
    conv = _norm_conv_title((bound or {}).get("conversation"))
    if not conv or conv.startswith("会话#"):
        return ""
    return conv

_GENERIC_AGENT_NAMES = {"MainAgent", "OrganizerAgent", "SubAgent", "main", "organizer", "sub"}


def agent_display_title(entry: dict | None) -> str:
    """下拉/按钮显示的 Agent 名称：优先真实对话标题，其次真实角色/ID，避免两个 MainAgent 重名。"""
    entry = entry or {}
    conv = _target_conversation_title(entry)
    if conv:
        return conv
    agent = str(entry.get("agent") or "").strip()
    if agent and agent not in _GENERIC_AGENT_NAMES:
        return agent
    return str(entry.get("agent_id") or agent or "未知").strip()


def agent_display_subtitle(entry: dict | None, status_text: str = "") -> str:
    entry = entry or {}
    title = agent_display_title(entry)
    conv = _target_conversation_title(entry)
    role = str(entry.get("agent") or "").strip()
    aid = str(entry.get("agent_id") or "").strip()
    bits = []
    if role and role != title:
        bits.append(role)
    if aid and aid != role and aid != title:
        bits.append(aid)
    if conv and conv != title:
        bits.append(f"对话 {_short(conv, 18)}")
    if status_text:
        bits.append(status_text)
    return " · ".join(bits)


def discover_session_agents(now: float | None = None, known_entries: list[dict] | None = None) -> list[dict]:
    """实时只读扫描 .sessions/<thread>/agents/<agent_id>，返回最近活跃的真实 Agent。

    扫描窗口沿用 SESSION_ACTIVE_WINDOW；只把 assignment.md / trajectory.jsonl 存在且最近
    有写入的目录视为真实 Agent。已有上下文（如 side_context）里的名称/对话标题优先保留。
    """
    root = sessions_root()
    if not root or not root.is_dir():
        return []
    now = time.time() if now is None else now
    known = list(known_entries or [])
    db_titles = read_doubao_conversation_titles()
    persisted_titles = _persisted_conversation_titles()
    known_by_aid: dict[str, dict] = {}
    known_conv_by_thread: dict[str, str] = {}
    for e in known:
        if not isinstance(e, dict):
            continue
        aid = str(e.get("agent_id") or "").strip()
        if aid and aid not in known_by_aid:
            known_by_aid[aid] = e
        tid = str(e.get("thread") or "").strip()
        conv = str(e.get("conversation") or "").strip()
        if tid and conv and tid not in known_conv_by_thread:
            known_conv_by_thread[tid] = conv
    try:
        session_dirs = [p for p in root.iterdir() if p.is_dir()]
    except OSError:
        return []
    out: list[dict] = []
    for sdir in session_dirs:
        adir = sdir / "agents"
        if not adir.is_dir():
            continue
        thread = sdir.name
        board = sdir / "board.md"
        try:
            board_m = board.stat().st_mtime
        except OSError:
            board_m = 0.0
        try:
            agent_dirs = [p for p in adir.iterdir() if p.is_dir()]
        except OSError:
            continue
        for agent_dir in agent_dirs:
            sysdir = agent_dir / "system"
            assign = sysdir / "assignment.md"
            traj = sysdir / "trajectory.jsonl"
            mtimes: list[float] = []
            for fp in (assign, traj):
                try:
                    if fp.is_file():
                        mtimes.append(fp.stat().st_mtime)
                except OSError:
                    pass
            if not mtimes:
                continue
            latest = max(mtimes + ([board_m] if board_m else []))
            age = max(0.0, now - latest)
            if age > SESSION_ACTIVE_WINDOW:
                continue
            aid_header, role = _read_assignment_meta(assign)
            aid = agent_dir.name
            known_e = known_by_aid.get(aid) or known_by_aid.get(aid_header) or {}
            name = str(known_e.get("agent") or "").strip()
            if not name:
                if role in ROLE_AGENT_NAMES:
                    name = ROLE_AGENT_NAMES[role]
                elif role:
                    name = role
                elif len(agent_dirs) == 1:
                    name = "MainAgent"
                else:
                    name = aid
            conv = (str(db_titles.get(thread) or "").strip()
                    or str(persisted_titles.get(thread) or "").strip()
                    or str(known_e.get("conversation") or "").strip()
                    or known_conv_by_thread.get(thread, ""))
            if not conv or conv.startswith("会话#"):
                fallback_conv = known_conv_by_thread.get(thread, "")
                if fallback_conv and not fallback_conv.startswith("会话#"):
                    conv = fallback_conv
                elif not conv:
                    conv = f"会话#{thread[-6:]}"
            if conv and not conv.startswith("会话#"):
                _save_persisted_title(thread, conv)
            req = _read_latest_requirement(assign) if assign.is_file() else ""
            task = req or str(known_e.get("task") or "").strip() or "当前对话运行中任务（自动识别）"
            status = "running" if age <= SESSION_ACTIVE_WINDOW else "idle"
            out.append({
                "agent": name,
                "agent_id": aid,
                "thread": thread,
                "conversation": conv,
                "task": task,
                "status": status,
                "heartbeat": latest,
                "_probe_mtime": latest,
                "_discovered": True,
                "_ctx_path": "",
                "_source": "session_workspace",
                "_session_dir": str(sdir),
            })
    return out


def _norm_conv_title(value: str | None) -> str:
    return _doubao_conversation_from_title(str(value or "").strip()).strip()


def pick_context_for_title(entries: list[dict], title: str | None,
                           pointer: dict | None = None, ttl: int = CONTEXT_TTL) -> dict | None:
    """优先按当前豆包对话标题匹配 Agent；同对话多 Agent 时按活跃指针/活跃阶段/最新心跳选。"""
    title_norm = _norm_conv_title(title)
    if not title_norm:
        return None
    cands = [e for e in entries if _norm_conv_title(e.get("conversation")) == title_norm]
    if not cands:
        return None
    pointer = pointer or {}
    target_id = str(pointer.get("active_agent_id") or "").strip()
    target_name = str(pointer.get("active_agent") or "").strip()
    if target_id or target_name:
        for e in cands:
            hit = (target_id and str(e.get("agent_id") or "").strip() == target_id) or (
                not target_id and target_name and str(e.get("agent") or "").strip() == target_name
            )
            age = e.get("_age")
            if hit and (not isinstance(age, (int, float)) or age <= ttl):
                return e

    def score(e):
        age = e.get("_age")
        fresh = isinstance(age, (int, float)) and age <= ttl
        return (1 if fresh else 0, 1 if _context_phase(e) == "active" else 0,
                _context_freshness(e), e.get("_hb", 0.0))

    return max(cands, key=score)


def pick_active_context(entries: list[dict], pointer: dict | None = None, ttl: int = CONTEXT_TTL) -> dict | None:
    """自动选出当前活跃 Agent：显式指针 → active 标记 → 最新心跳（活跃优先）。"""
    if not entries:
        return None
    pointer = pointer or {}
    fresh = [e for e in entries if isinstance(e.get("_age"), (int, float)) and e["_age"] <= ttl]

    def newest(pool):
        return max(pool, key=lambda e: (
            1 if _context_phase(e) == "active" else 0, _context_freshness(e), e.get("_hb", 0.0)
        ))

    target_id = str(pointer.get("active_agent_id") or "").strip()
    target_name = str(pointer.get("active_agent") or "").strip()
    if target_id or target_name:
        for e in fresh:
            if target_id and str(e.get("agent_id") or "").strip() == target_id:
                return e
            if not target_id and target_name and str(e.get("agent") or "").strip() == target_name:
                return e
    marked = [e for e in fresh if e.get("active") is True]
    if marked:
        return newest(marked)
    pool = fresh if fresh else entries
    return newest(pool)


def sessions_root() -> Path | None:
    """豆包 Agent 模式会话目录：`...workspace/.sessions`。"""
    override = os.environ.get("DOUBAO_AGENT_SESSIONS_DIR")
    if override:
        return Path(override)
    root = os.environ.get("LOCALAPPDATA")
    if not root:
        return None
    return Path(root) / "Doubao" / "User Data" / "Default" / ".doubao" / "agent_mode" / "workspace" / ".sessions"


def _read_latest_requirement(assign_path: Path) -> str:
    try:
        text = assign_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    idx = text.rfind("\n## [")
    if idx < 0:
        idx = text.rfind("## [")
    if idx < 0:
        return ""
    part = text[idx:].lstrip("\n")
    lines = [ln.strip() for ln in part.splitlines() if ln.strip()]
    if len(lines) < 2:
        return ""
    line = lines[1].lstrip("-* ").strip()
    return _short(line, 28) if line else ""


def probe_session_activity(entry: dict, now: float | None = None) -> dict | None:
    """读取会话 workspace 的真实活跃时间（assignment.md / trajectory.jsonl / board.md）。"""
    thread = str(entry.get("thread") or "").strip()
    aid = str(entry.get("agent_id") or "").strip()
    root = sessions_root()
    if not root or not thread:
        return None
    sdir = root / thread
    if not sdir.is_dir():
        return None
    agents = []
    if aid:
        cand = sdir / "agents" / aid
        if cand.is_dir():
            agents.append(cand)
    if not agents:
        adir = sdir / "agents"
        if adir.is_dir():
            agents = [p for p in sorted(adir.iterdir()) if p.is_dir()]
    best = None
    for ad in agents:
        sysdir = ad / "system"
        assign = sysdir / "assignment.md"
        paths = [(assign, "assign_mtime"), (sysdir / "trajectory.jsonl", "traj_mtime"), (sdir / "board.md", "board_mtime")]
        for fp, tag in paths:
            try:
                mtime = fp.stat().st_mtime
            except OSError:
                continue
            if best is None:
                best = {"agent_id": ad.name, "thread": thread, "assignment": ""}
            if tag == "assign_mtime":
                best["assign_mtime"] = mtime
            elif tag == "traj_mtime":
                best["traj_mtime"] = mtime
            else:
                best["board_mtime"] = mtime
            if mtime > best.get("mtime", 0.0):
                best["mtime"] = mtime
            if fp == assign and assign.is_file():
                best["assignment"] = str(assign)
    if best is None:
        return None
    best["age"] = max(0.0, (now if now is not None else time.time()) - best["mtime"])
    # 终态上下文之后是否开启新轮次：优先看 assignment.md（最终回复不会改写它）
    best["trigger_mtime"] = best.get("assign_mtime") or best["mtime"]
    best["requirement"] = _read_latest_requirement(Path(best["assignment"])) if best.get("assignment") else ""
    return best


def auto_session_file(key: str) -> Path:
    safe = hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]
    return CONTEXT_FILE.parent / AGENT_DIR_NAME / f"{AUTO_SESSION_PREFIX}{safe}.json"


def load_config() -> dict:
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(cfg: dict) -> None:
    try:
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, CONFIG_FILE)
    except OSError:
        pass


def order_file() -> Path:
    return HISTORY_FILE.with_name("order.json")


def load_order() -> dict:
    try:
        data = json.loads(order_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_order(counter: int, replies_meta: list) -> None:
    try:
        path = order_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "counter": int(counter),
            "replies": [
                {"content": str(r.get("content", "")), "seq": int(r.get("seq", 0))}
                for r in replies_meta
            ],
        }
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except (OSError, TypeError, ValueError):
        pass


def load_history() -> list:
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    if isinstance(data, list):
        for entry in data:
            if isinstance(entry, dict) and isinstance(entry.get("item"), dict) and entry.get("state") in ("read", "cleared"):
                item = {"item": entry["item"], "state": entry["state"]}
                if isinstance(entry.get("seq"), int):
                    item["_seq"] = entry["seq"]
                out.append(item)
    return out[-100:]


def save_history(entries: list) -> None:
    try:
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        clean = []
        for entry in entries[-100:]:
            row = {"item": entry.get("item"), "state": entry.get("state")}
            if isinstance(entry.get("_seq"), int):
                row["seq"] = entry["_seq"]
            clean.append(row)
        tmp = HISTORY_FILE.with_name(HISTORY_FILE.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, HISTORY_FILE)
    except OSError:
        pass


def bridge_state_file() -> Path:
    return HISTORY_FILE.with_name("bridge.json")


def load_relayed() -> list[dict]:
    """已直达豆包、但 Agent 尚未从 side_queue.json 消费掉的条目（重启后防重复发送）。"""
    try:
        data = json.loads(bridge_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for entry in data.get("relayed", []) if isinstance(data, dict) else []:
        if isinstance(entry, dict) and isinstance(entry.get("type"), str) and isinstance(entry.get("content"), str):
            out.append({"type": entry["type"], "content": entry["content"]})
    return out[:100]


def save_relayed(items: list[dict]) -> None:
    try:
        path = bridge_state_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {"relayed": [{"type": str(it.get("type", "")), "content": str(it.get("content", ""))}
                            for it in items[:100]]}
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


# 任务终态/空闲时，由侧栏后台调用：聚焦豆包当前对话的 ProseMirror 输入框 → 粘贴 → 回车发送。
# 只通过 Windows 辅助功能操作可见窗口；找不到输入框、输入框有草稿、标题变化都会安全退出，不覆盖不假装成功。
BRIDGE_PS = r"""
$ErrorActionPreference = 'Stop'
$res = @{ ok = $false; reason = 'unknown'; detail = ''; action = 'send' }
$payloadPath = $env:SIDE_BRIDGE_PAYLOAD
$outPath = $env:SIDE_BRIDGE_OUT
$prevFg = [IntPtr]::Zero
$hwnd = [IntPtr]::Zero
$focused = $false
$pastedAny = $false
try {
  Add-Type -AssemblyName UIAutomationClient
  Add-Type -AssemblyName UIAutomationTypes
  Add-Type -AssemblyName System.Windows.Forms
  Add-Type -AssemblyName System.Drawing
  Add-Type @"
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class SideBridgeNative {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int n);
  [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
  [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
  [DllImport("user32.dll")] public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder sb, int max);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint flags, uint dx, uint dy, uint data, UIntPtr extra);
}
"@
  function Get-WinTitle([IntPtr]$h) {
    $sb = New-Object System.Text.StringBuilder 512
    [void][SideBridgeNative]::GetWindowText($h, $sb, 512)
    return $sb.ToString()
  }
  function Get-Root([IntPtr]$h) {
    return [System.Windows.Automation.AutomationElement]::FromHandle($h)
  }
  function Get-Editor($root) {
    $all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    foreach ($e in $all) {
      try { if ($e.Current.ClassName -match 'tiptap|ProseMirror') { return $e } } catch { }
    }
    return $null
  }
  function Get-ImageAttachments($root) {
    $edNow = Get-Editor $root
    if (-not $edNow) { return @() }
    try { $er = $edNow.Current.BoundingRectangle } catch { return @() }
    $all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    $out = New-Object System.Collections.ArrayList
    foreach ($e in $all) {
      try {
        if ($e.Current.ControlType.ProgrammaticName -notmatch 'Button') { continue }
        $nm = [string]$e.Current.Name
        if ($nm -notmatch '\.(png|jpe?g|webp|bmp|gif)$') { continue }
        $r = $e.Current.BoundingRectangle
        if ($r.Width -ge 28 -and $r.Width -le 140 -and $r.Height -ge 28 -and $r.Height -le 140 -and
            $r.Left -ge ($er.Left - 100) -and $r.Right -le ($er.Right + 40) -and
            $r.Top -ge ($er.Top - 240) -and $r.Bottom -le ($er.Bottom + 50)) {
          [void]$out.Add($e)
        }
      } catch { }
    }
    return @($out.ToArray())
  }
  function Click-Point([double]$x, [double]$y) {
    [void][SideBridgeNative]::SetCursorPos([int]$x, [int]$y)
    Start-Sleep -Milliseconds 90
    [SideBridgeNative]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero)
    Start-Sleep -Milliseconds 40
    [SideBridgeNative]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero)
  }
  function Get-QueueRemoveButtons($root) {
    $out = New-Object System.Collections.ArrayList
    try {
      $all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
      foreach ($e in $all) {
        try {
          if ($e.Current.ControlType.ProgrammaticName -notmatch 'Button') { continue }
          if ([string]$e.Current.Name -eq 'Remove queued message') { [void]$out.Add($e) }
        } catch { }
      }
    } catch { }
    return @($out.ToArray())
  }
  function Find-QueueChipByMarker($chips, [string]$marker) {
    if (-not $marker) { return $null }
    foreach ($b in $chips) {
      $cur = $b
      for ($lvl = 0; $lvl -lt 5 -and $cur; $lvl++) {
        try {
          $ct = $cur.Current.ControlType.ProgrammaticName
          if ($ct -match 'Window') { break }
          $nm = [string]$cur.Current.Name
          if ($nm -and $nm.Contains($marker)) { return $b }
          if ($lvl -le 2) {
            $all = $cur.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
            foreach ($d in $all) {
              try { if (([string]$d.Current.Name).Contains($marker)) { return $b } } catch { }
            }
          }
        } catch { }
        try { $cur = [System.Windows.Automation.TreeWalker]::ControlViewWalker.GetParent($cur) } catch { $cur = $null }
      }
    }
    return $null
  }
  function Invoke-SteerOnChip($removeBtn) {
    try { $rr = $removeBtn.Current.BoundingRectangle } catch { return $false }
    $parent = $removeBtn
    for ($lvl = 0; $lvl -lt 5 -and $parent; $lvl++) {
      try { $parent = [System.Windows.Automation.TreeWalker]::ControlViewWalker.GetParent($parent) } catch { $parent = $null }
      if (-not $parent) { break }
      try { if ($parent.Current.ControlType.ProgrammaticName -match 'Window') { break } } catch { }
      try {
        $all = $parent.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
        foreach ($e in $all) {
          try {
            if ($e.Current.ControlType.ProgrammaticName -notmatch 'Button') { continue }
            $nm = [string]$e.Current.Name
            if ($nm) { continue }
            $r = $e.Current.BoundingRectangle
            if ($r.Width -lt 16 -or $r.Width -gt 36 -or $r.Height -lt 16 -or $r.Height -gt 36) { continue }
            if ($r.Left -ge $rr.Left) { continue }
            if (($rr.Left - $r.Right) -gt 80) { continue }
            $hasInvoke = $false
            foreach ($pat in $e.GetSupportedPatterns()) { if ($pat.ProgrammaticName -match 'InvokePattern') { $hasInvoke = $true } }
            if ($hasInvoke) {
              $e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
              return $true
            }
          } catch { }
        }
      } catch { }
    }
    return $false
  }
  function Clear-Composer($root, $ed) {
    try { if ($ed) { $ed.SetFocus() } } catch { }
    Start-Sleep -Milliseconds 100
    try {
      [System.Windows.Forms.SendKeys]::SendWait('^a')
      Start-Sleep -Milliseconds 80
      [System.Windows.Forms.SendKeys]::SendWait('{BACKSPACE}')
    } catch { }
    Start-Sleep -Milliseconds 220
    for ($k = 0; $k -lt 10; $k++) {
      $thumbs = @(Get-ImageAttachments $root)
      if ($thumbs.Count -eq 0) { break }
      $t = $thumbs[0]
      $removed = $false
      try {
        $pt = $t.GetClickablePoint()
        [void][SideBridgeNative]::SetCursorPos([int]$pt.X, [int]$pt.Y)
        Start-Sleep -Milliseconds 280
        $allx = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
        foreach ($x in $allx) {
          try {
            if ($x.Current.ControlType.ProgrammaticName -notmatch 'Image') { continue }
            if ([string]$x.Current.Name -notmatch '^\u79fb\u9664 ') { continue }
            $rr = $x.Current.BoundingRectangle
            if ($rr.Width -gt 0 -and $rr.Width -le 34 -and $rr.Height -gt 0 -and $rr.Height -le 34) {
              Click-Point ($rr.Left + $rr.Width / 2) ($rr.Top + $rr.Height / 2)
              $removed = $true
              break
            }
          } catch { }
        }
      } catch { }
      if (-not $removed) {
        try {
          $tr = $t.Current.BoundingRectangle
          Click-Point ($tr.Right - 1) ($tr.Top + 1)
        } catch { }
      }
      Start-Sleep -Milliseconds 380
    }
  }
  function Find-ConversationItem($root, [string]$targetConv) {
    $all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    $partial = $null
    foreach ($e in $all) {
      try {
        if ($e.Current.ControlType.ProgrammaticName -notmatch 'Hyperlink') { continue }
        if ([string]$e.Current.ClassName -notmatch 'conversation-item') { continue }
        $name = [string]$e.Current.Name
        if ($name -eq $targetConv -or $name.StartsWith($targetConv + ' ')) { return $e }
        if ($name.StartsWith($targetConv) -and -not $partial) { $partial = $e }
      } catch { }
    }
    return $partial
  }
  function Activate-Element($el) {
    try {
      $p = $el.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
      if ($p) { $p.Invoke(); return $true }
    } catch { }
    try {
      $p = $el.GetCurrentPattern([System.Windows.Automation.LegacyIAccessiblePattern]::Pattern)
      if ($p) { $p.DoDefaultAction(); return $true }
    } catch { }
    try {
      $pt = $el.GetClickablePoint()
      Click-Point $pt.X $pt.Y
      return $true
    } catch { }
    return $false
  }
  function Force-Foreground([IntPtr]$h) {
    try { if ([SideBridgeNative]::IsIconic($h)) { [void][SideBridgeNative]::ShowWindow($h, 9) } } catch { }
    if ([SideBridgeNative]::GetForegroundWindow() -eq $h) { return $true }
    try { [void][SideBridgeNative]::BringWindowToTop($h) } catch { }
    try { [void][SideBridgeNative]::SetForegroundWindow($h) } catch { }
    Start-Sleep -Milliseconds 160
    if ([SideBridgeNative]::GetForegroundWindow() -eq $h) { return $true }
    # 附着到当前前台线程后再设前台（规避 Windows 前台锁）
    try {
      $fg = [SideBridgeNative]::GetForegroundWindow()
      $dummy = [uint32]0
      $fgThread = [SideBridgeNative]::GetWindowThreadProcessId($fg, [ref]$dummy)
      $myThread = [SideBridgeNative]::GetCurrentThreadId()
      $attached = [SideBridgeNative]::AttachThreadInput($myThread, $fgThread, $true)
      try {
        [void][SideBridgeNative]::BringWindowToTop($h)
        [void][SideBridgeNative]::SetForegroundWindow($h)
      } finally {
        if ($attached) { [void][SideBridgeNative]::AttachThreadInput($myThread, $fgThread, $false) }
      }
    } catch { }
    Start-Sleep -Milliseconds 160
    if ([SideBridgeNative]::GetForegroundWindow() -eq $h) { return $true }
    # 轻敲一次 Alt 解锁前台切换限制后重试
    try {
      [SideBridgeNative]::keybd_event(0x12, 0, 0, [UIntPtr]::Zero)
      Start-Sleep -Milliseconds 30
      [SideBridgeNative]::keybd_event(0x12, 0, 2, [UIntPtr]::Zero)
      Start-Sleep -Milliseconds 60
      [void][SideBridgeNative]::SetForegroundWindow($h)
    } catch { }
    Start-Sleep -Milliseconds 180
    return ([SideBridgeNative]::GetForegroundWindow() -eq $h)
  }
  function Test-EditorFocused() {
    try {
      $foc = [System.Windows.Automation.AutomationElement]::FocusedElement
      if ($foc -and ($foc.Current.ClassName -match 'tiptap|ProseMirror')) { return $true }
    } catch { }
    return $false
  }
  function Ensure-EditorFocus($root, [IntPtr]$h) {
    for ($attempt = 0; $attempt -lt 4; $attempt++) {
      try { [void](Force-Foreground $h) } catch { }
      $edNow = Get-Editor $root
      if (-not $edNow) { Start-Sleep -Milliseconds 160; continue }
      try { $edNow.SetFocus() } catch { }
      Start-Sleep -Milliseconds 220
      if (Test-EditorFocused) { return $edNow }
      try {
        $r = $edNow.Current.BoundingRectangle
        if ($r.Width -gt 20 -and $r.Height -gt 10) {
          Click-Point ($r.Left + [Math]::Min(60, $r.Width / 2)) ($r.Top + $r.Height / 2)
        }
      } catch { }
      Start-Sleep -Milliseconds 240
      if (Test-EditorFocused) { return (Get-Editor $root) }
      Start-Sleep -Milliseconds 160
    }
    return $null
  }

  $p = [System.IO.File]::ReadAllText($payloadPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
  $probe = ($p.probe -eq $true)
  $dryRun = ($p.dryRun -eq $true)
  $steer = ($p.steer -eq $true)
  $queueBefore = 0
  if ($probe) { $res.action = 'probe' }
  $hwnd = [IntPtr][int64]$p.hwnd
  $title = Get-WinTitle $hwnd
  if (-not $title) { $res.reason = 'no_window'; $res.detail = '豆包窗口不存在'; throw 'finish' }
  $targetConv = [string]$p.targetTitle
  if (-not $targetConv) {
    $targetConv = [string]$p.expectTitle
    foreach ($suffix in @(' - 豆包',' – 豆包',' — 豆包')) {
      if ($targetConv.EndsWith($suffix)) { $targetConv = $targetConv.Substring(0, $targetConv.Length - $suffix.Length).Trim(); break }
    }
  }
  if (-not $targetConv) { $res.reason = 'conversation_not_found'; $res.detail = '未指定目标对话'; throw 'finish' }
  $expectedWindow = $targetConv + ' - 豆包'
  $isCurrent = ($title -eq $expectedWindow)
  if (-not $isCurrent) {
    if ($probe) {
      $root = Get-Root $hwnd
      $item = Find-ConversationItem $root $targetConv
      if ($item) { $res.ok = $true; $res.reason = 'conversation_available' }
      else { $res.reason = 'conversation_not_found'; $res.detail = $targetConv }
      throw 'finish'
    }
    if ([SideBridgeNative]::IsIconic($hwnd)) { [void][SideBridgeNative]::ShowWindow($hwnd, 9) }
    $root = Get-Root $hwnd
    $item = Find-ConversationItem $root $targetConv
    if (-not $item) { $res.reason = 'conversation_not_found'; $res.detail = $targetConv; throw 'finish' }
    if (-not (Activate-Element $item)) { $res.reason = 'conversation_switch_failed'; $res.detail = $targetConv; throw 'finish' }
    for ($i = 0; $i -lt 40; $i++) {
      Start-Sleep -Milliseconds 120
      $title = Get-WinTitle $hwnd
      if ($title -eq $expectedWindow) { $isCurrent = $true; break }
    }
    if (-not $isCurrent) { $res.reason = 'conversation_switch_failed'; $res.detail = $title; throw 'finish' }
    Start-Sleep -Milliseconds 220
  }
  if ($probe) {
    $root = Get-Root $hwnd
    $ed = Get-Editor $root
    if (-not $ed) { $res.reason = 'no_editor'; $res.detail = '未找到豆包输入框'; throw 'finish' }
    $res.ok = $true; $res.reason = 'probe_ok'; throw 'finish'
  }
  if ([SideBridgeNative]::IsIconic($hwnd)) { [void][SideBridgeNative]::ShowWindow($hwnd, 9) }
  $root = Get-Root $hwnd
  $ed = Get-Editor $root
  if (-not $ed) { $res.reason = 'no_editor'; $res.detail = '未找到豆包输入框'; throw 'finish' }
  $tp = $ed.GetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern)
  $before = ($tp.DocumentRange.GetText(-1) -replace "`r|`n", '').Trim()
  $existingThumbs = @(Get-ImageAttachments $root)
  if (($before -and $before -notmatch '^发消息或创建任务') -or $existingThumbs.Count -gt 0) {
    $res.reason = 'draft'
    if ($before) { $res.detail = $before } else { $res.detail = '输入框已有图片附件' }
    throw 'finish'
  }
  $prevFg = [SideBridgeNative]::GetForegroundWindow()
  $ed = Ensure-EditorFocus $root $hwnd
  if (-not $ed) {
    $fgNow = [SideBridgeNative]::GetForegroundWindow()
    $res.reason = 'no_focus'; $res.detail = '无法聚焦豆包输入框'; throw 'finish'
  }
  $focused = $true
  $imgPaths = @()
  if ($p.images) {
    foreach ($im in $p.images) {
      $s = [string]$im
      if ($s) { $imgPaths += $s }
    }
  }
  if ($imgPaths.Count -gt 0) {
    for ($ii = 0; $ii -lt $imgPaths.Count; $ii++) {
      $imgPath = $imgPaths[$ii]
      if (-not (Test-Path -LiteralPath $imgPath)) {
        $res.reason = 'image_missing'
        $res.detail = [System.IO.Path]::GetFileName($imgPath)
        throw 'finish'
      }
      $beforeCount = @(Get-ImageAttachments $root).Count
      $img = $null
      try { $img = [System.Drawing.Image]::FromFile($imgPath) }
      catch { $res.reason = 'image_load_failed'; $res.detail = [System.IO.Path]::GetFileName($imgPath); throw 'finish' }
      try {
        [System.Windows.Forms.Clipboard]::SetImage($img)
        Start-Sleep -Milliseconds 160
      } finally {
        try { $img.Dispose() } catch { }
      }
      $ed = Get-Editor $root
      if (-not $ed) { $res.reason = 'no_editor'; $res.detail = '未找到豆包输入框'; throw 'finish' }
      try { $ed.SetFocus() } catch { }
      Start-Sleep -Milliseconds 150
      [System.Windows.Forms.SendKeys]::SendWait('^v')
      $pastedAny = $true
      $appeared = $false
      for ($w = 0; $w -lt 30; $w++) {
        Start-Sleep -Milliseconds 180
        $nowCount = @(Get-ImageAttachments $root).Count
        if ($nowCount -gt $beforeCount) { $appeared = $true; break }
      }
      if (-not $appeared) {
        $res.reason = 'image_paste_failed'
        $res.detail = [System.IO.Path]::GetFileName($imgPath)
        throw 'finish'
      }
    }
  }
  $ed = Get-Editor $root
  if (-not $ed) { $res.reason = 'no_editor'; $res.detail = '未找到豆包输入框'; throw 'finish' }
  $tp = $ed.GetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern)
  try { $ed.SetFocus() } catch { }
  Start-Sleep -Milliseconds 170
  [System.Windows.Forms.Clipboard]::SetText([string]$p.text)
  Start-Sleep -Milliseconds 140
  [System.Windows.Forms.SendKeys]::SendWait('^v')
  $pastedAny = $true
  Start-Sleep -Milliseconds 600
  $mid = ($tp.DocumentRange.GetText(-1) -replace "`r|`n", ' ').Trim()
  $marker = [string]$p.marker
  if (-not $marker) { $marker = '宿主 Harness 自审后的提示词' }
  $markerOk = ($mid -match [regex]::Escape($marker)) -or ($mid -match '旁路')
  if (-not $markerOk) {
    $res.reason = 'paste_failed'; $res.detail = $mid.Substring(0, [Math]::Min(120, $mid.Length))
    throw 'finish'
  }
  if ($dryRun) {
    Clear-Composer $root (Get-Editor $root)
    $res.ok = $true; $res.reason = 'dry_run_ok'; $res.detail = $targetConv
    throw 'finish'
  }
  if ($steer) { $queueBefore = @(Get-QueueRemoveButtons $root).Count }
  $clicked = $false
  try {
    $btnCond = New-Object System.Windows.Automation.PropertyCondition(
      [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
      [System.Windows.Automation.ControlType]::Button)
    $btns = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond)
    foreach ($b in $btns) {
      if ($b.Current.Name -eq '发送' -and $b.Current.IsEnabled) {
        $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
        $clicked = $true
        break
      }
    }
  } catch { $clicked = $false }
  if (-not $clicked) { [System.Windows.Forms.SendKeys]::SendWait('{ENTER}') }
  $after = $mid
  $afterThumbs = 0
  for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 220
    $edAfter = Get-Editor $root
    if ($edAfter) {
      try {
        $tpAfter = $edAfter.GetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern)
        $after = ($tpAfter.DocumentRange.GetText(-1) -replace "`r|`n", '').Trim()
      } catch { }
    }
    $afterThumbs = @(Get-ImageAttachments $root).Count
    if ((-not $after -or $after -match '^发消息或创建任务') -and $afterThumbs -eq 0) { break }
  }
  if (($after -and $after -notmatch '^发消息或创建任务') -or $afterThumbs -gt 0) {
    $res.reason = 'send_failed'
    if ($after) { $res.detail = $after.Substring(0, [Math]::Min(120, $after.Length)) } else { $res.detail = '图片附件未清空' }
    throw 'finish'
  }
  if ($steer) {
    # 运行中任务：发送后消息先进入「排队消息」；再点击排队消息的引导按钮（↑ / Steer），
    # 把它直接并入正在运行的任务，不打断、不暂停、不重启当前任务。
    $chipMarker = [string]$p.chipMarker
    if (-not $chipMarker) { $chipMarker = '最高优先级' }
    $chipRemove = $null
    for ($w = 0; $w -lt 18; $w++) {
      Start-Sleep -Milliseconds 150
      $chips = @(Get-QueueRemoveButtons $root)
      if ($chips.Count -gt $queueBefore) {
        $chipRemove = Find-QueueChipByMarker $chips $chipMarker
        if (-not $chipRemove) { $chipRemove = $chips[$chips.Count - 1] }
        break
      }
    }
    if ($chipRemove) {
      $steered = Invoke-SteerOnChip $chipRemove
      if ($steered) {
        $gone = $false
        for ($w = 0; $w -lt 25; $w++) {
          Start-Sleep -Milliseconds 140
          $nowChips = @(Get-QueueRemoveButtons $root)
          if ($nowChips.Count -le $queueBefore) { $gone = $true; break }
        }
        $res.ok = $true; $res.steered = $true; $res.reason = 'steered'
        $res.detail = $targetConv + $(if ($gone) { ' · 已引导并入当前任务' } else { ' · 已触发引导' })
        throw 'finish'
      }
      $res.ok = $false; $res.reason = 'steer_failed'; $res.detail = '排队消息的引导按钮未响应'
      throw 'finish'
    }
    # 没出现排队消息：发送时任务已结束，已作为普通新消息直接发出
    $res.ok = $true; $res.steered = $false; $res.reason = 'sent_direct'; $res.detail = $targetConv
    throw 'finish'
  }
  $res.ok = $true; $res.reason = 'sent'; $res.detail = $targetConv
} catch {
  if ($res.reason -eq 'unknown') { $res.reason = 'error'; $res.detail = $_.Exception.Message }
} finally {
  try {
    if ($pastedAny -and -not $res.ok) {
      try {
        $root2 = Get-Root $hwnd
        $ed2 = Get-Editor $root2
        if ($ed2) { Clear-Composer $root2 $ed2 }
      } catch { }
    }
  } catch { }
  try {
    if ($focused -and $prevFg -and $prevFg -ne [IntPtr]::Zero -and $prevFg -ne $hwnd) {
      [void][SideBridgeNative]::SetForegroundWindow($prevFg)
    }
  } catch { }
  try {
    $json = $res | ConvertTo-Json -Compress
    [System.IO.File]::WriteAllText($outPath, $json, [System.Text.UTF8Encoding]::new($false))
  } catch { }
}
"""

BRIDGE_FAIL_TEXT = {
    "no_window": "未找到豆包窗口",
    "title_mismatch": "当前豆包对话已切换，与任务上下文不一致",
    "conversation_not_found": "豆包侧栏未找到目标对话",
    "conversation_switch_failed": "无法切换到目标对话",
    "no_editor": "未找到豆包输入框",
    "no_focus": "无法聚焦豆包输入框",
    "draft": "豆包输入框里有草稿，未覆盖",
    "paste_failed": "粘贴到豆包输入框失败",
    "image_missing": "图片文件不存在",
    "image_load_failed": "无法读取图片文件",
    "image_paste_failed": "图片粘贴到豆包输入框失败",
    "send_failed": "发送后输入框未清空",
    "timeout": "直达豆包超时",
    "error": "直达豆包失败",
}


HOST_FOUR_STEP_PROTOCOL = """【宿主 Harness 自审后的提示词】
【必须执行 · 每次提问/追加需求默认生效，禁止跳过】
收到本条后必须按顺序完整输出以下内容，不得省略、不得合并、不得只回复“收到”；即使问题很简单也必须执行：
1. 复述要求：先用你自己的话复述用户要求（不能原样照抄），确认理解。
2. 自审：完整自审一遍目标、范围、约束、风险与预判失败点，再确定执行方案。
3. 执行并逐步自述：每执行一步都先说明这一步要做什么，再展示操作过程与自审结果（逐步自述每一步操作）。
4. 全过程自述：完成后最后自述整个过程（每一步做了什么、验证结果、遗留问题）。
以上四段必须直接显示在宿主对话/界面中让用户看到，不能只在软件侧窗显示送达回执或只写日志；未实际输出给用户即视为未完成。"""


def image_display_name(im) -> str:
    if isinstance(im, dict):
        name = str(im.get("name") or "").strip()
        if name:
            return name
        fp = str(im.get("path") or "").strip()
        return Path(fp).name if fp else "图片"
    fp = str(im or "").strip()
    return Path(fp).name if fp else "图片"


def format_image_manifest(images) -> str:
    """把随消息发送的图片清单附到提示词末尾，便于 Agent 对应图片并定位本地缓存原图。"""
    if not isinstance(images, list) or not images:
        return ""
    lines = [f"【附带图片】共 {len(images)} 张（已随本条消息一并发送，请按顺序查看；需要时可用本地缓存路径读取原图）："]
    for idx, im in enumerate(images, 1):
        name = image_display_name(im)
        fp = str(im.get("path") or "").strip() if isinstance(im, dict) else str(im or "").strip()
        dims = ""
        if isinstance(im, dict) and im.get("width") and im.get("height"):
            dims = f"{im.get('width')}×{im.get('height')}"
        meta = "，".join(x for x in (dims, fp) if x)
        lines.append(f"{idx}. {name}" + (f"（{meta}）" if meta else ""))
    return "\n".join(lines)


def format_bridge_text(items: list) -> str:
    """优先发送 Harness 自审后的 final_prompt（含四段强制协议）；有图片时追加图片清单。"""
    blocks = []
    for it in items:
        manifest = ""
        if isinstance(it, dict):
            imgs = it.get("images") if isinstance(it.get("images"), list) else []
            manifest = format_image_manifest(imgs)
            fp = str(it.get("final_prompt") or "").strip()
            if fp:
                blocks.append(fp + ("\n\n" + manifest if manifest else ""))
                continue
            kind = str(it.get("type") or "add")
            content = str(it.get("content") or "").strip()
        else:
            kind, content = "add", str(it).strip()
        if kind == "stop":
            tag = "停止追加（本地控制，不发送给任务）"
            block = HOST_FOUR_STEP_PROTOCOL + f"\n\n【{tag}】{content}".replace("\r", " ").replace("\n", " ")
        else:
            tag = {"add": "旁路追加需求", "ask": "旁路单独提问"}.get(kind, "旁路消息")
            block = HOST_FOUR_STEP_PROTOCOL + f"\n\n【{tag}】{content}".replace("\r", " ").replace("\n", " ")
        if manifest:
            block += "\n\n" + manifest
        blocks.append(block)
    return "\n\n".join(blocks).strip()


def run_doubao_bridge(hwnd: int, expect_title: str, text: str, probe: bool = False,
                      target_title: str = "", images: list | None = None,
                      dry_run: bool = False, steer: bool = False) -> dict:
    """投向目标豆包对话：空闲时直接新建任务；steer=True 时把消息用「引导（Steer）」并入正在运行的任务。

    返回 {ok, reason, detail, steered?}。
    """
    tmpdir = Path(tempfile.gettempdir())
    stem = f"side_bridge_{os.getpid()}_{time.time_ns()}"
    payload_path = tmpdir / f"{stem}_in.json"
    out_path = tmpdir / f"{stem}_out.json"
    script_path = tmpdir / f"{stem}.ps1"
    try:
        marker = "宿主 Harness 自审后的提示词" if "宿主 Harness 自审后的提示词" in text else "旁路"
        payload_path.write_text(
            json.dumps({
                "hwnd": int(hwnd), "expectTitle": expect_title or "", "targetTitle": target_title or "",
                "text": text, "marker": marker, "probe": bool(probe), "dryRun": bool(dry_run),
                "steer": bool(steer), "chipMarker": "最高优先级" if steer else "",
                "images": [str(p) for p in (images or []) if str(p or "").strip()],
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        # 脚本较长，写临时 ps1（UTF-8 BOM）执行，避免 -EncodedCommand 超过命令行长度上限
        script_path.write_text(BRIDGE_PS, encoding="utf-8-sig")
        env = os.environ.copy()
        env["SIDE_BRIDGE_PAYLOAD"] = str(payload_path)
        env["SIDE_BRIDGE_OUT"] = str(out_path)
        flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", str(script_path)],
                env=env, capture_output=True, timeout=BRIDGE_TIMEOUT_SEC, creationflags=flags,
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "reason": "timeout", "detail": ""}
        except OSError as exc:
            return {"ok": False, "reason": "error", "detail": str(exc)}
        try:
            data = json.loads(out_path.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                return {"ok": bool(data.get("ok")), "reason": str(data.get("reason") or "unknown"),
                        "detail": str(data.get("detail") or ""), "steered": bool(data.get("steered"))}
        except (OSError, ValueError):
            pass
        err = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
        if not err:
            err = f"powershell exit {proc.returncode}"
        return {"ok": False, "reason": "error", "detail": err[-200:]}
    except Exception as exc:
        return {"ok": False, "reason": "error", "detail": str(exc)}
    finally:
        for fp in (payload_path, out_path, script_path):
            try:
                fp.unlink(missing_ok=True)
            except OSError:
                pass


# ---------------------------------------------------------------- Windows 辅助
def enable_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def enable_dark_titlebar(window) -> None:
    """把 Windows 原生标题栏切到深色（Win10 2004+ / Win11）。"""
    if os.name != "nt":
        return
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        dwm = ctypes.windll.dwmapi
        one = ctypes.c_int(1)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE
            if dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(one), ctypes.sizeof(one)) == 0:
                break
        # Win11 可指定标题栏底色与文字色（COLORREF: 0x00BBGGRR）
        caption = ctypes.c_int(0x000F0F0F)
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), ctypes.sizeof(caption))
        text = ctypes.c_int(0x00FFFFFF)
        dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text), ctypes.sizeof(text))
    except Exception:
        pass


def _window_exe_name(user32, kernel32, hwnd) -> str:
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(handle)
    return ""


def _doubao_conversation_from_title(title: str) -> str:
    t = str(title or "").strip()
    for suffix in (" - 豆包", " – 豆包", " — 豆包"):
        if t.endswith(suffix):
            t = t[:-len(suffix)].strip()
            break
    if t.lower() in ("豆包", "doubao"):
        return ""
    return t


class _WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.UINT),
        ("flags", wintypes.UINT),
        ("showCmd", wintypes.UINT),
        ("ptMinPosition", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT),
        ("rcNormalPosition", wintypes.RECT),
    ]


def find_doubao_window():
    """查找电脑版豆包客户端（Doubao.exe）主窗口（含已最小化窗口）。

    返回 {"hwnd", "pid", "title", "conversation", "rect", "minimized"}；找不到返回 None。
    """
    if os.name != "nt":
        return None
    user32 = ctypes.windll.user32
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    best = None
    best_score = None
    enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        nonlocal best, best_score
        if not user32.IsWindowVisible(hwnd):
            return True
        if not _window_exe_name(user32, kernel32, hwnd).startswith(DOUBAO_EXE_PREFIX):
            return True
        minimized = bool(user32.IsIconic(hwnd))
        if minimized:
            wp = _WINDOWPLACEMENT()
            wp.length = ctypes.sizeof(_WINDOWPLACEMENT)
            if user32.GetWindowPlacement(hwnd, ctypes.byref(wp)):
                nrect = wp.rcNormalPosition
                rect = wintypes.RECT(nrect.left, nrect.top, nrect.right, nrect.bottom)
            else:
                rect = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
        else:
            rect = wintypes.RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
        w, h = rect.right - rect.left, rect.bottom - rect.top
        if not minimized and (rect.right <= 0 or rect.bottom <= 0 or rect.left >= sw or rect.top >= sh):
            return True
        if w <= 300 or h <= 300:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        score = (0 if minimized else 1, w * h)
        if best_score is None or score > best_score:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
            conv = _doubao_conversation_from_title(title)
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            best = {
                "hwnd": int(hwnd),
                "pid": int(pid.value),
                "title": title,
                "conversation": conv,
                "rect": (rect.left, rect.top, rect.right, rect.bottom),
                "minimized": minimized,
            }
            best_score = score
        return True

    try:
        user32.EnumWindows(enum_proc(callback), 0)
    except Exception:
        return None
    return best


_DOUBAO_PROC_CACHE = {"ts": 0.0, "alive": False, "count": 0}


def doubao_process_alive() -> tuple[bool, int]:
    """按进程名识别豆包电脑版（Doubao.exe），窗口未显示/最小化时也能识别软件在运行。"""
    if os.name != "nt":
        return False, 0
    now = time.time()
    if now - float(_DOUBAO_PROC_CACHE.get("ts") or 0.0) < 2.0:
        return bool(_DOUBAO_PROC_CACHE.get("alive")), int(_DOUBAO_PROC_CACHE.get("count") or 0)
    count = 0
    try:
        cp = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {DOUBAO_EXE_PREFIX}.exe", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=2.0,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        )
        for line in (cp.stdout or "").splitlines():
            first = line.split('","', 1)[0].lstrip('"').strip().lower()
            if first.startswith(DOUBAO_EXE_PREFIX) and first.endswith(".exe"):
                count += 1
    except Exception:
        count = 0
    _DOUBAO_PROC_CACHE.update({"ts": now, "alive": count > 0, "count": count})
    return count > 0, count


def find_doubao_rect():
    info = find_doubao_window()
    return info["rect"] if info else None


def acquire_single_instance(mutex_name: str | None = None):
    """全局单实例：无论从哪个目录/副本启动，同一时间只允许一个旁路工具运行。"""
    if os.name != "nt":
        return True, None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        name = mutex_name or f"{MUTEX_PREFIX}Global_Single_v2"
        handle = kernel32.CreateMutexW(None, False, name)
        if handle and ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            return False, handle
        return True, handle
    except Exception:
        return True, None


def focus_existing_window() -> None:
    if os.name != "nt":
        return
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hwnd = user32.FindWindowW(None, APP_TITLE)
        if not hwnd:
            return
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        # 临时置前但不置顶：绕过 Windows 前台锁，把已有窗口带到当前桌面
        fg = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        cur_tid = kernel32.GetCurrentThreadId()
        attached = False
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        try:
            user32.keybd_event(0x12, 0, 0, 0)
            user32.keybd_event(0x12, 0, 2, 0)
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)  # HWND_TOP，不置顶
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            user32.SetActiveWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
    except Exception:
        pass


def pick_font(root: tk.Misc, size: int, weight: str = "normal") -> tkfont.Font:
    family = "Microsoft YaHei UI"
    try:
        families = set(tkfont.families(root))
        if family not in families:
            for alt in ("Microsoft YaHei", "Segoe UI", "PingFang SC", "Noto Sans CJK SC"):
                if alt in families:
                    family = alt
                    break
    except Exception:
        pass
    return tkfont.Font(root=root, family=family, size=size, weight=weight)


# ---------------------------------------------------------------- 圆角控件
def _hex_rgb(value):
    v = str(value).strip()
    if v.startswith("#") and len(v) == 7:
        try:
            return tuple(int(v[i:i + 2], 16) for i in (1, 3, 5))
        except Exception:
            pass
    return (12, 20, 30)


def _blend_rgb(a, b, t: float):
    t = max(0.0, min(1.0, float(t)))
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def _pil_round_fill(size, radius: int, fill, outline=None, outline_width: float = 1.0, scale: int = 4):
    """PIL 超采样圆角形状：返回 RGBA Image（fill/outline 可为 #hex 或 RGBA 元组）。"""
    from PIL import Image, ImageDraw
    w, h = max(1, int(size[0])), max(1, int(size[1]))
    scale = max(2, int(scale))
    W, H = w * scale, h * scale
    R = max(1, int(round(min(float(radius), min(w, h) / 2.0) * scale)))
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if fill is not None:
        frgb = _hex_rgb(fill) if isinstance(fill, str) else tuple(fill)
        fill4 = frgb if len(frgb) == 4 else frgb + (255,)
        d.rounded_rectangle((0, 0, W - 1, H - 1), radius=R, fill=fill4)
    if outline is not None:
        orgb = _hex_rgb(outline) if isinstance(outline, str) else tuple(outline)
        out4 = orgb if len(orgb) == 4 else orgb + (255,)
        d.rounded_rectangle((0, 0, W - 1, H - 1), radius=R, outline=out4,
                            width=max(1, int(round(float(outline_width) * scale))))
    resample = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS
    return img.resize((w, h), resample)


def _pil_card_image(w: int, h: int, radius: int, fill: str, border: str, backdrop_crop=None, outer_bg: str = BG):
    """抗锯齿圆角玻璃卡片：backdrop_crop 为卡片原位裁出的底层极光图，圆角外真实透底。"""
    from PIL import Image, ImageDraw
    w, h = max(4, int(w)), max(4, int(h))
    scale = 2 if w * h > 160000 else (3 if w * h > 24000 else 4)
    W, H = w * scale, h * scale
    R = max(2, int(round(min(float(radius), min(w, h) / 2.0) * scale)))
    if backdrop_crop is not None and backdrop_crop.size == (w, h):
        resample = Image.Resampling.BICUBIC if hasattr(Image, "Resampling") else Image.BICUBIC
        base = backdrop_crop.convert("RGB").resize((W, H), resample)
    else:
        base = Image.new("RGB", (W, H), _hex_rgb(outer_bg))
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), radius=R, fill=255)
    frgb = _hex_rgb(fill)
    base.paste(Image.new("RGB", (W, H), frgb), (0, 0), mask)
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    bw = max(2, int(round(1.15 * scale)))
    brgb = _hex_rgb(border)
    d.rounded_rectangle((0, 0, W - 1, H - 1), radius=R, outline=brgb + (255,), width=bw)
    base = base.convert("RGBA")
    base.alpha_composite(overlay)
    resample = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS
    return base.resize((w, h), resample).convert("RGB")


class RoundedBox(tk.Canvas):
    """抗锯齿圆角玻璃卡片容器，内容放在 .inner Frame 中（Frame 内缩进圆角安全区，不再顶出圆角）。"""

    def __init__(self, master, fill: str, border: str, radius: int = 16, outer_bg: str = BG, **kw):
        super().__init__(master, bg=outer_bg, highlightthickness=0, bd=0, **kw)
        self._fill, self._border, self._radius = fill, border, radius
        self._outer_bg = outer_bg
        self._sheen = _mix_hex(fill, "#BFEAFF", 0.30)
        self._backdrop_pil = None
        self._photo = None
        self._last_key = None
        self._pad = max(3, int(round(0.2929 * max(4, radius) + 1.15)))
        self.inner = tk.Frame(self, bg=fill)
        self._win = self.create_window(self._pad, self._pad, window=self.inner, anchor="nw")
        self.bind("<Configure>", self._redraw)

    def set_backdrop_image(self, pil_img) -> None:
        self._backdrop_pil = pil_img
        self._last_key = None
        try:
            self._redraw()
        except Exception:
            pass

    def set_border(self, color: str) -> None:
        if color != self._border:
            self._border = color
            self._redraw()

    def _redraw(self, _event=None) -> None:
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4 or h < 4:
            return
        px, py = self.winfo_x(), self.winfo_y()
        crop = None
        if self._backdrop_pil is not None:
            try:
                c = self._backdrop_pil.crop((px, py, px + w, py + h))
                if c.size == (w, h):
                    crop = c
            except Exception:
                crop = None
        key = (w, h, self._fill, self._border, self._radius, id(self._backdrop_pil), px, py)
        if key != self._last_key:
            self._last_key = key
            try:
                from PIL import ImageTk
                img = _pil_card_image(w, h, self._radius, self._fill, self._border, crop, self._outer_bg)
                self._photo = ImageTk.PhotoImage(img)
            except Exception:
                self._photo = None
        self.delete("bg")
        if self._photo is not None:
            self.create_image(0, 0, anchor="nw", image=self._photo, tags="bg")
        else:
            r = min(self._radius, w // 2, h // 2)
            self.create_polygon(_round_rect_points(1, 1, w - 1, h - 1, r), smooth=True,
                                splinesteps=24, fill=self._fill, outline=self._border, width=1, tags="bg")
        self.tag_lower("bg")
        pad = self._pad
        self.coords(self._win, pad, pad)
        self.itemconfigure(self._win, width=max(1, w - 2 * pad), height=max(1, h - 2 * pad))


class ProgressBar(tk.Canvas):
    """细圆角进度条：value=None 只画暗轨道，0..1 按比例填充。"""

    def __init__(self, master, bg: str = CARD, fill: str = ACCENT, track: str = BORDER, height: int = 6):
        super().__init__(master, height=height, bg=bg, highlightthickness=0, bd=0)
        self._bg, self._fill, self._track = bg, fill, track
        self._value = None
        self._color = fill
        self.bind("<Configure>", lambda _e: self._draw())

    def set_value(self, value, color=None) -> None:
        value = None if value is None else max(0.0, min(1.0, float(value)))
        color = color or self._fill
        if value == self._value and color == self._color:
            return
        self._value, self._color = value, color
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4 or h < 2:
            return
        r = max(1.0, (h - 2) / 2)
        self.create_polygon(
            _round_rect_points(1, 1, w - 1, h - 1, r), smooth=True, splinesteps=16,
            fill=self._track, outline=self._track,
        )
        if self._value and self._value > 0:
            fw = max(h, 1 + (w - 2) * self._value)
            self.create_polygon(
                _round_rect_points(1, 1, min(w - 1, fw), h - 1, r), smooth=True, splinesteps=16,
                fill=self._color, outline=self._color,
            )


class RoundedButton(tk.Canvas):
    """豆包胶囊风格按钮：PIL 超采样抗锯齿圆角、悬停换底色。"""

    def __init__(self, master, text: str, command, *, height: int = 36, radius: int = 12,
                 fill: str, hover_fill: str, border: str, hover_border: str, fg: str,
                 font: tkfont.Font, outer_bg: str = BG):
        super().__init__(master, height=height, bg=outer_bg, highlightthickness=0, bd=0, cursor="hand2")
        self._text, self._command, self._radius = text, command, radius
        self._fill, self._hover_fill = fill, hover_fill
        self._border, self._hover_border, self._fg, self._font = border, hover_border, fg, font
        self._hover = False
        self._photo = None
        self._last_key = None
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _on_enter(self, _e):
        self._hover = True
        self._redraw()

    def _on_leave(self, _e):
        self._hover = False
        self._redraw()

    def _on_release(self, event):
        if 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height() and self._command:
            self._command()
        self._redraw()

    def _redraw(self):
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        w, h = self.winfo_width(), self.winfo_height()
        self.delete("all")
        if w < 4 or h < 2:
            return
        fill = self._hover_fill if self._hover else self._fill
        border = self._hover_border if self._hover else self._border
        key = (w, h, fill, border, self._radius)
        if key != self._last_key:
            self._last_key = key
            try:
                from PIL import ImageTk
                img = _pil_round_fill((w, h), self._radius, fill, border, 1.15, scale=4 if w * h < 60000 else 3)
                self._photo = ImageTk.PhotoImage(img)
            except Exception:
                self._photo = None
        if self._photo is not None:
            self.create_image(0, 0, anchor="nw", image=self._photo)
        else:
            r = min(self._radius, h // 2, w // 2)
            self.create_polygon(_round_rect_points(1, 1, w - 1, h - 1, r), smooth=True, splinesteps=24,
                                fill=fill, outline=border, width=1)
        self.create_text(w / 2, h / 2, text=self._text, fill=self._fg, font=self._font)

    def set_text(self, text: str, fg: str | None = None) -> None:
        self._text = str(text)
        if fg is not None:
            self._fg = fg
        self._redraw()


VOICE_PS1 = r'''param([string]$OutFile,[string]$StopFile,[string]$Culture="zh-CN")
$ErrorActionPreference = "Stop"
$enc = New-Object System.Text.UTF8Encoding($false)
try {
  Add-Type -AssemblyName System.Speech
  [System.IO.File]::WriteAllText($OutFile, "", $enc)
  $info = New-Object System.Globalization.CultureInfo($Culture)
  $rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine($info)
  $rec.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
  $rec.SetInputToDefaultAudioDevice()
  $rec.InitialSilenceTimeout = [TimeSpan]::FromSeconds(3)
  $rec.BabbleTimeout = [TimeSpan]::FromSeconds(6)
  $rec.EndSilenceTimeout = [TimeSpan]::FromMilliseconds(800)
  while (-not (Test-Path -LiteralPath $StopFile)) {
    $res = $rec.Recognize([TimeSpan]::FromMilliseconds(400))
    if ($null -ne $res -and $res.Text -and $res.Text.Trim().Length -gt 0) {
      [System.IO.File]::AppendAllText($OutFile, $res.Text.Trim() + "`n", $enc)
    }
  }
  $rec.Dispose()
  exit 0
} catch {
  [System.IO.File]::AppendAllText($OutFile, "__VOICE_ERROR__" + $_.Exception.Message + "`n", $enc)
  exit 1
}
'''


class VoiceInputController:
    """Windows 语音输入：本机中文离线听写，边说边返回中间结果并写入输入框，不占 UI 线程。"""

    PRIVACY_KEY = r"Software\Microsoft\Speech_OneCore\Settings\OnlineSpeechPrivacy"

    def __init__(self):
        self.proc = None
        self.active = False
        self.error = ""
        self._pos = 0
        self.partial = ""
        self.final_text = ""
        self.level = -1
        self.device = ""
        self.ready = False
        self.done = False
        self._stopping = False
        base = config_file().parent
        self.script_file = base / "voice_input.ps1"
        self.out_file = base / "voice_input.txt"
        self.stop_file = base / "voice_input.stop"
        self.helper_file = base / "WinRtSpeech.exe"

    @staticmethod
    def powershell_path() -> str:
        if os.name != "nt":
            return ""
        candidate = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        if candidate.is_file():
            return str(candidate)
        return shutil.which("powershell.exe") or ""

    def _helper_source(self) -> Path | None:
        src = resource_path("WinRtSpeech.exe")
        return src if src.is_file() else None

    def _ensure_helper(self) -> Path | None:
        src = self._helper_source()
        if src is None:
            return None
        try:
            self.helper_file.parent.mkdir(parents=True, exist_ok=True)
            need_copy = True
            if self.helper_file.is_file():
                try:
                    need_copy = self.helper_file.stat().st_size != src.stat().st_size or self.helper_file.read_bytes() != src.read_bytes()
                except OSError:
                    need_copy = True
            if need_copy:
                shutil.copy2(src, self.helper_file)
            return self.helper_file
        except OSError:
            return src

    @classmethod
    def needs_privacy_consent(cls) -> bool:
        # 当前使用本机离线听写引擎，不需要“在线语音识别”授权。
        return False

    @classmethod
    def accept_privacy(cls) -> bool:
        if os.name != "nt":
            return True
        try:
            import winreg
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, cls.PRIVACY_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, "HasAccepted", 0, winreg.REG_DWORD, 1)
            return True
        except OSError:
            return False

    @staticmethod
    def friendly_error(raw: str) -> str:
        msg = str(raw or "").strip()
        low = msg.lower()
        if "privacy policy" in low or "privacy" in low:
            return "系统尚未开启语音识别授权：请再次点击“语音输入”并同意开启，或到 Windows 设置 → 隐私和安全性 → 语音 打开“在线语音识别”"
        if "no_culture" in low:
            return "系统未安装中文语音识别语言包，请在 Windows 设置 → 时间和语言 → 语音 中添加“中文(简体)”"
        if "no audio input" in low or "audio input" in low or "microphone" in low or "0x80070490" in low or "no capture" in low:
            return "未找到可用的默认录音设备，请到 Windows 设置 → 系统 → 声音 选择正确的麦克风"
        if "recognize:" in low:
            return "语音识别出错：" + msg.split(":", 1)[-1].strip()
        if msg.startswith("compile:"):
            return "系统中文语音识别组件不可用（" + msg + "）"
        return msg

    def available(self) -> bool:
        if os.name != "nt":
            return False
        if self._helper_source() is not None:
            return True
        return bool(self.powershell_path())

    def _ensure_script(self) -> None:
        self.script_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            old = self.script_file.read_text(encoding="utf-8")
        except OSError:
            old = None
        if old != VOICE_PS1:
            self.script_file.write_text(VOICE_PS1, encoding="utf-8")

    def start(self) -> dict:
        if self.active and self.proc is not None and self.proc.poll() is None:
            return {"ok": True, "already": True}
        if os.name != "nt":
            return {"ok": False, "error": "语音输入仅支持 Windows"}
        try:
            self.out_file.parent.mkdir(parents=True, exist_ok=True)
            try:
                self.stop_file.unlink()
            except OSError:
                pass
            self.out_file.write_text("", encoding="utf-8")
            self._pos = 0
            self.error = ""
            self.partial = ""
            self.final_text = ""
            self.level = -1
            self.device = ""
            self.ready = False
            self.done = False
            self._stopping = False
            kwargs = {
                "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL,
                "creationflags": 0x08000000,  # CREATE_NO_WINDOW
            }
            helper = self._ensure_helper()
            if helper is not None:
                cmd = [str(helper), str(self.out_file), str(self.stop_file), "zh-CN"]
            else:
                ps = self.powershell_path()
                if not ps:
                    return {"ok": False, "error": "未找到 Windows 语音识别组件"}
                self._ensure_script()
                cmd = [
                    ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.script_file),
                    "-OutFile", str(self.out_file), "-StopFile", str(self.stop_file), "-Culture", "zh-CN",
                ]
            self.proc = subprocess.Popen(cmd, **kwargs)
            self.active = True
            return {"ok": True}
        except Exception as exc:
            self.active = False
            self.error = str(exc)
            return {"ok": False, "error": f"启动语音输入失败：{exc}"}

    def is_running(self) -> bool:
        proc = self.proc
        try:
            return bool(proc is not None and proc.poll() is None)
        except Exception:
            return False

    def request_stop(self) -> None:
        """请求识别器收尾：先让当前这句话完成，再由 UI 轮询把最后结果写入输入框。"""
        self._stopping = True
        try:
            self.stop_file.parent.mkdir(parents=True, exist_ok=True)
            self.stop_file.write_text("stop", encoding="utf-8")
        except OSError:
            pass

    def finish_stop(self) -> None:
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                proc.wait(timeout=0.9)
            except Exception:
                try:
                    proc.terminate()
                    proc.wait(timeout=0.4)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        self.proc = None
        self.active = False
        self._stopping = False
        try:
            self.stop_file.unlink()
        except OSError:
            pass

    def stop(self) -> None:
        if self.active:
            self.request_stop()
            proc = self.proc
            if proc is not None and proc.poll() is None:
                try:
                    proc.wait(timeout=0.5)
                except Exception:
                    pass
        self.finish_stop()

    def poll(self) -> dict:
        events = []
        err = ""
        try:
            if self.out_file.exists():
                data = self.out_file.read_bytes()
                if len(data) > self._pos:
                    raw = data[self._pos:]
                    last_nl = raw.rfind(b"\n")
                    if last_nl >= 0:
                        complete = raw[:last_nl + 1]
                        self._pos += len(complete)
                        for raw_line in complete.splitlines():
                            line = raw_line.decode("utf-8", errors="replace").strip()
                            if not line:
                                continue
                            if line.startswith("__VOICE_PARTIAL__"):
                                text = line[len("__VOICE_PARTIAL__"):].strip()
                                if text:
                                    self.partial = text
                                    events.append({"kind": "partial", "text": text})
                            elif line.startswith("__VOICE_FINAL__"):
                                text = line[len("__VOICE_FINAL__"):].strip()
                                if text:
                                    self.final_text = text
                                    self.partial = ""
                                    events.append({"kind": "final", "text": text})
                            elif line.startswith("__VOICE_LEVEL__"):
                                try:
                                    self.level = int(line[len("__VOICE_LEVEL__"):].strip())
                                except ValueError:
                                    pass
                            elif line.startswith("__VOICE_DEVICE__"):
                                self.device = line[len("__VOICE_DEVICE__"):].strip()
                            elif line.startswith("__VOICE_READY__"):
                                self.ready = True
                            elif line.startswith("__VOICE_DONE__"):
                                self.done = True
                            elif line.startswith("__VOICE_ERROR__"):
                                err = self.friendly_error(line[len("__VOICE_ERROR__"):].strip())
                            else:
                                # 兼容旧版纯文本输出
                                self.final_text = line
                                self.partial = ""
                                events.append({"kind": "final", "text": line})
        except Exception as exc:
            err = str(exc)
        running = self.is_running()
        if self.active and not running and not self._stopping and not self.done and not err:
            err = "语音识别组件已退出"
        if self.active and not running:
            self.active = False
        if err:
            self.error = err
        return {
            "events": events,
            "partial": self.partial,
            "final_text": self.final_text,
            "active": self.active,
            "running": running,
            "error": err or self.error,
            "level": self.level,
            "device": self.device,
            "ready": self.ready,
            "done": self.done,
        }


class SlimScrollbar(tk.Canvas):
    """细长圆角滚动条，观感接近豆包侧栏滚动条。"""

    def __init__(self, master, command, bg: str, width: int = 8):
        super().__init__(master, width=width, bg=bg, highlightthickness=0, bd=0)
        self._command = command
        self._first, self._last = 0.0, 1.0
        self._drag = None
        self._hover = False
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", self._release)

    def set(self, first, last):
        try:
            self._first, self._last = float(first), float(last)
        except (TypeError, ValueError):
            return
        self._draw()

    def _geometry(self):
        h = max(1, self.winfo_height())
        if self._last - self._first >= 0.999:
            return None
        top, bottom = int(self._first * h), int(self._last * h)
        min_h = 26
        if bottom - top < min_h:
            mid = (top + bottom) // 2
            top = max(0, mid - min_h // 2)
            bottom = min(h, top + min_h)
            top = max(0, bottom - min_h)
        return top, bottom

    def _draw(self):
        self.delete("all")
        g = self._geometry()
        if not g:
            return
        top, bottom = g
        w = self.winfo_width()
        color = "#3E6178" if self._hover else "#223A4D"
        r = max(1, min(w // 2 - 1, (bottom - top) // 2))
        self.create_polygon(
            _round_rect_points(1, top + 1, w - 1, bottom - 1, r), smooth=True, splinesteps=12,
            fill=color, outline=color,
        )

    def _enter(self, _e):
        self._hover = True
        self._draw()

    def _leave(self, _e):
        self._hover = False
        self._draw()

    def _press(self, e):
        g = self._geometry()
        if not g:
            return
        top, bottom = g
        if top <= e.y <= bottom:
            self._drag = (e.y, self._first, self._last)
        else:
            self._command("scroll", 1 if e.y > bottom else -1, "pages")

    def _motion(self, e):
        if not self._drag:
            return
        start_y, first, last = self._drag
        h = max(1, self.winfo_height())
        delta = (e.y - start_y) / h
        frac = max(0.0, min(1.0 - (last - first), first + delta))
        self._command("moveto", frac)

    def _release(self, _e):
        self._drag = None


# ---------------------------------------------------------------- 主窗口
SIDE_SKILLS_DIR = base_dir() / "side_skills"


def ensure_side_skills() -> Path:
    """内置技能目录：优先用同目录 side_skills；打包版首次运行/版本升级时从 exe 内部同步释放。"""
    ext = base_dir() / "side_skills"
    bundled = resource_path("side_skills")
    if ext.is_dir():
        if bundled.is_dir() and bundled.resolve() != ext.resolve():
            try:
                bver = (bundled / "skills_version.txt").read_text(encoding="utf-8").strip()
            except OSError:
                bver = ""
            try:
                ever = (ext / "skills_version.txt").read_text(encoding="utf-8").strip()
            except OSError:
                ever = ""
            if bver and bver != ever:
                try:
                    shutil.copytree(bundled, ext, dirs_exist_ok=True)
                    (ext / "skills_version.txt").write_text(bver, encoding="utf-8")
                except Exception:
                    pass
        return ext
    if bundled.is_dir() and bundled != ext:
        try:
            if ext.exists():
                shutil.rmtree(ext, ignore_errors=True)
            shutil.copytree(bundled, ext)
            if ext.is_dir():
                return ext
        except Exception:
            return bundled
    return ext if ext.is_dir() else bundled
SKILL_GROUPS = [
    ("potato", "Potato", "Potato"),
    ("matt", "Matt Pocock", "Matt"),
    ("addy", "Addy Osmani", "Addy"),
    ("superpowers", "Superpowers", "Superpowers"),
    ("ponytail", "Ponytail", "Ponytail"),
    ("data", "数据分析", "Data"),
    ("video", "视频制作", "Video"),
    ("uiux", "UI 设计", "UIUX"),
]
SKILL_PREFERRED = {
    "potato": [
        "poteto-mode", "poteto-help", "setup-pstack", "sharpen", "in-your-own-words",
        "reframe", "interrogate", "show-me-your-work", "reflect", "correct", "why", "how",
    ],
    "matt": [
        "ask-matt", "setup-matt-pocock-skills", "grill-me", "grill-with-docs", "grilling",
        "to-spec", "to-tickets", "implement", "implement-spec", "code-review",
        "diagnosing-bugs", "tdd", "triage", "wayfinder",
    ],
    "addy": [
        "using-agent-skills", "idea-refine", "spec-driven-development", "planning-and-task-breakdown",
        "incremental-implementation", "code-review-and-quality", "debugging-and-error-recovery",
        "test-driven-development", "code-simplification", "security-and-hardening",
        "performance-optimization", "browser-testing-with-devtools",
    ],
    "superpowers": [
        "using-superpowers", "brainstorming", "writing-plans", "executing-plans",
        "systematic-debugging", "test-driven-development", "requesting-code-review",
        "verification-before-completion", "subagent-driven-development",
    ],
    "ponytail": [
        "ponytail", "ponytail-audit", "ponytail-review", "ponytail-debt",
        "ponytail-task-to-pr", "ponytail-gain", "ponytail-help",
    ],
    "data": [
        "programmatic-eda", "exploratory-data-analysis", "data-quality-audit", "statistical-analysis",
        "sql-review", "business-metrics-calculator", "metric-movement-explainer", "funnel-analysis",
        "cohort-analysis", "ab-test-analysis", "experiment-design", "segmentation-analysis",
        "time-series-analysis", "metric-reconciliation", "visualization-builder", "scientific-visualization",
        "dashboard-specification", "data-storytelling", "analysis-qa", "analysis-planning",
    ],
    "video": [
        "ffmpeg-skill", "video-editing-router", "video-planning", "ffmpeg-essentials",
        "captions-subtitles", "voiceover-tts", "audio-mixing", "vertical-shorts",
        "platform-export", "motion-design-craft", "video-qa", "remotion-programmatic-video",
        "hyperframes-html-video", "moviepy-python-video", "manim-technical-animation",
        "threejs-video-scenes", "motion-canvas-video", "thumbnails", "screen-recording-demos",
        "desktop-video-editing", "video-footage-sourcing", "rembg-background-cutouts",
        "comfyui-ai-video", "blender-video-production", "demucs-stem-separation",
        "audiocraft-audio-generation", "tonejs-programmatic-audio",
    ],
    "uiux": [
        "doubao-ui-design", "impeccable", "liquid-glass", "apple-design", "emil-design-eng",
        "ui-ux-pro-max", "design-system", "design", "ui-styling", "brand", "hallmark", "unslop",
        "awesome-design-md", "google-design-md", "design-md", "extract-design-md", "taste-design",
        "ui-prototype", "vurkis-change-audit", "break-ui", "fix-layout-shift", "gestures",
        "learn-taste", "mobile-native", "pick-ui-library", "modern-web-guidance", "shadcn-ui",
        "doubao-coding-develop-frontend-features", "doubao-visualization", "doubao-rta-visualization",
        "html", "doubao-creative-design", "doubao-visual-creative", "animate", "animation-performance",
        "improve-animations", "review-animations", "interrupt-ui", "remove-animations",
        "find-animation-opportunities", "animation-vocabulary", "choreograph", "animate-expo",
        "banner-design", "slides", "ask-sonner", "a11y-debugging", "debug-optimize-lcp",
        "inspect-in-devtools", "gemini-frontend-design", "generate-design", "code-to-design",
        "manage-design-system", "extract-static-html", "nano-banana-parallax", "react-components",
        "react-native", "react-vite-dashboard", "site-md", "stitch-loop", "upload-to-stitch",
        "enhance-prompt",
    ],
}


def _skill_frontmatter(text: str) -> dict:
    meta = {}
    m = re.match(r"^\ufeff?---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", text, re.S)
    if not m:
        return meta
    lines = m.group(1).splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if ":" not in line or line[:1] in (" ", "\t"):
            continue
        k, v = line.split(":", 1)
        k = k.strip()
        v = v.strip()
        if k not in ("name", "description") or k in meta:
            continue
        if v in (">", "|", ">-", "|-", ">+", "|+"):
            block = []
            while i < len(lines) and (not lines[i].strip() or lines[i][:1] in (" ", "\t")):
                if lines[i].strip():
                    block.append(lines[i].strip())
                i += 1
            meta[k] = ((" " if v.startswith(">") else "\n").join(block)).strip()
        else:
            meta[k] = v.strip('"').strip("'")
    return meta


def load_side_skills(root: Path | None = None) -> list[dict]:
    """扫描 side_skills/<作者>/**/SKILL.md，返回可用技能列表。"""
    root = root or ensure_side_skills()
    out = []
    for group_key, group_label, short_group in SKILL_GROUPS:
        gdir = root / group_key
        if not gdir.is_dir():
            continue
        for fp in sorted(gdir.rglob("SKILL.md")):
            try:
                text = fp.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            meta = _skill_frontmatter(text[:6000])
            name = (meta.get("name") or fp.parent.name).strip()
            desc = re.sub(r"\s+", " ", meta.get("description") or "").strip()
            out.append({
                "id": f"{group_key}:{fp.parent.name}",
                "name": name,
                "folder": fp.parent.name,
                "desc": desc,
                "group": group_key,
                "group_label": group_label,
                "short_group": short_group,
                "path": str(fp.resolve()),
            })
    order = {g[0]: i for i, g in enumerate(SKILL_GROUPS)}
    def _sort_key(sk):
        pref = SKILL_PREFERRED.get(sk["group"], [])
        nm = sk["folder"].lower()
        try:
            pi = pref.index(nm)
        except ValueError:
            pi = len(pref)
        return (order.get(sk["group"], 9), 0 if pi < len(pref) else 1, pi, nm)
    out.sort(key=_sort_key)
    return out


# 自审需求后自动路由：按作者:目录名配置中英文意图关键词（可在工具里继续扩充）
SKILL_ROUTING_HINTS = {
    # ---- Potato（pstack） ----
    "potato:poteto-mode": ["poteto", "pstack", "严谨", "严格", "工程规范", "高质量", "深度完成", "完整实现", "代码质量", "最佳实践", "认真做"],
    "potato:sharpen": ["深化需求", "细化需求", "梳理需求", "完善需求", "需求不够", "补充需求", "需求写清", "验收标准", "需求深化", "明确需求", "改写提示"],
    "potato:in-your-own-words": ["复述", "你自己的话", "用自己的话", "确认目标", "理解目标", "我的目标", "重述", "in your own words"],
    "potato:interrogate": ["对抗性审查", "挑战假设", "压力测试方案", "反问", "质疑方案", "多模型评审", "interrogate"],
    "potato:reframe": ["换个角度", "换视角", "重新定义", "重新表述", "专家词", "术语表达", "reframe"],
    "potato:show-me-your-work": ["自述过程", "自述每一步", "展示过程", "展示每一步", "每一步操作", "证明给我看", "自证", "决策记录", "过程记录", "show me your work"],
    "potato:reflect": ["复盘", "反思", "总结教训", "经验教训", "沉淀经验"],
    "potato:correct": ["纠正", "纠偏", "反复犯错", "重复犯错", "总是犯", "避免同类错误"],
    "potato:why": ["为什么", "原因是什么", "根因", "为何", "设计取舍"],
    "potato:how": ["怎么工作", "如何工作", "怎么实现", "如何实现", "怎么运作", "如何运作", "怎么运行", "如何运行", "实现原理", "工作原理", "原理介绍", "软件原理", "代码讲解", "梳理逻辑", "调用链", "代码走查"],
    "potato:poteto-help": ["pstack怎么用", "pstack帮助", "poteto怎么用", "pstack介绍"],
    "potato:setup-pstack": ["安装pstack", "配置pstack", "pstack设置"],
    "potato:swarm": ["并行", "多智能体", "多agent", "多子agent", "多个agent", "同时执行", "分头处理", "swarm"],
    "potato:architect": ["架构设计", "系统架构", "模块结构", "接口设计", "架构方案", "先设计类型"],
    "potato:arena": ["方案对比", "候选方案", "多种方案", "擂台", "比一比", "择优方案"],
    "potato:blast-radius": ["影响范围", "会影响什么", "改动风险", "回归范围", "爆炸半径", "blast radius"],
    "potato:benchmark-checklist": ["性能测试", "基准测试", "benchmark", "测速", "性能数据", "压测"],
    "potato:automate-me": ["automate me", "自动化我", "创建我的模式", "更新我的模式", "捕获偏好", "工作习惯", "我的模式", "我的-mode"],
    "potato:statechart": ["状态机", "状态图", "statechart", "形式化验证", "tla+"],
    "potato:tdd": ["tdd", "测试驱动", "先写测试", "失败测试", "回归测试"],
    "potato:teach": ["教我", "讲解", "带我学", "教学", "讲明白", "教会我"],
    "potato:technical-writing": ["技术文档", "技术写作", "说明文档", "文档规范", "write the docs", "readme", "接口文档", "api文档", "产品文档", "使用文档", "操作手册", "文档更新", "写文档", "编写文档"],
    "potato:typescript-best-practices": ["typescript", "ts最佳实践", ".tsx", ".ts"],
    "potato:unslop": ["去ai味", "ai味", "像人写", "太模板", "不要模板", "润色", "文案自然", "人感", "unslop"],
    "potato:no-prose": ["不要废话", "只给结论", "别解释", "少说废话"],
    "potato:no-comments": ["不要注释", "删注释", "清理注释", "无注释"],
    "potato:recall": ["回忆", "之前聊过", "之前做过", "历史记录", "翻聊天记录", "recall"],
    "potato:ketchup": ["同步进度", "我错过了什么", "刚才发生了什么", "帮我跟上", "更新进展", "ketchup"],
    "potato:figure-it-out": ["自己想办法", "摸清楚", "探索方案", "复杂迁移", "大改造", "搞定它"],
    "potato:principle-fix-root-causes": ["治本", "从根上解决", "根因修复", "根因解决"],
    "potato:principle-subtract-before-you-add": ["做减法", "删繁就简", "先删后加", "精简方案", "减法优先"],
    "potato:principle-prove-it-works": ["证明能跑", "跑通验证", "可验证", "实测", "真实验证", "证明有效"],
    "potato:principle-guard-the-context-window": ["上下文窗口", "上下文太长", "压缩上下文", "省上下文"],
    "potato:principle-exhaust-the-design-space": ["方案空间", "穷举方案", "设计空间", "多方案探索"],
    "potato:principle-outcome-oriented-execution": ["结果导向", "只看结果", "交付结果"],
    "potato:principle-boundary-discipline": ["边界校验", "入参校验", "边界处理"],
    "potato:principle-make-operations-idempotent": ["幂等", "可重试", "重复执行安全"],
    "potato:principle-separate-before-serializing-shared-state": ["共享状态", "并发写", "竞态"],
    "potato:principle-type-system-discipline": ["类型系统", "类型设计", "函数签名"],
    # ---- Matt Pocock ----
    "matt:ask-matt": ["用哪个技能", "用什么技能", "选哪个skill", "哪个技能", "该用哪个", "技能选择", "不知道用什么", "skill推荐", "ask-matt"],
    "matt:grill-me": ["拷问我", "盘问我", "问我问题", "追问需求", "grill me", "压力测试方案", "挑战计划", "拷问方案"],
    "matt:grill-with-docs": ["按文档拷问", "结合文档拷问", "边拷问边写文档", "adr", "glossary", "grill-with-docs"],
    "matt:grilling": ["拷问计划", "拷问决策", "深挖方案", "逼问", "stress-test thinking"],
    "matt:to-spec": ["写spec", "规格文档", "需求规格", "整理成规格", "转成spec", "to-spec", "需求文档", "prd", "规格说明"],
    "matt:to-tickets": ["拆工单", "拆任务", "拆分任务", "拆成任务", "tickets", "工单", "任务清单", "里程碑", "to-tickets"],
    "matt:implement": ["实现功能", "开始实现", "写代码实现", "开发功能", "落地实现", "写代码", "实现这个", "代码实现", "帮我实现", "功能开发", "写一个功能", "实现一个功能", "开发新功能", "实现需求"],
    "matt:implement-spec": ["按规格实现", "照spec实现", "按spec实现", "按照方案实现"],
    "matt:code-review": ["代码审查", "代码评审", "review代码", "审查代码", "评审代码", "检查代码", "代码审查一下", "审查一下", "审查这段", "评审一下", "审查", "评审", "cr一下", "code review"],
    "matt:diagnosing-bugs": ["排查bug", "修复bug", "修bug", "bug", "故障", "报错", "崩溃", "闪退", "不工作", "没反应", "异常", "调试", "debug", "定位问题", "性能回归", "卡死", "失败原因"],
    "matt:tdd": ["tdd", "测试驱动", "单元测试", "写测试", "红绿重构", "测试先行", "test-first"],
    "matt:triage": ["分诊", "整理issue", "问题分类", "处理issue", "外部pr", "排查工单"],
    "matt:research": ["调研", "查资料", "研究一下", "资料来源", "文献", "一手资料", "research"],
    "matt:prototype": ["原型", "demo", "概念验证", "快速做个", "先试试看", "prototype"],
    "matt:retro": ["复盘会", "总结这次", "会话复盘", "retro", "回顾这次"],
    "matt:pr": ["提pr", "写pr", "pull request", "pr描述", "合并请求", "pr正文"],
    "matt:wizard": ["配置向导", "一步步引导", "交互向导", "帮我配置环境", "wizard"],
    "matt:wait-what": ["没听懂", "什么意思", "没看明白", "重讲", "wait what", "讲清楚点"],
    "matt:teach": ["教我学", "学习计划", "教我", "带我学", "teach me"],
    "matt:handoff": ["交接文档", "交给另一个agent", "交接给", "handoff", "转交"],
    "matt:writing-for-agents": ["给agent写", "agent规则", "agent文档", "agents.md", "claude.md", "写skill", "技能文档"],
    "matt:writing-beats": ["写作素材", "整理素材", "叙事", "文章结构", "writing beats"],
    "matt:writing-fragments": ["碎片素材", "随手记", "收集灵感", "writing fragments"],
    "matt:writing-shape": ["写文章", "写一篇", "文案", "写作", "改写文章", "长文", "writing shape"],
    "matt:software-factory": ["软件工厂", "自动化流水线", "流水线设计", "software factory"],
    "matt:improve-codebase-architecture": ["重构架构", "代码架构优化", "模块拆分", "解耦", "代码腐化", "架构改进"],
    "matt:codebase-design": ["模块设计", "深模块", "代码设计", "module interface"],
    "matt:domain-modeling": ["领域模型", "统一术语", "术语表", "glossary", "领域术语"],
    "matt:setup-matt-pocock-skills": ["安装matt", "配置matt", "matt技能设置", "setup matt"],
    "matt:claude-handoff": ["后台agent", "新开agent接手", "交给后台", "claude handoff"],
    "matt:loop-me": ["工作流规格", "自动化工作流规格", "loop me"],
    "matt:perfect-docs": ["文档站", "文档完善", "文档结构", "quick start", "perfect docs"],
    "matt:git-guardrails-claude-code": ["git钩子", "防止误删", "git保护", "禁止强推", "git guardrails"],
    "matt:migrate-to-shoehorn": ["shoehorn", "类型断言迁移"],
    "matt:scaffold-exercises": ["练习题", "练习目录", "教学练习", "scaffold exercises"],
    "matt:ea": ["执行助理", "记住上下文", "我的助理", "executive assistant"],
    "matt:to-questionnaire": ["问卷", "需求问卷", "让别人填", "收集问题", "questionnaire"],
    "matt:wayfinder": ["大项目规划", "超大任务", "多session", "决策地图", "长期计划", "路线图", "wayfinder"],
    "matt:setup-ts-deep-modules": ["依赖检查", "dependency-cruiser", "ts深模块"],
    # ---- Addy Osmani（agent-skills）----
    "addy:accessibility-engineering": ["无障碍", "可访问性", "a11y", "wcag", "屏幕阅读器"],
    "addy:api-and-interface-design": ["api设计", "接口设计", "接口契约", "openapi", "接入网络", "网络接口", "外部接口", "第三方接口", "接口集成"],
    "addy:browser-testing-with-devtools": ["浏览器测试", "devtools", "浏览器调试"],
    "addy:ci-cd-and-automation": ["ci/cd", "ci流水线", "持续集成", "持续部署", "github actions"],
    "addy:code-simplification": ["简化代码", "精简代码", "代码简化", "减少复杂度"],
    "addy:context-engineering": ["上下文工程", "context engineering", "上下文管理"],
    "addy:documentation-and-adrs": ["架构决策记录", "adr", "文档记录"],
    "addy:deprecation-and-migration": ["废弃迁移", "平滑迁移", "迁移旧api", "弃用旧接口"],
    "addy:idea-refine": ["打磨想法", "完善点子", "优化想法", "点子打磨"],
    "addy:observability-and-instrumentation": ["可观测性", "链路追踪", "tracing", "指标埋点"],
    "addy:performance-optimization": ["性能优化", "优化性能", "性能调优", "降低延迟"],
    "addy:security-and-hardening": ["安全加固", "安全审计", "漏洞修复", "安全基线"],
    "addy:shipping-and-launch": ["上线清单", "发布检查", "上线检查", "发布流程"],
    "addy:spec-driven-development": ["规范驱动", "spec driven", "先规格后实现"],
    "addy:git-workflow-and-versioning": ["git工作流", "分支策略", "版本管理", "commit规范"],
    "addy:using-agent-skills": ["agent技能怎么用", "skills怎么用", "技能使用说明"],
    "addy:constraint-driven-development": ["约束驱动", "约束优先"],
    "addy:source-driven-development": ["源码驱动", "source driven"],
    "addy:frontend-ui-engineering": ["前端工程", "前端实现"],
    "addy:planning-and-task-breakdown": ["拆解执行计划", "实施拆解"],
    "addy:incremental-implementation": ["增量实现", "小步实现", "小步迭代"],
    "addy:interview-me": ["采访我", "需求访谈", "用户访谈"],
    "addy:doubt-driven-development": ["怀疑驱动", "doubt driven"],
    # ---- Superpowers ----
    "superpowers:brainstorming": ["头脑风暴", "方案脑暴"],
    "superpowers:writing-plans": ["写实施计划", "实施方案计划"],
    "superpowers:executing-plans": ["执行计划", "按计划执行"],
    "superpowers:systematic-debugging": ["系统化调试", "系统排查"],
    "superpowers:using-git-worktrees": ["worktree", "git工作树", "并行工作树"],
    "superpowers:verification-before-completion": ["完成前验证", "验收前验证"],
    "superpowers:finishing-a-development-branch": ["收尾分支", "开发分支收尾"],
    "superpowers:receiving-code-review": ["接收评审意见"],
    "superpowers:dispatching-parallel-agents": ["派发并行代理"],
    "superpowers:subagent-driven-development": ["子代理驱动"],
    "superpowers:using-superpowers": ["superpowers怎么用"],
    "superpowers:diagnosing-superpowers": ["排查superpowers"],
    # ---- Ponytail ----
    "ponytail:ponytail": ["马尾辫", "ponytail", "老油条", "最少代码", "六层拷问", "极简实现"],
    "ponytail:ponytail-audit": ["臃肿审计", "冗余审计"],
    "ponytail:ponytail-debt": ["技术债", "技术债务"],
    "ponytail:ponytail-gain": ["精简收益", "代码瘦身收益"],
    "ponytail:ponytail-help": ["ponytail怎么用"],
    "ponytail:ponytail-task-to-pr": ["任务到pr", "task to pr", "小任务交付"],
    # ---- UI 设计（豆包官方 / 社区 UI / 动效 / VURKIS）----
    "uiux:ui-ux-pro-max": ["ui设计", "ui/ux", "界面设计", "配色方案", "选风格", "设计风格", "网页设计", "应用界面"],
    "uiux:design-system": ["设计系统", "design system", "设计规范", "设计token", "组件库规范", "token架构"],
    "uiux:design": ["视觉设计", "品牌设计", "logo设计", "图标设计", "海报设计", "海报", "poster", "封面设计", "做一张图"],
    "uiux:ui-styling": ["ui样式", "样式指南", "shadcn", "组件样式", "主题样式"],
    "uiux:brand": ["品牌规范", "品牌指南", "品牌视觉", "品牌色", "品牌识别"],
    "uiux:banner-design": ["banner设计", "横幅设计", "广告图设计"],
    "uiux:slides": ["html幻灯片", "html 幻灯片", "网页幻灯片", "chart.js幻灯片", "chart.js 幻灯片", "html演示文稿", "html 演示文稿", "网页演示文稿", "幻灯片设计", "演示文稿设计", "ppt设计", "slide设计"],
    "uiux:doubao-ui-design": ["ui设计", "界面设计", "ui改版", "界面改版", "改版设计", "官网设计", "landing page", "landing", "dashboard", "后台界面", "b端后台", "app界面", "小程序界面", "h5设计", "h5活动页", "活动页设计", "活动页", "做网页", "做一个网页", "网页设计", "制作网页", "网页制作", "网页界面", "网站设计", "网站首页", "官网首页", "生成一个网站", "生成网站", "数据大屏", "设计展板", "可运行原型", "界面还原", "页面改版", "视觉改版", "页面设计", "页面重新设计", "网页重新设计", "界面重新设计", "重新设计网页", "重新设计界面", "重新设计页面"],
    "uiux:impeccable": ["impeccable", "ui打磨", "ui 打磨", "界面打磨", "ui审查", "ui 审查", "界面审查", "前端审查", "设计审计", "设计审查", "craft-floor", "audit.native", "精致度", "ui audit", "design audit", "ui自审", "ui 自审", "界面自审", "逐页自审", "细节打磨", "界面评审", "ui 评审", "间距检查", "页面间距", "界面间距", "界面的间距", "字距检查", "字号检查", "字体检查", "字体大小检查", "排版检查", "间距统一", "文字间距", "组件间距", "字与框间距", "字与框的间距", "字体间距", "页面字距", "界面字距", "ui字距", "ui 字距", "界面的字距", "界面行距", "页面行距", "ui行距", "ui 行距", "界面的行距", "界面字号", "页面字号", "ui字号", "ui 字号", "界面的字号", "界面字体", "页面字体", "ui字体", "ui 字体", "界面的字体", "软件字距", "软件字号", "软件字体大小", "ui字体大小", "ui 字体大小", "ui的字体大小", "间距字距", "字距和字体", "字距和字号", "字距和行距", "字号和间距", "字体和间距", "字体大小和间距", "界面排版", "页面排版", "ui排版", "ui 排版", "界面排版检查", "typography audit", "typography review", "ui typography", "frontend typography", "spacing audit", "spacing check", "font-size audit", "font-size check", "letter-spacing check", "kerning check"],
    "uiux:liquid-glass": ["liquid-glass", "liquid glass", "液态玻璃", "glassmorphism", "玻璃拟态", "毛玻璃ui", "glass effect", "液态玻璃spec", "冰瓷glass", "fluidglass", "液态玻璃设计"],
    "uiux:apple-design": ["apple-design", "apple design", "苹果设计", "苹果界面", "apple风格", "流体动效", "物理动效", "手势界面", "弹簧动效", "ios设计", "macos设计"],
    "uiux:emil-design-eng": ["emil-design-eng", "emilkowalski", "emil", "设计工程", "微交互", "交互细节", "组件细节", "ui细节", "界面细节", "invisible details"],
    "uiux:hallmark": ["hallmark", "网站设计", "新页面设计", "网页改版", "页面设计感", "不像模板", "设计感网站", "网页设计感", "网站设计感", "网页做得更有设计感", "页面做得更有设计感", "界面做得更有设计感"],
    "uiux:unslop": ["unslop", "ui去ai味", "去ai味ui", "界面去ai味", "界面去掉ai味", "界面去除ai味", "界面ai味", "网页去ai味", "页面去ai味", "网站去ai味", "ai味ui", "ai味界面", "ai感界面", "界面太ai", "界面像ai", "网页像ai", "ui像ai", "界面太模板", "网页太丑", "界面太丑", "ui太丑", "界面没设计感", "界面设计感差", "ui设计感差", "重做界面", "vibecoded", "去ai味", "ai味"],
    "uiux:awesome-design-md": ["awesome-design-md", "design.md库", "品牌设计规范库", "品牌设计语言", "照着品牌", "134个品牌", "品牌风格库"],
    "uiux:google-design-md": ["google-design-md", "google design.md", "atmospheric-glass", "design.md规范", "design.md格式", "design.md lint"],
    "uiux:design-md": ["design.md", "生成design.md", "design.md文件", "design.md模板"],
    "uiux:extract-design-md": ["extract-design-md", "提取design.md", "从stitch提取", "提取设计规范", "生成design.md规范"],
    "uiux:taste-design": ["taste-design", "taste skill", "页面品味", "有品位", "高级感界面", "anti-generic", "高品味设计", "页面设计比较有品位感"],
    "uiux:ui-prototype": ["ui-prototype", "ui多方案", "多方案ui", "界面多方案", "多版本ui", "视觉选择器", "ui prototype", "多个ui版本", "多个 ui 版本", "ui版本", "多个ui方案", "ui变体", "原型方案", "ui原型", "多版本界面"],
    "uiux:vurkis-change-audit": ["vurkis-change-audit", "vurkis界面", "vurkis 界面", "vurkis ui", "vurkis改动", "vurkis 改动", "vurkis自审", "vurkis 自审", "vurkis hud", "vurkis icc", "vurkis内存整理", "vurkis远程控制", "vurkis界面改动", "vurkis界面改版", "vurkis验收", "vurkis概念版界面", "vurkis 概念版界面", "vurkis概念版 界面", "vurkis 概念版 界面", "vurkis概念版改版", "vurkis 概念版改版", "vurkis概念版页面", "vurkis 概念版页面", "vurkis概念版dlss", "vurkis 概念版dlss", "vurkis概念版 hud", "vurkis概念版 icc", "vurkis概念版内存整理", "vurkis概念版远程控制"],
    "uiux:break-ui": ["break-ui", "ui压力测试", "极端数据测试", "长文本溢出", "界面边界测试", "破坏性测试ui", "边界ui"],
    "uiux:fix-layout-shift": ["fix-layout-shift", "布局偏移", "cls指标", "页面跳动", "内容跳动", "layout shift", "页面抖动", "元素抖动"],
    "uiux:gestures": ["gestures", "拖拽手势", "滑动手势", "底部抽屉", "手势交互", "拖拽交互", "swipe", "sheet交互"],
    "uiux:learn-taste": ["learn-taste", "设计品味", "设计纠正", "品味规则", "设计偏好沉淀", "审美规则"],
    "uiux:mobile-native": ["mobile-native", "移动端原生感", "手机端体验", "手机网页体验", "原生感", "移动端适配", "手机端ui"],
    "uiux:pick-ui-library": ["pick-ui-library", "ui库选择", "选组件库", "挑选组件库", "前端组件库推荐"],
    "uiux:modern-web-guidance": ["modern-web-guidance", "现代web", "html/css最佳实践", "css新特性", "view transitions", "容器查询", "滚动驱动动画", "anchor positioning"],
    "uiux:shadcn-ui": ["shadcn-ui", "shadcn/ui", "shadcn ui", "shadcn组件", "shadcn/ui组件"],
    "uiux:doubao-coding-develop-frontend-features": ["doubao-coding-develop-frontend-features", "前端功能开发", "实现前端功能", "新增页面", "前端界面实现", "改页面样式", "页面组件开发", "前端组件开发", "登录页", "登录页面", "设置页", "刷新按钮", "侧边栏", "加个按钮", "新页面", "表单", "弹窗", "页面布局", "改样式"],
    "uiux:doubao-visualization": ["doubao-visualization", "数据可视化", "图表", "信息图", "流程图", "架构图", "关系图", "时间线", "图解", "echarts"],
    "uiux:doubao-rta-visualization": ["doubao-rta-visualization", "内嵌可视化", "交互图表", "参数交互", "html图解", "动态图解", "rta可视化"],
    "uiux:html": ["html页面", "静态网页", "单页html", "网页原型", "html原型", "活动页html", "h5页面", "html文件"],
    "uiux:doubao-creative-design": ["doubao-creative-design", "ui配图", "界面配图", "生成配图", "视觉创作", "做配图", "插画", "配图设计", "电商视觉", "修图", "扩图", "图片风格转换", "图片的风格转换", "照片风格转换", "照片的风格转换", "图像风格转换", "图像的风格转换"],
    "uiux:doubao-visual-creative": ["doubao-visual-creative", "品牌视觉企划", "视觉企划", "品牌视觉方案", "活动主视觉", "品牌物料", "视觉ip", "文旅ip"],
    "uiux:animate": ["animate", "界面动画", "ui动画", "ui动效", "交互动效", "交互动画", "微动画", "界面动画节奏", "ui动画节奏", "ui 动画节奏", "页面动效节奏"],
    "uiux:animate-expo": ["animate-expo", "expo动画", "react native动画"],
    "uiux:animation-performance": ["animation-performance", "动画性能", "掉帧", "动画卡顿", "帧率预算", "动画流畅度", "帧预算"],
    "uiux:animation-vocabulary": ["animation-vocabulary", "动画术语", "动效叫什么", "效果叫什么", "动画词汇"],
    "uiux:choreograph": ["choreograph", "编排动画", "多元素动画", "动画编排", "动画编排顺序"],
    "uiux:find-animation-opportunities": ["find-animation-opportunities", "哪里需要动画", "动效机会", "缺少动效", "该加动画"],
    "uiux:improve-animations": ["improve-animations", "改善动画", "优化动效", "动画审查", "动效优化", "动画改进"],
    "uiux:interrupt-ui": ["interrupt-ui", "动画打断", "可打断动画", "中断动画", "动画不响应"],
    "uiux:remove-animations": ["remove-animations", "去掉动画", "删除动画", "减少动效", "移除动画"],
    "uiux:review-animations": ["review-animations", "审查动画", "动画评审", "动效评审"],
    "uiux:ask-sonner": ["ask-sonner", "sonner", "toast组件", "toast提示", "toast库"],
    "uiux:a11y-debugging": ["a11y-debugging", "无障碍检查", "无障碍审计", "可访问性检查", "可访问性审计", "a11y调试"],
    "uiux:debug-optimize-lcp": ["debug-optimize-lcp", "lcp", "首屏加载", "largest contentful paint", "首屏性能"],
    "uiux:inspect-in-devtools": ["inspect-in-devtools", "devtools审查", "devtools检查", "浏览器ui审查", "开发者工具检查", "ui/ux review"],
    "uiux:gemini-frontend-design": ["gemini-frontend-design", "gemini前端", "gemini前端设计", "重做网站"],
    "uiux:generate-design": ["generate-design", "stitch生成设计", "stitch设计"],
    "uiux:code-to-design": ["code-to-design", "代码转设计", "从代码提取设计"],
    "uiux:manage-design-system": ["manage-design-system", "管理设计系统", "维护设计系统"],
    "uiux:extract-static-html": ["extract-static-html", "提取静态html", "保存为静态html", "静态html快照"],
    "uiux:nano-banana-parallax": ["nano-banana-parallax", "视差滚动", "视差效果", "视差动效"],
    "uiux:react-components": ["react-components", "stitch组件", "react组件生成"],
    "uiux:react-native": ["react-native", "react native界面", "stitch react native"],
    "uiux:react-vite-dashboard": ["react-vite-dashboard", "stitch转仪表盘", "react vite dashboard", "react看板", "react 看板", "react仪表盘", "react 仪表盘"],
    "uiux:site-md": ["site-md", "site.md", "站点宪法", "stitch站点"],
    "uiux:stitch-loop": ["stitch-loop", "stitch构建循环", "stitch loop"],
    "uiux:upload-to-stitch": ["upload-to-stitch", "上传到stitch", "上传design到stitch"],
    "uiux:enhance-prompt": ["enhance-prompt", "ui提示词优化", "界面提示词", "优化ui描述"],
    # ---- 数据分析：K-Dense 科学数据分析（62k★, MIT） ----
    "data:exploratory-data-analysis": ["探索性数据分析", "eda", "科学数据", "hdf5", "fasta", "fastq", "数据集画像", "缺失值审计", "数据探索"],
    "data:statistical-analysis": ["统计显著性", "显著性检验", "统计检验", "统计分析", "假设检验", "t检验", "方差分析", "回归分析", "卡方检验", "相关性检验", "效应量", "贝叶斯分析", "p值", "显著性"],
    "data:scientific-visualization": ["科学可视化", "论文配图", "论文图表", "论文", "出版级图表", "matplotlib", "seaborn", "plotly", "科研绘图", "多面板图", "期刊图表", "科研图表"],
    # ---- 数据分析：nimrodfisher 数据指标分析（MIT） ----
    "data:programmatic-eda": ["探索性数据分析", "eda", "数据探索", "数据概况", "分布", "异常值", "相关性", "缺失值", "数据清洗", "数据质量"],
    "data:data-quality-audit": ["数据质量", "数据质量审计", "数据校验", "数据完整性", "重复数据", "空值", "一致性检查", "数据新鲜度"],
    "data:sql-review": ["sql查询", "sql审查", "sql检查", "sql review", "sql优化", "sql不对", "查询结果不对", "查询结果对不上", "fan-out", "join重复", "数据不准", "sql报错", "sql"],
    "data:business-metrics-calculator": ["mrr", "arr", "gmv", "dau", "mau", "ltv", "cac", "业务指标", "指标计算", "客单价", "毛利率"],
    "data:metric-movement-explainer": ["指标下降", "指标下跌", "指标波动", "指标异动", "为什么下降", "为什么涨", "为什么跌", "为什么转化率", "为什么留存", "为什么销量", "为什么下滑", "转化率下降", "转化率下跌", "留存下降", "留存下跌", "销量下降", "销量下滑", "归因分析", "指标拆解", "同比", "环比", "为什么降", "为什么掉了"],
    "data:funnel-analysis": ["漏斗", "转化漏斗", "转化率", "用户路径", "步骤转化", "转化分析", "注册转化", "下单转化"],
    "data:cohort-analysis": ["同期群", "留存分析", "留存率", "用户留存", "cohort", "复购分析", "新客留存"],
    "data:ab-test-analysis": ["a/b测试", "ab测试", "a/b test", "ab实验", "实验分析", "显著性", "p值", "置信区间", "实验结果"],
    "data:experiment-design": ["实验设计", "a/b实验", "ab实验", "样本量", "mde", "最小可检测", "功效分析", "随机对照", "实验方案"],
    "data:segmentation-analysis": ["用户分群", "用户分层", "客户分群", "rfm", "聚类", "画像分析", "分群分析", "分层分析"],
    "data:time-series-analysis": ["时间序列", "趋势分析", "季节性", "周期", "forecast", "异常检测", "时序分析"],
    "data:metric-reconciliation": ["指标口径", "口径不一致", "数据对不上", "数字对不上", "指标对账", "数据核对", "数据差异", "两套数据"],
    "data:visualization-builder": ["图表", "可视化", "画图表", "选图表", "数据图表", "折线图", "柱状图", "饼图", "散点图", "图例", "图表配色"],
    "data:dashboard-specification": ["仪表盘", "看板设计", "数据看板", "dashboard", "指标看板", "数据大屏"],
    "data:data-storytelling": ["数据故事", "数据叙事", "数据汇报", "数据洞察", "讲数据", "分析结论"],
    "data:analysis-qa": ["分析复核", "数据分析自审", "检查分析", "复核分析", "分析qa", "数据结论核查"],
    "data:analysis-planning": ["分析计划", "数据分析方案", "拆解分析", "分析规划", "数据项目计划"],
    "data:recurring-report": ["数据周报", "数据月报", "周报数据", "月报数据", "kpi报告", "kpi报表", "经营报表", "定期报表", "周期性报表"],
    # ---- 视频剪辑/后期：ffmpeg-skill（19.3k★, MIT） + iamaanahmad 视频技能（MIT） ----
    "video:ffmpeg-skill": ["剪视频", "剪辑视频", "视频剪辑", "ffmpeg-skill", "剪一个视频", "剪成", "编辑视频", "去空白", "加字幕", "压缩视频", "转换格式", "提取音频", "视频转码", "视频拼接"],
    "video:video-editing-router": ["视频制作", "做视频", "制作视频", "视频编辑", "成片", "视频需求", "宣传片", "宣传视频", "短视频"],
    "video:video-planning": ["视频策划", "视频脚本", "分镜", "镜头脚本", "分镜头", "视频方案", "脚本策划", "视频大纲", "开场脚本"],
    "video:ffmpeg-essentials": ["ffmpeg", "ffprobe", "裁剪视频", "视频压缩", "提取音频", "合并视频", "转gif", "视频变速", "视频格式转换"],
    "video:captions-subtitles": ["字幕", "加字幕", "srt", "vtt", "听写", "视频转录", "字幕翻译", "烧录字幕"],
    "video:voiceover-tts": ["配音", "旁白", "语音合成", "tts", "口播", "生成旁白", "elevenlabs"],
    "video:audio-mixing": ["混音", "背景音乐", "音频混合", "音量", "降噪", "lufs", "音频淡入淡出", "配乐"],
    "video:vertical-shorts": ["竖屏", "9:16", "短视频", "tiktok", "抖音", "小红书", "reels", "shorts", "口播视频"],
    "video:platform-export": ["视频导出", "导出视频", "发布到b站", "youtube", "b站", "视频编码", "h264", "码率", "平台规格"],
    "video:motion-design-craft": ["动效设计", "motion design", "缓动", "弹簧动画", "节拍", "文字动效", "转场", "动效规则", "字幕节奏"],
    "video:video-qa": ["视频自检", "视频qa", "视频质检", "检查视频", "黑帧", "音画同步", "成片检查", "导出检查"],
    "video:remotion-programmatic-video": ["remotion", "react视频", "编程做视频", "代码做视频", "程序化视频", "react composition"],
    "video:hyperframes-html-video": ["hyperframes", "html视频", "html动画", "css动画视频", "javascript视频"],
    "video:moviepy-python-video": ["moviepy", "python剪视频", "python视频", "代码剪辑"],
    "video:manim-technical-animation": ["manim", "数学动画", "原理解释视频", "科普动画", "公式动画", "技术动画", "算法演示"],
    "video:threejs-video-scenes": ["threejs", "three.js", "webgl视频", "3d视频场景", "浏览器3d"],
    "video:motion-canvas-video": ["motion canvas", "motion-canvas", "ts动画", "timeline动画"],
    "video:thumbnails": ["封面图", "视频封面", "缩略图", "视频缩略图", "封面设计", "视频海报"],
    "video:screen-recording-demos": ["录屏", "屏幕录制", "演示视频", "产品演示", "playwright录屏", "demo视频"],
    "video:desktop-video-editing": ["opencut", "losslesscut", "无损剪辑", "桌面剪辑", "时间线剪辑"],
    "video:video-footage-sourcing": ["素材下载", "找素材", "yt-dlp", "视频素材", "公共领域视频"],
    "video:tonejs-programmatic-audio": ["tonejs", "tone.js", "代码生成音频", "浏览器音频"],
    "video:demucs-stem-separation": ["人声分离", "伴奏分离", "stem分离", "demucs", "提取人声"],
    "video:audiocraft-audio-generation": ["audiocraft", "musicgen", "audiogen", "ai音乐生成", "音效生成"],
    "video:comfyui-ai-video": ["comfyui", "wan2.2", "wan2.1", "本地ai视频", "ai视频生成"],
    "video:blender-video-production": ["blender", "3d建模视频", "blender动画", "3d动画渲染"],
    "video:rembg-background-cutouts": ["抠图", "透明背景", "rembg", "背景移除", "人物抠像"],
}

SKILL_ROUTING_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "your", "you", "use", "when",
    "are", "not", "into", "then", "they", "them", "has", "have", "will", "can", "but",
    "what", "how", "why", "about", "over", "than", "only", "also", "its", "their",
    "one", "all", "any", "our", "out", "should", "would", "could", "there", "here",
}


def _score_skill_candidates(content: str, skills: list[dict]) -> list[dict]:
    """本地分类路由给全部技能打分（问题分类 → 类别先验 + 直接证据，供本地与联网兜底共用）。"""
    return skill_router_mod.score_skill_candidates(content, skills, SKILL_ROUTING_HINTS)


def auto_pick_skill(content: str, skills: list[dict]) -> dict:
    """自动识别技能：先分类问题，再抽具体问题，再判断哪个内置 skill 适配解决；无合适技能不硬套。"""
    result = skill_router_mod.pick_skill(content, skills, SKILL_ROUTING_HINTS)
    if isinstance(result, dict):
        result.setdefault("source", "local")
        result.setdefault("model", "")
    return result


# ---------- 联网自审：调用 OpenAI 兼容接口，从候选技能中判定最匹配项 ----------
NET_ROUTER_DEFAULTS = {
    "enabled": True,
    "url": "https://text.pollinations.ai/openai",
    "model": "openai-fast",
    "api_key": "",
    "timeout": 20.0,
}
NET_ROUTER_FILE = config_file().with_name("skill_router.json")
NET_ROUTE_CACHE: dict[str, tuple[float, dict]] = {}
NET_ROUTE_CACHE_TTL = 600.0
NET_ROUTER_GROUP_REPS = {
    "potato": ["poteto-mode", "sharpen"],
    "matt": ["implement", "diagnosing-bugs"],
    "addy": ["api-and-interface-design", "code-review-and-quality"],
    "superpowers": ["brainstorming", "systematic-debugging"],
    "ponytail": ["ponytail", "ponytail-audit"],
    "data": ["programmatic-eda", "statistical-analysis"],
    "video": ["video-editing-router", "ffmpeg-skill"],
    "uiux": ["doubao-ui-design", "impeccable"],
}


def _norm_router_config(cfg: dict | None = None) -> dict:
    base = dict(NET_ROUTER_DEFAULTS)
    if isinstance(cfg, dict):
        for k in base:
            if k in cfg and cfg[k] is not None:
                base[k] = cfg[k]
    base["enabled"] = bool(base.get("enabled", True))
    base["url"] = str(base.get("url") or "").strip() or NET_ROUTER_DEFAULTS["url"]
    base["model"] = str(base.get("model") or "").strip() or NET_ROUTER_DEFAULTS["model"]
    base["api_key"] = str(base.get("api_key") or "").strip()
    try:
        base["timeout"] = max(3.0, min(60.0, float(base.get("timeout", 20.0))))
    except (TypeError, ValueError):
        base["timeout"] = 20.0
    return base


def load_router_config() -> dict:
    data = {}
    try:
        raw = json.loads(NET_ROUTER_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            data = raw
    except (OSError, ValueError):
        pass
    cfg = _norm_router_config(data)
    env = os.environ
    if env.get("SIDE_ROUTER_URL"):
        cfg["url"] = env["SIDE_ROUTER_URL"].strip()
    if env.get("SIDE_ROUTER_MODEL"):
        cfg["model"] = env["SIDE_ROUTER_MODEL"].strip()
    if env.get("SIDE_ROUTER_API_KEY"):
        cfg["api_key"] = env["SIDE_ROUTER_API_KEY"].strip()
    if env.get("SIDE_ROUTER_TIMEOUT"):
        cfg = _norm_router_config({**cfg, "timeout": env["SIDE_ROUTER_TIMEOUT"]})
    if env.get("SIDE_ROUTER_DISABLE") == "1":
        cfg["enabled"] = False
    elif env.get("SIDE_ROUTER_ENABLE") == "1":
        cfg["enabled"] = True
    return cfg


def save_router_config(cfg: dict) -> None:
    norm = _norm_router_config(cfg)
    try:
        NET_ROUTER_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = NET_ROUTER_FILE.with_name(NET_ROUTER_FILE.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(norm, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, NET_ROUTER_FILE)
    except OSError:
        pass


HOST_TARGET_FILE = config_file().with_name("host_target.json")


def load_host_target() -> str:
    try:
        raw = json.loads(HOST_TARGET_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and str(raw.get("host_id") or "").strip():
            return str(raw["host_id"]).strip()
    except (OSError, ValueError):
        pass
    return "doubao-file"


def save_host_target(host_id: str) -> None:
    try:
        HOST_TARGET_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = HOST_TARGET_FILE.with_name(HOST_TARGET_FILE.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"host_id": str(host_id or "doubao-file")}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, HOST_TARGET_FILE)
    except OSError:
        pass


def router_enabled() -> bool:
    return bool(load_router_config().get("enabled"))


def _router_endpoint(url: str) -> str:
    u = str(url or "").strip().rstrip("/")
    if not u.lower().startswith(("http://", "https://")):
        raise ValueError("联网自审地址需以 http:// 或 https:// 开头")
    low = u.lower()
    if low.endswith("/chat/completions") or low.endswith("/openai") or "pollinations" in low:
        return u
    if re.search(r"/v\d+(?:beta)?$", low):
        return u + "/chat/completions"
    return u + "/v1/chat/completions"


def net_router_candidates(content: str, skills: list[dict], limit: int = 18) -> list[dict]:
    """本地分类先召回候选技能（点名 + 类别主/次技能 + 高分 + 各组代表），再交给联网模型精排。"""
    if not skills:
        return []
    scored = _score_skill_candidates(content, skills)
    analysis = skill_router_mod.classify_problem(content)
    by_id = {s.get("id"): s for s in skills if isinstance(s, dict)}
    picked, seen = [], set()

    def add(sk):
        if isinstance(sk, dict) and sk.get("id") and sk["id"] not in seen and len(picked) < limit:
            seen.add(sk["id"])
            picked.append(sk)

    for row in scored:
        if row["explicit"]:
            add(row["skill"])
    for cat in (analysis.get("ranked") or [])[:3]:
        for sid in (list(cat.get("primary") or []) + list(cat.get("secondary") or []) + list(cat.get("tertiary") or [])):
            add(by_id.get(sid))
    for row in scored:
        if row["score"] > 0:
            add(row["skill"])
        if len(picked) >= 12:
            break
    for group, _label, _shortname in SKILL_GROUPS:
        group_skills = [s for s in skills if s.get("group") == group]
        for name in NET_ROUTER_GROUP_REPS.get(group, [])[:2]:
            for s in group_skills:
                if s.get("folder") == name or s.get("name") == name:
                    add(s)
                    break
    for row in scored:
        add(row["skill"])
        if len(picked) >= limit:
            break
    return picked


def build_net_router_messages(content: str, candidates: list[dict]) -> list[dict]:
    lines = []
    for sk in candidates:
        desc = re.sub(r"\s+", " ", str(sk.get("desc") or "")).replace("|", "/").strip()
        desc = _short(desc, 110)
        lines.append(f"{sk.get('id', '')} | {sk.get('short_group', '')} | {desc}")
    analysis = skill_router_mod.classify_problem(content)
    system = (
        "你是“实时 agent 旁路输入工具”的技能路由复核器。\n"
        "先理解用户问题属于哪一类、具体要解决什么、要什么结果，再从候选清单中选出真正适配解决该问题的唯一 skill_id，不得编造清单之外的 id。\n"
        "筛选标准：\n"
        "1. 看用户真正要完成的交付物，而不是只看字面词；“复述要求、自审、逐步自述、全过程自述”只是流程协议，不是任务类型。\n"
        "2. potato:poteto-mode 不是任务技能，禁止选择；没有合适专项技能时输出 skill_id=\"none\"，不要硬套。\n"
        "3. 接网络/第三方 API/接口设计选 addy:api-and-interface-design；功能实现选 matt:implement；排查报错崩溃选 matt:diagnosing-bugs。\n"
        "4. 海报/Logo/品牌/配图选 uiux:design 或 uiux:doubao-creative-design；界面/页面/原型/改版选 uiux:doubao-ui-design；多方案 UI 原型选 uiux:ui-prototype；UI 打磨/自审/间距字号选 uiux:impeccable；液态玻璃选 uiux:liquid-glass；设计系统 token 选 uiux:design-system；动效选 uiux:animate 或 uiux:emil-design-eng；动画掉帧/性能选 uiux:animation-performance；界面去 AI 味选 uiux:unslop；VURKIS 界面改动验收选 uiux:vurkis-change-audit。\n"
        "5. 边界：数据分析/表格/指标/漏斗/实验分析优先从 data:* 选择（programmatic-eda、exploratory-data-analysis、data-quality-audit、metric-movement-explainer、funnel-analysis、ab-test-analysis 等）；视频剪辑/后期/字幕配音选 video:*（ffmpeg-skill、ffmpeg-essentials、captions-subtitles、vertical-shorts 等）；做视频/宣传片/程序化动画选 video:video-editing-router、video:video-planning、video:remotion-programmatic-video 等；VURKIS 宣传片、视频动画不要选 uiux:impeccable / uiux:animate / uiux:vurkis-change-audit。\n"
        "只输出一行严格 JSON，不要 Markdown、不要解释：\n"
        '{"skill_id":"分组:目录 或 none","confidence":"high|medium|low","reason":"不超过40字的中文自审依据"}\n'
        "候选清单（skill_id | 作者组 | 描述）：\n" + "\n".join(lines)
    )
    user = (
        f"本地问题分类：{analysis.get('category_label') or '未分类'}\n"
        f"具体问题摘要：{analysis.get('problem') or ''}\n"
        f"用户需求：\n{(content or '').strip()[:4000]}"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _post_chat_completion(cfg: dict, messages: list[dict], timeout: float | None = None) -> str:
    endpoint = _router_endpoint(str(cfg.get("url") or ""))
    body = {
        "model": str(cfg.get("model") or NET_ROUTER_DEFAULTS["model"]),
        "messages": messages,
        "temperature": 0,
        "max_tokens": 160,
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "side-skill-router/1.0",
    }
    key = str(cfg.get("api_key") or "").strip()
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(
        endpoint, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), headers=headers, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=float(timeout or cfg.get("timeout") or 20.0)) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", errors="replace")[:120]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code}" + (f" {detail}" if detail else "")) from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"网络不可用：{e.reason}") from e
    except TimeoutError as e:
        raise RuntimeError("联网自审超时") from e
    try:
        data = json.loads(raw)
    except ValueError as e:
        raise RuntimeError("接口返回不是 JSON") from e
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        raise RuntimeError(str(data["error"].get("message") or "接口返回错误")[:120])
    try:
        msg = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as e:
        raise RuntimeError("接口缺少 choices[0].message.content") from e
    if isinstance(msg, list):
        msg = "".join(str(p.get("text", "")) for p in msg if isinstance(p, dict))
    return str(msg or "").strip()


def parse_net_router_reply(text: str, candidates: list[dict], skills: list[dict]) -> dict | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I | re.S).strip()
    obj = None
    try:
        obj = json.loads(raw)
    except ValueError:
        m = re.search(r"\{.*?\"skill_id\".*?\}", raw, re.S)
        if m:
            try:
                obj = json.loads(m.group(0))
            except ValueError:
                obj = None
    sid, conf, reason = "", "", ""
    if isinstance(obj, dict):
        sid = str(obj.get("skill_id") or obj.get("id") or "").strip()
        conf = str(obj.get("confidence") or "").strip().lower()
        reason = str(obj.get("reason") or "").strip()
    if not sid:
        m = re.search(r'"skill_id"\s*:\s*"([^"]+)"', raw)
        if m:
            sid = m.group(1).strip()
        else:
            m = re.search(r"(?<![a-z0-9-])((?:potato|matt|addy|superpowers|ponytail|uiux):[a-z0-9][a-z0-9-]*)", raw.lower())
            if m:
                sid = m.group(1)
    sid = sid.strip().strip("`\"' ").lower()
    if sid in ("none", "null", "无", "不适用", "skip", "no"):
        if conf not in ("high", "medium", "low"):
            conf = "medium"
        reason = re.sub(r"\s+", " ", reason).strip()
        return {"skill": None, "confidence": conf, "reason": _short(reason or "联网复核判定无适配专项技能", 72)}
    if not sid:
        return None
    by_id = {s["id"]: s for s in skills}
    by_cand = {s["id"]: s for s in candidates}
    sk = by_cand.get(sid) or by_id.get(sid)
    if sk is None and ":" not in sid:
        matches = [s for s in skills if s.get("folder", "").lower() == sid or s.get("name", "").lower() == sid]
        sk = matches[0] if len(matches) == 1 else None
    if sk is None or sk.get("id") == "potato:poteto-mode":
        return None
    if conf not in ("high", "medium", "low"):
        conf = "medium"
    reason = re.sub(r"\s+", " ", reason).strip()
    return {"skill": sk, "confidence": conf, "reason": _short(reason or "联网模型判定最匹配", 72)}


def route_skill_network(content: str, skills: list[dict], cfg: dict | None = None,
                        local_match: dict | None = None) -> dict | None:
    """自动路由：本地“问题分类→适配度打分”优先；仅本地低置信/无技能时联网复核兜底，绝不抛异常。"""
    local = local_match or auto_pick_skill(content, skills)
    if not skills:
        return None
    local_annotated = dict(local or {})
    local_annotated["source"] = "local"
    local_annotated.setdefault("model", "")
    local_annotated.setdefault("skill", None)
    if local_annotated.get("explicit"):
        return local_annotated
    cfg = _norm_router_config(cfg if cfg is not None else load_router_config())
    if not cfg.get("enabled"):
        return local_annotated
    # 本地已有高/中置信的技能，直接采用，不让联网接口拖慢或覆盖正确分类
    if local_annotated.get("skill") and str(local_annotated.get("confidence") or "") in ("high", "medium"):
        local_annotated["net_skipped"] = "local_confident"
        return local_annotated
    # 类别没有配置专项技能，或未识别出任务类别（闲聊/纯流程协议），不联网硬凑
    cat_id = str(local_annotated.get("category") or "")
    cat_info = (getattr(skill_router_mod, "CATEGORY_BY_ID", {}) or {}).get(cat_id) or {}
    if not cat_id or not ((cat_info.get("primary") or []) or (cat_info.get("secondary") or [])):
        local_annotated["net_skipped"] = "no_dedicated_skill"
        return local_annotated
    cache_key = hashlib.sha1(
        f"{cfg.get('url')}|{cfg.get('model')}|{(content or '').strip()}".encode("utf-8")
    ).hexdigest()
    cached = NET_ROUTE_CACHE.get(cache_key)
    if cached and time.time() - cached[0] < NET_ROUTE_CACHE_TTL:
        out = dict(cached[1])
        out["cached"] = True
        return out
    try:
        candidates = net_router_candidates(content, skills)
        if not candidates:
            raise RuntimeError("无候选技能")
        messages = build_net_router_messages(content, candidates)
        reply_text = _post_chat_completion(cfg, messages, timeout=cfg.get("timeout"))
        parsed = parse_net_router_reply(reply_text, candidates, skills)
        if not parsed:
            raise RuntimeError("联网复核返回的技能不在内置清单")
        sk = parsed.get("skill")
        if sk is None:
            out = dict(local_annotated)
            out["skill"] = None
            out["score"] = 0.0
            out["confidence"] = "none"
            out["reason"] = parsed.get("reason") or "联网复核判定无适配专项技能"
            out["source"] = "network"
            out["model"] = cfg.get("model", "")
        else:
            out = dict(local_annotated)
            out.update({
                "skill": sk,
                "score": 0.0,
                "confidence": parsed["confidence"],
                "reason": parsed["reason"],
                "fallback": False,
                "source": "network",
                "model": cfg.get("model", ""),
            })
        if len(NET_ROUTE_CACHE) > 64:
            for old_key in sorted(NET_ROUTE_CACHE, key=lambda k: NET_ROUTE_CACHE[k][0])[:16]:
                NET_ROUTE_CACHE.pop(old_key, None)
        NET_ROUTE_CACHE[cache_key] = (time.time(), dict(out))
        return out
    except Exception as e:
        out = dict(local or {})
        out["skill"] = local_annotated.get("skill")
        out["source"] = "local_fallback"
        out["model"] = cfg.get("model", "")
        out["net_error"] = _short(str(e), 120)
        return out


class PopupMenu(tk.Toplevel):
    """深色圆角浮层菜单：替代系统白色 tk.Menu，支持选中态、禁用态、悬停与点击外部关闭。"""

    POPUP_KEY = "#010203"

    def __init__(self, app, anchor, width: int = 360):
        super().__init__(app)
        self.withdraw()
        self._app = app
        self._anchor = anchor
        self._width = max(240, int(width))
        self._rows = []
        self._visual_count = 0
        self._closed = False
        self._dismiss_job = None
        self._bind_ids = []
        self.overrideredirect(True)
        self.configure(bg=self.POPUP_KEY)
        try:
            self.wm_attributes("-transparentcolor", self.POPUP_KEY)
        except Exception:
            pass
        try:
            self.attributes("-topmost", True)
        except Exception:
            pass
        self.canvas = tk.Canvas(self, bg=self.POPUP_KEY, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=CARD)
        self._win = self.canvas.create_window(10, 8, anchor="nw", window=self.inner)
        self._font = pick_font(self, 10)
        self._font_small = pick_font(self, 9)
        self._font_bold = pick_font(self, 10, "bold")
        self.bind("<Escape>", lambda _e: self.close())

    def add_header(self, title: str, sub: str = "") -> None:
        head = tk.Frame(self.inner, bg=CARD)
        head.pack(fill="x", padx=10, pady=(8, 4))
        tk.Label(head, text=title, bg=CARD, fg=TEXT_BRIGHT, font=self._font_bold, anchor="w").pack(side="left")
        if sub:
            tk.Label(head, text=sub, bg=CARD, fg=TEXT_MUTED, font=self._font_small, anchor="e").pack(side="right")
        self._visual_count += 1

    def add_row(self, text: str, action=None, *, enabled: bool = True, selected: bool = False,
                sub: str = "", right_text: str = ""):
        row_bg = ACCENT_BG if selected else CARD
        row = tk.Frame(self.inner, bg=row_bg, cursor="hand2" if enabled else "arrow")
        row.pack(fill="x", padx=2)
        title_fg = ACCENT_TEXT if selected else (TEXT if enabled else TEXT_DIM)
        left = tk.Frame(row, bg=row_bg)
        left.pack(side="left", fill="x", expand=True, padx=(10, 4), pady=(6, 6) if sub else (7, 7))
        tk.Label(left, text=text, bg=row_bg, fg=title_fg, font=self._font if sub else self._font_small,
                 anchor="w").pack(anchor="w")
        if sub:
            tk.Label(left, text=sub, bg=row_bg, fg=TEXT_DIM, font=self._font_small, anchor="w").pack(
                anchor="w", pady=(1, 0),
            )
        right_lbl = None
        if right_text:
            right_lbl = tk.Label(
                row, text=right_text, bg=row_bg,
                fg=ACCENT_TEXT if selected else (TEXT_MUTED if enabled else TEXT_DIM),
                font=self._font_small, anchor="e",
            )
            right_lbl.pack(side="right", padx=(4, 10))
        widgets = [row, left] + list(left.winfo_children())
        if right_lbl is not None:
            widgets.append(right_lbl)
        item = {
            "row": row, "widgets": widgets, "action": action, "enabled": bool(enabled),
            "selected": bool(selected), "text": text, "right_text": str(right_text or ""),
            "sub": str(sub or ""),
        }
        self._rows.append(item)
        self._visual_count += 1
        if enabled:
            def on_enter(_e, it=item):
                if it.get("selected"):
                    return
                for w in it["widgets"]:
                    try:
                        w.configure(bg="#122A3B")
                    except Exception:
                        pass

            def on_leave(_e, it=item):
                if it.get("selected"):
                    return
                base = ACCENT_BG if it.get("selected") else CARD
                for w in it["widgets"]:
                    try:
                        w.configure(bg=base)
                    except Exception:
                        pass

            def on_click(_e, it=item):
                if not it.get("enabled"):
                    return "break"
                self.close()
                act = it.get("action")
                if act:
                    try:
                        act()
                    except Exception:
                        pass
                return "break"

            for w in widgets:
                w.bind("<Enter>", on_enter)
                w.bind("<Leave>", on_leave)
                w.bind("<Button-1>", on_click)
        return item

    def add_separator(self) -> None:
        sep = tk.Frame(self.inner, bg=BORDER, height=1)
        sep.pack(fill="x", padx=8, pady=4)
        self._visual_count += 1

    def add_footer(self, text: str) -> None:
        tk.Label(
            self.inner, text=text, bg=CARD, fg=TEXT_DIM, font=self._font_small,
            anchor="w", justify="left",
        ).pack(fill="x", padx=11, pady=(7, 8))
        self._visual_count += 1

    def finish(self):
        self.update_idletasks()
        w = max(self._width, self.inner.winfo_reqwidth() + 20)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(w, max(240, sw - 16))
        self.canvas.itemconfigure(self._win, width=max(100, w - 20))
        self.update_idletasks()
        h = self.inner.winfo_reqheight() + 16
        h = min(h, max(120, sh - 80))
        self.canvas.configure(width=w, height=h)
        self._redraw_bg(w, h)
        try:
            ax, ay = self._anchor.winfo_rootx(), self._anchor.winfo_rooty()
            ah = max(1, self._anchor.winfo_height())
            x, y = ax, ay + ah + 6
            if x + w > sw - 8:
                x = sw - w - 8
            x = max(8, x)
            if y + h > sh - 48:
                y = ay - h - 6
            y = max(8, min(y, sh - h - 8))
            self.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            pass
        self.deiconify()
        try:
            self.lift()
        except Exception:
            pass
        try:
            self._dismiss_job = self._app.after(120, self._install_dismiss)
        except Exception:
            pass
        return self

    def _redraw_bg(self, w: int, h: int) -> None:
        self.canvas.delete("bg")
        self.canvas.create_polygon(
            _round_rect_points(1, 1, w - 1, h - 1, 12), smooth=True, splinesteps=24,
            fill=CARD, outline=BORDER_STRONG, width=1, tags="bg",
        )
        self.canvas.tag_lower("bg")

    def _install_dismiss(self) -> None:
        self._dismiss_job = None
        if self._closed:
            return
        try:
            fid = self._app.bind("<Button-1>", self._on_root_click, add="+")
            self._bind_ids.append(("<Button-1>", fid))
            fid = self._app.bind("<Escape>", lambda _e: self.close(), add="+")
            self._bind_ids.append(("<Escape>", fid))
            fid = self._app.bind("<Configure>", self._on_root_config, add="+")
            self._bind_ids.append(("<Configure>", fid))
        except Exception:
            pass

    def _on_root_click(self, _event=None) -> None:
        if not self._closed:
            self.close()

    def _on_root_config(self, event) -> None:
        if event.widget is self._app:
            self.close()

    # 兼容 tk.Menu 的 index / unpost 接口，供既有测试与外部调用使用
    def index(self, which: str = "end") -> int:
        if which == "end":
            return max(-1, self._visual_count - 1)
        return 0

    def unpost(self) -> None:
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._dismiss_job is not None:
            try:
                self._app.after_cancel(self._dismiss_job)
            except Exception:
                pass
            self._dismiss_job = None
        for seq, fid in getattr(self, "_bind_ids", []):
            try:
                self._app.unbind(seq, fid)
            except Exception:
                pass
        self._bind_ids = []
        try:
            self.destroy()
        except Exception:
            pass


class SkillPicker(tk.Toplevel):
    """技能选择器：深色双栏弹窗，搜索 + 列表 + 详情 + 模式操作，与新工作台风格一致。"""

    def __init__(self, app, skills: list[dict], mode: str, current_id: str, on_pick, on_auto, on_none):
        super().__init__(app)
        self.withdraw()
        self.title(f"选择技能 · 内置 {len(skills)} 个")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(app)
        try:
            ico = resource_path(APP_ICON_NAME)
            if ico.is_file():
                self.iconbitmap(default=str(ico))
        except Exception:
            pass
        self._app = app
        self._all = list(skills)
        self._filtered = list(skills)
        self._on_pick = on_pick
        self._on_auto = on_auto
        self._on_none = on_none
        self._mode = mode
        self._current_id = current_id
        self._font = pick_font(self, 10)
        self._font_small = pick_font(self, 9)
        self._font_bold = pick_font(self, 10, "bold")
        self._font_title = pick_font(self, 13, "bold")
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _e: self._close())
        self.bind("<Control-f>", lambda _e: (self.search.focus_set(), "break")[1])
        self._build()
        self._render_list()
        self._refresh_detail()
        self.update_idletasks()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(860, max(620, sw - 60))
        h = min(600, max(420, sh - 120))
        try:
            ax, ay = app.winfo_rootx(), app.winfo_rooty()
            aw, ah = app.winfo_width(), app.winfo_height()
            x = ax + max(0, (aw - w) // 2)
            y = ay + max(0, (ah - h) // 2)
        except Exception:
            x, y = (sw - w) // 2, (sh - h) // 2
        x = max(0, min(x, sw - w))
        y = max(0, min(y, sh - h))
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.deiconify()
        try:
            self.update_idletasks()
            enable_dark_titlebar(self)
        except Exception:
            pass
        try:
            self.lift()
            self.search.focus_set()
        except Exception:
            pass

    def _build(self) -> None:
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=20, pady=(18, 10))
        left_head = tk.Frame(head, bg=BG)
        left_head.pack(side="left", fill="x", expand=True)
        tk.Label(left_head, text="选择技能", bg=BG, fg=TEXT_BRIGHT, font=self._font_title, anchor="w").pack(anchor="w")
        tk.Label(
            left_head, text="Potato / Matt / Addy / Superpowers / Ponytail / UIUX",
            bg=BG, fg=TEXT_DIM, font=self._font_small, anchor="w",
        ).pack(anchor="w", pady=(2, 0))
        counts = Counter(s["group"] for s in self._all)
        chip = tk.Frame(head, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1)
        chip.pack(side="right", anchor="n")
        tk.Label(
            chip, text=f"内置 {len(self._all)} 个 · {len(counts)} 组",
            bg=SURFACE, fg=TEXT_MUTED, font=self._font_small,
        ).pack(padx=10, pady=5)

        srow = tk.Frame(self, bg=BG)
        srow.pack(fill="x", padx=20, pady=(0, 10))
        tk.Label(srow, text="搜索", bg=BG, fg=TEXT_MUTED, font=self._font_small).pack(side="left", padx=(0, 8))
        search_box = RoundedBox(srow, fill=SURFACE, border=BORDER_STRONG, radius=10, height=38, outer_bg=BG)
        search_box.pack(side="left", fill="x", expand=True)
        self.search_var = tk.StringVar()
        self.search = tk.Entry(
            search_box.inner, textvariable=self.search_var, bg=SURFACE, fg=TEXT,
            insertbackground=TEXT_BRIGHT, relief="flat", bd=0, highlightthickness=0, font=self._font,
        )
        self.search.pack(fill="both", expand=True, padx=10, pady=4)
        self.search_var.trace_add("write", lambda *_a: self._on_search())
        self.search.bind("<Return>", lambda _e: self._pick_current())
        self.search.bind("<Down>", lambda _e: self._move_selection(1) or "break")
        self.search.bind("<Up>", lambda _e: self._move_selection(-1) or "break")
        self.search.bind("<FocusIn>", lambda _e: search_box.set_border(ACCENT))
        self.search.bind("<FocusOut>", lambda _e: search_box.set_border(BORDER_STRONG))

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=20)
        right_holder = tk.Frame(body, bg=BG, width=286)
        right_holder.pack(side="right", fill="y", padx=(12, 0))
        right_holder.pack_propagate(False)
        detail_box = RoundedBox(right_holder, fill=CARD, border=BORDER, radius=14, outer_bg=BG)
        detail_box.pack(fill="both", expand=True)
        self.detail = tk.Label(
            detail_box.inner, text="", bg=CARD, fg=TEXT, font=self._font,
            justify="left", anchor="nw", wraplength=248,
        )
        self.detail.pack(fill="both", expand=True, padx=14, pady=14)

        left_holder = tk.Frame(body, bg=BG)
        left_holder.pack(side="left", fill="both", expand=True)
        list_box = RoundedBox(left_holder, fill=CARD, border=BORDER, radius=14, outer_bg=BG)
        list_box.pack(fill="both", expand=True)
        inner = list_box.inner
        inner.rowconfigure(0, weight=1)
        inner.columnconfigure(0, weight=1)
        self.listbox = tk.Listbox(
            inner, bg=CARD, fg=TEXT, selectbackground=ACCENT_BG, selectforeground=ACCENT_TEXT,
            bd=0, highlightthickness=0, activestyle="none", font=self._font, exportselection=False,
        )
        self.listbox.grid(row=0, column=0, sticky="nsew", padx=(8, 0), pady=8)
        self._sb = SlimScrollbar(inner, command=self.listbox.yview, bg=CARD, width=8)
        self._sb.grid(row=0, column=1, sticky="ns", padx=(0, 6), pady=8)
        self.listbox.configure(yscrollcommand=self._sb.set)
        self.listbox.bind("<<ListboxSelect>>", lambda _e: self._refresh_detail())
        self.listbox.bind("<Double-Button-1>", lambda _e: self._pick_current())
        self.listbox.bind("<Return>", lambda _e: self._pick_current())

        btns = tk.Frame(self, bg=BG)
        btns.pack(fill="x", padx=20, pady=(12, 16))
        auto_text = "● 自动识别" if self._mode == "auto" else "自动识别"
        self._auto_btn = RoundedButton(
            btns, auto_text, self._auto, height=34, radius=11,
            fill=ACCENT_BG, hover_fill=ACCENT_HOVER, border=ACCENT_BORDER, hover_border=ACCENT,
            fg=ACCENT_TEXT, font=self._font_bold, outer_bg=BG,
        )
        self._auto_btn.configure(width=112)
        self._auto_btn.pack(side="left")
        self._pick_btn = RoundedButton(
            btns, "使用此技能", self._pick_current, height=34, radius=11,
            fill=ACCENT_BG, hover_fill=ACCENT_HOVER, border=ACCENT_BORDER, hover_border=ACCENT,
            fg=ACCENT_TEXT, font=self._font_bold, outer_bg=BG,
        )
        self._pick_btn.configure(width=120)
        self._pick_btn.pack(side="left", padx=(8, 0))
        none_text = "● 不使用" if self._mode == "none" else "不使用技能"
        self._none_btn = RoundedButton(
            btns, none_text, self._none, height=34, radius=11,
            fill=SURFACE, hover_fill=BTN_HOVER, border=BORDER_STRONG, hover_border=ACCENT_BORDER,
            fg=TEXT, font=self._font_small, outer_bg=BG,
        )
        self._none_btn.configure(width=110)
        self._none_btn.pack(side="left", padx=(8, 0))
        self._cancel_btn = RoundedButton(
            btns, "取消", self._close, height=34, radius=11,
            fill=SURFACE, hover_fill=BTN_HOVER, border=BORDER_STRONG, hover_border=ACCENT_BORDER,
            fg=TEXT_MUTED, font=self._font_small, outer_bg=BG,
        )
        self._cancel_btn.configure(width=84)
        self._cancel_btn.pack(side="right")

    def _on_search(self) -> None:
        q = self.search_var.get().strip().lower()
        if not q:
            self._filtered = list(self._all)
        else:
            self._filtered = [s for s in self._all if
                              q in s["name"].lower() or q in s["folder"].lower() or
                              q in s["desc"].lower() or q in s["group_label"].lower() or
                              q in s["short_group"].lower()]
        self._render_list()
        self._refresh_detail()

    def _row_text(self, s: dict) -> str:
        mark = "● " if s["id"] == self._current_id else "   "
        return f"{mark}[{s['short_group']}]  {s['name']}"

    def _render_list(self) -> None:
        self.listbox.delete(0, "end")
        for s in self._filtered:
            self.listbox.insert("end", self._row_text(s))
        if self._filtered:
            self.listbox.selection_clear(0, "end")
            sel_idx = 0
            if self._current_id:
                for idx, s in enumerate(self._filtered):
                    if s["id"] == self._current_id:
                        sel_idx = idx
                        break
            self.listbox.selection_set(sel_idx)
            self.listbox.activate(sel_idx)
            self.listbox.see(sel_idx)

    def _current_skill(self) -> dict | None:
        sel = self.listbox.curselection()
        if not sel:
            return None
        idx = int(sel[0])
        if 0 <= idx < len(self._filtered):
            return self._filtered[idx]
        return None

    def _move_selection(self, delta: int) -> None:
        if not self._filtered:
            return
        sel = self.listbox.curselection()
        idx = int(sel[0]) if sel else 0
        idx = max(0, min(len(self._filtered) - 1, idx + delta))
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(idx)
        self.listbox.activate(idx)
        self.listbox.see(idx)
        self._refresh_detail()

    def _refresh_detail(self) -> None:
        sk = self._current_skill()
        if not sk:
            self.detail.configure(
                text="没有匹配的技能\n\n换个关键词试试，例如 poteto-mode / ask-matt / tdd",
                fg=TEXT_MUTED,
            )
            return
        desc = sk["desc"] or "（无描述）"
        text = f"{sk['group_label']}\n{sk['name']}\n\n{desc}\n\n{sk['path']}"
        self.detail.configure(text=text, fg=TEXT)

    def _pick_current(self) -> None:
        sk = self._current_skill()
        if not sk:
            return
        self._on_pick(sk)
        self._close()

    def _auto(self) -> None:
        self._on_auto()
        self._close()

    def _none(self) -> None:
        self._on_none()
        self._close()

    def _close(self) -> None:
        try:
            if getattr(self._app, "_skill_picker", None) is self:
                self._app._skill_picker = None
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass


class NetRouterDialog(tk.Toplevel):
    """联网自审设置：默认 Pollinations 免费接口，也可改为任意 OpenAI 兼容 API。"""

    def __init__(self, app, cfg: dict, on_save):
        super().__init__(app)
        self.withdraw()
        self.title("联网自审设置")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(app)
        self._app = app
        self._on_save = on_save
        self._enabled = bool(cfg.get("enabled", True))
        self._test_job = 0
        self._testing = False
        self._test_queue = queue_mod.Queue()
        self._f_body = tkfont.Font(family="Microsoft YaHei UI", size=10)
        self._f_small = tkfont.Font(family="Microsoft YaHei UI", size=9)

        wrap = tk.Frame(self, bg=BG)
        wrap.pack(fill="both", expand=True, padx=16, pady=14)
        tk.Label(wrap, text="联网自审设置 · 自动识别 Skill", bg=BG, fg=TEXT_BRIGHT, font=self._f_body, anchor="w").pack(fill="x")
        tk.Label(
            wrap, text="发送前先联网审阅需求并匹配技能；失败自动回退本地，不影响直插。",
            bg=BG, fg=TEXT_MUTED, font=self._f_small, anchor="w", justify="left", wraplength=500,
        ).pack(fill="x", pady=(4, 10))

        row = tk.Frame(wrap, bg=BG)
        row.pack(fill="x", pady=(0, 8))
        tk.Label(row, text="总开关", bg=BG, fg=TEXT, font=self._f_small, width=10, anchor="w").pack(side="left")
        self.toggle_btn = tk.Button(
            row, text="", command=self._toggle, bg=ACCENT_BG, fg=ACCENT_TEXT, activebackground=ACCENT_HOVER,
            activeforeground=TEXT_BRIGHT, bd=0, relief="flat", padx=12, pady=4, font=self._f_small, cursor="hand2",
        )
        self.toggle_btn.pack(side="left")
        self._refresh_toggle()

        self.url_var = tk.StringVar(value=str(cfg.get("url") or ""))
        self.model_var = tk.StringVar(value=str(cfg.get("model") or ""))
        self.key_var = tk.StringVar(value=str(cfg.get("api_key") or ""))
        self.timeout_var = tk.StringVar(value=str(cfg.get("timeout") or 20))
        self._entry(wrap, "API 地址", self.url_var, width=50)
        self._entry(wrap, "自审模型", self.model_var, width=50)
        self._entry(wrap, "API Key", self.key_var, show="*", width=50)
        self._entry(wrap, "超时(秒)", self.timeout_var, width=8)
        self.model_note = tk.Label(
            wrap,
            text=(
                "自审模型只负责“读需求→选 skill”，不是豆包对话模型，也不是生图/视频/向量模型；"
                "需兼容 OpenAI /chat/completions。默认 openai-fast 为免费接口（约 45 秒 1 次，失败自动回退本地）；"
                "要换成豆包/火山方舟：地址填 https://ark.cn-beijing.volces.com/api/v3，模型填方舟模型名或 ep- 接入点，"
                "并填对应 API Key；DeepSeek / OpenAI 同理，地址、模型、Key 必须配套。"
            ),
            bg=BG, fg=TEXT_DIM, font=self._f_small, anchor="w", justify="left", wraplength=500,
        )
        self.model_note.pack(fill="x", pady=(2, 8))
        tk.Label(
            wrap, text="需求文本会发往所选接口；API Key 只保存在本机 skill_router.json。",
            bg=BG, fg=TEXT_DIM, font=self._f_small, anchor="w", justify="left", wraplength=500,
        ).pack(fill="x", pady=(0, 8))

        scope_box = tk.Frame(wrap, bg=SURFACE)
        scope_box.pack(fill="x", pady=(0, 10))
        self.scope_note = tk.Label(
            scope_box,
            text=(
                "作用到豆包：仅对通过本工具发给运行中豆包 Agent 的“追加需求 / 单独提问”生效。发送前先联网选 skill，"
                "再把 skill 路径、依据与默认四步（复述→自审→逐步自述→最后自述全程）随消息写入旁路队列与 side_feed，"
                "由该豆包 Agent 下一步读取对应 SKILL.md 并执行。直接写在豆包原生输入框不经过本工具，不会触发。"
            ),
            bg=SURFACE, fg=TEXT_MUTED, font=self._f_small, anchor="w", justify="left", wraplength=480,
        )
        self.scope_note.pack(fill="x", padx=10, pady=8)

        self.detail = tk.Label(wrap, text="", bg=BG, fg=TEXT_MUTED, font=self._f_small, anchor="w", justify="left", wraplength=500)
        self.detail.pack(fill="x", pady=(0, 8))

        btns = tk.Frame(wrap, bg=BG)
        btns.pack(fill="x")
        self.test_btn = tk.Button(
            btns, text="测试并保存", command=self._test, bg=SURFACE, fg=TEXT, activebackground=BTN_HOVER,
            activeforeground=TEXT_BRIGHT, bd=0, relief="flat", padx=12, pady=6, font=self._f_small, cursor="hand2",
        )
        self.test_btn.pack(side="left")
        tk.Button(
            btns, text="仅保存", command=self._save, bg=ACCENT_BG, fg=ACCENT_TEXT, activebackground=ACCENT_HOVER,
            activeforeground=TEXT_BRIGHT, bd=0, relief="flat", padx=12, pady=6, font=self._f_small, cursor="hand2",
        ).pack(side="left", padx=(8, 0))
        tk.Button(
            btns, text="关闭", command=self._close, bg=SURFACE, fg=TEXT, activebackground=BTN_HOVER,
            activeforeground=TEXT_BRIGHT, bd=0, relief="flat", padx=12, pady=6, font=self._f_small, cursor="hand2",
        ).pack(side="right")

        self.update_idletasks()
        self.geometry(f"552x{max(360, self.winfo_reqheight())}")
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.deiconify()
        self.lift()

    def _entry(self, parent, label: str, var: tk.StringVar, show: str = "", width: int = 44):
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x", pady=(0, 6))
        tk.Label(row, text=label, bg=BG, fg=TEXT, font=self._f_small, width=10, anchor="w").pack(side="left")
        ent = tk.Entry(
            row, textvariable=var, show=show, width=width, bg=SURFACE, fg=TEXT, insertbackground=TEXT,
            relief="flat", bd=0, highlightthickness=1, highlightbackground=BORDER_STRONG,
            highlightcolor=ACCENT, font=self._f_small,
        )
        ent.pack(side="left", ipady=4)
        return ent

    def _refresh_toggle(self) -> None:
        if self._enabled:
            self.toggle_btn.configure(
                text="已开启 · 联网自审默认生效", bg=ACCENT_BG, fg=ACCENT_TEXT,
                activebackground=ACCENT_HOVER, activeforeground=TEXT_BRIGHT,
            )
        else:
            self.toggle_btn.configure(
                text="已关闭 · 仅本地规则自审", bg=SURFACE, fg=TEXT_MUTED,
                activebackground=BTN_HOVER, activeforeground=TEXT,
            )

    def _toggle(self) -> None:
        self._enabled = not self._enabled
        self._refresh_toggle()

    def _read_cfg(self) -> dict:
        return _norm_router_config({
            "enabled": self._enabled,
            "url": self.url_var.get().strip(),
            "model": self.model_var.get().strip(),
            "api_key": self.key_var.get().strip(),
            "timeout": self.timeout_var.get().strip(),
        })

    def _save(self) -> dict:
        cfg = self._read_cfg()
        if self._on_save:
            self._on_save(cfg)
        try:
            if cfg.get("enabled"):
                self.detail.configure(
                    text=f"已保存：联网自审已开启 · 自审模型 {cfg.get('model', '')}", fg=ACCENT_TEXT,
                )
            else:
                self.detail.configure(text="已保存：联网自审已关闭，仅本地规则自审", fg=TEXT_MUTED)
        except Exception:
            pass
        return cfg

    def _test(self) -> None:
        cfg = self._read_cfg()
        try:
            _router_endpoint(cfg["url"])
        except Exception as e:
            self.detail.configure(text=f"地址无效：{e}", fg=STOP_TEXT)
            return
        self._save()
        self._test_job += 1
        job = self._test_job
        self._testing = True
        self.test_btn.configure(state="disabled", text="路由测试中…")
        self.detail.configure(text="正在测试技能路由：排查报错类需求…", fg=TEXT_MUTED)
        test_cfg = dict(self._read_cfg())
        test_cfg["enabled"] = True
        skills = list(self._app._skills)

        def work():
            res = route_skill_network("帮我排查这个报错，程序崩溃了", skills, cfg=test_cfg)
            self._test_queue.put((job, res))

        threading.Thread(target=work, daemon=True).start()
        self.after(80, self._poll_test, job)

    def _poll_test(self, job: int) -> None:
        try:
            if not self.winfo_exists() or not self._testing or job != self._test_job:
                return
        except Exception:
            return
        result = None
        found = False
        while True:
            try:
                got_job, res = self._test_queue.get_nowait()
            except queue_mod.Empty:
                break
            if got_job == job:
                result = res
                found = True
                break
        if not found:
            try:
                self.after(80, self._poll_test, job)
            except Exception:
                pass
            return
        self._testing = False
        self._show_test(result)

    def _show_test(self, res: dict | None) -> None:
        try:
            if not self.winfo_exists():
                return
            self.test_btn.configure(state="normal", text="测试并保存")
            if not isinstance(res, dict):
                self.detail.configure(text="测试失败：没有返回结果", fg=STOP_TEXT)
                return
            sk = res.get("skill") or {}
            src = str(res.get("source") or "")
            if src == "network":
                prefix = "联网复核可用 ✓" if self._enabled else "连通性正常（总开关关闭，不会实际联网）✓"
                self.detail.configure(
                    text=f"{prefix} 命中 {sk.get('group_label', '')} / {sk.get('name', '')} · {res.get('model', '')} · {res.get('reason', '')}",
                    fg=ACCENT_TEXT,
                )
            elif src == "local_fallback" and res.get("net_error"):
                err = res.get("net_error") or "未返回合法技能"
                self.detail.configure(
                    text=f"联网兜底未通：{_short(str(err), 70)} → 已回退本地分类：{sk.get('name', '')}",
                    fg=STOP_TEXT,
                )
            elif res.get("net_skipped") == "local_confident":
                self.detail.configure(
                    text=f"本地分类已命中，无需联网 ✓ {sk.get('group_label', '')} / {sk.get('name', '')} · {res.get('reason', '')}",
                    fg=ACCENT_TEXT,
                )
            elif res.get("net_skipped") == "no_dedicated_skill":
                self.detail.configure(
                    text="本地分类判定无适配专项技能（不联网硬套，不套用兜底技能）✓",
                    fg=ACCENT_TEXT,
                )
            else:
                self.detail.configure(
                    text=f"本地分类：{res.get('category_label') or '未分类'} · {res.get('reason', '')}",
                    fg=TEXT_MUTED,
                )
        except Exception:
            pass

    def _close(self) -> None:
        self._testing = False
        self._test_job += 1
        try:
            if self._app._net_settings is self:
                self._app._net_settings = None
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass


class SideBar(tk.Canvas):
    """左侧深色极光玻璃导航栏：真实透出极光底图 + 瓷白选中胶囊（PIL 抗锯齿圆角）。"""

    WIDTH = 196

    def __init__(self, master, app, fonts: dict, nav_defs: list, width: int = 196):
        super().__init__(master, width=width, bg=BG, highlightthickness=0, bd=0)
        self._app = app
        self._fonts = fonts
        self._nav = list(nav_defs)
        self._active = "workbench"
        self._hover = None
        self._conn_ok = False
        self._conn_sub = "未检测到 · 等待启动"
        self._tabs = {}
        self._backdrop_img = None
        self._bg_key = None
        self._bg_photo = None
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Button-1>", self._on_click)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)

    def set_backdrop(self, pil_image) -> None:
        self._backdrop_img = pil_image
        self._bg_key = None
        self._redraw()

    def set_active(self, key: str) -> None:
        if key != self._active:
            self._active = key
            self._bg_key = None
            self._redraw()

    def set_hover(self, key) -> None:
        if key != self._hover:
            self._hover = key
            self._bg_key = None
            self._redraw()

    def set_connection(self, ok: bool, sub: str) -> None:
        ok = bool(ok)
        sub = str(sub or "")
        if ok == self._conn_ok and sub == self._conn_sub:
            return
        self._conn_ok, self._conn_sub = ok, sub
        self._redraw()

    def _hit(self, x: int, y: int):
        for key, (x1, y1, x2, y2) in self._tabs.items():
            if x1 <= x <= x2 and y1 <= y <= y2:
                return key
        return None

    def _on_click(self, event):
        key = self._hit(event.x, event.y)
        if key:
            try:
                self._app._show_page(key)
            except Exception:
                pass
        return "break"

    def _on_motion(self, event):
        key = self._hit(event.x, event.y)
        if key != self._hover:
            self.set_hover(key)
        try:
            self.configure(cursor="hand2" if key else "")
        except Exception:
            pass

    def _on_leave(self, _event):
        if self._hover is not None:
            self.set_hover(None)

    def _build_bg_photo(self, w: int, h: int):
        img = self._backdrop_img
        if img is None:
            return None
        try:
            from PIL import Image, ImageDraw, ImageFilter, ImageTk
            crop = img.crop((14, 14, 14 + w, 14 + h)).convert("RGB")
            if crop.size != (w, h):
                crop = crop.resize((w, h), Image.Resampling.BILINEAR if hasattr(Image, "Resampling") else Image.BILINEAR)
            blurred = crop.filter(ImageFilter.GaussianBlur(15))
            base = Image.blend(crop, blurred, 0.72).convert("RGBA")
            # 深墨玻璃体
            base.alpha_composite(_pil_round_fill((w, h), 22, (5, 11, 19, 196)))
            base.alpha_composite(_pil_round_fill((w, h), 22, (110, 175, 215, 24)))
            overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            # 品牌徽标：瓷白圆角块
            overlay.alpha_composite(_pil_round_fill((38, 38), 12, (243, 245, 249, 255), (255, 255, 255, 240), 1.0, 4), (16, 20))
            # 徽标右上冰青状态点
            dot = Image.new("RGBA", (28, 28), (0, 0, 0, 0))
            ImageDraw.Draw(dot).ellipse((2, 2, 25, 25), fill=(143, 232, 255, 255))
            dot = dot.resize((7, 7), Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS)
            overlay.alpha_composite(dot, (44, 21))
            ImageDraw.Draw(overlay).line((16, 78, w - 16, 78), fill=(150, 220, 255, 34), width=1)
            # 导航项：仅选中态用瓷白胶囊，悬停为淡冰青玻璃
            item_x, item_w, item_h, gap = 10, w - 20, 46, 8
            y = 96
            for key, _title, _sub in self._nav:
                if key == self._active:
                    cap = _pil_round_fill((item_w, item_h), 15, (243, 245, 249, 255), (255, 255, 255, 245), 1.0, 4)
                    overlay.alpha_composite(cap, (item_x, y))
                elif key == self._hover:
                    cap = _pil_round_fill((item_w, item_h), 15, (125, 205, 245, 30), (150, 220, 255, 86), 1.0, 4)
                    overlay.alpha_composite(cap, (item_x, y))
                y += item_h + gap
            # 底部豆包连接状态卡
            sx1, sx2 = 10, w - 10
            sy1, sy2 = h - 72, h - 14
            overlay.alpha_composite(
                _pil_round_fill((sx2 - sx1, sy2 - sy1), 15, (8, 19, 31, 208), (120, 200, 240, 64), 1.0, 3),
                (sx1, sy1),
            )
            base.alpha_composite(overlay)
            # 外发丝边
            base.alpha_composite(_pil_round_fill((w, h), 22, None, (150, 220, 255, 64), 1.2, 3))
            # 细颗粒
            try:
                noise = Image.effect_noise((w, h), 12).convert("L")
                grain = Image.blend(base.convert("RGB"), Image.merge("RGB", (noise, noise, noise)), 0.02)
            except Exception:
                grain = base.convert("RGB")
            return ImageTk.PhotoImage(grain)
        except Exception:
            return None

    def _redraw(self) -> None:
        w, h = self.winfo_width(), self.winfo_height()
        if w < 80 or h < 120:
            return
        key = (w, h, id(self._backdrop_img), self._active, self._hover)
        if key != self._bg_key:
            self._bg_key = key
            self._bg_photo = self._build_bg_photo(w, h)
        self.delete("all")
        self._tabs = {}
        if self._bg_photo is not None:
            self.create_image(0, 0, anchor="nw", image=self._bg_photo)
        else:
            self.create_polygon(
                _round_rect_points(1, 1, w - 1, h - 1, 22), smooth=True, splinesteps=36,
                fill=TOP_BG, outline=BORDER, width=1,
            )
        # 品牌区：瓷白徽标 + 深空 H
        self.create_text(35, 39, text="H", fill="#08121C", font=self._fonts["hero_small"])
        self.create_text(64, 31, text="Agent Harness", fill="#F2F9FF", font=self._fonts["brand"], anchor="w")
        self.create_text(64, 48, text="豆包专属工作台", fill="#92AEC4", font=self._fonts["tiny"], anchor="w")
        # 导航项文字
        item_x, item_w, item_h, gap = 10, w - 20, 46, 8
        y = 96
        for key, title, _sub in self._nav:
            x1, y1, x2, y2 = item_x, y, item_x + item_w, y + item_h
            active = (key == self._active)
            hover = (key == self._hover) and not active
            if active:
                fg, dot = "#0A1622", "#1C8FB8"
            elif hover:
                fg, dot = "#ECF8FF", "#9FE3FF"
            else:
                fg, dot = "#D7E7F4", "#6F8FA8"
            cy = (y1 + y2) / 2
            self.create_oval(x1 + 17, cy - 3, x1 + 23, cy + 3, fill=dot, outline=dot)
            self.create_text(x1 + 34, cy, text=title, fill=fg, font=self._fonts["nav"], anchor="w")
            if active:
                self.create_text(x2 - 16, cy, text="•", fill="#1C8FB8", font=self._fonts["tag"], anchor="e")
            self._tabs[key] = (x1, y1, x2, y2)
            y += item_h + gap
        # 底部豆包连接状态文字
        sx1, sx2 = 10, w - 10
        sy1, sy2 = h - 72, h - 14
        dot_color = OK_TEXT if self._conn_ok else "#6C879C"
        sub_color = OK_TEXT if self._conn_ok else "#8AA3B8"
        self.create_oval(sx1 + 13, sy1 + 15, sx1 + 19, sy1 + 21, fill=dot_color, outline=dot_color)
        self.create_text(sx1 + 26, sy1 + 18, text="豆包电脑版", fill="#E8F5FF", font=self._fonts["tag"], anchor="w")
        self.create_text(sx1 + 13, sy1 + 37, text=self._conn_sub, fill=sub_color, font=self._fonts["tiny"], anchor="w")


class SideQueueApp(tk.Tk):
    POLL_MS = 500
    PLACEHOLDER = "输入新需求 / 想法 / 提问…（可拖入或粘贴图片）"
    ARCHIVE_LIMIT = 100
    REPLY_LIMIT = 30
    NAV_KEYS = {
        "Left", "Right", "Up", "Down", "Home", "End", "Prior", "Next",
        "BackSpace", "Delete", "Escape", "Shift_L", "Shift_R",
        "Control_L", "Control_R", "Alt_L", "Alt_R", "Super_L", "Super_R", "Caps_Lock",
    }

    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.configure(bg=BG)
        self.attributes("-topmost", False)
        self.minsize(960, 620)
        try:
            ico = resource_path(APP_ICON_NAME)
            if ico.is_file():
                self.iconbitmap(default=str(ico))
        except Exception:
            pass

        self._cfg = load_config()
        self._dock_mode = "free"
        self._program_move = False
        self._save_job = None
        self._tick_job = None
        self._menu = None
        self._last_raw = None
        self._replies_raw = None
        self._placeholder_on = False
        self._pending_prev = []
        self._replies = []
        self._archive = load_history()  # [{"item": {...}, "state": "read" | "cleared"}]，跨重启保留
        self._entry_ranges = []  # [(start_idx, end_idx, item, state)]
        self._size = (1180, 780)
        self._ctx_state = {"doubao": None, "title": None, "ctx": None, "bound": None, "fresh": False, "mismatch": False, "agents": []}
        self._ctx_cache_at = 0.0
        self._ctx_cache = None
        self._ctx_ui_sig = None
        self._compact_wb = False
        self._wb_tiny = False
        self._timeline_filter = "all"
        self._timeline_filter_labels = {}
        self._skills_group_filter = "all"
        self._skills_chip_labels = {}
        self._active_agent_key = None
        self._manual_agent_key = None  # 用户在下拉里手动指定的其他 Agent；None=自动跟随当前对话
        self._forced_bind_key = None   # “刷新识别”按当前豆包对话选中的 Agent 上下文
        self._forced_title = None
        # 内置技能：Potato（pstack） + Matt Pocock skills，发送追加/提问时附带所选技能
        self._skills = load_side_skills()
        # 宿主 Harness：统一消息信封/幂等状态机/事件日志/Adapter 注册/技能清单
        self._host = hc.get_host(base_dir())
        self._host_ui_at = 0.0
        # 后台常驻实时监听：随运行中上下文自动拉起、换目标自动重启、退出自动收尾
        self._live_proc = None
        self._live_target_sig = None
        self._live_target_key = ""
        self._live_ctx_rel = ""
        self._live_started_at = 0.0
        self._live_last_check = 0.0
        self._live_error = ""
        # 只服务豆包电脑版：唯一宿主固定为 doubao-file，不读取/切换其他宿主
        self._host_id = "doubao-file"
        self._host_results = queue_mod.Queue()
        try:
            hc.write_skill_manifest(base_dir(), self._skills)
        except Exception:
            pass
        self._skill_mode = "auto"      # auto=软件自审需求自动匹配 | manual=手动指定 | none=不使用技能
        self._selected_skill = None
        self._skill_picker = None
        self._router_cfg = load_router_config()
        self._net_settings = None
        self._routing = False
        self._route_job = 0
        self._route_queue = queue_mod.Queue()
        # 发送队列：联网自审/直插未完成时继续接收后续需求与提问，按顺序逐条发送，绝不因忙碌拒绝或丢失
        self._submit_queue = []
        self._submit_active = None
        self._submit_seq = 0
        # 统一时间线：归档/待并入/回复共用递增序号，最新内容始终排在列表最下面，并持久化顺序
        meta = load_order()
        try:
            self._seq_counter = max(0, int(meta.get("counter", 0)))
        except (TypeError, ValueError):
            self._seq_counter = 0
        self._reply_meta = []
        for r in meta.get("replies", []) if isinstance(meta.get("replies"), list) else []:
            if isinstance(r, dict) and isinstance(r.get("content"), str) and isinstance(r.get("seq"), int):
                self._reply_meta.append({"content": r["content"], "seq": r["seq"]})
                self._seq_counter = max(self._seq_counter, r["seq"])
        for a in self._archive:
            seq = a.get("_seq")
            if isinstance(seq, int):
                self._seq_counter = max(self._seq_counter, seq)
            else:
                self._seq_counter += 1
                a["_seq"] = self._seq_counter
        self._pending_orders = []
        self._reply_orders = []
        self._order_dirty = False
        # 只走旁路队列，由正在运行的任务在步骤边界直接读取并入；不允许切豆包/粘贴/点击发送
        self._relayed = []
        self._relay_results = queue_mod.Queue()
        self._relay_inflight = False
        self._relay_attempt_items = []
        self._relay_fail_keys = set()
        self._relay_error = None
        self._relay_retry_at = 0.0
        self._relay_block_kind = None
        # 直达消息刚被 Agent 消费后，给新轮次启动留出宽限期，避免旧 done 上下文导致第二条被再次注入
        self._relay_cooldown_until = 0.0
        self._voice = VoiceInputController()
        self._voice_tick_job = None
        self._pending_images = []
        self._attachment_photos = []
        self._drop_proc = None
        self._drop_old_proc = None
        self._drop_hwnd = None

        self._f_title = pick_font(self, 11, "bold")
        self._f_body = pick_font(self, 10)
        self._f_small = pick_font(self, 9)
        self._f_tag = pick_font(self, 9, "bold")
        self._f_btn = pick_font(self, 10, "bold")
        self._f_input = pick_font(self, 10)
        self._f_hero = pick_font(self, 15, "bold")
        self._f_brand = pick_font(self, 12, "bold")
        self._f_nav = pick_font(self, 10, "bold")
        self._f_hero_small = pick_font(self, 13, "bold")
        self._f_tiny = pick_font(self, 8)

        self._build_ui()
        self._init_geometry()
        enable_dark_titlebar(self)
        self.after(120, self._enable_windows_drop)
        self.bind("<Configure>", self._on_configure)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.refresh_from_disk(force=True)
        self._update_context_bar()
        self._update_host_label()
        if self._pending_prev:
            self._set_status(f"已加载历史队列 {len(self._pending_prev)} 条")
        self._tick_job = self.after(self.POLL_MS, self._tick)
        self.after(120, self.input.focus_set)

    # ---------- 界面：暖霞极光玻璃工作台（左侧栏导航 + 主工作区 + 底部状态栏）
    def _build_ui(self) -> None:
        self.configure(bg=BG)
        self._backdrop = tk.Canvas(self, bg=BG, highlightthickness=0, bd=0)
        self._backdrop.place(x=0, y=0, relwidth=1.0, relheight=1.0)
        self._bg_pil = None
        self._bg_photo = None
        self._bg_photo_size = None
        self._bg_after = None
        self._page_frames = {}
        self._nav_items = {}
        self._current_page = "workbench"
        self._skills_view = []
        self._logs_sig = None
        self._settings_sig = None
        self._build_sidebar()
        self.main_area = tk.Frame(self, bg=BG)
        self.main_area.place(x=224, y=14, relwidth=1.0, width=-240, relheight=1.0, height=-62)
        self.main_area.columnconfigure(0, weight=1)
        self.main_area.rowconfigure(0, weight=1)
        for key in ("workbench", "skills", "logs", "settings"):
            page = tk.Canvas(self.main_area, bg=BG, highlightthickness=0, bd=0)
            page.grid(row=0, column=0, sticky="nsew")
            page._glass_cards = []
            page._bg_photo = None
            page._bg_pil = None
            self._page_frames[key] = page
        self._build_workbench_page(self._page_frames["workbench"])
        self._build_skills_page(self._page_frames["skills"])
        self._build_logs_page(self._page_frames["logs"])
        self._build_settings_page(self._page_frames["settings"])

        self.footer = RoundedBox(self, fill=FOOT_BG, border=BORDER, radius=13, outer_bg=BG, height=30)
        self.footer.place(x=224, rely=1.0, y=-10, anchor="sw", relwidth=1.0, width=-240, height=30)
        self.status = tk.Label(
            self.footer.inner, text="运行中直插当前任务 · 空闲时经豆包界面新建 · 支持图片", bg=FOOT_BG, fg=TEXT_MUTED,
            font=self._f_small, anchor="w",
        )
        self.status.pack(side="left", fill="x", expand=True, padx=(12, 8))
        tk.Label(
            self.footer.inner, text="Ctrl+Enter 追加 · Ctrl+Shift+Enter 提问", bg=FOOT_BG, fg=TEXT_DIM,
            font=self._f_tiny, anchor="e",
        ).pack(side="right", padx=(8, 12))
        self._show_page("workbench")
        self.bind("<Configure>", self._on_root_configure_bg, add="+")
        self.after(60, lambda: self._refresh_backdrop(force=True))

    def _build_sidebar(self) -> None:
        nav_defs = [
            ("workbench", "工作台", "消息与时间线"),
            ("skills", "技能库", f"{len(self._skills)} 个内置技能"),
            ("logs", "运行日志", "状态机与事件"),
            ("settings", "设置", "联网自审与数据"),
        ]
        fonts = {
            "hero_small": self._f_hero_small, "brand": self._f_brand, "nav": self._f_nav,
            "tag": self._f_tag, "small": self._f_small, "tiny": self._f_tiny, "body": self._f_body,
        }
        self.sidebar = SideBar(self, self, fonts, nav_defs, width=SideBar.WIDTH)
        self.sidebar.place(x=14, y=14, width=SideBar.WIDTH, relheight=1.0, height=-28)
        self._nav_items = {key: f"tab_{key}" for key, _title, _sub in nav_defs}

    def _on_root_configure_bg(self, event) -> None:
        if event.widget is not self:
            return
        if self._bg_after:
            try:
                self.after_cancel(self._bg_after)
            except Exception:
                pass
        self._bg_after = self.after(160, self._refresh_backdrop)

    def _make_aurora_image(self, w: int, h: int):
        from PIL import Image, ImageDraw, ImageFilter
        sw, sh = max(320, w // 2), max(200, h // 2)
        stops = [
            (0.00, (6, 13, 22)),
            (0.28, (8, 20, 33)),
            (0.58, (6, 12, 20)),
            (0.82, (4, 9, 15)),
            (1.00, (3, 6, 11)),
        ]
        col = Image.new("RGB", (1, sh))
        px = col.load()
        for y in range(sh):
            tt = y / max(1, sh - 1)
            a, b = stops[0], stops[-1]
            for k in range(len(stops) - 1):
                if stops[k][0] <= tt <= stops[k + 1][0]:
                    a, b = stops[k], stops[k + 1]
                    break
            span = max(1e-6, b[0] - a[0])
            f = min(1.0, max(0.0, (tt - a[0]) / span))
            px[0, y] = tuple(int(a[1][c] + (b[1][c] - a[1][c]) * f) for c in range(3))
        resample_near = Image.Resampling.BILINEAR if hasattr(Image, "Resampling") else Image.BILINEAR
        base = col.resize((sw, sh), resample_near)
        glow = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
        d = ImageDraw.Draw(glow)
        # 左上柔青天光（侧栏玻璃折射来源）
        d.ellipse((int(-0.16 * sw), int(-0.20 * sh), int(0.38 * sw), int(0.28 * sh)), fill=(112, 208, 250, 78))
        d.ellipse((int(-0.08 * sw), int(-0.06 * sh), int(0.22 * sw), int(0.18 * sh)), fill=(150, 225, 255, 52))
        # 右上冰蓝 / 冰青极光幕
        d.polygon([(int(0.34 * sw), 0), (int(0.60 * sw), 0), (int(1.10 * sw), int(0.52 * sh)), (int(0.86 * sw), int(0.64 * sh))], fill=(78, 190, 232, 86))
        d.polygon([(int(0.56 * sw), 0), (int(0.72 * sw), 0), (int(1.14 * sw), int(0.34 * sh)), (int(0.96 * sw), int(0.50 * sh))], fill=(150, 156, 255, 52))
        d.polygon([(int(0.18 * sw), 0), (int(0.30 * sw), 0), (int(0.58 * sw), int(0.40 * sh)), (int(0.44 * sw), int(0.44 * sh))], fill=(143, 232, 255, 46))
        d.polygon([(int(0.82 * sw), 0), (int(0.91 * sw), 0), (int(1.01 * sw), int(0.58 * sh)), (int(0.91 * sw), int(0.74 * sh))], fill=(143, 232, 255, 58))
        # 右侧冷紫边缘光
        d.polygon([(int(0.92 * sw), int(0.10 * sh)), (int(0.98 * sw), int(0.12 * sh)), (int(1.02 * sw), int(0.78 * sh)), (int(0.94 * sw), int(0.86 * sh))], fill=(166, 164, 255, 44))
        # 暗部留白
        d.ellipse((int(-0.22 * sw), int(0.68 * sh), int(0.62 * sw), int(1.34 * sh)), fill=(1, 4, 8, 150))
        d.ellipse((int(0.55 * sw), int(0.62 * sh), int(1.25 * sw), int(1.34 * sh)), fill=(1, 4, 8, 132))
        glow = glow.filter(ImageFilter.GaussianBlur(max(22, sw // 12)))
        base = base.convert("RGBA")
        base.alpha_composite(glow)
        try:
            noise = Image.effect_noise((sw, sh), 14).convert("L")
            noise_rgb = Image.merge("RGB", (noise, noise, noise))
            grain = Image.blend(base.convert("RGB"), noise_rgb, 0.03)
        except Exception:
            grain = base.convert("RGB")
        resample = Image.Resampling.BICUBIC if hasattr(Image, "Resampling") else Image.BICUBIC
        return grain.resize((w, h), resample)

    def _apply_page_backdrop(self, key: str) -> None:
        page = self._page_frames.get(key)
        full = getattr(self, "_bg_pil", None)
        if page is None or full is None:
            return
        try:
            from PIL import ImageTk
            w, h = page.winfo_width(), page.winfo_height()
            if w < 60 or h < 60:
                return
            crop = full.crop((224, 14, 224 + w, 14 + h))
            if crop.size != (w, h):
                crop = crop.resize((w, h))
            page._bg_pil = crop
            photo = ImageTk.PhotoImage(crop)
            page._bg_photo = photo
            page.delete("pagebg")
            page.create_image(0, 0, anchor="nw", image=photo, tags="pagebg")
            page.tag_lower("pagebg")
            for card in getattr(page, "_glass_cards", []) or []:
                try:
                    card.set_backdrop_image(crop)
                except Exception:
                    pass
        except Exception:
            pass

    def _layout_page(self, key: str) -> None:
        fn = getattr(self, f"_layout_{key}_page", None)
        if fn is not None:
            try:
                fn()
            except Exception:
                pass

    def _refresh_backdrop(self, force: bool = False) -> None:
        self._bg_after = None
        try:
            w, h = max(1, self.winfo_width()), max(1, self.winfo_height())
        except Exception:
            return
        if w < 80 or h < 80:
            return
        if not force and self._bg_photo_size == (w, h):
            return
        try:
            from PIL import ImageTk
            img = self._make_aurora_image(w, h)
            photo = ImageTk.PhotoImage(img)
            self._bg_pil = img
            self._bg_photo = photo
            self._bg_photo_size = (w, h)
            self._backdrop.delete("all")
            self._backdrop.create_image(0, 0, anchor="nw", image=photo)
            side = getattr(self, "sidebar", None)
            if side is not None:
                side.set_backdrop(img)
            foot = getattr(self, "footer", None)
            if foot is not None:
                foot.set_backdrop_image(img)
            for key, page in self._page_frames.items():
                self._apply_page_backdrop(key)
        except Exception:
            pass

    def _hover_nav(self, key: str, entering: bool) -> None:
        side = getattr(self, "sidebar", None)
        if side is not None:
            side.set_hover(key if entering else None)

    def _update_nav_styles(self) -> None:
        side = getattr(self, "sidebar", None)
        if side is not None:
            side.set_active(self._current_page)

    def _show_page(self, key: str) -> None:
        if key not in self._page_frames:
            return
        self._current_page = key
        for k, frame in self._page_frames.items():
            if k == key:
                frame.grid()
            else:
                frame.grid_remove()
        self._update_nav_styles()
        try:
            if key == "skills":
                self._populate_skills_page()
            elif key == "logs":
                self._refresh_logs_page(force=True)
            elif key == "settings":
                self._refresh_settings_page(force=True)
        except Exception:
            pass
        def _later():
            self._apply_page_backdrop(key)
            self._layout_page(key)
        try:
            self.after_idle(_later)
        except Exception:
            pass

    def _build_workbench_page(self, page) -> None:
        header = RoundedBox(page, fill=CARD, border=BORDER, radius=20, outer_bg=BG, height=PAGE_HEADER_H)
        page._glass_cards.append(header)
        self.wb_header = header
        head = tk.Frame(header.inner, bg=CARD)
        head.pack(fill="both", expand=True, padx=16, pady=(PAGE_HEADER_PAD_Y, PAGE_HEADER_PAD_Y))
        head.columnconfigure(0, weight=1)
        tk.Label(head, text="工作台", bg=CARD, fg=TEXT_BRIGHT, font=self._f_hero, anchor="w").grid(row=0, column=0, sticky="w")
        # 副标题独占第二行并横跨整条头部，不再和右侧按钮抢列宽，窄窗口/高 DPI 下也不会被截断
        tk.Label(
            head, text="实时旁路 · 运行中直插当前任务（不打断）· 空闲时经豆包界面新建 · 支持图片",
            bg=CARD, fg=TEXT_MUTED, font=self._f_small, anchor="w", justify="left",
        ).grid(row=1, column=0, columnspan=4, sticky="w", pady=(1, 0))
        self.clear_btn = RoundedButton(
            head, "清空", self._clear_queue, height=32, radius=10,
            fill=SURFACE, hover_fill=BTN_HOVER, border=BORDER_STRONG, hover_border=ACCENT_BORDER,
            fg=TEXT_MUTED, font=self._f_small, outer_bg=CARD,
        )
        self.clear_btn.configure(width=64)
        self.clear_btn.grid(row=0, column=3, sticky="e", padx=(8, 0))
        self.refresh_btn = RoundedButton(
            head, "↻ 刷新识别", self._refresh_identify, height=32, radius=10,
            fill=SURFACE, hover_fill=BTN_HOVER, border=BORDER_STRONG, hover_border=ACCENT_BORDER,
            fg=ACCENT_TEXT, font=self._f_small, outer_bg=CARD,
        )
        self.refresh_btn.configure(width=96)
        self.refresh_btn.grid(row=0, column=2, sticky="e", padx=(8, 0))
        self.count_label = tk.Label(head, text="0 条", bg=CARD, fg=TEXT_DIM, font=self._f_small)
        self.count_label.grid(row=0, column=1, sticky="e", padx=(0, 4))

        # 左侧：Agent 检查器 + 投递控制
        self.ctx_box = RoundedBox(page, fill=CARD, border=BORDER, radius=20, outer_bg=BG)
        page._glass_cards.append(self.ctx_box)
        ctx_inner = self.ctx_box.inner
        ctx_head = tk.Frame(ctx_inner, bg=CARD)
        ctx_head.pack(fill="x", padx=14, pady=(12, 0))
        dot_cv = tk.Canvas(ctx_head, width=10, height=10, bg=CARD, highlightthickness=0, bd=0)
        dot_cv.pack(side="left", padx=(0, 6))
        dot_cv.create_oval(1, 1, 9, 9, fill=ACCENT, outline=ACCENT)
        tk.Label(ctx_head, text="当前会话", bg=CARD, fg=TEXT_BRIGHT, font=self._f_tag, anchor="w").pack(side="left")
        self.ctx_live_label = tk.Label(ctx_head, text="○ 监听检测中", bg=CARD, fg=TEXT_DIM, font=self._f_tiny, anchor="e")
        self.ctx_live_label.pack(side="right")
        self.ctx_label = tk.Label(
            ctx_inner, text="", bg=CARD, fg=TEXT_MUTED, font=self._f_small,
            anchor="w", justify="left", wraplength=256,
        )
        self.ctx_label.pack(fill="x", padx=14, pady=(8, 0))
        self.ctx_status_frame = tk.Frame(ctx_inner, bg=CARD)
        self.ctx_status_label = tk.Label(
            self.ctx_status_frame, text="状态 —", bg=CARD, fg=TEXT_MUTED, font=self._f_small, anchor="w",
        )
        self.ctx_status_label.pack(side="left")
        self.ctx_progress_label = tk.Label(
            self.ctx_status_frame, text="", bg=CARD, fg=TEXT_MUTED, font=self._f_small, anchor="e",
        )
        self.ctx_progress_label.pack(side="right")
        self.ctx_bar = ProgressBar(ctx_inner, bg=CARD, fill=ACCENT, track=BAR_IDLE, height=6)
        self.ctx_step_label = tk.Label(
            ctx_inner, text="当前步骤 —", bg=CARD, fg=TEXT_MUTED, font=self._f_small, anchor="w",
        )
        self._ctx_progress_visible = False

        self.control_box = RoundedBox(page, fill=CARD, border=BORDER, radius=20, outer_bg=BG)
        page._glass_cards.append(self.control_box)
        target_bar = tk.Frame(self.control_box.inner, bg=CARD)
        target_bar.pack(fill="both", expand=True, padx=14, pady=12)
        target_bar.columnconfigure(0, weight=1)
        tk.Label(target_bar, text="投递控制", bg=CARD, fg=TEXT_BRIGHT, font=self._f_tag, anchor="w").pack(anchor="w", pady=(0, 6))
        self.target_btn = tk.Label(
            target_bar, text="目标 Agent：自动跟随当前对话 ▾", bg=CARD, fg=ACCENT_TEXT,
            font=self._f_small, cursor="hand2", anchor="w", justify="left", wraplength=256,
        )
        self.target_btn.pack(fill="x")
        self.target_btn.bind("<Button-1>", self._open_agent_menu)
        self.target_btn.bind("<Enter>", lambda _e: self.target_btn.configure(fg=TEXT_BRIGHT))
        self.target_btn.bind("<Leave>", lambda _e: self.target_btn.configure(fg=ACCENT_TEXT))
        self.target_count_label = tk.Label(target_bar, text="", bg=CARD, fg=TEXT_DIM, font=self._f_small, anchor="w")
        self.target_count_label.pack(fill="x", pady=(1, 0))
        self.skill_btn = tk.Label(
            target_bar, text="技能：未选择 ▾", bg=CARD, fg=ACCENT_TEXT,
            font=self._f_small, cursor="hand2", anchor="w", justify="left", wraplength=256,
        )
        self.skill_btn.pack(fill="x", pady=(10, 0))
        self.skill_btn.bind("<Button-1>", self._open_skill_picker)
        self.skill_btn.bind("<Enter>", lambda _e: self.skill_btn.configure(fg=TEXT_BRIGHT))
        self.skill_btn.bind("<Leave>", lambda _e: self.skill_btn.configure(fg=ACCENT_TEXT))
        self.skill_hint_label = tk.Label(
            target_bar, text="", bg=CARD, fg=TEXT_DIM, font=self._f_small,
            cursor="hand2", anchor="w", justify="left", wraplength=256,
        )
        self.skill_hint_label.pack(fill="x", pady=(1, 0))
        self.skill_hint_label.bind("<Button-1>", self._open_router_settings)
        self.skill_hint_label.bind("<Enter>", lambda _e: self.skill_hint_label.configure(fg=TEXT))
        self.skill_hint_label.bind("<Leave>", lambda _e: self.skill_hint_label.configure(fg=TEXT_DIM))
        self._update_skill_btn()
        self.host_label = tk.Label(
            target_bar, text="Harness 初始化中…", bg=CARD, fg=TEXT_DIM, font=self._f_small,
            anchor="w", justify="left", wraplength=256,
        )
        self.host_label.pack(fill="x", pady=(8, 0))

        # 左侧：四步自述协议提示卡
        self.protocol_box = RoundedBox(page, fill=CARD, border=BORDER, radius=18, outer_bg=BG)
        page._glass_cards.append(self.protocol_box)
        proto = tk.Frame(self.protocol_box.inner, bg=CARD)
        proto.pack(fill="both", expand=True, padx=14, pady=8)
        tk.Label(proto, text="四步自述协议 · 强制附带", bg=CARD, fg=TEXT_BRIGHT, font=self._f_tag, anchor="w").pack(fill="x")
        tk.Label(
            proto, text="复述 · 自审 · 逐步自述 · 全过程自述", bg=CARD, fg=ACCENT_TEXT,
            font=self._f_small, anchor="w",
        ).pack(fill="x", pady=(3, 0))

        # 右侧：消息时间线 + 输入坞
        self.list_box = RoundedBox(page, fill=CARD, border=BORDER, radius=20, outer_bg=BG)
        page._glass_cards.append(self.list_box)
        inner = self.list_box.inner
        inner.rowconfigure(1, weight=1)
        inner.columnconfigure(0, weight=1)
        tl_head = tk.Frame(inner, bg=CARD)
        tl_head.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(12, 5))
        tk.Label(tl_head, text="消息时间线", bg=CARD, fg=TEXT_BRIGHT, font=self._f_tag, anchor="w").pack(side="left")
        for key, title in TIMELINE_FILTERS:
            chip = tk.Label(
                tl_head, text=title, bg=SURFACE, fg=TEXT_MUTED, font=self._f_tiny,
                padx=7, pady=2, bd=0, highlightthickness=0, cursor="hand2", anchor="center",
            )
            chip.pack(side="left", padx=(6, 0))
            chip.bind("<Button-1>", lambda _e, k=key: self._set_timeline_filter(k))
            chip.bind("<Enter>", lambda _e, k=key: self._hover_timeline_filter(k, True))
            chip.bind("<Leave>", lambda _e, k=key: self._hover_timeline_filter(k, False))
            self._timeline_filter_labels[key] = chip
        self._style_timeline_filters()
        self.msg = tk.Text(
            inner, bg=CARD, fg=TEXT, font=self._f_body, wrap="word",
            bd=0, highlightthickness=0, padx=14, pady=4, relief="flat",
            cursor="arrow", insertwidth=0, selectbackground=SELECT_BG,
            selectforeground=TEXT_BRIGHT, state="disabled",
        )
        self.msg.grid(row=1, column=0, sticky="nsew")
        self.scroll = SlimScrollbar(inner, command=self.msg.yview, bg=CARD, width=8)
        self.scroll.grid(row=1, column=1, sticky="ns", padx=(0, 8), pady=8)
        self.msg.configure(yscrollcommand=self.scroll.set)
        self.msg.bind("<Button-3>", self._on_msg_menu)
        self.msg.bind("<MouseWheel>", self._on_mousewheel)
        self.msg.tag_configure("idx", foreground=TEXT_DIM, font=self._f_small)
        self.msg.tag_configure("empty", foreground=TEXT_DIM, font=self._f_small, spacing1=4)
        for kind, color in TYPE_COLOR.items():
            self.msg.tag_configure(f"tag_{kind}", foreground=color, font=self._f_tag, spacing1=8)
        self.msg.tag_configure("tag_reply", foreground=ACCENT_TEXT, font=self._f_tag, spacing1=8)
        self.msg.tag_configure("tag_other", foreground=TEXT_MUTED, font=self._f_tag, spacing1=8)
        self.msg.tag_configure("tag_done", foreground=TEXT_DIM, font=self._f_tag, spacing1=8)
        self.msg.tag_configure("state_pending", foreground=ACCENT_TEXT, font=self._f_small)
        self.msg.tag_configure("state_queued", foreground=AMBER, font=self._f_small)
        self.msg.tag_configure("state_read", foreground=OK_TEXT, font=self._f_small)
        self.msg.tag_configure("state_reply", foreground=ACCENT, font=self._f_small)
        self.msg.tag_configure("state_done", foreground=TEXT_DIM, font=self._f_small)
        self.msg.tag_configure("content", foreground=TEXT, font=self._f_body, spacing3=4)
        self.msg.tag_configure("content_done", foreground=TEXT_DIM, font=self._f_body, spacing3=4)

        self.composer_box = RoundedBox(page, fill=CARD, border=BORDER, radius=20, outer_bg=BG)
        page._glass_cards.append(self.composer_box)
        comp = tk.Frame(self.composer_box.inner, bg=CARD)
        self.comp_frame = comp
        comp.pack(fill="both", expand=True, padx=12, pady=10)
        comp.columnconfigure(0, weight=1)
        comp_head = tk.Frame(comp, bg=CARD)
        comp_head.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        tk.Label(comp_head, text="发送新消息", bg=CARD, fg=TEXT_BRIGHT, font=self._f_small, anchor="w").pack(side="left")
        self.voice_btn = RoundedButton(
            comp_head, "语音输入", self._toggle_voice_input, height=28, radius=9,
            fill=SURFACE, hover_fill=BTN_HOVER, border=BORDER_STRONG, hover_border=ACCENT_BORDER,
            fg=TEXT, font=self._f_small, outer_bg=CARD,
        )
        self.voice_btn.configure(width=80)
        self.voice_btn.pack(side="right")
        self.image_btn = RoundedButton(
            comp_head, "添加图片", self._pick_images, height=28, radius=9,
            fill=SURFACE, hover_fill=BTN_HOVER, border=BORDER_STRONG, hover_border=ACCENT_BORDER,
            fg=ACCENT_TEXT, font=self._f_small, outer_bg=CARD,
        )
        self.image_btn.configure(width=80)
        self.image_btn.pack(side="right", padx=(0, 6))
        tk.Label(comp_head, text="四步协议强制", bg=CARD, fg=TEXT_DIM, font=self._f_tiny, anchor="e").pack(side="right", padx=(0, 8))
        self.input_box = RoundedBox(comp, fill=SURFACE, border=BORDER_STRONG, radius=14, outer_bg=CARD, height=76)
        self.input_box.grid(row=1, column=0, sticky="ew")
        self.input = tk.Text(
            self.input_box.inner, height=3, bg=SURFACE, fg=TEXT, font=self._f_input, wrap="word",
            bd=0, highlightthickness=0, padx=10, pady=8, relief="flat",
            insertbackground=ACCENT, insertwidth=2, selectbackground=SELECT_BG,
            selectforeground=TEXT_BRIGHT,
        )
        self.input.pack(fill="both", expand=True)
        self.input.tag_configure("placeholder", foreground=PLACEHOLDER_FG, font=self._f_input)
        self.input_placeholder = tk.Label(
            self.input_box.inner, text=self.PLACEHOLDER, bg=SURFACE, fg=PLACEHOLDER_FG,
            font=self._f_input, anchor="w", cursor="xterm",
        )
        self.input_placeholder.bind("<Button-1>", self._on_input_click_outer)
        self.input_box.bind("<Button-1>", self._on_input_click_outer)
        self.input_box.inner.bind("<Button-1>", self._on_input_click_outer)
        self._placeholder_on = False
        self._set_placeholder()
        self.input.bind("<KeyPress>", self._on_input_key)
        self.input.bind("<Button-1>", self._on_input_click_text)
        self.input.bind("<FocusIn>", self._on_input_focus_in)
        self.input.bind("<FocusOut>", self._on_input_focus_out)
        for _seq in ("<Control-v>", "<Control-V>", "<Shift-Insert>"):
            self.input.bind(_seq, self._on_input_paste)
        self.attach_strip = tk.Frame(comp, bg=CARD)
        self.attach_strip.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        self.attach_strip.grid_remove()
        self._attachment_photos = []
        btns = tk.Frame(comp, bg=CARD)
        btns.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        btns.columnconfigure(0, weight=2)
        btns.columnconfigure(1, weight=1)
        btns.columnconfigure(2, weight=1)
        btn_add = RoundedButton(
            btns, "追加需求", lambda: self._submit("add"), height=36, radius=11,
            fill=PRIMARY_FILL, hover_fill=PRIMARY_HOVER, border=PRIMARY_BORDER, hover_border=ACCENT,
            fg="#EAF9FF", font=self._f_btn, outer_bg=CARD,
        )
        btn_add.configure(width=100)
        btn_add.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        btn_ask = RoundedButton(
            btns, "单独提问", lambda: self._submit("ask"), height=36, radius=11,
            fill=SURFACE, hover_fill=BTN_HOVER, border=BORDER_STRONG, hover_border=ACCENT_BORDER,
            fg=TEXT, font=self._f_btn, outer_bg=CARD,
        )
        btn_ask.configure(width=100)
        btn_ask.grid(row=0, column=1, sticky="ew", padx=4)
        btn_stop = RoundedButton(
            btns, "停止追加", lambda: self._submit("stop"), height=36, radius=11,
            fill="#2B1620", hover_fill="#3B1D2A", border="#6E3947", hover_border="#B05A6A",
            fg=STOP_TEXT, font=self._f_btn, outer_bg=CARD,
        )
        btn_stop.configure(width=100)
        btn_stop.grid(row=0, column=2, sticky="ew", padx=(4, 0))
        page.bind("<Configure>", lambda _e: self._layout_workbench_page(), add="+")

    def _layout_workbench_page(self) -> None:
        page = self._page_frames.get("workbench")
        if page is None:
            return
        w, h = page.winfo_width(), page.winfo_height()
        if w < 120 or h < 120:
            return
        self.wb_header.place(x=16, y=12, width=w - 32, height=PAGE_HEADER_H)
        body_y = PAGE_BODY_Y
        body_h = max(180, h - body_y - 12)
        left_x, left_w = 16, 300
        right_x = left_x + left_w + 14
        right_w = max(300, w - right_x - 16)
        compact = body_h < 520
        tiny = body_h < 455
        prev_compact = bool(getattr(self, "_compact_wb", False))
        prev_tiny = bool(getattr(self, "_wb_tiny", False))
        if compact != prev_compact or tiny != prev_tiny:
            self._compact_wb = compact
            self._wb_tiny = tiny
            try:
                self.after_idle(lambda: self._update_context_bar(force=True))
            except Exception:
                pass
        control_h = 212 if compact else 228
        proto_h = 64 if compact else 68
        gap = 8 if compact else 10
        ctx_h = max(112, body_h - control_h - proto_h - gap * 2)
        self.ctx_box.place(x=left_x, y=body_y, width=left_w, height=ctx_h)
        ctrl_y = body_y + ctx_h + gap
        self.control_box.place(x=left_x, y=ctrl_y, width=left_w, height=control_h)
        proto_y = ctrl_y + control_h + gap
        if hasattr(self, "protocol_box"):
            self.protocol_box.place(x=left_x, y=proto_y, width=left_w, height=max(64, body_y + body_h - proto_y))
        extra = 0
        try:
            if self.attach_strip.winfo_ismapped():
                try:
                    self.attach_strip.update_idletasks()
                except Exception:
                    pass
                extra = self.attach_strip.winfo_reqheight() + 6
        except Exception:
            extra = 0
        comp_h = max(196, min(196 + extra, body_h - 140))
        timeline_h = max(110, body_h - comp_h - 12)
        self.list_box.place(x=right_x, y=body_y, width=right_w, height=timeline_h)
        self.composer_box.place(x=right_x, y=body_y + timeline_h + 12, width=right_w, height=comp_h)

    def _build_skills_page(self, page) -> None:
        header = RoundedBox(page, fill=CARD, border=BORDER, radius=20, outer_bg=BG, height=PAGE_HEADER_H)
        page._glass_cards.append(header)
        self.skills_header = header
        head = tk.Frame(header.inner, bg=CARD)
        head.pack(fill="both", expand=True, padx=16, pady=(PAGE_HEADER_PAD_Y, PAGE_HEADER_PAD_Y))
        head.columnconfigure(0, weight=1)
        left = tk.Frame(head, bg=CARD)
        left.grid(row=0, column=0, sticky="w")
        tk.Label(left, text="技能库", bg=CARD, fg=TEXT_BRIGHT, font=self._f_hero, anchor="w").pack(anchor="w")
        tk.Label(
            left, text=f"内置 {len(self._skills)} 个技能 · 自动自审并复核 · 双击列表项手动指定",
            bg=CARD, fg=TEXT_MUTED, font=self._f_small, anchor="w",
        ).pack(anchor="w", pady=(1, 0))
        for idx, (text, cmd) in enumerate((
            ("应用所选", self._skills_apply_selected),
            ("不使用技能", self._skills_set_none),
            ("自动识别", self._skills_set_auto),
        )):
            btn = RoundedButton(
                head, text, cmd, height=32, radius=10,
                fill=ACCENT_BG if text == "应用所选" else SURFACE,
                hover_fill=ACCENT_HOVER if text == "应用所选" else BTN_HOVER,
                border=ACCENT_BORDER if text == "应用所选" else BORDER_STRONG,
                hover_border=ACCENT, fg=ACCENT_TEXT if text == "应用所选" else TEXT,
                font=self._f_small, outer_bg=CARD,
            )
            btn.configure(width=90)
            btn.grid(row=0, column=3 - idx, sticky="e", padx=(8, 0))
        toolbar = RoundedBox(page, fill=CARD, border=BORDER, radius=18, outer_bg=BG, height=56)
        page._glass_cards.append(toolbar)
        self.skills_toolbar = toolbar
        bar = tk.Frame(toolbar.inner, bg=CARD)
        bar.pack(fill="both", expand=True, padx=14, pady=9)
        tk.Label(bar, text="搜索", bg=CARD, fg=TEXT_MUTED, font=self._f_small).pack(side="left", padx=(0, 8))
        self.skills_search_var = tk.StringVar()
        search_box = RoundedBox(bar, fill=SURFACE, border=BORDER_STRONG, radius=10, outer_bg=CARD, height=32, width=340)
        search_box.pack(side="left")
        entry = tk.Entry(
            search_box.inner, textvariable=self.skills_search_var, bg=SURFACE, fg=TEXT, insertbackground=ACCENT,
            relief="flat", highlightthickness=0, bd=0, font=self._f_body,
        )
        entry.pack(fill="both", expand=True, padx=8, pady=3)
        self.skills_search_var.trace_add("write", lambda *_a: self._populate_skills_page())
        tk.Label(bar, text="按名称 / 说明过滤 · 点击进入列表选择", bg=CARD, fg=TEXT_DIM, font=self._f_small).pack(side="right")
        chips_box = RoundedBox(page, fill=CARD, border=BORDER, radius=16, outer_bg=BG, height=44)
        page._glass_cards.append(chips_box)
        self.skills_chips_box = chips_box
        chips = tk.Frame(chips_box.inner, bg=CARD)
        chips.pack(fill="both", expand=True, padx=12, pady=7)
        self._skills_chip_labels = {}
        counts = Counter(str(sk.get("group") or "") for sk in self._skills)
        group_defs = [("all", "全部", len(self._skills))] + [
            (g, label, counts.get(g, 0))
            for g, label in (
                ("uiux", "UI/UX"), ("data", "数据"), ("video", "视频"),
                ("matt", "Matt"), ("addy", "Addy"), ("potato", "Potato"),
                ("superpowers", "Super"), ("ponytail", "Ponytail"),
            )
            if counts.get(g, 0)
        ]
        for key, label, count in group_defs:
            chip = tk.Label(
                chips, text=f"{label} {count}", bg=SURFACE, fg=TEXT_MUTED, font=self._f_tiny,
                padx=7, pady=2, bd=0, highlightthickness=0, cursor="hand2", anchor="center",
            )
            chip.pack(side="left", padx=(0, 6))
            chip.bind("<Button-1>", lambda _e, k=key: self._set_skills_group_filter(k))
            self._skills_chip_labels[key] = chip
        self._style_skills_chips()
        box = RoundedBox(page, fill=CARD, border=BORDER, radius=20, outer_bg=BG)
        page._glass_cards.append(box)
        self.skills_box = box
        inner = box.inner
        inner.rowconfigure(0, weight=1)
        inner.columnconfigure(0, weight=3)
        inner.columnconfigure(1, weight=2)
        list_wrap = tk.Frame(inner, bg=CARD)
        list_wrap.grid(row=0, column=0, sticky="nsew", padx=(14, 0), pady=(10, 4))
        list_wrap.rowconfigure(0, weight=1)
        list_wrap.columnconfigure(0, weight=1)
        self.skills_listbox = tk.Listbox(
            list_wrap, bg=CARD, fg=TEXT, selectbackground=SELECT_BG, selectforeground=TEXT_BRIGHT,
            activestyle="none", highlightthickness=0, bd=0, font=self._f_small, relief="flat",
        )
        self.skills_listbox.grid(row=0, column=0, sticky="nsew")
        self._skills_scroll = SlimScrollbar(list_wrap, command=self.skills_listbox.yview, bg=CARD, width=8)
        self._skills_scroll.grid(row=0, column=1, sticky="ns", padx=(0, 8), pady=2)
        self.skills_listbox.configure(yscrollcommand=self._skills_scroll.set)
        self.skills_listbox.bind("<<ListboxSelect>>", lambda _e: self._refresh_skill_detail())
        self.skills_listbox.bind("<Double-Button-1>", lambda _e: self._skills_apply_selected())
        self.skills_listbox.bind("<Return>", lambda _e: self._skills_apply_selected())
        detail = tk.Frame(inner, bg=CARD)
        detail.grid(row=0, column=1, sticky="nsew", padx=(12, 16), pady=(12, 6))
        detail.columnconfigure(0, weight=1)
        tk.Label(detail, text="技能详情", bg=CARD, fg=TEXT_DIM, font=self._f_tiny, anchor="w").pack(fill="x")
        self.skills_detail_title = tk.Label(
            detail, text="选择一个技能查看详情", bg=CARD, fg=TEXT_BRIGHT, font=self._f_tag,
            anchor="w", justify="left", wraplength=240,
        )
        self.skills_detail_title.pack(fill="x", pady=(6, 0))
        self.skills_detail_meta = tk.Label(
            detail, text="", bg=CARD, fg=ACCENT_TEXT, font=self._f_small,
            anchor="w", justify="left", wraplength=240,
        )
        self.skills_detail_meta.pack(fill="x", pady=(2, 0))
        self.skills_detail_desc = tk.Label(
            detail, text="按分组或搜索筛选后，点击左侧技能查看说明；双击或点“应用所选”指定。",
            bg=CARD, fg=TEXT_MUTED, font=self._f_small, anchor="nw", justify="left", wraplength=240,
        )
        self.skills_detail_desc.pack(fill="both", expand=True, pady=(8, 0))
        self.skills_detail_path = tk.Label(
            detail, text="", bg=CARD, fg=TEXT_DIM, font=self._f_tiny,
            anchor="w", justify="left", wraplength=240,
        )
        self.skills_detail_path.pack(fill="x", pady=(4, 0))
        self._skills_detail_wrap_labels = [
            self.skills_detail_title, self.skills_detail_meta,
            self.skills_detail_desc, self.skills_detail_path,
        ]
        self.skills_page_status = tk.Label(inner, text="", bg=CARD, fg=TEXT_MUTED, font=self._f_small, anchor="w")
        self.skills_page_status.grid(row=1, column=0, columnspan=2, sticky="ew", padx=16, pady=(2, 10))
        page.bind("<Configure>", lambda _e: self._layout_skills_page(), add="+")

    def _layout_skills_page(self) -> None:
        page = self._page_frames.get("skills")
        if page is None:
            return
        w, h = page.winfo_width(), page.winfo_height()
        if w < 120 or h < 120:
            return
        self.skills_header.place(x=16, y=12, width=w - 32, height=PAGE_HEADER_H)
        toolbar_y = PAGE_BODY_Y
        chips_y = toolbar_y + 56 + 8
        box_y = chips_y + 44 + 8
        self.skills_toolbar.place(x=16, y=toolbar_y, width=w - 32, height=56)
        self.skills_chips_box.place(x=16, y=chips_y, width=w - 32, height=44)
        self.skills_box.place(x=16, y=box_y, width=w - 32, height=max(140, h - box_y - 12))
        detail_wrap = max(170, (w - 32) * 2 // 5 - 32)
        for lbl in getattr(self, "_skills_detail_wrap_labels", []):
            try:
                lbl.configure(wraplength=detail_wrap)
            except Exception:
                pass

    def _populate_skills_page(self) -> None:
        lb = getattr(self, "skills_listbox", None)
        if lb is None:
            return
        try:
            q = self.skills_search_var.get().strip().lower()
        except Exception:
            q = ""
        lb.delete(0, "end")
        self._skills_view = []
        group = str(getattr(self, "_skills_group_filter", "all") or "all")
        for sk in self._skills:
            if group != "all" and str(sk.get("group") or "") != group:
                continue
            hay = f"{sk.get('group', '')} {sk.get('group_label', '')} {sk.get('name', '')} {sk.get('desc', '')}".lower()
            if q and q not in hay:
                continue
            self._skills_view.append(sk)
            desc = str(sk.get("desc") or "").replace("\n", " ")
            grp = str(sk.get("short_group") or sk.get("group_label") or sk.get("group") or "")
            lb.insert("end", f"  [{grp}]  {sk.get('name', '')}")
        self._refresh_skill_detail()
        self._update_skills_page_status()

    def _style_skills_chips(self) -> None:
        active_key = str(getattr(self, "_skills_group_filter", "all") or "all")
        for key, chip in getattr(self, "_skills_chip_labels", {}).items():
            active = key == active_key
            try:
                chip.configure(bg=ACCENT_BG if active else SURFACE, fg=ACCENT_TEXT if active else TEXT_MUTED)
            except Exception:
                pass

    def _set_skills_group_filter(self, key: str) -> None:
        if key == str(getattr(self, "_skills_group_filter", "all") or "all"):
            return
        self._skills_group_filter = key
        self._style_skills_chips()
        self._populate_skills_page()

    def _refresh_skill_detail(self) -> None:
        lb = getattr(self, "skills_listbox", None)
        title = getattr(self, "skills_detail_title", None)
        meta = getattr(self, "skills_detail_meta", None)
        desc = getattr(self, "skills_detail_desc", None)
        path = getattr(self, "skills_detail_path", None)
        if lb is None or title is None or meta is None or desc is None or path is None:
            return
        try:
            sel = lb.curselection()
        except Exception:
            sel = ()
        if not sel or sel[0] >= len(getattr(self, "_skills_view", []) or []):
            title.configure(text="选择一个技能查看详情", fg=TEXT_BRIGHT)
            meta.configure(text="")
            desc.configure(text="按分组或搜索筛选后，点击左侧技能查看说明；双击或点“应用所选”指定。")
            path.configure(text="")
            return
        sk = self._skills_view[sel[0]]
        title.configure(text=str(sk.get("name") or "未命名技能"), fg=TEXT_BRIGHT)
        group_label = str(sk.get("group_label") or sk.get("group") or "未分组")
        meta.configure(text=f"{group_label} · {sk.get('id') or ''}")
        desc.configure(text=str(sk.get("desc") or "（暂无说明）"))
        raw_path = str(sk.get("path") or "").strip()
        rel = ""
        if raw_path:
            try:
                rel = str(Path(raw_path).resolve().relative_to(base_dir().resolve())).replace("\\", "/")
            except Exception:
                rel = Path(raw_path).name
            if rel.startswith("side_skills/"):
                rel = rel[len("side_skills/"):]
        path.configure(text=(f"技能文件：{rel}" if rel else ""))

    def _skills_apply_selected(self) -> None:
        lb = getattr(self, "skills_listbox", None)
        if lb is None:
            return
        try:
            sel = lb.curselection()
        except Exception:
            sel = ()
        if not sel or sel[0] >= len(self._skills_view):
            self._set_status("请先在技能列表中选择一个技能", error=True)
            return
        self._select_skill(self._skills_view[sel[0]])

    def _skills_set_auto(self) -> None:
        self._set_skill_auto()

    def _skills_set_none(self) -> None:
        self._set_skill_none()

    def _update_skills_page_status(self) -> None:
        lbl = getattr(self, "skills_page_status", None)
        if lbl is None:
            return
        try:
            mode = getattr(self, "_skill_mode", "auto")
            sk = getattr(self, "_selected_skill", None)
            if mode == "manual" and sk:
                text = f"当前：手动指定 · {sk.get('group_label', '')} / {sk.get('name', '')} · 发送时优先应用该技能"
                fg = ACCENT_TEXT
            elif mode == "none":
                text = "当前：不使用技能 · 仅发送原始需求 / 提问"
                fg = TEXT_MUTED
            else:
                rcfg = load_router_config() or {}
                if rcfg.get("enabled"):
                    text = f"当前：自动识别 · 问题分类→适配度路由（联网仅兜底）· 应用前复核技能路径与匹配依据"
                else:
                    text = "当前：自动识别 · 本地自审 · 应用前复核技能路径与匹配依据"
                fg = TEXT_MUTED
            count = len(getattr(self, "_skills_view", None) or [])
            lbl.configure(text=f"{text} · 列表 {count}/{len(self._skills)}", fg=fg)
        except Exception:
            pass

    def _diagnostic_text(self) -> str:
        now = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        lines = [f"Agent Harness 诊断信息", f"时间：{now}"]
        try:
            st = self._host.store.stats()
            lines.append(
                "宿主库：消息 {total} · 待处理 {queued} · 已送达 {delivered} · 已复述 {echoed} · "
                "完成 {done} · 失败 {failed} · 撤回 {retracted} · 事件 {events}".format(
                    total=st.get("total", 0), queued=st.get("queued", 0), delivered=st.get("delivered", 0),
                    echoed=st.get("echoed", 0), done=st.get("done", 0), failed=st.get("failed", 0),
                    retracted=st.get("retracted", 0), events=st.get("events", 0),
                )
            )
        except Exception as exc:
            lines.append(f"宿主库：不可用（{_short(str(exc), 60)}）")
        try:
            live_state, live_detail = self._live_state()
            lines.append(f"旁路监听：{live_state}（{live_detail}）")
        except Exception:
            pass
        try:
            lines.append(f"当前页面：{getattr(self, '_current_page', '')} · 时间线筛选：{getattr(self, '_timeline_filter', 'all')}")
            lines.append(f"技能：{len(getattr(self, '_skills', []) or [])} · 列表筛选分组：{getattr(self, '_skills_group_filter', 'all')}")
            lines.append(f"旁路队列：{len(getattr(self, '_pending_prev', []) or [])} · 回执：{len(getattr(self, '_replies', []) or [])} · 归档：{len(getattr(self, '_archive', []) or [])}")
            st_ctx = getattr(self, '_ctx_state', {}) or {}
            lines.append(
                "上下文：fresh={fresh} · mismatch={mismatch} · 发现 Agent={agents}".format(
                    fresh=bool(st_ctx.get("fresh")), mismatch=bool(st_ctx.get("mismatch")),
                    agents=len(st_ctx.get("agents") or []),
                )
            )
        except Exception:
            pass
        lines.append("说明：停止追加仅撤回尚未并入的旁路消息，不会停止豆包桌面端里的任务。")
        return "\n".join(lines)

    def _copy_diagnostics(self) -> None:
        try:
            self._copy_text(self._diagnostic_text())
            self._set_status("诊断信息已复制到剪贴板")
        except Exception as exc:
            self._set_status(f"复制诊断失败：{_short(str(exc), 60)}", error=True)

    def _build_logs_page(self, page) -> None:
        header = RoundedBox(page, fill=CARD, border=BORDER, radius=20, outer_bg=BG, height=PAGE_HEADER_H)
        page._glass_cards.append(header)
        self.logs_header = header
        head = tk.Frame(header.inner, bg=CARD)
        head.pack(fill="both", expand=True, padx=16, pady=(PAGE_HEADER_PAD_Y, PAGE_HEADER_PAD_Y))
        head.columnconfigure(0, weight=1)
        left = tk.Frame(head, bg=CARD)
        left.grid(row=0, column=0, sticky="w")
        tk.Label(left, text="运行日志", bg=CARD, fg=TEXT_BRIGHT, font=self._f_hero, anchor="w").pack(anchor="w")
        tk.Label(
            left, text="Harness 状态机 · 消息投递与事件审计（只读）",
            bg=CARD, fg=TEXT_MUTED, font=self._f_small, anchor="w",
        ).pack(anchor="w", pady=(1, 0))
        diag = RoundedButton(
            head, "复制诊断", self._copy_diagnostics, height=32, radius=10,
            fill=SURFACE, hover_fill=BTN_HOVER, border=BORDER_STRONG, hover_border=ACCENT_BORDER,
            fg=TEXT_MUTED, font=self._f_small, outer_bg=CARD,
        )
        diag.configure(width=88)
        diag.grid(row=0, column=1, sticky="e", padx=(0, 8))
        refresh = RoundedButton(
            head, "↻ 刷新日志", lambda: self._refresh_logs_page(force=True), height=32, radius=10,
            fill=SURFACE, hover_fill=BTN_HOVER, border=BORDER_STRONG, hover_border=ACCENT_BORDER,
            fg=ACCENT_TEXT, font=self._f_small, outer_bg=CARD,
        )
        refresh.configure(width=96)
        refresh.grid(row=0, column=2, sticky="e")
        stats_box = RoundedBox(page, fill=SURFACE, border=BORDER, radius=16, outer_bg=BG, height=48)
        page._glass_cards.append(stats_box)
        self.logs_stats_box = stats_box
        self.logs_stats_label = tk.Label(stats_box.inner, text="", bg=SURFACE, fg=ACCENT_TEXT, font=self._f_small, anchor="w")
        self.logs_stats_label.pack(fill="x", padx=16, pady=11)
        box = RoundedBox(page, fill=CARD, border=BORDER, radius=20, outer_bg=BG)
        page._glass_cards.append(box)
        self.logs_box = box
        inner = box.inner
        inner.rowconfigure(0, weight=1)
        inner.columnconfigure(0, weight=1)
        self.logs_text = tk.Text(
            inner, bg=CARD, fg=TEXT, font=self._f_small, wrap="word", bd=0, highlightthickness=0,
            padx=16, pady=12, relief="flat", cursor="arrow", insertwidth=0,
            selectbackground=SELECT_BG, selectforeground=TEXT_BRIGHT, state="disabled",
        )
        self.logs_text.grid(row=0, column=0, sticky="nsew")
        self._logs_scroll = SlimScrollbar(inner, command=self.logs_text.yview, bg=CARD, width=8)
        self._logs_scroll.grid(row=0, column=1, sticky="ns", padx=(0, 8), pady=10)
        self.logs_text.configure(yscrollcommand=self._logs_scroll.set)
        self.logs_text.tag_configure("head", foreground=TEXT_BRIGHT, font=self._f_tag, spacing1=6)
        self.logs_text.tag_configure("dim", foreground=TEXT_MUTED)
        self.logs_text.tag_configure("ok", foreground=OK_TEXT)
        self.logs_text.tag_configure("warn", foreground=AMBER)
        self.logs_text.tag_configure("err", foreground=STOP_TEXT)
        self.logs_text.tag_configure("accent", foreground=ACCENT_TEXT)
        page.bind("<Configure>", lambda _e: self._layout_logs_page(), add="+")

    def _layout_logs_page(self) -> None:
        page = self._page_frames.get("logs")
        if page is None:
            return
        w, h = page.winfo_width(), page.winfo_height()
        if w < 120 or h < 120:
            return
        self.logs_header.place(x=16, y=12, width=w - 32, height=PAGE_HEADER_H)
        stats_y = PAGE_BODY_Y
        box_y = stats_y + 48 + 8
        self.logs_stats_box.place(x=16, y=stats_y, width=w - 32, height=48)
        self.logs_box.place(x=16, y=box_y, width=w - 32, height=max(140, h - box_y - 12))

    def _fmt_ts(self, ts) -> str:
        try:
            return time.strftime("%m-%d %H:%M:%S", time.localtime(float(ts)))
        except Exception:
            return "--"

    def _refresh_logs_page(self, force: bool = False) -> None:
        txt = getattr(self, "logs_text", None)
        if txt is None:
            return
        try:
            st = self._host.store.stats()
            events = self._host.store.list_events(80)
            messages = self._host.store.list_messages(40)
        except Exception as exc:
            try:
                self.logs_stats_label.configure(text=f"日志不可用：{_short(str(exc), 80)}")
            except Exception:
                pass
            return
        sig = (
            st.get("total"), st.get("events"), tuple(sorted((st.get("by_state") or {}).items())), len(messages),
        )
        if not force and sig == getattr(self, "_logs_sig", None):
            return
        self._logs_sig = sig
        try:
            summary = (
                f"消息 {st.get('total', 0)} · 待处理 {st.get('queued', 0)} · 已送达 {st.get('delivered', 0)} · "
                f"已复述 {st.get('echoed', 0)} · 完成 {st.get('done', 0)} · 失败 {st.get('failed', 0)} · "
                f"撤回 {st.get('retracted', 0)} · 事件 {st.get('events', 0)}"
            )
            self.logs_stats_label.configure(text=summary)
        except Exception:
            pass
        txt.configure(state="normal")
        txt.delete("1.0", "end")

        def put(s: str, tag: str | None = None) -> None:
            txt.insert("end", s, (tag,) if tag else ())

        put("事件日志（最新在前）\n", "head")
        if not events:
            put("暂无事件\n", "dim")
        for ev in events:
            ts = self._fmt_ts(ev.get("ts"))
            kind = str(ev.get("kind") or "")
            mid = str(ev.get("message_id") or "")
            data = ev.get("data") or {}
            brief = ""
            if isinstance(data, dict):
                for key in ("adapter", "state", "error", "reason", "ok", "step"):
                    if key in data and data[key] not in (None, ""):
                        brief += f" {key}={_short(str(data[key]), 32)}"
            tag = "err" if ("error" in kind or "fail" in kind) else (
                "ok" if (kind.endswith(".done") or "echo" in kind or "delivered" in kind) else "accent"
            )
            put(f"{ts}  #{ev.get('seq', '')}  {kind}", tag)
            put(f"  {mid}{brief}\n", "dim")
        put("\n最近消息\n", "head")
        if not messages:
            put("暂无消息\n", "dim")
        for m in messages:
            ts = self._fmt_ts(m.get("created_at"))
            state = str(m.get("state") or "")
            kind = str(m.get("kind") or "")
            mid = str(m.get("id") or "")
            adapter = str(m.get("adapter") or "")
            skill = str(m.get("skill_name") or "")
            content = _short(re.sub(r"\s+", " ", str(m.get("content") or "")).strip(), 90)
            tag = "ok" if state in ("done", "echoed") else (
                "warn" if state in ("queued", "delivered") else "err" if state == "failed" else "dim"
            )
            put(f"{ts}  {state}", tag)
            put(
                f"  {mid} · {kind} · {adapter}" + (f" · 技能 {skill}" if skill else "") + f"\n    {content}\n",
                "dim",
            )
        txt.configure(state="disabled")

    def _build_settings_page(self, page) -> None:
        header = RoundedBox(page, fill=CARD, border=BORDER, radius=20, outer_bg=BG, height=PAGE_HEADER_H)
        page._glass_cards.append(header)
        self.settings_header = header
        head = tk.Frame(header.inner, bg=CARD)
        head.pack(fill="both", expand=True, padx=16, pady=(PAGE_HEADER_PAD_Y, PAGE_HEADER_PAD_Y))
        tk.Label(head, text="设置", bg=CARD, fg=TEXT_BRIGHT, font=self._f_hero, anchor="w").pack(anchor="w")
        tk.Label(head, text="联网自审、数据存储与使用说明", bg=CARD, fg=TEXT_MUTED, font=self._f_small, anchor="w").pack(anchor="w", pady=(1, 0))
        self._settings_cards = []
        self._settings_wrap_labels = []
        card_router = self._settings_card(page, 0, 0, "联网自审")
        self.settings_router_label = tk.Label(
            card_router, text="", bg=CARD, fg=TEXT, font=self._f_small,
            anchor="w", justify="left", wraplength=380,
        )
        self.settings_router_label.pack(fill="x", padx=16, pady=(0, 10))
        self._settings_wrap_labels.append(self.settings_router_label)
        RoundedButton(
            card_router, "打开联网自审设置", self._open_router_settings, height=32, radius=10,
            fill=ACCENT_BG, hover_fill=ACCENT_HOVER, border=ACCENT_BORDER, hover_border=ACCENT,
            fg=ACCENT_TEXT, font=self._f_small, outer_bg=CARD,
        ).pack(fill="x", padx=16, pady=(0, 14))
        card_data = self._settings_card(page, 0, 1, "数据与存储")
        self.settings_data_label = tk.Label(
            card_data, text="", bg=CARD, fg=TEXT_MUTED, font=self._f_small,
            anchor="w", justify="left", wraplength=380,
        )
        self.settings_data_label.pack(fill="x", padx=16, pady=(0, 14))
        self._settings_wrap_labels.append(self.settings_data_label)
        card_usage = self._settings_card(page, 1, 0, "使用方式与快捷键")
        usage = tk.Label(
            card_usage,
            text=(
                "1. 选目标 Agent，输入文字或添加图片。\n"
                "2. 发送前自动自审需求、匹配并复核技能。\n"
                "3. 运行中作为新消息并入；空闲时新建任务。\n"
                "4. 四步协议：复述、自审、逐步自述、全过程。\n"
                "5. 停止追加只撤回未并入消息。\n"
                "6. 不会停止豆包桌面端里的任务。"
            ),
            bg=CARD, fg=TEXT, font=self._f_small, anchor="nw", justify="left", wraplength=380,
        )
        usage.pack(fill="x", padx=16, pady=(0, 8))
        self._settings_wrap_labels.append(usage)
        card_about = self._settings_card(page, 1, 1, "关于")
        about = tk.Label(
            card_about,
            text=(
                "Agent Harness · 豆包专属工作台\n"
                f"Harness · 豆包直连 · {len(self._skills)} 个内置技能\n"
                "支持：运行中直插当前任务（不打断）· 空闲时经豆包界面新建 · 图片随文字发送\n"
                "单实例 · 配置记忆 · 仅服务豆包"
            ),
            bg=CARD, fg=TEXT_MUTED, font=self._f_small, anchor="w", justify="left", wraplength=380,
        )
        about.pack(fill="x", padx=16, pady=(0, 14))
        self._settings_wrap_labels.append(about)
        page.bind("<Configure>", lambda _e: self._layout_settings_page(), add="+")

    def _settings_card(self, parent, row: int, col: int, title: str):
        box = RoundedBox(parent, fill=CARD, border=BORDER, radius=20, outer_bg=BG)
        page = getattr(self, "_page_frames", {}).get("settings")
        if page is not None:
            page._glass_cards.append(box)
        self._settings_cards.append((box, row, col))
        tk.Label(box.inner, text=title, bg=CARD, fg=TEXT_BRIGHT, font=self._f_tag, anchor="w").pack(fill="x", padx=16, pady=(13, 8))
        return box.inner

    def _layout_settings_page(self) -> None:
        page = self._page_frames.get("settings")
        if page is None:
            return
        w, h = page.winfo_width(), page.winfo_height()
        if w < 120 or h < 120:
            return
        self.settings_header.place(x=16, y=12, width=w - 32, height=PAGE_HEADER_H)
        body_y = PAGE_BODY_Y
        gap = 12
        bw = w - 32
        bh = max(160, h - body_y - 12)
        cw = (bw - gap) // 2
        ch = (bh - gap) // 2
        for box, row, col in self._settings_cards:
            box.place(x=16 + col * (cw + gap), y=body_y + row * (ch + gap), width=cw, height=ch)
        wrap = max(180, cw - 40)
        for lbl in self._settings_wrap_labels:
            try:
                lbl.configure(wraplength=wrap)
            except Exception:
                pass

    def _refresh_settings_page(self, force: bool = False) -> None:
        lbl_router = getattr(self, "settings_router_label", None)
        lbl_data = getattr(self, "settings_data_label", None)
        if lbl_router is None or lbl_data is None:
            return
        try:
            rcfg = load_router_config() or {}
            st = self._host.store.stats()
        except Exception:
            rcfg, st = {}, {}
        sig = (bool(rcfg.get("enabled")), str(rcfg.get("model") or ""), str(rcfg.get("url") or ""),
               st.get("total"), st.get("events"))
        if not force and sig == getattr(self, "_settings_sig", None):
            return
        self._settings_sig = sig
        try:
            enabled = bool(rcfg.get("enabled"))
            key_note = "已配置 Key" if str(rcfg.get("api_key") or "").strip() else "未配置 Key（免费端点可留空）"
            lbl_router.configure(
                text=(
                    f"状态：{'已开启' if enabled else '已关闭（使用本地自审）'}\n"
                    f"自审模型：{rcfg.get('model') or '默认'}\n"
                    f"端点：{_short(str(rcfg.get('url') or ''), 42)}\n"
                    f"凭证：{key_note}\n"
                    "用途：发送前联网审阅需求并匹配技能；不改变豆包对话模型。"
                )
            )
            try:
                db_size = (base_dir() / "harness.db").stat().st_size
            except Exception:
                db_size = 0
            lbl_data.configure(
                text=(
                    f"数据目录：{_short(str(base_dir()), 44)}\n"
                    f"配置目录：{_short(str(config_file().parent), 44)}\n"
                    f"Harness 数据库：{db_size} B · 消息 {st.get('total', 0)} · 事件 {st.get('events', 0)}\n"
                    f"技能清单：side_skills/manifest.json · {len(self._skills)} 项\n"
                    f"图片缓存：{_short(str(attachment_dir()), 44)}"
                )
            )
        except Exception:
            pass

    def _on_mousewheel(self, event):
        self.msg.yview_scroll(int(-event.delta / 120) or (-1 if event.delta > 0 else 1), "units")
        return "break"

    # ---------- 初始定位（独立小工具窗，不贴靠、不跟随）
    def _cfg_int(self, key: str, default: int, lo: int, hi: int) -> int:
        value = self._cfg.get(key)
        if isinstance(value, (int, float)):
            return max(lo, min(hi, int(value)))
        return default

    def _init_geometry(self) -> None:
        """固定工作台尺寸：启动时按屏幕可用范围取 1180×780（小屏等比收窄），运行期禁止被拉伸/最大化，避免窗口忽大忽小。"""
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        avail_w = max(760, sw - 60)
        avail_h = max(520, sh - 110)
        w = int(min(1180, avail_w))
        h = int(min(780, avail_h))
        self._fixed_size = (w, h)
        cx, cy = self._cfg.get("x"), self._cfg.get("y")
        if (self._cfg.get("v") == CONFIG_VERSION and isinstance(cx, int) and isinstance(cy, int)
                and 0 <= cx <= sw - 120 and 0 <= cy <= sh - 120):
            x, y = cx, cy
        else:
            x, y = (sw - w) // 2, max(24, (sh - h) // 2)
        x = max(0, min(x, sw - w))
        y = max(0, min(y, sh - h))
        try:
            self.resizable(False, False)
        except Exception:
            pass
        try:
            self.minsize(w, h)
        except Exception:
            pass
        self._program_move = True
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.update_idletasks()
        self._program_move = False
        self._size = (self.winfo_width(), self.winfo_height())

    def _on_configure(self, event) -> None:
        if event.widget is not self or self._program_move:
            return
        self._size = (self.winfo_width(), self.winfo_height())
        self._schedule_save()

    def _schedule_save(self) -> None:
        if self._save_job is not None:
            try:
                self.after_cancel(self._save_job)
            except Exception:
                pass
        self._save_job = self.after(500, self._save_state)

    def _save_state(self) -> None:
        self._save_job = None
        try:
            if self.state() != "normal":
                return
        except Exception:
            pass
        fw, fh = getattr(self, "_fixed_size", (self.winfo_width(), self.winfo_height()))
        save_config({
            "v": CONFIG_VERSION,
            "w": int(fw),
            "h": int(fh),
            "x": self.winfo_x(),
            "y": self.winfo_y(),
        })

    def _on_close(self) -> None:
        try:
            self._disable_windows_drop()
        except Exception:
            pass
        try:
            self._voice.stop()
        except Exception:
            pass
        try:
            self._stop_live_listener()
        except Exception:
            pass
        if self._voice_tick_job is not None:
            try:
                self.after_cancel(self._voice_tick_job)
            except Exception:
                pass
            self._voice_tick_job = None
        if self._tick_job is not None:
            try:
                self.after_cancel(self._tick_job)
            except Exception:
                pass
        if self._save_job is not None:
            try:
                self.after_cancel(self._save_job)
            except Exception:
                pass
        try:
            self._save_state()
        except Exception:
            pass
        self.destroy()

    # ---------- 运行上下文（Agent / 线程 / 对话 / 任务）
    def _prune_auto_session_contexts(self, now: float | None = None) -> None:
        """清理会话已不活跃的自动识别上下文；显式上下文已写终态时也立即让位。"""
        now = time.time() if now is None else now
        cdir = CONTEXT_FILE.parent / AGENT_DIR_NAME
        if not cdir.is_dir():
            return
        main = None
        try:
            main_obj = json.loads(CONTEXT_FILE.read_text(encoding="utf-8"))
            if isinstance(main_obj, dict):
                main = main_obj
        except (OSError, ValueError):
            pass
        terminal = {"done", "completed", "stopped", "idle", "error", "failed",
                    "已完成", "已停止", "空闲", "出错"}
        for fp in cdir.glob(f"{AUTO_SESSION_PREFIX}*.json"):
            try:
                obj = json.loads(fp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(obj, dict):
                continue
            probe = probe_session_activity(obj, now)
            try:
                obj_hb = float(obj.get("heartbeat") or 0.0)
            except (TypeError, ValueError):
                obj_hb = 0.0
            # 后台监听仍在刷新自动上下文心跳：长任务期间即使 workspace 文件暂时没更新，也保持运行中
            sticky_alive = (now - obj_hb) <= AUTO_STICKY_GRACE
            drop = (not probe) or ((not sticky_alive) and probe["age"] > SESSION_ACTIVE_WINDOW)
            if not drop and main:
                same_agent = (
                    str(main.get("agent_id") or "") == str(obj.get("agent_id") or "")
                    or (not main.get("agent_id") and str(main.get("thread") or "") == str(obj.get("thread") or ""))
                )
                m_status = str(main.get("status") or "").strip()
                try:
                    m_hb = float(main.get("heartbeat") or 0)
                except (TypeError, ValueError):
                    m_hb = 0.0
                if same_agent and m_status.lower() in terminal and m_hb >= probe.get("trigger_mtime", probe["mtime"]) - 1.0:
                    drop = True
            if drop:
                try:
                    fp.unlink(missing_ok=True)
                except OSError:
                    pass

    def _apply_session_liveness(self, entry: dict, now: float) -> None:
        """把真正活跃的豆包会话上下文提升为运行中（不依赖 Agent 手工重写 side_context）。"""
        if entry.get("auto_session"):
            entry["_auto_session"] = True
            probe = probe_session_activity(entry, now)
            if probe:
                entry["_probe_mtime"] = max(
                    float(entry.get("_probe_mtime") or 0.0), float(probe.get("mtime") or 0.0)
                )
            try:
                entry_hb = float(entry.get("_hb") or entry.get("heartbeat") or 0.0)
            except (TypeError, ValueError):
                entry_hb = 0.0
            hb_fresh = (now - entry_hb) <= AUTO_STICKY_GRACE
            recent = bool(probe and probe["age"] <= SESSION_ACTIVE_WINDOW)
            if hb_fresh or recent:
                entry["status"] = "running"
                entry["_hb"] = now
                entry["_age"] = 0.0
            return
        if _context_phase(entry) == "active":
            age = entry.get("_age")
            if isinstance(age, (int, float)) and age <= CONTEXT_TTL:
                return
        probe = probe_session_activity(entry, now)
        if not probe or probe["age"] > SESSION_ACTIVE_WINDOW:
            return
        if probe.get("trigger_mtime", probe["mtime"]) <= (entry.get("_hb") or 0.0) + 1.0:
            return
        entry["_auto_session"] = True
        entry["status"] = "running"
        entry["_hb"] = now
        entry["_age"] = 0.0
        if probe.get("requirement") and probe["age"] <= 900.0:
            entry["task"] = probe["requirement"]
        elif probe.get("requirement") or not str(entry.get("task") or "").strip():
            entry["task"] = "当前对话运行中任务（自动识别）"
        entry["progress"] = {"step": "检测到豆包会话运行中 · 自动识别"}

    def _invalidate_context_cache(self) -> None:
        self._ctx_cache = None
        self._ctx_cache_at = 0.0

    def _resolve_context(self, force: bool = False) -> dict:
        now = time.time()
        if not force:
            cache = getattr(self, "_ctx_cache", None)
            cache_at = getattr(self, "_ctx_cache_at", 0.0)
            if cache is not None and (now - cache_at) < CONTEXT_CACHE_SEC:
                return dict(cache)
        doubao = find_doubao_window()
        raw_title = str(doubao.get("title") or "").strip() if doubao else ""
        title = str(doubao.get("conversation") or "").strip() if doubao else ""
        if doubao:
            software = {
                "alive": True, "window": True,
                "minimized": bool(doubao.get("minimized")),
                "count": 1, "title": raw_title,
            }
        else:
            alive, count = doubao_process_alive()
            software = {"alive": alive, "window": False, "minimized": False, "count": count, "title": ""}
        self._prune_auto_session_contexts(now)
        try:
            entries, pointer = load_contexts()
        except Exception:
            entries, pointer = [], {}
        for entry in entries:
            try:
                self._apply_session_liveness(entry, now)
            except Exception:
                pass
        ctx = None
        match_mode = "none"
        manual_key = getattr(self, "_manual_agent_key", None)
        if manual_key:
            for entry in entries:
                if _context_key(entry) == manual_key:
                    ctx = entry
                    match_mode = "manual-select"
                    break
            if ctx is None:
                self._manual_agent_key = None
        forced_key = getattr(self, "_forced_bind_key", None)
        forced_title = getattr(self, "_forced_title", None)
        if ctx is None and forced_key and title and forced_title and str(title).strip() == forced_title:
            for entry in entries:
                if _context_key(entry) == forced_key:
                    ctx = entry
                    match_mode = "manual"
                    break
        if ctx is None:
            # 强制绑定只对点击“刷新识别”时的那个对话标题有效；对话一切换就自动回退并自动匹配新对话
            if forced_key:
                self._forced_bind_key = None
                self._forced_title = None
            ctx = pick_context_for_title(entries, title, pointer)
            if ctx is not None:
                match_mode = "title"
            else:
                # 窗口标题偶尔读取为空（切换/最小化瞬间）时保持上一个活跃目标，避免监听来回重启
                prev_state = getattr(self, "_ctx_state", None)
                prev_bound = prev_state.get("bound") if isinstance(prev_state, dict) else None
                if prev_bound and not title:
                    prev_key = _context_key(prev_bound)
                    for entry in entries:
                        if _context_key(entry) == prev_key and _context_phase(entry) == "active":
                            ctx = entry
                            match_mode = "auto"
                            break
                if ctx is None:
                    ctx = pick_active_context(entries, pointer)
                    match_mode = "auto" if ctx is not None else "none"
        age = ctx.get("_age") if ctx else None
        fresh = isinstance(age, (int, float)) and age <= CONTEXT_TTL
        bound = ctx or None  # 心跳过期也保留最近一次身份，不隐藏 Agent/线程/对话/任务
        # 只要选中了新鲜且运行中的 Agent，就自动按它工作；当前豆包标题没登记也不拦截、不警告
        mismatch = False
        if fresh and bound and title and match_mode == "manual-select":
            mismatch = False
        result = {
            "doubao": doubao, "title": title or None, "raw_title": raw_title,
            "software": software, "match_mode": match_mode,
            "ctx": ctx, "bound": bound, "fresh": fresh, "mismatch": mismatch, "agents": entries,
        }
        self._ctx_cache = result
        self._ctx_cache_at = time.time()
        return dict(result)

    def _read_live_heartbeats(self) -> list[dict]:
        """读取 side_live/*.json 心跳文件，按新鲜度从高到低返回。"""
        out = []
        now = time.time()
        try:
            live_dir = base_dir() / "side_live"
            if not live_dir.is_dir():
                return out
            for p in live_dir.glob("*.json"):
                try:
                    mt = p.stat().st_mtime
                    obj = json.loads(p.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if not isinstance(obj, dict):
                    continue
                hb = obj.get("heartbeat")
                ts = float(hb) if isinstance(hb, (int, float)) and not isinstance(hb, bool) else mt
                age = max(0.0, now - max(ts, mt))
                item = dict(obj)
                item["_path"] = str(p)
                item["_age"] = age
                out.append(item)
        except Exception:
            return []
        out.sort(key=lambda b: b.get("_age", 9999.0))
        return out

    def _live_heartbeat_matches(self, item, beats: list[dict] | None = None) -> bool:
        """该待并入条目是否与当前活跃监听心跳匹配（用于时间线显示“正在并入…”）。"""
        if not isinstance(item, dict):
            return False
        beats = beats if beats is not None else self._read_live_heartbeats()
        target = str(item.get("target_key") or "").strip()
        aid = str(item.get("agent_id") or "").strip()
        thread = str(item.get("thread") or "").strip()
        for b in beats or []:
            if float(b.get("_age") or 9999.0) > 4.0:
                continue
            bkey = str(b.get("key") or "").strip()
            if target and bkey and bkey == target:
                return True
            if aid and str(b.get("agent_id") or "").strip() == aid:
                return True
            if thread and str(b.get("thread") or "").strip() == thread:
                return True
        return False

    def _live_state(self) -> tuple[str, str]:
        """读取 side_live/*.json 最新心跳，返回（短状态，详情）。"""
        beats = self._read_live_heartbeats()
        proc_alive = False
        try:
            proc_alive = bool(self._live_proc is not None and self._live_proc.poll() is None)
        except Exception:
            proc_alive = False
        chosen = None
        key = str(getattr(self, "_live_target_key", "") or "")
        for b in beats:
            if key and str(b.get("key") or "") == key:
                chosen = b
                break
        if chosen is None and beats:
            chosen = beats[0]
        if chosen is not None:
            age = float(chosen.get("_age") or 0.0)
            if age <= 2.5:
                return "● LIVE", f"心跳 {age:.1f}s 前"
            if age <= 8.0:
                return "● 监听中", f"心跳 {age:.1f}s 前"
        if proc_alive:
            return "● 正在接入", "实时监听进程已启动，等待首个心跳"
        try:
            active = self._task_active_for_merge()
        except Exception:
            active = False
        if active:
            return "○ 接入中", "运行中上下文已绑定，正在拉起实时监听"
        return "○ 空闲", "当前没有运行中的任务"

    def _update_ctx_live_label(self) -> None:
        lbl = getattr(self, "ctx_live_label", None)
        if lbl is None:
            return
        try:
            text, detail = self._live_state()
        except Exception:
            text, detail = "○ 检测中", ""
        if text == "● LIVE":
            fg = ACCENT
        elif text.startswith("●"):
            fg = AMBER
        else:
            fg = TEXT_DIM
        sig = (text, fg, detail)
        if sig == getattr(self, "_ctx_live_sig", None):
            return
        self._ctx_live_sig = sig
        self._ctx_live_detail = detail
        try:
            lbl.configure(text=text, fg=fg)
        except Exception:
            pass

    def _listener_command(self) -> list[str] | None:
        base = base_dir()
        exe = base / AGENT_POLL_EXE_NAME
        if exe.is_file():
            return [str(exe)]
        if getattr(sys, "frozen", False):
            return None
        py = base / AGENT_POLL_NAME
        if py.is_file():
            return [sys.executable, str(py)]
        return None

    def _kill_proc_tree(self, proc) -> None:
        if proc is None:
            return
        try:
            if proc.poll() is not None:
                return
        except Exception:
            return
        pid = getattr(proc, "pid", None)
        if os.name == "nt" and pid:
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=0x08000000, timeout=3,
                )
            except Exception:
                pass
        try:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=0.6)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def _stop_live_listener(self) -> None:
        proc = getattr(self, "_live_proc", None)
        self._live_proc = None
        self._live_target_sig = None
        self._live_target_key = ""
        self._live_ctx_rel = ""
        if proc is not None:
            self._kill_proc_tree(proc)

    def _retire_auto_context(self, rel: str) -> None:
        """自动识别上下文超过活跃窗口后收回，避免旧监听把已结束会话一直标成运行中。"""
        if not rel:
            return
        try:
            base = base_dir().resolve()
            path = (base / rel).resolve()
            path.relative_to(base / AGENT_DIR_NAME)
            if not path.name.startswith(AUTO_SESSION_PREFIX):
                return
            obj = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(obj, dict):
                return
            obj["status"] = "idle"
            obj["heartbeat"] = time.time()
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)
        except Exception:
            pass

    def _sync_live_listener(self, force: bool = False) -> None:
        """确保运行中上下文始终有常驻监听：目标变化自动切换，进程退出自动重启。"""
        now = time.time()
        if not force and (now - float(getattr(self, "_live_last_check", 0.0) or 0.0)) < LIVE_CHECK_SEC:
            return
        self._live_last_check = now
        state = self._ctx_state or {}
        bound = state.get("bound") or {}
        try:
            active = bool(bound) and self._task_active_for_merge()
        except Exception:
            active = False
        if not active:
            if getattr(self, "_live_proc", None) is not None:
                self._stop_live_listener()
            self._live_error = ""
            return
        key = _context_key(bound)
        if bound.get("_auto_session") or bound.get("_discovered") or bound.get("auto_session"):
            try:
                probe = probe_session_activity(bound, now)
            except Exception:
                probe = None
            if probe is not None and probe.get("age", 0.0) > SESSION_ACTIVE_WINDOW:
                self._stop_live_listener()
                safe = hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]
                self._retire_auto_context(f"{AGENT_DIR_NAME}/{AUTO_SESSION_PREFIX}{safe}.json")
                self._invalidate_context_cache()
                return
        rel = self._ctx_rel_for_live(bound, key)
        if not rel:
            self._live_error = "无法写入实时监听上下文"
            return
        sig = (
            rel, key, str(bound.get("agent_id") or ""), str(bound.get("thread") or ""),
            str(bound.get("agent") or ""), str(bound.get("conversation") or ""),
        )
        proc = getattr(self, "_live_proc", None)
        try:
            proc_alive = bool(proc is not None and proc.poll() is None)
        except Exception:
            proc_alive = False
        if proc_alive and sig == getattr(self, "_live_target_sig", None):
            return
        if proc is not None:
            self._stop_live_listener()
        last_sig = getattr(self, "_live_last_sig", None)
        last_at = float(getattr(self, "_live_last_spawn_at", 0.0) or 0.0)
        if sig == last_sig and (now - last_at) < 1.5:
            return
        base_cmd = self._listener_command()
        if not base_cmd:
            self._live_error = "未找到 side_agent_poll 监听程序"
            return
        cmd = list(base_cmd) + [
            "--live", str(int(LIVE_TIMEOUT)),
            "--context-file", rel,
            "--parent-pid", str(os.getpid()),
        ]
        for flag, field in (
            ("--agent-id", "agent_id"), ("--thread", "thread"),
            ("--agent", "agent"), ("--conversation", "conversation"),
        ):
            val = str(bound.get(field) or "").strip()
            if val:
                cmd += [flag, val]
        log_fp = None
        try:
            log_path = base_dir() / LIVE_LOG_NAME
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_fp = open(log_path, "a", encoding="utf-8", errors="replace", buffering=1)
            kwargs = {
                "stdout": log_fp, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL,
                "cwd": str(base_dir()),
            }
            if os.name == "nt":
                kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
            proc = subprocess.Popen(cmd, **kwargs)
        except Exception as exc:
            self._live_error = f"启动实时监听失败：{exc}"
            self._live_proc = None
            return
        finally:
            if log_fp is not None:
                try:
                    log_fp.close()
                except Exception:
                    pass
        self._live_proc = proc
        self._live_target_sig = sig
        self._live_last_sig = sig
        self._live_last_spawn_at = now
        self._live_target_key = key
        self._live_ctx_rel = rel
        self._live_started_at = now
        self._live_error = ""

    @staticmethod
    def _age_text(age) -> str:
        if not isinstance(age, (int, float)):
            return "无心跳"
        age = max(0, int(age))
        if age < 60:
            return f"{age} 秒前"
        if age < 3600:
            return f"{age // 60} 分钟前"
        if age < 86400:
            return f"{age // 3600} 小时前"
        return f"{age // 86400} 天前"

    @staticmethod
    def _status_display(ctx: dict, fresh: bool):
        raw = ctx.get("status")
        key = str(raw).strip() if isinstance(raw, str) else ""
        if not key:
            if fresh:
                return "进行中", ACCENT_TEXT, ACCENT
            return "未刷新", TEXT_MUTED, BAR_IDLE
        meta = STATUS_META.get(key) or STATUS_META.get(key.lower())
        if meta:
            label, text_color, bar_color = meta
        else:
            label, text_color, bar_color = _short(key, 12), TEXT_MUTED, BAR_IDLE
        if not fresh and label in ACTIVE_STATUS_LABELS:
            return f"{label} · 未刷新", AMBER, AMBER
        return label, text_color, bar_color

    @staticmethod
    def parse_progress(ctx: dict) -> dict:
        """把 progress（dict / "2/5" / "40%" / 数字）归一成 百分比 + 进度文字 + 当前步骤。"""
        prog = ctx.get("progress")
        step_text = str(ctx.get("current_step") or ctx.get("step_text") or "").strip()
        current = total = percent = None
        text = ""
        if isinstance(prog, dict):
            for k in ("current", "done", "value"):
                num = _to_float(prog.get(k))
                if num is not None:
                    current = num
                    break
            total = _to_float(prog.get("total"))
            percent = _to_float(prog.get("percent", prog.get("pct")))
            step_val = prog.get("step")
            if isinstance(step_val, str) and step_val.strip():
                if not step_text:
                    step_text = step_val.strip()
            elif current is None:
                current = _to_float(step_val)
            text = str(prog.get("text") or prog.get("label") or "").strip()
        elif isinstance(prog, (int, float)) and not isinstance(prog, bool):
            percent = _to_float(prog)
        elif isinstance(prog, str):
            s = prog.strip()
            m = re.search(r"(\d+)\s*/\s*(\d+)", s)
            if m:
                current, total = float(m.group(1)), float(m.group(2))
            m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%", s)
            if m_pct:
                percent = float(m_pct.group(1))
            residual = s
            if m:
                residual = residual.replace(m.group(0), " ", 1)
            if m_pct:
                residual = residual.replace(m_pct.group(0), " ", 1)
            residual = residual.strip(" ·|-—")
            if residual and not step_text:
                step_text = residual
            if not m and not m_pct:
                text = s
        if total is not None and total <= 0:
            total = None
        if total and current is not None and percent is None:
            percent = current / total * 100.0
        if percent is not None:
            percent = max(0.0, min(100.0, percent))
        pct_text = f"{int(round(percent))}%" if percent is not None else ""
        if current is not None and total:
            label = f"步骤 {int(round(current))}/{int(round(total))} · {pct_text}" if pct_text else f"步骤 {int(round(current))}/{int(round(total))}"
        elif pct_text:
            label = f"进度 {pct_text}"
        elif text:
            label = _short(text, 16)
        else:
            label = "—"
        if not step_text and text and (current is not None or percent is not None):
            step_text = text
        return {"percent": percent, "label": label, "step": _short(step_text, 20) if step_text else "—"}

    def _show_ctx_progress(self, show: bool) -> None:
        if show:
            if not self._ctx_progress_visible:
                self.ctx_status_frame.pack(fill="x", padx=12, pady=(5, 0))
                self.ctx_bar.pack(fill="x", padx=12, pady=(5, 0))
                self.ctx_step_label.pack(fill="x", padx=12, pady=(4, 6))
                self.ctx_box.configure(height=230)
                self._ctx_progress_visible = True
        elif self._ctx_progress_visible:
            self.ctx_status_frame.pack_forget()
            self.ctx_bar.pack_forget()
            self.ctx_step_label.pack_forget()
            self.ctx_box.configure(height=130)
            self._ctx_progress_visible = False

    def _pending_mode(self) -> str:
        """live=任务运行中；idle=任务已完成/暂停/空闲；waiting=上下文未刷新/未绑定。"""
        state = getattr(self, "_ctx_state", None) or {}
        bound, fresh = state.get("bound"), state.get("fresh")
        if not bound or not fresh:
            return "waiting"
        label = self._status_display(bound, True)[0]
        return "live" if label == "进行中" else "idle"

    def _update_sidebar_status(self, sw_info=None) -> None:
        side = getattr(self, "sidebar", None)
        if side is None:
            return
        if sw_info is None:
            try:
                sw_info = (self._resolve_context().get("software") or {})
            except Exception:
                sw_info = {}
        if sw_info.get("window"):
            side.set_connection(True, "实时旁路 · 已连接")
        elif sw_info.get("alive"):
            side.set_connection(True, "后台运行 · 窗口不可用")
        else:
            side.set_connection(False, "未检测到 · 等待启动")

    def _update_context_bar(self, force: bool = True) -> None:
        old_mode = self._pending_mode()
        state = self._resolve_context(force=force)
        self._ctx_state = state
        if self._pending_mode() != old_mode and getattr(self, "_pending_prev", None):
            self.render(self._pending_prev)
        bound, ctx = state["bound"], state["ctx"]
        sw_info = state.get("software") or {}
        self._update_sidebar_status(sw_info)
        if sw_info.get("window"):
            sw_text = "软件 豆包电脑版 · ● 已识别" + ("（窗口已最小化）" if sw_info.get("minimized") else "")
        elif sw_info.get("alive"):
            sw_text = "软件 豆包电脑版 · ● 已识别（后台运行，窗口不可用）"
        else:
            sw_text = "软件 豆包电脑版 · ○ 未检测到"
        if bound:
            # 多 Agent：识别到当前活跃 Agent 变化时自动切换并提示
            key = _context_key(bound)
            prev_key = self._active_agent_key
            if key != prev_key:
                self._active_agent_key = key
                if prev_key is not None and state["fresh"]:
                    new_name = agent_display_title(bound)
                    self._set_status(f"已自动识别当前 Agent：{new_name}")
            bound_active = state["fresh"] and self._status_display(bound, True)[0] in ACTIVE_STATUS_LABELS
            fallback_idle = bool(state.get("match_mode") == "auto" and state.get("title") and not bound_active)
            conv = state["title"] if fallback_idle else (bound.get("conversation") or state["title"] or "—")
            line1 = f"对话 {_short(conv, 30)}"
            fg = TEXT_MUTED
            if state["mismatch"]:
                line1 = f"对话 {_short(conv, 24)} · ⚠当前豆包 {_short(state['title'], 16)}"
                fg = AMBER
            elif fallback_idle:
                line1 += " · ○ 暂无运行任务"
            elif not state["doubao"]:
                if sw_info.get("alive"):
                    line1 += " · 窗口不可用"
                else:
                    line1 += " · 未找到豆包窗口"
            elif state["fresh"]:
                line1 += " · ● 实时" if bound_active else " · ○ 暂无运行任务"
            else:
                line1 += f" · ○ 未刷新 {self._age_text(bound.get('_age'))}"
            agent = str(bound.get("agent") or "").strip()
            agent_id = str(bound.get("agent_id") or "").strip()
            if agent and agent_id and agent != agent_id:
                agent_text = f"{_short(agent, 14)}({_short(agent_id, 16)})"
            else:
                agent_text = _short(agent or agent_id or "未知", 24)
            mode_label = "最近 Agent · 可直接输入" if fallback_idle else {
                "manual-select": "手动选择目标",
                "manual": "刷新识别锁定",
                "title": "按当前对话自动",
                "auto": "按运行中上下文自动",
            }.get(state.get("match_mode") or "none", "自动")
            thread = str(bound.get("thread") or "").strip()
            lines = [
                sw_text,
                line1,
                f"Agent {agent_text} · {mode_label}",
                f"线程 {_short(thread, 24) or '—'}",
                f"任务 {_short(bound.get('task') or '—', 24)}",
            ]
            compact_wb = bool(getattr(self, "_compact_wb", False))
            tiny_wb = bool(getattr(self, "_wb_tiny", False))
            if compact_wb:
                lines = lines[:3]
            try:
                box_w = int(self.ctx_box.winfo_width())
            except Exception:
                box_w = 0
            wrap = max(180, (box_w if box_w > 60 else 270) - 26)
            status_text, status_color, bar_color = self._status_display(bound, state["fresh"])
            prog = self.parse_progress(bound)
            ui_sig = (
                "bound", compact_wb, tiny_wb, fg, wrap, "\n".join(lines), status_text, status_color,
                prog["label"], prog["percent"], bar_color, prog["step"],
            )
            if ui_sig != getattr(self, "_ctx_ui_sig", None):
                self._ctx_ui_sig = ui_sig
                self.ctx_label.configure(text="\n".join(lines), fg=fg, wraplength=wrap)
                self.ctx_label.pack_configure(pady=(6, 0))
                self.ctx_status_label.configure(text=f"状态 ● {status_text}", fg=status_color)
                self.ctx_progress_label.configure(text=prog["label"], fg=TEXT_MUTED)
                self.ctx_bar.set_value(None if prog["percent"] is None else prog["percent"] / 100.0, color=bar_color)
                self.ctx_step_label.configure(text=f"当前步骤 {prog['step']}")
            self._show_ctx_progress(True)
            if tiny_wb:
                if self.ctx_bar.winfo_ismapped():
                    self.ctx_bar.pack_forget()
                if self.ctx_step_label.winfo_ismapped():
                    self.ctx_step_label.pack_forget()
            else:
                if not self.ctx_bar.winfo_ismapped():
                    if self.ctx_step_label.winfo_ismapped():
                        self.ctx_bar.pack(fill="x", padx=12, pady=(5, 0), before=self.ctx_step_label)
                    else:
                        self.ctx_bar.pack(fill="x", padx=12, pady=(5, 0))
                if compact_wb:
                    if self.ctx_step_label.winfo_ismapped():
                        self.ctx_step_label.pack_forget()
                elif not self.ctx_step_label.winfo_ismapped():
                    self.ctx_step_label.pack(fill="x", padx=12, pady=(4, 6))
        else:
            try:
                box_w = int(self.ctx_box.winfo_width())
            except Exception:
                box_w = 0
            wrap = max(180, (box_w if box_w > 60 else 270) - 26)
            ui_sig = ("unbound", wrap, sw_text)
            if ui_sig != getattr(self, "_ctx_ui_sig", None):
                self._ctx_ui_sig = ui_sig
                self.ctx_label.configure(
                    text=f"{sw_text}\nAgent 上下文：未绑定\n等待运行中的 Agent 写入 side_context.json",
                    fg=TEXT_DIM, wraplength=wrap,
                )
                self.ctx_label.pack_configure(pady=(6, 6))
            self._show_ctx_progress(False)
        self._update_target_btn(state)
        try:
            self._sync_live_listener(force=False)
        except Exception:
            pass

    def _refresh_identify(self, _event=None):
        """按当前豆包工作对话重新匹配 Agent 上下文，并立即切换后台直插监听目标。"""
        self.refresh_from_disk(force=True)
        self._manual_agent_key = None
        doubao = find_doubao_window()
        title = str((doubao or {}).get("conversation") or "").strip()
        raw_title = str((doubao or {}).get("title") or "").strip()
        try:
            entries, pointer = load_contexts()
        except Exception:
            entries, pointer = [], {}
        chosen = pick_context_for_title(entries, title, pointer) if title else None
        fallback = None
        if chosen is None:
            cand = pick_active_context(entries, pointer)
            if cand is not None:
                age = cand.get("_age")
                cand_fresh = isinstance(age, (int, float)) and age <= CONTEXT_TTL
                if cand_fresh and self._status_display(cand, True)[0] in ACTIVE_STATUS_LABELS:
                    fallback = cand
        if chosen is not None:
            self._forced_bind_key = _context_key(chosen)
            self._forced_title = title
        else:
            self._forced_bind_key = None
            self._forced_title = None
        self._active_agent_key = None
        self._invalidate_context_cache()
        self._update_context_bar(force=True)
        bound = (self._ctx_state or {}).get("bound") or {}
        sw_info = (self._ctx_state or {}).get("software") or {}
        if chosen is not None:
            agent = str(bound.get("agent") or bound.get("agent_id") or "未知").strip()
            status_text = self._status_display(bound, bool((self._ctx_state or {}).get("fresh")))[0]
            self._set_status(f"已刷新识别：豆包电脑版 · 对话“{_short(title, 18)}” · {agent} · {status_text}")
        elif not title:
            if sw_info.get("alive"):
                self._set_status(f"豆包软件已识别，但未找到豆包窗口（标题“{_short(raw_title or '空', 12)}”），按活跃 Agent 显示", error=True)
            else:
                self._set_status("未找到豆包窗口，无法刷新识别当前对话", error=True)
        elif fallback is not None:
            agent = str(fallback.get("agent") or fallback.get("agent_id") or "未知").strip()
            status_text = self._status_display(fallback, True)[0]
            self._set_status(
                f"已刷新识别：当前豆包对话“{_short(title, 18)}”未登记，按运行中上下文匹配 {agent} · {status_text}"
            )
        else:
            recent = (self._ctx_state or {}).get("bound") or {}
            recent_name = str(recent.get("agent") or recent.get("agent_id") or "").strip()
            if recent_name:
                self._set_status(
                    f"已识别当前对话“{_short(title, 18)}” · 暂无运行任务（最近 Agent：{recent_name}）· 可直接输入"
                )
            else:
                self._set_status(f"已识别当前对话“{_short(title, 18)}” · 暂无运行任务 · 可直接输入")
        return "break"

    def _update_target_btn(self, state: dict | None = None) -> None:
        state = state if isinstance(state, dict) else (self._ctx_state or {})
        entries = state.get("agents") or []
        bound = state.get("bound") or {}
        manual_key = getattr(self, "_manual_agent_key", None)
        if manual_key:
            name = agent_display_title(bound)
            text = f"目标 Agent：手动 · {_short(name, 18)} ▾"
        elif bound:
            name = agent_display_title(bound)
            text = f"目标 Agent：自动跟随 · {_short(name, 18)} ▾"
        else:
            text = "目标：自动跟随当前对话（暂无运行上下文）▾"
        try:
            if self.target_btn.cget("text") != text:
                self.target_btn.configure(text=text)
            count_text = f"{len(entries)} 个可发送 Agent" if entries else ""
            if self.target_count_label.cget("text") != count_text:
                self.target_count_label.configure(text=count_text)
        except Exception:
            pass

    def _open_agent_menu(self, _event=None):
        existing = getattr(self, "_agent_menu", None)
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.unpost()
                    return "break"
            except Exception:
                pass
        try:
            entries, pointer = load_contexts()
        except Exception:
            entries, pointer = [], {}
        popup = PopupMenu(self, self.target_btn, width=360)
        cur_manual = getattr(self, "_manual_agent_key", None)
        popup.add_header("选择目标 Agent", f"实时识别 {len(entries)} 个 Agent" if entries else "默认自动跟随当前对话")
        popup.add_row(
            "自动跟随当前对话", action=self._select_agent_auto, selected=not cur_manual,
            right_text="推荐" if not cur_manual else "",
        )
        if entries:
            popup.add_separator()
        ordered = sorted(
            entries,
            key=lambda e: (
                1 if _context_phase(e) == "active" else 0,
                1 if isinstance(e.get("_age"), (int, float)) and e["_age"] <= CONTEXT_TTL else 0,
                e.get("_hb", 0.0),
            ),
            reverse=True,
        )
        for e in ordered:
            key = _context_key(e)
            name = agent_display_title(e)
            age = e.get("_age")
            fresh = isinstance(age, (int, float)) and age <= CONTEXT_TTL
            status_text = self._status_display(e, fresh)[0]
            popup.add_row(
                name, action=lambda k=key: self._select_agent(k),
                selected=(cur_manual == key), sub=agent_display_subtitle(e, status_text),
            )
        popup.finish()
        self._agent_menu = popup
        return "break"

    def _select_agent(self, key: str):
        self._manual_agent_key = key
        self._forced_bind_key = None
        self._forced_title = None
        self._active_agent_key = None
        self._update_context_bar(force=True)
        state = self._ctx_state or {}
        bound = state.get("bound") or {}
        if _context_key(bound) == key:
            name = agent_display_title(bound)
            status_text = self._status_display(bound, bool(state.get("fresh")))[0]
            role_txt = agent_display_subtitle(bound, "")
            self._set_status(f"已选择 Agent：{name}" + (f"（{role_txt}）" if role_txt else "") + f" · {status_text} · 将发送到该会话")
        else:
            self._manual_agent_key = None
            self._update_context_bar()
            self._set_status("所选 Agent 已不在上下文，已恢复自动跟随", error=True)
        return "break"

    def _select_agent_auto(self, _event=None):
        self._manual_agent_key = None
        return self._refresh_identify()

    # ---------- 内置 257 技能与联网/本地需求自审自动路由
    def _update_skill_btn(self) -> None:
        try:
            mode = getattr(self, "_skill_mode", "auto")
            sk = getattr(self, "_selected_skill", None)
            self._router_cfg = load_router_config()
            if mode == "manual" and sk:
                self.skill_btn.configure(
                    text=f"技能：手动 · {sk['short_group']} · {_short(sk['name'], 26)} ▾",
                    fg=ACCENT_TEXT,
                )
                self.skill_hint_label.configure(text="手动指定 · 随下一条追加/提问附带", fg=TEXT_MUTED)
            elif mode == "none":
                self.skill_btn.configure(text="技能：不使用 ▾", fg=TEXT_MUTED)
                self.skill_hint_label.configure(
                    text=f"内置 {len(self._skills)} 个 · 点击可改为自动识别", fg=TEXT_MUTED,
                )
            else:
                self.skill_btn.configure(text="技能：自动识别 ▾", fg=ACCENT_TEXT)
                if getattr(self, "_routing", False):
                    self.skill_hint_label.configure(text="正在分类并匹配技能…", fg=ACCENT_TEXT)
                elif self._router_cfg.get("enabled"):
                    self.skill_hint_label.configure(
                        text=f"自动识别技能 · 内置{len(self._skills)}个 · 设置", fg=TEXT_MUTED,
                    )
                else:
                    self.skill_hint_label.configure(
                        text=f"本地自审需求 · 内置{len(self._skills)}个 · 开启联网", fg=TEXT_MUTED,
                    )
        except Exception:
            pass
        try:
            self._update_skills_page_status()
        except Exception:
            pass

    def _apply_router_config(self, cfg: dict) -> None:
        norm = _norm_router_config(cfg)
        save_router_config(norm)
        self._router_cfg = norm
        self._update_skill_btn()
        try:
            self._refresh_settings_page(force=True)
        except Exception:
            pass
        if norm.get("enabled"):
            self._set_status(f"已保存技能路由设置：{norm.get('model', '')} · 发送时先分类问题并匹配技能（联网仅兜底复核）")
        else:
            self._set_status("已关闭联网兜底复核，后续仅用本地分类自审需求并匹配技能")

    def _update_host_label(self) -> None:
        """刷新豆包直连状态行（本软件唯一服务豆包，不再显示宿主数量/切换）。"""
        try:
            info = self._host.snapshot(self._skills)
            st = info.get("store") or {}
            ev = int(st.get("events") or 0)
            echoed = int(st.get("echoed") or 0)
            total = int(st.get("total") or 0)
            text = (
                f"Harness · 豆包直连"
                f" · {len(self._skills)} 技能 · 已复述 {echoed}/{total} · 事件 {ev}"
            )
            self.host_label.configure(text=text, fg=TEXT_DIM)
        except Exception:
            try:
                self.host_label.configure(text="Harness 状态不可用", fg=TEXT_DIM)
            except Exception:
                pass

    def _open_host_menu(self, _event=None):
        self._set_status("本软件只服务豆包，无需选择或管理宿主")
        return "break"

    def _select_host(self, host_id: str) -> None:
        self._host_id = "doubao-file"
        self._set_status("本软件只服务豆包，不能切换宿主")

    def _open_router_settings(self, _event=None):
        dlg = getattr(self, "_net_settings", None)
        if dlg is not None:
            try:
                if dlg.winfo_exists():
                    dlg.lift()
                    dlg.focus_force()
                    return "break"
            except Exception:
                pass
        self._net_settings = NetRouterDialog(self, load_router_config(), self._apply_router_config)
        return "break"

    def _open_skill_picker(self, _event=None):
        picker = getattr(self, "_skill_picker", None)
        if picker is not None:
            try:
                if picker.winfo_exists():
                    picker.lift()
                    picker.focus_force()
                    return "break"
            except Exception:
                pass
        if not self._skills:
            self._set_status("未找到内置技能目录 side_skills", error=True)
            return "break"
        self._skill_picker = SkillPicker(
            self, self._skills, getattr(self, "_skill_mode", "auto"),
            self._selected_skill["id"] if self._selected_skill else "",
            self._select_skill, self._set_skill_auto, self._set_skill_none,
        )
        return "break"

    def _select_skill(self, skill: dict) -> None:
        self._skill_mode = "manual"
        self._selected_skill = skill
        self._update_skill_btn()
        self._set_status(
            f"已手动指定技能：{skill['group_label']} / {skill['name']} · 随下一条追加/提问附带；点“技能”可改回自动识别"
        )

    def _set_skill_auto(self) -> None:
        self._skill_mode = "auto"
        self._selected_skill = None
        self._update_skill_btn()
        self._set_status("已切换为自动识别：软件会先自审需求，再自动匹配最合适的技能")

    def _set_skill_none(self) -> None:
        self._skill_mode = "none"
        self._selected_skill = None
        self._update_skill_btn()
        self._set_status("已设为不使用技能，后续消息只发送原始需求/提问")

    def _clear_skill(self) -> None:
        self._set_skill_none()

    def _skill_fields(self) -> dict:
        if getattr(self, "_skill_mode", "auto") != "manual":
            return {}
        sk = getattr(self, "_selected_skill", None)
        if not isinstance(sk, dict):
            return {}
        return {
            "skill_mode": "manual",
            "skill_id": sk.get("id", ""),
            "skill_name": sk.get("name", ""),
            "skill_group": sk.get("group_label", ""),
            "skill_path": sk.get("path", ""),
            "skill_reason": "手动指定",
            "skill_confidence": "manual",
        }

    def _fields_from_match(self, match: dict | None, kind: str) -> dict:
        if kind not in ("add", "ask") or not isinstance(match, dict) or not match.get("skill"):
            return {}
        sk = match["skill"]
        return {
            "skill_mode": "auto",
            "skill_id": sk.get("id", ""),
            "skill_name": sk.get("name", ""),
            "skill_group": sk.get("group_label", ""),
            "skill_path": sk.get("path", ""),
            "skill_reason": str(match.get("reason") or ""),
            "skill_confidence": str(match.get("confidence") or ""),
            "skill_score": match.get("score", 0),
            "skill_fallback": bool(match.get("fallback")),
            "skill_source": str(match.get("source") or "local"),
            "skill_model": str(match.get("model") or ""),
            "skill_net_error": _short(str(match.get("net_error") or ""), 80),
            "skill_category": str(match.get("category") or ""),
            "skill_category_label": str(match.get("category_label") or ""),
            "skill_problem": _short(str(match.get("problem") or ""), 120),
            "skill_terms": _short("、".join(str(t) for t in (match.get("terms") or []) if t), 240),
        }

    def _fields_for_content(self, content: str, kind: str) -> dict:
        if kind not in ("add", "ask"):
            return {}
        mode = getattr(self, "_skill_mode", "auto")
        if mode == "none":
            return {}
        if mode == "manual":
            return self._skill_fields()
        match = auto_pick_skill(content, self._skills)
        return self._fields_from_match(match, kind)

    def _skill_status_note(self, fields: dict) -> str:
        if not fields:
            return ""
        if fields.get("skill_mode") == "auto":
            src = fields.get("skill_source") or "local"
            if src == "network":
                prefix = "联网复核→技能"
            elif src == "local_fallback":
                prefix = "本地回退→技能"
            else:
                prefix = "自审→技能"
            return (
                f" · {prefix} {fields.get('skill_group')} / {fields.get('skill_name')}"
                f"（{_short(str(fields.get('skill_reason') or ''), 30)}）"
            )
        return f" · 技能 {fields.get('skill_group')} / {fields.get('skill_name')}"

    # ---------- 输入框占位与取值（占位提示为独立 Label，不写入 Text，避免光标/输入法异常）
    def _set_placeholder(self) -> None:
        if self._placeholder_on:
            return
        if self.input.get("1.0", "end-1c"):
            return
        self.input.mark_set("insert", "1.0")
        try:
            self.input.configure(insertwidth=0, insertbackground=SURFACE)
            self.input.tag_remove("sel", "1.0", "end")
        except Exception:
            pass
        try:
            self.input_placeholder.place(x=11, y=9)
            self.input_placeholder.lift()
        except Exception:
            pass
        self._placeholder_on = True

    def _clear_placeholder(self) -> None:
        if self._placeholder_on:
            self._placeholder_on = False
            try:
                self.input_placeholder.place_forget()
            except Exception:
                pass
        try:
            self.input.configure(insertwidth=2, insertbackground=TEXT_BRIGHT)
            self.input.mark_set("insert", "1.0")
        except Exception:
            pass

    def _on_input_click_text(self, _event=None):
        if self._placeholder_on:
            self._clear_placeholder()
        try:
            self.input.focus_set()
        except Exception:
            pass
        return None

    def _on_input_click_outer(self, _event=None):
        if self._placeholder_on:
            self._clear_placeholder()
        try:
            self.input.focus_set()
            self.input.mark_set("insert", "1.0")
        except Exception:
            pass
        return "break"

    def _on_input_focus_in(self, _event=None):
        self.input_box.set_border(FOCUS_BORDER)

    def _on_input_key(self, event):
        if not self._placeholder_on:
            return None
        if event.keysym in self.NAV_KEYS and not (event.state & 0x4):
            return "break"
        self._clear_placeholder()
        return None

    def _on_input_focus_out(self, _event=None):
        self.input_box.set_border(BORDER_STRONG)
        if not self._placeholder_on and not self.input.get("1.0", "end-1c").strip():
            self._set_placeholder()

    # ---------- 图片输入：拖入 / 粘贴 / 按钮选择 / 缩略条
    def _pick_images(self, _event=None):
        try:
            paths = filedialog.askopenfilenames(
                parent=self, title="选择图片（可多选）",
                filetypes=[("图片文件", "*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff"), ("所有文件", "*.*")],
            )
        except Exception as exc:
            self._set_status(f"打开图片选择器失败：{_short(exc, 40)}", error=True)
            return "break"
        if paths:
            self._add_image_paths(list(paths))
        return "break"

    def _on_input_paste(self, _event=None):
        if self._paste_images_from_clipboard():
            return "break"
        return None

    def _paste_images_from_clipboard(self) -> bool:
        try:
            from PIL import Image, ImageGrab
        except Exception:
            return False
        try:
            data = ImageGrab.grabclipboard()
        except Exception:
            return False
        if data is None:
            return False
        if len(self._pending_images) >= MAX_PENDING_IMAGES:
            self._set_status(f"最多附带 {MAX_PENDING_IMAGES} 张图片，请先移除或发送", error=True)
            return True
        if isinstance(data, Image.Image):
            try:
                rec = save_image_attachment(pil_image=data, display_name="粘贴图片_" + time.strftime("%H%M%S") + ".png")
            except ValueError as exc:
                self._set_status(str(exc), error=True)
                return True
            self._pending_images.append(rec)
            self._render_attachments()
            self._set_status(f"已从剪贴板添加图片 {len(self._pending_images)}/{MAX_PENDING_IMAGES} · 发送时随文字一并送达所选 Agent")
            return True
        if isinstance(data, (list, tuple)):
            paths = []
            for item in data:
                try:
                    fp = Path(str(item))
                    if fp.is_file() and fp.suffix.lower() in IMAGE_EXTS:
                        paths.append(fp)
                except Exception:
                    pass
            if paths:
                self._add_image_paths(paths)
                return True
        return False

    def _add_image_paths(self, paths) -> int:
        added = 0
        errors = []
        for raw in paths or []:
            if len(self._pending_images) >= MAX_PENDING_IMAGES:
                errors.append(f"最多附带 {MAX_PENDING_IMAGES} 张图片，其余已忽略")
                break
            try:
                rec = save_image_attachment(source_path=raw)
            except ValueError as exc:
                errors.append(f"{Path(str(raw)).name}：{exc}")
                continue
            self._pending_images.append(rec)
            added += 1
        if added:
            self._render_attachments()
            note = f"已添加 {added} 张图片（共 {len(self._pending_images)}/{MAX_PENDING_IMAGES}）· 发送时随文字一并送达所选 Agent"
            if errors:
                note += f"；{errors[0]}"
            self._set_status(note)
        elif errors:
            self._set_status(errors[0], error=True)
        return added

    def _remove_pending_image(self, image_id: str):
        before = len(self._pending_images)
        self._pending_images = [it for it in self._pending_images if str(it.get("id")) != str(image_id)]
        if len(self._pending_images) != before:
            self._render_attachments()
            self._set_status(f"已移除图片（剩余 {len(self._pending_images)} 张）")
        return "break"

    def _clear_pending_images(self, _event=None):
        if not self._pending_images:
            return "break"
        self._pending_images = []
        self._render_attachments()
        self._set_status("已清空待发送图片")
        return "break"

    def _restore_images_after_failed_send(self, images) -> int:
        """发送失败时把尚未送达的图片退回输入区，避免用户重新找图。"""
        valid = [im for im in (images or []) if isinstance(im, dict) and im.get("path")]
        if not valid:
            return 0
        cur = list(getattr(self, "_pending_images", []) or [])
        cur_paths = {str(it.get("path")) for it in cur if isinstance(it, dict)}
        fresh = [im for im in valid if str(im.get("path")) not in cur_paths]
        if not fresh:
            return 0
        self._pending_images = (fresh + cur)[:MAX_PENDING_IMAGES]
        self._render_attachments()
        return len(fresh)

    def _render_attachments(self) -> None:
        strip = getattr(self, "attach_strip", None)
        if strip is None:
            return
        for child in strip.winfo_children():
            try:
                child.destroy()
            except Exception:
                pass
        self._attachment_photos = []
        imgs = list(getattr(self, "_pending_images", []) or [])
        if not imgs:
            try:
                strip.grid_remove()
            except Exception:
                pass
            try:
                self.after_idle(self._layout_workbench_page)
            except Exception:
                pass
            return
        try:
            strip.grid()
        except Exception:
            pass
        head = tk.Frame(strip, bg=CARD)
        head.pack(fill="x", pady=(0, 4))
        tk.Label(
            head, text=f"待发送图片 {len(imgs)}/{MAX_PENDING_IMAGES} · 随文字一并送达所选 Agent",
            bg=CARD, fg=TEXT_MUTED, font=self._f_small, anchor="w",
        ).pack(side="left")
        clear_lbl = tk.Label(head, text="清空图片", bg=CARD, fg=TEXT_DIM, font=self._f_small, cursor="hand2")
        clear_lbl.pack(side="right")
        clear_lbl.bind("<Button-1>", self._clear_pending_images)
        clear_lbl.bind("<Enter>", lambda _e: clear_lbl.configure(fg=TEXT))
        clear_lbl.bind("<Leave>", lambda _e: clear_lbl.configure(fg=TEXT_DIM))
        grid = tk.Frame(strip, bg=CARD)
        grid.pack(fill="x")
        try:
            from PIL import Image, ImageTk
        except Exception:
            Image = None
            ImageTk = None
        for idx, rec in enumerate(imgs):
            row, col = divmod(idx, 3)
            grid.columnconfigure(col, weight=1)
            chip_box = RoundedBox(grid, fill=SURFACE, border=BORDER_STRONG, radius=11, outer_bg=CARD, height=52)
            chip_box.grid(row=row, column=col, sticky="ew", padx=(0, 6), pady=(0, 6))
            chip = chip_box.inner
            thumb = tk.Label(chip, text="图", width=4, height=2, bg=SURFACE, fg=TEXT_DIM, font=self._f_small)
            thumb.pack(side="left", padx=(5, 5), pady=5)
            if Image is not None and ImageTk is not None:
                try:
                    im = Image.open(rec.get("path") or "")
                    im.thumbnail((34, 34))
                    ph = ImageTk.PhotoImage(im)
                    self._attachment_photos.append(ph)
                    thumb.configure(image=ph, text="", width=0, height=0)
                    try:
                        im.close()
                    except Exception:
                        pass
                except Exception:
                    pass
            info = tk.Frame(chip, bg=SURFACE)
            info.pack(side="left", fill="x", expand=True, pady=4)
            tk.Label(info, text=_short(rec.get("name") or "图片", 16), bg=SURFACE, fg=TEXT,
                     font=self._f_small, anchor="w").pack(fill="x")
            tk.Label(info, text=f"{rec.get('width', 0)}×{rec.get('height', 0)}", bg=SURFACE, fg=TEXT_DIM,
                     font=self._f_small, anchor="w").pack(fill="x")
            rm = tk.Label(chip, text="×", bg=SURFACE, fg=TEXT_MUTED, font=self._f_tag, cursor="hand2", padx=7)
            rm.pack(side="right", fill="y")
            rm.bind("<Button-1>", lambda _e, rid=rec.get("id"): self._remove_pending_image(rid))
            rm.bind("<Enter>", lambda _e, w=rm: w.configure(fg=TEXT_BRIGHT))
            rm.bind("<Leave>", lambda _e, w=rm: w.configure(fg=TEXT_MUTED))
        try:
            self.after_idle(self._layout_workbench_page)
            self.after(40, self._layout_workbench_page)
        except Exception:
            pass

    # ---------- Windows 原生拖入图片（WM_DROPFILES）
    def _enable_windows_drop(self) -> None:
        if os.name != "nt" or getattr(self, "_drop_proc", None) is not None:
            return
        try:
            self.update_idletasks()
            user32 = ctypes.windll.user32
            shell32 = ctypes.windll.shell32
            shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
            shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
            shell32.DragQueryFileW.restype = wintypes.UINT
            shell32.DragFinish.argtypes = [ctypes.c_void_p]
            hwnd = user32.GetParent(self.winfo_id()) or self.winfo_id()
            shell32.DragAcceptFiles(wintypes.HWND(hwnd), True)
            WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
            self._drop_old_proc = None

            def _proc(h, msg, wp, lp):
                try:
                    if msg == 0x0233:
                        hdrop = ctypes.c_void_p(int(wp))
                        count = int(shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0) or 0)
                        paths = []
                        for i in range(count):
                            ln = int(shell32.DragQueryFileW(hdrop, i, None, 0) or 0)
                            buf = ctypes.create_unicode_buffer(ln + 1)
                            shell32.DragQueryFileW(hdrop, i, buf, ln + 1)
                            if buf.value:
                                paths.append(buf.value)
                        shell32.DragFinish(hdrop)
                        if paths:
                            self.after(0, lambda ps=paths: self._add_image_paths(ps))
                        return 0
                except Exception:
                    pass
                try:
                    old = getattr(self, "_drop_old_proc", None)
                    user32.CallWindowProcW.restype = ctypes.c_ssize_t
                    user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                    return user32.CallWindowProcW(ctypes.c_void_p(int(old or 0)), h, msg, wp, lp)
                except Exception:
                    return 0

            proc = WNDPROC(_proc)
            self._drop_proc = proc
            if ctypes.sizeof(ctypes.c_void_p) == 8:
                set_long = user32.SetWindowLongPtrW
                set_long.restype = ctypes.c_void_p
                set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
                old = set_long(hwnd, -4, ctypes.cast(proc, ctypes.c_void_p))
            else:
                set_long = user32.SetWindowLongW
                set_long.restype = ctypes.c_void_p
                set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
                old = set_long(hwnd, -4, ctypes.cast(proc, ctypes.c_void_p))
            self._drop_old_proc = int(old or 0)
            self._drop_hwnd = int(hwnd)
        except Exception as exc:
            self._drop_proc = None
            try:
                self._set_status(f"拖入图片初始化失败：{_short(exc, 36)}（可用“添加图片”或粘贴）", error=True)
            except Exception:
                pass

    def _disable_windows_drop(self) -> None:
        if os.name != "nt" or getattr(self, "_drop_hwnd", None) is None:
            return
        try:
            user32 = ctypes.windll.user32
            shell32 = ctypes.windll.shell32
            shell32.DragAcceptFiles(wintypes.HWND(int(self._drop_hwnd)), False)
            old = int(getattr(self, "_drop_old_proc", 0) or 0)
            if old:
                if ctypes.sizeof(ctypes.c_void_p) == 8:
                    set_long = user32.SetWindowLongPtrW
                    set_long.restype = ctypes.c_void_p
                    set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
                    set_long(int(self._drop_hwnd), -4, ctypes.c_void_p(old))
                else:
                    set_long = user32.SetWindowLongW
                    set_long.restype = ctypes.c_void_p
                    set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
                    set_long(int(self._drop_hwnd), -4, ctypes.c_void_p(old))
        except Exception:
            pass
        self._drop_hwnd = None
        self._drop_old_proc = None
        self._drop_proc = None

    def _input_text(self) -> str:
        return self.input.get("1.0", "end-1c").strip()

    def _reset_input(self) -> None:
        self._placeholder_on = False
        self.input.delete("1.0", "end")
        self.input.tag_remove("placeholder", "1.0", "end")
        self._set_placeholder()

    def _fill_input(self, content: str) -> None:
        self._clear_placeholder()
        self.input.delete("1.0", "end")
        self.input.insert("1.0", content)
        self.input.focus_set()
        self.input.mark_set("insert", "end")
        self.input.see("end")
        self._set_status("已回填到输入框，可编辑后发送")

    def _on_ctrl_enter(self, _event=None):
        self._submit("add")
        return "break"

    def _on_ctrl_shift_enter(self, _event=None):
        self._submit("ask")
        return "break"

    # ---------- 提交：支持连续多条排队，逐条自审并写入，绝不因上一条处理中而丢弃
    def _submit(self, kind: str) -> None:
        if kind == "stop":
            self._cancel_pending_submits_for_stop()
            self._stop_appending_to_running()
            return
        raw_text = self._input_text()
        images = list(getattr(self, "_pending_images", []) or [])
        if not raw_text and not images:
            self._set_status("输入内容为空，未写入", error=True)
            self.input.focus_set()
            return
        content = raw_text or "请查看我发的图片并按要求处理。"
        mode = getattr(self, "_skill_mode", "auto")
        use_net = bool(mode == "auto" and self._skills and router_enabled())
        fields = None
        if not use_net:
            fields = self._fields_for_content(content, kind) if kind in ("add", "ask") else {}
        self._submit_seq += 1
        job = {
            "id": self._submit_seq, "kind": kind, "content": content,
            "mode": mode, "use_net": use_net, "fields": fields,
            "images": images,
        }
        self._submit_queue.append(job)
        # 入队即取走文字与图片快照；用户可立刻继续输入下一条，新加的图片不会混入本条
        if images:
            self._pending_images = []
            self._render_attachments()
        self._reset_input_after_send(raw_text)
        pending_count = len(self._submit_queue) + (1 if self._submit_active is not None else 0)
        if self._submit_active is not None:
            self._set_status(
                f"已加入发送队列（第 {pending_count} 条）：{_short(content, 24)} · "
                "前一条完成后自动发送，不会漏掉"
            )
            self._update_skill_btn()
            return
        self._process_next_submit()

    def _process_next_submit(self) -> None:
        if self._submit_active is not None:
            return
        if not self._submit_queue:
            self._update_skill_btn()
            return
        job = self._submit_queue.pop(0)
        self._submit_active = job
        if job.get("use_net"):
            self._start_net_route_job(job)
            return
        try:
            self._submit_content(job["kind"], job["content"], fields_override=job.get("fields") or {},
                                 images=job.get("images") or [])
        finally:
            self._finish_submit_job(job)

    def _finish_submit_job(self, job: dict | None = None) -> None:
        if job is not None and self._submit_active is not job:
            return
        self._submit_active = None
        self._routing = False
        self._update_skill_btn()
        if self._submit_queue:
            self._set_status(f"队列中还有 {len(self._submit_queue)} 条，正在依次自动发送…")
            try:
                self.after(10, self._process_next_submit)
            except Exception:
                pass

    def _cancel_pending_submits_for_stop(self) -> None:
        """停止时取消尚未发出的排队项与联网自审，并把未发出的文字与图片回填，避免丢失。"""
        cancelled = []
        if self._submit_active is not None:
            cancelled.append(self._submit_active)
            self._submit_active = None
        cancelled.extend(self._submit_queue)
        self._submit_queue = []
        self._route_job += 1
        self._routing = False
        self._update_skill_btn()
        texts = [str(j.get("content") or "").strip() for j in cancelled
                 if isinstance(j, dict) and j.get("content") and j.get("kind") != "stop"]
        texts = [t for t in texts if t]
        restored_imgs = []
        for j in cancelled:
            if isinstance(j, dict) and j.get("kind") != "stop":
                for im in (j.get("images") or []):
                    if isinstance(im, dict) and im.get("path"):
                        restored_imgs.append(im)
        if restored_imgs:
            cur_paths = {str(it.get("path")) for it in (getattr(self, "_pending_images", []) or []) if isinstance(it, dict)}
            fresh = [im for im in restored_imgs if str(im.get("path")) not in cur_paths]
            merged = fresh + list(getattr(self, "_pending_images", []) or [])
            self._pending_images = merged[:MAX_PENDING_IMAGES]
            self._render_attachments()
        if texts:
            try:
                cur = self._input_text().strip()
                combined = "\n".join(texts + ([cur] if cur else []))
                if cur:
                    self._fill_input(combined)
                else:
                    self._fill_input("\n".join(texts))
                extra = f"，并恢复 {len(restored_imgs)} 张图片" if restored_imgs else ""
                self._set_status(f"已取消 {len(texts)} 条未发出的排队内容{extra}，并回填到输入框，可修改后重新发送")
            except Exception:
                pass
        elif restored_imgs:
            self._set_status(f"已取消未发出的图片消息，并恢复 {len(restored_imgs)} 张图片到输入区")

    def _start_net_route(self, kind: str, content: str) -> None:
        """兼容旧入口：无队列上下文时直接发起一次联网自审。"""
        self._route_job += 1
        job_id = self._route_job
        self._routing = True
        self._update_skill_btn()
        cfg = load_router_config()
        self._set_status(
            f"分类自审中：{_short(content, 26)} · 正在识别问题类别并匹配内置 {len(self._skills)} 个技能…"
        )
        skills = list(self._skills)

        def work():
            res = route_skill_network(content, skills, cfg=cfg)
            self._route_queue.put((job_id, kind, content, res))

        threading.Thread(target=work, daemon=True).start()
        self.after(80, self._poll_net_route, job_id)

    def _start_net_route_job(self, job: dict) -> None:
        self._route_job += 1
        job_id = self._route_job
        job["route_job"] = job_id
        kind, content = job["kind"], job["content"]
        self._routing = True
        self._update_skill_btn()
        cfg = load_router_config()
        pending_note = f"（队列共 {len(self._submit_queue) + 1} 条）" if self._submit_queue else ""
        self._set_status(
            f"分类自审中：{_short(content, 26)}{pending_note} · 正在识别问题类别并匹配内置 {len(self._skills)} 个技能…"
        )
        skills = list(self._skills)

        def work():
            res = route_skill_network(content, skills, cfg=cfg)
            self._route_queue.put((job_id, kind, content, res))

        threading.Thread(target=work, daemon=True).start()
        self.after(80, self._poll_net_route, job_id)

    def _poll_net_route(self, job: int) -> None:
        if not getattr(self, "_routing", False) or job != self._route_job:
            return
        got = None
        while True:
            try:
                entry = self._route_queue.get_nowait()
            except queue_mod.Empty:
                break
            if entry[0] == job:
                got = entry
                break
        if got is None:
            try:
                self.after(80, self._poll_net_route, job)
            except Exception:
                pass
            return
        _got_job, kind, content, res = got
        self._routing = False
        self._update_skill_btn()
        fields = self._fields_from_match(res, kind)
        active = self._submit_active
        try:
            self._submit_content(kind, content, fields_override=fields,
                                 images=(active.get("images") or []) if isinstance(active, dict) else [])
        finally:
            if isinstance(active, dict) and active.get("route_job") == job:
                self._finish_submit_job(active)

    def _submit_content(self, kind: str, content: str, fields_override: dict | None = None,
                        images: list | None = None) -> None:
        """侧边窗直接提交：运行中只写后台旁路队列（不操作豆包窗口）；停止按钮只做本地停止追加。"""
        if kind == "stop":
            self._stop_appending_to_running()
            return
        self._update_context_bar()
        state = self._ctx_state
        images = list(images or [])
        skill_fields_pre = (
            dict(fields_override) if isinstance(fields_override, dict)
            else (self._fields_for_content(content, kind) if kind in ("add", "ask") else {})
        )
        skill_fields, review_fields = self._review_before_send(kind, content, skill_fields_pre)
        doubao = state.get("doubao") or None
        bound = state.get("bound") or {}
        manual = bool(getattr(self, "_manual_agent_key", None))
        target_title = _target_conversation_title(bound)
        active_task = self._task_active_for_merge()
        if active_task:
            # 运行中任务：只写后台旁路队列 side_queue.json（携带默认四步协议），由宿主在正在运行的任务步骤里
            # 用 side_agent_poll --watch 阻塞读取并入；不操作豆包界面、不粘贴、不点击发送、不打断/不暂停/不重启。
            self._queue_into_running(kind, content, skill_fields, review_fields, images, bound)
            return
        if kind in ("add", "ask"):
            if doubao and bound and target_title:
                self._submit_doubao_real(kind, content, skill_fields, review_fields,
                                         bound, doubao, target_title, images=images)
                return
            elif manual:
                detail = "未找到所选 Agent" if not bound else "无法确认所选 Agent 的对话标题"
                back = self._restore_images_after_failed_send(images)
                tail = f"；已退回 {back} 张图片" if back else ""
                self._set_status(f"{detail}，未发送（避免发错会话）{tail}", error=True)
                return
            elif images:
                detail = "未找到豆包窗口" if not doubao else "无法确认目标 Agent 的对话标题"
                back = self._restore_images_after_failed_send(images)
                tail = f"，已退回 {back} 张图片" if back else ""
                self._set_status(f"{detail}，图片消息未发送（避免图片只留在本地）{tail}", error=True)
                return
        if not active_task:
            bound = state.get("bound") or {}
            target_fields = {}
            if getattr(self, "_manual_agent_key", None) and bound:
                target_fields = {"target_key": _context_key(bound)}
                for key_name in ("agent_id", "thread", "agent", "conversation"):
                    val = str(bound.get(key_name) or "").strip()
                    if val:
                        target_fields[key_name] = val
            extra = {**target_fields, **skill_fields, **review_fields, "msg_id": hc.new_msg_id(), "created_at": time.time()}
            try:
                items = append_item(kind, content, QUEUE_FILE, extra=extra or None)
                item = items[-1] if items and isinstance(items[-1], dict) else {"type": kind, "content": content, **extra}
                self._record_host_enqueue(item)
            except Exception as exc:
                self._set_status(f"写入交接失败：{exc}", error=True)
                return
            if kind != "stop":
                self._reset_input_after_send(content)
            self.refresh_from_disk(force=True)
            self._update_context_bar()
            self._update_host_label()
            skill_note = self._skill_status_note(skill_fields)
            if getattr(self, "_manual_agent_key", None) and bound:
                tname = str(bound.get("agent") or bound.get("agent_id") or "所选 Agent").strip()
                self._set_status(f"已保存给 {_short(tname, 16)} 的{TYPE_LABEL[kind]} · 该 Agent 任务启动后直接并入{skill_note}")
            else:
                self._set_status(f"已保存你的{TYPE_LABEL[kind]} · 未运行，新任务启动后直接并入{skill_note}")
            return
    def _queue_into_running(self, kind: str, content: str, skill_fields: dict, review_fields: dict,
                            images: list, bound: dict) -> bool:
        """运行中追加/提问：写后台旁路队列 side_queue.json（不操作豆包界面）；stop 只做本地停止追加。

        队列条目自带 host_content（默认四步协议 + 用户追加内容 + 不打断约束）；宿主正在运行的任务
        在自己的步骤边界用 side_agent_poll --watch 阻塞读取，一条 NEW 返回即把消息并入当前任务。
        """
        if kind == "stop":
            return self._stop_appending_to_running()
        images = list(images or [])
        tag = "旁路追加需求" if kind == "add" else "旁路单独提问"
        host_text = (
            hc.HOST_WORKFLOW_CONTRACT
            + "\n\n【运行中并入约束】本条是当前运行任务的实时追加，只能在当前任务内无缝并入并继续执行；"
              "禁止暂停、中断、中止、结束或重新开始当前任务，禁止另起新任务。"
            + f"\n\n【{tag} · 并入当前运行任务】{content}"
        )
        manifest = format_image_manifest(images)
        if manifest:
            host_text += "\n\n" + manifest
        host_text += ("\n\n【必须】收到本条后，先在本对话正文按顺序实际输出：①复述要求 ②自审 ③逐步自述 ④全过程自述，"
                      "再继续执行当前任务。只在侧窗显示回执不算完成。")
        eid = hc.new_msg_id()
        now = time.time()
        thread = str(bound.get("thread") or bound.get("conversation_id") or "")
        extra = {
            "msg_id": eid, "created_at": now, "target_key": _context_key(bound),
            "agent_id": str(bound.get("agent_id") or ""),
            "agent": str(bound.get("agent") or ""),
            "thread": thread,
            "conversation": str(bound.get("conversation") or ""),
            "host_content": host_text,
            "no_interrupt": True,
            "harness_required": kind in ("add", "ask"),
            "source": "side_panel_queue",
        }
        if images:
            extra["images"] = images
        for k, v in {**(skill_fields or {}), **(review_fields or {})}.items():
            if v not in (None, ""):
                extra[k] = v
        try:
            items = append_item(kind, content, QUEUE_FILE, extra=extra)
            item = items[-1] if items and isinstance(items[-1], dict) else {"type": kind, "content": content, **extra}
            self._record_host_enqueue(item)
        except Exception as exc:
            self._set_status(f"写入后台旁路队列失败：{exc}", error=True)
            return False
        self._reset_input_after_send(content)
        self.refresh_from_disk(force=True)
        self._update_context_bar()
        self._update_host_label()
        img_note = f" · 附图 {len(images)} 张" if images else ""
        self._set_status(
            f"后台旁路已投递 [{TYPE_LABEL.get(kind, kind)}] · 已随消息附带四步协议（复述→自审→逐步自述→全过程自述）"
            f" · 不打断/不暂停/不重启{img_note}"
        )
        return True

    def _stop_appending_to_running(self) -> bool:
        """本地停止追加：只取消侧边窗尚未发出的内容和当前运行任务尚未被读取的队列，不停止豆包任务。"""
        self._update_context_bar()
        state = self._ctx_state or {}
        bound = state.get("bound") or {}
        active_task = self._task_active_for_merge()
        removed = 0
        if active_task and bound:
            try:
                items = load_queue(QUEUE_FILE)
                kept = filter_queue_for_stop(items, bound)
                removed = len(items) - len(kept)
                if removed:
                    save_queue(kept, QUEUE_FILE)
            except Exception as exc:
                self._set_status(f"停止追加失败：{exc}", error=True)
                return False
        self.refresh_from_disk(force=True)
        self._update_context_bar()
        self._update_host_label()
        if not active_task:
            self._set_status("当前没有正在运行的任务；已取消侧边窗待发送内容，豆包任务不受影响")
        elif removed:
            self._set_status(f"已停止向当前运行任务继续追加，撤回 {removed} 条尚未并入的消息 · 豆包任务继续运行不受影响")
        else:
            self._set_status("已停止向当前运行任务继续追加 · 已取消待发送内容；豆包任务继续运行不受影响")
        return True

    def _submit_doubao_real(self, kind: str, content: str, skill_fields: dict,
                            review_fields: dict, bound: dict, doubao: dict,
                            target_title: str, images: list | None = None) -> None:
        """空闲新建任务时通过豆包窗口真实投递；任务运行中禁止调用，避免打断/暂停/重启当前任务。"""
        if self._task_active_for_merge():
            self._set_status("当前任务运行中，已阻止豆包窗口发送；运行中只允许旁路队列直插", error=True)
            return
        msg_id = hc.new_msg_id()
        now = time.time()
        images = list(images or [])
        image_paths = [str(im.get("path") or "") for im in images if isinstance(im, dict) and im.get("path")]
        target_fields = {"target_key": _context_key(bound)}
        for key_name in ("agent_id", "thread", "agent", "conversation"):
            val = str(bound.get(key_name) or "").strip()
            if val:
                target_fields[key_name] = val
        raw = {"type": kind, "content": content, "msg_id": msg_id, "created_at": now,
               "images": images, **target_fields, **(skill_fields or {}), **(review_fields or {})}
        item = dict(raw)
        try:
            env, _info = hc.build_reviewed_envelope(
                raw, skills=self._skills, hints=SKILL_ROUTING_HINTS,
                adapter=getattr(self, "_host_id", "doubao-file"),
            )
            if isinstance(env, dict):
                item = dict(env)
                item["type"], item["content"] = kind, content
                for k, v in target_fields.items():
                    item[k] = v
                item["images"] = images
        except Exception:
            pass
        text = format_bridge_text([item])
        if "复述要求" not in text or "自审" not in text:
            tag = "旁路追加需求" if kind == "add" else "旁路单独提问"
            text = HOST_FOUR_STEP_PROTOCOL + f"\n\n【{tag}】{content}"
            manifest = format_image_manifest(images)
            if manifest:
                text += "\n\n" + manifest
            item["final_prompt"] = text
        item["images"] = images
        self._record_host_enqueue(item)
        agent_name = str(bound.get("agent") or bound.get("agent_id") or "所选 Agent").strip()
        img_note = f" · 附图 {len(images)} 张" if images else ""
        self._set_status(f"当前无运行任务，正在切到豆包界面新建任务「{target_title}」· {agent_name}{img_note}…")
        try:
            self.update_idletasks()
        except Exception:
            pass
        # 仅空闲新建任务可走豆包界面；steer=False，绝不在界面上点击「引导/Steer」并入运行中任务
        res = run_doubao_bridge(
            int(doubao.get("hwnd") or 0),
            str(doubao.get("title") or ""),
            text,
            probe=False,
            target_title=target_title,
            images=image_paths,
            steer=False,
        )
        if isinstance(res, dict) and res.get("ok"):
            try:
                cur = self._host.store.get(str(item.get("msg_id") or ""))
                if cur is None or cur.get("state") == "queued":
                    self._host.deliver(item, now=time.time())
            except Exception:
                pass
            seq = self._alloc_seq()
            self._archive.append({"item": item, "state": "read", "_seq": seq})
            if len(self._archive) > self.ARCHIVE_LIMIT:
                self._archive = self._archive[-self.ARCHIVE_LIMIT:]
            save_history(self._archive)
            reply = {
                "id": "rep-" + msg_id, "msg_id": msg_id, "type": "reply",
                "content": (f"已通过豆包界面新建任务「{target_title}」· {agent_name}" + (f" · 附图 {len(images)} 张" if images else "") + " · "
                            "已附四步协议：复述要求 → 自审 → 逐步自述 → 全过程自述（以豆包对话实际输出为准）"),
                "ts": time.time(), "source": "bridge", "host_id": "doubao-file",
                "reply_to": {"msg_id": msg_id, "type": kind, "content": content},
            }
            self._append_host_reply(reply)
            if kind != "stop":
                self._reset_input_after_send(content)
            self.refresh_from_disk(force=True)
            self._update_context_bar()
            self._update_host_label()
            skill_note = self._skill_status_note(skill_fields)
            self._set_status(
                f"已通过豆包界面新建任务「{target_title}」· {agent_name}{img_note} · 已要求复述/自审/逐步自述/全过程自述{skill_note}"
            )
            return
        reason = str((res or {}).get("reason") or "unknown")
        detail = str((res or {}).get("detail") or "").strip()
        err = BRIDGE_FAIL_TEXT.get(reason, reason)
        if reason == "conversation_not_found" and detail:
            err = f"豆包侧栏未找到会话「{detail}」"
        self.refresh_from_disk(force=True)
        self._update_context_bar()
        self._update_host_label()
        if reason == "image_missing" and detail:
            err = f"图片文件不存在：{detail}"
        elif reason == "image_load_failed" and detail:
            err = f"无法读取图片：{detail}"
        elif reason == "image_paste_failed" and detail:
            err = f"图片粘贴失败：{detail}"
        back = self._restore_images_after_failed_send(images)
        tail = f" · 已退回 {back} 张图片" if back else ""
        self._set_status(f"未送达豆包会话「{target_title}」：{err}{tail}", error=True)

    def _record_host_enqueue(self, item: dict) -> None:
        """把新消息写入宿主 Harness 状态库；审计库异常不阻断旁路通道。"""
        try:
            if self._host.enqueue(item, adapter=getattr(self, "_host_id", "doubao-file")).get("ok"):
                return
        except Exception:
            pass

    def _review_before_send(self, kind: str, content: str, skill_fields: dict) -> tuple[dict, dict]:
        """发送前自审：要求判定 + 选中技能的适用性复核；不合规技能自动回退为不带技能。"""
        if kind == "stop" or not isinstance(skill_fields, dict):
            return {}, {}
        try:
            env, info = hc.build_reviewed_envelope(
                {"type": kind, "content": content, **skill_fields},
                skills=self._skills, hints=SKILL_ROUTING_HINTS,
                adapter=getattr(self, "_host_id", "doubao-file"),
            )
        except Exception:
            return skill_fields, {}
        if not isinstance(env, dict):
            return skill_fields, {}
        srev = info.get("skill") if isinstance(info, dict) else {}
        if isinstance(srev, dict) and srev.get("decision") == "drop":
            skill_fields = {}
        review = {}
        for key in ("request_type", "intent_summary", "self_review_summary", "review_decision", "final_prompt"):
            if env.get(key) not in (None, ""):
                review[key] = env[key]
        if isinstance(srev, dict):
            review["skill_review_json"] = json.dumps(srev, ensure_ascii=False)
        return skill_fields, review

    def _append_host_reply(self, reply: dict) -> None:
        try:
            replies = self._replies_list()
            replies.append(reply)
            save_replies(replies[-self.REPLY_LIMIT:])
        except Exception:
            pass

    def _submit_external_host(self, kind: str, content: str, skill_fields: dict) -> None:
        adapter = self._host._adapters.get(getattr(self, "_host_id", "doubao-file"))
        if adapter is None:
            self._set_status("未找到所选宿主适配器", error=True)
            return
        health = adapter.health()
        if not health.get("ok"):
            self._set_status(f"{adapter.display_name} 不可用：{health.get('reason', '未检测到')}", error=True)
            return
        skill_fields, review_fields = self._review_before_send(kind, content, skill_fields)
        msg_id = hc.new_msg_id()
        raw = {"type": kind, "content": content, "msg_id": msg_id, "created_at": time.time(), **skill_fields, **review_fields}
        env, info = hc.build_reviewed_envelope(raw, skills=self._skills, hints=SKILL_ROUTING_HINTS, adapter=adapter.name)
        if not isinstance(env, dict):
            self._set_status(f"自审未通过：{info.get('error', '消息非法')}", error=True)
            return
        item = dict(env)
        item["type"], item["content"] = kind, content
        self._record_host_enqueue(item)
        seq = self._alloc_seq()
        self._archive.append({"item": item, "state": "hosting", "_seq": seq})
        if len(self._archive) > self.ARCHIVE_LIMIT:
            self._archive = self._archive[-self.ARCHIVE_LIMIT:]
        save_history(self._archive)
        if kind != "stop":
            self._reset_input_after_send(content)
        self.refresh_from_disk(force=True)
        self._update_context_bar()
        self._update_host_label()
        srev = info.get("skill") if isinstance(info, dict) else {}
        skill_txt = (f" · 技能 {srev.get('skill_name')}" if srev.get("usable") else " · 未应用技能")
        self._set_status(f"{env.get('request_type') or '要求'} · 自审完成{skill_txt} · 正在发送到 {adapter.display_name}…")

        def work():
            try:
                res = self._host.dispatch_external(raw, adapter.name, skills=list(self._skills), hints=SKILL_ROUTING_HINTS)
            except Exception as exc:
                res = {"ok": False, "error": str(exc)[:200]}
            self._host_results.put((msg_id, adapter.name, res))

        threading.Thread(target=work, daemon=True).start()

    def _poll_host_results(self) -> None:
        while True:
            try:
                msg_id, host_id, res = self._host_results.get_nowait()
            except queue_mod.Empty:
                break
            ok = bool(res.get("ok"))
            env = res.get("envelope") if isinstance(res.get("envelope"), dict) else {}
            for entry in self._archive:
                it = entry.get("item") if isinstance(entry, dict) else None
                if isinstance(it, dict) and str(it.get("msg_id") or "") == msg_id:
                    entry["state"] = "read" if ok else "hostfail"
                    break
            save_history(self._archive)
            adapter = self._host._adapters.get(host_id)
            display = getattr(adapter, "display_name", host_id)
            if ok:
                response = str(res.get("response") or "").strip()
                skill_name = str(env.get("skill_name") or "").strip()
                skill_group = str(env.get("skill_group") or "").strip()
                content_txt = f"已送达宿主：{display}"
                if skill_name:
                    content_txt += f"（技能：{skill_group + ' / ' if skill_group else ''}{skill_name}）"
                if response:
                    content_txt += f"\n{response[:4000]}"
                reply = {
                    "id": "rep-" + msg_id, "msg_id": msg_id, "type": "reply",
                    "content": content_txt, "ts": time.time(),
                    "source": "host", "host_id": host_id, "host_reply": True,
                    "reply_to": {"msg_id": msg_id, "type": env.get("type", "add"), "content": env.get("content", "")},
                }
                if skill_name:
                    reply["skill"] = {"skill_name": skill_name, "skill_group": skill_group}
                self._append_host_reply(reply)
                self._set_status(f"已发送到 {display} 并收到响应 · 自审/技能记录已写入 Harness 日志")
            else:
                err = str(res.get("error") or "投递失败")
                reply = {
                    "id": "rep-" + msg_id, "msg_id": msg_id, "type": "reply",
                    "content": f"宿主投递失败：{display} · {err}", "ts": time.time(),
                    "source": "host", "host_id": host_id, "host_reply": True, "host_failed": True,
                    "reply_to": {"msg_id": msg_id, "type": env.get("type", "add"), "content": env.get("content", "")},
                }
                self._append_host_reply(reply)
                self._set_status(f"投递失败：{display} · {err}", error=True)
            self.refresh_from_disk(force=True)
            self._update_host_label()

    def _replies_list(self) -> list:
        try:
            data = json.loads(REPLIES_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    @staticmethod
    def _reply_signature(r) -> str:
        """回执唯一签名：回复列表只保留最后 30 条，不能用长度变化判断新增。"""
        if isinstance(r, dict):
            rid = str(r.get("id") or "").strip()
            if rid:
                return "id:" + rid
            return "raw:" + str(r.get("content") or "") + "\x00" + str(r.get("ts") or "")
        return "raw:" + str(r)

    # ---------- 语音输入：中文离线听写，边说出中间结果边写入输入框，停止时收尾并保留最终文字
    def _refresh_voice_btn(self) -> None:
        if getattr(self, "_voice", None) is None or not hasattr(self, "voice_btn"):
            return
        if self._voice.active or getattr(self, "_voice_stopping", False):
            self.voice_btn.set_text("停止语音", fg=STOP_TEXT)
        else:
            self.voice_btn.set_text("语音输入", fg=TEXT)

    def _toggle_voice_input(self) -> None:
        if getattr(self, "_voice", None) is None:
            return
        if self._voice.active:
            self._stop_voice_input("已停止语音输入")
            return
        self._voice_partial = ""
        self._voice_any_text = False
        self._voice_saw_audio = False
        self._voice_started_at = time.time()
        self._voice_last_level = -1
        self._voice_device = ""
        self._voice_last_status = ""
        res = self._voice.start()
        if not res.get("ok"):
            self._set_status(f"语音输入不可用：{res.get('error') or '未知原因'}", error=True)
            self._refresh_voice_btn()
            return
        self._refresh_voice_btn()
        self._voice_set_status("语音输入中… 正在启动识别，请对着麦克风说话")
        self._schedule_voice_tick()

    def _voice_set_status(self, text: str, error: bool = False) -> None:
        text = str(text or "")
        if getattr(self, "_voice_last_status", "") == text:
            return
        self._voice_last_status = text
        self._set_status(text, error=error)

    def _schedule_voice_tick(self) -> None:
        if self._voice_tick_job is None:
            try:
                self._voice_tick_job = self.after(80, self._voice_tick)
            except Exception:
                self._voice_tick_job = None

    def _stop_voice_input(self, message: str = "已停止语音输入") -> None:
        voice = getattr(self, "_voice", None)
        self._voice_stopping = True
        self._refresh_voice_btn()
        if voice is not None and voice.active:
            try:
                voice.request_stop()
                deadline = time.time() + 2.4
                while time.time() < deadline and voice.is_running():
                    self._poll_voice_once(silent=True)
                    try:
                        self.update()
                    except Exception:
                        pass
                    time.sleep(0.05)
                self._poll_voice_once(silent=True)
                voice.finish_stop()
                self._poll_voice_once(silent=True)
            except Exception:
                try:
                    voice.stop()
                except Exception:
                    pass
        self._voice_stopping = False
        self._voice_partial = ""
        if self._voice_tick_job is not None:
            try:
                self.after_cancel(self._voice_tick_job)
            except Exception:
                pass
            self._voice_tick_job = None
        self._refresh_voice_btn()
        if message:
            if getattr(self, "_voice_any_text", False):
                self._set_status(message)
            else:
                dev = getattr(self, "_voice_device", "") or str(getattr(voice, "device", "") or "")
                tail = f"（默认输入：{dev}）" if dev else ""
                self._set_status(f"语音输入已结束，未识别到语音{tail}，请检查 Windows 默认录音设备", error=True)

    def _voice_tick(self) -> None:
        self._voice_tick_job = None
        try:
            if getattr(self, "_voice", None) is not None and self._voice.active:
                self._poll_voice_once()
                if self._voice.active:
                    self._schedule_voice_tick()
        except Exception:
            pass

    def _poll_voice_once(self, silent: bool = False) -> dict:
        if getattr(self, "_voice", None) is None:
            return {"events": [], "active": False, "error": ""}
        was_active = bool(self._voice.active)
        res = self._voice.poll()
        events = res.get("events") or []
        has_final = False
        has_partial = False
        for ev in events:
            kind = str(ev.get("kind") or "")
            if kind == "partial":
                has_partial = True
            elif kind == "final":
                has_final = True
            self._apply_voice_event(kind, str(ev.get("text") or ""))
        err = str(res.get("error") or "").strip()
        active = bool(res.get("active"))
        dev = str(res.get("device") or "").strip()
        if dev:
            self._voice_device = dev
        try:
            level = int(res.get("level", -1))
        except (TypeError, ValueError):
            level = -1
        if level >= 0:
            self._voice_last_level = level
            if level >= 8:
                self._voice_saw_audio = True
        if not silent:
            if err:
                try:
                    self._voice.request_stop()
                    self._voice.finish_stop()
                except Exception:
                    pass
                self._refresh_voice_btn()
                self._set_status(f"语音输入不可用：{err}", error=True)
                return res
            if was_active and not active:
                self._refresh_voice_btn()
                if getattr(self, "_voice_any_text", False):
                    self._voice_set_status("语音输入已结束，内容已写入输入框")
                else:
                    tail = f"（默认输入：{self._voice_device}）" if self._voice_device else ""
                    self._voice_set_status(f"语音输入已结束，未识别到语音{tail}，请检查 Windows 默认录音设备", error=True)
            elif active:
                elapsed = time.time() - float(getattr(self, "_voice_started_at", time.time()))
                dev = self._voice_device or str(getattr(self._voice, "device", "") or "")
                if has_final:
                    self._voice_set_status("已识别语音并写入输入框，可继续说话或点击停止语音")
                elif has_partial:
                    self._voice_set_status("语音输入中… 正在边说边写入输入框")
                elif getattr(self, "_voice_saw_audio", False):
                    self._voice_set_status("语音输入中… 已检测到声音，正在识别并写入输入框")
                elif elapsed > 2.6:
                    tail = f"（默认输入：{dev}）" if dev else ""
                    self._voice_set_status(
                        f"语音输入中… 未检测到声音输入{tail}，请到 Windows 设置 → 系统 → 声音 选择正确的麦克风",
                        error=True,
                    )
                elif elapsed > 0.45 and dev:
                    self._voice_set_status(f"语音输入中… 正在听（默认输入：{dev}），请说话，内容会边说边写入输入框")
        return res

    def _remove_voice_partial(self) -> None:
        partial = getattr(self, "_voice_partial", "")
        if not partial:
            return
        try:
            cur = self.input.get("1.0", "end-1c")
            if cur.endswith(partial):
                self.input.delete(f"end-{len(partial) + 1}c", "end-1c")
        except Exception:
            pass
        self._voice_partial = ""

    def _insert_input_text(self, text: str) -> None:
        text = str(text or "")
        if not text:
            return
        cur = self.input.get("1.0", "end-1c")
        sep = ""
        if cur and cur[-1].isascii() and cur[-1].isalnum() and text[0].isascii() and text[0].isalnum():
            sep = " "
        self.input.insert("end", sep + text)
        self.input.mark_set("insert", "end-1c")
        self.input.see("end")

    def _apply_voice_event(self, kind: str, text: str) -> None:
        text = str(text or "")
        if not text.strip():
            return
        if self._placeholder_on:
            self._clear_placeholder()
        if kind == "partial":
            self._remove_voice_partial()
            self._voice_partial = text
            self._insert_input_text(text)
            self._voice_any_text = True
        elif kind == "final":
            self._remove_voice_partial()
            self._voice_partial = ""
            self._insert_input_text(text.strip())
            self._voice_any_text = True

    def _append_voice_text(self, text: str) -> None:
        text = str(text or "")
        if not text.strip():
            return
        if self._placeholder_on:
            self._clear_placeholder()
        self._remove_voice_partial()
        self._voice_partial = ""
        self._insert_input_text(text.strip())
        self._voice_any_text = True

    def _reset_input_after_send(self, sent: str) -> None:
        """发送完成时若输入框仍是原内容才清空；期间新打的草稿绝不清掉。"""
        if self._input_text().strip() == str(sent or "").strip():
            self._reset_input()
        try:
            self.input.focus_set()
        except Exception:
            pass

    def _task_active_for_merge(self) -> bool:
        """任务是否应走旁路直插：运行中/已暂停/等待中（即使心跳过期）或状态不明确都禁止窗口桥接。"""
        state = self._ctx_state or {}
        bound = state.get("bound")
        if not bound:
            return False
        label = self._status_display(bound, True)[0]
        if label in ACTIVE_STATUS_LABELS:
            return True
        raw_key = str(bound.get("status") or "").strip()
        if raw_key.lower() in ("done", "completed", "stopped", "error", "failed", "idle"):
            return False
        if raw_key in ("已完成", "已停止", "出错", "空闲"):
            return False
        # 没有明确空闲/终态标记的绑定上下文一律按仍可能运行处理，宁可在步骤边界排队也不冒险注入窗口打断任务
        return True

    def _active_live_key(self) -> str | None:
        if not self._task_active_for_merge():
            return None
        bound = (self._ctx_state or {}).get("bound") or {}
        return _context_key(bound)

    def _ctx_rel_for_live(self, bound: dict, key: str) -> str | None:
        base = base_dir()
        # 会话活跃探测触发的运行中状态（含实时发现的 Agent）：写独立的自动识别上下文，
        # 由 _prune_auto_session_contexts 统一清理，不改 Agent 自己的 side_context
        if bound.get("_auto_session") or bound.get("auto_session") or bound.get("_discovered"):
            safe = hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]
            rel = f"{AGENT_DIR_NAME}/{AUTO_SESSION_PREFIX}{safe}.json"
            raw = {k: bound.get(k) for k in ("agent", "agent_id", "thread", "conversation", "task")
                   if bound.get(k) not in (None, "")}
            raw["status"] = "running"
            raw["auto_session"] = True
            prog = bound.get("progress")
            if prog is not None:
                raw["progress"] = prog
            raw["heartbeat"] = time.time()
            try:
                path = base / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
                tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(tmp, path)
            except OSError:
                return None
            return rel
        rel = str(bound.get("_ctx_path") or "").strip().replace("\\", "/")
        if rel:
            try:
                (base / rel).resolve().relative_to(base.resolve())
            except (OSError, ValueError):
                rel = ""
        if rel and (base / rel).is_file():
            stale_auto = auto_session_file(key)
            try:
                if stale_auto.is_file():
                    stale_auto.unlink()
            except OSError:
                pass
            return rel
        # agents[] 内没有独立文件的子 Agent：物化一份可写的上下文文件
        safe = hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]
        rel = f"{AGENT_DIR_NAME}/live_panel_{safe}.json"
        raw = {k: bound.get(k) for k in ("agent", "agent_id", "thread", "conversation", "task", "status")
               if bound.get(k) not in (None, "")}
        prog = bound.get("progress")
        if prog is not None:
            raw["progress"] = prog
        raw["heartbeat"] = time.time()
        try:
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            return None
        return rel

    # ---------- 已禁用 UI 自动化：不切豆包、不粘贴、不点击发送、不生成主对话用户消息
    def _relay_enabled(self) -> bool:
        return False

    def _prune_bridge_state(self, pending: list) -> None:
        keep = Counter(self._key(x) for x in pending)
        used: Counter = Counter()
        new_relayed = []
        for it in self._relayed:
            k = self._key(it)
            if used[k] < keep.get(k, 0):
                used[k] += 1
                new_relayed.append(it)
        if new_relayed != self._relayed:
            if len(new_relayed) < len(self._relayed):
                # 直达条目已被 Agent 消费：新轮次正在启动，短时间不再向主输入框注入
                self._relay_cooldown_until = time.time() + BRIDGE_COOLDOWN_SEC
            self._relayed = new_relayed
            save_relayed(self._relayed)
        self._relay_fail_keys &= set(keep.keys())

    def _relay_worker(self, hwnd: int, expect_title: str, text: str) -> None:
        result = run_doubao_bridge(hwnd, expect_title, text)
        self._relay_results.put(result)

    def _start_relay(self, items: list) -> None:
        doubao = (self._ctx_state or {}).get("doubao") or {}
        hwnd = int(doubao.get("hwnd") or 0)
        expect_title = str(doubao.get("title") or "")
        text = format_bridge_text(items)
        if not hwnd or not text:
            self._mark_relay_blocked("no_window", items)
            return
        self._relay_inflight = True
        self._relay_attempt_items = list(items)
        self._relay_error = None
        self._relay_block_kind = None
        self._relay_fail_keys -= {self._key(x) for x in items}
        threading.Thread(target=self._relay_worker, args=(hwnd, expect_title, text), daemon=True).start()
        self.render(self._pending_prev)
        self._set_status("正在直达豆包当前对话…")

    def _mark_relay_blocked(self, kind: str, items: list) -> None:
        msg = BRIDGE_FAIL_TEXT.get(kind, "直达豆包失败")
        keys = {self._key(x) for x in items}
        changed = (self._relay_fail_keys != keys) or (self._relay_error != msg)
        self._relay_fail_keys = keys
        self._relay_error = msg
        if kind == "title_mismatch":
            self._relay_retry_at = float("inf")
            self._relay_block_kind = "title_mismatch"
        else:
            self._relay_retry_at = time.time() + BRIDGE_RETRY_SEC
            self._relay_block_kind = None
        if changed:
            self.render(self._pending_prev)
            self._set_status(f"未自动送达：{msg} · 已保留在旁路通道", error=True)

    def _maybe_relay(self, force: bool = False) -> None:
        if not self._relay_enabled() or self._relay_inflight:
            return
        if time.time() < self._relay_cooldown_until:
            return
        pending = list(self._pending_prev)
        if not pending:
            return
        if self._relayed:
            # 前面已经有一条消息直达豆包并触发了 Agent 新轮次，等它消费队列后再允许下一次直达，
            # 避免向同一轮任务连续注入两条主对话消息造成打断。
            return
        now = time.time()
        if self._relay_retry_at == float("inf"):
            if self._relay_block_kind == "title_mismatch" and not (
                self._ctx_state or {}
            ).get("mismatch"):
                self._relay_retry_at = 0.0
            else:
                return
        if not force and now < self._relay_retry_at:
            return
        state = self._ctx_state or {}
        if state.get("mismatch"):
            self._mark_relay_blocked("title_mismatch", pending)
            return
        bound = state.get("bound")
        if bound:
            # 只要运行上下文仍标记为进行中/暂停/等待，无论心跳是否过期都不向豆包输入框注入，
            # 避免打断仍在执行的长步骤；这类消息只走 side_queue 由 Agent 在步骤边界消费。
            label = self._status_display(bound, True)[0]
            if label in ACTIVE_STATUS_LABELS:
                return
        if not state.get("doubao"):
            self._mark_relay_blocked("no_window", pending)
            return
        self._start_relay(pending)

    def _process_relay_results(self) -> None:
        while True:
            try:
                result = self._relay_results.get_nowait()
            except queue_mod.Empty:
                break
            attempt = list(self._relay_attempt_items)
            self._relay_inflight = False
            self._relay_attempt_items = []
            if result.get("ok"):
                pend_counts = Counter(self._key(x) for x in self._pending_prev)
                used: Counter = Counter()
                new_relayed = list(self._relayed)
                for it in attempt:
                    k = self._key(it)
                    if used[k] < pend_counts.get(k, 0):
                        used[k] += 1
                        new_relayed.append({"type": k[0], "content": k[1]})
                self._relayed = new_relayed
                save_relayed(self._relayed)
                self._relay_fail_keys = set()
                self._relay_error = None
                self._relay_block_kind = "relayed"
                self.render(self._pending_prev)
                self._set_status("已直达豆包对话 · 实时响应中")
            else:
                reason = str(result.get("reason") or "error")
                msg = BRIDGE_FAIL_TEXT.get(reason, "直达豆包失败")
                self._relay_error = msg
                self._relay_fail_keys = {self._key(x) for x in attempt}
                if reason in ("draft", "title_mismatch"):
                    self._relay_retry_at = float("inf")
                    self._relay_block_kind = reason
                else:
                    self._relay_retry_at = time.time() + BRIDGE_RETRY_SEC
                    self._relay_block_kind = None
                self.render(self._pending_prev)
                self._set_status(f"未自动送达：{msg} · 已保留在旁路通道", error=True)

    def _clear_queue(self, _event=None) -> None:
        """清空下方全部时间线（待并入、历史归档、旁路回执），不影响当前任务。"""
        total = len(self._archive) + len(self._pending_prev) + len(self._replies)
        if total <= 0:
            self._set_status("没有可清空的消息")
            return
        if not messagebox.askyesno(
            "清空列表",
            f"确定清空下方全部 {total} 条消息？\n含未并入队列、历史归档与旁路回执，不影响当前任务。",
            parent=self,
        ):
            return
        try:
            save_queue([], QUEUE_FILE)
            save_replies([])
            save_history([])
            save_order(self._seq_counter, [])
            save_relayed([])
            self._host.store.clear()
        except Exception as exc:
            self._set_status(f"清空失败：{exc}", error=True)
            return
        self._archive = []
        self._pending_prev = []
        self._pending_orders = []
        self._replies = []
        self._reply_orders = []
        self._reply_meta = []
        self._order_dirty = False
        self._relayed = []
        self._relay_fail_keys = set()
        self._relay_error = None
        self._relay_retry_at = 0.0
        self._relay_block_kind = None
        self._last_raw = read_queue_raw(QUEUE_FILE)
        self._replies_raw = read_text_raw(REPLIES_FILE)
        self.render([])
        self._update_host_label()
        self._set_status(f"已清空列表 · 共 {total} 条")

    def _set_status(self, text: str, error: bool = False) -> None:
        shown = str(text or "")
        # 旧文案“未运行/监听未启动”会误导用户以为消息没有进入实时通道，统一改成实时通道语义
        shown = shown.replace(" · 未运行，新任务启动后直接并入", " · 已进入实时通道，任务继续时直接并入")
        shown = shown.replace("未运行", "实时通道待命")
        shown = shown.replace("监听未启动", "监听接入中").replace("监听已离线", "监听重连中")
        self.status.configure(text=shown, fg=STOP_TEXT if error else TEXT_MUTED)

    # ---------- 渲染
    @staticmethod
    def _normalize(item):
        if isinstance(item, dict):
            kind = item.get("type")
            kind = str(kind) if kind else "reply"
            return kind, str(item.get("content", ""))
        return "?", str(item)

    @classmethod
    def _key(cls, item):
        return cls._normalize(item)

    def _alloc_seq(self) -> int:
        self._seq_counter += 1
        self._order_dirty = True
        return self._seq_counter

    def _sync_reply_orders(self) -> None:
        pool = list(self._reply_meta)
        used = [False] * len(pool)
        orders = []
        for it in self._replies:
            content = str(self._normalize(it)[1])
            found = None
            for idx, meta in enumerate(pool):
                if not used[idx] and meta["content"] == content:
                    found = idx
                    break
            if found is not None:
                used[found] = True
                orders.append(pool[found]["seq"])
            else:
                orders.append(self._alloc_seq())
        self._reply_orders = orders
        new_meta = [{"content": str(self._normalize(it)[1]), "seq": seq} for it, seq in zip(self._replies, orders)]
        if new_meta != self._reply_meta:
            self._reply_meta = new_meta
            self._order_dirty = True

    def render(self, pending: list) -> None:
        try:
            prev_top, prev_bottom = self.msg.yview()
            was_at_bottom = prev_bottom >= 0.999 or (prev_top <= 0.001 and prev_bottom >= 0.999)
        except Exception:
            prev_top, was_at_bottom = 0.0, True
        active = self._task_active_for_merge()
        all_entries = project_timeline_state(
            pending, self._replies, self._archive, active,
            getattr(self, "_pending_orders", []) or [],
            getattr(self, "_reply_orders", []) or [],
        )
        filter_mode = str(getattr(self, "_timeline_filter", "all") or "all")
        entries = filter_timeline_entries(all_entries, filter_mode)
        live_beats = self._read_live_heartbeats() if pending else []
        self.msg.configure(state="normal")
        self.msg.delete("1.0", "end")
        self._entry_ranges = []
        if not all_entries:
            self.msg.insert("end", "暂无旁路消息\n发送后立即写入旁路通道，由 Agent 在下一步并入当前任务", "empty")
        elif not entries:
            filter_name = dict(TIMELINE_FILTERS).get(filter_mode, "当前筛选")
            self.msg.insert("end", f"暂无“{filter_name}”消息\n切换筛选查看全部时间线", "empty")
        else:
            for i, (item, state) in enumerate(entries):
                kind, content = self._normalize(item)
                label = TYPE_LABEL.get(kind, kind)
                if state == "reply":
                    if isinstance(item, dict) and item.get("host_echo"):
                        label = "宿主复述/自审/全过程"
                        kind_tag = "tag_reply"
                        state_text = "宿主已输出"
                        state_tag = "state_read"
                    elif isinstance(item, dict) and item.get("host_reply"):
                        label = "宿主回复"
                        failed = bool(item.get("host_failed"))
                        kind_tag = "tag_reply"
                        state_text = "宿主投递失败" if failed else "宿主已响应"
                        state_tag = "state_queued" if failed else "state_read"
                    else:
                        label = "送达回执"
                        echoed = bool(isinstance(item, dict) and item.get("echoed"))
                        kind_tag = "tag_reply"
                        state_text = "宿主已复述" if echoed else "仅送达 · 待宿主复述"
                        state_tag = "state_read" if echoed else "state_reply"
                    content_tag = "content"
                elif state == "pending":
                    kind_tag = f"tag_{kind}" if kind in TYPE_COLOR else "tag_other"
                    state_text, state_tag, content_tag = "正在并入…", "state_pending", "content"
                elif state == "idlequeued":
                    kind_tag = f"tag_{kind}" if kind in TYPE_COLOR else "tag_other"
                    if self._live_heartbeat_matches(item, live_beats):
                        state_text, state_tag = "正在并入…", "state_pending"
                    else:
                        state_text, state_tag = "已投递 · 实时通道待命", "state_queued"
                    content_tag = "content"
                elif state == "sending":
                    kind_tag = f"tag_{kind}" if kind in TYPE_COLOR else "tag_other"
                    state_text, state_tag, content_tag = "正在直达豆包…", "state_pending", "content"
                elif state == "relayed":
                    kind_tag = f"tag_{kind}" if kind in TYPE_COLOR else "tag_other"
                    state_text, state_tag, content_tag = "已直达豆包", "state_read", "content"
                elif state == "relayfail":
                    kind_tag = f"tag_{kind}" if kind in TYPE_COLOR else "tag_other"
                    state_text, state_tag, content_tag = "未直达", "state_queued", "content"
                elif state == "hosting":
                    kind_tag = f"tag_{kind}" if kind in TYPE_COLOR else "tag_other"
                    state_text, state_tag, content_tag = "宿主投递中…", "state_pending", "content"
                elif state == "hostfail":
                    kind_tag = f"tag_{kind}" if kind in TYPE_COLOR else "tag_other"
                    state_text, state_tag, content_tag = "宿主投递失败", "state_queued", "content"
                elif state == "read":
                    kind_tag = f"tag_{kind}" if kind in TYPE_COLOR else "tag_other"
                    state_text, state_tag, content_tag = "已并入", "state_read", "content"
                else:
                    kind_tag = "tag_done"
                    state_text, state_tag, content_tag = "已清除", "state_done", "content_done"
                start = "1.0" if i == 0 else self.msg.index("end-1c")
                tm = item_time_label(item)
                state_line = state_text + (f" · {tm}" if tm else "")
                self.msg.insert("end", f"{i + 1:02d}  ", "idx")
                self.msg.insert("end", f"● {label}", kind_tag)
                self.msg.insert("end", f"   {state_line}", state_tag)
                self.msg.insert("end", "\n")
                skill_name = str(item.get("skill_name") or "").strip() if isinstance(item, dict) else ""
                skill_group = str(item.get("skill_group") or "").strip() if isinstance(item, dict) else ""
                skill_mode = str(item.get("skill_mode") or "").strip() if isinstance(item, dict) else ""
                skill_reason = str(item.get("skill_reason") or "").strip() if isinstance(item, dict) else ""
                if skill_name and kind in ("add", "ask"):
                    tagtxt = "自动技能" if skill_mode == "auto" else "使用技能"
                    line = f"{tagtxt}：{skill_group + ' / ' if skill_group else ''}{skill_name}"
                    if skill_reason:
                        line += f"（{skill_reason}）"
                    self.msg.insert("end", line + "\n", "state_reply")
                self.msg.insert("end", content if content else "（空）", content_tag)
                imgs = item.get("images") if isinstance(item, dict) else None
                if isinstance(imgs, list) and imgs and kind in ("add", "ask"):
                    names = [image_display_name(im) for im in imgs]
                    self.msg.insert("end", f"\n附带图片 {len(names)} 张：{'、'.join(names)}", "state_reply")
                if state == "reply" and not (isinstance(item, dict) and (item.get("host_echo") or item.get("host_reply") or item.get("echoed"))):
                    self.msg.insert("end", "\n注意：这只是送达回执，不代表宿主已在对话中复述/自审/自述；等待宿主真实输出。", "state_reply")
                end = self.msg.index("end-1c")
                self._entry_ranges.append((start, end, item, state))
                if i < len(entries) - 1:
                    self.msg.insert("end", "\n")
        self.msg.configure(state="disabled")
        self.msg.update_idletasks()
        if was_at_bottom and entries:
            self.msg.see("end")
            self.msg.yview_moveto(1.0)
            self.after_idle(self._scroll_to_bottom)
            try:
                self.after(90, self._scroll_to_bottom)
            except Exception:
                pass
        elif entries:
            self.msg.yview_moveto(max(0.0, min(1.0, prev_top)))
        else:
            self.msg.yview_moveto(0.0)
        if filter_mode == "all":
            self.count_label.configure(text=f"{len(all_entries)} 条")
        else:
            self.count_label.configure(text=f"{len(entries)} / {len(all_entries)} 条")

    def _style_timeline_filters(self) -> None:
        active = str(getattr(self, "_timeline_filter", "all") or "all")
        for key, chip in getattr(self, "_timeline_filter_labels", {}).items():
            is_on = key == active
            try:
                chip.configure(bg=ACCENT_BG if is_on else SURFACE, fg=ACCENT_TEXT if is_on else TEXT_MUTED)
            except Exception:
                pass

    def _hover_timeline_filter(self, key: str, entering: bool) -> None:
        chip = getattr(self, "_timeline_filter_labels", {}).get(key)
        if chip is None:
            return
        active = key == str(getattr(self, "_timeline_filter", "all") or "all")
        try:
            if active:
                chip.configure(bg=ACCENT_BG, fg=ACCENT_TEXT)
            else:
                chip.configure(bg=SURFACE if not entering else BTN_HOVER, fg=TEXT_MUTED if not entering else TEXT)
        except Exception:
            pass

    def _set_timeline_filter(self, key: str) -> None:
        if key not in {k for k, _ in TIMELINE_FILTERS}:
            return
        if key == str(getattr(self, "_timeline_filter", "all") or "all"):
            return
        self._timeline_filter = key
        self._style_timeline_filters()
        self.render(getattr(self, "_pending_prev", []) or [])

    def _scroll_to_bottom(self) -> None:
        try:
            self.msg.see("end")
            self.msg.yview_moveto(1.0)
        except Exception:
            pass

    # ---------- 右键菜单
    def _on_msg_menu(self, event):
        idx = self.msg.index(f"@{event.x},{event.y}")
        target = None
        for start, end, item, state in self._entry_ranges:
            if self.msg.compare(start, "<=", idx) and self.msg.compare(idx, "<=", end):
                target = (item, state)
                break
        if self._menu is not None:
            try:
                self._menu.destroy()
            except tk.TclError:
                pass
        menu = tk.Menu(self, tearoff=0, bg=CARD, fg=TEXT, activebackground=BTN_HOVER,
                       activeforeground=TEXT_BRIGHT, bd=0, relief="flat")
        self._menu = menu
        if target is not None:
            _kind, content = self._normalize(target[0])
            menu.add_command(label="复制这条", command=lambda: self._copy_text(content))
            if target[1] in ("pending", "idlequeued"):
                menu.add_command(label="回填到输入框", command=lambda: self._fill_input(content))
            menu.add_separator()
        menu.add_command(label="复制全部未并入", command=self._copy_pending)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _copy_text(self, text: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)
        self._set_status("已复制到剪贴板")

    def _copy_pending(self) -> None:
        if not self._pending_prev:
            self._set_status("没有正在并入的消息")
            return
        texts = [self._normalize(it)[1] for it in self._pending_prev]
        self._copy_text("\n".join(texts))

    # ---------- 文件同步与跟随
    def refresh_from_disk(self, force: bool = False) -> None:
        raw = read_queue_raw(QUEUE_FILE)
        replies_raw = read_text_raw(REPLIES_FILE)
        if not force and raw == self._last_raw and replies_raw == self._replies_raw:
            return
        self._last_raw = raw
        self._replies_raw = replies_raw
        pending = parse_queue(raw)
        # 被移出队列的旧条目（Agent 已并入任务）归档，保留原时间线位置
        old_pending = list(self._pending_prev)
        old_orders = list(self._pending_orders)
        if len(old_orders) < len(old_pending):
            old_orders += [self._alloc_seq() for _ in range(len(old_pending) - len(old_orders))]
        remaining = Counter(self._key(x) for x in pending)
        carried: dict = {}
        archive_changed = False
        for idx, old in enumerate(old_pending):
            k = self._key(old)
            seq = old_orders[idx]
            if remaining[k] > 0:
                remaining[k] -= 1
                carried.setdefault(k, []).append(seq)
            else:
                self._archive.append({"item": old, "state": "read", "_seq": seq})
                archive_changed = True
        if len(self._archive) > self.ARCHIVE_LIMIT:
            self._archive = self._archive[-self.ARCHIVE_LIMIT:]
            archive_changed = True
        if archive_changed:
            save_history(self._archive)
        self._pending_prev = list(pending)
        if list(pending) != old_pending:
            self._relay_retry_at = 0.0
            self._relay_block_kind = None
            self._relay_error = None
            self._relay_fail_keys = set()
        self._prune_bridge_state(pending)
        self._replies = parse_queue(replies_raw)[-self.REPLY_LIMIT:]
        self._sync_reply_orders()
        new_orders = []
        for it in pending:
            k = self._key(it)
            if carried.get(k):
                new_orders.append(carried[k].pop(0))
            else:
                new_orders.append(self._alloc_seq())
        self._pending_orders = new_orders
        if self._order_dirty:
            save_order(self._seq_counter, self._reply_meta)
            self._order_dirty = False
        self.render(pending)

    def _tick(self) -> None:
        try:
            try:
                self._poll_host_results()
            except Exception:
                pass
            self.refresh_from_disk()
            self._update_context_bar(force=False)
            now = time.time()
            if now - getattr(self, "_host_ui_at", 0.0) >= 1.5:
                self._host_ui_at = now
                self._update_host_label()
                try:
                    self._update_ctx_live_label()
                except Exception:
                    pass
                page = getattr(self, "_current_page", "")
                try:
                    if page == "logs":
                        self._refresh_logs_page()
                    elif page == "settings":
                        self._refresh_settings_page()
                except Exception:
                    pass
        except Exception:
            pass
        self._tick_job = self.after(self.POLL_MS, self._tick)


_MUTEX = None


def main() -> None:
    global _MUTEX
    enable_dpi_awareness()
    first, _MUTEX = acquire_single_instance()
    if not first:
        focus_existing_window()
        return
    app = SideQueueApp()
    app.mainloop()


if __name__ == "__main__":
    main()
