from io import BytesIO

import pytest

from idca.knowledge.parser import parse
from idca.platform.errors import UnsupportedFormatError


def test_parse_txt_utf8():
    parsed = parse("第一条 目的\n内容".encode(), "policy.txt")
    assert "第一条" in parsed.text


def test_parse_txt_gbk():
    parsed = parse("第一条 目的".encode("gb18030"), "policy.txt")
    assert "第一条" in parsed.text


def test_parse_docx():
    from docx import Document

    document = Document()
    document.add_paragraph("第一条 目的")
    document.add_paragraph("为提供服务收集必要信息。")
    buffer = BytesIO()
    document.save(buffer)

    parsed = parse(buffer.getvalue(), "policy.docx")
    assert "第一条" in parsed.text
    assert "必要信息" in parsed.text


def test_unsupported_format():
    with pytest.raises(UnsupportedFormatError):
        parse(b"MZ", "malware.exe")
