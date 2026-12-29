// 截图与响应式巡检：登录后对工作台 / 审查详情 / 法规 / C4 页面逐档截图并检查横向溢出。
// 环境变量：
//   CHROME_PATH                可选，默认探测常见安装路径（Windows / Linux / macOS）
//   BASE_URL                   默认 http://127.0.0.1:3000
//   OUT_DIR                    默认 .screenshots
//   REVIEW_ID                  可选，给了才截图审查详情
//   IDCA_EMAIL / IDCA_PASSWORD 必填，用于登录
//   IDCA_CHROME_NO_SANDBOX=1   在容器内运行 Chrome 时才显式关闭沙箱
import { existsSync } from "node:fs";
import fs from "node:fs/promises";
import path from "node:path";
import process from "node:process";

import puppeteer from "puppeteer-core";

const CHROME_CANDIDATES = [
  process.env.CHROME_PATH,
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
].filter(Boolean);
const OUT = process.env.OUT_DIR || ".screenshots";
const REVIEW_ID = process.env.REVIEW_ID || "";
const EMAIL = process.env.IDCA_EMAIL || "";
const PASSWORD = process.env.IDCA_PASSWORD || "";
const WIDTHS = [1440, 1280, 1024, 768, 390];

const results = [];
const errors = [];

function resolveBase(raw) {
  let url;
  try {
    url = new URL(raw || "http://127.0.0.1:3000");
  } catch {
    throw new Error(`BASE_URL 不是合法 URL：${raw}`);
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new Error(`BASE_URL 仅支持 http(s)：${url.href}`);
  }
  return `${url.origin}${url.pathname.replace(/\/+$/, "")}`;
}

function chromeArgs() {
  return [
    "--disable-dev-shm-usage",
    "--force-color-profile=srgb",
    ...(process.env.IDCA_CHROME_NO_SANDBOX === "1" ? ["--no-sandbox"] : []),
  ];
}

// 固定 sleep 在慢机器上会量到布局中间态：先等两帧 rAF，再留一点过渡时间。
async function waitForLayout(page) {
  await page.evaluate(
    () =>
      new Promise((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
      }),
  );
  await new Promise((resolve) => setTimeout(resolve, 200));
}

// 只量 documentElement 会漏掉 body 上的溢出，也定位不到肇事元素。
async function measureOverflow(page) {
  return page.evaluate(() => {
    const doc = document.documentElement;
    const body = document.body;
    const scrollWidth = Math.max(doc?.scrollWidth || 0, body?.scrollWidth || 0);
    const clientWidth = Math.max(doc?.clientWidth || 0, body?.clientWidth || 0);
    const overflow = scrollWidth > clientWidth + 1;
    const offenders = overflow
      ? Array.from(document.querySelectorAll("body *"))
          .filter((element) => {
            const rect = element.getBoundingClientRect();
            return rect.width > 0 && rect.right > clientWidth + 1;
          })
          .slice(0, 5)
          .map((element) => {
            const className =
              typeof element.className === "string" ? element.className.trim() : "";
            return `${element.tagName.toLowerCase()}${element.id ? `#${element.id}` : ""}${
              className ? `.${className.split(/\s+/).slice(0, 2).join(".")}` : ""
            }`;
          })
      : [];
    return { overflow, scrollWidth, clientWidth, offenders };
  });
}

async function captureViewports(page, { name, prefix, widths = WIDTHS, skipWidth = null }) {
  for (const width of widths) {
    await page.setViewport({ width, height: 900 });
    await waitForLayout(page);
    results.push({ page: name, width, ...(await measureOverflow(page)) });
    if (width !== skipWidth) {
      await page.screenshot({ path: path.join(OUT, `${prefix}-${width}.png`) });
    }
  }
}

async function waitForSelectorOrThrow(page, selector, hint) {
  try {
    await page.waitForSelector(selector, { timeout: 20000 });
  } catch {
    throw new Error(`${hint}：等待 ${selector} 超时（当前 ${page.url()}）`);
  }
}

async function main() {
  const base = resolveBase(process.env.BASE_URL);
  const chromePath = CHROME_CANDIDATES.find((candidate) => existsSync(candidate));
  if (!chromePath) throw new Error("未找到 Chrome/Chromium，请设置 CHROME_PATH");
  if (!EMAIL || !PASSWORD) throw new Error("缺少 IDCA_EMAIL / IDCA_PASSWORD，无法登录截图");

  await fs.mkdir(OUT, { recursive: true });
  const browser = await puppeteer.launch({
    executablePath: chromePath,
    headless: true,
    args: chromeArgs(),
  });

  try {
    const page = await browser.newPage();
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });
    page.on("pageerror", (error) => errors.push(String(error)));

    await page.setViewport({ width: 1440, height: 900 });
    await page.goto(`${base}/login`, { waitUntil: "networkidle0" });
    await page.screenshot({ path: path.join(OUT, "01-login-1440.png") });

    await waitForSelectorOrThrow(page, "#email", "登录页未渲染");
    await page.type("#email", EMAIL);
    await page.type("#password", PASSWORD);
    await page.click("button[type=submit]");
    try {
      await page.waitForFunction(() => window.location.pathname === "/", { timeout: 20000 });
    } catch {
      const hint = await page
        .evaluate(() => (document.body.innerText || "").trim().slice(0, 200))
        .catch(() => "");
      throw new Error(`登录失败：未跳转到工作台（停留在 ${page.url()}）。页面提示：${hint}`);
    }
    await waitForSelectorOrThrow(page, "table", "工作台表格未渲染");
    await page.screenshot({ path: path.join(OUT, "02-workbench-1440.png") });
    await captureViewports(page, { name: "workbench", prefix: "03-workbench", skipWidth: 1440 });

    if (REVIEW_ID) {
      await page.setViewport({ width: 1440, height: 900 });
      await page.goto(`${base}/reviews/${REVIEW_ID}`, { waitUntil: "networkidle0" });
      await waitForSelectorOrThrow(page, "article", "审查详情未渲染");
      await page.screenshot({ path: path.join(OUT, "04-review-1440.png") });
      await captureViewports(page, {
        name: "review",
        prefix: "05-review",
        widths: [1280, 1024, 768, 390],
      });
    }

    // 法规检索与问答：条文表格必须真实渲染，四档无横向滚动
    await page.setViewport({ width: 1440, height: 900 });
    await page.goto(`${base}/law`, { waitUntil: "networkidle0" });
    await waitForSelectorOrThrow(page, "table", "法规页表格未渲染");
    await page.screenshot({ path: path.join(OUT, "06-law-1440.png") });
    await captureViewports(page, {
      name: "law",
      prefix: "07-law",
      widths: [1280, 1024, 768, 390],
    });

    // C4 页面：影响评估与安全事件（表单与列表都要真实渲染）
    // 注意：循环变量不能叫 path——会遮蔽顶部 import 的 node:path（CR-323）
    for (const [key, route, file] of [
      ["dpia", "/dpia", "08-dpia"],
      ["incidents", "/incidents", "10-incidents"],
    ]) {
      await page.setViewport({ width: 1440, height: 900 });
      await page.goto(`${base}${route}`, { waitUntil: "networkidle0" });
      await waitForSelectorOrThrow(page, "form, input", `${key} 页表单未渲染`);
      await page.screenshot({ path: path.join(OUT, `${file}-1440.png`) });
      await captureViewports(page, {
        name: key,
        prefix: file,
        widths: [1280, 1024, 768, 390],
      });
    }
  } finally {
    await browser.close();
  }
}

main()
  .then(() => {
    console.log(JSON.stringify({ results, errors }, null, 2));
  })
  .catch((error) => {
    console.error(`截图巡检失败：${error?.stack || error}`);
    console.log(JSON.stringify({ results, errors }, null, 2));
    process.exitCode = 1;
  });
