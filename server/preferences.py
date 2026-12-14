# -*- coding: utf-8 -*-
"""第 12 周:让用户纠错影响后续提醒 —— 显式偏好规则与配置版本回退。

本周问题
--------
用户说"这次不用提醒",系统怎样记住当前选择,又能恢复默认?

有限反馈规则(对照任务卡)
--------------------------
- `confirm` 确认   :接受本次提醒,短时保持默认
- `correct` 纠正   :纠正提醒的判断(如"这不是危险"),写入显式偏好
- `ignore`  忽略   :本次忽略,进入冷却,同一事件不再提醒
- `later`   稍后   :推迟提醒一段较短时间(区别于 ignore 的冷却)
- `reset`   恢复默认:清除本轮偏好,回到默认策略

诚实边界(任务卡"不把保存反馈等同于在线训练")
----------------------------------------------
- 这只是**显式规则 + 可撤回的用户偏好**,不是在线学习/自动个性化;
- 每次偏好变化都记版本,可回退;历史完整保留供前后对照;
- "稍后/忽略"只影响提醒触发,不改动原始观测、派生状态或证据;
- 用户可查看并清除本轮偏好(reset),关闭后不继续打扰。

去重(当堂验证:"同一事件重放不重复触发提醒")
------------------------------------------------
- 用 `event_key`(来源+事件标识)做幂等键:同一 event_key 已提醒过就不再触发,
  重放只累加 replay_count,不新增提醒。
- 冷却/稍后/忽略期内,该 event_key 或该 group 的提醒被抑制。
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from threading import RLock
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent
PREF_FILE = BASE_DIR / "preferences.jsonl"

DEFAULT_COOLDOWN_MS = 30_000   # ignore 后冷却
DEFAULT_LATER_MS = 10_000      # later 推迟
MAX_RECORDS = 300

# 默认策略(可回退到的基线)
DEFAULT_POLICY = {
    "remind_on_unusable_vision": True,
    "remind_on_no_fix": True,
    "remind_on_conflict": True,
    "cooldown_ms": DEFAULT_COOLDOWN_MS,
    "version": 0,
}

VALID_ACTIONS = {"confirm", "correct", "ignore", "later", "reset"}

_lock = RLock()
_prefs: dict[str, dict] = {}          # group_id -> 当前偏好状态
_history: List[dict] = []             # 配置版本与反馈记录
_reminded: dict[str, dict] = {}       # event_key -> 提醒记录(去重)


def _persist() -> None:
    try:
        with _lock:
            payload = {
                "prefs": _prefs,
                "history": _history[-MAX_RECORDS:],
                "reminded": _reminded,
            }
        with PREF_FILE.open("w", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[prefs] persist failed: {e}")


def load() -> None:
    global _prefs, _history, _reminded
    if not PREF_FILE.exists():
        return
    try:
        with PREF_FILE.open("r", encoding="utf-8") as f:
            line = f.readline().strip()
        if not line:
            return
        d = json.loads(line)
        _prefs = d.get("prefs", {})
        _history = d.get("history", [])
        _reminded = d.get("reminded", {})
        print(f"[prefs] loaded {len(_prefs)} prefs, {len(_history)} history")
    except Exception as e:
        print(f"[prefs] load failed: {e}")


def _ensure(group_id: str) -> dict:
    if group_id not in _prefs:
        _prefs[group_id] = {
            "group_id": group_id,
            "policy": dict(DEFAULT_POLICY),
            "state": "default",      # default / ignored / later / confirmed / corrected
            "cooldown_until_ms": None,
            "later_until_ms": None,
            "last_action": None,
            "last_action_at_ms": None,
            "note": "",
            "updated_at_ms": int(time.time() * 1000),
        }
    return _prefs[group_id]


def get(group_id: str = "") -> dict:
    with _lock:
        if group_id:
            p = _ensure(group_id)
            return {"ok": True, "preference": dict(p), "default": dict(DEFAULT_POLICY)}
        return {"ok": True, "preferences": [dict(p) for p in _prefs.values()],
                "default": dict(DEFAULT_POLICY)}


def _in_suppression(p: dict, now: int) -> bool:
    cd = p.get("cooldown_until_ms") or 0
    lt = p.get("later_until_ms") or 0
    return now < max(cd, lt)


def feedback(group_id: str, action: str, event_key: str = "", note: str = "",
             channel: str = "text", reason: str = "") -> dict:
    """记录一次用户反馈,更新短期偏好与配置版本。"""
    action = action.strip().lower()
    if action not in VALID_ACTIONS:
        return {"ok": False, "error": f"invalid action: {action}"}
    now = int(time.time() * 1000)
    with _lock:
        p = _ensure(group_id)
        before = dict(p["policy"])
        before_version = p["policy"]["version"]

        if action == "reset":
            p["policy"] = dict(DEFAULT_POLICY)
            p["policy"]["version"] = before_version + 1
            p["state"] = "default"
            p["cooldown_until_ms"] = None
            p["later_until_ms"] = None
            p["note"] = "已恢复默认"
        elif action == "ignore":
            p["state"] = "ignored"
            p["cooldown_until_ms"] = now + DEFAULT_COOLDOWN_MS
            p["later_until_ms"] = None
            p["note"] = note or "本次忽略,冷却期内不再提醒"
        elif action == "later":
            p["state"] = "later"
            p["later_until_ms"] = now + DEFAULT_LATER_MS
            p["cooldown_until_ms"] = None
            p["note"] = note or "稍后提醒"
        elif action == "confirm":
            p["state"] = "confirmed"
            p["cooldown_until_ms"] = None
            p["later_until_ms"] = None
            p["note"] = note or "已确认本次提醒"
        elif action == "correct":
            # 纠正:按 reason 调整显式偏好(有限规则,不学习)
            pol = dict(p["policy"])
            if "vision" in reason or "画面" in note:
                pol["remind_on_unusable_vision"] = False
            if "no_fix" in reason or "定位" in note:
                pol["remind_on_no_fix"] = False
            if "conflict" in reason or "冲突" in note:
                pol["remind_on_conflict"] = False
            pol["version"] = before_version + 1
            p["policy"] = pol
            p["state"] = "corrected"
            p["cooldown_until_ms"] = None
            p["later_until_ms"] = None
            p["note"] = note or f"已纠正:{reason or '通用'}"

        p["last_action"] = action
        p["last_action_at_ms"] = now
        p["updated_at_ms"] = now
        snap = dict(p)

        rec = {
            "record_id": f"pref-{now}-{uuid.uuid4().hex[:6]}",
            "group_id": group_id,
            "action": action,
            "reason": reason,
            "note": p["note"],
            "channel": channel,
            "event_key": event_key or None,
            "at_ms": now,
            "policy_before": before,
            "policy_after": dict(p["policy"]),
            "version_before": before_version,
            "version_after": p["policy"]["version"],
            "rolled_back": False,
        }
        _history.append(rec)
    _persist()
    print(f"[prefs] {group_id} action={action} state={snap['state']} v{snap['policy']['version']}")
    return {"ok": True, "preference": snap, "record": rec,
            "answer": {
                "confirm": "已确认本次提醒。",
                "correct": "已纠正,后续同类提醒会按你的显式偏好处理。",
                "ignore": "已忽略,冷却期内不再提醒,同一事件也不会重复触发。",
                "later": "已推迟提醒,稍后再提示。",
                "reset": "已恢复默认提醒策略。",
            }.get(action, "")}


def rollback(group_id: str, to_version: int) -> dict:
    """把偏好回退到历史中的某个配置版本。"""
    now = int(time.time() * 1000)
    with _lock:
        # 找目标版本对应的 policy_after
        target = None
        for rec in reversed(_history):
            if rec.get("group_id") == group_id and rec.get("version_after") == to_version:
                target = rec.get("policy_after")
                break
        if target is None and to_version == 0:
            target = dict(DEFAULT_POLICY)
        if target is None:
            return {"ok": False, "error": f"version {to_version} not found"}
        p = _ensure(group_id)
        before_v = p["policy"]["version"]
        pol = dict(target)
        pol["version"] = before_v + 1    # 回退本身也是一次新版本
        p["policy"] = pol
        p["state"] = "default"
        p["cooldown_until_ms"] = None
        p["later_until_ms"] = None
        p["note"] = f"已回退到版本 {to_version}"
        p["updated_at_ms"] = now
        snap = dict(p)
        rec = {
            "record_id": f"pref-{now}-{uuid.uuid4().hex[:6]}",
            "group_id": group_id, "action": "rollback", "reason": f"to v{to_version}",
            "note": p["note"], "channel": "button", "event_key": None,
            "at_ms": now, "policy_before": target, "policy_after": dict(pol),
            "version_before": before_v, "version_after": pol["version"], "rolled_back": True,
        }
        _history.append(rec)
    _persist()
    return {"ok": True, "preference": snap, "record": rec, "answer": f"已回退到版本 {to_version}。"}


def should_remind(group_id: str, event_key: str, reason: str = "") -> dict:
    """判断某事件是否应该触发提醒(去重 + 偏好 + 冷却)。

    reason: unusable_vision / no_fix / conflict —— 对应 policy 开关。
    """
    now = int(time.time() * 1000)
    with _lock:
        p = _ensure(group_id)
        pol = p["policy"]
        # 1) 去重:同一 event_key 已提醒 → 不重复
        if event_key in _reminded:
            rec = _reminded[event_key]
            rec["replay_count"] = rec.get("replay_count", 0) + 1
            snap = dict(rec)
            _persist()
            return {"ok": True, "remind": False, "reason": "dedup", "record": snap,
                    "answer": "同一事件已提醒过,重放不重复触发提醒。"}
        # 2) 显式偏好关闭
        key_map = {"unusable_vision": "remind_on_unusable_vision",
                   "no_fix": "remind_on_no_fix", "conflict": "remind_on_conflict"}
        pol_key = key_map.get(reason)
        if pol_key and not pol.get(pol_key, True):
            return {"ok": True, "remind": False, "reason": "preference_off",
                    "answer": "该用户已显式关闭此类提醒,不再打扰。"}
        # 3) 冷却 / 稍后
        if _in_suppression(p, now):
            left = max((p.get("cooldown_until_ms") or 0), (p.get("later_until_ms") or 0)) - now
            return {"ok": True, "remind": False, "reason": "cooldown_or_later",
                    "cooldown_remaining_ms": left,
                    "answer": f"提醒处于冷却/稍后期,剩余约 {left // 1000}s。"}
        # 4) 允许提醒,登记幂等键
        rec = {
            "event_key": event_key, "group_id": group_id, "reason": reason,
            "first_at_ms": now, "replay_count": 0, "version": pol["version"],
        }
        _reminded[event_key] = rec
        snap = dict(rec)
    _persist()
    return {"ok": True, "remind": True, "reason": "allowed", "record": snap,
            "answer": "应触发一次提醒(已登记该事件,后续重放不再重复)。"}


def dismiss_event(group_id: str, event_key: str) -> dict:
    """用户主动清除某事件的提醒记录(可撤回)。"""
    with _lock:
        existed = _reminded.pop(event_key, None)
    _persist()
    return {"ok": True, "removed": existed is not None, "record": existed,
            "answer": "已清除该事件的提醒记录,可重新触发。"}


def history(group_id: str = "", limit: int = 20) -> List[dict]:
    with _lock:
        items = [dict(r) for r in _history if not group_id or r.get("group_id") == group_id]
    items.sort(key=lambda x: x["at_ms"], reverse=True)
    return items[:limit]


def compare(group_id: str = "") -> dict:
    """前后对照:提醒次数、重放去重次数、偏好版本变化。"""
    with _lock:
        reminded = {k: dict(v) for k, v in _reminded.items()
                    if not group_id or v.get("group_id") == group_id}
        hist = [dict(r) for r in _history if not group_id or r.get("group_id") == group_id]
    total = len(reminded)
    replays = sum(v.get("replay_count", 0) for v in reminded.values())
    versions = sorted({r.get("version_after", 0) for r in hist})
    return {
        "ok": True,
        "reminders_total": total,
        "replay_suppressed": replays,
        "feedback_count": len(hist),
        "versions": versions,
        "current_version": versions[-1] if versions else 0,
        "note": "前后对照:用户反馈后,同类提醒的触发次数与去重次数",
    }


if __name__ == "__main__":
    load()
    print("default policy:", DEFAULT_POLICY)
    print("valid actions:", sorted(VALID_ACTIONS))
    print("compare:", compare())
