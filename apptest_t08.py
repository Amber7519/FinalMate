"""T08：微练生成失败 → 保留证据 → 手动重试成功只增加一轮（AppTest，无 Key）。"""

from __future__ import annotations

import sys
from copy import deepcopy

from streamlit.testing.v1 import AppTest

import finalmate.agent as agent_mod
import finalmate.llm as llm_mod
from finalmate.abilities import build_micro_plan
from finalmate.materials import load_rop_reference, material_health
from finalmate.schemas import GRADE_SCHEMA
from finalmate.solvers import solve
from finalmate.state_machine import new_session
from selftest import CORRECT, MICRO, PRACTICE, TOPIC, WRONG, load_docs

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
state = {"micro_calls": 0, "grade_calls": 0}


def fake_generate_practice(client, topic, docs, *, micro=False, **kwargs):
    if not micro:
        question = deepcopy(PRACTICE)
        return question, solve(question), 1
    state["micro_calls"] += 1
    if state["micro_calls"] == 1:
        raise agent_mod.PracticeGenerationError(
            "模拟：首轮微练连续两次未通过去重/复核",
            duplicate=True,
        )
    question = deepcopy(MICRO)
    return question, solve(question), 1


def fake_chat_json(self, messages, schema, *, temperature, max_tokens):
    if schema is GRADE_SCHEMA:
        state["grade_calls"] += 1
        return deepcopy(WRONG if state["grade_calls"] == 1 else CORRECT)
    raise AssertionError("T08 不应调用其它 JSON 节点")


agent_mod.generate_practice = fake_generate_practice
llm_mod.LLMClient.chat_json = fake_chat_json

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
if at.exception:
    print("首题异常：", [item.value for item in at.exception])
    raise SystemExit(1)
checks.check(at.session_state["fm_practice"] is not None, "T08 前置：首题已展示")
session = at.session_state["fm_session"]
checks.check(session.micro_round == 0, "T08 前置：微练轮次为 0")

at.text_area[0].set_value("第一次错误答案").run()
click("提交批改")
checks.check(at.session_state["fm_outcome_practice"].status_label == "待修正", "T08 前置：首次提交待修正")
checks.check(at.session_state["fm_session"].hints_used == 1, "T08 前置：收到纠错反馈计 1 次帮助")

at.text_area[0].set_value("完整修正答案").run()
click("提交批改")
session = at.session_state["fm_session"]
checks.check(at.session_state["fm_outcome_practice"].status_label == "提示后改对", "T08 前置：完整改对为提示后改对")
checks.check(session.stage == "practice", "T08 微练生成失败后仍停留在原题阶段")
checks.check(session.micro_round == 0, "T08 生成失败不增加微练轮次")
checks.check(at.session_state["fm_micro"] is None, "T08 生成失败不展示未复核新题")
checks.check(bool(at.session_state["fm_micro_error"]), "T08 失败原因已记录")
checks.check(len(session.attempts) == 2, "T08 失败不丢失上一题两次提交记录")
checks.check(
    session.ability_status.get("demand_std") == "corrected"
    and session.ability_status.get("risk_window") == "corrected",
    "T08 失败保留上一题的能力证据",
)
checks.check(session.status_label == "提示后改对", "T08 失败保留上一题状态")

click("手动重试生成微练")
session = at.session_state["fm_session"]
checks.check(not at.session_state["fm_micro_error"], "T08 手动重试成功清除错误")
checks.check(at.session_state["fm_micro"] is not None, "T08 手动重试成功展示微练")
checks.check(at.session_state["fm_micro_solver"].status == "verified", "T08 重试成功的微练通过可信复核")
checks.check(session.micro_round == 1, "T08 重试成功后只增加一轮")
checks.check(len(session.attempts) == 2, "T08 重试成功仍保留上一题提交记录")
checks.check(session.status_label == "提示后改对", "T08 微练开始后仍保留上一题状态")
checks.check(session.stage == "micro", "T08 成功后进入微练阶段")

print("\n" + "=" * 60)
if checks.failed:
    print(f"T08 失败：{checks.passed} 项通过，{len(checks.failed)} 项失败")
    for item in checks.failed:
        print(f"  - {item}")
    raise SystemExit(1)
print(f"T08 全部通过：{checks.passed} 项检查")
