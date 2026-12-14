/**
 * 第 7/8 周 Web UI 冒烟:环境图像卡片的真实浏览器复验。
 *
 * 目的:接口层 verify_week7/8 跑的是 CLI,页面按钮是否绑对、判定是否渲染、
 *      有没有 JS 报错,只有真浏览器能证明。
 *
 * 用法:
 *   cd server && python app.py
 *   node scripts/verify_image_ui.js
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
  console.log("  第 7/8 周 Web UI 冒烟复验 —— 环境图像卡片");
  console.log("  页面: " + BASE);
  console.log("==============================================================\n");

  await page.goto(BASE, { waitUntil: "domcontentloaded", timeout: 30000 });

  // 1) 卡片存在 + 模块挂载
  await new Promise((r) => setTimeout(r, 1500));
  const card = await page.$("#imageCard");
  check("环境图像卡片存在于页面", !!card);
  const mounted = await page.evaluate(() => !!(window.ImageView && window.App && window.App.reloadImages));
  check("image.js 与 app.js 桥接挂载成功", mounted);

  // 2) 抓拍按钮可点(板子离线也会回状态,不应抛 JS 错)
  const btn = await page.$("#imageCaptureBtn");
  check("抓拍按钮存在", !!btn);
  if (btn) {
    await btn.click();
    await new Promise((r) => setTimeout(r, 800));
    const status = await page.$eval("#imageCaptureStatus", (el) => el.textContent.trim());
    check("点抓拍后状态区有反馈", status.length > 0 && status.indexOf("采集") >= 0 ||
          status.indexOf("下发") >= 0 || status.indexOf("失败") >= 0, status.slice(0, 50));
  }

  // 3) 图像列表加载(前面 verify 脚本已上传若干图)
  await new Promise((r) => setTimeout(r, 1000));
  const thumbs = await page.$$eval(".img-thumb", (els) => els.length);
  check("图像缩略图列表已渲染", thumbs > 0, `${thumbs} 张`);

  // 4) 点选一张后有视觉判定区(标签 + 置信度 + 模型版本)
  if (thumbs > 0) {
    await page.click(".img-thumb");
    await new Promise((r) => setTimeout(r, 800));
    const detail = await page.$eval("#imageDetail", (el) => el.textContent);
    check("判定区显示置信度", detail.includes("置信度"), "");
    check("判定区显示模型版本", detail.includes("baseline-v1") || detail.includes("模型"), "");
    check("判定区非准确率声明", detail.includes("准确率") || detail.includes("无法确定"), "");
  }

  // 5) 无 JS 报错
  check("无前端 JS 报错", jsErrors.length === 0, jsErrors.slice(0, 3).join(" | "));

  await browser.close();
  console.log("\n==============================================================");
  console.log(`  结果:${pass}/${pass + fail} 项通过`);
  console.log("==============================================================");
  process.exit(fail === 0 ? 0 : 1);
})().catch((e) => { console.error("浏览器冒烟异常:", e); process.exit(3); });
