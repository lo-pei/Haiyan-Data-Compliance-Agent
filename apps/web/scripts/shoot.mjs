import fs from "node:fs/promises";
import path from "node:path";

import puppeteer from "puppeteer-core";

const CHROME =
  process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const BASE = "http://127.0.0.1:3000";
const OUT = process.env.OUT_DIR || ".screenshots";
const REVIEW_ID = process.env.REVIEW_ID || "";
const EMAIL = process.env.IDCA_EMAIL || "";
const PASSWORD = process.env.IDCA_PASSWORD || "";

const results = [];
const errors = [];

await fs.mkdir(OUT, { recursive: true });

const browser = await puppeteer.launch({
  executablePath: CHROME,
  headless: true,
  args: ["--no-sandbox", "--disable-dev-shm-usage", "--force-color-profile=srgb"],
});

async function measure(page, name, width) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
  );
  results.push({ page: name, width, overflow });
}

try {
  const page = await browser.newPage();
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  page.on("pageerror", (error) => errors.push(String(error)));

  await page.setViewport({ width: 1440, height: 900 });
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle0" });
  await page.screenshot({ path: path.join(OUT, "01-login-1440.png") });

  await page.type("#email", EMAIL);
  await page.type("#password", PASSWORD);
  await page.click("button[type=submit]");
  await page.waitForFunction(() => window.location.pathname === "/", { timeout: 20000 });
  await page.waitForSelector("table", { timeout: 20000 });
  await page.screenshot({ path: path.join(OUT, "02-workbench-1440.png") });

  for (const width of [1440, 1280, 1024, 768, 390]) {
    await page.setViewport({ width, height: 900 });
    await new Promise((resolve) => setTimeout(resolve, 300));
    await measure(page, "workbench", width);
    if (width !== 1440) {
      await page.screenshot({ path: path.join(OUT, `03-workbench-${width}.png`) });
    }
  }

  if (REVIEW_ID) {
    await page.setViewport({ width: 1440, height: 900 });
    await page.goto(`${BASE}/reviews/${REVIEW_ID}`, { waitUntil: "networkidle0" });
    await page.waitForSelector("article", { timeout: 20000 });
    await page.screenshot({ path: path.join(OUT, "04-review-1440.png") });

    for (const width of [1280, 1024, 768, 390]) {
      await page.setViewport({ width, height: 900 });
      await new Promise((resolve) => setTimeout(resolve, 300));
      await measure(page, "review", width);
      await page.screenshot({ path: path.join(OUT, `05-review-${width}.png`) });
    }
  }

  // 法规检索与问答：条文表格必须真实渲染，四档无横向滚动
  await page.setViewport({ width: 1440, height: 900 });
  await page.goto(`${BASE}/law`, { waitUntil: "networkidle0" });
  await page.waitForSelector("table", { timeout: 20000 });
  await page.screenshot({ path: path.join(OUT, "06-law-1440.png") });

  for (const width of [1280, 1024, 768, 390]) {
    await page.setViewport({ width, height: 900 });
    await new Promise((resolve) => setTimeout(resolve, 300));
    await measure(page, "law", width);
    await page.screenshot({ path: path.join(OUT, `07-law-${width}.png`) });
  }

  // C4 页面：影响评估与安全事件（表单与列表都要真实渲染）
  // 注意：循环变量不能叫 path——会遮蔽顶部 import 的 node:path（CR-323）
  for (const [key, route, file] of [
    ["dpia", "/dpia", "08-dpia"],
    ["incidents", "/incidents", "10-incidents"],
  ]) {
    await page.setViewport({ width: 1440, height: 900 });
    await page.goto(`${BASE}${route}`, { waitUntil: "networkidle0" });
    await page.waitForSelector("form, input", { timeout: 20000 });
    await page.screenshot({ path: path.join(OUT, `${file}-1440.png`) });

    for (const width of [1280, 1024, 768, 390]) {
      await page.setViewport({ width, height: 900 });
      await new Promise((resolve) => setTimeout(resolve, 300));
      await measure(page, key, width);
      await page.screenshot({ path: path.join(OUT, `${file}-${width}.png`) });
    }
  }
} finally {
  await browser.close();
}

console.log(JSON.stringify({ results, errors }, null, 2));
