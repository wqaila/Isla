/**
 * config.js —— 全局配置集中管理
 * 所有阈值、频率、选项都放这里,避免散落在各处。
 */
const CONFIG = {
  // ---------- 服务器 ----------
  api: {
    latest: "/api/latest",
    history: "/api/history",
    stats: "/api/stats",
    exportCsv: "/api/export.csv",
    health: "/api/health",
    groups: "/api/groups",
    // 第 2 周:远程采集任务
    taskCreate: "/api/task",      // POST 创建任务
    taskGet: "/api/task",         // GET /api/task/<id> 查询状态
    taskList: "/api/tasks",       // GET /api/tasks 任务列表
    // 第 3 周:按键触发事件
    eventList: "/api/events",     // GET 事件列表(只含服务端真正收到过的)
    eventAck: "/api/event",       // POST /api/event/<id>/ack   回应
    eventCancel: "/api/event",    // POST /api/event/<id>/cancel 取消
    // 第 4 周:自然语言查询
    nlq: "/api/nlq",              // POST 一句话 → 解析 + 查询/下发
    // 第 5/6 周:语音助手
    voiceAsr: "/api/voice/asr",       // POST 授权录音文件识别(备用路径)
    voiceCancel: "/api/voice/cancel", // POST 取消当前语音交互
    voiceLog: "/api/voice/log",       // GET 交互日志(时序记录)
    // 第 7/8 周:按需环境图像 + 视觉反馈
    imageList: "/api/images",         // GET 图像列表(元数据)
    imageGet: "/api/image",           // GET /api/image/<id> 取 JPEG
    imageAnalysis: "/api/image",      // GET /api/image/<id>/analysis 视觉判定
    imageFeedback: "/api/image",      // POST /api/image/<id>/feedback 人工纠错
    // 第 9 周:主动询问
    inquiryGet: "/api/inquiry",       // GET 当前询问
    inquiryList: "/api/inquiries",    // GET 询问历史
    inquiryCreate: "/api/inquiry",    // POST 手动触发(演示三类场景)
    inquiryRuntime: "/api/inquiry/runtime", // GET 运行位置说明
    // 第 10 周:多源状态
    sources: "/api/sources",          // GET 多源状态
    sourceEvent: "/api/source/event", // POST 观测/补传事件
    sourceHistory: "/api/source/history", // GET 原始观测历史
    // 第 11 周:多源证据上下文
    context: "/api/context",          // GET 三层上下文
    contextExplain: "/api/context/explain", // GET 可解释回复
    // 第 12 周:提醒偏好
    prefs: "/api/prefs",              // GET 当前偏好
    prefsFeedback: "/api/prefs/feedback", // POST 用户纠错/偏好
    prefsReset: "/api/prefs/reset",   // POST 恢复默认
    prefsHistory: "/api/prefs/history", // GET 配置版本与回退记录
    prefsRollback: "/api/prefs/rollback", // POST 回退到配置版本
    // 第 13 周:运行位置与能力路由
    runtimeMap: "/api/runtime/map",      // GET 三层运行位置 + 能力表
    runtimeRoute: "/api/runtime/route",  // GET 能力路由
    runtimeRecords: "/api/runtime/inference-record", // GET/POST 推理接入记录
    // 第 14 周:离线队列与补传
    offlineQueue: "/api/offline/queue",  // GET 队列状态
    offlineEnqueue: "/api/offline/enqueue", // POST 入队
    offlineFlush: "/api/offline/flush",  // POST 补传
    offlineEvent: "/api/offline/event",  // POST 状态注入(断网/恢复/队列满)
    // 第 15 周:异常序列注入与联调
    chaosSequence: "/api/chaos/sequence", // GET 异常序列清单
    chaosInject: "/api/chaos/inject",     // POST 运行异常序列
    chaosReport: "/api/chaos/report",     // GET 回归报告
    // 第 16 周:体验测试
    usertestTasks: "/api/usertest/tasks",   // GET 测试任务
    usertestRecord: "/api/usertest/record", // POST 观察记录
    usertestMetrics: "/api/usertest/metrics", // GET 指标
    usertestReport: "/api/usertest/report", // GET 报告
    // 第 17 周:模块迁移
    migrationModules: "/api/migration/modules", // GET 可复用模块
    migrationPlan: "/api/migration/plan",       // POST 迁移方案
    migrationCompare: "/api/migration/compare", // GET 修改前后对照
    migrationIndex: "/api/migration/index",     // GET 发布索引
    // 第 18 周:现场验收
    acceptanceRun: "/api/acceptance/run",     // POST 运行核心任务
    acceptanceReport: "/api/acceptance/report", // GET 验收报告
    acceptanceGaps: "/api/acceptance/gaps",   // GET 未完成能力
  },

  // ---------- 环境图像与视觉反馈(第 7/8 周) ----------
  image: {
    listLimit: 8,            // 图像列表展示条数
    autoRefreshMs: 5000,     // 图像列表轮询间隔(图像不是高频数据,5s 足够)
  },

  // ---------- 主动询问(第 9 周) ----------
  inquiry: {
    pollIntervalMs: 1500,    // 当前询问轮询间隔
  },

  // ---------- 上下文 / 偏好(第 11/12 周) ----------
  context: {
    pollIntervalMs: 4000,    // 上下文不是高频数据
  },

  // ---------- 远程采集任务 ----------
  task: {
    pollIntervalMs: 1000,    // 任务状态轮询间隔
    pollTimeoutMs: 20000,    // 前端等待任务完成的上限(超时后不再轮询,以服务器状态为准)
    historyLimit: 5,         // 最近任务列表条数
  },

  // ---------- 语音助手(第 5/6 周) ----------
  voice: {
    lang: "zh-CN",           // 识别语言
    holdMs: 400,             // 按住超过这么久算"按住说话",否则算"点击切换"
    maxRecordMs: 20000,      // 单次录音上限(到点自动结束,防止忘按停止)
    injectDelayMs: 6000,     // "慢响应演示"注入的延迟(复现迟到)
    historyLimit: 8,         // 最近会话列表条数
  },

  // ---------- 默认值 ----------
  defaultGroupId: "G03",
  storageKeyGroup: "imu_group_id",       // Group ID 持久化
  storageKeyFreq: "imu_refresh_ms",      // 刷新频率持久化

  // ---------- 数据刷新频率(ms) ----------
  // 板端 5Hz(200ms)上传,前端默认 200ms 拉取,保证每个新数据点都能被及时取到。
  refreshOptions: [
    { label: "100ms", value: 100 },
    { label: "200ms", value: 200 },
    { label: "500ms", value: 500 },
    { label: "1s", value: 1000 },
    { label: "2s", value: 2000 },
  ],
  defaultRefreshMs: 200,

  // ---------- 图表 ----------
  chart: {
    // 板端 5Hz(200ms)上传,300 点 ≈ 60 秒窗口,兼顾流畅与信息量
    maxPoints: 300,
    yPadding: 0.15,         // Y 轴上下留白比例

    // 渲染帧率:用 requestAnimationFrame 驱动,按此帧率节流重绘。
    // 数据本身只有 5Hz,没必要 144fps 反复 update()(在窄容器/预览面板里
    // 会因频繁重排表现为整页抖动);60fps 足够平滑。
    fps: 60,

    // 曲线动画时长(ms):略小于数据到达间隔(200ms),
    // 避免上一段动画还没走完就来新点导致跳变或堆积
    animationMs: 150,

    // 历史图数据量大,单独限制点数与帧率,避免卡顿
    historyMaxPoints: 800,
    historyFps: 60,

    // 历史图的刷新间隔(ms)。
    // 实时曲线跟数据走(200ms);历史是"分析视图",1s 更新一次足够,
    // 更新太勤反而整条线一直在平移,看着就是一跳一跳。
    historyRefreshMs: 1000,
  },

  // ---------- 设备在线状态判定(基于最后收到数据的时间) ----------
  // 注意:不依赖网页刷新时间,而是用服务端的 received_at_ms
  deviceState: {
    onlineMs: 5000,         // <5s   → 在线
    delayedMs: 30000,       // <30s  → 延迟;  >=30s → 离线
  },

  // ---------- 异常检测阈值(集中配置) ----------
  thresholds: {
    // 合加速度合理范围(单位 m/s²)。静止约 9.8,剧烈晃动可到 30+
    magMin: 2.0,
    magMax: 40.0,
    // 单轴绝对值上限
    axisMax: 40.0,
    // RSSI 过低告警(dBm)
    rssiWeak: -85,
    // 数据延迟告警(ms)
    staleMs: 10000,
    // 采样频率异常范围(Hz)
    hzMin: 0.5,
    hzMax: 5.0,
    // 时间戳异常:相邻时间差超过此值算异常间隔
    tsGapMs: 3000,
    // 数据质量分低于此值告警
    qualityMin: 70,
  },

  // ---------- 历史数据时间范围 ----------
  historyRanges: [
    { label: "最近 1 分钟", value: 60 * 1000 },
    { label: "最近 5 分钟", value: 5 * 60 * 1000 },
    { label: "最近 30 分钟", value: 30 * 60 * 1000 },
    { label: "最近 1 小时", value: 60 * 60 * 1000 },
    { label: "全部数据", value: 0 },       // 0 = 不限时间
  ],
  defaultHistoryRange: 5 * 60 * 1000,

  // ---------- 图表配色(X/Y/Z 用不同颜色区分) ----------
  colors: {
    x: "#e5484d",
    y: "#2f8f4e",
    z: "#3b6fd4",
    mag: "#8b5cf6",
    rssi: "#d97706",
  },
};
