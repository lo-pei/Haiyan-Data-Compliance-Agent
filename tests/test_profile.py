from idca.knowledge.profile import profile_text
from idca.rules.engine import RuleEngine, load_rules


class Segment:
    index = 0
    char_start = 0
    char_end = 6
    text = "我们处理您的个人信息"


def test_profile_detects_scenarios():
    profile = profile_text("您的信息可能传输至境外，我们也会处理未成年人信息")
    assert {"cross_border", "minors"} <= profile.traits
    assert "数据跨境" in profile.labels


def test_profile_reports_no_scenario():
    profile = profile_text("我们收集您的姓名与手机号")
    assert profile.traits == set()
    assert profile.labels == []


def test_profile_serialization():
    payload = profile_text("我们会与第三方共享").to_dict()
    assert payload["traits"] == ["sharing"]
    assert payload["labels"] == ["第三方共享"]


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
