"""v0.6.1 批量可靠性 AppTest（模拟模型，不需要 Key）。

运行：python apptest_v061.py
覆盖：删除路径、拆开持久化、恢复合并、非 high 角色确认、词边界、同字节上传不注入摘要、装配硬上限。
"""

from __future__ import annotations

import re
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

    def report(self, label: str) -> None:
        print("\n" + "=" * 60)
        if self.failed:
            print(f"{label}失败：{self.passed} 项通过，{len(self.failed)} 项失败")
            for item in self.failed:
                print(f"  - {item}")
            raise SystemExit(1)
        print(f"{label}全部通过：{self.passed} 项检查")


CHECKS = Checks()
CAPTURE: list[str] = []
STATE = {"distinct": False, "distinct_abilities": {}, "grade_calls": 0}
ABILITIES = [
    "lead_time", "demand_mean", "demand_std", "service_level",
    "z_score", "rop_calculation", "rounding", "risk_window",
    "remaining_stock", "stockout_probability",
]


def fake_chat_json(self, messages, schema, *, temperature, max_tokens):
    text = "\n".join(message.get("content", "") for message in messages)
    CAPTURE.append(text)
    if schema.get("x-finalmate-filter") == "topic":
        doc_match = re.search(r"doc_id:\s*(\S+)", text)
        role_match = re.search(r"role:\s*(slides|homework|solutions)", text)
        doc_id = doc_match.group(1) if doc_match else "doc_1"
        role = role_match.group(1) if role_match else "slides"
        if STATE["distinct"]:
            ability = STATE["distinct_abilities"].get(doc_id, ABILITIES[0])
            return {
                "material_summary": f"批量文件 {doc_id} 的独立模拟摘要，足够长。",
                "topics": [{
                    "id": f"topic-{doc_id}",
                    "profile": "general",
                    "title": f"考点 {doc_id}",
                    "title_en": f"Topic {doc_id}",
                    "summary": "独立考点，不应与其他文件合并。",
                    "evidence_refs": [{"doc_id": doc_id, "role": role, "pages": [1]}],
                    "ability_ids": [ability],
                    "homework_refs": ["Q1"],
                    "answer_requirements": ["说明结论", "给出依据"],
                    "key_formulas": [f"$$F_{doc_id}$$"],
                }],
            }
        return {
            "material_summary": f"批量文件 {doc_id} 的模拟摘要，足够长。",
            "topics": [{
                "id": f"batch-topic-{doc_id}",
                "profile": "rop_normal",
                "title": "正态需求下的再订货点",
                "title_en": "Reorder Point under Normal Demand",
                "summary": "批量资料中的同一考点，用于跨文件合并。",
                "evidence_refs": [{"doc_id": doc_id, "role": role, "pages": [1]}],
                "ability_ids": ABILITIES,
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
        STATE["grade_calls"] += 1
        return deepcopy(WRONG if STATE["grade_calls"] == 1 else CORRECT)
    raise AssertionError("unexpected schema")


def fake_chat(self, messages, *, temperature, max_tokens, json_mode=False):
    text = "\n".join(message.get("content", "") for message in messages)
    CAPTURE.append(text)
    return "模拟讲义：批量资料按 evidence_refs 装配后讲解。"


llm_mod.LLMClient.chat_json = fake_chat_json
llm_mod.LLMClient.chat = fake_chat


def variant(pdf: PDFDocument, name: str) -> PDFDocument:
    return PDFDocument(key=name, name=name, data=pdf.data, page_count=pdf.page_count, pages=pdf.pages)


def batch_entries(docs: dict[str, PDFDocument]) -> list[corpus.BatchDocument]:
    return [
        corpus.make_document(variant(docs["slides"], "batch_slides_1.pdf"), doc_id="doc_s1", role="slides", role_confidence="high"),
        corpus.make_document(variant(docs["slides"], "batch_slides_2.pdf"), doc_id="doc_s2", role="slides", role_confidence="high"),
        corpus.make_document(variant(docs["homework"], "batch_homework_1.pdf"), doc_id="doc_h1", role="homework", role_confidence="high"),
        corpus.make_document(variant(docs["homework"], "batch_homework_2.pdf"), doc_id="doc_h2", role="homework", role_confidence="high"),
        corpus.make_document(variant(docs["solutions"], "batch_solutions.pdf"), doc_id="doc_sol", role="solutions", role_confidence="high"),
    ]


def setup_app(
    entries: list[corpus.BatchDocument],
    *,
    is_sample: bool = False,
    reference: dict | None = None,
) -> AppTest:
    at = AppTest.from_file("app.py", default_timeout=90).run()
    at.text_input(key="cfg_api_key").set_value("test-key").run()
    at.session_state["fm_batch_docs"] = entries
    at.session_state["fm_docs"] = corpus.documents_map(entries)
    at.session_state["fm_corpus_is_sample"] = is_sample
    at.session_state["fm_reference"] = reference
    at.session_state["fm_health"] = {}
    at.session_state["fm_demo_enabled"] = False
    at.session_state["fm_demo_toggle"] = False
    at.session_state["fm_topics"] = None
    at.session_state["fm_topic"] = None
    at.session_state["fm_session"] = None
    at.session_state["fm_doc_topics"] = {}
    at.session_state["fm_merge_log"] = []
    at.session_state["fm_explanation"] = None
    at.session_state["fm_batch_error"] = ""
    at.session_state["fm_suppress_autoselect"] = False
    at.run()
    if at.exception:
        raise AssertionError([item.value for item in at.exception])
    return at


def button_by_label(at: AppTest, label: str):
    for button in at.button:
        if button.label == label:
            return button
    raise AssertionError(f"找不到按钮：{label}")


def click_label(at: AppTest, label: str, prefix: bool = False) -> None:
    target = None
    for button in at.button:
        if (button.label.startswith(label) if prefix else button.label == label):
            target = button
            break
    if target is None:
        raise AssertionError(f"找不到按钮：{label}")
    target.click().run()
    if at.exception:
        raise AssertionError(f"点击 {label} 异常：{[item.value for item in at.exception]}")


def unique_topics_entries(docs: dict[str, PDFDocument]) -> list[corpus.BatchDocument]:
    entries = batch_entries(docs)
    STATE["distinct_abilities"] = {
        entry.doc_id: ABILITIES[index]
        for index, entry in enumerate(entries)
    }
    STATE["distinct"] = True
    return entries


def main() -> None:
    docs = load_docs()

    # 场景 A：5 份文件删除 1 份（删除当前合并考点的一个出处，但仍有其他出处）
    entries = batch_entries(docs)
    at = setup_app(entries)
    click_label(at, "开始提炼", prefix=True)
    checks = CHECKS
    checks.check(len(at.session_state["fm_doc_topics"]) == 5, "删除场景前置：5 份文件均保留逐文件考点")
    merged_id = at.session_state["fm_topic"]["id"]
    checks.check(
        len(at.session_state["fm_topics"]) == 1
        and len(at.session_state["fm_topics"][0].get("evidence_refs", [])) == 5,
        "删除场景前置：5 份文件合并为 1 个跨文件考点",
    )
    delete_button = next(button for button in at.button if button.key == "delete_doc_doc_s2")
    delete_button.click().run()
    checks.check(not at.exception, "删除文件无异常")
    checks.check(len(at.session_state["fm_batch_docs"]) == 4, "删除 1 份后剩余 4 份文件")
    checks.check(
        len(at.session_state["fm_doc_topics"]) == 4 and "doc_s2" not in at.session_state["fm_doc_topics"],
        "删除文件后其余 4 份逐文件考点仍在",
    )
    remaining_topics = at.session_state["fm_topics"]
    checks.check(len(remaining_topics) == 1 and remaining_topics[0].get("merged"), "删除后跨文件合并项仍正确重算")
    checks.check(
        len(remaining_topics[0].get("evidence_refs", [])) == 4
        and all(ref["doc_id"] != "doc_s2" for ref in remaining_topics[0]["evidence_refs"]),
        "合并项出处同步少一段且不含被删文件",
    )
    checks.check(
        at.session_state["fm_topic"] is not None
        and at.session_state["fm_session"] is not None
        and at.session_state["fm_topic"]["id"] != merged_id
        and len(at.session_state["fm_topic"].get("evidence_refs", [])) == 4,
        "选中考点保留并更新 evidence_refs（未清空 fm_topic/fm_session）",
    )
    checks.check(
        at.session_state["fm_session"].topic["id"] == at.session_state["fm_topic"]["id"],
        "会话绑定的考点同步为删除后的考点",
    )

    # 场景 B：唯一出处文件被删 → 清空 fm_topic / fm_session，且不自动重选
    entries = unique_topics_entries(docs)
    at = setup_app(entries)
    click_label(at, "开始提炼", prefix=True)
    STATE["distinct"] = False
    checks.check(len(at.session_state["fm_topics"]) == 5, "唯一出处场景前置：5 个独立考点")
    selected = at.session_state["fm_topic"]
    selected_docs = corpus.topic_doc_ids(selected)
    target_doc = selected_docs[0]
    checks.check(len(selected_docs) == 1, "唯一出处场景前置：当前考点只有一个来源文件")
    delete_button = next(button for button in at.button if button.key == f"delete_doc_{target_doc}")
    delete_button.click().run()
    checks.check(len(at.session_state["fm_topics"]) == 4, "删除唯一出处文件后其余考点仍在")
    checks.check(
        at.session_state["fm_topic"] is None and at.session_state["fm_session"] is None,
        "删除当前考点唯一出处后清空 fm_topic 与 fm_session",
    )
    at.run()
    checks.check(
        at.session_state["fm_topic"] is None and at.session_state["fm_session"] is None,
        "唯一出处删除后重绘不会自动重选考点",
    )

    # 场景 C：拆开持久化 → 重提炼仍拆开 → 恢复合并
    entries = batch_entries(docs)
    at = setup_app(entries)
    click_label(at, "开始提炼", prefix=True)
    original_merged_id = at.session_state["fm_topics"][0]["id"]
    click_label(at, "拆开为独立考点")
    checks.check(len(at.session_state["fm_topics"]) == 5, "拆开后恢复为 5 个独立组件")
    checks.check(
        all(not topic.get("merged") for topic in at.session_state["fm_topics"]),
        "拆开后考点列表不含合并项",
    )
    split_logs = [
        item for item in at.session_state["fm_merge_log"] or []
        if item.get("action") == "split"
    ]
    checks.check(
        len(split_logs) == 1
        and split_logs[0].get("merged_id") == original_merged_id
        and len(split_logs[0].get("components") or []) == 5
        and bool(split_logs[0].get("basis")),
        "fm_merge_log 追加拆开记录（merged_id/components/basis）",
    )
    marked = [
        topic
        for topics in at.session_state["fm_doc_topics"].values()
        for topic in topics
        if topic.get("no_merge")
    ]
    checks.check(len(marked) == 5, "no_merge 标记写入 fm_doc_topics 原组件")
    checks.check(
        any(button.label == "恢复合并" for button in at.button),
        "被拆组件旁显示「恢复合并」按钮",
    )
    click_label(at, "开始提炼 / 重新提炼全部")
    checks.check(
        len(at.session_state["fm_topics"]) == 5
        and all(not topic.get("merged") for topic in at.session_state["fm_topics"]),
        "拆开后重新提炼仍保持拆开",
    )
    checks.check(
        all(
            topic.get("no_merge")
            for topics in at.session_state["fm_doc_topics"].values()
            for topic in topics
        ),
        "重提炼后保留原组件 no_merge 标记",
    )
    click_label(at, "恢复合并")
    checks.check(
        len(at.session_state["fm_topics"]) == 1
        and at.session_state["fm_topics"][0].get("merged")
        and len(at.session_state["fm_topics"][0].get("evidence_refs", [])) == 5,
        "恢复合并重建 5 份文件合并项",
    )
    checks.check(
        not any(
            topic.get("no_merge")
            for topics in at.session_state["fm_doc_topics"].values()
            for topic in topics
        ),
        "恢复合并清除 no_merge 标记",
    )
    checks.check(
        not any(
            item.get("action") == "split"
            for item in at.session_state["fm_merge_log"] or []
        )
        and any(
            item.get("merged_id") and len(item.get("components") or []) == 5
            for item in at.session_state["fm_merge_log"] or []
            if item.get("action") != "split"
        ),
        "恢复合并后 merge log 记录新合并项",
    )

    # 场景 D：非 high 角色需确认 + 词边界匹配（chapters.pdf 不判 homework）
    medium_pdf = PDFDocument(
        key="m", name="homework2.pdf", data=docs["slides"].data, page_count=1, pages=["Some notes"]
    )
    medium_entry = corpus.make_document(medium_pdf, doc_id="doc_medium")
    chapter_pdf = PDFDocument(
        key="c", name="chapters.pdf", data=docs["slides"].data, page_count=1, pages=["Course notes"]
    )
    chapter_decision = corpus.detect_role(chapter_pdf.name, chapter_pdf)
    chapter_entry = corpus.make_document(
        chapter_pdf,
        doc_id="doc_chapters",
        role=chapter_decision.role,
        role_confidence=chapter_decision.confidence,
        role_source=chapter_decision.source,
    )
    checks.check(chapter_decision.role == "slides" and chapter_decision.role != "homework", "chapters.pdf 不被判为 homework")
    checks.check(
        medium_entry.role_confidence == "medium" and medium_entry.needs_confirmation
        and chapter_decision.confidence == "medium" and chapter_entry.needs_confirmation,
        "非 high（medium）角色需要人工确认",
    )
    at = setup_app([medium_entry, chapter_entry])
    checks.check(
        any(checkbox.key == "confirm_doc_medium" for checkbox in at.checkbox)
        and any(checkbox.key == "confirm_doc_chapters" for checkbox in at.checkbox),
        "medium 角色显示确认勾选框",
    )
    extract_btn = next(button for button in at.button if button.key == "extract_all_btn")
    checks.check(extract_btn.disabled, "确认前「开始提炼」按钮禁用")
    next(checkbox for checkbox in at.checkbox if checkbox.key == "confirm_doc_medium").check().run()
    extract_btn = next(button for button in at.button if button.key == "extract_all_btn")
    checks.check(extract_btn.disabled, "仍有未确认文件时提炼按钮保持禁用")
    next(checkbox for checkbox in at.checkbox if checkbox.key == "confirm_doc_chapters").check().run()
    extract_btn = next(button for button in at.button if button.key == "extract_all_btn")
    checks.check(not extract_btn.disabled, "全部确认后提炼按钮可用")

    # 场景 E：字节与内置示例相同的上传文件不注入摘要
    entries = [
        corpus.make_document(variant(docs["slides"], "rop_slides.pdf"), doc_id="doc_up_slides", role="slides", role_confidence="high"),
        corpus.make_document(variant(docs["homework"], "rop_homework.pdf"), doc_id="doc_up_homework", role="homework", role_confidence="high"),
        corpus.make_document(variant(docs["solutions"], "rop_homework_solutions.pdf"), doc_id="doc_up_solutions", role="solutions", role_confidence="high"),
    ]
    at = setup_app(entries, is_sample=False, reference=None)
    CAPTURE.clear()
    click_label(at, "开始提炼 / 重新提炼全部")
    click_label(at, "生成中文讲解")
    checks.check(at.session_state["fm_reference"] is None, "同字节上传资料未绑定人工核对摘要")
    checks.check(
        all("sigma_LT=10xsqrt(4)" not in text for text in CAPTURE),
        "同字节上传文件的提炼/讲解提示词不注入内置摘要",
    )

    # 场景 F：装配配额硬上限（含同 doc_id 多段 evidence_refs）
    doc_a = PDFDocument(key="a", name="a.pdf", data=b"", page_count=6, pages=["A" * 5000] * 6)
    doc_b = PDFDocument(key="b", name="b.pdf", data=b"", page_count=6, pages=["B" * 5000] * 6)
    quota_topic = {
        "id": "quota", "profile": "general", "title": "Q", "title_en": "Q", "summary": "Q",
        "evidence_refs": [
            {"doc_id": "a", "role": "slides", "pages": [1, 2]},
            {"doc_id": "a", "role": "slides", "pages": [3, 4]},
            {"doc_id": "b", "role": "homework", "pages": [1, 2, 3, 4, 5, 6]},
        ],
        "ability_ids": ["concept"], "key_formulas": [],
    }
    assembled = corpus.assemble_topic_sources(quota_topic, {"a": doc_a, "b": doc_b})
    checks.check(len(assembled) <= corpus.ASSEMBLY_BUDGET, "装配总额硬上限 30000")
    checks.check("[a.pdf p.4]" in assembled and "[b.pdf p.6]" in assembled, "同一 doc_id 多段 refs 合并页数后装配")
    many_docs = {
        f"d{index}": PDFDocument(
            key=f"d{index}", name=f"d{index}.pdf", data=b"", page_count=3,
            pages=["C" * 5000] * 3,
        )
        for index in range(6)
    }
    many_topic = {
        "id": "many", "profile": "general", "title": "M", "title_en": "M", "summary": "M",
        "evidence_refs": [
            {"doc_id": doc_id, "role": "slides", "pages": [1, 2, 3]}
            for doc_id in many_docs
        ],
        "ability_ids": ["concept"], "key_formulas": [],
    }
    checks.check(
        len(corpus.assemble_topic_sources(many_topic, many_docs, total_chars=3000)) <= 3000,
        "小预算不再被 1200 保底突破总额",
    )

    CHECKS.report("v0.6.1 批量可靠性")


if __name__ == "__main__":
    main()
