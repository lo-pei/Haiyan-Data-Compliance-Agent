from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Predicate(BaseModel):
    """文本谓词。命中语义：

    - any_match：任一词出现即为真
    - all_match：全部词出现才为真
    - none_match：全部词都不出现才为真（用于「缺失条款」类判断）
    - all_of / any_of / not：组合
    """

    model_config = ConfigDict(populate_by_name=True)

    any_match: list[str] | None = None
    all_match: list[str] | None = None
    none_match: list[str] | None = None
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
    scope: Literal["document", "segment"] = "document"


class RuleSet(BaseModel):
    version: str
    jurisdiction: str
    rules: list[Rule]


Predicate.model_rebuild()
