/**
 * migration_ui.js —— 第 17 周:模块迁移索引
 *
 * 职责:
 *  - 可复用模块表(输入/状态/输出/失败处理)
 *  - 登记迁移方案(硬件暂缺标待实物验证)
 *  - 修改前后对照 + 发布索引
 */
const MigrationView = (() => {
  const $ = Utils.$;
  const state = { modules: null };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function toast(msg) { if (window.App && window.App.toast) window.App.toast(msg); }

  function renderModules(mods) {
    state.modules = mods;
    $("migModules").innerHTML = Object.keys(mods).map(id => {
      const m = mods[id];
      return `<div class="mig-module">
        <b>${esc(m.name)}</b> <span class="muted">${esc(m.file)}</span>
        <div><b>输入</b>:${esc(m.input)}</div>
        <div><b>状态</b>:${esc(m.state)}</div>
        <div><b>输出</b>:${esc(m.output)}</div>
        <div><b>失败处理</b>:${esc(m.failure)}</div>
        <div class="muted">依赖:${esc(m.dependency)}</div>
      </div>`;
    }).join("");
    const sel = $("migModuleSel");
    if (sel) sel.innerHTML = Object.keys(mods).map(id =>
      `<option value="${esc(id)}">${esc(mods[id].name)}</option>`).join("");
  }

  function renderIndex(idx) {
    const items = idx.items || [];
    $("migIndexSummary").innerHTML = `
      <span class="badge completed">方案 ${idx.plans || 0}</span>
      <span class="badge pending">对照 ${idx.compares || 0}</span>
      <span class="badge completed">已发布 ${idx.published || 0}</span>`;
    $("migIndex").innerHTML = items.length ? items.map(it => `
      <div class="mig-module">
        <b>${esc(it.module_name)}</b> → ${esc(it.target_project)}
        <span class="badge ${it.published ? 'completed' : 'idle'}">${it.published ? '已发布' : '未发布'}</span>
        <div class="muted">改动:${esc(it.change_desc)}</div>
        ${it.external_deps ? `<div class="muted">外部依赖:${esc(it.external_deps)}</div>` : ''}
        ${it.pending_verify ? `<div class="off-warn">${esc(it.pending_verify)}</div>` : ''}
        ${(it.compares || []).map(c => `<div class="muted">前后对照:${esc(c.before)} → ${esc(c.after)}
          ${c.regression ? '· 回归:' + esc(c.regression) : ''}</div>`).join("")}
        <button class="btn small" type="button" data-mig-compare="${esc(it.plan_id)}">加一条前后对照</button>
      </div>`).join("") : '<div class="muted">还没有迁移方案。选模块登记一个(只要求一个可运行模块)。</div>';
    $("migIndex").querySelectorAll("[data-mig-compare]").forEach(b => {
      b.addEventListener("click", () => addCompare(b.getAttribute("data-mig-compare")));
    });
    const pending = idx.pending_verify || [];
    $("migPending").innerHTML = pending.length
      ? pending.map(p => `<div class="off-warn">待补验:${esc(p)}</div>`).join("")
      : '<div class="muted">无待补验项</div>';
  }

  async function addPlan() {
    const body = {
      module_id: $("migModuleSel")?.value,
      target_project: $("migTargetInput")?.value || "个人项目",
      change_desc: $("migChangeInput")?.value || "",
      external_deps: $("migDepsInput")?.value || "",
      pending_verify: $("migPendingInput")?.value || "",
      hardware_available: ($("migHwSel")?.value === "yes"),
    };
    const r = await Api.migrationPlan(body);
    toast(r.answer || (r.error || "已登记"));
    if (r.ok) refresh();
  }

  async function addCompare(planId) {
    const before = prompt("修改前是什么?(简述)");
    if (before === null) return;
    const after = prompt("修改后是什么?(简述)") || "";
    const regression = prompt("回归结果?(如:verify_week15 通过)") || "";
    const r = await Api.postJson(CONFIG.api.migrationCompare, {
      plan_id: planId, before, after, evidence: "", regression,
    });
    toast(r.answer || "已记录");
    refresh();
  }

  async function refresh() {
    const m = await Api.migrationModules();
    if (m.ok) renderModules(m.modules);
    const idx = await Api.migrationIndex();
    if (idx.ok) renderIndex(idx);
  }

  function init() {
    if (!$("migCard")) return;
    $("migAddPlanBtn")?.addEventListener("click", addPlan);
    $("migRefreshBtn")?.addEventListener("click", refresh);
    refresh();
  }

  return { init, refresh, state };
})();

window.MigrationView = MigrationView;
