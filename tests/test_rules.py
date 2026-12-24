from idca.knowledge.profile import build_trait_terms, profile_text
from idca.rules.dsl import NegatedAction, Predicate
from idca.rules.engine import SEVERITY_ORDER, evaluate, load_rules


def test_builtin_rules_load():
    version, rules = load_rules()
    assert version == "2026.12.24"
    assert len(rules) >= 45
    ids = {rule.id for rule in rules}
    assert {
        "CN-PIPL-17-001",
        "CN-PIPL-23-001",
        "CN-PIPL-31-001",
        "CN-PIPL-39-001",
        "CN-DSL-27-001",
        "CN-DSL-29-001",
        "CN-DSL-30-001",
        "CN-DSL-33-001",
        "CN-DSL-36-001",
        "CN-CSL-21-001",
        "CN-CSL-24-001",
        "CN-CSL-47-001",
        "CN-NDSR-24-001",
        "CN-PIPL-40-001",
        "CN-PIPL-36-001",
        "CN-PIPL-24-004",
    } <= ids
    assert all(rule.category for rule in rules)


def test_rule_ids_unique():
    _, rules = load_rules()
    ids = [rule.id for rule in rules]
    assert len(ids) == len(set(ids))


def test_rule_categories_cover_core_domains():
    _, rules = load_rules()
    categories = {rule.category for rule in rules}
    assert {"告知与同意", "个人权利", "敏感个人信息", "共享与委托", "数据跨境"} <= categories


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
    assert evaluate(predicate, "可以删除").matched is False


def test_negation_guard_prevents_false_positive():
    """明确声明「不会共享」时，第三方共享规则不应误报。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-23-001")
    assert evaluate(rule.detect, "我们不会向任何第三方共享您的个人信息。").matched is False
    assert evaluate(rule.detect, "我们会与合作伙伴共享您的个人信息。").matched is True


def test_near_match_detects_variant():
    predicate = Predicate.model_validate(
        {"near": [{"left": ["提供"], "right": ["合作方", "第三方"], "window": 30}]}
    )
    assert evaluate(predicate, "我们可能将您的浏览记录提供给合作方").matched is True
    assert evaluate(predicate, "我们提供客户支持服务，联系方式见首页").matched is False


def test_regex_match_detects_business_days():
    predicate = Predicate.model_validate({"regex_match": [r"\d+\s*个?\s*工作日"]})
    assert evaluate(predicate, "我们将在 10 个工作日内处理").matched is True
    assert evaluate(predicate, "我们将在十五个工作日内处理").matched is False


def test_shared_near_words_are_consistent():
    """23-001 与 23-002 对同一变体表述必须同时命中。"""
    _, rules = load_rules()
    text = "我们可能将您的手机号提供给供应商，由其完成权益发放。"
    for rule_id in ("CN-PIPL-23-001", "CN-PIPL-23-002"):
        rule = next(item for item in rules if item.id == rule_id)
        assert evaluate(rule.detect, text).matched is True


def test_purpose_requires_specific_object():
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-17-001")
    assert evaluate(rule.detect, "为了向您提供服务，我们需要使用您的信息").matched is True
    assert evaluate(rule.detect, "我们收集手机号，用于账号注册与身份核验").matched is False
    # 目的词与具体对象同时出现，但目的本身空泛，仍应判为未告知
    assert evaluate(rule.detect, "我们会收集您的设备信息，以便持续优化产品体验。").matched is True
    assert evaluate(rule.detect, "为了提升服务质量，我们收集您的手机号。").matched is True
    assert evaluate(rule.detect, "为了完成实名核验，我们收集您的姓名与证件号码。").matched is False


def test_minors_and_entrust_variants():
    _, rules = load_rules()
    minors = next(item for item in rules if item.id == "CN-PIPL-31-001")
    assert evaluate(minors.detect, "若您未满14周岁，请使用本服务").matched is True

    entrust = next(item for item in rules if item.id == "CN-PIPL-21-001")
    assert evaluate(entrust.detect, "我们委托服务商处理订单信息").matched is True


def test_severity_order_constant():
    assert SEVERITY_ORDER["high"] < SEVERITY_ORDER["medium"] < SEVERITY_ORDER["low"]


def test_negated_predicate_excludes_non_negation():
    """否定作用域只认真正的否定，排除「不得不」「不论」这类搭配。"""
    spec = NegatedAction(terms=["提供", "共享"])
    assert evaluate(Predicate(negated=spec), "我们不会向任何第三方提供").matched is True
    assert evaluate(Predicate(negated=spec), "未经您同意，我们不会对外共享").matched is True
    assert evaluate(Predicate(negated=spec), "除法律要求外，我们不会向第三方提供").matched is True
    assert evaluate(Predicate(negated=spec), "我们会向合作方提供").matched is False
    assert evaluate(Predicate(negated=spec), "我们不得不向监管机构提供").matched is False


def test_sharing_rule_accepts_free_form_negation():
    """23-001 不再依赖枚举短语，换种否定说法也应判定为未违规。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-23-001")
    assert evaluate(rule.detect, "我们绝不会向任何人透露您的信息，也不会与其共享").matched is False
    assert evaluate(rule.detect, "我们会把信息提供给供应商").matched is True


def test_synonyms_surfaced_by_test_v5():
    """test-v5 暴露的 4 处同义词缺口。"""
    _, rules = load_rules()
    by_id = {rule.id: rule for rule in rules}

    retention = by_id["CN-PIPL-19-001"]
    assert evaluate(retention.detect, "清扫记录保存两年，到期后统一销毁").matched is False

    sharing = by_id["CN-PIPL-23-001"]
    assert evaluate(sharing.detect, "我们会与招聘企业共享简历，并另行取得您的同意").matched is False

    receiver = by_id["CN-PIPL-38-002"]
    text = "信息将被传输至境外，接收方为 Ocean Cloud Inc."
    assert evaluate(receiver.detect, text).matched is False

    automation = by_id["CN-PIPL-24-003"]
    assert evaluate(automation.detect, "我们会根据浏览记录向您进行个性化推荐").matched is True
    assert evaluate(automation.detect, "个性化推荐的决策逻辑与主要参数已公开").matched is False


def test_contact_requires_real_channel():
    """17-002：「客服」字样不算联系方式，需要真实渠道。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-17-002")

    assert evaluate(rule.detect, "我们的客服热线会对通话进行录音").matched is True
    assert evaluate(rule.detect, "联系方式：privacy@example.cn").matched is False
    assert evaluate(rule.detect, "您可以发送邮件至 service@demo.cn").matched is False
    assert evaluate(rule.detect, "客服热线 400-771-2200").matched is False
    assert evaluate(rule.detect, "座机 010-88886666 可工作日咨询").matched is False


def test_id_card_requires_necessity_statement():
    """30-001：身份证号码也属敏感信息，未说明必要性即违规。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-30-001")

    assert evaluate(rule.detect, "我们收集身份证号码用于实名核验").matched is True
    text = "身份证号码属敏感个人信息，我们会说明处理的必要性与对个人权益的影响"
    assert evaluate(rule.detect, text).matched is False


def test_face_feature_activates_sensitive_trait():
    """「面部特征」是生物识别的同义表述，必须激活 sensitive 画像。"""
    _, rules = load_rules()
    traits = profile_text("我们采集员工的面部特征用于门禁核验", build_trait_terms(rules))
    assert "sensitive" in traits.traits

    rule = next(item for item in rules if item.id == "CN-PIPL-29-001")
    assert evaluate(rule.detect, "我们采集员工的面部特征用于门禁核验").matched is True


def test_rights_rule_ignores_retention_deletion():
    """留存条款的「到期后删除」不算提供查阅、复制、更正途径。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-44-001")
    assert evaluate(rule.detect, "学习记录保存两年，到期后删除").matched is True
    assert evaluate(rule.detect, "您可以在隐私中心查阅、复制、更正信息").matched is False


def test_retention_duration_without_keyword():
    """17-003：不带「期限」二字的保留时长也要认。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-17-003")
    assert evaluate(rule.detect, "运单记录自订单完成之日起保存三年").matched is False
    assert evaluate(rule.detect, "问诊记录在您注销账户后保留九十天").matched is False
    # 「保留最终解释权」没有时长，仍应判为未告知保存期限
    assert evaluate(rule.detect, "本公司保留最终解释权").matched is True


def test_disposal_synonyms_and_expiry_marker():
    """19-001：清除/脱敏/擦除，以及「期满后删除」这类写法。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-19-001")
    assert evaluate(rule.detect, "语音指令存储六个月，期满后统一抹除").matched is False
    assert evaluate(rule.detect, "保单材料自结案之日起保留十年，期满后做脱敏归档").matched is False
    assert evaluate(rule.detect, "消费流水留存五年，期满后删除原始明细").matched is False
    assert evaluate(rule.detect, "我们会长期保存您的信息").matched is True


def test_rights_synonyms_require_user_context():
    """44-001：查看/下载只在权利语境下算，客服查看不算权利入口。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-44-001")
    assert evaluate(rule.detect, "您可以在 App 内查看并下载自己的运单资料").matched is False
    assert evaluate(rule.detect, "您可以调阅问诊记录、获取一份副本").matched is False
    assert evaluate(rule.detect, "客服可查看您的订单并协助处理").matched is True


def test_security_measure_synonyms():
    """51-001：密文、密钥、最小权限、审计日志都算安全措施。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-51-001")
    assert evaluate(rule.detect, "运单数据全程以密文流转，密钥由独立模块保管").matched is False
    assert evaluate(rule.detect, "我们按最小权限分配账号，并保留完整审计日志").matched is False
    assert evaluate(rule.detect, "我们会妥善保管您的信息").matched is True


def test_withdrawal_synonyms_need_action_verb():
    """15-001：收回授权／撤回许可／取消授权都算撤回方式，裸「授权」不算。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-15-001")

    assert evaluate(rule.detect, "您可以随时收回授权，我们将停止相关推送").matched is False
    assert evaluate(rule.detect, "您可在设置页撤回许可").matched is False
    assert evaluate(rule.detect, "如需停止同步，可在设备中取消授权").matched is False
    # 只有「授权」二字，没有任何撤回动作，仍判未提供撤回方式
    assert evaluate(rule.detect, "我们会在获得授权后处理您的信息").matched is True
    assert evaluate(rule.detect, "您不得反悔").matched is True


def test_explanation_channel_by_meaning_question():
    """48-001：询问／了解条款含义是解释说明入口，「最终解释权」不是。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-48-001")

    text = "如对本政策任何条款的含义有疑问，可随时来函询问。"
    assert evaluate(rule.detect, text).matched is False
    assert evaluate(rule.detect, "如需了解本条款的具体含义，可致电客服咨询。").matched is False
    assert evaluate(rule.detect, "本公司保留对上述条款的最终解释权。").matched is True
    assert evaluate(rule.detect, "如有疑问请联系客服。").matched is True


def test_response_deadline_accepts_colloquial_units():
    """50-001：两周内／七个工作日／十日内都算明确时限，「合理期限内」不算。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-50-001")

    assert evaluate(rule.detect, "我们将在两周内完成核查并书面回复。").matched is False
    assert evaluate(rule.detect, "我们会在七个工作日内答复您的请求。").matched is False
    assert evaluate(rule.detect, "我们将在十日内给出处理结果。").matched is False
    assert evaluate(rule.detect, "我们会在合理期限内处理您的请求。").matched is True
    assert evaluate(rule.detect, "我们会尽快答复。").matched is True


def test_separate_consent_requires_qualifier_before_verb():
    """39-001：逐一征得／分别征求算单独同意；只有「告知」或裸「同意」不算。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-39-001")

    assert evaluate(rule.detect, "数据出境前我们会逐一征得您的同意").matched is False
    assert evaluate(rule.detect, "出境前将分别征求您的许可").matched is False
    assert evaluate(rule.detect, "传输至境外前我们会取得您的同意").matched is True
    text = "境外传输前我们会单独告知您接收方信息，并取得同意"
    assert evaluate(rule.detect, text).matched is True


def test_withdrawal_negation_is_not_compliance():
    """15-001：「不可撤回」「不得取消授权」是拒绝撤回，不能算提供了撤回方式。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-15-001")

    assert evaluate(rule.detect, "账号授权一经作出即不可撤回，亦不得取消授权").matched is True
    assert evaluate(rule.detect, "未经平台书面许可，您不得取消授权").matched is True
    assert evaluate(rule.detect, "您可以在隐私中心一键撤回授权").matched is False


def test_deadline_deferred_to_contract_is_not_explicit():
    """50-001：出现「响应时限」但推给合同，时间点仍不可核验，判违规。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-50-001")

    text = "您提交的请求，具体响应时限以双方另行签署的服务协议约定为准。"
    assert evaluate(rule.detect, text).matched is True
    assert evaluate(rule.detect, "响应时限另行通知").matched is True
    assert evaluate(rule.detect, "我们将在十五个工作日内答复").matched is False


def test_unless_predicate_vetoes_match():
    """DSL：unless 命中时主体判据失效，未命中时不影响。"""
    predicate = Predicate.model_validate(
        {"any_match": ["撤回授权"], "unless": {"regex_match": ["恕不撤回"]}}
    )
    assert evaluate(predicate, "您可以在设置中撤回授权").matched is True
    assert evaluate(predicate, "如需撤回授权，恕不撤回已生效部分").matched is False
    # 否决条件只在主体命中时才参与判断
    assert evaluate(predicate, "恕不退款").matched is False


def test_withdrawal_refusal_synonyms_veto():
    """15-001：「恕不撤回」「概不受理撤回」是拒绝撤回，仍判违规。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-15-001")

    assert evaluate(rule.detect, "您提出的撤回申请，我们恕不撤回已生效的授权").matched is True
    assert evaluate(rule.detect, "平台概不受理撤回授权申请").matched is True
    assert evaluate(rule.detect, "您可以在账户设置中随时撤回授权").matched is False


def test_deadline_deferred_to_attachment_or_process():
    """50-001：时限推给附件或内部流程，仍判未明确。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-50-001")

    assert evaluate(rule.detect, "响应时限详见附件《服务细则》").matched is True
    assert evaluate(rule.detect, "具体答复期限按内部流程执行").matched is True
    assert evaluate(rule.detect, "我们会在两个工作日内答复").matched is False


def test_deadline_deferral_crosses_sentence():
    """50-001：跨句推给附件（「时限如下。具体时间见附件」）也要判违规。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-50-001")

    text = "我们已建立处理流程。响应时限如下。具体时间见附件《服务细则》。"
    assert evaluate(rule.detect, text).matched is True
    assert evaluate(rule.detect, "响应时限为十五个工作日，详见我们的服务承诺").matched is False


def test_withdrawal_postfix_veto():
    """15-001：「撤销不受理」是后置否决，仍判违规；「不会拒绝受理」不算。"""
    _, rules = load_rules()
    rule = next(item for item in rules if item.id == "CN-PIPL-15-001")

    assert evaluate(rule.detect, "您可以在设置中撤回授权。但已生效的授权撤销不受理").matched is True
    assert evaluate(rule.detect, "如需撤回授权，可在设置页操作，我们不会拒绝受理").matched is False


def test_trait_terms_walk_unless_branch():
    """画像词表要覆盖 unless 分支：否决词同样是场景触发词。"""
    from idca.rules.dsl import Rule

    rule = Rule.model_validate(
        {
            "id": "X-001",
            "name": "测试规则",
            "severity": "low",
            "law": "测试",
            "article": "第一条",
            "suggestion": "无",
            "provides": ["cross_border"],
            "detect": {
                "any_match": ["跨境传输"],
                "unless": {"any_match": ["境内处理"]},
            },
        }
    )
    terms = build_trait_terms([rule])
    assert {"跨境传输", "境内处理"} <= terms["cross_border"]


def test_new_high_value_rules_match_positive_and_negative():
    """新增 12 条规则：缺失义务文本命中，补齐义务后不命中。"""
    _, rules = load_rules()
    by_id = {rule.id: rule for rule in rules}
    cases = [
        (
            "CN-DSL-27-001",
            "我们处理重要数据，但未明确相关责任人。",
            "我们处理重要数据，数据安全负责人为张三，并设有数据安全管理机构。",
        ),
        (
            "CN-DSL-29-001",
            "发生数据安全事件时，我们会立即处置。",
            "发生数据安全事件时立即处置，告知用户并向主管部门报告。",
        ),
        (
            "CN-DSL-30-001",
            "我们处理重要数据并已建立台账。",
            "我们处理重要数据，每年开展风险评估并提交风险评估报告。",
        ),
        (
            "CN-DSL-33-001",
            "本平台提供数据交易服务，买卖双方自行协商。",
            "数据交易前审核双方身份，并留存交易记录。",
        ),
        (
            "CN-DSL-36-001",
            "应要求，我们向外国司法机构提供境内存储的数据。",
            "经主管机关批准后，向外国司法机构提供境内存储的数据。",
        ),
        (
            "CN-CSL-21-001",
            "作为网络运营者，我们采取技术措施保障安全。",
            "作为网络运营者，我们落实网络安全等级保护与定级备案。",
        ),
        (
            "CN-CSL-24-001",
            "我们提供即时通讯与群组服务。",
            "我们提供即时通讯服务，用户须完成实名认证。",
        ),
        (
            "CN-CSL-47-001",
            "用户发布违法信息时，平台会进行处理。",
            "发现违法信息立即停止传输、消除并保存记录，向主管部门报告。",
        ),
        (
            "CN-NDSR-24-001",
            "因业务需要，我们将重要数据传输至境外。",
            "重要数据出境前已申报数据出境安全评估并取得通过。",
        ),
        (
            "CN-PIPL-40-001",
            "作为关键信息基础设施运营者，我们收集个人信息。",
            "关键信息基础设施运营者将境内收集的个人信息存储在境内。",
        ),
        (
            "CN-PIPL-36-001",
            "国家机关在履职中处理个人信息。",
            "国家机关处理的个人信息在境内存储，确需出境时进行安全评估。",
        ),
        (
            "CN-PIPL-24-004",
            "我们通过自动化决策作出对个人权益有重大影响的决定。",
            "对个人权益有重大影响的自动化决策，您可以要求说明并拒绝仅通过自动化决策作出决定。",
        ),
    ]
    for rule_id, violating, compliant in cases:
        rule = by_id[rule_id]
        assert evaluate(rule.detect, violating).matched is True, rule_id
        assert evaluate(rule.detect, compliant).matched is False, rule_id
