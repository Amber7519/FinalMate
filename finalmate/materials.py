"""资料核对：内置 Q4 人工摘要、哈希绑定、空页/公式缺失检测与上下文配额。"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .config import SAMPLE_DATA_DIR
from .pdf_utils import PDFDocument, empty_page_numbers

REFERENCE_PATH = SAMPLE_DATA_DIR / "rop_reference.json"
CONTEXT_QUOTAS = {"slides": 0.40, "homework": 0.35, "solutions": 0.25}
BROKEN_FORMULA_PATTERN = re.compile(
    r"(?:[=＝]\s*(?:[.。]|$|\bb\)))|(?:[+\-*/×÷]\s*$)"
)


def file_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_reference_file() -> dict | None:
    try:
        return json.loads(REFERENCE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def load_rop_reference(docs: dict[str, PDFDocument]) -> dict | None:
    """只在示例文件哈希匹配时返回人工核对摘要。"""
    reference = _read_reference_file()
    solutions = docs.get("solutions")
    if not reference or solutions is None:
        return None
    if file_sha256(solutions.data) != reference.get("file_sha256"):
        return None
    expected_files = reference.get("files") or {}
    for doc in docs.values():
        expected = expected_files.get(doc.name)
        if expected and file_sha256(doc.data) != expected:
            return None
    return reference


def example_refs(topic: dict, docs: dict[str, PDFDocument], reference: dict | None) -> list[dict]:
    """返回已绑定示例的题目与解答原页。与模型提炼的考点出处分开记录。"""
    if not reference or not reference.get("profile") or topic.get("profile") != reference["profile"]:
        return []
    links = []
    for role, filename, pages in (
        ("homework", reference.get("homework_file"), reference.get("homework_pages")),
        ("solutions", reference.get("source_file"), [reference.get("source_page")]),
    ):
        key = f"sample_{role}" if f"sample_{role}" in docs else role
        doc = docs.get(key)
        if not doc or doc.name != filename or file_sha256(doc.data) != reference.get("files", {}).get(filename):
            return []
        if not pages or not all(type(p) is int and 1 <= p <= doc.page_count for p in pages):
            return []
        links.append({"doc_id": key, "role": role, "pages": list(pages)})
    return links


def reference_context(reference: dict | None) -> str:
    if not reference:
        return ""
    formulas = "\n".join(f"- {item}" for item in reference.get("formulas") or [])
    parameters = json.dumps(reference.get("parameters") or {}, ensure_ascii=False)
    results = json.dumps(reference.get("results") or {}, ensure_ascii=False)
    return (
        f"【{reference.get('source_label', '人工核对摘要')}】\n"
        f"{reference.get('reference_text', '')}\n"
        f"结构化参数：{parameters}\n"
        f"核对结果：{results}\n"
        f"公式转写：\n{formulas}"
    )


def formula_suspect_pages(doc: PDFDocument) -> list[tuple[int, str]]:
    suspects: list[tuple[int, str]] = []
    for page_number, text in enumerate(doc.pages, start=1):
        if not text:
            continue
        if BROKEN_FORMULA_PATTERN.search(text):
            suspects.append((page_number, "检测到等号后缺少数值或行尾孤立运算符，公式可能未被文本完整提取"))
        elif re.search(r"\bThis is\s*$", text) or re.search(r"\bTotal\s*$", text):
            suspects.append((page_number, "页面文本在公式处截断"))
    return suspects


def material_health(docs: dict[str, PDFDocument], reference: dict | None) -> dict:
    empty_pages: dict[str, list[int]] = {}
    suspect: dict[str, list[dict]] = {}
    warnings: list[str] = []
    for key, doc in docs.items():
        empty = empty_page_numbers(doc)
        if empty:
            empty_pages[key] = empty
            warnings.append(
                f"{doc.name} 有 {len(empty)} 页没有可提取文本（p.{'、'.join(map(str, empty[:8]))}）。"
                "原页 PNG 仍可预览，但模型可能读不到这些页。"
            )
        if key in {"homework", "solutions"}:
            pages = formula_suspect_pages(doc)
            if pages:
                suspect[key] = [{"page": page, "reason": reason} for page, reason in pages]
                warnings.append(
                    f"{doc.name} 的公式可能未被完整提取（p.{'、'.join(str(page) for page, _ in pages)}）；"
                    "请以原页 PNG 和人工核对摘要为准。"
                )
    if reference:
        warnings.insert(
            0,
            f"已绑定人工核对摘要：{reference.get('source_label', '')}（文件哈希匹配）。",
        )
    elif docs.get("solutions"):
        warnings.insert(
            0,
            "未匹配到内置人工核对摘要：答案公式只能依赖 PDF 文本提取，复杂公式请人工核对原页。",
        )
    return {
        "empty_pages": empty_pages,
        "formula_suspect": suspect,
        "warnings": warnings,
        "reference_matched": bool(reference),
    }


def allocate_context_quotas(total_chars: int) -> dict[str, int]:
    return {
        key: max(0, int(total_chars * ratio))
        for key, ratio in CONTEXT_QUOTAS.items()
    }


def truncate_to_quota(text: str, quota: int, label: str) -> str:
    if len(text) <= quota:
        return text
    return text[:quota].rstrip() + f"\n…（{label}上下文达到配额，已截断）"


def detect_language(docs: dict[str, PDFDocument], topic: dict | None = None) -> str:
    """优先使用本考点的作业原页，无法判断时再看课件、答案。"""
    refs = (topic or {}).get("evidence_refs") or []
    for role in ("homework", "slides", "solutions"):
        chunks = []
        for ref in refs:
            doc = docs.get(ref.get("doc_id"))
            if doc and ref.get("role") == role:
                chunks.extend(doc.page_text(p) for p in ref.get("pages", [])
                              if isinstance(p, int) and 1 <= p <= doc.page_count)
        if not refs and role in docs:
            chunks.extend(docs[role].pages)
        text = " ".join(chunks)
        cjk = sum("\u4e00" <= c <= "\u9fff" for c in text)
        latin = sum(c.isascii() and c.isalpha() for c in text)
        if cjk or latin:
            return "中文" if cjk and cjk >= latin * 0.2 else "English"
    return "English"


def resolve_language(choice: str | None, docs: dict[str, PDFDocument], topic: dict | None = None) -> str:
    choice = str(choice or "auto").strip()
    return choice if choice in {"中文", "English"} else detect_language(docs, topic)


def demo_default_for_source(is_sample: bool) -> bool:
    """内置示例默认开启演示参数；上传资料默认关闭。"""
    return bool(is_sample)
