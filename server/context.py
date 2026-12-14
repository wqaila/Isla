# -*- coding: utf-8 -*-
"""第 11 周:根据多源证据组织交互上下文 —— 三层模型与有限规则。

本周问题
--------
系统知道"最近报告的位置"和"当前是否移动"后,应该回答什么、还应询问什么?

三层关系(对照任务卡"原始观测、派生状态、交互决策三层关系")
----------------------------------------------------------
1. **原始观测** raw:来自 sources 模块的三时刻观测(采集/观测/接收),
   不加工、不推断,只带来源与时间。
2. **派生状态** derived:用**有限规则 + 有效时间窗**把观测归约成短期状态
   (如"是否移动""位置新旧""画面可用性"),每条都记录它是**从哪条观测、
   按哪条规则、在什么时间**推出来的。不要求设备端同时采样 ——
   每个来源用自己的时间窗独立判定。
3. **交互决策** decision:根据派生状态决定"已知事实"(可回答的)
   与"待确认信息"(该追问的),并给出可解释的回复文本。

诚实纪律(当堂验证核心,必须逐条守住)
--------------------------------------
- **摄像头遮挡不解释为危险**:occluded 只能说"画面被遮挡/不可用",
  绝不推断"危险""有人""入侵"等场景或安全结论。
- **陈旧坐标不包装成当前位置**:stale 的位置必须说"这是 N 秒前的旧位置,
  不是当前位置";no_fix 时明确"本次无有效解",不拿旧值冒充当前。
- **模型推断与观测明确区分**:视觉基线是"模型推断(启发式,未校准)",
  IMU/网络/GNSS 是"传感器观测";两类证据在输出里分栏,不混为一谈。
- **保留证据来源、更新时间、规则版本**:每条派生状态带 evidence、observed_at、
  rule、RULES_VERSION;冲突/缺失输入进 conflicts/gaps,不臆造结论。
- **不要求同时采样**:时间窗各自独立,窗口外的一律标 stale/未知,不硬凑。
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import sources

RULES_VERSION = "context-rules-v1(有限规则+有效时间窗,未校准)"
MODEL_MARK = "模型推断"
OBS_MARK = "传感器观测"

# 各来源的有效时间窗(ms):窗口外一律视为陈旧/未知,不要求同时采样
WINDOW_MS = {
    "motion": 8_000,     # 运动:8s 内有样本才算"当前"
    "vision": 30_000,    # 视觉:30s(抓拍不是高频)
    "network": 60_000,   # 网络:60s
    "position": 30_000,  # 定位:30s,陈旧即明确标注
}


def _freshness(ev: Optional[dict], window_ms: int, now: int) -> dict:
    """判断一条观测在新旧时间窗内的位置,返回 fresh/stale/missing。"""
    if ev is None:
        return {"level": "missing", "age_ms": None}
    t = ev.get("observed_at_ms") or ev.get("collected_at_ms") or ev.get("received_at_ms")
    age = max(0, now - int(t)) if t else None
    if age is None:
        return {"level": "unknown", "age_ms": None}
    return {"level": "fresh" if age <= window_ms else "stale", "age_ms": age}


def _latest(group_id: str, source: str) -> Optional[dict]:
    """取某来源最新一条原始观测(按接收时间),完整保留 raw 与三时刻。"""
    hist = sources.history(source, group_id, limit=1)
    return hist[0] if hist else None


def _age_cn(age_ms: Optional[int]) -> str:
    if age_ms is None:
        return "时间未知"
    s = age_ms // 1000
    return f"{s} 秒前" if s < 60 else f"{s // 60} 分 {s % 60} 秒前"


def build(group_id: str = "") -> dict:
    """组装三层上下文。返回 raw / derived / decision / meta。"""
    now = int(time.time() * 1000)
    snap = sources.snapshot(group_id)   # 四来源状态(已按 observed 时间算 age)
    st_by = {s["source"]: s for s in snap.get("sources", [])}

    # ---------- 第一层:原始观测(带来源与三时刻,不加工) ----------
    raw = []
    for name in ("motion", "vision", "network", "position"):
        ev = _latest(group_id, name)
        if ev is None:
            continue
        raw.append({
            "source": name,
            "kind": OBS_MARK if name != "vision" else MODEL_MARK,
            "observed_at_ms": ev.get("observed_at_ms"),
            "collected_at_ms": ev.get("collected_at_ms"),
            "received_at_ms": ev.get("received_at_ms"),
            "backfill": ev.get("backfill", False),
            "status": ev.get("status"),
            "raw": ev.get("raw"),
            "evidence": f"{name} 观测 event={ev.get('event_id')}",
        })

    # ---------- 第二层:派生状态(有限规则 + 独立时间窗) ----------
    derived: List[dict] = []

    # (1) 运动状态:最近一条 motion 的模长是否接近 1g、是否在新窗口内。
    m = st_by.get("motion", {})
    mf = _freshness(_latest(group_id, "motion"), WINDOW_MS["motion"], now)
    mraw = (_latest(group_id, "motion") or {}).get("raw") or {}
    mag = None
    try:
        ax, ay, az = (mraw.get("acc_x_g"), mraw.get("acc_y_g"), mraw.get("acc_z_g"))
        if None not in (ax, ay, az):
            mag = round((float(ax) ** 2 + float(ay) ** 2 + float(az) ** 2) ** 0.5, 3)
    except (TypeError, ValueError):
        mag = None
    if mf["level"] == "missing":
        m_state, m_text, m_rule = "unknown", "没有运动观测,无法判断是否在移动", "no-motion-evidence"
    elif mf["level"] == "stale":
        m_state, m_text, m_rule = "stale", f"最近的运动观测在 {_age_cn(mf['age_ms'])},不是当前状态", "motion-window-8s"
    elif mag is not None and 0.8 <= mag <= 1.2:
        m_state, m_text, m_rule = "still", "依据最近的传感器观测,设备静止或近似静止", "motion-mag≈1g"
    elif mag is not None:
        m_state, m_text, m_rule = "moving", f"依据最近的传感器观测,合加速度 {mag}g,设备在移动或受扰", "motion-mag≠1g"
    else:
        m_state, m_text, m_rule = "unknown", "运动观测缺少三轴数据,无法判断", "motion-missing-axes"
    derived.append({
        "name": "当前是否移动", "state": m_state, "text": m_text, "kind": OBS_MARK,
        "rule": m_rule, "rules_version": RULES_VERSION,
        "evidence": (f"motion 观测,模长 {mag}g" if mag is not None else "motion 观测(无三轴)"),
        "observed_at_ms": mf.get("age_ms") is not None and now - mf["age_ms"] or None,
        "freshness": mf["level"], "age_ms": mf.get("age_ms"),
    })

    # (2) 位置状态:严格区分"最近报告的位置""陈旧坐标""本次无解"。
    p = st_by.get("position", {})
    pf = _freshness(_latest(group_id, "position"), WINDOW_MS["position"], now)
    p_ev = _latest(group_id, "position") or {}
    praw = p_ev.get("raw") or {}
    has_coord = any(k in praw for k in ("lat", "lon", "latitude", "longitude"))
    # 冲突检测需要知道"是否存在任意带坐标的历史观测"(可能是上一条旧位置),
    # 而不只是最新 no_fix 那条的 raw。
    coord_events = [e for e in sources.history("position", group_id, 20)
                    if any(k in (e.get("raw") or {}) for k in ("lat", "lon", "latitude", "longitude"))]
    has_cached_coord = bool(coord_events)
    has_observation = p_ev.get("event_id") is not None
    # 有观测(含教学回放)就按观测判;只有完全没有观测时才用"无硬件"标注。
    # 第 10 周 position.available=False 是硬件事实,但任务卡允许"带来源的回放"教学,
    # 有回放证据时不能仍写"无硬件"而忽略真实存在的观测。
    if not has_observation and not p.get("available"):
        p_state, p_text, p_rule = "no_hardware", "本板没有定位硬件,无法给出位置 —— 不补造坐标", "no-gnss-hardware"
    elif p.get("status") == "failed":
        # 本次无解:即使有旧坐标,也不包装成当前位置。
        p_state = "no_fix"
        p_text = "本次定位没有有效解(GNSS no_fix),不等于设备故障;不补造当前位置"
        p_rule = "gnss-no-fix-not-failure"
    elif pf["level"] == "missing":
        p_state, p_text, p_rule = "unknown", "没有任何位置观测,当前位置未知", "no-position-evidence"
    elif pf["level"] == "stale" or p.get("status") == "stale":
        # 陈旧坐标:明确"不是当前位置"。
        coord = f"({praw.get('lat')}, {praw.get('lon')})" if has_coord else "(有旧观测,无坐标)"
        p_state = "stale"
        p_text = f"有一条 {_age_cn(pf['age_ms'])} 的旧位置 {coord},按原观测时间解释,不是当前位置"
        p_rule = "stale-not-current"
    else:
        coord = f"({praw.get('lat')}, {praw.get('lon')})" if has_coord else "(观测无坐标)"
        replay_note = " [回放/补传样例,非本机 GNSS 实测]" if p_ev.get("backfill") or not p.get("available") else ""
        p_state = "reported"
        p_text = f"最近报告的位置 {coord}({_age_cn(pf['age_ms'])}),是观测不是当前位置{replay_note}"
        p_rule = "position-as-observation"
    derived.append({
        "name": "最近报告的位置", "state": p_state, "text": p_text, "kind": OBS_MARK,
        "rule": p_rule, "rules_version": RULES_VERSION,
        "evidence": (f"position {p.get('status_cn')},观测于 {_age_cn(pf.get('age_ms'))}"
                     if pf.get("age_ms") is not None else f"position {p.get('status_cn')}"),
        "observed_at_ms": p_ev.get("observed_at_ms"),
        "freshness": pf["level"], "age_ms": pf.get("age_ms"),
    })

    # (3) 画面可用性:视觉是"模型推断",必须标注,且遮挡≠危险。
    v = st_by.get("vision", {})
    vf = _freshness(_latest(group_id, "vision"), WINDOW_MS["vision"], now)
    vraw = (_latest(group_id, "vision") or {}).get("raw") or {}
    vlabel = vraw.get("label")
    if vf["level"] == "missing":
        v_state, v_text = "unknown", "没有视觉观测,无法判断画面"
    elif vlabel in ("occluded", "dark", "unknown") or v.get("status") in ("failed", "no_fix"):
        # 当堂验证:遮挡绝不解释为危险。
        v_state = "occluded"
        v_text = (f"模型推断:画面可能为遮挡/不可用(标签 {vlabel}),这是画面可用性判断,"
                  "不代表危险或场景事件;置信度未校准、不是准确率")
    elif vlabel == "bright":
        v_state, v_text = "degraded", "模型推断:画面过曝,细节可能丢失;不代表危险"
    else:
        v_state, v_text = "usable", f"模型推断:画面可用(标签 {vlabel}),置信度未校准、不是准确率"
    derived.append({
        "name": "画面可用性", "state": v_state, "text": v_text, "kind": MODEL_MARK,
        "rule": "vision-usability-only-no-scene", "rules_version": RULES_VERSION,
        "evidence": (f"vision 基线标签 {vlabel},confidence {vraw.get('confidence')}"
                     + (" [回放,不计真实证据]" if vraw.get("source") == "replay" else "")),
        "observed_at_ms": vraw.get("observed_at_ms"),
        "freshness": vf["level"], "age_ms": vf.get("age_ms"),
        "model_version": "baseline-v1(启发式,未校准)",
    })

    # ---------- 第三层:交互决策(已知事实 + 待确认信息) ----------
    known: List[dict] = []
    pending: List[dict] = []
    conflicts: List[dict] = []
    gaps: List[dict] = []

    for d in derived:
        # 已知事实:只把 fresh/reported/still/moving/usable 等有证据的列为可知,
        # 且照抄派生文本(已含"观测/推断"标注),不升级语义。
        if d["state"] in ("still", "moving", "reported", "usable"):
            known.append({"text": d["text"], "source": d["name"], "kind": d["kind"],
                          "evidence": d["evidence"], "rules_version": d["rules_version"]})
        elif d["state"] in ("stale", "no_fix", "occluded", "degraded", "unknown", "no_hardware"):
            pending.append({"text": d["text"], "source": d["name"], "kind": d["kind"],
                            "reason": d["state"], "rules_version": d["rules_version"]})
        if d["freshness"] in ("missing", "stale", "unknown"):
            gaps.append({"source": d["name"], "reason": d["freshness"], "age_ms": d.get("age_ms")})

    # 冲突:本次无解但存在旧坐标 → 明确冲突,不覆盖、不合并。
    p_state = next((d["state"] for d in derived if d["name"] == "最近报告的位置"), "unknown")
    if p_state == "no_fix" and has_cached_coord:
        conflicts.append({
            "type": "no_fix_with_cached_position",
            "text": "本次定位无有效解,但存在旧坐标:两者冲突,旧坐标保留为待确认,不作为当前位置",
        })
    # 冲突:画面遮挡与"设备移动"共存时,不做"靠近/危险"推断。
    if any(d["state"] == "occluded" for d in derived) and any(d["state"] == "moving" for d in derived):
        conflicts.append({
            "type": "occluded_with_motion",
            "text": "画面遮挡与运动同时存在:不做场景或安全推断,仅保留两条独立证据",
        })

    answer_parts = [k["text"] for k in known]
    ask_parts = [p["text"] for p in pending]
    answer = "；".join(answer_parts) if answer_parts else "目前没有可确认的已知事实。"
    followup = ("还需要确认:" + "；".join(ask_parts)) if ask_parts else "暂无需要追问的信息。"

    return {
        "ok": True,
        "group_id": group_id,
        "server_time_ms": now,
        "rules_version": RULES_VERSION,
        "window_ms": WINDOW_MS,
        "raw": raw,
        "derived": derived,
        "decision": {
            "known": known, "pending": pending,
            "conflicts": conflicts, "gaps": gaps,
            "answer": answer, "followup": followup,
        },
        "honest_note": ("原始观测带三时刻;派生状态是有限规则结果;交互决策区分可知与待确认。"
                        "画面遮挡不等于危险,陈旧坐标不等于当前位置,模型推断不等于传感器观测。"),
    }


def explain(group_id: str = "") -> dict:
    """把上下文压成一句可解释回复(供 NLQ / 播报复用)。"""
    c = build(group_id)
    d = c["decision"]
    text = f"已知:{d['answer']}。{d['followup']}"
    if d["conflicts"]:
        text += " 检测到冲突:" + "；".join(x["text"] for x in d["conflicts"])
    text += " (规则版本 " + RULES_VERSION + ")"
    return {"ok": True, "text": text, "context": c}


if __name__ == "__main__":
    print("rules:", RULES_VERSION)
    print("windows:", WINDOW_MS)
    c = build("")
    print("derived:", [(d["name"], d["state"]) for d in c["derived"]])
    print("answer:", c["decision"]["answer"])
    print("followup:", c["decision"]["followup"])
