"""T26：通用课程全流程 AppTest（模拟模型，不需要 Key）。

运行：python apptest_general_e2e.py
"""

from __future__ import annotations

import sys
from copy import deepcopy

from streamlit.testing.v1 import AppTest

import finalmate.llm as llm_mod
from finalmate.materials import load_rop_reference, material_health
from finalmate.schemas import GENERAL_SCHEMA, GRADE_SCHEMA, TOPIC_SCHEMA
from finalmate.state_machine import new_session
from selftest import GENERAL_QUESTION, GENERAL_TOPIC, load_docs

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


WRONG = {
    "part_results": [
        {
            "part_id": "a",
            "verdict": "incorrect",
            "evidence": "学生说 p 值表示原假设为真的概率",
            "ability_ids": ["concept"],
            "review_note": "",
        },
        {
            "part_id": "b",
            "verdict": "correct",
            "evidence": "学生用 p 值与 0.05 比较支持结论",
            "ability_ids": ["reasoning"],
            "review_note": "",
        },
    ],
    "correct_parts": ["(b) 结论与显著性水平比较正确"],
    "errors": [
        {
            "part_id": "a",
            "ability_id": "concept",
            "issue": "p 值概念错误",
            "reason": "p 值不是原假设为真的概率，而是在原假设成立时观察到当前或更极端结果的概率",
        }
    ],
    "hint_or_followup": "p 值回答的是“原假设成立时出现这些数据的概率”，还是“原假设为真的概率”？",
    "error_tag": ["概念混淆"],
}

CORRECT = {
    "part_results": [
        {
            "part_id": "a",
            "verdict": "correct",
            "evidence": "学生正确说明 p 值定义，并因 p<0.05 拒绝原假设",
            "ability_ids": ["concept", "interpretation"],
            "review_note": "",
        },
        {
            "part_id": "b",
            "verdict": "correct",
            "evidence": "学生用 p 值与显著性水平比较支持结论",
            "ability_ids": ["reasoning"],
            "review_note": "",
        },
    ],
    "correct_parts": ["p 值定义正确", "结论与显著性水平一致"],
    "errors": [],
    "hint_or_followup": "如果显著性水平改为 0.01，结论会怎样？",
    "error_tag": [],
}

MICRO = {
    "question_type": "general",
    "question_id": "general-micro",
    "stem": "药物试验得到双侧检验的 p 值为 0.12，有人说这意味着原假设有 12% 的概率为真。",
    "parts": [
        {
            "part_id": "a",
            "label": "(a)",
            "prompt": "判断该说法是否成立，并用试验情境解释这个概率。",
            "ability_ids": ["concept"],
            "criteria": ["判断不成立", "说明条件是原假设成立，事件是得到同样或更极端的结果"],
            "criteria_source": "model_generated",
            "criteria_evidence": {},
        }
    ],
    "answer_requirements": ["说明判断依据"],
    "parameters": {},
    "reference_values": {},
    "final_answers": {"a": "不成立，p 值以原假设成立为前提。"},
    "reference_answer": "原假设成立时，观察到同样或更极端检验结果的概率为 12%。",
    "reused_requirements": ["沿用原作业要求说明判断依据"],
    "target_error_tags": ["概念混淆"],
    "difficulty": "same",
}

MICRO_CORRECT = {
    "part_results": [
        {
            "part_id": "a",
            "verdict": "correct",
            "evidence": "学生指出原假设成立是条件，并解释了观察结果的极端程度",
            "ability_ids": ["concept"],
            "review_note": "",
        }
    ],
    "correct_parts": ["正确说明 p 值的条件和事件"],
    "errors": [],
    "hint_or_followup": "换一个显著性水平会影响 p 值吗？",
    "error_tag": [],
}

TOPIC_RESPONSE = {
    "material_summary": "通用课程模拟资料摘要，覆盖假设检验与概念分析。",
    "topics": [GENERAL_TOPIC],
}

STATE = {"practice_grades": 0}


def fake_chat_json(self, messages, schema, *, temperature, max_tokens):
    text = "\n".join(message.get("content", "") for message in messages)
    if schema.get("x-finalmate-filter") == "topic":
        return deepcopy(TOPIC_RESPONSE)
    if schema is GENERAL_SCHEMA:
        if "只检查目标薄弱点" in text:
            return deepcopy(MICRO)
        return deepcopy(GENERAL_QUESTION)
    if schema is GRADE_SCHEMA:
        if "【是否微练】是" in text:
            return deepcopy(MICRO_CORRECT)
        STATE["practice_grades"] += 1
        return deepcopy(WRONG if STATE["practice_grades"] == 1 else CORRECT)
    raise AssertionError("unexpected schema")


def fake_chat(self, messages, *, temperature, max_tokens, json_mode=False):
    return "这是模拟讲解。通用课程按小问评分要点批改。"


llm_mod.LLMClient.chat_json = fake_chat_json
llm_mod.LLMClient.chat = fake_chat

docs = load_docs()
reference = load_rop_reference(docs)
health = material_health(docs, reference)

at = AppTest.from_file("app.py", default_timeout=60).run()
at.text_input(key="cfg_api_key").set_value("test-key").run()
at.session_state["fm_docs"] = docs
at.session_state["fm_reference"] = reference
at.session_state["fm_health"] = health
at.session_state["fm_topics"] = [GENERAL_TOPIC]
at.session_state["fm_topic"] = GENERAL_TOPIC
at.session_state["fm_session"] = new_session(GENERAL_TOPIC)
at.session_state["fm_explanation"] = "这是模拟讲解：p 值不是原假设为真的概率。"
at.run()
if at.exception:
    print("初始异常：", [item.value for item in at.exception])
    raise SystemExit(1)

checks = Checks()


def click(prefix: str) -> None:
    for button in at.button:
        if button.label.startswith(prefix):
            button.click()
            at.run()
            if at.exception:
                raise AssertionError(f"点击 {prefix} 异常：{[item.value for item in at.exception]}")
            return
    raise AssertionError(f"找不到按钮：{prefix}")


checks.check(at.session_state["fm_topic"]["profile"] == "general", "T26 当前为 general 考点")
click("生成同构仿题")
practice = at.session_state["fm_practice"]
solver = at.session_state["fm_practice_solver"]
session = at.session_state["fm_session"]
checks.check(practice and practice.get("question_type") == "general", "T26 生成通用题")
checks.check(solver and solver.status == "unsupported", "T26 通用题标注未独立复核")
checks.check(len(session.seen_questions) == 1, "T26 首题写入 seen_questions")

at.text_area[0].set_value("p 值表示原假设为真的概率，所以不能拒绝原假设。").run()
click("提交批改")
outcome = at.session_state["fm_outcome_practice"]
session = at.session_state["fm_session"]
checks.check(outcome.status_label == "待修正", "T26 通用错答 → 待修正")
checks.check(len(outcome.errors) == 1, "T26 展示明确错误")
checks.check(session.hints_used == 1, "T26 纠错反馈计 1 次帮助")
checks.check(at.session_state["fm_micro"] is None, "T26 待修正时不生成微练")

at.text_area[0].set_value("p 值是在原假设成立时观察到当前或更极端结果的概率；p=0.03<0.05，拒绝原假设。").run()
click("提交批改")
outcome = at.session_state["fm_outcome_practice"]
session = at.session_state["fm_session"]
checks.check(outcome.status_label == "提示后改对", "T26 通用完整改对 → 提示后改对")
checks.check(at.session_state["fm_micro"] is not None, "T26 自动生成通用微练")
checks.check(session.stage == "micro" and session.micro_round == 1, "T26 成功展示微练后才增加轮次")
checks.check(len(session.seen_questions) == 2, "T26 微练写入 seen_questions")
checks.check(
    (at.session_state["fm_micro_plan"] or {}).get("target_abilities") == ["concept"],
    "T26 微练按通用能力 concept 选题",
)

at.text_area[0].set_value("说法不成立。若原假设成立，得到同样或更极端试验结果的概率是 12%。").run()
click("提交批改")
outcome = at.session_state["fm_outcome_micro"]
session = at.session_state["fm_session"]
checks.check(outcome.status_label == "独立答对", "T26 通用微练零提示答对 → 独立答对")
checks.check(any("模型评估通过" in x.value and "未经程序独立复核" in x.value for x in at.info),
             "T38 完成面板展示模型评估等级")
checks.check(any("模型评估通过" in x.value and "概念辨析" in x.value for x in at.markdown),
             "T38 证据卡列出通用题独立答对的能力")
journal = next(iter(at.session_state["fm_journal"].values()))
note = journal["mistakes"][0]
checks.check(note["correction"] and note["evidence"].get("concept") == "model_correct",
             "v0.8 错题本保留订正和新题证据等级")
checks.check(session.stage == "done", "T26 通用流程结束")
checks.check(session.ability_status.get("concept") == "model_correct", "T26 通用能力记录 model_correct")
checks.check(session.verified is False, "T26 通用题不冒充程序验证")
snapshot = at.session_state["fm_session"]
checks.check(len(snapshot.attempts) == 3, "T26 三次提交记录完整")
checks.check(
    any("未经程序独立复核" in caption.value for caption in at.caption)
    or any("model_correct" in str(value) for value in at.session_state["fm_session"].ability_status.values()),
    "T26 页面明确通用题未经程序独立复核",
)

print("\n" + "=" * 60)
if checks.failed:
    print(f"T26 失败：{checks.passed} 项通过，{len(checks.failed)} 项失败")
    for item in checks.failed:
        print(f"  - {item}")
    raise SystemExit(1)
print(f"T26 全部通过：{checks.passed} 项检查")
