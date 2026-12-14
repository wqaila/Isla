# 第 13 周验证记录 — 连接目标端推理与联网服务

> 日期:2026-12-14
> 范围:
> - `server/runtime.py`(三层运行位置清单 + 能力表 + 推理接入记录)
> - `server/app.py`(`/api/runtime/map`、`/api/runtime/route`、`/api/runtime/inference-record`)
> - `static/js/runtime_ui.js` + 页面「运行位置与能力」卡片
> 自动脚本:`scripts/verify_week13.py` → **30/30 通过**
> 浏览器:`scripts/verify_week1314_ui.js` → **16/16 通过**

---

## 一、本周问题与实现

**哪些功能在设备端运行,哪些依赖网络,断开外网后还能完成什么?**

核心纪律:**运行位置逐项列明、断网能力明确、目标端推理不冒充。**

1. **三层任务分配**:
   - 设备端(ESP32-S3-EYE):IMU 采集、按需抓拍、命令执行;**不做模型推理**;
   - 近端边缘(本机 Flask + 页面):存储关联、规则推理、视觉基线、询问/偏好状态;
   - 服务器(联网增强):大模型/语音/VLM,本环境未接入。
2. **能力表**:11 项能力各标 `tier`/`needs_network`/`offline_available`/`status`;
   断网可用 9 项,依赖网络 2 项(LLM/VLM)。
3. **能力不可用提示 + 本地操作**:联网能力失效时给"本地基础反馈(nlq_rules + offline_cache)"提示,
   复用第 5~12 周的服务与页面,不重建独立平台。
4. **推理接入记录诚实分类**:`real_target_device`(需真实来源 + 已验证)/ `edge_baseline`/
   `injected`;未验证的 `real_target_device` 直接拒绝,injected 不计入真实目标端验收。

## 二、当堂验证要求的逐项落实

| 任务卡要求 | 实现 | 自动验证 |
|---|---|---|
| 三层任务分配 + 运行位置 | tiers: device/edge/server,各带 where/role/note | W13-1(4 项) |
| 列明运行位置(读取同期目标端记录) | 能力表每项 tier + detail | W13-2(3 项) |
| 关闭外网后本地推理与反馈仍运行 | route(local):视觉基线/规则/询问断网可用 | W13-3(3 项) |
| 区分联网增强与本地基础反馈 | LLM/VLM 断网不可用 + 本地兜底提示 | W13-4、W13-5 |
| 仅电脑推理标近端边缘验证 | 视觉基线 tier=edge、target_device_verified=False | W13-6(5 项) |
| 目标设备验收待补 | target_device_infer 状态 pending_verification | W13-6c/e |
| 不以模拟输出替代端侧验收 | 未验证 real_target_device 被 400 拒绝;injected 不计 | W13-7(5 项) |
| 不预设 LLM/语音/VLM 能跑在微控制器 | vlm_scene detail 明说"不预设" | W13-8d |

## 三、自动验证结果(30/30)

| 分组 | 结果 |
|---|---|
| W13-1 三层清单 | ✅ 设备/边缘/服务器齐全,设备不做推理 |
| W13-2 能力表 | ✅ 11 项,字段齐全,离线/联网清单 |
| W13-3 断网可用 | ✅ 视觉基线/规则/询问偏好本地可用 |
| W13-4 联网依赖 | ✅ LLM/VLM 断网不可用 |
| W13-5 本地兜底 | ✅ 提示本地基础反馈,不重建独立平台 |
| W13-6 近端边缘诚实 | ✅ 视觉基线在边缘、目标端未验证、验收待补 |
| W13-7 注入不冒充 | ✅ 假真实推理被拒、injected 不计真实验收 |
| W13-8 接口完整 | ✅ 服务时间/每层 where-role/未知能力 400 |

复现:`server/.venv/Scripts/python.exe scripts/verify_week13.py`

## 四、能力路由设计

```
能力请求(capability, online)
  ├─ offline_available=True  → route=local(本地执行,反馈运行位置)
  ├─ 需要网络 & 离线        → route=unavailable_local_fallback(本地基础反馈兜底)
  ├─ 需要网络 & 未配置       → route=unavailable_not_configured(提示不可用)
  └─ 需要网络 & 已配置 & 在线 → route=remote
```

推理接入记录:`counts_as_real_device_inference` 只有
`evidence_kind=real_target_device 且 target_device_verified=True` 才为真;
本环境无教师保底目标端模型/接口,真实计数为 0,如实显示"验收待补"。

## 五、需要人工确认 / 待补的部分

1. **目标端真实推理接入**(必补):等端侧课提供教师保底目标端模型与运行接口后,
   用真实来源标识登记 `real_target_device`,才能把"验收待补"改为"已接入"。
2. 页面点「断开外网」核对路由演示:本地视觉/规则仍可用、LLM 提示不可用并兜底。
3. 页面点「登记注入记录」核对它明确标"注入(不计验收)"。
4. 为个人项目明确一个**必须本地可用的交互** —— 迁移作业。

## 六、诚实边界(提交与迁移要求)

- 视觉基线跑在**服务端 Python**(近端边缘验证),不是目标设备推理;
- **目标端真实推理验收待补**,不拿模拟输出替代端侧推理验收;
- 大语言/语音/VLM **不预设**都能在微控制器运行;
- 断开外网后本地基础反馈仍运行,联网增强不可用并明确提示,**不重建一套独立平台**。
