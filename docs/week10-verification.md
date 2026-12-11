# 第 10 周验证记录 — 区分传感器观测与当前状态

> 日期:2026-12-11
> 范围:
> - `server/sources.py`(多源状态模型:采集/观测/接收三时刻 + 四种状态)
> - `server/app.py`(`/api/sources`、`/api/source/event`、`/api/source/history`,
>   `/api/data` 自动记运动/网络、`/api/image` 自动记视觉)
> - `static/js/sources.js` + 页面「多源状态」卡片
> 自动脚本:`scripts/verify_week10.py` → **30/30 通过**

---

## 一、本周问题与实现

**定位、运动和 network 信息不是同时到达,怎样避免把旧数据当成当前状态?**

核心纪律:**三种时间分开记、四种状态分开判、来源之间不互相覆盖、没有证据不补造位置。**

1. **三种时间**:
   - `collected_at_ms` 采集时间(传感源采到样本);
   - `observed_at_ms` 观测时间(现象发生的时刻,补传时尤其重要);
   - `received_at_ms` 接收时间(服务端真正收到)。
   不要求三者相等,也不要求同一时刻采样。
2. **四种状态**:`not_attempted`(未尝试)/ `failed`(失败)/ `ok`(成功)/ `stale`(陈旧)。
   年龄按观测时间算,超过 `stale_ms`(默认 10s)判陈旧。
3. **来源独立**:motion(运动)、vision(视觉)、network(网络)、position(定位)
   各自独立判定。网络在线但位置未更新 → network=ok、position=stale,互不覆盖。
4. **补传按原观测时间**:`backfill=True` 的旧观测带过去的 `observed_at_ms`,
   年龄按它算(不是按到达时间),原始观测完整保留。
5. **缺失源明确标注**:本板无 GNSS 硬件,position 默认 `not_attempted` +
   `available=False` + 提示"没有定位硬件,无法给出位置 —— 不补造坐标"。
6. **GNSS no_fix ≠ 设备故障**:`no_fix` 记为 `failed`,但文案明说"本次没有有效解,
   不等于设备故障;保留上一次观测,不补造位置"。

## 二、当堂验证要求的逐项落实

| 任务卡要求 | 实现 | 自动验证 |
|---|---|---|
| 逐项增加已验证的传感源 | motion/vision/network 自动记录;position 明确缺失 | W10-2、W10-3 |
| 独立采集/观测/接收时间 | 三字段独立保存与显示 | W10-1、W10-8 |
| 区分未尝试/失败/成功/陈旧 | 四态判定 | W10-2(4 项) |
| 不要求同一时刻采样 | 三时刻不同也正常,状态按观测时间算 | W10-8(2 项) |
| 各来源独立状态与数据年龄 | snapshot 逐源计算,页面表格分列 | W10-7(3 项) |
| 有旧位置但本次 no_fix | no_fix 置 failed,旧观测留在 history 为 stale | W10-5(3 项)、W10-6 |
| 网络在线但位置未更新 | network=ok 与 position=stale 并存 | W10-7 |
| 补传数据按原观测时间解释 | backfill + observed_at_ms,age≈600s | W10-4(4 项) |
| GNSS 无有效解不写成设备故障 | status_cn="失败(无有效解)" + prompt 明说 | W10-6(4 项) |
| 无证据不补造位置 | 缺失源 raw=None、prompt 明说不补造 | W10-3(4 项) |
| 保留原始观测 | `/api/source/history` 完整保留每次事件 | W10-5 |
| 缺失源明确标注 | available=False + 无硬件提示 | W10-3b |

## 三、自动验证结果(30/30)

| 分组 | 结果 |
|---|---|
| W10-1 三时刻分离 | ✅ collected/observed/received 独立保留且可不同 |
| W10-2 四种状态 | ✅ ok/stale/failed/not_attempted 全部可复现 |
| W10-3 缺失源 | ✅ position 未尝试、available=False、不补造坐标、raw 空 |
| W10-4 补传 | ✅ 10 分钟前补传判 stale,age≈600s,按观测时间解释 |
| W10-5 原始观测 | ✅ no_fix 后历史仍有两条,旧观测未被覆盖 |
| W10-6 no_fix | ✅ failed + "无有效解" + "不等于设备故障" + "不补造" |
| W10-7 来源独立 | ✅ network=ok / position=stale 并存,互不覆盖 |
| W10-8 不要求同时刻 | ✅ 采集≠观测≠接收仍正常,状态按观测时间算 |
| W10-9 无效输入 | ✅ 未知来源/非法状态返回 400 |

复现:`server/.venv/Scripts/python.exe scripts/verify_week10.py`(每次唯一分组,可重复运行)

## 四、状态判定规则

```
无事件                       → not_attempted(未尝试)
status=not_attempted         → not_attempted
status=failed / no_fix       → failed(失败;no_fix 明说"不等于设备故障")
status=ok 且 age >= stale_ms → stale(陈旧,不是当前状态)
status=ok 且 age <  stale_ms → ok(成功且新鲜)
```

年龄 `age = now - (observed_at_ms ?? collected_at_ms ?? received_at_ms)`,
即**优先按观测时间**,这正是"补传按原观测时间解释"的实现基础。

## 五、需要人工确认的部分

1. **多源状态页**:页面「多源状态」卡片查看四来源表格,核对三时刻分列与数据年龄。
2. **案例对照**:点「补传旧位置(10分钟前)」→ position 变陈旧;点「记录一次 no_fix」
   → position 变失败(无有效解),而 network 仍在线 —— 对照两种案例。
3. **时间处理测试**:观察补传行的"观测时间"是 10 分钟前、"接收时间"是现在,
   用户提示写"不是当前状态;按原观测时间解释"。
4. **现场复验已有真实源**:motion(IMU)与 network(WiFi RSSI)是真实板子数据,
   已在页面上随实时上报自动更新;position 无硬件,用脱敏回放完成时序教学。

## 六、诚实边界(提交与迁移要求)

- **无证据不补造位置**:没有任何 position 观测时,状态为"未尝试/无硬件",
  页面不显示任何猜测坐标。
- **GNSS 无解不等于故障**:no_fix 只表示"本次没解出位置",可能是遮挡/室内,
  不写成"设备故障"。
- **补传按观测时间**:补传数据不会因为它"刚到达"就被当成当前状态。
- **缺失源明确标注**:不假定全部硬件上线;本板没有 GNSS,如实标注。
