from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class NearPair(BaseModel):
    """邻近匹配：left 与 right 在 window 字符内共现即视为命中。"""

    left: list[str]
    right: list[str]
    window: int = 30


class NegatedAction(BaseModel):
    """否定作用域：行为词前 window 字内出现否定词，即视为「没有做这个动作」。

    用于替代「不会向第三方提供」这类逐条枚举的短语表。
    excluded 里是含否定字但不是否定的搭配，如「不得不」「不论」。
    """

    terms: list[str]
    negators: list[str] = Field(
        default_factory=lambda: ["不", "未", "不得", "禁止", "严禁", "绝不", "永不", "无"]
    )
    window: int = 12
    excluded: list[str] = Field(
        default_factory=lambda: ["不得不", "不论", "不仅", "不断", "不同", "不久", "不少", "无论"]
    )


class Predicate(BaseModel):
    """文本谓词。命中语义：

    - any_match：任一词出现即为真
    - all_match：全部词出现才为真
    - none_match：全部词都不出现才为真（用于「缺失条款」类判断）
    - near：任一词对在窗口内共现即为真（用于「提供给合作方」这类变体）
    - regex_match：任一正则命中即为真（用于「10 个工作日」这类数值表达）
    - negated：行为词被否定词修饰即为真（用于识别「不会对外提供」这类否定承诺）
    - unless：否决条件。主体命中但否决条件也命中时，整体判为未命中
    - all_of / any_of / not：组合
    """

    model_config = ConfigDict(populate_by_name=True)

    any_match: list[str] | None = None
    all_match: list[str] | None = None
    none_match: list[str] | None = None
    near: list[NearPair] | None = None
    regex_match: list[str] | None = None
    negated: NegatedAction | None = None
    unless: "Predicate | None" = None
    all_of: list["Predicate"] | None = None
    any_of: list["Predicate"] | None = None
    not_: "Predicate | None" = Field(default=None, alias="not")


class Rule(BaseModel):
    id: str
    name: str
    category: str = "通用"
    severity: Literal["high", "medium", "low"]
    law: str
    article: str
    # 显式法规代码（如 PIPL/DSL/CSL/NDSR）：影响提示按代码匹配，law/article 仅用于展示。
    # 旧规则未填时由 updates.py 按 law 法规主体名称反查；无法映射的引用列入待核对清单。
    law_code: str | None = None
    # 同一条规则引用多部法规时逐项列出；非空时以本列表为准，每项独立按法规匹配条号。
    references: list["RuleReference"] = Field(default_factory=list)
    suggestion: str
    detect: Predicate
    # 语义通道判断问题；为空表示该规则只走确定性通道
    semantic: str | None = None
    # 文档画像必须命中的场景特征；为空表示不限场景
    requires: list[str] = Field(default_factory=list)
    # 本规则负责定义的场景：其触发词将进入画像词表
    provides: list[str] = Field(default_factory=list)
    scope: Literal["document", "segment"] = "document"


class RuleReference(BaseModel):
    """规则引用的一部法规与条号；`law` 仅用于展示，匹配以 `law_code` 为准。"""

    law_code: str | None = None
    law: str = ""
    article: str


class RuleSet(BaseModel):
    version: str
    jurisdiction: str
    rules: list[Rule]


Predicate.model_rebuild()
Rule.model_rebuild()
