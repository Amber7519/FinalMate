"""课程内的学习进度、错题与可选本地存档。此模块不依赖 Streamlit。"""
from __future__ import annotations

from contextlib import closing
from dataclasses import asdict
from datetime import date, timedelta
from hashlib import sha256
import json
import os
from uuid import uuid4
from pathlib import Path
import sqlite3

from .config import PROJECT_ROOT
from .solvers.base import VerificationResult
from .state_machine import (
    ACTION_LABELS, ACTION_MICRO, STATUS_AFTER_HINT, STATUS_INDEPENDENT,
    STATUS_REVIEW, AbilityEvidence, AttemptRecord, GradeOutcome, HelpEvent, LearningSession,
)

DB_PATH = PROJECT_ROOT / ".finalmate" / "progress.sqlite3"
# 不保存连接配置、上传文件、渲染缓存、异常消息或其他插件的会话字段。
ROUND_FIELDS = (
    "session", "explanation", "followups", "practice", "practice_solver", "practice_attempts",
    "grade_practice", "outcome_practice", "micro", "micro_solver", "micro_attempts",
    "grade_micro", "outcome_micro", "micro_plan", "micro_reason", "hint_text", "hint_level",
    "hints_for_question", "question_followups", "draft", "language_choice", "demo_enabled",
)


def topic_key(topic):
    # 模型重用编号时，不能让不同内容或不同来源共用作答。
    refs = sorted((r["doc_id"], r["role"], sorted(r["pages"])) for r in topic.get("evidence_refs", []))
    identity = [topic.get(k) for k in ("id", "profile", "title", "canonical_concept")]
    if not refs:
        identity.append(topic.get("source_doc_ids", []))
    return sha256(json.dumps([identity, refs]).encode()).hexdigest()


def course_key(entries):
    bindings = []
    for entry in entries:
        if not entry.source_digest:
            entry.source_digest = sha256(entry.pdf.data).hexdigest()
        binding = (entry.is_sample, entry.name, entry.role, entry.source_digest)
        if entry.kind and entry.kind != entry.role:
            binding += (entry.kind,)
        bindings.append(binding)
    return sha256(json.dumps(bindings).encode()).hexdigest()


def record(journal, session, question, answer, outcome, today=None):
    """只在提交成功时更新，页面刷新不改变日期、计数和证据。"""
    today = today or date.today()
    item = journal.setdefault(topic_key(session.topic), {"mistakes": [], "streak": 0})
    item["last"] = outcome.status_label
    item["date"] = today.isoformat()
    item["hints"] = session.total_hints_used
    item["verification"] = session.verification_status
    item["tags"] = session.error_tags[:]
    if outcome.status_label == STATUS_REVIEW:
        return
    qid = session.question_id
    mistakes = item["mistakes"]
    error = next((m for m in mistakes if m["qid"] == qid), None)
    if outcome.errors:
        if not error:
            error = {"qid": qid, "kind": session.attempts[-1].kind, "question": question, "first": answer, "issues": [],
                     "correction": "", "evidence": {}, "date": item["date"]}
            mistakes.append(error)
        for issue in outcome.errors:
            if issue not in error["issues"]:
                error["issues"].append(issue)
        item["streak"] = 0
        item["due"] = today.isoformat()
    if error:
        error["hints"] = session.hints_used
        if outcome.is_correct:
            error["correction"] = answer
    if outcome.status_label == STATUS_INDEPENDENT:
        for previous in mistakes:
            # 同一个通用能力可能对应多种不同错因，只关联本次实际针对的题。
            if previous["qid"] == qid or previous["qid"] not in question.get("_review_ids", []):
                continue
            for issue in previous["issues"]:
                ability = issue.get("ability_id")
                evidence = session.ability_evidence.get(ability, [])
                if evidence and evidence[-1].question_id == qid and evidence[-1].status in {
                    "independent", "verified", "model_correct"
                }:
                    previous["evidence"][ability] = evidence[-1].status
    if session.stage == "done":
        # 同一天重复做题不跨越多个间隔。已见题重做不能延长间隔。
        if outcome.status_label == STATUS_INDEPENDENT:
            if item.get("last_pass") != item["date"] or not item["streak"]:
                item["streak"] = min(3, item["streak"] + 1)
            item["last_pass"] = item["date"]
        else:
            item["streak"] = 0
        days = (1, 1, 3, 7)[item["streak"]]
        item["due"] = (today + timedelta(days=days)).isoformat()


def describe(topic, workspace, journal, today=None):
    """返回可直接展示的进度行和可解释的排序优先级。"""
    key = topic_key(topic)
    session = workspace.get(key, {}).get("session")
    item = journal.get(key, {})
    active = session and session.question_id and session.stage != "done"
    due = item.get("due", "")
    if active and session.next_action and session.next_action != ACTION_MICRO:
        rank, reason = 0, ACTION_LABELS[session.next_action]
    elif active and (session.stage == "micro" or session.next_action == ACTION_MICRO):
        rank, reason = 1, "用新题检查上次需要帮助的步骤"
    elif active:
        rank, reason = 2, "继续未完成的作答"
    elif due and due <= (today or date.today()).isoformat():
        rank, reason = 3, "已到复习日，换题再练"
    elif not item:
        rank, reason = 4, "尚无作答记录，先学习这个考点"
    elif item.get("last") == STATUS_AFTER_HINT:
        rank, reason = 5, "提示后改对，建议换题验证"
    else:
        rank, reason = 6, "可挑战迁移题或等到复习日"
    status = session.status_label if active else item.get("last", "未开始")
    if active and not session.last_grade:
        status = "微练中" if session.stage == "micro" else "作答中"
    if status == STATUS_INDEPENDENT:
        status = item.get("verification", status)
    return rank, {
        "考点": topic["title"], "进度": status, "本轮帮助": session.total_hints_used if active else item.get("hints", 0),
        "最近错因": "、".join(session.error_tags if active else item.get("tags", [])) or "—",
        "复习日期": due or "—", "建议": reason,
    }


def _restore_round(data):
    # 逐字段恢复白名单类型，不从存档加载可执行对象。
    raw = data["session"]
    raw["attempts"] = [AttemptRecord(**a) for a in raw["attempts"]]
    raw["help_events"] = [HelpEvent(**e) for e in raw["help_events"]]
    raw["ability_evidence"] = {
        key: [AbilityEvidence(**e) for e in items] for key, items in raw["ability_evidence"].items()
    }
    data["session"] = LearningSession(**raw)
    for kind in ("practice", "micro"):
        for key, cls in ((kind + "_solver", VerificationResult), ("outcome_" + kind, GradeOutcome)):
            if data.get(key):
                data[key] = cls(**data[key])
    return {key: data[key] for key in ROUND_FIELDS if key in data}


def encode(entries, doc_topics, log, selected, workspace, journal):
    return json.dumps({
        "version": 1, "ids": [e.doc_id for e in entries],
        "doc_topics": doc_topics, "log": log, "selected": selected,
        "workspace": {k: {f: v[f] for f in ROUND_FIELDS if f in v} for k, v in workspace.items()},
        "journal": journal,
    }, ensure_ascii=False, default=asdict)


def database_path(path=None):
    configured = os.environ.get("FINALMATE_DB_PATH", "").strip()
    return Path(path or configured or DB_PATH).expanduser().resolve()


class InvalidArchive(ValueError):
    """损坏或版本不兼容的记录已原样备份。"""


def backup_invalid(raw, path, reason):
    folder = database_path(path).parent / "backups"
    backup = folder / f"progress-{uuid4().hex}.json"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with backup.open("xb") as stream:
            stream.write(raw if isinstance(raw, bytes) else str(raw).encode("utf-8"))
    except OSError as exc:
        raise ValueError(f"{reason}，备份失败，原存档仍保留。请检查备份目录权限。") from exc
    raise InvalidArchive(f"{reason}，原始记录已备份到 {backup}。可恢复上一版或重新提炼。")


def decode(raw, path, count=None):
    try:
        data = json.loads(raw)
        if type(data.get("version")) is not int or data["version"] != 1:
            raise ValueError("版本不兼容")
        ids = data["ids"]
        if (not isinstance(ids, list) or not all(isinstance(k, str) for k in ids)
                or len(set(ids)) != len(ids) or (count is not None and count != len(ids))):
            raise ValueError("文件列表不匹配")
        if (not isinstance(data["log"], list) or not isinstance(data["journal"], dict)
                or not isinstance(data["doc_topics"], dict)
                or not all(isinstance(v, list) and all(isinstance(t, dict) and t.get("id")
                           and t.get("title") for t in v) for v in data["doc_topics"].values())
                or not all(isinstance(v, dict) and isinstance(v.get("mistakes", []), list)
                           for v in data["journal"].values())
                or not isinstance(data["selected"], (str, type(None)))):
            raise ValueError("内容不完整")
        for item in data["journal"].values():
            for mistake in item.get("mistakes", []):
                if (not isinstance(mistake["question"], dict) or not isinstance(mistake["issues"], list)
                        or not isinstance(mistake["evidence"], dict)
                        or not all(isinstance(i, dict) for i in mistake["issues"])):
                    raise ValueError("错题记录不完整")
        data["workspace"] = {k: _restore_round(v) for k, v in data["workspace"].items()}
        for restored in data["workspace"].values():
            session = restored["session"]
            if (not isinstance(session.topic, dict) or not session.topic.get("id")
                    or session.next_action and session.next_action not in ACTION_LABELS):
                raise ValueError("作答记录不完整")
        return data
    except (TypeError, ValueError, KeyError, AttributeError, RecursionError) as exc:
        reason = "存档版本不兼容" if str(exc) == "版本不兼容" else "存档损坏或文件列表不匹配"
        backup_invalid(raw, path, reason)


def save(entries, doc_topics, log, selected, workspace, journal, path=None):
    payload = encode(entries, doc_topics, log, selected, workspace, journal)
    path = database_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    key = course_key(entries)
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS courses (course TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS previous_courses (course TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        old = db.execute("SELECT payload FROM courses WHERE course=?", (key,)).fetchone()
        if old:
            if old[0] == payload:
                return
            try:
                decode(old[0], path, len(entries))
            except InvalidArchive:
                # 仅允许在原文备份成功后替换坏档，保留上一次可读的快照。
                pass
            else:
                db.execute("INSERT OR REPLACE INTO previous_courses VALUES (?,?)", (key, old[0]))
        db.execute("INSERT OR REPLACE INTO courses VALUES (?,?)", (key, payload))


def load(entries, path=None, *, previous=False):
    path = database_path(path)
    if not path.is_file():
        return None
    table = "previous_courses" if previous else "courses"
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            return None
        row = db.execute(f"SELECT payload FROM {table} WHERE course=?", (course_key(entries),)).fetchone()
    return decode(row[0], path, len(entries)) if row else None
