"""v0.6.1 批量资料：角色判定、逐文件提炼、跨文件合并与证据装配。"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

from . import prompts
from .abilities import ABILITY_REGISTRY, normalize_ability_ids
from .config import MAX_TOKENS_SUMMARY, TEMPERATURE_STRUCTURED
from .dedupe import original_from_reference, original_text_signature
from .llm import LLMClient
from .pdf_utils import PDFDocument
from .schemas import TOPIC_SCHEMA

ROLE_RATIOS = {"slides": 0.40, "homework": 0.35, "solutions": 0.25}
ROLE_LABELS = {"slides": "课件", "homework": "作业", "solutions": "答案"}
KIND_ROLES = {"slides": "slides", "homework": "homework", "solutions": "solutions",
              "past_exam": "homework", "scope": "slides", "notes": "slides", "rubric": "solutions"}
KIND_LABELS = {**ROLE_LABELS, "past_exam": "历年试题", "scope": "考试范围",
               "notes": "笔记", "rubric": "评分标准"}
ROLE_BUDGETS = {"slides": 32_000, "homework": 28_000, "solutions": 20_000}
ASSEMBLY_BUDGET = 30_000
MAX_FILES = 20
MAX_PAGES = 500
DEMO_MAX_FILES = 10
DEMO_MAX_PAGES = 200
BATCH_PAGE_THRESHOLD = 40
BATCH_CHAR_THRESHOLD = 30_000
BATCH_PAGE_SIZE = 20
MAX_WORKERS = 3


@dataclass
class BatchDocument:
    doc_id: str
    name: str
    pdf: PDFDocument
    role: str
    role_confidence: str = "high"
    role_source: str = "manual"
    role_confirmed: bool = True
    is_sample: bool = False
    status: str = "pending"
    error: str = ""
    batched: bool = False
    source_digest: str = ""
    kind: str = ""

    @property
    def page_count(self) -> int:
        return self.pdf.page_count

    @property
    def char_count(self) -> int:
        return sum(len(page) for page in self.pdf.pages)

    @property
    def extractable(self) -> bool:
        return bool(self.page_count and any(p.strip() for p in self.pdf.pages))

    @property
    def needs_confirmation(self) -> bool:
        return not self.role_confirmed

    @property
    def status_label(self) -> str:
        if self.needs_confirmation and self.status == "pending":
            return "待确认"
        return {
            "pending": "待提炼",
            "extracting": "提炼中",
            "done": "完成",
            "failed": "失败",
            "skipped": "跳过",
        }.get(self.status, self.status)


@dataclass
class RoleDecision:
    role: str
    confidence: str
    source: str
    reasons: list[str] = field(default_factory=list)


@dataclass
class CorpusExtraction:
    topics: list[dict]
    errors: dict[str, str]
    merge_log: list[dict]
    doc_topics: dict[str, list[dict]] = field(default_factory=dict)


def _keyword_in(text: str, word: str) -> bool:
    if re.search(r"[a-z]", word):
        pattern = rf"(?<![a-z]){re.escape(word)}(?:s|es)?(?![a-z])"
        return re.search(pattern, text, flags=re.IGNORECASE) is not None
    return word in text


def _filename_role(name: str) -> tuple[str | None, list[str]]:
    text = name.casefold()
    scores = {"slides": 0, "homework": 0, "solutions": 0}
    reasons: list[str] = []
    english = {
        "slides": ("slide", "lecture", "lect", "chapter", "deck", "presentation"),
        "homework": ("homework", "assignment", "problem", "exercise", "tutorial"),
        "solutions": ("solution", "answer", "soln", "marking"),
    }
    chinese = {
        "slides": ("课件", "讲义", "幻灯"),
        "homework": ("作业", "习题", "练习"),
        "solutions": ("答案", "解答", "参考"),
    }
    for role, words in english.items():
        for word in words:
            if _keyword_in(text, word):
                scores[role] += 2
                reasons.append(f"文件名含 {word}")
                break
    for role, words in chinese.items():
        for word in words:
            if _keyword_in(text, word):
                # 中文文件名权重更低，避免“参考答案”盖过英文 homework。
                scores[role] += 1
                reasons.append(f"文件名含 {word}")
                break
    best = max(scores.values())
    if best <= 0:
        return None, reasons
    winners = [role for role, score in scores.items() if score == best]
    if len(winners) != 1:
        return None, reasons
    return winners[0], reasons


def _first_page_role(pdf: PDFDocument) -> tuple[str | None, list[str]]:
    text = " ".join(pdf.pages[:1]).casefold()
    if not text:
        return None, []
    if any(_keyword_in(text, word) for word in ("solution", "answer", "答案", "解答", "参考")):
        return "solutions", ["首页文本像答案"]
    if any(_keyword_in(text, word) for word in ("homework", "assignment", "problem", "作业", "习题")):
        return "homework", ["首页文本像作业"]
    if any(_keyword_in(text, word) for word in ("lecture", "slide", "chapter", "课件", "讲义")):
        return "slides", ["首页文本像课件"]
    return None, []


def detect_role(name: str, pdf: PDFDocument) -> RoleDecision:
    filename_role, filename_reasons = _filename_role(name)
    page_role, page_reasons = _first_page_role(pdf)
    reasons = filename_reasons + page_reasons
    if filename_role and page_role and filename_role == page_role:
        return RoleDecision(filename_role, "high", "filename+first_page", reasons)
    if filename_role and page_role and filename_role != page_role:
        return RoleDecision(filename_role, "low", "conflict", reasons + ["文件名与首页文本冲突"])
    if filename_role:
        return RoleDecision(filename_role, "medium", "filename", reasons)
    if page_role:
        return RoleDecision(page_role, "medium", "first_page", reasons)
    return RoleDecision("slides", "low", "default", ["无法判定角色，默认课件，请确认"])


def make_document(
    pdf: PDFDocument,
    *,
    doc_id: str,
    role: str | None = None,
    is_sample: bool = False,
    role_confidence: str | None = None,
    role_source: str = "manual",
) -> BatchDocument:
    if role is None:
        decision = detect_role(pdf.name, pdf)
        role = decision.role
        role_confidence = decision.confidence
        role_source = decision.source
    role = role if role in ROLE_LABELS else "slides"
    confidence = role_confidence or ("high" if role_source == "manual" else "medium")
    return BatchDocument(
        doc_id=doc_id,
        name=pdf.name,
        pdf=pdf,
        role=role,
        role_confidence=confidence,
        role_source=role_source,
        role_confirmed=confidence == "high",
        is_sample=is_sample,
        status="pending",
    )


def legacy_entries(docs: dict[str, PDFDocument], *, is_sample: bool) -> list[BatchDocument]:
    entries: list[BatchDocument] = []
    for key in ("slides", "homework", "solutions"):
        pdf = docs.get(key)
        if pdf is None:
            continue
        entries.append(
            BatchDocument(
                doc_id=key,
                name=pdf.name,
                pdf=pdf,
                role=key,
                role_confidence="high",
                role_source="legacy",
                role_confirmed=True,
                is_sample=is_sample,
                status="done",
            )
        )
    return entries


def documents_map(entries: list[BatchDocument]) -> dict[str, PDFDocument]:
    return {entry.doc_id: entry.pdf for entry in entries}


def role_ratio(role: str) -> float:
    return ROLE_RATIOS.get(role, ROLE_RATIOS["slides"])


def check_limits(entries: list[BatchDocument], *, demo: bool = False) -> list[str]:
    max_files = DEMO_MAX_FILES if demo else MAX_FILES
    max_pages = DEMO_MAX_PAGES if demo else MAX_PAGES
    problems: list[str] = []
    if len(entries) > max_files:
        problems.append(f"文件数 {len(entries)} 超过上限 {max_files}，请分批上传；不会静默截断。")
    total_pages = sum(entry.page_count for entry in entries)
    if total_pages > max_pages:
        problems.append(f"总页数 {total_pages} 超过上限 {max_pages}，请分批上传；不会静默截断。")
    return problems


def needs_batching(pdf: PDFDocument) -> bool:
    return pdf.page_count >= BATCH_PAGE_THRESHOLD or sum(len(p) for p in pdf.pages) >= BATCH_CHAR_THRESHOLD


def page_chunks(pdf: PDFDocument, size: int = BATCH_PAGE_SIZE) -> list[list[int]]:
    pages = list(range(1, pdf.page_count + 1))
    return [pages[i : i + size] for i in range(0, len(pages), size)] or [[]]


def pages_text(doc: PDFDocument | None, pages: list[int], *, budget: int) -> str:
    """按来源总配额分配文本，避免固定单页截断丢掉页尾题干。"""
    if not doc or budget <= 0:
        return ""
    valid = sorted({int(page) for page in pages if 1 <= int(page) <= doc.page_count})
    labels = {p: f"[{doc.name} p.{p}] " for p in valid}
    remaining = budget - sum(map(len, labels.values())) - max(0, len(valid) - 1)
    notice = "…（中间内容已截断）…"
    if remaining < 0:
        return "（配额不足，已截断）"[:budget]
    excerpts = {}
    # 短页先取足全文，剩余配额由长页均分，最后按原页序输出。
    for index, page in enumerate(sorted(valid, key=lambda p: len(doc.page_text(p)))):
        text = doc.page_text(page)
        limit = remaining // (len(valid) - index)
        if len(text) > limit:
            if limit < len(notice) + 2:
                text = notice[:limit]
            else:
                tail = (limit - len(notice)) // 2
                text = text[:limit - len(notice) - tail] + notice + text[-tail:]
        excerpts[page] = text
        remaining -= len(text)
    return "\n".join(labels[p] + excerpts[p] for p in valid)


def document_materials(
    entry: BatchDocument,
    *,
    pages: list[int] | None = None,
    max_chars: int | None = None,
) -> str:
    budget = max_chars if max_chars is not None else ROLE_BUDGETS.get(entry.role, ROLE_BUDGETS["slides"])
    selected = pages if pages is not None else list(range(1, entry.page_count + 1))
    header = f"资料用途为{KIND_LABELS[entry.kind]}。\n" if entry.kind and entry.kind != entry.role else ""
    return header + pages_text(entry.pdf, selected, budget=max(0, budget - len(header)))


def _clamp_pages(pages: object, page_count: int) -> list[int]:
    result: list[int] = []
    if isinstance(pages, list):
        for page in pages:
            try:
                number = int(page)
            except (TypeError, ValueError):
                continue
            if 1 <= number <= page_count and number not in result:
                result.append(number)
    return result


def _legacy_role_pages(topic: dict, role: str) -> list[int]:
    field = {"slides": "slide_pages", "homework": "homework_pages", "solutions": "solution_pages"}.get(role)
    return list(topic.get(field) or []) if field else []


def normalize_evidence_refs(
    topic: dict,
    documents: dict[str, PDFDocument] | None = None,
    *,
    doc_id: str | None = None,
    role: str | None = None,
) -> list[dict]:
    documents = documents or {}
    raw_refs = topic.get("evidence_refs")
    refs: list[dict] = []
    if isinstance(raw_refs, list) and raw_refs:
        for item in raw_refs:
            if not isinstance(item, dict):
                continue
            ref_doc_id = str(item.get("doc_id") or "").strip()
            if doc_id and (ref_doc_id != doc_id or item.get("role") != role):
                continue
            if not ref_doc_id:
                continue
            doc = documents.get(ref_doc_id)
            ref_role = str(item.get("role") or role or "slides").strip()
            pages = _clamp_pages(item.get("pages"), doc.page_count) if doc else [
                int(page) for page in item.get("pages") or [] if isinstance(page, int) and page >= 1
            ]
            if pages:
                refs.append({"doc_id": ref_doc_id, "role": ref_role, "pages": pages})
    if not refs and doc_id and not raw_refs:
        pages = _clamp_pages(_legacy_role_pages(topic, role or "slides"), documents[doc_id].page_count) if doc_id in documents else _legacy_role_pages(topic, role or "slides")
        if pages:
            refs.append({"doc_id": doc_id, "role": role or "slides", "pages": pages})
    if not refs and documents and not raw_refs:
        for key in ("slides", "homework", "solutions"):
            doc = documents.get(key)
            if doc:
                pages = _clamp_pages(_legacy_role_pages(topic, key), doc.page_count)
                if pages:
                    refs.append({"doc_id": key, "role": key, "pages": pages})
    # 去重并保持顺序
    seen: set[tuple[str, tuple[int, ...]]] = set()
    unique: list[dict] = []
    for ref in refs:
        key = (ref["doc_id"], tuple(ref["pages"]))
        if key not in seen:
            seen.add(key)
            unique.append(ref)
    return unique


def normalize_topics(
    data: dict,
    documents: dict[str, PDFDocument] | None = None,
    *,
    doc_id: str | None = None,
    role: str | None = None,
) -> dict:
    documents = documents or {}
    seen_ids: set[str] = set()
    for index, topic in enumerate(data.get("topics") or [], start=1):
        topic_id = str(topic.get("id") or f"topic-{index}").strip() or f"topic-{index}"
        while topic_id in seen_ids:
            topic_id = f"{topic_id}-{index}"
        seen_ids.add(topic_id)
        topic["id"] = topic_id
        topic.setdefault("profile", "general")
        refs = normalize_evidence_refs(topic, documents, doc_id=doc_id, role=role)
        topic["evidence_refs"] = refs
        by_role = {"slides": [], "homework": [], "solutions": []}
        for ref in refs:
            by_role.setdefault(ref["role"], []).extend(ref["pages"])
        topic["slide_pages"] = sorted(set(by_role["slides"]))
        topic["homework_pages"] = sorted(set(by_role["homework"]))
        topic["solution_pages"] = sorted(set(by_role["solutions"]))
        table = ABILITY_REGISTRY.get(topic["profile"], {})
        topic["ability_ids"] = [a for a in normalize_ability_ids(topic.get("ability_ids")) if a in table]
        topic["skill_goals"] = [
            g for g in topic.get("skill_goals") or []
            if isinstance(g, dict) and g.get("ability_id") in topic["ability_ids"]
            and g.get("skill") and g.get("success")
        ]
        topic["homework_refs"] = [str(item) for item in topic.get("homework_refs") or [] if str(item).strip()]
        topic["answer_requirements"] = topic.get("answer_requirements") or ["说明结论和依据，遵循原作业要求"]
        topic["page_status"] = {
            "slides": "ok" if topic["slide_pages"] else "unverified",
            "homework": "ok" if topic["homework_pages"] else "unverified",
            "solutions": "ok" if topic["solution_pages"] else "unverified",
        }
    data["topics"] = [topic for topic in data.get("topics") or [] if isinstance(topic, dict)]
    return data


def _topic_doc_ids(topic: dict, documents: dict[str, PDFDocument] | None = None) -> list[str]:
    refs = normalize_evidence_refs(topic, documents)
    return sorted({ref["doc_id"] for ref in refs})


def topic_doc_ids(topic: dict, documents: dict[str, PDFDocument] | None = None) -> list[str]:
    return _topic_doc_ids(topic, documents)


def evidence_pages(topic: dict, doc_id: str, documents: dict[str, PDFDocument] | None = None) -> list[int]:
    refs = normalize_evidence_refs(topic, documents)
    pages: list[int] = []
    for ref in refs:
        if ref["doc_id"] == doc_id:
            pages.extend(ref["pages"])
    return sorted(set(pages))


def topic_refs(topic: dict, documents: dict[str, PDFDocument] | None = None) -> str:
    documents = documents or {}
    refs = normalize_evidence_refs(topic, documents)
    if not refs:
        return "出处待核实"
    pieces = []
    for ref in refs:
        doc = documents.get(ref["doc_id"])
        name = doc.name if doc else ref["doc_id"]
        role = ROLE_LABELS.get(ref["role"], ref["role"])
        pages = "、".join(str(page) for page in ref["pages"])
        pieces.append(f"{name} p.{pages}（{role}）")
    return " · ".join(pieces)


def assemble_topic_sources(
    topic: dict,
    documents: dict[str, PDFDocument],
    *,
    total_chars: int = ASSEMBLY_BUDGET,
) -> str:
    refs = normalize_evidence_refs(topic, documents)
    if not refs:
        return "【出处待核实】没有确认有效的 evidence_refs，未引用具体页。"
    budget = max(0, int(total_chars))
    if budget == 0:
        return ""
    grouped: list[dict] = []
    by_doc_id: dict[str, dict] = {}
    for ref in refs:
        doc_id = ref["doc_id"]
        if doc_id in by_doc_id:
            entry = by_doc_id[doc_id]
            entry["pages"] = sorted(set(entry["pages"]) | set(ref["pages"]))
        else:
            entry = {"doc_id": doc_id, "role": ref["role"], "pages": sorted(set(ref["pages"]))}
            by_doc_id[doc_id] = entry
            grouped.append(entry)
    total_pages = sum(max(1, len(entry["pages"])) for entry in grouped)
    blocks: list[str] = []
    for entry in grouped:
        doc = documents.get(entry["doc_id"])
        if doc is None:
            blocks.append(
                f"【{ROLE_LABELS.get(entry['role'], entry['role'])}】出处待核实："
                f"doc_id {entry['doc_id']} 不在当前资料中。"
            )
            continue
        if len(grouped) == 1:
            quota = budget
        else:
            quota = int(budget * max(1, len(entry["pages"])) / total_pages)
        label = ROLE_LABELS.get(entry["role"], entry["role"])
        prefix = f"【{label}：{doc.name}】（doc_id={entry['doc_id']}，role={entry['role']}，装配依据 evidence_refs）\n"
        text_limit = max(0, quota - len(prefix))
        blocks.append(prefix + pages_text(doc, entry["pages"], budget=text_limit))
    assembled = "\n\n".join(blocks)
    if len(assembled) > budget:
        notice = "\n…（装配总额达到上限，已截断）"
        if budget <= len(notice):
            assembled = assembled[:budget]
        else:
            assembled = assembled[: budget - len(notice)].rstrip() + notice
    return assembled


def _formula_set(topic: dict) -> set[str]:
    return {str(item).strip() for item in topic.get("key_formulas") or [] if str(item).strip()}


def _ability_set(topic: dict) -> set[str]:
    return {str(item).strip() for item in topic.get("ability_ids") or [] if str(item).strip()}


def _concept_names(topic: dict) -> set[str]:
    canonical = topic.get("canonical_concept")
    names = [canonical] if canonical else [topic.get("title"), topic.get("title_en")]
    names.extend(topic.get("concept_aliases") or [])
    normalized = {
        re.sub(r"[\s_（）()]+", "", unicodedata.normalize("NFKC", str(name)).casefold())
        for name in names if name
    }
    return {name for name in normalized if len(name) >= 2} - {
        "概念", "案例分析", "概念辨析", "应用", "计算", "分析", "复习", "总结",
        "introduction", "summary", "concept", "application", "overview", "analysis",
    }


def _can_merge(left: dict, right: dict, *, cross_file_only: bool) -> tuple[bool, str]:
    if left.get("no_merge") or right.get("no_merge"):
        return False, ""
    if str(left.get("profile") or "") != str(right.get("profile") or ""):
        return False, ""
    if not left.get("profile"):
        return False, ""
    left_docs = set(_topic_doc_ids(left))
    right_docs = set(_topic_doc_ids(right))
    if cross_file_only and (not left_docs or not right_docs):
        return False, ""
    if cross_file_only and not (left_docs | right_docs) - (left_docs & right_docs):
        return False, ""
    if cross_file_only and len(left_docs | right_docs) <= 1:
        return False, ""
    manual = left.get("_manual_group"), right.get("_manual_group")
    if any(manual):
        return (True, "用户确认同一概念") if manual[0] == manual[1] else (False, "")
    names = _concept_names(left) & _concept_names(right)
    if not names:
        return False, ""
    explicit = left.get("canonical_concept") and right.get("canonical_concept")
    if explicit or (_formula_set(left) & _formula_set(right)) or (_ability_set(left) & _ability_set(right)):
        return True, "同一概念 · " + sorted(names)[0]
    return False, ""


def _merge_group(group: list[dict], basis: str) -> dict:
    first = deepcopy(group[0])
    refs: list[dict] = []
    seen_refs: set[tuple[str, tuple[int, ...]]] = set()
    for topic in group:
        for ref in normalize_evidence_refs(topic):
            key = (ref["doc_id"], tuple(ref["pages"]))
            if key not in seen_refs:
                seen_refs.add(key)
                refs.append(deepcopy(ref))
    first["evidence_refs"] = refs
    first["slide_pages"] = sorted({p for r in refs if r["role"] == "slides" for p in r["pages"]})
    first["homework_pages"] = sorted({p for r in refs if r["role"] == "homework" for p in r["pages"]})
    first["solution_pages"] = sorted({p for r in refs if r["role"] == "solutions" for p in r["pages"]})
    first["key_formulas"] = sorted({str(item) for topic in group for item in topic.get("key_formulas") or []})
    first["ability_ids"] = sorted({str(item) for topic in group for item in topic.get("ability_ids") or []})
    first["homework_refs"] = sorted({str(item) for topic in group for item in topic.get("homework_refs") or []})
    first["answer_requirements"] = sorted({str(item) for topic in group for item in topic.get("answer_requirements") or []})
    first["_excluded_abilities"] = sorted({
        a for topic in group for a in topic.get("_excluded_abilities", [])
    })
    first["skill_goals"] = list({
        (goal["ability_id"], goal["skill"]): goal
        for topic in group for goal in topic.get("skill_goals", [])
    }.values())
    first["page_status"] = {role: "ok" if any(r["role"] == role for r in refs)
                            else "unverified" for role in ROLE_LABELS}
    first["components"] = [deepcopy(topic) for topic in group]
    first["merged"] = len(group) > 1
    first["merge_basis"] = basis if len(group) > 1 else ""
    first["source_doc_ids"] = sorted(
        {ref["doc_id"] for ref in refs} |
        {doc_id for topic in group for doc_id in topic.get("source_doc_ids", [])}
    )
    first["merged_from"] = [str(topic.get("id")) for topic in group]
    digest = hashlib.sha1(
        "|".join(str(topic.get("id")) for topic in group).encode("utf-8")
    ).hexdigest()[:8]
    first["id"] = f"merged-{digest}" if len(group) > 1 else first.get("id", f"merged-{digest}")
    if len(group) > 1:
        label = "跨文件合并" if len(first["source_doc_ids"]) > 1 else "分段合并"
        first["title"] = f"{first.get('title', '考点')}（{label}）"
        first["summary"] = f"{first.get('summary', '')} 合并依据：{basis}"
    return first


def merge_topics(topics: list[dict], *, cross_file_only: bool = False) -> tuple[list[dict], list[dict]]:
    groups: list[list[dict]] = []
    bases: list[str] = []
    for topic in topics:
        placed = False
        for index, group in enumerate(groups):
            can, basis = _can_merge(group[0], topic, cross_file_only=cross_file_only)
            if can:
                group.append(topic)
                bases[index] = basis
                placed = True
                break
        if not placed:
            groups.append([topic])
            bases.append("")
    merged_topics = [_merge_group(group, bases[index]) for index, group in enumerate(groups)]
    log = [
        {
            "merged_id": topic["id"],
            "components": topic.get("merged_from", []),
            "basis": topic.get("merge_basis", ""),
        }
        for topic in merged_topics
        if topic.get("merged")
    ]
    return merged_topics, log


def split_topic(topics: list[dict], merged_id: str) -> tuple[list[dict], dict | None]:
    remaining: list[dict] = []
    split_log: dict | None = None
    for topic in topics:
        if str(topic.get("id")) == merged_id and topic.get("merged"):
            split_log = {
                "merged_id": merged_id,
                "components": topic.get("merged_from", []),
                "basis": topic.get("merge_basis", ""),
            }
            remaining.extend(deepcopy(topic.get("components") or []))
        else:
            remaining.append(topic)
    return remaining, split_log


def mark_no_merge(
    doc_topics: dict[str, list[dict]],
    component_ids: list[str],
    value: bool = True,
) -> list[str]:
    ids = {str(item) for item in component_ids if str(item).strip()}
    changed: list[str] = []
    for topics in (doc_topics or {}).values():
        for topic in topics:
            topic_id = str(topic.get("id") or "")
            if topic_id not in ids:
                continue
            if value:
                topic["no_merge"] = True
            else:
                topic.pop("no_merge", None)
            changed.append(topic_id)
    return changed


def _extract_one_batch(
    client: LLMClient,
    entry: BatchDocument,
    pages: list[int],
    *,
    batch_index: int,
) -> list[dict]:
    materials = document_materials(entry, pages=pages)
    data = client.chat_json(
        prompts.file_topics_messages(entry.doc_id, entry.role, entry.name, materials),
        TOPIC_SCHEMA,
        temperature=TEMPERATURE_STRUCTURED,
        max_tokens=MAX_TOKENS_SUMMARY,
    )
    for topic in data.get("topics", []):
        for ref in topic.get("evidence_refs") or []:
            ref["pages"] = [p for p in ref.get("pages", []) if p in pages]
        for key in ("slide_pages", "homework_pages", "solution_pages"):
            if key in topic:
                topic[key] = [p for p in topic[key] if p in pages]
    data = normalize_topics(data, {entry.doc_id: entry.pdf}, doc_id=entry.doc_id, role=entry.role)
    topics = data.get("topics") or []
    for topic in topics:
        topic.pop("_manual_group", None)
        topic.pop("no_merge", None)
        topic["batched"] = True
        topic["batch_index"] = batch_index
        topic["batch_pages"] = list(pages)
        topic["source_doc_ids"] = [entry.doc_id]
    return topics


def extract_document_topics(client: LLMClient, entry: BatchDocument) -> list[dict]:
    if not entry.extractable:
        raise ValueError(entry.error or "没有可提取的文本，请上传可复制文字的 PDF。")
    long_file = needs_batching(entry.pdf)
    entry.batched = long_file
    chunks = page_chunks(entry.pdf) if long_file else [list(range(1, entry.page_count + 1))]
    all_topics: list[dict] = []
    for index, pages in enumerate(chunks, start=1):
        all_topics.extend(_extract_one_batch(client, entry, pages, batch_index=index))
    if long_file and len(all_topics) > 1:
        all_topics, _ = merge_topics(all_topics, cross_file_only=False)
    return all_topics


def _extract_with_retry(client: LLMClient, entry: BatchDocument) -> tuple[list[dict], str]:
    last_error = ""
    for _ in range(2):
        try:
            return extract_document_topics(client, entry), ""
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)
    return [], last_error


def extract_corpus_topics(
    client: LLMClient,
    entries: list[BatchDocument],
    *,
    max_workers: int = MAX_WORKERS,
) -> CorpusExtraction:
    results: dict[str, list[dict]] = {}
    errors: dict[str, str] = {}
    workers = max(1, min(MAX_WORKERS, int(max_workers or 1)))
    for entry in entries:
        if not entry.extractable:
            entry.status = "failed"
            entry.error = entry.error or "没有可提取的文本，请上传可复制文字的 PDF。"
            errors[entry.doc_id] = entry.error
            continue
        entry.status = "extracting"
        entry.error = ""
    entries = [entry for entry in entries if entry.extractable]
    if workers == 1 or len(entries) <= 1:
        for entry in entries:
            topics, error = _extract_with_retry(client, entry)
            if error:
                entry.status = "failed"
                entry.error = error
                errors[entry.doc_id] = error
            else:
                entry.status = "done"
                results[entry.doc_id] = topics
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            future_map = {pool.submit(_extract_with_retry, client, entry): entry for entry in entries}
            for future in as_completed(future_map):
                entry = future_map[future]
                try:
                    topics, error = future.result()
                except Exception as exc:  # noqa: BLE001
                    topics, error = [], str(exc)
                if error:
                    entry.status = "failed"
                    entry.error = error
                    errors[entry.doc_id] = error
                else:
                    entry.status = "done"
                    results[entry.doc_id] = topics
    all_topics = [topic for entry in entries for topic in results.get(entry.doc_id, [])]
    documents = documents_map(entries)
    normalized = normalize_topics({"topics": all_topics}, documents).get("topics") or []
    merged, merge_log = merge_topics(normalized, cross_file_only=True)
    return CorpusExtraction(
        topics=merged,
        errors=errors,
        merge_log=merge_log,
        doc_topics=results,
    )


QUESTION_MARKER_PATTERN = re.compile(
    r"\?|？|\b(?:find|calculate|determine)\b|求|计算",
    flags=re.IGNORECASE,
)


def original_signatures(entries: list[BatchDocument], reference: dict | None = None) -> list[dict]:
    signatures: list[dict] = []
    for entry in entries:
        if entry.role not in {"homework", "solutions"}:
            continue
        text = "\n".join(entry.pdf.pages)
        for block in question_blocks(text):
            if entry.role == "solutions" and not QUESTION_MARKER_PATTERN.search(block):
                continue
            signatures.append(original_text_signature(block))
    if reference:
        sig = original_from_reference(reference)
        if sig:
            signatures.append(sig)
    return signatures


def question_blocks(text: str) -> list[str]:
    normalized = re.sub(r"\s+", " ", text or "").strip()
    if not normalized:
        return []
    starts = [
        match.start()
        for match in re.finditer(r"(?<!\w)(?:Q\s*\d+|\d+[.)]|Question\s+\d+|Problem\s+\d+)", normalized, re.I)
    ]
    if not starts:
        return [normalized] if len(normalized) > 40 else []
    blocks: list[str] = []
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(normalized)
        block = normalized[start:end].strip()
        if len(block) >= 40:
            blocks.append(block)
    return blocks[:20]
