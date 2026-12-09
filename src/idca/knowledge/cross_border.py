"""企业数据出境评估：问卷、判定规则与法条引用的内置知识库。

依据：个人信息保护法第 38–40、55、56 条；《数据出境安全评估办法》《个人信息出境
标准合同办法》《个人信息保护认证实施规则》《促进和规范数据跨境流动规定》（2024）。

注意：条号与阈值按公开文本整理，判定结果的对外使用需法务复核；法规修订时只改
本文件（升级 RULE_VERSION），历史评估因快照不受影响。本模块只存数据，判定逻辑在
`idca.domains.compliance.cross_border.evaluate`。
"""

from __future__ import annotations

QUESTIONNAIRE_VERSION = "2026.12.1"
RULE_VERSION = "2026.12.9"

EXEMPTIONS: list[dict] = [
    {
        "key": "trade_logistics",
        "text": (
            "国际贸易、跨境运输、学术合作、跨国生产制造、市场营销等活动中"
            "收集产生，且不含个人信息与重要数据"
        ),
        "citation": "《促进和规范数据跨境流动规定》第三条",
    },
    {
        "key": "overseas_processing",
        "text": (
            "境外收集产生的个人信息传输至境内处理后向境外提供，"
            "处理过程中未引入境内个人信息与重要数据"
        ),
        "citation": "《促进和规范数据跨境流动规定》第四条",
    },
    {
        "key": "contract_necessity",
        "text": (
            "为订立、履行个人作为一方当事人的合同"
            "（跨境购物、寄递、支付、酒店机票、签证等）确需提供"
        ),
        "citation": "《促进和规范数据跨境流动规定》第五条第（一）项",
    },
    {
        "key": "hr_management",
        "text": (
            "按依法制定的劳动规章制度和依法签订的集体合同"
            "实施跨境人力资源管理确需提供员工个人信息"
        ),
        "citation": "《促进和规范数据跨境流动规定》第五条第（二）项",
    },
    {
        "key": "emergency",
        "text": "紧急情况下为保护自然人生命健康和财产安全确需提供",
        "citation": "《促进和规范数据跨境流动规定》第五条第（三）项",
    },
    {
        "key": "ftz_negative_list",
        "text": "自由贸易试验区负面清单外的数据",
        "citation": "《促进和规范数据跨境流动规定》第六条",
    },
]

QUESTIONS: list[dict] = [
    {
        "id": "is_ciio",
        "text": "是否为关键信息基础设施运营者（CIIO）？",
        "required": True,
        "type": "single",
        "options": [
            {"key": "yes", "label": "是"},
            {"key": "no", "label": "否"},
        ],
    },
    {
        "id": "has_important_data",
        "text": "是否涉及重要数据出境？",
        "required": True,
        "type": "single",
        "options": [
            {"key": "yes", "label": "是"},
            {"key": "no", "label": "否"},
            {"key": "unsure", "label": "不确定"},
        ],
        "advice": "重要数据按行业与地区目录识别；「不确定」时请先咨询主管部门或法务。",
    },
    {
        "id": "non_sensitive_volume",
        "text": "自当年 1 月 1 日起累计向境外提供的个人信息人数（不含敏感个人信息）",
        "required": True,
        "type": "single",
        "options": [
            {"key": "lt_10w", "label": "不满 10 万人"},
            {"key": "10w_100w", "label": "10 万人以上不满 100 万人"},
            {"key": "ge_100w", "label": "100 万人以上"},
        ],
    },
    {
        "id": "sensitive_volume",
        "text": "累计向境外提供敏感个人信息的人数",
        "required": True,
        "type": "single",
        "options": [
            {"key": "none", "label": "不涉及敏感个人信息"},
            {"key": "lt_1w", "label": "不满 1 万人"},
            {"key": "ge_1w", "label": "1 万人以上"},
        ],
    },
    {
        "id": "exemptions",
        "text": "主张适用的豁免情形（可多选；仅在确实符合时勾选）",
        "required": False,
        "type": "multi",
        "options": [{"key": item["key"], "label": item["text"]} for item in EXEMPTIONS],
        "advice": "豁免只免于三类申报程序，不免除告知、单独同意与影响评估义务；需留存确需性证据。",
    },
    {
        "id": "destination",
        "text": "目的地国家/地区",
        "required": True,
        "type": "text",
        "max_length": 120,
        "advice": "现行规则不按目的地改变路径，但需在告知与合同中明确。",
    },
    {
        "id": "recipient_name",
        "text": "境外接收方名称",
        "required": True,
        "type": "text",
        "max_length": 200,
    },
    {
        "id": "recipient_type",
        "text": "境外接收方类型",
        "required": True,
        "type": "single",
        "options": [
            {"key": "affiliate", "label": "境外关联方"},
            {"key": "supplier", "label": "境外供应商/服务商"},
            {"key": "customer", "label": "境外客户"},
            {"key": "other", "label": "其他"},
        ],
    },
    {
        "id": "purpose",
        "text": "出境目的",
        "required": True,
        "type": "text",
        "max_length": 500,
    },
    {
        "id": "necessity",
        "text": "出境必要性说明",
        "required": True,
        "type": "text",
        "max_length": 500,
    },
    {
        "id": "notice_done",
        "text": "已向个人告知境外接收方名称、联系方式、目的、方式与信息种类？",
        "required": True,
        "type": "single",
        "options": [
            {"key": "done", "label": "已完成"},
            {"key": "partial", "label": "部分完成"},
            {"key": "none", "label": "未完成"},
        ],
    },
    {
        "id": "separate_consent_done",
        "text": "已取得个人的单独同意（依法无需的除外）？",
        "required": True,
        "type": "single",
        "options": [
            {"key": "done", "label": "已取得"},
            {"key": "partial", "label": "部分取得"},
            {"key": "none", "label": "未取得"},
            {"key": "not_applicable", "label": "依法无需单独同意"},
        ],
    },
    {
        "id": "pipia_done",
        "text": "个人信息保护影响评估（PIPL 第 55 条）完成情况",
        "required": True,
        "type": "single",
        "options": [
            {"key": "done", "label": "已完成"},
            {"key": "doing", "label": "进行中"},
            {"key": "none", "label": "未开展"},
        ],
    },
    {
        "id": "filing_status",
        "text": "安全评估申报 / 标准合同备案 / 认证的当前状态",
        "required": True,
        "type": "single",
        "options": [
            {"key": "not_started", "label": "尚未启动"},
            {"key": "assessment_applied", "label": "安全评估已申报"},
            {"key": "assessment_passed", "label": "安全评估已通过"},
            {"key": "contract_filed", "label": "标准合同已订立并备案"},
            {"key": "certified", "label": "已通过个人信息保护认证"},
            {"key": "not_applicable", "label": "不适用（主张豁免）"},
            {"key": "unsure", "label": "不确定"},
        ],
    },
]

CITATIONS: dict[str, dict] = {
    "pipl_38": {
        "code": "pipl_38",
        "law": "《个人信息保护法》",
        "article": "第三十八条",
        "note": "向境外提供个人信息的路径：安全评估、标准合同、认证或法律行政法规规定的其他条件。",
    },
    "pipl_39": {
        "code": "pipl_39",
        "law": "《个人信息保护法》",
        "article": "第三十九条",
        "note": "向境外提供个人信息应告知境外接收方信息并取得单独同意。",
    },
    "pipl_40": {
        "code": "pipl_40",
        "law": "《个人信息保护法》",
        "article": "第四十条",
        "note": "关键信息基础设施运营者与达到规定数量的处理者，应向境外提供须通过安全评估。",
    },
    "pipl_55_56": {
        "code": "pipl_55_56",
        "law": "《个人信息保护法》",
        "article": "第五十五条、第五十六条",
        "note": "向境外提供个人信息应事前进行个人信息保护影响评估，并保存处理情况记录至少三年。",
    },
    "assessment_measures": {
        "code": "assessment_measures",
        "law": "《数据出境安全评估办法》",
        "article": "第四条",
        "note": (
            "应申报安全评估的情形：重要数据出境；"
            "CIIO 或处理个人信息达到规定数量的处理者出境个人信息等。"
        ),
    },
    "contract_measures": {
        "code": "contract_measures",
        "law": "《个人信息出境标准合同办法》",
        "article": "第四条、第七条",
        "note": (
            "未达安全评估门槛的，可与境外接收方订立标准合同"
            "并向省级网信部门备案（订立后 10 个工作日内）。"
        ),
    },
    "certification_rules": {
        "code": "certification_rules",
        "law": "《个人信息保护认证实施规则》",
        "article": "全文",
        "note": "个人信息保护认证的适用规则与程序。",
    },
    "promotion_rules": {
        "code": "promotion_rules",
        "law": "《促进和规范数据跨境流动规定》",
        "article": "第三条至第六条",
        "note": (
            "豁免情形与人数阈值：不满 10 万人（不含敏感个人信息）"
            "可免于三类程序；10 万至 100 万人适用标准合同或认证；"
            "100 万人以上或敏感个人信息 1 万人以上适用安全评估。"
        ),
    },
}

ROUTE_LABELS = {
    "security_assessment": "申报数据出境安全评估",
    "standard_contract_or_certification": "订立标准合同备案或通过个人信息保护认证",
    "exempt": "免于申报安全评估、订立标准合同或认证（仍需履行 PIPL 义务）",
    "boundary": "边界情形：建议法务确认后确定路径",
    "": "待补充必答项（暂不给出确定路径）",
}