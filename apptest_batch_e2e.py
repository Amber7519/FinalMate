"""v0.6 T8：5 份文件的批量端到端 AppTest（模拟模型，不需要 Key）。

运行：python apptest_batch_e2e.py
"""

from __future__ import annotations

import sys
from copy import deepcopy

from streamlit.testing.v1 import AppTest

import finalmate.corpus as corpus
import finalmate.llm as llm_mod
from finalmate.pdf_utils import PDFDocument
from finalmate.schemas import GRADE_SCHEMA, PRACTICE_SCHEMA, TOPIC_SCHEMA
from selftest import CORRECT, MICRO, MICRO_CORRECT, PRACTICE, WRONG, load_docs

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


STATE = {"practice_grades": 0}


def fake_chat_json(self, messages, schema, *, temperature, max_tokens):
    text = "\n".join(message.get("content", "") for message in messages)
    if schema.get("x-finalmate-filter") == "topic":
        doc_match = __import__("re").search(r"doc_id:\s*(\S+)", text)
        role_match = __import__("re").search(r"role:\s*(slides|homework|solutions)", text)
        doc_id = doc_match.group(1) if doc_match else "doc_1"
        role = role_match.group(1) if role_match else "slides"
        return {
            "material_summary": f"批量文件 {doc_id} 的模拟摘要，足够长。",
            "topics": [{
                "id": f"batch-topic-{doc_id}",
                "profile": "rop_normal",
                "title": "正态需求下的再订货点",
                "title_en": "Reorder Point under Normal Demand",
                "summary": "批量资料中的同一考点，用于跨文件合并。",
                "evidence_refs": [{"doc_id": doc_id, "role": role, "pages": [1]}],
                "ability_ids": [
                    "lead_time", "demand_mean", "demand_std", "service_level",
                    "z_score", "rop_calculation", "rounding", "risk_window",
                    "remaining_stock", "stockout_probability",
                ],
                "homework_refs": ["Q4"],
                "answer_requirements": ["说明提前期组成", "说明 z 来源", "ROP 向上取整"],
                "key_formulas": ["$$ROP=\\mu L+z\\sigma_{LT}$$"],
            }],
        }
    if schema is PRACTICE_SCHEMA:
        if "靶向微练新题" in text:
            return deepcopy(MICRO)
        return deepcopy(PRACTICE)
    if schema is GRADE_SCHEMA:
        if "【是否微练】是" in text:
            return deepcopy(MICRO_CORRECT)
        STATE["practice_grades"] += 1
        return deepcopy(WRONG if STATE["practice_grades"] == 1 else CORRECT)
    raise AssertionError("unexpected schema")


def fake_chat(self, messages, *, temperature, max_tokens, json_mode=False):
    return "模拟讲义：批量资料按 evidence_refs 装配后讲解。"


llm_mod.LLMClient.chat_json = fake_chat_json
llm_mod.LLMClient.chat = fake_chat


def variant(pdf: PDFDocument, name: str) -> PDFDocument:
    return PDFDocument(key=name, name=name, data=pdf.data, page_count=pdf.page_count, pages=pdf.pages)


docs = load_docs()
entries = [
    corpus.make_document(variant(docs["slides"], "batch_slides_1.pdf"), doc_id="doc_s1", role="slides", role_confidence="high"),
    corpus.make_document(variant(docs["slides"], "batch_slides_2.pdf"), doc_id="doc_s2", role="slides", role_confidence="high"),
    corpus.make_document(variant(docs["homework"], "batch_homework_1.pdf"), doc_id="doc_h1", role="homework", role_confidence="high"),
    corpus.make_document(variant(docs["homework"], "batch_homework_2.pdf"), doc_id="doc_h2", role="homework", role_confidence="low"),
    corpus.make_document(variant(docs["solutions"], "batch_solutions.pdf"), doc_id="doc_sol", role="solutions", role_confidence="high"),
]
entries[3].role_confirmed = False

at = AppTest.from_file("app.py", default_timeout=90).run()
at.text_input(key="cfg_api_key").set_value("test-key").run()
at.session_state["fm_batch_docs"] = entries
at.session_state["fm_docs"] = corpus.documents_map(entries)
at.session_state["fm_corpus_is_sample"] = False
at.session_state["fm_reference"] = None
at.session_state["fm_health"] = {}
at.session_state["fm_demo_enabled"] = False
at.session_state["fm_demo_toggle"] = False
at.session_state["fm_topics"] = None
at.session_state["fm_topic"] = None
at.session_state["fm_session"] = None
at.session_state["fm_explanation"] = "批量模拟讲义"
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


checks.check(len(at.session_state["fm_batch_docs"]) == 5, "加载 5 份批量文件")
checks.check(any("待确认" in expander.label for expander in at.expander), "低置信度文件在列表中标记待确认")

# 确认低置信度文件的角色
confirmed = False
for checkbox in at.checkbox:
    if checkbox.key == "confirm_doc_h2":
        checkbox.check().run()
        confirmed = True
        break
checks.check(confirmed, "找到并确认低置信度文件角色")

click("开始提炼")
checks.check(all(entry.status == "done" for entry in at.session_state["fm_batch_docs"]), "5 份文件全部提炼完成")
checks.check(len(at.session_state["fm_doc_topics"]) == 5, "保留逐文件考点索引")
topics = at.session_state["fm_topics"]
checks.check(len(topics) == 1 and topics[0].get("merged"), "跨文件同 profile/公式考点合并")
checks.check(len(topics[0].get("evidence_refs", [])) == 5, "合并项并列 5 份文件出处")
checks.check(bool(topics[0].get("merge_basis")), "合并项显示合并依据")
checks.check(at.session_state["fm_topic"] is not None, "合并后自动选中考点")

click("生成英文仿题")
checks.check(at.session_state["fm_practice"] is not None, "选中考点后生成仿题")
checks.check(at.session_state["fm_practice_solver"].status == "verified", "仿题通过可信复核")

at.text_area[0].set_value("第一次错误答案").run()
click("提交批改")
checks.check(at.session_state["fm_outcome_practice"].status_label == "待修正", "批量流程：错答待修正")

at.text_area[0].set_value("完整修正答案").run()
click("提交批改")
checks.check(at.session_state["fm_outcome_practice"].status_label == "提示后改对", "批量流程：改对提示后改对")
checks.check(at.session_state["fm_micro"] is not None, "批量流程：自动生成微练")

at.text_area[0].set_value("微练独立答案").run()
click("提交批改")
checks.check(at.session_state["fm_outcome_micro"].status_label == "独立答对", "批量流程：微练独立答对")
checks.check(at.session_state["fm_session"].stage == "done", "批量流程结束")

print("\n" + "=" * 60)
if checks.failed:
    print(f"批量端到端失败：{checks.passed} 项通过，{len(checks.failed)} 项失败")
    for item in checks.failed:
        print(f"  - {item}")
    raise SystemExit(1)
print(f"批量端到端全部通过：{checks.passed} 项检查")
