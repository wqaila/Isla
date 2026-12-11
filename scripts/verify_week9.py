# -*- coding: utf-8 -*-
"""第 9 周当堂验证:用视觉事件触发一次主动询问(自动部分)。

用法:
    python server/app.py
    server/.venv/Scripts/python.exe scripts/verify_week9.py

覆盖(对照任务卡「当堂验证:误判能够纠正,用户拒绝后不反复打扰;
演示中说明模型、设备及服务实际运行位置」)
--------------------------------------------------
W9-1 事件触发:画面不可用 / 模型失败 / 采集失败三类场景各触发一次询问。
W9-2 确认重拍:确认 → 触发一次新的 snapshot 任务(request_id 独立)。
W9-3 迟到响应隔离:询问结束后才到的确认 → late_response=True,不触发重拍。
W9-4 忽略 + 冷却:忽略 → state=ignored + cooldown_until;冷却期内不再主动询问。
W9-5 误判可纠正:一张 occluded 图被人工纠正为 usable 后,对它的询问自动解除。
W9-6 优先级:已有待回应询问时,新事件不再生成第二个(同一时刻只问一件事)。
W9-7 语言入口:文字说「重拍」「不用了」能回应询问(语音走同一 /api/nlq)。
W9-8 运行位置:/api/inquiry/runtime 说明模型在服务端、摄像头在设备、服务在本机。
W9-9 回放/迟到图不触发:回放图不打扰用户。

需要人工确认(语音真人发声、实体按键协同)见 docs/week9-verification.md。
"""

import io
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


def post_jpeg(path, jpeg, params):
    from urllib.parse import urlencode
    url = BASE + path + "?" + urlencode(params)
    req = urllib.request.Request(url, data=jpeg, headers={"Content-Type": "image/jpeg"}, method="POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


def make_unusable_jpeg():
    from PIL import Image
    im = Image.new("RGB", (320, 240), (18, 18, 18))  # 近乎均匀 → occluded
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def main():
    print("=" * 64)
    print("  第 9 周当堂验证 —— 视觉事件触发主动询问")
    print(f"  时间:{time.strftime('%Y-%m-%d %H:%M:%S')}   服务:{BASE}")
    print("=" * 64)

    run_id = str(int(time.time() * 1000))[-6:]

    # ---------- W9-1 三类触发 ----------
    print("\n=== W9-1 三类事件触发 ===")
    ids = {}
    for scenario in ("unusable_vision", "model_failed", "capture_failed"):
        # 每组用不同的 gid,避免冷却/待回应互相干扰
        gid = f"W9-{run_id}-{scenario}"
        r = post("/api/inquiry", {"group_id": gid, "scenario": scenario})
        it = r.get("inquiry") or {}
        ids[scenario] = it.get("inquiry_id")
        check(f"W9-1 {scenario} 触发", r.get("ok") is True and bool(ids[scenario]),
              f"reason={it.get('trigger_reason')}")
        check(f"W9-1 {scenario} 原因正确", it.get("trigger_reason") == scenario,
              f"reason={it.get('trigger_reason')}")

    # ---------- W9-2 确认重拍 ----------
    print("\n=== W9-2 确认重拍 → 新 snapshot 任务 ===")
    try:
        iid = ids["unusable_vision"]
        r = post(f"/api/inquiry/{iid}/confirm", {"channel": "button"})
        it = r.get("inquiry") or {}
        task = r.get("task") or {}
        check("W9-2a 确认成功", r.get("ok") is True)
        check("W9-2b 询问置 resolved", it.get("state") == "resolved", f"state={it.get('state')}")
        check("W9-2c 触发 snapshot 任务", task.get("action") == "snapshot",
              f"action={task.get('action')} rid={task.get('request_id')}")
        check("W9-2d 记录重拍 request_id", bool(it.get("retake_request_id")),
              str(it.get("retake_request_id")))
    except Exception as e:
        check("W9-2 确认重拍", False, f"异常:{e}")

    # ---------- W9-3 迟到响应隔离 ----------
    print("\n=== W9-3 迟到响应隔离 ===")
    try:
        r = post(f"/api/inquiry/{ids['unusable_vision']}/confirm", {})
        check("W9-3a 标记迟到", r.get("late_response") is True, f"late={r.get('late_response')}")
        check("W9-3b 不触发新任务", r.get("task") is None, f"task={r.get('task')}")
        check("W9-3c 有解释文案", "晚" in r.get("answer", ""), r.get("answer", "")[:60])
    except Exception as e:
        check("W9-3 迟到隔离", False, f"异常:{e}")

    # ---------- W9-4 忽略 + 冷却 ----------
    print("\n=== W9-4 忽略 + 冷却(不反复打扰)===")
    try:
        gid = f"W9-{run_id}-ignore"
        post("/api/inquiry", {"group_id": gid, "scenario": "capture_failed"})
        cur = get(f"/api/inquiry?group_id={gid}")
        iid = (cur.get("inquiry") or {}).get("inquiry_id")
        r = post(f"/api/inquiry/{iid}/ignore", {"channel": "button"})
        it = r.get("inquiry") or {}
        check("W9-4a 置 ignored", it.get("state") == "ignored", f"state={it.get('state')}")
        check("W9-4b 记录冷却截止", it.get("cooldown_until_ms") is not None,
              f"until={it.get('cooldown_until_ms')}")
        again = post("/api/inquiry", {"group_id": gid, "scenario": "unusable_vision"})
        check("W9-4c 冷却期内不再询问", again.get("ok") is False,
              again.get("error", ""))
    except Exception as e:
        check("W9-4 忽略冷却", False, f"异常:{e}")

    # ---------- W9-5 误判可纠正 ----------
    print("\n=== W9-5 误判纠正 → 询问自动解除 ===")
    try:
        gid = f"W9-{run_id}-correct"
        r = post_jpeg("/api/image", make_unusable_jpeg(),
                      {"group_id": gid, "request_id": "req-w9-correct", "ts_ms": int(time.time()*1000)})
        inq = r.get("inquiry") or {}
        iid = inq.get("inquiry_id")
        check("W9-5a 不可用图触发询问", bool(iid), f"iid={iid} label={(r.get('vision') or {}).get('label')}")
        if iid:
            # 人工纠正为 usable
            img_id = r.get("image_id")
            post(f"/api/image/{img_id}/feedback", {"correct_label": "usable", "note": "误判纠正"})
            after = get(f"/api/inquiries?group_id={gid}&limit=5")
            items = after.get("inquiries") or []
            target = next((x for x in items if x.get("inquiry_id") == iid), {})
            check("W9-5b 纠正后询问解除", target.get("state") == "resolved",
                  f"state={target.get('state')}")
    except Exception as e:
        check("W9-5 误判纠正", False, f"异常:{e}")

    # ---------- W9-6 优先级 ----------
    print("\n=== W9-6 同一时刻只问一件事 ===")
    try:
        gid = f"W9-{run_id}-priority"
        r1 = post("/api/inquiry", {"group_id": gid, "scenario": "model_failed"})
        r2 = post("/api/inquiry", {"group_id": gid, "scenario": "capture_failed"})
        check("W9-6a 首个触发成功", r1.get("ok") is True)
        check("W9-6b 第二个被抑制", r2.get("ok") is False, r2.get("error", ""))
    except Exception as e:
        check("W9-6 优先级", False, f"异常:{e}")

    # ---------- W9-7 语言入口 ----------
    print("\n=== W9-7 文字/语音入口回应询问 ===")
    try:
        gid = f"W9-{run_id}-nlq"
        post("/api/inquiry", {"group_id": gid, "scenario": "unusable_vision"})
        r = post("/api/nlq", {"text": "重拍", "group_id": gid, "channel": "text", "wait": False})
        check("W9-7a 重拍意图", r.get("intent") == "retake", f"intent={r.get('intent')}")
        check("W9-7b 回应触发任务", (r.get("data") or {}).get("task") is not None,
              f"answer={r.get('answer','')[:40]}")
        # 另一组:忽略
        gid2 = f"W9-{run_id}-nlq2"
        post("/api/inquiry", {"group_id": gid2, "scenario": "unusable_vision"})
        r2 = post("/api/nlq", {"text": "不用了", "group_id": gid2, "channel": "text", "wait": False})
        check("W9-7c 忽略意图", r2.get("intent") == "dismiss", f"intent={r2.get('intent')}")
        check("W9-7d 忽略无任务", (r2.get("data") or {}).get("task") is None)
    except Exception as e:
        check("W9-7 语言入口", False, f"异常:{e}")

    # ---------- W9-8 运行位置 ----------
    print("\n=== W9-8 运行位置说明 ===")
    try:
        r = get("/api/inquiry/runtime")
        rt = r.get("runtime") or {}
        check("W9-8a 模型在服务端", "服务端" in (rt.get("model") or {}).get("where", ""),
              (rt.get("model") or {}).get("where", ""))
        check("W9-8b 明确不在设备上", (rt.get("model") or {}).get("not_on_device") is True)
        check("W9-8c 设备端只抓拍/采集", "不做模型推理" in (rt.get("device") or {}).get("role", ""))
        check("W9-8d 服务在本机", "本机" in (rt.get("service") or {}).get("where", ""))
    except Exception as e:
        check("W9-8 运行位置", False, f"异常:{e}")

    # ---------- W9-9 回放不打扰 ----------
    print("\n=== W9-9 回放图不触发询问 ===")
    try:
        gid = f"W9-{run_id}-replay"
        before = len((get(f"/api/inquiries?group_id={gid}&limit=50")).get("inquiries") or [])
        r = post_jpeg("/api/image/replay", make_unusable_jpeg(),
                      {"group_id": gid, "ts_ms": int(time.time()*1000)})
        inq = r.get("inquiry")
        check("W9-9 回放图不询问", inq is None, f"inquiry={inq}")
    except Exception as e:
        check("W9-9 回放不打扰", False, f"异常:{e}")

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 64)
    print(f"  结果:{passed}/{total} 项通过")
    print("=" * 64)
    return 0 if passed == total else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
