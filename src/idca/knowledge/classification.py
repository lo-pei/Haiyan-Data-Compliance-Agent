"""字段敏感识别与分级。

矩阵外置在 `matrices/*.yaml`，每个文件一套模板（个人信息、通用数据分类、
金融数据分级）。规则自上而下匹配：样例值命中优先于字段名/注释命中，命中第一条
即返回；未命中落到 `unknown` 交人工确认。租户选择哪套模板由设置决定。
"""

import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

MATRIX_DIR = Path(__file__).with_name("matrices")
DEFAULT_MATRIX_ID = "pii-35273"
# 内置模板顺序即页面展示顺序，第一套为默认模板
MATRIX_IDS = ("pii-35273", "gb43697", "finance-jrt0197")
LEVELS = ("public", "internal", "personal", "sensitive", "unknown")
# 自定义规则前缀：命中后可一眼看出不是内置规则
CUSTOM_RULE_PREFIX = "custom:"
CUSTOM_RULES_MAX = 20

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ClassificationResult:
    level: str
    category: str
    rule_id: str
    confidence: float


@dataclass(frozen=True)
class _Rule:
    id: str
    category: str
    level: str
    confidence: float
    pattern: re.Pattern[str] | None
    keywords: tuple[str, ...]
    name: str = ""


@dataclass(frozen=True)
class _Matrix:
    id: str
    name: str
    standard: str
    description: str
    version: str
    labels: dict[str, str]
    rules: tuple[_Rule, ...]
    default: ClassificationResult


def normalize_matrix_id(matrix_id: str | None) -> str:
    """未知或空值回落到默认模板，避免历史配置导致识别失败。"""
    value = (matrix_id or "").strip()
    return value if value in MATRIX_IDS else DEFAULT_MATRIX_ID


def _parse_rule(item: dict, prefix: str = "") -> _Rule:
    """把 YAML/JSON 里的一条规则解析成内部结构；非法级别直接报错。"""
    level = str(item.get("level", "unknown"))
    if level not in LEVELS:
        raise ValueError(f"分级矩阵含未知级别：{level}")
    regex = item.get("regex")
    return _Rule(
        id=f"{prefix}{item['id']}",
        name=str(item.get("name", "")),
        category=str(item.get("category", "未识别")),
        level=level,
        confidence=float(item.get("confidence", 0.7)),
        pattern=re.compile(str(regex)) if regex else None,
        keywords=tuple(str(word).lower() for word in item.get("keywords") or []),
    )


def build_custom_rules(items: list[dict] | None) -> tuple[_Rule, ...]:
    """把租户自定义规则转成可匹配结构；停用与坏规则跳过，不影响导入。"""
    rules: list[_Rule] = []
    for item in (items or [])[:CUSTOM_RULES_MAX]:
        if not item.get("enabled", True):
            continue
        try:
            rules.append(_parse_rule(item, prefix=CUSTOM_RULE_PREFIX))
        except (KeyError, ValueError, re.error) as exc:
            logger.warning("忽略无效的自定义分级规则：%s（%s）", item, exc)
    return tuple(rules)


def classify_preview(
    name: str,
    comment: str = "",
    sample: str = "",
    *,
    matrix_id: str | None = None,
    custom_rule_items: list[dict] | None = None,
) -> dict:
    """按当前规则试跑一次识别，返回命中来源与规则名，供设置页「命中测试」使用。"""
    items = list(custom_rule_items or [])
    result = classify_field(
        name,
        comment,
        [sample] if sample else [],
        matrix_id=matrix_id,
        custom_rules=build_custom_rules(items),
    )
    matrix = load_matrix(normalize_matrix_id(matrix_id))
    if result.rule_id.startswith(CUSTOM_RULE_PREFIX):
        source = "custom"
        rule_id = result.rule_id[len(CUSTOM_RULE_PREFIX) :]
        rule_name = next(
            (str(item.get("name", "")) for item in items if str(item.get("id", "")) == rule_id),
            "",
        )
    elif result.rule_id:
        source = "builtin"
        rule_name = next((rule.name for rule in matrix.rules if rule.id == result.rule_id), "")
    else:
        source = "default"
        rule_name = ""
    return {
        "matrix": matrix.id,
        "level": result.level,
        "category": result.category,
        "rule_id": result.rule_id,
        "rule_name": rule_name,
        "confidence": result.confidence,
        "source": source,
    }


@lru_cache
def load_matrix(matrix_id: str = DEFAULT_MATRIX_ID) -> _Matrix:
    resolved = normalize_matrix_id(matrix_id)
    path = MATRIX_DIR / f"{resolved}.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    labels = {str(key): str(value) for key, value in (raw.get("labels") or {}).items()}
    rules = tuple(_parse_rule(item) for item in raw.get("rules") or [])
    fallback = raw.get("default") or {}
    return _Matrix(
        id=str(raw.get("id") or resolved),
        name=str(raw.get("name") or resolved),
        standard=str(raw.get("standard") or ""),
        description=str(raw.get("description") or ""),
        version=str(raw.get("version", "")),
        labels=labels,
        rules=tuple(rules),
        default=ClassificationResult(
            level=str(fallback.get("level", "unknown")),
            category=str(fallback.get("category", "未识别")),
            rule_id="",
            confidence=float(fallback.get("confidence", 0.0)),
        ),
    )


def matrix_info(matrix_id: str | None = None) -> dict:
    matrix = load_matrix(normalize_matrix_id(matrix_id))
    return {
        "id": matrix.id,
        "name": matrix.name,
        "standard": matrix.standard,
        "description": matrix.description,
        "version": matrix.version,
        "rule_count": len(matrix.rules),
    }


def available_matrices() -> list[dict]:
    return [matrix_info(matrix_id) for matrix_id in MATRIX_IDS]


def level_labels(matrix_id: str | None = None) -> dict[str, str]:
    return dict(load_matrix(normalize_matrix_id(matrix_id)).labels)


def classify_field(
    name: str,
    comment: str = "",
    samples: list[str] | None = None,
    *,
    matrix_id: str | None = None,
    custom_rules: tuple[_Rule, ...] | None = None,
) -> ClassificationResult:
    """按样例值优先、字段名/注释其次的顺序匹配：租户自定义规则先于内置规则。"""
    matrix = load_matrix(normalize_matrix_id(matrix_id))
    text = f"{name} {comment}".lower()
    sample_text = " | ".join(item for item in (samples or []) if item)
    rules = (*custom_rules, *matrix.rules) if custom_rules else matrix.rules
    for rule in rules:
        if rule.pattern is not None and sample_text and rule.pattern.search(sample_text):
            return ClassificationResult(
                level=rule.level,
                category=rule.category,
                rule_id=rule.id,
                confidence=rule.confidence,
            )
        if any(keyword in text for keyword in rule.keywords):
            # 字段名推断的可信度低于样例命中
            return ClassificationResult(
                level=rule.level,
                category=rule.category,
                rule_id=rule.id,
                confidence=min(rule.confidence, 0.75),
            )
    return matrix.default
