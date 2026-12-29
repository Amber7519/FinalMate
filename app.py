"""FinalMate v0.9.0 —— Streamlit 单页演示入口（批量资料：索引全部、按需装配；支持 PPT）。"""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import sqlite3

import streamlit as st

from finalmate import corpus, library, library_ui, ppt_convert, progress, visual_ui, workbench
from finalmate.abilities import (
    BUCKET_LABELS,
    ability_name,
    build_micro_plan,
    build_plan_from_abilities,
)
from finalmate.agent import (
    PracticeGenerationError,
    answer_followup,
    answer_question_followup,
    explain_topic,
    generate_hint,
    generate_practice,
    grade_answer,
    is_rop_topic,
)
from finalmate.config import LLMConfig, SAMPLE_DATA_DIR
from finalmate.dedupe import seen_record
from finalmate.llm import LLMClient, LLMError
from finalmate.materials import (
    demo_default_for_source, detect_language, example_refs, load_rop_reference, material_health, resolve_language,
)
from finalmate.pdf_utils import PDFDocument, PDFError, load_pdf_bytes, load_pdf_path, render_page_png
from finalmate.state_machine import (
    ACTION_FINISH,
    ACTION_LABELS,
    ACTION_MICRO,
    STATUS_AFTER_HINT,
    STATUS_COLORS,
    STATUS_INDEPENDENT,
    STATUS_MISSING,
    STATUS_REVIEW,
    begin_migration_round,
    evidence_snapshot,
    new_session,
    record_grade,
    register_help,
    start_question,
)


SAMPLE_FILES = {
    "slides": ("rop_slides.pdf", "示例课件（Lecture 6）"),
    "homework": ("rop_homework.pdf", "示例作业（Homework 2）"),
    "solutions": ("rop_homework_solutions.pdf", "Homework 2 参考答案"),
}

DOC_CHOICES = {"slides": "课件", "homework": "作业", "solutions": "答案"}
PAGE_KEYS = {"slides": "slide_pages", "homework": "homework_pages", "solutions": "solution_pages"}
VERDICT_LABELS = {
    "correct": "正确",
    "incorrect": "错误",
    "missing": "缺答",
    "uncertain": "待核实",
}
HELP_SOURCE_LABELS = {
    "grading_feedback": "纠错反馈",
    "active_hint": "主动提示",
    "full_solution": "完整解法",
    "question_followup": "针对本题追问",
    "visual_hint": "思路图",
}


st.set_page_config(page_title="FinalMate · 复习工作台", layout="wide", initial_sidebar_state="collapsed")


def init_state() -> None:
    defaults = {
        "fm_docs": {},
        "fm_workspace": {},
        "fm_visual_notes": [],
        "fm_last_illustration": None,
        "fm_journal": {},
        "fm_draft": "",
        "fm_reference": None,
        "fm_health": None,
        "fm_topics": None,
        "fm_topics_summary": "",
        "fm_topic": None,
        "fm_session": None,
        "fm_explanation": None,
        "fm_followups": [],
        "fm_practice": None,
        "fm_practice_solver": None,
        "fm_practice_attempts": 0,
        "fm_practice_serial": 0,
        "fm_grade_practice": None,
        "fm_outcome_practice": None,
        "fm_micro": None,
        "fm_micro_solver": None,
        "fm_micro_attempts": 0,
        "fm_micro_serial": 0,
        "fm_grade_micro": None,
        "fm_outcome_micro": None,
        "fm_micro_plan": None,
        "fm_micro_reason": "",
        "fm_micro_error": "",
        "fm_practice_error": "",
        "fm_hint_text": "",
        "fm_hint_level": 0,
        "fm_hints_for_question": [],
        "fm_question_followups": [],
        "fm_demo_enabled": True,
        "fm_demo_toggle": True,
        "fm_language_choice": "auto",
        "fm_language_select": "auto",
        "fm_batch_docs": [],
        "fm_doc_topics": {},
        "fm_corpus_is_sample": False,
        "fm_merge_log": [],
        "fm_doc_counter": 0,
        "fm_topic_search": "",
        "fm_batch_error": "",
        "fm_suppress_autoselect": False,
        "fm_ppt_cache": {},
        "fm_flash": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def flash(kind: str, text: str) -> None:
    st.session_state.fm_flash = {"kind": kind, "text": text}


def show_flash() -> None:
    item = st.session_state.pop("fm_flash", None)
    if not item:
        return
    renderer = {
        "success": st.success,
        "warning": st.warning,
        "error": st.error,
        "info": st.info,
    }.get(item.get("kind"), st.info)
    renderer(item.get("text", ""))


def reset_question_ui() -> None:
    st.session_state.fm_draft = ""
    st.session_state.fm_hint_text = ""
    st.session_state.fm_hint_level = 0
    st.session_state.fm_hints_for_question = []
    st.session_state.fm_question_followups = []


def reset_round_state(*, keep_explanation: bool = False) -> None:
    st.session_state.fm_session = None
    st.session_state.fm_grade_practice = None
    st.session_state.fm_outcome_practice = None
    st.session_state.fm_grade_micro = None
    st.session_state.fm_outcome_micro = None
    st.session_state.fm_practice = None
    st.session_state.fm_practice_solver = None
    st.session_state.fm_practice_attempts = 0
    st.session_state.fm_micro = None
    st.session_state.fm_micro_solver = None
    st.session_state.fm_micro_attempts = 0
    st.session_state.fm_micro_plan = None
    st.session_state.fm_micro_reason = ""
    st.session_state.fm_micro_error = ""
    st.session_state.fm_practice_error = ""
    reset_question_ui()
    if not keep_explanation:
        st.session_state.fm_explanation = None
        st.session_state.fm_followups = []


def clear_preview_widgets(include_doc: bool = False) -> None:
    for key in list(st.session_state.keys()):
        if not key.startswith(("fm_page_", "fm_range_", "fm_preview_")):
            continue
        if key == "fm_preview_doc" and not include_doc:
            continue
        st.session_state.pop(key, None)


def remember_current() -> None:
    state = st.session_state
    session = state.fm_session
    if not state.fm_topic or not session:
        return
    if session.stage in ("micro", "practice") and session.question_id:
        serial = state[f"fm_{session.stage}_serial"]
        widget = f"{session.stage}_answer_{serial}_{session.question_id}"
        state.fm_draft = state.get(widget, state.fm_draft)
    data = {key: state.get("fm_" + key) for key in progress.ROUND_FIELDS}
    # 失败详情只在当前浏览器会话内保留，避免将模型异常写入数据库。
    data["micro_error"] = state.fm_micro_error
    data["practice_error"] = state.fm_practice_error
    key = progress.topic_key(state.fm_topic)
    state.fm_workspace[key] = data
    for note in state.fm_journal.get(key, {}).get("mistakes", []):
        if note["qid"] == session.question_id:
            note["hints"] = session.hints_used


def select_topic(topic: dict, summary: str) -> None:
    st.session_state.fm_topic = topic
    st.session_state.fm_topics_summary = summary
    st.session_state.fm_suppress_autoselect = False
    reset_round_state(keep_explanation=False)
    state = st.session_state
    state.fm_session = new_session(topic)
    state.fm_language_choice = "auto"
    state.fm_demo_enabled = corpus_is_sample()
    cached = state.fm_workspace.get(progress.topic_key(topic))
    if cached:
        for field, value in cached.items():
            state["fm_" + field] = value
        state.fm_session.topic = topic
        if state.fm_session.next_action == ACTION_MICRO and not state.fm_micro_error:
            state.fm_micro_error = "请继续生成待完成的微练。"
    state.fm_practice_serial += 1
    state.fm_micro_serial += 1
    state.fm_demo_toggle = state.fm_demo_enabled
    state.fm_language_select = state.fm_language_choice
    for key in ("question_followup_practice", "question_followup_micro", "followup_input"):
        state.pop(key, None)
    clear_preview_widgets()


def load_sample_docs() -> dict[str, PDFDocument]:
    docs: dict[str, PDFDocument] = {}
    for key, (filename, _display) in SAMPLE_FILES.items():
        path = SAMPLE_DATA_DIR / filename
        if path.exists():
            docs[key] = load_pdf_path(path, key, name=path.name)
        elif key != "solutions":
            raise PDFError(f"示例资料缺失：{path}")
    return docs


def current_entries() -> list[corpus.BatchDocument]:
    entries = st.session_state.get("fm_batch_docs") or []
    if entries:
        return list(entries)
    docs = st.session_state.get("fm_docs") or {}
    if docs:
        return corpus.legacy_entries(docs, is_sample=bool(st.session_state.get("fm_reference")))
    return []


def current_documents() -> dict[str, PDFDocument]:
    entries = current_entries()
    docs = corpus.documents_map(entries)
    if st.session_state.get("fm_reference"):
        for entry in entries:
            if entry.role == "solutions":
                # 兼容旧 agent 的 ROP 摘要读取：别名不参与 evidence_refs 装配。
                docs["solutions"] = entry.pdf
    return docs


def corpus_is_sample() -> bool:
    return bool(st.session_state.get("fm_corpus_is_sample") or st.session_state.get("fm_reference"))


def original_signatures_for_current() -> list[dict]:
    return corpus.original_signatures(current_entries(), st.session_state.get("fm_reference"))


def topic_refs(topic: dict, docs: dict[str, PDFDocument] | None = None) -> str:
    docs = docs if docs is not None else current_documents()
    pieces = [corpus.topic_refs(topic, docs)]
    refs = [str(ref) for ref in topic.get("homework_refs") or []]
    if refs:
        pieces.append("题号 " + " / ".join(refs))
    return " · ".join(pieces)


def status_badge(label: str) -> str:
    color = STATUS_COLORS.get(label, "#475467")
    return (
        f'<span style="color:{color};font-weight:700;border:1px solid {color}55;'
        f'background:{color}12;padding:2px 8px;border-radius:999px;">{label}</span>'
    )


def _corpus_health(entries: list[corpus.BatchDocument], reference: dict | None) -> dict:
    empty_pages: dict[str, list[int]] = {}
    formula_suspect: dict[str, list[dict]] = {}
    warnings: list[str] = []
    for entry in entries:
        result = material_health({entry.role: entry.pdf}, reference if entry.role == "solutions" else None)
        empty = (result.get("empty_pages") or {}).get(entry.role) or []
        if empty:
            empty_pages[entry.doc_id] = empty
        suspect = (result.get("formula_suspect") or {}).get(entry.role) or []
        if suspect:
            formula_suspect[entry.doc_id] = suspect
        for warning in result.get("warnings") or []:
            if warning not in warnings:
                warnings.append(warning)
    return {
        "empty_pages": empty_pages,
        "formula_suspect": formula_suspect,
        "warnings": warnings,
        "reference_matched": bool(reference),
    }


def _sample_reference(entries):
    if any(not e.is_sample or e.doc_id != f"sample_{e.role}" for e in entries):
        return None
    return load_rop_reference({e.role: e.pdf for e in entries})


def _set_corpus(
    entries: list[corpus.BatchDocument],
    *,
    is_sample: bool,
    topics: list[dict] | None = None,
    doc_topics: dict[str, list[dict]] | None = None,
    merge_log: list[dict] | None = None,
) -> None:
    st.session_state.fm_workspace = {}
    st.session_state.fm_visual_notes = []
    st.session_state.fm_last_illustration = None
    st.session_state.fm_journal = {}
    st.session_state.fm_topic_search = ""
    st.session_state.fm_batch_docs = entries
    st.session_state.fm_docs = corpus.documents_map(entries)
    st.session_state.fm_corpus_is_sample = bool(is_sample)
    st.session_state.fm_doc_topics = doc_topics or {}
    st.session_state.fm_merge_log = merge_log or []
    reference = _sample_reference(entries) if is_sample else None
    st.session_state.fm_reference = reference
    st.session_state.fm_health = _corpus_health(entries, reference) if entries else {}
    st.session_state.fm_demo_enabled = demo_default_for_source(is_sample)
    st.session_state.fm_demo_toggle = demo_default_for_source(is_sample)
    st.session_state.fm_language_choice = "auto"
    st.session_state.fm_language_select = "auto"
    st.session_state.fm_topics = topics or []
    st.session_state.fm_topics_summary = f"批量资料：{len(entries)} 份文件" if entries else ""
    reset_round_state(keep_explanation=False)
    st.session_state.fm_topic = None
    st.session_state.fm_session = None
    st.session_state.fm_suppress_autoselect = False
    st.session_state.pop("fm_topic_radio", None)
    st.session_state.fm_batch_error = ""


def _split_records(log: list[dict] | None) -> list[dict]:
    return [
        item for item in (log or [])
        if isinstance(item, dict) and item.get("action") == "split"
    ]


def _topic_component_ids(topic: dict | None) -> set[str]:
    if not topic:
        return set()
    ids: set[str] = set()
    if topic.get("id") is not None:
        ids.add(str(topic["id"]))
    for item in topic.get("merged_from") or []:
        ids.add(str(item))
    for component in topic.get("components") or []:
        if isinstance(component, dict) and component.get("id") is not None:
            ids.add(str(component["id"]))
    return ids


def _match_rebuilt_topic(topics: list[dict], old_topic: dict | None) -> dict | None:
    if not old_topic:
        return None
    old_id = str(old_topic.get("id") or "")
    for topic in topics:
        if str(topic.get("id") or "") == old_id:
            return topic
    old_ids = _topic_component_ids(old_topic)
    best: dict | None = None
    best_score = 0
    for topic in topics:
        score = len(_topic_component_ids(topic) & old_ids)
        if score > best_score:
            best = topic
            best_score = score
    return best if best_score > 0 else None


def _rebuild_topics(
    entries: list[corpus.BatchDocument],
    doc_topics: dict[str, list[dict]],
) -> tuple[list[dict], list[dict]]:
    docs = corpus.documents_map(entries)
    all_topics = [
        topic for entry in entries
        for topic in (doc_topics or {}).get(entry.doc_id, [])
    ]
    if not all_topics:
        return [], []
    normalized = corpus.normalize_topics({"topics": all_topics}, docs).get("topics") or []
    return corpus.merge_topics(normalized, cross_file_only=True)


def _marked_no_merge_ids(doc_topics: dict[str, list[dict]] | None) -> set[str]:
    return {
        str(topic.get("id") or "")
        for topics in (doc_topics or {}).values()
        for topic in topics
        if topic.get("no_merge")
    }


def _apply_no_merge(doc_topics: dict[str, list[dict]] | None, ids: set[str]) -> None:
    if not ids:
        return
    for topics in (doc_topics or {}).values():
        for topic in topics:
            if str(topic.get("id") or "") in ids:
                topic["no_merge"] = True


def _extract_batch(client: LLMClient, entries: list[corpus.BatchDocument]) -> None:
    old_marks = _marked_no_merge_ids(st.session_state.get("fm_doc_topics"))
    old_splits = _split_records(st.session_state.get("fm_merge_log"))
    try:
        with st.spinner("逐文件提炼考点（并发不超过 3，失败重试一次）…"):
            result = corpus.extract_corpus_topics(client, entries, max_workers=corpus.MAX_WORKERS)
        _apply_no_merge(result.doc_topics, old_marks)
        merged, active_log = _rebuild_topics(entries, result.doc_topics)
        existing_ids = {
            str(topic.get("id") or "")
            for topics in result.doc_topics.values()
            for topic in topics
        }
        split_records = [
            record for record in old_splits
            if len({str(item) for item in record.get("components") or []} & existing_ids) >= 2
        ]
        summary = f"批量资料：{len(entries)} 份文件；考点 {len(merged)} 个"
        st.session_state.fm_doc_topics = result.doc_topics
        st.session_state.fm_topics = merged
        st.session_state.fm_merge_log = active_log + split_records
        st.session_state.fm_topics_summary = summary
        st.session_state.fm_batch_error = "；".join(result.errors.values())
        reset_round_state(keep_explanation=False)
        st.session_state.fm_topic = None
        st.session_state.fm_session = None
        st.session_state.fm_suppress_autoselect = False
        st.session_state.pop("fm_topic_radio", None)
        if merged:
            select_topic(merged[0], summary)
        st.rerun()
    except Exception as exc:  # noqa: BLE001
        st.session_state.fm_batch_error = f"批量提炼失败：{exc}"
        st.error(st.session_state.fm_batch_error)


def _remerge(entries: list[corpus.BatchDocument]) -> None:
    doc_topics = st.session_state.get("fm_doc_topics") or {}
    merged, active_log = _rebuild_topics(entries, doc_topics)
    split_records = _split_records(st.session_state.get("fm_merge_log"))
    summary = f"批量资料：{len(entries)} 份文件；考点 {len(merged)} 个" if entries else ""
    st.session_state.fm_topics = merged
    st.session_state.fm_merge_log = active_log + split_records
    st.session_state.fm_topics_summary = summary
    current = st.session_state.get("fm_topic")
    if current:
        match = _match_rebuilt_topic(merged, current)
        if match:
            if progress.topic_key(match) != progress.topic_key(st.session_state.fm_topic):
                select_topic(match, summary)
            else:
                st.session_state.fm_topic = match
                if st.session_state.get("fm_session") is not None:
                    st.session_state.fm_session.topic = match
            return
        if merged:
            select_topic(merged[0], summary)
        else:
            reset_round_state(keep_explanation=False)
            st.session_state.fm_topic = None
            st.session_state.fm_session = None
            st.session_state.fm_suppress_autoselect = True
    elif merged and not st.session_state.get("fm_suppress_autoselect"):
        select_topic(merged[0], summary)


def _split_merged_topic(topic: dict, entries: list[corpus.BatchDocument]) -> None:
    components = [str(item) for item in topic.get("merged_from") or [] if str(item).strip()]
    if not components:
        components = [
            str(component.get("id"))
            for component in topic.get("components") or []
            if isinstance(component, dict) and component.get("id")
        ]
    record = {
        "merged_id": str(topic.get("id") or ""),
        "components": components,
        "basis": str(topic.get("merge_basis") or ""),
        "action": "split",
    }
    corpus.mark_no_merge(st.session_state.get("fm_doc_topics") or {}, components, True)
    log = list(st.session_state.get("fm_merge_log") or [])
    log.append(record)
    st.session_state.fm_merge_log = log
    _remerge(entries)


def _restore_merged_topic(record: dict, entries: list[corpus.BatchDocument]) -> None:
    component_ids = [str(item) for item in record.get("components") or [] if str(item).strip()]
    component_set = set(component_ids)
    merged_id = str(record.get("merged_id") or "")
    corpus.mark_no_merge(st.session_state.get("fm_doc_topics") or {}, component_ids, False)
    kept = []
    for item in st.session_state.get("fm_merge_log") or []:
        if item.get("action") == "split":
            item_components = {str(value) for value in item.get("components") or []}
            if (merged_id and str(item.get("merged_id") or "") == merged_id) or (
                component_set and item_components == component_set
            ):
                continue
        kept.append(item)
    st.session_state.fm_merge_log = kept
    _remerge(entries)
    restored = next(
        (
            topic for topic in st.session_state.get("fm_topics") or []
            if len(topic.get("merged_from") or []) > 1
            and component_set & {str(item) for item in topic.get("merged_from") or []}
        ),
        None,
    )
    if restored:
        select_topic(restored, st.session_state.fm_topics_summary)


def _reextract_entry(client: LLMClient, entry: corpus.BatchDocument) -> None:
    old_marks = {
        str(topic.get("id") or "")
        for topic in (st.session_state.get("fm_doc_topics") or {}).get(entry.doc_id, [])
        if topic.get("no_merge")
    }
    try:
        with st.spinner(f"重新提炼 {entry.name}…"):
            result = corpus.extract_corpus_topics(client, [entry], max_workers=1)
        new_topics = result.doc_topics.get(entry.doc_id, [])
        _apply_no_merge({entry.doc_id: new_topics}, old_marks)
        st.session_state.fm_doc_topics[entry.doc_id] = new_topics
        _remerge(current_entries())
        st.rerun()
    except Exception as exc:  # noqa: BLE001
        entry.status = "failed"
        entry.error = str(exc)
        st.error(f"{entry.name} 提炼失败：{exc}")


def discard_document_progress(doc_id: str) -> None:
    state = st.session_state
    for key, data in list(state.fm_workspace.items()):
        topic = data["session"].topic
        if doc_id in corpus.topic_doc_ids(topic) or doc_id in topic.get("source_doc_ids", []):
            state.fm_workspace.pop(key)
            state.fm_journal.pop(key, None)


def _remove_entry(entry: corpus.BatchDocument) -> None:
    discard_document_progress(entry.doc_id)
    old_entries = current_entries()
    entries = [item for item in old_entries if item.doc_id != entry.doc_id]
    old_topic = st.session_state.get("fm_topic")
    is_sample = corpus_is_sample()
    doc_topics = dict(st.session_state.get("fm_doc_topics") or {})
    doc_topics.pop(entry.doc_id, None)
    existing_ids = {
        str(topic.get("id") or "")
        for topics in doc_topics.values()
        for topic in topics
    }
    kept_splits: list[dict] = []
    dropped_components: set[str] = set()
    for record in _split_records(st.session_state.get("fm_merge_log")):
        components = {str(item) for item in record.get("components") or []}
        if len(components & existing_ids) >= 2:
            kept_splits.append(record)
        else:
            dropped_components.update(components & existing_ids)
    if dropped_components:
        corpus.mark_no_merge(doc_topics, sorted(dropped_components), False)

    st.session_state.fm_batch_docs = entries
    st.session_state.fm_docs = corpus.documents_map(entries)
    st.session_state.fm_doc_topics = doc_topics
    reference = _sample_reference(entries) if is_sample else None
    st.session_state.fm_reference = reference
    st.session_state.fm_health = _corpus_health(entries, reference) if entries else {}
    st.session_state.fm_batch_error = ""

    merged, active_log = _rebuild_topics(entries, doc_topics)
    summary = f"批量资料：{len(entries)} 份文件；考点 {len(merged)} 个" if entries else ""
    st.session_state.fm_topics = merged
    st.session_state.fm_merge_log = active_log + kept_splits
    st.session_state.fm_topics_summary = summary

    if not entries:
        reset_round_state(keep_explanation=False)
        st.session_state.fm_topic = None
        st.session_state.fm_session = None
        st.session_state.fm_suppress_autoselect = True
        st.session_state.pop("fm_topic_radio", None)
        st.rerun()
        return

    selected_removed = False
    if old_topic:
        selected_docs = set(corpus.topic_doc_ids(old_topic))
        if entry.doc_id in selected_docs and len(selected_docs) == 1:
            selected_removed = True
    if selected_removed:
        reset_round_state(keep_explanation=False)
        st.session_state.fm_topic = None
        st.session_state.fm_session = None
        st.session_state.fm_suppress_autoselect = True
        st.session_state.pop("fm_topic_radio", None)
    elif old_topic:
        match = _match_rebuilt_topic(merged, old_topic)
        if match:
            if progress.topic_key(match) != progress.topic_key(st.session_state.fm_topic):
                select_topic(match, summary)
            else:
                st.session_state.fm_topic = match
                if st.session_state.get("fm_session") is not None:
                    st.session_state.fm_session.topic = match
        else:
            reset_round_state(keep_explanation=False)
            st.session_state.fm_topic = None
            st.session_state.fm_session = None
            st.session_state.fm_suppress_autoselect = True
            st.session_state.pop("fm_topic_radio", None)
    elif merged and not st.session_state.get("fm_suppress_autoselect"):
        select_topic(merged[0], summary)
    st.rerun()


def _read_sample(client: LLMClient) -> None:
    sample_docs = load_sample_docs()
    entries = [
        corpus.make_document(
            sample_docs[key],
            doc_id=f"sample_{key}",
            role=key,
            is_sample=True,
            role_confidence="high",
            role_source="builtin_sample",
        )
        for key in ("slides", "homework", "solutions")
        if key in sample_docs
    ]
    _set_corpus(entries, is_sample=True)
    if client.ready:
        _extract_batch(client, entries)
    else:
        st.rerun()


def _convert_ppt_cached(data: bytes, name: str, cache: dict) -> bytes:
    digest = ppt_convert.source_sha256(data)
    if digest in cache:
        return cache[digest]
    pdf_bytes = ppt_convert.convert_ppt_to_pdf(data, name, cache=cache)
    cache.setdefault(digest, pdf_bytes)
    return pdf_bytes


def _read_uploads(client: LLMClient, files) -> None:
    if not files:
        st.error("请选择至少一份 PDF 或 PPT 文件。")
        return
    if len(files) > corpus.MAX_FILES:
        st.error(f"文件数 {len(files)} 超过上限 {corpus.MAX_FILES}，请分批上传；不会静默截断。")
        return
    entries: list[corpus.BatchDocument] = []
    counter = int(st.session_state.get("fm_doc_counter", 0))
    cache = st.session_state.get("fm_ppt_cache")
    if not isinstance(cache, dict):
        cache = {}
        st.session_state.fm_ppt_cache = cache
    progress = st.empty()
    failures: list[str] = []
    for index, uploaded in enumerate(files, start=1):
        name = str(getattr(uploaded, "name", "未命名文件"))
        ext = Path(name).suffix.lower()
        counter += 1
        doc_id = f"doc_{counter}"
        try:
            if ext in ppt_convert.PPT_EXTENSIONS:
                progress.info(f"正在转换 PPT → PDF…（{index}/{len(files)}：{name}）")
            data = uploaded.getvalue()
            if ext == ".pdf":
                pdf = load_pdf_bytes(data, name, f"upload_{counter}")
            elif ext in ppt_convert.PPT_EXTENSIONS:
                pdf_bytes = _convert_ppt_cached(data, name, cache)
                pdf = load_pdf_bytes(pdf_bytes, name, f"upload_{counter}")
            elif ext in ppt_convert.MACRO_EXTENSIONS:
                raise ppt_convert.PPTConversionError(
                    f"{name} 是宏格式（{ext}），已拒收；请另存为 .pptx 或 PDF 后上传"
                )
            else:
                raise PDFError(
                    f"{name} 格式不受支持：仅接受 PDF、.pptx、.ppt（.pptm 等宏格式拒收）"
                )
            decision = corpus.detect_role(name, pdf)
            entry = corpus.make_document(
                pdf,
                doc_id=doc_id,
                role=decision.role,
                is_sample=False,
                role_confidence=decision.confidence,
                role_source=decision.source,
            )
            entry.source_digest = sha256(data).hexdigest()
            entries.append(entry)
        except Exception as exc:  # noqa: BLE001
            message = str(exc)
            failures.append(f"{name}：{message}")
            placeholder = PDFDocument(
                key=f"upload_{counter}", name=name, data=b"", page_count=0, pages=[]
            )
            decision = corpus.detect_role(name, placeholder)
            entry = corpus.make_document(
                placeholder,
                doc_id=doc_id,
                role=decision.role,
                is_sample=False,
                role_confidence=decision.confidence,
                role_source="conversion_failed",
            )
            entry.role_confirmed = True
            entry.status = "failed"
            entry.error = message
            entries.append(entry)
    progress.empty()
    if not entries:
        return
    total_pages = sum(entry.page_count for entry in entries)
    if total_pages > corpus.MAX_PAGES:
        st.error(f"总页数 {total_pages} 超过上限 {corpus.MAX_PAGES}，请分批上传；不会静默截断。")
        return
    existing = current_entries() if st.session_state.get("lib_id") else []
    st.session_state.fm_doc_counter = counter
    if existing:
        known = {entry.source_digest or sha256(entry.pdf.data).hexdigest() for entry in existing}
        additions = []
        for entry in entries:
            if entry.source_digest and entry.source_digest in known:
                continue
            additions.append(entry)
            known.add(entry.source_digest)
        combined = existing + additions
        problems = corpus.check_limits(combined, demo=False)
        if problems:
            st.error("；".join(problems))
            return
        if not additions:
            st.info("这些资料已经在当前课程中。")
            return
        st.session_state.fm_batch_docs = combined
        st.session_state.fm_docs = corpus.documents_map(combined)
        st.session_state.fm_health = _corpus_health(combined, None)
        st.success(f"已追加 {len(additions)} 份资料，原有考点保持不变。")
    else:
        _set_corpus(entries, is_sample=False)
    if failures:
        st.session_state.fm_batch_error = "；".join(failures)
        st.error("部分文件导入失败：" + "；".join(failures))


def _render_file_list(client: LLMClient) -> list[corpus.BatchDocument]:
    entries = current_entries()
    if not entries:
        return []
    st.caption(f"文件 {len(entries)} 份 · 共 {sum(entry.page_count for entry in entries)} 页")
    if corpus_is_sample():
        st.caption("内置示例：人工核对摘要仅用于该示例。")
    for entry in entries:
        expanded = entry.needs_confirmation or entry.status == "failed"
        with st.expander(
            f"{entry.name} · {entry.page_count}p · {entry.status_label}",
            expanded=expanded,
        ):
            if not entry.extractable:
                st.warning(entry.error or "没有可提取的文本，请上传可复制文字的 PDF。")
                st.caption("请重新上传，或先用 Office/WPS 另存为 PDF。")
                if st.button("删除", key=f"delete_doc_{entry.doc_id}"):
                    _remove_entry(entry)
                continue
            kinds = list(corpus.ROLE_LABELS if entry.is_sample else corpus.KIND_LABELS)
            kind = st.selectbox(
                "角色", options=kinds, index=kinds.index(entry.kind or entry.role),
                format_func=corpus.KIND_LABELS.get, key=f"role_{entry.doc_id}",
            )
            if kind != (entry.kind or entry.role):
                discard_document_progress(entry.doc_id)
                entry.role = corpus.KIND_ROLES[kind]
                entry.kind = kind
                entry.role_confirmed = True
                entry.status = "pending"
                st.session_state.fm_reference = _sample_reference(entries) if corpus_is_sample() else None
                st.session_state.fm_health = _corpus_health(entries, st.session_state.fm_reference)
                if client.ready:
                    _reextract_entry(client, entry)
                else:
                    st.session_state.fm_doc_topics.pop(entry.doc_id, None)
                    _remerge(current_entries())
                    st.rerun()
            if entry.needs_confirmation:
                confirmed = st.checkbox("确认此角色", value=False, key=f"confirm_{entry.doc_id}")
                if confirmed:
                    entry.role_confirmed = True
                    st.rerun()
            if entry.role_source:
                st.caption(f"判定依据：{entry.role_source} · 置信度 {entry.role_confidence}")
            if entry.page_count > 0 and Path(entry.name).suffix.lower() in ppt_convert.PPT_EXTENSIONS:
                st.caption("由 PPT 转换")
            health = st.session_state.get("fm_health") or {}
            empty_pages = (health.get("empty_pages") or {}).get(entry.doc_id) or []
            suspect_pages = (health.get("formula_suspect") or {}).get(entry.doc_id) or []
            if empty_pages:
                st.caption("空页/无可提取文本：p." + "、".join(str(page) for page in empty_pages[:8]))
            if suspect_pages:
                st.caption(
                    "公式可能未完整提取：p."
                    + "、".join(str(item.get("page")) for item in suspect_pages[:8])
                )
            if entry.error:
                st.caption(f"失败原因：{entry.error}")
            cols = st.columns(2)
            if entry.status == "failed":
                if entry.page_count > 0:
                    if cols[0].button("单独重试", key=f"retry_doc_{entry.doc_id}"):
                        _reextract_entry(client, entry)
                else:
                    st.caption("转换失败：请重新上传，或先用 Office/WPS 另存为 PDF。")
            if cols[1].button("删除", key=f"delete_doc_{entry.doc_id}"):
                _remove_entry(entry)
    return entries


def _render_topics(client: LLMClient, config: LLMConfig) -> None:
    entries = current_entries()
    docs = current_documents()
    topics = st.session_state.fm_topics or []
    if not entries:
        st.caption("提炼资料后，可在这里搜索和切换考点。")
        return
    if not topics:
        st.info("资料已就绪，尚未提炼考点。")
        unconfirmed = any(entry.needs_confirmation and entry.extractable for entry in entries)
        problems = corpus.check_limits(entries, demo=corpus_is_sample())
        for problem in problems:
            st.error(problem)
        if st.button(
            "开始逐文件提炼",
            disabled=not config.ready or unconfirmed or bool(problems) or not any(e.extractable for e in entries),
            width="stretch",
            key="extract_topics_btn",
        ):
            _extract_batch(client, entries)
        if unconfirmed:
            st.caption("有文件角色待确认；确认后才能开始提炼。")
        if not config.ready:
            st.caption("请先在「模型设置」补全文字模型配置。")
        return

    current_id = (st.session_state.fm_topic or {}).get("id")
    search = st.text_input("搜索考点（标题/摘要）", key="fm_topic_search").strip().casefold()
    filtered = [
        topic for topic in topics
        if not search
        or search in str(topic.get("title", "")).casefold()
        or search in str(topic.get("summary", "")).casefold()
    ]
    ids = [topic["id"] for topic in filtered]
    if st.session_state.get("fm_topic_radio") not in ids:
        st.session_state.pop("fm_topic_radio", None)
    suppress = bool(st.session_state.get("fm_suppress_autoselect"))
    if ids:
        selected_id = st.radio(
            "选择本轮考点",
            options=ids,
            index=(ids.index(current_id) if current_id in ids else
                   None if suppress or search or current_id else 0),
            format_func=lambda tid: next(
                (str(topic.get("title", tid)) for topic in filtered if topic["id"] == tid), tid
            ),
            key="fm_topic_radio",
        )
        if selected_id is None:
            if current_id:
                st.caption("搜索仅筛选列表，当前作答保持不变。")
            else:
                st.caption("请选择一个考点开始本轮学习。")
        else:
            if suppress:
                st.session_state.fm_suppress_autoselect = False
            selected = next(topic for topic in filtered if topic["id"] == selected_id)
            current = st.session_state.fm_topic
            if not current or current.get("id") != selected_id:
                select_topic(selected, st.session_state.fm_topics_summary)
            current = st.session_state.fm_topic
            if current:
                st.caption(topic_refs(current, docs))
                if any(status == "unverified" for status in (current.get("page_status") or {}).values()):
                    st.caption("出处待核实：LLM 没有确认全部有效页码，请用下方原页核对。")
    else:
        st.caption("没有匹配的考点。")
        return

    if st.session_state.fm_topics_summary:
        st.caption(st.session_state.fm_topics_summary)

    if len(filtered) > 1:
        with st.expander("手动合并同一概念"):
            candidates = {t["id"]: t for t in filtered if not t.get("merged")}
            chosen = st.multiselect("选择同一题型、不同文件中的独立考点", list(candidates),
                                    format_func=lambda i: candidates[i]["title"] + " · " + topic_refs(candidates[i], docs),
                                    key="merge_selection")
            if st.button("确认合并", disabled=len(chosen) < 2, key="manual_merge"):
                picks = [candidates[i] for i in chosen]
                source_ids = [corpus.topic_doc_ids(t) for t in picks]
                if (len({t["profile"] for t in picks}) != 1 or any(len(d) != 1 for d in source_ids)
                        or len({d[0] for d in source_ids}) != len(chosen)):
                    st.warning("请选择同一题型且每份文件只选一个有出处的考点。")
                else:
                    group_id = sha256(repr(sorted(chosen)).encode()).hexdigest()
                    for doc_topics in st.session_state.fm_doc_topics.values():
                        for t in doc_topics:
                            if t["id"] in chosen:
                                t["_manual_group"] = group_id
                                t.pop("no_merge", None)
                    _remerge(entries)
                    st.rerun()

    doc_ids_by_topic = {topic["id"]: set(corpus.topic_doc_ids(topic, docs)) for topic in filtered}
    cross = [topic for topic in filtered if len(doc_ids_by_topic[topic["id"]]) > 1]
    cross_ids = {topic["id"] for topic in cross}
    for entry in entries:
        group = [
            topic for topic in filtered
            if topic["id"] not in cross_ids and entry.doc_id in doc_ids_by_topic[topic["id"]]
        ]
        if not group:
            continue
        with st.expander(f"{entry.name}（{len(group)}）", expanded=False):
            for topic in group:
                st.markdown(f"**{topic.get('title', topic['id'])}**")
                st.caption(topic_refs(topic, docs))
                split_record = next(
                    (
                        item for item in reversed(st.session_state.get("fm_merge_log") or [])
                        if item.get("action") == "split"
                        and str(topic["id"]) in {str(value) for value in item.get("components") or []}
                    ),
                    None,
                )
                if split_record:
                    if st.button("恢复合并", key=f"restore_{topic['id']}"):
                        _restore_merged_topic(split_record, entries)
                        st.rerun()
    if cross:
        with st.expander(f"跨文件（{len(cross)}）", expanded=True):
            for topic in cross:
                st.markdown(f"**{topic.get('title', topic['id'])}**")
                if topic.get("merge_basis"):
                    st.caption("合并依据：" + str(topic["merge_basis"]))
                st.caption(topic_refs(topic, docs))
                if st.button("拆开为独立考点", key=f"split_{topic['id']}"):
                    _split_merged_topic(topic, entries)
                    st.rerun()


def _render_preview() -> None:
    entries = current_entries()
    docs = current_documents()
    topic = st.session_state.fm_topic or {}
    if not entries:
        st.caption("导入文件后，可在这里对照课件原页。")
        return
    preview_entries = [item for item in entries if item.page_count > 0]
    if not preview_entries:
        st.caption("当前没有可预览的 PDF 页面（文件转换/加载失败）。")
        return
    available = [entry.doc_id for entry in preview_entries]
    if st.session_state.get("fm_preview_doc") not in available:
        st.session_state.pop("fm_preview_doc", None)
    chosen = st.radio(
        "查看文档",
        options=available,
        format_func=lambda doc_id: next(
            (entry.name for entry in preview_entries if entry.doc_id == doc_id), doc_id
        ),
        horizontal=True,
        key="fm_preview_doc",
    )
    entry = next((item for item in preview_entries if item.doc_id == chosen), None)
    if entry is None:
        return
    doc = entry.pdf
    relevant = corpus.evidence_pages(topic, chosen, docs)
    linked = [p for r in example_refs(topic, docs, st.session_state.fm_reference)
              if r["doc_id"] == chosen for p in r["pages"]]
    default_page = (relevant or linked or [1])[0]
    page_key = f"fm_page_{chosen}"
    if page_key in st.session_state and not 1 <= int(st.session_state[page_key]) <= doc.page_count:
        st.session_state.pop(page_key, None)
    page = st.selectbox(
        "物理页码",
        options=list(range(1, doc.page_count + 1)),
        index=default_page - 1,
        key=page_key,
    )
    dpi = st.selectbox("预览清晰度（DPI）", options=[120, 150, 200], index=1, key="fm_preview_dpi")
    st.caption(f"{entry.name}（{corpus.ROLE_LABELS.get(entry.role, entry.role)}）")
    if relevant:
        st.caption("evidence_refs 相关页：" + "、".join(str(p) for p in relevant))
    if linked:
        st.caption("内置示例关联页 · " + "、".join(map(str, linked)))
    if not relevant and not linked:
        st.caption("出处待核实：该文档没有确认有效页码，可手动浏览原页。")
    relevant = sorted(set(relevant + linked))
    try:
        st.image(render_page_png(doc, page, dpi), caption=f"{doc.name} · PDF 物理第 {page} 页")
    except PDFError as exc:
        st.error(str(exc))
    if relevant and len(relevant) > 1:
        if st.checkbox(f"连续预览全部相关页（{len(relevant)} 页）", key="fm_preview_all"):
            for page_number in relevant[:10]:
                try:
                    st.image(render_page_png(doc, page_number, dpi), caption=f"p.{page_number}")
                except PDFError as exc:
                    st.error(str(exc))
    with st.expander("自定义页码范围预览"):
        default_start = max(1, min(page, doc.page_count))
        default_end = min(doc.page_count, default_start + 2)
        start_page = st.number_input(
            "起始页", min_value=1, max_value=doc.page_count, value=default_start,
            key=f"fm_range_start_{chosen}",
        )
        end_page = st.number_input(
            "结束页", min_value=1, max_value=doc.page_count, value=default_end,
            key=f"fm_range_end_{chosen}",
        )
        if end_page < start_page:
            st.caption("结束页需不小于起始页。")
        elif end_page - start_page + 1 > 8:
            st.caption("一次最多渲染 8 页，请缩小范围。")
        elif st.checkbox("渲染这段页码", key=f"fm_range_show_{chosen}"):
            for page_number in range(int(start_page), int(end_page) + 1):
                try:
                    st.image(render_page_png(doc, page_number, dpi), caption=f"p.{page_number}")
                except PDFError as exc:
                    st.error(str(exc))


def _upload(named):
    uploaded_files = st.file_uploader(
        "上传课程资料，支持 PDF、PPT 和 PPTX，可多选",
        type=["pdf", "pptx", "ppt"], accept_multiple_files=True, label_visibility="collapsed",
        key="upload_batch_" + st.session_state.lib_id if named else "upload_batch",
    )
    read = False
    if uploaded_files:
        read = st.button("追加资料并判定角色" if named and current_entries() else "读取文件并判定角色",
                         width="stretch", type="primary", key="read_files")
    return uploaded_files, read


def _clear_text_check():
    st.session_state.pop("text_check_result", None)


def _text_connection_status(config: LLMConfig):
    if not config.ready:
        _clear_text_check()
        return "missing", "请填写" + "、".join(config.missing_fields) + "。"
    result = st.session_state.get("text_check_result")
    # 只在本次会话记录配置标识和脱敏结果。修改后再改回旧值也需要重新测试。
    if result is None or result["config_id"] != hash(config):
        _clear_text_check()
        return "pending", "当前配置尚未测试，请点击「测试连接」。"
    if result["error"]:
        return "failed", result["error"]
    return "success", "连接成功，已收到文字模型的有效回复。"


def _text_settings(client: LLMClient, config: LLMConfig):
    with st.expander("文字模型", expanded=False):
        st.text_input("DEEPSEEK_API_KEY", type="password", key="cfg_api_key", on_change=_clear_text_check)
        st.text_input("Base URL", key="cfg_base_url", on_change=_clear_text_check)
        st.text_input("模型名", key="cfg_model", on_change=_clear_text_check)
        st.caption("密钥只在本次会话使用。测试会发送一条简短请求，不含课程资料，可能产生少量费用。")
        if st.button("测试连接", key="test_text_connection", width="stretch", type="primary",
                     icon=":material/network_check:", disabled=not config.ready):
            error = ""
            with st.spinner("正在测试文字模型连接…"):
                try:
                    client.test_connection()
                except LLMError as exc:
                    error = str(exc)
            st.session_state.text_check_result = {"config_id": hash(config), "error": error}
            # 顶栏在设置面板之前渲染，立即同步本次结果。
            st.rerun()
        phase, message = _text_connection_status(config)
        if phase == "failed":
            st.error("连接失败。" + message)
        elif phase == "success":
            st.success(message)
        else:
            st.caption(message)


def render_tools(client: LLMClient, config: LLMConfig):
    with workbench.panel("library", "我的课程"):
        library_ui.course_tools(current_entries())
    with workbench.panel("settings", "模型设置"):
        _text_settings(client, config)
        visual_ui.settings()
    if st.session_state.get("lib_dashboard"):
        return
    named = bool(st.session_state.get("lib_id"))
    entries = current_entries()
    if not (named and entries and corpus_is_sample()):
        with workbench.panel("upload", "导入资料"):
            if entries:
                with st.expander("添加课程文件" if named else "重新上传另一组资料"):
                    if not named:
                        st.caption("读取新文件会替换当前工作区，请先保存需要保留的进度。")
                    files, read = _upload(named)
            else:
                files, read = _upload(named)
                st.caption("可同时导入课件、作业和参考答案，最多 20 份文件、500 页。")
            if read:
                _read_uploads(client, files)
                if current_entries() and not entries:
                    st.rerun()
    if not current_entries():
        with workbench.panel("example", "示例课程"):
            with st.container(key="fmSampleRow", horizontal=True, vertical_alignment="center"):
                st.html('<div class="fm-sample"><div class="fm-spine"><i></i><i></i><i></i></div>'
                        '<div><strong>库存管理 · 再订货点</strong><small>课程讲义、作业与参考答案</small></div></div>')
                if st.button("一键加载示例", key="sample_launch", icon=":material/arrow_forward:",
                             icon_position="right"):
                    try:
                        _read_sample(client)
                    except Exception as exc:
                        st.error(str(exc))
    if current_entries():
        with workbench.panel("files", "课程文件", count=len(current_entries())):
            _file_tools(client, config, named)
    with workbench.panel("topics", "考点列表", count=len(st.session_state.fm_topics or [])):
        _render_topics(client, config)
    with workbench.panel("preview", "原页核对"):
        _render_preview()


def _file_tools(client, config, named):
    entries = _render_file_list(client)
    if entries:
        problems = corpus.check_limits(entries, demo=corpus_is_sample())
        for problem in problems:
            st.error(problem)
        st.caption(
            f"上限：{corpus.MAX_FILES} 份 / {corpus.MAX_PAGES} 页；"
            f"演示建议 {corpus.DEMO_MAX_FILES} 份 / {corpus.DEMO_MAX_PAGES} 页。"
        )
        unconfirmed = any(entry.needs_confirmation and entry.extractable for entry in entries)
        if st.button(
            "开始提炼 / 重新提炼全部",
            disabled=not config.ready or unconfirmed or bool(problems) or not any(e.extractable for e in entries),
            width="stretch",
            key="extract_all_btn",
        ):
            _extract_batch(client, entries)
        pending = [e for e in entries if e.extractable and e.doc_id not in st.session_state.fm_doc_topics]
        if named and pending and st.session_state.fm_doc_topics and st.button(
                "只提炼新增资料", disabled=unconfirmed or not config.ready or bool(problems), key="lib_extract_new"):
            try:
                result = corpus.extract_corpus_topics(client, pending, max_workers=corpus.MAX_WORKERS)
                # 保留已有练习的考点边界，待用户确认后再选择合并。
                for parts in result.doc_topics.values():
                    for part in parts:
                        part["no_merge"] = True
                st.session_state.fm_doc_topics.update(result.doc_topics)
                st.session_state.fm_batch_error = "；".join(result.errors.values())
                _remerge(entries)
                st.rerun()
            except Exception as exc:
                st.error(f"新增资料提炼失败。{exc}")
        if unconfirmed:
            st.caption("有文件角色待确认；确认后才能开始提炼。")
        if st.session_state.get("fm_batch_error"):
            st.caption("失败文件：" + st.session_state.fm_batch_error)

    if entries and not named:
        render_local_progress(entries)


def render_local_progress(entries):
    state = st.session_state
    with st.expander("本地学习记录"):
        st.caption("每次保存保留上一版，含题目、草稿、批改、讲解及资料摘录。同一服务的浏览器会话共用存档。"
                   "不会保存原文件或连接配置。下次按相同顺序加载同名文件并确认角色后可恢复。")
        ready = all(e.extractable and e.role_confirmed for e in entries)
        if not ready:
            st.caption("请先移除不可读的文件并确认角色。")
            return
        if st.button("保存当前进度", disabled=not state.fm_doc_topics, key="save_progress"):
            try:
                ids = {progress.topic_key(t) for t in state.fm_topics}
                progress.save(entries, state.fm_doc_topics, state.fm_merge_log,
                              (state.fm_topic or {}).get("id"),
                              {k: v for k, v in state.fm_workspace.items() if k in ids},
                              {k: v for k, v in state.fm_journal.items() if k in ids})
                st.success(f"已保存到本机 {progress.database_path()}")
            except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
                st.error(f"本地保存失败，当前作答仍保留。{exc}")
        restore = st.button("恢复存档并替换当前进度", key="restore_progress")
        previous = st.button("恢复上一版并替换当前进度", key="restore_previous")
        if restore or previous:
            try:
                data = progress.load(entries, previous=previous)
                if not data:
                    st.info("没有可用的上一版。" if previous else "没有匹配这组文件及角色的存档。")
                    return
                restored = [replace(e, doc_id=saved_id, status="done" if saved_id in data["doc_topics"] else "pending",
                                    error="") for e, saved_id in zip(entries, data["ids"])]
                topics, _ = _rebuild_topics(restored, data["doc_topics"])
                if not topics:
                    raise ValueError("存档中没有可用考点")
                selected = next((t for t in topics if t["id"] == data["selected"]), topics[0])
                _set_corpus(restored, is_sample=corpus_is_sample(), topics=topics,
                            doc_topics=data["doc_topics"], merge_log=data["log"])
                state.fm_workspace = data["workspace"]
                state.fm_journal = data["journal"]
                select_topic(selected, state.fm_topics_summary)
                flash("success", "已恢复本地学习记录。")
                st.rerun()
            except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
                st.error(f"无法读取本地存档。{exc}")


def render_evidence_card(session) -> None:
    snap = evidence_snapshot(session)
    abilities = snap["abilities"]
    with st.container(border=True):
        st.markdown("#### 本轮学习证据卡")
        col1, col2, col3, col4 = st.columns([2.4, 1.35, 2.1, 2.2])
        with col1:
            st.caption("当前考点")
            st.markdown(f"**{snap['topic']}**")
        with col2:
            st.caption("提示次数")
            st.markdown(f"**本题 {snap['hints_used']}** · 累计 {snap['total_hints_used']}")
        with col3:
            st.caption("错因标签")
            tags = "；".join(snap["error_tags"]) if snap["error_tags"] else "暂无"
            st.markdown(f"**{tags}**")
        with col4:
            st.caption("验证状态")
            st.markdown(f"**{snap['verification_status']}**")
        st.markdown(
            f"状态标签：{status_badge(snap['status_label'])} &nbsp;&nbsp; 下一步：**{snap['next_action_label']}**",
            unsafe_allow_html=True,
        )
        if snap["decision_reason"]:
            st.caption(f"Agent 理由：{snap['decision_reason']}")
        if snap["missing_parts"]:
            st.caption("缺答小问：" + "、".join(snap["missing_parts"]))
        if snap["uncertain_parts"]:
            st.caption("待核实小问：" + "、".join(snap["uncertain_parts"]))
        if snap["solution_revealed"]:
            st.caption("本题已展示完整参考解法；即使之后全对，也只记为提示后改对。")

        with st.expander("按能力查看证据", expanded=False):
            st.caption(
                f"本题覆盖 {abilities['covered_count']} 项能力，其中 {abilities['evidence_count']} 项有作答证据（含部分作答）。"
                "覆盖不等于掌握；没有作答证据的步骤仍为待验证。"
            )
            bucket_text = {
                key: "、".join(item["name"] for item in abilities["buckets"].get(key, [])) or "无"
                for key in ("model_correct", "new_question", "first_independent", "after_help", "pending")
            }
            st.markdown(
                f"**{BUCKET_LABELS['model_correct']}**：{bucket_text['model_correct']}  \n"
                f"**{BUCKET_LABELS['new_question']}**：{bucket_text['new_question']}  \n"
                f"**{BUCKET_LABELS['first_independent']}**：{bucket_text['first_independent']}  \n"
                f"**{BUCKET_LABELS['after_help']}**：{bucket_text['after_help']}  \n"
                f"**{BUCKET_LABELS['pending']}**：{bucket_text['pending']}"
            )
            rows = []
            goals = session.topic.get("skill_goals", [])
            for item in abilities["items"]:
                latest = item["latest"]
                rows.append(
                    {
                        "能力": item["name"],
                        "本考点练习目标": "、".join(g["skill"] for g in goals if g["ability_id"] == item["ability_id"]),
                        "状态": item["status_label"],
                        "本题覆盖": "是" if item["covered"] else "",
                        "证据数": item["evidence_count"],
                        "最近证据": (latest.evidence[:90] if latest else ""),
                        "题号": (latest.question_id if latest else ""),
                    }
                )
            st.dataframe(rows, hide_index=True, width="stretch")

        with st.expander(f"帮助记录（本题 {snap['hints_used']} / 累计 {snap['total_hints_used']}）"):
            current_events = [event for event in snap["help_events"] if event.question_id == session.question_id]
            if current_events:
                rows = [
                    {
                        "题号": event.question_id,
                        "来源": HELP_SOURCE_LABELS.get(event.source, event.source),
                        "提示级别": event.hint_level,
                        "时间": event.timestamp,
                    }
                    for event in current_events
                ]
                st.dataframe(rows, hide_index=True, width="stretch")
            else:
                st.caption("本题还没有成功展示过帮助。刷新页面或重绘组件不会增加计数。")
            if len(snap["help_events"]) > len(current_events):
                st.caption(f"本轮累计帮助事件 {len(snap['help_events'])} 条（包含此前题目）。")

        if snap.get("previous_round"):
            previous = snap["previous_round"]
            with st.expander("上一轮摘要（迁移练习开始前保留）"):
                st.caption(
                    f"上一轮状态：{previous.get('status_label')} · 验证：{previous.get('verification_status')} · "
                    f"累计帮助 {previous.get('hints_used')} 次 · 提交 {previous.get('attempts')} 次"
                )
                statuses = previous.get("ability_status") or {}
                for ability_id in statuses:
                    st.caption(f"- {ability_name(ability_id)}：{statuses.get(ability_id, 'pending')}")


def render_topic_header(topic: dict) -> None:
    st.markdown(f"## {topic.get('title', '未命名考点')}")
    if topic.get("title_en"):
        st.caption(topic["title_en"])
    st.markdown(topic.get("summary", ""))
    if topic.get("_excluded_abilities"):
        st.caption("已排除与本题型不匹配的能力 · " + "、".join(topic["_excluded_abilities"]))
    st.caption(f"出处：{topic_refs(topic)}")
    reference = st.session_state.fm_reference
    links = example_refs(topic, current_documents(), reference)
    if links:
        st.caption(f"内置示例 {reference['question_id']} · " + corpus.topic_refs(
            {"evidence_refs": links}, current_documents()))
    if any(status == "unverified" for status in (topic.get("page_status") or {}).values()):
        st.caption("出处待核实：没有确认全部有效页码；讲解时不会伪造引用。")


def render_explanation(client: LLMClient, topic: dict, docs: dict[str, PDFDocument], config: LLMConfig) -> None:
    st.markdown("### ① 讲解")
    session = st.session_state.fm_session
    answering = bool(session and session.question_id and session.stage != "done")
    if answering:
        if st.session_state.fm_explanation:
            with st.expander("回看本轮讲解"):
                st.markdown(st.session_state.fm_explanation)
        st.caption("正在作答。需要帮助时，请使用当前题下方的提示或追问，成功后计入帮助。")
        return
    if not st.session_state.fm_explanation:
        visual_ui.lesson(current_entries(), topic)
        st.caption("讲义结合原页和作业要求，解释概念、推导或案例分析步骤。")
        if st.button("生成中文讲解", disabled=not config.ready, key="gen_explain_btn"):
            try:
                with st.spinner("正在对照原页与人工摘要写讲义…"):
                    text = explain_topic(
                        client,
                        topic,
                        docs,
                        allow_reference=bool(st.session_state.get("fm_reference")),
                    )
                st.session_state.fm_explanation = text
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                st.error(f"讲解生成失败：{exc}")
        if not config.ready:
            st.caption("请先在「模型设置」补全文字模型配置。")
        return

    visual_ui.lesson(current_entries(), topic, st.session_state.fm_explanation)
    st.caption("讲解阶段的自由追问不计入提示次数；作答阶段的追问会计数。")

    with st.expander("对讲解追问（不计提示）", expanded=False):
        for item in st.session_state.fm_followups:
            with st.chat_message("user"):
                st.markdown(item.get("question", ""))
            with st.chat_message("assistant"):
                st.markdown(item.get("answer", ""))
        with st.form("followup_form", clear_on_submit=True):
            question = st.text_input("哪一步没看懂？可以引用原文提问。", key="followup_input")
            asked = st.form_submit_button("发送追问", disabled=not config.ready)
        if asked:
            if not question.strip():
                st.warning("先写下问题。")
            else:
                try:
                    with st.spinner("正在补充推导…"):
                        answer = answer_followup(
                            client, topic, st.session_state.fm_explanation,
                            st.session_state.fm_followups, question.strip(),
                        )
                    st.session_state.fm_followups.append({"question": question.strip(), "answer": answer})
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    st.error(f"追问失败：{exc}")


def render_reused_requirements(question: dict) -> None:
    with st.container(border=True):
        st.markdown("**本题沿用了原作业的哪些作答要求**")
        for item in question.get("reused_requirements") or []:
            st.markdown(f"- {item}")
    with st.expander("作答要求"):
        for item in question.get("answer_requirements") or []:
            st.markdown(f"- {item}")


def render_question_body(question: dict) -> None:
    st.markdown(question.get("stem", ""))
    for part in question.get("parts") or []:
        label = part.get("label", "")
        prompt = part.get("prompt", "")
        abilities = "、".join(ability_name(item) for item in part.get("ability_ids") or [])
        st.markdown(f"**{label}** {prompt}")
        if abilities:
            st.caption(f"考查能力：{abilities}")


def render_solver_details(solver, attempts: int, *, reveal: bool = False) -> None:
    if solver is None:
        st.warning("本题没有可信复核结果，不能显示“验题通过”。")
        return
    if solver.status == "verified":
        st.success(f"可信求解器复核通过（第 {attempts} 次生成）")
    elif solver.status == "unsupported":
        st.warning("本题未独立复核：暂无该题型的可信求解器，不能授予数值验证。")
    else:
        st.error(f"可信复核失败：{solver.reason}")
    if not reveal:
        return
    with st.expander("可信复核详情（折叠）"):
        st.caption(solver.reason)
        if solver.values:
            st.json(solver.values)


def render_grade(
    question: dict,
    grade: dict,
    outcome,
    session,
    *,
    allow_reference: bool,
) -> None:
    st.markdown("**批改结果**")
    if question.get("question_type") == "general":
        labels = {"teacher": "教师明确要求", "reference_inferred": "由参考答案归纳",
                  "model_generated": "模型拟定"}
        for part in question["parts"]:
            source = part.get("criteria_source", "model_generated")
            evidence = part.get("criteria_evidence") or {}
            detail = part.get("criteria_downgrade_reason", "")
            if source == "teacher":
                doc_id = evidence.get("doc_id") or evidence.get("document")
                doc = current_documents().get(doc_id)
                detail = f"{doc.name if doc else doc_id} p.{evidence.get('page')} · 已核对原文位置"
            st.caption(f"{part['label']} 评分依据 · {labels.get(source, source)} {detail}")
    if getattr(outcome, "conflict", False):
        st.warning("批改输出与逐问结果冲突，系统已携带原因重试一次；本题进入待核实，不累计错因。")
        reasons = grade.get("_conflict_reasons") or []
        if reasons:
            with st.expander("冲突原因"):
                for reason in reasons:
                    st.caption(f"- {reason}")
        st.caption("结构冲突时隐藏模型错误分析，避免把不可信反馈展示给学生；本题不计帮助。")

    part_results = getattr(outcome, "part_results", []) or []
    if part_results and not getattr(outcome, "conflict", False):
        st.markdown("**逐问结果**")
        rows = []
        for part in part_results:
            ability_names = "、".join(ability_name(item) for item in part.get("ability_ids") or [])
            rows.append(
                {
                    "小问": part.get("part_id", ""),
                    "判定": VERDICT_LABELS.get(part.get("verdict"), part.get("verdict", "")),
                    "作答证据": str(part.get("evidence") or "")[:160],
                    "能力": ability_names,
                    "待核实说明": part.get("review_note", ""),
                }
            )
        st.dataframe(rows, hide_index=True, width="stretch")

    correct_parts = grade.get("correct_parts") or []
    if correct_parts and not getattr(outcome, "conflict", False):
        st.markdown("**做对的部分**")
        for item in correct_parts:
            st.markdown(f"- {item}")

    errors = getattr(outcome, "errors", []) or []
    if errors and not getattr(outcome, "conflict", False):
        st.markdown("**明确错误（全部列出）**")
        for error in errors:
            with st.container(border=True):
                st.markdown(
                    f"**{error.get('part_id', '')} · {ability_name(error.get('ability_id', ''))}**"
                    f" · {error.get('issue', '')}"
                )
                st.markdown(error.get("reason", ""))

    missing = getattr(outcome, "missing_parts", []) or []
    if missing and not getattr(outcome, "conflict", False):
        labels = []
        for part_id in missing:
            for part in question.get("parts") or []:
                if str(part.get("part_id")) == part_id:
                    labels.append(str(part.get("label") or part_id))
        st.info("缺答小问：" + "、".join(labels or missing) + "。空白小问不会被自动当作已答。")

    uncertain = getattr(outcome, "uncertain_parts", []) or []
    if uncertain and not getattr(outcome, "conflict", False):
        st.warning("待核实小问：" + "、".join(uncertain) + "。只有补充说明或重新核验后才能继续判断。")

    if grade.get("hint_or_followup") and outcome.help_added and not outcome.conflict:
        st.info(f"**最小提示**：{grade['hint_or_followup']}")
    if getattr(outcome, "review_note", ""):
        st.warning(f"待核实说明：{outcome.review_note}")

    st.caption(
        f"错因：{('；'.join(grade.get('error_tag') or []) or '无') if not getattr(outcome, 'conflict', False) else '结构冲突不采用模型错因'} · "
        f"状态：{outcome.status_label} · 下一步：{ACTION_LABELS.get(outcome.next_action, '')}"
    )
    if outcome.decision_reason:
        st.caption(f"Agent 理由：{outcome.decision_reason}")

    if (
        question.get("question_type") == "general"
        and outcome.status_label in {STATUS_INDEPENDENT, STATUS_AFTER_HINT}
        and not getattr(outcome, "conflict", False)
    ):
        with st.expander("查看模型评分要点与参考思路"):
            for part in question["parts"]:
                st.markdown(f"**{part['label']}** " + "；".join(part["criteria"]))
                if part.get("criteria_source") == "teacher":
                    st.text("教师原文 · " + part["criteria_evidence"]["excerpt"])
            st.markdown(question["reference_answer"])
    hidden = outcome.status_label in {STATUS_MISSING, STATUS_REVIEW}
    if hidden and allow_reference:
        st.caption("待补充 / 待核实期间隐藏完整参考答案，避免看过解法后仍被记作零提示。")
    elif session.solution_revealed and allow_reference:
        if st.session_state.fm_hint_level >= 4 and st.session_state.fm_hint_text:
            st.caption("完整参考解法已在答题区展示；本题按「提示后改对」处理，不会记为独立答对。")
        else:
            with st.expander("完整参考解法（本题已计入 1 次帮助）", expanded=False):
                st.markdown(question.get("reference_answer") or "")
    elif allow_reference and outcome.status_label != STATUS_INDEPENDENT:
        if st.button("查看完整参考解法（计 1 次帮助）", key=f"show_solution_{session.question_id}"):
            register_help(session, session.question_id, "full_solution", 4)
            st.session_state.fm_hint_level = 4
            st.session_state.fm_hint_text = ""
            st.rerun()


def render_question_block(
    client: LLMClient,
    topic: dict,
    docs: dict[str, PDFDocument],
    session,
    kind: str,
    question: dict,
    solver,
    attempts: int,
    *,
    can_answer: bool,
    label: str,
    allow_reference: bool = True,
) -> None:
    st.markdown(f"### {label}")
    if kind == "micro":
        tags = "；".join(session.error_tags) or "同考点"
        st.caption(f"靶向错因/能力：{tags} · 目标：0 提示独立完成并换新题验证")
        if st.session_state.fm_micro_reason and allow_reference:
            st.info(f"选题理由：{st.session_state.fm_micro_reason}")

    accepted = st.session_state.get(f"fm_outcome_{kind}")
    reveal = bool(
        allow_reference and session.question_id == question.get("question_id")
        and (session.solution_revealed or (accepted and accepted.is_correct and accepted.is_complete))
    )
    render_solver_details(solver, attempts, reveal=reveal)
    if reveal and question.get("source_alignment"):
        st.caption("出题依据（模型说明） · " + str(question["source_alignment"]))
    st.caption("考点出处 · " + topic_refs(topic, docs))
    render_question_body(question)
    coverage = []
    for part in question.get("parts") or []:
        coverage.extend(part.get("ability_ids") or [])
    coverage = list(dict.fromkeys(coverage))
    if coverage:
        st.caption("本题覆盖能力：" + "、".join(ability_name(item) for item in coverage))
    render_reused_requirements(question)

    serial = st.session_state.get(f"fm_{kind}_serial", 0)
    answer_key = f"{kind}_answer_{serial}_{question.get('question_id', 'q')}"
    if can_answer:
        if answer_key not in st.session_state:
            st.session_state[answer_key] = st.session_state.fm_draft
        st.text_area(
            "你的答案（支持 LaTeX）",
            key=answer_key,
            height=190,
            placeholder="按小问分点写：写出结论及推导或论据；缺答的小问请明确写出。",
        )
        level = int(st.session_state.fm_hint_level)
        col_hint, col_submit = st.columns([1.25, 1])
        hint_label = {
            0: "给我第 1 级提示（思路）",
            1: "给我第 2 级提示（方法）",
            2: "给我第 3 级提示（应用）",
            3: "查看第 4 级完整解法（计 1 次帮助）",
        }.get(level, "已展示完整解法")
        hint_clicked = col_hint.button(hint_label, key=f"hint_btn_{kind}", disabled=level >= 4)
        submit_clicked = col_submit.button("提交批改", type="primary", key=f"submit_btn_{kind}")

        if hint_clicked:
            if level >= 4:
                st.info("本题已展示完整解法；请换一道新题验证。")
            else:
                new_level = level + 1
                try:
                    answer_text = st.session_state.get(answer_key, "")
                    with st.spinner(f"正在生成第 {new_level} 级帮助…"):
                        hint_text = generate_hint(
                            client,
                            question,
                            answer_text,
                            level=new_level,
                            ability_focus=session.current_question_abilities[:3],
                            previous_hints=st.session_state.fm_hints_for_question,
                        )
                    if not hint_text or not hint_text.strip():
                        raise ValueError("模型未返回提示")
                    register_help(session, session.question_id, "full_solution" if new_level >= 4 else "active_hint", new_level)
                    st.session_state.fm_hint_level = new_level
                    st.session_state.fm_hint_text = hint_text
                    st.session_state.fm_hints_for_question.append(hint_text)
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    st.error(f"提示生成失败（不计入帮助）：{exc}")

        visual_ui.visual_hint(session, topic, question, kind)
        with st.expander("针对本题追问（成功回答计 1 次帮助）", expanded=False):
            for item in st.session_state.fm_question_followups:
                st.markdown(f"**你**：{item.get('question','')}")
                st.markdown(f"**助教**：{item.get('answer','')}")
            followup = st.text_input("针对当前题问一个具体问题", key=f"question_followup_{kind}")
            asked = st.button("发送并计数", key=f"send_question_followup_{kind}")
            if asked:
                if not followup.strip():
                    st.warning("先写下问题。")
                else:
                    try:
                        with st.spinner("正在回答本题追问…"):
                            answer = answer_question_followup(
                                client,
                                question,
                                st.session_state.get(answer_key, ""),
                                st.session_state.fm_question_followups,
                                followup.strip(),
                            )
                        if not answer or not answer.strip():
                            raise ValueError("模型未返回解答")
                        register_help(
                            session,
                            session.question_id,
                            "question_followup",
                            max(1, int(st.session_state.fm_hint_level)),
                        )
                        st.session_state.fm_question_followups.append(
                            {"question": followup.strip(), "answer": answer}
                        )
                        st.rerun()
                    except Exception as exc:  # noqa: BLE001
                        st.error(f"追问失败（不计入帮助）：{exc}")

        if submit_clicked:
            answer_text = st.session_state.get(answer_key, "")
            if not answer_text.strip():
                st.warning("先写下答案再提交。")
            else:
                try:
                    with st.spinner("正在逐问批改…"):
                        grade, problems = grade_answer(
                            client,
                            topic,
                            question,
                            answer_text,
                            hints_used=session.hints_used,
                            micro=(kind == "micro"),
                            prior_attempts=[
                                {
                                    "answer": item.answer,
                                    "status_label": item.status_label,
                                    "hints_used": item.hints_used,
                                }
                                for item in session.attempts
                                if item.question_id == session.question_id
                            ],
                        )
                        outcome = record_grade(
                            session,
                            kind=kind,
                            question=question,
                            answer=answer_text,
                            grade=grade,
                        )
                    progress.record(st.session_state.fm_journal, session, question, answer_text, outcome)
                    st.session_state[f"fm_grade_{kind}"] = grade
                    st.session_state[f"fm_outcome_{kind}"] = outcome
                    st.session_state.fm_hint_text = ""
                    if outcome.next_action == ACTION_MICRO:
                        if kind == "micro":
                            previous_plan = st.session_state.fm_micro_plan or {}
                            targets = (
                                previous_plan.get("target_abilities")
                                or session.current_question_abilities
                            )
                            plan = build_plan_from_abilities(
                                targets,
                                "本轮微练使用了帮助；下一轮只检查仍未验证的能力。",
                            ).to_dict()
                        else:
                            prior_errors: list[dict] = []
                            for attempt in session.attempts:
                                if attempt.question_id == session.question_id:
                                    prior_errors.extend(attempt.grade.get("errors") or [])
                            plan = build_micro_plan(prior_errors).to_dict()
                        if question.get("question_type") == "general":
                            plan["focus"] = [
                                error["issue"] for item in session.attempts
                                for error in item.grade.get("errors", [])
                                if error.get("ability_id") in plan["target_abilities"]
                            ][-4:]
                            if plan["focus"]:
                                plan["reason"] = "下一题换个情境，检查这些问题是否已解决：" + "；".join(plan["focus"])
                        plan["review_ids"] = list(dict.fromkeys([
                            *question.get("_review_ids", []), session.question_id,
                        ]))
                        st.session_state.fm_micro_plan = plan
                        st.session_state.fm_micro_reason = plan["reason"]
                        st.session_state.fm_micro_error = ""
                        try:
                            with st.spinner("按错因生成靶向微练…"):
                                micro_question, micro_solver, micro_attempts = generate_practice(
                                    client,
                                    topic,
                                    docs,
                                    micro=True,
                                    demo_enabled=bool(st.session_state.fm_demo_enabled),
                                    demo_round=session.micro_round + 1,
                                    micro_plan=plan,
                                    prior_questions=session.seen_questions,
                                    language=resolve_language(st.session_state.get("fm_language_choice", "auto"), docs, topic),
                                    original_signatures=original_signatures_for_current(),
                                    allow_reference=bool(st.session_state.get("fm_reference")),
                                )
                            micro_question["_review_ids"] = plan["review_ids"]
                            st.session_state.fm_micro = micro_question
                            st.session_state.fm_micro_solver = micro_solver
                            st.session_state.fm_micro_attempts = micro_attempts
                            st.session_state.fm_micro_serial += 1
                            st.session_state.fm_micro_error = ""
                            st.session_state.fm_grade_micro = None
                            st.session_state.fm_outcome_micro = None
                            session.seen_questions.append(
                                seen_record(
                                    micro_question,
                                    kind="micro",
                                    target_abilities=(plan.get("target_abilities") or None),
                                )
                            )
                            start_question(session, "micro", micro_question, micro_solver.status)
                            reset_question_ui()
                        except Exception as exc:  # noqa: BLE001
                            st.session_state.fm_micro_error = str(exc)
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    st.error(f"批改失败：{exc}")

    if st.session_state.fm_hint_text and allow_reference:
        st.info(f"**当前帮助**：{st.session_state.fm_hint_text}")

    grade = st.session_state.get(f"fm_grade_{kind}")
    outcome = st.session_state.get(f"fm_outcome_{kind}")
    if grade and outcome:
        render_grade(question, grade, outcome, session, allow_reference=allow_reference)


def render_practice_section(
    client: LLMClient,
    topic: dict,
    docs: dict[str, PDFDocument],
    session,
    config: LLMConfig,
) -> None:
    st.markdown("### ② 仿题")
    question = st.session_state.fm_practice
    if question is None:
        detected_language = detect_language(docs, topic)
        language_choice = st.selectbox(
            "出题语言（继承原作业 / 手动切换）",
            options=["auto", "中文", "English"],
            format_func=lambda value: {
                "auto": f"继承原作业（{detected_language}）",
                "中文": "中文",
                "English": "English",
            }[value],
            key="fm_language_select",
        )
        st.session_state.fm_language_choice = language_choice
        resolved_language = resolve_language(language_choice, docs, topic)
        st.caption(f"当前出题语言：{resolved_language}；原作业检测：{detected_language}。")
        if is_rop_topic(topic):
            st.checkbox(
                "复现文档演示参数（首道仿题 + 首轮微练）",
                key="fm_demo_toggle",
                help="内置示例默认开启，上传资料默认关闭；固定使用 36/9/2.5% 的首仿题与 6/9、5/2 的首轮微练。",
            )
            st.session_state.fm_demo_enabled = bool(st.session_state.fm_demo_toggle)
        else:
            st.session_state.fm_demo_enabled = False
        st.caption("再订货点练习 · 程序复核参考数值。" if is_rop_topic(topic) else "通用练习 · 沿用原作业语言，按小问评分要点评估。参考解法未经程序独立复核。")

        def generate_practice_now() -> None:
            try:
                with st.spinner("出题、去重并检查题目（失败自动重生一次）…"):
                    new_question, solver, attempts = generate_practice(
                        client,
                        topic,
                        docs,
                        micro=False,
                        demo_enabled=bool(st.session_state.fm_demo_enabled),
                        demo_round=0,
                        prior_questions=session.seen_questions,
                        language=resolved_language,
                        original_signatures=original_signatures_for_current(),
                        allow_reference=bool(st.session_state.get("fm_reference")),
                    )
                st.session_state.fm_practice = new_question
                st.session_state.fm_practice_solver = solver
                st.session_state.fm_practice_attempts = attempts
                st.session_state.fm_practice_serial += 1
                st.session_state.fm_grade_practice = None
                st.session_state.fm_outcome_practice = None
                st.session_state.fm_micro = None
                st.session_state.fm_micro_solver = None
                st.session_state.fm_grade_micro = None
                st.session_state.fm_outcome_micro = None
                st.session_state.fm_micro_plan = None
                st.session_state.fm_micro_reason = ""
                st.session_state.fm_micro_error = ""
                st.session_state.fm_practice_error = ""
                start_question(session, "practice", new_question, solver.status)
                session.seen_questions.append(seen_record(new_question, kind="practice"))
                reset_question_ui()
                st.rerun()
            except PracticeGenerationError as exc:
                message = str(exc)
                if exc.duplicate:
                    message += " 重复题已被拒绝；已有题目、微练轮次与证据都没有被修改。"
                if exc.last_verification is not None:
                    message += f" 最后一次可信复核原因：{exc.last_verification.reason}"
                st.session_state.fm_practice_error = message
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                st.session_state.fm_practice_error = f"仿题生成失败：{exc}"
                st.rerun()

        if st.session_state.fm_practice_error:
            st.error(st.session_state.fm_practice_error)
            st.caption("生成失败不会修改已有题目、微练轮次或能力证据；可以手动重试。")
            if st.button("手动重试生成仿题", disabled=not config.ready, key="gen_practice_btn"):
                generate_practice_now()
        else:
            button_label = (
                ("生成英文仿题（可信复核）" if resolved_language == "English" else "生成中文仿题（可信复核）")
                if is_rop_topic(topic) else "生成同构仿题"
            )
            if st.button(button_label, disabled=not config.ready, key="gen_practice_btn"):
                generate_practice_now()
        if not config.ready:
            st.caption("请先在「模型设置」补全文字模型配置。")
        return

    collapse_previous = bool(st.session_state.fm_micro) or session.micro_round > 0 or session.stage == "micro"
    if session.stage == "practice" or (session.stage == "done" and not collapse_previous):
        render_question_block(
            client, topic, docs, session, "practice", question,
            st.session_state.fm_practice_solver,
            st.session_state.fm_practice_attempts,
            can_answer=(
                session.stage == "practice"
                and session.next_action not in (ACTION_MICRO, ACTION_FINISH)
            ),
            label="同构仿题",
            allow_reference=True,
        )
    else:
        with st.expander("上一题回看：同构仿题（点击展开题目与反馈）", expanded=False):
            render_question_block(
                client, topic, docs, session, "practice", question,
                st.session_state.fm_practice_solver,
                st.session_state.fm_practice_attempts,
                can_answer=False,
                label="上一题",
                allow_reference=False,
            )


def render_micro_section(
    client: LLMClient,
    topic: dict,
    docs: dict[str, PDFDocument],
    session,
) -> None:
    plan = st.session_state.fm_micro_plan or {}
    if not plan and st.session_state.fm_micro is None and session.next_action != ACTION_MICRO:
        return
    st.markdown("### ③ 靶向微练")
    if plan:
        st.caption(f"选题理由：{plan.get('reason', st.session_state.fm_micro_reason)}")
        targets = plan.get("target_abilities") or []
        if targets:
            st.caption("目标能力：" + "、".join(ability_name(item) for item in targets))
        else:
            st.caption("本题没有明确错因：只出同考点新题，不虚构错因。")

    if st.session_state.fm_micro_error:
        st.warning(f"微练生成失败：{st.session_state.fm_micro_error}")
        st.caption("上一题的答案、批改和证据均保留；只有新题通过复核并展示后才增加轮次。")
        if st.button("手动重试生成微练", key="retry_micro_btn", disabled=not client.ready):
            try:
                with st.spinner("重新生成微练…"):
                    micro_question, micro_solver, micro_attempts = generate_practice(
                        client,
                        topic,
                        docs,
                        micro=True,
                        demo_enabled=bool(st.session_state.fm_demo_enabled),
                        demo_round=session.micro_round + 1,
                        micro_plan=plan,
                        prior_questions=session.seen_questions,
                        language=resolve_language(st.session_state.get("fm_language_choice", "auto"), docs, topic),
                        original_signatures=original_signatures_for_current(),
                        allow_reference=bool(st.session_state.get("fm_reference")),
                    )
                micro_question["_review_ids"] = plan.get("review_ids", [])
                st.session_state.fm_micro = micro_question
                st.session_state.fm_micro_solver = micro_solver
                st.session_state.fm_micro_attempts = micro_attempts
                st.session_state.fm_micro_serial += 1
                st.session_state.fm_micro_error = ""
                st.session_state.fm_grade_micro = None
                st.session_state.fm_outcome_micro = None
                session.seen_questions.append(
                    seen_record(
                        micro_question,
                        kind="micro",
                        target_abilities=(plan.get("target_abilities") or None),
                    )
                )
                start_question(session, "micro", micro_question, micro_solver.status)
                reset_question_ui()
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                st.session_state.fm_micro_error = str(exc)
                st.error(f"微练生成失败：{exc}")
        if st.session_state.fm_micro is not None:
            with st.expander("上一道微练回看（证据保留）", expanded=False):
                render_question_block(
                    client, topic, docs, session, "micro", st.session_state.fm_micro,
                    st.session_state.fm_micro_solver,
                    st.session_state.fm_micro_attempts,
                    can_answer=False,
                    label="上一道微练",
                    allow_reference=False,
                )
        return

    if st.session_state.fm_micro is None:
        st.info("当前没有可展示的微练；请等待下一道题生成。")
        return

    render_question_block(
        client, topic, docs, session, "micro", st.session_state.fm_micro,
        st.session_state.fm_micro_solver,
        st.session_state.fm_micro_attempts,
        can_answer=(
            session.stage == "micro"
            and session.next_action not in (ACTION_MICRO, ACTION_FINISH)
        ),
        label="靶向微练",
        allow_reference=True,
    )
    if session.micro_round >= 2 and session.stage == "micro":
        st.caption("本轮微练已达到两轮上限；本题只作练习，不会无限追加。")


def render_finish_panel(
    client: LLMClient,
    topic: dict,
    docs: dict[str, PDFDocument],
    session,
) -> None:
    if session.stage != "done":
        return
    st.markdown("### ④ 本轮结论")
    snap = evidence_snapshot(session)
    abilities = snap["abilities"]
    verified = [item for item in abilities["items"] if item["status"] in {"independent", "verified"}]
    model_pass = [item["name"] for item in abilities["items"] if item["status"] == "model_correct"]
    unverified = [item for item in abilities["items"] if item["status"] not in {"independent", "verified", "model_correct"}]
    if model_pass:
        st.info("模型评估通过 · 未经程序独立复核 · " + "、".join(model_pass))
    elif session.question_solver_status == "verified":
        st.caption("参考数值经程序独立复核，作答步骤由模型评价。")
    if verified or model_pass:
        st.success(f"本轮状态：{session.status_label}。{session.verification_status}")
    else:
        st.warning(f"本轮状态：{session.status_label}。{session.verification_status}")
    st.caption(
        f"本轮帮助 {session.total_hints_used} 次 · 错因 {('；'.join(session.error_tags) or '无')}"
    )
    col1, col2 = st.columns(2)
    with col1:
        st.markdown("**已验证能力**" if not model_pass else "**模型评估通过的能力**")
        if model_pass:
            st.write("、".join(model_pass))
        elif verified:
            for item in verified:
                st.markdown(f"- {item['name']}：{item['status_label']}")
        else:
            st.caption("暂无。提示后改对不等于独立掌握。")
    with col2:
        st.markdown("**未验证能力**")
        if unverified:
            for item in unverified:
                st.markdown(f"- {item['name']}：{item['status_label']}")
        else:
            st.caption("暂无。")

    col_migration, col_finish = st.columns([1.2, 1])
    can_migrate = session.current_question_type in {"rop_normal", "general"}
    if col_migration.button(
        "挑战一道迁移题（改变情境，保留上一轮摘要）",
        key="migration_btn",
        disabled=not client.ready or not can_migrate,
    ):
        try:
            with st.spinner("生成迁移题…"):
                new_question, solver, attempts = generate_practice(
                    client,
                    topic,
                    docs,
                    micro=False,
                    demo_enabled=False,
                    demo_round=0,
                    prior_questions=session.seen_questions,
                    migration=True,
                    language=resolve_language(st.session_state.get("fm_language_choice", "auto"), docs, topic),
                    original_signatures=original_signatures_for_current(),
                    allow_reference=bool(st.session_state.get("fm_reference")),
                )
            fresh = begin_migration_round(session, new_question, solver.status)
            fresh.seen_questions.append(seen_record(new_question, kind="migration"))
            st.session_state.fm_session = fresh
            st.session_state.fm_practice = new_question
            st.session_state.fm_practice_solver = solver
            st.session_state.fm_practice_attempts = attempts
            st.session_state.fm_practice_serial += 1
            st.session_state.fm_grade_practice = None
            st.session_state.fm_outcome_practice = None
            st.session_state.fm_micro = None
            st.session_state.fm_micro_solver = None
            st.session_state.fm_grade_micro = None
            st.session_state.fm_outcome_micro = None
            st.session_state.fm_micro_plan = None
            st.session_state.fm_micro_reason = ""
            st.session_state.fm_micro_error = ""
            st.session_state.fm_practice_error = ""
            st.session_state.fm_demo_enabled = False
            st.session_state.fm_demo_toggle = False
            reset_question_ui()
            st.rerun()
        except Exception as exc:  # noqa: BLE001
            st.error(f"迁移题生成失败：{exc}")
    if not can_migrate:
        col_migration.caption("该题型暂不支持迁移练习。")
    if col_finish.button("结束本轮", key="finish_btn"):
        reset_round_state(keep_explanation=True)
        st.session_state.fm_session = new_session(topic)
        st.session_state.fm_session.seen_questions = list(session.seen_questions)
        st.session_state.fm_demo_enabled = False
        st.session_state.fm_demo_toggle = False
        st.rerun()


def render_attempts(session) -> None:
    if not session.attempts:
        return
    with st.expander(f"本轮作答记录（{len(session.attempts)} 次提交）", expanded=False):
        rows = []
        for index, item in enumerate(session.attempts, start=1):
            rows.append(
                {
                    "次序": index,
                    "题号": item.question_id,
                    "类型": "微练" if item.kind == "micro" else "仿题",
                    "状态": item.status_label,
                    "缺答": "、".join(item.missing_parts),
                    "本题帮助": item.hints_used,
                    "本题复核": item.solver_status,
                    "答案摘要": item.answer.replace("\n", " ")[:120],
                    "时间": item.timestamp,
                }
            )
        st.dataframe(rows, hide_index=True, width="stretch")


def render_plan(entries):
    state = st.session_state
    topics = state.fm_topics or []
    with st.expander("资料覆盖与提取质量"):
        rows = []
        for e in entries:
            pages = {p for t in topics for p in corpus.evidence_pages(t, e.doc_id)}
            rows.append({"文件": e.name, "角色": corpus.KIND_LABELS[e.kind or e.role], "总页": e.page_count,
                         "有文本": sum(bool(p.strip()) for p in e.pdf.pages), "被引用页": len(pages),
                         "关联考点": sum(e.doc_id in corpus.topic_doc_ids(t) for t in topics),
                         "需核对的公式页": len((state.fm_health or {}).get("formula_suspect", {}).get(e.doc_id, [])),
                         "状态": e.status_label if e.extractable else "无可读文本"})
        st.dataframe(rows, hide_index=True, width="stretch")
        st.caption("引用页数按物理页去重。未被引用的页可能含未提炼出的考点，请结合原页检查。")
    if not topics:
        return
    ranked = [(*progress.describe(t, state.fm_workspace, state.fm_journal), t) for t in topics]
    _, reason, suggested = min(ranked, key=lambda r: (r[0], r[1]["复习日期"]))
    with st.expander(f"复习进度 · 建议 {suggested['title']}"):
        st.caption(reason["建议"] + "。优先处理未完成的订正和微练，再安排到期复习和新考点。")
        st.dataframe([r[1] for r in ranked], hide_index=True, width="stretch")
        if suggested["id"] != (state.fm_topic or {}).get("id"):
            if st.button("转到推荐考点", key="next_topic"):
                state.fm_jump = suggested["id"]
                st.rerun()
        st.caption("按本机日期安排复习。跨日独立通过后间隔依次为 1、3、7 天，发生明确错误时重新计时。")


def practice_mistake(client, topic, docs, session, mistake):
    state = st.session_state
    plan = build_micro_plan(mistake["issues"]).to_dict()
    plan["focus"] = [e.get("issue", "") for e in mistake["issues"]]
    question, solver, attempts = generate_practice(
        client, topic, docs, micro=True, demo_enabled=False, micro_plan=plan,
        prior_questions=session.seen_questions, language=state.fm_language_choice,
        original_signatures=original_signatures_for_current(),
        allow_reference=bool(state.fm_reference),
    )
    reset_round_state(keep_explanation=True)
    question["_review_ids"] = [mistake["qid"]]
    fresh = new_session(topic)
    fresh.seen_questions = session.seen_questions + [
        seen_record(question, kind="micro", target_abilities=plan["target_abilities"])]
    start_question(fresh, "micro", question, solver.status)
    state.fm_session = fresh
    state.fm_micro = question
    state.fm_micro_solver = solver
    state.fm_micro_attempts = attempts
    state.fm_micro_plan = plan
    state.fm_micro_reason = plan["reason"]
    state.fm_micro_serial += 1
    state.fm_demo_enabled = False
    st.rerun()


def render_notebook(client, topic, docs, session):
    state = st.session_state
    notes = state.fm_journal.get(progress.topic_key(topic), {}).get("mistakes", [])
    if not notes:
        return
    busy = bool(session.question_id and session.stage != "done")
    with st.expander(f"本考点错题本 · {len(notes)} 题"):
        st.caption("重做原题只作订正。只有在另一道题中独立答对，才会新增独立作答证据。")
        if state.fm_explanation:
            with st.expander("回看考点讲解"):
                st.markdown(state.fm_explanation)
        for note in reversed(notes):
            question = note["question"]
            key = progress.topic_key(topic) + note["qid"]
            st.markdown(f"**{note['date']} · 本题帮助 {note['hints']} 次**")
            render_question_body(question)
            st.write("首次错答", note["first"])
            for error in note["issues"]:
                aid = error.get("ability_id")
                result = note["evidence"].get(aid)
                status = ("新题模型评估通过，未经程序复核" if result == "model_correct"
                          else "新题独立通过，参考数值已复核" if result else "待新题验证")
                st.write(f"{ability_name(aid)} · {error.get('issue', '')} · {error.get('reason', '')} · {status}")
            if note["correction"]:
                st.write("订正答案", note["correction"])
            if not busy:
                retry = st.text_area("重做原题", key="redo_" + key, height=100)
                if st.button("核对订正", key="check_" + key, disabled=not retry.strip() or not client.ready):
                    try:
                        grade, problems = grade_answer(client, topic, question, retry, hints_used=note["hints"],
                                                      micro=note.get("kind") == "micro")
                        scratch = new_session(topic)
                        start_question(scratch, "practice", question, question["_solver_status"])
                        out = record_grade(scratch, kind="practice", question=question, answer=retry, grade=grade)
                        if problems or out.status_label == STATUS_REVIEW:
                            st.warning("批改待核实，未更新订正。")
                        elif out.is_correct:
                            note["correction"] = retry
                            st.success("已记录订正。")
                        else:
                            st.info("；".join(e["issue"] for e in out.errors) or "请补全各小问。")
                    except Exception as exc:
                        st.error(f"订正批改失败。{exc}")
                if st.button("针对错因换一道新题", key="target_" + key, disabled=not client.ready):
                    try:
                        practice_mistake(client, topic, docs, session, note)
                    except Exception as exc:
                        st.error(f"出题失败，原进度保留。{exc}")
            else:
                st.caption("完成当前作答后可以重做原题或针对错因换题。")
            st.divider()


def render_main(client: LLMClient, config: LLMConfig) -> None:
    entries = current_entries()
    docs: dict[str, PDFDocument] = current_documents()
    topic = st.session_state.fm_topic
    session = st.session_state.fm_session
    if topic and session is None:
        session = new_session(topic)
        st.session_state.fm_session = session

    if not entries or not docs:
        return
    render_plan(entries)
    if not topic or session is None:
        st.info("资料已加载。请在「课程文件」确认角色并提炼考点，再从「考点列表」选择。")
        visual_ui.lesson(entries)
        return

    render_evidence_card(session)
    st.divider()
    render_topic_header(topic)
    if topic.get("skill_goals"):
        with st.expander("本考点的具体技能与达标要求"):
            for goal in topic["skill_goals"]:
                st.markdown(f"**{goal['skill']}** · {ability_name(goal['ability_id'])}")
                st.caption("达标要求（模型归纳） · " + goal["success"])
    st.divider()
    render_explanation(client, topic, docs, config)
    st.divider()
    if st.session_state.fm_practice or not st.session_state.fm_micro:
        render_practice_section(client, topic, docs, session, config)
    st.divider()
    render_micro_section(client, topic, docs, session)
    render_finish_panel(client, topic, docs, session)
    st.divider()
    render_attempts(session)
    render_notebook(client, topic, docs, session)


def open_local_course(cid, target_id=None, previous=False):
    state = st.session_state
    if cid:
        revision, meta, entries, data = library.load(cid, previous=previous)
        topics, _ = _rebuild_topics(entries, data["doc_topics"])
        selected = next((t for t in topics if t["id"] == (target_id or data["selected"])), None)
        if target_id and not selected:
            raise ValueError("计划中的考点已变化，请重新排程。")
    for key in list(state):
        if key.startswith(("fm_", "vis_", "role_", "confirm_", "practice_answer_", "micro_answer_",
                           "question_followup_", "edit_", "new_course_")) or key in {
                               "merge_selection", "followup_input", "upload_batch", "lib_discard"}:
            del state[key]
    init_state()
    state.lib_problem = ""
    state.lib_id = cid
    if not cid:
        state.pop("lib_meta", None)
        state.pop("lib_revision", None)
        return
    state.lib_revision, state.lib_meta = revision, meta
    _set_corpus(entries, is_sample=bool(entries and all(e.is_sample for e in entries)), topics=topics,
                doc_topics=data["doc_topics"], merge_log=data["log"])
    state.fm_doc_counter = max([int(e.doc_id[4:]) for e in entries
                                if e.doc_id.startswith("doc_") and e.doc_id[4:].isdigit()] + [len(entries)])
    state.fm_workspace, state.fm_journal = data["workspace"], data["journal"]
    if selected:
        select_topic(selected, state.fm_topics_summary)
    flash("success", "已恢复课程上一版。" if previous else "已打开本机课程。")


def main() -> None:
    init_state()
    remember_current()
    pending = st.session_state.pop("lib_pending", None)
    if pending:
        try:
            open_local_course(*pending)
        except (*library_ui.ERRORS, PDFError) as exc:
            flash("error", f"无法打开课程。{exc}")
    elif st.session_state.get("lib_id"):
        library_ui.checkpoint(current_entries())
    if target_id := st.session_state.pop("fm_jump", None):
        target = next((t for t in st.session_state.fm_topics if t["id"] == target_id), None)
        if target:
            st.session_state.fm_topic_search = ""
            st.session_state.pop("fm_topic_radio", None)
            select_topic(target, st.session_state.fm_topics_summary)
    env_config = LLMConfig.from_env()
    if "cfg_api_key" not in st.session_state:
        st.session_state.cfg_api_key = env_config.api_key
    if "cfg_base_url" not in st.session_state:
        st.session_state.cfg_base_url = env_config.base_url
    if "cfg_model" not in st.session_state:
        st.session_state.cfg_model = env_config.model

    config = LLMConfig(
        api_key=str(st.session_state.cfg_api_key or "").strip(),
        base_url=str(st.session_state.cfg_base_url or "").strip(),
        model=str(st.session_state.cfg_model or "").strip(),
        reasoning_effort=env_config.reasoning_effort,
    )
    client = LLMClient(config)
    workbench.header(*_text_connection_status(config))
    show_flash()
    if not current_entries() and not st.session_state.get("lib_dashboard"):
        workbench.welcome()
    with st.container(key="fmDesk", gap="medium"):
        render_tools(client, config)
        if st.session_state.get("lib_dashboard"):
            with workbench.panel("study", "复习计划"):
                try:
                    library_ui.dashboard()
                except library_ui.ERRORS as exc:
                    st.error(f"计划暂不可用。{exc}")
        elif current_entries():
            with workbench.panel("study", "学习与练习"):
                render_main(client, config)
    workbench.layout()
    remember_current()
    if st.session_state.get("lib_id") and not library_ui.checkpoint(current_entries()):
        st.error("本次修改未保存。" + st.session_state.lib_problem)


if __name__ == "__main__":
    main()
