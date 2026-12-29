"""在真实 Streamlit 组件中验证视觉辅助、帮助计数、存档及课程切换，全程离线。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from apptest_v08 import open_course
from finalmate import library, progress, visuals
from finalmate.solvers import solve
from finalmate.state_machine import new_session, start_question
from selftest import TOPIC, PRACTICE


def ok(app):
    assert not app.exception, [exc.value for exc in app.exception]
    assert not app.error, [exc.value for exc in app.error]


def run():
    app = open_course()
    topic = dict(TOPIC, id="slides", title="再订货点",
                 evidence_refs=[dict(doc_id="slides", role="slides", pages=[2])])
    app.session_state["fm_doc_topics"] = {"slides": [topic]}
    app.session_state["fm_topics"] = [topic]
    app.session_state["fm_explanation"] = "对照资料理解库存变化"
    app.session_state["fm_session"] = new_session(topic)
    app.session_state["fm_topic"] = topic
    app.run()
    ok(app)
    with patch.object(visuals.Provider, "request") as call:
        app.segmented_control[0].set_value("对照原图").run()
        ok(app)
        page = next(s for s in app.selectbox if s.label == "原页")
        assert page.value == 2
        next(s for s in app.selectbox if s.label == "放大原图或公式").select("自定义选区").run()
        ok(app)
        next(s for s in app.slider if s.label == "水平范围（%）").set_value((20, 80)).run()
        app.checkbox(key="use_vision").check().run()
        ok(app)
        call.assert_not_called()
        call.return_value = {"choices": [{"message": {"content": "123456"}, "finish_reason": "stop"}]}
        with patch("finalmate.visuals.randbelow", return_value=23456):
            app.button(key="check_vision").click().run()
        ok(app)
        assert app.session_state["vision_check_result"][0]
        assert not app.session_state["fm_visual_notes"]
        app.text_input(key="vision_model").set_value("new-model").run()
        assert "vision_check_result" not in app.session_state
        call.assert_called_once()
        call.reset_mock()
        app.checkbox(key="use_image").check().run()
        app.checkbox(key="image_explicit").uncheck().run()
        call.assert_not_called()
        call.return_value = {"data": [{"url": "https://example.invalid/signed"}]}
        app.button(key="check_image").click().run()
        ok(app)
        call.assert_called_once()
        assert "response_format" not in call.call_args.kwargs
        assert any("图片 URL" in e.value for e in app.warning)
        assert app.session_state["fm_last_illustration"] is None
        app.checkbox(key="image_explicit").check().run()
        assert "image_check_result" not in app.session_state
        next(s for s in app.selectbox if s.label == "读图任务").select("核对公式").run()
        assert any("不参与判分" in e.value for e in app.warning)
        call.assert_called_once()
        call.reset_mock()
        call.return_value = {"choices": [{"message": {"content": "模拟解读"}, "finish_reason": "stop"}]}
        next(b for b in app.button if b.label == "发送当前选区并解读").click().run()
        ok(app)
        call.assert_called_once()
        assert "模拟解读" in [e.value for e in app.text]
        app.segmented_control[0].set_value("交互图示").run()
        ok(app)
        assert any(s.label == "本地图示" for s in app.selectbox)
        assert app.session_state["fm_session"].hints_used == 0
    session = app.session_state["fm_session"]
    start_question(session, "practice", PRACTICE, "verified")
    app.session_state["fm_practice"] = PRACTICE
    app.session_state["fm_practice_solver"] = solve(PRACTICE)
    app.run()
    ok(app)
    assert not any(s.label == "图文辅助" for s in app.segmented_control)
    app.button(key="visual_hint_practice").click().run()
    ok(app)
    app.text_area[0].set_value("独立草稿").run()
    assert session.total_hints_used == 1
    assert session.help_events[-1].source == "visual_hint"
    app.button(key="save_progress").click().run()
    app.text_area[0].set_value("二版草稿").run()
    app.button(key="save_progress").click().run()
    app.button(key="restore_previous").click().run()
    ok(app)
    assert app.text_area[0].value == "独立草稿"
    assert app.session_state["fm_session"].total_hints_used == 1
    app.text_input(key="new_course_name").set_value("课程 A")
    app.checkbox(key="new_course_consent").check()
    next(b for b in app.button if b.label == "保存为新课程").click().run()
    ok(app)
    cid = app.session_state["lib_id"]
    assert library.catalog()[cid]["meta"]["name"] == "课程 A"
    app.button(key="lib_exit").click().run()
    ok(app)
    assert not app.session_state["fm_topic"] and not app.session_state["fm_workspace"]
    app.text_input(key="new_course_name").set_value("课程 B")
    app.checkbox(key="new_course_consent").check()
    next(b for b in app.button if b.label == "保存为新课程").click().run()
    ok(app)
    assert len(library.catalog()) == 2
    app.button(key="lib_overview").click().run()
    app.button(key="lib_schedule").click().run()
    ok(app)
    assert len(library.daily_plan()["tasks"]) == 2
    app.button(key="lib_done_1").click().run()
    assert library.daily_plan()["tasks"][1]["done"]
    app.button(key="lib_begin_0").click().run()
    ok(app)
    assert app.session_state["lib_id"] == cid
    assert app.text_area[0].value == "独立草稿"
    assert app.session_state["fm_session"].total_hints_used == 1
    print("原图选区、读图、交互图示、帮助计数、回滚和跨课计划页面验收通过。")


if __name__ == "__main__":
    with TemporaryDirectory() as folder, patch.dict("os.environ", FINALMATE_DB_PATH=str(Path(folder) / "test.sqlite3")):
        run()
