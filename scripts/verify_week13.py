# -*- coding: utf-8 -*-
"""第 13 周当堂验证:连接目标端推理与联网服务(自动部分)。

用法:
    python server/app.py
    server/.venv/Scripts/python.exe scripts/verify_week13.py

覆盖(对照任务卡「当堂验证:关闭外网后,指定本地推理与反馈仍运行;
仅电脑推理时标为近端边缘验证,目标设备验收待补」)
--------------------------------------------------
W13-1 三层运行位置:设备/近端边缘/服务器都在清单里。
W13-2 能力表:每项标运行层、是否依赖网络、断网可用性。
W13-3 断网可用:视觉基线/规则解析/询问偏好在本地可用。
W13-4 联网依赖:LLM/VLM 依赖网络且断网不可用。
W13-5 联网兜底:断网时联网能力给本地基础反馈,不重建独立平台。
W13-6 推理位置诚实:视觉基线标近端边缘、target_device_verified=False。
W13-7 注入不冒充:未验证的 real_target_device 被拒;injected 不计真实验收。
W13-8 运行位置清单接口完整性。
"""

import json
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
    print("  第 13 周当堂验证 —— 连接目标端推理与联网服务")
    print("=" * 64)

    m = get("/api/runtime/map")

    # ---------- W13-1 三层 ----------
    print("\n=== W13-1 三层运行位置清单 ===")
    tiers = m.get("tiers") or {}
    check("W13-1a 三层齐全", set(tiers) >= {"device", "edge", "server"}, str(list(tiers)))
    check("W13-1b 设备层是 ESP32", "ESP32" in (tiers.get("device") or {}).get("where", ""))
    check("W13-1c 近端边缘是本机", "本机" in (tiers.get("edge") or {}).get("where", ""))
    check("W13-1d 设备层不做推理", "不做模型推理" in (tiers.get("device") or {}).get("note", ""))

    # ---------- W13-2 能力表 ----------
    print("\n=== W13-2 能力表字段 ===")
    caps = m.get("capabilities") or []
    check("W13-2a 能力表非空", len(caps) >= 8, f"{len(caps)} 项")
    check("W13-2b 每项有运行层/网络/断网字段",
          all(all(k in c for k in ("tier", "needs_network", "offline_available", "status")) for c in caps))
    check("W13-2c 离线清单+联网清单", bool(m.get("offline_available")) and bool(m.get("network_dependent")))

    # ---------- W13-3 断网可用 ----------
    print("\n=== W13-3 关闭外网后本地推理与反馈仍运行 ===")
    for cap in ("vision_baseline", "nlq_rules", "inquiry_prefs"):
        r = get(f"/api/runtime/route?capability={cap}&online=false")
        check(f"W13-3 {cap} 本地可用", r.get("route") == "local" and r.get("ok") is True,
              r.get("route", ""))

    # ---------- W13-4 联网依赖 ----------
    print("\n=== W13-4 联网能力断网不可用 ===")
    for cap in ("llm_enhance", "vlm_scene"):
        r = get(f"/api/runtime/route?capability={cap}&online=false")
        check(f"W13-4 {cap} 断网不可用", r.get("route") == "unavailable_local_fallback",
              r.get("route", ""))
    check("W13-4c 联网能力断网标记不可用",
          all(c["offline_available"] is False for c in caps if c["needs_network"]))

    # ---------- W13-5 联网兜底 ----------
    print("\n=== W13-5 能力不可用时本地基础反馈 ===")
    r = get("/api/runtime/route?capability=llm_enhance&online=false")
    check("W13-5a 给出本地兜底", "本地基础反馈" in r.get("answer", ""), r.get("answer", "")[:70])
    check("W13-5b 不重建独立平台", "不重建独立平台" in r.get("answer", ""))
    check("W13-5c 兜底指向已有模块", r.get("local_fallback") == "nlq_rules + offline_cache")

    # ---------- W13-6 推理位置诚实 ----------
    print("\n=== W13-6 近端边缘验证,目标设备待补 ===")
    vision_cap = next((c for c in caps if c["id"] == "vision_baseline"), {})
    check("W13-6a 视觉基线在边缘层", vision_cap.get("tier") == "edge")
    check("W13-6b 目标设备未验证", vision_cap.get("target_device_verified") is False)
    td = next((c for c in caps if c["id"] == "target_device_infer"), {})
    check("W13-6c 目标端推理待验证", td.get("status") == "pending_verification")
    check("W13-6d 声明不以模拟替代",
          ("不以模拟输出替代" in td.get("detail", "") or "不拿模拟输出替代" in td.get("detail", "")))
    check("W13-6e 诚实注释含待补", "目标设备推理" in m.get("honest_note", ""))

    # ---------- W13-7 注入不冒充 ----------
    print("\n=== W13-7 注入不冒充目标端真实推理 ===")
    bad, code = post("/api/runtime/inference-record",
                     {"evidence_kind": "real_target_device", "target_device_verified": False})
    check("W13-7a 未验证的真实推理被拒", code == 400 and bad.get("ok") is False, str(code))
    inj, code2 = post("/api/runtime/inference-record",
                      {"evidence_kind": "injected", "detail": "UI 路由测试"})
    check("W13-7b 注入记录可登记", code2 == 200 and inj.get("ok") is True)
    check("W13-7c 注入不计真实验收", inj["record"]["counts_as_real_device_inference"] is False)
    recs = get("/api/runtime/inference-record")
    check("W13-7d 真实目标端计数为 0", recs.get("real_target_device_count") == 0,
          str(recs.get("real_target_device_count")))
    check("W13-7e 明确验收待补", "待补" in recs.get("note", ""), recs.get("note", ""))

    # ---------- W13-8 接口完整性 ----------
    print("\n=== W13-8 运行位置清单接口 ===")
    check("W13-8a map 有服务时间", bool(m.get("server_time_ms")))
    check("W13-8b 每层有 where/role", all("where" in v and "role" in v for v in tiers.values()))
    # 未知能力:HTTP 400,urllib 会抛 HTTPError,这里捕获确认被拒
    try:
        get("/api/runtime/route?capability=bogus&online=true")
        unknown_rejected = False
    except urllib.error.HTTPError:
        unknown_rejected = True
    check("W13-8c 未知能力被拒(400)", unknown_rejected)
    check("W13-8d 能力含 LLM 不预设设备可跑",
          "不预设能在微控制器运行" in next(c for c in caps if c["id"] == "vlm_scene")["detail"])

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 64)
    print(f"  结果:{passed}/{total} 项通过")
    print("=" * 64)
    return 0 if passed == total else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
