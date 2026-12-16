# -*- coding: utf-8 -*-
"""全局健壮性回归(不绑定某一周):畸形输入不 500 + 关键校验不缺失。

用法:
    server/.venv/Scripts/python.exe scripts/verify_robustness.py

覆盖
----
R1 所有 POST 接口对非对象 JSON(数组/字符串/数字/null/坏 JSON)不返回 5xx。
R2 数值字段传非数字字符串不 5xx(round_no/delay_ms/to_version/capacity/limit)。
R3 GET 接口异常查询参数不 5xx。
R4 校验不缺失:未知 plan_id 的对照/发布被拒、空迁移方案被拒、
   非法 evidence_kind 被拒、未验证的 real_target_device 被拒。
R5 前端静态一致性:JS 引用的 DOM id / CONFIG.api 键 / Api 方法均存在。

脚本只做"应被拒绝"的调用,不写入新的有效业务记录,可反复运行。
"""

import json
import pathlib
import re
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000"
ROOT = pathlib.Path(__file__).resolve().parent.parent
results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail else ""))
    return ok


def post(path, raw):
    req = urllib.request.Request(BASE + path, data=raw,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return "ERR", str(e).encode()


def post_json(path, body):
    c, raw = post(path, json.dumps(body).encode("utf-8"))
    try:
        return c, json.loads(raw.decode("utf-8"))
    except Exception:
        return c, {}


def get(path):
    try:
        with urllib.request.urlopen(BASE + path, timeout=15) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return "ERR"


def main():
    print("=" * 64)
    print("  全局健壮性回归 —— 畸形输入不 500 / 关键校验不缺失")
    print("=" * 64)
    src = (ROOT / "server" / "app.py").read_text(encoding="utf-8")

    # ---------- R1 非对象 JSON body 不 5xx ----------
    print("\n=== R1 POST 接口对非对象 JSON 不 5xx ===")
    posts = [p for p in re.findall(r'@app\.post\("([^"]+)"\)', src)
             if "<" not in p and "/api/voice/asr" not in p and "/api/image/" not in p]
    cases = {"array": b"[1,2,3]", "string": b'"abc"', "number": b"42",
             "null": b"null", "malformed": b"{bad"}
    bad = []
    for p in posts:
        for label, raw in cases.items():
            c, _ = post(p, raw)
            if c == "ERR" or (isinstance(c, int) and c >= 500):
                bad.append(f"{p} [{label}] -> {c}")
    check(f"R1 全部 {len(posts)} 个 POST 接口 × {len(cases)} 种畸形 body 无 5xx",
          not bad, "; ".join(bad[:5]) or "0 个 5xx")

    # ---------- R2 非数字数值字段不 5xx ----------
    print("\n=== R2 数值字段传非数字不 5xx ===")
    bad2 = []
    for p, b in [
        ("/api/nlq", {"q": "hi", "delay_ms": "abc"}),
        ("/api/prefs/rollback", {"group_id": "G03", "to_version": "abc"}),
        ("/api/offline/enqueue", {"kind": "observation", "capacity": "abc"}),
        ("/api/offline/flush", {"limit": "abc"}),
        ("/api/usertest/record", {"task_id": "T1_view_status", "participant_type": "companion",
                                  "outcome": "bogus", "round_no": "abc", "duration_ms": "xx"}),
    ]:
        c, _ = post_json(p, b)
        if c == "ERR" or (isinstance(c, int) and c >= 500):
            bad2.append(f"{p} -> {c}")
    check("R2 非法数值字段不导致 5xx", not bad2, "; ".join(bad2) or "0 个 5xx")

    # ---------- R3 GET 异常参数不 5xx ----------
    print("\n=== R3 GET 异常查询参数不 5xx ===")
    gets = [g for g in re.findall(r'@app\.get\("([^"]+)"\)', src) if "<" not in g]
    queries = ["?limit=abc", "?limit=-5", "?limit=999999999999", "?group_id=%00%ff",
               "?online=maybe", "?capability=", "?include_injected=x", "?to_version=abc"]
    bad3 = []
    for g in gets:
        for q in queries:
            c = get(g + q)
            if c == "ERR" or (isinstance(c, int) and c >= 500):
                bad3.append(f"{g}{q} -> {c}")
    check(f"R3 全部 {len(gets)} 个 GET 接口异常参数无 5xx", not bad3, "; ".join(bad3[:5]) or "0 个 5xx")

    # ---------- R4 关键校验不缺失 ----------
    print("\n=== R4 关键校验(应被拒绝的输入) ===")
    c, r = post_json("/api/migration/plan", {"module_id": "inquiry"})
    check("R4-a 迁移方案缺 target/change 被拒", r.get("ok") is False and c == 400, str(r.get("error"))[:40])
    c, r = post_json("/api/migration/plan", {"module_id": "inquiry", "target_project": "x", "change_desc": ""})
    check("R4-b 迁移方案空 change_desc 被拒", r.get("ok") is False and c == 400, str(r.get("error"))[:40])
    c, r = post_json("/api/migration/compare", {"plan_id": "no-such-plan", "before": "a", "after": "b"})
    check("R4-c 未知 plan_id 的前后对照被拒", r.get("ok") is False and c == 400, str(r.get("error"))[:40])
    c, r = post_json("/api/migration/publish", {"plan_id": "no-such-plan"})
    check("R4-d 未知 plan_id 的发布被拒", r.get("ok") is False and c == 400, str(r.get("error"))[:40])
    c, r = post_json("/api/runtime/inference-record", {"evidence_kind": "bogus"})
    check("R4-e 非法 evidence_kind 被拒", r.get("ok") is False and c == 400, str(r.get("error"))[:40])
    c, r = post_json("/api/runtime/inference-record",
                     {"evidence_kind": "real_target_device", "target_device_verified": False})
    check("R4-f 未验证的目标端推理被拒", r.get("ok") is False and c == 400, str(r.get("error"))[:40])
    c, r = post_json("/api/acceptance/run", {"task_id": "bogus", "evidence_type": "real_hardware", "passed": True})
    check("R4-g 未知验收任务被拒", r.get("ok") is False and c == 400, str(r.get("error"))[:40])
    c, r = post_json("/api/acceptance/run", {"task_id": "normal", "evidence_type": "bogus", "passed": True})
    check("R4-h 非法证据类型被拒", r.get("ok") is False and c == 400, str(r.get("error"))[:40])
    c, r = post_json("/api/usertest/record", {"task_id": "bogus", "participant_type": "companion", "outcome": "success"})
    check("R4-i 未知体验任务被拒", r.get("ok") is False and c == 400, str(r.get("error"))[:40])
    c, r = post_json("/api/chaos/inject", {"sequence": "bogus"})
    check("R4-j 未知异常序列被拒", r.get("ok") is False and c == 400, str(r.get("error"))[:40])

    # ---------- R5 前端静态一致性 ----------
    print("\n=== R5 前端静态一致性(DOM id / CONFIG / Api) ===")
    html = (ROOT / "server" / "templates" / "index.html").read_text(encoding="utf-8")
    ids = set(re.findall(r'id="([^"]+)"', html))
    jsfiles = sorted((ROOT / "server" / "static" / "js").glob("*.js"))
    # 允许模块自己 innerHTML 生成的动态 id
    dynamic = set()
    for f in jsfiles:
        s = f.read_text(encoding="utf-8")
        dynamic |= set(re.findall(r'id="([A-Za-z0-9_-]+)"', s))
    missing = {}
    for f in jsfiles:
        s = f.read_text(encoding="utf-8")
        refs = set(re.findall(r'\$\("([A-Za-z0-9_-]+)"\)', s)) | \
               set(re.findall(r'getElementById\("([A-Za-z0-9_-]+)"\)', s))
        m = sorted(r for r in refs if r not in ids and r not in dynamic)
        if m:
            missing[f.name] = m
    check("R5-a JS 引用的 DOM id 均存在", not missing, str(missing)[:80])

    cfg = (ROOT / "server" / "static" / "js" / "config.js").read_text(encoding="utf-8")
    apicfg = set(re.findall(r'^\s*([a-zA-Z0-9_]+):\s*"/api', cfg, re.M))
    used_cfg = set()
    for f in jsfiles:
        used_cfg |= set(re.findall(r'CONFIG\.api\.([A-Za-z0-9_]+)', f.read_text(encoding="utf-8")))
    check("R5-b CONFIG.api 引用的键均有定义", not (used_cfg - apicfg), str(sorted(used_cfg - apicfg))[:80])

    api_js = (ROOT / "server" / "static" / "js" / "api.js").read_text(encoding="utf-8")
    tail = api_js[api_js.rfind("return {"):]
    names = set(re.findall(r"[A-Za-z0-9_]+", tail))
    calls = set()
    for f in jsfiles:
        if f.name == "api.js":
            continue
        calls |= set(re.findall(r"Api\.([A-Za-z0-9_]+)", f.read_text(encoding="utf-8")))
    check("R5-c 页面调用的 Api 方法均已导出", not (calls - names), str(sorted(calls - names))[:80])

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 64)
    print(f"  结果:{passed}/{total} 项通过")
    print("=" * 64)
    return 0 if passed == total else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
