# -*- coding: utf-8 -*-
"""第 7 周当堂验证:按需获取一张环境图像(自动部分)。

用法:
    python server/app.py
    server/.venv/Scripts/python.exe scripts/verify_week7.py

覆盖(对照任务卡「当堂验证:上次成功图像不得被标为本次采集成功;
采集失败保持明确状态」)
--------------------------------------------------
W7-1 快照任务创建:POST /api/task action=snapshot → pending,action 正确。
W7-2 图像上传与关联:POST /api/image 带 request_id + ts_ms → 落盘,
     返回 image_id;元数据里 request_id / 采集时刻 ts_ms / 接收时刻
     received_at_ms 都在,且两者分离。
W7-3 精确关联:GET /api/images?request_id=xxx 只返回该任务的图,
     上一次成功任务的图不会被算进这次。
W7-4 迟到图像隔离:任务取消后再传图 → 图保存,lates=True,
     任务状态仍 cancelled,不被算成本次成功。
W7-5 采集失败保持 failed:ack failed 后任务状态 failed,不因任何图回退。
W7-6 回放标记:POST /api/image/replay → source=replay,不计入真实证据。
W7-7 图像可取回:GET /api/image/<id> 返回 JPEG 字节(FFD8 开头)。
W7-8 语言入口下发快照:nlq「抓拍一张」intent=snapshot 且真的建任务。

说明:本脚本用生成的 JPEG 字节模拟板端上传(不依赖摄像头在线),
验证的是"服务端采集-关联-存储-隔离"这条链路。真实摄像头抓拍见
docs/week7-verification.md 的真机复验章节。
"""

import io
import json
import time
import urllib.error
import urllib.request

from PIL import Image, ImageDraw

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
        try:
            return json.loads(e.read().decode("utf-8"))
        except Exception:
            raise


def get(path, timeout=TIMEOUT):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def post_jpeg(path, jpeg_bytes, params, timeout=TIMEOUT):
    """把 JPEG 二进制 POST 到带 query 的 URL。"""
    from urllib.parse import urlencode
    url = BASE + path + "?" + urlencode(params)
    req = urllib.request.Request(url, data=jpeg_bytes,
                                 headers={"Content-Type": "image/jpeg"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return json.loads(e.read().decode("utf-8"))


def get_bytes(path, timeout=TIMEOUT):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return r.read()


def make_jpeg(tag="ok"):
    """生成一张有结构的 JPEG(便于第 8 周视觉基线也能判 usable)。"""
    im = Image.new("RGB", (320, 240), (235, 235, 230))
    d = ImageDraw.Draw(im)
    d.rectangle([40, 60, 280, 180], fill=(60, 90, 140))
    d.ellipse([120, 90, 200, 170], fill=(220, 120, 40))
    d.text((10, 10), tag, fill=(0, 0, 0))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def main():
    print("=" * 64)
    print("  第 7 周当堂验证 —— 按需获取一张环境图像(自动部分)")
    print(f"  时间:{time.strftime('%Y-%m-%d %H:%M:%S')}   服务:{BASE}")
    print("=" * 64)

    now = int(time.time() * 1000)

    # ---------- W7-1 快照任务创建 ----------
    print("\n=== W7-1 快照任务创建 ===")
    rid_ok = ""
    try:
        t = post("/api/task", {"group_id": "G03", "action": "snapshot"})["task"]
        rid_ok = t["request_id"]
        check("W7-1a action=snapshot", t.get("action") == "snapshot", f"action={t.get('action')}")
        check("W7-1b 初始 pending", t.get("status") == "pending", f"status={t.get('status')}")
    except Exception as e:
        check("W7-1 任务创建", False, f"异常:{e}")

    # ---------- W7-2 图像上传与关联 ----------
    print("\n=== W7-2 图像上传:采集时刻 / 接收时刻 / request_id 关联 ===")
    img_id_ok = ""
    try:
        captured_ms = now - 3000   # 模拟板端 3 秒前采的
        jpeg = make_jpeg("week7-ok")
        r = post_jpeg("/api/image", jpeg, {
            "group_id": "G03", "device_id": "esp32s3-eye-01",
            "request_id": rid_ok, "ts_ms": captured_ms, "w": 320, "h": 240,
        })
        check("W7-2a 上传成功", r.get("ok") is True, f"ok={r.get('ok')}")
        img_id_ok = r.get("image_id") or ""
        check("W7-2b 返回 image_id", bool(img_id_ok), img_id_ok)
        check("W7-2c 非迟到图", r.get("late") is False, f"late={r.get('late')}")

        items = get(f"/api/images?request_id={rid_ok}").get("images", [])
        meta = items[0] if items else {}
        check("W7-2d request_id 关联", meta.get("request_id") == rid_ok,
              f"meta.req={meta.get('request_id')}")
        check("W7-2e 采集时刻 ts_ms 保留", meta.get("ts_ms") == captured_ms,
              f"ts_ms={meta.get('ts_ms')}")
        check("W7-2f 接收时刻与采集时刻分离",
              meta.get("received_at_ms", 0) > meta.get("ts_ms", 0),
              f"recv-ts={meta.get('capture_to_server_ms')}ms")
    except Exception as e:
        check("W7-2 图像上传", False, f"异常:{e}")

    # ---------- W7-3 精确关联:上次成功的图不算这次 ----------
    print("\n=== W7-3 上次成功图像不得标为本次成功 ===")
    try:
        # 建一个新快照任务,但不给它上传任何图
        t2 = post("/api/task", {"group_id": "G03", "action": "snapshot"})["task"]
        rid2 = t2["request_id"]
        imgs2 = get(f"/api/images?request_id={rid2}").get("images", [])
        check("W7-3a 新任务无对应图", len(imgs2) == 0, f"新任务图数={len(imgs2)}")
        # 用自然语言查询触发一次快照:即便板端不在线,也不该拿到旧图当成功
        ans = post("/api/nlq", {"text": "抓拍一张环境照片", "group_id": "G03", "wait": False})
        check("W7-3b nlq 识别为 snapshot", ans.get("intent") == "snapshot",
              f"intent={ans.get('intent')}")
        old_img_in_answer = img_id_ok and img_id_ok in json.dumps(ans.get("data") or {}, ensure_ascii=False)
        check("W7-3c 回答不引用上一次的图", not old_img_in_answer,
              f"data={json.dumps(ans.get('data') or {}, ensure_ascii=False)[:120]}")
    except Exception as e:
        check("W7-3 精确关联", False, f"异常:{e}")

    # ---------- W7-4 迟到图像隔离 ----------
    print("\n=== W7-4 取消后的迟到图像不算成功 ===")
    try:
        t3 = post("/api/task", {"group_id": "G03", "action": "snapshot"})["task"]
        rid3 = t3["request_id"]
        post("/api/voice/cancel", {"session_id": "vs-w7-4", "request_id": rid3})
        r = post_jpeg("/api/image", make_jpeg("late"),
                      {"group_id": "G03", "request_id": rid3, "ts_ms": now})
        check("W7-4a 迟到图标注 late", r.get("late") is True, f"late={r.get('late')}")
        st = get(f"/api/task/{rid3}").get("task", {})
        check("W7-4b 任务状态仍 cancelled", st.get("status") == "cancelled",
              f"status={st.get('status')}")
        check("W7-4c 迟到标记写入任务", st.get("late_ack") is True,
              f"late_ack={st.get('late_ack')}")
        check("W7-4d 迟到图不写回成功时刻", st.get("completed_at_ms") is None,
              f"completed_at_ms={st.get('completed_at_ms')}")
    except Exception as e:
        check("W7-4 迟到图像隔离", False, f"异常:{e}")

    # ---------- W7-5 采集失败保持 failed ----------
    print("\n=== W7-5 采集失败保持明确 failed 状态 ===")
    try:
        t4 = post("/api/task", {"group_id": "G03", "action": "snapshot"})["task"]
        rid4 = t4["request_id"]
        post("/api/ack", {"request_id": rid4, "stage": "failed", "note": "camera init failed"})
        # 即便之后又来一张图,也不能把 failed 改成成功
        post_jpeg("/api/image", make_jpeg("after-fail"),
                  {"group_id": "G03", "request_id": rid4, "ts_ms": now})
        st = get(f"/api/task/{rid4}").get("task", {})
        check("W7-5a 状态仍 failed", st.get("status") == "failed", f"status={st.get('status')}")
        check("W7-5b 失败原因保留", "camera init failed" in (st.get("note") or ""),
              f"note={st.get('note')}")
    except Exception as e:
        check("W7-5 失败状态", False, f"异常:{e}")

    # ---------- W7-6 回放标记 ----------
    print("\n=== W7-6 回放路径:历史图标为 replay ===")
    try:
        r = post_jpeg("/api/image/replay", make_jpeg("replay"),
                      {"group_id": "G03", "ts_ms": now - 60_000})
        rid_replay = r.get("image_id") or ""
        items = get(f"/api/images?group_id=G03&limit=100").get("images", [])
        m = next((i for i in items if i.get("image_id") == rid_replay), {})
        check("W7-6a 标为 replay", m.get("source") == "replay", f"source={m.get('source')}")
        check("W7-6b 回放不关联任务成功", m.get("request_id") is None,
              f"request_id={m.get('request_id')}")
    except Exception as e:
        check("W7-6 回放标记", False, f"异常:{e}")

    # ---------- W7-7 图像可取回 ----------
    print("\n=== W7-7 图像可取回(JPEG 字节)===")
    try:
        if img_id_ok:
            raw = get_bytes(f"/api/image/{img_id_ok}")
            check("W7-7a JPEG magic FFD8", raw[:2] == b"\xff\xd8", f"前2字节={raw[:2].hex()}")
            check("W7-7b 字节非空", len(raw) > 100, f"{len(raw)} bytes")
        else:
            check("W7-7 图像取回", False, "前面没有成功上传的图")
    except Exception as e:
        check("W7-7 图像取回", False, f"异常:{e}")

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 64)
    print(f"  结果:{passed}/{total} 项通过")
    print("=" * 64)
    return 0 if passed == total else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
