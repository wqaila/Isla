/**
 * image.js —— 第 7/8 周:按需环境图像 + 视觉反馈闭环
 *
 * 职责:
 *  - 点「抓拍一张」→ 走 /api/task(action=snapshot) 下发任务,轮询到终态;
 *  - 拉取图像列表,按 request_id 精确关联(上次成功的图不算本次成功);
 *  - 展示视觉判定:标签 + 置信度(明确写"不是准确率")+ 依据 + 模型版本;
 *  - 拒识/低分时说"无法确定",给「重新抓拍」入口;
 *  - 人工纠错入口:纠正标签 + note,保留输入/结果/反馈三者对应。
 *
 * 依赖:CONFIG / Utils / Api;通过 window.App.groupId() 取当前分组,
 * 并在抓拍后调用 window.App.reloadTaskHistory() 让任务卡片同步。
 */
const ImageView = (() => {
  const $ = Utils.$;

  const state = {
    images: [],
    selectedId: null,
    selected: null,      // 当前选中图的 analysis(输入/结果/反馈)
    pollTimer: null,
    taskPollTimer: null,
    busy: false,
  };

  const LABEL_CN = {
    usable: "画面可用", occluded: "遮挡/不可用", dark: "过暗",
    bright: "过曝", unknown: "无法确定",
  };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function groupId() {
    return (window.App && window.App.groupId()) || CONFIG.defaultGroupId;
  }

  function toast(msg) {
    if (window.App && window.App.toast) window.App.toast(msg);
  }

  // ---------- 视觉判定渲染 ----------
  function visionBadge(v) {
    if (!v || v.error) return '<span class="vbadge unknown">解析失败</span>';
    const label = v.label || "unknown";
    const cls = ["usable", "occluded", "dark", "bright", "unknown"].includes(label) ? label : "unknown";
    const cn = v.label_cn || LABEL_CN[label] || label;
    return `<span class="vbadge ${cls}">${esc(cn)}</span>`;
  }

  function visionHtml(v) {
    if (!v || v.error) {
      return `<div class="vis-empty muted">${esc((v && v.error) || "暂无视觉判定")}</div>`;
    }
    const conf = typeof v.confidence === "number" ? v.confidence.toFixed(2) : "—";
    const rejected = v.rejected
      ? '<span class="vis-reject">拒识:置信度不足,系统不做判断</span>' : "";
    const reasons = (v.reasons || []).map((r) => `<li>${esc(r)}</li>`).join("");
    const f = v.features || {};
    return `
      <div class="vis-head">
        ${visionBadge(v)}
        <span class="vis-conf">置信度 <b>${esc(conf)}</b></span>
        ${rejected}
      </div>
      <ul class="vis-reasons">${reasons}</ul>
      <div class="vis-features muted">
        亮度 ${esc(f.brightness)} · 对比度 ${esc(f.contrast)} · 边缘 ${esc(f.edge_std)} · 颜色 ${esc(f.color_std)}
      </div>
      <div class="vis-note muted">${esc(v.note || "")}</div>
      <div class="vis-model muted">模型:${esc(v.model_version || "—")}</div>`;
  }

  // ---------- 主图 + 反馈区 ----------
  function renderSelected() {
    const box = $("imageDetail");
    if (!box) return;
    const sel = state.selected;
    if (!sel) {
      box.innerHTML = '<div class="muted">还没有选中图像。抓拍一张,或从下方列表点选。</div>';
      return;
    }
    const input = sel.input || {};
    const result = sel.result || {};
    const fb = sel.feedback;
    const captured = input.ts_ms ? Utils.fmtDateTime(input.ts_ms) : "未知";
    const received = input.received_at_ms ? Utils.fmtDateTime(input.received_at_ms) : "未知";
    const src = input.source === "replay" ? '<span class="vbadge unknown">回放(不计真实证据)</span>' : "";
    const late = sel.late ? '<span class="vbadge failed">迟到结果(不算本次成功)</span>' : "";
    const fbHtml = fb ? `
      <div class="vis-feedback">
        <b>人工纠错:</b> 原判 <code>${esc(fb.original_label)}</code>(${esc(fb.original_confidence)}) →
        纠正为 <code>${esc(fb.correct_label)}</code>
        ${fb.note ? `<span class="muted"> · ${esc(fb.note)}</span>` : ""}
      </div>` : "";

    box.innerHTML = `
      <div class="img-detail-grid">
        <div class="img-preview">
          <img src="${Api.imageUrl(state.selectedId)}" alt="环境图像" />
          <div class="img-meta muted">
            采集:${esc(captured)} · 接收:${esc(received)} · ${esc(input.w || "?")}×${esc(input.h || "?")}
            ${src}${late}
          </div>
        </div>
        <div class="img-verdict">
          <div class="voice-block-title">视觉判定(画面可用性 / 遮挡)</div>
          ${visionHtml(result)}
          <div class="voice-block-title">人工纠错(保留输入 / 结果 / 反馈对应)</div>
          ${fbHtml || '<div class="muted">尚未纠错。若判定与肉眼不符,可在下方纠正。</div>'}
          <div class="vis-correct-row">
            <select id="imageCorrectSel">
              ${["usable", "occluded", "dark", "bright", "unknown"]
                .map((l) => `<option value="${l}">${LABEL_CN[l]}</option>`).join("")}
            </select>
            <input id="imageCorrectNote" type="text" maxlength="80" placeholder="纠错说明(可选)" />
            <button id="imageCorrectBtn" class="btn small" type="button">提交纠错</button>
          </div>
          <div class="vis-actions">
            <button id="imageRetryBtn" class="btn small" type="button">↻ 重新抓拍</button>
          </div>
        </div>
      </div>`;

    $("imageCorrectBtn")?.addEventListener("click", submitFeedback);
    $("imageRetryBtn")?.addEventListener("click", () => capture());
  }

  async function submitFeedback() {
    const label = $("imageCorrectSel")?.value;
    const note = $("imageCorrectNote")?.value || "";
    if (!state.selectedId || !label) return;
    const r = await Api.imageFeedback(state.selectedId, label, note);
    if (r.ok) {
      toast("纠错已记录");
      await selectImage(state.selectedId);
    } else {
      toast("纠错失败:" + (r.error || "未知错误"));
    }
  }

  async function selectImage(imageId) {
    state.selectedId = imageId;
    const r = await Api.imageAnalysis(imageId);
    state.selected = r.ok ? r : null;
    renderSelected();
    // 高亮列表选中项
    document.querySelectorAll(".img-thumb").forEach((el) => {
      el.classList.toggle("active", el.dataset.id === imageId);
    });
  }

  // ---------- 图像列表 ----------
  function renderList() {
    const box = $("imageStrip");
    if (!box) return;
    if (!state.images.length) {
      box.innerHTML = '<div class="muted">暂无图像。抓拍后会出现在这里(按 request_id 与任务精确关联)。</div>';
      return;
    }
    box.innerHTML = state.images.map((it) => {
      const v = it.vision || {};
      const label = v.label_cn || LABEL_CN[v.label] || (v.error ? "解析失败" : "—");
      const late = it.late ? " · 迟到" : "";
      const src = it.source === "replay" ? " · 回放" : "";
      const captured = it.ts_ms ? Utils.fmtTime(it.ts_ms) : "--";
      return `<div class="img-thumb ${it.image_id === state.selectedId ? "active" : ""}"
                   data-id="${esc(it.image_id)}" title="${esc(it.request_id || "无 request_id")}">
                <img src="${Api.imageUrl(it.image_id)}" alt="${esc(label)}" />
                <div class="img-thumb-cap">${esc(captured)} · ${esc(label)}${esc(late)}${esc(src)}</div>
              </div>`;
    }).join("");
    box.querySelectorAll(".img-thumb").forEach((el) => {
      el.addEventListener("click", () => selectImage(el.dataset.id));
    });
  }

  async function refreshList() {
    const r = await Api.images(groupId(), { limit: CONFIG.image.listLimit });
    if (!r.ok) return;
    state.images = r.images || [];
    renderList();
    // 首次自动选中最新一张,但不覆盖用户已选
    if (!state.selectedId && state.images.length) {
      await selectImage(state.images[0].image_id);
    }
  }

  // ---------- 抓拍(action=snapshot) ----------
  async function capture() {
    if (state.busy) return;
    state.busy = true;
    const btn = $("imageCaptureBtn");
    if (btn) btn.disabled = true;
    const status = $("imageCaptureStatus");
    if (status) status.textContent = "采集中…正在给板子下发 snapshot 任务(最长等 12 秒)";

    try {
      const resp = await Api.createTask(groupId(), "snapshot");
      if (!resp.ok || !resp.task) {
        if (status) status.textContent = "下发失败:" + (resp.error || "未知错误");
        return;
      }
      const rid = resp.task.request_id;
      if (status) status.textContent = `已下发 snapshot(${rid}),等待板端回执…`;
      if (window.App && window.App.reloadTaskHistory) window.App.reloadTaskHistory();

      // 轮询任务到终态
      const deadline = Utils.nowMs() + CONFIG.task.pollTimeoutMs;
      let task = resp.task;
      while (Utils.nowMs() < deadline) {
        await new Promise((res) => setTimeout(res, CONFIG.task.pollIntervalMs));
        const q = await Api.getTask(rid);
        if (q.ok && q.task) {
          task = q.task;
          if (["completed", "failed", "timeout", "cancelled"].includes(task.status)) break;
        }
      }

      const st = task.status;
      if (st === "completed") {
        // 按 request_id 精确取这次抓拍的图,绝不拿旧图顶替
        const imgs = await Api.images(groupId(), { requestId: rid, limit: 5 });
        const list = imgs.ok ? (imgs.images || []) : [];
        const latest = list[0];
        if (latest && !latest.late) {
          if (status) status.textContent = `抓拍成功,画面采于 ${Utils.fmtTime(latest.ts_ms)}`;
          state.selectedId = latest.image_id;
          await refreshList();
          await selectImage(latest.image_id);
        } else if (latest && latest.late) {
          if (status) status.textContent = "抓拍的图是迟到结果,已保存但不算本次成功。";
          await refreshList();
        } else {
          if (status) status.textContent = "板端回执完成,但没有本次的图 —— 不会拿旧图冒充。";
        }
      } else if (st === "failed") {
        if (status) status.textContent = `采集失败:${task.note || "板端报告失败"}`;
      } else if (st === "timeout") {
        if (status) status.textContent = "采集超时:板子可能离线或摄像头初始化失败 —— 不算成功。";
      } else if (st === "cancelled") {
        if (status) status.textContent = "任务已取消,不会补抓。";
      } else {
        if (status) status.textContent = `等待板端响应超时(当前 ${st}),任务仍在服务器跟踪。`;
      }
    } finally {
      state.busy = false;
      if (btn) btn.disabled = false;
    }
  }

  function init() {
    if (!$("imageCard")) return;   // 页面上没有这张卡片就跳过
    $("imageCaptureBtn")?.addEventListener("click", capture);
    $("imageRefreshBtn")?.addEventListener("click", refreshList);
    refreshList();
    state.pollTimer = setInterval(() => { refreshList(); }, CONFIG.image.autoRefreshMs);
  }

  return { init, capture, refreshList, state };
})();

// 经典脚本里的顶层 const 不会自动挂到 window,必须显式暴露 ——
// app.js 用 window.ImageView 判断是否初始化(与 window.App 桥接同理)。
window.ImageView = ImageView;
