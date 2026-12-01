from idca.knowledge.segmenter import split

POLICY = """第一条 处理目的
为向您提供服务，我们将收集并使用您的个人信息。

第二条 收集范围
我们可能收集您的姓名、手机号、设备信息。

第三条 共享与转让
除法律法规规定外，我们不会向第三方共享您的个人信息。
"""


def test_split_by_chinese_articles():
    drafts = split(POLICY)
    assert len(drafts) == 3
    assert drafts[0].heading.startswith("第一条")
    assert drafts[2].text.startswith("第三条")
    assert [d.index for d in drafts] == [0, 1, 2]


def test_offsets_point_into_source():
    drafts = split(POLICY)
    for draft in drafts:
        assert POLICY[draft.char_start : draft.char_start + 4] in draft.text


def test_paragraph_fallback_without_numbering():
    text = "第一段内容。\n\n第二段内容。\n\n第三段内容。"
    drafts = split(text)
    assert len(drafts) >= 1
    assert drafts[0].char_start == 0


def test_empty_text():
    assert split("   ") == []
