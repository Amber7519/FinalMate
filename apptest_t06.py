"""T06：分级提示 / 完整解法 / 本题追问的页面级帮助计数（AppTest，无 Key）。"""

from __future__ import annotations

import sys
from copy import deepcopy

from streamlit.testing.v1 import AppTest

import finalmate.agent as agent_mod
import finalmate.llm as llm_mod
from finalmate.materials import load_rop_reference, material_health
from finalmate.solvers import solve
from finalmate.state_machine import new_session
from selftest import PRACTICE, TOPIC, load_docs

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


def fake_generate_practice(client, topic, docs, *, micro=False, **kwargs):
    question = deepcopy(PRACTICE)
    return question, solve(question), 1


def fake_chat(self, messages, *, temperature, max_tokens, json_mode=False):
    text = "\n".join(message.get("content", "") for message in messages)
    if "请求第" in text:
        return "先判断独立需求相加的是方差，再取平方根。"
    if "学生正在作答" in text:
        return "先写出提前期 L，再检查剩余窗口是否包含额外延迟。"
    return "讲义：$$\\sigma_{LT}=\\sigma\\sqrt{L}$$"


agent_mod.generate_practice = fake_generate_practice
llm_mod.LLMClient.chat = fake_chat

docs = load_docs()
reference = load_rop_reference(docs)
health = material_health(docs, reference)
at = AppTest.from_file("app.py", default_timeout=60).run()
at.text_input(key="cfg_api_key").set_value("test-key").run()
at.session_state["fm_docs"] = docs
at.session_state["fm_reference"] = reference
at.session_state["fm_health"] = health
at.session_state["fm_topics"] = [TOPIC]
at.session_state["fm_topic"] = TOPIC
at.session_state["fm_session"] = new_session(TOPIC)
at.session_state["fm_explanation"] = "模拟讲义：$$\\sigma_{LT}=\\sigma\\sqrt{L}$$"
at.run()
if at.exception:
    print("初始异常：", [item.value for item in at.exception])
    raise SystemExit(1)


def click(prefix: str) -> None:
    for button in at.button:
        if button.label.startswith(prefix):
            button.click()
            at.run()
            return
    raise AssertionError(f"找不到按钮：{prefix}")


click("生成英文仿题")
session = at.session_state["fm_session"]
checks.check(session.hints_used == 0, "T06 初始提示为 0")

checks.check(not at.json, "T27 未作答时，页面不发送求解器数值")
checks.check(not any(x.key == "followup_input" for x in at.text_input), "T28 作答期间无免费追问")
click("给我第 1 级提示")
checks.check(at.session_state["fm_session"].hints_used == 1, "T06 第 1 级提示计 1 次")
checks.check(at.session_state["fm_hint_level"] == 1, "T06 提示级别为 1")
checks.check(
    at.session_state["fm_session"].help_events[-1].source == "active_hint",
    "T06 记录 source=active_hint",
)

at.run()
checks.check(at.session_state["fm_session"].hints_used == 1, "T06 组件重绘不重复累计")

click("给我第 2 级提示")
checks.check(at.session_state["fm_session"].hints_used == 2, "T06 第 2 级提示计 1 次")
checks.check(at.session_state["fm_hint_level"] == 2, "T06 提示级别为 2")

click("给我第 3 级提示")
checks.check(at.session_state["fm_session"].hints_used == 3, "T06 第 3 级提示计 1 次")
checks.check(at.session_state["fm_hint_level"] == 3, "T06 提示级别为 3")

checks.check(not at.json, "T27 前三级帮助不能解锁复核值")
click("查看第 4 级完整解法")
checks.check(len(at.json) == 1 and "180" in str(at.json[0].value), "T27 第四级帮助成功后允许核对复核值")
checks.check(at.session_state["fm_session"].hints_used == 4, "T06 查看完整解法计 1 次")
checks.check(at.session_state["fm_hint_level"] == 4, "T06 提示级别为 4")
checks.check(at.session_state["fm_session"].solution_revealed is True, "T06 完整解法标记已展示")
checks.check(
    at.session_state["fm_session"].help_events[-1].source == "full_solution",
    "T06 记录 source=full_solution",
)
checks.check(
    "mu_LT" in (at.session_state["fm_hint_text"] or "")
    or "144" in (at.session_state["fm_hint_text"] or ""),
    "T06 完整解法文本已展示",
)

# 本题追问：成功回答才计数
followup_input = None
for item in at.text_input:
    if item.key == "question_followup_practice":
        followup_input = item
        break
checks.check(followup_input is not None, "T06 作答区存在针对本题的追问输入框")
if followup_input is not None:
    followup_input.set_value("这里为什么用 4 天？").run()
    submitted = False
    for button in at.button:
        if button.label == "发送并计数":
            button.click()
            at.run()
            submitted = True
            break
    checks.check(submitted, "T06 找到本题追问发送按钮")
    if submitted:
        checks.check(at.session_state["fm_session"].hints_used == 5, "T06 本题追问成功计 1 次")
        checks.check(
            at.session_state["fm_session"].help_events[-1].source == "question_followup",
            "T06 记录 source=question_followup",
        )
        checks.check(
            bool(at.session_state["fm_question_followups"]),
            "T06 追问记录已保存",
        )

print("\n" + "=" * 60)
if checks.failed:
    print(f"T06 失败：{checks.passed} 项通过，{len(checks.failed)} 项失败")
    for item in checks.failed:
        print(f"  - {item}")
    raise SystemExit(1)
print(f"T06 全部通过：{checks.passed} 项检查")
