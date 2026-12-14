/**
 * 第 11/12 周 Web UI 冒烟:证据上下文卡片 + 提醒偏好卡片。
 * 用法: node scripts/verify_week1112_ui.js
 */
const fs = require("fs");
const PUPPETEER = "C:/Users/user/.workbuddy/binaries/node/workspace/node_modules/puppeteer-core";
const CANDIDATES = [
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
];
const EDGE = process.env.BROWSER_BIN || CANDIDATES.find((p) => fs.existsSync(p));
const BASE = process.env.BASE_URL || "http://127.0.0.1:8000";

let pass = 0, fail = 0;
function check(name, ok, detail = "") {
  (ok ? pass++ : fail++);
  console.log(`  [${ok ? "PASS" : "FAIL"}] ${name}` + (detail ? `: ${detail}` : ""));
}

(async () => {
  if (!EDGE) { console.error("找不到 Edge/Chrome"); process.exit(2); }
  console.log("browser:", EDGE);
  const puppeteer = require(PUPPETEER);
  const browser = await puppeteer.launch({
    executablePath: EDGE, headless: "new",
    args: ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
  });
  const page = await browser.newPage();
  await page.setViewport({ width: 1400, height: 1000, deviceScaleFactor: 1 });
  const jsErrors = [];
  page.on("pageerror", (e) => jsErrors.push("pageerror: " + e.message));
  page.on("console", (m) => { if (m.type() === "error") jsErrors.push("console.error: " + m.text()); });
  page.on("requestfailed", (r) => { if (r.url().startsWith(BASE)) jsErrors.push("requestfailed: " + r.url()); });

  console.log("==============================================================");
  console.log("  第 11/12 周 Web UI 冒烟 —— 证据上下文 + 提醒偏好");
  console.log("==============================================================\n");

  // 先给默认组 G03 播一条原始观测,保证上下文卡片有内容可渲染
  const seed = await fetch(BASE + "/api/source/event", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ source: "vision", group_id: "G03", status: "ok",
      observed_at_ms: Date.now() - 2000, raw: { label: "usable", confidence: 0.9 } }),
  }).then((r) => r.json()).catch(() => ({}));

  await page.goto(BASE, { waitUntil: "domcontentloaded", timeout: 30000 });
  await new Promise((r) => setTimeout(r, 2500));

  // ---------- 第 11 周 ----------
  console.log("--- 第 11 周:证据上下文 ---");
  check("上下文卡片存在", !!(await page.$("#contextCard")));
  const m11 = await page.evaluate(() => !!(window.ContextView && window.ContextView.refresh));
  check("context_ui.js 挂载", m11);
  // 等上下文卡片渲染出内容(轮询间隔 4s,这里最多等 6s)
  await page.waitForFunction(
    () => (document.getElementById("ctxDerived")?.textContent || "").includes("画面可用性"),
    { timeout: 6000 }
  ).catch(() => {});
  const derivedHtml = await page.$eval("#ctxDerived", (el) => el.textContent);
  check("三层派生状态表渲染", derivedHtml.includes("画面可用性") && derivedHtml.includes("传感器观测"), derivedHtml.slice(0, 50));
  const decHtml = await page.$eval("#ctxDecision", (el) => el.textContent);
  check("已知/待确认区渲染", decHtml.includes("已知事实") && decHtml.includes("待确认信息"), "");
  const metaHtml = await page.$eval("#ctxMeta", (el) => el.textContent);
  check("规则版本显示", metaHtml.includes("context-rules"), metaHtml.slice(0, 60));
  // 生成解释
  const expBtn = await page.$("#ctxExplainBtn");
  if (expBtn) {
    await expBtn.click();
    await new Promise((r) => setTimeout(r, 800));
    const expText = await page.$eval("#ctxExplainText", (el) => el.textContent);
    check("生成可解释回复", expText.includes("已知") || expText.includes("context-rules"), expText.slice(0, 50));
  }

  // ---------- 第 12 周 ----------
  console.log("--- 第 12 周:提醒偏好 ---");
  check("偏好卡片存在", !!(await page.$("#prefCard")));
  const m12 = await page.evaluate(() => !!(window.PreferencesView && window.PreferencesView.refresh));
  check("preferences_ui.js 挂载", m12);
  await new Promise((r) => setTimeout(r, 800));
  const curHtml = await page.$eval("#prefCurrent", (el) => el.textContent);
  check("当前偏好渲染", curHtml.includes("配置版本"), curHtml.slice(0, 60));
  const actBtns = await page.$$eval("[data-pref-action]", (els) => els.length);
  check("五个显式反馈按钮", actBtns >= 5, `${actBtns} 个`);
  // 点忽略 → 状态变化
  const ignoreBtn = await page.$('[data-pref-action="ignore"]');
  if (ignoreBtn) {
    await ignoreBtn.click();
    await new Promise((r) => setTimeout(r, 1000));
    const after = await page.$eval("#prefCurrent", (el) => el.textContent);
    check("忽略后状态更新", after.includes("已忽略"), after.slice(0, 60));
    // 恢复默认
    const resetBtn = await page.$("#prefResetBtn");
    await resetBtn.click();
    await new Promise((r) => setTimeout(r, 1000));
    const back = await page.$eval("#prefCurrent", (el) => el.textContent);
    check("恢复默认生效", back.includes("默认"), back.slice(0, 60));
  }
  const histHtml = await page.$eval("#prefHistory", (el) => el.textContent);
  check("反馈历史渲染", histHtml.includes("忽略") || histHtml.includes("恢复默认"), histHtml.slice(0, 50));

  check("无前端 JS 报错", jsErrors.length === 0, jsErrors.slice(0, 3).join(" | "));

  await browser.close();
  console.log("\n==============================================================");
  console.log(`  结果:${pass}/${pass + fail} 项通过`);
  console.log("==============================================================");
  process.exit(fail === 0 ? 0 : 1);
})().catch((e) => { console.error("浏览器冒烟异常:", e); process.exit(3); });
