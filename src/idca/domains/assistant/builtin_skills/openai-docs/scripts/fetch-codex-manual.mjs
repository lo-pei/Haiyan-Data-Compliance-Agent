#!/usr/bin/env node
import {
  access,
  mkdir,
  readFile,
  rename,
  rm,
  stat,
  writeFile,
} from "node:fs/promises";
import { constants as fsConstants, realpathSync } from "node:fs";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import path from "node:path";
import process from "node:process";
import { fileURLToPath, pathToFileURL } from "node:url";
import { inspect, promisify } from "node:util";

const DEFAULT_MANUAL_URL =
  "https://developers.openai.com/codex/codex-manual.md";
const DEFAULT_CACHE_DIR_NAME = "openai-docs-cache";
const CACHE_FILE_NAME = "codex-manual.md";
const OUTLINE_FILE_NAME = "codex-manual.outline.md";
const HASH_HEADER = "x-content-sha256";
const USER_AGENT = "codex-openai-docs";
const execFileAsync = promisify(execFile);

class ManualFetchError extends Error {
  constructor(message, options) {
    super(message, options);
    this.name = "ManualFetchError";
  }
}

const sha256 = (value) => createHash("sha256").update(value).digest("hex");

const withTimeout = async (promiseFactory, timeoutMs) => {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await promiseFactory(controller.signal);
  } finally {
    clearTimeout(timeout);
  }
};

const proxyConfigured = () =>
  process.env.HTTP_PROXY ||
  process.env.HTTPS_PROXY ||
  process.env.http_proxy ||
  process.env.https_proxy;

const responseHeaders = (headers) => ({
  get(name) {
    return headers.get(name.toLowerCase()) ?? null;
  },
});

const makeResponse = ({ body, headers, status }) => ({
  headers: responseHeaders(headers),
  ok: status >= 200 && status < 300,
  status,
  // CR-20261231-023：保留响应原始字节。远端 x-content-sha256 是对字节计算的，
  // 先解码成字符串再哈希会在 BOM / 非 UTF-8 字节上得出不同结果（审核 #112）。
  async bytes() {
    return Buffer.isBuffer(body) ? body : Buffer.from(body, "utf8");
  },
  async text() {
    return Buffer.isBuffer(body) ? body.toString("utf8") : body;
  },
});

const parseCurlHeaders = (rawHeaders) => {
  const normalized = rawHeaders.replace(/\r\n/g, "\n").trim();
  const blocks = normalized.split(/\n\n+/).filter(Boolean);
  const headerBlock = [...blocks]
    .reverse()
    .find((block) => block.startsWith("HTTP/"));

  if (!headerBlock) {
    throw new ManualFetchError("curl did not return HTTP response headers.");
  }

  const [statusLine, ...lines] = headerBlock.split("\n");
  const statusMatch = /^HTTP\/\S+\s+(\d{3})/.exec(statusLine);
  if (!statusMatch) {
    throw new ManualFetchError(
      `Could not parse HTTP status from curl response: ${statusLine}`,
    );
  }

  const headers = new Map();
  lines.forEach((line) => {
    const separator = line.indexOf(":");
    if (separator === -1) return;
    const name = line.slice(0, separator).trim().toLowerCase();
    const value = line.slice(separator + 1).trim();
    headers.set(name, value);
  });

  return {
    headers,
    status: Number(statusMatch[1]),
  };
};

const tempFilePath = (cacheDir, suffix) =>
  path.join(
    cacheDir,
    `.fetch-codex-manual-${process.pid}-${Date.now()}-${Math.random()
      .toString(16)
      .slice(2)}${suffix}`,
  );

// curl 会把以 - 开头的参数当作选项，fetch 也不支持 file:；统一在这里校验 scheme。
const assertHttpUrl = (value) => {
  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    throw new ManualFetchError(`Manual URL is not a valid URL: ${value}`);
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new ManualFetchError(`Manual URL must use http(s): ${value}`);
  }
  return parsed.href;
};

const requestManualWithCurl = async (url, { cacheDir, method, timeoutMs }) => {
  const safeUrl = assertHttpUrl(url);
  const headerPath = tempFilePath(cacheDir, ".headers");
  const bodyPath = tempFilePath(cacheDir, ".body");
  const curlNames =
    process.platform === "win32" ? ["curl.exe", "curl"] : ["curl"];
  const args = [
    "--silent",
    "--show-error",
    "--location",
    "--dump-header",
    headerPath,
    "--output",
    bodyPath,
    "--user-agent",
    USER_AGENT,
    "--max-time",
    String(Math.max(1, Math.ceil(timeoutMs / 1000))),
  ];

  if (method === "HEAD") {
    args.push("--head");
  } else {
    args.push("--request", method);
  }
  // -- 结束选项解析，URL 不会被当成 -K/--config 之类的 curl 参数
  args.push("--", safeUrl);

  let lastError;
  for (const curlName of curlNames) {
    try {
      await execFileAsync(curlName, args, { windowsHide: true });
      const [rawHeaders, body] = await Promise.all([
        readFile(headerPath, "utf8"),
        readFile(bodyPath),
      ]);
      const { headers, status } = parseCurlHeaders(rawHeaders);
      return makeResponse({ body, headers, status });
    } catch (error) {
      lastError = error;
      if (error?.code !== "ENOENT") break;
    } finally {
      await Promise.all([
        rm(headerPath, { force: true }),
        rm(bodyPath, { force: true }),
      ]);
    }
  }

  if (lastError?.code === "ENOENT") {
    throw new ManualFetchError("curl is unavailable in this environment.", {
      cause: lastError,
    });
  }
  throw new ManualFetchError(`${method} ${url} could not be fetched.`, {
    cause: lastError,
  });
};

const requestManualWithFetch = async (url, { method, timeoutMs }) => {
  const safeUrl = assertHttpUrl(url);
  if (typeof fetch !== "function") {
    throw new ManualFetchError(
      "Native fetch is unavailable in this Node runtime.",
    );
  }

  return withTimeout(async (signal) => {
    const response = await fetch(safeUrl, {
      method,
      headers: { "User-Agent": USER_AGENT },
      signal,
    });
    if (!response.ok || method === "HEAD") return response;
    // Keep body reads inside both the timeout and transport fallback.
    return makeResponse({
      body: Buffer.from(await response.arrayBuffer()),
      headers: response.headers,
      status: response.status,
    });
  }, timeoutMs);
};

const requestManual = async (url, { cacheDir, method, timeoutMs }) => {
  const preferCurl = Boolean(proxyConfigured()) || typeof fetch !== "function";
  const transports = preferCurl
    ? [
        () => requestManualWithCurl(url, { cacheDir, method, timeoutMs }),
        () => requestManualWithFetch(url, { method, timeoutMs }),
      ]
    : [
        () => requestManualWithFetch(url, { method, timeoutMs }),
        () => requestManualWithCurl(url, { cacheDir, method, timeoutMs }),
      ];

  let lastError;
  for (const transport of transports) {
    try {
      const response = await transport();
      if (!response.ok) {
        throw new ManualFetchError(
          `${method} ${url} failed with HTTP ${response.status}.`,
        );
      }
      return response;
    } catch (error) {
      lastError = error;
    }
  }

  throw new ManualFetchError(`${method} ${url} could not be fetched.`, {
    cause: lastError,
  });
};

// CR-20261231-020：远端没有声明 x-content-sha256（例如 HEAD 被 405/501 拒绝，或 CDN
// 扣掉该头）时返回 null，由调用方退回「GET 后按正文自身校验」的模式（审核 #72）。
const readHeaderSha = (response) => {
  const value = response.headers.get(HASH_HEADER);
  if (!value || !/^[a-f0-9]{64}$/i.test(value)) {
    return null;
  }
  return value.toLowerCase();
};

const nearestExistingParent = async (target) => {
  let current = target;
  while (true) {
    try {
      const info = await stat(current);
      return info.isDirectory() ? current : null;
    } catch (error) {
      if (error?.code !== "ENOENT") return null;
    }

    const parent = path.dirname(current);
    if (parent === current) return null;
    current = parent;
  }
};

const usableCacheDir = async (cacheDir) => {
  if (!cacheDir) return null;
  const resolved = path.resolve(cacheDir);

  const parent = await nearestExistingParent(resolved);
  if (!parent) return null;

  try {
    await access(parent, fsConstants.W_OK | fsConstants.X_OK);
  } catch {
    return null;
  }

  return resolved;
};

// CR-20261231-020：POSIX 上用 uid 限定默认缓存目录名，避免共享 /tmp 下固定目录名
// 被其他用户抢先占用（审核 #69）；Windows 的 %TEMP% 已是用户私有目录。
const defaultCacheDirName = () => {
  if (process.platform === "win32") return DEFAULT_CACHE_DIR_NAME;
  const uid = typeof process.getuid === "function" ? process.getuid() : null;
  return uid === null ? DEFAULT_CACHE_DIR_NAME : `${DEFAULT_CACHE_DIR_NAME}-${uid}`;
};

const defaultCacheDirCandidates = () => {
  const candidates = [];
  const seen = new Set();
  const pushCandidate = (candidate) => {
    if (!candidate || seen.has(candidate)) return;
    seen.add(candidate);
    candidates.push(candidate);
  };

  // CR-20261231-020：共享临时目录（/tmp、/private/tmp）用固定目录名时，同机其他用户
  // 可以抢先创建同名目录或预置缓存文件；POSIX 上按 uid 区分，Windows 的 %TEMP% 本身
  // 已是用户私有目录，保持原名（审核 #69）。
  const cacheDirName = defaultCacheDirName();

  [process.env.TMPDIR, process.env.TEMP, process.env.TMP].forEach((baseDir) => {
    if (baseDir) {
      pushCandidate(path.join(baseDir, cacheDirName));
    }
  });

  if (process.platform !== "win32") {
    pushCandidate(`/private/tmp/${cacheDirName}`);
    pushCandidate(`/tmp/${cacheDirName}`);
  }

  return candidates;
};

const resolveCacheDir = async (cacheDir) => {
  if (cacheDir) {
    return usableCacheDir(cacheDir);
  }

  for (const candidate of defaultCacheDirCandidates()) {
    const usable = await usableCacheDir(candidate);
    if (usable) return usable;
  }

  return null;
};

const cacheFilePath = (cacheDir) => path.join(cacheDir, CACHE_FILE_NAME);

const outlineFilePath = (cacheDir) => path.join(cacheDir, OUTLINE_FILE_NAME);

const manualLines = (manual) => {
  const lines = manual.replace(/\r\n/g, "\n").split("\n");
  if (lines[lines.length - 1] === "") lines.pop();
  return lines;
};

const sectionTitle = (rawTitle) =>
  rawTitle
    .replace(/\s+#+\s*$/, "")
    .replace(/\s+/g, " ")
    .trim();

const buildOutline = (manual) => {
  const lines = manualLines(manual);
  const headings = [];
  // CR-20261231-020：围栏按「字符 + 长度」配对。原实现任何 ``` 或 ~~~ 行都无条件翻转
  // 状态，混用两种围栏或出现更长的围栏（````）时会把围栏内的 # 当成真标题（审核 #70）。
  let fence = null;

  lines.forEach((line, index) => {
    const fenceMatch = /^ {0,3}(`{3,}|~{3,})/.exec(line);
    if (fenceMatch) {
      const marker = fenceMatch[1];
      if (!fence) {
        fence = { char: marker[0], length: marker.length };
      } else if (marker[0] === fence.char && marker.length >= fence.length) {
        fence = null;
      }
      return;
    }
    if (fence) return;

    const match = /^(#{1,6})\s+(.+?)\s*$/.exec(line);
    if (!match) return;

    const level = match[1].length;
    if (level < 2 || level > 3) return;

    headings.push({
      level,
      title: sectionTitle(match[2]),
      startLine: index + 1,
      endLine: lines.length,
    });
  });

  for (let index = 0; index < headings.length; index += 1) {
    const heading = headings[index];
    const nextPeer = headings
      .slice(index + 1)
      .find((candidate) => candidate.level <= heading.level);
    if (nextPeer) {
      heading.endLine = nextPeer.startLine - 1;
    }
  }

  if (headings.length === 0) {
    return {
      headingCount: 0,
      lineCount: lines.length,
      text: "No markdown headings found.",
    };
  }

  const minLevel = Math.min(...headings.map((heading) => heading.level));
  return {
    headingCount: headings.length,
    lineCount: lines.length,
    text: headings
      .map((heading) => {
        const indent = "  ".repeat(heading.level - minLevel);
        return `${indent}- ${heading.title} (lines ${heading.startLine}-${heading.endLine})`;
      })
      .join("\n"),
  };
};

const outlineMarkdown = (outline) =>
  `# Codex Manual Outline\n\n${outline.text}\n`;

const manualStatusLine = (status) =>
  status.cacheStatus === "hit"
    ? "Manual status: local manual was already current."
    : "Manual status: local manual was updated.";

const formatResult = ({ status, outlineText }) =>
  [
    `Manual path: ${status.manualPath}`,
    `Outline path: ${status.outlinePath}`,
    manualStatusLine(status),
    "",
    outlineText,
  ].join("\n");

// 远端正文可能带 UTF-8 BOM；哈希按字节算（保留 BOM），但解析大纲前要剥掉，
// 否则首行的 "# 标题" 会变成 "\uFEFF# 标题" 而漏掉一级标题。
const decodeManual = (bytes) =>
  (Buffer.isBuffer(bytes) ? bytes.toString("utf8") : String(bytes)).replace(
    /^\uFEFF/,
    "",
  );

const readCachedManual = async (cacheDir, expectedSha256) => {
  try {
    // 同样按字节校验：缓存文件是远端正文的原样副本（审核 #112）。
    const bytes = await readFile(cacheFilePath(cacheDir));
    if (sha256(bytes) !== expectedSha256) return null;
    return { text: decodeManual(bytes), bytes };
  } catch {
    return null;
  }
};

const RENAME_RETRY_CODES = new Set(["EEXIST", "EPERM", "EBUSY"]);

// 多个进程可能同时刷新同一缓存目录：先写唯一临时文件再原子 rename。
// Windows 上目标被占用时会报 EPERM/EBUSY，退避重试后仍有冲突说明另一个进程
// 已写入完整文件，保留现有缓存即可；临时文件在 finally 里清理。
const renameIntoPlace = async (tmpPath, targetPath) => {
  for (let attempt = 1; attempt <= 3; attempt += 1) {
    try {
      await rename(tmpPath, targetPath);
      return;
    } catch (error) {
      if (!RENAME_RETRY_CODES.has(error?.code)) throw error;
      if (attempt === 3) return;
      await new Promise((resolve) => setTimeout(resolve, 50 * attempt));
    }
  }
};

const writeFileAtomically = async (targetPath, content) => {
  const cacheDir = path.dirname(targetPath);
  await mkdir(cacheDir, { recursive: true });
  const tmpPath = tempFilePath(cacheDir, `.${path.basename(targetPath)}.tmp`);
  try {
    // content 可以是字符串（大纲）或 Buffer（远端正文原件），不强制编码。
    await writeFile(tmpPath, content);
    await renameIntoPlace(tmpPath, targetPath);
  } finally {
    await rm(tmpPath, { force: true });
  }
};

const writeCachedManual = async (cacheDir, manual) => {
  await writeFileAtomically(cacheFilePath(cacheDir), manual);
};

const writeOutline = async (cacheDir, outlineText) => {
  await writeFileAtomically(outlineFilePath(cacheDir), outlineText);
};

const fetchCodexManual = async ({
  manualUrl = DEFAULT_MANUAL_URL,
  cacheDir,
  timeoutMs = 30000,
} = {}) => {
  const resolvedCacheDir = await resolveCacheDir(cacheDir);
  if (!resolvedCacheDir) {
    throw new ManualFetchError(
      "Manual cache directory is unavailable; pass --cache-dir to override or use OpenAI Docs MCP fallback.",
    );
  }
  await mkdir(resolvedCacheDir, { recursive: true });

  // CR-20261231-020：HEAD 被 CDN 拒绝（405/501）或远端没有 x-content-sha256 时都不再
  // 直接失败，改为尽力取 hash：HEAD → GET header → 仅正文（审核 #72）。
  let headSha256 = null;
  try {
    const headResponse = await requestManual(manualUrl, {
      cacheDir: resolvedCacheDir,
      method: "HEAD",
      timeoutMs,
    });
    headSha256 = readHeaderSha(headResponse);
  } catch {
    headSha256 = null;
  }

  const manualPath = cacheFilePath(resolvedCacheDir);
  const outlinePath = outlineFilePath(resolvedCacheDir);
  const checkedAt = new Date().toISOString();

  // 没有远端 hash 就无法判断本地缓存是否新鲜，此时直接重新抓取正文。
  const cachedManual = headSha256
    ? await readCachedManual(resolvedCacheDir, headSha256)
    : null;
  let manualText = cachedManual ? cachedManual.text : null;
  let manualBytes = cachedManual ? cachedManual.bytes : null;
  const cacheStatus = manualText === null ? "updated" : "hit";
  let declaredSha256 = headSha256;
  let hashSource = headSha256 ? "header" : "unverified";
  if (manualText === null) {
    const getResponse = await requestManual(manualUrl, {
      cacheDir: resolvedCacheDir,
      method: "GET",
      timeoutMs,
    });
    const getSha256 = readHeaderSha(getResponse);
    if (headSha256 && getSha256 && getSha256 !== headSha256) {
      throw new ManualFetchError(
        `${HASH_HEADER} changed between HEAD and GET for ${manualUrl}.`,
      );
    }

    manualBytes = await getResponse.bytes();
    manualText = decodeManual(manualBytes);
    declaredSha256 = headSha256 ?? getSha256;
    if (headSha256) {
      hashSource = "header";
    } else if (getSha256) {
      hashSource = "get-header";
    }
    if (declaredSha256 && sha256(manualBytes) !== declaredSha256) {
      throw new ManualFetchError(
        `${HASH_HEADER} did not match the fetched manual body for ${manualUrl}.`,
      );
    }

    await writeCachedManual(resolvedCacheDir, manualBytes);
  }

  const outline = buildOutline(manualText);
  const outlineText = outlineMarkdown(outline);
  await writeOutline(resolvedCacheDir, outlineText);

  return {
    outlineText,
    status: {
      manualUrl,
      headerSha256: headSha256,
      fetchedManualSha256: sha256(manualBytes),
      manualHashMatches: Boolean(declaredSha256),
      hashSource,
      cacheStatus,
      cacheDir: resolvedCacheDir,
      manualPath,
      outlinePath,
      checkedAt,
      lineCount: outline.lineCount,
      headingCount: outline.headingCount,
    },
  };
};

// CR-20261231-020：`--manual-url --status-json` 这类缺值写法原来会把下一个开关当成
// 值（例如把 "--status-json" 当作缓存目录静默创建），现在显式报错（审核 #73）。
const takeOptionValue = (argv, index, flag) => {
  const value = argv[index + 1];
  if (value === undefined || value.startsWith("--")) {
    throw new ManualFetchError(`${flag} requires a value.`);
  }
  return value;
};

const parseArgs = (argv) => {
  const args = {
    manualUrl: DEFAULT_MANUAL_URL,
    cacheDir: undefined,
    timeoutMs: 30000,
    statusJson: false,
  };

  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === "--manual-url") {
      args.manualUrl = takeOptionValue(argv, index, arg);
      index += 1;
    } else if (arg === "--cache-dir") {
      args.cacheDir = takeOptionValue(argv, index, arg);
      index += 1;
    } else if (arg === "--timeout-ms") {
      args.timeoutMs = Number(takeOptionValue(argv, index, arg));
      index += 1;
    } else if (arg === "--status-json") {
      args.statusJson = true;
    } else {
      throw new ManualFetchError(`Unknown argument: ${arg}`);
    }
  }

  if (!args.manualUrl) {
    throw new ManualFetchError("--manual-url cannot be empty.");
  }
  args.manualUrl = assertHttpUrl(args.manualUrl);
  if (!Number.isFinite(args.timeoutMs) || args.timeoutMs <= 0) {
    throw new ManualFetchError("--timeout-ms must be a positive number.");
  }

  return args;
};

const main = async () => {
  const args = parseArgs(process.argv.slice(2));
  const { outlineText, status } = await fetchCodexManual(args);

  process.stdout.write(formatResult({ status, outlineText }));

  if (args.statusJson) {
    console.error(JSON.stringify(status));
  }
};

const envProxyHint = () => {
  if (proxyConfigured()) {
    return "Hint: proxy env vars are present. This helper prefers `curl` in proxied sessions; if requests still fail, verify `curl` is installed and the proxy configuration is valid.";
  }
  if (typeof fetch !== "function") {
    return "Hint: native fetch is unavailable in this Node runtime. Install `curl` or use a newer Node version to fetch the manual.";
  }
  if (process.platform === "win32") {
    return "Hint: on Windows, pass a cache dir under `%TEMP%` or `%TMP%`.";
  }
  return null;
};

const formatErrorDetails = (error) => {
  const details = inspect(error, {
    breakLength: 120,
    colors: false,
    compact: false,
    depth: 8,
  });
  if (!error?.cause) {
    return details;
  }

  return `${details}\n\nCause:\n${inspect(error.cause, {
    breakLength: 120,
    colors: false,
    compact: false,
    depth: 8,
  })}`;
};

const isCliEntrypoint = () => {
  const entrypoint = process.argv[1];
  if (!entrypoint) {
    return false;
  }

  if (pathToFileURL(entrypoint).href === import.meta.url) {
    return true;
  }

  // CR-20261231-020：通过符号链接调用（node_modules/.bin/、软链接安装）时 argv[1] 是
  // 链接路径，而 import.meta.url 是真实路径，直接比较会让 CLI 静默不执行（审核 #74）。
  try {
    return (
      realpathSync(entrypoint) === realpathSync(fileURLToPath(import.meta.url))
    );
  } catch {
    return false;
  }
};

if (isCliEntrypoint()) {
  main().catch((error) => {
    console.error(`Error: ${error.message}`);
    const hint = envProxyHint();
    if (hint) {
      console.error(hint);
    }
    console.error("");
    console.error("Details:");
    console.error(formatErrorDetails(error));
    process.exitCode = 1;
  });
}

export { DEFAULT_MANUAL_URL, fetchCodexManual };
