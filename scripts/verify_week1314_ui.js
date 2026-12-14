/**
 * 第 13/14 周 Web UI 冒烟:运行位置卡片 + 离线状态卡片。
 * 用法: node scripts/verify_week1314_ui.js  (BROWSER_BIN 可指定浏览器)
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
  console.log("  第 13/14 周 Web UI 冒烟 —— 运行位置 + 离线状态");
  console.log("==============================================================\n");

  await page.goto(BASE, { waitUntil: "domcontentloaded", timeout: 30000 });
  await new Promise((r) => setTimeout(r, 2500));

  // ---------- 第 13 周 ----------
  console.log("--- 第 13 周:运行位置与能力 ---");
  check("运行位置卡片存在", !!(await page.$("#runtimeCard")));
  const m13 = await page.evaluate(() => !!(window.RuntimeView && window.RuntimeView.setOnline));
  check("runtime_ui.js 挂载", m13);
  await page.waitForFunction(
    () => (document.getElementById("rtCaps")?.textContent || "").includes("视觉基线判定"),
    { timeout: 6000 }
  ).catch(() => {});
  const tiers = await page.$eval("#rtTiers", (el) => el.textContent);
  check("三层任务分配渲染", ["设备端", "近端边缘", "服务器"].every(s => tiers.includes(s)), tiers.slice(0, 60));
  const caps = await page.$eval("#rtCaps", (el) => el.textContent);
  check("能力表渲染", caps.includes("视觉基线判定") && caps.includes("大模型语言增强"), "");
  check("断网可用标记", caps.includes("断网可用") && caps.includes("依赖网络"), "");
  const honest = await page.$eval("#rtHonest", (el) => el.textContent);
  check("诚实声明含目标设备待补", honest.includes("目标设备推理") || honest.includes("待补"), honest.slice(0, 60));
  // 断网路由演示
  const offBtn = await page.$("#rtOfflineBtn");
  if (offBtn) {
    await offBtn.click();
    await new Promise((r) => setTimeout(r, 900));
    const routes = await page.$eval("#rtRoutes", (el) => el.textContent);
    check("断网路由演示生效", routes.includes("本地可用") && routes.includes("无法使用"), routes.slice(0, 80));
  }

  // ---------- 第 14 周 ----------
  console.log("--- 第 14 周:离线/恢复状态 ---");
  check("离线卡片存在", !!(await page.$("#offlineCard")));
  const m14 = await page.evaluate(() => !!(window.OfflineView && window.OfflineView.refresh));
  check("offline_ui.js 挂载", m14);
  await new Promise((r) => setTimeout(r, 800));
  const net = await page.$eval("#offNetBadge", (el) => el.textContent);
  check("网络状态徽章", net.includes("在线") || net.includes("离线"), net);
  const counts = await page.$eval("#offCounts", (el) => el.textContent);
  check("四状态分布渲染", counts.includes("本地已保存") && counts.includes("远端已收"), counts.slice(0, 80));
  // 注入断网 + 入队 → 双重状态
  const enqueueBtn = await page.$("#offEnqueueBtn");
  if (enqueueBtn) {
    await enqueueBtn.click();
    await new Promise((r) => setTimeout(r, 800));
    const queue = await page.$eval("#offQueue", (el) => el.textContent);
    check("本地已保存状态显示", queue.includes("本地已保存") || queue.includes("已发出"), queue.slice(0, 60));
    check("原始/补传时间分列", queue.includes("原始观测") && queue.includes("补传"), "");
  }
  const injBtns = await page.$$eval("[data-off-event]", els => els.length);
  check("状态注入按钮存在", injBtns >= 3, `${injBtns} 个`);
  const honest14 = await page.$eval("#offHonest", (el) => el.textContent);
  check("双重状态诚实说明", honest14.includes("本地已保存") && honest14.includes("远端已收"), honest14.slice(0, 70));

  check("无前端 JS 报错", jsErrors.length === 0, jsErrors.slice(0, 3).join(" | "));

  await browser.close();
  console.log("\n==============================================================");
  console.log(`  结果:${pass}/${pass + fail} 项通过`);
  console.log("==============================================================");
  process.exit(fail === 0 ? 0 : 1);
})().catch((e) => { console.error("浏览器冒烟异常:", e); process.exit(3); });
