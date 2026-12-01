import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from idca.rules.dsl import NearPair, NegatedAction, Predicate, Rule, RuleSet

BUILTIN_DIR = Path(__file__).parent / "builtin"
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}

_cache: tuple[str, list[Rule]] | None = None


def load_rules(builtin_dir: Path | None = None) -> tuple[str, list[Rule]]:
    """加载内置规则集，返回（规则集版本, 规则列表）。"""
    global _cache
    directory = builtin_dir or BUILTIN_DIR
    if builtin_dir is None and _cache is not None:
        return _cache

    versions: list[str] = []
    rules: list[Rule] = []
    for path in sorted(directory.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        rule_set = RuleSet.model_validate(data)
        versions.append(rule_set.version)
        rules.extend(rule_set.rules)

    if not rules:
        raise RuntimeError(f"未找到任何规则：{directory}")

    result = ("+".join(dict.fromkeys(versions)), rules)
    if builtin_dir is None:
        _cache = result
    return result


@dataclass(slots=True)
class EvalResult:
    matched: bool
    terms: list[str]


@dataclass(slots=True)
class RuleHit:
    rule: Rule
    segment_index: int
    char_start: int
    char_end: int
    quote: str
    matched_terms: list[str]


def _near_hits(text: str, pair: NearPair) -> list[str]:
    """返回首组共现的词对；窗口以 left 出现位置为中心向两侧扩展。"""
    for left in pair.left:
        start = text.find(left)
        while start != -1:
            begin = max(0, start - pair.window)
            end = start + len(left) + pair.window
            window_text = text[begin:end]
            for right in pair.right:
                if right in window_text:
                    return [left, right]
            start = text.find(left, start + 1)
    return []


def _is_excluded(window: str, index: int, spec: NegatedAction) -> bool:
    """该位置的否定字是否落在「不得不」「不论」这类非否定搭配里。"""
    for word in spec.excluded:
        start = window.find(word)
        while start != -1:
            if start <= index < start + len(word):
                return True
            start = window.find(word, start + 1)
    return False


def _has_negator(window: str, spec: NegatedAction) -> bool:
    """窗口内是否出现真正的否定词。"""
    for negator in spec.negators:
        index = window.rfind(negator)
        while index != -1:
            if not _is_excluded(window, index, spec):
                return True
            index = window.rfind(negator, 0, index)
    return False


def _negated_hits(text: str, spec: NegatedAction) -> list[str]:
    hits: list[str] = []
    for term in spec.terms:
        start = text.find(term)
        while start != -1:
            window = text[max(0, start - spec.window) : start]
            if _has_negator(window, spec):
                hits.append(term)
                break
            start = text.find(term, start + 1)
    return hits


def evaluate(predicate: Predicate, text: str) -> EvalResult:
    """求值入口：先算主体判据，主体命中后再看否决条件。

    unless 是「提及关键词但语境是否定/推诿」的统一写法：
    `{any_of: [...], unless: {regex_match: [...]}}` 表示
    「命中任一正向表述，且没有命中否决表述」才算满足义务。
    """
    result = _evaluate_base(predicate, text)
    if result.matched and predicate.unless is not None:
        if evaluate(predicate.unless, text).matched:
            return EvalResult(False, result.terms)
    return result


def _evaluate_base(predicate: Predicate, text: str) -> EvalResult:
    if predicate.any_match is not None:
        hits = [term for term in predicate.any_match if term in text]
        return EvalResult(bool(hits), hits)
    if predicate.all_match is not None:
        hits = [term for term in predicate.all_match if term in text]
        return EvalResult(len(hits) == len(predicate.all_match), hits)
    if predicate.none_match is not None:
        hits = [term for term in predicate.none_match if term in text]
        return EvalResult(not hits, hits)
    if predicate.near is not None:
        terms: list[str] = []
        for pair in predicate.near:
            terms.extend(_near_hits(text, pair))
        return EvalResult(bool(terms), terms)
    if predicate.regex_match is not None:
        hits = [pattern for pattern in predicate.regex_match if re.search(pattern, text)]
        return EvalResult(bool(hits), hits)
    if predicate.negated is not None:
        hits = _negated_hits(text, predicate.negated)
        return EvalResult(bool(hits), hits)
    if predicate.all_of is not None:
        results = [evaluate(item, text) for item in predicate.all_of]
        return EvalResult(
            all(item.matched for item in results),
            [term for item in results for term in item.terms],
        )
    if predicate.any_of is not None:
        results = [evaluate(item, text) for item in predicate.any_of]
        return EvalResult(
            any(item.matched for item in results),
            [term for item in results for term in item.terms],
        )
    if predicate.not_ is not None:
        inner = evaluate(predicate.not_, text)
        return EvalResult(not inner.matched, inner.terms)
    raise ValueError("规则谓词为空或不受支持")


class RuleEngine:
    """确定性规则引擎。命中即产出风险项，并锚定到具体条款片段取证。"""

    def __init__(self, rules: list[Rule]) -> None:
        self.rules = rules

    def run(self, segments, traits: set[str] | None = None) -> list[RuleHit]:
        if not segments:
            return []
        active = set(traits or set())
        full_text = "\n".join(segment.text for segment in segments)
        hits: list[RuleHit] = []
        for rule in self.rules:
            if rule.requires and not set(rule.requires).issubset(active):
                continue
            result = evaluate(rule.detect, full_text)
            if not result.matched:
                continue
            anchor = self._anchor(segments, result.terms)
            hits.append(
                RuleHit(
                    rule=rule,
                    segment_index=anchor.index,
                    char_start=anchor.char_start,
                    char_end=anchor.char_end,
                    quote=anchor.text[:200],
                    matched_terms=result.terms,
                )
            )
        hits.sort(key=lambda hit: (SEVERITY_ORDER[hit.rule.severity], hit.rule.id))
        return hits

    @staticmethod
    def _anchor(segments, terms):
        for segment in segments:
            if any(term in segment.text for term in terms):
                return segment
        return segments[0]
