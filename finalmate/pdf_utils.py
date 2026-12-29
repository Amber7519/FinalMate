"""PDF 读取、逐页文本提取与原页 PNG 渲染。"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

try:  # PyMuPDF >= 1.24 推荐的新包名
    import pymupdf
except ImportError:  # 兼容旧版本
    import fitz as pymupdf


class PDFError(RuntimeError):
    pass


@dataclass
class PDFDocument:
    key: str
    name: str
    data: bytes
    page_count: int
    pages: list[str]

    @property
    def label(self) -> str:
        return f"{self.name}（{self.page_count} 页）"

    def page_text(self, page_number: int, limit: int | None = None) -> str:
        if not 1 <= page_number <= self.page_count:
            return ""
        text = self.pages[page_number - 1]
        if limit and len(text) > limit:
            return text[:limit].rstrip() + " …"
        return text

    def text_for_pages(self, pages: list[int], limit_per_page: int | None = None) -> str:
        chunks = []
        for page in sorted({p for p in pages if 1 <= p <= self.page_count}):
            chunks.append(f"[{self.name} p.{page}] {self.page_text(page, limit_per_page)}")
        return "\n".join(chunks)

    def first_page_with_text(self) -> int:
        for index, text in enumerate(self.pages, start=1):
            if text.strip():
                return index
        return 1


def clean_text(text: str) -> str:
    """把 PDF 中常见的数学斜体字符归一化，并压成可读段落。"""
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    lines = [" ".join(line.split()) for line in text.splitlines()]
    lines = [line for line in lines if line]
    return " ".join(lines)


def load_pdf_bytes(data: bytes, name: str, key: str) -> PDFDocument:
    if not data:
        raise PDFError(f"{name} 是空文件")
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001 - 统一转换成可展示错误
        raise PDFError(f"无法打开 {name}：{exc}") from exc
    try:
        if doc.needs_pass:
            raise PDFError(f"{name} 已加密，请先解除密码保护")
        if doc.page_count == 0:
            raise PDFError(f"{name} 没有页面")
        pages = [clean_text(page.get_text("text")) for page in doc]
        return PDFDocument(key=key, name=name, data=data, page_count=doc.page_count, pages=pages)
    finally:
        doc.close()


def load_pdf_path(path: str | Path, key: str, name: str | None = None) -> PDFDocument:
    p = Path(path)
    if not p.exists():
        raise PDFError(f"找不到文件：{p}")
    return load_pdf_bytes(p.read_bytes(), name or p.name, key)


@lru_cache(maxsize=96)
def _render_cached(data: bytes, page_number: int, dpi: int) -> bytes:
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        if not 1 <= page_number <= doc.page_count:
            raise PDFError(f"页码 {page_number} 超出 1–{doc.page_count}")
        page = doc[page_number - 1]
        zoom = dpi / 72.0
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        return pix.tobytes("png")
    finally:
        doc.close()


def render_page_png(doc: PDFDocument, page_number: int, dpi: int = 150) -> bytes:
    """按物理页码（从 1 开始）渲染 PNG；结果按文件字节缓存。"""
    if not 1 <= page_number <= doc.page_count:
        raise PDFError(f"页码 {page_number} 超出 {doc.name} 的 1–{doc.page_count}")
    return _render_cached(doc.data, page_number, int(dpi))


def png_size(png_bytes: bytes) -> tuple[int, int]:
    """不依赖 Pillow，读取 PNG IHDR 的宽高。"""
    if len(png_bytes) < 24 or not png_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        raise PDFError("不是有效的 PNG 数据")
    width = int.from_bytes(png_bytes[16:20], "big")
    height = int.from_bytes(png_bytes[20:24], "big")
    return width, height


def empty_page_numbers(doc: PDFDocument) -> list[int]:
    return [index for index, text in enumerate(doc.pages, start=1) if not text.strip()]


def short_page_numbers(doc: PDFDocument, min_chars: int = 40) -> list[int]:
    return [
        index
        for index, text in enumerate(doc.pages, start=1)
        if 0 < len(text.strip()) < min_chars
    ]
