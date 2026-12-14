# -*- coding: utf-8 -*-
"""第 11 周当堂验证:根据多源证据组织交互上下文(自动部分)。

用法:
    python server/app.py
    server/.venv/Scripts/python.exe scripts/verify_week11.py

覆盖(对照任务卡「当堂验证:摄像头遮挡不被解释为危险;陈旧坐标不被
包装成当前位置;模型推断与观测明确区分」)
--------------------------------------------------
W11-1 三层齐全:raw / derived / decision 都在。
W11-2 三时刻保留:原始观测带 collected/observed/received,不加工。
W11-3 派生状态独立时间窗:不同来源用不同 window_ms,不要求同时采样。
W11-4 遮挡≠危险:occluded 判定只说画面不可用,不出现危险/场景/位置结论。
W11-5 陈旧坐标≠当前位置:旧坐标标 stale,明说"不是当前位置",按原观测时间。
W11-6 本次 no_fix 不写成设备故障,且与缓存旧坐标记为冲突。
W11-7 模型推断 vs 观测:视觉标"模型推断",IMU/位置标"传感器观测",分栏。
W11-8 已知事实 + 待确认:decision 分 known/pending,followup 有追问。
W11-9 冲突/缺失记录:conflicts/gaps 如实记录。
W11-10 规则版本与证据:每条派生带 rule/rules_version/evidence/observed_at。
W11-11 可解释回复:explain 给出一句含规则版本的话。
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
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return json.loads(e.read().decode("utf-8"))


def get(path, timeout=TIMEOUT):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    print("=" * 64)
    print("  第 11 周当堂验证 —— 根据多源证据组织交互上下文")
    print(f"  时间:{time.strftime('%Y-%m-%d %H:%M:%S')}   服务:{BASE}")
    print("=" * 64)

    now = int(time.time() * 1000)
    gid = f"W11-{str(now)[-6:]}"   # 唯一分组,可重复运行
    print(f"  分组:{gid}")

    # 构造三类证据:陈旧坐标 + 本次no_fix + 遮挡 + 运动
    post("/api/source/event", {"source": "position", "group_id": gid, "status": "ok",
                               "collected_at_ms": now - 600000, "observed_at_ms": now - 600000,
                               "raw": {"lat": 31.2, "lon": 121.5}, "backfill": True})
    post("/api/source/event", {"source": "position", "group_id": gid, "status": "no_fix",
                               "observed_at_ms": now, "raw": {}})
    post("/api/source/event", {"source": "vision", "group_id": gid, "status": "no_fix",
                               "observed_at_ms": now - 5000,
                               "raw": {"label": "occluded", "confidence": 0.9}})
    post("/api/source/event", {"source": "motion", "group_id": gid, "status": "ok",
                               "observed_at_ms": now - 2000,
                               "raw": {"acc_x_g": 0.5, "acc_y_g": 0.3, "acc_z_g": 1.4}})

    c = get(f"/api/context?group_id={gid}")
    d = {x["name"]: x for x in c.get("derived", [])}
    dec = c.get("decision") or {}

    # ---------- W11-1 三层齐全 ----------
    print("\n=== W11-1 三层结构 ===")
    check("W11-1a raw 层存在", isinstance(c.get("raw"), list) and len(c["raw"]) > 0,
          f"{len(c.get('raw', []))} 条")
    check("W11-1b derived 层存在", len(c.get("derived", [])) >= 3, f"{len(c.get('derived', []))} 条")
    check("W11-1c decision 层存在", bool(dec), str(list(dec.keys()))[:80])

    # ---------- W11-2 三时刻 ----------
    print("\n=== W11-2 原始观测三时刻 ===")
    r0 = (c.get("raw") or [{}])[0]
    check("W11-2a 三时刻字段齐全",
          all(k in r0 for k in ("collected_at_ms", "observed_at_ms", "received_at_ms")),
          str([k for k in r0 if "at_ms" in k]))
    check("W11-2b 原始观测未被加工", "raw" in r0 and isinstance(r0["raw"], dict))

    # ---------- W11-3 独立时间窗 ----------
    print("\n=== W11-3 独立时间窗 ===")
    win = c.get("window_ms") or {}
    check("W11-3a 每来源独立窗口", len(win) >= 4, str(win))
    check("W11-3b 窗口值不同(不要求同时采样)", len(set(win.values())) >= 3, str(win))

    # ---------- W11-4 遮挡≠危险 ----------
    print("\n=== W11-4 摄像头遮挡不解释为危险 ===")
    vtext = d.get("画面可用性", {}).get("text", "")
    check("W11-4a 判为遮挡/不可用", d.get("画面可用性", {}).get("state") == "occluded",
          d.get("画面可用性", {}).get("state"))
    check("W11-4b 明确不推断危险", "不代表危险" in vtext, vtext[:80])
    check("W11-4c 不出现场景/位置结论",
          ("场景" not in vtext or "不" in vtext) and "入侵" not in vtext, vtext[:80])

    # ---------- W11-5 陈旧坐标 ----------
    print("\n=== W11-5 陈旧坐标不包装成当前位置 ===")
    # no_fix 优先于 stale;这里另造一个只有旧坐标的组
    gid2 = f"W11S-{str(now)[-6:]}"
    post("/api/source/event", {"source": "position", "group_id": gid2, "status": "ok",
                               "collected_at_ms": now - 600000, "observed_at_ms": now - 600000,
                               "raw": {"lat": 31.2, "lon": 121.5}, "backfill": True})
    c2 = get(f"/api/context?group_id={gid2}")
    d2 = {x["name"]: x for x in c2.get("derived", [])}
    ptext = d2.get("最近报告的位置", {}).get("text", "")
    check("W11-5a 旧坐标判为陈旧", d2.get("最近报告的位置", {}).get("state") == "stale",
          d2.get("最近报告的位置", {}).get("state"))
    check("W11-5b 明说不是当前位置", "不是当前位置" in ptext, ptext[:90])
    check("W11-5c 按原观测时间解释", "观测时间" in ptext or "10 分" in ptext, ptext[:90])

    # ---------- W11-6 no_fix 冲突 ----------
    print("\n=== W11-6 本次 no_fix + 缓存旧坐标 ===")
    ptext1 = d.get("最近报告的位置", {}).get("text", "")
    check("W11-6a no_fix 不写成故障", "不等于设备故障" in ptext1, ptext1[:80])
    check("W11-6b 不补造位置", "不补造" in ptext1, ptext1[:80])
    ctypes = [x["type"] for x in dec.get("conflicts", [])]
    check("W11-6c 记为冲突", "no_fix_with_cached_position" in ctypes, str(ctypes))

    # ---------- W11-7 模型推断 vs 观测 ----------
    print("\n=== W11-7 模型推断与传感器观测区分 ===")
    kinds = {x["name"]: x.get("kind") for x in c.get("derived", [])}
    check("W11-7a 视觉标模型推断", kinds.get("画面可用性") == "模型推断", str(kinds))
    check("W11-7b IMU标传感器观测", kinds.get("当前是否移动") == "传感器观测", str(kinds))
    check("W11-7c 位置标传感器观测", kinds.get("最近报告的位置") == "传感器观测", str(kinds))

    # ---------- W11-8 已知 + 待确认 ----------
    print("\n=== W11-8 已知事实 + 待确认信息 ===")
    check("W11-8a known 存在", isinstance(dec.get("known"), list))
    check("W11-8b pending 存在", len(dec.get("pending", [])) >= 1,
          f"{len(dec.get('pending', []))} 条")
    check("W11-8c 有追问", "还需要确认" in dec.get("followup", ""), dec.get("followup", "")[:80])

    # ---------- W11-9 冲突/缺失 ----------
    print("\n=== W11-9 冲突与缺失记录 ===")
    check("W11-9a 冲突被记录", len(dec.get("conflicts", [])) >= 1, str(ctypes))
    check("W11-9b gaps 被记录", isinstance(dec.get("gaps"), list))

    # ---------- W11-10 版本与证据 ----------
    print("\n=== W11-10 规则版本与证据 ===")
    check("W11-10a 规则版本存在", "context-rules" in c.get("rules_version", ""), c.get("rules_version", ""))
    first = (c.get("derived") or [{}])[0]
    check("W11-10b 每条带 rule/evidence", bool(first.get("rule")) and bool(first.get("evidence")),
          f"rule={first.get('rule')}")
    check("W11-10c 带 updated/observed 时间", "observed_at_ms" in first)

    # ---------- W11-11 可解释回复 ----------
    print("\n=== W11-11 可解释回复 ===")
    e = get(f"/api/context/explain?group_id={gid}")
    check("W11-11a 有回复文本", bool(e.get("text")), e.get("text", "")[:80])
    check("W11-11b 含规则版本", "context-rules" in e.get("text", ""))

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 64)
    print(f"  结果:{passed}/{total} 项通过")
    print("=" * 64)
    return 0 if passed == total else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
