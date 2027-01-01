// 知识库本地优先工作区端到端验收（CR-20261222-400）
// 真实 API + 真实 Next.js 页面 + Headless Chrome；旧本地文件夹登记用 OPFS 目录句柄伪造（真实 IndexedDB 登记）。
// 覆盖：登录 → 默认总知识库 / 默认分知识库 → 新建分知识库 → 新建/保存笔记（Ctrl+S）→ 文件落在 account_dir →
//   frontmatter（tags / aliases / 额外属性）→ 双链 / 改名改写 → 搜索 → 本机摘录问答（local-extractive）→ 关系图谱 →
//   开启同步（云端副本出现）→ 编辑后云端更新 → 关闭同步（云端副本删除、本地仍在）→ Markdown 导入（文件 / 文件夹）→
//   旧本地文件夹一次性导入（OPFS 伪造旧登记 + 选择其他旧文件夹）→ 五档响应式 / 布局 → 控制台错误 → 清理测试数据。
//
// 运行：node apps/web/scripts/knowledge-hub-e2e.mjs（在仓库根或 apps/web 下均可）
// 环境变量：
//   IDCA_EMAIL / IDCA_PASSWORD（或自动读取仓库根 .env 的 bootstrap 账号）
//   IDCA_WEB_BASE（默认 http://127.0.0.1:3000）
//   IDCA_API_ORIGIN（默认 http://127.0.0.1:8000）
//   IDCA_API_UPSTREAM（可选：把页面发往 API_ORIGIN 的请求改发到另一端口，例如独立验证用 8001，不打断共享 8000）
//   CHROME_PATH（默认 C:/Program Files/Google/Chrome/Application/chrome.exe）、OUT_DIR、IDCA_E2E_SKIP_FS（=1 跳过服务端本机文件检查）
import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

import puppeteer from "puppeteer-core";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "../../..");
const nodeRequire = createRequire(import.meta.url);
const fsSync = nodeRequire("node:fs");
const ts = nodeRequire(path.join(REPO_ROOT, "apps", "web", "node_modules", "typescript"));

// 契约值统一从被测源码读取，避免 E2E 里再维护一份重复常量（审核 medium #22）
function loadKnowledgeContract() {
  const source = fsSync.readFileSync(
    path.join(REPO_ROOT, "apps", "web", "src", "lib", "knowledge.ts"),
    "utf8",
  );
  const output = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
      esModuleInterop: true,
      isolatedModules: true,
    },
    fileName: "knowledge.ts",
  });
  const module = { exports: {} };
  const evaluate = new Function("exports", "require", "module", output.outputText);
  evaluate(
    module.exports,
    () => {
      throw new Error("knowledge.ts 不应包含运行时 require");
    },
    module,
  );
  return module.exports;
}
const K = loadKnowledgeContract();
const CHROME =
  process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const BASE = process.env.IDCA_WEB_BASE || "http://127.0.0.1:3000";
const API_ORIGIN = process.env.IDCA_API_ORIGIN || "http://127.0.0.1:8000";
const API_UPSTREAM = process.env.IDCA_API_UPSTREAM || "";
const OUT = process.env.OUT_DIR || path.join(REPO_ROOT, "var/knowledge-hub-e2e");
const STAMP = Date.now().toString(36);
const WORKSPACE = "/api/v1/knowledge/workspace";

const BASE_NAME = `E2E 本地分库 ${STAMP}`;
const BASE_DESC = "E2E：本地优先分知识库";
const NOTE1 = "合规评估笔记";
const NOTE2 = "法规原文";
const NOTE2_NEW = "法规原文（新版）";
const NOTE2_FOLDER = "法规/新规";
const LEGACY_OLD_NAME = `E2E旧库-${STAMP}`;
const LEGACY_TARGET = `E2E 旧本地导入 ${STAMP}`;
const OPFS_VAULT = `idca-e2e-old-${STAMP}`;
const OPFS_PICK_VAULT = `idca-e2e-pick-${STAMP}`;
const OPFS_PICK_TARGET = `旧本地-${OPFS_PICK_VAULT}`;
const LEGACY_OLD_ID = `local:e2e-old-${STAMP}`;

const NOTE1_CONTENT = [
  "# 合规评估笔记",
  "",
  "## 评估要点",
  "",
  "个人信息保护影响评估应在处理敏感个人信息、自动化决策、委托处理、向他人提供、公开、跨境等场景开展。",
  "",
  "- [x] 识别处理目的",
  "- [ ] 记录评估过程",
  "",
  "| 场景 | 要求 |",
  "| --- | --- |",
  "| 敏感个人信息 | 事前评估 |",
  "| 跨境提供 | 安全评估或标准合同 |",
  "",
  "> 引用：[[法规原文]]",
  "",
  "关联：[[法规原文|法规]]",
  "",
  "章节：[[法规原文#第四十五条]]",
  "",
  "```text",
  "评估 -> 记录 -> 复核",
  "```",
  "",
].join("\n");

const NOTE2_CONTENT = [
  "# 法规原文",
  "",
  "## 第四十五条",
  "",
  "个人有权向个人信息处理者查阅、复制其个人信息。",
  "",
  "个人信息处理者应当遵循合法、正当、必要和诚信原则，不得通过误导、欺诈、胁迫等方式处理个人信息。",
  "",
  "关联：[[合规评估笔记]]",
  "",
].join("\n");

const NOTE1_AFTER_SYNC = [
  NOTE1_CONTENT.trimEnd(),
  "",
  "## 同步后追加",
  "",
  "同步新增内容：数据出境安全评估。",
  "",
].join("\n");

const results = [];
const errors = [];
const unauthorizedUrls = [];
const serverErrors = [];
const askUrls = [];
const createdBaseIds = [];
const createdBaseDirs = [];
// 本次 E2E 可能写入旧 IndexedDB 的登记 id（仅按精确 id 清理，避免误删同名/同前缀数据）
const createdIdbIds = new Set([LEGACY_OLD_ID]);
const e2eTrashDirs = [];
let stepNo = 0;
let browser = null;
let page = null;
let fsReadable = false;
let accountDir = "";
let defaultBaseName = "默认知识库";

function check(name, condition, detail = "") {
  results.push({ name, ok: Boolean(condition), detail });
  console.log(`${condition ? "PASS" : "FAIL"} ${name}${detail ? ` :: ${detail}` : ""}`);
  if (!condition) throw new Error(`断言失败：${name}${detail ? `（${detail}）` : ""}`);
}

function skip(name, detail = "") {
  results.push({ name, ok: true, skipped: true, detail });
  console.log(`SKIP ${name}${detail ? ` :: ${detail}` : ""}`);
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function normalizeText(value) {
  return (value || "").replace(/\s+/g, " ").trim();
}

async function loadDotEnv() {
  try {
    const raw = await fs.readFile(path.join(REPO_ROOT, ".env"), "utf8");
    const values = {};
    for (const line of raw.split(/\r?\n/)) {
      const match = /^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$/.exec(line);
      if (!match) continue;
      values[match[1]] = match[2].replace(/^['"]|['"]$/g, "");
    }
    return values;
  } catch {
    return {};
  }
}

const env = await loadDotEnv();
const EMAIL = process.env.IDCA_EMAIL || env.IDCA_BOOTSTRAP_EMAIL || "";
const PASSWORD = process.env.IDCA_PASSWORD || env.IDCA_BOOTSTRAP_PASSWORD || "";
if (!EMAIL || !PASSWORD) {
  console.error("缺少 IDCA_EMAIL / IDCA_PASSWORD（或 .env 的 bootstrap 账号）。");
  process.exit(2);
}

/* ------------------------------- 页面操作小工具 ------------------------------- */

async function fill(selector, value) {
  await page.waitForSelector(selector, { visible: true, timeout: 20000 });
  await page.$eval(
    selector,
    (element, nextValue) => {
      const proto =
        element instanceof HTMLTextAreaElement
          ? HTMLTextAreaElement.prototype
          : HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
      setter?.call(element, nextValue);
      element.dispatchEvent(new Event("input", { bubbles: true }));
      element.dispatchEvent(new Event("change", { bubbles: true }));
    },
    value,
  );
}

async function clickByText(text, options = {}) {
  const { selector = "button, a, [role='tab'], [role='button']", exact = true, within = "" } = options;
  const clicked = await page.evaluate(
    ({ text, selector, exact, within }) => {
      const root = within ? document.querySelector(within) : document;
      if (!root) return false;
      const candidates = Array.from(root.querySelectorAll(selector)).filter((element) => {
        const style = window.getComputedStyle(element);
        if (style.display === "none" || style.visibility === "hidden") return false;
        const rect = element.getBoundingClientRect();
        if (rect.width === 0 || rect.height === 0) return false;
        return true;
      });
      const normalized = (value) => (value || "").replace(/\s+/g, " ").trim();
      const target =
        candidates.find((element) => normalized(element.textContent) === normalized(text)) ||
        (!exact
          ? candidates.find((element) => normalized(element.textContent).includes(normalized(text)))
          : null);
      if (!target) return false;
      target.scrollIntoView({ block: "nearest" });
      target.click();
      return true;
    },
    { text, selector, exact, within },
  );
  if (!clicked) throw new Error(`未找到可点击元素：${text}${within ? `（在 ${within} 内）` : ""}`);
}

async function waitForText(text, timeout = 20000) {
  await page.waitForFunction(
    (needle) => (document.body.innerText || "").includes(needle),
    { timeout },
    text,
  );
}

async function textOf(selector) {
  return page.evaluate((sel) => {
    const element = document.querySelector(sel);
    return element ? (element.innerText || element.textContent || "").trim() : "";
  }, selector);
}

async function dialogText() {
  return page.evaluate(() => {
    const dialog = document.querySelector("[role=dialog]");
    return dialog ? dialog.innerText || "" : "";
  });
}

async function waitDialog() {
  await page.waitForSelector("[role=dialog]", { visible: true, timeout: 15000 });
}

async function waitDialogGone() {
  await page.waitForFunction(() => !document.querySelector("[role=dialog]"), { timeout: 20000 });
}

async function screenshot(name, fullPage = false) {
  stepNo += 1;
  const filename = `${String(stepNo).padStart(2, "0")}-${name}.png`;
  await page.screenshot({ path: path.join(OUT, filename), fullPage });
  return filename;
}

async function api(apiPath, options = {}) {
  const { method = "GET", body } = options;
  return page.evaluate(
    async ({ apiOrigin, apiPath, method, body }) => {
      const response = await fetch(`${apiOrigin}${apiPath}`, {
        method,
        credentials: "include",
        headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
        body: body !== undefined ? JSON.stringify(body) : undefined,
      });
      let payload = null;
      try {
        payload = await response.json();
      } catch {
        payload = null;
      }
      return { status: response.status, payload };
    },
    { apiOrigin: API_ORIGIN, apiPath, method, body },
  );
}

async function apiData(apiPath, options = {}) {
  const result = await api(apiPath, options);
  if (result.status !== 200 || !result.payload || result.payload.code !== 0) {
    throw new Error(
      `API ${options.method || "GET"} ${apiPath} 失败：status=${result.status} body=${JSON.stringify(result.payload)?.slice(0, 300)}`,
    );
  }
  return result.payload.data;
}

// 只转发目标主机可见的 Cookie：page.cookies() 会返回当前浏览器里所有站点的 Cookie，
// 全量转发给 API 主机等于把无关站点的凭据一起发出去（CR-20261228-001）。
function cookieHeaderForUrl(cookies, targetUrl) {
  const hostname = new URL(targetUrl).hostname.toLowerCase();
  return cookies
    .filter((cookie) => {
      const domain = String(cookie.domain || "").replace(/^\./, "").toLowerCase();
      return domain && (hostname === domain || hostname.endsWith(`.${domain}`));
    })
    .map((cookie) => `${cookie.name}=${cookie.value}`)
    .join("; ");
}

// 用 Node 直接请求 API（带浏览器 Cookie），用于验证「旧 id 已 404」等预期失败响应，避免在浏览器控制台留下 404 资源错误。
async function nodeApi(apiPath, options = {}) {
  const base = API_UPSTREAM || API_ORIGIN;
  const cookies = await page.cookies();
  const cookie = cookieHeaderForUrl(cookies, base);
  const response = await fetch(`${base}${apiPath}`, {
    method: options.method || "GET",
    headers: {
      Cookie: cookie,
      ...(options.body !== undefined ? { "Content-Type": "application/json" } : {}),
    },
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  return { status: response.status, payload };
}

async function poll(fn, predicate, { timeout = 20000, interval = 400, label = "条件" } = {}) {
  const deadline = Date.now() + timeout;
  let last;
  while (Date.now() < deadline) {
    try {
      last = await fn();
      if (predicate(last)) return last;
    } catch (error) {
      last = { error: String(error) };
    }
    await sleep(interval);
  }
  throw new Error(`等待超时：${label}；最后结果：${JSON.stringify(last)?.slice(0, 600)}`);
}

async function resetScroll() {
  await page.evaluate(() => {
    const main = document.querySelector("main");
    if (main) main.scrollTop = 0;
    window.scrollTo(0, 0);
  });
  await sleep(180);
}

/* ------------------------------- 业务操作小工具 ------------------------------- */

async function openKnowledge() {
  await page.goto(`${BASE}/knowledge`, { waitUntil: "networkidle2", timeout: 45000 });
  await page.waitForSelector("#knowledge-account-dir", { visible: true, timeout: 30000 });
  await page.waitForFunction(
    () => document.querySelectorAll('[data-testid="base-item"]').length > 0,
    { timeout: 30000 },
  );
  // 程序级开屏（AppSplash，首次加载约 5s）结束后再截图 / 操作，保证初始截图不是开屏遮罩。
  await page
    .waitForFunction(() => !document.querySelector(".app-boot-splash"), { timeout: 15000 })
    .catch(() => undefined);
  await sleep(500);
}

async function baseNames() {
  return page.evaluate(() =>
    Array.from(document.querySelectorAll('[data-testid="base-item"]')).map((el) => ({
      id: el.getAttribute("data-base-id") || "",
      name: el.getAttribute("data-base-name") || "",
    })),
  );
}

async function selectBase(name) {
  await page.waitForFunction(
    (wanted) =>
      Array.from(document.querySelectorAll('[data-testid="base-item"]')).some(
        (el) => el.getAttribute("data-base-name") === wanted,
      ),
    { timeout: 20000 },
    name,
  );
  await page.evaluate((wanted) => {
    const target = Array.from(document.querySelectorAll('[data-testid="base-item"]')).find(
      (el) => el.getAttribute("data-base-name") === wanted,
    );
    if (target) {
      target.scrollIntoView({ block: "nearest" });
      target.click();
    }
  }, name);
  await page.waitForFunction(
    (wanted) =>
      (document.querySelector('[data-testid="selected-base-name"]')?.textContent || "").trim() === wanted,
    { timeout: 20000 },
    name,
  );
  await sleep(500);
}

async function currentBaseName() {
  return textOf('[data-testid="selected-base-name"]');
}

async function noteRowIds() {
  return page.evaluate(() => {
    const map = {};
    for (const element of document.querySelectorAll('[data-testid="note-row"]')) {
      map[element.getAttribute("data-note-title") || ""] = element.getAttribute("data-note-id") || "";
    }
    return map;
  });
}

async function waitNoteRow(title) {
  await page.waitForFunction(
    (wanted) =>
      Array.from(document.querySelectorAll('[data-testid="note-row"]')).some(
        (el) => el.getAttribute("data-note-title") === wanted,
      ),
    { timeout: 20000 },
    title,
  );
}

async function openNoteByTitle(title) {
  await waitNoteRow(title);
  await page.evaluate((wanted) => {
    const target = Array.from(document.querySelectorAll('[data-testid="note-row"]')).find(
      (el) => el.getAttribute("data-note-title") === wanted,
    );
    if (target) {
      target.scrollIntoView({ block: "nearest" });
      target.click();
    }
  }, title);
  await page.waitForFunction(
    (wanted) => (document.querySelector('[data-testid="note-title"]')?.textContent || "").trim() === wanted,
    { timeout: 20000 },
    title,
  );
  await sleep(450);
}

async function waitEditorClosed() {
  await page.waitForFunction(
    () =>
      !document.querySelector('[data-testid="note-editor"]') ||
      Boolean(document.querySelector('[data-testid="editor-error"]')),
    { timeout: 20000 },
  );
  const error = await page.evaluate(
    () => document.querySelector('[data-testid="editor-error"]')?.textContent || "",
  );
  if (error) throw new Error(`笔记保存失败：${error.trim()}`);
  await sleep(450);
}

async function openEditorForCurrentNote() {
  await clickByText("编辑", { selector: "article button, [data-testid='note-reader'] button" });
  await page.waitForSelector("#knowledge-note-title", { visible: true, timeout: 15000 });
  await sleep(250);
}

async function fillEditor({ title, folder, tags, aliases, extra, content }) {
  if (title !== undefined) await fill("#knowledge-note-title", title);
  if (folder !== undefined) await fill("#knowledge-note-folder", folder);
  if (tags !== undefined) await fill("#knowledge-note-tags", tags);
  if (aliases !== undefined) await fill("#knowledge-note-aliases", aliases);
  if (extra !== undefined) {
    await page.evaluate(() => {
      const details = document.querySelector('[data-testid="note-editor"] details');
      if (details && !details.open) details.querySelector("summary")?.click();
    });
    await sleep(150);
    await fill("#knowledge-note-extra", extra);
  }
  if (content !== undefined) await fill("#knowledge-note-content", content);
}

async function waitNoteDetailInDom(text, timeout = 20000) {
  await page.waitForFunction(
    (needle) => (document.querySelector('[data-testid="note-reader"]')?.innerText || "").includes(needle),
    { timeout },
    text,
  );
}

/* --------------------------------- 本机文件小工具 -------------------------------- */

async function readDisk(relativeParts) {
  if (!fsReadable || !accountDir) return null;
  try {
    return await fs.readFile(path.join(accountDir, ...relativeParts), "utf8");
  } catch {
    return null;
  }
}

async function existsOnDisk(relativeParts) {
  if (!fsReadable || !accountDir) return null;
  try {
    await fs.access(path.join(accountDir, ...relativeParts));
    return true;
  } catch {
    return false;
  }
}

async function listTrashEntries(dirName) {
  if (!fsReadable || !accountDir) return [];
  try {
    const entries = await fs.readdir(path.join(accountDir, ".trash"), { withFileTypes: true });
    return entries
      .filter((entry) => entry.isDirectory() && entry.name.startsWith(`${dirName}-`))
      .map((entry) => path.join(accountDir, ".trash", entry.name));
  } catch {
    return [];
  }
}

async function readOpfsFile(vaultName, relativePath) {
  return page.evaluate(
    async ({ vaultName, relativePath }) => {
      const root = await navigator.storage.getDirectory();
      let handle = await root.getDirectoryHandle(vaultName, { create: false });
      const parts = relativePath.split("/").filter(Boolean);
      for (let index = 0; index < parts.length - 1; index += 1) {
        handle = await handle.getDirectoryHandle(parts[index], { create: false });
      }
      const file = await handle.getFileHandle(parts[parts.length - 1], { create: false });
      return await (await file.getFile()).text();
    },
    { vaultName, relativePath },
  );
}

async function legacyIndexedDbIds() {
  return page.evaluate(async () => {
    const db = await new Promise((resolve, reject) => {
      const request = indexedDB.open("idca-knowledge-local", 1);
      request.onupgradeneeded = () => {
        const database = request.result;
        if (!database.objectStoreNames.contains("vaults")) {
          database.createObjectStore("vaults", { keyPath: "id" });
        }
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    if (!db.objectStoreNames.contains("vaults")) {
      db.close();
      return [];
    }
    const records = await new Promise((resolve, reject) => {
      const tx = db.transaction("vaults", "readonly");
      const request = tx.objectStore("vaults").getAll();
      request.onsuccess = () => resolve(request.result || []);
      request.onerror = () => reject(request.error);
    });
    db.close();
    return records.map((record) => record.id);
  });
}

/* ========================================================================== */
/*                                 开始执行                                    */
/* ========================================================================== */

try {
await fs.mkdir(OUT, { recursive: true });
await fs.rm(path.join(OUT, "import-src"), { recursive: true, force: true });
await fs.rm(path.join(OUT, "import-folder"), { recursive: true, force: true });
await fs.mkdir(path.join(OUT, "import-src"), { recursive: true });
await fs.mkdir(path.join(OUT, "import-folder", "法规汇编", "子目录"), { recursive: true });

const IMPORT_FILE_A = path.join(OUT, "import-src", "政策观察.md");
const IMPORT_FILE_B = path.join(OUT, "import-src", "外部笔记.md");
await fs.writeFile(
  IMPORT_FILE_A,
  [
    "---",
    "tags:",
    "  - 政策",
    "  - 观察",
    "aliases:",
    "  - 政策观察笔记",
    "source: E2E文件导入",
    "---",
    "# 政策观察",
    "",
    "## 监管动态",
    "",
    "数据出境安全评估办法要求处理者申报安全评估，并保存评估记录至少三年。",
    "",
    "关联：[[合规评估笔记]]",
    "",
  ].join("\n"),
  "utf8",
);
await fs.writeFile(
  IMPORT_FILE_B,
  [
    "# 外部笔记",
    "",
    "这是一篇从外部 Markdown 文件导入的笔记，用于验证文件导入、frontmatter 与搜索。",
    "",
  ].join("\n"),
  "utf8",
);
await fs.writeFile(
  path.join(OUT, "import-folder", "法规汇编", "办法解读.md"),
  [
    "---",
    "tags:",
    "  - 法规汇编",
    "aliases:",
    "  - 办法解读",
    "---",
    "# 办法解读",
    "",
    "《数据出境安全评估办法》解读：申报条件、材料清单与评估流程。",
    "",
  ].join("\n"),
  "utf8",
);
await fs.writeFile(
  path.join(OUT, "import-folder", "法规汇编", "子目录", "跨境规则.md"),
  [
    "---",
    "tags:",
    "  - 跨境",
    "---",
    "# 跨境规则",
    "",
    "跨境提供个人信息需满足安全评估、标准合同或认证等条件。",
    "",
  ].join("\n"),
  "utf8",
);
await fs.writeFile(
  path.join(OUT, "import-folder", "政策观察.md"),
  ["# 政策观察", "", "重名文件不应覆盖已有笔记。", ""].join("\n"),
  "utf8",
);

browser = await puppeteer.launch({
  executablePath: CHROME,
  headless: true,
  args: ["--no-sandbox", "--disable-dev-shm-usage", "--force-color-profile=srgb"],
});
page = await browser.newPage();
await page.setViewport({ width: 1440, height: 960 });
if (API_UPSTREAM) {
  await page.setRequestInterception(true);
  page.on("request", (request) => {
    const url = request.url();
    if (url.startsWith(`${API_ORIGIN}/`)) {
      void request
        .continue({ url: `${API_UPSTREAM}${url.slice(API_ORIGIN.length)}` })
        .catch(() => undefined);
    } else {
      void request.continue().catch(() => undefined);
    }
  });
}

page.on("request", (request) => {
  if (request.method() === "POST" && /\/ask(?:\?|$)/.test(request.url())) askUrls.push(request.url());
});
page.on("console", (message) => {
  if (message.type() === "error") {
    const text = message.text();
    // 登录页 / 会话探测的 401 为既有设计（未登录时 /auth/me 返回 401），其它控制台错误一律记录。
    if (/Failed to load resource: the server responded with a status of 401/.test(text)) return;
    if (/favicon|Download the React DevTools/i.test(text)) return;
    errors.push(`console: ${text}`);
  }
});
page.on("pageerror", (error) => errors.push(`pageerror: ${String(error)}`));
page.on("response", (response) => {
  const status = response.status();
  if (status === 401) unauthorizedUrls.push(response.url());
  if (status >= 500 && response.url().includes("/api/v1/knowledge")) {
    serverErrors.push(`${status} ${response.request().method()} ${response.url()}`);
  }
});

// 用 OPFS 目录句柄替换系统文件夹选择器（真实句柄可结构化克隆存入 IndexedDB）。
await page.evaluateOnNewDocument((vaultName) => {
  Object.defineProperty(window, "showDirectoryPicker", {
    configurable: true,
    writable: true,
    value: async () => {
      const root = await navigator.storage.getDirectory();
      return root.getDirectoryHandle(vaultName, { create: true });
    },
  });
}, OPFS_PICK_VAULT);

/* ------------------------------- 1. 登录与默认总知识库 ------------------------------- */

await page.goto(`${BASE}/login`, { waitUntil: "networkidle2", timeout: 45000 });
// 等登录表单完成水合（Next dev 首次编译可能较慢），再填充并点击提交；避免原生表单提交抢在 React 之前。
await page.waitForFunction(
  () => {
    const form = document.querySelector("form");
    return Boolean(form && Object.keys(form).some((key) => key.startsWith("__reactProps")));
  },
  { timeout: 45000 },
);
await sleep(1500);
await fill("#email", EMAIL);
await fill("#password", PASSWORD);
await sleep(250);
await page.evaluate(() => {
  const button = Array.from(document.querySelectorAll("button[type=submit]")).find((el) =>
    (el.textContent || "").includes("进入工作台"),
  );
  button?.click();
});
await page.waitForFunction(() => window.location.pathname !== "/login", { timeout: 30000 });
await sleep(900);

await openKnowledge();
await screenshot("hub-initial-1440");

check(
  "侧栏出现「知识库」入口",
  await page.evaluate(() =>
    Array.from(document.querySelectorAll("aside a")).some((a) => (a.textContent || "").trim() === "知识库"),
  ),
);
check("页面头部标题为 知识库 且说明本地优先", (await textOf("h1")) === "知识库" && (await textOf("main")).includes("默认保存在本机安装目录；可按分知识库同步到云端"));

const meta = await apiData(`${WORKSPACE}/meta`);
check(
  "GET workspace/meta 契约：local-first / account_dir / limits",
  meta.storage_mode === "local-first" &&
    typeof meta.root === "string" &&
    meta.root.length > 0 &&
    typeof meta.account_dir === "string" &&
    meta.account_dir.length > 0 &&
    meta.limits &&
    meta.limits.max_import_notes === K.MAX_IMPORT_NOTES,
  JSON.stringify({
    root: meta.root,
    account_dir: meta.account_dir,
    storage_mode: meta.storage_mode,
    max_import_notes: meta.limits?.max_import_notes,
  }),
);
accountDir = meta.account_dir;
defaultBaseName = meta.default_base_name || "默认知识库";
fsReadable =
  process.env.IDCA_E2E_SKIP_FS !== "1" &&
  (await fs
    .stat(accountDir)
    .then((stat) => stat.isDirectory())
    .catch(() => false));

const wsInitial = await apiData(`${WORKSPACE}/bases`);
check(
  "GET workspace/bases 返回总知识库统计与默认分知识库",
  wsInitial.storage_mode === "local-first" &&
    wsInitial.account_dir === accountDir &&
    wsInitial.items.some((item) => item.name === defaultBaseName) &&
    wsInitial.default_base_name === defaultBaseName,
  JSON.stringify({ items: wsInitial.items.map((item) => item.name), synced_count: wsInitial.synced_count }),
);
check(
  "页面头部显示「本机目录：<account_dir>」",
  (await textOf("#knowledge-account-dir")) === accountDir &&
    (await page.$eval("#knowledge-account-dir", (el) => el.getAttribute("title"))) === accountDir &&
    (await textOf("main")).includes("本机目录："),
  accountDir,
);
const initialUiBases = await baseNames();
check(
  "左栏列出分知识库且含默认分知识库",
  initialUiBases.some((item) => item.name === defaultBaseName),
  initialUiBases.map((item) => item.name).join(", "),
);
check(
  "总知识库统计（分知识库数 / 笔记数 / 已同步数）与 API 一致",
  Number(await textOf('[data-testid="stat-bases"]')) === wsInitial.items.length &&
    Number(await textOf('[data-testid="stat-notes"]')) ===
      wsInitial.items.reduce((sum, item) => sum + item.note_count, 0) &&
    Number(await textOf('[data-testid="stat-synced"]')) ===
      wsInitial.items.filter((item) => item.sync_enabled).length,
  `${await textOf('[data-testid="stat-bases"]')} / ${await textOf('[data-testid="stat-notes"]')} / ${await textOf('[data-testid="stat-synced"]')}`,
);
await selectBase(defaultBaseName);
check("可选中默认分知识库并显示其标题", (await currentBaseName()) === defaultBaseName);
check(
  "默认分知识库带有本地徽标",
  await page.evaluate((wanted) => {
    const item = Array.from(document.querySelectorAll('[data-testid="base-item"]')).find(
      (el) => el.getAttribute("data-base-name") === wanted,
    );
    return Boolean(item && (item.querySelector('[data-testid="base-badge"]')?.textContent || "").includes("本地"));
  }, defaultBaseName),
);

/* ------------------------------- 2. 新建分知识库 ------------------------------- */

await clickByText("新建分知识库", { selector: "button", exact: true });
await waitDialog();
await page.waitForSelector("#knowledge-kb-name", { visible: true });
const createDialogText = await dialogText();
check(
  "新建分知识库弹窗不显示存储模式选择",
  !createDialogText.includes("存储方式") &&
    !createDialogText.includes("随账号转移") &&
    (await page.$$('input[name="knowledge-storage"]')).length === 0,
);
await fill("#knowledge-kb-name", BASE_NAME);
await fill("#knowledge-kb-description", BASE_DESC);
await screenshot("create-base-modal");
await clickByText("创建分知识库", { selector: "[role=dialog] button", exact: true });
await waitDialogGone();
await waitForText(BASE_NAME);
await sleep(800);
check("新建分知识库出现在左栏并被选中", (await currentBaseName()) === BASE_NAME);

const wsAfterCreate = await apiData(`${WORKSPACE}/bases`);
const createdBase = wsAfterCreate.items.find((item) => item.name === BASE_NAME);
check(
  "API 返回新分知识库（默认本地、不同步、空库）",
  Boolean(createdBase) &&
    createdBase.sync_enabled === false &&
    createdBase.last_synced_at === null &&
    createdBase.sync_error === "" &&
    createdBase.note_count === 0,
  JSON.stringify(createdBase),
);
createdBaseIds.push(createdBase.id);
createdBaseDirs.push(createdBase.dir_name);
if (fsReadable) {
  check("新分知识库目录已创建在 account_dir 下", (await existsOnDisk([createdBase.dir_name])) === true, createdBase.dir_name);
} else {
  skip("新分知识库目录已创建在 account_dir 下", "account_dir 在本机不可读（IDCA_E2E_SKIP_FS=1 或后端不在本机）");
}
check(
  "新分知识库显示「本地」徽标且「同步云端」开关默认关闭",
  (await textOf('[data-testid="base-badge"]')) === "本地" &&
    (await page.$eval("#knowledge-sync-toggle", (el) => el.getAttribute("aria-checked"))) === "false" &&
    (await textOf("main")).includes("默认关闭：仅保存在本机，不上传云端"),
);
check(
  "未开启同步时不显示「立即同步」「从云端恢复」",
  await page.evaluate(
    () =>
      !Array.from(document.querySelectorAll("button")).some((button) =>
        ["立即同步", "从云端恢复"].includes((button.textContent || "").trim()),
      ),
  ),
);
await screenshot("new-base-selected");

/* --------------------------- 3. 新建笔记（Ctrl+S 保存） --------------------------- */

await clickByText("新建笔记", { selector: "button", exact: true });
await page.waitForSelector("#knowledge-note-title", { visible: true, timeout: 15000 });
check(
  "新建笔记编辑器具备实时预览与 Markdown 工具栏",
  Boolean(await page.$('[data-testid="editor-preview"]')) &&
    Boolean(await page.$('[aria-label="Markdown 编辑工具栏"]')),
);
await fillEditor({
  title: NOTE1,
  folder: "工作",
  tags: "个保法, 内训",
  aliases: "PIA要点",
  extra: "source: e2e\npriority: high",
  content: NOTE1_CONTENT,
});
await page.waitForFunction(
  () => {
    const preview = document.querySelector('[data-testid="editor-preview"]');
    return Boolean(preview && preview.innerText.includes("评估要点") && preview.innerText.includes("敏感个人信息"));
  },
  { timeout: 10000 },
);
check("编辑器实时预览出现标题、正文与表格", await page.evaluate(() => Boolean(document.querySelector('[data-testid="editor-preview"] table'))));
check("编辑后出现未保存提示", await page.evaluate(() => Boolean(document.querySelector('[data-testid="editor-dirty"]'))));
await screenshot("note-editor");

// Ctrl+S 保存（window keydown 监听，编辑区任意输入框聚焦均生效）
await page.focus("#knowledge-note-content");
await page.keyboard.down("Control");
await page.keyboard.press("s");
await page.keyboard.up("Control");
await waitEditorClosed();
await waitNoteDetailInDom("评估要点");
await sleep(600);
check("Ctrl+S 保存后进入阅读视图并选中笔记", (await textOf('[data-testid="note-title"]')) === NOTE1);
const reader1 = await textOf('[data-testid="note-reader"]');
check(
  "阅读视图渲染 Markdown、标签与别名",
  reader1.includes("评估要点") &&
    reader1.includes("敏感个人信息") &&
    reader1.includes("#个保法") &&
    reader1.includes("#内训") &&
    reader1.includes("别名：PIA要点"),
);
const outline1 = await textOf('[data-testid="outline-card"]');
check("阅读视图大纲包含标题与二级标题", outline1.includes("合规评估笔记") && outline1.includes("评估要点"));
const path1 = await textOf('[data-testid="note-local-path"]');
check(
  "阅读视图显示本地文件路径提示",
  path1.includes("本地文件：") && path1.includes(`${createdBase.dir_name}/工作/${NOTE1}.md`) && path1.includes("未同步云端"),
  path1,
);
await screenshot("note-reader-local");

const notesAfter1 = await apiData(`${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes`);
const summary1 = notesAfter1.items.find((item) => item.title === NOTE1);
check(
  "API 笔记列表含新笔记，id 形如 local:<base_id>:<b64url>",
  Boolean(summary1) && summary1.id.startsWith(`local:${createdBase.id}:`),
  summary1?.id,
);
check(
  "笔记 folder / tags / aliases 往返正确",
  summary1.folder === "工作" &&
    summary1.tags.includes("个保法") &&
    summary1.tags.includes("内训") &&
    summary1.aliases.includes("PIA要点") &&
    summary1.kb_id === createdBase.id,
);
const detail1 = await apiData(
  `${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes/${encodeURIComponent(summary1.id)}`,
);
check(
  "笔记详情保留额外 frontmatter（extra_frontmatter）",
  detail1.extra_frontmatter.includes("source") &&
    detail1.extra_frontmatter.includes("e2e") &&
    detail1.extra_frontmatter.includes("priority") &&
    detail1.content.includes("[[法规原文]]"),
  detail1.extra_frontmatter.replace(/\s+/g, " ").slice(0, 100),
);
if (fsReadable) {
  const disk1 = await readDisk([createdBase.dir_name, "工作", `${NOTE1}.md`]);
  check(
    "笔记文件真实落在 account_dir/<dir>/工作/合规评估笔记.md 且含 YAML frontmatter",
    Boolean(disk1) &&
      disk1.startsWith("---\n") &&
      disk1.includes("tags:") &&
      disk1.includes("个保法") &&
      disk1.includes("aliases:") &&
      disk1.includes("PIA要点") &&
      disk1.includes("source: e2e") &&
      disk1.includes("priority: high") &&
      disk1.includes("评估要点") &&
      disk1.includes("[[法规原文]]"),
    disk1 ? disk1.slice(0, 180).replace(/\n/g, "\\n") : "文件不存在",
  );
} else {
  skip("笔记文件真实落在 account_dir 下且含 YAML frontmatter", "account_dir 在本机不可读");
}
const idsAfter1 = await noteRowIds();
check("左侧笔记列表刷新并包含新笔记（选中项 id 一致）", idsAfter1[NOTE1] === summary1.id);

/* ------------------------------- 4. 第二篇笔记与双链 ------------------------------- */

await clickByText("新建笔记", { selector: "button", exact: true });
await page.waitForSelector("#knowledge-note-title", { visible: true, timeout: 15000 });
await fillEditor({
  title: NOTE2,
  folder: "法规",
  tags: "个保法",
  aliases: "PIPL",
  content: NOTE2_CONTENT,
});
await clickByText("保存笔记", { selector: "button", exact: true });
await waitEditorClosed();
await waitNoteDetailInDom("第四十五条");
await sleep(500);
check("第二篇笔记保存成功并选中", (await textOf('[data-testid="note-title"]')) === NOTE2);
await waitNoteRow(NOTE1);
await waitNoteRow(NOTE2);
const notesAfter2 = await apiData(`${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes`);
const summary2 = notesAfter2.items.find((item) => item.title === NOTE2);
check("分知识库当前共 2 篇笔记", notesAfter2.items.length === 2 && Boolean(summary2), `total=${notesAfter2.items.length}`);
if (fsReadable) {
  check(
    "第二篇笔记落在 法规/ 子目录",
    (await existsOnDisk([createdBase.dir_name, "法规", `${NOTE2}.md`])) === true,
  );
} else {
  skip("第二篇笔记落在 法规/ 子目录", "account_dir 在本机不可读");
}

// 回到第一篇：反链 + [[双链]] 点击跳转
await openNoteByTitle(NOTE1);
await waitForText("反向链接");
const backlinks1 = await textOf('[data-testid="backlinks-card"]');
check("第二篇笔记的反向链接出现在第一篇（[[合规评估笔记]]）", backlinks1.includes(NOTE2), backlinks1.slice(0, 120));
const clickedWiki = await page.evaluate(() => {
  const button = Array.from(document.querySelectorAll('[data-testid="note-reader"] button')).find(
    (el) => el.getAttribute("title") === "[[法规原文]]",
  );
  if (!button) return false;
  button.click();
  return true;
});
check("阅读视图中 [[法规原文]] 渲染为可点击双链", clickedWiki);
await page.waitForFunction(
  (wanted) => (document.querySelector('[data-testid="note-title"]')?.textContent || "").trim() === wanted,
  { timeout: 20000 },
  NOTE2,
);
await sleep(500);
const backlinks2 = await textOf('[data-testid="backlinks-card"]');
check("跳转到目标笔记后显示来自第一篇的反向链接", backlinks2.includes(NOTE1), backlinks2.slice(0, 120));

/* --------------------------- 5. 改名 / 移动与双链改写 --------------------------- */

const idsBeforeRename = await noteRowIds();
const oldNote2Id = idsBeforeRename[NOTE2];
await openEditorForCurrentNote();
await fillEditor({ title: NOTE2_NEW, folder: NOTE2_FOLDER });
await clickByText("保存笔记", { selector: "button", exact: true });
await waitEditorClosed();
await page.waitForFunction(
  (wanted) => (document.querySelector('[data-testid="note-title"]')?.textContent || "").trim() === wanted,
  { timeout: 20000 },
  NOTE2_NEW,
);
await sleep(800);
const idsAfterRename = await noteRowIds();
const newNote2Id = idsAfterRename[NOTE2_NEW];
check(
  "重命名 / 移动后笔记 id 变化（旧 id 消失、新标题出现）",
  Boolean(newNote2Id) &&
    newNote2Id !== oldNote2Id &&
    !idsAfterRename[NOTE2] &&
    newNote2Id.startsWith(`local:${createdBase.id}:`),
  `${oldNote2Id} -> ${newNote2Id}`,
);
check(
  "保存后自动选中返回的新 id",
  await page.evaluate(
    (wanted) =>
      document.querySelector('[data-testid="note-row"][aria-current="true"]')?.getAttribute("data-note-id") ===
      wanted,
    newNote2Id,
  ),
);
const path2 = await textOf('[data-testid="note-local-path"]');
check(
  "移动后本地路径提示更新为新目录与新标题",
  path2.includes(`${createdBase.dir_name}/法规/新规/${NOTE2_NEW}.md`),
  path2,
);
const oldIdResponse = await nodeApi(
  `${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes/${encodeURIComponent(oldNote2Id)}`,
);
check("旧笔记 id 已失效（404）", oldIdResponse.status === 404, `status=${oldIdResponse.status}`);
const detail2New = await apiData(
  `${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes/${encodeURIComponent(newNote2Id)}`,
);
check(
  "新 id 详情：标题 / 目录 / 正文已更新",
  detail2New.title === NOTE2_NEW &&
    detail2New.folder === NOTE2_FOLDER &&
    detail2New.content.includes("第四十五条") &&
    detail2New.id === newNote2Id,
);
const linksNew = detail2New.links || [];
check(
  "新笔记 links 指向改名后的目标（本地 ID 解析）",
  linksNew.some((link) => link.title === NOTE1),
  JSON.stringify(linksNew),
);
const notesAfterRename = await apiData(`${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes`);
const summary1After = notesAfterRename.items.find((item) => item.title === NOTE1);
const detail1After = await apiData(
  `${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes/${encodeURIComponent(summary1After.id)}`,
);
check(
  "改名自动改写其他笔记中的 [[旧标题]]，保留 |别名 与 #标题",
  detail1After.content.includes("[[法规原文（新版）]]") &&
    detail1After.content.includes("[[法规原文（新版）|法规]]") &&
    detail1After.content.includes("[[法规原文（新版）#第四十五条]]") &&
    !detail1After.content.includes("[[法规原文]]") &&
    !detail1After.content.includes("[[法规原文|") &&
    detail1After.content.includes("[[法规原文（新版）#第四十五条]]"),
  detail1After.content.split("\n").filter((line) => line.includes("[[")).join(" | "),
);
check(
  "新笔记的反向链接包含第一篇（本地 ID）",
  detail2New.backlinks.some((item) => item.note_id === summary1After.id && item.title === NOTE1),
  JSON.stringify(detail2New.backlinks),
);
if (fsReadable) {
  const oldDiskGone = await existsOnDisk([createdBase.dir_name, "法规", `${NOTE2}.md`]);
  const newDisk = await readDisk([createdBase.dir_name, "法规", "新规", `${NOTE2_NEW}.md`]);
  const note1Disk = await readDisk([createdBase.dir_name, "工作", `${NOTE1}.md`]);
  check(
    "本机文件随改名 / 移动重命名，其他笔记文件中的双链已改写",
    oldDiskGone === false &&
      Boolean(newDisk) &&
      newDisk.includes("第四十五条") &&
      Boolean(note1Disk) &&
      note1Disk.includes("[[法规原文（新版）|法规]]") &&
      note1Disk.includes("[[法规原文（新版）#第四十五条]]"),
  );
} else {
  skip("本机文件随改名 / 移动重命名，其他笔记文件中的双链已改写", "account_dir 在本机不可读");
}

await openNoteByTitle(NOTE1);
const wikiButtonNew = await page.evaluate(() =>
  Array.from(document.querySelectorAll('[data-testid="note-reader"] button'))
    .map((el) => el.getAttribute("title") || "")
    .filter((title) => title.startsWith("[[法规原文（新版）")),
);
check(
  "第一篇阅读视图中被改写的双链解析为新标题",
  wikiButtonNew.includes("[[法规原文（新版）]]") && wikiButtonNew.includes("[[法规原文（新版）|法规]]"),
  wikiButtonNew.join(" | "),
);
await screenshot("note-reader-backlinks");

/* --------------------------------- 6. 搜索 / 标签 / 文件夹 -------------------------------- */

await fill("#knowledge-search", "查阅、复制");
await page.waitForFunction(
  () => document.querySelectorAll('[data-testid="search-result-row"]').length > 0,
  { timeout: 20000 },
);
const searchRows1 = await page.evaluate(() =>
  Array.from(document.querySelectorAll('[data-testid="search-result-row"]')).map((el) => ({
    title: el.getAttribute("data-note-title") || "",
    id: el.getAttribute("data-note-id") || "",
    text: (el.innerText || "").replace(/\s+/g, " "),
  })),
);
check(
  "正文搜索命中《法规原文（新版）》并展示摘要",
  searchRows1.some((row) => row.title === NOTE2_NEW && row.id === newNote2Id && row.text.includes("查阅、复制")),
  JSON.stringify(searchRows1).slice(0, 220),
);
await screenshot("search-results");
await fill("#knowledge-search", "PIA要点");
await page.waitForFunction(
  (wanted) => {
    const rows = Array.from(document.querySelectorAll('[data-testid="search-result-row"]'));
    return rows.length > 0 && rows.every((el) => el.getAttribute("data-note-title") === wanted);
  },
  { timeout: 20000 },
  NOTE1,
);
const aliasRows = await page.evaluate(() =>
  Array.from(document.querySelectorAll('[data-testid="search-result-row"]')).map((el) => ({
    title: el.getAttribute("data-note-title") || "",
    text: (el.innerText || "").replace(/\s+/g, " "),
  })),
);
check(
  "别名搜索命中《合规评估笔记》",
  aliasRows.length > 0 && aliasRows.every((row) => row.title === NOTE1),
  JSON.stringify(aliasRows).slice(0, 220),
);
await page.evaluate(() => document.querySelector('[data-testid="search-result-row"]')?.click());
await page.waitForFunction(
  (wanted) => (document.querySelector('[data-testid="note-title"]')?.textContent || "").trim() === wanted,
  { timeout: 20000 },
  NOTE1,
);
await sleep(400);
check(
  "点击搜索结果打开对应笔记并清空搜索",
  (await page.$eval("#knowledge-search", (el) => el.value)) === "" &&
    (await page.$$('[data-testid="search-result-row"]')).length === 0,
);
await fill("#knowledge-search", "zzqqxx不存在的关键词");
await page.waitForFunction(
  () => (document.querySelector('[data-testid="notes-panel"]')?.innerText || "").includes("没有找到匹配"),
  { timeout: 20000 },
);
const emptySearchPanel = normalizeText(await textOf('[data-testid="notes-panel"]'));
check(
  "无匹配搜索展示空态提示",
  emptySearchPanel.includes("没有找到匹配"),
  emptySearchPanel.slice(0, 180),
);
await page.click('button[aria-label="清空搜索"]');
await sleep(350);

// 标签 / 文件夹树
await page.waitForFunction(
  () => {
    const tags = Array.from(document.querySelectorAll('[data-testid="notes-panel"] button[aria-pressed]'));
    return tags.some((el) => (el.textContent || "").includes("#内训"));
  },
  { timeout: 15000 },
);
const folderLabels = await page.evaluate(() =>
  Array.from(document.querySelectorAll('[data-testid="notes-panel"] button[aria-expanded]')).map((el) =>
    (el.textContent || "").replace(/\s+/g, " ").trim(),
  ),
);
check(
  "笔记面板展示标签与文件夹树（工作 / 法规 / 新规）",
  folderLabels.some((label) => label.startsWith("工作")) &&
    folderLabels.some((label) => label.startsWith("法规")) &&
    folderLabels.some((label) => label.startsWith("新规")),
  folderLabels.join(" | "),
);
await page.evaluate(() => {
  const button = Array.from(document.querySelectorAll('[data-testid="notes-panel"] button[aria-pressed]')).find(
    (el) => (el.textContent || "").includes("#内训"),
  );
  button?.click();
});
await sleep(350);
const tagFiltered = await page.evaluate(() =>
  Array.from(document.querySelectorAll('[data-testid="note-row"]')).map((el) => el.getAttribute("data-note-title")),
);
check("点击标签筛选后仅显示含该标签的笔记", tagFiltered.length === 1 && tagFiltered[0] === NOTE1, tagFiltered.join(","));
await clickByText("清除筛选", { selector: "button", exact: true });
await sleep(350);
check("清除标签筛选恢复全部笔记", (await page.$$('[data-testid="note-row"]')).length === 2);

/* ------------------------------ 7. 问知识库（本机摘录） ------------------------------ */

await clickByText("问知识库", { selector: "[role=tab]", exact: true });
await page.waitForSelector("#knowledge-ask-question", { visible: true, timeout: 15000 });
const askIntro = await textOf('[data-testid="ask-panel"]');
check(
  "问知识库显示「本机检索 · 原文摘录」与「不调用云端模型」提示",
  askIntro.includes("本机检索 · 原文摘录") && askIntro.includes("不调用云端模型"),
);
const askResponsePromise = page.waitForResponse(
  (response) =>
    response.request().method() === "POST" &&
    response.url().includes("/knowledge/workspace/bases/") &&
    /\/ask(?:\?|$)/.test(response.url()),
  { timeout: 30000 },
);
await fill("#knowledge-ask-question", "个人信息保护影响评估应在什么情况下开展？");
await screenshot("ask-form");
await clickByText("检索并回答", { selector: "button", exact: true });
const askResponse = await askResponsePromise;
// 响应体可能不是 JSON（502/HTML 错误页），先判空再取 data，避免 TypeError 掩盖真实失败原因
const askEnvelope = await askResponse.json().catch(() => null);
if (!askEnvelope || askEnvelope.code !== 0 || !askEnvelope.data) {
  throw new Error(
    `ask 接口返回异常：status=${askResponse.status()} body=${JSON.stringify(askEnvelope)?.slice(0, 300)}`,
  );
}
const askData = askEnvelope.data;
await page.waitForSelector('[data-testid="ask-result"]', { visible: true, timeout: 20000 });
const askDom = await page.evaluate(() => {
  const result = document.querySelector('[data-testid="ask-result"]');
  return {
    engine: result?.getAttribute("data-engine") || "",
    status: result?.getAttribute("data-status") || "",
    text: result?.innerText || "",
    engineLabel: document.querySelector('[data-testid="ask-engine-label"]')?.textContent || "",
    engineCode: document.querySelector('[data-testid="ask-engine"]')?.textContent || "",
    citations: document.querySelectorAll('[data-testid="ask-citation"]').length,
  };
});
check(
  "workspace ask 返回 local-extractive / local-rag-v1 / 不调用云端模型",
  askData.engine === K.LOCAL_ASK_ENGINE &&
    askData.model === "" &&
    askData.prompt_version === K.LOCAL_ASK_PROMPT_VERSION &&
    askData.degraded_reason === K.LOCAL_ASK_DEGRADED_REASON &&
    askData.status === "answered" &&
    askData.retrieved_count > 0 &&
    askData.citations.length > 0,
  JSON.stringify({
    engine: askData.engine,
    model: askData.model,
    prompt_version: askData.prompt_version,
    status: askData.status,
    retrieved_count: askData.retrieved_count,
    citations: askData.citations.length,
  }),
);
check(
  "问答结果卡显示「本机检索 · 原文摘录」、engine 标识与不调用云端模型提示",
  askDom.engine === K.LOCAL_ASK_ENGINE &&
    askDom.status === "answered" &&
    askDom.engineLabel.includes("本机检索 · 原文摘录") &&
    askDom.engineCode === K.LOCAL_ASK_ENGINE &&
    askDom.text.includes("引用来源") &&
    askDom.text.includes(K.LOCAL_ASK_DEGRADED_REASON) &&
    askDom.text.includes(askData.citations[0].quote.slice(0, 18)) &&
    askDom.citations === askData.citations.length,
  JSON.stringify({ ...askDom, text: askDom.text.slice(0, 160) }),
);
const citationJson = JSON.stringify(askData.citations);
check(
  "问答不调用云端模型（model 为空，citations 引用本分知识库笔记）",
  askData.citations.every((citation) => citation.note_id.startsWith(`local:${createdBase.id}:`)) &&
    askData.citations.some((citation) => citation.note_title === NOTE1),
  citationJson.slice(0, 220),
);
await screenshot("ask-answered");
// 点击引用跳回笔记 / 标题
const firstCitation = askData.citations[0];
await page.evaluate(() => document.querySelector('[data-testid="ask-citation"]')?.click());
await page.waitForFunction(
  (wanted) => (document.querySelector('[data-testid="note-title"]')?.textContent || "").trim() === wanted,
  { timeout: 20000 },
  firstCitation.note_title,
);
await sleep(600);
check(
  "点击引用跳到对应笔记（回到「笔记」视图）",
  normalizeText(await textOf('[data-testid="note-title"]')) === normalizeText(firstCitation.note_title) &&
    (await page.evaluate(
      () => document.querySelector('[role=tab][aria-selected="true"]')?.textContent?.trim() === "笔记",
    )),
  `citation => ${firstCitation.note_title} / ${firstCitation.heading}`,
);

// 无命中 → insufficient
await clickByText("问知识库", { selector: "[role=tab]", exact: true });
await page.waitForSelector("#knowledge-ask-question", { visible: true, timeout: 15000 });
await fill("#knowledge-ask-question", "火星殖民菜谱 zzqqxx 不存在的词语");
await clickByText("检索并回答", { selector: "button", exact: true });
await page.waitForFunction(
  () => document.querySelector('[data-testid="ask-result"]')?.getAttribute("data-status") === "insufficient",
  { timeout: 20000 },
);
const insufficientDom = await textOf('[data-testid="ask-result"]');
check(
  "无命中时展示「未找到足够依据」，engine 仍为 local-extractive",
  insufficientDom.includes("未找到足够依据") && insufficientDom.includes(K.LOCAL_ASK_ENGINE),
);
await screenshot("ask-insufficient");
check(
  "问答请求全部发往 workspace ask（未调用旧云端问答端点）",
  askUrls.length >= 2 &&
    askUrls.every((url) => url.includes("/api/v1/knowledge/workspace/bases/") && /\/ask(?:\?|$)/.test(url)),
  askUrls.join(" | "),
);

/* --------------------------------- 8. 关系图谱 -------------------------------- */

await clickByText("关系图谱", { selector: "[role=tab]", exact: true });
await page.waitForSelector('svg[aria-label*="知识关系图谱"]', { visible: true, timeout: 20000 });
const graphInfo = await page.evaluate(() => {
  const svg = document.querySelector('svg[aria-label*="知识关系图谱"]');
  return {
    label: svg?.getAttribute("aria-label") || "",
    nodes: svg?.querySelectorAll("g[role=link]").length || 0,
    edges: svg?.querySelectorAll("line").length || 0,
    text: document.querySelector('[data-testid="graph-view"]')?.innerText || "",
  };
});
check(
  "关系图谱展示当前分知识库 2 节点 / 1 条双链（links 由 local ID 解析）",
  graphInfo.nodes === 2 && graphInfo.edges === 1 && graphInfo.text.includes("2 节点") && graphInfo.text.includes("1 链接"),
  JSON.stringify({ label: graphInfo.label, nodes: graphInfo.nodes, edges: graphInfo.edges }),
);
await screenshot("graph-view");
await page.evaluate(() => {
  const node = document.querySelector('svg[aria-label*="知识关系图谱"] g[role=link]');
  node?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
});
await page.waitForSelector('[data-testid="note-reader"]', { visible: true, timeout: 15000 });
await sleep(400);
const graphOpenedTitle = await textOf('[data-testid="note-title"]');
check(
  "点击图谱节点跳转打开对应笔记",
  [NOTE1, NOTE2_NEW].includes(graphOpenedTitle) &&
    (await page.evaluate(
      () => document.querySelector('[role=tab][aria-selected="true"]')?.textContent?.trim() === "笔记",
    )),
  graphOpenedTitle,
);

/* --------------------- 9. 同步云端：开启 → 编辑镜像 → 关闭删除 --------------------- */

await openNoteByTitle(NOTE1);
check(
  "开启前「同步云端」开关为关",
  (await page.$eval("#knowledge-sync-toggle", (el) => el.getAttribute("aria-checked"))) === "false",
);
await page.click("#knowledge-sync-toggle");
await page.waitForFunction(
  () => document.querySelector("#knowledge-sync-toggle")?.getAttribute("aria-checked") === "true",
  { timeout: 30000 },
);
await page.waitForFunction(
  () =>
    Array.from(document.querySelectorAll("button")).some(
      (button) => (button.textContent || "").trim() === "立即同步",
    ) &&
    Array.from(document.querySelectorAll("button")).some(
      (button) => (button.textContent || "").trim() === "从云端恢复",
    ),
  { timeout: 20000 },
);
await page.waitForFunction(
  () => (document.querySelector('[data-testid="sync-status"]')?.textContent || "").includes("最近同步"),
  { timeout: 20000 },
);
const syncedBase = await poll(
  () => apiData(`${WORKSPACE}/bases`),
  (data) => {
    const base = data.items.find((item) => item.id === createdBase.id);
    return Boolean(base && base.sync_enabled === true && base.sync_error === "" && base.last_synced_at);
  },
  { timeout: 30000, label: "开启同步后 bases 返回 sync_enabled=true / last_synced_at / sync_error 为空" },
);
const syncedBaseItem = syncedBase.items.find((item) => item.id === createdBase.id);
check(
  "开启同步后分知识库变为「已同步云端」且记录最近同步时间",
  syncedBaseItem.sync_enabled === true &&
    Boolean(syncedBaseItem.last_synced_at) &&
    (await page.$$eval('[data-testid="base-badge"]', (els) => els.some((el) => el.textContent?.includes("已同步云端")))) &&
    (await textOf('[data-testid="sync-status"]')).includes("最近同步："),
  `last_synced_at=${syncedBaseItem.last_synced_at}`,
);
const cloudAfterEnable = await poll(
  () => apiData("/api/v1/knowledge/bases"),
  (data) => Boolean((data.items || []).find((item) => item.id === createdBase.id)),
  { timeout: 25000, label: "开启同步后旧云端接口可见云端副本（同 id）" },
);
const cloudBase = cloudAfterEnable.items.find((item) => item.id === createdBase.id);
check(
  "云端副本出现：同 id / 同名称 / 笔记数一致",
  cloudBase.name === BASE_NAME && cloudBase.note_count === 2,
  JSON.stringify({ id: cloudBase.id, name: cloudBase.name, note_count: cloudBase.note_count }),
);
const cloudNotesAfterEnable = await apiData(`/api/v1/knowledge/bases/${encodeURIComponent(createdBase.id)}/notes`);
const cloudTitles = cloudNotesAfterEnable.items.map((item) => item.title).sort();
check(
  "云端副本含本地两篇笔记（含改名后的新标题）",
  cloudTitles.includes(NOTE1) && cloudTitles.includes(NOTE2_NEW),
  cloudTitles.join(" | "),
);
const cloudNote1 = cloudNotesAfterEnable.items.find((item) => item.title === NOTE1);
const cloudDetail1 = await apiData(
  `/api/v1/knowledge/bases/${encodeURIComponent(createdBase.id)}/notes/${encodeURIComponent(cloudNote1.id)}`,
);
check("云端副本正文与本地一致", cloudDetail1.content.includes("评估要点") && cloudDetail1.content.includes("[[法规原文（新版）]]"));
await screenshot("sync-enabled");

// 编辑后自动镜像到云端
await clickByText("编辑", { selector: "[data-testid='note-reader'] button", exact: true });
await page.waitForSelector("#knowledge-note-content", { visible: true, timeout: 15000 });
await fillEditor({ content: NOTE1_AFTER_SYNC });
await clickByText("保存笔记", { selector: "button", exact: true });
await waitEditorClosed();
await waitNoteDetailInDom("数据出境安全评估");
await sleep(600);
const editedDetail = await apiData(
  `${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes/${encodeURIComponent(summary1After.id)}`,
);
check("同步开启时编辑保存成功（本地详情含新增内容）", editedDetail.content.includes("同步新增内容：数据出境安全评估。"));
const cloudUpdated = await poll(
  async () => {
    const list = await apiData(`/api/v1/knowledge/bases/${encodeURIComponent(createdBase.id)}/notes`);
    const target = list.items.find((item) => item.title === NOTE1);
    if (!target) return "";
    const detail = await apiData(
      `/api/v1/knowledge/bases/${encodeURIComponent(createdBase.id)}/notes/${encodeURIComponent(target.id)}`,
    );
    return detail.content || "";
  },
  (content) => content.includes("同步新增内容：数据出境安全评估。"),
  { timeout: 25000, label: "编辑后云端副本正文更新" },
);
check("编辑后云端副本自动更新", cloudUpdated.includes("同步新增内容：数据出境安全评估。"));
if (fsReadable) {
  const diskAfterSync = await readDisk([createdBase.dir_name, "工作", `${NOTE1}.md`]);
  check("同步编辑后本地文件仍为源（已写入新增内容）", Boolean(diskAfterSync) && diskAfterSync.includes("数据出境安全评估"));
} else {
  skip("同步编辑后本地文件仍为源（已写入新增内容）", "account_dir 在本机不可读");
}
await screenshot("sync-after-edit");

// 关闭同步：确认 → 云端副本删除、本地保留
await page.click("#knowledge-sync-toggle");
await waitDialog();
const closeSyncDialog = await dialogText();
check(
  "关闭同步前的二次确认说明「关闭后不再同步，并删除云端副本；本地文件保留」",
  closeSyncDialog.includes("关闭后不再同步，并删除云端副本；本地文件保留"),
  closeSyncDialog.replace(/\s+/g, " ").slice(0, 160),
);
await screenshot("confirm-disable-sync");
await page.click('[data-testid="confirm-ok"]');
await waitDialogGone();
await page.waitForFunction(
  () => document.querySelector("#knowledge-sync-toggle")?.getAttribute("aria-checked") === "false",
  { timeout: 25000 },
);
await page.waitForFunction(
  () =>
    Array.from(document.querySelectorAll('[data-testid="base-badge"]')).some((el) =>
      (el.textContent || "").includes("本地"),
    ),
  { timeout: 15000 },
);
const afterDisableBase = await poll(
  () => apiData(`${WORKSPACE}/bases`),
  (data) => {
    const base = data.items.find((item) => item.id === createdBase.id);
    return Boolean(base && base.sync_enabled === false && base.last_synced_at === null && base.sync_error === "");
  },
  { timeout: 25000, label: "关闭同步后 bases：sync_enabled=false / last_synced_at=null" },
);
const disabledItem = afterDisableBase.items.find((item) => item.id === createdBase.id);
check(
  "关闭同步后分知识库回到「本地」、不再显示立即同步 / 从云端恢复",
  disabledItem.sync_enabled === false &&
    (await page.evaluate(
      () =>
        !Array.from(document.querySelectorAll("button")).some((button) =>
          ["立即同步", "从云端恢复"].includes((button.textContent || "").trim()),
        ),
    )),
);
const cloudAfterDisable = await poll(
  () => apiData("/api/v1/knowledge/bases"),
  (data) => !(data.items || []).some((item) => item.id === createdBase.id),
  { timeout: 25000, label: "关闭同步后云端副本被删除（旧云端列表不再有同 id）" },
);
check("关闭同步后云端副本已删除", !cloudAfterDisable.items.some((item) => item.id === createdBase.id));
const localAfterDisable = await apiData(`${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes`);
const localDetailAfterDisable = await apiData(
  `${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes/${encodeURIComponent(summary1After.id)}`,
);
check(
  "关闭同步后本地笔记与正文保留（本地文件保留）",
  localAfterDisable.items.length === 2 &&
    localAfterDisable.items.some((item) => item.title === NOTE2_NEW) &&
    localDetailAfterDisable.content.includes("同步新增内容：数据出境安全评估。"),
);
if (fsReadable) {
  const diskAfterDisable = await readDisk([createdBase.dir_name, "工作", `${NOTE1}.md`]);
  check("关闭同步后本地 .md 文件仍在磁盘且内容完整", Boolean(diskAfterDisable) && diskAfterDisable.includes("数据出境安全评估"));
} else {
  skip("关闭同步后本地 .md 文件仍在磁盘且内容完整", "account_dir 在本机不可读");
}
await screenshot("sync-disabled");

/* ------------------------------- 10. Markdown 导入 ------------------------------- */

// 同步关闭后，回到笔记视图再导入。
await clickByText("笔记", { selector: "[role=tab]", exact: true });
await openNoteByTitle(NOTE1);
await clickByText("导入", { selector: "[data-testid='notes-panel'] button", exact: true });
await waitDialog();
await page.waitForSelector("#knowledge-import-files", { timeout: 10000 });
const fileInput = await page.$("#knowledge-import-files");
await fileInput.uploadFile(IMPORT_FILE_A, IMPORT_FILE_B);
await page.waitForSelector('[data-testid="import-result"]', { visible: true, timeout: 30000 });
const import1Text = normalizeText(await textOf('[data-testid="import-result"]'));
check(
  "Markdown 文件导入：解析 frontmatter 并导入 2 篇",
  import1Text.includes("已导入 2 篇") && import1Text.includes("跳过 0 篇"),
  import1Text.slice(0, 160),
);
await screenshot("import-files-result");
await page.waitForFunction(
  () => {
    const title = (document.querySelector('[data-testid="note-title"]')?.textContent || "").trim();
    return title === "政策观察" || title === "外部笔记";
  },
  { timeout: 20000 },
);
const afterFileImport = await apiData(`${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes`);
check(
  "导入后笔记列表刷新为 4 篇（原有 2 + 导入 2）",
  afterFileImport.items.length === 4 &&
    afterFileImport.items.some((item) => item.title === "政策观察") &&
    afterFileImport.items.some((item) => item.title === "外部笔记"),
  afterFileImport.items.map((item) => item.title).join(" | "),
);
const importedA = afterFileImport.items.find((item) => item.title === "政策观察");
const importedADetail = await apiData(
  `${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes/${encodeURIComponent(importedA.id)}`,
);
check(
  "导入笔记保留 frontmatter（tags / aliases / 额外属性）与 [[双链]]",
  importedADetail.tags.includes("政策") &&
    importedADetail.tags.includes("观察") &&
    importedADetail.aliases.includes("政策观察笔记") &&
    importedADetail.extra_frontmatter.includes("source") &&
    importedADetail.extra_frontmatter.includes("E2E文件导入") &&
    importedADetail.content.includes("[[合规评估笔记]]") &&
    importedADetail.content.includes("申报安全评估"),
  JSON.stringify({ tags: importedADetail.tags, aliases: importedADetail.aliases, extra: importedADetail.extra_frontmatter }),
);
await clickByText("完成", { selector: "[role=dialog] button", exact: true });
await waitDialogGone();
await sleep(400);
check("导入完成后笔记列表含 4 条笔记行", (await page.$$('[data-testid="note-row"]')).length === 4);

// 文件夹导入：保留相对目录（去掉根文件夹段），同名默认跳过不覆盖
await clickByText("导入", { selector: "[data-testid='notes-panel'] button", exact: true });
await waitDialog();
await page.waitForSelector("#knowledge-import-folder", { timeout: 10000 });
const folderPayload = [
  {
    name: "办法解读.md",
    rel: "法规汇编/办法解读.md",
    text: await fs.readFile(path.join(OUT, "import-folder", "法规汇编", "办法解读.md"), "utf8"),
  },
  {
    name: "跨境规则.md",
    rel: "法规汇编/子目录/跨境规则.md",
    text: await fs.readFile(path.join(OUT, "import-folder", "法规汇编", "子目录", "跨境规则.md"), "utf8"),
  },
  {
    name: "政策观察.md",
    rel: "法规汇编/政策观察.md",
    text: await fs.readFile(path.join(OUT, "import-folder", "政策观察.md"), "utf8"),
  },
];
await page.evaluate(({ files }) => {
  // 无头环境无法操作真实 OS 文件夹选择器：用 DataTransfer 构造带 webkitRelativePath 的文件夹上传（等价于选择文件夹后的 FileList）。
  // 只在各 File 实例上定义 webkitRelativePath，不改 File.prototype，也不向 window 挂全局映射（审核 medium #24）。
  const transfer = new DataTransfer();
  for (const item of files) {
    const file = new File([item.text], item.name, { type: "text/markdown" });
    Object.defineProperty(file, "webkitRelativePath", {
      configurable: true,
      enumerable: true,
      value: item.rel,
    });
    transfer.items.add(file);
  }
  const input = document.querySelector("#knowledge-import-folder");
  input.files = transfer.files;
  input.dispatchEvent(new Event("change", { bubbles: true }));
}, { files: folderPayload });
await page.waitForSelector('[data-testid="import-result"]', { visible: true, timeout: 30000 });
await page.waitForFunction(
  () => (document.querySelector('[data-testid="import-result"]')?.innerText || "").includes("已导入 2 篇"),
  { timeout: 30000 },
);
const import2Text = normalizeText(await textOf('[data-testid="import-result"]'));
check(
  "文件夹导入：新增 2 篇、同名 1 篇跳过不覆盖",
  import2Text.includes("已导入 2 篇") && import2Text.includes("跳过 1 篇") && import2Text.includes("共 3 个文件"),
  import2Text.slice(0, 200),
);
await screenshot("import-folder-result");
await clickByText("完成", { selector: "[role=dialog] button", exact: true });
await waitDialogGone();
await sleep(450);
const afterFolderImport = await apiData(`${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes`);
check(
  "文件夹导入后共 6 篇笔记",
  afterFolderImport.items.length === 6 &&
    afterFolderImport.items.some((item) => item.title === "办法解读") &&
    afterFolderImport.items.some((item) => item.title === "跨境规则"),
  afterFolderImport.items.map((item) => item.title).join(" | "),
);
const importedB = afterFolderImport.items.find((item) => item.title === "办法解读");
const importedC = afterFolderImport.items.find((item) => item.title === "跨境规则");
const importedBDetail = await apiData(
  `${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes/${encodeURIComponent(importedB.id)}`,
);
const importedCDetail = await apiData(
  `${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes/${encodeURIComponent(importedC.id)}`,
);
check(
  "文件夹导入保留选中文件夹内的相对子目录（根内文件在根目录，子目录文件保留 子目录/）",
  importedBDetail.folder === "" &&
    importedCDetail.folder === "子目录" &&
    importedBDetail.tags.includes("法规汇编") &&
    importedCDetail.tags.includes("跨境"),
  JSON.stringify({ b: importedBDetail.folder, c: importedCDetail.folder }),
);
const duplicateDetail = await apiData(
  `${WORKSPACE}/bases/${encodeURIComponent(createdBase.id)}/notes/${encodeURIComponent(importedA.id)}`,
);
check(
  "同名导入（overwrite=false）未覆盖已有笔记",
  duplicateDetail.content.includes("数据出境安全评估办法要求处理者申报安全评估") &&
    !duplicateDetail.content.includes("重名文件不应覆盖已有笔记"),
);
if (fsReadable) {
  const diskC = await readDisk([createdBase.dir_name, "子目录", "跨境规则.md"]);
  check("文件夹导入的笔记文件写入对应子目录（含 frontmatter）", Boolean(diskC) && diskC.includes("跨境提供个人信息") && diskC.includes("tags:"));
} else {
  skip("文件夹导入的笔记文件写入对应子目录", "account_dir 在本机不可读");
}

/* -------------------------- 11. 旧本地文件夹一次性导入 -------------------------- */

const userId = await page.evaluate(() => {
  try {
    const raw = localStorage.getItem("idca.user");
    return raw ? JSON.parse(raw)?.id || "" : "";
  } catch {
    return "";
  }
});
const me = await apiData("/api/v1/auth/me");
check("已登录账号（旧本地登记按账号隔离）", Boolean(userId) && me.id === userId, `userId=${userId}`);

// 往 OPFS 写入旧本地文件夹内容，并在旧 IndexedDB（idca-knowledge-local / vaults）伪造一条旧登记。
await page.evaluate(
  async ({ vaultName, pickVaultName, oldId, ownerId, oldName, now }) => {
    const root = await navigator.storage.getDirectory();
    const write = async (dir, name, text) => {
      const file = await dir.getFileHandle(name, { create: true });
      const writable = await file.createWritable();
      await writable.write(text);
      await writable.close();
    };
    const vault = await root.getDirectoryHandle(vaultName, { create: true });
    const oldDir = await vault.getDirectoryHandle("旧库", { create: true });
    await write(
      oldDir,
      "合规手册.md",
      [
        "---",
        "tags:",
        "  - 旧库",
        "  - 合规",
        "aliases:",
        "  - 旧合规手册",
        "source: 旧本地导入E2E",
        "---",
        "# 合规手册",
        "",
        "## 适用范围",
        "",
        "本手册适用于旧本地文件夹一次性导入验证，旧文件不得被删除。",
        "",
        "关联：[[旧库术语]]",
        "",
      ].join("\n"),
    );
    await write(
      vault,
      "旧库术语.md",
      ["# 旧库术语", "", "旧库术语用于验证旧登记导入后的一致性、标签与反向链接。", "", "关联：[[合规手册]]", ""].join("\n"),
    );
    const pick = await root.getDirectoryHandle(pickVaultName, { create: true });
    await write(
      pick,
      "选择旧文件夹笔记.md",
      ["---", "tags:", "  - 选择旧文件夹", "---", "# 选择旧文件夹笔记", "", "通过「选择其他旧文件夹」登记的旧文件夹也能一次性导入，原文件保留。", ""].join("\n"),
    );
    const db = await new Promise((resolve, reject) => {
      const request = indexedDB.open("idca-knowledge-local", 1);
      request.onupgradeneeded = () => {
        const database = request.result;
        if (!database.objectStoreNames.contains("vaults")) {
          database.createObjectStore("vaults", { keyPath: "id" });
        }
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    await new Promise((resolve, reject) => {
      const tx = db.transaction("vaults", "readwrite");
      tx.objectStore("vaults").put({
        id: oldId,
        owner_user_id: ownerId,
        name: oldName,
        description: "E2E 旧本地登记",
        handle: vault,
        folder_name: vaultName,
        created_at: now,
        updated_at: now,
        note_count: 2,
        char_count: 0,
      });
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
    db.close();
  },
  { vaultName: OPFS_VAULT, pickVaultName: OPFS_PICK_VAULT, oldId: LEGACY_OLD_ID, ownerId: userId, oldName: LEGACY_OLD_NAME, now: new Date().toISOString() },
);

await clickByText("导入旧本地文件夹", { selector: "button", exact: true });
await waitDialog();
await page.waitForSelector('[data-testid="legacy-old-base"]', { visible: true, timeout: 25000 });
const legacyRows = await page.evaluate(() =>
  Array.from(document.querySelectorAll('[data-testid="legacy-old-base"]')).map((el) => ({
    id: el.getAttribute("data-old-base-id") || "",
    text: (el.innerText || "").replace(/\s+/g, " ").trim(),
  })),
);
check(
  "旧本地导入弹窗列出旧 IndexedDB 登记（名称 / 笔记数 / 权限状态）",
  legacyRows.some(
    (row) => row.id === LEGACY_OLD_ID && row.text.includes(LEGACY_OLD_NAME) && row.text.includes("2 篇") && row.text.includes("已授权"),
  ),
  JSON.stringify(legacyRows).slice(0, 260),
);
await page.evaluate((oldId) => {
  const row = Array.from(document.querySelectorAll('[data-testid="legacy-old-base"]')).find(
    (el) => el.getAttribute("data-old-base-id") === oldId,
  );
  row?.click();
}, LEGACY_OLD_ID);
await sleep(350);
const defaultLegacyTarget = await page.$eval("#knowledge-legacy-target-name", (el) => el.value);
check(
  "默认导入名称为「旧本地-<原名>」且可编辑",
  defaultLegacyTarget === `旧本地-${LEGACY_OLD_NAME}`,
  defaultLegacyTarget,
);
await fill("#knowledge-legacy-target-name", LEGACY_TARGET);
await screenshot("legacy-import-ready");
await page.click('[data-testid="legacy-import-start"]');
await page.waitForSelector('[data-testid="legacy-import-result"]', { visible: true, timeout: 60000 });
const legacyResultText = normalizeText(await textOf('[data-testid="legacy-import-result"]'));
check(
  "旧本地文件夹导入完成：2 篇全部导入，旧登记已移除且本地文件保留",
  legacyResultText.includes("导入完成") &&
    legacyResultText.includes("已导入 2 篇") &&
    legacyResultText.includes("跳过 0 篇") &&
    legacyResultText.includes("旧登记") &&
    legacyResultText.includes("已移除") &&
    legacyResultText.includes("未删除"),
  legacyResultText.slice(0, 260),
);
await screenshot("legacy-import-result");
await clickByText("完成", { selector: "[role=dialog] button", exact: true });
await waitDialogGone();
await sleep(600);
check("导入后自动选中新分知识库", (await currentBaseName()) === LEGACY_TARGET);

const wsLegacy = await apiData(`${WORKSPACE}/bases`);
const legacyBase = wsLegacy.items.find((item) => item.name === LEGACY_TARGET);
check(
  "旧本地导入生成的新分知识库默认仅本地、不同步，含 2 篇笔记",
  Boolean(legacyBase) &&
    legacyBase.sync_enabled === false &&
    legacyBase.last_synced_at === null &&
    legacyBase.note_count === 2,
  JSON.stringify(legacyBase),
);
createdBaseIds.push(legacyBase.id);
createdBaseDirs.push(legacyBase.dir_name);
check(
  "旧本地导入后的分知识库显示「本地」徽标与关闭的同步开关",
  (await textOf('[data-testid="base-badge"]')) === "本地" &&
    (await page.$eval("#knowledge-sync-toggle", (el) => el.getAttribute("aria-checked"))) === "false",
);
await waitNoteRow("合规手册");
await waitNoteRow("旧库术语");
await openNoteByTitle("合规手册");
const legacyReader = await textOf('[data-testid="note-reader"]');
check(
  "旧笔记正文 / 标签 / 别名在阅读视图保留",
  legacyReader.includes("旧本地文件夹一次性导入验证") &&
    legacyReader.includes("#旧库") &&
    legacyReader.includes("#合规") &&
    legacyReader.includes("别名：旧合规手册"),
);
const legacyNotesList = await apiData(`${WORKSPACE}/bases/${encodeURIComponent(legacyBase.id)}/notes`);
const legacySummary = legacyNotesList.items.find((item) => item.title === "合规手册");
const legacyDetail = await apiData(
  `${WORKSPACE}/bases/${encodeURIComponent(legacyBase.id)}/notes/${encodeURIComponent(legacySummary.id)}`,
);
check(
  "旧本地导入保留目录 / 额外 frontmatter / 百度链接 / 反链",
  legacyDetail.folder === "旧库" &&
    legacyDetail.extra_frontmatter.includes("旧本地导入E2E") &&
    legacyDetail.content.includes("旧本地文件夹一次性导入验证") &&
    legacyDetail.links.some((link) => link.title === "旧库术语") &&
    legacyDetail.backlinks.some((item) => item.title === "旧库术语"),
  JSON.stringify({ folder: legacyDetail.folder, extra: legacyDetail.extra_frontmatter.trim(), links: legacyDetail.links, backlinks: legacyDetail.backlinks.map((item) => item.title) }),
);
if (fsReadable) {
  const legacyDisk = await readDisk([legacyBase.dir_name, "旧库", "合规手册.md"]);
  const legacyDisk2 = await readDisk([legacyBase.dir_name, "旧库术语.md"]);
  check(
    "旧本地笔记写入新分知识库目录（account_dir/<新目录>/旧库/合规手册.md）",
    Boolean(legacyDisk) && legacyDisk.includes("旧本地文件夹一次性导入验证") && legacyDisk.includes("tags:") && Boolean(legacyDisk2),
  );
} else {
  skip("旧本地笔记写入新分知识库目录", "account_dir 在本机不可读");
}
const remainingLegacyIds = await poll(
  () => legacyIndexedDbIds(),
  (ids) => !ids.includes(LEGACY_OLD_ID),
  { timeout: 10000, label: "旧 IndexedDB 登记已移除" },
);
check("导入成功后旧 IndexedDB 登记被移除（deleteLocalBase）", !remainingLegacyIds.includes(LEGACY_OLD_ID));
const oldVaultFile = await readOpfsFile(OPFS_VAULT, "旧库/合规手册.md");
check("旧登记移除后原 OPFS 旧文件仍保留（不删文件）", oldVaultFile.includes("旧本地文件夹一次性导入验证"));
await screenshot("legacy-imported-base");

// 选择其他旧文件夹：showDirectoryPicker → createLocalBase 登记 → 同一导入流程
await clickByText("导入旧本地文件夹", { selector: "button", exact: true });
await waitDialog();
await page.waitForFunction(
  () => (document.querySelector("[role=dialog]")?.innerText || "").includes("没有找到旧的本地文件夹登记"),
  { timeout: 20000 },
);
await clickByText("选择其他旧文件夹…", { selector: "[role=dialog] button", exact: true });
await page.waitForFunction(
  (wanted) => {
    const rows = Array.from(document.querySelectorAll('[data-testid="legacy-old-base"]'));
    return rows.some((el) => (el.innerText || "").includes(wanted));
  },
  { timeout: 25000 },
  OPFS_PICK_VAULT,
);
await page.waitForFunction(
  (wanted) => document.querySelector("#knowledge-legacy-target-name")?.value === wanted,
  { timeout: 20000 },
  OPFS_PICK_TARGET,
);
const pickOldRecordIds = await legacyIndexedDbIds();
for (const id of pickOldRecordIds) createdIdbIds.add(id);
check(
  "「选择其他旧文件夹」登记为旧 IndexedDB 记录并列出（默认名 旧本地-<文件夹名>）",
  (await page.$eval("#knowledge-legacy-target-name", (el) => el.value)) === OPFS_PICK_TARGET &&
    pickOldRecordIds.some((id) => id !== LEGACY_OLD_ID),
  JSON.stringify(pickOldRecordIds),
);
await page.click('[data-testid="legacy-import-start"]');
await page.waitForSelector('[data-testid="legacy-import-result"]', { visible: true, timeout: 60000 });
const pickResultText = normalizeText(await textOf('[data-testid="legacy-import-result"]'));
check("选择其他旧文件夹导入 1 篇并移除旧登记", pickResultText.includes("已导入 1 篇") && pickResultText.includes("已移除"), pickResultText.slice(0, 200));
await clickByText("完成", { selector: "[role=dialog] button", exact: true });
await waitDialogGone();
await sleep(600);
check("选择旧文件夹导入后自动选中新分知识库", (await currentBaseName()) === OPFS_PICK_TARGET);
const wsPicker = await apiData(`${WORKSPACE}/bases`);
const pickerBase = wsPicker.items.find((item) => item.name === OPFS_PICK_TARGET);
check(
  "选择其他旧文件夹生成的分知识库为本地、不同步，含 1 篇笔记",
  Boolean(pickerBase) && pickerBase.sync_enabled === false && pickerBase.note_count === 1,
  JSON.stringify(pickerBase),
);
createdBaseIds.push(pickerBase.id);
createdBaseDirs.push(pickerBase.dir_name);
await waitNoteRow("选择旧文件夹笔记");
const pickNotes = await apiData(`${WORKSPACE}/bases/${encodeURIComponent(pickerBase.id)}/notes`);
const pickNote = pickNotes.items.find((item) => item.title === "选择旧文件夹笔记");
const pickDetail = await apiData(
  `${WORKSPACE}/bases/${encodeURIComponent(pickerBase.id)}/notes/${encodeURIComponent(pickNote.id)}`,
);
check(
  "选择其他旧文件夹导入的笔记保留正文 / 标签",
  pickDetail.content.includes("登记的旧文件夹也能一次性导入") && pickDetail.tags.includes("选择旧文件夹"),
);
const pickIdsAfter = await poll(
  () => legacyIndexedDbIds(),
  (ids) => ids.every((id) => !pickOldRecordIds.includes(id)),
  { timeout: 10000, label: "选择旧文件夹的旧登记已移除" },
);
check("选择其他旧文件夹的旧登记已移除", pickOldRecordIds.every((id) => !pickIdsAfter.includes(id)));
const pickerFileStill = await readOpfsFile(OPFS_PICK_VAULT, "选择旧文件夹笔记.md");
check("选择其他旧文件夹的原文件仍保留", pickerFileStill.includes("选择其他旧文件夹"));

// 再次打开弹窗：旧登记列表为空
await clickByText("导入旧本地文件夹", { selector: "button", exact: true });
await waitDialog();
await page.waitForFunction(
  () => (document.querySelector("[role=dialog]")?.innerText || "").includes("没有找到旧的本地文件夹登记"),
  { timeout: 20000 },
);
const reopenDialog = await dialogText();
check("导入成功后再次打开弹窗不再出现旧登记", !reopenDialog.includes(LEGACY_OLD_NAME) && !reopenDialog.includes(OPFS_PICK_VAULT));
await page.click('[role=dialog] button[aria-label^="关闭"]');
await waitDialogGone();

/* ------------------------------- 12. 五档响应式 ------------------------------- */

await selectBase(BASE_NAME);
await openNoteByTitle(NOTE1);
await resetScroll();
const previousViewport = page.viewport();
for (const width of [1440, 1280, 1024, 768, 390]) {
  await page.setViewport({ width, height: 900 });
  await sleep(400);
  await resetScroll();
  const metrics = await page.evaluate(() => {
    const main = document.querySelector("main");
    const doc = document.documentElement;
    const rect = (selector) => {
      const element = document.querySelector(selector);
      if (!element) return null;
      const box = element.getBoundingClientRect();
      return {
        left: Math.round(box.left),
        right: Math.round(box.right),
        top: Math.round(box.top),
        bottom: Math.round(box.bottom),
        width: Math.round(box.width),
      };
    };
    return {
      docScrollWidth: doc.scrollWidth,
      docClientWidth: doc.clientWidth,
      bodyScrollWidth: document.body.scrollWidth,
      mainScrollWidth: main?.scrollWidth ?? 0,
      mainClientWidth: main?.clientWidth ?? 0,
      bases: rect('aside[aria-label="总知识库与分知识库"]'),
      notes: rect('[data-testid="notes-panel"]'),
      reader: rect('[data-testid="note-reader"]'),
    };
  });
  check(
    `无横向溢出（笔记视图）@ ${width}`,
    metrics.docScrollWidth <= metrics.docClientWidth + 1 &&
      metrics.bodyScrollWidth <= metrics.docClientWidth + 1 &&
      metrics.mainScrollWidth <= metrics.mainClientWidth + 1,
    JSON.stringify({
      doc: [metrics.docScrollWidth, metrics.docClientWidth],
      main: [metrics.mainScrollWidth, metrics.mainClientWidth],
      body: metrics.bodyScrollWidth,
    }),
  );
  const { bases, notes, reader } = metrics;
  const rects = JSON.stringify({
    bases: bases && [bases.left, bases.right, bases.top, bases.bottom],
    notes: notes && [notes.left, notes.right, notes.top, notes.bottom],
    reader: reader && [reader.left, reader.right, reader.top, reader.bottom],
  });
  if (width >= 1280) {
    check(
      `桌面三栏布局：分知识库 | 笔记列表 | 阅读区 @ ${width}`,
      Boolean(bases && notes && reader) &&
        bases.right <= notes.left + 2 &&
        notes.right <= reader.left + 2 &&
        reader.top < notes.bottom,
      rects,
    );
  } else if (width >= 768) {
    check(
      `1024 / 768 合理堆叠：分知识库在上，笔记列表与阅读区并排 @ ${width}`,
      Boolean(bases && notes && reader) &&
        bases.bottom <= notes.top + 2 &&
        notes.right <= reader.left + 2 &&
        reader.top < notes.bottom,
      rects,
    );
  } else {
    check(
      `390 窄屏单列堆叠：分知识库 → 笔记列表 → 阅读区`,
      Boolean(bases && notes && reader) && bases.bottom <= notes.top + 2 && notes.bottom <= reader.top + 2,
      rects,
    );
  }
  await page.screenshot({ path: path.join(OUT, `responsive-notes-${width}.png`) });
}

// 390 下再验证问知识库（含回答与引用）与关系图谱无横向溢出
await page.setViewport({ width: 390, height: 900 });
await sleep(400);
const overflowAt390 = async () =>
  page.evaluate(() => {
    const main = document.querySelector("main");
    const doc = document.documentElement;
    return {
      ok:
        doc.scrollWidth <= doc.clientWidth + 1 &&
        (!main || main.scrollWidth <= main.clientWidth + 1),
      doc: [doc.scrollWidth, doc.clientWidth],
      main: main ? [main.scrollWidth, main.clientWidth] : null,
    };
  });
await clickByText("问知识库", { selector: "[role=tab]", exact: true });
await sleep(450);
await resetScroll();
let m390 = await overflowAt390();
check("无横向溢出（问知识库）@ 390", m390.ok, JSON.stringify(m390));
await fill("#knowledge-ask-question", "个人信息保护影响评估应在什么情况下开展？");
await clickByText("检索并回答", { selector: "button", exact: true });
await page.waitForSelector('[data-testid="ask-result"]', { visible: true, timeout: 20000 });
await sleep(350);
m390 = await overflowAt390();
check("无横向溢出（问答结果与引用）@ 390", m390.ok, JSON.stringify(m390));
await screenshot("responsive-ask-390");
await clickByText("关系图谱", { selector: "[role=tab]", exact: true });
await page.waitForSelector('svg[aria-label*="知识关系图谱"]', { visible: true, timeout: 20000 });
await sleep(450);
await resetScroll();
m390 = await overflowAt390();
check("无横向溢出（关系图谱）@ 390", m390.ok, JSON.stringify(m390));
await screenshot("responsive-graph-390");
await page.setViewport(previousViewport || { width: 1440, height: 960 });
await sleep(400);
await clickByText("笔记", { selector: "[role=tab]", exact: true });
await sleep(400);

/* ------------------------------- 13. 清理测试数据 ------------------------------- */

const cleanupTargets = [
  { id: pickerBase.id, name: OPFS_PICK_TARGET, dir: pickerBase.dir_name, kind: "picker" },
  { id: legacyBase.id, name: LEGACY_TARGET, dir: legacyBase.dir_name, kind: "legacy" },
  { id: createdBase.id, name: BASE_NAME, dir: createdBase.dir_name, kind: "main" },
];
for (const item of cleanupTargets) {
  await selectBase(item.name);
  await clickByText("删除分知识库", { selector: 'section[aria-label="当前分知识库"] button', exact: true });
  await waitDialog();
  const confirmText = normalizeText(await dialogText());
  check(
    `删除分知识库确认说明（${item.kind}）：本地目录移入 .trash、不直接永久删除文件`,
    confirmText.includes(".trash") && confirmText.includes("不会直接永久删除本地文件") && confirmText.includes(item.name),
    confirmText.slice(0, 180),
  );
  await page.click('[data-testid="confirm-ok"]');
  await waitDialogGone();
  await page.waitForFunction(
    (wanted) =>
      !Array.from(document.querySelectorAll('[data-testid="base-item"]')).some(
        (el) => el.getAttribute("data-base-name") === wanted,
      ),
    { timeout: 20000 },
    item.name,
  );
  await sleep(600);
  if (fsReadable) {
    const stillDir = await existsOnDisk([item.dir]);
    const trashEntries = await listTrashEntries(item.dir);
    const mdFiles = [];
    for (const trashDir of trashEntries) {
      try {
        const walk = await fs.readdir(trashDir, { recursive: true });
        mdFiles.push(...walk.filter((name) => typeof name === "string" && name.endsWith(".md")));
      } catch {
        // ignore
      }
    }
    check(
      `删除「${item.name}」：原目录移走并进入 .trash，Markdown 文件保留在暂存目录`,
      stillDir === false && trashEntries.length >= 1 && mdFiles.length >= 1,
      JSON.stringify({ stillDir, trash: trashEntries.map((dir) => path.basename(dir)), mdCount: mdFiles.length }),
    );
    e2eTrashDirs.push(...trashEntries);
  } else {
    skip(`删除「${item.name}」后目录进入 .trash（本机文件检查）`, "account_dir 在本机不可读");
  }
  const afterDelete = await apiData(`${WORKSPACE}/bases`);
  check(`删除「${item.name}」后 API 列表不再包含该分知识库`, !afterDelete.items.some((base) => base.id === item.id));
}

const finalWs = await apiData(`${WORKSPACE}/bases`);
check(
  "清理完成：E2E 创建的分知识库均已删除，默认 / 原有分知识库保留",
  !finalWs.items.some((item) => createdBaseIds.includes(item.id) || String(item.name).includes(STAMP)) &&
    finalWs.items.some((item) => item.name === defaultBaseName),
  finalWs.items.map((item) => item.name).join(" | "),
);
const finalIdsLeft = await legacyIndexedDbIds();
check(
  "清理完成：旧 IndexedDB 无本次 E2E 登记残留",
  finalIdsLeft.every((id) => !createdIdbIds.has(id) && !String(id).includes(STAMP)),
  JSON.stringify(finalIdsLeft),
);
if (fsReadable) {
  for (const dir of e2eTrashDirs) {
    try {
      await fs.rm(dir, { recursive: true, force: true });
    } catch {
      // ignore
    }
  }
  const trashStillThere = [];
  for (const dir of e2eTrashDirs) {
    if (await existsOnDisk([".trash", path.basename(dir)])) trashStillThere.push(path.basename(dir));
  }
  check("E2E 产生的 .trash 暂存目录已清理（仅本次测试数据）", trashStillThere.length === 0, trashStillThere.join(", "));
}
await fs.rm(path.join(OUT, "import-src"), { recursive: true, force: true });
await fs.rm(path.join(OUT, "import-folder"), { recursive: true, force: true });

await screenshot("final-state-1440");
check("浏览器控制台无未处理错误", errors.length === 0, errors.slice(0, 5).join(" | "));
check("无未预期的知识库 5xx 响应", serverErrors.length === 0, serverErrors.slice(0, 5).join(" | "));
check(
  "401 仅来自登录 / 会话探测（/auth/me、/auth/refresh）",
  unauthorizedUrls.every((url) => /\/api\/v1\/auth\/(me|refresh|login)$/.test(url)),
  unauthorizedUrls.join(", "),
);
} catch (error) {
  errors.push(`test: ${error instanceof Error ? error.stack || error.message : String(error)}`);
  console.error(error);
  try {
    if (page && !page.isClosed()) await screenshot("failure-state");
  } catch {
    // ignore
  }
} finally {
  try {
    await cleanupTestData();
  } catch (error) {
    console.error("cleanup error:", error);
  }
  if (browser) {
    try {
      await browser.close();
    } catch {
      // ignore
    }
  }
  for (const dir of e2eTrashDirs) {
    try {
      await fs.rm(dir, { recursive: true, force: true });
    } catch (error) {
      errors.push(`cleanup: 删除暂存目录 ${dir} 失败：${error}`);
      console.error(`cleanup trash ${dir}:`, error);
    }
  }
  await fs.rm(path.join(OUT, "import-src"), { recursive: true, force: true }).catch(() => undefined);
  await fs.rm(path.join(OUT, "import-folder"), { recursive: true, force: true }).catch(() => undefined);
}

async function cleanupTestData() {
  if (!page || page.isClosed()) return;
  const failures = [];

  // 只删本次 E2E 创建的分知识库与暂存目录；不再按名称模糊匹配，避免误删其它运行的数据。
  for (const id of createdBaseIds) {
    try {
      const result = await api(`${WORKSPACE}/bases/${encodeURIComponent(id)}`, { method: "DELETE" });
      if (![200, 204, 404].includes(result.status)) {
        failures.push(`删除分知识库 ${id} 失败：HTTP ${result.status}`);
      }
    } catch (error) {
      failures.push(`删除分知识库 ${id} 异常：${error}`);
    }
  }
  if (fsReadable && accountDir) {
    for (const dirName of createdBaseDirs) {
      const trash = await listTrashEntries(dirName);
      for (const dir of trash) {
        try {
          await fs.rm(dir, { recursive: true, force: true });
        } catch (error) {
          failures.push(`删除暂存目录 ${dir} 失败：${error}`);
        }
      }
    }
  }
  try {
    await page.evaluate(async (ids) => {
      const db = await new Promise((resolve, reject) => {
        const request = indexedDB.open("idca-knowledge-local", 1);
        request.onupgradeneeded = () => {
          const database = request.result;
          if (!database.objectStoreNames.contains("vaults")) {
            database.createObjectStore("vaults", { keyPath: "id" });
          }
        };
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
      if (!db.objectStoreNames.contains("vaults")) {
        db.close();
        return;
      }
      const all = await new Promise((resolve, reject) => {
        const tx = db.transaction("vaults", "readonly");
        const request = tx.objectStore("vaults").getAll();
        request.onsuccess = () => resolve(request.result || []);
        request.onerror = () => reject(request.error);
      });
      const mine = all.filter((record) => ids.includes(record.id));
      if (mine.length > 0) {
        await new Promise((resolve, reject) => {
          const tx = db.transaction("vaults", "readwrite");
          for (const record of mine) tx.objectStore("vaults").delete(record.id);
          tx.oncomplete = () => resolve();
          tx.onerror = () => reject(tx.error);
        });
      }
      db.close();
    }, Array.from(createdIdbIds));
  } catch (error) {
    failures.push(`清理旧 IndexedDB 失败：${error}`);
  }

  if (failures.length > 0) {
    for (const message of failures) errors.push(`cleanup: ${message}`);
    console.error(`清理失败 ${failures.length} 项：\n${failures.join("\n")}`);
  }
}

const passed = results.filter((item) => item.ok && !item.skipped).length;
const skipped = results.filter((item) => item.skipped).length;
const failed = results.filter((item) => !item.ok).length;
console.log(
  `\n知识库本地优先 E2E：${passed} 通过 / ${failed} 失败 / ${skipped} 跳过（共 ${results.length} 项）；错误 ${errors.length} 条`,
);
if (errors.length > 0) console.log(errors.join("\n"));
await fs.mkdir(OUT, { recursive: true });
await fs.writeFile(
  path.join(OUT, "result.json"),
  JSON.stringify(
    {
      base: BASE,
      apiOrigin: API_ORIGIN,
      apiUpstream: API_UPSTREAM || null,
      accountDir,
      baseName: BASE_NAME,
      createdBaseDirs,
      results,
      errors,
      serverErrors,
      unauthorizedUrls,
      askUrls,
      passed,
      failed,
      skipped,
    },
    null,
    2,
  ),
  "utf8",
);
process.exit(errors.length > 0 || failed > 0 ? 1 : 0);
