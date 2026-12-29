"""用户主动启用的本地课程库。独立课程编号、并发版本检查与两版可恢复记录。"""
from __future__ import annotations

from contextlib import closing
from datetime import date
from hashlib import sha256
import json
import sqlite3
from uuid import uuid4

from . import corpus, progress
from .pdf_utils import load_pdf_bytes
from .state_machine import STATUS_INDEPENDENT

ENTRY_FIELDS = ("doc_id", "name", "role", "role_confidence", "role_source", "role_confirmed",
                "is_sample", "status", "batched", "source_digest", "kind")


def metadata(name, code="", exam=None, importance=3, goal=""):
    if not name.strip() or not 1 <= importance <= 5:
        raise ValueError("请输入课程名称，并设置 1 至 5 的重要程度。")
    return {"name": name.strip(), "code": code.strip(), "exam": exam.isoformat() if exam else "",
            "importance": importance, "goal": goal.strip()}


def _index(topics, workspace, journal):
    rows = []
    for topic in topics or []:
        key = progress.topic_key(topic)
        item = journal.get(key, {})
        rank, row = progress.describe(topic, workspace, journal)
        mistakes = []
        for mistake in item.get("mistakes", []):
            abilities = {i.get("ability_id") for i in mistake["issues"]}
            checked = bool(abilities) and abilities.issubset(mistake["evidence"])
            mistakes.append({"date": mistake["date"], "status": "新题通过" if checked else
                             "已订正" if mistake["correction"] else "待订正",
                             "errors": sorted({i.get("issue") or "未归类" for i in mistake["issues"]})})
        rows.append({"title": topic["title"], "id": topic["id"], "rank": rank if rank < 3 else None,
                     "reason": row["建议"] if rank < 3 else "", "seen": bool(item), "due": item.get("due"),
                     "pass": item.get("last") == STATUS_INDEPENDENT, "mistakes": mistakes})
    return rows


def save(meta, entries, topics, doc_topics, log, selected, workspace, journal, *,
         course_id=None, revision=0, path=None):
    """只在明确同意本机留存资料后调用。版本冲突必须重新打开或另存。"""
    if any(not e.page_count or not e.pdf.data for e in entries):
        raise ValueError("请先移除加载失败的文件。")
    course_id = course_id or uuid4().hex
    path = progress.database_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    docs = []
    for entry in entries:
        # 文件字节不可变，连续重绘时复用摘要。更换字节对象后重新计算。
        if getattr(entry, "_indexed_pdf", None) is not entry.pdf.data:
            entry._indexed_pdf = entry.pdf.data
            entry._pdf_digest = sha256(entry.pdf.data).hexdigest()
        digest = entry._pdf_digest
        if not entry.source_digest:
            entry.source_digest = digest
        docs.append({**{k: getattr(entry, k) for k in ENTRY_FIELDS},
                     "pdf_key": entry.pdf.key, "pdf_name": entry.pdf.name, "digest": digest})
    info = json.dumps({"meta": meta, "rows": _index(topics, workspace, journal), "files": docs},
                      ensure_ascii=False)
    payload = progress.encode(entries, doc_topics, log, selected, workspace, journal)
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS fm_library (
                   id TEXT PRIMARY KEY, rev INTEGER, info TEXT, payload TEXT, old_info TEXT, old_payload TEXT)""")
        db.execute("""CREATE TABLE IF NOT EXISTS fm_files (
                   course TEXT, digest TEXT, data BLOB, PRIMARY KEY(course, digest))""")
        old = db.execute("SELECT rev, info, payload FROM fm_library WHERE id=?", (course_id,)).fetchone()
        if (old[0] if old else 0) != revision:
            raise ValueError("其他会话已修改此课程。请另存为新课程，或重新打开最新记录。")
        if old and old[1:] == (info, payload):
            return course_id, revision
        keep = {d["digest"] for d in docs}
        if old:
            keep.update(d["digest"] for d in json.loads(old[1])["files"])
        existing = {row[0] for row in db.execute("SELECT digest FROM fm_files WHERE course=?", (course_id,))}
        for entry, doc in zip(entries, docs):
            if doc["digest"] not in existing:
                db.execute("INSERT INTO fm_files VALUES (?,?,?)", (course_id, doc["digest"], entry.pdf.data))
                existing.add(doc["digest"])
        for digest in existing - keep:
            db.execute("DELETE FROM fm_files WHERE course=? AND digest=?", (course_id, digest))
        db.execute("INSERT OR REPLACE INTO fm_library VALUES (?,?,?,?,?,?)",
                   (course_id, revision + 1, info, payload, old[1] if old else None, old[2] if old else None))
    return course_id, revision + 1


def catalog(path=None):
    path = progress.database_path(path)
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fm_library'").fetchone():
            return {}
        return {cid: json.loads(info) for cid, info in db.execute("SELECT id, info FROM fm_library ORDER BY rowid DESC")}


def load(course_id, *, previous=False, path=None):
    path = progress.database_path(path)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN")
        row = db.execute("SELECT rev, info, payload, old_info, old_payload FROM fm_library WHERE id=?",
                         (course_id,)).fetchone()
        if not row or (previous and not row[3]):
            raise ValueError("没有对应的课程版本。")
        raw_info, raw = row[3:] if previous else row[1:3]
        info = json.loads(raw_info)
        state = progress.decode(raw, path, len(info["files"]))
        entries = []
        for fid, doc in zip(state["ids"], info["files"]):
            blob = db.execute("SELECT data FROM fm_files WHERE course=? AND digest=?",
                              (course_id, doc["digest"])).fetchone()
            if not blob or fid != doc["doc_id"] or sha256(blob[0]).hexdigest() != doc["digest"]:
                raise ValueError("课程文件缺失或内容不匹配。可尝试恢复上一版。")
            pdf = load_pdf_bytes(blob[0], doc["pdf_name"], doc["pdf_key"])
            entries.append(corpus.BatchDocument(pdf=pdf, **{k: doc[k] for k in ENTRY_FIELDS}))
    return row[0], info["meta"], entries, state


def priorities(catalog, today=None):
    """每日按当日日期重算，不在不同课程间复用作答证据。"""
    today = today or date.today()
    result = []
    for cid, info in catalog.items():
        meta, rows = info["meta"], info["rows"]
        days = (date.fromisoformat(meta["exam"]) - today).days if meta["exam"] else None
        n = len(rows)
        due = sum(bool(r["due"] and r["due"] <= today.isoformat()) for r in rows)
        new = sum(not r["seen"] for r in rows)
        weak = sum(r["seen"] and not r["pass"] for r in rows)
        urgent = max(0, 1 - max(0, days)/30) if days is not None else 0
        score = 30*urgent + (25*weak + 20*new + 15*due)/max(n, 1) + 2*meta["importance"]

        def key(r):
            if r["rank"] is not None:
                return r["rank"]
            if r["due"] and r["due"] <= today.isoformat():
                return 3
            return 4 if r["seen"] and not r["pass"] else 5 if not r["seen"] else 6

        focus = min(rows, key=lambda r: (key(r), r["due"] or ""), default=None)
        reason = "先提炼考点"
        if focus:
            reason = focus["reason"] or {3: "到期复习", 4: "换题验证", 5: "学习新考点", 6: "迁移练习"}[key(focus)]
        result.append({"id": cid, "name": meta["name"], "days": days, "score": round(score, 2),
                       "due": due, "weak": weak, "new": new, "total": n, "passed": n - weak - new,
                       "focus": focus, "reason": reason})
    return sorted(result, key=lambda r: -r["score"])


def schedule(ranked, minutes, *, skip=(), pinned=(), pause=5):
    """最多安排三门课，课间休息计入预算，计时精确到分钟。"""
    candidates = [r for r in ranked if r["id"] not in skip and (r["days"] is None or r["days"] >= 0)]
    candidates.sort(key=lambda r: r["id"] not in pinned)
    if not candidates or minutes < 1 or pause < 0:
        return []
    n = min(len(candidates), 3, max(1, (minutes + pause) // (15 + pause)))
    choices = candidates[:n]
    minimum = min(15, minutes)
    extra = minutes - pause * (n - 1) - n * minimum
    total = sum(r["score"] for r in choices)
    allocation = [minimum + int(extra * r["score"] / total) for r in choices]
    allocation[0] += minutes - sum(allocation) - pause*(n-1)
    return [dict(id=r["id"], minutes=m, topic=(r["focus"] or {}).get("id"),
                 title=(r["focus"] or {}).get("title", "导入并提炼资料"), reason=r["reason"], done=False)
            for r, m in zip(choices, allocation)]


def daily_plan(plan=None, *, today=None, path=None):
    path = progress.database_path(path)
    day = (today or date.today()).isoformat()
    if not path.exists() and plan is None:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS fm_daily (day TEXT PRIMARY KEY, plan TEXT)")
        if plan is not None:
            db.execute("INSERT OR REPLACE INTO fm_daily VALUES (?,?)", (day, json.dumps(plan)))
        row = db.execute("SELECT plan FROM fm_daily WHERE day=?", (day,)).fetchone()
        return json.loads(row[0]) if row else None
