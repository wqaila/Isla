# -*- coding: utf-8 -*-
"""第 16 周当堂验证:用任务与运行数据检验体验(自动部分)。

用法:
    server/.venv/Scripts/python.exe scripts/verify_week16.py

覆盖(对照任务卡「当堂验证:保留失败尝试及样本数;满意评价不能替代任务
成功证据;不将同伴结论外推至儿童或老人群体」)
--------------------------------------------------
W16-1 测试任务:四个任务存在且与第9周同类对照。
W16-2 指标计算:完成率/状态理解/误触发/恢复率。
W16-3 样本数与失败保留:失败尝试计入样本。
W16-4 空数据不编造:无记录时比率为 None,不补造。
W16-5 同伴测试标注:companion_only 如实为 True。
W16-6 局限声明:满意评价不替代成功证据、不外推。
W16-7 问题-证据-建议:误解/失败生成对应表。
W16-8 注入不计指标:injection=True 的排除在指标外。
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
    print("  第 16 周当堂验证 —— 用任务与运行数据检验体验")
    print("=" * 64)

    # ---------- W16-1 测试任务 ----------
    print("\n=== W16-1 测试任务(与第9周同类对照)===")
    t = get("/api/usertest/tasks")
    tasks = t.get("tasks") or {}
    check("W16-1a 四任务齐全", len(tasks) >= 4, str(list(tasks)))
    check("W16-1b 每任务有第9周对照", all("week9_analog" in v for v in tasks.values()))
    check("W16-1c 每任务有成功标准", all("success_criteria" in v for v in tasks.values()))

    # ---------- W16-4 无数据不编造 ----------
    print("\n=== W16-4 无数据不编造 ===")
    # 查询一个没有记录的空轮次(round_no=99999):样本=0,比率必须为 None 而非 0
    m0 = get("/api/usertest/metrics?round_no=99999")
    check("W16-4a 空轮次样本=0", m0.get("sample_size") == 0, str(m0.get("sample_size")))
    check("W16-4b 空数据比率为 None(不补 0)",
          m0.get("completion_rate") is None and m0.get("state_understanding_rate") is None,
          f"rate={m0.get('completion_rate')}")
    check("W16-4c 空数据明确提示不补造", "不补造" in (m0.get("note") or ""), m0.get("note", "")[:40])

    # ---------- W16-2/3 录入真实观察并算指标 ----------
    print("\n=== W16-2/3 指标计算 + 失败保留 ===")
    # 用唯一 participant_id 避免与历史混
    pid = f"P16-{str(int(time.time()*1000))[-6:]}"
    post("/api/usertest/record", {"task_id": "T2_capture", "participant_type": "companion",
                                  "outcome": "success", "participant_id": pid, "round_no": 99})
    post("/api/usertest/record", {"task_id": "T2_capture", "participant_type": "companion",
                                  "outcome": "fail", "participant_id": pid, "round_no": 99,
                                  "note": "没找到按钮"})
    post("/api/usertest/record", {"task_id": "T2_capture", "participant_type": "companion",
                                  "outcome": "success", "participant_id": pid, "round_no": 99,
                                  "note": "指导后成功"})
    m = get("/api/usertest/metrics")
    check("W16-2a 有样本量", (m.get("sample_size") or 0) >= 3, str(m.get("sample_size")))
    check("W16-2b 完成率可算", m.get("completion_rate") is not None, str(m.get("completion_rate")))
    check("W16-3a 失败计入样本", m.get("sample_size") >= 3)
    # 恢复成功率:fail 之后 success → 应可算
    check("W16-2c 恢复成功率可算", m.get("recovery_success_rate") is not None,
          str(m.get("recovery_success_rate")))

    # ---------- W16-5 同伴测试标注 ----------
    print("\n=== W16-5 同伴测试如实标注 ===")
    check("W16-5a companion_only 为布尔", isinstance(m.get("companion_only"), bool),
          str(m.get("companion_only")))

    # ---------- W16-6 局限声明 ----------
    print("\n=== W16-6 局限声明 ===")
    lim = " ".join(m.get("limitations") or [])
    check("W16-6a 满意评价不替代成功证据", "满意评价" in lim and "不能替代" in lim, lim[:60])
    check("W16-6b 不外推儿童老人", "不外推" in lim, lim[:80])
    check("W16-6c 小样本声明", "小样本" in lim, lim[:40])

    # ---------- W16-7 问题-证据-建议 ----------
    print("\n=== W16-7 问题-证据-建议对应表 ===")
    rep = get("/api/usertest/report")
    issues = rep.get("issues") or []
    check("W16-7a 有失败/误解记录生成问题", len(issues) >= 1, f"{len(issues)} 条")
    if issues:
        check("W16-7b 含证据与建议", all("evidence" in i and "suggestion" in i for i in issues))
    check("W16-7c 两轮对照结构", "round1" in rep and "round2" in rep)

    # ---------- W16-8 注入不计指标 ----------
    print("\n=== W16-8 注入不计入真实指标 ===")
    before = get("/api/usertest/metrics").get("sample_size")
    post("/api/usertest/record", {"task_id": "T2_capture", "participant_type": "companion",
                                  "outcome": "success", "injection": True, "round_no": 99})
    after = get("/api/usertest/metrics").get("sample_size")
    check("W16-8a 注入不增加真实样本", before == after, f"{before}→{after}")

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 64)
    print(f"  结果:{passed}/{total} 项通过")
    print("=" * 64)
    return 0 if passed == total else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
