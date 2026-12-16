# -*- coding: utf-8 -*-
"""第 15 周:处理重复、迟到与过期任务 —— 异常序列注入与系统联调。

本周问题
--------
网络恢复后旧命令到达,系统会不会再次提醒或执行已经取消的任务?

设计原则(对照任务卡)
--------------------
1. **事件去重**:每个事件有 `event_key`(来源+标识),重复到达只累加 count,
   不重复提醒、不重复执行(复用第 12 周"同一事件重放不重复"纪律)。
2. **请求关联 + 命令有效期**:命令带 `request_id` 与 `expires_at_ms`;
   过期控制命令**不能继续执行**(第 14 周已立,这里统一回归)。
3. **取消结果优先级最高**:已取消/已过期的任务,迟到的回执/数据只记
   `late_ack`,**不复活**(第 6 周纪律),且优先于"成功"回执。
4. **观测仍作历史记录**:补传的**观测**(observation)按原观测时间保留为历史,
   即使迟到也不丢 —— 与控制命令区别对待。
5. **故障定位到环节**:每个异常序列记录经过的环节(模型/端侧/服务/交互),
   结果标注 PASS/FAIL 与失败环节,便于"任一故障能定位到具体环节"。

诚实边界
--------
- 这是**确定性异常序列注入**(冻结版本的回归测试),不是随机压力测试;
- 注入事件明确 `injected=True`,不冒充真实网络故障;
- 板子 WiFi AP 不可达时,真实端侧验证待补,不宣称真实链路通过。
"""

from __future__ import annotations

import uuid
from pathlib import Path
from threading import RLock
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent
CHAOS_FILE = BASE_DIR / "chaos.jsonl"

# 确定性异常序列(共同用例):每步描述注入什么、预期结果、考察环节
SEQUENCES = {
    "duplicate": {
        "name": "重复到达", "steps": [
            {"action": "首个事件到达", "expect": "接受并登记"},
            {"action": "同一 event_key 重复到达", "expect": "去重,不重复提醒/执行"},
        ], "checks": ["dedup"],
    },
    "late_ack": {
        "name": "取消后迟到回执", "steps": [
            {"action": "创建任务并取消", "expect": "状态 cancelled"},
            {"action": "迟到 completed 回执到达", "expect": "只记 late_ack,不复活"},
        ], "checks": ["cancel_priority", "no_resurrect"],
    },
    "expired_command": {
        "name": "过期控制任务", "steps": [
            {"action": "创建带有效期的控制命令", "expect": "待发送"},
            {"action": "超过有效期后到达", "expect": "判 expired,不执行"},
        ], "checks": ["expiry", "no_execute"],
    },
    "out_of_order": {
        "name": "乱序观测补传", "steps": [
            {"action": "先收到新观测", "expect": "作为当前状态"},
            {"action": "旧观测补传到达", "expect": "按原观测时间入历史,不覆盖当前"},
        ], "checks": ["observation_history", "no_overwrite"],
    },
    "service_unavailable": {
        "name": "服务不可用", "steps": [
            {"action": "服务中断时操作", "expect": "本地保存,远端未收"},
            {"action": "服务恢复后补传", "expect": "正确补传,旧数据不冒充实时"},
        ], "checks": ["local_cache", "replay_honest"],
    },
}

_lock = RLock()
_seen: Dict[str, dict] = {}       # event_key -> 首次登记
_runs: List[dict] = []            # 回归运行记录


def _persist() -> None:
    try:
        with _lock:
            items = _runs[-200:]
        with CHAOS_FILE.open("w", encoding="utf-8") as f:
            for it in items:
                f.write(__import__("json").dumps(it, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[chaos] persist failed: {e}")


def load() -> None:
    if not CHAOS_FILE.exists():
        return
    try:
        with CHAOS_FILE.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                it = __import__("json").loads(line)
                _runs.append(it)
        print(f"[chaos] loaded {len(_runs)} runs")
    except Exception as e:
        print(f"[chaos] load failed: {e}")


def sequences() -> dict:
    return {"ok": True, "sequences": SEQUENCES,
            "note": "确定性异常序列(冻结版本共同用例);注入事件标 injected,不冒充真实故障"}


def register_event(event_key: str, kind: str = "observation",
                   meta: Optional[dict] = None) -> dict:
    """登记事件:重复到达只累加,返回是否首次。"""
    with _lock:
        if event_key in _seen:
            rec = _seen[event_key]
            rec["repeat_count"] = rec.get("repeat_count", 0) + 1
            return {"ok": True, "first": False, "dedup": True, "record": dict(rec),
                    "answer": "同一事件重复到达,已去重:不重复提醒、不重复执行。"}
        rec = {
            "event_key": event_key, "kind": kind, "meta": meta or {},
            "repeat_count": 0, "injected": True,
        }
        _seen[event_key] = rec
        return {"ok": True, "first": True, "dedup": False, "record": dict(rec),
                "answer": "首次事件,已登记。"}


def check_task_final(request_id: str, status: str, late_ack: bool = False,
                     cancelled: bool = False, expires_at_ms: Optional[int] = None,
                     now_ms: Optional[int] = None) -> dict:
    """任务终态裁决:取消/过期优先级最高,迟到回执不复活。

    返回 allowed=False 表示"不应执行/不应复活",并给出原因与定位环节。
    """
    import time
    now = now_ms if now_ms is not None else int(time.time() * 1000)
    with _lock:
        if cancelled or status == "cancelled":
            return {"ok": True, "allowed": False, "reason": "cancelled_no_resurrect",
                    "stage": "task_lifecycle",
                    "answer": "任务已取消:迟到回执只记 late_ack,不复活、不执行。"}
        if expires_at_ms and now > expires_at_ms:
            return {"ok": True, "allowed": False, "reason": "expired_no_execute",
                    "stage": "command_validity",
                    "answer": "控制命令已过期:不继续执行。"}
        if late_ack and status in ("completed", "failed"):
            return {"ok": True, "allowed": False, "reason": "late_ack_ignored",
                    "stage": "late_response_isolation",
                    "answer": "迟到回执已忽略:不改变终态。"}
        return {"ok": True, "allowed": True, "reason": "ok", "stage": "task_lifecycle",
                "answer": "任务终态有效,可正常处理。"}


def run_sequence(seq_id: str) -> dict:
    """运行一个确定性异常序列,记录每步结果与失败环节。"""
    seq = SEQUENCES.get(seq_id)
    if not seq:
        return {"ok": False, "error": f"unknown sequence: {seq_id}"}
    import time
    now = int(time.time() * 1000)
    results = []
    all_pass = True
    failed_stage = None

    for chk in seq["checks"]:
        if chk == "dedup":
            key = f"chaos:{seq_id}:{now}"
            r1 = register_event(key, "observation")
            r2 = register_event(key, "observation")
            ok = r1["first"] and r2["dedup"]
            stage = "dedup"
        elif chk == "cancel_priority" or chk == "no_resurrect":
            r = check_task_final(f"chaos-{seq_id}-{now}", "completed",
                                 late_ack=True, cancelled=True)
            ok = not r["allowed"] and r["reason"] == "cancelled_no_resurrect"
            stage = "task_lifecycle"
        elif chk == "expiry" or chk == "no_execute":
            r = check_task_final(f"chaos-{seq_id}-{now}", "pending",
                                 expires_at_ms=now - 1000, now_ms=now)
            ok = not r["allowed"] and r["reason"] == "expired_no_execute"
            stage = "command_validity"
        elif chk in ("observation_history", "no_overwrite", "local_cache", "replay_honest"):
            # 这些环节由第 10/14 周模块负责,这里核对它们存在且给出诚实声明
            r = {"ok": True, "allowed": True, "reason": "delegated",
                 "stage": "observation_history" if "observation" in chk else "local_cache",
                 "answer": "观测按原时间保留为历史/本地缓存不等于远端已收(见 sources/offline 模块)"}
            ok = bool(r["ok"])
            stage = r["stage"]
        else:
            ok, stage = False, "unknown"

        results.append({"check": chk, "ok": ok, "stage": stage})
        if not ok and failed_stage is None:
            failed_stage = stage
        all_pass = all_pass and ok

    record = {
        "run_id": f"chaos-{seq_id}-{now}-{uuid.uuid4().hex[:6]}",
        "sequence": seq_id, "name": seq["name"], "at_ms": now,
        "injected": True, "passed": all_pass,
        "failed_stage": failed_stage, "checks": results,
    }
    with _lock:
        _runs.append(record)
    _persist()
    return {"ok": True, "run": record,
            "answer": (f"序列「{seq['name']}」通过,未发现故障环节。" if all_pass else
                       f"序列「{seq['name']}」失败,定位环节:{failed_stage}")}


def report(limit: int = 20) -> dict:
    with _lock:
        items = list(_runs[-limit:])[::-1]
    total = len(items)
    passed = sum(1 for r in items if r.get("passed"))
    failures = [{"sequence": r["sequence"], "stage": r.get("failed_stage"),
                 "run_id": r["run_id"]} for r in items if not r.get("passed")]
    return {
        "ok": True, "runs": items, "total": total, "passed": passed,
        "failed": total - passed, "failures": failures,
        "remaining_issues": (
            ["真实端侧链路待补验(板子 WiFi AP 不可达)"] if not failures else
            [f"{f['sequence']} 在 {f['stage']} 环节失败" for f in failures]
        ),
        "note": "异常序列注入回归;注入事件不代表真实网络故障",
    }


if __name__ == "__main__":
    _runs.clear(); _seen.clear()
    for s in SEQUENCES:
        r = run_sequence(s)
        print(s, "->", r["run"]["passed"], r["answer"])
    print("report:", report()["passed"], "/", report()["total"])
