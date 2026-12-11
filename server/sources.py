# -*- coding: utf-8 -*-
"""第 10 周:区分传感器观测与当前状态 —— 多源状态模型。

本周问题
--------
定位、运动和 network 信息不是同时到达,怎样避免把旧数据当成当前状态?

设计原则(对照任务卡)
--------------------
1. **三种时间严格分离**:
   - `collected_at_ms` 采集时间:传感源采到样本的时刻(板端/传感源时间戳);
   - `observed_at_ms`  观测时间:被观测现象/事件发生的时刻(可与采集不同,补传时尤甚);
   - `received_at_ms`  接收时间:服务端真正收到的时刻。
   不要求三者相等,也不要求"同一时刻采样"。
2. **四种状态**:`not_attempted`(未尝试)/ `failed`(失败)/ `ok`(成功)/ `stale`(陈旧)。
   - GNSS 无有效解(no_fix)→ `failed`,**不写成设备故障**;
   - 有旧位置但本次 no_fix → 保留旧观测为 `stale`,本次为 `failed`,两者并存;
   - 网络在线但位置未更新 → network=ok、position=stale,各自独立,不互相覆盖。
3. **补传按原观测时间解释**:backfill 事件带 observed_at_ms,年龄按它算,
   不按到达时间;原始观测(raw)完整保留,不补造位置。
4. **缺失源明确标注**:本硬件(QMA7981 + OV2640 + WiFi)没有 GNSS,
   position 源默认 `not_attempted`,注明"无此硬件",不假定全部硬件上线。
5. **无证据不补造位置**:没有任何 position 观测时,位置字段为 None,
   页面显示"未尝试",绝不填一个猜测坐标。

状态判定
--------
- 事件 status=failed        → failed(失败原因写进 note,不等于设备故障)
- 事件 status=not_attempted → not_attempted
- 事件 status=ok 且 age>=stale_ms → stale(陈旧)
- 事件 status=ok 且 age<stale_ms  → ok(成功且新鲜)
- 从未有事件               → not_attempted(未尝试)
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from threading import RLock
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent
SOURCE_FILE = BASE_DIR / "sources.jsonl"

DEFAULT_STALE_MS = 10_000   # 超过 10s 没更新算陈旧(运动数据 5Hz,10s 足够判定)
MAX_EVENTS = 500

# 本项目的源清单。position 明确标注"无此硬件",缺失源不假定上线。
SOURCE_CATALOG = {
    "motion":   {"name": "运动(惯性)", "hardware": "QMA7981 三轴加速度计(板载)", "available": True},
    "vision":   {"name": "视觉(摄像头)", "hardware": "OV2640(板载,按需抓拍)", "available": True},
    "network":  {"name": "网络(WiFi)", "hardware": "ESP32-S3 WiFi / RSSI", "available": True},
    "position": {"name": "定位(GNSS)", "hardware": "无此硬件(本板未集成 GNSS)", "available": False},
}

VALID_STATUS = {"not_attempted", "failed", "ok", "stale", "no_fix"}

_lock = RLock()
_events: dict[str, dict] = {}   # event_id -> event(原始观测,完整保留)


# ---------------------------------------------------------------- 持久化

def _persist() -> None:
    try:
        with _lock:
            items = sorted(_events.values(), key=lambda x: x["received_at_ms"])[-MAX_EVENTS:]
        with SOURCE_FILE.open("w", encoding="utf-8") as f:
            for it in items:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[sources] persist failed: {e}")


def load() -> None:
    if not SOURCE_FILE.exists():
        return
    try:
        with SOURCE_FILE.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    it = json.loads(line)
                    if it.get("event_id"):
                        _events[it["event_id"]] = it
                except json.JSONDecodeError:
                    continue
        print(f"[sources] loaded {len(_events)} events")
    except Exception as e:
        print(f"[sources] load failed: {e}")


# ---------------------------------------------------------------- 记录事件

def record(
    *,
    source: str,
    group_id: str = "",
    device_id: str = "",
    status: str = "ok",
    collected_at_ms: Optional[int] = None,
    observed_at_ms: Optional[int] = None,
    raw: Optional[dict] = None,
    note: str = "",
    event_id: str = "",
    backfill: bool = False,
) -> dict:
    """记录一次传感源观测事件。

    backfill=True 表示补传:observed_at_ms 是原始观测时刻, age 按它算,
    不按当前到达时刻;raw 原样保存。
    """
    now = int(time.time() * 1000)
    source = source.strip()
    if source not in SOURCE_CATALOG:
        return {"ok": False, "error": f"unknown source: {source}"}
    if status not in VALID_STATUS:
        return {"ok": False, "error": f"invalid status: {status}"}

    eid = event_id or f"src-{now}-{source}"
    with _lock:
        ev = {
            "event_id": eid,
            "source": source,
            "group_id": group_id or "",
            "device_id": device_id or "",
            "status": status,
            "collected_at_ms": collected_at_ms,
            "observed_at_ms": observed_at_ms if observed_at_ms is not None else collected_at_ms,
            "received_at_ms": now,
            "backfill": bool(backfill),
            "raw": raw or {},
            "note": note or ("补传数据,按原观测时间解释" if backfill else ""),
        }
        _events[eid] = ev
        if len(_events) > MAX_EVENTS:
            for old in sorted(_events, key=lambda k: _events[k]["received_at_ms"])[:-MAX_EVENTS]:
                _events.pop(old, None)
        snap = dict(ev)
    _persist()
    print(f"[sources] {source} status={status} obs={snap['observed_at_ms']} backfill={backfill}")
    return {"ok": True, "event": snap}


# ---------------------------------------------------------------- 状态汇总

def _age_of(ev: dict, now: int) -> Optional[int]:
    """数据年龄:优先按观测时间,其次采集时间,最后接收时间。"""
    t = ev.get("observed_at_ms") or ev.get("collected_at_ms") or ev.get("received_at_ms")
    return max(0, now - int(t)) if t else None


def _state_of(source: str, ev: Optional[dict], now: int, stale_ms: int) -> dict:
    cat = SOURCE_CATALOG[source]
    base = {
        "source": source,
        "name": cat["name"],
        "hardware": cat["hardware"],
        "available": cat["available"],
        "status": "not_attempted",
        "status_cn": "未尝试",
        "age_ms": None,
        "observed_at_ms": None,
        "collected_at_ms": None,
        "received_at_ms": None,
        "backfill": False,
        "raw": None,
        "note": "",
        "prompt": "",
    }
    if ev is None:
        base["note"] = ("无此硬件,未尝试采集(不假定上线)" if not cat["available"]
                        else "还没有任何观测,未尝试")
        base["prompt"] = ("没有定位硬件,无法给出位置 —— 不补造坐标"
                          if not cat["available"] else "尚未采集,当前状态未知")
        return base

    st = ev["status"]
    age = _age_of(ev, now)
    base.update({
        "observed_at_ms": ev.get("observed_at_ms"),
        "collected_at_ms": ev.get("collected_at_ms"),
        "received_at_ms": ev.get("received_at_ms"),
        "age_ms": age,
        "backfill": ev.get("backfill", False),
        "raw": ev.get("raw"),
        "note": ev.get("note", ""),
    })

    if st == "no_fix":
        base["status"] = "failed"
        base["status_cn"] = "失败(无有效解)"
        base["prompt"] = "本次没有有效解(GNSS no_fix),不等于设备故障;保留上一次观测,不补造位置"
    elif st == "failed":
        base["status"] = "failed"
        base["status_cn"] = "失败"
        base["prompt"] = "本次采集失败,原因见备注;不代表设备故障"
    elif st == "not_attempted":
        base["status"] = "not_attempted"
        base["status_cn"] = "未尝试"
        base["prompt"] = "本次未尝试采集,当前状态未知"
    elif age is not None and age >= stale_ms:
        base["status"] = "stale"
        base["status_cn"] = "陈旧"
        base["prompt"] = f"有一条旧观测({age // 1000}s 前),不是当前状态;按原观测时间解释"
    else:
        base["status"] = "ok"
        base["status_cn"] = "成功"
        base["prompt"] = "有新鲜观测,可作为当前状态参考"
    return base


def snapshot(group_id: str = "", stale_ms: int = DEFAULT_STALE_MS) -> dict:
    """多源状态快照:每个源独立计算,互不覆盖。"""
    now = int(time.time() * 1000)
    with _lock:
        items = list(_events.values())
    out = []
    for source in SOURCE_CATALOG:
        cand = [e for e in items
                if e["source"] == source and (not group_id or e.get("group_id") == group_id)]
        # 最新一条:按接收时间(而不是观测时间)取最新的事件,
        # 这样"补传的旧观测"不会覆盖最新状态 —— 补传本身仍单独保留在 history 里。
        latest = max(cand, key=lambda e: e["received_at_ms"]) if cand else None
        out.append(_state_of(source, latest, now, stale_ms))
    return {"ok": True, "sources": out, "server_time_ms": now, "stale_ms": stale_ms}


def history(source: str = "", group_id: str = "", limit: int = 20) -> List[dict]:
    with _lock:
        items = [dict(e) for e in _events.values()
                 if (not source or e["source"] == source)
                 and (not group_id or e.get("group_id") == group_id)]
    items.sort(key=lambda e: e["received_at_ms"], reverse=True)
    return items[:limit]


# ---------------------------------------------------------------- 自测

if __name__ == "__main__":
    load()
    now = int(time.time() * 1000)
    print("sources:", ", ".join(SOURCE_CATALOG))
    print("snapshot (before any event):")
    for s in snapshot()["sources"]:
        print(f"  {s['source']:<9} {s['status_cn']:<12} avail={s['available']}")
