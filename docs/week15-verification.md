# 第 15 周验证记录 — 处理重复、迟到与过期任务

> 日期:2026-12-14
> 范围:`server/chaos.py`、`server/app.py`(`/api/chaos/*`)、`static/js/chaos_ui.js` + 页面「系统联调」卡片
> 自动脚本:`scripts/verify_week15.py` → **19/19 通过**
> 浏览器:`scripts/verify_week1518_ui.js` → **18/18 通过**

---

## 一、本周问题与实现

**网络恢复后旧命令到达,系统会不会再次提醒或执行已经取消的任务?**

核心纪律:**重复不重复、取消不复活、过期不执行、迟到不改变终态、失败能定位环节。**

1. **事件去重**:`event_key` 幂等键,重复到达只累加 `repeat_count`,不重复提醒/执行(复用第 12 周纪律)。
2. **取消优先级最高**:已取消任务的迟到回执只记 `late_ack`,不复活、不执行(复用第 6 周)。
3. **命令有效期**:过期控制命令 `expired_no_execute`,不继续执行(复用第 14 周)。
4. **观测仍作历史**:补传观测按原观测时间保留(第 10/14 周),与控制命令区别对待。
5. **故障定位**:每个异常序列记录经过的环节(去重/生命周期/命令有效期/迟到隔离/观测历史/本地缓存),失败时给出具体环节。

## 二、当堂验证要求的逐项落实

| 任务卡要求 | 实现 | 自动验证 |
|---|---|---|
| 同一事件重复到达不重复提醒 | event_key 去重 | W15-1(3 项) |
| 取消/过期任务不复活 | check_task_final:cancelled/expired 优先 | W15-2、W15-3 |
| 迟到回执不改终态 | late_ack_ignored | W15-4 |
| 补传观测仍作历史记录 | 委托 sources/offline(观测 vs 命令区分) | W15-5 out_of_order |
| 任一故障能定位到具体环节 | 每序列 checks + failed_stage | W15-6 |
| 注入重复/乱序/超时/服务不可用 | 五个确定性异常序列 | W15-5(6 项) |
| 剩余问题与补验安排 | report.remaining_issues | W15-7 |

## 三、自动验证结果(19/19)

| 分组 | 结果 |
|---|---|
| W15-1 去重 | ✅ 首次登记/重复去重/计数累加 |
| W15-2 取消不复活 | ✅ cancelled_no_resurrect |
| W15-3 过期不执行 | ✅ expired_no_execute |
| W15-4 迟到忽略 | ✅ late_ack_ignored |
| W15-5 五序列 | ✅ duplicate/late_ack/expired_command/out_of_order/service_unavailable 全通过 |
| W15-6 故障定位 | ✅ 给出 command_validity 等环节 |
| W15-7 报告 | ✅ 通过计数 + 剩余问题清单,本次 failed=0 |
| W15-8 注入标识 | ✅ injected=True,note 说明非真实故障 |

复现:`server/.venv/Scripts/python.exe scripts/verify_week15.py`

## 四、五个确定性异常序列

| 序列 | 注入 | 预期 | 考察环节 |
|---|---|---|---|
| duplicate | 同一 event_key 重复到达 | 去重 | dedup |
| late_ack | 取消后迟到 completed 回执 | 只记 late_ack 不复活 | task_lifecycle |
| expired_command | 超有效期控制命令 | 判 expired 不执行 | command_validity |
| out_of_order | 旧观测补传 | 按原观测时间入历史,不覆盖当前 | observation_history |
| service_unavailable | 服务中断→恢复 | 本地保存→正确补传 | local_cache |

## 五、需要人工确认 / 待补

1. 页面「系统联调」卡片逐个点「运行」,核对回归结果与失败环节定位。
2. **真实端侧链路待补验**:板子 WiFi AP 431 不可达,本轮用状态注入覆盖;AP 恢复后重跑真机。
3. 冻结轮模型/固件/服务/交互版本,共同用例由三课联调。

## 六、诚实边界

- 这是**确定性异常序列注入**(冻结版本回归),不是随机压力测试;
- 注入事件明确 `injected=True`,**不冒充真实网络故障**;
- 真实端侧链路验证待补,不宣称真实链路通过。
