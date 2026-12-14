/**
 * runtime_ui.js —— 第 13 周:运行位置清单 + 能力表 + 断网路由
 *
 * 职责:
 *  - 三层任务分配表(设备端 / 近端边缘 / 服务器)
 *  - 能力表(每项在哪运行、是否依赖网络、断网是否可用)
 *  - 断网开关切换 → 路由演示(本地可用 / 联网不可用→本地兜底)
 *  - 推理接入记录(真实目标端 vs 近端边缘 vs 注入,诚实标注待补)
 */
const RuntimeView = (() => {
  const $ = Utils.$;
  const state = { map: null, online: true, records: null };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function toast(msg) { if (window.App && window.App.toast) window.App.toast(msg); }

  const TIER_CN = { device: "设备端", edge: "近端边缘", server: "服务器" };
  const STATUS_CN = { available: "可用", not_configured: "未配置", pending_verification: "待验证" };

  function render(m) {
    state.map = m;
    // 三层任务分配
    const tiers = m.tiers || {};
    $("rtTiers").innerHTML = Object.keys(tiers).map(k => {
      const t = tiers[k];
      return `<div class="rt-tier">
        <b>${esc(TIER_CN[k] || t.name)}</b>
        <div class="muted">${esc(t.where)}</div>
        <div>${esc(t.role)}</div>
        <div class="muted">${esc(t.note)}</div>
      </div>`;
    }).join("");

    // 能力表
    const caps = m.capabilities || [];
    $("rtCaps").innerHTML = caps.map(c => {
      const badge = c.offline_available
        ? '<span class="badge completed">断网可用</span>'
        : '<span class="badge failed">依赖网络</span>';
      const st = STATUS_CN[c.status] || c.status;
      return `<tr>
        <td>${esc(c.name)}</td>
        <td>${esc(TIER_CN[c.tier] || c.tier)}</td>
        <td>${badge}</td>
        <td>${esc(st)}</td>
        <td class="muted">${esc(c.detail)}</td>
      </tr>`;
    }).join("") || '<tr><td colspan="5" class="muted">暂无能力</td></tr>';

    $("rtSummary").innerHTML = `断网可用 ${(m.offline_available || []).length} 项 ·
      依赖网络 ${(m.network_dependent || []).length} 项`;
    $("rtHonest").textContent = m.honest_note || "";
  }

  async function renderRecords() {
    const r = await Api.runtimeRecords(true);
    if (!r.ok) return;
    state.records = r;
    const recs = r.records || [];
    $("rtRecords").innerHTML = recs.length
      ? recs.map(x => `<div class="rt-record-item">
          ${x.target_device_verified && x.evidence_kind === 'real_target_device'
            ? '<span class="badge completed">目标端真实</span>'
            : x.evidence_kind === 'injected'
              ? '<span class="badge idle">注入(不计验收)</span>'
              : '<span class="badge pending">近端边缘</span>'}
          ${esc(x.capability_id)} · ${esc(x.tier)} · ${Utils.fmtTime(x.at_ms)}
          <div class="muted">${esc(x.detail)}</div>
        </div>`).join("")
      : '<div class="muted">暂无推理接入记录</div>';
    $("rtRecordsNote").textContent = r.note || "";
  }

  async function setOnline(online) {
    state.online = online;
    $("rtOnlineBtn")?.classList.toggle("primary", online);
    $("rtOfflineBtn")?.classList.toggle("primary", !online);
    const caps = (state.map && state.map.capabilities) || [];
    if (!caps.length) return;
    // 对关键能力演示路由
    const ids = ["vision_baseline", "nlq_rules", "llm_enhance"];
    const lines = [];
    for (const id of ids) {
      const r = await Api.runtimeRoute(id, online);
      if (r.ok) lines.push(`<div class="rt-route-item"><b>${esc(r.capability.name)}</b>: ${esc(r.answer)}</div>`);
    }
    $("rtRoutes").innerHTML = lines.join("");
  }

  async function injectInference() {
    const r = await Api.runtimeInferenceRecord({
      evidence_kind: "injected", tier: "device",
      detail: "界面路由测试注入(不计入目标端真实推理验收)",
    });
    toast(r.ok ? "已登记注入记录(不计验收)" : (r.error || "失败"));
    renderRecords();
  }

  function init() {
    if (!$("runtimeCard")) return;
    $("rtOnlineBtn")?.addEventListener("click", () => setOnline(true));
    $("rtOfflineBtn")?.addEventListener("click", () => setOnline(false));
    $("rtInjectBtn")?.addEventListener("click", injectInference);
    $("rtRefreshBtn")?.addEventListener("click", async () => {
      const m = await Api.runtimeMap(); if (m.ok) render(m);
      renderRecords();
    });
    (async () => {
      const m = await Api.runtimeMap();
      if (m.ok) { render(m); setOnline(true); }
      renderRecords();
    })();
  }

  return { init, setOnline, state };
})();

window.RuntimeView = RuntimeView;
