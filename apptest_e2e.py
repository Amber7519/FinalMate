"""T14：可重复运行的 Streamlit AppTest 端到端演示（模拟模型，不需要 Key）。

运行：python apptest_e2e.py
"""

from __future__ import annotations

import sys
from copy import deepcopy

from streamlit.testing.v1 import AppTest

import finalmate.llm as llm_mod
from finalmate.schemas import GRADE_SCHEMA, PRACTICE_SCHEMA, TOPIC_SCHEMA

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


TOPIC_RESPONSE = {
    "material_summary": "课件讲正态需求下的安全库存与再订货点，作业 Q4 练提前期、取整与延迟风险窗口；答案公式需人工核对。",
    "topics": [
        {
            "id": "rop",
            "profile": "rop_normal",
            "title": "正态需求下的再订货点",
            "title_en": "Reorder Point under Normal Demand",
            "summary": "用 service level 反查 z，再由提前期需求均值与标准差算 ROP。",
            "slide_pages": [33, 34, 35, 36, 37, 38],
            "homework_pages": [1, 2],
            "solution_pages": [3],
            "homework_refs": ["Homework 2 Q4"],
            "answer_requirements": [
                "明确写出提前期 L 的组成",
                "说明 z 值来源",
                "ROP 向上取整",
                "第二问说明风险窗口",
            ],
            "key_formulas": [r"$$\sigma_{LT}=\sigma\sqrt{L}$$"],
        }
    ],
}

PRACTICE = {
    "question_type": "rop_normal",
    "question_id": "demo-practice",
    "stem": (
        "A shop faces independent, normally distributed daily demand with mean 36 kg and "
        "standard deviation 9 kg. Delivery takes 3 days, followed by exactly 1 full day of "
        "preparation before sale. Inventory is measured in whole kilograms. (a) Find the "
        "smallest integer reorder point that keeps the stockout probability at or below 2.5%. "
        "Justify your answer. (b) Yesterday the shop placed an order with exactly the reorder "
        "point in stock. Delivery is now delayed by one day. Yesterday's demand was 15 kg. "
        "What is the probability of no stockout from now until the shipment is ready for sale?"
    ),
    "parts": [
        {
            "part_id": "a",
            "label": "(a)",
            "prompt": "Find the smallest integer reorder point at or below 2.5% stockout probability.",
            "ability_ids": [
                "lead_time",
                "demand_mean",
                "demand_std",
                "service_level",
                "z_score",
                "rop_calculation",
                "rounding",
            ],
        },
        {
            "part_id": "b",
            "label": "(b)",
            "prompt": "Find the probability of no stockout after the one-day delay.",
            "ability_ids": ["risk_window", "remaining_stock", "stockout_probability"],
        },
    ],
    "answer_requirements": [
        "State the composition of lead time L.",
        "State the service level and where z comes from.",
        "Round the reorder point up.",
        "State the risk window and remaining stock in part (b).",
    ],
    "parameters": {
        "daily_mean": 36,
        "daily_std": 9,
        "delivery_days": 3,
        "preparation_days": 1,
        "stockout_probability": 0.025,
        "delay_days": 1,
        "elapsed_days": 1,
        "yesterday_demand": 15,
        "rounding": "up",
    },
    "reference_values": {
        "lead_time": 4,
        "mean_lt": 144,
        "std_lt": 18,
        "service_level": 0.975,
        "z_score": 1.96,
        "rop": 180,
        "remaining_days": 4,
        "remaining_stock": 165,
        "no_stockout_probability": 0.8783,
    },
    "final_answers": {"a": "180 kg", "b": "0.8783"},
    "reference_answer": (
        "L=3+1=4；mu_LT=36x4=144；sigma_LT=9xsqrt(4)=18；service level=1-0.025=0.975，"
        "z=Phi^-1(0.975)≈1.96；ROP=ceil(144+1.96x18)=ceil(179.28)=180 kg。"
        "延迟后剩余窗口=4+1-1=4 天；剩余库存=180-15=165 kg；"
        "P(不缺货)=Phi((165-144)/18)=Phi(1.1667)≈0.8783。"
    ),
    "reused_requirements": [
        "要求写出提前期 L 由送货 3 天与到货后整理 1 天组成",
        "要求说明 z 值来自 97.5% service level",
        "要求 ROP 向上取整",
        "第二问要求说明延迟后的风险窗口与剩余库存",
    ],
    "target_error_tags": [],
    "difficulty": "same-as-homework",
    "source_alignment": "对应 Homework 2 Q4 的 service level、取整与延迟风险窗口",
}

MICRO = {
    "question_type": "rop_normal",
    "question_id": "demo-micro-1",
    "stem": (
        "Independent daily demand has a standard deviation of 6 kg. What is the standard "
        "deviation of total demand over 9 days? Explain why. An order originally takes 5 days "
        "to deliver and 1 more day to prepare. 2 days have elapsed since ordering. Delivery is "
        "delayed by 1 day. How many days of demand must the current stock still cover? Explain "
        "your calculation."
    ),
    "parts": [
        {
            "part_id": "a",
            "label": "(a)",
            "prompt": "Find the standard deviation of total demand over 9 days, and explain why.",
            "ability_ids": ["demand_std"],
        },
        {
            "part_id": "b",
            "label": "(b)",
            "prompt": "Find the remaining risk window in days, and explain.",
            "ability_ids": ["risk_window"],
        },
    ],
    "answer_requirements": [
        "Explain why independent variances add.",
        "State the delivery, preparation, elapsed and delay days.",
    ],
    "parameters": {
        "daily_std": 6,
        "horizon_days": 9,
        "delivery_days": 5,
        "preparation_days": 1,
        "delay_days": 1,
        "elapsed_days": 2,
    },
    "reference_values": {"std_lt": 18, "remaining_days": 5},
    "final_answers": {"a": "18 kg", "b": "5 days"},
    "reference_answer": (
        "独立日需求的方差相加，累计标准差=6xsqrt(9)=18 kg。"
        "剩余风险窗口=配送 5 + 整理 1 + 额外延迟 1 - 已过 2 = 5 天。"
    ),
    "reused_requirements": [
        "沿用原作业要求说明累计标准差来自方差相加",
        "沿用原作业要求说明延迟后的风险窗口",
    ],
    "target_error_tags": ["波动放大方式错误", "第二问风险窗口用错"],
    "difficulty": "same-as-homework",
    "source_alignment": "针对累计标准差与风险窗口的微练",
}

WRONG = {
    "part_results": [
        {
            "part_id": "a",
            "verdict": "incorrect",
            "evidence": "学生写了 L=4、均值 144、z≈1.96，但 sigma_LT=9x4=36，ROP=215",
            "ability_ids": [
                "lead_time",
                "demand_mean",
                "demand_std",
                "service_level",
                "z_score",
                "rop_calculation",
                "rounding",
            ],
            "review_note": "",
        },
        {
            "part_id": "b",
            "verdict": "missing",
            "evidence": "只写了剩余风险窗口为 3 天，没有给出最终概率",
            "ability_ids": ["risk_window", "stockout_probability"],
            "review_note": "最终概率缺答",
        },
    ],
    "correct_parts": [
        "(a) 正确写出 L=3+1=4",
        "(a) 正确写出 mu_LT=36x4=144",
        "(a) 正确写出 service level=97.5% 与 z≈1.96",
        "(a) 取整方向为向上取整",
    ],
    "errors": [
        {
            "part_id": "a",
            "ability_id": "demand_std",
            "issue": "累计标准差错误",
            "reason": "独立日需求应累加方差，累计标准差=9xsqrt(4)=18，不是 9x4=36",
        },
        {
            "part_id": "b",
            "ability_id": "risk_window",
            "issue": "剩余风险窗口错误",
            "reason": "已过去 1 天且额外延迟 1 天，剩余窗口=4+1-1=4 天，不是 3 天",
        },
    ],
    "hint_or_followup": "每天需求相互独立时，可以直接相加的是标准差还是方差？",
    "error_tag": ["波动放大方式错误", "第二问风险窗口用错"],
}

CORRECT = {
    "part_results": [
        {
            "part_id": "a",
            "verdict": "correct",
            "evidence": "L=4, mu_LT=144, sigma_LT=18, z≈1.96, ROP=180，并说明向上取整",
            "ability_ids": [
                "lead_time",
                "demand_mean",
                "demand_std",
                "service_level",
                "z_score",
                "rop_calculation",
                "rounding",
            ],
            "review_note": "",
        },
        {
            "part_id": "b",
            "verdict": "correct",
            "evidence": "剩余窗口 4 天，库存 165 kg，P=Phi(21/18)=0.8783",
            "ability_ids": ["risk_window", "remaining_stock", "stockout_probability"],
            "review_note": "",
        },
    ],
    "correct_parts": ["(a) 全部正确", "(b) 全部正确"],
    "errors": [],
    "hint_or_followup": "如果整理时间变成 2 天，ROP 会怎样变化？",
    "error_tag": [],
}

MICRO_CORRECT = {
    "part_results": [
        {
            "part_id": "a",
            "verdict": "correct",
            "evidence": "6xsqrt(9)=18 kg，并说明独立方差相加",
            "ability_ids": ["demand_std"],
            "review_note": "",
        },
        {
            "part_id": "b",
            "verdict": "correct",
            "evidence": "5+1+1-2=5 天，并区分已过去时间与额外延迟",
            "ability_ids": ["risk_window"],
            "review_note": "",
        },
    ],
    "correct_parts": ["(a) 18 kg 且解释正确", "(b) 5 天且解释正确"],
    "errors": [],
    "hint_or_followup": "如果延迟不是 1 天而是 2 天，窗口会怎样？",
    "error_tag": [],
}

STATE = {"practice_grade_calls": 0}


def fake_chat_json(self, messages, schema, *, temperature, max_tokens):
    text = "\n".join(message.get("content", "") for message in messages)
    if schema.get("x-finalmate-filter") == "topic":
        return deepcopy(TOPIC_RESPONSE)
    if schema is PRACTICE_SCHEMA:
        if "靶向微练新题" in text:
            return deepcopy(MICRO)
        return deepcopy(PRACTICE)
    if schema is GRADE_SCHEMA:
        if "【是否微练】是" in text:
            return deepcopy(MICRO_CORRECT)
        STATE["practice_grade_calls"] += 1
        return deepcopy(WRONG if STATE["practice_grade_calls"] == 1 else CORRECT)
    raise AssertionError(f"unexpected schema: {schema}")


def fake_chat(self, messages, *, temperature, max_tokens, json_mode=False):
    text = "\n".join(message.get("content", "") for message in messages)
    if "请为考点" in text:
        return (
            "## 一句话直觉\n安全库存是对提前期需求波动的缓冲。\n\n"
            "$$\\sigma_{LT}=\\sigma\\sqrt{L}$$\n\n"
            "缺货概率 2.5% 对应 service level 97.5%，z≈1.96；ROP 应向上取整。"
        )
    if "请求第" in text:
        return "先判断每天需求是否独立，再决定方差还是标准差相加。"
    return "先写出提前期组成，再分别计算均值和标准差。"


llm_mod.LLMClient.chat_json = fake_chat_json
llm_mod.LLMClient.chat = fake_chat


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


def assert_no_exceptions(step: str) -> None:
    errors = [getattr(item, "value", str(item)) for item in at.exception]
    checks.check(not errors, f"{step} 无运行异常" + (f"：{errors}" if errors else ""))


def main_button(label_prefix: str):
    for button in at.button:
        if button.label.startswith(label_prefix):
            return button
    raise AssertionError(f"找不到按钮：{label_prefix}")


def click(label_prefix: str) -> None:
    main_button(label_prefix).click()
    at.run()
    assert_no_exceptions(f"点击「{label_prefix}」")


def set_answer(text: str) -> None:
    if not at.text_area:
        raise AssertionError("当前没有答案输入框")
    at.text_area[0].set_value(text)
    at.run()
    assert_no_exceptions("填写答案")


print("T14 AppTest：模拟模型端到端演示")
at = AppTest.from_file("app.py", default_timeout=60).run()
assert_no_exceptions("初次打开")

at.text_input(key="cfg_api_key").set_value("test-key").run()
assert_no_exceptions("填写模拟 Key")

for button in at.button:
    if "一键加载" in button.label:
        button.click()
        at.run()
        break
assert_no_exceptions("加载示例并提炼考点")

topic = at.session_state["fm_topic"]
checks.check(topic is not None and topic.get("profile") == "rop_normal", "示例资料提炼出 ROP 考点")
checks.check(bool(at.session_state["fm_reference"]), "内置 Q4 人工摘要按哈希绑定成功")
checks.check(at.session_state["fm_demo_enabled"] is True, "T24 内置示例默认开启演示参数")
checks.check(at.session_state["fm_language_choice"] == "auto", "T24 出题语言默认继承原作业")
checks.check(
    any("公式可能未被完整提取" in item for item in (at.session_state["fm_health"] or {}).get("warnings", [])),
    "资料核对提示答案 p.3 公式可能未被完整提取",
)

click("生成中文讲解")
checks.check(bool(at.session_state["fm_explanation"]), "讲解生成并保存")

click("生成英文仿题")
practice = at.session_state["fm_practice"]
solver = at.session_state["fm_practice_solver"]
session = at.session_state["fm_session"]
checks.check(practice is not None and practice.get("question_type") == "rop_normal", "生成 rop_normal 同构仿题")
checks.check(solver is not None and solver.status == "verified", "首道仿题通过可信求解器复核")
checks.check(len(session.seen_questions) == 1, "已见题记录增加 1 条")

set_answer(
    "L=3+1=4，平均需求为 144 kg。标准差为 9×4=36 kg。服务水平为 97.5%，z≈1.96，"
    "ROP=⌈144+1.96×36⌉=215 kg。昨天已经过去一天，所以剩余风险窗口为 3 天。"
)
click("提交批改")
outcome = at.session_state["fm_outcome_practice"]
session = at.session_state["fm_session"]
checks.check(outcome.status_label == "待修正", "首次提交：待修正")
checks.check(len(outcome.errors) == 2, "首次提交：两个明确错误")
checks.check(outcome.missing_parts == ["b"], "首次提交：第二问缺答")
checks.check("漏算整理提前期" not in (session.error_tags or []), "没有虚构漏算整理提前期")
checks.check(session.hints_used == 1, "纠错反馈计 1 次帮助")
checks.check(at.session_state["fm_micro"] is None, "待修正时不会生成微练")
checks.check(session.ability_status.get("demand_std") == "incorrect", "累计标准差能力记为曾出错")
checks.check(session.ability_status.get("risk_window") == "incorrect", "风险窗口能力记为曾出错")

set_answer(
    "L=4 天，μ_LT=144 kg。独立需求方差相加，σ_LT=9√4=18 kg。z=Φ⁻¹(0.975)≈1.96，"
    "ROP=⌈144+1.96×18⌉=180 kg，向上取整才能满足上限。"
    "剩余时间为 4+1−1=4 天，剩余库存为 180−15=165 kg。"
    "不缺货概率为 Φ((165−144)/18)≈0.8783。"
)
click("提交批改")
outcome = at.session_state["fm_outcome_practice"]
session = at.session_state["fm_session"]
checks.check(outcome.status_label == "提示后改对", "完整改对：提示后改对")
checks.check(session.status_label == "提示后改对", "微练开始后证据卡保留提示后改对")
checks.check(session.stage == "micro", "自动进入微练阶段")
checks.check(session.micro_round == 1, "成功展示微练后才增加第 1 轮")
checks.check(at.session_state["fm_micro"] is not None, "生成首轮靶向微练")
checks.check(at.session_state["fm_micro_solver"].status == "verified", "首轮微练通过可信复核")
plan = at.session_state["fm_micro_plan"] or {}
checks.check(
    plan.get("target_abilities") == ["demand_std", "risk_window"],
    "首轮微练按累计标准差与风险窗口选题",
)
checks.check(
    any("上一题回看" in expander.label for expander in at.expander),
    "进入微练后旧题收起并保留回看入口",
)

set_answer("(a) 6√9=18 kg，独立需求方差相加。(b) 5+1+1−2=5 天，已过 2 天且额外延迟 1 天。")
click("提交批改")
outcome = at.session_state["fm_outcome_micro"]
session = at.session_state["fm_session"]
checks.check(outcome.status_label == "独立答对", "微练零提示答对：独立答对")
checks.check(session.stage == "done", "微练独立答对后结束本轮")
checks.check(session.ability_status.get("demand_std") == "verified", "累计标准差标记为新题独立答对")
checks.check(session.ability_status.get("risk_window") == "verified", "风险窗口标记为新题独立答对")
checks.check(session.ability_status.get("lead_time") == "corrected", "主问题其他能力保留提示后改对")
checks.check(
    [(item.kind, item.status_label) for item in session.attempts]
    == [("practice", "待修正"), ("practice", "提示后改对"), ("micro", "独立答对")],
    "作答记录状态链完整",
)
checks.check(
    any("已验证能力" in markdown.value for markdown in at.markdown),
    "页面显示已验证/未验证能力清单",
)

print("\n" + "=" * 60)
if checks.failed:
    print(f"T14 失败：{checks.passed} 项通过，{len(checks.failed)} 项失败")
    for item in checks.failed:
        print(f"  - {item}")
    raise SystemExit(1)
print(f"T14 全部通过：{checks.passed} 项检查")
