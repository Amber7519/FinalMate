"""T12/T13：切换考点隔离与演示开关持久化的 Streamlit AppTest（不需要 Key）。

运行：python apptest_isolation.py
"""

from __future__ import annotations

import sys
from copy import deepcopy

from streamlit.testing.v1 import AppTest

from finalmate.materials import load_rop_reference, material_health
from finalmate.solvers import solve
from finalmate.state_machine import new_session, record_grade, start_question
from selftest import MICRO, PRACTICE, TOPIC, WRONG, load_docs

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


class Checks:
    def __init__(self) -> None:
        self.passed = 0
        self.failed: list[str] = []

    def check(self, condition: bool, message: str) -> None:
        if condition:
            self.passed += 1
            print(f"  [PASS] {message}")
        else:
            self.failed.append(message)
            print(f"  [FAIL] {message}")


checks = Checks()
docs = load_docs()
reference = load_rop_reference(docs)
health = material_health(docs, reference)

topic1 = dict(deepcopy(TOPIC), id="t1", title="考点一：再订货点")
topic2 = dict(deepcopy(TOPIC), id="t2", title="考点二：风险窗口")

at = AppTest.from_file("app.py", default_timeout=45).run()
at.session_state["fm_docs"] = docs
at.session_state["fm_reference"] = reference
at.session_state["fm_health"] = health
at.session_state["fm_topics"] = [topic1, topic2]
at.session_state["fm_topic"] = topic1
at.session_state["fm_session"] = new_session(topic1)
at.run()
if at.exception:
    print("初始运行异常：", [item.value for item in at.exception])
    raise SystemExit(1)

# 构造旧记录：一次错误提交、提示与能力证据
session = at.session_state["fm_session"]
start_question(session, "practice", PRACTICE, "verified")
record_grade(session, kind="practice", question=PRACTICE, answer="旧答案", grade=WRONG)
at.session_state["fm_practice"] = PRACTICE
at.session_state["fm_practice_solver"] = solve(PRACTICE)
at.session_state["fm_practice_attempts"] = 1
at.session_state["fm_practice_serial"] = 1
at.run()
checks.check(len(at.session_state["fm_session"].attempts) == 1, "T12 前置：旧记录已存在")
checks.check(at.session_state["fm_session"].hints_used == 1, "T12 前置：旧题已有提示记录")
checks.check(bool(at.session_state["fm_session"].ability_evidence), "T12 前置：旧题已有能力证据")

at.text_area[0].set_value("尚未提交的跨考点草稿").run()
at.text_input(key="fm_topic_search").set_value("考点二").run()
checks.check(at.session_state["fm_topic"]["id"] == "t1" and at.text_area[0].value == "尚未提交的跨考点草稿",
             "T34 搜索排除当前考点时保持草稿和选题")
at.text_input(key="fm_topic_search").set_value("").run()
# 切换到考点二
for radio in at.radio:
    if radio.label == "选择本轮考点":
        radio.set_value("t2").run()
        break
if at.exception:
    print("切换考点异常：", [item.value for item in at.exception])
    raise SystemExit(1)
new_session_state = at.session_state["fm_session"]
checks.check(at.session_state["fm_topic"]["id"] == "t2", "T12 已切换到考点二")
checks.check(new_session_state is not None and new_session_state.topic["id"] == "t2", "T12 新会话绑定新考点")
checks.check(not new_session_state.attempts, "T12 旧作答记录未串入新考点")
checks.check(new_session_state.hints_used == 0, "T12 旧提示计数未串入新考点")
checks.check(not new_session_state.ability_evidence, "T12 旧能力证据未串入新考点")
checks.check(at.session_state["fm_practice"] is None, "T12 旧题目未串入新考点")
checks.check(at.session_state["fm_hint_text"] == "", "T12 旧提示文本已清空")

# T13：先关闭演示模式，再生成/展示题目，控件隐藏后字段必须保持 False
for checkbox in at.checkbox:
    if "复现文档演示参数" in checkbox.label:
        checkbox.uncheck().run()
        break
checks.check(at.session_state["fm_demo_enabled"] is False, "T13 关闭演示模式后字段为 False")

# 控件仍可见时再运行一次
at.run()
checks.check(at.session_state["fm_demo_enabled"] is False, "T13 控件可见时重绘仍保持 False")

# 放入题目，复选框隐藏
session = at.session_state["fm_session"]
start_question(session, "practice", PRACTICE, "verified")
at.session_state["fm_practice"] = PRACTICE
at.session_state["fm_practice_solver"] = solve(PRACTICE)
at.session_state["fm_practice_attempts"] = 1
at.session_state["fm_practice_serial"] += 1
at.run()
if at.exception:
    print("题目阶段异常：", [item.value for item in at.exception])
    raise SystemExit(1)
checks.check(
    not any("复现文档演示参数" in checkbox.label for checkbox in at.checkbox),
    "T13 有题目后演示开关控件隐藏",
)
checks.check(at.session_state["fm_demo_enabled"] is False, "T13 控件隐藏后仍保持关闭")

# 进入微练阶段，复选框仍隐藏
session.stage = "micro"
session.micro_round = 1
at.session_state["fm_micro"] = MICRO
at.session_state["fm_micro_solver"] = solve(MICRO)
at.session_state["fm_micro_attempts"] = 1
at.session_state["fm_micro_serial"] = 1
at.session_state["fm_micro_plan"] = {
    "mode": "targeted",
    "target_abilities": ["demand_std", "risk_window"],
    "reason": "测试选题理由",
    "blueprints": [],
}
at.run()
if at.exception:
    print("微练阶段异常：", [item.value for item in at.exception])
    raise SystemExit(1)
checks.check(at.session_state["fm_demo_enabled"] is False, "T13 进入微练后仍保持关闭，不恢复固定参数")

at.radio(key="fm_topic_radio").set_value("t1").run()
checks.check(not at.exception and at.session_state["fm_session"].hints_used == 1
             and at.text_area[0].value == "尚未提交的跨考点草稿", "T34 切回原考点恢复草稿与提示")
print("\n" + "=" * 60)
if checks.failed:
    print(f"T12/T13 失败：{checks.passed} 项通过，{len(checks.failed)} 项失败")
    for item in checks.failed:
        print(f"  - {item}")
    raise SystemExit(1)
print(f"T12/T13 全部通过：{checks.passed} 项检查")
