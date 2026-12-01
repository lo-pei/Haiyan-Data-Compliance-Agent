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
    if predicate.not_ is not None:
        _collect_terms(predicate.not_, bucket)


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

    @property
    def labels(self) -> list[str]:
        return [TRAIT_LABELS.get(trait, trait) for trait in sorted(self.traits)]

    def to_dict(self) -> dict:
        return {"traits": sorted(self.traits), "labels": self.labels}


def profile_text(text: str, trait_terms: dict[str, set[str]]) -> DocumentProfile:
    traits = {
        trait for trait, terms in trait_terms.items() if any(term in text for term in terms)
    }
    return DocumentProfile(traits)
