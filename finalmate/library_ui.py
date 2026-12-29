"""课程切换与本机复习日程。只读取当前参与者数据库中的索引。"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, time, timedelta
import sqlite3

import streamlit as st

from . import library

ERRORS = (OSError, ValueError, TypeError, KeyError, sqlite3.Error)


def checkpoint(entries, meta=None, *, create=False):
    state = st.session_state
    cid = state.get("lib_id")
    if not cid and not create:
        return True
    try:
        info = meta or state.lib_meta
        cid, version = library.save(
            info, entries, state.fm_topics, state.fm_doc_topics, state.fm_merge_log,
            (state.fm_topic or {}).get("id"), state.fm_workspace, state.fm_journal,
            course_id=None if create else cid, revision=0 if create else state.lib_revision,
        )
    except ERRORS as exc:
        state.lib_problem = str(exc)
        return False
    state.lib_id, state.lib_revision, state.lib_meta = cid, version, info
    state.lib_problem = ""
    return True


def _open(cid, topic=None, previous=False):
    st.session_state.lib_pending = (cid, topic, previous)
    st.session_state.lib_dashboard = False
    st.rerun()


def _form(current, entries, *, create):
    prefix = "new_course_" if create else "edit_" + st.session_state.lib_id
    with st.form(prefix + "form", clear_on_submit=create):
        name = st.text_input("课程名称", value=current.get("name", ""), key=prefix + "name", max_chars=80)
        code = st.text_input("课程代码（可选）", value=current.get("code", ""), key=prefix + "code", max_chars=30)
        exam = st.date_input("考试日期（可选）", value=date.fromisoformat(current["exam"]) if current.get("exam") else None,
                             key=prefix + "exam")
        importance = st.slider("重要程度", 1, 5, current.get("importance", 3), key=prefix + "weight")
        goal = st.text_input("复习目标或范围", value=current.get("goal", ""), max_chars=300, key=prefix + "goal")
        consent = not create or st.checkbox("同意在本机未加密保存这门课的 PDF、后续新增资料和学习记录",
                                           key=prefix + "consent")
        if st.form_submit_button("保存为新课程" if create else "更新课程信息"):
            if not consent:
                st.warning("课程库需保留本地副本。仅存学习记录可使用下方手动存档。")
                return
            meta = library.metadata(name, code, exam, importance, goal)
            if checkpoint(entries, meta, create=create):
                st.rerun()
            st.error(st.session_state.lib_problem)


def course_tools(entries):
    state = st.session_state
    cid = state.get("lib_id")
    if cid:
        st.markdown("**当前课程**　" + state.lib_meta["name"])
        st.caption("已启用本地自动保存 · " + (state.lib_meta["goal"] or "可在课程库补充复习目标"))
    if state.get("lib_problem"):
        st.error("本机记录未保存。" + state.lib_problem)
    with st.expander("课程库与今日计划", expanded=bool(state.get("lib_dashboard"))):
        st.caption("仅限单人本机。普通模式不会自动存档。课程库会保存 PDF（含 PPT 转换件），保留最近两版，不保存模型配置。")
        try:
            catalog = library.catalog()
            if catalog:
                choice = st.selectbox("已保存课程", list(catalog),
                                      format_func=lambda k: " ".join([catalog[k]["meta"]["code"],
                                                     catalog[k]["meta"]["name"], "·", k[:6]]),
                                      key="lib_choice")
                confirm = True
                if entries and (not cid or state.get("lib_problem")) and not state.get("lib_dashboard"):
                    confirm = st.checkbox("允许切换时放弃当前未保存的内容", key="lib_discard")
                if st.button("打开所选课程", disabled=not confirm, key="lib_load"):
                    _open(choice)
                if st.button("用所选课程的上一版恢复", disabled=not confirm, key="lib_previous"):
                    _open(choice, previous=True)
                if st.button("返回复习" if state.get("lib_dashboard") else "查看今日计划与跨课错题",
                             disabled=not confirm, key="lib_overview"):
                    state.lib_dashboard = not state.get("lib_dashboard")
                    st.rerun()
            if cid:
                if st.button("退出课程并返回空白工作区", key="lib_exit", disabled=bool(state.get("lib_problem"))):
                    _open(None)
                st.write("编辑当前课程")
                _form(state.lib_meta, entries, create=False)
            st.write("将当前工作区另存为一门课" if entries else "创建空白课程")
            _form({}, entries, create=True)
        except ERRORS as exc:
            st.error(f"课程库暂不可用。{exc}")


def _notebook(catalog, names):
    st.subheader("跨课错题")
    chosen = st.multiselect("筛选课程（留空查看全部）", list(names), format_func=names.get, key="lib_filter")
    statuses = st.multiselect("订正状态", ["待订正", "已订正", "新题通过"], key="lib_status")
    search = st.text_input("检索考点或错因", key="lib_search").strip().casefold()
    since = st.date_input("从哪天开始（可选）", value=None, key="lib_since")
    rows, common = [], Counter()
    for cid in chosen or names:
        for topic in catalog[cid]["rows"]:
            for mistake in topic["mistakes"]:
                if statuses and mistake["status"] not in statuses:
                    continue
                if since and mistake["date"] < since.isoformat():
                    continue
                if search not in (topic["title"] + " ".join(mistake["errors"])).casefold():
                    continue
                common.update(mistake["errors"])
                rows.append((cid, topic, mistake))
    if not rows:
        st.caption("当前筛选条件下没有错题。")
        return
    st.caption("按错题计次，相同文字只提示可能的共性。能力证据始终留在原课程。")
    st.write(" · ".join(f"{error} × {count}" for error, count in common.most_common(5)))
    st.dataframe([{"课程": names[cid], "考点": topic["title"], "日期": m["date"], "状态": m["status"],
                   "错因": "、".join(m["errors"])} for cid, topic, m in rows], hide_index=True)
    target = st.selectbox("回到原课程查看", list(range(len(rows))),
                          format_func=lambda i: f"{names[rows[i][0]]} · {rows[i][1]['title']} · {rows[i][2]['date']}")
    if st.button("进入对应考点", key="lib_review"):
        _open(rows[target][0], rows[target][1]["id"])


def dashboard():
    st.subheader("今日复习")
    catalog = library.catalog()
    ranked = library.priorities(catalog)
    if not ranked:
        st.info("先将课程保存到课程库。")
        return
    names = {cid: f"{doc['meta']['name']} · {cid[:6]}" for cid, doc in catalog.items()}
    st.dataframe([{"课程": names[r["id"]], "距考试（天）": r["days"], "考点": r["total"],
                   "未作答": r["new"], "需巩固": r["weak"], "已到期": r["due"],
                   "最近独立答对": r["passed"], "建议": r["reason"], "优先分": r["score"]}
                  for r in ranked], hide_index=True, width="stretch")
    st.caption("优先分按考试临近程度 30%、需巩固 25%、未作答 20%、到期 15%、重要程度 10% 加权。"
               "考试在 30 天内逐日加分，已过期的课程不排入计划。独立答对含模型评估通过。")
    budget = st.number_input("可用分钟（含课间休息）", 5, 720, 90, step=5, key="lib_budget")
    start = st.time_input("开始时间", value=time(9), key="lib_start")
    skip = st.multiselect("今日跳过", list(names), format_func=names.get, key="lib_skip")
    pinned = st.multiselect("优先安排（最多三门）", [k for k in names if k not in skip],
                            format_func=names.get, max_selections=3, key="lib_pin")
    plan = library.daily_plan()
    if st.button("生成今日计划" if not plan else "重新排程并重置今日完成标记", key="lib_schedule"):
        tasks = library.schedule(ranked, budget, skip=skip, pinned=pinned)
        if not tasks:
            st.warning("没有可安排的课程。")
        else:
            plan = library.daily_plan({"start": start.isoformat(), "budget": budget, "tasks": tasks})
    if plan:
        cursor = datetime.combine(date.today(), time.fromisoformat(plan["start"]))
        tasks = plan["tasks"]
        left = sum(t["minutes"] for t in tasks if not t["done"])
        st.write(f"剩余学习 {left} 分钟 · 课间休息 5 分钟 · 总预算 {plan['budget']} 分钟")
        for i, task in enumerate(tasks):
            finish = cursor + timedelta(minutes=task["minutes"])
            cid = task["id"]
            st.write(f"{cursor:%H:%M} – {finish:%H:%M}　{names[cid]} · {task['title']} · {task['reason']}")
            cursor = finish + timedelta(minutes=5)
            a, b = st.columns(2)
            if a.button("开始复习", key=f"lib_begin_{i}"):
                _open(cid, task["topic"])
            if b.button("撤销完成" if task["done"] else "标为完成", key=f"lib_done_{i}"):
                task["done"] = not task["done"]
                library.daily_plan(plan)
                st.rerun()
        if len(tasks) > 1:
            with st.expander("手动调整学习时间"):
                st.caption("反复出错时可将其他课程的时间调给当前课程，保持总时长不变。")
                with st.form("lib_times"):
                    changes = [st.number_input(names[t["id"]], 1, plan["budget"], t["minutes"],
                                               key=f"lib_minutes_{t['id']}_{t['minutes']}") for t in tasks]
                    if st.form_submit_button("保存调整"):
                        if sum(changes) + 5*(len(tasks)-1) != plan["budget"]:
                            st.warning("调整后学习和休息时间的总和须与计划预算相等。")
                        else:
                            for task, minutes in zip(tasks, changes):
                                task["minutes"] = minutes
                            library.daily_plan(plan)
                            st.rerun()
    _notebook(catalog, names)
