/**
 * sources.js —— 第 10 周:多源状态页(区分观测与当前状态)
 *
 * 职责:
 *  - 表格展示每个来源的状态(未尝试/失败/成功/陈旧)、三时刻、数据年龄
 *  - 案例对照:"有旧位置但本次no_fix""网络在线但位置未更新"
 *  - 补传演示:按原观测时间解释,保留原始观测
 *  - 缺失源明确标注(position 无 GNSS 硬件)
 */
const SourcesView = (() => {
  const $ = Utils.$;
  const state = { timer: null, selected: "position", busy: false };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function groupId() { return (window.App && window.App.groupId()) || CONFIG.defaultGroupId; }
  function toast(msg) { if (window.App && window.App.toast) window.App.toast(msg); }

  const STATUS_CLS = { ok: "completed", failed: "failed", stale: "pending",
                       not_attempted: "idle" };
  const ICON = { motion: "🏃", vision: "📷", network: "📶", position: "📍" };

  function statusBadge(s) {
    const cls = STATUS_CLS[s.status] || "idle";
    const label = s.status_cn || s.status;
    const unavail = !s.available ? ' <span class="badge idle">无硬件</span>' : "";
    return `<span class="badge ${cls}">${esc(label)}</span>${unavail}`;
  }

  function ageText(ageMs) {
    if (ageMs === null || ageMs === undefined) return "—";
    const s = Math.floor(ageMs / 1000);
    if (s < 60) return `${s} 秒前`;
    return `${Math.floor(s / 60)} 分 ${s % 60} 秒前`;
  }

  /** 主表:每个来源独立状态,三时刻分列 */
  function renderTable(sources) {
    const box = $("sourcesTable");
    if (!box) return;
    const head = `<tr><th>来源</th><th>状态</th><th>采集时间</th><th>观测时间</th>
                  <th>接收时间</th><th>数据年龄</th><th>用户提示 / 备注</th></tr>`;
    const rows = (sources || []).map((s) => `
      <tr class="source-row ${s.source === state.selected ? 'selected' : ''}" data-source="${esc(s.source)}">
        <td>${ICON[s.source] || ""} <b>${esc(s.name)}</b><br><span class="muted">${esc(s.hardware)}</span></td>
        <td>${statusBadge(s)}</td>
        <td>${Utils.fmtTime(s.collected_at_ms)}</td>
        <td>${Utils.fmtTime(s.observed_at_ms)}${s.backfill ? '<br><span class="badge pending">补传</span>' : ""}</td>
        <td>${Utils.fmtTime(s.received_at_ms)}</td>
        <td>${esc(ageText(s.age_ms))}</td>
        <td>${esc(s.prompt)}<br><span class="muted">${esc(s.note)}</span></td>
      </tr>`).join("");
    box.innerHTML = `<thead>${head}</thead><tbody>${rows}</tbody>`;
    box.querySelectorAll(".source-row").forEach((tr) => {
      tr.addEventListener("click", () => {
        state.selected = tr.dataset.source;
        renderTable(sources);
        loadHistory();
      });
    });
  }

  /** 案例对照 */
  function renderCases(sources) {
    const box = $("sourceCases");
    if (!box) return;
    const by = {};
    (sources || []).forEach((s) => { by[s.source] = s; });
    const oldPos = by.position && by.position.status === "stale";
    const posFailed = by.position && by.position.status === "failed";
    const netOk = by.network && by.network.status === "ok";
    box.innerHTML = `
      <div class="source-case ${posFailed && oldPos ? 'active' : ''}">
        <b>有旧位置,但本次 no_fix</b><br>
        <span class="muted">位置源当前:${esc((by.position || {}).status_cn || "—")}。
        ${posFailed ? "本次无有效解,旧观测保留为陈旧,不补造新坐标。" : "用下方补传按钮演示。"}</span>
      </div>
      <div class="source-case ${netOk && (by.position && by.position.status !== 'ok') ? 'active' : ''}">
        <b>网络在线,但位置未更新</b><br>
        <span class="muted">网络:${esc((by.network || {}).status_cn || "—")} / 位置:${esc((by.position || {}).status_cn || "—")}。
        两个来源独立判定,互不覆盖。</span>
      </div>`;
  }

  /** 原始观测历史 */
  async function loadHistory() {
    const box = $("sourceHistory");
    if (!box) return;
    const r = await Api.sourceHistory(state.selected, groupId(), 10);
    if (!r.ok || !r.events || !r.events.length) {
      box.innerHTML = '<div class="muted">该来源暂无原始观测。</div>';
      return;
    }
    box.innerHTML = r.events.map((e) => `
      <div class="src-hist-item">
        <div>状态:${esc(e.status)} ${e.backfill ? '<span class="badge pending">补传</span>' : ""}
             观测:${Utils.fmtTime(e.observed_at_ms)} 接收:${Utils.fmtTime(e.received_at_ms)}</div>
        <div class="muted">raw: ${esc(JSON.stringify(e.raw))}</div>
      </div>`).join("");
  }

  async function refresh() {
    const r = await Api.sources(groupId());
    if (!r.ok) return;
    renderTable(r.sources);
    renderCases(r.sources);
    loadHistory();
  }

  function bindBackfill() {
    const btn = $("sourceBackfillBtn");
    btn?.addEventListener("click", async () => {
      if (state.busy) return;
      state.busy = true;
      // 补传一条 10 分钟前的"旧位置"观测:按原观测时间解释,不是当前状态
      const now = Date.now();
      const r = await Api.sourceEvent({
        source: "position", group_id: groupId(), status: "ok",
        collected_at_ms: now - 600000, observed_at_ms: now - 600000,
        raw: { lat: 31.23, lon: 121.47, source: "脱敏回放样例" },
        note: "补传的脱敏回放,按原观测时间解释", backfill: true,
      });
      state.busy = false;
      if (r.ok) { toast("已补传一条 10 分钟前的旧位置观测"); refresh(); }
      else toast("补传失败:" + (r.error || "未知错误"));
    });

    const btnNofix = $("sourceNoFixBtn");
    btnNofix?.addEventListener("click", async () => {
      if (state.busy) return;
      state.busy = true;
      const r = await Api.sourceEvent({
        source: "position", group_id: groupId(), status: "no_fix",
        raw: {}, note: "GNSS 无有效解(不是设备故障)",
      });
      state.busy = false;
      if (r.ok) { toast("已记录一次 no_fix(不等于设备故障)"); refresh(); }
      else toast("记录失败:" + (r.error || "未知错误"));
    });
  }

  function init() {
    if (!$("sourceCard")) return;
    $("sourceRefreshBtn")?.addEventListener("click", refresh);
    bindBackfill();
    refresh();
    state.timer = setInterval(refresh, 3000);
  }

  return { init, refresh, state };
})();

window.SourcesView = SourcesView;
