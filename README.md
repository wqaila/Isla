# 开发板 IMU 传感数据采集与 Web 展示系统

> 课程任务(共 4 周):把开发板的真实 IMU 传感数据经 WiFi 传到本机(充当服务器)再用浏览器查看;随后依次加上远程采集指令、按键触发与本地反馈、自然语言查询。
>
> 本仓库提供 **板端代码**(ESP32-S3-EYE + 板载 **QMA7981**)、**服务端代码**(Python 本机服务)、**Web 页面**和 **PC 模拟器**(无传感器时也能联调)。
>
> **进度**:第 1 周 采集与展示 ✅ · 第 2 周 远程采集指令 ✅ · 第 3 周 按键触发与反馈 ⏳ · 第 4 周 自然语言查询 ⏳

---

## ⏬ 三阶段路径

任务卡要求"先完成一个真实传感源与一种已验证网络,再补足其他"。

| 阶段 | 状态 | 用什么 | 结果 |
|------|------|--------|------|
| **A · PC 模拟器** | ✅ 已通过 | `simulator/send_sim.py` | 无板子时先跑通链路,Web 上看到 sin 波形 |
| **B · 板端演示模式** | ✅ 已通过 | `config.h` 里 `USE_QMA7981=0` | 物理板联通链路,Web 显示 `simulated` 蓝色徽章 |
| **C · 真实传感器** | ✅ **当前阶段** | `USE_QMA7981=1`,板载免接线 | 静止时三轴模长 ≈ 1g,Web 显示 `ok` |

> 章节对应:阶段 A = §2 + §3;阶段 B = §4;阶段 C = §4.3 + §5。

---

## 0. 整体架构

```
上传链路  [ESP32-S3 + 板载 QMA7981] --WiFi POST /api/data--> [本机 Flask] --GET--> [浏览器]

指令链路  [浏览器] --POST /api/task--> [Flask] --GET /api/command 1s 轮询--> [ESP32-S3]
                       request_id            <-------- POST /api/ack 回执 --------
```

**三端分工**:

| 端 | 职责 | 产物 |
|----|------|------|
| 板端 | 采 IMU 原始值,加时间戳和分组 ID,WiFi HTTP POST;**第 2 周**起轮询领取并执行远程指令 | `board/imu_http/imu_http.ino` |
| 服务端 | 收数据 → 落盘 → 提供查询 API 与首页;**第 2 周**起维护任务状态机 | `server/app.py` |
| 浏览器 | 拉最新值,显示"无数据/超时/失败"三态;**第 2 周**起下发采集指令并跟踪 `request_id` | `server/templates/index.html` |

---

## 1. 准备(课前一次性完成)

### 1.1 工具链
- **Arduino IDE** 或 **PlatformIO**(本仓库用 Arduino 风格)
  - **还没装 / 不会打开 `.ino` 文件?看 [`docs/arduino-ide-setup.md`](docs/arduino-ide-setup.md)**(从下载到烧录逐步截图级说明)
- ESP32 板支持包:在 Arduino IDE 里 `文件 → 首选项 → 附加开发板管理网址` 添加
  `https://raw.githubusercontent.com/espressif/arduino-esp32/gh-pages/package_esp32_index.json`,
  然后 `工具 → 开发板 → 开发板管理器` 搜索 `esp32` 安装。
- **ArduinoJson 库必须装 6.x 版本**(代码用 `StaticJsonDocument`,7.x 已移除该 API)。
- **Python 3.10+**(Windows 自带或商店安装),运行 `python --version` 验证。
- 浏览器(Chrome/Edge 即可)

### 1.2 硬件

**本项目硬件:ESP32-S3-EYE**(乐鑫官方 AI 开发板)

| 项目 | 规格 |
|------|------|
| 主控 | ESP32-S3-WROOM-1(8MB Octal PSRAM + 8MB Flash) |
| 加速度计 | **QMA7981 三轴**(板载,I²C 地址 0x12) |
| 摄像头 | OV2640(板载,本任务不用) |
| 麦克风 | MEMS 数字麦(板载,本任务不用) |
| 接口 | Micro-USB ×1(**芯片原生 USB Serial/JTAG,无 UART 桥接芯片**) |

> 传感器焊在板上,**无需任何杜邦线接线**。

### 1.3 接线

**不需要接线** —— QMA7981 是板载传感器,I²C 走板内连线(SDA=GPIO4,SCL=GPIO5)。

只需一根 **Micro-USB 数据线**连接电脑(注意:**要能传数据的线**,不是纯充电线)。

> ⚠️ 优先插 **USB 2.0 口**(黑色内芯)。USB 3.0 口与 S3 原生 USB 有兼容性问题,会导致上传 `Write timeout`。

---

## 2. 服务端(本机 Flask)— 立刻就能跑

```bat
cd D:\kechengrenwu\123\server
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

服务监听 `http://0.0.0.0:8000`,本机浏览器打开 `http://127.0.0.1:8000/` 就能看到页面。
要让板子或别的电脑访问,打开 `http://<本机局域网IP>:8000/`(查询本机 IP:在 PowerShell 里跑 `ipconfig`,看 `IPv4 地址`)。

服务说明:
- 数据全部落到 `server/data.json`(自动生成),便于直接打开核对原始记录。
- 板端默认 **5Hz 上传**(200ms 一条),前端默认 **200ms 拉取**。
- 静态资源(`/static/*`)禁用缓存,改完 JS/CSS 刷新页面即生效。

### 2.1 API 一览

| 接口 | 说明 |
|------|------|
| `POST /api/data` | 接收板端/模拟器上传 |
| `GET /api/latest?group_id=G03` | 最新一条 |
| `GET /api/history?group_id=G03&limit=60&since_ms=...` | 历史记录(支持时间范围过滤) |
| `GET /api/stats?group_id=G03&since_ms=...` | 统计(max/min/avg/标准差/峰峰值)+ 数据质量 |
| `GET /api/export.csv?group_id=G03` | 导出 CSV(带 BOM,Excel 中文不乱码) |
| `GET /api/groups` | 有哪些组在上传 |
| `GET /api/health` | 服务健康检查 |

**第 4 周:自然语言查询**

| 接口 | 说明 |
|------|------|
| `POST /api/nlq` | 一句话进,答案出。体:`{text, group_id, wait}`;返回 `{intent, parsed, answer, data, task}` |

支持的意图:`latest`(当前值)/ `stats`(统计)/ `count`(数据量)/ `device_status`(在线吗)/
`events`(按键次数)/ `sample`(采集一次)/ `snapshot`(抓拍一张环境图像)/ `pause` / `resume` / `help`。
解析发生在 `server/nlq.py` —— **纯规则匹配,不调用任何大模型 API,断网也能跑**,
并把命中的关键词一并返回,判错了页面上一眼看得出。
动作类(`sample`/`snapshot`/`pause`/`resume`)复用第 2 周的 `_new_task()`,与"远程采集任务"卡片同一条代码路径。
`snapshot` 规则放在 `sample` 之前,避免"抓拍一张"里的"抓"字被误判成加速度采集。

**第 2 周:远程采集指令(命令通道)**

| 接口 | 说明 |
|------|------|
| `POST /api/task` | 创建任务(体:`{group_id, action}`,action = `sample`/`pause`/`resume`/`snapshot`),返回 `request_id` |
| `GET /api/command` | **板端轮询**领取待执行任务(1s 一次),无任务时返回空 |
| `POST /api/ack` | 板端回执(已接收 / 执行完成 / 失败) |
| `GET /api/task/<request_id>` | 查单个任务状态与耗时 |
| `GET /api/tasks?limit=10` | 任务历史 |

任务状态机:

```
pending ──> received ──> completed
   │            └──────> failed
   └──(超过 15s 未被领取)──> timeout
```

- 任务持久化在 `server/tasks.json`。
- **超时任务绝不回填旧数据**:`timeout` 时 `completed_at_ms=None`、`record_index=None`,页面上不会把上一次的观测标成本次结果。
- 板端断网时任务停在 `pending`,页面显示"等待设备领取"。

**第 3 周:按键触发事件(事件通道)**

| 接口 | 说明 |
|------|------|
| `POST /api/event` | 板端上报一次本地触发(`event_id` / `local_confirmed_at_ms` / `local_uptime_ms`) |
| `GET /api/events?group_id=G03` | 事件列表(前端"按键触发事件"卡片) |
| `POST /api/event/<id>/ack` | Web 端回应(远端确认) |
| `POST /api/event/<id>/cancel` | Web 端取消 |
| `GET /api/event/pending?device_id=...` | **板端轮询**领取回应/取消命令 |

事件状态机(板端本地视角):

```
EV_IDLE ──按下 BOOT──> EV_LOCAL ──POST 成功──> EV_SENT ──ack──> EV_ACKED
                          │                                 └──cancel─> EV_CANCELLED
                          └──POST 失败(断网)──> 停在 EV_LOCAL
```

- **核心设计**:`local_confirmed_at_ms`(本地确认)与 `received_at_ms`(服务端收到)
  是两个独立字段,实测延迟 93~250 ms,可证明两者分离。
- **断网时停在 `EV_LOCAL`**:屏幕显示黄色 + 红边框 + `NOT delivered`,
  绝不会显示"对方已收到";服务端也不会凭空生成该事件的记录。
- 事件持久化在 `server/events.json`。

**第 7/8 周:按需环境图像 + 视觉反馈**

| 接口 | 说明 |
|------|------|
| `POST /api/image?group_id=&device_id=&request_id=&ts_ms=&w=&h=` | 板端上传 JPEG(二进制 body)。ts_ms = 板端采集时刻,服务端另记 received_at_ms |
| `POST /api/image/replay` | 上传已授权历史图,强制标 `source=replay`,不计真实证据 |
| `GET /api/images?group_id=&request_id=&limit=` | 图像列表(元数据,可按 request_id 精确过滤) |
| `GET /api/image/<image_id>` | 取 JPEG 二进制(供 `<img src>` 用) |
| `GET /api/image/<image_id>/analysis` | 视觉判定 + input/result/feedback 三者对应 |
| `POST /api/image/<image_id>/feedback` | 人工纠错(体:`{correct_label, note}`),保留原判/原分 |

- 图像存 `server/images/`,元数据存 `server/images.jsonl`,超过 60 张删最旧。
- **上次成功的图绝不标成本次**:前端/查询按 request_id 精确关联;迟到图(取消/超时后到)标 `late=True`,任务状态由 `/api/ack` 唯一决定。
- 视觉判定只回答"画面可用 / 遮挡",置信度**未校准、不是准确率**,不推断场景/位置/人身安全(见 `server/vision.py`)。

**第 9 周:主动询问(视觉事件触发)**

| 接口 | 说明 |
|------|------|
| `GET /api/inquiry?group_id=` | 当前待回应询问 + 冷却剩余时间 |
| `GET /api/inquiries?group_id=&limit=` | 询问历史(触发原因/用户选择/迟到标记) |
| `POST /api/inquiry` | 手动触发演示场景(`scenario`=`unusable_vision`/`model_failed`/`capture_failed`) |
| `POST /api/inquiry/<id>/confirm` | 确认重拍 → 触发新 snapshot 任务 |
| `POST /api/inquiry/<id>/ignore` | 忽略 → 进入冷却,不再主动打扰 |
| `GET /api/inquiry/runtime` | 模型/设备/服务实际运行位置说明 |

- 状态机 `pending → asking → confirmed/ignored/expired/resolved`;迟到回应 `late_response=True` 不触发动作。
- 用户明确表态后不反复打扰;确认触发的重拍走第 2/7 周同一条任务通道。

**第 10 周:多源观测状态**

| 接口 | 说明 |
|------|------|
| `GET /api/sources?group_id=&stale_ms=` | 各来源状态 + 采集/观测/接收三时刻 + 数据年龄 |
| `POST /api/source/event` | 记录一次观测/补传(体:`{source, status, observed_at_ms, raw, backfill}`) |
| `GET /api/source/history?source=&group_id=` | 原始观测历史(完整保留,不被最新覆盖) |

- 四种状态 `not_attempted/failed/ok/stale`;年龄按**观测时间**算(补传按原时间解释)。
- 来源独立:运动/视觉/网络自动记录,position 无 GNSS 硬件明确标注,**不补造位置**。

**第 11 周:多源证据上下文**

| 接口 | 说明 |
|------|------|
| `GET /api/context?group_id=` | 三层上下文:raw(原始观测)/ derived(派生状态)/ decision(交互决策) |
| `GET /api/context/explain?group_id=` | 一句可解释回复(已知 + 待确认 + 规则版本) |

- 三层:原始观测(三时刻)→ 派生状态(有限规则 + 独立时间窗)→ 交互决策(已知/待确认)。
- **遮挡≠危险、陈旧坐标≠当前位置、模型推断≠传感器观测**;冲突/缺失如实记录。

**第 12 周:用户纠错影响提醒**

| 接口 | 说明 |
|------|------|
| `GET /api/prefs?group_id=` | 当前偏好状态与配置版本 |
| `POST /api/prefs/feedback` | 显式反馈(体:`{action, reason, note}`,action=confirm/correct/ignore/later/reset) |
| `POST /api/prefs/reset` | 恢复默认 |
| `GET /api/prefs/history?group_id=` | 版本与反馈记录 + 前后对照 |
| `POST /api/prefs/rollback` | 回退到配置版本(体:`{to_version}`) |
| `POST /api/prefs/dismiss` | 清除某事件的提醒记录(可撤回) |

- 去重(event_key 幂等)+ 显式偏好 + 冷却;同一事件重放不重复提醒,可查看并清除偏好。
- 显式规则 + 可撤回,**不是在线训练/自动学习**。

**第 13 周:运行位置与能力路由**

| 接口 | 说明 |
|------|------|
| `GET /api/runtime/map` | 三层运行位置(设备/近端边缘/服务器)+ 能力表 + 断网可用性 |
| `GET /api/runtime/route?capability=&online=` | 能力路由(本地 / 不可用+本地兜底 / 未配置 / 远程) |
| `GET\|POST /api/runtime/inference-record` | 推理接入记录(真实目标端 / 近端边缘 / 注入,注入不计验收) |

- 视觉基线在服务端 Python(近端边缘验证),**目标设备推理验收待补**,不拿模拟输出替代。

**第 14 周:离线队列与补传**

| 接口 | 说明 |
|------|------|
| `GET /api/offline/queue` | 队列状态 + 五状态分布 + 双重状态提示 |
| `POST /api/offline/enqueue` | 本地入队(体:`{kind, payload, original_at_ms, expires_ms, capacity}`) |
| `POST /api/offline/flush` | 恢复后补传(只到 sent,received 需真实 ack) |
| `POST /api/offline/ack` | 远端真实 ack 后置 received(体:`{msg_id}`) |
| `POST /api/offline/fail` | 显式标记失败(体:`{msg_id, reason}`) |
| `POST /api/offline/event` | 状态注入(offline/online/queue_full/packet_loss,标识 injected) |

- 本地已保存 ≠ 远端已收;原始观测时间 vs 补传时间分列;队列满/丢失不静默隐藏。

**第 15 周:异常序列联调**

| 接口 | 说明 |
|------|------|
| `GET /api/chaos/sequence` | 五个确定性异常序列清单 |
| `POST /api/chaos/inject` | 运行一个异常序列(体:`{sequence}`) |
| `POST /api/chaos/dedup-check` | 事件去重检查(体:`{event_key}`) |
| `POST /api/chaos/task-final` | 任务终态裁决(取消/过期/迟到不复活) |
| `GET /api/chaos/report` | 回归报告 + 剩余问题清单 |

**第 16 周:体验测试**

| 接口 | 说明 |
|------|------|
| `GET /api/usertest/tasks` | 测试任务(与第9周对照) |
| `POST /api/usertest/record` | 记录真实观察(体:`{task_id, participant_type, outcome, round_no}`) |
| `GET /api/usertest/metrics?round_no=` | 指标(完成率/状态理解/误触发/恢复率) |
| `GET /api/usertest/report` | 两轮对照 + 问题-证据-建议 + 原始记录 |

**第 17 周:模块迁移**

| 接口 | 说明 |
|------|------|
| `GET /api/migration/modules` | 可复用模块(输入/状态/输出/失败处理) |
| `POST /api/migration/plan` | 登记迁移方案(体:`{module_id, target_project, change_desc, hardware_available}`) |
| `POST /api/migration/compare` | 修改前后对照 + 回归 |
| `POST /api/migration/publish` | 加入发布索引 |
| `GET /api/migration/index` | 迁移索引 + 待补验清单 |

**第 18 周:现场验收**

| 接口 | 说明 |
|------|------|
| `GET /api/acceptance/scripts` | 核心任务 + 证据类型 |
| `POST /api/acceptance/run` | 记录一次运行(体:`{task_id, evidence_type, passed, external_fault}`) |
| `GET /api/acceptance/report` | 验收报告(结果-报告一致性) |
| `GET /api/acceptance/gaps` | 未完成能力 + 外部故障 |

### 2.2 Web 平台功能

升级为完整的 **IMU 实时监测与数据分析平台**:

- **系统状态栏**:服务状态 / 设备在线-延迟-离线 / 更新时间 / Group ID / 设备 ID
- **数据概览卡片**:X/Y/Z 加速度、合加速度、RSSI、采样数(带趋势与异常高亮)
- **实时图表**:三轴加速度图 + 合加速度图,支持暂停/继续/清空
- **设备状态面板**:设备 ID、传感器型号、运行时长、RSSI、接收间隔、累计数量
- **数据质量**:实际采样率、丢包、最大间隔、重复时间戳、质量分(0-100)
- **异常检测**:数据延迟、加速度异常、RSSI 过低、字段缺失、时间戳异常等
- **历史数据分析**:5 档时间范围(1min/5min/30min/1h/全部)+ 统计表
- **数据导出**:CSV / JSON
- **姿态可视化**:基于重力方向的粗略估计(**仅加速度数据,无法得到准确绝对姿态**)
- **交互**:刷新频率选择、Group ID 持久化、原始 JSON 折叠/复制、曲线显隐
- **远程采集任务**(第 2 周):
  - 按钮:`🎯 采集一次`、`⏸ 暂停周期上报`、`▶ 恢复周期上报`
  - 当前任务状态区:`request_id` + 状态流转(已提交 → 设备已接收 → 完成/失败/超时)+ 耗时
  - 超时明确提示,**不把旧数据标成本次完成**
  - 最近任务历史列表(含状态与耗时)
- **自然语言查询**(第 4 周):
  - 输入框 + 7 个示例按钮(当前值 / 5 分钟内最大 / 设备在线? / 数据量 / 按键次数 / 🎯 采集一次 / 帮助)
  - 回答区同时显示**意图 + 命中的关键词 + 置信度**,判错了用户一眼看得出
  - 查询类秒回;「采集一次」等动作类真的下发任务,并展示任务状态流转与 `request_id`
  - 最近 5 条问答留痕,便于当场复现
  - 解析在 `server/nlq.py`(纯规则),**不调用大模型 API,断网可用**

> 阈值等配置集中在 `server/static/js/config.js`,修改阈值不用翻代码。

### 2.3 前端结构

```
server/
├── templates/index.html      页面骨架
├── static/
│   ├── css/style.css         样式
│   ├── js/config.js          集中配置(阈值/频率/配色)
│   ├── js/utils.js           工具函数
│   ├── js/api.js             API 请求层
│   ├── js/charts.js          图表 + 姿态可视化
│   ├── js/app.js             主逻辑(状态/UI/轮询)
│   └── vendor/chart.umd.min.js   Chart.js(本地化,不依赖 CDN)
```

---

## 3. PC 模拟器(没板子时先跑通链路)

两种启动方式,任选一种:

**A. 双窗口脚本(推荐):**
```bat
D:\kechengrenwu\123\scripts\start_demo.bat
```
脚本会先拉起 Flask,等 `/api/health` 通后再开模拟器。两个窗口,关掉任一即停那条链路。

**B. 手工两步:**
```bat
cd D:\kechengrenwu\123\simulator
pip install requests
python send_sim.py --server http://127.0.0.1:8000 --group G03 --device sim-pc-01 --hz 2
```

打开 `http://127.0.0.1:8000/`,把页面里 `Group ID` 填 `G03` 即可看到数据每 0.5s 一条在动。
模拟器会模拟一个轻微摇摆 + 重力 + 噪声的 IMU 信号(包含重力 9.8 m/s²,单位对照任务卡要求的"核对单位")。

**健康自检(可选):** 另开终端 `python scripts/health.py`,会打 `/api/health` 和 `/api/latest` 的状态。

这一步**先把"链路调通"**,等板子到手再切真硬件。

---

## 4. 板端(ESP32-S3-EYE)

> **本项目当前硬件:ESP32-S3-EYE**(乐鑫 AI 开发板,板载 QMA7981 三轴加速度计 + OV2640 摄像头 + 数字麦克风)
> 传感器**焊在板子上,无需任何接线**。

### 4.0 找本机 IP(填进 config.h)

```bat
cd D:\kechengrenwu\123
python scripts\find_local_ip.py
```
输出形如:
```
  192.168.1.100        默认出网网卡(最可能是 WiFi)
  127.0.0.1            本机回环
👉  #define SERVER_HOST  "192.168.1.100"
    #define SERVER_PORT  8000
```

### 4.1 板载硬件(无需接线)

| 项目 | 值 |
|------|-----|
| 加速度计 | **QMA7981** 三轴,I²C 地址 `0x12` |
| I²C 引脚 | **SDA = GPIO4,SCL = GPIO5**(板载连线) |
| 摄像头 | OV2640,I²C 地址 `0x30`(本任务不用) |
| USB | 1 个 Micro-USB,**芯片原生 USB Serial/JTAG**,无 UART 桥接芯片 |

> ⚠️ **S3-EYE 的 I²C 没有外部上拉电阻**,代码里必须 `pinMode(INPUT_PULLUP)`,否则传感器完全读不到。`imu_http.ino` 已处理。

### 4.2 识别传感器型号(可选,排查用)

`board/i2c_scan/i2c_scan.ino` —— 扫描 I²C 总线并识别型号。

正常输出:
```
--- scan ---
  地址 0x12   寄存器0x00=0x90   -> QMA7981 加速度计
  共发现 1 个设备。
```
- `0x12` 有响应 = 传感器正常
- **`寄存器0x00` 的值随批次变化**(实测 0x90,参考文档是 0xE7),不强制校验

### 4.3 配置

`board/imu_http/config.h`(**已被 .gitignore 排除,填密码不会上传 GitHub**):

```cpp
#define WIFI_SSID       "你的WiFi名"          // ← 必改(ESP32 仅支持 2.4GHz)
#define WIFI_PASS       "你的WiFi密码"        // ← 必改
#define SERVER_HOST     "192.168.x.x"        // 本机 IP,见 §4.0
#define SERVER_PORT     8000
#define GROUP_ID        "G03"
#define DEVICE_ID       "esp32s3-eye-01"
#define USE_QMA7981     1                    // 1=读板载传感器;0=合成演示数据
#define ENABLE_WEEK3    1                    // 1=按键+LCD物理反馈(第3周)
#define ENABLE_CAMERA   1                    // 1=收到 snapshot 任务抓一张 JPEG(第7周,需 PSRAM)
```

> **摄像头(第 7 周)**:`ENABLE_CAMERA=1` 时需 PSRAM 与 esp32-camera 库;
> 初始化失败会如实回 ack failed,不影响 IMU 主链路。排错时可先置 0 关掉。
> 库安装:`git clone --depth 1 https://github.com/espressif/esp32-camera.git <Arduino libraries>/esp32-camera`
> (Arduino 库索引里没有 esp32-camera,需手动克隆)。

### 4.4 烧录 & 验证

**方式 A:命令行(推荐,本项目实际使用)**

```bash
CLI="/c/Program Files/Arduino CLI/arduino-cli.exe"

# 1) 编译(必须带 CDCOnBoot=cdc,否则串口输出走 UART0,USB 口看不到)
#    第 7 周开了摄像头时还需 PSRAM=opi(帧缓冲放 PSRAM),否则 OV2640 初始化失败
"$CLI" compile --fqbn "esp32:esp32:esp32s3:CDCOnBoot=cdc,PSRAM=opi" board/imu_http

# 2) 上传(端口是烧录口,通常 COM5)
"$CLI" upload -p COM5 --fqbn "esp32:esp32:esp32s3:CDCOnBoot=cdc,PSRAM=opi" board/imu_http

# 3) ⚠️ 必须复位!否则程序不会启动(S3-EYE 无 UART 桥接,自动复位信号传不到)
ESPTOOL="/c/Users/user/AppData/Local/Arduino15/packages/esp32/tools/esptool_py/5.3.1/esptool.exe"
"$ESPTOOL" --port COM5 --after watchdog-reset chip-id
```

**方式 B:Arduino IDE**
- 开发板选 **`ESP32S3 Dev Module`**
- 工具菜单里把 **`USB CDC On Boot` 设为 `Enabled`**
- 上传后**手动按一下板子上的 RST 键**

**库依赖**:`ArduinoJson` **必须 6.x**(代码用 `StaticJsonDocument`,7.x 已移除)。
命令行装:`"$CLI" lib install "ArduinoJson@6.21.5"`

**验证成功**:
```
[QMA] init OK
[QMA] 重力校准完成: 1g = 414.2 LSB (采样 60 次, 标称 1024)
[UP] n=19  acc=(-0.296, -0.710, -0.645) g = (-2.91, -6.96, -6.36) m/s2
[HTTP] 200, resp={"count":57,"ok":true}
```

**板端逻辑要点**:
- 默认每 50ms 采一次(20Hz),每 200ms 算均值并上传一次(5Hz),故 `n_samples` 通常为 4
- 采样用 `while` 补帧:上一轮被 HTTP 拖长时把错过的采样补回,保证采样率不退化
- 上传日志每秒最多打印 1 行(含真实上传频率与 HTTP 耗时),避免 Serial 阻塞主循环
- 上传字段:`ts_ms`、`group_id`、`device_id`、`status`、`acc_*_g`(g)、`acc_*`(m/s²)、`rssi`、`n_samples`
- **启动时自动做重力校准**:静止时三轴模长恒等于 1g,据此反推真实灵敏度(兼容不同批次芯片)
- WiFi 断连自动重连;HTTP 失败打印状态码
- 传感器读不到时 `status="sensor_fail"`;演示模式 `status="simulated"`(Web 显示蓝色徽章)
- **命令通道**(第 2 周):每 1s 轮询 `GET /api/command`,领到任务后执行并 `POST /api/ack` 回执
  - `sample`:立即采一组并上传,带上该 `request_id`(端到端实测约 0.6s)
  - `pause` / `resume`:暂停/恢复周期上报,**命令通道在暂停期间照常工作**,所以暂停时仍可"采集一次"

---

## 5. 当堂验证(对照周任务卡"当堂验证")

### 5.1 第 1 周:采集与展示

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 采集值 | 看串口监视器 | 静止时**三轴模长 ≈ 1g**;某个轴 ≈ ±1g,另两轴 ≈ 0 |
| 服务端原始记录 | 打开 `server/data.json` | 有新条目,timestamp 单调递增 |
| 页面变化 | 板子动一动 | Web 数字实时变化,曲线跳动 |
| 停采后保留旧时间 | 拔板子电源或停模拟器 | "最后更新"冻结在停止那一刻,标题变**未更新** |
| 数据来自本组 | 把 group 改成 G99 | 页面显示 "无数据"(不与 G03 混) |
| 页面未写死数值 | F12 查看元素 | 数字格文本每 1s 都在变,不是常量 |

**失败判定**:
- 服务端超过 10s 没收到 → 页面顶部变黄,文字显示 "已超时 N 秒"。
- 完全没数据 → 灰色 **无数据**。
- 上传 `status != "ok"` → 数字变灰 + **失败**。

### 5.2 第 2 周:远程采集指令

**自动验证**(17 项,约 60 秒):

```bash
cd D:\kechengrenwu\123
.venv\Scripts\python.exe scripts\verify_week2.py            # 自动项
scripts\verify_week2.py --manual                            # 需人工配合的 T5
```

覆盖:T0 在线 / T1 周期上报 / T2 采集一次 / T3 暂停 / T4 暂停中仍可采集 / T6 恢复 / T7 超时不污染旧值。
结果自动写入 `docs/week2-verification.md`。

**必须人工配合的两项**:

| 项 | 操作 | 期望 |
|----|------|------|
| T5 改变设备状态 | 晃动或翻转板子 → 立刻点"采集一次" | 新观测数值确实变化,且带本次 `request_id` |
| T7 真实设备离线 | **拔掉板子 USB** → 点"采集一次" | 状态走 等待 → **超时**;旧值**不会**被标成本次结果 |

> T7 自动脚本里用的是虚构设备 `ghost-offline-01` 做等效逻辑验证;
> 上面这一项是**真实网络中断**的证据,任务卡要求,建议补一次截图。

### 5.3 第 3 周:按键触发与物理反馈闭环

完整验证报告见 `docs/week3-verification.md`。核心是**本地确认**与**远端收到**分开证明:

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 本地立即确认 | 按 BOOT | 屏幕下半部**变黄** + 红边框,串口 `[EV] key pressed, local confirmed` |
| 送达 | 服务在线时按 BOOT | 随即**变青**(`EV_SENT`),服务端事件延迟 93~250 ms |
| 远端回应闭环 | 页面"按键触发事件"卡片点**回应** | 1~2 秒内屏幕**变绿**,串口 `[EV] remote acked` |
| 取消 | 点**取消** | 屏幕变红(`EV_CANCELLED`) |
| **断网本地确认** | 停掉 Flask 服务后按 BOOT | 屏幕**稳定停在黄色** + 红边框 + `NOT delivered` |
| **不伪造远端证据** | 恢复服务后查 `/api/events` | 离线期间的触发**不在列表里**,事件总数不变 |

**验收要点**:断网时本地仍能确认触发,但**绝不能**显示"对方已收到"。
板端状态只有拿到服务端回执才会越过 `EV_LOCAL`。

### 5.4 第 4 周:自然语言查询与请求采集

完整验证报告见 `docs/week4-verification.md`。

```bash
python scripts/verify_week4.py        # 自动项(17 项,约 20 秒)
python server/nlq.py                  # 只测意图解析,13/13
```

覆盖:12 句话的意图识别、**统计数值与 `/api/stats` 逐位一致**、动作类确实创建任务。

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 查询类 | 页面"自然语言查询"卡片输入「现在加速度是多少」 | 秒回三轴值与"多久之前" |
| 可解释 | 看回答下方的小标签 | 显示意图、命中的关键词、置信度 |
| 统计一致 | 「最近一天合加速度的最大值」 | 与"历史数据分析"卡片同窗口数值**完全相同**(脚本已逐位比对) |
| 没听懂时 | 输入「帮我看看天气」 | 明说没听懂 + 给出能做什么,不瞎猜 |
| **采集一次** | 板子在线时输入「采集一次」 | 真的下发任务并等回执(≤12s),回答里给出本次采样值与耗时 |
| **离线不谎报** | 板子离线时输入「采集一次」 | 如实说"没等到回执",**不会**出现"成功"字样 |

> **最关键的一条**:「命令已下发」≠「已采集成功」。
> 板子离线时任务停在 `pending`,答案里绝不出现"成功",旧数据也不会被标成本次结果。

### 5.5 第 5 周:接通按键说话与语音播报

完整验证报告见 `docs/week5-verification.md`。

```bash
# 先装依赖(仅一次):vosk + pyttsx3 + 中文识别模型(约 40MB)
server/.venv/Scripts/python.exe -m pip install vosk pyttsx3
#   模型下载到 server/models/vosk-model-small-cn-0.22/(见 docs/week5-verification.md 第五节)

server/.venv/Scripts/python.exe scripts/verify_week5.py   # 自动项 20/20,约 40 秒
```

覆盖:**授权录音离线识别**(系统 TTS 生成"现在加速度是多少" → Vosk 识别)、
识别→任务全链路、语音动作类真实下发、文字/语音入口对照、格式与无声的可理解反馈。

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 实时识别 | 页面「语音助手」卡片点 🎤 说话 | 中间结果实时显示 → 执行 → 语音播报 |
| 按住说话 | 按住 🎤 >0.4 秒说话,松手 | 松手即识别执行 |
| 授权录音(备用) | 选一个 16kHz 单声道 WAV → 识别并执行 | 服务器离线识别,走同一条任务路径 |
| 无声 | 不說話直接停止 | "没有听到声音(无声)…文字入口始终可用" |
| 入口对照 | 完成一次语音后点「同一句走文字入口对照」 | 同一句话两条入口,同 intent 同答案 |

> 两条识别路径最终汇合到同一个 `runTask()`:**语音入口与第 4 周文字入口是同一个 `/api/nlq`**,
> 结果可以互相印证。音频来源(麦克风/文件)、运行位置(URL/浏览器)、音频格式都记录在卡片右侧表格。

### 5.6 第 6 周:让语音任务可以澄清与停止

完整验证报告见 `docs/week6-verification.md`。

```bash
server/.venv/Scripts/python.exe scripts/verify_week6.py   # 自动项 19/19,约 30 秒
```

覆盖:取消后板端不再领取、**迟到回执被忽略**、**迟到数据不回退状态(且数据留存)**、
延迟注入+取消、连续两次查询互不覆盖、request_id/session_id 关联日志。

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 停止播报 | 回答播报中点「⏹ 停止」 | 立即静音,回到空闲 |
| 执行中取消 | 勾选"注入 6 秒慢响应"后说「采集一次」,1 秒后点停止 | 状态 cancelled;板子后来完成也只在日志记 `late_ack` |
| 澄清 | 说一句听不懂的 | 明说没听懂 + 示例,「↻ 重新说」可重来 |
| 连续查询 | 快速问两个不同问题 | 两个独立 session,互不覆盖 |
| 文字停止兜底 | 只用文字入口 + 停止按钮 | 行为一致 |

> **迁移规则(用户反悔后安全恢复)**:取消幂等且即时 —— 本地先停再通知服务器;
> 迟到结果(回执/数据)只记录不生效;响应回来时"已经不是当前会话"的一律丢弃。
> 实测修复过一个真 bug:迟到**数据**通道曾覆盖取消状态(见 week6 文档第四节)。

### 5.7 第 7 周:按需获取一张环境图像

完整验证报告见 `docs/week7-verification.md`。

```bash
server/.venv/Scripts/python.exe scripts/verify_week7.py   # 自动项 21/21
```

覆盖:快照任务创建、图像按 request_id 精确关联、**上次成功的图不算本次**、采集时刻/接收时刻分离、
取消/超时的迟到图隔离、failed 不回退、回放标记、JPEG 可取回。

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 按需抓拍 | 页面「📷 抓拍一张」或说「抓拍一张环境照片」 | 采集中 → 成功/failed;只在请求时取图 |
| 采集时刻 | 看图像卡片"采集 / 接收"两个时间 | 分列显示,能回答"哪一时刻的画面" |
| 上次图不冒充 | 板子离线时抓拍 | 明确报超时/失败,不拿旧图当本次成功 |
| 回放练习 | `POST /api/image/replay` 上传授权历史图 | 标 `source=replay`,不计真实证据 |

> **真机已验(2026-12-11)**:新板 COM10 烧录摄像头固件后真实抓拍成功 ——
> `capture_to_server_ms=125`,NLQ「抓拍一张环境照片」全链路 1770ms 打通;
> 浏览器 UI 冒烟 `scripts/verify_image_ui.js` 9/9。详见 week7 文档第五节。

### 5.8 第 8 周:把视觉推理结果变成可理解反馈

完整验证报告见 `docs/week8-verification.md`。

```bash
server/.venv/Scripts/python.exe scripts/verify_week8.py   # 自动项 22/22
```

覆盖:四种典型画面的标签判定、结构化结果字段、拒识机制、诚实声明、输入/结果/反馈三者对应、
人工纠错入口、高分误判对照、无图时不谎报画面。

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 视觉反馈 | 抓拍后看图像卡片判定区 | 标签 + 置信度 + 依据 + 模型版本 |
| 遮挡/不可用 | 用手挡镜头再抓 | 判"遮挡/不可用",低分时明说"无法确定" |
| 人工纠错 | 选中图 → 选正确标签 + 说明 → 提交 | 显示"原判→纠正"对照,保留原分 |
| 重新采集 | 移开手点「↻ 重新抓拍」 | 判回"画面可用",两次置信度可对比 |

> **诚实边界**:这是启发式基线,置信度是**未校准的置信度、不是准确率**;
> 只判"画面能不能用 / 是否被遮挡",**不推断**场景类别、精确位置或人身安全。

### 5.9 第 9 周:视觉事件触发主动询问

完整验证报告见 `docs/week9-verification.md`。

```bash
server/.venv/Scripts/python.exe scripts/verify_week9.py   # 自动项 29/29
```

覆盖:三类事件触发(画面不可用/模型失败/采集失败)、确认重拍、忽略+冷却、
迟到响应隔离、误判纠正自动解除询问、反馈优先级、语音/文字入口回应、运行位置说明。

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 主动询问 | 点卡片上的演示按钮(模型失败/采集失败/画面不可用) | 问一次"是否重拍" |
| 确认重拍 | 点「确认重拍」 | 触发一次新 snapshot 任务 |
| 忽略+冷却 | 点「忽略」 | 30s 内不再主动问(仍可手动抓拍) |
| 误判纠正 | 在环境图像卡片纠正判定 | 对应询问自动解除 |
| 语音回应 | 说「重拍」「不用了」 | 与文字入口同一路径 |

> **运行位置(当堂验证要求)**:模型在服务端(`vision.py`,启发式,**不在设备上**);
> 摄像头/IMU 在 ESP32-S3-EYE;Flask 服务与页面在本机。卡片上有 `/api/inquiry/runtime` 的表格说明。

### 5.10 第 10 周:区分传感器观测与当前状态

完整验证报告见 `docs/week10-verification.md`。

```bash
server/.venv/Scripts/python.exe scripts/verify_week10.py   # 自动项 30/30
```

覆盖:采集/观测/接收三时刻分离、四种状态(未尝试/失败/成功/陈旧)、缺失源标注、
补传按原观测时间、no_fix 不等于设备故障、来源独立、无证据不补造位置、原始观测保留。

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 三时刻分列 | 看多源状态表 | 采集/观测/接收时间各自显示 |
| 有旧位置但本次 no_fix | 点「补传旧位置」再点「记录一次 no_fix」 | 旧观测为陈旧,本次为失败(无有效解),不补造坐标 |
| 网络在线但位置未更新 | 观察 network 与 position 行 | 两来源独立,互不覆盖 |
| 时间处理 | 看补传行的观测时间 | 是 10 分钟前,不是刚到达时刻 |

> **诚实边界**:本板没有 GNSS 硬件,位置源明确标注"无硬件/未尝试",
> **不假定全部硬件上线、无证据不补造位置**;补传数据按原观测时间解释,不当前状态。

### 5.11 第 11 周:根据多源证据组织交互上下文

完整验证报告见 `docs/week11-verification.md`。

```bash
server/.venv/Scripts/python.exe scripts/verify_week11.py   # 自动项 29/29
```

覆盖:三层数据(原始观测/派生状态/交互决策)、有限规则 + 独立时间窗、已知事实 + 待确认追问、
遮挡≠危险、陈旧坐标≠当前位置、模型推断≠传感器观测、冲突/缺失记录、规则版本。

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 三层对照 | 看"证据上下文"卡片的三层表 | 原始观测 / 派生状态 / 交互决策分列 |
| 遮挡≠危险 | 造一条 occluded 画面观测 | 只说画面不可用,明说"不代表危险" |
| 陈旧坐标 | 补传一条 10 分钟前位置 | 标陈旧、"不是当前位置"、按原观测时间 |
| 生成解释 | 点「生成解释」 | 一句含规则版本的已知+待确认回复 |

> **诚实边界**:定位融合算法、情感推断不进入基础任务;模型推断与传感器观测分栏;
> 无法确认的状态保留"待确认",不臆造。

### 5.12 第 12 周:让用户纠错影响后续提醒

完整验证报告见 `docs/week12-verification.md`。

```bash
server/.venv/Scripts/python.exe scripts/verify_week12.py   # 自动项 28/28
```

覆盖:确认/纠正/忽略/稍后/恢复默认五种显式反馈、同一事件重放去重、冷却、可查看并清除偏好、
配置版本回退、前后对照。

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 去重 | 同一 request_id 上传两张不可用图 | 首次提醒,重放不重复 |
| 纠正影响 | 点「纠正(画面提醒关)」再抓拍 | 不再触发该类提醒 |
| 恢复默认 | 点「恢复默认」 | 提醒恢复,版本 +1 |
| 版本回退 | 点「回退到 v0」 | 策略恢复默认,历史记 rolled_back |

> **诚实边界**:这是显式规则 + 可撤回偏好,**不是在线训练/自动学习**;
> 用户关闭后不继续打扰,配置变化可追溯、可回退。

### 5.13 第 13 周:连接目标端推理与联网服务

完整验证报告见 `docs/week13-verification.md`。

```bash
server/.venv/Scripts/python.exe scripts/verify_week13.py   # 自动项 30/30
```

覆盖:三层运行位置清单(设备/近端边缘/服务器)、能力表(11 项)、断网可用性路由、
联网能力不可用时的本地兜底、推理接入记录诚实分类。

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 断网本地推理 | 页面点「断开外网」 | 视觉基线/规则/询问仍本地可用 |
| 联网兜底 | 断网下选 LLM 能力 | 提示不可用 + 切本地基础反馈,不重建独立平台 |
| 运行位置 | 看三层清单 | 设备端不做推理,视觉基线在服务端 Python |

> **诚实边界**:视觉基线是服务端 Python(近端边缘验证),**不是目标设备推理**;
> **目标端真实推理验收待补**,不拿模拟输出替代;LLM/语音/VLM 不预设能在微控制器运行。

### 5.14 第 14 周:断网明确告知,恢复正确补传

完整验证报告见 `docs/week14-verification.md`。

```bash
server/.venv/Scripts/python.exe scripts/verify_week14.py   # 自动项 30/30
```

覆盖:五状态机(local_saved/pending/sent/received/failed + expired/dropped)、本地缓存不显示为远端已收、
原始时间 vs 补传时间分列、队列满告警、控制命令有效期、状态注入标识。

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 断网告知 | 注入断网 → 入队观测 | 显示"本地已保存、远端尚未接收" |
| 正确补传 | 注入恢复 → 补传 | 状态到 sent;received 需真实 ack,不自动升级 |
| 时间分列 | 看补传消息 | 原始观测/本地保存/补传/远端接收四列分开 |
| 队列满 | 注入队列满 + 连续入队 | 丢弃有告警、不静默隐藏 |

> **诚实边界**:本地缓存不显示为远端已收;缓存满/丢失不静默隐藏;恢复后旧数据不冒充实时;
> 状态注入仅用于测试,**不宣称 WiFi/4G 链路切换通过**。

### 5.15 第 15 周:处理重复、迟到与过期任务

完整验证报告见 `docs/week15-verification.md`。

```bash
server/.venv/Scripts/python.exe scripts/verify_week15.py   # 自动项 19/19
```

覆盖:事件去重、取消/过期任务不复活、迟到回执不改终态、五个确定性异常序列、故障定位到环节。

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 重复到达 | 页面「系统联调」运行 duplicate 序列 | 去重,不重复提醒 |
| 取消不复活 | 运行 late_ack 序列 | 只记 late_ack,不复活 |
| 过期不执行 | 运行 expired_command 序列 | 判 expired,不执行 |
| 故障定位 | 看失败环节 | 定位到去重/生命周期/有效期/迟到隔离 |

> **诚实边界**:确定性异常序列注入(冻结版本回归),注入事件标 injected,**不冒充真实网络故障**。

### 5.16 第 16 周:用任务与运行数据检验体验

完整验证报告见 `docs/week16-verification.md`。

```bash
server/.venv/Scripts/python.exe scripts/verify_week16.py   # 自动项 18/18
```

覆盖:测试任务(与第9周对照)、观察记录、完成率/状态理解/误触发/恢复率、问题-证据-建议表。

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 录入观察 | 页面「体验检验」录真实成功/失败 | 指标随之更新 |
| 不补造 | 无记录时看指标 | 显示"—",不编造 |
| 同伴标注 | 看局限声明 | 如实标同伴测试、不外推 |

> **诚实边界**:**不补造参与者或数据**;满意评价不能替代任务成功证据;同伴结论不外推儿童/老人。

### 5.17 第 17 周:完成改进与个人项目迁移

完整验证报告见 `docs/week17-verification.md`。

```bash
server/.venv/Scripts/python.exe scripts/verify_week17.py   # 自动项 13/13
```

覆盖:可复用模块(输入/状态/输出/失败处理)、迁移方案、修改前后对照、发布索引、待补验清单。

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 模块解释 | 看「模块迁移」卡片 | 每模块四要素齐全 |
| 登记方案 | 选模块登记 | 只要求一个可运行模块 |
| 硬件暂缺 | 选"硬件暂缺"登记 | 标"待实物验证" |

> **诚实边界**:只迁移一个可运行模块,不虚报完整产品;硬件暂缺用参考接口,明确待实物验证。

### 5.18 第 18 周:现场验收与联合复盘

完整验证报告见 `docs/week18-verification.md`。

```bash
server/.venv/Scripts/python.exe scripts/verify_week18.py   # 自动项 16/16
```

覆盖:正常/失败/恢复三任务、证据类型分级、视频/模拟不认定、未完成能力列出、外部故障补验。

| 验证项 | 操作 | 期望 |
|--------|------|------|
| 正常任务 | 选"真实设备"运行 | 认定能力达成 |
| 仅视频 | 选"仅视频"运行 | **不认定**能力达成 |
| 未完成能力 | 看清单 | 明确列出未认定项 |

> **诚实边界**:**只有真实设备/真实模型证据认定能力达成**,视频/模拟不认定;结果须与报告一致;
> 未完成能力明确列出;外部故障用同版本参考环境复现补验。

---

## 6. 排错(嵌入式开发排错过程)

### 6.1 ESP32-S3-EYE 专属坑(实测踩过)

| 现象 | 原因 | 解决 |
|------|------|------|
| **上传报 `Write timeout`** | 用了 USB 3.0 口,与 S3 原生 USB 兼容性差 | **换到 USB 2.0 口**(黑色内芯) |
| **烧录成功但串口 0 输出** | S3-EYE **无 UART 桥接芯片**,esptool 自动复位信号传不到,程序停在 bootloader 没启动 | 烧录后执行 `esptool --after watchdog-reset chip-id`,或**手动按 RST 键** |
| **串口完全没反应**(复位后) | 没设 `CDCOnBoot=cdc`,Serial 输出到 UART0,USB 口看不到 | 编译时加 `CDCOnBoot=cdc` |
| **端口号会变** | 程序运行时创建自己的 USB CDC 设备 | 烧录口(如 COM5)和运行口(如 COM6)可能不同,`arduino-cli board list` 查看 |
| **静止模长稳定在 0.26g,整套数据小 4 倍** | ⚠️ **数据解析错误**(2026-10-10 实测):`compose14()` 按"左对齐"多右移 2 位,等价于把所有原始值 ÷4。该芯片数据寄存器是**右对齐**的,(msb,lsb) 拼成的 16 位本身是符号扩展好的补码 | 取低 14 位再按 bit13 符号扩展即可。**定位方法**:用 `board/qma_diag` 扫描所有量程档,实测 raw 模长 ±2g=1095/±4g=524/±8g=260/±16g=132/±32g=65 —— 每档都恰好差 4 倍且 ×4 后全都 ≈1g,证明量程设置是对的、错的只是解析 |
| **受冲击后某轴读数卡死**(实测 Z 轴锁在 6.5g / Y 轴偏 -0.8g,数值纹丝不动) | **硬件限制**:QMA 受机械冲击(翻转、放下板子)后会 **bias shift(零偏漂移)**。实测写过寄存器、切 standby、软复位**都救不回来** | **断电(拔 USB 等 5 秒)可恢复**。操作板子时**避免翻转/磕碰**,改变姿态用"**平放旋转 90°**"这种零冲击方式。已加**重力自检**(见 §4):模长偏离 1g 超 25% 且波动 <5% 时页面红字告警 |
| **`arduino-cli board list` 看不到 ESP32**(只有 COM1/COM2) | 插的那根线/那个口**只供电不传数据** | 换一根确认能传数据的线,或换 USB 口;烧录必须能枚举到 ESP32 的 USB CDC 端口 |
| **上传只有 0.5Hz**(代码明明写了 200ms) | S3-EYE 是**原生 USB CDC**,主机没打开串口监视器时 `Serial` 写入会**阻塞等待主机取数据**,把主循环卡住 ~1.8s。表现很反直觉:**开着串口监视器反而是 5Hz,关掉就掉到 0.5Hz** | `setup()` 里加 `Serial.setTxTimeoutMs(0)`(写不进就丢弃,绝不阻塞);并对高频日志做**每秒 1 条**的节流 |
| **烧录后 COM 口从系统消失** | S3-EYE 偶发 USB 枚举失败 | **拔插 USB**;不行就手动进下载模式:按住 BOOT → 按 RST → 松 RST → 松 BOOT |
| **屏幕背光不亮**(内容其实已画出) | 背光由 **AO3401A(P 沟道 MOS)** 驱动,栅极接 GPIO48,**低电平才导通点亮**,与直觉相反 | `BL_ON()` 定义为 `digitalWrite(LCD_BL, LOW)` |
| **板子反复重启、按键事件莫名丢失、COM 口时有时无**(2026-10-10 实测) | ⚠️ **USB 供电不足**:接触不良的线/口阻抗大,而 **WiFi 发射瞬间电流冲到 300~500mA**,电压跌落 → 板子复位 → 重新连 WiFi → 又掉电,**无限循环**。特征是 `uptime` 每次只涨到 10~18 秒就归零,数据断断续续 | 换 USB 口(台式机用**机箱后置口**)或换一根粗线;有条件用 5V/2A 充电头单独供电。**判别方法**:看上报数据里的 `uptime_s` 是否单调递增 —— 反复归零就是供电问题,不是程序 bug |
| **按一下 BOOT 产生多条事件** | 用 `if (key_low && 已过防抖时间)` 判断,**按住不放会反复触发** | 改成**下降沿触发**(`key_low && !key_last`) |
| **板子连 WiFi 一直 `TIMEOUT, retry`**(2026-12-11 新板实测) | ① AP 本身异常:板子能 L2 关联但拿不到 IP,电脑无线也连不上(拿到 169.254 地址);② 也可能是 DHCP 池耗尽 | 用 `board/wifi_scan` 确认 SSID 可见性与 RSSI,用 `board/wifi_multi` 对比别的 AP;换正常 AP 即可(本例 432 异常、431 正常)。固件保留 `USE_STATIC_IP` 静态 IP 开关,可绕过无 DHCP 的 AP |
| **静止模长 4.7g**(换了新板子,2026-12-11 实测) | 同型号**不同批次**的 QMA 灵敏度差异极大(旧板 414 LSB/g,新板约 4800 LSB/g);重力校准的"合理区间"原本限死在标称值 0.5~2 倍(512~2048),新板被判无效后退回标称值 | 校准区间放宽到 **128~8192 LSB/g**(运动检测仍由 RSD 3% 把关)。判定方法:串口看 `[QMA] 重力校准完成:1g = N LSB`,N 应接近该芯片真实灵敏度 |
| **抓拍后加速度变 (0,0,0) 但 status=ok**(2026-12-11 实测) | ⚠️ **I2C 引脚冲突**:OV2640 的 SCCB(SDA=GPIO4/SCL=GPIO5)与 QMA7981 的 I2C **共用同一对引脚**;摄像头初始化后不释放,抓拍后 SCCB 长期占用总线 → IMU 读出全 0;且 `qma_read_raw()` 忽略 I2C 读失败返回值、全 0 仍报 `status=ok`(静默错误)。**判别方法**:硬复位后读数恢复 1g、再触发一次 snapshot 又归零 → 就是此问题 | 抓完帧立即 `esp_camera_deinit()` + `Wire.end()/begin()` 把 GPIO4/5 还给 QMA + 重新 `qma_init()/qma_calibrate()`;`qma_read_raw()` 改为返回 bool,读失败或三轴全 0(物理不可能)返回 false → `status=sensor_fail`。详见项目记录 §四.4 |
| **时间戳算出几十亿毫秒的荒谬延迟** | ESP32 的 `long` 是**32 位**(最大 21 亿),而墙上时钟毫秒约 **1.79e12**,`(long)(server_time_ms - millis())` 直接溢出 | 偏移量与时间戳一律用 `long long` / `unsigned long long` |

### 6.2 通用排错

| 现象 | 排查点 |
|------|--------|
| 板子串口反复 `WiFi disconnected` | SSID/密码错;2.4G/5G 频段;WiFi 信号弱 |
| `HTTP -1` / `connect fail` | 服务端 IP 是否对;PC 防火墙是否放行 8000;板子和 PC 是否同网段 |
| `I2C scan` 扫不到设备 | 先烧 `board/i2c_scan`;S3-EYE 需确认代码里有 `pinMode(INPUT_PULLUP)` |
| 编译报 `'Wire' was not declared` | `#include "config.h"` 必须在 `#if USE_*` **之前**(否则宏未定义) |
| 编译报 `StaticJsonDocument` 不存在 | ArduinoJson 装成了 7.x,降到 6.x |
| 页面一直是"无数据" | 浏览器 `Network` 看 `/api/latest`;`Group ID` 是否与上传一致 |
| **改了 JS/CSS 但页面没变化** | 浏览器缓存了旧静态资源。已加 `no-store` 响应头;仍不生效就 `Ctrl+F5` 强刷 |
| **历史曲线一跳一跳** | 窗口滑动时旧点被挤出、新点进入,全体左移,而 x 轴动画被设为 `duration:0` → 硬瞬移;叠加每 200ms 整体替换 `datasets` 触发入场动画重放。已改为:真实时间轴 + 按绝对时间网格分桶 + 复用 dataset 对象 + 历史图独立降频到 1s |
| **核心下载极慢/失败** | 见 §6.3 |

### 6.3 ESP32 核心下载(国内网络)

ESP32 核心有 **1.5GB+**(工具链 394MB + riscv32 616MB + 8 个 libs 包),从 GitHub 拉经常失败。

**方法:改写本地索引走加速镜像**
```python
# 把 Arduino15/package_esp32_index.json 里的 GitHub URL 加镜像前缀
p = r'C:\Users\<你>\AppData\Local\Arduino15\package_esp32_index.json'
s = open(p, encoding='utf-8').read()
s = s.replace('"https://github.com/', '"https://ghproxy.net/https://github.com/')
open(p, 'w', encoding='utf-8').write(s)
```
大文件用 `curl -C -` 断点续传,放进 `Arduino15/staging/packages/` 让 arduino-cli 识别。

---

## 7. 目录结构

```
D:\kechengrenwu\123\
├── README.md                  # 本文件
├── .gitignore                 # 排除 config.h / data.json / venv
├── docs\
│   ├── arduino-ide-setup.md   # Arduino IDE 安装 + 打开 .ino + 烧录全流程(新手看这个)
│   ├── week2-verification.md  # 第 2 周验证报告(脚本自动生成,含原始输出)
│   └── week3-verification.md  # 第 3 周验证报告(按键闭环 + 离线本地确认)
│   ├── week4-verification.md  # 第 4 周验证报告(自然语言查询 + 不谎报成功)
│   ├── week5-verification.md  # 第 5 周验证报告(语音助手 + 离线授权录音)
│   ├── week6-verification.md  # 第 6 周验证报告(澄清/停止 + 迟到隔离)
│   ├── week7-verification.md  # 第 7 周验证报告(按需环境图像 + 采集时间)
│   ├── week8-verification.md  # 第 8 周验证报告(视觉反馈 + 人工纠错)
│   ├── week9-verification.md  # 第 9 周验证报告(主动询问 + 确认/忽略/冷却)
│   ├── week10-verification.md # 第 10 周验证报告(多源状态 + 观测≠当前)
│   └── 项目完整记录.md         # 开发全过程记录:功能/验证/排错/待办
├── board\
│   ├── imu_http\              # 主 sketch(文件夹名必须与 .ino 同名)
│   │   ├── imu_http.ino       # S3-EYE 采集 + WiFi 上传 + 重力自动校准
│   │   ├── config.h           # 你的实际配置(含 WiFi 密码,已被 gitignore)
│   │   └── config.h.example   # 配置模板
│   ├── lcd_key_probe\         # 探针:LCD 引脚 + 背光极性 + BOOT 键(第 3 周排错用)
│   └── key_scan\              # 探针:扫描板载按键实际 GPIO(确认 BOOT=GPIO0)
│   ├── i2c_scan\
│   │   └── i2c_scan.ino       # I2C 扫描 + 传感器识别(排查用)
│   ├── qma_diag\
│   │   └── qma_diag.ino       # QMA7981 诊断:量程扫描 + 原始值(排查数值不对时用)
│   ├── qma_stuck_diag\
│   │   └── qma_stuck_diag.ino # 传感器卡死诊断:寄存器 dump + 尝试各种恢复手段
│   └── serial_test\
│       └── serial_test.ino    # 最小串口测试(排查 USB CDC 是否正常)
├── build\                     # 编译产物(.bin/.elf/.map),已 gitignore
├── server\
│   ├── app.py                 # Flask 接收 + 查询 + 任务指令 + 事件 + 自然语言 + 图像 + 视觉反馈
│   ├── nlq.py                 # 第 4 周:意图解析(纯规则,可离线单测,含第7周 snapshot)
│   ├── vision.py              # 第 8 周:视觉基线(画面可用性/遮挡,启发式,未校准)
│   ├── inquiry.py             # 第 9 周:主动询问状态机(确认/忽略/冷却/迟到隔离)
│   ├── sources.py             # 第 10 周:多源观测状态(三时刻/四状态/缺失源)
│   ├── context.py             # 第 11 周:证据上下文(三层模型 + 有限规则 + 时间窗)
│   ├── preferences.py         # 第 12 周:提醒偏好(显式规则 + 去重 + 版本回退)
│   ├── runtime.py             # 第 13 周:运行位置清单 + 能力路由 + 推理接入记录
│   ├── offline.py             # 第 14 周:离线队列 + 五状态机 + 原始/补传时间
│   ├── chaos.py               # 第 15 周:异常序列注入 + 去重/过期/取消裁决
│   ├── usertest.py            # 第 16 周:体验测试记录与指标(不补造参与者)
│   ├── migration.py           # 第 17 周:模块迁移 + 前后对照 + 发布索引
│   ├── acceptance.py          # 第 18 周:现场验收 + 证据类型门控 + 未完成能力
│   ├── requirements.txt
│   ├── templates\index.html    # Web 页面(采集/事件/语音/图像/询问/多源/上下文/偏好卡片)
│   ├── static\
│   │   ├── css\style.css      # 样式
│   │   ├── js\                # config/utils/api/charts/voice/image/inquiry/sources/context_ui/preferences_ui/app
│   │   └── vendor\chart.umd.min.js  # Chart.js 本地化,不依赖 CDN
│   ├── images\                # 第 7 周:按需抓拍的 JPEG(运行时生成)
│   ├── images.jsonl           # 第 7/8 周图像元数据(request_id/双时刻/视觉判定/反馈)
│   ├── inquiries.jsonl        # 第 9 周主动询问记录(运行时生成)
│   ├── sources.jsonl          # 第 10 周多源观测事件(运行时生成)
│   ├── preferences.jsonl      # 第 12 周提醒偏好与版本记录(运行时生成)
│   ├── offline_queue.jsonl    # 第 14 周离线消息队列(运行时生成)
│   ├── chaos.jsonl            # 第 15 周异常序列回归记录(运行时生成)
│   ├── usertest.jsonl         # 第 16 周体验测试观察记录(运行时生成)
│   ├── migration.json         # 第 17 周迁移方案/对照/发布(运行时生成)
│   ├── acceptance.json        # 第 18 周现场验收记录(运行时生成)
│   ├── tasks.json             # 第 2 周任务持久化(运行时生成)
│   ├── events.json            # 第 3 周事件持久化(运行时生成)
│   └── data.json              # 运行时生成,落盘原始记录(**JSONL,每行一条**)
├── simulator\
│   └── send_sim.py            # PC 端模拟器(无板子时先用)
└── scripts\
    ├── start_server.bat       # 一键起服务(自动 venv + 端口检查)
    ├── start_demo.bat         # 一键起服务 + 模拟器(双窗口)
    ├── start_simulator.bat    # 仅起模拟器
    ├── find_local_ip.py       # 列本机 IPv4 + 给出 config.h 写法
    ├── health.py              # 探测 /api/health 和 /api/latest
    ├── verify_week2.py        # 第 2 周自动验证(17 项,--manual 跑人工项)
    ├── verify_week4.py        # 第 4 周自动验证(意图 + 数值一致性 + 动作类不谎报)
    ├── verify_week5.py        # 第 5 周自动验证(语音入口 + Vosk 离线 + TTS)
    ├── verify_week6.py        # 第 6 周自动验证(澄清/停止 + 迟到隔离)
    ├── verify_week7.py        # 第 7 周自动验证(图像上传/关联/隔离,21 项)
    ├── verify_week8.py        # 第 8 周自动验证(视觉判定/反馈闭环/诚实边界,22 项)
    ├── verify_week9.py        # 第 9 周自动验证(主动询问/确认忽略冷却/迟到隔离,29 项)
    ├── verify_week10.py       # 第 10 周自动验证(三时刻/四状态/补传/no_fix,30 项)
    ├── verify_week11.py       # 第 11 周自动验证(三层上下文/遮挡≠危险/推断vs观测,29 项)
    ├── verify_week12.py       # 第 12 周自动验证(去重/显式反馈/版本回退,28 项)
    ├── verify_image_ui.js     # 第 7/8 周图像卡片浏览器冒烟(9 项)
    ├── verify_week910_ui.js   # 第 9/10 周询问+多源卡片浏览器冒烟(18 项)
    ├── verify_week13.py       # 第 13 周自动验证(运行位置/断网路由/注入不冒充,30 项)
    ├── verify_week14.py       # 第 14 周自动验证(五状态/双重状态/补传时间/队列满,30 项)
    ├── verify_week1112_ui.js  # 第 11/12 周上下文+偏好卡片浏览器冒烟(14 项,BROWSER_BIN 可指定)
    ├── verify_week15.py       # 第 15 周自动验证(去重/取消过期不复活/五异常序列,19 项)
    ├── verify_week16.py       # 第 16 周自动验证(指标/失败保留/不补造/同伴标注,18 项)
    ├── verify_week17.py       # 第 17 周自动验证(可复用模块/迁移/前后对照/索引,13 项)
    ├── verify_week18.py       # 第 18 周自动验证(证据门控/视频模拟不认定/未完成,16 项)
    ├── verify_week1314_ui.js  # 第 13/14 周运行位置+离线卡片浏览器冒烟(16 项)
    ├── verify_week1518_ui.js  # 第 15-18 周联调+体验+迁移+验收卡片浏览器冒烟(18 项)
    ├── verify_robustness.py   # 全局健壮性回归(畸形 body 不 500/关键校验/前端静态一致性,16 项)
    ├── verify_ui.js           # Web UI 冒烟:puppeteer-core 驱动浏览器真实点击(--shots 产出演示截图)
    └── push_to_github.bat     # 一键推送到 GitHub
```

---

## 8. 辅助脚本速查

| 脚本 | 何时用 | 关键行 |
|------|--------|--------|
| `python scripts/find_local_ip.py` | 决定 `SERVER_HOST` 填啥时 | 列举本机 IPv4,给你一行 `#define` |
| `scripts\start_server.bat` | 想跑 Web 但不跑模拟器 | 自动 venv / 端口检查 |
| `scripts\start_demo.bat`     | "我啥都没但想看页面动起来" | 自动拉双窗口 |
| `scripts\start_simulator.bat` | 服务已起,只想加模拟器 | 启动 1 个窗口 |
| `python scripts/health.py`   | 怀疑服务挂了 / 配置错 | 打印 `/api/health` 与 `/api/latest`,给出 last_seen 时长 |
| `python scripts/verify_week2.py` | 第 2 周验收 | 自动跑 17 项并生成 `docs/week2-verification.md`;`--manual` 只跑需人工配合的 T5 |
| `node scripts/verify_ui.js --shots` | Web UI 层复验 | 用系统 Edge 无头浏览器**真实点击**页面按钮(任务采集、自然语言问答),并截取演示截图到 `docs/screenshots/`;依赖 `puppeteer-core`(见 `.workbuddy` node workspace),不需下载 Chromium |
| `python scripts/verify_week4.py` | 第 4 周验收 | 17 项:意图识别 + 统计数值与 `/api/stats` 逐位比对 + 动作类不谎报成功 |

---

## 9. 提交清单(对应周任务卡"提交与迁移")

- ✅ `board/imu_http/imu_http.ino` + `board/imu_http/config.h`(Wi-Fi 密码等敏感信息已剥离,改用 `config.h` 本地配置)
- ✅ `board/i2c_scan/i2c_scan.ino`(传感器识别记录:扫出 I²C 地址 `0x12` → QMA7981)
- ✅ `server/app.py` 等(含第 2 周任务 API)
- ✅ `server/data.json` 真实观测记录(已累计 1 万+ 条 `G03` 真实数据)
- ⚠️ **串口日志 / 页面截图** —— 待补,建议放在 `docs\` 下
- ✅ 个人修改说明 —— 见下
- ✅ 个人项目选定的设备数据 —— **QMA7981 三轴加速度**(非 6 轴,无陀螺仪;**无温度传感器**)

### 9.1 个人修改说明

相对课程原始模板,本项目做了这些改动:

**板端**(`board/imu_http/`)
1. **换传感器驱动**:板载是 **QMA7981**(I²C `0x12`),不是模板默认的 MPU6050(`0x68`)。自行实现驱动与量程换算。
2. **启动时重力自动校准**:静止时三轴模长恒等于 1g,据此反推真实 LSB 灵敏度(实测 414.2 LSB/g,标称 1024),兼容不同批次芯片的差异。
3. **采样/上传频率**:50ms 采样(20Hz)、200ms 上传(5Hz),`n_samples` 通常为 4;采样用 `while` 补帧,被 HTTP 拖长时把错过的采样补回。
4. **双单位上传**:同时发 `acc_*_g`(g)与 `acc_*`(m/s²),前端不用再换算。
5. **扩展字段**:增加 `rssi`、`n_samples`、`uptime_s`、`sensor` 型号。
6. **修复 USB CDC 串口阻塞**(关键):S3-EYE 主机未开串口监视器时 `Serial` 写入会阻塞主循环约 1.8s,导致上传从 5Hz 掉到 0.5Hz。加 `Serial.setTxTimeoutMs(0)` + 日志限流解决,详见 §6.1。
7. **命令通道**(第 2 周):轮询 `GET /api/command` 执行 `sample`/`pause`/`resume`,回执 `POST /api/ack`;端到端响应约 0.6s。

**服务端**(`server/app.py`)
8. 第 2 周任务 API 与状态机(`pending→received→completed/failed/timeout`),持久化到 `tasks.json`;**超时任务不回填旧数据**。
9. 静态资源返回 `no-store`,改完 JS/CSS 刷新即生效(否则浏览器一直用旧文件)。
10. `data.json` 采用 **JSONL**(每行一条)追加写,抗进程强杀、便于流式核对。
11. **第 4 周自然语言查询**:`server/nlq.py` 做规则式意图解析 —— 不调用大模型 API、断网可跑,
    并把命中的关键词一并返回(页面展示成标签),判错了用户一眼看得出而不是黑箱。
    执行端 `/api/nlq` 的动作类(`sample`/`pause`/`resume`)复用第 2 周的 `_new_task()`,
    与"点按钮"完全同一条代码路径;统计口径与 `/api/stats` 共用 `_describe_all()`,
    保证"问一句话"和"看统计表"永远是两个相同的数字。
12. 统计逻辑从 `/api/stats` 里抽成 `_filter_rows()` + `_describe_all()` 两个函数,
    `scripts/verify_week4.py` 会逐位比对两条路径的输出,改歪了立刻变红。

**前端**(`server/static/`)
11. Chart.js **本地化**到 `vendor/`,不依赖 CDN。
12. 刷新频率默认 200ms,实时窗口 300 点、历史 800 点,渲染帧率 144fps。
13. 历史图改用**真实时间轴** + 按绝对时间网格分桶聚合 + 复用 dataset 对象,消除窗口滑动时的跳格与闪烁(详见 §6.2)。