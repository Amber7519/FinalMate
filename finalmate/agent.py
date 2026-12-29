"""Agent 编排：资料解析、讲解、可信复核出题、逐问批改与分级提示。"""

from __future__ import annotations

import hashlib
import re
import unicodedata

from . import corpus, prompts
from .schemas import GENERAL_SCHEMA
from .abilities import (
    build_micro_plan,
    is_valid_ability, GENERAL,
    normalize_ability_ids,
)
from .config import (
    MAX_TOKENS_EXPLAIN,
    MAX_TOKENS_STRUCTURED,
    MAX_TOKENS_SUMMARY,
    TEMPERATURE_GENERATIVE,
    TEMPERATURE_STRUCTURED,
)
from .dedupe import (
    is_duplicate,
    original_from_reference,
    previous_questions_text,
    signature,
)
from .grading import validate_grade
from .llm import LLMClient
from .materials import (
    allocate_context_quotas,
    example_refs,
    load_rop_reference,
    reference_context,
    resolve_language,
    truncate_to_quota,
)
from .pdf_utils import PDFDocument
from .schemas import GRADE_SCHEMA, PRACTICE_SCHEMA, TOPIC_SCHEMA
from .solvers import VerificationResult, registered_types, solve

DOC_LABELS = {
    "slides": "课件",
    "homework": "作业",
    "solutions": "参考答案",
}


class AgentError(RuntimeError):
    pass


class PracticeGenerationError(AgentError):
    def __init__(
        self,
        message: str,
        *,
        last_verification: VerificationResult | None = None,
        duplicate: bool = False,
    ):
        super().__init__(message)
        self.last_verification = last_verification
        self.duplicate = duplicate


def _gated_reference(
    docs: dict[str, PDFDocument],
    *,
    allow_reference: bool,
    topic: dict | None = None,
) -> dict | None:
    if not allow_reference:
        return None
    if topic is not None and not is_rop_topic(topic):
        return None
    return load_rop_reference(docs)


def build_materials(
    docs: dict[str, PDFDocument],
    total_chars: int = 80_000,
    *,
    topic: dict | None = None,
    allow_reference: bool = False,
) -> str:
    quotas = allocate_context_quotas(total_chars)
    blocks = []
    for key in ("slides", "homework", "solutions"):
        doc = docs.get(key)
        if not doc:
            continue
        pages = list(range(1, doc.page_count + 1))
        text = corpus.pages_text(doc, pages, budget=quotas[key])
        blocks.append(
            f"===== {DOC_LABELS[key]}：{doc.name}（共 {doc.page_count} 页）=====\n{text}"
        )
    # 人工核对摘要只属于 ROP；没有明确 ROP profile 或未授权时不得注入。
    reference = _gated_reference(docs, allow_reference=allow_reference, topic=topic)
    if reference:
        blocks.append(reference_context(reference))
    return "\n\n".join(blocks)


def build_topic_sources(
    topic: dict,
    docs: dict[str, PDFDocument],
    *,
    total_chars: int = 30_000,
    allow_reference: bool = False,
) -> str:
    reference = _gated_reference(docs, allow_reference=allow_reference, topic=topic)
    links = example_refs(topic, docs, reference)
    if topic.get("evidence_refs") or links:
        # 仅在装配时关联人工核对的示例，不改写提炼结果、考点合并或学习记录。
        refs = corpus.normalize_evidence_refs(topic, docs) + links
        text = corpus.assemble_topic_sources({"evidence_refs": refs}, docs, total_chars=total_chars)
        if reference:
            text += "\n\n" + reference_context(reference)
        return text
    quotas = allocate_context_quotas(total_chars)
    blocks = []
    slide_pages = topic.get("slide_pages") or []
    homework_pages = topic.get("homework_pages") or []
    solution_pages = topic.get("solution_pages") or []

    slide_text = corpus.pages_text(docs.get("slides"), slide_pages, budget=quotas["slides"])
    if slide_text:
        blocks.append(
            "【课件】\n" + truncate_to_quota(slide_text, quotas["slides"], "课件")
        )
    else:
        blocks.append("【课件】出处待核实：没有确认有效的课件页码，未引用具体页。")

    homework_text = corpus.pages_text(docs.get("homework"), homework_pages, budget=quotas["homework"])
    if homework_text:
        refs = "、".join(topic.get("homework_refs") or [])
        blocks.append(
            f"【作业（对应 {refs or '题号待核实'}）】\n"
            + truncate_to_quota(homework_text, quotas["homework"], "作业")
        )
    else:
        blocks.append("【作业】出处待核实：没有确认有效的作业页码，未引用具体页。")

    solution_text = corpus.pages_text(docs.get("solutions"), solution_pages, budget=quotas["solutions"])
    if solution_text:
        blocks.append(
            "【参考答案】\n" + truncate_to_quota(solution_text, quotas["solutions"], "答案")
        )
    else:
        blocks.append("【参考答案】出处待核实：没有确认有效的答案页码，未引用具体页。")

    if reference:
        blocks.append(reference_context(reference))
    return "\n\n".join(blocks)


def is_rop_topic(topic: dict) -> bool:
    return prompts.is_rop_topic(topic)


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


def _normalize_topics(data: dict, docs: dict[str, PDFDocument]) -> dict:
    return corpus.normalize_topics(data, docs)


def normalize_math(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"^```(?:markdown|md|latex)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    text = text.replace("\\[", "$$").replace("\\]", "$$")
    text = text.replace("\\(", "$").replace("\\)", "$")
    return text.strip()


def extract_topics(
    client: LLMClient,
    docs: dict[str, PDFDocument],
    *,
    allow_reference: bool = False,
) -> dict:
    materials = build_materials(docs, allow_reference=allow_reference)
    data = client.chat_json(
        prompts.topics_messages(materials),
        TOPIC_SCHEMA,
        temperature=TEMPERATURE_STRUCTURED,
        max_tokens=MAX_TOKENS_SUMMARY,
    )
    return _normalize_topics(data, docs)


def explain_topic(
    client: LLMClient,
    topic: dict,
    docs: dict[str, PDFDocument],
    *,
    allow_reference: bool = False,
) -> str:
    reference = _gated_reference(docs, allow_reference=allow_reference, topic=topic)
    sources = build_topic_sources(topic, docs, allow_reference=allow_reference)
    text = client.chat(
        prompts.explain_messages(topic, sources, reference_context(reference)),
        temperature=TEMPERATURE_GENERATIVE,
        max_tokens=MAX_TOKENS_EXPLAIN,
    )
    return normalize_math(text)


def answer_followup(
    client: LLMClient,
    topic: dict,
    explanation: str,
    history: list[dict],
    question: str,
) -> str:
    text = client.chat(
        prompts.followup_messages(topic, explanation, history, question),
        temperature=TEMPERATURE_GENERATIVE,
        max_tokens=MAX_TOKENS_EXPLAIN,
    )
    return normalize_math(text)


def _stable_question_id(question: dict) -> str:
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", str(question.get("question_id") or "practice")).strip("-")
    digest = hashlib.sha1(str(question.get("stem", "")).encode("utf-8")).hexdigest()[:8]
    return f"{base or 'practice'}-{digest}"


def _normalize_for_match(text: object) -> str:
    return " ".join(
        unicodedata.normalize("NFKC", str(text or "")).casefold().split()
    )


CRITERIA_SOURCES = {"teacher", "reference_inferred", "model_generated"}
_CRITERIA_KEYWORDS = (
    "criteria", "criterion", "rubric", "grading", "marking", "评分", "标准", "要求",
    "must", "should", "identify", "justify", "explain", "discuss", "compare",
    "analyse", "analyze", "evaluate", "describe", "calculate", "derive", "show",
    "state", "assess", "define", "outline",
)


def _looks_like_criteria(text: str) -> bool:
    normalized = _normalize_for_match(text)
    return any(keyword in normalized for keyword in _CRITERIA_KEYWORDS)


def apply_criteria_source(question: dict, docs: dict[str, PDFDocument], topic: dict | None = None) -> list[str]:
    """校验通用题每问的 criteria_source；teacher 来源无法核对时降级。"""
    problems: list[str] = []
    for part in question.get("parts") or []:
        if not isinstance(part, dict):
            continue
        part_id = str(part.get("part_id") or "")
        source = str(part.get("criteria_source") or "").strip()
        if source not in CRITERIA_SOURCES:
            problems.append(f"{part_id or 'part'} 缺少合法 criteria_source")
            continue
        if source != "teacher":
            continue

        evidence = part.get("criteria_evidence")
        reason = ""
        if not isinstance(evidence, dict):
            reason = "teacher 来源缺少 criteria_evidence"
        else:
            role = str(evidence.get("role") or evidence.get("document") or "").strip()
            refs = (topic or {}).get("evidence_refs") or []
            document = str(evidence.get("doc_id") or "").strip()
            # 旧的三文件调用允许按角色寻址，批量索引必须引用唯一文档。
            if not document and not refs and set(docs) <= {"slides", "homework", "solutions"}:
                document = role
            page = evidence.get("page")
            excerpt = str(evidence.get("excerpt") or "").strip()
            doc = docs.get(document)
            if doc is None:
                reason = f"teacher 证据引用的文档不存在：{document or '空'}"
            elif isinstance(page, bool) or not isinstance(page, int) or not 1 <= page <= doc.page_count:
                reason = f"teacher 证据页码无效：{page}"
            elif refs and not any(
                r.get("doc_id") == document and r.get("role") == role and page in r.get("pages", [])
                for r in refs
            ):
                reason = "teacher 证据的文件、角色或页码不属于当前考点"
            elif not refs and (document != role or not set(docs) <= {"homework", "solutions", "slides"}):
                reason = "teacher 证据没有可核对的考点来源"
            elif not excerpt:
                reason = "teacher 证据缺少 excerpt"
            else:
                page_text = _normalize_for_match(doc.page_text(page))
                if _normalize_for_match(excerpt) not in page_text:
                    reason = "teacher 证据 excerpt 无法在对应原页文本中核对"
                elif not _looks_like_criteria(excerpt):
                    reason = "teacher 证据更像参考答案而非明确的评分标准"
        if reason:
            part["criteria_source"] = "model_generated"
            part["criteria_downgrade_reason"] = reason
    return problems


def _validate_question_shape(
    question: dict,
    micro_plan: dict | None,
    docs: dict[str, PDFDocument] | None = None,
    topic: dict | None = None,
) -> list[str]:
    problems: list[str] = []
    parts = question.get("parts")
    if not isinstance(parts, list) or not parts:
        return ["题目没有 parts"]
    ids = [str(part.get("part_id") or "").strip() for part in parts if isinstance(part, dict)]
    if len(ids) != len(parts):
        problems.append("parts 中有非对象项")
    if len(set(ids)) != len(ids):
        problems.append("part_id 重复")
    if any(not part_id for part_id in ids):
        problems.append("part_id 不能为空")
    for part in parts:
        if not isinstance(part, dict):
            continue
        part_id = str(part.get("part_id") or "").strip()
        if not str(part.get("prompt") or "").strip():
            problems.append(f"{part_id or 'part'} 缺少 prompt")
        abilities = part.get("ability_ids")
        if not isinstance(abilities, list) or not abilities:
            problems.append(f"{part_id or 'part'} 缺少 ability_ids")
            continue
        for ability_id in abilities:
            if not is_valid_ability(str(ability_id)):
                problems.append(f"未知 ability_id：{ability_id}")
    if micro_plan and micro_plan.get("mode") == "targeted":
        covered = {
            str(ability_id)
            for part in parts
            if isinstance(part, dict)
            for ability_id in part.get("ability_ids") or []
        }
        missing = [
            ability_id
            for ability_id in micro_plan.get("target_abilities") or []
            if ability_id not in covered
        ]
        if missing:
            problems.append("微练没有覆盖目标能力：" + "、".join(missing))
    for key in ("parameters", "reference_values"):
        if not isinstance(question.get(key), dict) or (
            question.get("question_type") != "general" and not question[key]
        ):
            problems.append(f"缺少 {key}")
    if question.get("question_type") == "general":
        problems.extend(apply_criteria_source(question, docs or {}, topic))
    return list(dict.fromkeys(problems))


def generate_practice(
    client: LLMClient,
    topic: dict,
    docs: dict[str, PDFDocument],
    *,
    micro: bool = False,
    demo_enabled: bool = True,
    demo_round: int = 0,
    micro_plan: dict | None = None,
    prior_questions: list[dict] | None = None,
    migration: bool = False,
    language: str = "auto",
    original_signatures: list[dict] | None = None,
    allow_reference: bool = False,
) -> tuple[dict, VerificationResult, int]:
    """出题 + 可信复核 + 去重；失败自动重新生成一次。"""
    reference = _gated_reference(docs, allow_reference=allow_reference, topic=topic)
    sources = build_topic_sources(topic, docs, allow_reference=allow_reference)
    if example_refs(topic, docs, reference) and not topic.get("homework_refs"):
        topic = dict(topic, homework_refs=[reference["question_id"]])
    prior_text = previous_questions_text(prior_questions or [])
    original_sigs = list(original_signatures or [])
    if not original_sigs:
        original_sig = original_from_reference(reference)
        if original_sig:
            original_sigs.append(original_sig)
    seen_sigs = [item.get("signature") for item in (prior_questions or []) if isinstance(item, dict)]
    plan_targets = (micro_plan or {}).get("target_abilities") if micro_plan else None
    demo_allowed = bool(demo_enabled and is_rop_topic(topic))
    resolved_language = resolve_language(language, docs, topic)

    last_verification: VerificationResult | None = None
    failure_reason = ""
    last_was_duplicate = False

    for attempt in (1, 2):
        messages = prompts.practice_messages(
            topic,
            sources,
            reference_context(reference),
            micro=micro,
            demo_enabled=demo_allowed,
            demo_round=demo_round,
            micro_plan=micro_plan,
            prior_questions=prior_text,
            failure_reason=failure_reason,
            attempt=attempt,
            migration=migration,
            language=resolved_language,
        )
        question = client.chat_json(
            messages,
            PRACTICE_SCHEMA if is_rop_topic(topic) else GENERAL_SCHEMA,
            temperature=TEMPERATURE_STRUCTURED,
            max_tokens=MAX_TOKENS_STRUCTURED,
        )
        problems = _validate_question_shape(question, micro_plan, docs, topic)
        general = not is_rop_topic(topic)
        if question.get("question_type") != ("general" if general else "rop_normal"):
            problems.append("题型与当前考点不符")
        for part in question.get("parts", []):
            if any((a in GENERAL) != general for a in part["ability_ids"]):
                problems.append("请只使用当前考点能力表中的 ID")
            if general and part["part_id"] not in question["final_answers"]:
                problems.append("final_answers 必须按 part_id 给出答案要点")
        if problems:
            failure_reason = "题目结构不合法：" + "；".join(problems)
            last_was_duplicate = False
            continue

        verification = solve(question)
        if verification.status == "failed":
            last_verification = verification
            failure_reason = verification.reason
            last_was_duplicate = False
            continue

        question_type = str(question.get("question_type") or "").strip()
        if question_type not in registered_types():
            verification = VerificationResult(
                status="unsupported",
                reason=f"暂无 {question_type or '该题型'} 的可信求解器，本题未独立复核。",
            )

        new_signature = signature(question, plan_targets if micro else None)
        duplicate, matched = is_duplicate(
            new_signature,
            seen_sigs,
            original_signatures=original_sigs,
        )
        if duplicate:
            last_was_duplicate = True
            failure_reason = (
                "检测到重复题：关键参数与已见题或原作业相同。"
                f"匹配签名：{matched}"
            )
            continue

        question["question_id"] = _stable_question_id(question)
        question["_solver_status"] = verification.status
        question["_solver_values"] = verification.values
        question["_solver_reason"] = verification.reason
        return question, verification, attempt

    raise PracticeGenerationError(
        f"出题连续两次未通过复核或去重：{failure_reason}",
        last_verification=last_verification,
        duplicate=last_was_duplicate,
    )


def grade_answer(
    client: LLMClient,
    topic: dict,
    question: dict,
    student_answer: str,
    *,
    hints_used: int,
    micro: bool,
    prior_attempts: list[dict] | None = None,
) -> tuple[dict, list[str]]:
    """逐问批改；语义冲突时携带原因重试一次，仍冲突返回 conflict 标记。"""
    conflict_feedback = ""
    problems: list[str] = []
    grade: dict = {}
    for attempt in (1, 2):
        grade = client.chat_json(
            prompts.grade_messages(
                topic,
                question,
                student_answer,
                hints_used=hints_used,
                micro=micro,
                prior_attempts=prior_attempts or [],
                conflict_feedback=conflict_feedback,
            ),
            GRADE_SCHEMA,
            temperature=TEMPERATURE_STRUCTURED,
            max_tokens=MAX_TOKENS_STRUCTURED,
        )
        problems = validate_grade(grade, question)
        if not problems:
            grade["_conflict"] = False
            grade["_conflict_reasons"] = []
            return grade, []
        conflict_feedback = "；".join(problems)
        if attempt == 1:
            continue
    grade["_conflict"] = True
    grade["_conflict_reasons"] = problems
    return grade, problems


def generate_hint(
    client: LLMClient,
    question: dict,
    student_answer: str,
    *,
    level: int,
    ability_focus: list[str] | None = None,
    previous_hints: list[str] | None = None,
) -> str:
    if level >= 4:
        return str(question.get("reference_answer") or "（本题暂无完整解法文本）")
    text = client.chat(
        prompts.hint_messages(
            question,
            student_answer,
            level=level,
            ability_focus=ability_focus,
            previous_hints=previous_hints or [],
        ),
        temperature=TEMPERATURE_GENERATIVE,
        max_tokens=MAX_TOKENS_EXPLAIN,
    )
    return normalize_math(text)


def answer_question_followup(
    client: LLMClient,
    question: dict,
    student_answer: str,
    history: list[dict],
    user_question: str,
) -> str:
    text = client.chat(
        prompts.question_followup_messages(question, student_answer, history, user_question),
        temperature=TEMPERATURE_GENERATIVE,
        max_tokens=MAX_TOKENS_EXPLAIN,
    )
    return normalize_math(text)


__all__ = [
    "AgentError",
    "PracticeGenerationError",
    "build_materials",
    "build_topic_sources",
    "extract_topics",
    "explain_topic",
    "answer_followup",
    "generate_practice",
    "grade_answer",
    "generate_hint",
    "answer_question_followup",
    "build_micro_plan",
    "is_rop_topic",
    "apply_criteria_source",
    "normalize_math",
]
