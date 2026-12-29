"""两次独立启动的存取、切题、手动合并和草稿恢复，全程不调用外部模型。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from finalmate import corpus, progress
from finalmate.solvers import solve
from finalmate.state_machine import new_session, start_question
from selftest import load_docs, TOPIC, PRACTICE


def open_course():
    docs = load_docs()
    entries = [corpus.make_document(docs[role], doc_id=role, role=role)
               for role in ("slides", "homework")]
    app = AppTest.from_file("app.py", default_timeout=45).run()
    app.session_state["fm_batch_docs"] = entries
    app.session_state["fm_docs"] = corpus.documents_map(entries)
    app.run()
    assert not app.exception
    return app


def run():
    topics = [dict(TOPIC, id=k, title=title, title_en=title,
                   evidence_refs=[dict(doc_id=k, role=k, pages=[1])])
              for k, title in (("slides", "再订货点"), ("homework", "库存控制"))]
    a = open_course()
    a.session_state["fm_doc_topics"] = {t["id"]: [t] for t in topics}
    a.session_state["fm_topics"] = topics
    session = new_session(topics[0])
    start_question(session, "practice", PRACTICE, "verified")
    a.session_state["fm_session"] = session
    a.session_state["fm_topic"] = topics[0]
    a.session_state["fm_practice"] = PRACTICE
    a.session_state["fm_practice_solver"] = solve(PRACTICE)
    a.run()
    a.text_area[0].set_value("第一次草稿").run()
    a.button(key="save_progress").click().run()
    assert not a.exception and progress.DB_PATH.is_file()
    b = open_course()
    b.button(key="restore_progress").click().run()
    assert not b.exception and not b.error, [x.value for x in b.error]
    assert b.text_area[0].value == "第一次草稿"
    assert not b.json
    b.multiselect(key="merge_selection").set_value(["slides", "homework"]).run()
    b.button(key="manual_merge").click().run()
    assert not b.exception and len(b.session_state["fm_topics"]) == 1
    merged = b.session_state["fm_topics"][0]
    assert merged["merged"] and len(merged["evidence_refs"]) == 2
    b.button(key="split_" + merged["id"]).click().run()
    assert not b.exception and len(b.session_state["fm_topics"]) == 2
    assert b.text_area[0].value == "第一次草稿"
    print("v0.8 页面存档、草稿、复核值隔离、合并和拆分检查通过。")


if __name__ == "__main__":
    with TemporaryDirectory() as folder, patch.object(progress, "DB_PATH", Path(folder) / "test.sqlite3"), \
            patch.dict("os.environ", FINALMATE_DB_PATH=""):
        run()
