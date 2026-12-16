# -*- coding: utf-8 -*-
"""第 16 周:用任务与运行数据检验体验 —— 测试记录与指标计算。

本周问题
--------
功能可以演示以后,如何证明用户看得懂、操作得了、出错后能恢复?

设计原则(对照任务卡)
--------------------
1. **测试任务 + 观察记录 + 指标**:定义与第 9 周同类任务对照的测试任务;
   记录每次尝试的 成功/失败/等待/误解;计算任务完成率、状态理解率、
   误触发率、恢复成功率。
2. **小样本范围与局限**:明确样本量、说明"满意评价不能替代任务成功证据",
   不将同伴结论外推至儿童或老人群体。
3. **同伴测试 vs 目标用户测试**:参与者类型如实标注(companion/target_user);
   **无目标用户参与时如实标为同伴测试**,不冒充。
4. **不补造参与者或数据**:只记录真实录入的观察;无数据时指标为 None,
   不生成假记录、不填假样本。现场人员不足时提示"安排同班交叉测试",不得补造。

诚实边界(任务卡反复强调)
--------------------------
- 保留失败尝试及样本数;满意评价 ≠ 任务成功证据;
- 不将同伴结论外推至儿童或老人群体;
- 不得补造参与者或数据。
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from threading import RLock
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent
USERTEST_FILE = BASE_DIR / "usertest.jsonl"

# 测试任务(与第 9 周同类任务对照:抓拍 → 看判定 → 决定重拍/忽略)
TASKS = {
    "T1_view_status": {
        "name": "查看当前设备状态", "week9_analog": "查设备在线",
        "goal": "说出设备是否在线、最近一次上报多久前", "success_criteria": "正确说出在线状态",
    },
    "T2_capture": {
        "name": "抓拍一张环境图像", "week9_analog": "抓拍一张",
        "goal": "点抓拍并看到一张图像与画面判定", "success_criteria": "完成抓拍且能说出判定结论",
    },
    "T3_respond_inquiry": {
        "name": "回应'是否重拍'询问", "week9_analog": "确认重拍/忽略",
        "goal": "在系统主动询问时做出确认或忽略", "success_criteria": "完成一次确认或忽略且状态更新",
    },
    "T4_offline_understand": {
        "name": "理解'本地已保存/远端未收'", "week9_analog": "离线状态",
        "goal": "说出操作是否已到远端", "success_criteria": "正确区分本地已保存与远端已收",
    },
}

VALID_PARTICIPANT = {"companion", "target_user"}
VALID_OUTCOME = {"success", "fail", "waiting", "misunderstood"}

_lock = RLock()
_records: List[dict] = []


def _persist() -> None:
    try:
        with _lock:
            items = _records[-500:]
        with USERTEST_FILE.open("w", encoding="utf-8") as f:
            for it in items:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[usertest] persist failed: {e}")


def load() -> None:
    if not USERTEST_FILE.exists():
        return
    try:
        with USERTEST_FILE.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        _records.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        print(f"[usertest] loaded {len(_records)} records")
    except Exception as e:
        print(f"[usertest] load failed: {e}")


def tasks() -> dict:
    return {"ok": True, "tasks": TASKS,
            "note": "测试任务与第 9 周同类任务对照;同伴测试与目标用户测试需如实标注"}


def record(*, task_id: str, participant_type: str, outcome: str,
           participant_id: str = "", note: str = "", round_no: int = 2,
           duration_ms: Optional[int] = None, age_group: str = "adult",
           injection: bool = False) -> dict:
    """记录一次真实观察。不补造:outcome 必须由真实测试填写。

    injection=True 仅用于界面/流程测试,明确标记,不计入真实指标。
    """
    task_id = task_id.strip()
    if task_id not in TASKS:
        return {"ok": False, "error": f"unknown task: {task_id}"}
    if participant_type not in VALID_PARTICIPANT:
        return {"ok": False, "error": f"invalid participant_type: {participant_type}"}
    if outcome not in VALID_OUTCOME:
        return {"ok": False, "error": f"invalid outcome: {outcome}"}
    now = int(time.time() * 1000)
    rec = {
        "record_id": f"ut-{now}-{uuid.uuid4().hex[:6]}",
        "task_id": task_id,
        "participant_type": participant_type,   # companion / target_user
        "participant_id": participant_id or f"P-{uuid.uuid4().hex[:4]}",
        "age_group": age_group,                  # 仅记录成人;不外推儿童/老人
        "outcome": outcome,
        "note": note,
        "round_no": int(round_no),
        "duration_ms": duration_ms,
        "at_ms": now,
        "injection": bool(injection),
    }
    with _lock:
        _records.append(rec)
    _persist()
    return {"ok": True, "record": rec,
            "answer": "已记录一次真实观察。" if not injection else
                      "已记录(注入测试,不计入真实指标)。"}


def metrics(round_no: Optional[int] = None, exclude_injection: bool = True) -> dict:
    """计算体验指标。无真实数据时返回 None,不编造。"""
    with _lock:
        rows = [r for r in _records
                if (round_no is None or r.get("round_no") == round_no)
                and (not exclude_injection or not r.get("injection"))]
    total = len(rows)
    if total == 0:
        return {
            "ok": True, "sample_size": 0,
            "completion_rate": None, "state_understanding_rate": None,
            "mis_trigger_rate": None, "recovery_success_rate": None,
            "participants": 0, "companion_only": True,
            "note": "暂无真实观察记录:不补造数据。请录入真实测试结果后再看指标。",
            "limitations": ["样本量为 0,任何比率都不可计算,更不能外推。"],
        }
    success = sum(1 for r in rows if r["outcome"] == "success")
    misunderstood = sum(1 for r in rows if r["outcome"] == "misunderstood")
    # 恢复成功率:误解/失败后,同参与者同任务后续出现 success
    by_p = {}
    for r in sorted(rows, key=lambda x: x["at_ms"]):
        by_p.setdefault((r["participant_id"], r["task_id"]), []).append(r)
    recovery_attempts, recovery_ok = 0, 0
    for seq in by_p.values():
        had_bad = False
        for r in seq:
            if r["outcome"] in ("fail", "misunderstood"):
                had_bad = True
            elif r["outcome"] == "success" and had_bad:
                recovery_attempts += 1
                recovery_ok += 1
                had_bad = False
    participants = len({r["participant_id"] for r in rows})
    companion_only = all(r["participant_type"] == "companion" for r in rows)
    return {
        "ok": True,
        "sample_size": total,
        "participants": participants,
        "completion_rate": round(success / total, 3),
        "state_understanding_rate": round(1 - misunderstood / total, 3),
        "mis_trigger_rate": round(sum(1 for r in rows if r["outcome"] == "waiting") / total, 3),
        "recovery_success_rate": (round(recovery_ok / recovery_attempts, 3)
                                  if recovery_attempts else None),
        "companion_only": companion_only,
        "by_task": _by_task(rows),
        "note": ("当前为同伴测试,结论不外推至目标用户(儿童/老人等)。"
                 if companion_only else "含目标用户测试;样本有限,结论谨慎。"),
        "limitations": [
            f"样本量 {total} 次尝试 / {participants} 名参与者,属小样本形成性测试。",
            "满意评价不能替代任务成功证据;指标以实际成功/失败记录为准。",
            "同伴测试结论不外推至儿童或老人群体。",
        ],
    }


def _by_task(rows: List[dict]) -> dict:
    out = {}
    for r in rows:
        t = r["task_id"]
        d = out.setdefault(t, {"total": 0, "success": 0})
        d["total"] += 1
        if r["outcome"] == "success":
            d["success"] += 1
    for t, d in out.items():
        d["rate"] = round(d["success"] / d["total"], 3) if d["total"] else None
    return out


def report() -> dict:
    """两轮对照 + 问题-证据-修改建议对应表 + 原始记录。"""
    with _lock:
        rows = list(_records)
    r1 = metrics(round_no=1)
    r2 = metrics(round_no=2)
    # 问题-证据-建议:从误解/失败记录归纳
    issues = []
    for r in rows:
        if r.get("injection"):
            continue
        if r["outcome"] in ("misunderstood", "fail"):
            issues.append({
                "problem": f"{TASKS[r['task_id']]['name']}出现{r['outcome']}",
                "evidence": f"record={r['record_id']} participant={r['participant_id']} note={r['note']}",
                "suggestion": _suggest(r),
            })
    return {
        "ok": True,
        "round1": r1, "round2": r2,
        "issues": issues,
        "raw_records": rows[-50:],
        "note": "两轮可比较记录;满意评价不能替代任务成功证据;不补造参与者或数据",
    }


def _suggest(r: dict) -> str:
    m = {
        "T1_view_status": "检查状态文案是否直白,补'多久前'的显著提示",
        "T2_capture": "检查抓拍按钮可见性与判定结论是否易读",
        "T3_respond_inquiry": "检查询问出现时机与确认/忽略按钮区分度",
        "T4_offline_understand": "强化'本地已保存/远端未收'的双重状态文案",
    }
    return m.get(r["task_id"], "结合观察记录定位并改进")


if __name__ == "__main__":
    _records.clear()
    print("tasks:", list(TASKS))
    print("empty metrics:", metrics()["sample_size"], metrics()["completion_rate"])
    record(task_id="T2_capture", participant_type="companion", outcome="success", round_no=2)
    record(task_id="T2_capture", participant_type="companion", outcome="misunderstood", round_no=2)
    print("metrics:", metrics()["completion_rate"], metrics()["sample_size"])
