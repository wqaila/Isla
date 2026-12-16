# -*- coding: utf-8 -*-
"""第 14 周:断网时明确告知,恢复后正确补传 —— 离线队列与状态机。

本周问题
--------
没有网络时,用户怎样知道操作已在本地记录、远端还未收到?

状态机(对照任务卡)
--------------------
    enqueue(本地已保存) → pending(待发送) → sent(已发送) → received(远端已接收)
                              │                  │
                              └──failed(失败)◄───┘
    恢复网络 → flush 受控重试 → received;旧数据按原始时间解释,不冒充实时。

诚实纪律(当堂验证核心)
--------------------------
1. **本地缓存不显示为远端已收**:本地确认只到 `local_saved`/`pending`,
   只有真的 flush 成功才 `received`。页面显示"本地已保存、远端待接收"双重状态。
2. **缓存满或数据丢失不静默隐藏**:enqueue 超容量返回 `ok=False` + `reason=queue_full`,
   并写 dropped 记录;丢弃在告警里明确,不偷偷丢。
3. **恢复后旧数据不冒充实时**:每条消息记 `original_at_ms`(原始观测时刻)与
   `replayed_at_ms`(补传时刻),两者分列;页面标"补传,原观测于 X"。
4. **区分原始观测保留策略与控制命令有效期**:
   - observation 类:长期保留(缓存满按最旧丢弃,但明确告警);
   - command 类:有 `expires_ms`,过期后 flush 直接判 `expired` 不补传(控制命令不能过期还执行)。
5. **状态注入标识清楚**:断网/恢复/队列满测试用显式 event 注入,
   `injected=True` 标记,**不宣称真实 WiFi/4G 切换通过**;双链路(4G)未验证则不宣称。

与现有模块的关系
----------------
- 复用第 10 周 sources 的三时刻思想:原始观测时间 vs 接收时间分离。
- 复用第 3 周事件通道的"本地确认 vs 远端收到"分离原则。
- 本模块只管"消息发送状态",不改原始观测、不改控制命令语义。
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from threading import RLock
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent
QUEUE_FILE = BASE_DIR / "offline_queue.jsonl"

DEFAULT_CAPACITY = 50            # 队列容量(教学演示用;满则明确告警)
DEFAULT_COMMAND_TTL_MS = 60_000  # 控制命令有效期:过期不补传

VALID_KIND = {"observation", "command"}
VALID_STATE = {"local_saved", "pending", "sent", "received", "failed", "expired", "dropped"}

_lock = RLock()
_queue: Dict[str, dict] = {}      # msg_id -> message
_network_online = True            # 当前网络状态(真实或注入)
_injected_events: List[dict] = []  # 状态注入记录(明确标识)
_dropped: List[dict] = []          # 被丢弃记录(明确告警,不静默隐藏)


def _persist() -> None:
    try:
        with _lock:
            msgs = list(_queue.values())
        with QUEUE_FILE.open("w", encoding="utf-8") as f:
            for m in msgs:
                f.write(json.dumps(m, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[offline] persist failed: {e}")


def load() -> None:
    if not QUEUE_FILE.exists():
        return
    try:
        with QUEUE_FILE.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    m = json.loads(line)
                    if m.get("msg_id"):
                        _queue[m["msg_id"]] = m
                except json.JSONDecodeError:
                    continue
        print(f"[offline] loaded {len(_queue)} queued messages")
    except Exception as e:
        print(f"[offline] load failed: {e}")


def is_online() -> bool:
    with _lock:
        return _network_online


def inject_event(event: str, detail: str = "") -> dict:
    """显式注入网络状态事件(标识 injected,不宣称真实切换)。

    event: offline / online / queue_full / packet_loss
    """
    global _network_online   # 必须声明,否则下面赋值只创建局部变量,模块状态不变
    event = event.strip().lower()
    now = int(time.time() * 1000)
    with _lock:
        if event == "offline":
            _network_online = False
        elif event == "online":
            _network_online = True
        # queue_full / packet_loss 只记事件,不改变在线状态
        rec = {
            "event_id": f"evt-{now}-{uuid.uuid4().hex[:6]}",
            "event": event, "detail": detail, "at_ms": now,
            "injected": True,
            "honest_note": "状态注入测试,不代表真实 WiFi/4G 链路切换",
        }
        _injected_events.append(rec)
    return {"ok": True, "event": rec, "online": is_online(),
            "answer": f"已注入「{event}」(测试事件,不代表真实链路切换)。"}


def enqueue(*, kind: str = "observation", payload: Optional[dict] = None,
            original_at_ms: Optional[int] = None, note: str = "",
            expires_ms: Optional[int] = None, group_id: str = "",
            capacity: int = DEFAULT_CAPACITY) -> dict:
    """本地入队:只确认"本地已保存",绝不标记远端已收。"""
    kind = kind.strip().lower()
    if kind not in VALID_KIND:
        return {"ok": False, "error": f"invalid kind: {kind}"}
    now = int(time.time() * 1000)
    TERMINAL = ("received", "failed", "expired", "dropped")
    with _lock:
        # 队列满时的处理顺序:
        # 1) 先清理**终态**消息(received/failed/expired)—— 它们已不需要再占队列,
        #    真实系统本就会回收;这样避免队列被历史终态永久占满。
        # 2) 仍满则按最旧丢弃 observation(明确告警)。
        # 3) 最旧是未过期 command 才拒绝(不静默覆盖命令)。
        dropped, warn = None, None
        if len(_queue) >= capacity:
            terminal = [m for m in _queue.values() if m["state"] in TERMINAL]
            for m in sorted(terminal, key=lambda x: x["local_saved_at_ms"]):
                if len(_queue) < capacity:
                    break
                _queue.pop(m["msg_id"], None)   # 终态回收(非数据丢失:已完成/已过期)
            if len(_queue) >= capacity:
                oldest = min(_queue.values(), key=lambda m: m["local_saved_at_ms"])
                if oldest["kind"] == "observation":
                    dropped = dict(oldest)
                    dropped["state"] = "dropped"
                    dropped["dropped_at_ms"] = now
                    dropped["drop_reason"] = "queue_full: oldest observation evicted"
                    _queue.pop(oldest["msg_id"], None)
                    _dropped.append(dropped)   # 保留丢弃记录,status 里可见,不静默隐藏
                    warn = f"队列已满,已丢弃最旧的观测 {oldest['msg_id']}(明确告警,不静默隐藏)"
                else:
                    # 最旧是未过期 command,不能随便丢 —— 拒绝入队并告警
                    return {"ok": False, "error": "queue_full", "reason":
                            "队列已满且最旧为未过期控制命令,拒绝入队(不静默覆盖命令)",
                            "queue_size": len(_queue), "capacity": capacity}

        mid = f"msg-{now}-{uuid.uuid4().hex[:6]}"
        msg = {
            "msg_id": mid,
            "kind": kind,
            "group_id": group_id,
            "payload": payload or {},
            "note": note,
            "state": "local_saved",      # 第14周核心:本地已保存 ≠ 远端已收
            "local_saved_at_ms": now,
            "original_at_ms": original_at_ms if original_at_ms is not None else now,
            "sent_at_ms": None,
            "replayed_at_ms": None,
            "received_at_ms": None,
            "expires_at_ms": (now + expires_ms) if expires_ms else None,
            "retry_count": 0,
            "online_at_enqueue": _network_online,
        }
        _queue[mid] = msg
        snap = dict(msg)
    _persist()
    return {
        "ok": True, "message": snap, "dropped": dropped, "warning": warn,
        "answer": ("已在本地保存(远端尚未接收)。" if _network_online else
                   "网络离线:操作已在本地保存,远端尚未接收,恢复后自动补传。"),
    }


def flush(limit: int = 100) -> dict:
    """受控补传:把 pending/local_saved 的消息尝试标记 received。

    本环境没有真实远端,补传是"模拟发送成功"还是真实?—— 诚实做法:
    这里只推进到 `sent`,`received` 必须由外部真实 ack 调用 `ack_received`。
    这样绝不把"本地发出"当成"远端已收"。
    """
    now = int(time.time() * 1000)
    with _lock:
        if not _network_online:
            return {"ok": False, "error": "network_offline",
                    "answer": "网络离线,不能补传;消息保持本地已保存/待发送。"}
        candidates = [m for m in _queue.values() if m["state"] in ("local_saved", "pending")]
        candidates.sort(key=lambda m: m["local_saved_at_ms"])
        sent, expired = [], []
        for m in candidates[:limit]:
            # 控制命令有效期:过期不补传
            if m.get("expires_at_ms") and now > m["expires_at_ms"]:
                m["state"] = "expired"
                m["expired_at_ms"] = now
                expired.append(m["msg_id"])
                continue
            m["state"] = "sent"
            m["sent_at_ms"] = now
            m["replayed_at_ms"] = now if m["original_at_ms"] != m["local_saved_at_ms"] else None
            sent.append(m["msg_id"])
        snap_sent = [dict(_queue[mid]) for mid in sent]
    _persist()
    return {
        "ok": True, "sent": sent, "expired": expired, "messages": snap_sent,
        "answer": (f"已发出 {len(sent)} 条(状态=sent,远端是否已收需真实 ack);"
                   f"过期未补传 {len(expired)} 条控制命令。"),
        "honest_note": "sent 不等于 received —— 远端已收必须由真实 ack 确认,不自动升级。",
    }


def ack_received(msg_id: str) -> dict:
    """远端真实 ack 后才置 received(可以由板端/真实服务调用)。"""
    with _lock:
        m = _queue.get(msg_id)
        if not m:
            return {"ok": False, "error": "unknown msg_id"}
        if m["state"] not in ("sent", "pending"):
            return {"ok": False, "error": f"cannot ack from state {m['state']}"}
        m["state"] = "received"
        m["received_at_ms"] = int(time.time() * 1000)
        snap = dict(m)
    _persist()
    return {"ok": True, "message": snap, "answer": "远端已确认接收。"}


def mark_failed(msg_id: str, reason: str = "") -> dict:
    """显式标记失败(不静默隐藏)。"""
    with _lock:
        m = _queue.get(msg_id)
        if not m:
            return {"ok": False, "error": "unknown msg_id"}
        m["state"] = "failed"
        m["failed_at_ms"] = int(time.time() * 1000)
        m["fail_reason"] = reason or "发送失败"
        snap = dict(m)
    _persist()
    return {"ok": True, "message": snap, "answer": f"消息 {msg_id} 标记为失败:{snap['fail_reason']}。"}


def queue_status(limit: int = 50) -> dict:
    """队列状态:状态分布 + 双重状态提示 + 告警。"""
    with _lock:
        msgs = sorted(_queue.values(), key=lambda m: m["local_saved_at_ms"], reverse=True)[:limit]
        counts = {}
        for m in _queue.values():
            counts[m["state"]] = counts.get(m["state"], 0) + 1
        # 丢弃记录并入展示与计数 —— 缓存满/数据丢失不静默隐藏
        dropped = list(_dropped[-limit:])
        for m in _dropped:
            counts["dropped"] = counts.get("dropped", 0) + 1
        shown = [dict(m) for m in msgs] + [dict(m) for m in dropped]
        shown.sort(key=lambda m: m.get("local_saved_at_ms", 0), reverse=True)
        injected = list(_injected_events[-10:])
        online = _network_online
    return {
        "ok": True,
        "online": online,
        "queue_size": len(_queue),
        "state_counts": counts,
        "messages": shown[:limit],
        "dropped_count": len(_dropped),
        "injected_events": injected,
        "honest_note": (
            "本地已保存(local_saved)与远端已收(received)是两种状态;"
            "本机补传只到 sent,received 需真实 ack;"
            "注入事件不代表真实 WiFi/4G 链路切换。"
        ),
    }


if __name__ == "__main__":
    _queue.clear(); _injected_events.clear()
    print("states:", sorted(VALID_STATE))
    print("enqueue offline:", enqueue(kind="observation", payload={"acc": 1})["message"]["state"])
    print("queue:", queue_status()["state_counts"])
