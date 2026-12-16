# -*- coding: utf-8 -*-
"""第 15 周当堂验证:处理重复、迟到与过期任务(自动部分)。

用法:
    python server/app.py
    server/.venv/Scripts/python.exe scripts/verify_week15.py

覆盖(对照任务卡「当堂验证:同一事件重复到达不重复提醒;取消/过期任务不复活;
任一故障能定位到具体环节」)
--------------------------------------------------
W15-1 去重:同一 event_key 重复到达不重复提醒/执行。
W15-2 取消不复活:取消后迟到 completed 回执只记 late_ack,不复活。
W15-3 过期不执行:过期控制命令不继续执行。
W15-4 迟到回执忽略:迟到 ack 不改变终态。
W15-5 五个异常序列:duplicate/late_ack/expired_command/out_of_order/service_unavailable。
W15-6 故障定位:失败时能给出具体环节。
W15-7 报告:通过/失败计数 + 剩余问题清单。
W15-8 注入标识:序列标 injected,不冒充真实故障。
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
    print("  第 15 周当堂验证 —— 重复/迟到/过期任务")
    print("=" * 64)
    suffix = str(int(time.time() * 1000))[-6:]

    # ---------- W15-1 去重 ----------
    print("\n=== W15-1 同一事件重复到达不重复 ===")
    key = f"evt-dup-{suffix}"
    r1, _ = post("/api/chaos/dedup-check", {"event_key": key, "kind": "observation"})
    r2, _ = post("/api/chaos/dedup-check", {"event_key": key, "kind": "observation"})
    r3, _ = post("/api/chaos/dedup-check", {"event_key": key, "kind": "observation"})
    check("W15-1a 首次登记", r1.get("first") is True)
    check("W15-1b 重复去重", r2.get("dedup") is True and r2.get("first") is False)
    check("W15-1c 重复计数累加", (r3.get("record") or {}).get("repeat_count") == 2,
          str((r3.get("record") or {}).get("repeat_count")))

    # ---------- W15-2 取消不复活 ----------
    print("\n=== W15-2 取消/过期任务不复活 ===")
    r, _ = post("/api/chaos/task-final", {"request_id": f"c-{suffix}", "status": "completed",
                                          "late_ack": True, "cancelled": True})
    check("W15-2a 取消不复活", r.get("allowed") is False, r.get("reason", ""))
    check("W15-2b 原因=cancelled", r.get("reason") == "cancelled_no_resurrect")

    # ---------- W15-3 过期不执行 ----------
    print("\n=== W15-3 过期控制命令不执行 ===")
    r, _ = post("/api/chaos/task-final", {"request_id": f"e-{suffix}", "status": "pending",
                                          "expires_at_ms": int(time.time() * 1000) - 1000})
    check("W15-3a 过期不执行", r.get("allowed") is False and r.get("reason") == "expired_no_execute",
          r.get("reason", ""))

    # ---------- W15-4 迟到回执忽略 ----------
    print("\n=== W15-4 迟到回执不改变终态 ===")
    r, _ = post("/api/chaos/task-final", {"request_id": f"l-{suffix}", "status": "completed",
                                          "late_ack": True})
    check("W15-4a 迟到忽略", r.get("allowed") is False and r.get("reason") == "late_ack_ignored",
          r.get("reason", ""))

    # ---------- W15-5 五个异常序列 ----------
    print("\n=== W15-5 五个异常序列 ===")
    seqs = get("/api/chaos/sequence").get("sequences", {})
    check("W15-5a 五序列齐全", set(seqs) >=
          {"duplicate", "late_ack", "expired_command", "out_of_order", "service_unavailable"},
          str(list(seqs)))
    for sid in ("duplicate", "late_ack", "expired_command", "out_of_order", "service_unavailable"):
        r, _ = post("/api/chaos/inject", {"sequence": sid})
        check(f"W15-5 {sid} 通过", (r.get("run") or {}).get("passed") is True,
              r.get("answer", "")[:50])

    # ---------- W15-6 故障定位 ----------
    print("\n=== W15-6 失败可定位到环节 ===")
    r, _ = post("/api/chaos/task-final", {"request_id": f"x-{suffix}", "status": "pending",
                                          "expires_at_ms": int(time.time() * 1000) - 1})
    check("W15-6a 给出环节", r.get("stage") == "command_validity", r.get("stage", ""))

    # ---------- W15-7 报告 ----------
    print("\n=== W15-7 回归报告 ===")
    rep = get("/api/chaos/report")
    check("W15-7a 有通过计数", isinstance(rep.get("passed"), int), str(rep.get("passed")))
    check("W15-7b 有剩余问题清单", isinstance(rep.get("remaining_issues"), list))
    check("W15-7c 本次全通过", rep.get("failed") == 0, f"failed={rep.get('failed')}")

    # ---------- W15-8 注入标识 ----------
    print("\n=== W15-8 注入标识(不冒充真实故障)===")
    runs = rep.get("runs") or []
    check("W15-8a 序列标 injected", all(r.get("injected") is True for r in runs if r.get("injected") is not None))
    check("W15-8b note 说明非真实故障", "不代表真实" in rep.get("note", ""), rep.get("note", "")[:40])

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 64)
    print(f"  结果:{passed}/{total} 项通过")
    print("=" * 64)
    return 0 if passed == total else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
