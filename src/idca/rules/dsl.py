from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class NearPair(BaseModel):
    """邻近匹配：left 与 right 在 window 字符内共现即视为命中。"""

    left: list[str]
    right: list[str]
    window: int = 30


class Predicate(BaseModel):
    """文本谓词。命中语义：

    - any_match：任一词出现即为真
    - all_match：全部词出现才为真
    - none_match：全部词都不出现才为真（用于「缺失条款」类判断）
    - near：任一词对在窗口内共现即为真（用于「提供给合作方」这类变体）
    - regex_match：任一正则命中即为真（用于「10 个工作日」这类数值表达）
    - all_of / any_of / not：组合
    """

    model_config = ConfigDict(populate_by_name=True)

    any_match: list[str] | None = None
    all_match: list[str] | None = None
    none_match: list[str] | None = None
    near: list[NearPair] | None = None
    regex_match: list[str] | None = None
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
    suggestion: str
    detect: Predicate
    # 语义通道判断问题；为空表示该规则只走确定性通道
    semantic: str | None = None
    # 文档画像必须命中的场景特征；为空表示不限场景
    requires: list[str] = Field(default_factory=list)
    # 本规则负责定义的场景：其触发词将进入画像词表
    provides: list[str] = Field(default_factory=list)
    scope: Literal["document", "segment"] = "document"


class RuleSet(BaseModel):
    version: str
    jurisdiction: str
    rules: list[Rule]


Predicate.model_rebuild()
