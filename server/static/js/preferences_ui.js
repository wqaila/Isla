/**
 * preferences_ui.js —— 第 12 周:提醒偏好(确认/纠正/忽略/稍后/恢复默认)
 *
 * 职责:
 *  - 展示当前偏好状态与配置版本
 *  - 五个显式反馈动作 + 回退到历史版本 + 清除某事件提醒
 *  - 前后对照(提醒次数 / 重放去重 / 反馈次数 / 版本)
 *  - 强调"显式规则,不是在线学习/自动个性化"
 */
const PreferencesView = (() => {
  const $ = Utils.$;
  const state = { timer: null, data: null };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function groupId() { return (window.App && window.App.groupId()) || CONFIG.defaultGroupId; }
  function toast(msg) { if (window.App && window.App.toast) window.App.toast(msg); }

  const STATE_CN = {
    default: "默认", ignored: "已忽略", later: "稍后", confirmed: "已确认",
    corrected: "已纠正",
  };
  const ACTION_CN = {
    confirm: "确认", correct: "纠正", ignore: "忽略", later: "稍后",
    reset: "恢复默认", rollback: "版本回退",
  };

  function render(p) {
    const pref = p.preference || {};
    const pol = pref.policy || {};
    const cmp = p.compare || {};
    $("prefCurrent").innerHTML = `
      <div class="pref-current">
        <span class="badge completed">当前:${esc(STATE_CN[pref.state] || pref.state || '默认')}</span>
        <span class="muted">配置版本 v${esc(pol.version ?? 0)}</span>
        <span class="muted">画面提醒:${pol.remind_on_unusable_vision ? '开' : '关'}</span>
        <span class="muted">定位提醒:${pol.remind_on_no_fix ? '开' : '关'}</span>
        <span class="muted">冲突提醒:${pol.remind_on_conflict ? '开' : '关'}</span>
      </div>
      <div class="muted" style="font-size:12px">${esc(pref.note || '')}
        ${pref.last_action ? ' · 最近动作:' + esc(ACTION_CN[pref.last_action] || pref.last_action) : ''}</div>`;

    $("prefCompare").innerHTML = `
      <div class="pref-compare-col"><b>提醒总数</b><br><span style="font-size:20px">${esc(cmp.reminders_total ?? '—')}</span></div>
      <div class="pref-compare-col"><b>重放被去重</b><br><span style="font-size:20px">${esc(cmp.replay_suppressed ?? '—')}</span></div>`;
  }

  function renderHistory(d) {
    const items = d.history || [];
    $("prefHistory").innerHTML = items.length
      ? items.map(h => `
        <div class="pref-hist-item">
          <span class="badge ${h.action === 'rollback' ? 'pending' : 'completed'}">${esc(ACTION_CN[h.action] || h.action)}</span>
          v${esc(h.version_before)}→v${esc(h.version_after)}
          ${h.reason ? '· ' + esc(h.reason) : ''} ${h.rolled_back ? '<span class="badge pending">回退</span>' : ''}
          <div class="muted">${Utils.fmtTime(h.at_ms)} · ${esc(h.note || '')} · ${esc(h.channel || '')}</div>
        </div>`).join("")
      : '<div class="muted">暂无反馈记录</div>';
  }

  async function refresh() {
    const p = await Api.prefs(groupId());
    if (p.ok) { state.data = p; render(p); }
    const h = await Api.prefsHistory(groupId(), 15);
    if (h.ok) renderHistory(h);
  }

  async function act(action, reason) {
    const r = await Api.prefsFeedback({
      action, group_id: groupId(), channel: "button", reason: reason || "",
      note: reason ? `按${ACTION_CN[action] || action}: ${reason}` : "",
    });
    if (r.ok) { toast(r.answer || "已记录偏好"); refresh(); }
    else toast("失败:" + (r.error || "未知错误"));
  }

  function init() {
    if (!$("prefCard")) return;
    document.querySelectorAll("[data-pref-action]").forEach(b => {
      b.addEventListener("click", () => {
        const action = b.getAttribute("data-pref-action");
        const reason = b.getAttribute("data-pref-reason") || "";
        act(action, reason);
      });
    });
    $("prefResetBtn")?.addEventListener("click", async () => {
      const r = await Api.prefsReset({ group_id: groupId() });
      toast(r.answer || "已恢复默认"); refresh();
    });
    $("prefRollbackBtn")?.addEventListener("click", async () => {
      const r = await Api.prefsRollback(groupId(), 0);
      toast(r.answer || (r.error ? "回退失败:" + r.error : "已回退")); refresh();
    });
    $("prefRefreshBtn")?.addEventListener("click", refresh);
    refresh();
    state.timer = setInterval(refresh, 4000);
  }

  return { init, refresh, state };
})();

window.PreferencesView = PreferencesView;
