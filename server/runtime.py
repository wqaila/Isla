# -*- coding: utf-8 -*-
"""第 13 周:连接目标端推理与联网服务 —— 运行位置清单与能力路由。

本周问题
--------
哪些功能在设备端运行,哪些依赖网络,断开外网后还能完成什么?

设计原则(对照任务卡)
--------------------
1. **三层任务分配**:设备端 / 近端边缘主机(本机电脑)/ 服务器(云端),
   每项功能标明确切运行位置,不笼统说"系统运行"。
2. **本地/联网能力表**:每项能力标 `tier`(device/edge/server)、
   `needs_network`、`offline_available`、当前 `status`,断开外网后本地基础反馈仍可用。
3. **推理运行位置诚实声明**(当堂验证核心):
   - 当前视觉基线跑在**服务端 Python 进程**(`vision.py`,启发式,未校准);
   - 这是**近端边缘验证**,不是目标设备推理验收 —— 明确 `target_device_verified=False`;
   - 大语言/语音/VLM **不预设**都能在微控制器运行,标注为"服务依赖,设备端不运行";
   - 不拿模拟输出冒充端侧推理验收;只有带真实来源标识的记录才算"目标端真实推理"。
4. **能力不可用提示 + 本地操作**:联网能力失效时给本地基础反馈,不重建独立平台,
   复用第 5~12 周的服务与页面。

诚实边界(任务卡反复强调)
--------------------------
- **目标设备验收待补**:本环境没有教师保底目标端模型/运行接口,不能声称设备端推理通过。
- **不以模拟输出替代端侧推理验收**:injected(注入)记录只用于界面/路由测试,
  明确 `evidence_kind=injected`,不计入真实推理记录。
- 断网时明确哪些还能用(本地视觉基线 + 本地规则 + 已缓存状态),哪些不能用(联网语言增强)。
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import vision

# 三层运行位置
TIERS = {
    "device": {
        "name": "设备端",
        "where": "ESP32-S3-EYE 开发板(板载 OV2640 摄像头 + QMA7981 加速度计)",
        "role": "采集 IMU / 按需抓拍 JPEG / WiFi 上传 / 执行下发的任务命令",
        "note": "本板不做模型推理(无目标端模型/运行包);有本地 LCD 与按键物理反馈",
    },
    "edge": {
        "name": "近端边缘主机",
        "where": "本机电脑(Flask 服务 0.0.0.0:8000 + 浏览器页面)",
        "role": "存储关联 / 规则推理 / 视觉基线 / 询问与偏好状态 / 页面交互",
        "note": "当前视觉基线跑在这里 —— 属近端边缘验证,不是目标设备验收",
    },
    "server": {
        "name": "服务器(联网增强)",
        "where": "外部大模型 / 语音 / VLM 服务(若配置)",
        "role": "可选的联网语言增强(本环境未接入)",
        "note": "不预设能在微控制器运行;断网时不可用,由本地基础反馈兜底",
    },
}

# 能力表:每项标注运行层、是否依赖网络、断网是否可用
CAPABILITIES = [
    {
        "id": "imu_collect", "name": "IMU 采集", "tier": "device",
        "needs_network": False, "offline_available": True, "status": "available",
        "detail": "QMA7981 板端采集,本地 LCD 可显示;上传才需要网络",
    },
    {
        "id": "camera_capture", "name": "按需抓拍", "tier": "device",
        "needs_network": False, "offline_available": True, "status": "available",
        "detail": "OV2640 板端抓 JPEG;上传到服务端才需要网络",
    },
    {
        "id": "vision_baseline", "name": "视觉基线判定", "tier": "edge",
        "needs_network": False, "offline_available": True, "status": "available",
        "detail": f"服务端 Python 启发式({vision.MODEL_VERSION}),未校准;近端边缘验证,非设备端推理",
        "target_device_verified": False,
    },
    {
        "id": "nlq_rules", "name": "自然语言规则解析", "tier": "edge",
        "needs_network": False, "offline_available": True, "status": "available",
        "detail": "server/nlq.py 纯规则,不调用大模型 API,断网可用",
    },
    {
        "id": "inquiry_prefs", "name": "主动询问与偏好", "tier": "edge",
        "needs_network": False, "offline_available": True, "status": "available",
        "detail": "第 9/12 周状态机,规则式,断网可用(远端未收到的操作按第14周补传)",
    },
    {
        "id": "offline_cache", "name": "离线缓存与补传", "tier": "edge",
        "needs_network": False, "offline_available": True, "status": "available",
        "detail": "第 14 周本地缓存队列,断网时本地确认、恢复后补传",
    },
    {
        "id": "asr_offline", "name": "离线语音识别", "tier": "edge",
        "needs_network": False, "offline_available": True, "status": "available",
        "detail": "Vosk 本地模型(~40MB,服务器进程内);真人麦克风听感需人工确认",
    },
    {
        "id": "tts", "name": "语音播报", "tier": "edge",
        "needs_network": False, "offline_available": True, "status": "available",
        "detail": "pyttsx3 本地 TTS,断网可用;音色听感需人工确认",
    },
    {
        "id": "llm_enhance", "name": "大模型语言增强", "tier": "server",
        "needs_network": True, "offline_available": False, "status": "not_configured",
        "detail": "本环境未接入外部 LLM;断网不可用,由本地规则解析兜底(不重建独立平台)",
    },
    {
        "id": "vlm_scene", "name": "VLM 场景理解", "tier": "server",
        "needs_network": True, "offline_available": False, "status": "not_configured",
        "detail": "未接入;且不预设能在微控制器运行。本地只做可用性/遮挡,不推断场景",
    },
    {
        "id": "target_device_infer", "name": "目标端模型推理", "tier": "device",
        "needs_network": False, "offline_available": True, "status": "pending_verification",
        "detail": "本环境无教师保底目标端模型/运行接口;目标设备验收待补,不拿模拟输出替代",
        "target_device_verified": False,
    },
]

_inference_records: List[dict] = []


def capability_map() -> dict:
    """三层运行位置清单 + 能力表 + 断网可用性。"""
    offline_ok = [c for c in CAPABILITIES if c["offline_available"]]
    net_only = [c for c in CAPABILITIES if c["needs_network"]]
    return {
        "ok": True,
        "tiers": TIERS,
        "capabilities": CAPABILITIES,
        "offline_available": [c["id"] for c in offline_ok],
        "network_dependent": [c["id"] for c in net_only],
        "honest_note": (
            "视觉基线跑在服务端 Python(近端边缘验证),不是目标设备推理;"
            "目标端真实推理验收待补;大模型/语音/VLM 不预设能在微控制器运行;"
            "断网时本地基础反馈仍可用,联网增强不可用。"
        ),
        "server_time_ms": int(time.time() * 1000),
    }


def route(capability_id: str, online: bool) -> dict:
    """能力路由:给定能力在网络状态下该走本地还是提示不可用。"""
    cap = next((c for c in CAPABILITIES if c["id"] == capability_id), None)
    if not cap:
        return {"ok": False, "error": f"unknown capability: {capability_id}"}
    if cap["offline_available"]:
        return {
            "ok": True, "capability": cap, "route": "local",
            "answer": f"「{cap['name']}」本地可用(运行于{TIERS[cap['tier']]['name']}),断网也能完成。",
        }
    if not online:
        return {
            "ok": True, "capability": cap, "route": "unavailable_local_fallback",
            "answer": (f"「{cap['name']}」依赖网络且当前离线,无法使用;"
                       "已切到本地基础反馈(规则解析/已缓存状态),不重建独立平台。"),
            "local_fallback": "nlq_rules + offline_cache",
        }
    if cap["status"] == "not_configured":
        return {
            "ok": True, "capability": cap, "route": "unavailable_not_configured",
            "answer": f"「{cap['name']}」未配置服务,当前不可用;本地基础反馈仍在工作。",
        }
    return {"ok": True, "capability": cap, "route": "remote",
            "answer": f"「{cap['name']}」走联网服务。"}


def record_inference(*, capability_id: str = "target_device_infer",
                     evidence_kind: str = "injected", tier: str = "device",
                     detail: str = "", target_device_verified: bool = False) -> dict:
    """登记一条推理接入记录。

    evidence_kind:
      - `real_target_device`: 真实目标端推理(需真实来源标识,默认不接受注入)
      - `edge_baseline`: 近端边缘基线(服务端 Python)
      - `injected`: 界面/路由测试注入,**不计入真实推理验收**
    """
    if evidence_kind not in ("real_target_device", "edge_baseline", "injected"):
        return {"ok": False,
                "error": f"invalid evidence_kind: {evidence_kind}(只接受 real_target_device/edge_baseline/injected)"}
    if evidence_kind == "real_target_device" and not target_device_verified:
        # 不拿未验证的注入冒充目标端真实推理
        return {"ok": False,
                "error": "real_target_device 需要 target_device_verified=True 与真实来源标识;不以模拟输出替代端侧验收"}
    rec = {
        "record_id": f"infer-{int(time.time()*1000)}-{len(_inference_records)+1}",
        "capability_id": capability_id,
        "evidence_kind": evidence_kind,
        "tier": tier,
        "target_device_verified": bool(target_device_verified),
        "detail": detail,
        "at_ms": int(time.time() * 1000),
        "counts_as_real_device_inference": (evidence_kind == "real_target_device" and target_device_verified),
    }
    _inference_records.append(rec)
    return {"ok": True, "record": rec}


def inference_records(include_injected: bool = True, limit: int = 20) -> dict:
    items = list(_inference_records)
    if not include_injected:
        items = [r for r in items if r["counts_as_real_device_inference"]]
    items = items[-limit:]
    real = [r for r in items if r["counts_as_real_device_inference"]]
    return {
        "ok": True, "records": items[::-1], "count": len(items),
        "real_target_device_count": len(real),
        "note": ("目标端真实推理验收待补" if not real else
                 "已有真实目标端推理接入记录"),
    }


if __name__ == "__main__":
    m = capability_map()
    print("tiers:", list(m["tiers"]))
    print("offline:", m["offline_available"])
    print("net-only:", m["network_dependent"])
    print("LLL offline route:", route("llm_enhance", False)["answer"])
