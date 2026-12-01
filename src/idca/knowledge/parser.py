from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from idca.platform.errors import UnsupportedFormatError

TEXT_SUFFIXES = {".txt", ".md", ".markdown"}


@dataclass(slots=True)
class ParsedDocument:
    text: str
    page_count: int


def parse(data: bytes, filename: str) -> ParsedDocument:
    """按扩展名分发解析。失败抛出 AppError 子类，由上层决定是否降级。"""
    suffix = Path(filename).suffix.lower()
    if suffix in TEXT_SUFFIXES:
        return _parse_text(data)
    if suffix == ".pdf":
        return _parse_pdf(data)
    if suffix == ".docx":
        return _parse_docx(data)
    raise UnsupportedFormatError(f"暂不支持的格式：{suffix or '未知'}")


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _parse_text(data: bytes) -> ParsedDocument:
    text = _decode(data).strip()
    return ParsedDocument(text=text, page_count=0)


def _parse_pdf(data: bytes) -> ParsedDocument:
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(data))
    pages = [(page.extract_text() or "").strip() for page in reader.pages]
    return ParsedDocument(text="\n\n".join(p for p in pages if p), page_count=len(pages))


def _parse_docx(data: bytes) -> ParsedDocument:
    from docx import Document as DocxDocument

    document = DocxDocument(BytesIO(data))
    blocks = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                blocks.append("\t".join(cells))
    text = "\n".join(block for block in blocks if block.strip())
    return ParsedDocument(text=text, page_count=0)
