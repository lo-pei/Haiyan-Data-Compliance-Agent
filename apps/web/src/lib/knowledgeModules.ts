// 知识库模块划分：把「法条查询」系列分库归入「法律法规库」大模块，其余归入「自定义知识库」。

export const LAW_BASE_PREFIX = "法条查询 · ";
export const CASE_BASE_PREFIX = "案例查询 · ";

/** 案例数据库分库：名称以「案例查询 · 」开头；与法条分库、自定义知识库互不混入。 */
export function isCaseLibraryBaseName(name: string): boolean {
  return (name || "").trim().startsWith(CASE_BASE_PREFIX);
}

export type LawRegion = "中国" | "欧盟" | "美国" | "韩国" | "其他国际";

export const LAW_REGIONS: LawRegion[] = ["中国", "欧盟", "美国", "韩国", "其他国际"];

export function isLawLibraryBaseName(name: string): boolean {
  return (name || "").startsWith(LAW_BASE_PREFIX);
}

/** 按分知识库名称判断法域大区（用于跨分库筛选/检索时减少不必要的请求）。 */
export function lawRegionOfBaseName(name: string): LawRegion {
  if (name === "法条查询 · 中国") return "中国";
  if (name.startsWith("法条查询 · 欧盟")) return "欧盟";
  if (name.startsWith("法条查询 · 美国")) return "美国";
  if (name === "法条查询 · 韩国") return "韩国";
  return "其他国际";
}

/**
 * 顶部页面标签用法律简称（CR-447）：
 * - 中华人民共和国… → 去掉国名前缀（民法典 / 个人信息保护法 / 数据安全法…）；
 * - 全国人民代表大会常务委员会 → 全人常；全国人民代表大会 → 全国人大；
 * - 最高人民法院 → 最高法；最高人民检察院 → 最高检；
 * - 其他常见机关简称：国家网信办 / 市场监管总局 / 国标委 / 国办。
 * 仅用于标签展示；列表与正文标题仍保留完整法定名称。
 */
export function simplifyLawName(title: string): string {
  let text = (title || "").trim();
  text = text.replace(/^中华人民共和国/, "");
  const abbreviations: [RegExp, string][] = [
    [/全国人民代表大会常务委员会/g, "全人常"],
    [/全国人民代表大会/g, "全国人大"],
    [/最高人民法院/g, "最高法"],
    [/最高人民检察院/g, "最高检"],
    [/国家互联网信息办公室/g, "国家网信办"],
    [/国家市场监督管理总局/g, "市场监管总局"],
    [/国家标准化管理委员会/g, "国标委"],
    [/国务院办公厅/g, "国办"],
  ];
  for (const [pattern, short] of abbreviations) {
    text = text.replace(pattern, short);
  }
  return text.trim() || title;
}

/** 按笔记所在文件夹（法域/层级）判断法域大区。 */
export function lawRegionOfFolder(folder: string): LawRegion {
  const top = (folder || "").split("/")[0] || "";
  if (["中国", "中国香港", "中国澳门", "中国台湾"].includes(top)) return "中国";
  if (top === "欧盟" || top === "美国" || top === "韩国") return top;
  return "其他国际";
}
