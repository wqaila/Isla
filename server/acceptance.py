# -*- coding: utf-8 -*-
"""第 18 周:现场验收与联合复盘 —— 核心任务、证据类型与未完成能力。

本周问题
--------
能否用一个正常任务和一个失败任务,说明原型真正具备的能力?

设计原则(对照任务卡)
--------------------
1. **核心任务脚本**:一个正常任务 + 一个失败任务 + 一个异常恢复抽测;
   核对真实模型、实体操作、运行位置、数据来源及版本。
2. **证据类型分级**:
   - `real_hardware`:真实设备/实物操作产生的证据 → 认定能力达成;
   - `real_model`:真实模型(服务端)推理 → 认定该模型能力(注明非端侧);
   - `video` / `simulation`:仅视频或模拟输出 → **不认定相应实物/模型能力达成**。
3. **结果与报告一致**:验收报告逐项标注 PASS/FAIL 与证据类型,
   未完成能力**明确列出**,不掩盖。
4. **外部故障区分**:现场突发外部故障时,用同版本参考环境复现并登记补验,
   保留"个人能力"与"外部条件"的区分。

诚实边界(任务卡当堂验证)
--------------------------
- 运行结果与报告一致;
- 未完成能力明确列出;
- 只有视频或模拟输出不认定相应实物/模型能力达成。
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from threading import RLock
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent
ACCEPTANCE_FILE = BASE_DIR / "acceptance.json"

# 证据类型:只有前两种认定能力达成
EVIDENCE = {
    "real_hardware": {"name": "真实设备/实物", "counts": True,
                      "note": "真实板子/摄像头/实体操作产生"},
    "real_model": {"name": "真实模型推理", "counts": True,
                   "note": "服务端真实模型(注明非端侧)"},
    "video": {"name": "仅视频", "counts": False,
              "note": "只有视频,不认定实物/模型能力达成"},
    "simulation": {"name": "模拟输出", "counts": False,
                   "note": "模拟/注入输出,不认定实物/模型能力达成"},
}

# 现场核心任务脚本
TASKS = {
    "normal": {
        "name": "正常任务", "goal": "抓拍一张 → 得到画面判定 → 回应是否重拍",
        "checks": ["抓拍成功", "视觉判定输出", "询问可回应", "运行位置如实"],
        "requires": ["real_hardware", "real_model"],
    },
    "failure": {
        "name": "失败任务", "goal": "板端离线/摄像头失败时,系统明确失败不谎报成功",
        "checks": ["失败状态明确", "不把旧图/旧值当本次成功", "有可理解提示"],
        "requires": ["real_hardware"],
    },
    "recovery": {
        "name": "异常恢复抽测", "goal": "取消/迟到/断网后状态正确恢复",
        "checks": ["取消不复活", "迟到不重复", "断网本地保存恢复后补传"],
        "requires": ["real_hardware"],
    },
}

_lock = RLock()
_state = {"runs": [], "gaps": [], "external_faults": []}


def _persist() -> None:
    try:
        with _lock:
            data = dict(_state)
        ACCEPTANCE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"[acceptance] persist failed: {e}")


def load() -> None:
    global _state
    if not ACCEPTANCE_FILE.exists():
        return
    try:
        _state = json.loads(ACCEPTANCE_FILE.read_text(encoding="utf-8"))
        _state.setdefault("runs", []); _state.setdefault("gaps", [])
        _state.setdefault("external_faults", [])
        print(f"[acceptance] loaded {len(_state['runs'])} runs")
    except Exception as e:
        print(f"[acceptance] load failed: {e}")


def scripts() -> dict:
    return {"ok": True, "tasks": TASKS, "evidence_types": EVIDENCE,
            "note": "只有 real_hardware/real_model 认定能力达成;视频/模拟不认定"}


def run_task(*, task_id: str, evidence_type: str, passed: bool,
             detail: str = "", result_matches_report: bool = True,
             external_fault: bool = False, retest_needed: bool = False) -> dict:
    """记录一次现场核心任务运行。证据类型决定是否认定能力达成。"""
    task_id = task_id.strip()
    if task_id not in TASKS:
        return {"ok": False, "error": f"unknown task: {task_id}"}
    if evidence_type not in EVIDENCE:
        return {"ok": False, "error": f"invalid evidence_type: {evidence_type}"}
    ev = EVIDENCE[evidence_type]
    counts = bool(ev["counts"] and passed)
    now = int(time.time() * 1000)
    run = {
        "run_id": f"acc-{now}-{uuid.uuid4().hex[:6]}",
        "task_id": task_id, "task_name": TASKS[task_id]["name"],
        "evidence_type": evidence_type,
        "evidence_name": ev["name"],
        "passed": bool(passed),
        "counts_as_capability": counts,   # 视频/模拟即便 passed 也不认定
        "detail": detail,
        "result_matches_report": bool(result_matches_report),
        "external_fault": bool(external_fault),
        "retest_needed": bool(retest_needed),
        "at_ms": now,
    }
    with _lock:
        _state["runs"].append(run)
        # 未完成能力:未通过,或证据类型不认定
        if not counts:
            reason = ("证据类型为 %s,不认定能力达成" % ev["name"] if not ev["counts"]
                      else "任务未通过")
            _state["gaps"].append({
                "task_id": task_id, "task_name": TASKS[task_id]["name"],
                "reason": reason, "run_id": run["run_id"], "at_ms": now,
            })
        if external_fault:
            _state["external_faults"].append({
                "task_id": task_id, "run_id": run["run_id"],
                "note": "外部故障,需同版本参考环境复现并补验", "at_ms": now,
            })
    _persist()
    msg = ("通过并认定能力达成(证据:%s)" % ev["name"] if counts else
           "未认定能力达成:%s" % ("证据为%s,不认定" % ev["name"] if not ev["counts"]
                                   else "任务未通过"))
    return {"ok": True, "run": run, "answer": msg}


def report() -> dict:
    with _lock:
        runs = list(_state["runs"])
    # 每个任务最新一次运行
    latest = {}
    for r in runs:
        latest[r["task_id"]] = r
    task_status = []
    for tid, t in TASKS.items():
        r = latest.get(tid)
        task_status.append({
            "task_id": tid, "name": t["name"],
            "ran": r is not None,
            "passed": bool(r and r["passed"]),
            "counts_as_capability": bool(r and r["counts_as_capability"]),
            "evidence": r["evidence_name"] if r else None,
            "result_matches_report": bool(r and r["result_matches_report"]) if r else None,
        })
    # 当前未完成能力/外部故障:按每个任务最新一次运行计算(历史保留在 runs 里),
    # 避免反复运行后同一未完成项在清单里重复堆积。
    cur_gaps, cur_faults = _current_from_latest(latest)
    return {
        "ok": True,
        "task_status": task_status,
        "runs": runs,
        "gaps": cur_gaps,
        "external_faults": cur_faults,
        "all_passed": all(x["counts_as_capability"] for x in task_status),
        "uncompleted": [g["task_name"] + ":" + g["reason"] for g in cur_gaps],
        "note": "运行结果须与报告一致;未完成能力已明确列出;视频/模拟不认定能力达成",
    }


def _current_from_latest(latest: dict):
    """按每任务最新运行推导当前未完成能力与外部故障(不重复堆积)。"""
    cur_gaps, cur_faults = [], []
    for tid, t in TASKS.items():
        r = latest.get(tid)
        if not r:
            continue
        if not r["counts_as_capability"]:
            ev = EVIDENCE.get(r["evidence_type"], {"counts": False, "name": r.get("evidence_name", "")})
            reason = ("证据类型为 %s,不认定能力达成" % ev["name"] if not ev["counts"]
                      else "任务未通过")
            cur_gaps.append({"task_id": tid, "task_name": t["name"], "reason": reason,
                             "run_id": r["run_id"], "at_ms": r["at_ms"]})
        if r.get("external_fault"):
            cur_faults.append({"task_id": tid, "run_id": r["run_id"],
                               "note": "外部故障,需同版本参考环境复现并补验", "at_ms": r["at_ms"]})
    return cur_gaps, cur_faults


def gaps() -> dict:
    with _lock:
        runs = list(_state["runs"])
    latest = {}
    for r in runs:
        latest[r["task_id"]] = r
    cur_gaps, cur_faults = _current_from_latest(latest)
    return {"ok": True, "uncompleted": cur_gaps, "external_faults": cur_faults,
            "note": "未完成能力明确列出;外部故障保留个人能力与外部条件的区分"}


if __name__ == "__main__":
    load()
    print("tasks:", list(TASKS))
    print("evidence:", {k: v["counts"] for k, v in EVIDENCE.items()})
    r = run_task(task_id="normal", evidence_type="video", passed=True)
    print("video run counts?", r["run"]["counts_as_capability"])
