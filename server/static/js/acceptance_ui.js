/**
 * acceptance_ui.js —— 第 18 周:现场验收
 *
 * 职责:
 *  - 核心任务(正常/失败/异常恢复)运行与记录
 *  - 证据类型选择:真实设备/真实模型(认定) vs 视频/模拟(不认定)
 *  - 结果-报告一致性核对、未完成能力清单、外部故障补验
 */
const AcceptanceView = (() => {
  const $ = Utils.$;
  const state = { tasks: null, evidence: null };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function toast(msg) { if (window.App && window.App.toast) window.App.toast(msg); }

  function renderScripts(d) {
    state.tasks = d.tasks; state.evidence = d.evidence_types;
    $("accTasks").innerHTML = Object.keys(d.tasks).map(id => {
      const t = d.tasks[id];
      return `<div class="acc-task">
        <b>${esc(t.name)}</b>
        <div class="muted">${esc(t.goal)}</div>
        <div class="muted">核对:${t.checks.map(esc).join(' / ')}</div>
        <button class="btn small" type="button" data-acc-task="${esc(id)}">运行/记录</button>
      </div>`;
    }).join("");
    $("accTasks").querySelectorAll("[data-acc-task]").forEach(b => {
      b.addEventListener("click", () => runTask(b.getAttribute("data-acc-task")));
    });
    const evSel = $("accEvidenceSel");
    if (evSel) evSel.innerHTML = Object.keys(d.evidence_types).map(k => {
      const e = d.evidence_types[k];
      return `<option value="${esc(k)}">${esc(e.name)}${e.counts ? '(认定)' : '(不认定)'}</option>`;
    }).join("");
  }

  async function runTask(taskId) {
    const evidence = $("accEvidenceSel")?.value || "real_hardware";
    const passed = ($("accResultSel")?.value === "pass");
    const matches = ($("accMatchSel")?.value !== "false");
    const r = await Api.acceptanceRun({
      task_id: taskId, evidence_type: evidence, passed,
      detail: `现场记录:${taskId} 证据=${evidence} 结果=${passed ? '通过' : '未通过'} 一致=${matches ? '是' : '否'}`,
      result_matches_report: matches,
    });
    toast(r.answer || (r.error || "已记录"));
    refresh();
  }

  function renderReport(rep) {
    const st = rep.task_status || [];
    $("accStatus").innerHTML = st.map(x => `
      <div class="acc-row ${x.counts_as_capability ? '' : 'bad'}">
        <span class="badge ${x.counts_as_capability ? 'completed' : 'failed'}">${x.counts_as_capability ? '认定达成' : (x.ran ? '未认定' : '未运行')}</span>
        <b>${esc(x.name)}</b>
        ${x.evidence ? `<span class="muted">· 证据:${esc(x.evidence)}</span>` : ''}
        ${x.ran && !x.result_matches_report ? '<span class="badge failed">结果与报告不一致</span>' : ''}
      </div>`).join("");
    const gaps = rep.gaps || [];
    $("accGaps").innerHTML = gaps.length
      ? gaps.map(g => `<div class="acc-gap">未完成:${esc(g.task_name)} — ${esc(g.reason)}</div>`).join("")
      : '<div class="muted">无未完成能力</div>';
    const faults = rep.external_faults || [];
    $("accFaults").innerHTML = faults.length
      ? faults.map(f => `<div class="off-warn">外部故障:${esc(f.task_id)} · ${esc(f.note)}</div>`).join("")
      : '<div class="muted">无外部故障登记</div>';
    $("accHonest").textContent = rep.note || "";
  }

  async function refresh() {
    const s = await Api.request("/api/acceptance/scripts");
    if (s.ok) renderScripts(s);
    const rep = await Api.acceptanceReport();
    if (rep.ok) renderReport(rep);
  }

  function init() {
    if (!$("accCard")) return;
    $("accRefreshBtn")?.addEventListener("click", refresh);
    refresh();
  }

  return { init, refresh, state };
})();

window.AcceptanceView = AcceptanceView;
