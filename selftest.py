"""FinalMate v0.9.0 本地自测（不调用真实 LLM）。

运行：python selftest.py
T14 页面级 AppTest 单独运行：python apptest_e2e.py
批量端到端 AppTest 单独运行：python apptest_batch_e2e.py
批量可靠性 AppTest 单独运行：python apptest_v061.py
真实 API 验收：python live_test.py（无 Key 时跳过）
"""

from __future__ import annotations

import inspect
import json
import math
import re
import sys
import time
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from finalmate import corpus, ppt_convert, prompts  # noqa: E402
from finalmate.abilities import (  # noqa: E402
    ABILITY_ORDER,
    ABILITY_REGISTRY,
    abilities_for_error_tags,
    build_micro_plan,
    build_plan_from_abilities,
    is_valid_ability,
)
from finalmate.agent import (  # noqa: E402
    PracticeGenerationError,
    _normalize_topics,
    apply_criteria_source,
    build_materials,
    build_topic_sources,
    explain_topic,
    generate_practice,
)
from finalmate.config import LLMConfig  # noqa: E402
from finalmate.dedupe import (  # noqa: E402
    is_duplicate,
    original_text_signature,
    original_from_reference,
    seen_record,
    signature,
)
from finalmate.grading import summarize_grade, validate_grade  # noqa: E402
from finalmate.llm import LLMClient, parse_json_response  # noqa: E402
from finalmate.materials import (  # noqa: E402
    allocate_context_quotas,
    demo_default_for_source,
    detect_language,
    formula_suspect_pages,
    load_rop_reference,
    material_health,
    reference_context,
    resolve_language,
    truncate_to_quota,
)
from finalmate.pdf_utils import (  # noqa: E402
    PDFDocument,
    PDFError,
    empty_page_numbers,
    load_pdf_path,
    png_size,
    render_page_png,
)
from finalmate.schemas import (  # noqa: E402
    GENERAL_SCHEMA,
    GRADE_SCHEMA,
    PRACTICE_SCHEMA,
    TOPIC_SCHEMA,
    validate_json,
)
from finalmate.solvers import registered_types, solve  # noqa: E402
from finalmate.state_machine import (  # noqa: E402
    ability_snapshot,
    begin_migration_round,
    evidence_snapshot,
    new_session,
    record_grade,
    register_help,
    start_question,
)
from finalmate.verification import inspect_code, verify_script  # noqa: E402

PASSED = 0
FAILED: list[str] = []
SAMPLE = ROOT / "sample_data"


def check(condition: bool, message: str) -> None:
    global PASSED
    if condition:
        PASSED += 1
        print(f"  [PASS] {message}")
    else:
        FAILED.append(message)
        print(f"  [FAIL] {message}")


def section(title: str) -> None:
    print(f"\n=== {title} ===")


def load_docs():
    return {
        "slides": load_pdf_path(SAMPLE / "rop_slides.pdf", "slides"),
        "homework": load_pdf_path(SAMPLE / "rop_homework.pdf", "homework"),
        "solutions": load_pdf_path(SAMPLE / "rop_homework_solutions.pdf", "solutions"),
    }


TOPIC = {
    "id": "rop",
    "profile": "rop_normal",
    "title": "正态需求下的再订货点",
    "title_en": "Reorder Point under Normal Demand",
    "summary": "用 service level 反查 z，再由提前期需求均值与标准差算 ROP。",
    "evidence_refs": [
        {"doc_id": "slides", "role": "slides", "pages": [33, 34, 35, 36, 37, 38]},
        {"doc_id": "homework", "role": "homework", "pages": [1, 2]},
        {"doc_id": "solutions", "role": "solutions", "pages": [3]},
    ],
    "ability_ids": [
        "lead_time", "demand_mean", "demand_std", "service_level", "z_score",
        "rop_calculation", "rounding", "risk_window", "remaining_stock", "stockout_probability",
    ],
    "slide_pages": [33, 34, 35, 36, 37, 38],
    "homework_pages": [1, 2],
    "solution_pages": [3],
    "homework_refs": ["Homework 2 Q4"],
    "answer_requirements": ["明确提前期组成", "说明 z 来源", "ROP 向上取整", "第二问说明风险窗口"],
    "key_formulas": [r"$$\sigma_{LT}=\sigma\sqrt{L}$$"],
    "page_status": {"slides": "ok", "homework": "ok", "solutions": "ok"},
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
                "lead_time", "demand_mean", "demand_std", "service_level",
                "z_score", "rop_calculation", "rounding",
            ],
        },
        {
            "part_id": "b",
            "label": "(b)",
            "prompt": "Find the probability of no stockout after the one-day delay.",
            "ability_ids": ["risk_window", "remaining_stock", "stockout_probability"],
        },
    ],
    "answer_requirements": ["State L.", "State z source.", "Round up.", "State the risk window."],
    "parameters": {
        "daily_mean": 36, "daily_std": 9, "delivery_days": 3, "preparation_days": 1,
        "stockout_probability": 0.025, "delay_days": 1, "elapsed_days": 1,
        "yesterday_demand": 15, "rounding": "up",
    },
    "reference_values": {
        "lead_time": 4, "mean_lt": 144, "std_lt": 18, "service_level": 0.975,
        "z_score": 1.96, "rop": 180, "remaining_days": 4, "remaining_stock": 165,
        "no_stockout_probability": 0.8783,
    },
    "final_answers": {"a": "180 kg", "b": "0.8783"},
    "reference_answer": (
        "L=3+1=4；mu_LT=36x4=144；sigma_LT=9xsqrt(4)=18；service level=0.975，z≈1.96；"
        "ROP=ceil(144+1.96x18)=180。延迟后窗口=4+1-1=4；库存=180-15=165；"
        "P=Phi((165-144)/18)≈0.8783。"
    ),
    "reused_requirements": ["沿用原作业要求写出提前期组成与 z 来源"],
    "target_error_tags": [],
    "difficulty": "same-as-homework",
    "source_alignment": "Homework 2 Q4",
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
        {"part_id": "a", "label": "(a)", "prompt": "Find the total standard deviation.", "ability_ids": ["demand_std"]},
        {"part_id": "b", "label": "(b)", "prompt": "Find the remaining risk window.", "ability_ids": ["risk_window"]},
    ],
    "answer_requirements": ["Explain variance addition.", "State all day counts."],
    "parameters": {
        "daily_std": 6, "horizon_days": 9, "delivery_days": 5,
        "preparation_days": 1, "delay_days": 1, "elapsed_days": 2,
    },
    "reference_values": {"std_lt": 18, "remaining_days": 5},
    "final_answers": {"a": "18 kg", "b": "5 days"},
    "reference_answer": "独立日需求方差相加，累计标准差=6xsqrt(9)=18 kg。剩余窗口=5+1+1-2=5 天。",
    "reused_requirements": ["沿用原作业说明方差相加与延迟窗口"],
    "target_error_tags": ["波动放大方式错误", "第二问风险窗口用错"],
    "difficulty": "same-as-homework",
    "source_alignment": "靶向微练",
}


GENERAL_TOPIC = {
    "id": "general-hypothesis",
    "profile": "general",
    "title": "假设检验",
    "title_en": "Hypothesis Testing",
    "summary": "解释 p 值、显著性水平和结论之间的关系。",
    "evidence_refs": [],
    "ability_ids": ["concept", "conditions", "method", "calculation", "application", "evidence", "reasoning", "interpretation", "expression"],
    "slide_pages": [],
    "homework_pages": [],
    "solution_pages": [],
    "homework_refs": [],
    "answer_requirements": ["解释概念并说明依据"],
    "key_formulas": [],
    "page_status": {"slides": "unverified", "homework": "unverified", "solutions": "unverified"},
}

GENERAL_QUESTION = {
    "question_type": "general",
    "question_id": "general-1",
    "stem": "某研究得到 p=0.03，显著性水平为 0.05。请解释 p 值的含义并给出结论。",
    "parts": [
        {
            "part_id": "a",
            "label": "(a)",
            "prompt": "解释 p 值是否表示原假设为真的概率，并说明结论。",
            "ability_ids": ["concept", "interpretation"],
            "criteria": ["p 值不是原假设为真的概率", "p<0.05 时拒绝原假设"],
            "criteria_source": "model_generated",
            "criteria_evidence": {},
        },
        {
            "part_id": "b",
            "label": "(b)",
            "prompt": "说明证据如何支持你的结论。",
            "ability_ids": ["reasoning"],
            "criteria": ["说明 p 值与显著性水平的比较", "结论与证据一致"],
            "criteria_source": "model_generated",
            "criteria_evidence": {},
        },
    ],
    "answer_requirements": ["解释概念", "说明依据"],
    "parameters": {},
    "reference_values": {},
    "final_answers": {
        "a": "p 值是在原假设成立时观察到当前或更极端结果的概率；p=0.03<0.05，拒绝原假设。",
        "b": "因为 p 值小于显著性水平，样本证据与原假设不一致。",
    },
    "reference_answer": "p 值不是原假设为真的概率。p=0.03 小于 0.05，因此在 5% 显著性水平下拒绝原假设；证据是 p 值与显著性水平的比较。",
    "reused_requirements": ["按作业要求解释概念并说明依据"],
    "target_error_tags": [],
    "difficulty": "same",
}



def part(pid, verdict, evidence, abilities, review_note=""):
    return {
        "part_id": pid,
        "verdict": verdict,
        "evidence": evidence,
        "ability_ids": abilities,
        "review_note": review_note,
    }


GENERAL_GRADE_OK = {
    "part_results": [
        part("a", "correct", "学生说明 p 值不是原假设为真的概率，并因 p<0.05 拒绝原假设", ["concept", "interpretation"]),
        part("b", "correct", "学生用 p 值与 0.05 的比较支持结论", ["reasoning"]),
    ],
    "correct_parts": ["p 值定义正确", "结论与显著性水平一致"],
    "errors": [],
    "hint_or_followup": "如果显著性水平改为 0.01，结论会怎样？",
    "error_tag": [],
}


WRONG = {
    "part_results": [
        part(
            "a",
            "incorrect",
            "L=4、均值 144、z≈1.96，但 sigma_LT=9x4=36，ROP=215",
            [
                "lead_time", "demand_mean", "demand_std", "service_level",
                "z_score", "rop_calculation", "rounding",
            ],
        ),
        part("b", "missing", "只写了剩余窗口 3 天，没有最终概率", ["risk_window", "stockout_probability"], "最终概率缺答"),
    ],
    "correct_parts": ["L=4", "mu_LT=144", "service level=97.5%", "z≈1.96", "取整方向向上"],
    "errors": [
        {"part_id": "a", "ability_id": "demand_std", "issue": "累计标准差错误", "reason": "应为 9xsqrt(4)=18"},
        {"part_id": "b", "ability_id": "risk_window", "issue": "风险窗口错误", "reason": "应为 4+1-1=4 天"},
    ],
    "hint_or_followup": "独立需求相加时，标准差还是方差相加？",
    "error_tag": ["波动放大方式错误", "第二问风险窗口用错"],
}

CORRECT = {
    "part_results": [
        part(
            "a",
            "correct",
            "L=4, mu_LT=144, sigma_LT=18, z≈1.96, ROP=180，说明向上取整",
            [
                "lead_time", "demand_mean", "demand_std", "service_level",
                "z_score", "rop_calculation", "rounding",
            ],
        ),
        part("b", "correct", "剩余窗口 4 天、库存 165、P=0.8783", ["risk_window", "remaining_stock", "stockout_probability"]),
    ],
    "correct_parts": ["(a) 全部正确", "(b) 全部正确"],
    "errors": [],
    "hint_or_followup": "如果整理时间变成 2 天，ROP 会怎样？",
    "error_tag": [],
}

MICRO_CORRECT = {
    "part_results": [
        part("a", "correct", "6xsqrt(9)=18 kg，说明方差相加", ["demand_std"]),
        part("b", "correct", "5+1+1-2=5 天", ["risk_window"]),
    ],
    "correct_parts": ["(a) 正确", "(b) 正确"],
    "errors": [],
    "hint_or_followup": "如果额外延迟 2 天，窗口会怎样？",
    "error_tag": [],
}

T01 = {
    "part_results": [
        part("a", "correct", "L=4 且 ROP 方向正确", ["lead_time", "demand_mean"]),
        part("b", "missing", "", []),
    ],
    "correct_parts": ["L=4"],
    "errors": [],
    "hint_or_followup": "请补充第二问。",
    "error_tag": [],
}

T02 = {
    "part_results": [
        part("a", "incorrect", "学生写了 sigma=36", ["demand_std"]),
        part("b", "correct", "窗口 4 天", ["risk_window"]),
    ],
    "correct_parts": [],
    "errors": [],
    "hint_or_followup": "",
    "error_tag": [],
}

T03 = {
    "part_results": [
        part("a", "correct", "L=4", ["lead_time"]),
        part("b", "uncertain", "用了另一种等价窗口写法，暂时无法确认", ["risk_window"], "需要核对风险窗口定义"),
    ],
    "correct_parts": [],
    "errors": [],
    "hint_or_followup": "请说明你的风险窗口定义。",
    "error_tag": [],
}


def test_imports() -> None:
    section("1. v0.5.2 兼容检查：模块导入与语法编译")
    modules = [
        "finalmate.config", "finalmate.schemas", "finalmate.pdf_utils", "finalmate.llm",
        "finalmate.prompts", "finalmate.verification", "finalmate.state_machine",
        "finalmate.agent", "finalmate.abilities", "finalmate.grading", "finalmate.dedupe",
        "finalmate.materials", "finalmate.solvers", "finalmate.solvers.registry",
        "finalmate.solvers.rop_normal",
    ]
    for name in modules:
        __import__(name)
    check(True, f"import {len(modules)} 个模块")
    import py_compile

    targets = [
        ROOT / "app.py", ROOT / "selftest.py", ROOT / "apptest_e2e.py",
        ROOT / "apptest_t06.py", ROOT / "apptest_t08.py", ROOT / "apptest_isolation.py",
        ROOT / "apptest_general_e2e.py", ROOT / "apptest_batch_e2e.py",
        ROOT / "apptest_v061.py", ROOT / "apptest_v07.py", ROOT / "test_general.py",
        ROOT / "live_test.py",
        *sorted((ROOT / "finalmate").glob("*.py")),
        *sorted((ROOT / "finalmate" / "solvers").glob("*.py")),
    ]
    for target in targets:
        py_compile.compile(str(target), doraise=True)
    check(True, f"py_compile 通过（{len(targets)} 个文件）")


def test_pdf_material() -> None:
    section("2. PDF、资料核对与上下文配额")
    docs = load_docs()
    slides, homework, solutions = docs["slides"], docs["homework"], docs["solutions"]
    check(slides.page_count == 50, f"课件 50 页（实际 {slides.page_count}）")
    check(homework.page_count == 2, f"作业 2 页（实际 {homework.page_count}）")
    check(solutions.page_count == 3, f"答案 3 页（实际 {solutions.page_count}）")
    check(all(slides.page_text(page).strip() for page in range(33, 39)), "课件 p.33–38 全部有文本")
    check("Safety Stock" in slides.page_text(35), "p.35 含 Safety Stock")
    check("Reorder Point" in slides.page_text(36), "p.36 含 Reorder Point")
    check("delayed by one day" in homework.page_text(2), "作业 p.2 含 Q4(b) 延迟场景")
    check("Lead time =4" in solutions.page_text(3), "答案 p.3 含 Q4 的 Lead time=4")
    check(39 in empty_page_numbers(slides), "检测到课件 p.39 无可提取文本")

    png = render_page_png(slides, 33, 150)
    width, height = png_size(png)
    check(png.startswith(b"\x89PNG\r\n\x1a\n") and width > 500 and height > 500, f"课件 p.33 PNG {width}x{height}")
    try:
        render_page_png(slides, 0)
    except PDFError:
        check(True, "越界页码触发 PDFError")
    else:
        check(False, "越界页码应触发 PDFError")

    reference = load_rop_reference(docs)
    check(reference is not None, "示例答案 PDF 通过哈希绑定人工核对摘要")
    check("人工核对" in reference_context(reference), "人工摘要包含核对来源")
    health = material_health(docs, reference)
    warnings = "\n".join(health.get("warnings") or [])
    check("p.39" in warnings, "资料健康提示空页 p.39")
    check("p.3" in warnings and "公式" in warnings, "资料健康提示答案 p.3 公式疑似缺失")
    check(health.get("reference_matched") is True, "资料健康状态标记人工摘要已匹配")

    modified = deepcopy(docs)
    modified["solutions"].data = solutions.data + b"\n% changed"
    check(load_rop_reference(modified) is None, "同名但内容变化的答案 PDF 不引用人工摘要")

    materials = build_materials(docs)
    check("===== 课件" in materials and "===== 作业" in materials and "===== 参考答案" in materials, "资料上下文包含课件/作业/答案")
    check("人工核对" not in materials, "默认 extract 上下文不注入 ROP 人工摘要")
    general_materials = build_materials(docs, topic={"title": "Property rights", "profile": "general"})
    check("人工核对" not in general_materials, "非 ROP 考点不注入 ROP 人工摘要")
    rop_materials = build_materials(docs, topic=TOPIC, allow_reference=True)
    check("人工核对" in rop_materials, "ROP 考点才注入人工核对摘要")

    normal_formula = PDFDocument(
        key="normal", name="normal.pdf", data=b"", page_count=1, pages=["L=4"]
    )
    broken_formula = PDFDocument(
        key="broken", name="broken.pdf", data=b"", page_count=2,
        pages=["The EOQ= .", "Total cost = "],
    )
    check(formula_suspect_pages(normal_formula) == [], "正常等式不误报公式缺失")
    broken_pages = [page for page, _ in formula_suspect_pages(broken_formula)]
    check(broken_pages == [1, 2], "通用等号后缺值/行尾孤立运算符被识别")
    quotas = allocate_context_quotas(80_000)
    check(sum(quotas.values()) == 80_000, "上下文配额总和为 80k")
    check(quotas["slides"] > quotas["solutions"], "课件配额高于答案配额")
    check("已截断" in truncate_to_quota("x" * 1000, 100, "测试"), "超配额文本被截断并提示")

    empty_topic = dict(TOPIC, evidence_refs=[], slide_pages=[], homework_pages=[], solution_pages=[], homework_refs=[])
    empty_sources = build_topic_sources(empty_topic, docs)
    check("出处待核实" in empty_sources, "无有效页码时显示出处待核实")
    check("[rop_slides.pdf p.1]" not in empty_sources, "无有效页码时不默认引用第 1 页")

    data = _normalize_topics(
        {"material_summary": "测试摘要内容足够长", "topics": [dict(TOPIC, id="x", evidence_refs=[], slide_pages=[999], homework_pages=[], solution_pages=[], homework_refs=[])]},
        docs,
    )
    topic = data["topics"][0]
    check(topic["slide_pages"] == [] and topic["page_status"]["slides"] == "unverified", "无效页码归一化为待核实")


def test_legacy_sandbox() -> None:
    section("3. Legacy 沙箱验题（保留历史测试，默认流程不执行模型脚本）")
    script = """import math
import statistics
import json
L = 3 + 1
z = statistics.NormalDist().inv_cdf(0.97)
mu_lt = 30 * L
sigma_lt = 10 * math.sqrt(L)
rop = math.ceil(mu_lt + z * sigma_lt)
assert abs(sigma_lt - 20.0) < 1e-9
assert rop == 158
inventory = rop - 10
p = 0.5 * (1 + math.erf((inventory - mu_lt) / (sigma_lt * math.sqrt(2))))
assert abs(p - 0.9192) < 1e-3
print(json.dumps({"ok": True, "values": {"a_rop": rop, "b_probability": round(p, 4)}}))
"""
    result = verify_script(script, {"a_rop": 158, "b_probability": 0.9192}, min_asserts=2)
    check(result.ok, "Legacy 正确脚本通过")
    bad = """import json
x = 1
assert x == 2
print(json.dumps({"ok": True, "values": {"x": x}}))
"""
    check(not verify_script(bad).ok, "Legacy 断言失败被识别")
    timeout_script = """import json
assert 1 == 1
while True:
    pass
print(json.dumps({"ok": True, "values": {"x": 1}}))
"""
    started = time.perf_counter()
    result = verify_script(timeout_script, timeout=1.0)
    check(not result.ok and "超时" in result.reason, f"Legacy 死循环在 1s 内终止（{time.perf_counter()-started:.2f}s）")
    unsafe = """import os
import json
print(json.dumps({"ok": True, "values": {"x": 1}}))
"""
    ok, reason, _ = inspect_code(unsafe)
    check(not ok and "不允许 import" in reason, "Legacy AST 拦截 import os")
    file_access = """import json
f = open("x")
print(json.dumps({"ok": True, "values": {"x": 1}}))
"""
    ok, reason, _ = inspect_code(file_access)
    check(not ok and "open" in reason, "Legacy AST 拦截 open")
    main_guard = """import json
assert 1 == 1
if __name__ == "__main__":
    print(json.dumps({"ok": True, "values": {"x": 1}}))
"""
    ok, reason, _ = inspect_code(main_guard)
    check(ok, f"Legacy 允许 __name__ 守卫（{reason or 'ok'}）")


def test_schemas_and_grading() -> None:
    section("4. 历史契约测试：Schema 与逐问一致性")
    validate_json({"material_summary": "资料摘要说明课件、作业与答案的覆盖范围，足够长。", "topics": [dict(TOPIC, slide_pages=[], homework_pages=[], solution_pages=[], homework_refs=[])]}, TOPIC_SCHEMA)
    check(True, "考点 Schema 允许空页码")
    validate_json(PRACTICE, PRACTICE_SCHEMA)
    check(True, "v0.4 仿题 Schema 通过（无 verification_code）")
    check("verification_code" not in PRACTICE_SCHEMA["properties"], "仿题 Schema 已删除 verification_code")
    broken = deepcopy(PRACTICE)
    broken.pop("reference_values")
    try:
        validate_json(broken, PRACTICE_SCHEMA)
    except Exception:
        check(True, "缺少 reference_values 被 Schema 拒绝")
    else:
        check(False, "缺少 reference_values 应被拒绝")

    validate_json(WRONG, GRADE_SCHEMA)
    check(True, "v0.4 批改 Schema 通过（无 status/next/decision）")
    check("status_label" not in GRADE_SCHEMA["properties"], "批改 Schema 无 status_label")
    check("next_action" not in GRADE_SCHEMA["properties"], "批改 Schema 无 next_action")
    check(validate_grade(T01, PRACTICE) == [], "T01 逐问结果自洽")
    check(validate_grade(T03, PRACTICE) == [], "T03 待核实逐问结果自洽")
    check(validate_grade(WRONG, PRACTICE) == [], "T04 逐问结果自洽（缺答+错误可共存）")
    problems = validate_grade(T02, PRACTICE)
    check(bool(problems) and "没有对应 error" in "；".join(problems), "T02 空错误列表与错误判定冲突被识别")
    summary = summarize_grade(WRONG, PRACTICE)
    check(summary["missing_parts"] == ["b"], "Python 计算 missing_parts=b")
    check(summary["is_complete"] is False and summary["is_correct"] is False, "T04 is_complete/is_correct 均为 False")


def test_profile_routing() -> None:
    section("5. v0.5.1 兼容检查：profile 必填与严格路由")
    check("profile" in TOPIC_SCHEMA["properties"]["topics"]["items"]["required"], "TOPIC_SCHEMA 将 profile 设为 required")
    missing_profile = deepcopy(TOPIC)
    missing_profile.pop("profile")
    try:
        validate_json(
            {"material_summary": "这段资料摘要足够长，用于测试 profile 必填。", "topics": [missing_profile]},
            TOPIC_SCHEMA,
        )
    except Exception:
        check(True, "缺少 profile 的考点被 Schema 拒绝")
    else:
        check(False, "缺少 profile 的考点应被 Schema 拒绝")
    check(prompts.is_rop_topic({"title": "Reorder point under EOQ"}) is False, "缺 profile 时不再按标题误判 ROP")
    check(prompts.is_rop_topic({"title": "Reorder point under EOQ", "profile": "general"}) is False, "profile=general 时标题含 reorder point 仍为 False")
    check(prompts.is_rop_topic({"title": "任意标题", "profile": "rop_normal"}) is True, "profile=rop_normal 时任意标题均为 True")
    check(prompts.is_rop_topic({"title": "正态需求下的再订货点", "profile": "rop_normal"}) is True, "显式 ROP profile 正常路由")
    check("每个考点必须填写 profile" in prompts.TOPICS_TEMPLATE, "提炼提示词明确要求每个考点填 profile")
    check("reorder point" in prompts.TOPICS_TEMPLATE and "不要因为标题" in prompts.TOPICS_TEMPLATE, "提炼提示词说明不能凭标题猜测 ROP")


def test_general_grading() -> None:
    section("6. v0.5.1 兼容检查：GENERAL_GRADE 独立模板与逐问校验")
    validate_json(GENERAL_QUESTION, GENERAL_SCHEMA)
    check(True, "通用题通过 GENERAL_SCHEMA")
    check(validate_grade(GENERAL_GRADE_OK, GENERAL_QUESTION) == [], "覆盖完整且一致的通用批改无冲突")

    missing = deepcopy(GENERAL_GRADE_OK)
    missing["part_results"] = missing["part_results"][:1]
    missing_problems = validate_grade(missing, GENERAL_QUESTION)
    check(bool(missing_problems) and "未恰好覆盖" in "；".join(missing_problems), "缺小问被识别为冲突")

    contradictory = deepcopy(GENERAL_GRADE_OK)
    contradictory["part_results"][1]["verdict"] = "incorrect"
    contradictory["errors"] = []
    contradiction_problems = validate_grade(contradictory, GENERAL_QUESTION)
    check(bool(contradiction_problems) and "没有对应 error" in "；".join(contradiction_problems), "verdict 与 errors 矛盾被识别")

    template = prompts.GENERAL_GRADE
    check("part_results 必须恰好覆盖" in template and "不多不少" in template, "通用批改模板包含完整 part_results 覆盖规则")
    check("errors 只能指向 verdict 为 incorrect 或 missing" in template and "ability_id 必须出现在该小问 part_result 的 ability_ids 中" in template, "通用批改模板包含 errors 与能力一致性规则")
    check("GRADE_TEMPLATE.split" not in inspect.getsource(prompts), "GENERAL_GRADE 不再从 ROP 模板 split 拼接")
    check("DOTE6100" not in template and "rop_normal" not in template, "通用批改模板不含 ROP/课程专属身份")

    messages = prompts.grade_messages(
        GENERAL_TOPIC,
        GENERAL_QUESTION,
        "学生答案",
        hints_used=0,
        micro=False,
        prior_attempts=[],
    )
    rendered = messages[-1]["content"]
    check("part_results 必须恰好覆盖" in rendered, "通用 grade_messages 实际渲染完整覆盖规则")
    check("errors 只能指向 verdict 为 incorrect 或 missing" in rendered, "通用 grade_messages 实际渲染错误一致性规则")
    check("评分要点" in rendered, "通用 grade_messages 包含逐问 criteria")


def test_solvers() -> None:
    section("7. 可信求解器与 T10")
    check("rop_normal" in registered_types(), "注册表中存在 rop_normal")
    result = solve(PRACTICE)
    check(result.status == "verified", "演示仿题通过可信复核")
    check(result.values.get("rop") == 180, "求解器独立算出 ROP=180")
    check(abs(result.values.get("no_stockout_probability", 0) - 0.8783) < 1e-3, "求解器算出 P≈0.8783")
    micro = solve(MICRO)
    check(micro.status == "verified", "首轮微练通过可信复核")
    check(micro.values.get("std_lt") == 18 and micro.values.get("remaining_days") == 5, "微练独立算出 18kg 与 5 天")

    check("tolerances" not in PRACTICE_SCHEMA["properties"], "T18 出题 Schema 已删除 tolerances")
    tolerance_question = deepcopy(PRACTICE)
    tolerance_question["tolerances"] = {"rop": 100, "no_stockout_probability": 0.5}
    tolerance_question["reference_values"]["rop"] = 180.4
    tolerance_result = solve(tolerance_question)
    check(tolerance_result.status == "failed" and "整数" in tolerance_result.reason, "T18 模型声明过大容差不能放行 180.4")

    int_question = deepcopy(PRACTICE)
    int_question["reference_values"]["rop"] = 180.4
    int_result = solve(int_question)
    check(int_result.status == "failed" and "整数" in int_result.reason, "T20 ROP 参考值 180.4 不通过")

    conflict_answers = deepcopy(PRACTICE)
    conflict_answers["final_answers"] = {"a": "215 kg", "b": "0.95"}
    conflict_result = solve(conflict_answers)
    check(conflict_result.status == "failed" and "final_answers" in conflict_result.reason, "T19 final_answers 与复核值冲突被拒绝")

    conflict_reference = deepcopy(PRACTICE)
    conflict_reference["reference_answer"] = "ROP = 215 kg，因此概率为 0.95。"
    conflict_reference_result = solve(conflict_reference)
    check(conflict_reference_result.status == "failed" and "reference_answer" in conflict_reference_result.reason, "T19 reference_answer 与复核值冲突被拒绝")

    live_math = deepcopy(PRACTICE)
    live_math["final_answers"]["b"] = "Remaining window = 4 + 1 - 1 = 4 days; stock = 180 - 15 = 165 kg; z = 1.1667; P(no stockout) = 87.8%."
    live_math["reference_answer"] = "Remaining stock = 180 - 15 = 165 kg, so (165 - 144)/18 = 21/18 ≈ 1.1667 and the probability is 0.8783."
    live_math_result = solve(live_math)
    check(
        live_math_result.status == "verified"
        and abs(live_math_result.values.get("remaining_z_score", 0) - 1.1666666667) < 1e-6
        and "mean_remaining" in live_math_result.values
        and "sigma_remaining" in live_math_result.values,
        "真实回归：第 2 问中间量（z=1.1667、均值、标准差）入复核值，87.8% 百分数写法通过",
    )

    live_parts_only = deepcopy(PRACTICE)
    live_parts_only["stem"] = live_parts_only["stem"].replace("Yesterday's demand was 15 kg. ", "")
    live_parts_only["parts"][1]["prompt"] = "Yesterday's demand was 15 kg. Find the probability of no stockout after the one-day delay."
    check(solve(live_parts_only).status == "verified", "真实回归：参数出现在小问 prompt 中时通过题干一致性检查")

    live_intermediate = deepcopy(PRACTICE)
    live_intermediate["reference_answer"] = "P = Φ((165 − 144)/18) = Φ(21/18) ≈ 0.8783，且 ROP = 180 kg，概率为 0.8783。"
    check(solve(live_intermediate).status == "verified", "真实回归：解答中间算术结果 21 不触发结论冲突")

    prob_conclusion = deepcopy(PRACTICE)
    prob_conclusion["reference_answer"] = "ROP = 180 kg，因此概率为 0.95。"
    check(solve(prob_conclusion).status == "failed", "真实回归：结论概率 0.95 与复核值 0.8783 冲突被拒绝")

    coverage_question = deepcopy(MICRO)
    coverage_question["reference_values"].pop("std_lt")
    coverage_result = solve(coverage_question)
    check(coverage_result.status == "failed" and "缺少复核值" in coverage_result.reason, "数值小问复核值覆盖完整性检查")

    verified_values = solve(PRACTICE).values
    grade_question = deepcopy(PRACTICE)
    grade_question["_solver_values"] = verified_values
    grade_prompt = prompts.grade_messages(
        TOPIC, grade_question, "学生答案", hints_used=0, micro=False, prior_attempts=[]
    )[-1]["content"]
    check('"rop": 180' in grade_prompt and '"std_lt": 18.0' in grade_prompt, "批改提示词使用 Python 复核值作为权威数值源")

    wrong = deepcopy(PRACTICE)
    wrong["reference_values"]["rop"] = 215
    wrong["reference_values"]["no_stockout_probability"] = 0.95
    rejected = solve(wrong)
    check(rejected.status == "failed" and "不一致" in rejected.reason, "T10 自洽但错误的参考答案被拒绝")

    unsupported = solve({"question_type": "eoq", "reference_values": {"q": 1}})
    check(unsupported.status == "unsupported", "未注册题型返回 unsupported")

    stem_bad = deepcopy(PRACTICE)
    stem_bad["stem"] = stem_bad["stem"].replace("36 kg", "thirty-six kg")
    check(solve(stem_bad).status == "failed", "题干与参数不一致被拒绝")
    missing = deepcopy(PRACTICE)
    missing["parameters"].pop("daily_std")
    check(solve(missing).status == "failed", "缺少必要参数被拒绝")

    source = inspect.getsource(__import__("finalmate.agent", fromlist=["agent"]))
    check("verify_script" not in source, "默认 Agent 不再调用 legacy 脚本执行")


def test_abilities() -> None:
    section("8. 能力体系与微练选题")
    check(len(ABILITY_ORDER) == 19, "内置 19 项能力（10 项 ROP + 9 项通用）")
    check("lead_time" in ABILITY_ORDER and "concept" in ABILITY_ORDER, "ABILITY_ORDER 同时包含 ROP 与通用能力")
    check(all(is_valid_ability(item) for item in ABILITY_ORDER), "能力 ID 全部合法")
    check(abilities_for_error_tags(["波动放大方式错误", "第二问风险窗口用错"]) == ["demand_std", "risk_window"], "错因标签映射到能力")
    plan = build_micro_plan(WRONG["errors"])
    check(plan.mode == "targeted", "T04 错因触发 targeted 微练")
    check(plan.target_abilities == ["demand_std", "risk_window"], "微练目标为累计标准差与风险窗口")
    check("累计需求标准差" in plan.reason and "风险窗口" in plan.reason, "选题理由说明具体能力")
    same = build_micro_plan([])
    check(same.mode == "same_topic" and not same.target_abilities, "无明确错因只出同考点新题，不虚构")
    second = build_plan_from_abilities(["demand_std", "risk_window"], "首轮用了提示")
    check(second.mode == "targeted" and second.target_abilities == ["demand_std", "risk_window"], "T09 第二轮按未验证能力选题")


def test_dedupe() -> None:
    section("12. 题目去重与 T07")
    reference = load_rop_reference(load_docs())
    original = original_from_reference(reference)
    check(original is not None, "原作业 Q4 生成去重签名")
    demo_sig = signature(PRACTICE)
    duplicate, _ = is_duplicate(demo_sig, [], original_signature=original)
    check(not duplicate, "演示仿题 36/9/2.5% 不与原作业 30/10/3% 重复")

    renamed = deepcopy(PRACTICE)
    renamed["question_id"] = "renamed"
    renamed["stem"] = renamed["stem"].replace("A shop", "A bakery")
    duplicate, _ = is_duplicate(
        signature(renamed),
        [seen_record(PRACTICE, kind="practice")["signature"]],
        original_signature=original,
    )
    check(duplicate, "T07 改题号/背景但关键参数相同被拒绝")
    duplicate, _ = is_duplicate(
        demo_sig,
        [seen_record(MICRO, kind="micro", target_abilities=["demand_std", "risk_window"])["signature"]],
        original_signature=original,
    )
    check(not duplicate, "首轮微练与仿题关键参数不同，不是重复")

    seen = seen_record(PRACTICE, kind="practice")
    check(seen["signature_key"] and seen["stem_digest"], "已见题记录包含签名与题干摘要")

    general_seen = seen_record(GENERAL_QUESTION, kind="practice")["signature"]
    different_case = deepcopy(GENERAL_QUESTION)
    different_case["question_id"] = "general-different-case"
    different_case["stem"] = "另一家公司拥有独家专利，请分析其内部条件。"
    different_case["parts"][0]["prompt"] = "换一个案例解释并给出依据。"
    check(
        not is_duplicate(signature(different_case), [general_seen])[0],
        "T15 不同案例但答案/criteria 相同 → 放行",
    )

    changed_answers = deepcopy(GENERAL_QUESTION)
    changed_answers["question_id"] = "general-answers"
    changed_answers["final_answers"]["a"] = "完全不同的答案要点"
    check(
        is_duplicate(signature(changed_answers), [general_seen])[0],
        "T16 题干小问全同但答案变化 → 仍拒绝",
    )

    near_same = deepcopy(GENERAL_QUESTION)
    near_same["question_id"] = "general-near-same"
    near_same["stem"] = near_same["stem"].replace("某研究", "本研究")
    near_same_sig = signature(near_same)
    check(near_same_sig["text"] != general_seen["text"], "近似题文本确有差异")
    check(
        is_duplicate(near_same_sig, [general_seen])[0],
        "题干高度相似、数字/答案/criteria 未变 → 拒绝",
    )

    near_changed_answers = deepcopy(near_same)
    near_changed_answers["final_answers"]["a"] = "不同的答案要点"
    check(
        not is_duplicate(signature(near_changed_answers), [general_seen])[0],
        "近似题但 final_answers 不同 → 放行",
    )

    near_changed_criteria = deepcopy(near_same)
    near_changed_criteria["parts"][0]["criteria"] = ["不同的评分要点"]
    check(
        not is_duplicate(signature(near_changed_criteria), [general_seen])[0],
        "近似题但 criteria 不同 → 放行",
    )

    operator_left = deepcopy(GENERAL_QUESTION)
    operator_left["question_id"] = "operator-left"
    operator_left["stem"] = "若检验得到 p<0.05，是否拒绝原假设？请说明依据。"
    operator_right = deepcopy(operator_left)
    operator_right["question_id"] = "operator-right"
    operator_right["stem"] = operator_left["stem"].replace("p<0.05", "p>0.05")
    check(
        not is_duplicate(
            signature(operator_right),
            [seen_record(operator_left, kind="practice")["signature"]],
        )[0],
        "p<0.05 与 p>0.05 不被视为同一题",
    )



def test_ability_isolation() -> None:
    section("9. v0.5.2 兼容检查：能力按题型隔离与 model_correct 分组")
    check(set(ABILITY_REGISTRY) == {"rop_normal", "general"}, "ABILITY_REGISTRY 包含两种题型")
    check(len(ABILITY_REGISTRY["rop_normal"]) == 10 and len(ABILITY_REGISTRY["general"]) == 9, "能力注册表按题型隔离（10/9）")

    general_session = new_session(GENERAL_TOPIC)
    start_question(general_session, "practice", GENERAL_QUESTION, "unsupported")
    record_grade(
        general_session, kind="practice", question=GENERAL_QUESTION,
        answer="学生答案", grade=GENERAL_GRADE_OK,
    )
    general_snap = ability_snapshot(general_session)
    names = {item["name"] for item in general_snap["items"]}
    check("概念辨析" in names and "逻辑论证" in names, "通用题证据卡包含通用能力")
    check("提前期组成" not in names and "再订货点计算" not in names, "通用题证据卡不混入 ROP 能力")
    check(
        any(item["status"] == "model_correct" for item in general_snap["buckets"]["model_correct"]),
        "model_correct 进入独立分组",
    )
    check(
        all(item["status"] != "model_correct" for item in general_snap["buckets"]["pending"]),
        "model_correct 不归入待验证",
    )

    rop_session = new_session(TOPIC)
    start_question(rop_session, "practice", PRACTICE, "verified")
    record_grade(rop_session, kind="practice", question=PRACTICE, answer="答案", grade=CORRECT)
    rop_snap = ability_snapshot(rop_session)
    rop_names = {item["name"] for item in rop_snap["items"]}
    check("提前期组成" in rop_names, "ROP 题证据卡包含 ROP 能力")
    check("概念辨析" not in rop_names, "ROP 题证据卡不混入通用能力")


def test_language_demo() -> None:
    section("10. v0.5.2 兼容检查：语言继承与演示默认")
    docs = load_docs()
    check(detect_language(docs) == "English", "示例作业语言检测为 English")
    chinese_doc = PDFDocument(
        key="cn", name="cn.pdf", data=b"", page_count=1,
        pages=["假设检验中 p 值小于显著性水平时拒绝原假设。"],
    )
    check(detect_language({"homework": chinese_doc}) == "中文", "中文作业语言检测为中文")
    check(resolve_language("auto", docs) == "English", "auto 继承原作业 English")
    check(resolve_language("中文", docs) == "中文", "手动切换中文")
    check(resolve_language("English", docs) == "English", "手动切换 English")
    check(demo_default_for_source(True) is True, "T24 内置示例默认开启演示参数")
    check(demo_default_for_source(False) is False, "T24 上传资料默认关闭演示参数")
    chinese_prompt = "\n".join(
        message["content"] for message in prompts.practice_messages(
            TOPIC, "sources", "", micro=False, demo_enabled=False, demo_round=0,
            micro_plan=None, prior_questions="", failure_reason="", attempt=1,
            language="中文",
        )
    )
    check("【出题语言】中文" in chinese_prompt, "出题提示词使用继承/手动的语言")


def test_criteria_source() -> None:
    section("11. v0.5.2 兼容检查：criteria_source 与来源降级")
    fake_docs = {
        "solutions": PDFDocument(
            key="criteria", name="criteria.pdf", data=b"", page_count=2,
            pages=["Identify internal strengths and justify your answer.", "The answer is 158."],
        )
    }
    teacher_question = deepcopy(GENERAL_QUESTION)
    teacher_question["parts"][0]["criteria_source"] = "teacher"
    teacher_question["parts"][0]["criteria_evidence"] = {
        "document": "solutions",
        "page": 1,
        "excerpt": "Identify internal strengths and justify your answer.",
    }
    problems = apply_criteria_source(teacher_question, fake_docs)
    check(problems == [] and teacher_question["parts"][0]["criteria_source"] == "teacher", "T25 teacher 证据可在原页核对时保留")

    bad_page = deepcopy(teacher_question)
    bad_page["parts"][0]["criteria_evidence"]["page"] = 99
    apply_criteria_source(bad_page, fake_docs)
    check(
        bad_page["parts"][0]["criteria_source"] == "model_generated"
        and "页码" in bad_page["parts"][0].get("criteria_downgrade_reason", ""),
        "T25 页码越界降级为 model_generated 并记录原因",
    )

    bad_excerpt = deepcopy(teacher_question)
    bad_excerpt["parts"][0]["criteria_evidence"]["excerpt"] = "not present in the page"
    apply_criteria_source(bad_excerpt, fake_docs)
    check(
        bad_excerpt["parts"][0]["criteria_source"] == "model_generated"
        and "核对" in bad_excerpt["parts"][0].get("criteria_downgrade_reason", ""),
        "T25 引用片段无法核对时降级",
    )

    answer_only = deepcopy(teacher_question)
    answer_only["parts"][0]["criteria_evidence"]["page"] = 2
    answer_only["parts"][0]["criteria_evidence"]["excerpt"] = "The answer is 158."
    apply_criteria_source(answer_only, fake_docs)
    check(
        answer_only["parts"][0]["criteria_source"] == "model_generated"
        and "参考答案" in answer_only["parts"][0].get("criteria_downgrade_reason", ""),
        "T25 仅有参考答案不冒充教师评分标准",
    )

    check("criteria_source" in GENERAL_SCHEMA["properties"]["parts"]["items"]["required"], "通用 Schema 要求 criteria_source")
    for source in ("teacher", "reference_inferred", "model_generated", "替代解法"):
        check(source in prompts.GENERAL_GRADE, f"通用批改模板包含来源/替代规则：{source}")


def run_grade(session, question, grade, answer="answer", kind="practice"):
    return record_grade(session, kind=kind, question=question, answer=answer, grade=grade)


def test_state_machine() -> None:
    section("13. 状态机 T01–T06、T09、T12")
    # T01
    s = new_session(TOPIC)
    start_question(s, "practice", PRACTICE, "verified")
    o = run_grade(s, PRACTICE, T01)
    check(o.status_label == "待补充" and o.next_action == "complete", "T01 只答第一问 → 待补充")
    check(o.missing_parts == ["b"], "T01 missing_parts=b")
    check(s.hints_used == 0 and not s.verified, "T01 缺答不计帮助、不验证")

    # T02
    s = new_session(TOPIC)
    start_question(s, "practice", PRACTICE, "verified")
    conflict = deepcopy(T02)
    conflict["_conflict"] = True
    conflict["_conflict_reasons"] = ["a 判定错误但没有对应 error"]
    o = run_grade(s, PRACTICE, conflict)
    check(o.status_label == "待核实" and o.next_action == "review", "T02 冲突重试后 → 待核实")
    check(s.hints_used == 0 and not s.error_tags, "T02 待核实不累计错因/帮助")
    check(not any(records for records in s.ability_evidence.values()), "T02 冲突不写能力证据")

    # T03
    s = new_session(TOPIC)
    start_question(s, "practice", PRACTICE, "verified")
    o = run_grade(s, PRACTICE, T03)
    check(o.status_label == "待核实", "T03 其它合理解法 → 待核实")
    check(o.uncertain_parts == ["b"] and not s.error_tags and s.hints_used == 0, "T03 不记已知错因、不计帮助")

    # T21：一问明确错误 + 一问待核实，纠错反馈已展示 → +1
    t21 = {
        "part_results": [
            part("a", "incorrect", "学生写了 sigma_LT=9x4=36", ["demand_std"]),
            part("b", "uncertain", "另一种窗口写法尚无法确认", ["risk_window"], "需要核对窗口定义"),
        ],
        "correct_parts": [],
        "errors": [
            {"part_id": "a", "ability_id": "demand_std", "issue": "累计标准差错误", "reason": "应为 9xsqrt(4)=18"}
        ],
        "hint_or_followup": "先检查独立需求的方差相加。",
        "error_tag": ["波动放大方式错误"],
    }
    s21 = new_session(TOPIC)
    start_question(s21, "practice", PRACTICE, "verified")
    o21 = run_grade(s21, PRACTICE, t21)
    check(o21.status_label == "待核实", "T21 有错误+待核实 → 待核实")
    check(s21.hints_used == 1, "T21 已展示纠错反馈 → 帮助 +1")
    check(s21.help_events and s21.help_events[-1].source == "grading_feedback", "T21 帮助来源为纠错反馈")

    conflict21 = deepcopy(t21)
    conflict21["_conflict"] = True
    conflict21["_conflict_reasons"] = ["结构冲突"]
    s21b = new_session(TOPIC)
    start_question(s21b, "practice", PRACTICE, "verified")
    o21b = run_grade(s21b, PRACTICE, conflict21)
    check(o21b.conflict and s21b.hints_used == 0, "T21 结构冲突隐藏反馈 → 帮助 +0")

    # T22：同一 part/ability 的两条不同 issue 可以共存；完全相同才判重复
    t22 = {
        "part_results": [
            part("a", "incorrect", "学生把标准差按 L 倍放大，且单位写错", ["demand_std"]),
            part("b", "correct", "窗口 4 天", ["risk_window"]),
        ],
        "correct_parts": [],
        "errors": [
            {"part_id": "a", "ability_id": "demand_std", "issue": "累计标准差错误", "reason": "应为 18"},
            {"part_id": "a", "ability_id": "demand_std", "issue": "单位错误", "reason": "标准差单位应为 kg"},
        ],
        "hint_or_followup": "",
        "error_tag": ["波动放大方式错误"],
    }
    check(validate_grade(t22, PRACTICE) == [], "T22 同能力不同 issue 不判重复")
    duplicate_issue = deepcopy(t22)
    duplicate_issue["errors"][1]["issue"] = "累计标准差错误"
    duplicate_problems = validate_grade(duplicate_issue, PRACTICE)
    check(any("同一问题重复" in item for item in duplicate_problems), "T22 同能力同 issue 判重复")

    # T04
    s = new_session(TOPIC)
    start_question(s, "practice", PRACTICE, "verified")
    o = run_grade(s, PRACTICE, WRONG, answer="first")
    check(o.status_label == "待修正", "T04 首次提交 → 待修正")
    check(len(o.errors) == 2 and o.missing_parts == ["b"], "T04 两个明确错误 + 一项缺答")
    check("漏算整理提前期" not in s.error_tags, "T04 不虚构漏算整理提前期")
    check(s.hints_used == 1, "T04 纠错反馈计 1 次帮助")
    check(s.help_events and s.help_events[-1].source == "grading_feedback", "T06 纠错反馈写入 help_events")
    check(s.ability_status.get("demand_std") == "incorrect", "T04 累计标准差记曾出错")
    check(s.ability_status.get("risk_window") == "incorrect", "T04 风险窗口记曾出错")
    check(s.ability_status.get("lead_time") == "partial", "T04 做对的提前期只记部分证据")

    # T05
    o = run_grade(s, PRACTICE, CORRECT, answer="second")
    check(o.status_label == "提示后改对", "T05 完整改对 → 提示后改对")
    check(o.next_action == "micro_practice", "T05 自动进入微练")
    check(not s.verified, "T05 提示后改对不标记已验证")
    check(s.ability_status.get("demand_std") == "corrected" and s.ability_status.get("risk_window") == "corrected", "T05 能力证据更新为提示后改对")
    check(s.hints_used == 1, "T05 改对提交本身不再增加帮助")

    # T06 主动提示 / 完整解法 / 本题追问 / 重绘
    before = s.hints_used
    check(register_help(s, s.question_id, "active_hint", 2), "T06 主动提示成功计 1 次")
    check(s.hints_used == before + 1, "T06 主动提示后本题计数增加")
    snapshot_before = s.hints_used
    evidence_snapshot(s)
    evidence_snapshot(s)
    check(s.hints_used == snapshot_before, "T06 页面重绘/快照不重复累计")
    check(not register_help(s, "other-question", "active_hint", 2), "T06 非当前题不计入本题")
    check(s.hints_used == snapshot_before, "T06 非当前题计数不变")
    check(register_help(s, s.question_id, "full_solution", 4), "T06 查看完整解法计 1 次")
    check(s.solution_revealed is True, "T06 完整解法标记 solution_revealed")
    check(register_help(s, s.question_id, "question_followup", 4), "T06 作答期间追问计 1 次")
    check(s.hints_used == before + 3, "T06 三种帮助各计 1 次")

    # T09 两轮微练都使用提示
    s9 = new_session(TOPIC)
    start_question(s9, "practice", PRACTICE, "verified")
    run_grade(s9, PRACTICE, WRONG, answer="first")
    run_grade(s9, PRACTICE, CORRECT, answer="second")
    start_question(s9, "micro", MICRO, "verified")
    register_help(s9, s9.question_id, "active_hint", 2)
    o = run_grade(s9, MICRO, MICRO_CORRECT, answer="micro1", kind="micro")
    check(o.status_label == "提示后改对" and o.next_action == "micro_practice", "T09 首轮微练用提示 → 提示后改对，进入第二轮")
    start_question(s9, "micro", MICRO, "verified")
    register_help(s9, s9.question_id, "active_hint", 2)
    o = run_grade(s9, MICRO, MICRO_CORRECT, answer="micro2", kind="micro")
    check(o.status_label == "提示后改对" and o.next_action == "finish", "T09 第二轮用提示 → 结束")
    check(not s9.verified and "未验证" in s9.verification_status, "T09 两轮用提示保留未验证")
    check(s9.micro_round == 2, "T09 微练轮次为 2")

    # 覆盖 ≠ 掌握：只声明部分能力证据
    s_cov = new_session(TOPIC)
    start_question(s_cov, "practice", PRACTICE, "verified")
    partial_grade = {
        "part_results": [
            part("a", "correct", "只写了 L=4", ["lead_time"]),
            part("b", "correct", "窗口 4 天", ["risk_window"]),
        ],
        "correct_parts": [],
        "errors": [],
        "hint_or_followup": "",
        "error_tag": [],
    }
    o = run_grade(s_cov, PRACTICE, partial_grade)
    check(o.status_label == "独立答对", "覆盖测试：整体独立答对")
    check(s_cov.ability_status.get("lead_time") == "independent", "只声明 lead_time 时仅该能力独立")
    check(s_cov.ability_status.get("demand_std") == "pending", "未提供证据的 demand_std 仍待验证")

    # T12 迁移摘要
    s.seen_questions.append(seen_record(PRACTICE, kind="practice"))
    fresh = begin_migration_round(s, PRACTICE, "verified")
    check(fresh.previous_round is not None, "T12 迁移保留上一轮摘要")
    check(fresh.seen_questions and fresh.seen_questions[0]["question_id"] == "demo-practice", "T12 迁移保留已见题")
    check(fresh.hints_used == 0 and not fresh.ability_evidence, "T12 迁移新题重置提示与能力证据")
    check(fresh.stage == "practice", "T12 迁移进入新练习")


def test_llm_retries() -> None:
    section("14. LLM 调用失败与 JSON 校验重试")

    class Message:
        def __init__(self, content):
            self.content = content

    class Choice:
        def __init__(self, content):
            self.message = Message(content)

    class Response:
        def __init__(self, content):
            self.choices = [Choice(content)]

    class Completions:
        def __init__(self):
            self.calls = 0

        def create(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("temporary network error")
            return Response("ok")

    class Chat:
        def __init__(self):
            self.completions = Completions()

    class FakeClient:
        def __init__(self):
            self.chat = Chat()

    client = LLMClient(LLMConfig("fake-key"))
    fake = FakeClient()
    client._client = fake
    text = client.chat([{"role": "user", "content": "hi"}], temperature=0.7, max_tokens=16)
    check(text == "ok" and fake.chat.completions.calls == 2, "API 失败自动重试一次")

    calls = {"n": 0}

    def fake_chat(messages, *, temperature, max_tokens, json_mode=False):
        calls["n"] += 1
        return "not json" if calls["n"] == 1 else '{"value": 7}'

    client.chat = fake_chat
    schema = {"type": "object", "required": ["value"], "properties": {"value": {"type": "integer"}}}
    data = client.chat_json([{"role": "user", "content": "json"}], schema, temperature=0.2, max_tokens=64)
    check(data == {"value": 7} and calls["n"] == 2, "JSON 校验失败重试一次并接受合法结果")
    parsed = parse_json_response('```json\n{"a": 1}\n```')
    check(parsed == {"a": 1}, "解析 Markdown 代码块中的 JSON")

    captured = {}

    class CaptureCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            return Response("ok")

    class CaptureChat:
        completions = CaptureCompletions()

    class CaptureClient:
        chat = CaptureChat()

    reasoning_client = LLMClient(LLMConfig("fake-key", reasoning_effort="none"))
    reasoning_client._client = CaptureClient()
    reasoning_client.chat([{"role": "user", "content": "hi"}], temperature=0.2, max_tokens=64)
    check(captured.get("extra_body") == {"reasoning_effort": "none"}, "推理模型 reasoning_effort 透传")

    class LengthChoice:
        def __init__(self, content, finish):
            self.message = Message(content)
            self.finish_reason = finish

    class LengthCompletions:
        def __init__(self, finishes, contents=None):
            self.finishes = list(finishes)
            self.contents = list(contents) if contents else ["partial"] * len(self.finishes)
            self.calls = 0

        def create(self, **kwargs):
            self.calls += 1
            finish = self.finishes.pop(0)
            content = self.contents.pop(0)
            return type("R", (), {"choices": [LengthChoice(content, finish)]})()

    class LengthClient:
        def __init__(self, finishes, contents=None):
            self.chat = type("C", (), {"completions": LengthCompletions(finishes, contents)})()

    length_client = LLMClient(LLMConfig("fake-key"))
    length_fake = LengthClient(["length", "stop"])
    length_client._client = length_fake
    result = length_client.chat([{"role": "user", "content": "hi"}], temperature=0.7, max_tokens=64)
    check(result == "partial" and length_fake.chat.completions.calls == 2, "finish_reason=length 自动重试一次")

    empty_client = LLMClient(LLMConfig("fake-key"))
    empty_client._client = LengthClient(["length", "length"], ["", ""])
    try:
        empty_client.chat([{"role": "user", "content": "hi"}], temperature=0.7, max_tokens=64)
        check(False, "空内容应报错")
    except Exception as exc:
        check("finish_reason=length" in str(exc), "空内容报错携带 finish_reason")

    still_length = LLMClient(LLMConfig("fake-key"))
    still_fake = LengthClient(["length", "length"])
    still_length._client = still_fake
    result = still_length.chat([{"role": "user", "content": "hi"}], temperature=0.7, max_tokens=64)
    check(result == "partial" and still_fake.chat.completions.calls == 2, "两次均 length 时保留部分内容并记录告警")


def test_practice_generation() -> None:
    section("15. 出题重生成、T07/T08/T10 与演示参数")

    docs = load_docs()

    class OneQuestionClient:
        def __init__(self, question):
            self.question = question
            self.calls = 0

        def chat_json(self, messages, schema, **kwargs):
            self.calls += 1
            return deepcopy(self.question)

    client = OneQuestionClient(PRACTICE)
    question, solver, attempts = generate_practice(
        client, TOPIC, docs, micro=False, demo_enabled=True, prior_questions=[]
    )
    check(attempts == 1 and solver.status == "verified", "首道仿题一次通过并可信复核")
    check(question["question_id"].startswith("demo-practice-"), "题目 ID 被规范化为稳定签名")

    # 失败重生成：错误参考值 → 正确参考值
    class RetryClient:
        def __init__(self):
            self.calls = 0

        def chat_json(self, messages, schema, **kwargs):
            self.calls += 1
            if self.calls == 1:
                bad = deepcopy(PRACTICE)
                bad["reference_values"]["rop"] = 215
                return bad
            return deepcopy(PRACTICE)

    retry = RetryClient()
    question, solver, attempts = generate_practice(retry, TOPIC, docs, micro=False, demo_enabled=False, prior_questions=[])
    check(attempts == 2 and retry.calls == 2 and solver.status == "verified", "可信复核失败自动重生成一次")

    # T07：重复题自动重生一次仍重复 → 抛错
    seen = [seen_record(PRACTICE, kind="practice")]
    dup_client = OneQuestionClient(PRACTICE)
    try:
        generate_practice(dup_client, TOPIC, docs, micro=False, demo_enabled=False, prior_questions=seen)
    except PracticeGenerationError as exc:
        check(exc.duplicate and dup_client.calls == 2, "T07 重复题自动重生一次后拒绝")
    else:
        check(False, "T07 重复题应被拒绝")

    # T08：失败不增加轮次；成功后只增加一轮
    session = new_session(TOPIC)
    start_question(session, "practice", PRACTICE, "verified")
    run_grade(session, PRACTICE, WRONG, answer="first")
    run_grade(session, PRACTICE, CORRECT, answer="second")
    before_attempts = len(session.attempts)
    before_status = session.status_label
    check(session.micro_round == 0, "T08 微练生成前轮次为 0")
    # 模拟生成失败：不调用 start_question
    check(session.micro_round == 0 and len(session.attempts) == before_attempts, "T08 失败不增加轮次/不丢证据")
    start_question(session, "micro", MICRO, "verified")
    check(session.micro_round == 1 and len(session.attempts) == before_attempts, "T08 成功后只增加一轮且保留上一题证据")
    check(session.status_label == before_status, "T08 微练开始后保留上一题状态")

    # T10：Schema 与默认流程都不再依赖模型脚本
    check("verification_code" not in PRACTICE_SCHEMA["properties"], "T10 出题 Schema 无 verification_code")
    check("verify_script" not in inspect.getsource(__import__("finalmate.agent", fromlist=["agent"])), "T10 Agent 不执行模型 Python")

    # T13：演示参数只用于首题/首轮，第二轮换参
    p1 = "\n".join(m["content"] for m in prompts.practice_messages(
        TOPIC, "sources", "", micro=True, demo_enabled=True, demo_round=1,
        micro_plan=None, prior_questions="", failure_reason="", attempt=1,
    ))
    p2 = "\n".join(m["content"] for m in prompts.practice_messages(
        TOPIC, "sources", "", micro=True, demo_enabled=True, demo_round=2,
        micro_plan=None, prior_questions="", failure_reason="", attempt=1,
    ))
    p_off = "\n".join(m["content"] for m in prompts.practice_messages(
        TOPIC, "sources", "", micro=True, demo_enabled=False, demo_round=1,
        micro_plan=None, prior_questions="", failure_reason="", attempt=1,
    ))
    check("standard deviation of 6 kg" in p1 and "5 days" in p1, "T13 首轮微练使用 6kg/5天固定参数")
    check("standard deviation of 7 kg" in p2 and "6 days" in p2, "T13 第二轮微练换成 7kg/6天")
    check("数值必须完全一致" not in p_off, "T13 关闭演示模式后不再注入固定参数")


class FakeCorpusClient:
    def __init__(self, fail_docs: set[str] | None = None):
        self.fail_docs = fail_docs or set()
        self.calls: list[str] = []

    def chat_json(self, messages, schema, **kwargs):
        text = "\n".join(message.get("content", "") for message in messages)
        doc_match = re.search(r"doc_id:\s*(\S+)", text)
        role_match = re.search(r"role:\s*(slides|homework|solutions)", text)
        doc_id = doc_match.group(1) if doc_match else "doc_1"
        role = role_match.group(1) if role_match else "slides"
        self.calls.append(doc_id)
        if doc_id in self.fail_docs:
            raise RuntimeError(f"模拟 {doc_id} 提炼失败")
        return {
            "material_summary": f"{doc_id} 的模拟摘要，足够长。",
            "topics": [
                {
                    "id": f"topic-{doc_id}",
                    "profile": "general",
                    "title": "模拟考点",
                    "title_en": "Mock topic",
                    "summary": "用于批量提炼单元测试的考点。",
                    "evidence_refs": [{"doc_id": doc_id, "role": role, "pages": [1]}],
                    "ability_ids": ["concept"],
                    "homework_refs": [],
                    "answer_requirements": ["说明依据"],
                    "key_formulas": ["$$x=y$$"],
                }
            ],
        }


def _merge_topic(topic_id: str, doc_id: str, *, formula: str = "F", ability: str = "concept") -> dict:
    return {
        "id": topic_id,
        "profile": "general",
        "title": "相似标题",
        "title_en": "Similar",
        "summary": "用于合并边界测试。",
        "evidence_refs": [{"doc_id": doc_id, "role": "slides", "pages": [1]}],
        "ability_ids": [ability],
        "homework_refs": [],
        "answer_requirements": ["x"],
        "key_formulas": [formula],
    }


def test_corpus_roles_and_batches() -> None:
    section("16. v0.6 兼容检查：角色判定、单文件失败、超长分批")
    slide_pdf = PDFDocument(key="s", name="lecture6_slides.pdf", data=b"", page_count=1, pages=["Lecture 6 Inventory Control"])
    homework_pdf = PDFDocument(key="h", name="homework2.pdf", data=b"", page_count=1, pages=["Homework 2 Problem 4"])
    notes_pdf = PDFDocument(key="n", name="notes.pdf", data=b"", page_count=1, pages=["Some notes"])
    conflict_pdf = PDFDocument(key="c", name="答案.pdf", data=b"", page_count=1, pages=["Homework 2"])
    slide_decision = corpus.detect_role(slide_pdf.name, slide_pdf)
    homework_decision = corpus.detect_role(homework_pdf.name, homework_pdf)
    notes_decision = corpus.detect_role(notes_pdf.name, notes_pdf)
    conflict_decision = corpus.detect_role(conflict_pdf.name, conflict_pdf)
    check(slide_decision.role == "slides" and slide_decision.confidence == "high", "角色：文件名+首屏一致判为 slides/high")
    check(homework_decision.role == "homework", "角色：homework 文件名/首屏判为 homework")
    check(notes_decision.confidence == "low" and notes_decision.role == "slides", "角色：无依据时低置信度待确认")
    check(conflict_decision.confidence == "low", "角色：文件名与首屏冲突时低置信度")

    entry = corpus.make_document(
        notes_pdf, doc_id="doc_notes", role="slides",
        role_confidence="low", role_source="default",
    )
    check(entry.needs_confirmation and entry.status_label == "待确认", "低置信度文件标记待确认")
    entry.role = "homework"
    entry.role_confirmed = True
    client = FakeCorpusClient()
    topics = corpus.extract_document_topics(client, entry)
    check(topics and topics[0]["evidence_refs"][0]["role"] == "homework", "角色修正后重新提炼使用新 role")
    check(topics[0]["evidence_refs"][0]["doc_id"] == "doc_notes", "evidence_refs 带 doc_id")

    good = corpus.make_document(homework_pdf, doc_id="doc_good", role="homework", role_confidence="high")
    bad_pdf = PDFDocument(key="b", name="bad.pdf", data=b"", page_count=1, pages=["Bad"])
    bad = corpus.make_document(bad_pdf, doc_id="doc_bad", role="homework", role_confidence="high")
    failure = corpus.extract_corpus_topics(FakeCorpusClient({"doc_bad"}), [good, bad], max_workers=1)
    check(good.status == "done" and bad.status == "failed", "单文件失败不影响其他文件")
    check("doc_bad" in failure.errors, "失败文件记录错误")
    bad_retry = corpus.extract_corpus_topics(FakeCorpusClient(), [bad], max_workers=1)
    check(bad.status == "done" and bad_retry.topics, "失败文件可单独重试成功")

    long_pdf = PDFDocument(
        key="l", name="long.pdf", data=b"", page_count=45,
        pages=["Page content " * 500 for _ in range(45)],
    )
    long_entry = corpus.make_document(long_pdf, doc_id="doc_long", role="slides", role_confidence="high")
    long_client = FakeCorpusClient()
    long_topics = corpus.extract_document_topics(long_client, long_entry)
    check(long_entry.batched and len(long_client.calls) >= 3, "≥40 页触发分批提炼（3 批）")
    check(bool(long_topics) and long_topics[0].get("batched"), "分批提炼结果可用且标记 batched")


def test_corpus_merge_and_quota() -> None:
    section("17. v0.6 兼容检查：双门槛合并、拆开、配额独立性")
    first = _merge_topic("t1", "doc_1", formula="F1", ability="concept")
    second = _merge_topic("t2", "doc_2", formula="F1", ability="concept")
    merged, log = corpus.merge_topics([first, second], cross_file_only=True)
    check(len(merged) == 1 and merged[0].get("merged"), "同概念、同题型且公式有交集 → 合并")
    check(len(merged[0].get("evidence_refs", [])) == 2, "合并项并列全部出处")
    check(bool(merged[0].get("merge_basis")), "合并项显示合并依据")
    split, _ = corpus.split_topic(merged, merged[0]["id"])
    check(len(split) == 2 and not any(topic.get("merged") for topic in split), "合并项可拆开恢复独立考点")

    different = _merge_topic("t3", "doc_3", formula="F2", ability="reasoning")
    no_merge, _ = corpus.merge_topics([first, different], cross_file_only=True)
    check(len(no_merge) == 2, "标题相似但公式/能力不同 → 不合并")
    same_ability = _merge_topic("t4", "doc_4", formula="F2", ability="concept")
    ability_merge, _ = corpus.merge_topics([first, same_ability], cross_file_only=True)
    check(len(ability_merge) == 1, "同概念、同题型且能力相同 → 合并")

    quota_entries = [
        corpus.make_document(
            PDFDocument(
                key=f"q{i}", name=f"slides{i}.pdf", data=b"", page_count=40,
                pages=["x" * 1000 for _ in range(40)],
            ),
            doc_id=f"doc_q{i}", role="slides", role_confidence="high",
        )
        for i in range(3)
    ]
    materials = [corpus.document_materials(entry) for entry in quota_entries]
    check(all(len(text) > 30_000 for text in materials), "每份课件按角色独立配额（3.2 万，未按 N 均分）")
    check(sum(len(text) for text in materials) > 80_000, "三份文件各自使用独立配额而非共享总额")
    check(corpus.check_limits(quota_entries, demo=True) == [], "演示上限内不误报")
    over = quota_entries * 7
    check(any("超过上限" in item for item in corpus.check_limits(over)), "超出文件上限明确提示，不静默截断")


def test_evidence_refs_and_cross_file_dedupe() -> None:
    section("18. v0.6 兼容检查：evidence_refs 三处一致与跨文件去重")
    docs = load_docs()
    topic = deepcopy(TOPIC)
    validate_json({"material_summary": "资料摘要足够长，用于 evidence_refs 校验。", "topics": [topic]}, TOPIC_SCHEMA)
    check(True, "Schema 接受 evidence_refs + ability_ids")
    legacy = deepcopy(TOPIC)
    legacy.pop("evidence_refs", None)
    normalized = corpus.normalize_topics({"topics": [legacy]}, docs)
    check(normalized["topics"][0]["evidence_refs"], "旧字段兼容转换为 evidence_refs")
    refs_text = corpus.topic_refs(topic, docs)
    check("rop_slides.pdf" in refs_text and "p.33" in refs_text, "topic_refs 按 doc_id 显示文件名与页码")
    pages = corpus.evidence_pages(topic, "slides", docs)
    check(pages == [33, 34, 35, 36, 37, 38], "预览页从 evidence_refs 读取")

    secret_doc = PDFDocument(
        key="secret", name="secret.pdf", data=b"", page_count=35,
        pages=["SECRET PAGE"] + ["filler"] * 33 + ["TARGET PAGE"],
    )
    narrow = {
        "id": "narrow", "profile": "general", "title": "N", "title_en": "N",
        "summary": "n", "evidence_refs": [{"doc_id": "doc_s", "role": "slides", "pages": [35]}],
        "ability_ids": ["concept"], "homework_refs": [], "answer_requirements": ["x"], "key_formulas": [],
    }
    assembled = corpus.assemble_topic_sources(narrow, {"doc_s": secret_doc})
    check("TARGET PAGE" in assembled and "SECRET PAGE" not in assembled, "装配只装 evidence_refs 相关页")

    text = "某研究得到 p=0.03，显著性水平 0.05。请解释 p 值并给出结论。"
    originals = [original_text_signature(text), original_text_signature(text)]
    new_question = {"question_type": "general", "stem": text, "parts": []}
    check(
        is_duplicate(signature(new_question), [], original_signatures=originals)[0],
        "跨文件同题指纹命中（签名不含 doc_id）",
    )
    check("doc_id" not in signature(new_question) and "doc_id" not in originals[0], "去重签名不含 doc_id")
    same_seen = [
        seen_record(new_question, kind="practice")["signature"],
        seen_record(new_question, kind="practice")["signature"],
    ]
    check(is_duplicate(signature(new_question), same_seen)[0], "两份作业文件中的同一题命中 seen 签名")

    homework_entries = [
        corpus.make_document(
            PDFDocument(
                key="h1", name="hw1.pdf", data=b"", page_count=1,
                pages=["Q1 A shop sells 30 kg per day. Target stockout 3%."],
            ),
            doc_id="doc_h1", role="homework", role_confidence="high",
        ),
        corpus.make_document(
            PDFDocument(
                key="h2", name="hw2.pdf", data=b"", page_count=1,
                pages=["Q1 A shop sells 30 kg per day. Target stockout 3%."],
            ),
            doc_id="doc_h2", role="homework", role_confidence="high",
        ),
    ]
    signatures = corpus.original_signatures(homework_entries)
    check(len(signatures) >= 2, "所有 homework 文件都生成原题指纹")


def test_v061_batch_reliability() -> None:
    section("19. v0.6.1 批量可靠性：角色收紧、摘要门控、装配上限、拆合标记")
    empty_pdf = lambda name: PDFDocument(key="x", name=name, data=b"", page_count=1, pages=[""])
    chapters = corpus.detect_role("chapters.pdf", empty_pdf("chapters.pdf"))
    check(chapters.role == "slides" and chapters.role != "homework", "chapters.pdf 不因 ps 子串被判为作业")
    check(corpus.detect_role("ps1.pdf", empty_pdf("ps1.pdf")).role != "homework", "删除过宽子串 ps")
    check(corpus.detect_role("key.pdf", empty_pdf("key.pdf")).role != "solutions", "删除过宽子串 key")
    check(corpus.detect_role("answer_key.pdf", empty_pdf("answer_key.pdf")).role == "solutions", "answer_key 仍按 answer 判为答案")
    lecture_pdf = PDFDocument(key="l", name="Lecture_6_slides.pdf", data=b"", page_count=1, pages=["Lecture 6 Inventory"])
    check(corpus.detect_role(lecture_pdf.name, lecture_pdf).confidence == "high", "文件名+首屏一致仍判 high")

    medium_pdf = PDFDocument(key="m", name="homework2.pdf", data=b"", page_count=1, pages=["Some notes"])
    medium = corpus.make_document(medium_pdf, doc_id="doc_medium")
    check(medium.role_confidence == "medium" and medium.needs_confirmation and medium.status_label == "待确认", "非 high（medium）需人工确认")
    low = corpus.make_document(empty_pdf("notes.pdf"), doc_id="doc_low")
    check(low.role_confidence == "low" and low.needs_confirmation, "default/low 需人工确认")
    high = corpus.make_document(lecture_pdf, doc_id="doc_high")
    check(high.role_confidence == "high" and not high.needs_confirmation, "high 无需确认")

    check(
        corpus.ROLE_BUDGETS == {"slides": 32_000, "homework": 28_000, "solutions": 20_000},
        "角色独立配额：课件 3.2 万 / 作业 2.8 万 / 答案 2 万",
    )
    long_pdf = PDFDocument(
        key="q", name="long.pdf", data=b"", page_count=50,
        pages=["word " * 800 for _ in range(50)],
    )
    for role, budget in corpus.ROLE_BUDGETS.items():
        entry = corpus.make_document(long_pdf, doc_id=f"doc_{role}", role=role, role_confidence="high")
        material = corpus.document_materials(entry)
        check(len(material) <= budget and "已截断" in material, f"{role} 配额硬上限 {budget}")

    docs = load_docs()
    check(load_rop_reference(docs) is not None, "同字节示例资料哈希可匹配（门控测试前提）")
    check("人工核对" not in build_materials(docs, topic=TOPIC), "未授权时 build_materials 不注入摘要")
    check("人工核对" not in build_topic_sources(TOPIC, docs), "未授权时 build_topic_sources 不注入摘要")
    check("人工核对" in build_materials(docs, topic=TOPIC, allow_reference=True), "显式 allow_reference=True 才注入摘要")
    check("人工核对" in build_topic_sources(TOPIC, docs, allow_reference=True), "显式允许时装配才带摘要")

    class CaptureChat:
        def __init__(self):
            self.messages = []

        def chat(self, messages, *, temperature, max_tokens):
            self.messages.append(messages)
            return "模拟讲解"

    capture = CaptureChat()
    reference_marker = "sigma_LT=10xsqrt(4)"
    explain_topic(capture, TOPIC, docs, allow_reference=False)
    check(reference_marker not in capture.messages[-1][-1]["content"], "同字节上传（allow_reference=False）讲解不注入摘要")
    explain_topic(capture, TOPIC, docs, allow_reference=True)
    check(reference_marker in capture.messages[-1][-1]["content"], "内置示例 allow_reference=True 讲解保留摘要")

    first = _merge_topic("nm1", "doc_1", formula="F1", ability="concept")
    second = _merge_topic("nm2", "doc_2", formula="F1", ability="concept")
    first["no_merge"] = True
    separated, separated_log = corpus.merge_topics([first, second], cross_file_only=True)
    check(len(separated) == 2 and not separated_log, "no_merge 标记阻止合并")
    doc_topics = {"doc_1": [first], "doc_2": [second]}
    corpus.mark_no_merge(doc_topics, ["nm1", "nm2"], True)
    check(first.get("no_merge") and second.get("no_merge"), "拆开标记写入 doc_topics 组件")
    corpus.mark_no_merge(doc_topics, ["nm1", "nm2"], False)
    restored, restored_log = corpus.merge_topics([first, second], cross_file_only=True)
    check(len(restored) == 1 and restored[0].get("merged") and restored_log, "清除 no_merge 后可恢复合并")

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
    check(len(assembled) <= corpus.ASSEMBLY_BUDGET, "装配总额硬上限 30000 字符")
    check("[a.pdf p.4]" in assembled and "[b.pdf p.6]" in assembled, "同一 doc_id 多段 evidence_refs 合并页数后装配")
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
    many_assembled = corpus.assemble_topic_sources(many_topic, many_docs, total_chars=3000)
    check(len(many_assembled) <= 3000, "小预算下不再被 1200 保底突破总额")

    solution_pdf = PDFDocument(
        key="sol", name="solutions.pdf", data=b"", page_count=1,
        pages=[
            "1. Find the optimal order quantity for the shop. "
            "2. Therefore the total cost equals 50 dollars and the solution is complete. "
            "3. Calculate the reorder point given daily demand."
        ],
    )
    solution_entry = corpus.make_document(solution_pdf, doc_id="doc_sol", role="solutions", role_confidence="high")
    solution_sigs = corpus.original_signatures([solution_entry])
    joined = " ".join(sig.get("text", "") for sig in solution_sigs)
    check(len(solution_sigs) == 2, "solutions 仅保留含题目表述标记的答案块")
    check("therefore" not in joined and "find" in joined and "calculate" in joined, "纯解答段落不进入原题指纹")


def test_ppt_conversion() -> None:
    section("20. v0.7 PPT 转换：转换器优先级、缓存、清理与边界")
    import shutil
    import sys
    import tempfile
    import threading
    import time
    import types
    from pathlib import Path
    from unittest import mock

    sample_pdf = (ROOT / "sample_data" / "rop_homework.pdf").read_bytes()
    ppt_convert.clear_cache()

    def write_valid_pdf(src, pdf_path, *, timeout=120):
        Path(pdf_path).write_bytes(sample_pdf)

    # 1. 转换器优先级：PowerPoint COM 优先，命中时不调用 LibreOffice
    calls: list[str] = []

    def fake_com(src, pdf_path, *, timeout=120):
        calls.append("powerpoint")
        write_valid_pdf(src, pdf_path, timeout=timeout)

    def fake_lo(src, pdf_path, *, timeout=120):
        calls.append("libreoffice")
        write_valid_pdf(src, pdf_path, timeout=timeout)

    with mock.patch.object(ppt_convert, "_powerpoint_available", return_value=True), \
            mock.patch.object(ppt_convert, "_find_soffice", return_value="/fake/soffice"), \
            mock.patch.object(ppt_convert, "_convert_with_powerpoint", side_effect=fake_com), \
            mock.patch.object(ppt_convert, "_convert_with_libreoffice", side_effect=fake_lo):
        check(ppt_convert.detect_converter() == "powerpoint", "detect_converter 优先返回 PowerPoint")
        converted = ppt_convert.convert_ppt_to_pdf(b"pptx-priority-bytes", "lecture.pptx")
        check(converted == sample_pdf and calls == ["powerpoint"], "有 PowerPoint COM 时不调用 LibreOffice")

    # 2. 无 PowerPoint 时回退 LibreOffice，并验证 subprocess 命令与输出校验
    calls.clear()
    with mock.patch.object(ppt_convert, "_powerpoint_available", return_value=False), \
            mock.patch.object(ppt_convert, "_find_soffice", return_value="/fake/soffice"):
        check(ppt_convert.detect_converter() == "libreoffice", "无 COM 时 detect_converter 返回 LibreOffice")
        run_calls: list[dict] = []

        def fake_run(command, timeout, capture_output, text, check):
            run_calls.append({"command": command, "timeout": timeout})
            src = Path(command[-1])
            outdir = Path(command[command.index("--outdir") + 1])
            src.with_suffix(".pdf").write_bytes(sample_pdf)
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        with mock.patch.object(ppt_convert.subprocess, "run", side_effect=fake_run):
            result = ppt_convert.convert_ppt_to_pdf(b"pptx-libreoffice-bytes", "slides.ppt")
        command = run_calls[0]["command"] if run_calls else []
        check(
            result == sample_pdf
            and command[:4] == ["/fake/soffice", "--headless", "--convert-to", "pdf"]
            and "--outdir" in command
            and command[-1].endswith("source.ppt")
            and run_calls[0]["timeout"] == 120,
            "LibreOffice 回退使用 --headless --convert-to pdf --outdir，超时 120s",
        )
        # 非 0 退出与坏 PDF 明确报错
        with mock.patch.object(
            ppt_convert.subprocess,
            "run",
            return_value=types.SimpleNamespace(returncode=1, stdout="", stderr="boom"),
        ):
            try:
                ppt_convert.convert_ppt_to_pdf(b"pptx-libreoffice-fail", "slides.ppt")
            except ppt_convert.PPTConversionError as exc:
                check("LibreOffice 转换失败" in str(exc), "LibreOffice 非 0 退出码明确报错")
            else:
                check(False, "LibreOffice 非 0 退出码应报错")

        def fake_bad_run(command, timeout, capture_output, text, check):
            Path(command[-1]).with_suffix(".pdf").write_bytes(b"not a pdf")
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        with mock.patch.object(ppt_convert.subprocess, "run", side_effect=fake_bad_run):
            try:
                ppt_convert.convert_ppt_to_pdf(b"pptx-libreoffice-bad-pdf", "slides.ppt")
            except ppt_convert.PPTConversionError as exc:
                check("PyMuPDF" in str(exc), "LibreOffice 输出坏 PDF 被 PyMuPDF 校验拦截")
            else:
                check(False, "坏 PDF 应被校验拦截")

    # 3. 无转换器时明确报错
    with mock.patch.object(ppt_convert, "_powerpoint_available", return_value=False), \
            mock.patch.object(ppt_convert, "_find_soffice", return_value=None):
        try:
            ppt_convert.detect_converter()
        except ppt_convert.PPTConversionError as exc:
            check("未检测到 PowerPoint / LibreOffice" in str(exc) and "另存为 PDF" in str(exc), "无转换器时明确提示手动另存 PDF")
        else:
            check(False, "无转换器时 detect_converter 应抛 PPTConversionError")
        try:
            ppt_convert.convert_ppt_to_pdf(b"pptx-no-converter", "slides.pptx")
        except ppt_convert.PPTConversionError as exc:
            check("未检测到 PowerPoint / LibreOffice" in str(exc), "无转换器时转换抛明确错误")
        else:
            check(False, "无转换器时转换应抛 PPTConversionError")

    # 4. SHA-256 缓存命中不重复转换（会话缓存 + 模块 LRU）
    ppt_convert.clear_cache()
    session_cache: dict[str, bytes] = {}
    cache_calls = {"n": 0}

    def counting_com(src, pdf_path, *, timeout=120):
        cache_calls["n"] += 1
        write_valid_pdf(src, pdf_path, timeout=timeout)

    with mock.patch.object(ppt_convert, "_powerpoint_available", return_value=True), \
            mock.patch.object(ppt_convert, "_find_soffice", return_value=None), \
            mock.patch.object(ppt_convert, "_convert_with_powerpoint", side_effect=counting_com):
        payload = b"pptx-cache-bytes"
        first = ppt_convert.convert_ppt_to_pdf(payload, "slides.pptx", cache=session_cache)
        second = ppt_convert.convert_ppt_to_pdf(payload, "slides.pptx", cache=session_cache)
        check(
            first == sample_pdf and second == sample_pdf and cache_calls["n"] == 1,
            "同字节重复转换命中会话缓存，不重复启动转换器",
        )
        digest = ppt_convert.source_sha256(payload)
        check(session_cache.get(digest) == sample_pdf, "会话缓存以源字节 SHA-256 为键保存 PDF")
        third = ppt_convert.convert_ppt_to_pdf(payload, "slides.pptx", cache={})
        check(third == sample_pdf and cache_calls["n"] == 1, "模块 LRU 缓存也能命中相同源字节")

    # 5. COM 异常时 Close / Quit / CoUninitialize 清理与临时目录清理
    com_calls = {"close": 0, "quit": 0, "coinit": 0, "couninit": 0, "saveas": None, "open": None}

    class FakePresentation:
        def Close(self):
            com_calls["close"] += 1

        def SaveAs(self, path, fmt):
            com_calls["saveas"] = (path, fmt)
            raise RuntimeError("com boom")

    class FakePresentations:
        Count = 0
        def Open(self, path, **kwargs):
            com_calls["open"] = (path, kwargs)
            return FakePresentation()

    class FakeApplication:
        def __init__(self):
            self.Presentations = FakePresentations()

        def Quit(self):
            com_calls["quit"] += 1

    fake_pythoncom = types.ModuleType("pythoncom")
    fake_pythoncom.CoInitialize = lambda: com_calls.__setitem__("coinit", com_calls["coinit"] + 1)
    fake_pythoncom.CoUninitialize = lambda: com_calls.__setitem__("couninit", com_calls["couninit"] + 1)
    fake_win32com = types.ModuleType("win32com")
    fake_client = types.ModuleType("win32com.client")

    def fake_dispatch_ex(progid):
        com_calls["progid"] = progid
        return FakeApplication()

    fake_client.DispatchEx = fake_dispatch_ex
    fake_win32com.client = fake_client
    def inline_com(command, **kwargs):
        result = {}
        ppt_convert._powerpoint_com_worker(Path(command[-2]), Path(command[-1]), result)
        return types.SimpleNamespace(returncode=int("error" in result), stderr=str(result.get("error", "")))

    temp_root = Path(tempfile.mkdtemp(prefix="fm_ppt_test_"))
    created_dir = temp_root / "work"
    created_dir.mkdir()
    with mock.patch.dict(sys.modules, {"pythoncom": fake_pythoncom, "win32com": fake_win32com, "win32com.client": fake_client}), \
            mock.patch.object(ppt_convert, "_powerpoint_available", return_value=True), \
            mock.patch.object(ppt_convert, "_find_soffice", return_value=None), \
            mock.patch.object(ppt_convert.subprocess, "run", side_effect=inline_com), \
            mock.patch.object(ppt_convert.tempfile, "mkdtemp", return_value=str(created_dir)):
        try:
            ppt_convert.convert_ppt_to_pdf(b"pptx-com-error-bytes", "slides.pptx")
        except ppt_convert.PPTConversionError as exc:
            check("PowerPoint 转换失败" in str(exc) and "com boom" in str(exc), "COM 异常转换为明确错误")
        else:
            check(False, "COM 异常应抛 PPTConversionError")
    check(
        com_calls["progid"] == "PowerPoint.Application"
        and com_calls["coinit"] == 1
        and com_calls["couninit"] == 1
        and com_calls["open"][1].get("ReadOnly") is True
        and com_calls["open"][1].get("WithWindow") is False
        and com_calls["saveas"][1] == 32,
        "COM 参数：DispatchEx / Open(ReadOnly,WithWindow=False) / SaveAs(...,32) / CoInitialize",
    )
    check(com_calls["close"] == 1 and com_calls["quit"] == 1, "COM 异常时仍执行 Close 与 Quit")
    check(not created_dir.exists(), "转换失败后独立临时目录被清理")
    shutil.rmtree(temp_root, ignore_errors=True)

    # T36 用有归属的睡眠子进程验证真实超时，不启动本机 Office。
    run_process = ppt_convert.subprocess.run
    timeout_dirs = []

    def slow_child(command, **kwargs):
        timeout_dirs.append(Path(command[-1]).parent.parent)
        check("--powerpoint" in command, "T36 COM 在独立子进程内执行")
        return run_process([sys.executable, "-c", "import time; time.sleep(10)"], **kwargs)

    with mock.patch.object(ppt_convert.subprocess, "run", side_effect=slow_child):
        try:
            ppt_convert.convert_ppt_to_pdf(b"pptx-timeout-bytes", "slides.pptx",
                                           timeout=0.1, converter="powerpoint")
        except ppt_convert.PPTConversionError as exc:
            check("超时" in str(exc), "T36 子进程超时退出并返回明确错误")
        else:
            check(False, "COM 超时应抛 PPTConversionError")

    check(len(timeout_dirs) == 1 and not timeout_dirs[0].exists(), "T36 子进程超时后临时目录已清理")

    # 7. 100MB 上限与扩展名路由
    check(ppt_convert.MAX_PPT_BYTES == 100 * 1024 * 1024, "单文件上限常量为 100MB")
    big = bytes(ppt_convert.MAX_PPT_BYTES + 1)
    try:
        ppt_convert.convert_ppt_to_pdf(big, "big.pptx")
    except ppt_convert.PPTConversionError as exc:
        check("100MB" in str(exc), "超过 100MB 的 PPT 明确拒绝")
    else:
        check(False, "超过 100MB 应拒绝")
    for name in ("slides.pptm", "slides.ppsm"):
        try:
            ppt_convert.convert_ppt_to_pdf(b"macro-bytes", name)
        except ppt_convert.PPTConversionError as exc:
            check("宏格式" in str(exc), f"{name} 宏格式被拒收")
        else:
            check(False, f"{name} 应被拒收")
    check(ppt_convert.MACRO_EXTENSIONS >= {".pptm"}, "宏格式扩展名集合包含 .pptm")
    for name in ("slides.ppt", "slides.PPTX"):
        check(Path(name).suffix.lower() in ppt_convert.PPT_EXTENSIONS, f"{name} 路由到 PPT 转换")
    ppt_convert.clear_cache()


def main() -> int:
    started = time.perf_counter()
    print("FinalMate v0.9.0 本地自测（不调用真实 LLM）")
    print(f"项目目录：{ROOT}")
    test_imports()
    test_pdf_material()
    test_legacy_sandbox()
    test_schemas_and_grading()
    test_profile_routing()
    test_general_grading()
    test_solvers()
    test_abilities()
    test_ability_isolation()
    test_language_demo()
    test_criteria_source()
    test_dedupe()
    test_state_machine()
    test_llm_retries()
    test_practice_generation()
    test_corpus_roles_and_batches()
    test_corpus_merge_and_quota()
    test_evidence_refs_and_cross_file_dedupe()
    test_v061_batch_reliability()
    test_ppt_conversion()

    elapsed = time.perf_counter() - started
    print("\n" + "=" * 64)
    if FAILED:
        print(f"结果：{PASSED} 项通过，{len(FAILED)} 项失败，用时 {elapsed:.1f}s")
        for item in FAILED:
            print(f"  - {item}")
        return 1
    print(f"结果：全部 {PASSED} 项通过，用时 {elapsed:.1f}s")
    print("T14 页面级 AppTest 请单独运行：python apptest_e2e.py")
    print("真实 API 验收请运行：python live_test.py（无 Key 时跳过）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
