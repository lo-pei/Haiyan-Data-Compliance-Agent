"""静态 HTML 事实抽取：文本、链接、脚本、表单与隐私政策候选（纯函数）。"""

from idca.knowledge.html_facts import extract_facts, text_mentions_policy

PAGE = """
<html>
<head>
  <title>示例商城 &amp; 服务</title>
  <base href="https://cdn.example.com/site/">
  <script src="https://www.googletagmanager.com/gtag/js"></script>
  <script src="/js/app.js"></script>
  <script>var inline = 1;</script>
  <style>.x{color:red}</style>
</head>
<body>
  <h1>欢迎</h1>
  <p>我们收集您的邮箱与手机号。&#20320;&#22909;</p>
  <form action="/submit" method="post">
    <input type="email" name="email">
    <input type="tel" name="phone">
    <input type="text" name="search">
  </form>
  <a href="/about">关于我们</a>
  <a href="/privacy" rel="privacy">隐私政策</a>
  <a href="javascript:void(0)">忽略</a>
  <a href="https://other.example.org/policy">第三方隐私说明</a>
</body>
</html>
"""


def test_extract_text_title_and_entities():
    facts = extract_facts(PAGE, "https://example.com/index.html")
    assert facts.title == "示例商城 & 服务"
    assert "我们收集您的邮箱与手机号。你好" in facts.text
    assert "var inline" not in facts.text
    assert "color:red" not in facts.text


def test_links_are_absolute_and_skip_javascript():
    facts = extract_facts(PAGE, "https://example.com/index.html")
    hrefs = [link.href for link in facts.links]
    # base href 生效：/privacy 与 /about 按 CDN 基址解析（与浏览器行为一致）
    assert "https://cdn.example.com/privacy" in hrefs
    assert "https://cdn.example.com/about" in hrefs
    assert "https://other.example.org/policy" in hrefs
    assert all(not href.startswith("javascript:") for href in hrefs)


def test_script_hosts_and_inline_count():
    facts = extract_facts(PAGE, "https://example.com/index.html")
    assert "www.googletagmanager.com" in facts.script_hosts
    assert "cdn.example.com" in facts.script_hosts  # /js/app.js 按 base 解析
    assert facts.inline_script_count == 1
    assert "www.googletagmanager.com" in facts.third_party_script_hosts
    # 页面主机是 example.com，cdn 子域算第三方脚本
    assert "cdn.example.com" in facts.third_party_script_hosts
    assert "example.com" not in facts.third_party_script_hosts


def test_forms_and_collected_fields():
    facts = extract_facts(PAGE, "https://example.com/index.html")
    assert facts.forms and facts.forms[0].method == "post"
    assert "email:email" in facts.forms[0].fields
    assert "email:email" in facts.collected_fields
    assert "tel:phone" in facts.collected_fields


def test_policy_candidates_ranked():
    facts = extract_facts(PAGE, "https://example.com/index.html")
    assert facts.policy_candidates
    assert facts.policy_candidates[0] == "https://cdn.example.com/privacy"


def test_malformed_html_does_not_raise():
    # 未闭合的 <a> 不产生链接事实，但文本仍可抽取且不抛异常
    facts = extract_facts("<div><a href='/privacy'>隐私政策</p></div", "https://example.com/")
    assert "隐私政策" in facts.text
    assert facts.links == []


def test_text_mentions_policy():
    assert text_mentions_policy("请阅读我们的隐私政策")
    assert text_mentions_policy("See our Privacy Policy")
    assert not text_mentions_policy("这是一段普通的介绍文字")