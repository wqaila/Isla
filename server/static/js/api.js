/**
 * api.js —— API 请求层
 * 所有与后端的通信都走这里,便于统一处理错误和节流。
 * 复用现有 API(/api/latest、/api/history),新增接口向后兼容。
 */
const Api = (() => {
  const { nowMs } = Utils;

  /** 统一 fetch 包装:超时 + 错误归一化 */
  async function request(url, { timeoutMs = 8000 } = {}) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const resp = await fetch(url, { signal: ctrl.signal, cache: "no-store" });
      if (!resp.ok) {
        return { ok: false, error: `HTTP ${resp.status}`, status: resp.status };
      }
      const json = await resp.json();
      return json;
    } catch (e) {
      const msg = e && e.name === "AbortError" ? "请求超时" : (e && e.message) || "网络错误";
      return { ok: false, error: msg };
    } finally {
      clearTimeout(timer);
    }
  }

  /** 最新一条 */
  function latest(groupId) {
    const u = `${CONFIG.api.latest}?group_id=${encodeURIComponent(groupId)}&_=${nowMs()}`;
    return request(u);
  }

  /** 历史记录(支持时间范围) */
  function history(groupId, { sinceMs = 0, limit = 200 } = {}) {
    let u = `${CONFIG.api.history}?group_id=${encodeURIComponent(groupId)}&limit=${limit}`;
    if (sinceMs > 0) u += `&since_ms=${sinceMs}`;
    u += `&_=${nowMs()}`;
    return request(u, { timeoutMs: 12000 });
  }

  /** 统计 */
  function stats(groupId, { sinceMs = 0 } = {}) {
    let u = `${CONFIG.api.stats}?group_id=${encodeURIComponent(groupId)}`;
    if (sinceMs > 0) u += `&since_ms=${sinceMs}`;
    u += `&_=${nowMs()}`;
    return request(u, { timeoutMs: 12000 });
  }

  /** 服务健康 */
  function health() {
    return request(`${CONFIG.api.health}?_=${nowMs()}`, { timeoutMs: 5000 });
  }

  /** 分组列表 */
  function groups() {
    return request(`${CONFIG.api.groups}?_=${nowMs()}`);
  }

  /** CSV 导出下载地址(交给浏览器直接下载) */
  function exportCsvUrl(groupId, { sinceMs = 0, limit = 20000 } = {}) {
    let u = `${CONFIG.api.exportCsv}?group_id=${encodeURIComponent(groupId)}&limit=${limit}`;
    if (sinceMs > 0) u += `&since_ms=${sinceMs}`;
    return u;
  }

  /** POST JSON(远程采集任务用) */
  async function postJson(url, body, { timeoutMs = 8000 } = {}) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const resp = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal: ctrl.signal,
        cache: "no-store",
      });
      if (!resp.ok) {
        let detail = `HTTP ${resp.status}`;
        try {
          const j = await resp.json();
          if (j && j.error) detail = j.error;
        } catch (_) { /* 保留 HTTP 状态码 */ }
        return { ok: false, error: detail, status: resp.status };
      }
      return await resp.json();
    } catch (e) {
      const msg = e && e.name === "AbortError" ? "请求超时" : (e && e.message) || "网络错误";
      return { ok: false, error: msg };
    } finally {
      clearTimeout(timer);
    }
  }

  /** 创建远程采集任务。action: sample | pause | resume */
  function createTask(groupId, action = "sample") {
    return postJson(CONFIG.api.taskCreate, { group_id: groupId, action });
  }

  /** 查询单个任务状态 */
  function getTask(requestId) {
    return request(`${CONFIG.api.taskGet}/${encodeURIComponent(requestId)}?_=${nowMs()}`);
  }

  /** 任务列表(最近 N 条,按分组过滤) */
  function tasks(groupId, { limit = 5 } = {}) {
    const u = `${CONFIG.api.taskList}?group_id=${encodeURIComponent(groupId)}&limit=${limit}&_=${nowMs()}`;
    return request(u);
  }

  /** 事件列表(第 3 周)。只含服务端真正收到过的事件 —— 断网期间板端的
   *  本地触发不会出现在列表里,这正是"本地确认 ≠ 远端收到"的体现。 */
  function events(groupId, { limit = 10 } = {}) {
    const u = `${CONFIG.api.eventList}?group_id=${encodeURIComponent(groupId)}&limit=${limit}&_=${nowMs()}`;
    return request(u);
  }

  /** 回应某个事件 */
  function ackEvent(eventId, note = "") {
    return postJson(`${CONFIG.api.eventAck}/${encodeURIComponent(eventId)}/ack`, { note });
  }

  /** 取消某个事件 */
  function cancelEvent(eventId, note = "") {
    return postJson(`${CONFIG.api.eventCancel}/${encodeURIComponent(eventId)}/cancel`, { note });
  }

  /** 自然语言查询(第 4 周)。
   *  服务端最多等板端回执 12 秒,所以这里超时给到 20 秒。 */
  /** 自然语言查询。extra: {channel, sessionId, inputEndMs, delayMs}(第 5/6 周语音入口用) */
  function nlqQuery(text, { groupId = "", wait = true, channel = "", sessionId = "",
                            inputEndMs = null, delayMs = 0 } = {}) {
    return postJson(CONFIG.api.nlq, {
      text, group_id: groupId, wait,
      channel: channel || undefined,
      session_id: sessionId || undefined,
      input_end_ms: inputEndMs || undefined,
      delay_ms: delayMs || undefined,
    }, { timeoutMs: 30000 });
  }

  /** 第 5 周:授权录音文件识别(备用路径,服务器离线 Vosk)。file: File(input[type=file]) */
  async function voiceAsr(file) {
    try {
      const fd = new FormData();
      fd.append("audio", file, file.name || "recording.wav");
      const resp = await fetch(CONFIG.api.voiceAsr, { method: "POST", body: fd, cache: "no-store" });
      const json = await resp.json().catch(() => ({}));
      if (!resp.ok || !json.ok) {
        return { ok: false, error: json.error || `HTTP ${resp.status}` };
      }
      return json;
    } catch (e) {
      return { ok: false, error: (e && e.message) || "网络错误" };
    }
  }

  /** 第 6 周:取消当前语音交互 */
  function voiceCancel(sessionId, requestId) {
    return postJson(CONFIG.api.voiceCancel, {
      session_id: sessionId || "", request_id: requestId || "",
    });
  }

  /** 第 6 周:交互日志(时序记录) */
  function voiceLog(limit = 8) {
    return request(`${CONFIG.api.voiceLog}?limit=${limit}&_=${nowMs()}`);
  }

  // ---------- 第 7/8 周:环境图像与视觉反馈 ----------
  /** 图像列表(元数据,不含二进制)。可按 request_id 精确过滤。 */
  function images(groupId, { limit = 8, requestId = "" } = {}) {
    let u = `${CONFIG.api.imageList}?limit=${limit}&_=${nowMs()}`;
    if (groupId) u += `&group_id=${encodeURIComponent(groupId)}`;
    if (requestId) u += `&request_id=${encodeURIComponent(requestId)}`;
    return request(u);
  }
  /** 图像 URL(<img src> 直接用) */
  function imageUrl(imageId) {
    return `${CONFIG.api.imageGet}/${encodeURIComponent(imageId)}`;
  }
  /** 单张图的视觉判定 + 输入/结果/反馈 */
  function imageAnalysis(imageId) {
    return request(`${CONFIG.api.imageAnalysis}/${encodeURIComponent(imageId)}/analysis?_=${nowMs()}`);
  }
  /** 人工纠错入口 */
  function imageFeedback(imageId, correctLabel, note = "") {
    return postJson(`${CONFIG.api.imageFeedback}/${encodeURIComponent(imageId)}/feedback`,
                    { correct_label: correctLabel, note });
  }

  // ---------- 第 9 周:主动询问 ----------
  function inquiryCurrent(groupId) {
    let u = `${CONFIG.api.inquiryGet}?_=${nowMs()}`;
    if (groupId) u += `&group_id=${encodeURIComponent(groupId)}`;
    return request(u, { timeoutMs: 6000 });
  }
  function inquiries(groupId, limit = 20) {
    let u = `${CONFIG.api.inquiryList}?limit=${limit}&_=${nowMs()}`;
    if (groupId) u += `&group_id=${encodeURIComponent(groupId)}`;
    return request(u);
  }
  function inquiryConfirm(inquiryId, channel = "button", note = "") {
    return postJson(`${CONFIG.api.inquiryGet}/${encodeURIComponent(inquiryId)}/confirm`,
                    { channel, note });
  }
  function inquiryIgnore(inquiryId, channel = "button", note = "") {
    return postJson(`${CONFIG.api.inquiryGet}/${encodeURIComponent(inquiryId)}/ignore`,
                    { channel, note });
  }
  function inquiryCreate(scenario, groupId) {
    return postJson(CONFIG.api.inquiryCreate, { scenario, group_id: groupId });
  }
  function inquiryRuntime() {
    return request(`${CONFIG.api.inquiryRuntime}?_=${nowMs()}`);
  }

  // ---------- 第 10 周:多源状态 ----------
  function sources(groupId, staleMs) {
    let u = `${CONFIG.api.sources}?_=${nowMs()}`;
    if (groupId) u += `&group_id=${encodeURIComponent(groupId)}`;
    if (staleMs) u += `&stale_ms=${staleMs}`;
    return request(u);
  }
  function sourceEvent(body) {
    return postJson(CONFIG.api.sourceEvent, body);
  }
  function sourceHistory(sourceName, groupId, limit = 20) {
    let u = `${CONFIG.api.sourceHistory}?limit=${limit}&_=${nowMs()}`;
    if (sourceName) u += `&source=${encodeURIComponent(sourceName)}`;
    if (groupId) u += `&group_id=${encodeURIComponent(groupId)}`;
    return request(u);
  }

  // ---------- 第 11 周:上下文 ----------
  function context(groupId) {
    let u = `${CONFIG.api.context}?_=${nowMs()}`;
    if (groupId) u += `&group_id=${encodeURIComponent(groupId)}`;
    return request(u);
  }
  function contextExplain(groupId) {
    let u = `${CONFIG.api.contextExplain}?_=${nowMs()}`;
    if (groupId) u += `&group_id=${encodeURIComponent(groupId)}`;
    return request(u);
  }

  // ---------- 第 12 周:偏好 ----------
  function prefs(groupId) {
    let u = `${CONFIG.api.prefs}?_=${nowMs()}`;
    if (groupId) u += `&group_id=${encodeURIComponent(groupId)}`;
    return request(u);
  }
  function prefsFeedback(body) { return postJson(CONFIG.api.prefsFeedback, body); }
  function prefsReset(body) { return postJson(CONFIG.api.prefsReset, body || {}); }
  function prefsHistory(groupId, limit = 20) {
    let u = `${CONFIG.api.prefsHistory}?limit=${limit}&_=${nowMs()}`;
    if (groupId) u += `&group_id=${encodeURIComponent(groupId)}`;
    return request(u);
  }
  function prefsRollback(groupId, toVersion) {
    return postJson(CONFIG.api.prefsRollback, { group_id: groupId, to_version: toVersion });
  }

  // ---------- 第 13 周:运行位置与能力 ----------
  function runtimeMap() { return request(`${CONFIG.api.runtimeMap}?_=${nowMs()}`); }
  function runtimeRoute(capability, online) {
    return request(`${CONFIG.api.runtimeRoute}?capability=${encodeURIComponent(capability)}&online=${online}&_=${nowMs()}`);
  }
  function runtimeRecords(includeInjected = true) {
    return request(`${CONFIG.api.runtimeRecords}?include_injected=${includeInjected}&_=${nowMs()}`);
  }
  function runtimeInferenceRecord(body) { return postJson(CONFIG.api.runtimeRecords, body); }

  // ---------- 第 14 周:离线队列 ----------
  function offlineQueue() { return request(`${CONFIG.api.offlineQueue}?_=${nowMs()}`); }
  function offlineEnqueue(body) { return postJson(CONFIG.api.offlineEnqueue, body); }
  function offlineFlush(body) { return postJson(CONFIG.api.offlineFlush, body || {}); }
  function offlineEvent(event, detail) {
    return postJson(CONFIG.api.offlineEvent, { event, detail: detail || "" });
  }

  // ---------- 第 15 周:异常联调 ----------
  function chaosSequences() { return request(`${CONFIG.api.chaosSequence}?_=${nowMs()}`); }
  function chaosInject(sequence) { return postJson(CONFIG.api.chaosInject, { sequence }); }
  function chaosReport() { return request(`${CONFIG.api.chaosReport}?_=${nowMs()}`); }

  // ---------- 第 16 周:体验测试 ----------
  function usertestTasks() { return request(`${CONFIG.api.usertestTasks}?_=${nowMs()}`); }
  function usertestRecord(body) { return postJson(CONFIG.api.usertestRecord, body); }
  function usertestMetrics() { return request(`${CONFIG.api.usertestMetrics}?_=${nowMs()}`); }
  function usertestReport() { return request(`${CONFIG.api.usertestReport}?_=${nowMs()}`); }

  // ---------- 第 17 周:模块迁移 ----------
  function migrationModules() { return request(`${CONFIG.api.migrationModules}?_=${nowMs()}`); }
  function migrationPlan(body) { return postJson(CONFIG.api.migrationPlan, body); }
  function migrationCompare() { return request(`${CONFIG.api.migrationCompare}?_=${nowMs()}`); }
  function migrationIndex() { return request(`${CONFIG.api.migrationIndex}?_=${nowMs()}`); }

  // ---------- 第 18 周:现场验收 ----------
  function acceptanceRun(body) { return postJson(CONFIG.api.acceptanceRun, body || {}); }
  function acceptanceReport() { return request(`${CONFIG.api.acceptanceReport}?_=${nowMs()}`); }
  function acceptanceGaps() { return request(`${CONFIG.api.acceptanceGaps}?_=${nowMs()}`); }

  return { request, postJson, latest, history, stats, health, groups, exportCsvUrl,
           createTask, getTask, tasks, events, ackEvent, cancelEvent, nlqQuery,
           voiceAsr, voiceCancel, voiceLog,
           images, imageUrl, imageAnalysis, imageFeedback,
           inquiryCurrent, inquiries, inquiryConfirm, inquiryIgnore, inquiryCreate, inquiryRuntime,
           sources, sourceEvent, sourceHistory,
           context, contextExplain, prefs, prefsFeedback, prefsReset, prefsHistory, prefsRollback,
           runtimeMap, runtimeRoute, runtimeRecords, runtimeInferenceRecord,
           offlineQueue, offlineEnqueue, offlineFlush, offlineEvent,
           chaosSequences, chaosInject, chaosReport,
           usertestTasks, usertestRecord, usertestMetrics, usertestReport,
           migrationModules, migrationPlan, migrationCompare, migrationIndex,
           acceptanceRun, acceptanceReport, acceptanceGaps };
})();
