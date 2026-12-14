/**
 * context_ui.js —— 第 11 周:证据上下文卡片(三层数据 + 已知/待确认)
 *
 * 职责:
 *  - 展示三层:原始观测 / 派生状态 / 交互决策
 *  - "已知事实 + 待确认信息"的解释与追问
 *  - 冲突/缺失标注;证据来源、更新时间、规则版本
 *  - 三条诚实纪律的可见声明:遮挡≠危险、陈旧坐标≠当前位置、模型推断≠观测
 */
const ContextView = (() => {
  const $ = Utils.$;
  const state = { timer: null, data: null };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function groupId() { return (window.App && window.App.groupId()) || CONFIG.defaultGroupId; }
  function toast(msg) { if (window.App && window.App.toast) window.App.toast(msg); }

  const KIND_CLS = { "传感器观测": "completed", "模型推断": "pending" };
  const STATE_CN = {
    still: "静止", moving: "移动", unknown: "未知", stale: "陈旧",
    reported: "已报告", no_fix: "本次无解", no_hardware: "无硬件",
    occluded: "遮挡/不可用", degraded: "画面降级", usable: "可用",
  };

  function renderLayers(c) {
    const dec = c.decision || {};
    // 已知事实 + 待确认
    const known = (dec.known || []).map(k => `
      <div class="ctx-fact">
        <span class="badge completed">已知</span> ${esc(k.text)}
        <div class="muted">来源:${esc(k.source)} · ${esc(k.kind)} · 证据:${esc(k.evidence)}</div>
      </div>`).join("") || '<div class="muted">暂无可确认事实</div>';
    const pending = (dec.pending || []).map(p => `
      <div class="ctx-fact">
        <span class="badge pending">待确认</span> ${esc(p.text)}
        <div class="muted">来源:${esc(p.source)} · ${esc(p.kind)} · 原因:${esc(p.reason)}</div>
      </div>`).join("") || '<div class="muted">暂无待确认项</div>';
    const conflicts = (dec.conflicts || []).map(x => `
      <div class="ctx-conflict"><b>冲突:</b> ${esc(x.text)}</div>`).join("")
      || '<div class="muted">未检测到冲突</div>';
    const gaps = (dec.gaps || []).map(g =>
      `<span class="badge idle">${esc(g.source)}:${esc(g.reason)}</span>`).join(" ")
      || '<span class="muted">无缺失来源</span>';
    $("ctxDecision").innerHTML = `
      <div class="ctx-answer">${esc(dec.answer || "")}</div>
      <div class="ctx-followup">${esc(dec.followup || "")}</div>
      <div class="voice-block-title">已知事实</div>${known}
      <div class="voice-block-title">待确认信息</div>${pending}
      <div class="voice-block-title">冲突与缺失</div>${conflicts}<div style="margin-top:6px">${gaps}</div>`;

    // 派生状态三层对照
    $("ctxDerived").innerHTML = (c.derived || []).map(d => `
      <tr>
        <td><b>${esc(d.name)}</b></td>
        <td><span class="badge ${KIND_CLS[d.kind] || 'idle'}">${esc(d.kind)}</span></td>
        <td>${esc(STATE_CN[d.state] || d.state)}</td>
        <td>${esc(d.text)}</td>
        <td class="muted">${esc(d.rule)}<br>${esc(d.evidence)}</td>
        <td>${esc(d.freshness)} · ${d.age_ms != null ? Math.floor(d.age_ms/1000)+'s' : '—'}</td>
      </tr>`).join("") || '<tr><td colspan="6" class="muted">暂无派生状态</td></tr>';

    // 原始观测(三时刻)
    $("ctxRaw").innerHTML = (c.raw || []).map(r => `
      <div class="ctx-raw-item">
        <b>${esc(r.source)}</b>
        <span class="badge ${KIND_CLS[r.kind] || 'idle'}">${esc(r.kind)}</span>
        <span class="muted">观测:${Utils.fmtTime(r.observed_at_ms)} 接收:${Utils.fmtTime(r.received_at_ms)}
        ${r.backfill ? '·补传' : ''} · status=${esc(r.status)}</span>
        <div class="muted">${esc(JSON.stringify(r.raw))}</div>
      </div>`).join("") || '<div class="muted">暂无原始观测</div>';

    $("ctxMeta").innerHTML = `规则版本:${esc(c.rules_version)} · 服务时间:${Utils.fmtTime(c.server_time_ms)}
      · 时间窗:${esc(JSON.stringify(c.window_ms || {}))}`;
  }

  async function refresh() {
    const c = await Api.context(groupId());
    if (!c.ok) return;
    state.data = c;
    renderLayers(c);
  }

  async function askExplain() {
    const r = await Api.contextExplain(groupId());
    if (r.ok) {
      $("ctxExplainText").textContent = r.text;
      toast("已生成可解释回复");
    }
  }

  function init() {
    if (!$("contextCard")) return;
    $("ctxExplainBtn")?.addEventListener("click", askExplain);
    $("ctxRefreshBtn")?.addEventListener("click", refresh);
    refresh();
    state.timer = setInterval(refresh, CONFIG.context.pollIntervalMs);
  }

  return { init, refresh, state };
})();

window.ContextView = ContextView;
