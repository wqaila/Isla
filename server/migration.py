# -*- coding: utf-8 -*-
"""第 17 周:完成改进与个人项目迁移 —— 可复用模块、迁移方案与前后对照。

本周问题
--------
本学期借助智能体自行开发的交互系统中,哪些模块能用于个人项目,
自己能否解释并修改?

设计原则(对照任务卡)
--------------------
1. **可复用模块清单**:每个模块说明 输入 / 状态 / 输出 / 一个失败处理,
   让个人能解释并独立完成一处小修改。
2. **迁移方案**:只要求**一个可运行模块**,不要求另做完整产品;
   记录外部依赖与个人补验清单。
3. **修改前后对照 + 回归记录 + 发布索引**:基于证据的修改,
   前后对照留证;共享包可复用,个人修改与验证单独留证。
4. **硬件暂缺时用参考接口**:明确标注"仍待实物验证"的部分。

诚实边界
--------
- 迁移只要求一个可运行模块,不虚报"完整产品迁移完成";
- 硬件暂缺时用参考接口完成迁移,明确仍待实物验证,不宣称实物能力达成。
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from threading import RLock
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent
MIGRATION_FILE = BASE_DIR / "migration.json"

# 可复用模块清单(每个:输入/状态/输出/失败处理/依赖)
MODULES = {
    "inquiry": {
        "name": "主动询问闭环", "file": "server/inquiry.py",
        "input": "视觉判定不可用事件(或手动触发)",
        "state": "pending→asking→confirmed/ignored/expired/resolved",
        "output": "是否重拍任务 + 询问状态",
        "failure": "重复触发被抑制;迟到响应标 late_response 不触发动作",
        "dependency": "无外部服务,纯规则", "hardware_required": False,
    },
    "preferences": {
        "name": "提醒偏好", "file": "server/preferences.py",
        "input": "用户反馈(confirm/correct/ignore/later/reset)",
        "state": "偏好版本 + 冷却 + event_key 去重",
        "output": "是否提醒 + 版本历史",
        "failure": "同一事件重放不重复;冷却期不打扰",
        "dependency": "无外部服务", "hardware_required": False,
    },
    "offline": {
        "name": "离线队列", "file": "server/offline.py",
        "input": "本地入队(观测/控制命令)",
        "state": "local_saved→pending→sent→received + failed/expired/dropped",
        "output": "本地已保存/远端已收双重状态",
        "failure": "队列满明确告警;控制命令过期不补传",
        "dependency": "无外部服务", "hardware_required": False,
    },
    "context": {
        "name": "证据上下文", "file": "server/context.py",
        "input": "多源观测(sources)",
        "state": "原始观测/派生状态/交互决策三层",
        "output": "已知事实 + 待确认追问",
        "failure": "缺失/冲突如实记录,不臆造;陈旧坐标不当当前位置",
        "dependency": "依赖 sources", "hardware_required": False,
    },
    "runtime": {
        "name": "运行位置与能力路由", "file": "server/runtime.py",
        "input": "能力请求 + 在线状态",
        "state": "设备/边缘/服务器三层 + 能力表",
        "output": "本地执行 / 本地兜底 / 不可用",
        "failure": "联网能力断网给本地兜底,不重建平台",
        "dependency": "无外部服务", "hardware_required": False,
    },
}

_lock = RLock()
_state = {"plans": [], "compares": [], "published": []}


def _persist() -> None:
    try:
        with _lock:
            data = dict(_state)
        MIGRATION_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"[migration] persist failed: {e}")


def load() -> None:
    global _state
    if not MIGRATION_FILE.exists():
        return
    try:
        _state = json.loads(MIGRATION_FILE.read_text(encoding="utf-8"))
        _state.setdefault("plans", []); _state.setdefault("compares", [])
        _state.setdefault("published", [])
        print(f"[migration] loaded {len(_state['plans'])} plans")
    except Exception as e:
        print(f"[migration] load failed: {e}")


def modules() -> dict:
    return {"ok": True, "modules": MODULES,
            "note": "每个模块标输入/状态/输出/失败处理;迁移只要求一个可运行模块"}


def add_plan(*, module_id: str, target_project: str, change_desc: str,
             external_deps: str = "", pending_verify: str = "",
             hardware_available: bool = True) -> dict:
    """登记一个迁移方案。硬件暂缺时明确标注待实物验证。"""
    if module_id not in MODULES:
        return {"ok": False, "error": f"unknown module: {module_id}"}
    if not target_project.strip():
        return {"ok": False, "error": "target_project 不能为空(要迁移到哪个项目)"}
    if not change_desc.strip():
        return {"ok": False, "error": "change_desc 不能为空(要改什么)"}
    now = int(time.time() * 1000)
    plan = {
        "plan_id": f"mig-{now}-{uuid.uuid4().hex[:6]}",
        "module_id": module_id, "module_name": MODULES[module_id]["name"],
        "target_project": target_project,
        "change_desc": change_desc,
        "external_deps": external_deps,
        "pending_verify": (pending_verify if hardware_available else
                           (pending_verify + " [硬件暂缺:用参考接口完成,仍待实物验证]").strip()),
        "hardware_available": bool(hardware_available),
        "created_at_ms": now,
        "scope_note": "只迁移一个可运行模块,不要求另做完整产品",
    }
    with _lock:
        # 幂等:同一模块+同一目标项目+同一改动说明的重复登记复用已有方案,
        # 避免重复运行验证脚本把索引越堆越乱。
        for old in _state["plans"]:
            if (old.get("module_id") == module_id
                    and old.get("target_project") == target_project
                    and old.get("change_desc") == change_desc
                    and old.get("hardware_available") == plan["hardware_available"]
                    and old.get("pending_verify") == plan["pending_verify"]):
                return {"ok": True, "plan": dict(old), "reused": True,
                        "answer": "该迁移方案已登记过,复用已有记录(幂等,不重复新增)。"}
        _state["plans"].append(plan)
    _persist()
    return {"ok": True, "plan": plan,
            "answer": ("已登记迁移方案(硬件可用,可现场验证)。" if hardware_available else
                       "已登记迁移方案(硬件暂缺,用参考接口完成迁移,实物验证待补)。")}


def add_compare(*, plan_id: str, before: str, after: str,
                evidence: str = "", regression: str = "") -> dict:
    """记录一项修改的前后对照 + 回归。"""
    with _lock:
        if not any(p.get("plan_id") == plan_id for p in _state["plans"]):
            return {"ok": False, "error": f"unknown plan_id: {plan_id}"}
    if not before.strip() or not after.strip():
        return {"ok": False, "error": "before/after 不能为空(要记录改了什么)"}
    now = int(time.time() * 1000)
    cmp = {
        "compare_id": f"cmp-{now}-{uuid.uuid4().hex[:6]}",
        "plan_id": plan_id, "before": before, "after": after,
        "evidence": evidence, "regression": regression, "at_ms": now,
    }
    with _lock:
        for old in _state["compares"]:
            if (old.get("plan_id") == plan_id and old.get("before") == before
                    and old.get("after") == after and old.get("regression") == regression):
                return {"ok": True, "compare": dict(old), "reused": True,
                        "answer": "该前后对照已记录过,复用已有记录(幂等)。"}
        _state["compares"].append(cmp)
    _persist()
    return {"ok": True, "compare": cmp, "answer": "已记录修改前后对照与回归。"}


def publish(*, plan_id: str, index_note: str = "") -> dict:
    """登记到发布索引(发布候选)。"""
    with _lock:
        if not any(p.get("plan_id") == plan_id for p in _state["plans"]):
            return {"ok": False, "error": f"unknown plan_id: {plan_id}"}
    now = int(time.time() * 1000)
    pub = {"publish_id": f"pub-{now}-{uuid.uuid4().hex[:6]}",
           "plan_id": plan_id, "index_note": index_note, "at_ms": now}
    with _lock:
        for old in _state["published"]:
            if old.get("plan_id") == plan_id:
                return {"ok": True, "published": dict(old), "reused": True,
                        "answer": "该方案已在发布索引中(幂等)。"}
        _state["published"].append(pub)
    _persist()
    return {"ok": True, "published": pub, "answer": "已加入发布索引。"}


def index() -> dict:
    with _lock:
        plans = list(_state["plans"])
        compares = list(_state["compares"])
        published = list(_state["published"])
    by_plan = {}
    for c in compares:
        by_plan.setdefault(c["plan_id"], []).append(c)
    items = []
    for p in plans:
        items.append({
            **p,
            "compares": by_plan.get(p["plan_id"], []),
            "published": any(pb["plan_id"] == p["plan_id"] for pb in published),
        })
    return {
        "ok": True, "items": items,
        "plans": len(plans), "compares": len(compares), "published": len(published),
        "pending_verify": [p["pending_verify"] for p in plans if p.get("pending_verify")],
        "note": "迁移只要求一个可运行模块;个人修改与验证单独留证;硬件暂缺项明确待实物验证",
    }


if __name__ == "__main__":
    load()
    print("modules:", list(MODULES))
    r = add_plan(module_id="inquiry", target_project="个人项目X",
                 change_desc="替换视觉判定为个人场景标签", hardware_available=False)
    print(r["answer"])
    print("index:", index()["plans"])
