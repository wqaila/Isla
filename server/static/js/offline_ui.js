/**
 * offline_ui.js —— 第 14 周:离线状态与恢复补传
 *
 * 职责:
 *  - 在线/待发送/已接收/失败状态徽章 + 队列分布
 *  - 双重状态表达:"本地已保存、远端待接收"
 *  - 原始时间 vs 补传时间分列(补传不冒充实时)
 *  - 断网/恢复/队列满测试(状态注入,标识清楚)
 *  - sent ≠ received 的诚实说明
 */
const OfflineView = (() => {
  const $ = Utils.$;
  const state = { timer: null };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function toast(msg) { if (window.App && window.App.toast) window.App.toast(msg); }

  const STATE_CN = {
    local_saved: "本地已保存", pending: "待发送", sent: "已发出",
    received: "远端已收", failed: "失败", expired: "已过期", dropped: "已丢弃",
  };
  const STATE_CLS = {
    local_saved: "pending", pending: "pending", sent: "pending",
    received: "completed", failed: "failed", expired: "idle", dropped: "failed",
  };

  function render(q) {
    const online = q.online;
    const counts = q.state_counts || {};
    $("offNetBadge").innerHTML = online
      ? '<span class="badge completed">在线</span>'
      : '<span class="badge failed">离线(本地仍工作)</span>';
    $("offCounts").innerHTML = `
      <span class="badge pending">本地已保存 ${counts.local_saved || 0}</span>
      <span class="badge pending">待发送 ${counts.pending || 0}</span>
      <span class="badge pending">已发出 ${counts.sent || 0}</span>
      <span class="badge completed">远端已收 ${counts.received || 0}</span>
      <span class="badge failed">失败 ${(counts.failed || 0) + (counts.dropped || 0)}</span>
      <span class="badge idle">过期 ${counts.expired || 0}</span>`;

    const msgs = q.messages || [];
    $("offQueue").innerHTML = msgs.length ? msgs.map(m => {
      const isRecv = m.state === "received";
      const cls = m.state === "failed" || m.state === "dropped" ? "failed"
                : isRecv ? "remote-received" : "local-sent";
      const replay = m.replayed_at_ms && m.original_at_ms !== m.local_saved_at_ms;
      return `<div class="off-item ${cls}">
        <span class="badge ${STATE_CLS[m.state] || 'idle'}">${esc(STATE_CN[m.state] || m.state)}</span>
        <b>${esc(m.kind === 'command' ? '控制命令' : '观测数据')}</b>
        ${m.state === 'sent' ? '<span class="muted">· 本地已发出,远端是否收到待确认</span>' : ''}
        ${replay ? '<span class="badge idle">补传</span>' : ''}
        <div class="off-times">
          原始观测:${Utils.fmtTime(m.original_at_ms)} ·
          本地保存:${Utils.fmtTime(m.local_saved_at_ms)} ·
          补传:${Utils.fmtTime(m.replayed_at_ms)} ·
          远端接收:${Utils.fmtTime(m.received_at_ms)}
        </div>
        <div class="muted">${esc(m.msg_id)} ${m.note ? '· ' + esc(m.note) : ''}
          ${m.fail_reason ? '· 失败:' + esc(m.fail_reason) : ''}</div>
      </div>`;
    }).join("") : '<div class="muted">队列为空。可入队一条观测,再注入断网测试。</div>';

    // 注入事件(明确标识)
    const inj = q.injected_events || [];
    $("offInjected").innerHTML = inj.length
      ? inj.map(e => `<div class="muted">${Utils.fmtTime(e.at_ms)} · 注入「${esc(e.event)}」
          <span class="badge idle">非真实链路切换</span></div>`).join("")
      : '<div class="muted">未注入网络状态事件</div>';

    $("offHonest").textContent = q.honest_note || "";
  }

  async function refresh() {
    const q = await Api.offlineQueue();
    if (q.ok) render(q);
  }

  async function enqueueObs() {
    const r = await Api.offlineEnqueue({
      kind: "observation", payload: { source: "ui-button", note: "手动入队测试" },
      original_at_ms: Date.now() - 120000, note: "页面手动入队的观测",
    });
    toast(r.answer || (r.warning || "已入队"));
    refresh();
  }

  async function inject(event) {
    const r = await Api.offlineEvent(event, "页面测试按钮注入");
    toast(r.answer || "已注入");
    refresh();
  }

  async function flush() {
    const r = await Api.offlineFlush({});
    toast(r.answer || (r.error || "补传完成"));
    refresh();
  }

  function init() {
    if (!$("offlineCard")) return;
    $("offEnqueueBtn")?.addEventListener("click", enqueueObs);
    $("offFlushBtn")?.addEventListener("click", flush);
    document.querySelectorAll("[data-off-event]").forEach(b => {
      b.addEventListener("click", () => inject(b.getAttribute("data-off-event")));
    });
    $("offRefreshBtn")?.addEventListener("click", refresh);
    refresh();
    state.timer = setInterval(refresh, 3000);
  }

  return { init, refresh, state };
})();

window.OfflineView = OfflineView;
