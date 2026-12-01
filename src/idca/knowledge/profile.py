"""文档画像：场景词表由规则反向声明，避免画像与规则两套词表失配。"""

from dataclasses import dataclass, field

from idca.rules.dsl import Predicate, Rule

TRAIT_LABELS: dict[str, str] = {
    "sensitive": "敏感个人信息",
    "minors": "未成年人",
    "cross_border": "数据跨境",
    "sharing": "第三方共享",
    "automation": "自动化决策",
    "public_disclosure": "公开披露",
    "entrust": "委托处理",
    "joint": "共同处理",
    "merger": "合并分立",
    "camera": "图像采集",
    "large_platform": "大型平台",
}

# 章节识别词表：只用于判断「这份文档覆盖了哪些章节」，与规则的判定词表分开维护，
# 避免为了判完整性去改规则。
# 格式：章节键 → (中文名, 触发词)
SECTIONS: dict[str, tuple[str, tuple[str, ...]]] = {
    "notice": ("告知与收集", ("收集", "处理", "使用", "目的", "告知")),
    "rights": ("权利行使", ("查阅", "复制", "更正", "删除", "权利", "申请", "请求")),
    "security": ("安全保障", ("安全", "加密", "访问控制", "泄露", "应急", "防护")),
    "retention": ("保存与删除", ("保存", "存储", "留存", "保留", "期限")),
    "sharing": (
        "共享与委托",
        ("共享", "委托", "第三方", "合作方", "关联公司", "供应商", "对外提供"),
    ),
    "sensitive": (
        "敏感个人信息",
        ("敏感个人信息", "生物识别", "人脸", "面部特征", "指纹", "医疗健康", "金融账户",
         "行踪轨迹", "身份证", "银行卡"),
    ),
    "minors": ("未成年人", ("未成年人", "儿童", "监护人")),
    "cross_border": ("数据跨境", ("跨境", "出境", "境外", "海外")),
    "automation": ("自动化决策", ("自动化决策", "算法推荐", "个性化推荐", "定向推送")),
    "platform": ("平台治理", ("大型平台", "用户数量巨大")),
    "contact": ("联系与主体", ("联系方式", "联系我们", "邮箱", "电话", "地址")),
}

# 一份完整隐私政策至少应覆盖这四章；缺任一章即按片段处理
CORE_SECTIONS = ("notice", "rights", "security", "retention")

# 规则分类 → 章节，用于判断某条结论是否属于「文档未覆盖该章节」的缺失类结论
CATEGORY_SECTIONS: dict[str, str] = {
    "告知与同意": "notice",
    "个人权利": "rights",
    "敏感个人信息": "sensitive",
    "共享与委托": "sharing",
    "未成年人保护": "minors",
    "数据跨境": "cross_border",
    "自动化决策": "automation",
    "安全与留存": "security",
    "平台治理": "platform",
}


def is_coverage_gap(category: str, profile: dict | None) -> bool:
    """该结论对应章节在文档中不存在，属「缺失类」结论，而非有原文依据的风险。

    报告、审查列表与前端分组共用此判定，避免三处口径漂移。
    """
    section = CATEGORY_SECTIONS.get(category)
    if section is None:
        return False
    sections = (profile or {}).get("sections") or []
    return section not in sections

# 邻近匹配的左侧多为泛动词（提供、传输），单独出现不足以说明场景，
# 因此只取右侧的对象词作为场景词表。
def _collect_terms(predicate: Predicate, bucket: set[str]) -> None:
    for group in (predicate.any_match, predicate.all_match, predicate.none_match):
        if group:
            bucket.update(group)
    if predicate.near:
        for pair in predicate.near:
            bucket.update(pair.right)
    for child in (predicate.all_of or []) + (predicate.any_of or []):
        _collect_terms(child, bucket)
    for child in (predicate.not_, predicate.unless):
        if child is not None:
            _collect_terms(child, bucket)


def build_trait_terms(rules: list[Rule]) -> dict[str, set[str]]:
    """由规则的 provides 声明推导每个场景的触发词。"""
    result: dict[str, set[str]] = {}
    for rule in rules:
        for trait in rule.provides:
            _collect_terms(rule.detect, result.setdefault(trait, set()))
    return result


@dataclass(slots=True)
class DocumentProfile:
    traits: set[str] = field(default_factory=set)
    sections: list[str] = field(default_factory=list)
    # auto 按章节推断；full / fragment 为用户上传时的显式声明
    declared_scope: str = "auto"

    @property
    def labels(self) -> list[str]:
        return [TRAIT_LABELS.get(trait, trait) for trait in sorted(self.traits)]

    @property
    def scope(self) -> str:
        """全文或片段：显式声明优先，未声明时缺核心章节即视为片段。"""
        if self.declared_scope in ("full", "fragment"):
            return self.declared_scope
        return "full" if set(CORE_SECTIONS) <= set(self.sections) else "fragment"

    @property
    def section_labels(self) -> list[str]:
        return [SECTIONS[key][0] for key in self.sections]

    def covers(self, category: str) -> bool:
        """文档是否覆盖了该规则分类对应的章节。"""
        section = CATEGORY_SECTIONS.get(category)
        return section is None or section in self.sections

    def to_dict(self) -> dict:
        return {
            "traits": sorted(self.traits),
            "labels": self.labels,
            "sections": self.sections,
            "section_labels": self.section_labels,
            "scope": self.scope,
            "declared_scope": self.declared_scope,
        }


def profile_text(
    text: str,
    trait_terms: dict[str, set[str]],
    declared_scope: str = "auto",
) -> DocumentProfile:
    traits = {
        trait for trait, terms in trait_terms.items() if any(term in text for term in terms)
    }
    sections = [
        key for key, (_, terms) in SECTIONS.items() if any(term in text for term in terms)
    ]
    return DocumentProfile(traits, sections, declared_scope)
