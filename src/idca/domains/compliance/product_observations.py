"""产品页可观测事实 → 观测项与产品级结论（纯函数，不触网、不碰库）。

观测均为「启发式」：只描述抓取时点页面上能看到什么，不代表产品实际的数据
处理行为。每条观测都携带启发式说明与误报提示，供报告如实披露。
"""

from __future__ import annotations

from dataclasses import dataclass

from idca.knowledge.html_facts import HtmlFacts

# 常见第三方统计/广告域名后缀（>= 命中即提示「可能涉及第三方跟踪」，不等于确认跟踪）
TRACKER_SUFFIXES = (
    "google-analytics.com",
    "googletagmanager.com",
    "doubleclick.net",
    "googleadservices.com",
    "hm.baidu.com",
    "cnzz.com",
    "umeng.com",
    "umengcloud.com",
    "talkingdata.com",
    "mixpanel.com",
    "hotjar.com",
    "segment.io",
    "amplitude.com",
)

# 常见同意管理平台（CMP）域名片段
CMP_HOST_HINTS = (
    "onetrust",
    "cookiebot",
    "cookieyes",
    "didomi",
    "iubenda",
    "usercentrics",
    "cookie-script",
    "osano",
)

# Cookie/同意提示的文本信号（避免把泛化的「同意本政策」当成横幅）
CONSENT_TERMS = (
    "cookie",
    "同意并继续",
    "接受全部",
    "接受所有",
    "拒绝全部",
    "隐私设置",
    "隐私偏好",
    "accept all",
    "reject all",
    "manage preferences",
)

OBSERVATION_SPECS: dict[str, dict[str, str]] = {
    "https_transport": {
        "label": "HTTPS 传输",
        "heuristic": "检查最终 URL 的协议是否为 https",
        "false_positive_hint": "测试或预览环境可能临时使用 http，需结合部署场景判断",
    },
    "privacy_policy_link": {
        "label": "隐私政策入口",
        "heuristic": "匹配链接文本/地址中的隐私政策关键词（同域优先），不执行 JS",
        "false_positive_hint": (
            "SPA 动态渲染、页脚折叠或 iframe 中的链接可能漏检；粘贴文本模式无法确认入口"
        ),
    },
    "privacy_policy_reachable": {
        "label": "隐私政策可达性",
        "heuristic": "抓取发现的政策链接并要求可见正文不少于 500 字",
        "false_positive_hint": "政策页依赖 JS 渲染、登录墙或地域跳转时可能抓取失败",
    },
    "consent_mechanism": {
        "label": "Cookie/同意提示",
        "heuristic": "匹配 Cookie/同意类关键词与常见同意管理平台（CMP）脚本域名",
        "false_positive_hint": "CMP 由 JS 动态加载、App 内完成同意或按地区不展示时可能漏检",
    },
    "pi_collection_form": {
        "label": "个人信息收集表单",
        "heuristic": "统计表单中 email/手机/姓名/身份证等常见字段名（启发式）",
        "false_positive_hint": "搜索框、客服表单可能被计入；该观测不判断是否实际提交或如何使用",
    },
    "third_party_scripts": {
        "label": "第三方脚本",
        "heuristic": "统计 <script src> 中与页面不同域的域名数量",
        "false_positive_hint": "CDN 与 UI 组件库同样是第三方脚本，并不等同于跟踪",
    },
    "tracker_domains": {
        "label": "第三方跟踪域名",
        "heuristic": "脚本域名命中已知分析/广告域名后缀清单",
        "false_positive_hint": "自建分析、CNAME 伪装或同意后才加载的脚本会造成误判或漏检",
    },
}

VERDICT_LABELS = {
    "high_risk": "发现高风险项",
    "attention": "发现需关注项",
    "no_issue": "未发现明显问题（不代表合规）",
}


@dataclass
class PageEvidence:
    """生成观测所需的全部证据（由产品审查服务在抓取/粘贴后组装）。"""

    final_url: str
    text: str
    facts: HtmlFacts | None  # None 表示粘贴文本模式：DOM 类观测不可用
    policy_status: str  # present / fetched / failed / absent / unknown
    policy_url: str = ""
    pasted: bool = False


def _snippet(text: str, term: str, radius: int = 40) -> str:
    lowered = (text or "").lower()
    index = lowered.find(term.lower())
    if index < 0:
        return ""
    start = max(0, index - radius)
    end = min(len(text), index + len(term) + radius)
    return " ".join(text[start:end].split())


def _match_trackers(hosts: list[str]) -> list[str]:
    hits: list[str] = []
    for host in hosts:
        lowered = host.lower()
        for suffix in TRACKER_SUFFIXES:
            if lowered == suffix or lowered.endswith("." + suffix):
                if host not in hits:
                    hits.append(host)
                break
    return hits


def _has_cmp_host(hosts: list[str]) -> str:
    for host in hosts:
        lowered = host.lower()
        for hint in CMP_HOST_HINTS:
            if hint in lowered:
                return host
    return ""


def _obs(
    key: str,
    status: str,
    severity: str,
    evidence: str = "",
    detail: dict | None = None,
) -> dict:
    spec = OBSERVATION_SPECS[key]
    return {
        "key": key,
        "label": spec["label"],
        "status": status,
        "severity": severity,
        "evidence": evidence[:500],
        "detail": detail or {},
        "heuristic": spec["heuristic"],
        "false_positive_hint": spec["false_positive_hint"],
    }


def observe(evidence: PageEvidence) -> list[dict]:
    """把页面证据转成观测项列表（顺序固定，便于报告与 UI 稳定展示）。"""
    observations: list[dict] = []
    facts = evidence.facts

    # 1. HTTPS
    scheme = (evidence.final_url or "").split(":", 1)[0].lower()
    if scheme == "https":
        observations.append(
            _obs("https_transport", "present", "info", evidence.final_url, {"scheme": scheme})
        )
    elif scheme == "http":
        observations.append(
            _obs(
                "https_transport",
                "warning",
                "low",
                evidence.final_url,
                {"scheme": scheme},
            )
        )
    else:
        observations.append(_obs("https_transport", "unknown", "info", "", {}))

    # 2. 隐私政策入口
    if evidence.policy_status == "absent" and not evidence.pasted:
        observations.append(
            _obs(
                "privacy_policy_link",
                "absent",
                "high",
                "页面未发现隐私政策链接（启发式：链接文本与地址关键词匹配）",
                {"candidates": []},
            )
        )
    elif evidence.policy_url:
        observations.append(
            _obs(
                "privacy_policy_link",
                "present",
                "info",
                evidence.policy_url,
                {"policy_url": evidence.policy_url},
            )
        )
    else:
        observations.append(
            _obs(
                "privacy_policy_link",
                "unknown",
                "info",
                "基于粘贴文本无法确认隐私政策入口",
                {},
            )
        )

    # 3. 隐私政策可达性
    if evidence.policy_status == "fetched":
        observations.append(
            _obs("privacy_policy_reachable", "present", "info", evidence.policy_url, {})
        )
    elif evidence.policy_status == "failed":
        observations.append(
            _obs(
                "privacy_policy_reachable",
                "warning",
                "medium",
                f"政策页抓取失败或正文过短：{evidence.policy_url}",
                {},
            )
        )
    else:
        observations.append(_obs("privacy_policy_reachable", "unknown", "info", "", {}))

    # 4. Cookie/同意提示
    text_signal = ""
    for term in CONSENT_TERMS:
        if term in (evidence.text or "").lower():
            text_signal = term
            break
    cmp_host = _has_cmp_host(facts.script_hosts) if facts else ""
    if evidence.pasted:
        if text_signal:
            observations.append(
                _obs(
                    "consent_mechanism",
                    "present",
                    "info",
                    _snippet(evidence.text, text_signal),
                    {"matched_term": text_signal},
                )
            )
        else:
            observations.append(
                _obs("consent_mechanism", "unknown", "info", "基于粘贴文本无法观测同意提示组件", {})
            )
    elif text_signal or cmp_host:
        observations.append(
            _obs(
                "consent_mechanism",
                "present",
                "info",
                _snippet(evidence.text, text_signal) if text_signal else cmp_host,
                {"matched_term": text_signal, "cmp_host": cmp_host},
            )
        )
    else:
        has_context = bool(facts and (facts.third_party_script_hosts or facts.collected_fields))
        observations.append(
            _obs(
                "consent_mechanism",
                "absent",
                "medium" if has_context else "low",
                "未检测到 Cookie/同意提示关键词或常见 CMP 域名",
                {},
            )
        )

    # 5. 个人信息收集表单
    if evidence.pasted:
        observations.append(
            _obs("pi_collection_form", "unknown", "info", "基于粘贴文本无法观测表单", {})
        )
    elif facts and facts.collected_fields:
        observations.append(
            _obs(
                "pi_collection_form",
                "present",
                "info",
                "、".join(facts.collected_fields[:10]),
                {"fields": facts.collected_fields[:20]},
            )
        )
    else:
        observations.append(
            _obs("pi_collection_form", "absent", "info", "未发现常见个人信息收集字段（启发式）", {})
        )

    # 6. 第三方脚本
    if evidence.pasted:
        observations.append(
            _obs("third_party_scripts", "unknown", "info", "基于粘贴文本无法观测脚本引用", {})
        )
    elif facts and facts.third_party_script_hosts:
        count = len(facts.third_party_script_hosts)
        observations.append(
            _obs(
                "third_party_scripts",
                "present",
                "low" if count > 10 else "info",
                "、".join(facts.third_party_script_hosts[:10]),
                {"hosts": facts.third_party_script_hosts[:30], "count": count},
            )
        )
    else:
        observations.append(
            _obs("third_party_scripts", "absent", "info", "未发现第三方脚本引用", {})
        )

    # 7. 第三方跟踪域名
    if evidence.pasted:
        observations.append(
            _obs("tracker_domains", "unknown", "info", "基于粘贴文本无法观测脚本引用", {})
        )
    else:
        trackers = _match_trackers(facts.script_hosts) if facts else []
        if trackers:
            observations.append(
                _obs(
                    "tracker_domains",
                    "present",
                    "medium",
                    "、".join(trackers[:10]),
                    {"domains": trackers[:20]},
                )
            )
        else:
            observations.append(
                _obs("tracker_domains", "absent", "info", "未命中已知分析/广告域名清单", {})
            )

    return observations


def derive_verdict(observations: list[dict], finding_severities: list[str]) -> str:
    """产品级结论：high_risk / attention / no_issue（不宣称法律定性）。"""
    if any(item.get("severity") == "high" for item in observations):
        return "high_risk"
    if "high" in finding_severities:
        return "high_risk"
    if any(item.get("severity") in {"medium", "low"} for item in observations):
        return "attention"
    if any(severity in {"medium", "low"} for severity in finding_severities):
        return "attention"
    return "no_issue"