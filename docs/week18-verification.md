# 第 18 周验证记录 — 现场验收与联合复盘

> 日期:2026-12-14
> 范围:`server/acceptance.py`、`server/app.py`(`/api/acceptance/*`)、`static/js/acceptance_ui.js` + 页面「现场验收」卡片
> 自动脚本:`scripts/verify_week18.py` → **16/16 通过**
> 浏览器:`scripts/verify_week1518_ui.js` → **18/18 通过**

---

## 一、本周问题与实现

**能否用一个正常任务和一个失败任务,说明原型真正具备的能力?**

核心纪律:**证据类型决定是否认定能力;视频/模拟不算;未完成能力明确列出;结果与报告一致。**

1. **核心任务脚本**:正常任务 + 失败任务 + 异常恢复抽测;核对真实模型、实体操作、运行位置、数据来源及版本。
2. **证据类型分级**:
   - `real_hardware` / `real_model` → **认定**能力达成;
   - `video` / `simulation` → **不认定**相应实物/模型能力(即使 passed)。
3. **结果与报告一致**:逐项标 PASS/FAIL 与证据类型,`result_matches_report` 标记。
4. **未完成能力明确列出**:未认定项进 gaps,不掩盖。
5. **外部故障区分**:现场突发外部故障登记补验,保留个人能力与外部条件区分。

## 二、当堂验证要求的逐项落实

| 任务卡要求 | 实现 | 自动验证 |
|---|---|---|
| 一个正常任务 + 一个失败任务 | normal/failure/recovery 三脚本 | W18-1(2 项) |
| 只有视频/模拟不认定能力 | evidence.counts 门控 | W18-2、W18-3、W18-4 |
| 真实证据认定能力 | real_hardware passed → counts | W18-5 |
| 运行结果与报告一致 | result_matches_report 字段 | W18-7 |
| 未完成能力明确列出 | gaps 清单 | W18-6 |
| 外部故障复现补验 | external_faults 登记 | W18-8 |
| 核对运行位置/数据来源/版本 | 脚本 requires + 复用 runtime/context | W18-1 |

## 三、自动验证结果(16/16)

| 分组 | 结果 |
|---|---|
| W18-1 核心任务 | ✅ 三任务齐全,正常任务要求真实证据 |
| W18-2 证据分级 | ✅ 真实设备/模型认定,视频/模拟不认定 |
| W18-3 视频不算 | ✅ video passed 仍不认定 |
| W18-4 模拟不算 | ✅ simulation 不认定 |
| W18-5 真实认定 | ✅ real_hardware passed → 认定 |
| W18-6 未完成列出 | ✅ gaps 非空,正常任务(video)未认定 |
| W18-7 结果一致 | ✅ 一致性字段 + all_passed 反映真实 |
| W18-8 外部故障 | ✅ 登记补验,说明同版本复现 |

复现:`server/.venv/Scripts/python.exe scripts/verify_week18.py`

## 四、核心任务与证据门控

```
任务:normal(抓拍→判定→回应) / failure(失败不谎报) / recovery(取消/迟到/断网恢复)
证据:real_hardware ✅  real_model ✅  video ❌  simulation ❌
认定:counts_as_capability = evidence.counts AND passed
未认定 → 进 gaps(明确列出)
```

- 核对项:真实模型(服务端,注明非端侧)、实体操作(真机)、运行位置(runtime 三层)、数据来源(sources 三时刻)、版本(rules_version/MODEL_VERSION)。

## 五、现场验收操作(建议)

1. 现场运行**正常任务**:抓拍 → 看判定 → 回应询问,核对运行位置与数据来源。
2. 现场运行**失败任务**:板端离线/摄像头失败时,确认系统明确失败、不把旧值当成功。
3. **异常恢复抽测**:取消/迟到/断网后状态正确恢复。
4. 若仅能提供视频/模拟,如实选对应证据类型 —— 系统**不认定**能力达成。

## 六、诚实边界

- **只有真实设备/真实模型证据认定能力达成**;仅视频或模拟输出**不认定**;
- 运行结果须与报告一致;**未完成能力明确列出**;
- 现场外部故障用同版本参考环境复现并登记补验,保留个人能力与外部条件的区分。
