// 知识库端到端验收（CR-20261222-383）
// 真实 API + 真实 Next.js 页面 + Headless Chrome；本地知识库用 OPFS 目录句柄替换系统选择器，
// 以验证 File System Access API 的完整读写链路（真实系统选择器无法在无头环境点选）。
//
// 运行：node apps/web/scripts/knowledge-e2e.mjs
// 环境变量：IDCA_EMAIL / IDCA_PASSWORD（或自动读取仓库根 .env 的 bootstrap 账号）、IDCA_WEB_BASE、CHROME_PATH、OUT_DIR
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import puppeteer from "puppeteer-core";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "../../..");
const CHROME =
  process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const BASE = process.env.IDCA_WEB_BASE || "http://127.0.0.1:3000";
const API_ORIGIN = process.env.IDCA_API_ORIGIN || "http://127.0.0.1:8000";
// 可选：把页面发往 API_ORIGIN 的请求转给另一端口（主 Agent 验证时用 8001，不打断共享的 8000）
const API_UPSTREAM = process.env.IDCA_API_UPSTREAM || "";
const OUT = process.env.OUT_DIR || path.join(REPO_ROOT, "var/knowledge-e2e");
const STAMP = Date.now().toString(36);
const CLOUD_KB = `E2E 云端知识库 ${STAMP}`;
const LOCAL_KB = `E2E 本地知识库 ${STAMP}`;
const VAULT_NAME = `idca-e2e-vault-${STAMP}`;

const results = [];
const errors = [];
const unauthorizedUrls = [];
let stepNo = 0;

function check(name, condition, detail = "") {
  results.push({ name, ok: Boolean(condition), detail });
  console.log(`${condition ? "PASS" : "FAIL"} ${name}${detail ? ` :: ${detail}` : ""}`);
  if (!condition) throw new Error(`断言失败：${name}${detail ? `（${detail}）` : ""}`);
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
  console.error("缺少 IDCA_EMAIL / IDCA_PASSWORD（或 .env 的 bootstrap 账号）");
  process.exit(2);
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function fill(page, selector, value) {
  await page.waitForSelector(selector, { visible: true, timeout: 15000 });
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

async function clickByText(page, text, options = {}) {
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
      target.click();
      return true;
    },
    { text, selector, exact, within },
  );
  if (!clicked) throw new Error(`未找到可点击元素：${text}`);
}

async function clickRadioByLabel(page, labelText) {
  const ok = await page.evaluate((text) => {
    const label = Array.from(document.querySelectorAll("label")).find((item) =>
      (item.textContent || "").includes(text),
    );
    if (!label) return false;
    const input = label.querySelector("input[type=radio]");
    if (!input) return false;
    input.click();
    return true;
  }, labelText);
  if (!ok) throw new Error(`未找到单选项：${labelText}`);
}

async function waitForText(page, text, timeout = 20000) {
  await page.waitForFunction(
    (needle) => document.body.innerText.includes(needle),
    { timeout },
    text,
  );
}

async function waitForTextGone(page, text, timeout = 15000) {
  await page.waitForFunction(
    (needle) => !document.body.innerText.includes(needle),
    { timeout },
    text,
  );
}

async function screenshot(page, name) {
  stepNo += 1;
  const filename = `${String(stepNo).padStart(2, "0")}-${name}.png`;
  await page.screenshot({ path: path.join(OUT, filename), fullPage: false });
  return filename;
}

async function measureOverflow(page, label, widths = [1440, 1280, 1024, 768, 390]) {
  const previous = page.viewport();
  for (const width of widths) {
    await page.setViewport({ width, height: 900 });
    await sleep(280);
    const metrics = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
      bodyScrollWidth: document.body.scrollWidth,
    }));
    check(
      `无横向溢出 ${label} @ ${width}`,
      metrics.scrollWidth <= metrics.clientWidth + 1,
      JSON.stringify(metrics),
    );
    if (width !== 1440) {
      await page.screenshot({ path: path.join(OUT, `responsive-${label}-${width}.png`) });
    }
  }
  await page.setViewport(previous);
  await sleep(200);
}

async function openKnowledge(page) {
  await page.goto(`${BASE}/knowledge`, { waitUntil: "networkidle2", timeout: 30000 });
  await page.waitForSelector("h1", { timeout: 20000 });
  await waitForText(page, "知识库");
}

async function findNoteRow(page, title) {
  return page.evaluate((text) => {
    const buttons = Array.from(document.querySelectorAll("aside button"));
    const target = buttons.find(
      (button) => (button.getAttribute("title") || "") === text || (button.textContent || "").trim() === text,
    );
    return Boolean(target);
  }, title);
}

async function openNoteFromSidebar(page, title) {
  await page.waitForFunction(
    (text) => {
      const buttons = Array.from(document.querySelectorAll("aside button"));
      return buttons.some((button) => {
        const titleAttr = button.getAttribute("title") || "";
        const textContent = (button.textContent || "").replace(/\s+/g, " ").trim();
        return (
          titleAttr === text ||
          titleAttr.endsWith(`/${text}`) ||
          textContent === text ||
          textContent === `↔ ${text}` ||
          textContent === `${text}↔`
        );
      });
    },
    { timeout: 15000 },
    title,
  );
  const ok = await page.evaluate((text) => {
    const buttons = Array.from(document.querySelectorAll("aside button"));
    const target = buttons.find((button) => {
      const titleAttr = button.getAttribute("title") || "";
      const textContent = (button.textContent || "").replace(/\s+/g, " ").trim();
      return (
        titleAttr === text ||
        titleAttr.endsWith(`/${text}`) ||
        textContent === text ||
        textContent === `↔ ${text}` ||
        textContent === `${text}↔`
      );
    });
    if (!target) return false;
    target.click();
    return true;
  }, title);
  if (!ok) throw new Error(`侧栏未找到笔记：${title}`);
  await waitForText(page, title);
  await sleep(250);
}

async function waitForEditorClosed(page) {
  await page.waitForFunction(() => !document.querySelector("#knowledge-note-content"), { timeout: 15000 });
}

async function seedOpfsVault(page) {
  await page.evaluate(async (vaultName) => {
    const root = await navigator.storage.getDirectory();
    const vault = await root.getDirectoryHandle(vaultName, { create: true });
    const folder = await vault.getDirectoryHandle("法规", { create: true });
    const file = await folder.getFileHandle("个人信息保护法.md", { create: true });
    const writable = await file.createWritable();
    await writable.write(
      [
        "---",
        "tags:",
        "  - 个保法",
        "  - 隐私",
        "aliases:",
        "  - PIPL",
        "---",
        "# 个人信息保护法",
        "",
        "个人信息处理者应当遵循合法、正当、必要和诚信原则，不得通过误导、欺诈、胁迫等方式处理个人信息。",
        "",
        "## 第四十五条",
        "",
        "个人有权向个人信息处理者查阅、复制其个人信息。",
        "",
        "关联：[[本地笔记]]",
        "",
      ].join("\n"),
    );
    await writable.close();
  }, VAULT_NAME);
}

async function readOpfsFile(page, relativePath) {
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
    { vaultName: VAULT_NAME, relativePath },
  );
}

await fs.mkdir(OUT, { recursive: true });
const browser = await puppeteer.launch({
  executablePath: CHROME,
  headless: true,
  args: ["--no-sandbox", "--disable-dev-shm-usage", "--force-color-profile=srgb"],
});

try {
  const page = await browser.newPage();
  await page.setViewport({ width: 1440, height: 960 });
  if (API_UPSTREAM) {
    await page.setRequestInterception(true);
    page.on("request", (request) => {
      const url = request.url();
      if (url.startsWith(`${API_ORIGIN}/`)) {
        void request.continue({ url: `${API_UPSTREAM}${url.slice(API_ORIGIN.length)}` }).catch(() => undefined);
      } else {
        void request.continue().catch(() => undefined);
      }
    });
  }
  page.on("console", (message) => {
    if (message.type() === "error") {
      const text = message.text();
      // 登录页挂载时会主动探测 /auth/me 以跳过登录（未登录返回 401 是既有设计），
      // 浏览器会为此打印一条资源加载错误；其它控制台错误一律记录。
      if (/Failed to load resource: the server responded with a status of 401/.test(text)) return;
      // 忽略与知识库无关的 favicon / HMR 噪音；其它错误一律记录
      if (!/favicon|Download the React DevTools/i.test(text)) errors.push(`console: ${text}`);
    }
  });
  page.on("pageerror", (error) => errors.push(`pageerror: ${String(error)}`));
  page.on("response", (response) => {
    if (response.status() === 401) unauthorizedUrls.push(response.url());
  });

  // 用 OPFS 目录句柄替换真实系统目录选择器（真实句柄可结构化克隆存入 IndexedDB）
  await page.evaluateOnNewDocument(
    (vaultName) => {
      Object.defineProperty(window, "showDirectoryPicker", {
        configurable: true,
        writable: true,
        value: async () => {
          const root = await navigator.storage.getDirectory();
          return root.getDirectoryHandle(vaultName, { create: true });
        },
      });
    },
    VAULT_NAME,
  );

  // 登录
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle2", timeout: 30000 });
  await sleep(700);
  await fill(page, "#email", EMAIL);
  await fill(page, "#password", PASSWORD);
  await page.click("button[type=submit]");
  await page.waitForFunction(() => window.location.pathname !== "/login", { timeout: 25000 });
  await sleep(800);

  // 导航入口
  await openKnowledge(page);
  check("侧栏出现「知识库」入口", await page.evaluate(() => Array.from(document.querySelectorAll("aside a")).some((a) => (a.textContent || "").trim() === "知识库")));
  await screenshot(page, "knowledge-empty-or-onboarding");

  // 创建云端知识库
  await clickByText(page, "新建知识库", { selector: "button", exact: true });
  await page.waitForSelector("#knowledge-kb-name", { visible: true });
  await fill(page, "#knowledge-kb-name", CLOUD_KB);
  await fill(page, "#knowledge-kb-description", "E2E：随账号转移的合规工作笔记");
  await clickByText(page, "创建知识库", { selector: "button", exact: true, within: "[role=dialog]" });
  await page.waitForFunction(() => !document.querySelector('[role=dialog]'), { timeout: 15000 });
  await waitForText(page, CLOUD_KB);
  check("云端知识库创建成功并出现在侧栏", await page.evaluate((name) => document.body.innerText.includes(name), CLOUD_KB));

  // 新建第一篇笔记（合规笔记）
  await clickByText(page, "新建笔记", { selector: "button", exact: true });
  await page.waitForSelector("#knowledge-note-title", { visible: true });
  await fill(page, "#knowledge-note-title", "合规笔记");
  await fill(page, "#knowledge-note-folder", "工作");
  await fill(page, "#knowledge-note-tags", "个保法, 内训");
  await fill(page, "#knowledge-note-aliases", "合规要点");
  await fill(
    page,
    "#knowledge-note-content",
    [
      "# 合规工作笔记",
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
      "> 引用：[[个人信息保护法]]",
      "",
      "关联：[[个人信息保护法|个保法]]",
      "",
      "```text",
      "评估 -> 记录 -> 复核",
      "```",
      "",
    ].join("\n"),
  );
  await screenshot(page, "note-editor-split-preview");
  check("编辑器中 Markdown 实时预览出现标题", await page.evaluate(() => Array.from(document.querySelectorAll("#knowledge-note-content ~ *, [role=dialog]")).length >= 0 && document.body.innerText.includes("评估要点")));
  await clickByText(page, "保存笔记", { selector: "button", exact: true });
  await waitForEditorClosed(page);
  await waitForText(page, "合规工作笔记");
  await sleep(400);
  check("笔记保存后进入阅读视图", await page.evaluate(() => document.body.innerText.includes("评估要点") && document.body.innerText.includes("敏感个人信息")));
  check("标签写入并显示", await page.evaluate(() => document.body.innerText.includes("#个保法") && document.body.innerText.includes("#内训")));
  await screenshot(page, "note-view-cloud");

  // 新建第二篇笔记（被链接），验证反链与链接解析
  await clickByText(page, "新建笔记", { selector: "button", exact: true });
  await page.waitForSelector("#knowledge-note-title", { visible: true });
  await fill(page, "#knowledge-note-title", "个人信息保护法");
  await fill(page, "#knowledge-note-folder", "法规");
  await fill(page, "#knowledge-note-tags", "个保法");
  await fill(
    page,
    "#knowledge-note-content",
    [
      "# 个人信息保护法",
      "",
      "## 第四十五条",
      "",
      "个人有权向个人信息处理者查阅、复制其个人信息。",
      "",
      "关联：[[合规笔记]]",
      "",
    ].join("\n"),
  );
  await clickByText(page, "保存笔记", { selector: "button", exact: true });
  await waitForEditorClosed(page);
  await waitForText(page, "第四十五条");

  // 回到合规笔记，验证反链、双链跳转
  await openNoteFromSidebar(page, "合规笔记");
  await waitForText(page, "反向链接");
  await sleep(400);
  const backlinkCount = await page.evaluate(() => {
    const heading = Array.from(document.querySelectorAll("aside h3")).find((h) => (h.textContent || "").includes("反向链接"));
    const card = heading?.closest("div.rounded-card");
    return card ? Array.from(card.querySelectorAll("button")).length : -1;
  });
  check("合规笔记显示来自「个人信息保护法」的反向链接", backlinkCount >= 1, `buttons=${backlinkCount}`);
  const resolvedWiki = await page.evaluate(() => {
    const links = Array.from(document.querySelectorAll("article button[title^='[[']"));
    return links.map((el) => ({ title: el.getAttribute("title"), text: (el.textContent || "").trim() }));
  });
  check("[[个人信息保护法]] 已解析为可点击双链", resolvedWiki.some((item) => item.title === "[[个人信息保护法]]" && item.text === "个人信息保护法"), JSON.stringify(resolvedWiki));
  check("[[个人信息保护法|个保法]] 显示别名", resolvedWiki.some((item) => item.text === "个保法"), JSON.stringify(resolvedWiki));
  await clickByText(page, "个人信息保护法", { selector: "article button[title^='[[']", exact: true });
  await page.waitForFunction(() => document.querySelector("article h2")?.textContent?.includes("个人信息保护法"), { timeout: 15000 });
  await sleep(400);
  check("点击双链跳转到目标笔记", await page.evaluate(() => document.querySelector("article h2")?.textContent?.includes("个人信息保护法")));
  await screenshot(page, "note-view-wikilink-backlinks");

  // 搜索
  await fill(page, "#knowledge-search", "敏感个人信息");
  await page.waitForFunction(
    () =>
      Array.from(document.querySelectorAll("aside button")).some(
        (b) => (b.textContent || "").includes("合规笔记") && (b.textContent || "").includes("评估"),
      ),
    { timeout: 15000 },
  );
  check("全文搜索命中「合规笔记」", await page.evaluate(() => Array.from(document.querySelectorAll("aside button")).some((b) => (b.textContent || "").includes("合规笔记") && (b.textContent || "").includes("评估"))));
  await screenshot(page, "search-results");
  await clickByText(page, "合规笔记", { selector: "aside button", exact: false });
  await sleep(500);

  // 编辑：标题改名触发其他笔记中 [[旧标题]] 自动改写（先改 B，再查 A）
  await openNoteFromSidebar(page, "个人信息保护法");
  await clickByText(page, "编辑", { selector: "article button", exact: true });
  await page.waitForSelector("#knowledge-note-title", { visible: true });
  await fill(page, "#knowledge-note-title", "个人信息保护法（新版）");
  await fill(
    page,
    "#knowledge-note-content",
    [
      "# 个人信息保护法（新版）",
      "",
      "## 第四十五条",
      "",
      "个人有权向个人信息处理者查阅、复制其个人信息；处理者应当及时提供。",
      "",
      "关联：[[合规笔记]]",
      "",
    ].join("\n"),
  );
  await clickByText(page, "保存笔记", { selector: "button", exact: true });
  await waitForEditorClosed(page);
  await waitForText(page, "个人信息保护法（新版）");
  await sleep(400);
  await openNoteFromSidebar(page, "合规笔记");
  await sleep(500);
  const rewrittenLinks = await page.evaluate(() => Array.from(document.querySelectorAll("article button[title^='[[']")).map((el) => ({ title: el.getAttribute("title"), text: (el.textContent || "").trim() })));
  check("改名后其他笔记中的双链自动改写为新标题", rewrittenLinks.some((item) => item.title === "[[个人信息保护法（新版）]]"), JSON.stringify(rewrittenLinks));
  check("改写后的双链仍解析为可点击", await page.evaluate(() => Array.from(document.querySelectorAll("article button[title^='[[']")).some((el) => el.title === "[[个人信息保护法（新版）]]" && el.textContent?.trim() === "个人信息保护法（新版）")));

  // 历史版本：查看并恢复
  await openNoteFromSidebar(page, "个人信息保护法（新版）");
  await clickByText(page, "历史", { selector: "article button", exact: true });
  await page.waitForSelector("[role=dialog]", { visible: true });
  await waitForText(page, "版本历史");
  await sleep(500);
  check("历史面板列出至少一个旧版本", await page.evaluate(() => Array.from(document.querySelectorAll("[role=dialog] button")).some((b) => (b.textContent || "").trim() === "恢复此版本")));
  await clickByText(page, "查看", { selector: "[role=dialog] button", exact: true });
  await page.waitForFunction(() => document.querySelector("[role=dialog]")?.innerText.includes("个人有权向个人信息处理者查阅、复制其个人信息。"), { timeout: 15000 });
  check("历史版本可预览旧正文", await page.evaluate(() => document.querySelector("[role=dialog]")?.innerText.includes("个人有权向个人信息处理者查阅、复制其个人信息。") ?? false));
  await clickByText(page, "恢复此版本", { selector: "[role=dialog] button", exact: true });
  await page.waitForFunction(() => document.querySelectorAll("[role=dialog]").length >= 2, { timeout: 10000 });
  const confirmedRestore = await page.evaluate(() => {
    const dialogs = Array.from(document.querySelectorAll("[role=dialog]"));
    const confirmDialog = dialogs[dialogs.length - 1];
    const button = Array.from(confirmDialog.querySelectorAll("button")).find(
      (item) => (item.textContent || "").trim() === "恢复此版本",
    );
    button?.click();
    return Boolean(button);
  });
  check("恢复版本二次确认弹窗可操作", confirmedRestore);
  await page.waitForFunction(() => !Array.from(document.querySelectorAll("[role=dialog]")).some((d) => d.innerText.includes("版本历史")), { timeout: 15000 });
  await sleep(700);
  check("恢复历史版本后正文回到旧内容", await page.evaluate(() => {
    const text = document.querySelector("article")?.innerText || "";
    return text.includes("个人有权向个人信息处理者查阅、复制其个人信息。") && !text.includes("处理者应当及时提供");
  }));

  // RAG 问答（未启用模型 → 摘录式回退；引用可回到原文）
  await clickByText(page, "问知识库", { selector: "[role=tab]", exact: true });
  await page.waitForSelector("#knowledge-ask-question", { visible: true });
  await fill(page, "#knowledge-ask-question", "敏感个人信息在什么场景下需要开展个人信息保护影响评估？");
  await clickByText(page, "检索并回答", { selector: "button", exact: true });
  await page.waitForFunction(() => document.body.innerText.includes("引用来源") || document.body.innerText.includes("未找到足够依据"), { timeout: 30000 });
  const askText = await page.evaluate(() => document.querySelector("main")?.innerText || "");
  check("知识库问答返回回答或明确未找到依据", askText.includes("引用来源") || askText.includes("未找到足够依据"));
  check("摘录式回答不伪造模型结论", askText.includes("摘录式回答") || askText.includes("未调用模型"), askText.slice(0, 200));
  check("问答给出可核验引用", await page.evaluate(() => document.querySelectorAll("main ol li button").length > 0));
  await screenshot(page, "rag-ask-cloud");
  const beforeCite = await page.evaluate(() => ({ href: window.location.pathname, title: document.querySelector("article h2")?.textContent || "" }));
  await page.evaluate(() => document.querySelector("main ol li button")?.click());
  await page.waitForFunction(() => Boolean(document.querySelector("article h2")), { timeout: 15000 });
  await sleep(500);
  check("点击引用可回到来源笔记", await page.evaluate(() => Boolean(document.querySelector("article h2")?.textContent)));
  void beforeCite;

  // 关系图谱
  await clickByText(page, "关系图谱", { selector: "[role=tab]", exact: true });
  await page.waitForSelector("svg[aria-label*='知识关系图谱']", { timeout: 15000 });
  const graphStats = await page.evaluate(() => ({
    nodes: document.querySelectorAll("svg[aria-label*='知识关系图谱'] g[role=link]").length,
    edges: document.querySelectorAll("svg[aria-label*='知识关系图谱'] line").length,
    label: document.querySelector("svg[aria-label*='知识关系图谱']")?.getAttribute("aria-label") || "",
  }));
  check("关系图谱渲染节点与链接", graphStats.nodes >= 2 && graphStats.edges >= 1, JSON.stringify(graphStats));
  await screenshot(page, "graph-view");
  await page.evaluate(() => document.querySelector("svg[aria-label*='知识关系图谱'] g[role=link]")?.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  await sleep(600);

  // 本地知识库：先往 OPFS 预置一个已有 Obsidian 风格文件夹
  await page.evaluate(async (vaultName) => {
    const root = await navigator.storage.getDirectory();
    const vault = await root.getDirectoryHandle(vaultName, { create: true });
    const folder = await vault.getDirectoryHandle("法规", { create: true });
    const file = await folder.getFileHandle("个人信息保护法.md", { create: true });
    const writable = await file.createWritable();
    await writable.write(
      "---\ntags:\n  - 个保法\n  - 隐私\naliases:\n  - PIPL\n---\n# 个人信息保护法\n\n个人信息处理者应当遵循合法、正当、必要和诚信原则，不得通过误导、欺诈、胁迫等方式处理个人信息。\n\n## 第四十五条\n\n个人有权向个人信息处理者查阅、复制其个人信息。\n\n关联：[[本地笔记]]\n",
    );
    await writable.close();
  }, VAULT_NAME);

  const knowledgeRequests = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/v1/knowledge")) knowledgeRequests.push(request.url());
  });

  await clickByText(page, "新建知识库", { selector: "button", exact: true });
  await page.waitForSelector("#knowledge-kb-name", { visible: true });
  await fill(page, "#knowledge-kb-name", LOCAL_KB);
  await fill(page, "#knowledge-kb-description", "E2E：不随账号转移的本地文件夹");
  await clickRadioByLabel(page, "不随账号转移");
  await clickByText(page, "选择文件夹并创建", { selector: "button", exact: true, within: "[role=dialog]" });
  await page.waitForFunction(() => !document.querySelector('[role=dialog]'), { timeout: 20000 });
  await waitForText(page, LOCAL_KB);
  await sleep(900);
  check("本地知识库创建成功并选中", await page.evaluate((name) => document.body.innerText.includes(name) && document.body.innerText.includes("仅本机"), LOCAL_KB));
  check("已有 Obsidian 文件夹中的 Markdown 被扫描为笔记", await page.evaluate(() => Array.from(document.querySelectorAll("aside button")).some((b) => (b.textContent || "").includes("个人信息保护法"))));
  check("本地知识库读取已有 frontmatter 标签", await page.evaluate(() => document.body.innerText.includes("#个保法") && document.body.innerText.includes("#隐私")));
  await openNoteFromSidebar(page, "个人信息保护法");
  await sleep(400);
  check("本地已有笔记可阅读", await page.evaluate(() => (document.querySelector("article")?.innerText || "").includes("第四十五条")));
  await screenshot(page, "note-view-local");

  // 在本地知识库新建笔记 → 直接写入本地 .md
  await clickByText(page, "新建笔记", { selector: "button", exact: true });
  await page.waitForSelector("#knowledge-note-title", { visible: true });
  await fill(page, "#knowledge-note-title", "本地笔记");
  await fill(page, "#knowledge-note-folder", "工作");
  await fill(page, "#knowledge-note-tags", "本地, 内训");
  await fill(page, "#knowledge-note-aliases", "LocalNote");
  await fill(
    page,
    "#knowledge-note-content",
    ["# 本地笔记", "", "## 要点", "", "本地知识库的内容只保存在用户选择的文件夹中，不随账号同步。", "", "关联：[[个人信息保护法]]", ""].join("\n"),
  );
  await clickByText(page, "保存笔记", { selector: "button", exact: true });
  await waitForEditorClosed(page);
  await waitForText(page, "本地笔记");
  await sleep(500);
  const localFile = await readOpfsFile(page, "工作/本地笔记.md");
  check("本地笔记写入 .md 文件并包含 YAML frontmatter", localFile.startsWith("---\n") && localFile.includes("tags:") && localFile.includes("本地") && localFile.includes("[[个人信息保护法]]"), localFile.slice(0, 200));
  check("本地笔记 frontmatter 含别名", localFile.includes("aliases:") && localFile.includes("LocalNote"), localFile.slice(0, 260));
  check("本地笔记阅读视图显示", await page.evaluate(() => (document.querySelector("article")?.innerText || "").includes("不随账号同步")));
  await openNoteFromSidebar(page, "个人信息保护法");
  await sleep(500);
  check("本地已有笔记出现来自新建笔记的反链", await page.evaluate(() => {
    const heading = Array.from(document.querySelectorAll("aside h3")).find((h) => (h.textContent || "").includes("反向链接"));
    return Boolean(heading?.closest("div.rounded-card")?.innerText.includes("本地笔记"));
  }));

  // 本地问答：本机检索、摘录式、不发云端请求
  const requestCountBeforeLocalAsk = knowledgeRequests.length;
  await clickByText(page, "问知识库", { selector: "[role=tab]", exact: true });
  await page.waitForSelector("#knowledge-ask-question", { visible: true });
  check("本地问答显示隐私边界说明", await page.evaluate(() => (document.querySelector("main")?.innerText || "").includes("内容不会上传服务器")));
  await fill(page, "#knowledge-ask-question", "本地知识库的内容保存在哪里？");
  await clickByText(page, "检索并回答", { selector: "button", exact: true });
  await page.waitForFunction(() => document.body.innerText.includes("引用来源") || document.body.innerText.includes("未找到足够依据"), { timeout: 20000 });
  const localAskText = await page.evaluate(() => document.querySelector("main")?.innerText || "");
  check("本地问答返回本机检索结果", localAskText.includes("引用来源") && localAskText.includes("本机检索"), localAskText.slice(0, 200));
  check("本地问答不调用云端知识库接口", knowledgeRequests.length === requestCountBeforeLocalAsk, `new=${knowledgeRequests.slice(requestCountBeforeLocalAsk).join(",")}`);
  await screenshot(page, "rag-ask-local");

  // 刷新后本地文件夹登记与笔记仍在
  await page.reload({ waitUntil: "networkidle2", timeout: 30000 });
  await waitForText(page, "知识库");
  await sleep(900);
  const localVisibleAfterReload = await page.evaluate((name) => document.body.innerText.includes(name), LOCAL_KB);
  check("刷新后本地知识库登记仍在", localVisibleAfterReload);
  if (localVisibleAfterReload) {
    const needsAuth = await page.evaluate(() => document.body.innerText.includes("本地知识库需要重新授权文件夹"));
    if (needsAuth) {
      await clickByText(page, "重新授权文件夹", { selector: "button", exact: true });
      await sleep(1200);
    }
    await sleep(600);
    const localRow = await page.evaluate((name) => {
      const buttons = Array.from(document.querySelectorAll("aside button"));
      const target = buttons.find((button) => (button.textContent || "").includes(name));
      if (!target) return false;
      target.click();
      return true;
    }, LOCAL_KB);
    check("刷新后仍可选中本地知识库", localRow);
    await sleep(900);
    check("刷新后本地笔记仍可读取", await page.evaluate(() => Array.from(document.querySelectorAll("aside button")).some((b) => (b.textContent || "").includes("个人信息保护法"))));
  }

  // 响应式验收（云端笔记视图：含侧栏、三栏上下文、正文）
  // 切回云端知识库
  await page.evaluate((name) => {
    const target = Array.from(document.querySelectorAll("aside button")).find((button) => (button.textContent || "").includes(name));
    target?.click();
  }, CLOUD_KB);
  await sleep(800);
  await openNoteFromSidebar(page, "合规笔记");
  await sleep(500);
  await measureOverflow(page, "knowledge-notes");
  await page.setViewport({ width: 1440, height: 960 });
  await screenshot(page, "cloud-note-1440");

  // 退出并重新登录：云端知识库随账号回来；本地登记也按账号显示
  await page.evaluate(async (apiOrigin) => {
    await fetch(`${apiOrigin}/api/v1/auth/logout`, { method: "POST", credentials: "include" }).catch(() => undefined);
    window.localStorage.removeItem("idca.user");
  }, API_ORIGIN);
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle2", timeout: 30000 });
  await sleep(800);
  await fill(page, "#email", EMAIL);
  await fill(page, "#password", PASSWORD);
  await page.click("button[type=submit]");
  await page.waitForFunction(() => window.location.pathname !== "/login", { timeout: 25000 });
  await sleep(800);
  await openKnowledge(page);
  await sleep(1000);
  check("重新登录后云端知识库仍可见（随账号）", await page.evaluate((name) => document.body.innerText.includes(name), CLOUD_KB));
  const cloudRow = await page.evaluate((name) => {
    const target = Array.from(document.querySelectorAll("aside button")).find((button) => (button.textContent || "").includes(name));
    if (!target) return false;
    target.click();
    return true;
  }, CLOUD_KB);
  check("重新登录后可选中云端知识库", cloudRow);
  await sleep(900);
  // 恢复的是改名前的 v1：标题也随版本恢复为「个人信息保护法」，其他笔记中的双链会同步改回。
  await openNoteFromSidebar(page, "个人信息保护法");
  await sleep(500);
  check("重新登录后可读取云端笔记内容", await page.evaluate(() => (document.querySelector("article")?.innerText || "").includes("第四十五条")));

  // 清理 E2E 数据（通过界面删除；同时验证两种删除语义）
  await clickByText(page, "删除知识库", { selector: "button", exact: true });
  await page.waitForSelector("[role=dialog]", { visible: true });
  await clickByText(page, "删除知识库", { selector: "[role=dialog] button", exact: true });
  await page.waitForFunction(() => !document.querySelector("[role=dialog]"), { timeout: 15000 });
  await sleep(800);
  check("云端知识库已删除并回到空态/其它库", await page.evaluate((name) => !document.body.innerText.includes(name), CLOUD_KB));

  // 本地知识库清理（移除登记，不删文件）
  const localRow2 = await page.evaluate((name) => {
    const target = Array.from(document.querySelectorAll("aside button")).find((button) => (button.textContent || "").includes(name));
    if (!target) return false;
    target.click();
    return true;
  }, LOCAL_KB);
  if (localRow2) {
    await sleep(700);
    await clickByText(page, "删除知识库", { selector: "button", exact: true });
    await page.waitForSelector("[role=dialog]", { visible: true });
    const dialogText = await page.evaluate(() => document.querySelector("[role=dialog]")?.innerText || "");
    check("移除本地知识库的确认文案说明不会删除本地文件", dialogText.includes("不会删除") && dialogText.includes("Markdown"));
    await clickByText(page, "移除登记", { selector: "[role=dialog] button", exact: true });
    await page.waitForFunction(() => !document.querySelector("[role=dialog]"), { timeout: 15000 });
    await sleep(500);
    const stillThere = await readOpfsFile(page, "工作/本地笔记.md");
    check("移除本地知识库登记后本地 Markdown 文件仍保留", stillThere.includes("不随账号同步"));
  }

  await screenshot(page, "final-state");
  check("浏览器控制台无未处理错误", errors.length === 0, errors.slice(0, 5).join(" | "));
  check(
    "401 仅来自登录页既有的会话探测",
    unauthorizedUrls.every((url) => /\/api\/v1\/auth\/(me|refresh)$/.test(url)),
    unauthorizedUrls.join(", "),
  );
} catch (error) {
  errors.push(`test: ${error instanceof Error ? error.stack || error.message : String(error)}`);
  console.error(error);
} finally {
  await browser.close();
}

const passed = results.filter((item) => item.ok).length;
const failed = results.filter((item) => !item.ok).length;
console.log(`\n知识库 E2E：${passed} 通过 / ${failed} 失败 / ${results.length} 项；错误 ${errors.length} 条`);
if (errors.length > 0) console.log(errors.join("\n"));
await fs.writeFile(
  path.join(OUT, "result.json"),
  JSON.stringify({ base: BASE, cloudKb: CLOUD_KB, localKb: LOCAL_KB, results, errors, unauthorizedUrls, passed, failed }, null, 2),
);
process.exit(errors.length > 0 || failed > 0 ? 1 : 0);
