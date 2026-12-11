# -*- coding: utf-8 -*-
"""第 10 周当堂验证:区分传感器观测与当前状态(自动部分)。

用法:
    python server/app.py
    server/.venv/Scripts/python.exe scripts/verify_week10.py

覆盖(对照任务卡「当堂验证:补传数据按原观测时间解释;GNSS无有效解
不直接写成设备故障;无证据时不补造位置」)
--------------------------------------------------
W10-1 三时刻分离:collected_at_ms / observed_at_ms / received_at_ms 独立保留。
W10-2 四种状态:not_attempted / failed / ok / stale 都能出现。
W10-3 缺失源明确标注:position 无 GNSS 硬件,状态 not_attempted,不补造坐标。
W10-4 补传按原观测时间:10 分钟前的补传位置判 stale,age≈600s,不是当前状态。
W10-5 原始观测保留:no_fix 后历史里仍有旧观测,不被覆盖。
W10-6 GNSS no_fix 不写成设备故障:status=failed 但 prompt 明确"不等于设备故障"。
W10-7 来源独立:network=ok 时 position 可以是 failed/stale,互不覆盖。
W10-8 不要求同时刻:观测时间与接收时间不同也正常,各自独立显示。
W10-9 无效输入被拒:未知来源 / 非法状态返回 400。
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
        try:
            return json.loads(e.read().decode("utf-8")), e.code
        except Exception:
            return {}, e.code


def get(path, timeout=TIMEOUT):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def src(gid, name):
    snap = get(f"/api/sources?group_id={gid}")
    return next((s for s in snap.get("sources", []) if s["source"] == name), {})


def main():
    print("=" * 64)
    print("  第 10 周当堂验证 —— 区分传感器观测与当前状态")
    print(f"  时间:{time.strftime('%Y-%m-%d %H:%M:%S')}   服务:{BASE}")
    print("=" * 64)

    now = int(time.time() * 1000)
    run_id = str(now)[-6:]   # 每次运行唯一,避免重跑时历史事件干扰计数
    G = f"W10-verify-{run_id}"

    # ---------- W10-1 三时刻分离 ----------
    print("\n=== W10-1 采集/观测/接收三时刻分离 ===")
    try:
        obs = now - 5000
        r, _ = post("/api/source/event", {
            "source": "motion", "group_id": G, "status": "ok",
            "collected_at_ms": obs - 1000, "observed_at_ms": obs,
            "raw": {"acc_x": 1.0, "acc_y": 2.0, "acc_z": 9.8},
        })
        ev = r.get("event") or {}
        check("W10-1a collected 保留", ev.get("collected_at_ms") == obs - 1000)
        check("W10-1b observed 保留", ev.get("observed_at_ms") == obs)
        check("W10-1c received 独立", ev.get("received_at_ms", 0) >= now - 1000,
              f"recv={ev.get('received_at_ms')}")
        check("W10-1d 三者可不同", ev.get("collected_at_ms") != ev.get("received_at_ms"))
    except Exception as e:
        check("W10-1 三时刻", False, f"异常:{e}")

    # ---------- W10-2 四种状态 ----------
    print("\n=== W10-2 四种状态 ===")
    try:
        # ok(刚观测)
        post("/api/source/event", {"source": "network", "group_id": G, "status": "ok",
                                   "observed_at_ms": now, "raw": {"rssi": -45}})
        check("W10-2a ok", src(G, "network")["status"] == "ok")
        # stale(旧观测)
        post("/api/source/event", {"source": "vision", "group_id": G, "status": "ok",
                                   "observed_at_ms": now - 60000, "raw": {"label": "usable"}})
        check("W10-2b stale", src(G, "vision")["status"] == "stale",
              src(G, "vision")["status"])
        # failed
        post("/api/source/event", {"source": "motion", "group_id": G + "F", "status": "failed",
                                   "raw": {}, "note": "采集失败"})
        check("W10-2c failed", src(G + "F", "motion")["status"] == "failed")
        # not_attempted(从未有事件的组)
        check("W10-2d not_attempted", src(G + "EMPTY", "motion")["status"] == "not_attempted")
    except Exception as e:
        check("W10-2 四种状态", False, f"异常:{e}")

    # ---------- W10-3 缺失源 ----------
    print("\n=== W10-3 缺失源明确标注(无 GNSS 硬件)===")
    try:
        p = src(G + "EMPTY", "position")
        check("W10-3a 未尝试", p.get("status") == "not_attempted", p.get("status"))
        check("W10-3b 标注无硬件", p.get("available") is False, f"available={p.get('available')}")
        check("W10-3c 不补造坐标", "不补造" in p.get("prompt", ""), p.get("prompt", "")[:40])
        check("W10-3d raw 为空", p.get("raw") is None, f"raw={p.get('raw')}")
    except Exception as e:
        check("W10-3 缺失源", False, f"异常:{e}")

    # ---------- W10-4 补传按原观测时间 ----------
    print("\n=== W10-4 补传按原观测时间解释 ===")
    G2 = f"W10-backfill-{run_id}"
    try:
        old = now - 600000
        r, _ = post("/api/source/event", {
            "source": "position", "group_id": G2, "status": "ok",
            "collected_at_ms": old, "observed_at_ms": old,
            "raw": {"lat": 31.2, "lon": 121.5, "source": "脱敏回放"},
            "backfill": True, "note": "补传的旧位置",
        })
        check("W10-4a 标记补传", r.get("event", {}).get("backfill") is True)
        p = src(G2, "position")
        check("W10-4b 判为陈旧", p.get("status") == "stale", p.get("status"))
        check("W10-4c 年龄按观测时间", 590000 < (p.get("age_ms") or 0) < 610000,
              f"age={p.get('age_ms')}ms")
        check("W10-4d 观测时间=补传时刻", p.get("observed_at_ms") == old)
    except Exception as e:
        check("W10-4 补传", False, f"异常:{e}")

    # ---------- W10-5 原始观测保留 ----------
    print("\n=== W10-5 原始观测保留(no_fix 后旧观测仍在)===")
    try:
        r, _ = post("/api/source/event", {
            "source": "position", "group_id": G2, "status": "no_fix",
            "raw": {}, "note": "GNSS 无有效解",
        })
        check("W10-5a 本次 no_fix", r.get("ok") is True)
        h = get(f"/api/source/history?source=position&group_id={G2}&limit=10")
        evts = h.get("events") or []
        check("W10-5b 历史保留两条", len(evts) == 2, f"{len(evts)} 条")
        check("W10-5c 旧观测未被覆盖",
              any(e.get("status") == "ok" and e.get("raw", {}).get("lat") for e in evts))
    except Exception as e:
        check("W10-5 原始观测", False, f"异常:{e}")

    # ---------- W10-6 no_fix ≠ 设备故障 ----------
    print("\n=== W10-6 GNSS no_fix 不写成设备故障 ===")
    try:
        p = src(G2, "position")
        check("W10-6a status=failed", p.get("status") == "failed", p.get("status"))
        check("W10-6b 状态文案含无有效解", "无有效解" in p.get("status_cn", ""), p.get("status_cn"))
        check("W10-6c 提示不等于设备故障", "不等于设备故障" in p.get("prompt", ""),
              p.get("prompt", "")[:60])
        check("W10-6d 提示不补造位置", "不补造" in p.get("prompt", ""))
    except Exception as e:
        check("W10-6 no_fix", False, f"异常:{e}")

    # ---------- W10-7 来源独立 ----------
    print("\n=== W10-7 网络在线但位置未更新(来源独立)===")
    try:
        G3 = "W10-mixed"
        post("/api/source/event", {"source": "network", "group_id": G3, "status": "ok",
                                   "observed_at_ms": now, "raw": {"rssi": -40}})
        post("/api/source/event", {"source": "position", "group_id": G3, "status": "ok",
                                   "observed_at_ms": now - 300000, "raw": {"lat": 30.0}})
        snap = get(f"/api/sources?group_id={G3}")
        d = {s["source"]: s["status"] for s in snap.get("sources", [])}
        check("W10-7a network=ok", d.get("network") == "ok", str(d))
        check("W10-7b position=stale", d.get("position") == "stale", str(d))
        check("W10-7c 互不覆盖", d.get("network") != d.get("position"))
    except Exception as e:
        check("W10-7 来源独立", False, f"异常:{e}")

    # ---------- W10-8 不要求同一时刻 ----------
    print("\n=== W10-8 不要求同一时刻采样 ===")
    try:
        G4 = "W10-times"
        post("/api/source/event", {"source": "motion", "group_id": G4, "status": "ok",
                                   "collected_at_ms": now - 8000, "observed_at_ms": now - 7000,
                                   "raw": {"acc_x": 0.1}})
        m = src(G4, "motion")
        check("W10-8a 三时刻都保留",
              m.get("collected_at_ms") and m.get("observed_at_ms") and m.get("received_at_ms"))
        # 观测时间(7s前)≠ 接收时间(现在),且采集≠观测 —— 系统正常接受,
        # 状态按观测时间算出(7s<10s阈值 → ok),不因为时刻不同就报错或乱判。
        check("W10-8b 观测≠接收仍正常",
              m.get("observed_at_ms") != m.get("received_at_ms")
              and m.get("collected_at_ms") != m.get("observed_at_ms")
              and m.get("status") in ("ok", "stale"),
              f"status={m.get('status')}, obs={m.get('observed_at_ms')}, recv={m.get('received_at_ms')}")
    except Exception as e:
        check("W10-8 不要求同时刻", False, f"异常:{e}")

    # ---------- W10-9 无效输入 ----------
    print("\n=== W10-9 无效输入被拒 ===")
    try:
        r1, c1 = post("/api/source/event", {"source": "unknown_source", "status": "ok"})
        check("W10-9a 未知来源 400", c1 == 400 and r1.get("ok") is False, f"code={c1}")
        r2, c2 = post("/api/source/event", {"source": "motion", "status": "bogus"})
        check("W10-9b 非法状态 400", c2 == 400 and r2.get("ok") is False, f"code={c2}")
    except Exception as e:
        check("W10-9 无效输入", False, f"异常:{e}")

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 64)
    print(f"  结果:{passed}/{total} 项通过")
    print("=" * 64)
    return 0 if passed == total else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
