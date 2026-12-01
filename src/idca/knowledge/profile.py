"""文档画像：从正文识别场景特征，用于收敛规则的适用性。"""

from dataclasses import dataclass, field

# trait -> (中文名, 触发词)
TRAITS: dict[str, tuple[str, tuple[str, ...]]] = {
    "sensitive": (
        "敏感个人信息",
        ("生物识别", "人脸", "指纹", "医疗健康", "金融账户", "行踪轨迹", "宗教信仰", "特定身份"),
    ),
    "minors": ("未成年人", ("未成年人", "儿童", "不满十四周岁")),
    "cross_border": ("数据跨境", ("跨境", "出境", "境外")),
    "sharing": ("第三方共享", ("共享", "转让", "对外提供", "第三方")),
    "automation": (
        "自动化决策",
        ("自动化决策", "个性化推荐", "算法推荐", "定向推送", "精准营销"),
    ),
    "public_disclosure": ("公开披露", ("公开披露", "公开个人信息", "对外公示")),
    "entrust": ("委托处理", ("委托处理", "受托方", "受托人")),
    "joint": ("共同处理", ("共同处理",)),
    "merger": ("合并分立", ("合并", "分立", "收购", "破产")),
    "camera": ("图像采集", ("人脸识别", "图像采集", "视频监控", "摄像头")),
    "large_platform": ("大型平台", ("用户数量巨大", "大型平台", "大型互联网平台")),
}


@dataclass(slots=True)
class DocumentProfile:
    traits: set[str] = field(default_factory=set)

    @property
    def labels(self) -> list[str]:
        return [TRAITS[trait][0] for trait in sorted(self.traits) if trait in TRAITS]

    def to_dict(self) -> dict:
        return {"traits": sorted(self.traits), "labels": self.labels}


def profile_text(text: str) -> DocumentProfile:
    """按触发词识别文档涉及的业务场景。未命中的场景视为不适用。"""
    traits = {
        trait
        for trait, (_, words) in TRAITS.items()
        if any(word in text for word in words)
    }
    return DocumentProfile(traits)
