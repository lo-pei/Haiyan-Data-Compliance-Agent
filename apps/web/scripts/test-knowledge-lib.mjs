// 知识库纯库 / 本地适配层自测（无需浏览器、无第三方依赖）。
// 运行：cd apps/web && node scripts/test-knowledge-lib.mjs
// 做法：用项目自带 typescript 把 knowledge.ts / knowledgeLocal.ts 转译为 CJS 到系统临时目录，
// 再用内存 fake 的 File System Access 句柄 + IndexedDB 验证本地适配层。

import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(__dirname, "..");
const require = createRequire(import.meta.url);
const ts = require(path.join(webRoot, "node_modules", "typescript"));
const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "idca-knowledge-lib-"));

/* -------------------------------------------------------------------------- */
/*              网络哨兵：必须在加载被测模块之前安装（CR-20261227-002）          */
/* -------------------------------------------------------------------------- */
// 本地适配层的“不联网”要覆盖模块加载期，且不能只看 fetch：
// XHR / WebSocket / navigator.sendBeacon 同样拦截。哨兵全程保留，
// 任何用例误触网络都会立刻抛错并记录。
const networkSentinel = { calls: [] };
function hitNetwork(name, detail) {
  networkSentinel.calls.push(detail ? `${name} ${detail}` : name);
  throw new Error(`本地模式不应发起网络请求（命中 ${name}）`);
}
globalThis.fetch = async () => hitNetwork("fetch");
globalThis.XMLHttpRequest = class {
  constructor() {
    hitNetwork("XMLHttpRequest");
  }
};
globalThis.WebSocket = class {
  constructor(url) {
    hitNetwork("WebSocket", String(url));
  }
};
if (globalThis.navigator) {
  try {
    Object.defineProperty(globalThis.navigator, "sendBeacon", {
      configurable: true,
      writable: true,
      value: (url) => hitNetwork("sendBeacon", String(url)),
    });
  } catch {
    // navigator 只读时无法安装哨兵；fetch/XHR/WebSocket 仍受控
  }
}

function typeCheckSources() {
  const tsconfigPath = path.join(webRoot, "tsconfig.json");
  const configFile = ts.readConfigFile(tsconfigPath, ts.sys.readFile);
  if (configFile.error) {
    throw new Error(ts.flattenDiagnosticMessageText(configFile.error.messageText, "\n"));
  }
  const parsed = ts.parseJsonConfigFileContent(configFile.config, ts.sys, webRoot);
  if (parsed.errors.length > 0) {
    const detail = parsed.errors
      .map((diagnostic) => ts.flattenDiagnosticMessageText(diagnostic.messageText, "\n"))
      .join("\n");
    throw new Error(`读取 tsconfig.json 失败：\n${detail}`);
  }
  const rootNames = ["knowledge.ts", "knowledgeLocal.ts"].map((file) =>
    path.join(webRoot, "src", "lib", file),
  );
  const program = ts.createProgram(rootNames, {
    ...parsed.options,
    noEmit: true,
    incremental: false,
  });
  const diagnostics = ts.getPreEmitDiagnostics(program);
  if (diagnostics.length === 0) return;
  const detail = diagnostics
    .map((diagnostic) => {
      const message = ts.flattenDiagnosticMessageText(diagnostic.messageText, "\n");
      if (diagnostic.file && diagnostic.start !== undefined) {
        const { line, character } = diagnostic.file.getLineAndCharacterOfPosition(diagnostic.start);
        return `${path.relative(webRoot, diagnostic.file.fileName)}:${line + 1}:${character + 1} ${message}`;
      }
      return message;
    })
    .join("\n");
  throw new Error(`knowledge.ts / knowledgeLocal.ts 类型检查失败：\n${detail}`);
}

function compileToTmp(name) {
  const source = fs.readFileSync(path.join(webRoot, "src", "lib", `${name}.ts`), "utf8");
  const output = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
      esModuleInterop: true,
      isolatedModules: true,
    },
    fileName: `${name}.ts`,
  });
  fs.writeFileSync(path.join(tmpDir, `${name}.js`), output.outputText, "utf8");
}

// 先做类型检查（transpileModule + isolatedModules 只转译不检查类型，无法发现类型回归）
typeCheckSources();
compileToTmp("knowledge");
compileToTmp("knowledgeLocal");
const K = require(path.join(tmpDir, "knowledge.js"));
const L = require(path.join(tmpDir, "knowledgeLocal.js"));

/* -------------------------------------------------------------------------- */
/*                                 测试框架                                    */
/* -------------------------------------------------------------------------- */

let passed = 0;
const failures = [];
const tests = [];
function test(name, fn) {
  tests.push({ name, fn });
}
function check(condition, message) {
  if (!condition) throw new Error(message || "断言失败");
}

/* -------------------------------------------------------------------------- */
/*                     Fake File System Access 句柄（可注入 window）            */
/* -------------------------------------------------------------------------- */

function domError(name, message) {
  const error = new Error(message || name);
  error.name = name;
  return error;
}

function createFakeFs(clockStart = 1700000000000) {
  let clock = clockStart;
  const tick = () => {
    clock += 1000;
    return clock;
  };

  class FileHandle {
    constructor(dir, name) {
      this.kind = "file";
      this.name = name;
      this._dir = dir;
    }
    async getFile() {
      const node = this._dir._children.get(this.name);
      if (!node || node.type !== "file") throw domError("NotFoundError", `file ${this.name}`);
      const content = node.content;
      return {
        name: this.name,
        lastModified: node.mtime,
        size: Buffer.byteLength(content, "utf8"),
        text: async () => content,
      };
    }
    async createWritable() {
      const dir = this._dir;
      const name = this.name;
      let buffer = "";
      let closed = false;
      return {
        write: async (data) => {
          if (typeof data === "string") {
            buffer += data;
          } else if (data instanceof Blob) {
            buffer += await data.text();
          } else if (data instanceof ArrayBuffer) {
            buffer += Buffer.from(data).toString("utf8");
          } else if (ArrayBuffer.isView(data)) {
            buffer += Buffer.from(data.buffer, data.byteOffset, data.byteLength).toString("utf8");
          } else {
            throw new TypeError(`Fake FileSystemWritableFileStream.write 不支持的数据类型：${typeof data}`);
          }
        },
        close: async () => {
          if (closed) return;
          closed = true;
          dir._children.set(name, { type: "file", content: buffer, mtime: tick() });
        },
        abort: async () => {
          closed = true;
        },
      };
    }
  }

  class Dir {
    constructor(name) {
      this.kind = "directory";
      this.name = name;
      this._children = new Map();
      this.permission = "granted";
      this.requestResult = null;
      this.requestThrows = null;
    }
    async queryPermission() {
      return this.permission;
    }
    async requestPermission() {
      if (this.requestThrows) throw this.requestThrows;
      if (this.requestResult) {
        this.permission = this.requestResult;
        return this.requestResult;
      }
      return this.permission;
    }
    async getDirectoryHandle(name, options = {}) {
      const node = this._children.get(name);
      if (node) {
        if (node.type !== "dir") throw domError("TypeMismatchError", `not a directory: ${name}`);
        return node.handle;
      }
      if (!options.create) throw domError("NotFoundError", `dir ${name}`);
      const child = new Dir(name);
      this._children.set(name, { type: "dir", handle: child });
      return child;
    }
    async getFileHandle(name, options = {}) {
      const node = this._children.get(name);
      if (node) {
        if (node.type !== "file") throw domError("TypeMismatchError", `not a file: ${name}`);
        return new FileHandle(this, name);
      }
      if (!options.create) throw domError("NotFoundError", `file ${name}`);
      this._children.set(name, { type: "file", content: "", mtime: tick() });
      return new FileHandle(this, name);
    }
    async removeEntry(name) {
      if (!this._children.has(name)) throw domError("NotFoundError", `entry ${name}`);
      this._children.delete(name);
    }
    async *entries() {
      for (const [name, node] of Array.from(this._children.entries())) {
        yield [name, node.type === "dir" ? node.handle : new FileHandle(this, name)];
      }
    }
  }

  function ensureDir(root, rel) {
    let dir = root;
    for (const segment of String(rel || "").split("/").filter(Boolean)) {
      const node = dir._children.get(segment);
      if (node) {
        if (node.type !== "dir") throw new Error(`not a dir: ${segment}`);
        dir = node.handle;
      } else {
        const child = new Dir(segment);
        dir._children.set(segment, { type: "dir", handle: child });
        dir = child;
      }
    }
    return dir;
  }

  function write(root, rel, content, mtime) {
    const clean = rel.replace(/\\/g, "/");
    const slash = clean.lastIndexOf("/");
    const dir = ensureDir(root, slash >= 0 ? clean.slice(0, slash) : "");
    const name = slash >= 0 ? clean.slice(slash + 1) : clean;
    dir._children.set(name, { type: "file", content, mtime: mtime ?? tick() });
  }

  function read(root, rel) {
    const clean = rel.replace(/\\/g, "/");
    const slash = clean.lastIndexOf("/");
    const dir = slash >= 0 ? ensureDir(root, clean.slice(0, slash)) : root;
    const node = dir._children.get(slash >= 0 ? clean.slice(slash + 1) : clean);
    return node && node.type === "file" ? node.content : undefined;
  }

  function exists(root, rel) {
    return read(root, rel) !== undefined;
  }

  function createRoot(name = "测试知识库") {
    return new Dir(name);
  }

  return { createRoot, write, read, exists, ensureDir, tick, Dir, FileHandle };
}

/* -------------------------------------------------------------------------- */
/*                        Fake IndexedDB（仅覆盖本库所用 API）                  */
/* -------------------------------------------------------------------------- */

function createFakeIndexedDB() {
  const databases = new Map();

  // 模拟 IndexedDB 的结构化克隆：数组/普通对象深拷贝，FileSystemHandle 等宿主对象按引用保留
  function cloneRecord(value, seen = new WeakMap()) {
    if (value === null || typeof value !== "object") return value;
    if (seen.has(value)) return seen.get(value);
    if (Array.isArray(value)) {
      const copy = [];
      seen.set(value, copy);
      for (const item of value) copy.push(cloneRecord(item, seen));
      return copy;
    }
    const proto = Object.getPrototypeOf(value);
    if (proto !== Object.prototype && proto !== null) return value;
    const copy = {};
    seen.set(value, copy);
    for (const [key, nested] of Object.entries(value)) copy[key] = cloneRecord(nested, seen);
    return copy;
  }

  function makeRequest(exec) {
    const request = { result: undefined, error: null, onsuccess: null, onerror: null };
    queueMicrotask(() => {
      let result;
      try {
        result = exec();
      } catch (error) {
        request.error = error;
        if (typeof request.onerror === "function") request.onerror({ target: request });
        return;
      }
      request.result = result;
      // onsuccess 属于被测代码回调，异常不转成请求失败，直接暴露为未捕获错误
      if (typeof request.onsuccess === "function") request.onsuccess({ target: request });
    });
    return request;
  }

  function makeStore(store) {
    return {
      get(key) {
        return makeRequest(() => {
          const value = store.data.get(key);
          return value === undefined ? undefined : cloneRecord(value);
        });
      },
      getAll() {
        return makeRequest(() => Array.from(store.data.values()).map((value) => cloneRecord(value)));
      },
      put(value) {
        return makeRequest(() => {
          store.data.set(value[store.keyPath], cloneRecord(value));
          return value[store.keyPath];
        });
      },
      delete(key) {
        return makeRequest(() => {
          store.data.delete(key);
          return undefined;
        });
      },
    };
  }

  class FakeDb {
    constructor(name, version) {
      this.name = name;
      this.version = version;
      this._stores = new Map();
      this.onversionchange = null;
      const stores = this._stores;
      this.objectStoreNames = {
        contains: (storeName) => stores.has(storeName),
        get length() {
          return stores.size;
        },
        item: (index) => Array.from(stores.keys())[index] ?? null,
      };
    }
    createObjectStore(name, options = {}) {
      const store = { keyPath: options.keyPath || "id", data: new Map() };
      this._stores.set(name, store);
      return store;
    }
    close() {
      // 关闭语义由测试调用方自行断言，这里无需记录计数
    }
    transaction(storeName, mode) {
      const store = this._stores.get(storeName);
      if (!store) throw new Error(`object store not found: ${storeName}`);
      return {
        mode,
        objectStore(name) {
          if (name !== storeName) throw new Error(`store mismatch: ${name}`);
          return makeStore(store);
        },
      };
    }
  }

  const idb = {
    open(name, version = 1) {
      const request = {
        result: undefined,
        error: null,
        onsuccess: null,
        onerror: null,
        onupgradeneeded: null,
        onblocked: null,
      };
      queueMicrotask(() => {
        let db = databases.get(name);
        const oldVersion = db ? db.version : 0;
        if (db && version < db.version) {
          request.error = domError("VersionError", `版本 ${version} 低于当前版本 ${db.version}`);
          if (typeof request.onerror === "function") request.onerror({ target: request });
          return;
        }
        let upgrade = false;
        if (!db) {
          db = new FakeDb(name, version);
          databases.set(name, db);
          upgrade = true;
        } else if (version > db.version) {
          db.version = version;
          upgrade = true;
        }
        request.result = db;
        if (upgrade && typeof request.onupgradeneeded === "function") {
          request.onupgradeneeded({ target: request, oldVersion, newVersion: version });
        }
        if (typeof request.onsuccess === "function") request.onsuccess({ target: request });
      });
      return request;
    },
  };
  return { idb, databases };
}

/* -------------------------------------------------------------------------- */
/*                              注入 window / indexedDB                        */
/* -------------------------------------------------------------------------- */

// 本地适配层测试共享可变 fixture：一个 fake IndexedDB、一个 window.showDirectoryPicker、一个预置 vaultRoot。
// 审核 medium #42 指出这些状态被所有本地用例共享，任一用例中途失败会污染后续用例；因此这里集中提供安装/重置入口，
// 运行器在用例失败后调用 rebuildLocalFixture() 把 fixture 恢复到基线，失败不再级联。
const pickerState = { root: null, mode: "ok", calls: [] };

function installFakeIndexedDb() {
  globalThis.indexedDB = createFakeIndexedDB().idb;
}

function installFakeWindow() {
  globalThis.window = {
    showDirectoryPicker: async (options) => {
      pickerState.calls.push(options);
      if (pickerState.mode === "abort") throw domError("AbortError", "user cancelled");
      if (pickerState.mode === "notallowed") throw domError("NotAllowedError", "not allowed");
      return pickerState.root;
    },
  };
}

function resetPickerState() {
  pickerState.root = null;
  pickerState.mode = "ok";
  pickerState.calls.length = 0;
}

installFakeIndexedDb();
installFakeWindow();

async function expectLocalError(promise, code) {
  let caught = null;
  try {
    await promise;
  } catch (error) {
    caught = error;
  }
  check(caught, `应抛出 LocalKnowledgeError(${code})，但成功返回`);
  check(caught instanceof L.LocalKnowledgeError, `应抛出 LocalKnowledgeError，实际为 ${caught && caught.name}: ${caught && caught.message}`);
  check(caught.code === code, `错误码应为 ${code}，实际为 ${caught.code}（${caught.message}）`);
  return caught;
}

/* ========================================================================== */
/*                                knowledge.ts 测试                            */
/* ========================================================================== */

test("常量与类型约定", () => {
  assert.equal(K.MAX_TITLE_CHARS, 120);
  assert.equal(K.MAX_FOLDER_CHARS, 200);
  assert.equal(K.MAX_TAGS, 20);
  assert.equal(K.MAX_TAG_CHARS, 40);
  assert.equal(K.MAX_ALIASES, 10);
  assert.equal(K.MAX_ALIAS_CHARS, 80);
  assert.equal(K.MAX_NOTE_CHARS, 200000);
  assert.equal(K.CHUNK_TARGET_CHARS, 500);
  assert.equal(K.CHUNK_MAX_CHARS, 800);
  assert.equal(K.CHUNK_OVERLAP_CHARS, 75);
  assert.equal(K.LOCAL_ID_PREFIX, "local:");
  assert.equal(K.isLocalKnowledgeId("local:abc"), true);
  assert.equal(K.isLocalKnowledgeId("abc"), false);
});

test("normalizeTitle / validateTitle", () => {
  assert.equal(K.normalizeTitle("  数据安全规范..  "), "数据安全规范");
  assert.equal(K.normalizeTitle("a. . . "), "a");
  assert.deepEqual(K.validateTitle("  数据安全规范. "), { ok: true, value: "数据安全规范" });
  assert.equal(K.validateTitle("").ok, false);
  assert.equal(K.validateTitle("   ...").ok, false);
  assert.equal(K.validateTitle(".").ok, false);
  assert.equal(K.validateTitle("..").ok, false);
  assert.equal(K.validateTitle("a/b").ok, false);
  assert.equal(K.validateTitle('a\\b:c*d?e"f<g>h|i').ok, false);
  assert.equal(K.validateTitle("带\n换行").ok, false);
  assert.equal(K.validateTitle("a".repeat(120)).ok, true);
  assert.equal(K.validateTitle("a".repeat(121)).ok, false);
  assert.equal(K.validateTitle("中文标题（2026）").ok, true);
});

test("validateFolder / 路径工具", () => {
  assert.deepEqual(K.validateFolder(""), { ok: true, value: "" });
  assert.deepEqual(K.validateFolder(undefined), { ok: true, value: "" });
  assert.deepEqual(K.validateFolder("\\合规\\制度\\"), { ok: true, value: "合规/制度" });
  assert.deepEqual(K.validateFolder("  a//b/  "), { ok: true, value: "a/b" });
  assert.equal(K.validateFolder("a/../b").ok, false);
  assert.equal(K.validateFolder("a/./b").ok, false);
  assert.equal(K.validateFolder("a/b/c/d/e/f/g").ok, false);
  assert.equal(K.validateFolder("a/b/c/d/e/f").ok, true);
  assert.equal(K.validateFolder("a".repeat(61)).ok, false);
  assert.equal(K.validateFolder(Array.from({ length: 5 }, () => "a".repeat(50)).join("/")).ok, false);
  assert.equal(K.validateFolder("a:b").ok, false);
  assert.equal(K.validateFolder("a\nb").ok, false);

  assert.equal(K.sanitizeFilename("合规/制度:笔记*?.md"), "合规-制度-笔记--.md");
  assert.equal(K.sanitizeFilename("   "), "未命名笔记");
  assert.equal(K.sanitizeFilename("..."), "未命名笔记");
  assert.equal(K.sanitizeFilename("标题... "), "标题");
  assert.ok(K.sanitizeFilename("长".repeat(200)).length <= 120);
  assert.equal(K.titleToRelativePath("数据安全", "合规/制度"), "合规/制度/数据安全.md");
  assert.equal(K.titleToRelativePath("数据安全"), "数据安全.md");
  assert.equal(K.relativePathToTitle("合规/制度/数据安全.md"), "数据安全");
  assert.equal(K.relativePathToTitle("C:\\notes\\数据安全.markdown"), "数据安全");
  assert.deepEqual(K.splitFolderAndTitle("合规/制度/数据安全.md"), { folder: "合规/制度", title: "数据安全" });
  assert.deepEqual(K.splitFolderAndTitle("数据安全.md"), { folder: "", title: "数据安全" });
  assert.equal(K.joinFolder("合规/", "数据安全.md"), "合规/数据安全.md");
  assert.equal(K.joinFolder("", "数据安全.md"), "数据安全.md");
  assert.equal(K.formatFolderLabel(""), "根目录");
  assert.equal(K.formatFolderLabel("合规/制度"), "合规/制度");
});

test("parseFrontmatter：无 frontmatter / CRLF / 行内数组 / 块列表 / extra 保留", () => {
  const plain = K.parseFrontmatter("正文\n第二行");
  assert.equal(plain.content, "正文\n第二行");
  assert.deepEqual(plain.tags, []);
  assert.deepEqual(plain.aliases, []);
  assert.equal(plain.extraFrontmatter, "");
  assert.equal(plain.title, undefined);

  const crlf = K.parseFrontmatter(
    "---\r\ntitle: 数据安全\ntags: [合规, 数据安全]\r\naliases: 数安, 安全规范\r\ncustom: 值\r\n---\r\n# 标题\r\n正文\r\n",
  );
  assert.equal(crlf.title, "数据安全");
  assert.deepEqual(crlf.tags, ["合规", "数据安全"]);
  assert.deepEqual(crlf.aliases, ["数安", "安全规范"]);
  assert.equal(crlf.extraFrontmatter, "custom: 值");
  assert.equal(crlf.content, "# 标题\r\n正文\r\n");

  const block = K.parseFrontmatter(
    "---\ntags:\n  - 合规\n  - 数据安全\naliases:\n  - 个保法\n  - 个人信息保护法\nowner: 法务部\ncssclasses:\n  - wide\n---\n正文",
  );
  assert.deepEqual(block.tags, ["合规", "数据安全"]);
  assert.deepEqual(block.aliases, ["个保法", "个人信息保护法"]);
  assert.equal(block.extraFrontmatter, "owner: 法务部\ncssclasses:\n  - wide");
  assert.equal(block.content, "正文");

  const noClose = K.parseFrontmatter("---\ntags: [a]\n正文");
  assert.equal(noClose.content, "---\ntags: [a]\n正文");
  assert.deepEqual(noClose.tags, []);

  const bom = K.parseFrontmatter("\uFEFF---\ntags: [x]\n---\n内容");
  assert.deepEqual(bom.tags, ["x"]);
  assert.equal(bom.content, "内容");

  // 逗号字符串 / 中文逗号 / 引号
  const comma = K.parseFrontmatter("---\ntags: 合规，数据安全, \"含,逗号\"\naliases: '别名A', 别名B\n---\n");
  assert.deepEqual(comma.tags, ["合规", "数据安全", "含,逗号"]);
  assert.deepEqual(comma.aliases, ["别名A", "别名B"]);

  // 空 frontmatter
  const empty = K.parseFrontmatter("---\n---\n正文");
  assert.equal(empty.content, "正文");
  assert.deepEqual(empty.tags, []);
});

test("composeMarkdownFile 与 parseFrontmatter 往返", () => {
  const bare = K.composeMarkdownFile({ content: "只有正文", title: "不应写入", folder: "x" });
  assert.equal(bare, "只有正文\n");
  check(!bare.includes("---"), "无 tags/aliases/extra 时不应写 frontmatter");
  check(!bare.includes("title:"), "不应写 title");

  const composed = K.composeMarkdownFile({
    content: "正文第一行\r\n第二行",
    tags: ["合规", "数据安全", "含: 冒号", "2026"],
    aliases: ["个保法", "A # B", "-别名"],
    extraFrontmatter: "created: 2026-01-01\ncssclasses:\n  - wide",
  });
  check(composed.startsWith("---\n"), "应写 frontmatter");
  check(composed.includes("tags:\n  - 合规\n  - 数据安全\n"), "块列表 tags");
  check(composed.includes("aliases:\n  - 个保法\n"), "块列表 aliases");
  check(composed.endsWith("\n"), "末尾确保换行");
  check(!composed.includes("\r"), "统一 LF");
  check(!composed.includes("title:"), "不写 title");
  const parsed = K.parseFrontmatter(composed);
  assert.deepEqual(parsed.tags, ["合规", "数据安全", "含: 冒号", "2026"]);
  assert.deepEqual(parsed.aliases, ["个保法", "A # B", "-别名"]);
  assert.equal(parsed.extraFrontmatter, "created: 2026-01-01\ncssclasses:\n  - wide");
  assert.equal(parsed.content, "正文第一行\n第二行\n");

  // 再次 compose 稳定
  const again = K.composeMarkdownFile({
    content: parsed.content,
    tags: parsed.tags,
    aliases: parsed.aliases,
    extraFrontmatter: parsed.extraFrontmatter,
  });
  assert.equal(again, composed);
});

test("parseImportedMarkdown / parseImportedFiles", () => {
  const item = K.parseImportedMarkdown(
    "C:\\docs\\合规\\数据安全.md",
    "---\ntitle: 旧标题\ntags: [数据安全]\naliases:\n  - 数安\n---\n# 正文\n内容",
  );
  assert.equal(item.title, "数据安全");
  assert.equal(item.folder, "docs/合规", "Windows 盘符去掉后保留相对目录");
  assert.deepEqual(item.tags, ["数据安全"]);
  assert.deepEqual(item.aliases, ["数安"]);
  assert.equal(item.extra_frontmatter, "");
  assert.equal(item.content, "# 正文\n内容");

  const override = K.parseImportedMarkdown("a/b/标题.txt", "纯文本 **内容**", "指定/目录");
  assert.equal(override.title, "标题");
  assert.equal(override.folder, "指定/目录");
  assert.equal(override.content, "纯文本 **内容**");
  assert.deepEqual(override.tags, []);

  assert.equal(K.parseImportedMarkdown("a/b/标题...md", "x").title, "标题");
  assert.equal(K.parseImportedMarkdown("坏:名字?.md", "x").title, "未命名笔记");
  assert.equal(K.parseImportedMarkdown(".md", "x").title, "未命名笔记");

  const parsed = K.parseImportedFiles([
    { name: "a.md", webkitRelativePath: "Vault/合规/a.md", text: "[[b]]" },
    { name: "b.markdown", webkitRelativePath: "Vault/b.markdown", text: "B" },
    { name: "c.txt", webkitRelativePath: "Vault/sub/c.txt", text: "C" },
    { name: "d.pdf", webkitRelativePath: "Vault/d.pdf", text: "D" },
    { name: "e.md", webkitRelativePath: "", text: "E" },
  ]);
  assert.equal(parsed.length, 4);
  assert.deepEqual(parsed.map((x) => x.title), ["a", "b", "c", "e"]);
  assert.deepEqual(parsed.map((x) => x.folder), ["Vault/合规", "Vault", "Vault/sub", ""]);

  const stripped = K.parseImportedFiles(
    [
      { name: "a.md", webkitRelativePath: "Vault/合规/a.md", text: "A" },
      { name: "b.md", webkitRelativePath: "Vault/b.md", text: "B" },
    ],
    { stripRootFolder: true },
  );
  assert.deepEqual(stripped.map((x) => x.folder), ["合规", ""]);

  // 不传 opts 默认保留相对目录
  const kept = K.parseImportedFiles([{ name: "a.md", webkitRelativePath: "Vault/sub/a.md", text: "A" }]);
  assert.equal(kept[0].folder, "Vault/sub");
});

test("wikilink：extractWikiLinks / resolveLinks", () => {
  const text = [
    "见 [[数据安全]]、[[个保法|个人信息保护法]]、[[合规手册#第三章|第三章 要求]]、[[访问控制#最小必要]]。",
    "重复 [[数据安全]] 与 [[ 数据安全 ]]；`[[行内代码]]` 与 ``[[双反引号]]`` 不算；",
    "```md",
    "[[围栏代码]]",
    "```",
    "~~~",
    "[[波浪围栏]]",
    "~~~",
    "[[   ]] 与 [[#仅标题]] 忽略",
  ].join("\n");
  assert.deepEqual(K.extractWikiLinks(text), ["数据安全", "个保法", "合规手册", "访问控制"]);
  assert.deepEqual(K.extractWikiLinks(""), []);
  assert.deepEqual(K.scanWikiLinks("[[ A # H | B ]]").map((o) => [o.target, o.heading, o.alias]), [["A", "H", "B"]]);

  const notes = [
    { id: "n1", title: "数据安全", aliases: ["数安"] },
    { id: "n2", title: "个保法", aliases: ["个人信息保护法"] },
    { id: "n3", title: "合规手册", aliases: [] },
  ];
  const links = K.resolveLinks("[[数据安全]] [[个保法|PIPL]] [[数安]] [[合规手册#要求]] [[不存在]] [[个人信息保护法]]", notes);
  assert.deepEqual(links, [
    { title: "数据安全", target_id: "n1" },
    { title: "个保法", target_id: "n2" },
    { title: "合规手册", target_id: "n3" },
    { title: "不存在", target_id: null },
  ]);
  // 标题优先于别名；别名可跨笔记
  const notes2 = [
    { id: "a", title: "别名冲突", aliases: [] },
    { id: "b", title: "另一篇", aliases: ["别名冲突"] },
  ];
  assert.deepEqual(K.resolveLinks("[[别名冲突]]", notes2), [{ title: "别名冲突", target_id: "a" }]);
  // contentLinks 别名
  assert.deepEqual(K.contentLinks("[[数据安全]]", notes), [{ title: "数据安全", target_id: "n1" }]);
});

test("rewriteWikiLinks：保留 heading / alias / 外围空白 / 代码区", () => {
  const before = [
    "见 [[旧标题]]、[[旧标题#章节|别名]]、[[ 旧标题 ]]、[[旧标题# H | A ]] 与 [[其他]]、[[旧标题x]]、[[旧标题二]]。",
    "行内 `[[旧标题]]` 不改；",
    "```",
    "[[旧标题]]",
    "```",
    "~~~",
    "[[旧标题]]",
    "~~~",
  ].join("\n");
  const after = [
    "见 [[新标题]]、[[新标题#章节|别名]]、[[ 新标题 ]]、[[新标题# H | A ]] 与 [[其他]]、[[旧标题x]]、[[旧标题二]]。",
    "行内 `[[旧标题]]` 不改；",
    "```",
    "[[旧标题]]",
    "```",
    "~~~",
    "[[旧标题]]",
    "~~~",
  ].join("\n");
  const result = K.rewriteWikiLinks(before, " 旧标题 ", "新标题");
  assert.equal(result.changed, true);
  assert.equal(result.content, after);

  // 忽略大小写
  const caseResult = K.rewriteWikiLinks("[[Data Safety]] 与 [[data safety#a|b]]", "data safety", "Data Security");
  assert.equal(caseResult.changed, true);
  assert.equal(caseResult.content, "[[Data Security]] 与 [[Data Security#a|b]]");

  const noChange = K.rewriteWikiLinks("[[其他]] `[[旧标题]]`", "旧标题", "新标题");
  assert.equal(noChange.changed, false);
  assert.equal(noChange.content, "[[其他]] `[[旧标题]]`");
});

test("computeBacklinks：第一处所在行、去 Markdown、按来源标题排序、排除自身", () => {
  const target = { id: "t", title: "数据安全", aliases: ["数安"] };
  const all = [
    { id: "t", title: "数据安全", aliases: ["数安"], content: "自引用 [[数据安全]]" },
    {
      id: "b",
      title: "Beta 笔记",
      aliases: [],
      content: "# Beta\n\n- 见 [[数安]] 的要求\n- 再次 [[数据安全]]",
    },
    {
      id: "a",
      title: "Alpha 笔记",
      aliases: [],
      content: "开头一段\n\n参考 [[数据安全#要求|安全要求]] 的**规定**，以及 [[其他]]。\n后文 [[数安]]",
    },
    { id: "c", title: "Gamma 笔记", aliases: [], content: "没有链接" },
  ];
  const backlinks = K.computeBacklinks(target, all);
  assert.deepEqual(backlinks.map((x) => x.note_id), ["a", "b"]);
  assert.equal(backlinks[0].title, "Alpha 笔记");
  assert.equal(backlinks[0].context, "参考 安全要求 的规定，以及 其他。");
  assert.equal(backlinks[1].context, "见 数安 的要求");
  assert.ok(backlinks.every((x) => x.context.length <= 160));

  const index = K.computeBacklinkIndex(all);
  assert.deepEqual((index.get("t") || []).map((x) => x.note_id), ["a", "b"]);
  assert.equal(K.computeBacklinks({ id: "x", title: "无人引用", aliases: [] }, all).length, 0);
});

test("plainText / excerptOf", () => {
  const md = [
    "---",
    "tags: [x]",
    "---",
    "# 数据安全规范",
    "",
    "这是**正文**，见 [[个保法|个人信息保护法]] 与 [官网](https://example.com)。",
    "",
    "![示意图](a.png)",
    "",
    "- 第一项",
    "- 第二项",
    "",
    "> 引用 &amp; 说明",
    "",
    "| 列A | 列B |",
    "| --- | --- |",
    "| 甲 | 乙 |",
    "",
    "`inline code` 与 <b>加粗</b>，~~删除~~，*斜体*，snake_case_name。",
    "",
    "```js",
    "const x = 1;",
    "```",
    "",
    "~~~",
    "tilde code",
    "~~~",
  ].join("\n");
  const plain = K.plainText(md);
  assert.equal(
    plain,
    "数据安全规范 这是正文，见 个人信息保护法 与 官网。 示意图 第一项 第二项 引用 & 说明 列A 列B 甲 乙 inline code 与 加粗，删除，斜体，snake_case_name。",
  );
  assert.equal(K.plainText("abcdef", 4), "abc…");
  assert.equal(K.plainText("短", 10), "短");
  assert.equal(K.plainText(""), "");
  assert.equal(K.plainText("`[[代码链接|别名]]`"), "[[代码链接|别名]]");

  assert.equal(
    K.excerptOf("# 数据安全规范\n\n这是**正文**内容，需要重点说明。", "数据安全规范"),
    "这是正文内容，需要重点说明。",
  );
  assert.equal(K.excerptOf("## 其他标题\n\n正文内容", "数据安全规范"), "其他标题 正文内容");
  assert.equal(K.excerptOf("", "标题"), "");
  assert.equal(K.excerptOf("长".repeat(300), undefined, 140).length, 140);
  check(K.excerptOf("长".repeat(300), undefined, 140).endsWith("…"), "超长摘要应有省略号");
});

test("extractHeadings：ATX 标题、忽略围栏代码、index 连续、行内标记清理", () => {
  const md = [
    "---",
    "title: 不应被当成标题",
    "---",
    "# 第一章 总则",
    "",
    "正文",
    "",
    "## 1.1 目的 ##",
    "",
    "```bash",
    "# 注释不是标题",
    "## 也不是",
    "```",
    "",
    "### 小节 `code` 与 **重点** 以及 [[另一篇|别名]]",
    "",
    "~~~",
    "# 也不是",
    "~~~",
    "",
    "###### 末级",
    "####### 不是标题",
    "#没有空格不是标题",
  ].join("\n");
  const headings = K.extractHeadings(md);
  assert.deepEqual(headings, [
    { level: 1, text: "第一章 总则", index: 0 },
    { level: 2, text: "1.1 目的", index: 1 },
    { level: 3, text: "小节 code 与 重点 以及 别名", index: 2 },
    { level: 6, text: "末级", index: 3 },
  ]);
  assert.deepEqual(K.outlineFromContent("# A\n## B"), [
    { level: 1, text: "A", index: 0 },
    { level: 2, text: "B", index: 1 },
  ]);
  assert.deepEqual(K.extractHeadings(""), []);
});

test("chunkMarkdown：连续切片 / 长度 / 重叠 / heading / 代码围栏 / 硬切", () => {
  assert.deepEqual(K.chunkMarkdown(""), []);
  assert.deepEqual(K.chunkMarkdown("   \n\n  "), []);

  const section1 = Array.from(
    { length: 30 },
    (_, i) => `第${i + 1}条 数据处理者应当采取加密、去标识化等安全技术措施，保障数据安全，防止数据泄露、篡改、丢失。`,
  ).join("\n\n");
  const section2 = Array.from(
    { length: 20 },
    (_, i) => `第${i + 1}项 个人信息处理者应当取得个人同意，并履行告知义务，说明处理目的、方式和范围。`,
  ).join("\n\n");
  const codeBlock = "```bash\n# 这不是标题\n## 也不是\n" + "echo hello\n".repeat(10) + "```";
  const doc = `# 数据安全\n\n${section1}\n\n## 技术措施\n\n${section2}\n\n# 附则\n\n${codeBlock}\n\n本规范自发布之日起施行。`;

  const chunks = K.chunkMarkdown(doc, "合规手册", "n1", "合规/制度");
  check(chunks.length >= 5, `长文档应拆成多块，实际 ${chunks.length}`);
  for (let i = 0; i < chunks.length; i++) {
    const chunk = chunks[i];
    assert.equal(chunk.chunk_index, i, "chunk_index 应连续");
    assert.equal(chunk.note_id, "n1");
    assert.equal(chunk.note_title, "合规手册");
    assert.equal(chunk.folder, "合规/制度");
    assert.ok(chunk.content.length > 0, "块文本非空");
    assert.ok(chunk.content.length <= K.CHUNK_MAX_CHARS, `块过长: ${chunk.content.length}`);
    assert.ok(chunk.char_start >= 0 && chunk.char_end <= doc.length, "offset 越界");
    assert.equal(chunk.char_end - chunk.char_start, chunk.content.length, "char_end = char_start + content.length");
    assert.equal(doc.slice(chunk.char_start, chunk.char_end), chunk.content, "块应为原文连续切片");
    assert.equal(chunk.content.trim(), chunk.content, "块首尾不应有空白");
    if (i > 0) {
      const prev = chunks[i - 1];
      const overlap = prev.char_end - chunk.char_start;
      check(overlap > 0 && overlap <= K.CHUNK_OVERLAP_CHARS, `相邻块重叠应约 75 字，实际 ${overlap}`);
      check(chunk.char_start > prev.char_start, "切分应持续推进");
    }
  }
  assert.equal(chunks[0].heading, "数据安全");
  assert.ok(chunks.some((c) => c.heading === "数据安全 / 技术措施"), "应有子标题 heading path");
  assert.ok(chunks.some((c) => c.heading === "附则"), "应有同级新章节 heading");
  check(chunks.every((c) => !c.heading.includes("这不是标题")), "代码块中的 # 不应成为标题");
  assert.ok(
    chunks.some((c) => c.heading === "附则" && c.content.includes("本规范自发布之日起施行")),
    "附则正文应在附则块中",
  );
  assert.ok(
    chunks.some((c) => c.heading === "数据安全 / 技术措施" && c.content.includes("个人信息处理者应当取得个人同意")),
    "子节正文应在对应 heading 块中",
  );

  // 硬切：无标点的超长连续串
  const hard = "数".repeat(1800);
  const hardChunks = K.chunkMarkdown(hard, "长文");
  assert.equal(hardChunks.length, 3);
  assert.deepEqual(hardChunks.map((c) => c.content.length), [800, 800, 350]);
  assert.deepEqual(hardChunks.map((c) => c.char_start), [0, 725, 1450]);
  for (const c of hardChunks) assert.equal(hard.slice(c.char_start, c.char_end), c.content);

  // 段落优先：每段约 100 字，切分点应落在段落边界
  const paragraphs = Array.from({ length: 12 }, (_, i) => `第${i + 1}段 ` + "数据合规要求。".repeat(12)).join("\n\n");
  const paraChunks = K.chunkMarkdown(paragraphs);
  check(paraChunks.length >= 2, "多段内容应拆块");
  for (const c of paraChunks) {
    check(c.content.length <= K.CHUNK_MAX_CHARS, "段落块不超长");
    assert.equal(paragraphs.slice(c.char_start, c.char_end), c.content);
    check(c.content.endsWith("。"), `段落边界切分应以句号结尾：${c.content.slice(-12)}`);
  }

  // 短章节：各自成块且 heading 正确
  const shortDoc = "# A\n\na\n\n# B\n\nb\n\n# C\n\nc";
  const shortChunks = K.chunkMarkdown(shortDoc);
  assert.deepEqual(shortChunks.map((c) => c.heading), ["A", "B", "C"]);
  assert.deepEqual(shortChunks.map((c) => c.content), ["a", "# B\n\nb", "# C\n\nc"]);
  for (const c of shortChunks) {
    assert.equal(shortDoc.slice(c.char_start, c.char_end), c.content);
  }

  // 仅标题、无正文 → 无块
  assert.deepEqual(K.chunkMarkdown("# 只有标题\n## 子标题"), []);

  // CRLF 原文：偏移仍按原文精确切片
  const crlfDoc =
    "# 第一章\r\n\r\n" +
    Array.from({ length: 20 }, (_, i) => `第${i + 1}条 数据处理者应当采取安全措施，保障数据安全。`).join("\r\n\r\n") +
    "\r\n\r\n## 第二节\r\n\r\n补充说明。";
  const crlfChunks = K.chunkMarkdown(crlfDoc, "CRLF 文档", "n-crlf");
  check(crlfChunks.length >= 2, "CRLF 文档应拆成多块");
  for (const c of crlfChunks) {
    assert.equal(crlfDoc.slice(c.char_start, c.char_end), c.content, "CRLF 原文切片应精确");
    assert.ok(c.content.length > 0 && c.content.length <= 800);
    assert.equal(c.content.trim(), c.content);
  }
  assert.ok(crlfChunks.some((c) => c.heading === "第一章"));
  assert.ok(crlfChunks.some((c) => c.heading === "第一章 / 第二节"));

  // heading path 长度 ≤ 300
  const deepTitles = Array.from({ length: 6 }, (_, i) => `${i + 1}` + "长标题".repeat(20));
  const deepDoc = deepTitles.map((t, i) => `${"#".repeat(i + 1)} ${t}\n\n正文${i + 1}内容。`).join("\n\n");
  const deepChunks = K.chunkMarkdown(deepDoc);
  assert.ok(deepChunks.length > 0);
  check(deepChunks.every((c) => c.heading.length <= 300), "heading path 应 ≤ 300 字");
});

test("retrieveChunks：bigram / 停用词 / IDF / 字段加权 / 排序 / limit / tags", () => {
  const chunks = K.chunkMarkdown(
    "# 数据安全\n\n数据处理者应当采取加密、去标识化等安全技术措施，保障数据安全。\n\n# 个人信息保护\n\n个人信息处理者应当取得个人同意，并履行告知义务，保护个人信息权益。",
    "合规手册",
    "n1",
    "合规",
  );
  assert.equal(chunks.length, 2);

  const hits = K.retrieveChunks(chunks, "如何保障数据安全？", 5);
  check(hits.length >= 1, "应命中数据安全块");
  assert.equal(hits[0].heading, "数据安全");
  assert.ok(hits[0].score > 0);
  assert.ok(hits.every((h) => h.score > 0 && h.content.length > 0));
  assert.equal(hits[0].note_id, "n1");
  for (let i = 1; i < hits.length; i++) check(hits[i - 1].score >= hits[i].score, "得分应倒序");

  assert.deepEqual(K.retrieveChunks(chunks, "请问一下"), []);
  assert.deepEqual(K.retrieveChunks(chunks, ""), []);
  assert.deepEqual(K.retrieveChunks(chunks, "火星殖民"), []);
  assert.deepEqual(K.retrieveChunks([], "数据安全"), []);

  const personal = K.retrieveChunks(chunks, "个人同意告知义务", 5);
  assert.equal(personal[0].heading, "个人信息保护");
  assert.equal(K.retrieveChunks(chunks, "数据安全", 1).length, 1);
  assert.equal(K.retrieveChunks(chunks, "数据安全", 0).length, 0);

  // 标题 / 标签加权：仅标签命中也可被检索到
  const tagged = [
    { note_id: "a", note_title: "甲", chunk_index: 0, heading: "", content: "无关内容", char_start: 0, char_end: 4, tags: ["数据安全"] },
    { note_id: "b", note_title: "乙", chunk_index: 0, heading: "", content: "无关内容", char_start: 0, char_end: 4 },
  ];
  const tagHits = K.retrieveChunks(tagged, "数据安全", 5);
  assert.equal(tagHits.length, 1);
  assert.equal(tagHits[0].note_id, "a");

  // 正文次数 + heading 权重：同内容下 heading 命中得分更高
  const weighted = [
    { note_id: "a", note_title: "甲", chunk_index: 0, heading: "数据安全", content: "其他说明", char_start: 0, char_end: 4 },
    { note_id: "b", note_title: "乙", chunk_index: 0, heading: "其他", content: "其他说明", char_start: 0, char_end: 4 },
  ];
  assert.deepEqual(K.retrieveChunks(weighted, "数据安全", 5).map((h) => h.note_id), ["a"]);
});

test("searchKnowledgeNotes：标题 / 标签 / 别名 / 正文命中、摘要、limit、total、自然语言", () => {
  const notes = [
    {
      id: "n1",
      kb_id: "kb",
      title: "数据安全规范",
      folder: "合规",
      tags: ["数据安全", "制度"],
      aliases: ["数安规范"],
      excerpt: "",
      content: "# 数据安全规范\n\n本规范规定了数据分类分级、加密存储与访问控制要求，数据处理者应当定期开展风险评估。",
      char_count: 40,
      links: [],
      created_at: "",
      updated_at: "",
      version: 1,
    },
    {
      id: "n2",
      kb_id: "kb",
      title: "个人信息保护手册",
      folder: "合规/隐私",
      tags: ["个人信息"],
      aliases: ["个保手册"],
      excerpt: "",
      content: "个人信息处理者应当取得个人同意。处理敏感个人信息应当取得单独同意，并告知必要性。",
      char_count: 35,
      links: [],
      created_at: "",
      updated_at: "",
      version: 1,
    },
    {
      id: "n3",
      kb_id: "kb",
      title: "跨境数据流动指引",
      folder: "合规",
      tags: ["数据出境"],
      aliases: [],
      excerpt: "",
      content: "数据出境前应当开展安全评估。重要数据出境应当申报安全评估。",
      char_count: 26,
      links: [],
      created_at: "",
      updated_at: "",
      version: 1,
    },
    {
      id: "n4",
      kb_id: "kb",
      title: "会议纪要",
      folder: "",
      tags: ["内部"],
      aliases: [],
      excerpt: "",
      content: "本次会议讨论了季度预算与人员安排，未涉及其他事项。",
      char_count: 21,
      links: [],
      created_at: "",
      updated_at: "",
      version: 1,
    },
    {
      id: "n5",
      kb_id: "kb",
      title: "访问控制操作说明",
      folder: "",
      tags: ["数据安全"],
      aliases: [],
      excerpt: "",
      content: "这是一篇关于账号权限复核流程的操作说明，包含定期复核与最小权限原则。",
      char_count: 31,
      links: [],
      created_at: "",
      updated_at: "",
      version: 1,
    },
  ];

  const result = K.searchKnowledgeNotes(notes, "数据安全");
  assert.equal(result.query, "数据安全");
  assert.ok(result.items.length >= 2, "应有多个命中");
  assert.equal(result.items[0].note_id, "n1", "标题 + 正文 + 标签命中的笔记应排第一");
  assert.equal(result.total, result.items.length, "默认 limit 足够时 total 等于命中数");
  const n5 = result.items.find((item) => item.note_id === "n5");
  check(n5, "仅标签命中的笔记也应返回");
  assert.ok(n5.snippet.length > 0, "纯标签命中也要有摘要");
  check(!result.items.some((item) => item.note_id === "n4"), "无关笔记不应命中");
  for (const item of result.items) {
    assert.equal(typeof item.title, "string");
    assert.equal(typeof item.folder, "string");
    assert.ok(Array.isArray(item.tags));
    assert.ok(item.snippet.length > 0);
    assert.ok(item.snippet.length <= 170, `snippet 过长: ${item.snippet.length}`);
    assert.ok(item.score > 0);
    assert.equal(Math.round(item.score * 10000) / 10000, item.score, "score 应四舍五入到 4 位");
  }
  assert.ok(result.items[0].snippet.includes("访问控制") || result.items[0].snippet.includes("加密存储"), "摘要应位于命中附近");

  // 纯标题命中也要有摘要
  const titleHit = K.searchKnowledgeNotes(notes, "会议纪要");
  assert.equal(titleHit.items[0].note_id, "n4");
  assert.ok(titleHit.items[0].snippet.length > 0);
  assert.ok(titleHit.items[0].snippet.includes("预算"), "纯标题命中摘要应取正文");

  // 别名命中
  assert.equal(K.searchKnowledgeNotes(notes, "数安规范").items[0].note_id, "n1");
  assert.equal(K.searchKnowledgeNotes(notes, "个保手册").items[0].note_id, "n2");

  // 自然语言
  const natural = K.searchKnowledgeNotes(notes, "请问数据安全有哪些要求？");
  assert.ok(natural.items.some((item) => item.note_id === "n1"), "自然语言应命中");
  const natural2 = K.searchKnowledgeNotes(notes, "个人信息处理者需要取得什么同意");
  assert.equal(natural2.items[0].note_id, "n2");

  // 空 query / 无命中 / {notes} 形态 / limit / total
  assert.deepEqual(K.searchKnowledgeNotes(notes, "   "), { query: "", items: [], total: 0 });
  assert.deepEqual(K.searchKnowledgeNotes(notes, "火星殖民计划"), { query: "火星殖民计划", items: [], total: 0 });
  const wrapped = K.searchKnowledgeNotes({ notes }, "预算");
  assert.equal(wrapped.items[0].note_id, "n4");
  const limited = K.searchKnowledgeNotes(notes, "数据", 1);
  assert.equal(limited.items.length, 1);
  assert.ok(limited.total > 1, "total 为截断前命中总数");
  assert.equal(limited.items[0].note_id, "n1");

  // 正文中带 Markdown 强调时仍能定位摘要
  const mdNotes = [
    { id: "m1", title: "其他", tags: [], content: "这里介绍**数据**安全与访问控制要求，以及更多说明文字。".repeat(3) },
  ];
  const mdHit = K.searchKnowledgeNotes(mdNotes, "访问控制");
  assert.equal(mdHit.items.length, 1);
  assert.ok(mdHit.items[0].snippet.includes("访问控制"));
});

test("buildLocalAskResult：摘录式回答 / 引用连续存在 / 无命中 insufficient", () => {
  const longContent =
    "# 数据安全规范\n\n" +
    Array.from(
      { length: 14 },
      (_, i) => `第${i + 1}条 数据处理者应当采取加密、去标识化等安全技术措施，保障数据安全，防止数据泄露、篡改、丢失。`,
    ).join("\n\n") +
    "\n\n## 访问控制\n\n数据处理者应当建立访问控制制度，按照最小必要原则分配权限，定期复核账号权限。";
  const notes = [
    { id: "n1", title: "数据安全规范", folder: "合规", tags: ["数据安全", "制度"], content: longContent },
    {
      id: "n2",
      title: "个人信息保护手册",
      folder: "合规/隐私",
      tags: ["个人信息"],
      content: "个人信息处理者应当取得个人同意。处理敏感个人信息应当取得单独同意，并告知必要性。",
    },
  ];

  const empty = K.buildLocalAskResult("数据安全", []);
  assert.equal(empty.status, "insufficient");
  assert.equal(empty.retrieved_count, 0);
  assert.deepEqual(empty.citations, []);
  assert.ok(empty.degraded_reason.length > 0);

  const none = K.buildLocalAskResult("火星殖民计划何时实施", notes);
  assert.equal(none.status, "insufficient");
  assert.equal(none.answer, "知识库中没有找到与该问题相关的内容，暂不能回答。");
  assert.equal(none.engine, "local-extractive");
  assert.equal(none.model, "");
  assert.equal(none.prompt_version, "local-rag-v1");
  assert.ok(none.degraded_reason.length > 0);
  assert.equal(none.retrieved_count, 0);
  assert.deepEqual(none.citations, []);

  const answered = K.buildLocalAskResult("数据处理者应当采取哪些数据安全技术措施", notes);
  assert.equal(answered.status, "answered");
  assert.equal(answered.engine, "local-extractive");
  assert.equal(answered.model, "");
  assert.equal(answered.prompt_version, "local-rag-v1");
  assert.ok(answered.degraded_reason.length > 0);
  assert.ok(
    answered.answer.startsWith("以下为本地知识库中与问题最相关的原文摘录（仅本机检索，未上传内容、未调用模型生成结论）："),
    "answer 应以固定声明开头",
  );
  assert.ok(answered.answer.includes("《数据安全规范》"), "answer 应包含《标题》");
  assert.ok(answered.answer.includes("[1]"), "answer 应包含编号");
  assert.ok(answered.citations.length >= 1 && answered.citations.length <= 3, "citations 为答案列出的 top 2–3 条");
  assert.ok(answered.retrieved_count >= answered.citations.length && answered.retrieved_count <= 5, "retrieved_count 为 topK 内命中块数");
  assert.equal(answered.citations[0].note_id, "n1");
  assert.equal(answered.citations[0].note_title, "数据安全规范");
  assert.equal(answered.citations[0].index, 1);
  for (let i = 0; i < answered.citations.length; i++) {
    const c = answered.citations[i];
    assert.equal(c.index, i + 1, "citation index 应为 1..n");
    assert.ok(c.quote.length > 0, "quote 非空");
    assert.ok(c.quote.length <= 200, `quote 应 ≤200 字，实际 ${c.quote.length}`);
    const note = notes.find((n) => n.id === c.note_id);
    check(note, "citation.note_id 应对应笔记 id");
    check(note.content.includes(c.quote), `quote 必须能在笔记正文中找到：${c.quote.slice(0, 40)}…`);
    assert.equal(Math.round(c.score * 10000) / 10000, c.score, "score 四位小数");
    assert.ok(Number.isInteger(c.chunk_index));
    assert.ok(c.score > 0);
  }
  const top = answered.citations[0];
  assert.equal(top.heading, "数据安全规范");
  assert.ok(top.quote.includes("数据安全") || top.quote.includes("加密"), "首条引用应与问题相关");
  check(!top.quote.startsWith("#"), "引用不应从标题行开始");
  assert.ok(!top.quote.includes("```"), "引用不应包含代码围栏");

  // topK 生效：answer 最多列 3 条
  const many = K.buildLocalAskResult("数据安全 个人信息 同意 访问控制 安全评估", notes, 1);
  assert.equal(many.citations.length, 1);
  assert.equal(many.retrieved_count, 1);
  const answerLines = many.answer.split("\n").filter((line) => /^\[\d+\]《/.test(line));
  assert.equal(answerLines.length, 1);

  // 仅两篇短笔记：应列出 2 条
  const two = K.buildLocalAskResult("数据安全 个人信息", notes, 5);
  assert.ok(two.status === "answered");
  const listed = two.answer.split("\n").filter((line) => /^\[\d+\]《/.test(line));
  assert.ok(listed.length >= 2 && listed.length <= 3, `answer 应列 top 2–3 条，实际 ${listed.length}`);
  assert.equal(listed.length, two.citations.length, "answer 列出的条目与 citations 一一对应");
  assert.equal(two.citations.length, Math.min(3, two.retrieved_count));

  // 每条 citation 的 quote 也存在于其笔记正文（多笔记场景）
  for (const c of two.citations) {
    const note = notes.find((n) => n.id === c.note_id);
    assert.ok(note.content.includes(c.quote));
  }
});

test("buildKnowledgeGraph / layoutKnowledgeGraph：节点 / 边 / degree / group / 边界 / 确定性", () => {
  assert.deepEqual(K.buildKnowledgeGraph([]), { nodes: [], edges: [] });

  const mk = (id, title, folder, links, aliases = []) => ({
    id,
    title,
    folder,
    tags: [`t-${id}`],
    aliases,
    links: links.map((target_id) => ({ title: target_id || "x", target_id })),
  });
  const notes = [
    mk("a", "数据安全", "合规/制度", ["b", "c"]),
    mk("b", "个保法", "合规/隐私", ["a"]),
    mk("c", "跨境指引", "合规", ["a", null, "missing", "c"]),
    mk("d", "会议纪要", "", []),
    mk("e", "根目录笔记", "", ["d"]),
  ];
  const graph = K.buildKnowledgeGraph(notes, 820, 520);
  assert.equal(graph.nodes.length, 5);
  assert.equal(graph.edges.length, 3, "a-b 双向合并为一条；自环与不存在目标忽略");
  const edgePairs = graph.edges.map((e) => [e.source, e.target].sort().join("-")).sort();
  assert.deepEqual(edgePairs, ["a-b", "a-c", "d-e"]);
  const node = (id) => graph.nodes.find((n) => n.id === id);
  assert.equal(node("a").degree, 2);
  assert.equal(node("b").degree, 1);
  assert.equal(node("c").degree, 1);
  assert.equal(node("d").degree, 1);
  assert.equal(node("e").degree, 1);
  assert.deepEqual(node("a").tags, ["t-a"]);
  assert.equal(node("a").folder, "合规/制度");
  assert.equal(node("d").group, 0, "根目录为 group 0");
  assert.notEqual(node("a").group, node("d").group);
  assert.equal(node("a").group, node("c").group, "同一一级目录同组");
  for (const n of graph.nodes) {
    assert.ok(Number.isFinite(n.x) && Number.isFinite(n.y), "坐标必须为有限数");
    assert.ok(n.x >= 0 && n.x <= 820, `x 越界: ${n.x}`);
    assert.ok(n.y >= 0 && n.y <= 520, `y 越界: ${n.y}`);
  }
  // 确定性：重复调用结果完全一致
  assert.deepEqual(K.buildKnowledgeGraph(notes, 820, 520), graph);
  assert.deepEqual(K.buildKnowledgeGraph(notes, 820, 520), K.buildKnowledgeGraph(notes, 820, 520));

  // 单节点
  const single = K.buildKnowledgeGraph([mk("only", "唯一", "", [])], 820, 520);
  assert.equal(single.nodes.length, 1);
  assert.ok(single.nodes[0].x >= 0 && single.nodes[0].x <= 820);
  assert.ok(single.nodes[0].y >= 0 && single.nodes[0].y <= 520);

  // 超过 100 个节点：只取前 100，优先连接数高者
  const many = [];
  for (let i = 0; i < 120; i++) many.push(mk(`n${i}`, `笔记${i}`, i % 3 === 0 ? "A" : "B", []));
  // n119 与 n118 互链、n119 再连 n117 → 度最高
  many[119].links = [{ title: "n118", target_id: "n118" }, { title: "n117", target_id: "n117" }];
  many[118].links = [{ title: "n119", target_id: "n119" }];
  const big = K.buildKnowledgeGraph(many, 820, 520);
  assert.equal(big.nodes.length, 100);
  const ids = new Set(big.nodes.map((n) => n.id));
  assert.ok(ids.has("n119") && ids.has("n118") && ids.has("n117"), "高连接数节点应优先入选");
  assert.ok(ids.has("n0"), "同为零连接时按输入顺序优先");
  check(!ids.has("n116"), "低连接数节点应被裁掉");
  for (const e of big.edges) {
    assert.ok(ids.has(e.source) && ids.has(e.target), "边只能连接已入选节点");
  }
  for (const n of big.nodes) {
    assert.ok(n.x >= 0 && n.x <= 820 && n.y >= 0 && n.y <= 520);
    const incident = big.edges.filter((e) => e.source === n.id || e.target === n.id).length;
    assert.equal(n.degree, incident, "degree 应等于最终图中的关联边数");
  }

  // layoutKnowledgeGraph 独立调用
  const baseNodes = [
    { id: "x", title: "X", folder: "", tags: [], degree: 1, x: 0, y: 0, group: 0 },
    { id: "y", title: "Y", folder: "", tags: [], degree: 1, x: 0, y: 0, group: 0 },
  ];
  const laid = K.layoutKnowledgeGraph(baseNodes, [{ source: "x", target: "y" }], 400, 300);
  assert.equal(laid.length, 2);
  for (const n of laid) assert.ok(n.x >= 0 && n.x <= 400 && n.y >= 0 && n.y <= 300);
  assert.deepEqual(K.layoutKnowledgeGraph([], [], 400, 300), []);
});

test("Fake IndexedDB / File System 保真度：深拷贝、store 数量、版本升级与写入类型", async () => {
  const fake = createFakeIndexedDB();
  const upgrades = [];
  const openDb = (version) =>
    new Promise((resolve, reject) => {
      const request = fake.idb.open("fidelity", version);
      request.onupgradeneeded = (event) => {
        upgrades.push([event.oldVersion, event.newVersion]);
        const db = request.result;
        if (!db.objectStoreNames.contains("records")) db.createObjectStore("records", { keyPath: "id" });
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });

  const db1 = await openDb(1);
  assert.equal(db1.objectStoreNames.length, 1);
  assert.equal(db1.objectStoreNames.contains("records"), true);
  assert.equal(db1.objectStoreNames.item(0), "records");

  // put/get/getAll 均为结构化克隆：嵌套数组不被共享引用污染
  const tx = db1.transaction("records", "readwrite");
  const store = tx.objectStore("records");
  const original = { id: "a", tags: ["数据安全"], links: [{ title: "链接" }] };
  await new Promise((resolve, reject) => {
    const req = store.put(original);
    req.onsuccess = resolve;
    req.onerror = () => reject(req.error);
  });
  original.tags.push("被修改");
  const fetched = await new Promise((resolve, reject) => {
    const req = store.get("a");
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
  assert.deepEqual(fetched.tags, ["数据安全"]);
  fetched.links[0].title = "被修改";
  const fetchedAgain = await new Promise((resolve, reject) => {
    const req = store.get("a");
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
  assert.equal(fetchedAgain.links[0].title, "链接");
  const all = await new Promise((resolve, reject) => {
    const req = store.getAll();
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
  assert.equal(all.length, 1);
  assert.equal(all[0].id, "a");

  // 更高版本重新打开应触发升级；更低版本应报 VersionError
  db1.close();
  const db2 = await openDb(2);
  assert.deepEqual(upgrades, [[0, 1], [1, 2]]);
  assert.equal(db2.version, 2);
  assert.equal(db2.objectStoreNames.length, 1);
  await assert.rejects(openDb(1), (error) => error && error.name === "VersionError");

  // Fake FS 写入支持字符串/二进制，未知类型明确报错而不是静默 String()
  const fsFake = createFakeFs();
  const root = fsFake.createRoot("保真度");
  const file = await root.getFileHandle("bin.txt", { create: true });
  const writable = await file.createWritable();
  await writable.write("A");
  await writable.write(new TextEncoder().encode("B"));
  await writable.write(new Blob(["C"]));
  await writable.close();
  assert.equal(fsFake.read(root, "bin.txt"), "ABC");
  const badFile = await root.getFileHandle("bad.txt", { create: true });
  const badWritable = await badFile.createWritable();
  await assert.rejects(badWritable.write({ nope: true }), TypeError);
});

/* ========================================================================== */
/*                              knowledgeLocal.ts 测试                         */
/* ========================================================================== */

let fsx = createFakeFs();
const USER_A = "user-a";
const USER_B = "user-b";

// 预置本地文件夹内容
function seedVaultFiles(fs, root) {
  fs.write(
    root,
    "数据安全.md",
    [
      "---",
      "tags:",
      "  - 数据安全",
      "  - 制度",
      "aliases:",
      "  - 数安规范",
      "owner: 法务部",
      "---",
      "# 数据安全规范",
      "",
      "本规范规定了数据分类分级、加密存储与访问控制要求。",
      "",
      "参见 [[个保法#第二章|个人信息保护法]] 与 [[合规手册]]。",
      "",
    ].join("\n"),
  );
  fs.write(
    root,
    "合规/个保法.md",
    [
      "---",
      "tags: [个人信息, 法律]",
      "aliases: 个人信息保护法",
      "---",
      "个人信息处理者应当取得个人同意。",
      "另见 [[数据安全]] 与 `[[数据安全]]` 以及 [[数据安全#访问控制|访问控制要求]]。",
      "",
    ].join("\n"),
  );
  fs.write(root, "合规/手册.md", "# 合规手册\n\n本手册汇总合规要求，引用 [[数据安全]]。\n");
  fs.write(root, "重复.md", "根目录重复标题。\n");
  fs.write(root, "sub/重复.md", "子目录重复标题。\n");
  fs.write(root, "readme.md", "说明文档，引用 [[重复]]。\n");
  fs.write(root, "notes.txt", "文本文件不应被扫描。\n");
  fs.write(root, ".obsidian/隐藏.md", "隐藏目录不应被扫描 [[数据安全]]。\n");
  fs.write(root, "node_modules/包.md", "依赖目录不应被扫描。\n");
  fs.write(root, "sub/.hidden.md", "隐藏目录内文件不应被扫描。\n");
  fs.write(root, ".hidden.md", "隐藏文件？按契约仅忽略点目录。\n");
  fs.write(root, "sub/other.md", "## 子目录其他笔记\n\n子目录正文。\n");
}

let vaultRoot = fsx.createRoot("我的合规知识库");
seedVaultFiles(fsx, vaultRoot);

let baseA = null;
let rootA = null;

// 把本地 fixture 恢复到基线（新 fake IndexedDB + 新预置文件夹 + 已登记的 baseA），供失败后隔离使用。
async function rebuildLocalFixture() {
  installFakeIndexedDb();
  fsx = createFakeFs();
  vaultRoot = fsx.createRoot("我的合规知识库");
  seedVaultFiles(fsx, vaultRoot);
  resetPickerState();
  baseA = null;
  rootA = null;
  pickerState.root = vaultRoot;
  baseA = await L.createLocalBase(USER_A, "我的合规知识库", "本地文件夹模式测试");
  rootA = vaultRoot;
}

test("isFileSystemAccessSupported / pickLocalDirectory：参数、取消、不支持", async () => {
  const originalWindow = globalThis.window;
  try {
    globalThis.window = {};
    assert.equal(L.isFileSystemAccessSupported(), false);
    await expectLocalError(L.pickLocalDirectory(), "unsupported");
    delete globalThis.window;
    assert.equal(L.isFileSystemAccessSupported(), false);
  } finally {
    globalThis.window = originalWindow;
  }
  assert.equal(L.isFileSystemAccessSupported(), true);
  pickerState.mode = "abort";
  await expectLocalError(L.pickLocalDirectory(), "cancelled");
  pickerState.mode = "notallowed";
  await expectLocalError(L.pickLocalDirectory(), "permission");
  pickerState.mode = "ok";
  pickerState.root = vaultRoot;
  const picked = await L.pickLocalDirectory();
  assert.equal(picked, vaultRoot);
  assert.deepEqual(pickerState.calls[pickerState.calls.length - 1], {
    mode: "readwrite",
    id: "idca-knowledge",
    startIn: "documents",
  });
  assert.equal(L.LOCAL_INDEXED_DB, "idca-knowledge-local");
});

test("createLocalBase：先 picker、校验名称、登记、扫描、权限状态", async () => {
  await expectLocalError(L.createLocalBase(USER_A, "   ", ""), "invalid");
  await expectLocalError(L.createLocalBase(USER_A, "名".repeat(61), ""), "invalid");
  await expectLocalError(L.createLocalBase("", "合法名称", ""), "invalid");

  pickerState.root = vaultRoot;
  const before = pickerState.calls.length;
  baseA = await L.createLocalBase(USER_A, "  我的合规知识库  ", "本地文件夹模式测试");
  assert.equal(pickerState.calls.length, before + 1, "createLocalBase 必须先调用 picker");
  assert.equal(baseA.name, "我的合规知识库");
  assert.equal(baseA.description, "本地文件夹模式测试");
  assert.equal(baseA.mode, "local");
  assert.ok(baseA.id.startsWith("local:"), "id 应以 local: 开头");
  assert.equal(baseA.folder_name, "我的合规知识库");
  assert.equal(baseA.permission, "granted");
  // 扫描计数：数据安全、个保法、手册、重复、sub/重复、readme、sub/other、.hidden、sub/.hidden 共 9 篇
  // （.txt / .obsidian / node_modules 忽略；契约只忽略点目录，点文件仍会被扫描）
  assert.equal(baseA.note_count, 9, `note_count 应为 9，实际 ${baseA.note_count}`);
  assert.ok(baseA.char_count > 100);
  assert.ok(!Number.isNaN(Date.parse(baseA.created_at)));
  assert.ok(!Number.isNaN(Date.parse(baseA.updated_at)));

  rootA = vaultRoot;
});

test("listLocalBases：账号隔离、权限 prompt/denied 不抛错、缓存计数", async () => {
  const listA = await L.listLocalBases(USER_A);
  assert.equal(listA.length, 1);
  assert.equal(listA[0].id, baseA.id);
  assert.equal(listA[0].permission, "granted");
  assert.equal(listA[0].note_count, 9);
  assert.deepEqual(await L.listLocalBases(USER_B), [], "不同账号不应看到他人登记");

  // prompt：不抛错，返回缓存计数 + permission=prompt
  rootA.permission = "prompt";
  const prompted = await L.listLocalBases(USER_A);
  assert.equal(prompted.length, 1);
  assert.equal(prompted[0].permission, "prompt");
  assert.equal(prompted[0].note_count, 9);
  assert.equal(prompted[0].char_count, baseA.char_count);

  rootA.permission = "denied";
  const denied = await L.listLocalBases(USER_A);
  assert.equal(denied[0].permission, "denied");
  assert.equal(denied[0].note_count, 9);

  // 未授权时读取/CRUD/搜索/问答抛 permission
  await expectLocalError(L.listLocalNotes(USER_A, baseA.id), "permission");
  await expectLocalError(L.getLocalNote(USER_A, baseA.id, "数据安全.md"), "permission");
  await expectLocalError(L.searchLocalNotes(USER_A, baseA.id, "数据安全"), "permission");
  await expectLocalError(L.askLocalKnowledge(USER_A, baseA.id, "数据安全要求"), "permission");
  await expectLocalError(
    L.createLocalNote(USER_A, baseA.id, { title: "新笔记", content: "x" }),
    "permission",
  );

  // ensureLocalPermission：requestPermission 返回 granted 后恢复
  rootA.permission = "prompt";
  rootA.requestResult = "granted";
  const ensured = await L.ensureLocalPermission(USER_A, baseA.id, "readwrite");
  assert.equal(ensured.permission, "granted");
  assert.equal(rootA.permission, "granted");
  const notes = await L.listLocalNotes(USER_A, baseA.id);
  assert.equal(notes.total, 9);

  // 已 granted 时 ensure 直接返回（不再 request）
  let requestCalled = 0;
  const originalRequest = rootA.requestPermission.bind(rootA);
  rootA.requestPermission = async (...args) => {
    requestCalled += 1;
    return originalRequest(...args);
  };
  const again = await L.ensureLocalPermission(USER_A, baseA.id);
  assert.equal(again.permission, "granted");
  assert.equal(requestCalled, 0, "已 granted 不应再调 requestPermission");
  rootA.requestPermission = originalRequest;
  rootA.requestResult = null;
});

test("ensureLocalPermission：拒绝 / 不可用时抛 permission", async () => {
  rootA.permission = "prompt";
  rootA.requestResult = "denied";
  await expectLocalError(L.ensureLocalPermission(USER_A, baseA.id), "permission");
  assert.equal(rootA.permission, "denied");
  // 恢复
  rootA.permission = "prompt";
  rootA.requestResult = "granted";
  await L.ensureLocalPermission(USER_A, baseA.id);
  rootA.requestResult = null;
  // 非本人知识库 → not_found
  await expectLocalError(L.ensureLocalPermission(USER_B, baseA.id), "not_found");
});

test("listLocalNotes / getLocalNote：标题、目录、标签、摘要、双链、反链、过滤规则", async () => {
  const { items, total } = await L.listLocalNotes(USER_A, baseA.id);
  assert.equal(total, 9);
  assert.equal(items.length, 9);
  const byId = new Map(items.map((item) => [item.id, item]));
  assert.ok(byId.has("数据安全.md"));
  assert.ok(byId.has("合规/个保法.md"));
  assert.ok(byId.has("sub/重复.md") && byId.has("重复.md"), "重复标题的已有文件应全部保留");
  assert.ok(!byId.has("notes.txt"), ".txt 不自动扫描");
  assert.ok(!byId.has(".obsidian/隐藏.md"), ".obsidian 应忽略");
  assert.ok(!byId.has("node_modules/包.md"), "node_modules 应忽略");
  assert.ok(byId.has("sub/.hidden.md"), "点目录内的点文件仍会被扫描（契约只忽略点目录）");

  const dataSecurity = byId.get("数据安全.md");
  assert.equal(dataSecurity.title, "数据安全");
  assert.equal(dataSecurity.folder, "");
  assert.equal(dataSecurity.kb_id, baseA.id);
  assert.deepEqual(dataSecurity.tags, ["数据安全", "制度"]);
  assert.deepEqual(dataSecurity.aliases, ["数安规范"]);
  assert.equal(dataSecurity.version, 1);
  assert.ok(dataSecurity.excerpt.includes("数据分类分级"), "摘要应来自正文");
  assert.ok(!dataSecurity.excerpt.includes("# 数据安全规范"), "摘要不应重复标题");
  assert.equal(dataSecurity.char_count, (await L.getLocalNote(USER_A, baseA.id, "数据安全.md")).content.length);
  assert.ok(dataSecurity.links.some((l) => l.title === "个保法" && l.target_id === "合规/个保法.md"), "别名/标题解析");
  assert.ok(dataSecurity.links.some((l) => l.title === "合规手册" && l.target_id === null), "不存在的链接 target_id=null");

  const pip = byId.get("合规/个保法.md");
  assert.equal(pip.title, "个保法");
  assert.equal(pip.folder, "合规");
  assert.deepEqual(pip.tags, ["个人信息", "法律"]);
  assert.deepEqual(pip.aliases, ["个人信息保护法"]);
  assert.ok(pip.links.some((l) => l.title === "数据安全" && l.target_id === "数据安全.md"), "代码内链接也应参与解析（resolveLinks 不去代码）");
  assert.equal(pip.links.filter((l) => l.title === "数据安全").length, 1, "同一目标去重");
  assert.equal(pip.excerpt, "个人信息处理者应当取得个人同意。 另见 数据安全 与 [[数据安全]] 以及 访问控制要求。");

  // 重复标题：最短路径优先
  const dup = byId.get("readme.md");
  assert.deepEqual(dup.links, [{ title: "重复", target_id: "重复.md" }], "同标题链接以最短路径为准");

  // 详情：正文（去 compose 追加的末尾换行）、extra frontmatter、反链
  const detail = await L.getLocalNote(USER_A, baseA.id, "数据安全.md");
  assert.equal(detail.extra_frontmatter, "owner: 法务部");
  assert.ok(detail.content.startsWith("# 数据安全规范"));
  assert.ok(!detail.content.endsWith("\n"), "正文读取去掉文件末尾追加的换行");
  assert.ok(detail.content.includes("[[个保法#第二章|个人信息保护法]]"));
  assert.ok(detail.content.includes("[[合规手册]]"));
  assert.equal(detail.links.filter((l) => l.title === "合规手册")[0].target_id, null, "合规手册.md 的标题是「手册」");
  // 反链：个保法、手册、readme? 指向数据安全的有 个保法 与 手册（readme 指向重复）
  const backlinkIds = detail.backlinks.map((b) => b.note_id).sort();
  assert.deepEqual(backlinkIds, ["合规/个保法.md", "合规/手册.md"]);
  for (const b of detail.backlinks) {
    assert.ok(b.context.length > 0 && b.context.length <= 160);
    check(b.context.includes("数据安全"), "反链 context 应包含链接所在行");
  }

  const dupDetail = await L.getLocalNote(USER_A, baseA.id, "sub/重复.md");
  assert.equal(dupDetail.folder, "sub");
  assert.equal(dupDetail.content, "子目录重复标题。");
  // 重复标题两条笔记的反链：均来自 readme（链接解析到根目录那条）
  const dupRoot = await L.getLocalNote(USER_A, baseA.id, "重复.md");
  assert.equal(dupRoot.backlinks.length, 1);
  assert.equal((await L.getLocalNote(USER_A, baseA.id, "sub/重复.md")).backlinks.length, 0);

  // 隐藏文件按契约仍被扫描（仅忽略点目录）
  assert.ok(byId.has(".hidden.md"));

  await expectLocalError(L.getLocalNote(USER_A, baseA.id, "不存在.md"), "not_found");
  await expectLocalError(L.getLocalNote(USER_B, baseA.id, "数据安全.md"), "not_found");
  await expectLocalError(L.listLocalNotes(USER_B, baseA.id), "not_found");
});

test("createLocalNote：写盘格式、目录创建、重名、校验、读回", async () => {
  // 非法输入
  await expectLocalError(L.createLocalNote(USER_A, baseA.id, { title: "a/b", content: "x" }), "invalid");
  await expectLocalError(L.createLocalNote(USER_A, baseA.id, { title: "ok", folder: "../x", content: "x" }), "invalid");
  await expectLocalError(L.createLocalNote(USER_A, baseA.id, { title: "x".repeat(121), content: "x" }), "invalid");
  await expectLocalError(L.createLocalNote(USER_A, baseA.id, { title: "ok", content: "x".repeat(K.MAX_NOTE_CHARS + 1) }), "invalid");
  await expectLocalError(L.createLocalNote(USER_A, baseA.id, { title: "ok", tags: ["x".repeat(41)] }), "invalid");
  await expectLocalError(L.createLocalNote(USER_A, baseA.id, { title: "ok", tags: Array.from({ length: 21 }, (_, i) => `t${i}`) }), "invalid");
  await expectLocalError(L.createLocalNote(USER_A, baseA.id, { title: "ok", aliases: Array.from({ length: 11 }, (_, i) => `a${i}`) }), "invalid");
  await expectLocalError(L.createLocalNote(USER_A, baseA.id, { title: "ok", extra_frontmatter: "bad\n---\nmore" }), "invalid");

  // 同库已有同标题（不同目录也不行）
  await expectLocalError(L.createLocalNote(USER_A, baseA.id, { title: "数据安全", content: "x" }), "duplicate");
  await expectLocalError(L.createLocalNote(USER_A, baseA.id, { title: "数据安全", folder: "其他", content: "x" }), "duplicate");
  await expectLocalError(L.createLocalNote(USER_A, baseA.id, { title: "数据安全", folder: "", content: "x" }), "duplicate");

  // 新建到新目录（含 tags / aliases / extra）
  const created = await L.createLocalNote(USER_A, baseA.id, {
    title: "出境评估指引",
    folder: "合规/出境",
    content: "# 出境评估指引\n\n数据出境前应当开展安全评估，并参见 [[数据安全]]。",
    tags: ["#数据出境", " 数据出境 ", "评估"],
    aliases: ["出境指引"],
    extra_frontmatter: "owner: 合规部\nstatus: draft",
  });
  assert.equal(created.id, "合规/出境/出境评估指引.md");
  assert.equal(created.title, "出境评估指引");
  assert.equal(created.folder, "合规/出境");
  assert.deepEqual(created.tags, ["数据出境", "评估"]);
  assert.deepEqual(created.aliases, ["出境指引"]);
  assert.equal(created.version, 1);
  assert.equal(created.kb_id, baseA.id);
  assert.equal(created.content, "# 出境评估指引\n\n数据出境前应当开展安全评估，并参见 [[数据安全]]。");
  assert.ok(!created.content.endsWith("\n"));
  assert.equal(created.char_count, created.content.length);
  assert.equal(created.extra_frontmatter, "owner: 合规部\nstatus: draft");
  assert.ok(created.links.some((l) => l.title === "数据安全" && l.target_id === "数据安全.md"));

  const onDisk = fsx.read(rootA, "合规/出境/出境评估指引.md");
  check(onDisk !== undefined, "应写入本地文件");
  assert.equal(
    onDisk,
    [
      "---",
      "tags:",
      "  - 数据出境",
      "  - 评估",
      "aliases:",
      "  - 出境指引",
      "owner: 合规部",
      "status: draft",
      "---",
      "# 出境评估指引",
      "",
      "数据出境前应当开展安全评估，并参见 [[数据安全]]。",
      "",
    ].join("\n"),
    "写盘格式应为块列表 frontmatter + LF + 末尾换行，且不写 title",
  );
  assert.ok(!onDisk.includes("title: 出境评估指引"));
  // 读回一致
  const readBack = await L.getLocalNote(USER_A, baseA.id, created.id);
  assert.equal(readBack.content, created.content);
  assert.equal(readBack.title, created.title);
  assert.deepEqual(readBack.tags, created.tags);
  // 数据安全 反链应新增 出境评估指引
  const dataDetail = await L.getLocalNote(USER_A, baseA.id, "数据安全.md");
  assert.ok(dataDetail.backlinks.some((b) => b.note_id === "合规/出境/出境评估指引.md"));

  // 根目录、无 frontmatter、空内容
  const bare = await L.createLocalNote(USER_A, baseA.id, { title: "根目录笔记", content: "只有正文" });
  assert.equal(bare.id, "根目录笔记.md");
  assert.equal(fsx.read(rootA, "根目录笔记.md"), "只有正文\n");
  assert.deepEqual(bare.tags, []);
  assert.deepEqual(bare.aliases, []);
  const empty = await L.createLocalNote(USER_A, baseA.id, { title: "空笔记" });
  assert.equal(empty.content, "");
  assert.equal(empty.char_count, 0);
  assert.equal(fsx.read(rootA, "空笔记.md"), "\n", "空内容也确保末尾换行，读取时还原为空正文");

  // 列表与缓存计数已刷新
  const bases = await L.listLocalBases(USER_A);
  assert.equal(bases[0].note_count, 12);
  const notes = await L.listLocalNotes(USER_A, baseA.id);
  assert.equal(notes.total, 12);
});

test("updateLocalNote：字段沿用、写回、标题重命名改写双链、目录移动、冲突、仅大小写重命名", async () => {
  // 1) 仅更新正文 / 标签：路径不变，缺省字段沿用
  const before = await L.getLocalNote(USER_A, baseA.id, "合规/手册.md");
  const updated = await L.updateLocalNote(USER_A, baseA.id, "合规/手册.md", {
    content: "# 合规手册\n\n更新后的手册正文，引用 [[数据安全#访问控制|访问控制要求]]。",
    expected_version: 999,
  });
  assert.equal(updated.id, "合规/手册.md", "expected_version 本地忽略，路径不变");
  assert.equal(updated.title, "手册");
  assert.equal(updated.folder, "合规");
  assert.ok(updated.content.startsWith("# 合规手册\n\n更新后的手册正文"));
  assert.ok(updated.updated_at >= before.updated_at);
  assert.equal(updated.links.filter((l) => l.title === "数据安全")[0].target_id, "数据安全.md");

  // 2) 标题重命名：文件移动、旧文件删除、其他笔记的双链被改写（保留 heading/alias/代码区）
  const renamed = await L.updateLocalNote(USER_A, baseA.id, "数据安全.md", {
    title: "数据安全规范",
    content: undefined,
  });
  assert.equal(renamed.id, "数据安全规范.md");
  assert.equal(renamed.title, "数据安全规范");
  assert.equal(fsx.exists(rootA, "数据安全.md"), false, "旧文件应被删除");
  assert.equal(fsx.exists(rootA, "数据安全规范.md"), true, "新文件应存在");
  assert.ok(renamed.content.startsWith("# 数据安全规范"), "content 缺省沿用旧值");
  assert.deepEqual(renamed.tags, ["数据安全", "制度"], "tags 缺省沿用旧值");
  assert.deepEqual(renamed.aliases, ["数安规范"], "aliases 缺省沿用旧值");
  assert.equal(renamed.extra_frontmatter, "owner: 法务部", "extra_frontmatter 缺省沿用旧值");
  // 个保法：正文中的 [[数据安全]] / [[数据安全#访问控制|访问控制要求]] 被改写；行内代码里的不改
  const pip = await L.getLocalNote(USER_A, baseA.id, "合规/个保法.md");
  assert.ok(pip.content.includes("另见 [[数据安全规范]] 与 `[[数据安全]]` 以及 [[数据安全规范#访问控制|访问控制要求]]。"), pip.content);
  // 手册：[[数据安全#访问控制|访问控制要求]] 被改写
  const handbook = await L.getLocalNote(USER_A, baseA.id, "合规/手册.md");
  assert.ok(handbook.content.includes("[[数据安全规范#访问控制|访问控制要求]]"), handbook.content);
  // 出境评估指引：[[数据安全]] 被改写
  const outbound = await L.getLocalNote(USER_A, baseA.id, "合规/出境/出境评估指引.md");
  assert.ok(outbound.content.includes("[[数据安全规范]]"), outbound.content);
  // 新名称的反链：个保法、手册、出境评估指引
  assert.deepEqual(
    renamed.backlinks.map((b) => b.note_id).sort(),
    ["合规/个保法.md", "合规/出境/出境评估指引.md", "合规/手册.md"],
  );
  // 个保法 的 tags/extra 在改写写回后保持
  assert.deepEqual(pip.tags, ["个人信息", "法律"]);
  assert.deepEqual(pip.aliases, ["个人信息保护法"]);
  // 手册的 extra frontmatter 不存在，写回后仍不产生多余 frontmatter
  const handbookOnDisk = fsx.read(rootA, "合规/手册.md");
  check(handbookOnDisk.startsWith("# 合规手册"), "无 tags/aliases/extra 的笔记改写后不应出现 frontmatter");

  // 3) 目录移动（标题不变）：不触发双链改写
  const moved = await L.updateLocalNote(USER_A, baseA.id, "合规/手册.md", { folder: "制度/汇编" });
  assert.equal(moved.id, "制度/汇编/手册.md");
  assert.equal(moved.folder, "制度/汇编");
  assert.equal(fsx.exists(rootA, "合规/手册.md"), false);
  assert.equal(fsx.exists(rootA, "制度/汇编/手册.md"), true);
  assert.ok(moved.content.includes("[[数据安全规范#访问控制|访问控制要求]]"));
  assert.deepEqual(moved.tags, []);

  // 4) 目标冲突：改为已存在标题 / 移动到已有同名文件 → duplicate，原笔记保持不动
  await expectLocalError(
    L.updateLocalNote(USER_A, baseA.id, "制度/汇编/手册.md", { title: "个保法" }),
    "duplicate",
  );
  await expectLocalError(
    L.updateLocalNote(USER_A, baseA.id, "制度/汇编/手册.md", { folder: "合规", title: "个保法" }),
    "duplicate",
  );
  assert.equal(fsx.exists(rootA, "制度/汇编/手册.md"), true, "冲突失败后原文件应保留");
  assert.equal((await L.getLocalNote(USER_A, baseA.id, "制度/汇编/手册.md")).title, "手册");

  // 5) 仅大小写重命名：允许，旧名删除、新名存在、内容完整、双链同步为大小写新写法
  const caseRenamed = await L.updateLocalNote(USER_A, baseA.id, "根目录笔记.md", { title: "根目录笔记ABC" });
  assert.equal(caseRenamed.id, "根目录笔记ABC.md");
  const lower = await L.updateLocalNote(USER_A, baseA.id, "根目录笔记ABC.md", { title: "根目录笔记abc" });
  assert.equal(lower.id, "根目录笔记abc.md");
  assert.equal(fsx.exists(rootA, "根目录笔记ABC.md"), false, "仅大小写重命名后旧名不应残留");
  assert.equal(fsx.exists(rootA, "根目录笔记abc.md"), true);
  assert.equal(lower.content, "只有正文");

  // 6) 更新标题时保留 alias/heading 写回；更新标题为含特殊字符被拒绝
  await expectLocalError(L.updateLocalNote(USER_A, baseA.id, "空笔记.md", { title: "a:b" }), "invalid");
  await expectLocalError(L.updateLocalNote(USER_A, baseA.id, "空笔记.md", { folder: "a/../b" }), "invalid");
  await expectLocalError(L.updateLocalNote(USER_A, baseA.id, "空笔记.md", { content: "x".repeat(K.MAX_NOTE_CHARS + 1) }), "invalid");
  await expectLocalError(L.updateLocalNote(USER_A, baseA.id, "不存在.md", { title: "x" }), "not_found");

  // 7) 批量更新 tags / aliases / extra 写盘往返
  const withMeta = await L.updateLocalNote(USER_A, baseA.id, "空笔记.md", {
    tags: [" 标签A ", "#标签B", "标签a"],
    aliases: ["别名一", "别名二"],
    extra_frontmatter: "source: test\nnested:\n  - a",
    content: "现在有正文了",
  });
  assert.deepEqual(withMeta.tags, ["标签A", "标签B"]);
  assert.deepEqual(withMeta.aliases, ["别名一", "别名二"]);
  assert.equal(withMeta.extra_frontmatter, "source: test\nnested:\n  - a");
  assert.equal(withMeta.content, "现在有正文了");
  const onDisk = fsx.read(rootA, "空笔记.md");
  assert.ok(onDisk.startsWith("---\ntags:\n  - 标签A\n  - 标签B\naliases:\n  - 别名一\n  - 别名二\nsource: test\nnested:\n  - a\n---\n现在有正文了\n"));
  const roundTrip = await L.getLocalNote(USER_A, baseA.id, "空笔记.md");
  assert.deepEqual(roundTrip.tags, withMeta.tags);
  assert.deepEqual(roundTrip.aliases, withMeta.aliases);
  assert.equal(roundTrip.extra_frontmatter, withMeta.extra_frontmatter);
});

test("deleteLocalNote：删文件、保留其他笔记中的链接为未解析、重复删除 not_found", async () => {
  const created = await L.createLocalNote(USER_A, baseA.id, {
    title: "待删除笔记",
    content: "会被删除的内容",
  });
  const linkNote = await L.createLocalNote(USER_A, baseA.id, {
    title: "引用待删除",
    content: "这里链接 [[待删除笔记]]。",
  });
  assert.equal(linkNote.links[0].target_id, created.id);
  const result = await L.deleteLocalNote(USER_A, baseA.id, created.id);
  assert.deepEqual(result, { deleted: true });
  assert.equal(fsx.exists(rootA, created.id), false);
  const after = await L.getLocalNote(USER_A, baseA.id, linkNote.id);
  assert.equal(after.content, "这里链接 [[待删除笔记]]。", "不自动改写其他笔记");
  assert.deepEqual(after.links, [{ title: "待删除笔记", target_id: null }], "链接保留为未解析");
  await expectLocalError(L.deleteLocalNote(USER_A, baseA.id, created.id), "not_found");
  await expectLocalError(L.deleteLocalNote(USER_B, baseA.id, linkNote.id), "not_found");
  await L.deleteLocalNote(USER_A, baseA.id, linkNote.id);
});

test("importLocalNotes：新增 / 跳过重名 / 校验 / overwrite / 批量 / 上限", async () => {
  const beforeCount = (await L.listLocalNotes(USER_A, baseA.id)).total;
  const items = [
    { title: "导入笔记一", folder: "导入/批次", content: "# 导入一\n\n正文一，引用 [[数据安全规范]]。", tags: ["导入"], aliases: ["导入1"], extra_frontmatter: "src: batch" },
    { title: "导入笔记二", content: "正文二", tags: [], aliases: [] },
    { title: "数据安全规范", content: "试图覆盖", tags: [] },
    { title: "坏/标题", content: "非法标题" },
    { title: "目录非法", folder: "a/../b", content: "非法目录" },
    { title: "导入笔记一", folder: "导入/其他", content: "批内重名" },
  ];
  const result = await L.importLocalNotes(USER_A, baseA.id, items, false);
  assert.equal(result.total, 6);
  assert.equal(result.created_count, 2, `应新建 2 篇，实际 ${result.created_count}`);
  assert.equal(result.skipped_count, 4);
  assert.equal(result.created.length, 2);
  assert.equal(result.skipped.length, 4);
  assert.deepEqual(result.created.map((n) => n.title), ["导入笔记一", "导入笔记二"]);
  assert.equal(result.created[0].id, "导入/批次/导入笔记一.md");
  assert.deepEqual(result.created[0].tags, ["导入"]);
  assert.ok(result.created[0].links.some((l) => l.title === "数据安全规范" && l.target_id === "数据安全规范.md"));
  assert.equal(result.skipped.filter((s) => s.reason === "同名笔记已存在").length, 2, "已有重名 + 批内重名");
  assert.ok(result.skipped.some((s) => s.title === "数据安全规范" && s.reason === "同名笔记已存在"));
  assert.ok(result.skipped.some((s) => s.title === "坏/标题" && s.reason.length > 0));
  assert.ok(result.skipped.some((s) => s.title === "目录非法" && s.reason.length > 0));
  assert.equal((await L.listLocalNotes(USER_A, baseA.id)).total, beforeCount + 2);

  // 写入的磁盘文件
  const importedOnDisk = fsx.read(rootA, "导入/批次/导入笔记一.md");
  assert.ok(importedOnDisk.includes("tags:\n  - 导入\n"));
  assert.ok(importedOnDisk.includes("aliases:\n  - 导入1\n"));
  assert.ok(importedOnDisk.includes("src: batch\n---\n# 导入一"));
  assert.ok(!importedOnDisk.includes("title:"));
  // 反链：数据安全规范 新增 导入笔记一
  const dataDetail = await L.getLocalNote(USER_A, baseA.id, "数据安全规范.md");
  assert.ok(dataDetail.backlinks.some((b) => b.note_id === "导入/批次/导入笔记一.md"));

  // overwrite=true：覆盖已有 + 批内同名后者覆盖前者
  const overwriteResult = await L.importLocalNotes(
    USER_A,
    baseA.id,
    [
      { title: "数据安全规范", folder: "合规/制度", content: "覆盖后的数据安全规范正文", tags: ["覆盖"] },
      { title: "导入笔记二", content: "正文二（覆盖版）", aliases: ["二"] },
    ],
    true,
  );
  assert.equal(overwriteResult.total, 2);
  assert.equal(overwriteResult.created_count, 2);
  assert.equal(overwriteResult.skipped_count, 0);
  assert.deepEqual(overwriteResult.created.map((n) => n.id).sort(), ["合规/制度/数据安全规范.md", "导入笔记二.md"]);
  assert.equal(fsx.exists(rootA, "数据安全规范.md"), false, "overwrite 时按新目录移动旧文件");
  assert.equal(fsx.exists(rootA, "合规/制度/数据安全规范.md"), true);
  const overwritten = await L.getLocalNote(USER_A, baseA.id, "合规/制度/数据安全规范.md");
  assert.equal(overwritten.content, "覆盖后的数据安全规范正文");
  assert.deepEqual(overwritten.tags, ["覆盖"]);
  const overwritten2 = await L.getLocalNote(USER_A, baseA.id, "导入笔记二.md");
  assert.equal(overwritten2.content, "正文二（覆盖版）");
  assert.deepEqual(overwritten2.aliases, ["二"]);
  // 标题未变（仅移动），其他笔记里的链接仍解析到新路径
  const pip = await L.getLocalNote(USER_A, baseA.id, "合规/个保法.md");
  assert.equal(pip.links.filter((l) => l.title === "数据安全规范")[0].target_id, "合规/制度/数据安全规范.md");
  // 恢复一个位于根目录的「数据安全规范」供后续测试使用（原路径 + 原正文 / 标签）
  await L.updateLocalNote(USER_A, baseA.id, "合规/制度/数据安全规范.md", {
    folder: "",
    content:
      "# 数据安全规范\n\n本规范规定了数据分类分级、加密存储与访问控制要求。\n\n参见 [[个保法#第二章|个人信息保护法]] 与 [[合规手册]]。",
    tags: ["数据安全", "制度"],
    aliases: ["数安规范"],
    extra_frontmatter: "owner: 法务部",
  });

  // overwrite=true 时批内重复项也跳过（与云端导入一致），仅首项生效
  const batchDup = await L.importLocalNotes(
    USER_A,
    baseA.id,
    [
      { title: "批内重复笔记", content: "第一份内容" },
      { title: "批内重复笔记", content: "第二份内容" },
    ],
    true,
  );
  assert.equal(batchDup.total, 2);
  assert.equal(batchDup.created_count, 1);
  assert.equal(batchDup.skipped_count, 1);
  assert.equal(batchDup.skipped[0].reason, "同名笔记已存在");
  assert.equal((await L.getLocalNote(USER_A, baseA.id, "批内重复笔记.md")).content, "第一份内容");
  await L.deleteLocalNote(USER_A, baseA.id, "批内重复笔记.md");

  // 超过 100 项 → limit
  await expectLocalError(
    L.importLocalNotes(USER_A, baseA.id, Array.from({ length: 101 }, (_, i) => ({ title: `批量${i}`, content: "x" }))),
    "limit",
  );
  // 空数组
  assert.deepEqual(await L.importLocalNotes(USER_A, baseA.id, []), {
    created: [],
    skipped: [],
    total: 0,
    created_count: 0,
    skipped_count: 0,
  });
});

test("searchLocalNotes / askLocalKnowledge：本地检索问答、quote 连续存在、空查询与校验", async () => {
  const empty = await L.searchLocalNotes(USER_A, baseA.id, "   ");
  assert.deepEqual(empty, { query: "", items: [], total: 0 });
  const found = await L.searchLocalNotes(USER_A, baseA.id, "数据分类分级", 5);
  assert.ok(found.items.length >= 1);
  assert.equal(found.items[0].note_id, "数据安全规范.md");
  assert.ok(found.items[0].snippet.includes("数据分类分级") || found.items[0].snippet.includes("加密存储"));
  assert.ok(found.items[0].snippet.length <= 170);
  assert.equal(found.query, "数据分类分级");
  assert.ok(found.total >= found.items.length);
  const limited = await L.searchLocalNotes(USER_A, baseA.id, "数据", 2);
  assert.ok(limited.items.length <= 2);
  const noHit = await L.searchLocalNotes(USER_A, baseA.id, "火星殖民计划");
  assert.deepEqual(noHit, { query: "火星殖民计划", items: [], total: 0 });

  const answered = await L.askLocalKnowledge(USER_A, baseA.id, "数据处理者应当采取哪些安全技术措施？", 5);
  assert.equal(answered.status, "answered");
  assert.equal(answered.engine, "local-extractive");
  assert.equal(answered.model, "");
  assert.equal(answered.prompt_version, "local-rag-v1");
  assert.ok(answered.answer.startsWith("以下为本地知识库中与问题最相关的原文摘录"));
  assert.ok(answered.citations.length >= 1 && answered.citations.length <= 3);
  assert.ok(answered.retrieved_count >= answered.citations.length && answered.retrieved_count <= 5);
  for (const citation of answered.citations) {
    assert.ok(citation.quote.length > 0 && citation.quote.length <= 200);
    const note = await L.getLocalNote(USER_A, baseA.id, citation.note_id);
    check(note.content.includes(citation.quote), `quote 应存在于对应笔记正文（${citation.note_id}）：${citation.quote.slice(0, 30)}…`);
    assert.equal(citation.note_id, note.id);
    assert.equal(citation.note_title, note.title);
    assert.ok(citation.index >= 1);
  }
  const insufficient = await L.askLocalKnowledge(USER_A, baseA.id, "火星殖民计划何时实施？");
  assert.equal(insufficient.status, "insufficient");
  assert.equal(insufficient.retrieved_count, 0);
  assert.deepEqual(insufficient.citations, []);
  assert.ok(insufficient.degraded_reason.length > 0);
  await expectLocalError(L.askLocalKnowledge(USER_A, baseA.id, "   "), "invalid");
  await expectLocalError(L.askLocalKnowledge(USER_A, baseA.id, "问".repeat(1001)), "invalid");
  await expectLocalError(L.askLocalKnowledge(USER_B, baseA.id, "数据安全"), "not_found");
});

test("本地数据仅在本机：模块加载与调用全程未命中网络哨兵", async () => {
  // 哨兵在 require 被测模块之前安装，因此这里同时覆盖“加载期发起请求”的情况
  assert.equal(
    networkSentinel.calls.length,
    0,
    `模块加载阶段不应发起网络请求：${networkSentinel.calls.join("; ")}`,
  );
  await L.listLocalBases(USER_A);
  await L.listLocalNotes(USER_A, baseA.id);
  await L.searchLocalNotes(USER_A, baseA.id, "数据安全");
  await L.askLocalKnowledge(USER_A, baseA.id, "数据安全要求");
  await L.createLocalNote(USER_A, baseA.id, { title: "离线笔记", content: "离线写入" });
  await L.deleteLocalNote(USER_A, baseA.id, "离线笔记.md");
  assert.deepEqual(networkSentinel.calls, [], "本地适配层不应调用 fetch / XHR / WebSocket / sendBeacon");
});

test("updateLocalBase / deleteLocalBase / rebindLocalBase：只动登记不动文件", async () => {
  await expectLocalError(L.updateLocalBase(USER_A, baseA.id, { name: "   " }), "invalid");
  await expectLocalError(L.updateLocalBase(USER_A, baseA.id, { name: "名".repeat(61) }), "invalid");
  const updated = await L.updateLocalBase(USER_A, baseA.id, { name: "合规知识库（改名）", description: "新说明" });
  assert.equal(updated.name, "合规知识库（改名）");
  assert.equal(updated.description, "新说明");
  assert.equal(updated.id, baseA.id, "ID 不变");
  assert.equal(updated.mode, "local");
  const listed = await L.listLocalBases(USER_A);
  assert.equal(listed[0].name, "合规知识库（改名）");
  await expectLocalError(L.updateLocalBase(USER_B, baseA.id, { name: "越权" }), "not_found");

  // rebind：换一个新文件夹，保留库名 / ID
  const newRoot = fsx.createRoot("重新绑定的文件夹");
  fsx.write(newRoot, "新库笔记.md", "# 新库\n\n重新绑定后的内容，参见 [[另一篇]]。\n");
  fsx.write(newRoot, "另一篇.md", "另一篇正文。\n");
  pickerState.root = newRoot;
  const rebound = await L.rebindLocalBase(USER_A, baseA.id);
  assert.equal(rebound.id, baseA.id);
  assert.equal(rebound.name, "合规知识库（改名）");
  assert.equal(rebound.folder_name, "重新绑定的文件夹");
  assert.equal(rebound.note_count, 2);
  assert.equal(rebound.permission, "granted");
  const reboundNotes = await L.listLocalNotes(USER_A, baseA.id);
  assert.deepEqual(reboundNotes.items.map((n) => n.id), ["另一篇.md", "新库笔记.md"]);
  assert.ok(fsx.exists(rootA, "数据安全规范.md"), "重新绑定不应影响旧文件夹中的文件");
  // 旧根目录的 prompt 状态不应影响新绑定
  const reboundAsk = await L.askLocalKnowledge(USER_A, baseA.id, "重新绑定的内容是什么");
  assert.equal(reboundAsk.status, "answered");
  assert.ok(reboundAsk.citations[0].quote.includes("重新绑定后的内容"));
  await expectLocalError(L.rebindLocalBase(USER_B, baseA.id), "not_found");

  // deleteLocalBase：只移登记，绝不删除本地文件
  const filesBefore = ["新库笔记.md", "另一篇.md"].map((rel) => fsx.read(newRoot, rel));
  await L.deleteLocalBase(USER_A, baseA.id);
  assert.deepEqual(await L.listLocalBases(USER_A), []);
  assert.deepEqual(["新库笔记.md", "另一篇.md"].map((rel) => fsx.read(newRoot, rel)), filesBefore, "删除登记不应删除文件");
  await expectLocalError(L.listLocalNotes(USER_A, baseA.id), "not_found");
  await expectLocalError(L.deleteLocalBase(USER_A, baseA.id), "not_found");
});

test("权限缺省（mock 无 queryPermission）视为 granted；文件超过 1 MB 跳过；最多 50 个登记", async () => {
  // 无 queryPermission / requestPermission 的极简 mock 目录
  const minimalRoot = {
    kind: "directory",
    name: "极简目录",
    async *entries() {
      yield [
        "简单笔记.md",
        {
          kind: "file",
          name: "简单笔记.md",
          async getFile() {
            return { text: async () => "极简正文", lastModified: 1700000005000, size: 12 };
          },
        },
      ];
      yield [
        "超大笔记.md",
        {
          kind: "file",
          name: "超大笔记.md",
          async getFile() {
            return { text: async () => "大".repeat(10), lastModified: 1700000006000, size: 2_000_000 };
          },
        },
      ];
    },
    async getDirectoryHandle() {
      throw domError("NotFoundError");
    },
    async getFileHandle() {
      throw domError("NotFoundError");
    },
    async removeEntry() {},
  };
  pickerState.root = minimalRoot;
  const base = await L.createLocalBase(USER_B, "极简本地库", "");
  assert.equal(base.permission, "granted");
  assert.equal(base.note_count, 1, "超过 1 MB 的文件应跳过");
  const list = await L.listLocalNotes(USER_B, base.id);
  assert.equal(list.items[0].title, "简单笔记");
  const minimalDetail = await L.getLocalNote(USER_B, base.id, "简单笔记.md");
  assert.equal(minimalDetail.content, "极简正文");
  const ask = await L.askLocalKnowledge(USER_B, base.id, "极简正文");
  assert.equal(ask.status, "answered");
  assert.ok(ask.citations[0].quote.includes("极简正文"));

  // 登记上限：USER_B 已有 1 个，再建 49 个后第 51 个应 limit（用轻量目录避免重复的 1 MB 警告）
  const limitRoot = fsx.createRoot("限额测试目录");
  fsx.write(limitRoot, "限额笔记.md", "限额测试正文");
  pickerState.root = limitRoot;
  for (let i = 0; i < 49; i++) {
    await L.createLocalBase(USER_B, `批量库${i}`, "");
  }
  assert.equal((await L.listLocalBases(USER_B)).length, 50);
  await expectLocalError(L.createLocalBase(USER_B, "第 51 个", ""), "limit");
  // 其他用户不受影响
  assert.equal((await L.listLocalBases(USER_A)).length, 0);
});

test("本地扫描深度上限：超过 8 层目录的文件不加载", async () => {
  const deepRoot = fsx.createRoot("深层目录");
  const deepPath = Array.from({ length: 9 }, (_, i) => `层${i + 1}`).join("/");
  fsx.write(deepRoot, `${deepPath}/太深.md`, "第 9 层目录的笔记");
  fsx.write(deepRoot, `${Array.from({ length: 8 }, (_, i) => `层${i + 1}`).join("/")}/第八层.md`, "第 8 层目录的笔记");
  pickerState.root = deepRoot;
  const deepBase = await L.createLocalBase("user-deep", "深层目录库", "");
  assert.equal(deepBase.note_count, 1, "只应加载第 8 层及以内的文件");
  const deepNotes = await L.listLocalNotes("user-deep", deepBase.id);
  assert.equal(deepNotes.items[0].title, "第八层");
  assert.ok(deepNotes.items[0].folder.split("/").length === 8);
});

/* -------------------------------------------------------------------------- */
/*                                   运行                                     */
/* -------------------------------------------------------------------------- */

try {
  // 用例失败后把共享本地 fixture 恢复到基线，避免后续用例因脏状态产生级联失败（审核 medium #42）
  let fixtureDirty = false;
  for (const { name, fn } of tests) {
    if (fixtureDirty) {
      try {
        await rebuildLocalFixture();
        fixtureDirty = false;
        console.log("      已重建本地 fixture 基线");
      } catch (error) {
        console.log(`      本地 fixture 重建失败：${error && error.message}`);
      }
    } else {
      // 用例之间不共享 picker 模式与调用记录（root 由各用例按需设置）
      pickerState.mode = "ok";
      pickerState.calls.length = 0;
    }
    try {
      await fn();
      passed += 1;
      console.log(`  ok  ${name}`);
    } catch (error) {
      fixtureDirty = true;
      failures.push({ name, error });
      console.log(`FAIL  ${name}`);
      console.log(`      ${error && error.stack ? error.stack.split("\n").slice(0, 6).join("\n      ") : error}`);
    }
  }
} finally {
  try {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  } catch {
    /* ignore */
  }
}

console.log(`\n${passed}/${tests.length} 组测试通过，${failures.length} 组失败`);
if (failures.length > 0) {
  console.log("失败用例：" + failures.map((f) => f.name).join("；"));
  process.exitCode = 1;
}
