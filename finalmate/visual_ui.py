"""原页、示意图与作答帮助的界面。外部请求只由明确的发送按钮触发。"""
from __future__ import annotations

import streamlit as st

from . import charts, corpus, progress, visuals
from .state_machine import register_help


def settings():
    with st.expander("读图与 AI 插图"):
        st.caption("本地原页和交互图无需配置。外部服务单独设置，不沿用文字模型密钥。"
                   "请仅发送有权分享的图片与文字，可能产生费用。")
        for name, label in (("vision", "读图"), ("image", "插图")):
            clear = {"on_change": _clear_check, "args": (name,)}
            if not st.checkbox("启用" + label + "服务", key="use_" + name, **clear):
                continue
            st.text_input(label + "接口根地址", placeholder="https://…/v1", key=name + "_base", **clear)
            st.text_input(label + "模型名", key=name + "_model", **clear)
            st.text_input(label + " API Key", type="password", key=name + "_key", **clear)
            if name == "vision":
                st.caption("自检会向 /chat/completions 发送一张随机数字图，使用 image_url 内嵌 Base64 PNG。")
            else:
                st.checkbox("显式指定返回格式 b64_json", value=True, key="image_explicit", **clear)
                st.caption("若接口默认返回 b64_json 且不接受 response_format，可取消勾选。"
                           "自检会向 /images/generations 请求一张几何示意图，可能按一张图计费。")
            st.caption("每次自检仅发送一次请求，不使用课程资料。")
            if st.button("测试" + label + "接口", key="check_" + name):
                with st.spinner("正在检查" + label + "服务…"):
                    _check_provider(name)
            result = st.session_state.get(name + "_check_result")
            if result:
                (st.success if result[0] else st.warning)(result[1])


def _clear_check(name):
    st.session_state.pop(name + "_check_result", None)


def _check_provider(name):
    provider = _provider(name)
    try:
        if name == "vision":
            visuals.check_vision(provider)
            message = "已准确读出测试图数字。公式准确性仍需对照原页核实。"
        else:
            visuals.illustrate(provider, "白底，一个蓝色圆形和一个绿色方形，无文字。",
                               explicit_format=st.session_state.image_explicit)
            message = "已收到并成功解码 b64_json 图片。"
        result = (True, message)
    except ValueError as exc:
        result = (False, str(exc))
    st.session_state[name + "_check_result"] = result


def _provider(name):
    state = st.session_state
    return visuals.Provider(*(state.get(name + "_" + k, "").strip() for k in ("base", "model", "key")))


def _ask(png, ref, prefix):
    state = st.session_state
    if not state.get("use_vision"):
        st.caption("需要识别公式或追问图中细节时，可在「模型设置」中配置读图服务。")
        return
    provider = _provider("vision")
    task = st.selectbox("读图任务", ["解释图表", "核对公式"], key=prefix + "_task")
    if task == "核对公式":
        st.warning("请对照上方原图逐项核对数字、小数点、正负号、上下标和单位。公式识别结果不参与判分。")
    history = [item for item in state.fm_visual_notes
               if item["ref"] == ref and item["task"] == task and item["provider"] == (provider.base, provider.model)]
    for item in history:
        st.caption(item["source"] + " · " + item["question"])
        # 避免模型返回 Markdown 链接或远程图片触发额外请求。
        st.text(item["answer"])
    question = st.text_input("想了解选区里的什么？", max_chars=1000, key=prefix + "_question")
    st.caption(f"发送到 {provider.base} · {provider.model}。仅发送上方图片、问题和本选区最近两轮同类追问。"
               "模型解读可能有误，不参与批改或能力验证。")
    if st.button("发送当前选区并解读", key=prefix + "_send"):
        try:
            query = question.strip() or task
            answer = visuals.ask_image(provider, png, query, task, history)
            state.fm_visual_notes = (state.fm_visual_notes + [
                {"ref": ref, "task": task, "source": "AI 解读 · " + provider.model,
                 "provider": (provider.base, provider.model), "question": query, "answer": answer}
            ])[-20:]
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))


def _source(entries, topic, key):
    docs = corpus.documents_map(entries)
    pages = {e.doc_id: corpus.evidence_pages(topic, e.doc_id, docs) for e in entries}
    available = [e for e in entries if e.page_count]
    if not available:
        st.info("没有可预览的原页。")
        return
    available.sort(key=lambda e: (e.role == "solutions", not pages[e.doc_id], e.role != "slides"))
    by_id = {e.doc_id: e for e in available}
    doc_id = st.selectbox("对照资料", list(by_id), key="vis_doc_" + key,
                          format_func=lambda k: corpus.KIND_LABELS[by_id[k].kind or by_id[k].role] + " · " + by_id[k].name)
    entry = by_id[doc_id]
    linked = pages[doc_id]
    prefix = "vis_" + key + "_" + doc_id
    all_pages = list(range(1, entry.page_count + 1))
    page = st.selectbox("原页", all_pages, index=(linked[0] - 1 if linked else 0),
                        format_func=lambda n: f"第 {n} 页" + (" · 考点引用" if n in linked else ""),
                        key=prefix + "_page")
    if page not in linked:
        st.caption("手动浏览页，未标为本考点出处。")
    prefix += "_" + str(page)
    try:
        regions = visuals.regions(entry.pdf.data, page)
    except Exception:
        regions = ()
        st.caption("自动定位不可用，可以手动框选。")
    choices = ["整页", "自定义选区"] + [f"{kind} {i}" for i, (_, kind) in enumerate(regions, 1)]
    region = st.selectbox("放大原图或公式", choices, key=prefix + "_region")
    box = visuals.FULL
    if region == "自定义选区":
        left, right = st.slider("水平范围（%）", 0, 100, (0, 100), key=prefix + "_x")
        top, bottom = st.slider("垂直范围（%）", 0, 100, (0, 100), key=prefix + "_y")
        box = (left, top, right, bottom)
    elif region != "整页":
        box = regions[choices.index(region) - 2][0]
    try:
        png = visuals.crop_png(entry.pdf.data, page, box, 150 if box == visuals.FULL else 250)
    except Exception:
        st.warning("无法渲染该选区，请调整范围或改看整页。")
        return
    caption = f"资料原图 · {entry.name} · PDF 第 {page} 页"
    if box != visuals.FULL:
        caption += f" · 左上至右下 {box}%"
    st.image(png, caption=caption, width="stretch")
    ref = f"{key}/{doc_id}/{page}/{box}"
    _ask(png, ref, prefix)


def _interactive(topic, key):
    suggested = charts.recommend(topic)
    options = list(charts.TEMPLATES)
    name = st.selectbox("本地图示", options, index=options.index(suggested), key="vis_template_" + key)
    st.caption("本地示例 · 参数可以调整，未从课件读取，不作为标准答案。")
    values = [st.slider(title, lo, hi, default, key=f"vis_param_{key}_{name}_{i}")
              for i, (title, lo, hi, default) in enumerate(charts.TEMPLATES[name])]
    svg, note = charts.chart(name, values)
    st.image(svg, width="stretch")
    st.write(note)


def _illustration(key):
    if not st.session_state.get("use_image"):
        st.info("先在「模型设置」中配置插图服务。定量关系和精确公式请用本地图示或课件原页核对。")
        return
    provider = _provider("image")
    description = st.text_input("用自己的话描述需要的示意图", max_chars=800, key="vis_prompt_" + key)
    st.caption(f"仅发送描述至 {provider.base} · {provider.model}。不会附带原页、题目或讲义。")
    if st.button("发送描述并生成插图", key="vis_generate_" + key):
        try:
            image = visuals.illustrate(provider, description, explicit_format=st.session_state.image_explicit)
            st.session_state.fm_last_illustration = (key, image, description, provider.model)
        except ValueError as exc:
            st.error(str(exc))
    last = st.session_state.get("fm_last_illustration")
    if last and last[0] == key:
        st.image(last[1], caption=f"AI 生成示意图 · {last[3]} · {last[2]}")
        st.caption("仅作直观辅助，可能存在细节错误。请以教师资料为准。")


def lesson(entries, topic=None, explanation=None):
    topic = topic or {}
    key = progress.course_key(entries)[:16] + progress.topic_key(topic)[:16]
    label = "仅文字"
    modes = [label, "对照原图", "交互图示", "AI 插图"]
    mode = st.segmented_control("图文辅助", modes, default=label, key="vis_mode_" + key)
    if not mode or mode == label:
        if explanation:
            with st.container(border=True):
                st.markdown(explanation)
        elif charts.recommend(topic) != "分析步骤":
            st.caption("可以先试试本地交互图示 · " + charts.recommend(topic))
        return
    if explanation:
        left, right = st.columns([1, 1])
        left.markdown(explanation)
    else:
        right = st.container()
    with right:
        if mode == "对照原图":
            _source(entries, topic, key)
        elif mode == "交互图示":
            _interactive(topic, key)
        else:
            _illustration(key)


def visual_hint(session, topic, question, kind):
    qid = question["question_id"]
    if session.question_id != qid or session.stage == "done" or session.solution_revealed:
        return
    current_events = session.help_events[-session.hints_used:] if session.hints_used else []
    shown = any(e.question_id == qid and e.source == "visual_hint" for e in current_events)
    if shown or st.button("查看思路图（计 1 次帮助）", key="visual_hint_" + kind):
        try:
            svg, note = charts.chart(charts.recommend(topic), hint=True)
            st.image(svg, width="stretch")
            st.caption("思路示意 · 不含本题数据。重复查看不再计数。")
            st.write(note)
        except Exception:
            st.warning("思路图暂不可用，未新增帮助次数。")
            return
        if not shown and register_help(session, qid, "visual_hint"):
            st.rerun()
