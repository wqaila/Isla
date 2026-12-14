# 第 14 周验证记录 — 断网时明确告知,恢复后正确补传

> 日期:2026-12-14
> 范围:
> - `server/offline.py`(离线队列 + 状态机 + 原始/补传时间分离)
> - `server/app.py`(`/api/offline/queue|enqueue|flush|ack|fail|event`)
> - `static/js/offline_ui.js` + 页面「离线/恢复状态」卡片
> 自动脚本:`scripts/verify_week14.py` → **30/30 通过**
> 浏览器:`scripts/verify_week1314_ui.js` → **16/16 通过**

---

## 一、本周问题与实现

**没有网络时,用户怎样知道操作已在本地记录、远端还未收到?**

核心纪律:**本地已保存 ≠ 远端已收,两种状态分开显示;旧数据不冒充实时;丢失不静默隐藏。**

1. **五状态机**:`local_saved → pending → sent → received`,另有 `failed`/`expired`/`dropped`。
   - 断网入队只到 `local_saved`,明确告知"远端尚未接收,恢复后补传";
   - 恢复后 flush 只到 `sent`(本机发出),**`received` 必须由真实 ack** 确认,不自动升级。
2. **双时间**:`original_at_ms`(原始观测)与 `replayed_at_ms`(补传)分列显示,
   `received_at_ms` 单独字段;补传消息明确标"补传",不冒充实时。
3. **队列满 / 丢失不静默隐藏**:enqueue 超容量时丢弃最旧观测、写 `dropped` 记录并入
   `queue_status` 展示与计数;最旧是未过期命令则拒绝入队并告警(不静默覆盖命令)。
4. **观测保留 vs 命令有效期**:observation 长期保留;command 带 `expires_ms`,过期 flush 判
   `expired` 不补传(控制命令不能过期还执行)。
5. **状态注入标识清楚**:offline/online/queue_full/packet_loss 用显式 event 注入,
   `injected=True` + "不代表真实 WiFi/4G 链路切换",**不宣称 4G 切换通过**。

## 二、当堂验证要求的逐项落实

| 任务卡要求 | 实现 | 自动验证 |
|---|---|---|
| 在线/待发送/已接收/失败状态 | 五状态机 + queue 状态分布 | W14-1、W14-9 |
| 本地缓存不显示为远端已收 | 入队=local_saved,flush=sent,received 需 ack | W14-1、W14-4 |
| 缓存满或数据丢失不静默隐藏 | dropped 记录 + 告警 + 失败显式标记 | W14-6、W14-10 |
| 恢复后旧数据不冒充实时 | original vs replayed 分列 + "补传"标记 | W14-5 |
| 原始观测保留 vs 控制命令有效期 | observation 无 TTL,command expires 判 expired | W14-7 |
| 断网/恢复/队列满状态测试 | 状态注入 event,injected 标识清楚 | W14-6a、W14-8 |
| 不宣称 4G 切换通过 | honest_note "注入不代表真实链路切换" | W14-8c |
| 双重状态表达"本地已保存、远端待接收" | enqueue answer + queue honest_note | W14-2、W14-9c |

## 三、自动验证结果(30/30)

| 分组 | 结果 |
|---|---|
| W14-1/2 断网入队 | ✅ local_saved、received 空、明确告知远端未收 |
| W14-3 断网不能补传 | ✅ flush 400 network_offline、消息保持本地 |
| W14-4 恢复补传 | ✅ sent≠received,ack 后才 received |
| W14-5 时间分列 | ✅ 原观测时间保留、补传时间分列、不冒充实时 |
| W14-6 队列满 | ✅ 丢弃记录进 status、明确告警 |
| W14-7 命令有效期 | ✅ 过期命令 expired 不补传、观测无 TTL |
| W14-8 注入标识 | ✅ injected=True、不宣称真实切换 |
| W14-9 四状态 | ✅ 在线/分布/双重状态提示 |
| W14-10 显式失败 | ✅ failed + 原因保留 + 计数 |

复现:`server/.venv/Scripts/python.exe scripts/verify_week14.py`(可重复运行)

## 四、状态机与双重状态

```
enqueue ──> local_saved ──[恢复+flush]──> sent ──[真实 ack]──> received
              │                            │
              └──[断网/失败]──> pending     └──[失败]──> failed
   command 过期 ──> expired
   队列满丢弃观测 ──> dropped(明确告警,_status 可见)
```

- **local_saved / sent / received 是三个不同状态**:本地已保存 → 本机已发出 → 远端已确认;
  绝不能把本地缓存显示为"远端已收",也不能把"已发出"当成"已接收"。
- 补传消息保留原始观测时间,页面同时显示"原始观测 / 本地保存 / 补传 / 远端接收"四列。

## 五、需要人工确认的部分

1. 页面「离线/恢复状态」卡片:点「注入断网」→「入队一条观测」→
   核对显示"本地已保存、远端尚未接收";再「注入恢复」→「恢复后补传」→ 状态到 sent。
2. 观察补传消息的原始时间与补传时间分列,确认旧数据没有被标成实时。
3. 点「注入队列满」+ 连续入队,确认丢弃有告警、不静默。
4. 迁移作业:"本地已保存、远端待接收"的双重状态表达用到个人项目。

## 六、诚实边界(提交与迁移要求)

- **本地缓存不显示为远端已收**;缓存满或数据丢失不静默隐藏;恢复后旧数据不冒充实时。
- 状态注入仅用于测试,**不宣称 WiFi/4G 链路切换通过**(本环境无双链路设备);
  真实断网/恢复验证因板子 WiFi AP 不可达而未做,列为待补。
- 控制命令有有效期,过期不补传;观测长期保留但按原始时间解释。
