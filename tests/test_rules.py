from idca.rules.dsl import Predicate
from idca.rules.engine import SEVERITY_ORDER, evaluate, load_rules


def test_builtin_rules_load():
    version, rules = load_rules()
    assert version
    assert len(rules) == 5
    assert {rule.id for rule in rules} >= {"CN-PIPL-17-001", "CN-PIPL-23-001"}


def test_any_match():
    result = evaluate(Predicate(any_match=["共享", "转让"]), "我们会与第三方共享信息")
    assert result.matched is True
    assert result.terms == ["共享"]


def test_none_match_fires_only_when_absent():
    assert evaluate(Predicate(none_match=["删除"]), "未提及权利").matched is True
    assert evaluate(Predicate(none_match=["删除"]), "您可以删除信息").matched is False


def test_all_of_composition():
    predicate = Predicate(
        all_of=[Predicate(any_match=["共享"]), Predicate(none_match=["单独同意"])]
    )
    assert evaluate(predicate, "与第三方共享").matched is True
    assert evaluate(predicate, "与第三方共享并取得单独同意").matched is False


def test_not_predicate():
    predicate = Predicate.model_validate({"not": {"any_match": ["删除"]}})
    assert evaluate(predicate, "无").matched is True


def test_severity_order_constant():
    assert SEVERITY_ORDER["high"] < SEVERITY_ORDER["medium"] < SEVERITY_ORDER["low"]
