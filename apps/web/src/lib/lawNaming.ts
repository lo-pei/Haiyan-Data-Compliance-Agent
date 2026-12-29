// CR-20261229-004：外国法显示名统一（一国/一州内一致）。
// 规则见 docs/法规数据库维护规范.md §2.3：
//   中文译名（原文名/通用英文缩写）；美国州/市用全称；英国/澳/加不用《》年份式；
//   同一法域内统一；原文名/缩写保留在括号内，不把版本日期写入标题。

const CHINESE_JURISDICTIONS = new Set(["中国", "中国香港", "中国澳门", "中国台湾"]);

const FOREIGN_TITLE_EXACT: Record<string, string> = {
  "伊利诺伊 HB 3773（AI 招聘）": "伊利诺伊州 HB 3773（AI 招聘法）",
  "加州数据经纪商删除法案（Delete Act）": "加利福尼亚州数据经纪商删除法（Delete Act）",
  "加州 CCPA 规则修订（网络安全审计、风险评估与 ADMT 规则）":
    "加利福尼亚州 CCPA 规则修订（网络安全审计、风险评估与 ADMT 规则）",
  "加州数据经纪商注册与便捷删除机制条例（DROP 条例）":
    "加利福尼亚州数据经纪商注册与便捷删除机制条例（DROP 条例）",
  "科罗拉多人工智能法案（SB 24-205，已被 SB 26-189 取代）":
    "科罗拉多州人工智能法案（SB 24-205，已被 SB 26-189 取代）",
  "纽约 RAISE Act": "纽约州 RAISE 法案（RAISE Act）",
  "纽约市 Local Law 144（自动化就业决策工具）":
    "纽约市自动化就业决策工具法（Local Law 144）",
  "UK GDPR 与《2018 年数据保护法》": "英国 GDPR 与 2018 年数据保护法",
  "《2023 年在线安全法》": "2023 年在线安全法（Online Safety Act 2023）",
  "《2025 年数据（使用与访问）法》（DUAA）": "2025 年数据（使用与访问）法（DUAA）",
  "《1988 年隐私法》": "1988 年隐私法（Privacy Act 1988）",
  "《2024 年隐私与其他立法修正法》": "2024 年隐私与其他立法修正法（Privacy and Other Legislation Amendment Act 2024）",
  "《2003 年反垃圾信息法》": "2003 年反垃圾信息法（Spam Act 2003）",
  "《2000 年信息技术法》与 SPDI 规则": "2000 年信息技术法（Information Technology Act 2000）与 SPDI 规则",
  "Bill C-27（CPPA/AIDA）": "加拿大 C-27 号法案（CPPA/AIDA）",
  "PIPEDA": "加拿大个人数据保护与电子文档法（PIPEDA）",
  "魁北克第 25 号法案": "魁北克省第 25 号法案（Law 25）",
  "位置信息保护及利用等关于法律": "位置信息保护及利用等相关法律（Location Information Act）",
  "个人信息保护法施行规则（PPC规则）": "个人信息保护法施行规则（PPC 规则）",
  "FTC 法第 5 条": "联邦贸易委员会法第 5 条（FTC Act § 5）",
  "FTC健康违规通知规则": "FTC 健康违规通知规则（FTC Health Breach Notification Rule）",
};

export function isChineseJurisdiction(rawJur: string): boolean {
  return CHINESE_JURISDICTIONS.has(rawJur) || (rawJur || "").startsWith("中国");
}

/**
 * 统一外国法显示名；中国法律/法规/规章保持原名（版本后缀由原件命名规范负责）。
 * 只做显示归一，不改数据库原名；旧名/原文名保留用于检索与别名。
 */
export function normalizeForeignLawTitle(title: string, rawJur: string): string {
  if (!title || isChineseJurisdiction(rawJur)) return title;
  let next = FOREIGN_TITLE_EXACT[title] ?? title;
  if (rawJur === "美国") {
    next = next
      .replace(/^加州/, "加利福尼亚州")
      .replace(/^纽约 (?!市|州)/, "纽约州 ")
      .replace(/^伊利诺伊 /, "伊利诺伊州 ")
      .replace(/^科罗拉多(?!州)/, "科罗拉多州");
  }
  // 英国/澳大利亚等不再使用《YYYY 年…》年份式书名号；统一为「YYYY 年 + 中文法名」。
  if (rawJur === "英国" || rawJur === "澳大利亚" || rawJur === "印度") {
    next = next.replace(/《([^》]+)》/g, "$1");
  }
  next = next
    .replace(/(\d{4})年/g, "$1 年")
    .replace(/([A-Za-z0-9])([\u4e00-\u9fff])/g, "$1 $2")
    .replace(/([\u4e00-\u9fff])([A-Za-z0-9])/g, "$1 $2")
    .replace(/\s+/g, " ")
    .trim();
  return next;
}


/** 法规库页面展示用简称：仅显示层缩写，不改库内标题/元数据/目录（CR-20261229-007）。 */
export function abbreviateLawTitle(title: string): string {
  return (title || "")
    .replaceAll("全国人民代表大会常务委员会", "全人常")
    .replaceAll("全国人大常委会", "全人常");
}

/** 检索结果列中的日期仅显示 YYYY-MM-DD，保证固定列宽对齐；原始完整值保留在 tooltip。 */
export function shortLawDate(value: string | null | undefined, fallback = "—"): string {
  const match = /(\d{4}-\d{2}-\d{2})/.exec(value || "");
  if (match) return match[1];
  const text = (value || "").trim();
  return text && text !== "未知" ? text : fallback;
}
