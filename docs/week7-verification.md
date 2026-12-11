# 第 7 周验证记录 — 按需获取一张环境图像

> 日期:2026-12-11
> 范围:
> - 板端 `board/imu_http/imu_http.ino`(OV2640 懒初始化 + snapshot 任务抓拍上传)
> - 服务端 `server/app.py`(`/api/image` 系列接口 + request_id 关联 + 采集时间)
> - 前端 `static/js/image.js` + `templates/index.html`(环境图像卡片)
> - 配置 `board/imu_http/config.h.example`(`ENABLE_CAMERA` 模板)
> 自动脚本:`scripts/verify_week7.py` → **21/21 通过**
> 真机:新板 COM10 烧录摄像头固件 → **真实抓拍成功**(详见第五节)
> 浏览器:`scripts/verify_image_ui.js` → **9/9 通过**

---

## 一、本周问题与实现

**用户请求查看环境时,系统如何说明采集是否成功、采到的是哪一时刻的画面?**

核心纪律:**一张图只由一次明确的 snapshot 任务产生,带唯一 request_id 与两个时间戳**。

1. **只在请求时取图**:板端收到 `action=snapshot` 任务才初始化摄像头、抓一张 QVGA JPEG;
   平时不做周期图像采集。触发条件 = 用户点「📷 抓拍一张」或说「抓拍一张环境照片」或按键教学事件;
   停止条件 = 任务完成/失败/取消,或关闭 `ENABLE_CAMERA`。
2. **关联请求与两个时刻**:每张图在 `images.jsonl` 里记录
   `request_id`、`ts_ms`(板端采集时刻,靠 `/api/command` 的 `server_time_ms` 对表换算)、
   `received_at_ms`(服务端接收时刻)与差值 `capture_to_server_ms` —— 能明确回答"哪一时刻的画面"。
3. **四态反馈**:采集中(ack received:"capturing")→ 采集成功(ack completed + 图)/
   采集失败(ack failed:初始化/抓拍/上传失败)/ 遮挡不可用(经第 8 周视觉基线判定),
   前端图像卡片逐条呈现。
4. **失败保持明确**:`/api/ack stage=failed` 置 `failed`,后续即便来图也不回退(图只标 late)。

## 二、当堂验证要求的逐项落实

| 任务卡要求 | 实现 | 自动验证 |
|---|---|---|
| 在既有任务/存储服务中增加按需图像采集 | 复用第 2 周 `_new_task(action=snapshot)` + 板端 `poll_command` 的 snapshot 分支 | W7-1 |
| 关联请求、图像记录与采集时间 | `images.jsonl`:request_id / ts_ms / received_at_ms / capture_to_server_ms | W7-2(6 项) |
| 上次成功图像不得标为本次成功 | 按 `request_id` 精确取图(`_find_image_of_task` + `/api/images?request_id=`),绝不取"最近一张" | W7-3(3 项) |
| 采集失败保持明确状态 | failed 不因迟到图回退,失败原因(note)保留 | W7-5(2 项) |
| 迟到结果隔离(承接第 6 周) | 取消/超时后到的图标 `late=True`,任务状态不动 | W7-4(4 项) |
| 授权历史图标为回放 | `POST /api/image/replay` 强制 `source=replay`,不关联任务成功 | W7-6(2 项) |
| 图像可回看 | `GET /api/image/<id>` 返回 JPEG 二进制 | W7-7(2 项) |
| 语言入口也能下发抓拍 | nlq `snapshot` 意图置于 `sample` 之前,防"抓"字误判 | W7-3b |

## 三、自动验证结果(21/21)

| 分组 | 结果 |
|---|---|
| W7-1 快照任务创建 | ✅ action=snapshot、初始 pending |
| W7-2 上传与关联 | ✅ 返回 image_id、非迟到、request_id 关联、ts_ms 保留、采集/接收时刻分离(差 3063ms) |
| W7-3 精确关联 | ✅ 新任务查不到旧图、nlq 识别 snapshot、回答不引用旧图 |
| W7-4 迟到隔离 | ✅ late=True、任务仍 cancelled、late_ack=True、无 completed_at |
| W7-5 失败状态 | ✅ 仍 failed、失败原因保留 |
| W7-6 回放 | ✅ source=replay、不关联任务 |
| W7-7 取回 | ✅ JPEG magic FFD8、5901 字节 |

复现:`server/.venv/Scripts/python.exe scripts/verify_week7.py`

## 四、实现要点与设计取舍

- **懒初始化摄像头**:`camera_init_once()` 只在第一次 snapshot 时执行,失败如实回 `ack failed`,
  不影响 IMU 主链路;板载 OV2640 QVGA JPEG(320×240, quality=12),帧缓冲放 PSRAM。
- **图像落盘与保留**:JPEG 存 `server/images/`,元数据存 `images.jsonl`;超过 `MAX_IMAGES=60`
  删最旧文件,保证"最少保留"且不无限占盘。
- **回执与图像分离**:图像上传(`/api/image`)只负责存图与关联,**不改任务状态**;
  任务状态由 `/api/ack` 唯一决定 —— 这样"采集中/成功/失败"不会自相矛盾。
- **捕获时刻的可信度**:板子无 RTC,靠 `/api/command` 下发的 `server_time_ms` 对表,
  误差只剩 HTTP 单程;未对上表时 ts_ms 退化为 `millis()`,页面仍显示但可看出偏差。

## 五、真机复验(✅ 2026-12-11 已完成)

自动脚本用生成的 JPEG 模拟板端上传,验证服务端链路;随后在**新板(第二块 ESP32-S3-EYE,
型号相同,COM10)**上真机跑通:

1. **烧录摄像头固件**:
   ```
   arduino-cli compile --fqbn "esp32:esp32:esp32s3:CDCOnBoot=cdc,PSRAM=opi" board/imu_http
   # Sketch uses 1123159 bytes (85%) — 编译通过
   arduino-cli upload -p COM10 --fqbn "esp32:esp32:esp32s3:CDCOnBoot=cdc,PSRAM=opi" board/imu_http
   # Wrote 1123312 bytes, Hash verified, Hard resetting via RTS pin
   ```
   前置:Arduino 库目录需有 `esp32-camera`(已从 GitHub 克隆到
   `C:/Users/user/Documents/Arduino/libraries/esp32-camera`,库索引里没有该库)。
2. **真实抓拍成功**:`POST /api/task {action:snapshot}` → 板端领取 → 抓一张 320×240 QVGA JPEG
   上传 → ack completed。图像 `img-1796955675612-7c0b0d`,3774 字节。
   - `ts_ms=1796955675487`(板端采集)、`received_at_ms=1796955675612`(服务端接收)、
     **capture_to_server_ms=125 ms** —— 两个时刻真实分离且差值合理,能回答"哪一时刻的画面"。
   - 画面是一台手机/设备的暗光照片,有可辨识结构;视觉基线判 `usable` conf=0.758,合理。
3. **自然语言闭环**:说「抓拍一张环境照片」(NLQ wait=true)→ 1770 ms 内完成,
   回答:"抓拍成功(画面采于 10:22:36):画面判定:画面可用(置信度 0.85,这是未校准的置信度、
   不是准确率)…" —— 触发、抓拍、判定、可理解反馈全链路打通。

**发现并修复的真 bug:抓拍后 IMU 归零(2026-12-11)**

真机复验后一段时间发现板子持续上报 `acc=(0,0,0)` 但 `status=ok`。定位:

- OV2640 的 SCCB(SDA=GPIO4/SCL=GPIO5)与 QMA7981 的 I2C **共用同一对引脚**;
  旧版摄像头初始化后不释放,抓拍后 SCCB 长期占用总线 → IMU 读出全 0。
- `qma_read_raw()` 忽略 I2C 读失败返回值,`qma_read()` 永远 true → 全 0 被当 0g 报 ok(静默错误)。
- 硬复位可恢复、触发 snapshot 可稳定复现,确认是抓拍引起。

修复(见项目记录 §四.4):`qma_read_raw` 返回 bool 且拒绝全零;抓完帧立即
`esp_camera_deinit()` + `Wire.end()/begin()` + 重新校准,把 I2C 归还 QMA,HTTP 上传延后。
**重烧后连续 3 次抓拍,IMU 仍为 9.76/9.88/9.96 m/s²**,串口可见
`[CAM] I2C handed back to QMA (sensor_ok=1)` 与持续正常 `[UP]` 读数。

**仍需人工操作的边界场景**(非阻塞):

- 用手挡住镜头再抓一张 → 第 8 周基线应判"遮挡/不可用"(依赖真人遮挡动作)。

## 六、触发条件与停止条件(提交与迁移要求)

- **触发**:页面按钮 / 自然语言「抓拍一张」/ 教学按键事件;均生成独立 request_id 的 snapshot 任务。
- **停止**:任务完成/失败/取消后不再抓;`/api/voice/cancel` 可取消未执行的 snapshot;
  关闭 `ENABLE_CAMERA` 彻底停用。板端无周期抓拍逻辑。
