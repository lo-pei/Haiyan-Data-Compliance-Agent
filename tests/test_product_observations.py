"""页面观测项与产品级结论（纯函数，不触网）。"""

from idca.domains.compliance.product_observations import (
    VERDICT_LABELS,
    PageEvidence,
    derive_verdict,
    observe,
)
from idca.knowledge.html_facts import HtmlFacts

EMPTY_FACTS = HtmlFacts(title="示例", text="欢迎访问", links=[])


def _by_key(observations: list[dict]) -> dict[str, dict]:
    return {item["key"]: item for item in observations}


def test_missing_policy_drives_high_risk():
    evidence = PageEvidence(
        final_url="https://example.com/",
        text="欢迎访问",
        facts=EMPTY_FACTS,
        policy_status="absent",
    )
    observations = observe(evidence)
    by_key = _by_key(observations)
    assert by_key["privacy_policy_link"]["status"] == "absent"
    assert by_key["privacy_policy_link"]["severity"] == "high"
    assert by_key["https_transport"]["status"] == "present"
    assert derive_verdict(observations, []) == "high_risk"
    assert VERDICT_LABELS["high_risk"] == "发现高风险项"


def test_tracker_and_scripts_trigger_attention():
    facts = HtmlFacts(
        title="示例",
        text="使用 Cookie 以改善体验",
        links=[],
        script_hosts=["www.googletagmanager.com", "example.com"],
        third_party_script_hosts=["www.googletagmanager.com"],
        collected_fields=["email:email"],
        policy_candidates=["https://example.com/privacy"],
    )
    evidence = PageEvidence(
        final_url="https://example.com/",
        text=facts.text,
        facts=facts,
        policy_status="fetched",
        policy_url="https://example.com/privacy",
    )
    by_key = _by_key(observe(evidence))
    assert by_key["privacy_policy_link"]["status"] == "present"
    assert by_key["privacy_policy_reachable"]["status"] == "present"
    assert by_key["consent_mechanism"]["status"] == "present"
    assert by_key["pi_collection_form"]["status"] == "present"
    assert by_key["third_party_scripts"]["status"] == "present"
    assert by_key["tracker_domains"]["status"] == "present"
    assert by_key["tracker_domains"]["severity"] == "medium"
    verdict = derive_verdict(observe(evidence), [])
    assert verdict == "attention"


def test_absent_consent_with_context_is_medium():
    facts = HtmlFacts(
        title="示例",
        text="欢迎访问",
        links=[],
        third_party_script_hosts=["cdn.example.org"],
    )
    evidence = PageEvidence(
        final_url="https://example.com/",
        text=facts.text,
        facts=facts,
        policy_status="fetched",
        policy_url="https://example.com/privacy",
    )
    by_key = _by_key(observe(evidence))
    assert by_key["consent_mechanism"]["status"] == "absent"
    assert by_key["consent_mechanism"]["severity"] == "medium"


def test_pasted_mode_marks_dom_observations_unknown():
    evidence = PageEvidence(
        final_url="",
        text="我们的 Cookie 设置：您可以接受全部或拒绝全部。",
        facts=None,
        policy_status="unknown",
        pasted=True,
    )
    by_key = _by_key(observe(evidence))
    for key in ("pi_collection_form", "third_party_scripts", "tracker_domains"):
        assert by_key[key]["status"] == "unknown"
    assert by_key["consent_mechanism"]["status"] == "present"
    assert derive_verdict(observe(evidence), []) == "no_issue"


def test_finding_high_drives_high_risk_even_if_page_clean():
    evidence = PageEvidence(
        final_url="https://example.com/",
        text="本页使用 Cookie，您可以选择接受全部或拒绝全部。",
        facts=EMPTY_FACTS,
        policy_status="fetched",
        policy_url="https://example.com/privacy",
    )
    assert derive_verdict(observe(evidence), ["high"]) == "high_risk"
    assert derive_verdict(observe(evidence), ["medium"]) == "attention"
    assert derive_verdict(observe(evidence), []) == "no_issue"