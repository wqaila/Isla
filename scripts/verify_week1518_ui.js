/**
 * 第 15-18 周 Web UI 冒烟:联调/体验/迁移/验收四张卡片。
 * 用法: node scripts/verify_week1518_ui.js  (BROWSER_BIN 可指定浏览器)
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
  if (!EDGE) { console.error("找不到浏览器"); process.exit(2); }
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
  console.log("  第 15-18 周 Web UI 冒烟 —— 联调/体验/迁移/验收");
  console.log("==============================================================\n");

  await page.goto(BASE, { waitUntil: "domcontentloaded", timeout: 30000 });
  await new Promise((r) => setTimeout(r, 2500));

  // ---------- 第 15 周 ----------
  console.log("--- 第 15 周:系统联调 ---");
  check("联调卡片存在", !!(await page.$("#chaosCard")));
  check("chaos_ui.js 挂载", await page.evaluate(() => !!(window.ChaosView && window.ChaosView.refresh)));
  await page.waitForFunction(
    () => (document.getElementById("chaosSeqs")?.textContent || "").includes("重复到达"),
    { timeout: 6000 }).catch(() => {});
  const seqs = await page.$eval("#chaosSeqs", (el) => el.textContent);
  check("异常序列渲染", seqs.includes("重复到达") && seqs.includes("过期控制任务"), seqs.slice(0, 50));
  // 运行一个序列
  const runBtn = await page.$('[data-chaos-seq="duplicate"]');
  if (runBtn) {
    await runBtn.click();
    await new Promise((r) => setTimeout(r, 1200));
    const runs = await page.$eval("#chaosRuns", (el) => el.textContent);
    check("运行后出现回归结果", runs.includes("通过") || runs.includes("失败"), runs.slice(0, 40));
  }

  // ---------- 第 16 周 ----------
  console.log("--- 第 16 周:体验检验 ---");
  check("体验卡片存在", !!(await page.$("#utCard")));
  check("usertest_ui.js 挂载", await page.evaluate(() => !!(window.UserTestView && window.UserTestView.refresh)));
  await page.waitForFunction(
    () => (document.getElementById("utTasks")?.textContent || "").includes("抓拍"),
    { timeout: 6000 }).catch(() => {});
  const utTasks = await page.$eval("#utTasks", (el) => el.textContent);
  check("测试任务渲染", utTasks.includes("抓拍") && utTasks.includes("第9周"), utTasks.slice(0, 40));
  const utMetrics = await page.$eval("#utMetrics", (el) => el.textContent);
  check("指标渲染", utMetrics.includes("完成率") && utMetrics.includes("恢复成功率"), "");
  const utLimits = await page.$eval("#utLimits", (el) => el.textContent);
  check("局限声明渲染", utLimits.includes("满意评价") || utLimits.includes("小样本"), utLimits.slice(0, 50));

  // ---------- 第 17 周 ----------
  console.log("--- 第 17 周:模块迁移 ---");
  check("迁移卡片存在", !!(await page.$("#migCard")));
  check("migration_ui.js 挂载", await page.evaluate(() => !!(window.MigrationView && window.MigrationView.refresh)));
  await page.waitForFunction(
    () => (document.getElementById("migModules")?.textContent || "").includes("主动询问"),
    { timeout: 6000 }).catch(() => {});
  const migMods = await page.$eval("#migModules", (el) => el.textContent);
  check("模块表渲染", migMods.includes("主动询问") && migMods.includes("输入"), migMods.slice(0, 40));

  // ---------- 第 18 周 ----------
  console.log("--- 第 18 周:现场验收 ---");
  check("验收卡片存在", !!(await page.$("#accCard")));
  check("acceptance_ui.js 挂载", await page.evaluate(() => !!(window.AcceptanceView && window.AcceptanceView.refresh)));
  await page.waitForFunction(
    () => (document.getElementById("accTasks")?.textContent || "").includes("正常任务"),
    { timeout: 6000 }).catch(() => {});
  const accTasks = await page.$eval("#accTasks", (el) => el.textContent);
  check("核心任务渲染", accTasks.includes("正常任务") && accTasks.includes("失败任务"), accTasks.slice(0, 40));
  const accHonest = await page.$eval("#accHonest", (el) => el.textContent);
  check("证据诚实声明", accHonest.includes("视频") || accHonest.includes("不认定"), accHonest.slice(0, 50));
  const evSel = await page.$eval("#accEvidenceSel", (el) => el.textContent);
  check("证据类型选项含不认定", evSel.includes("不认定"), evSel.slice(0, 50));

  check("无前端 JS 报错", jsErrors.length === 0, jsErrors.slice(0, 3).join(" | "));

  await browser.close();
  console.log("\n==============================================================");
  console.log(`  结果:${pass}/${pass + fail} 项通过`);
  console.log("==============================================================");
  process.exit(fail === 0 ? 0 : 1);
})().catch((e) => { console.error("浏览器冒烟异常:", e); process.exit(3); });
