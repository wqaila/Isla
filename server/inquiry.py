# -*- coding: utf-8 -*-
"""第 9 周:视觉事件触发一次主动询问 —— 状态机与冷却。

本周问题
--------
画面无法使用时,系统能否**主动询问**"是否重拍",并**尊重用户选择**?

设计原则(对照任务卡)
--------------------
1. **事件触发**:只有"视觉判定不可用 / 模型失败 / 采集失败"三类事件才询问,
   静态标签测试、回放图、迟到图一律不触发(不打扰)。
2. **反馈优先级**:用户已纠错 > 用户已忽略(冷却中)> 用户已确认(重拍进行中)
   > 待回应。同一张图只问一次;用户明确表态后不得反复打扰。
3. **确认 / 忽略 / 冷却时间**:
   - 确认 → 触发一次新的 snapshot 任务(回调注入,避免循环依赖);
   - 忽略 → 该组进入冷却期(cooldown),期间不再主动询问;
   - 冷却期满后,如果又出现新的不可用画面,可以再问一次 —— 是"新的事件",
     不是对"已拒绝事件"的重复打扰。
4. **误判可纠正**:承接第 8 周 `/api/image/<id>/feedback`,已纠错的图不再询问。
5. **迟到响应隔离**:询问已 expired/ignored/confirmed 之后才到的回应,标
   `late_response=True`,不触发动作(承接第 6 周纪律)。

状态机
------
    (事件触发)
        │
        ▼
     pending ──展示──> asking ──确认──> confirmed ──触发重拍任务──> resolved
        │                │
        │                ├──忽略──> ignored ──冷却──> (期满可再问新事件)
        │                └──超时──> expired
        └──(后续图可用 / 用户纠错)──> resolved

诚实边界
--------
- 询问只反映"画面能不能用",不推断场景/位置/人身安全;
- 置信度仍是"未校准的置信度、不是准确率";
- 运行时位置由 app.py 的 /api/inquiry/runtime 说明(模型在服务端、摄像头在设备、
  服务在本机) —— 本模块不声称模型跑在设备上。
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from threading import RLock
from typing import Any, Callable, Dict, Optional

BASE_DIR = Path(__file__).resolve().parent
INQUIRY_FILE = BASE_DIR / "inquiries.jsonl"

DEFAULT_COOLDOWN_MS = 30_000     # 用户忽略后 30s 内不再主动询问该组
DEFAULT_ASK_TIMEOUT_MS = 20_000  # 20s 未回应算 expired
MAX_INQUIRIES = 200

# 不可用标签:这些判定才触发"是否重拍";usable/bright 之外均属"画面不可用"
# 说明:bright(过曝)也算不可用,但过曝多半是环境问题,重拍帮助有限 ——
#       仍然询问,把选择权交给用户(任务卡"尊重用户选择")。
UNUSABLE_LABELS = {"occluded", "dark", "bright", "unknown"}

_lock = RLock()
_inquiries: dict[str, dict] = {}   # inquiry_id -> inquiry
# 组 -> 冷却截止时刻(ms);只抑制"系统主动询问",不抑制用户主动操作
_cooldown_until: dict[str, int] = {}
# 回调:confirm 时创建 snapshot 任务,inquiry_id 由本模块写回
_create_snapshot_cb: Optional[Callable[[str, str, str], dict]] = None


def set_snapshot_callback(cb: Callable[[str, str, str], dict]) -> None:
    """注入"创建 snapshot 任务"的回调(app.py 提供,避免循环 import)。

    cb(group_id, device_id, channel) -> task dict
    """
    global _create_snapshot_cb
    _create_snapshot_cb = cb


# ---------------------------------------------------------------- 持久化

def _persist() -> None:
    try:
        with _lock:
            items = sorted(_inquiries.values(), key=lambda x: x["created_at_ms"])[-MAX_INQUIRIES:]
        with INQUIRY_FILE.open("w", encoding="utf-8") as f:
            for it in items:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[inquiry] persist failed: {e}")


def load() -> None:
    if not INQUIRY_FILE.exists():
        return
    try:
        with INQUIRY_FILE.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    it = json.loads(line)
                    if it.get("inquiry_id"):
                        _inquiries[it["inquiry_id"]] = it
                except json.JSONDecodeError:
                    continue
        print(f"[inquiry] loaded {len(_inquiries)} records")
    except Exception as e:
        print(f"[inquiry] load failed: {e}")


# ---------------------------------------------------------------- 状态刷新

def _refresh(it: dict) -> dict:
    """按当前时间刷新 asking→expired;不影响已表态的终态。"""
    now = int(time.time() * 1000)
    if it["state"] == "asking" and now - it["created_at_ms"] > DEFAULT_ASK_TIMEOUT_MS:
        it["state"] = "expired"
        it["expired_at_ms"] = now
        it["note"] = (it.get("note") or "") + "[询问超时,未打扰用户]"
    return it


def _active_for_group(group_id: str) -> Optional[dict]:
    """该组是否已有"待回应/询问中"的主动询问(同一时刻只问一件事)。"""
    for it in _inquiries.values():
        if it.get("group_id") != group_id:
            continue
        _refresh(it)
        if it["state"] in ("pending", "asking"):
            return it
    return None


def _in_cooldown(group_id: str) -> bool:
    until = _cooldown_until.get(group_id, 0)
    return int(time.time() * 1000) < until


# ---------------------------------------------------------------- 触发

def maybe_trigger(
    *,
    group_id: str,
    device_id: str,
    image_id: Optional[str] = None,
    request_id: Optional[str] = None,
    label: Optional[str] = None,
    rejected: bool = False,
    vision_error: bool = False,
    source: str = "capture",
    late: bool = False,
    corrected: bool = False,
    reason_hint: str = "",
) -> Optional[dict]:
    """根据视觉/采集事件决定是否生成一次主动询问。

    返回生成的 inquiry(dict) 或 None(不该询问)。绝不抛异常给调用方。
    """
    # 不打扰的三种情况:迟到图、回放图、已纠错图
    if late or source == "replay" or corrected:
        return None

    # 三类触发原因:模型失败 / 采集失败 / 画面不可用
    reason = ""
    if vision_error:
        reason = "model_failed"
    elif reason_hint == "capture_failed":
        reason = "capture_failed"
    elif rejected or label in UNUSABLE_LABELS:
        reason = "unusable_vision"
    if not reason:
        return None   # 画面可用 → 不问

    with _lock:
        # 优先级:已有待回应 → 不重复问
        if _active_for_group(group_id):
            return None
        # 优先级:冷却中(用户刚拒绝) → 不反复打扰
        if _in_cooldown(group_id):
            return None

        now = int(time.time() * 1000)
        iid = f"inq-{now}-{uuid.uuid4().hex[:6]}"
        it = {
            "inquiry_id": iid,
            "group_id": group_id,
            "device_id": device_id or "",
            "source_image_id": image_id,
            "source_request_id": request_id,
            "trigger_reason": reason,
            "vision_label": label,
            "rejected": bool(rejected),
            "state": "pending",
            "created_at_ms": now,
            "expired_at_ms": None,
            "responded_at_ms": None,
            "response": None,
            "response_channel": None,
            "cooldown_until_ms": None,
            "retake_request_id": None,
            "late_response": False,
            "note": "",
        }
        _inquiries[iid] = it
        if len(_inquiries) > MAX_INQUIRIES:
            for old in sorted(_inquiries, key=lambda k: _inquiries[k]["created_at_ms"])[:-MAX_INQUIRIES]:
                _inquiries.pop(old, None)
    _persist()
    print(f"[inquiry] {iid} triggered by {reason} (group={group_id}, label={label})")
    return dict(it)


def mark_asking(inquiry_id: str) -> Optional[dict]:
    """前端已展示询问 → pending 变 asking(开始计时)。"""
    with _lock:
        it = _inquiries.get(inquiry_id)
        if not it or it["state"] != "pending":
            return dict(it) if it else None
        it["state"] = "asking"
    _persist()
    return dict(it)


# ---------------------------------------------------------------- 用户回应

def _respond(inquiry_id: str, response: str, channel: str, note: str) -> dict:
    """确认/忽略的公共处理:迟到响应隔离 + 冷却。"""
    with _lock:
        it = _inquiries.get(inquiry_id)
        if not it:
            return {"ok": False, "error": "unknown inquiry_id"}
        _refresh(it)

        # 迟到响应:已表态/已过期 → 只记录,不触发动作(第 6 周纪律)
        if it["state"] not in ("pending", "asking"):
            it["late_response"] = True
            it["note"] = (it.get("note") or "") + f"[late {response} 已忽略]"
            snap = dict(it)
            _persist()
            return {"ok": True, "inquiry": snap, "late_response": True,
                    "answer": "这次回应来晚了(询问已结束),不会触发重拍,也不会反复打扰。"}

        now = int(time.time() * 1000)
        it["state"] = "confirmed" if response == "confirm" else "ignored"
        it["response"] = response
        it["response_channel"] = channel or "text"
        it["responded_at_ms"] = now
        if note:
            it["note"] = note

        # 忽略 → 冷却;确认 → 不冷却(用户主动要求重拍,应当立即执行)
        if response == "ignore":
            it["cooldown_until_ms"] = now + DEFAULT_COOLDOWN_MS
            _cooldown_until[it["group_id"]] = it["cooldown_until_ms"]

        snapshot = dict(it)
    # 任务创建放在锁外,避免回调里的 _persist 与这里的锁冲突
    task = None
    _persist()

    if snapshot["state"] == "confirmed" and _create_snapshot_cb is not None:
        try:
            task = _create_snapshot_cb(
                snapshot["group_id"], snapshot["device_id"], snapshot["response_channel"])
        except Exception as e:
            task = None
            print(f"[inquiry] snapshot callback failed: {e}")
        if task:
            with _lock:
                it = _inquiries.get(inquiry_id)
                if it:
                    it["retake_request_id"] = task["request_id"]
                    it["state"] = "resolved"
                    it["note"] = (it.get("note") or "") + "[已触发重拍任务]"
            _persist()

    with _lock:
        final = dict(_inquiries.get(inquiry_id, snapshot))
    msg = ("已确认:正在给板子下发一次重拍任务。" if response == "confirm"
           else "已忽略:接下来的冷却期内不会主动再问你。")
    return {"ok": True, "inquiry": final, "late_response": False,
            "task": task, "answer": msg}


def confirm(inquiry_id: str, channel: str = "text", note: str = "") -> dict:
    return _respond(inquiry_id, "confirm", channel, note)


def ignore(inquiry_id: str, channel: str = "text", note: str = "") -> dict:
    return _respond(inquiry_id, "ignore", channel, note)


def resolve(inquiry_id: str, note: str = "") -> Optional[dict]:
    """后续图可用 / 用户纠错 → 主动解除询问,不再打扰。"""
    with _lock:
        it = _inquiries.get(inquiry_id)
        if not it:
            return None
        if it["state"] in ("pending", "asking"):
            it["state"] = "resolved"
            it["note"] = (it.get("note") or "") + "[后续画面可用/已纠错,询问解除]" + note
            snap = dict(it)
        else:
            snap = dict(it)
    _persist()
    return snap


def get_active(group_id: str = "") -> Optional[dict]:
    with _lock:
        if group_id:
            it = _active_for_group(group_id)
            return dict(it) if it else None
        for it in sorted(_inquiries.values(), key=lambda x: x["created_at_ms"], reverse=True):
            _refresh(it)
            if it["state"] in ("pending", "asking"):
                return dict(it)
    return None


def get(inquiry_id: str) -> Optional[dict]:
    with _lock:
        it = _inquiries.get(inquiry_id)
        return dict(it) if it else None


def list_all(group_id: str = "", limit: int = 20) -> list[dict]:
    with _lock:
        items = []
        for it in _inquiries.values():
            _refresh(it)
            if not group_id or it.get("group_id") == group_id:
                items.append(dict(it))
    items.sort(key=lambda x: x["created_at_ms"], reverse=True)
    return items[:limit]


def list_recent(group_id: str = "", limit: int = 20) -> list[dict]:
    """list_all 的别名,供 app.py 使用。"""
    return list_all(group_id, limit)


def status(group_id: str = "") -> dict:
    """给前端的综合状态:当前询问 + 冷却剩余时间。"""
    now = int(time.time() * 1000)
    until = _cooldown_until.get(group_id, 0) if group_id else max(_cooldown_until.values() or [0])
    remaining = max(0, until - now)
    return {
        "active": get_active(group_id),
        "cooldown_active": remaining > 0,
        "cooldown_remaining_ms": remaining,
        "cooldown_ms": remaining,
        "cooldown_until_ms": until or None,
    }


# ---------------------------------------------------------------- 自测

if __name__ == "__main__":
    load()
    print("states:", "pending → asking → confirmed/ignored/expired/resolved")
    print("unusable labels:", sorted(UNUSABLE_LABELS))
    print(f"cooldown={DEFAULT_COOLDOWN_MS}ms  ask_timeout={DEFAULT_ASK_TIMEOUT_MS}ms")
