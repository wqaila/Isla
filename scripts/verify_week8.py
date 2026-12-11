# -*- coding: utf-8 -*-
"""第 8 周当堂验证:把视觉推理结果变成可理解反馈(自动部分)。

用法:
    python server/app.py
    server/.venv/Scripts/python.exe scripts/verify_week8.py

覆盖(对照任务卡「当堂验证:未经校准的模型分数不写成现实正确率;
场景类别不转换为精确位置或人身安全判断」)
--------------------------------------------------
W8-1 单元判定:vision.analyze 对 4 种典型画面(有结构/遮挡/过暗/过曝)
     给出标签,且标签集合合法。
W8-2 结构化结果齐全:analyze 返回 label/label_cn/confidence/rejected/
     model_version/model_name/features/reasons/note。
W8-3 拒识机制:极低置信度会被打回 unknown + rejected=True(不硬猜)。
W8-4 诚实声明:note 明说"置信度不是准确率",且不出现"场景/位置/安全"结论。
W8-5 反馈闭环:POST /api/image/<id>/feedback 记录人工纠错,
     GET analysis 里 input/result/feedback 三者都在、且能对应。
W8-6 低分/未知样例:通过 replay 上传一张近乎均匀的图 → 判 occluded/unknown,
     answer 用 _vision_answer 表达时不谎报场景。
W8-7 nlq 抓拍回答合规:没有图时明说不拿旧图冒充;有图时回答含"置信度"
     与"不是准确率"字样。

需要人工确认(页面上人工纠错录入、高分误判对照、听感)见
docs/week8-verification.md。
"""

import io
import json
import time
import urllib.error
import urllib.request

from PIL import Image, ImageDraw

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import vision

BASE = "http://127.0.0.1:8000"
TIMEOUT = 40
results = []

VALID_LABELS = {"usable", "occluded", "dark", "bright", "unknown"}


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


def post_jpeg(path, jpeg_bytes, params, timeout=TIMEOUT):
    from urllib.parse import urlencode
    url = BASE + path + "?" + urlencode(params)
    req = urllib.request.Request(url, data=jpeg_bytes,
                                 headers={"Content-Type": "image/jpeg"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def make(kind):
    im = Image.new("RGB", (320, 240), (0, 0, 0))
    d = ImageDraw.Draw(im)
    if kind == "usable":
        im = Image.new("RGB", (320, 240), (235, 235, 230))
        d = ImageDraw.Draw(im)
        d.rectangle([40, 60, 280, 180], fill=(60, 90, 140))
        d.ellipse([120, 90, 200, 170], fill=(220, 120, 40))
    elif kind == "occluded":
        im = Image.new("RGB", (320, 240), (18, 18, 18))
    elif kind == "dark":
        im = Image.new("RGB", (320, 240), (8, 8, 10))
        d.rectangle([100, 100, 220, 140], fill=(30, 30, 34))
    elif kind == "bright":
        im = Image.new("RGB", (320, 240), (252, 252, 252))
    return im


def jpeg_of(im):
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def main():
    print("=" * 64)
    print("  第 8 周当堂验证 —— 把视觉推理结果变成可理解反馈(自动部分)")
    print(f"  时间:{time.strftime('%Y-%m-%d %H:%M:%S')}   服务:{BASE}")
    print("=" * 64)

    # ---------- W8-1 单元判定 ----------
    print("\n=== W8-1 vision.analyze 四种典型画面 ===")
    labels = {}
    for kind in ("usable", "occluded", "dark", "bright"):
        try:
            r = vision.analyze(make(kind))
            labels[kind] = r["label"]
            check(f"W8-1 {kind} 标签合法", r["label"] in VALID_LABELS,
                  f"→ {r['label']} conf={r['confidence']}")
        except Exception as e:
            check(f"W8-1 {kind}", False, f"异常:{e}")
    check("W8-1 能区分可用与遮挡", labels.get("usable") != labels.get("occluded"),
          f"usable={labels.get('usable')} occluded={labels.get('occluded')}")

    # ---------- W8-2 结构化结果齐全 ----------
    print("\n=== W8-2 结构化结果字段齐全 ===")
    try:
        r = vision.analyze(make("usable"))
        need = ["label", "label_cn", "confidence", "rejected", "model_version",
                "model_name", "features", "reasons", "note"]
        missing = [k for k in need if k not in r]
        check("W8-2a 字段齐全", not missing, f"缺失={missing}")
        check("W8-2b 含模型版本", bool(r.get("model_version")), str(r.get("model_version")))
        check("W8-2c features 可解释", all(k in r["features"] for k in
              ("brightness", "contrast", "edge_std", "color_std")), str(r["features"]))
    except Exception as e:
        check("W8-2 结构化结果", False, f"异常:{e}")

    # ---------- W8-3 拒识机制 ----------
    print("\n=== W8-3 拒识:低置信度不硬猜 ===")
    try:
        # 临时把阈值抬到 1.1,任何分数都会被拒识,验证 rejected 分支可用
        old = vision.REJECT_BELOW
        vision.REJECT_BELOW = 1.1
        r = vision.analyze(make("usable"))
        vision.REJECT_BELOW = old
        check("W8-3a 高阈值触发拒识", r["label"] == "unknown" and r["rejected"] is True,
              f"label={r['label']} rejected={r['rejected']}")
        check("W8-3b 拒识说明可重采", "重新采集" in r["note"] or "人工" in r["note"],
              r["note"])
    except Exception as e:
        try:
            vision.REJECT_BELOW = 0.60
        except Exception:
            pass
        check("W8-3 拒识机制", False, f"异常:{e}")

    # ---------- W8-4 诚实声明 ----------
    print("\n=== W8-4 诚实:置信度不是准确率 / 不做场景与位置判断 ===")
    try:
        r = vision.analyze(make("usable"))
        check("W8-4a note 声明不是准确率", "不是准确率" in r["note"], r["note"])
        ans = vision_module_answer(r)
        check("W8-4b 回答含「不是准确率」", "不是准确率" in ans, ans[:120])
        check("W8-4c 回答不推断场景/位置/安全",
              ("场景" not in ans or "不推断" in ans) and "位置" not in ans.split("不推断")[0],
              ans[:160])
    except Exception as e:
        check("W8-4 诚实声明", False, f"异常:{e}")

    # ---------- W8-5 反馈闭环 ----------
    print("\n=== W8-5 输入 / 结果 / 反馈 三者对应 ===")
    try:
        req_id = f"w8-fb-{int(time.time()*1000)}"
        up = post_jpeg("/api/image", jpeg_of(make("usable")), {
            "group_id": "G03", "request_id": req_id, "ts_ms": int(time.time()*1000),
        })
        iid = up["image_id"]
        fb = post(f"/api/image/{iid}/feedback",
                  {"correct_label": "occluded", "note": "高分误判:实际被手挡住"})
        check("W8-5a 纠错被记录", fb.get("ok") is True and
              fb["feedback"]["correct_label"] == "occluded", str(fb.get("feedback")))
        an = get(f"/api/image/{iid}/analysis")
        check("W8-5b 输入在", bool(an.get("input")), str(an.get("input"))[:100])
        check("W8-5c 结果在", bool(an.get("result")), str((an.get("result") or {}).get("label")))
        check("W8-5d 反馈在且与纠错对应",
              (an.get("feedback") or {}).get("correct_label") == "occluded",
              str(an.get("feedback"))[:120])
        check("W8-5e 记录原始判定便于对照",
              (an.get("feedback") or {}).get("original_label") is not None,
              str((an.get("feedback") or {}).get("original_label")))
    except Exception as e:
        check("W8-5 反馈闭环", False, f"异常:{e}")

    # ---------- W8-6 低分/未知样例(replay) ----------
    print("\n=== W8-6 低分/未知样例:回放一张均匀图 ===")
    try:
        up = post_jpeg("/api/image/replay", jpeg_of(make("occluded")),
                       {"group_id": "G03", "ts_ms": int(time.time()*1000)})
        iid = up["image_id"]
        v = up.get("vision") or {}
        check("W8-6a 均匀图判为遮挡或拒识",
              v.get("label") in ("occluded", "unknown"),
              f"label={v.get('label')} conf={v.get('confidence')}")
        check("W8-6b 回放不计真实证据",
              get(f"/api/image/{iid}/analysis")["input"]["source"] == "replay",
              "source=replay")
    except Exception as e:
        check("W8-6 低分样例", False, f"异常:{e}")

    # ---------- W8-7 nlq 抓拍回答合规 ----------
    print("\n=== W8-7 抓拍回答的表达合规 ===")
    try:
        # 板端不在线 → 没有真实图,回答不得编造画面
        ans = post("/api/nlq", {"text": "抓拍一张环境照片", "group_id": "G03", "wait": False})
        check("W8-7a 无图时不谎报画面", ans.get("intent") == "snapshot" and
              not ans["answer"].startswith("画面判定"), ans["answer"][:100])
        # 校验服务端 _vision_answer 的表达(直接读 app 模块)
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
        import app as appmod
        a2 = appmod._vision_answer(vision.analyze(make("usable")))
        check("W8-7b 有判定时说明置信度非准确率",
              "置信度" in a2 and "不是准确率" in a2, a2[:140])
    except Exception as e:
        check("W8-7 回答合规", False, f"异常:{e}")

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 64)
    print(f"  结果:{passed}/{total} 项通过")
    print("=" * 64)
    return 0 if passed == total else 1


def vision_module_answer(vres):
    """复用服务端 _vision_answer,避免测试里重写一套表达逻辑造成假通过。"""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
    import app as appmod
    return appmod._vision_answer(vres)


if __name__ == "__main__":
    sys.exit(main())
