/**
 * 登录态设计扫描：用 Puppeteer 登录后，把同一浏览器通过 CDP 暴露给 impeccable，
 * 扫描工作台与审查详情（impeccable 的 URL 模式无法携带登录 Cookie）。
 *
 * 依赖：前后端已启动；Google Chrome 或 Chromium 可用。
 * 环境变量：
 *   BASE_URL / API_URL   默认 http://127.0.0.1:3000、http://127.0.0.1:8000
 *   IDCA_EMAIL / IDCA_PASSWORD  必填，用于登录
 *   REVIEW_ID            可选，缺省时取最近一条审查
 *   CDP_PORT             默认 9222
 *   CHROME_PATH          可选，默认探测常见安装路径
 */
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";

import puppeteer from "puppeteer-core";

const BASE = process.env.BASE_URL || "http://127.0.0.1:3000";
const API = process.env.API_URL || "http://127.0.0.1:8000";
const EMAIL = process.env.IDCA_EMAIL || "";
const PASSWORD = process.env.IDCA_PASSWORD || "";
const CDP_PORT = Number(process.env.CDP_PORT || 9222);
const VIEWPORTS = [
  { width: 1280, height: 800 },
  { width: 390, height: 844 },
];

const CHROME_CANDIDATES = [
  process.env.CHROME_PATH,
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
].filter(Boolean);
const chromePath = CHROME_CANDIDATES.find((candidate) => existsSync(candidate));

if (!chromePath) {
  console.error("未找到 Chrome/Chromium，请设置 CHROME_PATH");
  process.exit(1);
}
if (!EMAIL || !PASSWORD) {
  console.error("缺少 IDCA_EMAIL / IDCA_PASSWORD，无法挂载登录态");
  process.exit(1);
}

async function pickReviewId() {
  if (process.env.REVIEW_ID) return process.env.REVIEW_ID;
  const login = await fetch(`${API}/api/v1/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: EMAIL, password: PASSWORD }),
  });
  if (!login.ok) return "";
  const token = (await login.json()).data.access_token;
  const response = await fetch(`${API}/api/v1/reviews?limit=5`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!response.ok) return "";
  const items = (await response.json()).data.items;
  return items.find((item) => item.status === "completed")?.id || items[0]?.id || "";
}

function runScan(target) {
  const command = `npx --yes impeccable@4.12.1 detect --cdp ${CDP_PORT} --target "${target}" --json`;
  const result = spawnSync(command, { shell: true, encoding: "utf8" });
  let findings = null;
  try {
    findings = JSON.parse(result.stdout || "null");
  } catch {
    findings = null;
  }
  return {
    ok: result.status === 0,
    status: result.status,
    findings,
    stderr: (result.stderr || "").trim().slice(-800),
  };
}

const failures = [];
const scans = [];

const browser = await puppeteer.launch({
  executablePath: chromePath,
  headless: true,
  args: [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--force-color-profile=srgb",
    `--remote-debugging-port=${CDP_PORT}`,
  ],
});

try {
  const [page] = await browser.pages();
  for (const extra of await browser.pages()) {
    if (extra !== page) await extra.close();
  }

  await page.setViewport(VIEWPORTS[0]);
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle0" });
  await page.type("#email", EMAIL);
  await page.type("#password", PASSWORD);
  await page.click("button[type=submit]");
  await page.waitForFunction(() => window.location.pathname === "/", { timeout: 20000 });
  await page.waitForSelector("table", { timeout: 20000 });

  const reviewId = await pickReviewId();
  const targets = [
    { name: "workbench", path: "/", selector: "table", target: BASE },
  ];
  if (reviewId) {
    targets.push({
      name: "review",
      path: `/reviews/${reviewId}`,
      selector: "article",
      // 扫描目标必须与浏览器导航一致（详情页），否则扫的是列表页（CR-323）
      target: `${BASE}/reviews/${reviewId}`,
    });
  } else {
    console.warn("没有可用审查记录，跳过审查详情扫描");
  }

  for (const viewport of VIEWPORTS) {
    await page.setViewport(viewport);
    for (const item of targets) {
      await page.goto(`${BASE}${item.path}`, { waitUntil: "networkidle0" });
      await page.waitForSelector(item.selector, { timeout: 20000 });
      await new Promise((resolve) => setTimeout(resolve, 300));

      const result = runScan(item.target);
      scans.push({
        page: item.name,
        viewport: `${viewport.width}x${viewport.height}`,
        status: result.status,
        findings: result.findings,
      });
      if (!result.ok) {
        failures.push({
          page: item.name,
          viewport: `${viewport.width}x${viewport.height}`,
          status: result.status,
          stderr: result.stderr,
        });
      }
    }
  }
} finally {
  await browser.close();
}

console.log(JSON.stringify({ scans, failures }, null, 2));
if (failures.length > 0) {
  console.error(`登录态设计扫描失败：${failures.length} 项`);
  process.exit(1);
}
