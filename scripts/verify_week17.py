# -*- coding: utf-8 -*-
"""第 17 周当堂验证:完成改进与个人项目迁移(自动部分)。

用法:
    server/.venv/Scripts/python.exe scripts/verify_week17.py

覆盖(对照任务卡「当堂验证:个人能解释输入、状态、输出和一个失败处理,
并独立完成一处小修改」)
--------------------------------------------------
W17-1 可复用模块:每个模块有输入/状态/输出/失败处理。
W17-2 迁移方案:登记一个可运行模块(只要求一个)。
W17-3 硬件暂缺标注:hardware_available=False 时标待实物验证。
W17-4 前后对照:记录修改前/后 + 回归。
W17-5 发布索引:加入发布索引后可查。
W17-6 待补验清单:硬件暂缺项进 pending_verify。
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
    print("  第 17 周当堂验证 —— 完成改进与个人项目迁移")
    print("=" * 64)

    # ---------- W17-1 可复用模块 ----------
    print("\n=== W17-1 可复用模块(输入/状态/输出/失败处理)===")
    m = get("/api/migration/modules")
    mods = m.get("modules") or {}
    check("W17-1a 模块清单非空", len(mods) >= 4, str(list(mods)))
    fields = ("input", "state", "output", "failure")
    check("W17-1b 每模块四要素齐全",
          all(all(k in v for k in fields) for v in mods.values()))

    # ---------- W17-2 迁移方案 ----------
    print("\n=== W17-2 登记一个可运行模块迁移 ===")
    r, _ = post("/api/migration/plan", {
        "module_id": "inquiry", "target_project": "个人项目(验证)",
        "change_desc": "把视觉判定替换为个人场景标签",
        "external_deps": "无", "hardware_available": True,
    })
    plan = r.get("plan") or {}
    plan_id = plan.get("plan_id", "")
    check("W17-2a 方案登记成功", r.get("ok") is True, r.get("answer", "")[:40])
    check("W17-2b 只要求一个模块", "只迁移一个可运行模块" in plan.get("scope_note", ""),
          plan.get("scope_note", "")[:40])

    # ---------- W17-3 硬件暂缺标注 ----------
    print("\n=== W17-3 硬件暂缺 → 待实物验证 ===")
    r2, _ = post("/api/migration/plan", {
        "module_id": "context", "target_project": "个人项目(无硬件)",
        "change_desc": "替换数据源", "hardware_available": False,
        "pending_verify": "端侧真实数据接入",
    })
    plan2 = r2.get("plan") or {}
    check("W17-3a 标注待实物验证", "待实物验证" in plan2.get("pending_verify", ""),
          plan2.get("pending_verify", "")[:50])
    check("W17-3b hardware_available=False", plan2.get("hardware_available") is False)

    # ---------- W17-4 前后对照 ----------
    print("\n=== W17-4 修改前后对照 + 回归 ===")
    r3, _ = post("/api/migration/compare", {
        "plan_id": plan_id, "before": "固定视觉标签",
        "after": "个人场景标签映射", "evidence": "代码 diff",
        "regression": "verify_week9 通过",
    })
    check("W17-4a 对照记录成功", r3.get("ok") is True)
    cmp = r3.get("compare") or {}
    check("W17-4b 含 before/after", bool(cmp.get("before")) and bool(cmp.get("after")))
    check("W17-4c 含回归", bool(cmp.get("regression")))

    # ---------- W17-5 发布索引 ----------
    print("\n=== W17-5 发布索引 ===")
    r4, _ = post("/api/migration/publish", {"plan_id": plan_id, "index_note": "候选发布"})
    check("W17-5a 加入发布索引", r4.get("ok") is True)
    idx = get("/api/migration/index")
    items = idx.get("items") or []
    target = next((x for x in items if x.get("plan_id") == plan_id), {})
    check("W17-5b 索引可查到已发布", target.get("published") is True, str(target.get("published")))
    check("W17-5c 对照挂在方案下", len(target.get("compares") or []) >= 1)

    # ---------- W17-6 待补验清单 ----------
    print("\n=== W17-6 待补验清单 ===")
    pend = idx.get("pending_verify") or []
    check("W17-6a 待补验非空", len(pend) >= 1, str(pend)[:80])

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 64)
    print(f"  结果:{passed}/{total} 项通过")
    print("=" * 64)
    return 0 if passed == total else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
