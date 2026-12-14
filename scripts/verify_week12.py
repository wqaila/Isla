# -*- coding: utf-8 -*-
"""第 12 周当堂验证:让用户纠错影响后续提醒(自动部分)。

用法:
    python server/app.py
    server/.venv/Scripts/python.exe scripts/verify_week12.py

覆盖(对照任务卡「当堂验证:同一事件重放不重复触发提醒;用户关闭后
不继续打扰;能查看并清除本轮偏好」)
--------------------------------------------------
W12-1 去重:同一 event_key 重放不重复提醒(reason=dedup)。
W12-2 五种显式反馈:confirm/correct/ignore/later/reset 都生效。
W12-3 纠正影响后续:correct(vision) 后同类提醒关闭,reset 后恢复。
W12-4 忽略+冷却:ignore 后冷却期内不提醒。
W12-5 稍后:later 后短时间内不提醒。
W12-6 查看偏好:GET /api/prefs 返回状态与版本。
W12-7 清除本轮偏好:reset 清除,状态回 default。
W12-8 版本回退:rollback 到历史版本,记录 rolled_back。
W12-9 前后对照:compare 给出提醒数/去重数/反馈数/版本。
W12-10 诚实边界:不把反馈当在线训练(记录里无 training/model 更新语义)。
W12-11 接入:/api/image 上传不可用图时,偏好关闭后不再触发询问。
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


def make_unusable():
    from PIL import Image
    im = Image.new("RGB", (320, 240), (18, 18, 18))
    buf = io.BytesIO(); im.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def main():
    print("=" * 64)
    print("  第 12 周当堂验证 —— 让用户纠错影响后续提醒")
    print(f"  时间:{time.strftime('%Y-%m-%d %H:%M:%S')}   服务:{BASE}")
    print("=" * 64)

    suffix = str(int(time.time() * 1000))[-6:]
    g1 = f"W12-{suffix}"
    g2 = f"W12B-{suffix}"
    g3 = f"W12C-{suffix}"

    # ---------- W12-1 去重 ----------
    print("\n=== W12-1 同一事件重放不重复提醒 ===")
    try:
        r1 = post("/api/prefs/feedback", {"group_id": g1, "action": "confirm"})
        # 用 should_remind 的入口:上传两张同 request_id 的不可用图
        ekey = f"vision-unusable:{g1}:req-w12-dedup"
        # 通过直接调用偏好接口去重:先手动登记一次(dismiss 后重放)
        up1 = post_jpeg("/api/image", make_unusable(),
                        {"group_id": g1, "request_id": "req-w12-dedup", "ts_ms": int(time.time()*1000)})
        pd1 = up1.get("pref_decision") or {}
        up2 = post_jpeg("/api/image", make_unusable(),
                        {"group_id": g1, "request_id": "req-w12-dedup", "ts_ms": int(time.time()*1000)})
        pd2 = up2.get("pref_decision") or {}
        check("W12-1a 首次触发提醒", pd1.get("remind") is True, str(pd1))
        check("W12-1b 重放被去重", pd2.get("remind") is False and pd2.get("reason") == "dedup",
              str(pd2))
    except Exception as e:
        check("W12-1 去重", False, f"异常:{e}")

    # ---------- W12-2 五种反馈 ----------
    print("\n=== W12-2 五种显式反馈 ===")
    try:
        for action in ("confirm", "correct", "ignore", "later", "reset"):
            r = post("/api/prefs/feedback", {"group_id": g2, "action": action,
                                             "reason": "vision" if action == "correct" else ""})
            check(f"W12-2 {action}", r.get("ok") is True,
                  f"state={(r.get('preference') or {}).get('state')}")
    except Exception as e:
        check("W12-2 反馈动作", False, f"异常:{e}")

    # ---------- W12-3 纠正影响后续 ----------
    print("\n=== W12-3 纠正后同类提醒关闭,reset 恢复 ===")
    try:
        post("/api/prefs/feedback", {"group_id": g3, "action": "correct", "reason": "vision"})
        up1 = post_jpeg("/api/image", make_unusable(),
                        {"group_id": g3, "request_id": "req-w12-off", "ts_ms": int(time.time()*1000)})
        pd1 = up1.get("pref_decision") or {}
        check("W12-3a 纠正后不提醒", pd1.get("remind") is False and pd1.get("reason") == "preference_off",
              str(pd1))
        post("/api/prefs/feedback", {"group_id": g3, "action": "reset"})
        up2 = post_jpeg("/api/image", make_unusable(),
                        {"group_id": g3, "request_id": "req-w12-on", "ts_ms": int(time.time()*1000)})
        pd2 = up2.get("pref_decision") or {}
        check("W12-3b reset 后恢复提醒", pd2.get("remind") is True, str(pd2))
    except Exception as e:
        check("W12-3 纠正影响", False, f"异常:{e}")

    # ---------- W12-4 忽略+冷却 ----------
    print("\n=== W12-4 忽略后冷却 ===")
    try:
        g4 = f"W12D-{suffix}"
        post("/api/prefs/feedback", {"group_id": g4, "action": "ignore"})
        up = post_jpeg("/api/image", make_unusable(),
                       {"group_id": g4, "request_id": "req-w12-cool", "ts_ms": int(time.time()*1000)})
        pd = up.get("pref_decision") or {}
        check("W12-4a 冷却期内不提醒", pd.get("remind") is False, str(pd))
        check("W12-4b 原因是冷却", pd.get("reason") in ("cooldown_or_later", "dedup"), str(pd.get("reason")))
    except Exception as e:
        check("W12-4 忽略冷却", False, f"异常:{e}")

    # ---------- W12-5 稍后 ----------
    print("\n=== W12-5 稍后提醒 ===")
    try:
        g5 = f"W12E-{suffix}"
        r = post("/api/prefs/feedback", {"group_id": g5, "action": "later"})
        check("W12-5a later 状态", (r.get("preference") or {}).get("state") == "later",
              str((r.get('preference') or {}).get('state')))
        up = post_jpeg("/api/image", make_unusable(),
                       {"group_id": g5, "request_id": "req-w12-later", "ts_ms": int(time.time()*1000)})
        pd = up.get("pref_decision") or {}
        check("W12-5b 稍后期不提醒", pd.get("remind") is False, str(pd))
    except Exception as e:
        check("W12-5 稍后", False, f"异常:{e}")

    # ---------- W12-6 查看偏好 ----------
    print("\n=== W12-6 查看偏好 ===")
    try:
        r = get(f"/api/prefs?group_id={g3}")
        p = r.get("preference") or {}
        check("W12-6a 有偏好状态", bool(p), str(p.get("state")))
        check("W12-6b 有默认策略", bool(r.get("default")))
        check("W12-6c 有版本", "version" in (p.get("policy") or {}), str((p.get('policy') or {}).get('version')))
    except Exception as e:
        check("W12-6 查看偏好", False, f"异常:{e}")

    # ---------- W12-7 清除本轮偏好 ----------
    print("\n=== W12-7 清除本轮偏好 ===")
    try:
        g7 = f"W12F-{suffix}"
        post("/api/prefs/feedback", {"group_id": g7, "action": "ignore"})
        before = get(f"/api/prefs?group_id={g7}").get("preference", {}).get("state")
        post("/api/prefs/feedback", {"group_id": g7, "action": "reset"})
        after = get(f"/api/prefs?group_id={g7}").get("preference", {}).get("state")
        check("W12-7a 之前是 ignored", before == "ignored", before)
        check("W12-7b reset 后回默认", after == "default", after)
    except Exception as e:
        check("W12-7 清除偏好", False, f"异常:{e}")

    # ---------- W12-8 版本回退 ----------
    print("\n=== W12-8 配置版本回退 ===")
    try:
        g8 = f"W12G-{suffix}"
        post("/api/prefs/feedback", {"group_id": g8, "action": "correct", "reason": "vision"})
        v_after_correct = get(f"/api/prefs?group_id={g8}").get("preference", {}).get("policy", {}).get("version")
        r = post("/api/prefs/rollback", {"group_id": g8, "to_version": 0})
        check("W12-8a 回退成功", r.get("ok") is True, str(r.get("error", "")))
        check("W12-8b 记录 rolled_back", (r.get("record") or {}).get("rolled_back") is True)
        h = get(f"/api/prefs/history?group_id={g8}")
        rollbacks = [x for x in h.get("history", []) if x.get("action") == "rollback"]
        check("W12-8c 历史有回退记录", len(rollbacks) >= 1, f"{len(rollbacks)} 条")
        pol = get(f"/api/prefs?group_id={g8}").get("preference", {}).get("policy", {})
        check("W12-8d 回退后策略恢复", pol.get("remind_on_unusable_vision") is True, str(pol))
    except Exception as e:
        check("W12-8 版本回退", False, f"异常:{e}")

    # ---------- W12-9 前后对照 ----------
    print("\n=== W12-9 前后对照 ===")
    try:
        h = get(f"/api/prefs/history?group_id={g1}")
        cmp = h.get("compare") or {}
        check("W12-9a 提醒总数", isinstance(cmp.get("reminders_total"), int), str(cmp.get("reminders_total")))
        check("W12-9b 去重次数>=1", (cmp.get("replay_suppressed") or 0) >= 1,
              str(cmp.get("replay_suppressed")))
        check("W12-9c 反馈次数", (cmp.get("feedback_count") or 0) >= 1, str(cmp.get("feedback_count")))
        check("W12-9d 版本列表", isinstance(cmp.get("versions"), list), str(cmp.get("versions")))
    except Exception as e:
        check("W12-9 前后对照", False, f"异常:{e}")

    # ---------- W12-10 诚实边界 ----------
    print("\n=== W12-10 不是在线训练/自动学习 ===")
    try:
        h = get(f"/api/prefs/history?group_id={g2}")
        recs = h.get("history", [])
        blob = json.dumps(recs, ensure_ascii=False)
        check("W12-10a 记录是显式动作", all(r.get("action") in
              ("confirm", "correct", "ignore", "later", "reset", "rollback") for r in recs))
        check("W12-10b 无训练/模型更新字段",
              "training" not in blob.lower() and "model_update" not in blob.lower(),
              blob[:120])
    except Exception as e:
        check("W12-10 诚实边界", False, f"异常:{e}")

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 64)
    print(f"  结果:{passed}/{total} 项通过")
    print("=" * 64)
    return 0 if passed == total else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
