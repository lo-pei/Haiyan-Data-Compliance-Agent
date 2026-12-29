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
 *   IDCA_CHROME_NO_SANDBOX=1  在容器内运行 Chrome 时才显式关闭沙箱
 */
import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { promisify } from "node:util";

import puppeteer from "puppeteer-core";

const execFileAsync = promisify(execFile);

const SAFE_CLI_ARG = /^[A-Za-z0-9_@\-./:=?]+$/;
const REVIEW_ID_PATTERN = /^[A-Za-z0-9_-]{1,64}$/;
const VIEWPORTS = [
  { width: 1280, height: 800 },
  { width: 390, height: 844 },
];
// 外部扫描 CLI 的上限：npx 卡死时不再无限等待
const SCAN_TIMEOUT_MS = 180000;
const MAX_OUTPUT_BYTES = 20 * 1024 * 1024;

const CHROME_CANDIDATES = [
  process.env.CHROME_PATH,
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
].filter(Boolean);

function normalizeBase(raw, fallback) {
  let url;
  try {
    url = new URL(raw || fallback);
  } catch {
    throw new Error(`BASE_URL / API_URL 不是合法 URL：${raw}`);
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new Error(`BASE_URL / API_URL 仅支持 http(s)：${url.href}`);
  }
  // 去掉查询串与末尾斜杠，调用方按 `${BASE}/path` 拼接
  return `${url.origin}${url.pathname.replace(/\/+$/, "")}`;
}

function chromeArgs(cdpPort) {
  return [
    "--disable-dev-shm-usage",
    "--force-color-profile=srgb",
    ...(process.env.IDCA_CHROME_NO_SANDBOX === "1" ? ["--no-sandbox"] : []),
    `--remote-debugging-port=${cdpPort}`,
  ];
}

// 响应体可能不是 JSON，逐层判空后给出可读告警，不再整体吞成空字符串。
async function pickReviewId({ api, email, password }) {
  if (process.env.REVIEW_ID) return process.env.REVIEW_ID;
  try {
    const login = await fetch(`${api}/api/v1/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    if (!login.ok) {
      console.warn(`登录接口返回 ${login.status}，无法自动选择审查记录`);
      return "";
    }
    const loginBody = await login.json().catch(() => null);
    const token = loginBody?.data?.access_token;
    if (!token) {
      console.warn("登录响应缺少 data.access_token，无法自动选择审查记录");
      return "";
    }
    const response = await fetch(`${api}/api/v1/reviews?limit=5`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!response.ok) {
      console.warn(`审查列表返回 ${response.status}，无法自动选择审查记录`);
      return "";
    }
    const listBody = await response.json().catch(() => null);
    const items = Array.isArray(listBody?.data?.items) ? listBody.data.items : [];
    if (items.length === 0) return "";
    return items.find((item) => item?.status === "completed")?.id || items[0]?.id || "";
  } catch (error) {
    console.warn(`自动选择审查记录失败：${error?.message || error}`);
    return "";
  }
}

// 用异步 execFile 而非 spawnSync：spawnSync 会阻塞事件循环，Puppeteer 的 CDP
// WebSocket 在扫描期间得不到服务（CR-20261228-002）。
async function runScan(target, cdpPort) {
  const args = [
    "--yes",
    "impeccable@4.12.1",
    "detect",
    "--cdp",
    String(cdpPort),
    "--target",
    target,
    "--json",
  ];
  const unsafe = args.find((arg) => !SAFE_CLI_ARG.test(arg));
  if (unsafe) {
    return {
      ok: false,
      status: null,
      findings: null,
      stderr: `扫描参数含 shell 元字符，已拒绝：${unsafe}`,
    };
  }

  let stdout = "";
  let stderr = "";
  let status = 0;
  const options = {
    encoding: "utf8",
    timeout: SCAN_TIMEOUT_MS,
    maxBuffer: MAX_OUTPUT_BYTES,
    windowsHide: true,
  };
  try {
    // POSIX 直接以 argv 调用，不经过 shell；Windows 的 npx.cmd 经 cmd.exe 转发（参数已白名单校验）。
    const result =
      process.platform === "win32"
        ? await execFileAsync(
            process.env.ComSpec || "cmd.exe",
            ["/d", "/s", "/c", `npx ${args.join(" ")}`],
            options,
          )
        : await execFileAsync("npx", args, options);
    stdout = result.stdout || "";
    stderr = result.stderr || "";
  } catch (error) {
    stdout = error?.stdout || "";
    stderr = error?.stderr || "";
    if (error?.killed) {
      return {
        ok: false,
        status: null,
        findings: null,
        stderr: `npx 执行超时（>${SCAN_TIMEOUT_MS}ms）`,
      };
    }
    if (typeof error?.code === "number") {
      status = error.code;
    } else {
      // 进程根本没起来（ENOENT / EACCES）：没有可用的退出码
      return {
        ok: false,
        status: null,
        findings: null,
        stderr: `无法执行 npx：${error?.code || error?.message || error}`,
      };
    }
  }

  let findings = null;
  try {
    findings = JSON.parse(stdout || "null");
  } catch {
    findings = null;
  }
  return {
    ok: status === 0,
    status,
    findings,
    stderr: stderr.trim().slice(-800),
  };
}

async function main() {
  const base = normalizeBase(process.env.BASE_URL, "http://127.0.0.1:3000");
  const api = normalizeBase(process.env.API_URL, "http://127.0.0.1:8000");
  const email = process.env.IDCA_EMAIL || "";
  const password = process.env.IDCA_PASSWORD || "";
  // Number("9222.5") 不是整数，会被下面的 Number.isInteger 拒绝；parseInt 则会静默截断
  const cdpPort = Number(process.env.CDP_PORT || "9222");

  if (!Number.isInteger(cdpPort) || cdpPort < 1 || cdpPort > 65535) {
    throw new Error(`CDP_PORT 必须是 1-65535 的整数，当前为 ${process.env.CDP_PORT}`);
  }
  const chromePath = CHROME_CANDIDATES.find((candidate) => existsSync(candidate));
  if (!chromePath) throw new Error("未找到 Chrome/Chromium，请设置 CHROME_PATH");
  if (!email || !password) throw new Error("缺少 IDCA_EMAIL / IDCA_PASSWORD，无法挂载登录态");

  const failures = [];
  const scans = [];

  const browser = await puppeteer.launch({
    executablePath: chromePath,
    headless: true,
    args: chromeArgs(cdpPort),
  });

  try {
    const [page] = await browser.pages();
    for (const extra of await browser.pages()) {
      if (extra !== page) await extra.close();
    }

    await page.setViewport(VIEWPORTS[0]);
    await page.goto(`${base}/login`, { waitUntil: "networkidle0" });
    await page.type("#email", email);
    await page.type("#password", password);
    await page.click("button[type=submit]");
    await page.waitForFunction(() => window.location.pathname === "/", { timeout: 20000 });
    await page.waitForSelector("table", { timeout: 20000 });

    const rawReviewId = await pickReviewId({ api, email, password });
    // 审查 ID 来自环境变量或 API，拼接进扫描目标前做白名单校验
    const reviewId = REVIEW_ID_PATTERN.test(rawReviewId) ? rawReviewId : "";
    if (rawReviewId && !reviewId) {
      console.warn(`审查 ID 含非法字符，已忽略：${rawReviewId}`);
    }
    // 导航路径与扫描目标同源同路径，避免两处填写漂移
    const targets = [{ name: "workbench", path: "/", selector: "table" }];
    if (reviewId) {
      targets.push({ name: "review", path: `/reviews/${reviewId}`, selector: "article" });
    } else {
      console.warn("没有可用审查记录，跳过审查详情扫描");
    }

    for (const viewport of VIEWPORTS) {
      await page.setViewport(viewport);
      for (const item of targets) {
        await page.goto(`${base}${item.path}`, { waitUntil: "networkidle0" });
        await page.waitForSelector(item.selector, { timeout: 20000 });
        await new Promise((resolve) => setTimeout(resolve, 300));

        const result = await runScan(`${base}${item.path}`, cdpPort);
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
    // 用 exitCode 而非 process.exit()，保证 stdout 管道在退出前写完
    process.exitCode = 1;
  }
}

main().catch((error) => {
  console.error(`登录态设计扫描失败：${error?.message || error}`);
  process.exitCode = 1;
});
