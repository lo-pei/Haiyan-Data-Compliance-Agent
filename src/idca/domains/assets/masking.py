"""采样脱敏：样例值入库与导出前做部分掩码。

保留少量首尾字符用于辨认类型（身份证、手机号、邮箱等），中间一律替换为 `*`；
字段名、注释与分级依据不受影响。
"""


def mask_value(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    if "@" in text:
        local, _, domain = text.partition("@")
        if local and domain:
            head = local[:2] if len(local) > 1 else local
            return f"{head}***@{domain}"
    if len(text) <= 2:
        return text[0] + "*" * (len(text) - 1)
    digits = sum(char.isdigit() for char in text)
    # 证件号、手机号、银行卡等以数字为主的值：保留首尾便于辨认
    if digits >= len(text) * 0.6 and len(text) >= 6:
        head, tail = (3, 4) if len(text) >= 11 else (2, 2)
        if len(text) <= head + tail:
            head, tail = 1, 1
        return text[:head] + "*" * (len(text) - head - tail) + text[-tail:]
    # 地址、姓名等文本：长值保留首尾各两个字符
    if len(text) >= 10:
        return text[:2] + "*" * (len(text) - 4) + text[-2:]
    return text[:1] + "*" * (len(text) - 1)


def mask_samples(values: list[str]) -> list[str]:
    return [mask_value(value) for value in values]
