/**
 * usertest_ui.js —— 第 16 周:体验检验(测试任务 / 观察记录 / 指标)
 *
 * 职责:
 *  - 展示测试任务(与第9周同类对照)
 *  - 录入真实观察(participant_type 如实标 companion/target_user)
 *  - 指标展示(完成率/状态理解/误触发/恢复率)+ 样本数与局限
 *  - 问题-证据-建议对应表
 *
 * 伦理:只记录真实录入,不补造参与者;同伴测试如实标注,不外推。
 */
const UserTestView = (() => {
  const $ = Utils.$;
  const state = { tasks: null };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function toast(msg) { if (window.App && window.App.toast) window.App.toast(msg); }
  function pct(v) { return (v === null || v === undefined) ? "—" : (v * 100).toFixed(0) + "%"; }

  function renderTasks(tasks) {
    state.tasks = tasks;
    $("utTasks").innerHTML = Object.keys(tasks).map(id => {
      const t = tasks[id];
      return `<div class="ut-task">
        <b>${esc(t.name)}</b> <span class="muted">↔ 第9周:${esc(t.week9_analog)}</span>
        <div class="muted">目标:${esc(t.goal)}</div>
        <div class="muted">成功标准:${esc(t.success_criteria)}</div>
      </div>`;
    }).join("");
    // 填 select 选项
    const sel = $("utTaskSel");
    if (sel) sel.innerHTML = Object.keys(tasks).map(id =>
      `<option value="${esc(id)}">${esc(tasks[id].name)}</option>`).join("");
  }

  function renderMetrics(m) {
    $("utMetrics").innerHTML = `
      <div class="ut-metric"><div class="v">${esc(m.sample_size)}</div><div class="muted">样本(尝试)</div></div>
      <div class="ut-metric"><div class="v">${esc(m.participants)}</div><div class="muted">参与者</div></div>
      <div class="ut-metric"><div class="v">${pct(m.completion_rate)}</div><div class="muted">任务完成率</div></div>
      <div class="ut-metric"><div class="v">${pct(m.state_understanding_rate)}</div><div class="muted">状态理解率</div></div>
      <div class="ut-metric"><div class="v">${pct(m.mis_trigger_rate)}</div><div class="muted">误触发/等待</div></div>
      <div class="ut-metric"><div class="v">${pct(m.recovery_success_rate)}</div><div class="muted">恢复成功率</div></div>`;
    const lim = (m.limitations || []).map(x => `<div class="off-warn">${esc(x)}</div>`).join("");
    $("utLimits").innerHTML = `<div class="muted" style="font-size:12px">${esc(m.note || "")}</div>${lim}`;
  }

  function renderRecords(report) {
    const rows = report.raw_records || [];
    $("utRecords").innerHTML = rows.length ? rows.slice().reverse().map(r => `
      <div class="ut-record-item">
        <span class="badge ${r.outcome === 'success' ? 'completed' : r.outcome === 'fail' ? 'failed' : 'pending'}">${esc(r.outcome)}</span>
        ${esc(r.task_id)} · ${esc(r.participant_type)} · ${esc(r.participant_id)} · 第${esc(r.round_no)}轮
        ${r.injection ? '<span class="badge idle">注入</span>' : ''}
        <div class="muted">${Utils.fmtTime(r.at_ms)} · ${esc(r.note || '')}</div>
      </div>`).join("") : '<div class="muted">还没有真实观察记录。请如实录入,不要补造。</div>';
    const issues = report.issues || [];
    $("utIssues").innerHTML = issues.length ? issues.map(i => `
      <div class="ut-issue">
        <b>问题:</b>${esc(i.problem)}<br>
        <b>证据:</b>${esc(i.evidence)}<br>
        <b>建议:</b>${esc(i.suggestion)}
      </div>`).join("") : '<div class="muted">暂无问题(无失败/误解记录)</div>';
  }

  async function submit() {
    const body = {
      task_id: $("utTaskSel")?.value,
      participant_type: $("utParticipantSel")?.value,
      outcome: $("utOutcomeSel")?.value,
      participant_id: $("utPidInput")?.value || "",
      note: $("utNoteInput")?.value || "",
      round_no: parseInt($("utRoundSel")?.value || "2", 10),
    };
    const r = await Api.usertestRecord(body);
    toast(r.answer || (r.error || "已记录"));
    if (r.ok) { $("utNoteInput").value = ""; refresh(); }
  }

  async function refresh() {
    const t = await Api.usertestTasks();
    if (t.ok) renderTasks(t.tasks);
    const m = await Api.usertestMetrics();
    if (m.ok) renderMetrics(m);
    const rep = await Api.usertestReport();
    if (rep.ok) renderRecords(rep);
  }

  function init() {
    if (!$("utCard")) return;
    $("utSubmitBtn")?.addEventListener("click", submit);
    $("utRefreshBtn")?.addEventListener("click", refresh);
    refresh();
  }

  return { init, refresh, state };
})();

window.UserTestView = UserTestView;
