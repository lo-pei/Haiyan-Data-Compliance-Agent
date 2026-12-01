from idca.knowledge.profile import build_trait_terms, profile_text
from idca.rules.engine import RuleEngine, load_rules


class Segment:
    index = 0
    char_start = 0
    char_end = 6
    text = "我们处理您的个人信息"


def _trait_terms():
    _, rules = load_rules()
    return build_trait_terms(rules)


def test_trait_terms_derived_from_rules():
    terms = _trait_terms()
    assert "sharing" in terms
    assert "供应商" in terms["sharing"]
    assert "人脸" in terms["sensitive"]


def test_profile_detects_variant_wording():
    profile = profile_text("我们可能将您的手机号提供给供应商", _trait_terms())
    assert "sharing" in profile.traits
    assert "第三方共享" in profile.labels


def test_profile_reports_no_scenario():
    profile = profile_text("我们收集您的姓名与手机号", _trait_terms())
    assert profile.traits == set()
    assert profile.labels == []


def test_profile_serialization():
    payload = profile_text("我们会与第三方共享", _trait_terms()).to_dict()
    assert payload["traits"] == ["sharing"]
    assert payload["labels"] == ["第三方共享"]
    assert payload["scope"] == "fragment"


def test_profile_scope_full_and_fragment():
    full = (
        "我们收集手机号用于账号注册。您可以查阅、复制、更正或删除信息。"
        "我们采用加密与访问控制保护信息安全。信息保存三年，保存期限届满后删除。"
    )
    assert profile_text(full, _trait_terms()).scope == "full"

    fragment = "我们会将您的手机号提供给供应商。"
    assert profile_text(fragment, _trait_terms()).scope == "fragment"


def test_profile_sections_drive_category_coverage():
    profile = profile_text("我们会与第三方共享您的手机号", _trait_terms())
    assert profile.sections == ["sharing"]
    assert profile.covers("共享与委托") is True
    assert profile.covers("安全与留存") is False


def test_engine_skips_rules_without_required_trait():
    _, rules = load_rules()
    engine = RuleEngine(rules)
    segment = Segment()

    without = {hit.rule.id for hit in engine.run([segment], set())}
    with_sensitive = {hit.rule.id for hit in engine.run([segment], {"sensitive"})}

    assert "CN-PIPL-28-001" not in without
    assert "CN-PIPL-28-001" in with_sensitive


def test_scenario_rules_gated_by_profile():
    _, rules = load_rules()
    engine = RuleEngine(rules)
    segment = Segment()

    hits = {hit.rule.id for hit in engine.run([segment], set())}
    assert "CN-PIPL-23-001" not in hits
    assert "CN-PIPL-38-001" not in hits
    assert "CN-PIPL-31-001" not in hits


def test_variant_wording_now_reaches_rule():
    """画像词表由规则推导后，「提供给供应商」应能通过门控并命中临近匹配。"""
    _, rules = load_rules()
    traits = profile_text(
        "我们可能将您的手机号提供给供应商", build_trait_terms(rules)
    ).traits
    assert "sharing" in traits

    class VariantSegment:
        index = 0
        char_start = 0
        char_end = 26
        text = "我们可能将您的手机号提供给供应商，由其完成权益发放。"

    hits = {hit.rule.id for hit in RuleEngine(rules).run([VariantSegment()], traits)}
    assert "CN-PIPL-23-001" in hits
