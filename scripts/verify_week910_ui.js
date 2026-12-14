/**
 * 第 9/10 周 Web UI 冒烟:主动询问卡片 + 多源状态卡片的真实浏览器复验。
 *
 * 用法:
 *   cd server && python app.py
 *   node scripts/verify_week910_ui.js
 */
const fs = require("fs");
const PUPPETEER = "C:/Users/user/.workbuddy/binaries/node/workspace/node_modules/puppeteer-core";
const EDGE = process.env.BROWSER_BIN || (fs.existsSync("C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe")
  ? "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"
  : "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe");
const BASE = process.env.BASE_URL || "http://127.0.0.1:8000";

let pass = 0, fail = 0;
function check(name, ok, detail = "") {
  (ok ? pass++ : fail++);
  console.log(`  [${ok ? "PASS" : "FAIL"}] ${name}` + (detail ? `: ${detail}` : ""));
}

(async () => {
  if (!fs.existsSync(EDGE)) { console.error("找不到 Edge:" + EDGE); process.exit(2); }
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
  console.log("  第 9/10 周 Web UI 冒烟 —— 主动询问 + 多源状态");
  console.log("==============================================================\n");

  await page.goto(BASE, { waitUntil: "domcontentloaded", timeout: 30000 });
  await new Promise((r) => setTimeout(r, 2000));

  // ---------- 第 9 周:主动询问卡片 ----------
  console.log("--- 第 9 周:主动询问 ---");
  check("询问卡片存在", !!(await page.$("#inquiryCard")));
  const mounted9 = await page.evaluate(() =>
    !!(window.InquiryView && window.App && window.App.groupId));
  check("inquiry.js 与 App 桥接挂载", mounted9);

  // 触发一次询问(模型失败场景),等待渲染
  await page.click('[data-inquiry="model_failed"]');
  await new Promise((r) => setTimeout(r, 1200));
  const activeText = await page.$eval("#inquiryActive", (el) => el.textContent);
  check("主动询问已渲染", activeText.includes("是否重拍") || activeText.includes("画面"), activeText.slice(0, 60));
  check("触发原因显示", activeText.includes("模型失败") || activeText.includes("失败"), "");

  // 有确认/忽略按钮
  const hasConfirm = await page.$("#inqConfirmBtn");
  const hasIgnore = await page.$("#inqIgnoreBtn");
  check("确认重拍按钮存在", !!hasConfirm);
  check("忽略按钮存在", !!hasIgnore);

  // 点忽略 → 应出现冷却提示
  if (hasIgnore) {
    await hasIgnore.click();
    await new Promise((r) => setTimeout(r, 1000));
    const after = await page.$eval("#inquiryActive", (el) => el.textContent);
    check("忽略后进入冷却", after.includes("冷却"), after.slice(0, 60));
  }

  // 运行位置说明渲染
  const runtimeText = await page.$eval("#inquiryRuntime", (el) => el.textContent);
  check("运行位置:模型在服务端", runtimeText.includes("服务端"), "");
  check("运行位置:设备是 ESP32", runtimeText.includes("ESP32"), "");
  check("运行位置:不是准确率", runtimeText.includes("准确率"), "");

  // ---------- 第 10 周:多源状态卡片 ----------
  console.log("--- 第 10 周:多源状态 ---");
  check("多源卡片存在", !!(await page.$("#sourceCard")));
  const mounted10 = await page.evaluate(() => !!(window.SourcesView && window.SourcesView.refresh));
  check("sources.js 挂载", mounted10);

  await new Promise((r) => setTimeout(r, 1500));
  const tableText = await page.$eval("#sourcesTable", (el) => el.textContent);
  check("四来源都显示", ["运动", "视觉", "网络", "定位"].every((s) => tableText.includes(s)), "");
  check("三时刻列头存在", tableText.includes("采集时间") && tableText.includes("观测时间") && tableText.includes("接收时间"), "");
  check("定位源标注无硬件", tableText.includes("无硬件") || tableText.includes("未尝试"), "");

  // 补传旧位置 → 出现补传标记
  const bfBtn = await page.$("#sourceBackfillBtn");
  check("补传按钮存在", !!bfBtn);
  if (bfBtn) {
    await bfBtn.click();
    await new Promise((r) => setTimeout(r, 1200));
    const t2 = await page.$eval("#sourcesTable", (el) => el.textContent);
    check("补传标记为陈旧", t2.includes("陈旧") || t2.includes("补传"), "");
  }

  // 无 JS 报错
  check("无前端 JS 报错", jsErrors.length === 0, jsErrors.slice(0, 3).join(" | "));

  await browser.close();
  console.log("\n==============================================================");
  console.log(`  结果:${pass}/${pass + fail} 项通过`);
  console.log("==============================================================");
  process.exit(fail === 0 ? 0 : 1);
})().catch((e) => { console.error("浏览器冒烟异常:", e); process.exit(3); });
