# -*- coding: utf-8 -*-
"""第 18 周当堂验证:现场验收与联合复盘(自动部分)。

用法:
    server/.venv/Scripts/python.exe scripts/verify_week18.py

覆盖(对照任务卡「当堂验证:运行结果与报告一致;未完成能力明确列出;
只有视频或模拟输出不认定相应实物/模型能力达成」)
--------------------------------------------------
W18-1 核心任务脚本:正常/失败/异常恢复三任务。
W18-2 证据类型:真实设备/真实模型认定;视频/模拟不认定。
W18-3 视频不算能力:video 证据即使 passed 也不认定。
W18-4 模拟不算能力:simulation 同理。
W18-5 真实证据认定:real_hardware passed → 认定。
W18-6 未完成能力列出:未认定项进 gaps。
W18-7 结果与报告一致:result_matches_report 标记。
W18-8 外部故障补验:external_fault 登记。
"""

import json
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000"
TIMEOUT = 40
results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail else ""))
    return ok


def post(path, body, timeout=TIMEOUT):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8")), r.status
    except urllib.error.HTTPError as e:
        return json.loads(e.read().decode("utf-8")), e.code


def get(path, timeout=TIMEOUT):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    print("=" * 64)
    print("  第 18 周当堂验证 —— 现场验收与联合复盘")
    print("=" * 64)

    # ---------- W18-1 核心任务脚本 ----------
    print("\n=== W18-1 核心任务脚本 ===")
    s = get("/api/acceptance/scripts")
    tasks = s.get("tasks") or {}
    check("W18-1a 三任务齐全", set(tasks) >= {"normal", "failure", "recovery"}, str(list(tasks)))
    check("W18-1b 正常任务含真实证据要求",
          "real_hardware" in (tasks.get("normal", {}).get("requires") or []))

    # ---------- W18-2 证据类型 ----------
    print("\n=== W18-2 证据类型分级 ===")
    ev = s.get("evidence_types") or {}
    check("W18-2a 真实设备认定", (ev.get("real_hardware") or {}).get("counts") is True)
    check("W18-2b 真实模型认定", (ev.get("real_model") or {}).get("counts") is True)
    check("W18-2c 视频不认定", (ev.get("video") or {}).get("counts") is False)
    check("W18-2d 模拟不认定", (ev.get("simulation") or {}).get("counts") is False)

    # ---------- W18-3 视频不算能力 ----------
    print("\n=== W18-3 只有视频不认定能力 ===")
    r, _ = post("/api/acceptance/run", {"task_id": "normal", "evidence_type": "video",
                                        "passed": True, "detail": "仅录屏"})
    run = r.get("run") or {}
    check("W18-3a 视频 passed 仍不认定", run.get("counts_as_capability") is False,
          str(run.get("counts_as_capability")))
    check("W18-3b 提示不认定", "不认定" in r.get("answer", ""), r.get("answer", "")[:40])

    # ---------- W18-4 模拟不算能力 ----------
    print("\n=== W18-4 模拟输出不认定能力 ===")
    r, _ = post("/api/acceptance/run", {"task_id": "failure", "evidence_type": "simulation",
                                        "passed": True})
    check("W18-4a 模拟不认定", (r.get("run") or {}).get("counts_as_capability") is False)

    # ---------- W18-5 真实证据认定 ----------
    print("\n=== W18-5 真实设备证据认定 ===")
    r, _ = post("/api/acceptance/run", {"task_id": "recovery", "evidence_type": "real_hardware",
                                        "passed": True, "detail": "真机取消/迟到恢复"})
    check("W18-5a 真实设备认定", (r.get("run") or {}).get("counts_as_capability") is True,
          r.get("answer", "")[:40])

    # ---------- W18-6 未完成能力列出 ----------
    print("\n=== W18-6 未完成能力明确列出 ===")
    g = get("/api/acceptance/gaps")
    uncompleted = g.get("uncompleted") or []
    check("W18-6a 有未完成清单", len(uncompleted) >= 1, f"{len(uncompleted)} 条")
    # 正常任务此前用 video,应记未完成
    rep = get("/api/acceptance/report")
    st = {x["task_id"]: x for x in (rep.get("task_status") or [])}
    check("W18-6b 正常任务未认定", st.get("normal", {}).get("counts_as_capability") is False,
          str(st.get("normal", {}).get("evidence")))

    # ---------- W18-7 结果与报告一致 ----------
    print("\n=== W18-7 结果与报告一致 ===")
    check("W18-7a 报告含一致性字段", "result_matches_report" in (st.get("recovery") or {}))
    check("W18-7b all_passed 反映真实情况", rep.get("all_passed") is False,
          f"all_passed={rep.get('all_passed')}")

    # ---------- W18-8 外部故障补验 ----------
    print("\n=== W18-8 外部故障登记补验 ===")
    r, _ = post("/api/acceptance/run", {"task_id": "failure", "evidence_type": "real_hardware",
                                        "passed": False, "external_fault": True,
                                        "detail": "现场 WiFi 故障"})
    g2 = get("/api/acceptance/gaps")
    faults = g2.get("external_faults") or []
    check("W18-8a 外部故障登记", len(faults) >= 1, f"{len(faults)} 条")
    check("W18-8b 说明同版本复现补验", all("补验" in f.get("note", "") for f in faults))

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 64)
    print(f"  结果:{passed}/{total} 项通过")
    print("=" * 64)
    return 0 if passed == total else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
