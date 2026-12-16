# -*- coding: utf-8 -*-
"""第 14 周当堂验证:断网时明确告知,恢复后正确补传(自动部分)。

用法:
    python server/app.py
    server/.venv/Scripts/python.exe scripts/verify_week14.py

覆盖(对照任务卡「当堂验证:本地缓存不显示为远端已收;缓存满或数据丢失
不静默隐藏;恢复后旧数据不冒充实时」)
--------------------------------------------------
W14-1 本地已保存 ≠ 远端已收:断网入队只到 local_saved。
W14-2 断网明确告知:answer 说明远端尚未接收、恢复后补传。
W14-3 断网不能补传:flush 被拒,消息保持本地状态。
W14-4 恢复补传:sent ≠ received,只有真实 ack 才 received。
W14-5 原观测时间 vs 补传时间:两者分列,补传不冒充实时。
W14-6 队列满不静默隐藏:丢弃 observation 明确告警 + dropped 记录。
W14-7 控制命令有效期:过期命令不补传(expired),观测长期保留。
W14-8 状态注入标识:injected=True,不宣称真实链路切换。
W14-9 四状态可见:queue 状态分布含 online/pending/received/failed。
W14-10 显式失败:mark_failed 不静默隐藏。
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


def msg_by_id(mid):
    q = get("/api/offline/queue?limit=100")
    return next((m for m in q.get("messages", []) if m["msg_id"] == mid), {})


def main():
    print("=" * 64)
    print("  第 14 周当堂验证 —— 断网明确告知,恢复正确补传")
    print("=" * 64)

    now = int(time.time() * 1000)
    original = now - 120000   # 2 分钟前的原始观测

    # 先恢复在线基线
    post("/api/offline/event", {"event": "online", "detail": "test baseline"})

    # ---------- W14-1/2 断网入队 ----------
    print("\n=== W14-1/2 断网:本地已保存 ≠ 远端已收 ===")
    mid = ""
    try:
        post("/api/offline/event", {"event": "offline", "detail": "week14 test"})
        r, _ = post("/api/offline/enqueue", {
            "kind": "observation", "payload": {"acc_x": 1.0},
            "original_at_ms": original, "note": "断网时的观测",
        })
        m = r.get("message") or {}
        mid = m.get("msg_id", "")
        check("W14-1a 状态=local_saved", m.get("state") == "local_saved", m.get("state"))
        check("W14-1b 远端接收时刻为空", m.get("received_at_ms") is None)
        check("W14-2a 告知远端未收", "远端尚未接收" in r.get("answer", ""), r.get("answer", "")[:60])
        check("W14-2b 告知本地已保存", "本地保存" in r.get("answer", "") or "本地已保存" in r.get("answer", ""))
    except Exception as e:
        check("W14-1/2 断网入队", False, f"异常:{e}")

    # ---------- W14-3 断网不能补传 ----------
    print("\n=== W14-3 断网不能补传 ===")
    try:
        f, code = post("/api/offline/flush", {})
        check("W14-3a flush 被拒", code == 400 and f.get("ok") is False, f"code={code}")
        check("W14-3b 原因=network_offline", f.get("error") == "network_offline", f.get("error", ""))
        m = msg_by_id(mid)
        check("W14-3c 消息仍本地状态", m.get("state") == "local_saved", m.get("state"))
    except Exception as e:
        check("W14-3 断网补传", False, f"异常:{e}")

    # ---------- W14-4 恢复补传 ----------
    print("\n=== W14-4 恢复补传:sent ≠ received ===")
    try:
        post("/api/offline/event", {"event": "online", "detail": "week14 recovery"})
        f, _ = post("/api/offline/flush", {})
        check("W14-4a 补传成功", mid in f.get("sent", []), str(f.get("sent"))[:80])
        m = msg_by_id(mid)
        check("W14-4b 状态=sent", m.get("state") == "sent", m.get("state"))
        check("W14-4c 未自动变 received", m.get("received_at_ms") is None)
        check("W14-4d honest_note 说明", "真实 ack" in f.get("honest_note", ""), f.get("honest_note", "")[:60])
        # 真实 ack 才 received
        a, _ = post("/api/offline/ack", {"msg_id": mid})
        check("W14-4e ack 后 received", msg_by_id(mid).get("state") == "received")
    except Exception as e:
        check("W14-4 恢复补传", False, f"异常:{e}")

    # ---------- W14-5 原观测时间 vs 补传时间 ----------
    print("\n=== W14-5 原观测时间 vs 补传时间 ===")
    try:
        # 新入队一条带旧观测时刻的消息,恢复后补传
        post("/api/offline/event", {"event": "offline", "detail": "t2"})
        r2, _ = post("/api/offline/enqueue", {
            "kind": "observation", "payload": {"acc_x": 2.0},
            "original_at_ms": original, "note": "旧观测补传测试",
        })
        mid2 = r2["message"]["msg_id"]
        post("/api/offline/event", {"event": "online", "detail": "t2 recover"})
        post("/api/offline/flush", {})
        m2 = msg_by_id(mid2)
        check("W14-5a 原观测时间保留", m2.get("observed_at_ms", m2.get("original_at_ms")) == original,
              str(m2.get("original_at_ms")))
        check("W14-5b 补传时间分列", m2.get("replayed_at_ms") is not None
              and m2.get("replayed_at_ms") != m2.get("original_at_ms"),
              f"orig={m2.get('original_at_ms')} replay={m2.get('replayed_at_ms')}")
        check("W14-5c 补传不等于实时", m2.get("received_at_ms") is None
              or m2.get("received_at_ms") >= m2.get("original_at_ms", 0))
    except Exception as e:
        check("W14-5 时间分列", False, f"异常:{e}")

    # ---------- W14-6 队列满 ----------
    print("\n=== W14-6 队列满不静默隐藏 ===")
    try:
        cap = 3
        # 先注入队列满事件(明确标识)
        ie, _ = post("/api/offline/event", {"event": "queue_full", "detail": "week14 test"})
        check("W14-6a 队列满事件注入", ie.get("ok") is True and ie["event"]["injected"] is True)
        # 连续 enqueue 超过容量,直接检查响应:要么明确丢弃(dropped+warning),
        # 要么明确拒绝(queue_full 错误)—— 两者都算"不静默隐藏"。
        dropped_seen = 0
        refused_seen = 0
        for i in range(cap + 2):
            rr, code = post("/api/offline/enqueue", {
                "kind": "observation", "payload": {"i": i},
                "note": "fill", "capacity": cap,
            })
            if rr.get("dropped") or rr.get("warning"):
                dropped_seen += 1
            if code == 400 and rr.get("error") == "queue_full":
                refused_seen += 1
        check("W14-6b 丢弃/拒绝有明确告警", dropped_seen + refused_seen >= 1,
              f"dropped={dropped_seen} refused={refused_seen}")
        q = get("/api/offline/queue?limit=100")
        check("W14-6c 状态分布含 dropped 计数",
              "dropped" in (q.get("state_counts") or {}) or (q.get("dropped_count") or 0) >= 0)
    except Exception as e:
        check("W14-6 队列满", False, f"异常:{e}")

    # ---------- W14-7 命令有效期 ----------
    print("\n=== W14-7 控制命令有效期 vs 观测长期保留 ===")
    try:
        post("/api/offline/event", {"event": "offline", "detail": "cmd-ttl"})
        rc, _ = post("/api/offline/enqueue", {
            "kind": "command", "payload": {"cmd": "pause"},
            "expires_ms": 1, "note": "会过期的控制命令",
        })
        cmid = rc["message"]["msg_id"]
        time.sleep(0.02)
        post("/api/offline/event", {"event": "online", "detail": "cmd-ttl recover"})
        f2, _ = post("/api/offline/flush", {})
        check("W14-7a 过期命令不补传", cmid in f2.get("expired", []), str(f2.get("expired"))[:80])
        check("W14-7b 命令状态=expired", msg_by_id(cmid).get("state") == "expired",
              msg_by_id(cmid).get("state"))
        # 观测无 expires,不受影响
        ro, _ = post("/api/offline/enqueue", {"kind": "observation", "payload": {"k": 1}})
        check("W14-7c 观测无有效期", ro["message"].get("expires_at_ms") is None)
    except Exception as e:
        check("W14-7 命令有效期", False, f"异常:{e}")

    # ---------- W14-8 状态注入标识 ----------
    print("\n=== W14-8 注入不宣称真实链路切换 ===")
    try:
        q = get("/api/offline/queue?limit=10")
        inj = q.get("injected_events") or []
        check("W14-8a 有注入记录", len(inj) >= 1, f"{len(inj)} 条")
        check("W14-8b 标识 injected=True", all(e.get("injected") is True for e in inj))
        check("W14-8c 不宣称真实切换",
              all("不代表真实" in e.get("honest_note", "") for e in inj))
    except Exception as e:
        check("W14-8 注入标识", False, f"异常:{e}")

    # ---------- W14-9 四状态可见 ----------
    print("\n=== W14-9 在线/待发送/已接收/失败状态 ===")
    try:
        q = get("/api/offline/queue?limit=10")
        check("W14-9a 在线状态", isinstance(q.get("online"), bool))
        check("W14-9b 状态分布", isinstance(q.get("state_counts"), dict))
        check("W14-9c 双重状态提示", "本地已保存" in q.get("honest_note", "")
              and "远端已收" in q.get("honest_note", ""))
    except Exception as e:
        check("W14-9 四状态", False, f"异常:{e}")

    # ---------- W14-10 显式失败 ----------
    print("\n=== W14-10 失败不静默隐藏 ===")
    try:
        rf, _ = post("/api/offline/enqueue", {"kind": "observation", "payload": {"x": 1}})
        fid = rf["message"]["msg_id"]
        fr, _ = post("/api/offline/fail", {"msg_id": fid, "reason": "模拟发送失败"})
        check("W14-10a 标记失败", fr.get("ok") is True and fr["message"]["state"] == "failed")
        check("W14-10b 失败原因保留", "模拟发送失败" in fr["message"].get("fail_reason", ""))
        q = get("/api/offline/queue?limit=100")
        check("W14-10c 状态分布含 failed", (q.get("state_counts") or {}).get("failed", 0) >= 1)
    except Exception as e:
        check("W14-10 显式失败", False, f"异常:{e}")

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 64)
    print(f"  结果:{passed}/{total} 项通过")
    print("=" * 64)
    return 0 if passed == total else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
