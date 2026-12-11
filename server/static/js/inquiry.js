/**
 * inquiry.js —— 第 9 周:视觉事件主动询问"是否重拍" + 运行位置说明
 *
 * 职责:
 *  - 轮询当前主动询问,展示触发原因(模型失败/采集失败/画面不可用)
 *  - 「确认重拍」→ /api/inquiry/<id>/confirm(触发 snapshot 任务)
 *  - 「忽略」→ /api/inquiry/<id>/ignore(进入冷却,不再反复打扰)
 *  - 三类场景演示按钮 + 询问历史(含迟到响应隔离)
 *  - 展示模型/设备/服务实际运行位置(诚实边界)
 *
 * 依赖:CONFIG / Utils / Api;通过 window.App.groupId() 取分组。
 */
const InquiryView = (() => {
  const $ = Utils.$;
  const state = { active: null, cooldownMs: 0, timer: null, runtimeLoaded: false, busy: false };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function groupId() { return (window.App && window.App.groupId()) || CONFIG.defaultGroupId; }
  function toast(msg) { if (window.App && window.App.toast) window.App.toast(msg); }

  const REASON_CN = {
    unusable_vision: "画面不可用", model_failed: "模型失败", capture_failed: "采集失败",
  };
  const STATE_CN = {
    pending: "待回应", asking: "询问中", confirmed: "已确认重拍", ignored: "已忽略",
    expired: "已超时", resolved: "已解决",
  };
  const LABEL_CN = {
    usable: "画面可用", occluded: "遮挡/不可用", dark: "过暗",
    bright: "过曝", unknown: "无法确定",
  };

  /** 主动询问卡片:当前询问 + 确认/忽略 */
  function renderActive(data) {
    const box = $("inquiryActive");
    if (!box) return;
    const it = data.inquiry;
    state.active = it;
    state.cooldownMs = data.cooldown_remaining_ms || 0;

    const cooldownHtml = state.cooldownMs > 0
      ? `<div class="inq-cooldown">冷却中:约 ${Math.ceil(state.cooldownMs / 1000)} 秒内不会主动再问(你仍可手动抓拍)</div>` : "";

    if (!it) {
      box.innerHTML = `<div class="muted">当前没有待回应的询问。画面无法使用时,系统会主动问你一次;你的选择会被尊重。</div>${cooldownHtml}`;
      return;
    }

    const reason = REASON_CN[it.trigger_reason] || it.trigger_reason || "视觉事件";
    const label = it.vision_label ? (LABEL_CN[it.vision_label] || it.vision_label) : "—";
    box.innerHTML = `
      <div class="inq-card ${it.state}">
        <div class="inq-head">
          <span class="inq-badge">主动询问</span>
          <b>画面${esc(reason)},是否重拍?</b>
          <span class="inq-state">${esc(STATE_CN[it.state] || it.state)}</span>
        </div>
        <div class="inq-detail">
          触发:${esc(reason)} · 判定:${esc(label)}${it.rejected ? "(拒识)" : ""} ·
          来自:${esc(it.source_image_id || it.source_request_id || "视觉事件")}
        </div>
        <div class="inq-actions">
          <button id="inqConfirmBtn" class="btn small primary" type="button" ${state.busy ? "disabled" : ""}>✅ 确认重拍</button>
          <button id="inqIgnoreBtn" class="btn small" type="button" ${state.busy ? "disabled" : ""}>🚫 忽略(不再打扰)</button>
        </div>
        <div class="inq-note">误判可在「环境图像」卡片里人工纠正;纠正后这次询问会自动解除。</div>
      </div>${cooldownHtml}`;

    $("inqConfirmBtn")?.addEventListener("click", () => respond("confirm"));
    $("inqIgnoreBtn")?.addEventListener("click", () => respond("ignore"));
  }

  async function respond(kind) {
    if (!state.active || state.busy) return;
    state.busy = true;
    const r = kind === "confirm"
      ? await Api.inquiryConfirm(state.active.inquiry_id, "button")
      : await Api.inquiryIgnore(state.active.inquiry_id, "button");
    state.busy = false;
    if (!r.ok) { toast("操作失败:" + (r.error || "未知错误")); return; }
    toast(r.answer || (kind === "confirm" ? "已确认重拍" : "已忽略"));
    await refresh();
    if (kind === "confirm" && window.App && window.App.reloadTaskHistory) window.App.reloadTaskHistory();
  }

  function renderHistory(items) {
    const box = $("inquiryHistory");
    if (!box) return;
    if (!items || !items.length) { box.innerHTML = '<div class="muted">暂无</div>'; return; }
    box.innerHTML = items.map((it) => {
      const reason = REASON_CN[it.trigger_reason] || it.trigger_reason || "—";
      const resp = it.response === "confirm" ? "确认重拍" : it.response === "ignore" ? "忽略" : "未回应";
      const late = it.late_response ? ' <span class="badge failed">迟到已隔离</span>' : "";
      return `<div class="inq-history-item">
        <div>${esc(STATE_CN[it.state] || it.state)} · ${esc(reason)} · 用户:${esc(resp)}${late}</div>
        <div class="muted">${Utils.fmtDateTime(it.created_at_ms)} · ${esc(it.inquiry_id)}</div>
      </div>`;
    }).join("");
  }

  async function renderRuntime() {
    const box = $("inquiryRuntime");
    if (!box || state.runtimeLoaded) return;
    const r = await Api.inquiryRuntime();
    if (!r.ok || !r.runtime) return;
    state.runtimeLoaded = true;
    const rt = r.runtime;
    box.innerHTML = `
      <table class="kv">
        <tr><th>模型</th><td>${esc(rt.model.where)}<br><span class="muted">${esc(rt.model.type)} · ${esc(rt.model.version)}</span></td></tr>
        <tr><th>设备</th><td>${esc(rt.device.where)}<br><span class="muted">${esc(rt.device.role)}</span></td></tr>
        <tr><th>服务</th><td>${esc(rt.service.where)}<br><span class="muted">${esc(rt.service.role)}</span></td></tr>
      </table>
      <div class="muted" style="margin-top:6px">${esc(r.honest_note)}</div>`;
  }

  async function refresh() {
    const data = await Api.inquiryCurrent(groupId());
    if (data.ok) renderActive(data);
    const h = await Api.inquiries(groupId(), 10);
    if (h.ok) renderHistory(h.inquiries);
    renderRuntime();
  }

  function init() {
    if (!$("inquiryCard")) return;
    $("inquiryRefreshBtn")?.addEventListener("click", refresh);
    document.querySelectorAll("[data-inquiry]").forEach((b) => {
      b.addEventListener("click", async () => {
        const r = await Api.inquiryCreate(b.getAttribute("data-inquiry"), groupId());
        toast(r.ok ? "已触发一次主动询问" : (r.error || "未触发(冷却中/已有待回应)"));
        refresh();
      });
    });
    refresh();
    state.timer = setInterval(refresh, CONFIG.inquiry.pollIntervalMs);
  }

  return { init, refresh, state };
})();

window.InquiryView = InquiryView;
