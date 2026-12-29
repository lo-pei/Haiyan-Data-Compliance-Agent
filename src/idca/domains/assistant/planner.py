"""本地确定性规划器：把对话页的流程意图路由迁到服务端（CR-368）。

不是大模型规划：规则命中只决定「调用哪只读工具 + 给出哪个流程入口」。它输出
与模型规划相同形状的事件，待后续替换为 LLM tool-use loop 时前端无需改动。
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Intent:
    key: str
    title: str
    body: str
    actions: tuple[tuple[str, str], ...]
    tool: str


def _intent(
    key: str,
    title: str,
    body: str,
    actions: list[tuple[str, str]],
    tool: str = "workspace_overview",
) -> Intent:
    return Intent(key=key, title=title, body=body, actions=tuple(actions), tool=tool)


def attached_documents_intent() -> Intent:
    """附带已解析文件时的固定意图：强制本地原文摘录，不进入生成模型通道。"""
    return _intent(
        "attached_documents",
        "基于已解析文件回答",
        "已附带已解析文件；以下为本地摘录式检索（不调用生成模型）的原文摘录结果，"
        "仅引用原文，不生成法律结论。",
        [],
        tool="search_attached_documents",
    )


def match_intent(raw: str) -> Intent:
    """按既有前端 routeIntent 的优先级与措辞返回流程入口（只读工具由 key 决定）。"""
    text = raw.lower()
    if re.search(r"出境|跨境|境外|海外|transfer|标准合同|安全评估", text):
        return _intent(
            "cross_border",
            "数据出境评估",
            "按场景问卷答案判定应走「安全评估 / 标准合同备案或认证 / 豁免」哪条路径，"
            "并给出义务清单与缺项；结论基于自述，需法务复核。",
            [("打开数据出境评估", "/cross-border")],
        )
    if re.search(r"影响评估|dpia|pia", text):
        return _intent(
            "dpia",
            "影响评估（DPIA）",
            "按场景问卷作答，系统按选项分值给出风险等级与结论；支持基于上一版本再评估与差异对比。",
            [("打开影响评估", "/dpia")],
        )
    if re.search(r"产品|网站|网页|app|小程序|商城|平台|接口", text):
        return _intent(
            "product_review",
            "产品 / 平台合规审查",
            "输入产品网址或粘贴页面正文：系统抓取取证、做 7 项页面观测并审查隐私政策文本，"
            "独立复核角色可给出意见。",
            [("打开产品审查", "/product-review")],
        )
    if re.search(r"事件|泄露|事故", text):
        return _intent(
            "incidents",
            "安全事件响应",
            "登记事件后自动判定是否应当通知监管与个人并开始 72 小时计时；支持看板与转整改任务。",
            [("打开安全事件", "/incidents")],
        )
    if re.search(r"整改|整改任务|整改闭环", text):
        return _intent(
            "remediation",
            "整改闭环",
            "整改任务支持五状态流转、会签、转派、附件与逾期提醒。",
            [("打开整改闭环", "/remediation")],
        )
    if re.search(r"分级|数据资产|数据源|分类分级", text):
        return _intent(
            "assets",
            "数据资产分级",
            "接入数据库/CSV 同步字段，按分级矩阵识别敏感级别并维护台账与数据地图。",
            [("打开数据资产", "/assets")],
        )
    if re.search(r"审计日志|审计流水", text):
        return _intent(
            "audit",
            "审计日志",
            "查看登录、上传、审查、复核、导出等关键操作流水，可按事件/操作者/时间筛选并导出。",
            [("打开审计日志", "/audit")],
        )
    if re.search(
        r"法规|法律|法条|第[\d一二三四五六七八九十百]+条|个保法|个人信息保护法|数据安全法|网络安全法|条文",
        text,
    ):
        return _intent(
            "law",
            "法规检索与问答",
            "可检索三部法律 210 条条文，或发起多轮法规问答；答案附条号引用与适用条件，供人工复核。",
            [("打开法规检索", "/law")],
            tool="search_law_articles",
        )
    if re.search(r"隐私政策|协议|文档|审查|复核|报告", text):
        return _intent(
            "document_review",
            "文档合规审查",
            "上传隐私政策或数据协议，系统切分条款后执行内置规则集（可叠加语义通道），输出绑定原文位置与法条依据的风险清单。",
            [("去上传文档", "/workbench")],
        )
    return _intent(
        "fallback",
        "还没识别到具体流程",
        "可以换个说法再描述一次，或直接从这些入口开始：",
        [
            ("文档审查", "/workbench"),
            ("产品审查", "/product-review"),
            ("数据出境", "/cross-border"),
            ("影响评估", "/dpia"),
            ("法规检索", "/law"),
        ],
    )
