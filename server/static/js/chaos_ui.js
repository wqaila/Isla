/**
 * chaos_ui.js —— 第 15 周:异常序列注入与系统联调控制台
 *
 * 职责:
 *  - 选择/运行确定性异常序列(重复/迟到/过期/乱序/服务不可用)
 *  - 显示回归结果:是否通过、失败环节定位
 *  - 显示剩余问题与补验安排
 */
const ChaosView = (() => {
  const $ = Utils.$;
  const state = { seqs: null };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function toast(msg) { if (window.App && window.App.toast) window.App.toast(msg); }

  const STAGE_CN = {
    dedup: "去重环节", task_lifecycle: "任务生命周期", command_validity: "命令有效期",
    late_response_isolation: "迟到响应隔离", observation_history: "观测历史", local_cache: "本地缓存",
  };

  function renderSeqs(seqs) {
    state.seqs = seqs;
    const box = $("chaosSeqs");
    box.innerHTML = Object.keys(seqs).map(id => {
      const s = seqs[id];
      return `<div class="chaos-seq">
        <div><b>${esc(s.name)}</b> <span class="muted">${esc(id)}</span></div>
        <div class="muted">${s.steps.map(st => esc(st.action + '→' + st.expect)).join('；')}</div>
        <button class="btn small" type="button" data-chaos-seq="${esc(id)}">运行</button>
      </div>`;
    }).join("");
    box.querySelectorAll("[data-chaos-seq]").forEach(b => {
      b.addEventListener("click", () => run(b.getAttribute("data-chaos-seq")));
    });
  }

  function renderReport(r) {
    const runs = r.runs || [];
    $("chaosSummary").innerHTML = `
      <span class="badge completed">通过 ${r.passed || 0}</span>
      <span class="badge failed">失败 ${r.failed || 0}</span>
      <span class="muted">共 ${r.total || 0} 次运行</span>`;
    $("chaosRuns").innerHTML = runs.length ? runs.map(x => `
      <div class="chaos-run ${x.passed ? 'ok' : 'bad'}">
        <span class="badge ${x.passed ? 'completed' : 'failed'}">${x.passed ? '通过' : '失败'}</span>
        <b>${esc(x.name)}</b>
        ${!x.passed && x.failed_stage ? `<span class="muted">· 失败环节:${esc(STAGE_CN[x.failed_stage] || x.failed_stage)}</span>` : ''}
        <div class="muted">${Utils.fmtTime(x.at_ms)} · ${esc(x.run_id)}</div>
      </div>`).join("") : '<div class="muted">还没有运行记录,点上面「运行」注入异常序列。</div>';
    const issues = r.remaining_issues || [];
    $("chaosIssues").innerHTML = issues.length
      ? issues.map(i => `<div class="off-warn">${esc(i)}</div>`).join("")
      : '<div class="muted">无剩余问题</div>';
  }

  async function run(seqId) {
    const r = await Api.chaosInject(seqId);
    toast(r.answer || (r.error || "已运行"));
    refresh();
  }

  async function refresh() {
    const s = await Api.chaosSequences();
    if (s.ok) renderSeqs(s.sequences);
    const r = await Api.chaosReport();
    if (r.ok) renderReport(r);
  }

  function init() {
    if (!$("chaosCard")) return;
    $("chaosRefreshBtn")?.addEventListener("click", refresh);
    refresh();
  }

  return { init, refresh, state };
})();

window.ChaosView = ChaosView;
