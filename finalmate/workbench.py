"""工作台的静态界面。可执行脚本只从随应用发布的文件读取。"""
from base64 import b64encode
from contextlib import contextmanager
from html import escape
from pathlib import Path

import streamlit as st

STATIC = Path(__file__).with_name("web")
ICONS = {
    "upload": "M12 16V3m-5 5 5-5 5 5M4 14v5q0 2 2 2h12q2 0 2-2v-5",
    "topics": "M9 5h12M9 12h12M9 19h12M3 5h1M3 12h1M3 19h1",
    "preview": "M13 2H6a2 2 0 0 0-2 2v16q0 2 2 2h10M13 2v6h6l-6-6m6 6v2M10 16a4 4 0 1 0 8 0 4 4 0 1 0-8 0m7 3 4 3",
    "library": "M3 6q0-2 2-2h5l2.5 3H19q2 0 2 2v9q0 2-2 2H5q-2 0-2-2ZM3 10h18",
    "settings": "M4 7h4m4 0h8M4 17h8m4 0h4M8 7a2 2 0 1 0 4 0 2 2 0 1 0-4 0m4 10a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
    "example": "M12 7Q8 4 2 5v14q6-1 10 2 4-3 10-2V5q-6-1-10 2v14",
    "study": "m3 18 1-4L16 2l5 5-12 12-6 1zM13 5l5 5M12 21h9",
    "files": "M4 4h16v5H4zM4 14h16v6H4zM7 6.5h1M7 17h1",
    "reset": "M3 11a9 9 0 1 1 2 7M3 5v6h6",
    "grip": "M9 5h.1M15 5h.1M9 12h.1M15 12h.1M9 19h.1M15 19h.1",
    "fold": "m6 9 6 6 6-6",
}


def _svg_image(svg, css_name="fm-symbol"):
    # st.html 会清理内联 svg。使用内嵌的静态图片，不依赖图标字体或远程资源。
    payload = b64encode(svg.encode("utf-8")).decode("ascii")
    return f'<img alt="" aria-hidden="true" draggable="false" class="{css_name}" src="data:image/svg+xml;base64,{payload}">'


def icon(name):
    stroke = 3.5 if name == "grip" else 1.9
    color = "#2165ed" if name in ("library", "settings", "preview", "topics", "example", "upload", "study", "files") else "#617fa9"
    return _svg_image(f'<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'aria-hidden="true" stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="{ICONS[name]}"/></svg>')


CONNECTION_LABELS = {
    "missing": "未配置",
    "pending": "已配置未测试",
    "success": "连接成功",
    "failed": "连接失败",
}


def header(phase, message):
    st.html(STATIC / "workbench.css")
    logo = _svg_image("""<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40" viewBox="0 0 40 40" aria-hidden="true">
          <rect width="40" height="40" rx="12" fill="#2165ed"/>
          <path fill="#96c8ff" d="M21 15Q26 10 33 10V27Q26 27 21 31Z"/>
          <path fill="white" d="M19 15Q14 10 7 10V27Q14 27 19 31Z"/>
          <path fill="none" stroke="#fff" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"
                d="m22 21 3 3 6-8"/>
        </svg>""", "fm-logo")
    status = CONNECTION_LABELS[phase]
    hint = escape(message + " 点击打开文字模型设置。", quote=True)
    st.html(f"""
    <div class="fm-nav">
      <div class="fm-brand">
        {logo}
        <span>Final<span>Mate</span></span>
      </div>
      <div class="fm-nav-name">复习工作台</div>
      <button type="button" class="fm-status {phase}" title="{hint}" aria-live="polite"><i></i>{status}</button>
      <button type="button" class="fm-reset" aria-label="重置布局" title="恢复面板的默认位置并展开全部面板">{icon("reset")}<span>重置布局</span></button>
    </div>""")


def welcome():
    art = _svg_image((STATIC / "books.svg").read_text(encoding="utf-8"), "fm-books")
    st.html(f"""
    <div class="fm-welcome">
      <div class="fm-intro">
        <h1>开始今天的复习</h1>
        <p>从课程资料中提炼考点，通过针对性练习查漏补缺。</p>
      </div>
      {art}
    </div>""")


@contextmanager
def panel(name, title, *, count=None):
    """同一控件始终保留原生 Streamlit 实例，移动不触发模型或重新上传。"""
    number = f'<span class="fm-count">{int(count)}</span>' if count is not None else ""
    title = escape(title)
    with st.container(key=f"fm-panel-{name}", gap="small"):
        st.html(f"""
        <div class="fm-handle" data-panel="{name}">
          <span class="fm-icon">{icon(name)}</span>
          <span class="fm-panel-title">{title}</span>{number}
          <button type="button" class="fm-fold" aria-label="折叠或展开{title}" aria-expanded="true"
                  title="折叠或展开">{icon("fold")}</button>
          <button type="button" class="fm-grip" aria-label="移动{title}"
                  title="拖动面板，或按方向键移动" aria-keyshortcuts="ArrowUp ArrowDown ArrowLeft ArrowRight">{icon("grip")}</button>
        </div>""")
        with st.container(key=f"fm-content-{name}", gap="small"):
            yield


def layout():
    # 此处不拼接课程内容、模型结果或其他用户可控数据。
    st.html(f'<div class="fm-help">{icon("grip")}拖动面板标题调整位置，布局会保存在此浏览器</div>')
    js = (STATIC / "workbench.js").read_text(encoding="utf-8")
    st.html("<script>" + js + "</script>", unsafe_allow_javascript=True)
