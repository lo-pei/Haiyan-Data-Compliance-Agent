"""PDF 渲染公共设施：中文字体定位、带页码页脚的文档与封面页。

PDF 必须内嵌字体才能呈现中文：`IDCA_PDF_FONT_PATH` 显式指定优先，其次探测常见
系统路径；找不到字体时抛 503，而不是生成一份全是方块的报告。
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from idca.platform.errors import PdfRenderUnavailableError

if TYPE_CHECKING:
    from fpdf import FPDF

PDF_FONT_ENV = "IDCA_PDF_FONT_PATH"
PDF_FONT_CANDIDATES = (
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simsun.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
)


def resolve_pdf_font() -> str:
    """定位可用的中文字体文件：`IDCA_PDF_FONT_PATH` 优先，其次探测系统常见路径。

    找不到字体时抛 503，而不是生成一份全是方块的报告。
    """
    explicit = os.environ.get(PDF_FONT_ENV, "").strip()
    if explicit:
        if Path(explicit).is_file():
            return explicit
        raise PdfRenderUnavailableError(f"PDF 字体文件不存在：{explicit}")
    for candidate in PDF_FONT_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    raise PdfRenderUnavailableError(
        f"未找到可用的中文字体，请设置 {PDF_FONT_ENV} 指向 .ttf/.ttc 字体文件"
    )


def make_pdf(footer_text: str, *, cover: bool = False) -> FPDF:
    """FPDF 实例：注册中文字体（族名 cjk）、16pt 下边距自动分页、已加好第一页。

    页脚居中写「footer_text · 第 N 页」；cover=True 时首页（封面）不写页脚，
    与 Word 版不同首页页眉页脚的版式对齐。
    """
    from fpdf import FPDF

    font_path = resolve_pdf_font()

    class BrandedPdf(FPDF):
        def footer(self) -> None:
            if cover and self.page_no() == 1:
                return
            self.set_y(-12)
            self.set_font("cjk", size=8)
            self.set_text_color(130, 130, 130)
            self.cell(0, 5, f"{footer_text} · 第 {self.page_no()} 页", align="C")
            self.set_text_color(20, 20, 20)

    pdf = BrandedPdf()
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.add_font("cjk", "", font_path)
    pdf.add_page()
    return pdf


def add_pdf_cover(
    pdf: FPDF,
    *,
    org_name: str,
    title: str,
    subtitle: str,
    meta_lines: list[str],
    confidential: str,
    recipient: str = "",
    note: str = "",
) -> None:
    """封面页：机构名、标题、副标题、元信息、报送对象、日期、附加说明与保密声明，居中排版。

    `recipient` / `note` 为租户级封面附加文案（CR-176），空串不显示。
    调用方随后 `pdf.add_page()` 让正文另起一页。
    """

    def centered(text: str, size: int, height: float) -> None:
        pdf.set_font("cjk", size=size)
        pdf.multi_cell(0, height, text, align="C", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(45)
    centered(org_name, 16, 10)
    pdf.ln(4)
    centered(title, 26, 14)
    pdf.ln(6)
    centered(subtitle, 16, 10)
    pdf.ln(12)
    for line in meta_lines:
        centered(line, 11, 8)
    if recipient:
        centered(recipient, 11, 8)
    pdf.ln(8)
    centered(datetime.now().strftime("%Y-%m-%d"), 11, 8)
    if note:
        pdf.ln(6)
        centered(note, 10, 8)
        pdf.ln(10)
    else:
        pdf.ln(18)
    centered(confidential, 10, 8)