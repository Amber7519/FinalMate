"""v0.4 确定性学习状态机：逐问结论、能力证据、帮助事件与下一步。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from .abilities import (
    ABILITY_BUCKETS,
    ABILITY_ORDER,
    ABILITY_REGISTRY,
    ABILITY_STATUS_LABELS,
    BUCKET_LABELS,
    ability_name,
    normalize_ability_ids,
)
from .config import MAX_MICRO_ROUNDS
from .grading import normalize_error_tags, part_ids, summarize_grade

STATUS_REVISE = "待修正"
STATUS_MISSING = "待补充"
STATUS_AFTER_HINT = "提示后改对"
STATUS_INDEPENDENT = "独立答对"
STATUS_REVIEW = "待核实"

ACTION_REVISE = "revise"
ACTION_COMPLETE = "complete"
ACTION_MICRO = "micro_practice"
ACTION_FINISH = "finish"
ACTION_REVIEW = "review"

ACTION_LABELS = {
    ACTION_REVISE: "修改原答案",
    ACTION_COMPLETE: "补充缺答",
    ACTION_MICRO: "做一道靶向微练",
    ACTION_FINISH: "结束本轮",
    ACTION_REVIEW: "补充说明或重新核验",
}

STATUS_COLORS = {
    STATUS_REVISE: "#b42318",
    STATUS_MISSING: "#b54708",
    STATUS_AFTER_HINT: "#b54708",
    STATUS_INDEPENDENT: "#067647",
    STATUS_REVIEW: "#475467",
}

VERIFIED_ABILITY_STATUSES = {"independent", "verified"}


@dataclass
class HelpEvent:
    question_id: str
    source: str
    hint_level: int
    timestamp: str


@dataclass
class AbilityEvidence:
    ability_id: str
    question_id: str
    kind: str
    outcome: str
    status: str
    evidence: str
    hints_used: int
    timestamp: str


@dataclass
class AttemptRecord:
    kind: str
    question_id: str
    answer: str
    grade: dict
    hints_used: int
    status_label: str
    missing_parts: list[str]
    part_results: list[dict]
    solver_status: str
    timestamp: str


@dataclass
class LearningSession:
    topic: dict
    stage: str = "practice"  # practice | micro | done
    hints_used: int = 0
    total_hints_used: int = 0
    error_tags: list[str] = field(default_factory=list)
    status_label: str = "未开始"
    next_action: str = ""
    decision_reason: str = ""
    verification_status: str = "未验证"
    verified: bool = False
    weak_point_verified: bool = False
    micro_round: int = 0
    question_id: str = ""
    attempts: list[AttemptRecord] = field(default_factory=list)
    last_grade: dict | None = None
    review_note: str = ""
    missing_parts: list[str] = field(default_factory=list)
    uncertain_parts: list[str] = field(default_factory=list)
    is_complete: bool | None = None
    is_correct: bool | None = None
    part_results: list[dict] = field(default_factory=list)
    help_events: list[HelpEvent] = field(default_factory=list)
    ability_evidence: dict[str, list[AbilityEvidence]] = field(default_factory=dict)
    ability_status: dict[str, str] = field(default_factory=dict)
    seen_questions: list[dict] = field(default_factory=list)
    solution_revealed: bool = False
    current_question_abilities: list[str] = field(default_factory=list)
    current_question_type: str = ""
    question_solver_status: str = ""
    previous_round: dict | None = None
    migration: bool = False


@dataclass
class GradeOutcome:
    status_label: str
    next_action: str
    decision_reason: str
    is_correct: bool
    is_complete: bool
    missing_parts: list[str]
    uncertain_parts: list[str]
    errors: list[dict]
    part_results: list[dict]
    review_note: str
    help_added: bool
    conflict: bool
    solver_status: str


def new_session(topic: dict) -> LearningSession:
    return LearningSession(topic=topic)


def current_timestamp() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _part_label(question: dict, part_id: str) -> str:
    for part in question.get("parts") or []:
        if str(part.get("part_id") or "") == part_id:
            return str(part.get("label") or part_id)
    return part_id


def start_question(
    session: LearningSession,
    kind: str,
    question: dict,
    solver_status: str = "",
) -> None:
    """题目通过复核后才调用；此时才增加微练轮次、重置本题提示。"""
    session.question_id = str(question.get("question_id") or "")
    session.current_question_type = str(question.get("question_type") or "")
    session.current_question_abilities = normalize_ability_ids(
        [
            ability_id
            for part in question.get("parts") or []
            for ability_id in part.get("ability_ids") or []
        ]
    )
    session.question_solver_status = solver_status
    session.hints_used = 0
    session.solution_revealed = False
    session.next_action = ""
    session.last_grade = None
    session.missing_parts = []
    session.uncertain_parts = []
    session.part_results = []
    session.is_complete = None
    session.is_correct = None
    session.review_note = ""
    if kind == "micro":
        session.stage = "micro"
        session.micro_round += 1
    else:
        session.stage = "practice"


def register_help(
    session: LearningSession,
    question_id: str,
    source: str,
    hint_level: int = 1,
) -> bool:
    """只在帮助成功展示时调用；同一题重绘不会重复累计。"""
    if question_id != session.question_id:
        return False
    session.help_events.append(
        HelpEvent(
            question_id=question_id,
            source=source,
            hint_level=int(hint_level),
            timestamp=current_timestamp(),
        )
    )
    session.hints_used += 1
    session.total_hints_used += 1
    if source == "full_solution":
        session.solution_revealed = True
    return True


def split_tags(raw: object) -> list[str]:
    return normalize_error_tags(raw)


def _add_tags(session: LearningSession, tags: list[str]) -> None:
    for tag in tags:
        if tag and tag not in session.error_tags:
            session.error_tags.append(tag)


def _add_ability_evidence(
    session: LearningSession,
    ability_id: str,
    *,
    question_id: str,
    kind: str,
    outcome: str,
    status: str,
    evidence: str,
) -> None:
    session.ability_evidence.setdefault(ability_id, []).append(
        AbilityEvidence(
            ability_id=ability_id,
            question_id=question_id,
            kind=kind,
            outcome=outcome,
            status=status,
            evidence=evidence[:500],
            hints_used=session.hints_used,
            timestamp=current_timestamp(),
        )
    )


def _session_abilities(session: LearningSession):
    """证据卡 = 当前题覆盖能力 ∪ 本轮历史题实际涉及能力，按题型隔离。"""
    registry = ABILITY_REGISTRY.get(session.current_question_type)
    if not registry:
        return ()
    involved = set(session.current_question_abilities)
    involved |= {
        ability_id
        for ability_id, records in session.ability_evidence.items()
        if records
    }
    return [
        ability_id
        for ability_id in ABILITY_ORDER
        if ability_id in involved and ability_id in registry
    ]


def _compute_ability_statuses(session: LearningSession) -> None:
    statuses: dict[str, str] = {}
    for ability_id in _session_abilities(session):
        records = session.ability_evidence.get(ability_id, [])
        meaningful = [record for record in records if record.status != "pending"]
        if not meaningful:
            statuses[ability_id] = "pending"
            continue
        if any(record.status == "verified" for record in meaningful):
            statuses[ability_id] = "verified"
        elif any(record.status == "independent" for record in meaningful):
            statuses[ability_id] = "independent"
        else:
            statuses[ability_id] = meaningful[-1].status
    session.ability_status = statuses
    session.verified = any(status in VERIFIED_ABILITY_STATUSES for status in statuses.values())
    session.weak_point_verified = session.verified


def _ability_evidence_for_grade(
    session: LearningSession,
    question: dict,
    summary: dict,
    *,
    status: str,
    kind: str,
    solver_verified: bool,
) -> None:
    if status == STATUS_REVIEW or summary.get("conflict"):
        return
    question_id = session.question_id
    part_results = summary.get("part_results_by_id") or {}
    verdicts = summary.get("verdicts") or {}
    errors_by_part = summary.get("error_abilities_by_part") or {}

    for part in question.get("parts") or []:
        pid = str(part.get("part_id") or "")
        verdict = str(verdicts.get(pid) or "missing")
        result = part_results.get(pid) or {}
        evidence = str(result.get("evidence") or "").strip()
        declared = normalize_ability_ids(part.get("ability_ids") or [])
        evidenced = normalize_ability_ids(result.get("ability_ids") or [])
        error_abilities = set(errors_by_part.get(pid) or set())
        ability_set = list(dict.fromkeys(declared + evidenced))

        for ability_id in ability_set:
            if ability_id in error_abilities:
                status_for_ability = "incorrect"
            elif ability_id not in evidenced:
                status_for_ability = "pending"
            elif status == STATUS_INDEPENDENT and solver_verified:
                status_for_ability = "verified" if kind == "micro" else "independent"
            elif status == STATUS_INDEPENDENT:
                status_for_ability = "model_correct"
            elif status == STATUS_AFTER_HINT:
                status_for_ability = "corrected"
            elif verdict in {"correct", "incorrect", "missing"}:
                status_for_ability = "partial"
            else:
                status_for_ability = "pending"
            if status_for_ability == "pending" and ability_id not in evidenced:
                evidence_text = "本题覆盖该能力，但本次作答没有提供可核实证据。"
            else:
                evidence_text = evidence or "（批改未提供具体证据文本）"
            _add_ability_evidence(
                session,
                ability_id,
                question_id=question_id,
                kind=kind,
                outcome=verdict,
                status=status_for_ability,
                evidence=evidence_text,
            )


def record_grade(
    session: LearningSession,
    *,
    kind: str,
    question: dict,
    answer: str,
    grade: dict,
) -> GradeOutcome:
    conflict = bool(grade.get("_conflict"))
    summary = summarize_grade(grade, question, conflict=conflict)
    errors = [] if conflict else summary["errors"]
    missing = summary["missing_parts"]
    uncertain = summary["uncertain_parts"]
    is_complete = bool(summary["is_complete"]) and not conflict
    is_correct = bool(summary["is_correct"]) and not conflict
    solver_verified = session.question_solver_status == "verified"

    if conflict or uncertain:
        status = STATUS_REVIEW
    elif errors:
        status = STATUS_REVISE
    elif missing:
        status = STATUS_MISSING
    elif session.hints_used > 0 or session.solution_revealed:
        status = STATUS_AFTER_HINT
    else:
        status = STATUS_INDEPENDENT

    help_added = False
    # 只要本次把明确的纠错反馈展示给学生，就计 1 次帮助；结构冲突不展示反馈。
    if errors and not conflict:
        help_added = register_help(session, session.question_id, "grading_feedback", 1)

    if status == STATUS_REVISE:
        _add_tags(session, summary["error_tags"] or ["未分类错误"])
    elif status == STATUS_REVIEW:
        session.review_note = "；".join(
            str(part.get("review_note") or "").strip()
            for part in (summary.get("part_results_by_id") or {}).values()
            if str(part.get("review_note") or "").strip()
        ) or "；".join(grade.get("_conflict_reasons") or []) or "关键步骤暂时无法核实。"

    _ability_evidence_for_grade(
        session,
        question,
        summary,
        status=status,
        kind=kind,
        solver_verified=solver_verified,
    )
    _compute_ability_statuses(session)

    if status == STATUS_REVIEW:
        action = ACTION_REVIEW
        verification_status = "待核实：不计入验证"
    elif status == STATUS_REVISE:
        action = ACTION_REVISE
        verification_status = "未验证：存在明确错误"
    elif status == STATUS_MISSING:
        action = ACTION_COMPLETE
        verification_status = "待补充：尚未形成完整答案"
    elif status == STATUS_AFTER_HINT:
        if kind == "micro" and session.micro_round >= MAX_MICRO_ROUNDS:
            action = ACTION_FINISH
            verification_status = "未验证：两轮微练使用了帮助"
        else:
            action = ACTION_MICRO
            verification_status = "提示后改对，待新题验证"
    else:
        action = ACTION_FINISH
        if solver_verified:
            verification_status = (
                "已验证：靶向新题 0 提示独立答对" if kind == "micro"
                else "已验证：本题 0 提示独立答对"
            )
        else:
            verification_status = "答对，但本题未独立复核"

    reason = _build_reason(
        session,
        question,
        status=status,
        action=action,
        errors=errors,
        missing=missing,
        uncertain=uncertain,
        grade=grade,
        solver_verified=solver_verified,
    )

    session.status_label = status
    session.next_action = action
    session.decision_reason = reason
    session.verification_status = verification_status
    session.last_grade = grade
    session.missing_parts = missing
    session.uncertain_parts = uncertain
    session.is_complete = is_complete
    session.is_correct = is_correct
    ordered_results = [
        summary.get("part_results_by_id", {}).get(pid, {}) for pid in part_ids(question)
    ]
    session.part_results = ordered_results
    if action == ACTION_FINISH:
        session.stage = "done"

    session.attempts.append(
        AttemptRecord(
            kind=kind,
            question_id=session.question_id,
            answer=answer,
            grade=grade,
            hints_used=session.hints_used,
            status_label=status,
            missing_parts=missing,
            part_results=session.part_results,
            solver_status=session.question_solver_status,
            timestamp=current_timestamp(),
        )
    )

    return GradeOutcome(
        status_label=status,
        next_action=action,
        decision_reason=reason,
        is_correct=is_correct,
        is_complete=is_complete,
        missing_parts=missing,
        uncertain_parts=uncertain,
        errors=errors,
        part_results=session.part_results,
        review_note=session.review_note,
        help_added=help_added,
        conflict=conflict,
        solver_status=session.question_solver_status,
    )


def _build_reason(
    session: LearningSession,
    question: dict,
    *,
    status: str,
    action: str,
    errors: list[dict],
    missing: list[str],
    uncertain: list[str],
    grade: dict,
    solver_verified: bool,
) -> str:
    if status == STATUS_REVIEW:
        return "有步骤无法核实或批改输出冲突；请补充说明或重新核验，本轮不授予验证。"
    if status == STATUS_REVISE:
        issues = "；".join(
            str(error.get("issue") or error.get("reason") or "")[:80] for error in errors[:3]
        )
        hint = str(grade.get("hint_or_followup") or "").strip()
        text = f"先修正明确错误：{issues}。"
        if missing:
            labels = "、".join(_part_label(question, pid) for pid in missing)
            text += f" 同时要补答 {labels}。"
        if hint:
            text += f" 最小提示：{hint}"
        return text
    if status == STATUS_MISSING:
        labels = "、".join(_part_label(question, pid) for pid in missing)
        return f"还缺 {labels} 的答案；请补充完整后再提交，本轮不会被记为独立掌握。"
    if status == STATUS_AFTER_HINT:
        if action == ACTION_FINISH:
            return "两轮微练都使用了帮助；本轮结束，相关能力保留为未验证。"
        return "本题在获得帮助后改对；下一题换新条件，只检查仍未验证的步骤。"
    if solver_verified:
        return "本题在 0 提示下独立答对；已通过可信复核的能力记为已验证。"
    return "本题答对，但题型没有可信求解器，不能作为数值验证记录。"


def ability_snapshot(session: LearningSession) -> dict:
    items: list[dict] = []
    buckets: dict[str, list[dict]] = {
        "model_correct": [],
        "new_question": [],
        "first_independent": [],
        "after_help": [],
        "pending": [],
    }
    covered = set(session.current_question_abilities)
    evidence_count = 0
    for ability_id in _session_abilities(session):
        records = session.ability_evidence.get(ability_id, [])
        status = session.ability_status.get(ability_id, "pending")
        bucket = ABILITY_BUCKETS.get(status, "pending")
        latest = records[-1] if records else None
        item = {
            "ability_id": ability_id,
            "name": ability_name(ability_id),
            "status": status,
            "status_label": ABILITY_STATUS_LABELS.get(status, status),
            "bucket": bucket,
            "bucket_label": BUCKET_LABELS.get(bucket, "待验证"),
            "covered": ability_id in covered,
            "evidence_count": len(records),
            "latest": latest,
        }
        items.append(item)
        buckets[bucket].append(item)
        if any(record.status != "pending" for record in records):
            evidence_count += 1
    return {
        "items": items,
        "buckets": buckets,
        "verified_abilities": [item for item in items if item["status"] in VERIFIED_ABILITY_STATUSES],
        "unverified_abilities": [item for item in items if item["status"] not in VERIFIED_ABILITY_STATUSES],
        "covered_count": len(covered),
        "evidence_count": evidence_count,
    }


def evidence_snapshot(session: LearningSession) -> dict:
    if session.next_action:
        next_label = ACTION_LABELS.get(session.next_action, "等待作答")
    elif session.stage == "micro":
        if session.micro_round >= MAX_MICRO_ROUNDS:
            next_label = "两轮已用完，本题仅作练习"
        else:
            next_label = "完成本题后换新题验证"
    elif session.stage == "practice":
        next_label = "等待作答"
    else:
        next_label = "本轮结束"
    abilities = ability_snapshot(session)
    return {
        "topic": session.topic.get("title", "未选择"),
        "hints_used": session.hints_used,
        "total_hints_used": session.total_hints_used,
        "error_tags": list(session.error_tags),
        "verification_status": session.verification_status,
        "status_label": session.status_label,
        "next_action": session.next_action,
        "next_action_label": next_label,
        "decision_reason": session.decision_reason,
        "verified": session.verified,
        "weak_point_verified": session.weak_point_verified,
        "stage": session.stage,
        "round": session.micro_round,
        "missing_parts": list(session.missing_parts),
        "uncertain_parts": list(session.uncertain_parts),
        "solution_revealed": session.solution_revealed,
        "abilities": abilities,
        "help_events": list(session.help_events),
        "previous_round": session.previous_round,
        "migration": session.migration,
    }


def begin_migration_round(
    session: LearningSession,
    question: dict,
    solver_status: str,
) -> LearningSession:
    """独立答对后主动挑战迁移题；保留上一轮摘要与已见题，不继承旧证据。"""
    previous = {
        "status_label": session.status_label,
        "verification_status": session.verification_status,
        "hints_used": session.total_hints_used,
        "ability_status": dict(session.ability_status),
        "error_tags": list(session.error_tags),
        "attempts": len(session.attempts),
    }
    fresh = LearningSession(
        topic=session.topic,
        seen_questions=list(session.seen_questions),
        previous_round=previous,
        migration=True,
    )
    start_question(fresh, "practice", question, solver_status)
    return fresh
