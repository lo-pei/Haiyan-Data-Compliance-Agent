"""字段敏感识别与分级。

矩阵外置在 `classification.yaml`，规则自上而下匹配：样例值命中优先于
字段名/注释命中，命中第一条即返回；未命中落到 `unknown` 交人工确认。
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

MATRIX_PATH = Path(__file__).with_name("classification.yaml")
LEVELS = ("public", "internal", "personal", "sensitive", "unknown")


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


@dataclass(frozen=True)
class _Matrix:
    version: str
    labels: dict[str, str]
    rules: tuple[_Rule, ...]
    default: ClassificationResult


@lru_cache
def load_matrix() -> _Matrix:
    raw = yaml.safe_load(MATRIX_PATH.read_text(encoding="utf-8")) or {}
    labels = {str(key): str(value) for key, value in (raw.get("labels") or {}).items()}
    rules: list[_Rule] = []
    for item in raw.get("rules") or []:
        level = str(item.get("level", "unknown"))
        if level not in LEVELS:
            raise ValueError(f"分级矩阵含未知级别：{level}")
        regex = item.get("regex")
        rules.append(
            _Rule(
                id=str(item["id"]),
                category=str(item.get("category", "未识别")),
                level=level,
                confidence=float(item.get("confidence", 0.7)),
                pattern=re.compile(str(regex)) if regex else None,
                keywords=tuple(str(word).lower() for word in item.get("keywords") or []),
            )
        )
    fallback = raw.get("default") or {}
    return _Matrix(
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


def level_labels() -> dict[str, str]:
    return dict(load_matrix().labels)


def classify_field(
    name: str, comment: str = "", samples: list[str] | None = None
) -> ClassificationResult:
    """按样例值优先、字段名/注释其次的顺序匹配内置矩阵。"""
    matrix = load_matrix()
    text = f"{name} {comment}".lower()
    sample_text = " | ".join(item for item in (samples or []) if item)
    for rule in matrix.rules:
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
