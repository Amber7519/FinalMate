"""真实模型验收。默认只发送内置示例，--scenario all 另测两份合成课程资料。"""

from __future__ import annotations

import argparse
import sys
import time

from finalmate import corpus
from finalmate.dedupe import seen_record
from finalmate.pdf_utils import PDFDocument
from finalmate.abilities import ABILITY_REGISTRY, build_micro_plan
from finalmate.agent import (
    build_topic_sources,
    explain_topic,
    generate_practice,
    grade_answer,
)
from finalmate.config import LLMConfig, SAMPLE_DATA_DIR
from finalmate.llm import LLMClient, LLMError
from finalmate.materials import example_refs, load_rop_reference, material_health
from finalmate.pdf_utils import load_pdf_path
from finalmate.state_machine import new_session, record_grade, start_question

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SAMPLE_FILES = {
    "slides": "rop_slides.pdf",
    "homework": "rop_homework.pdf",
    "solutions": "rop_homework_solutions.pdf",
}

FIRST_ANSWER = (
    "L=3+1=4，平均需求为 144 kg。标准差为 9×4=36 kg。服务水平为 97.5%，z≈1.96，"
    "ROP=⌈144+1.96×36⌉=215 kg。昨天已经过去一天，所以剩余风险窗口为 3 天。"
)
SECOND_ANSWER = (
    "L=4 天，μ_LT=144 kg。独立需求方差相加，σ_LT=9√4=18 kg。z=Φ⁻¹(0.975)≈1.96，"
    "ROP=⌈144+1.96×18⌉=180 kg，向上取整。"
    "剩余时间为 4+1−1=4 天，剩余库存为 180−15=165 kg。"
    "不缺货概率为 Φ((165−144)/18)≈0.8783。"
)


def timed(label: str, fn):
    started = time.perf_counter()
    result = fn()
    elapsed = time.perf_counter() - started
    print(f"[OK] {label}（{elapsed:.1f}s）")
    return result, elapsed


def show_feedback(outcome):
    for part in outcome.part_results:
        print(f"  {part['part_id']} · {part['verdict']} · {part.get('evidence', '')}")
    for error in outcome.errors:
        print(f"  {error['ability_id']} · {error['issue']} · {error['reason']}")


def run_rop(config) -> int:
    print(f"真实 DeepSeek 验收：model={config.model} base_url={config.base_url}")
    docs = {
        key: load_pdf_path(SAMPLE_DATA_DIR / filename, key)
        for key, filename in SAMPLE_FILES.items()
    }
    reference = load_rop_reference(docs)
    health = material_health(docs, reference)
    print(f"资料：课件 {docs['slides'].page_count} 页 / 作业 {docs['homework'].page_count} 页 / 答案 {docs['solutions'].page_count} 页")
    print(f"人工核对摘要：{'已绑定' if reference else '未绑定'}")
    for warning in health.get("warnings") or []:
        print(f"  [资料提示] {warning}")

    client = LLMClient(config)
    total_started = time.perf_counter()
    try:
        entries = corpus.legacy_entries(docs, is_sample=True)
        for entry in entries:
            entry.doc_id = "sample_" + entry.role
        docs = corpus.documents_map(entries) | {"solutions": docs["solutions"]}
        originals = corpus.original_signatures(entries, reference)
        batch, _ = timed("逐文件提炼", lambda: corpus.extract_corpus_topics(client, entries))
        if batch.errors:
            print("[FAIL] 文件提炼失败", batch.errors)
            return 1
        topics = batch.topics
        if not topics:
            print("[FAIL] 没有提炼出考点")
            return 1
        excluded = set()
        for item in topics:
            allowed = ABILITY_REGISTRY.get(item["profile"], {})
            ids = set(item.get("ability_ids", []))
            if not ids or not ids.issubset(allowed):
                print("[FAIL] 考点能力与题型不符", item["id"], sorted(ids))
                return 1
            excluded.update(item.get("_excluded_abilities", []))
        print(f"  能力分组校验通过 · 已过滤的跨组项 {sorted(excluded) or '无'}")
        topic = max((t for t in topics if t.get("profile") == "rop_normal"),
                    key=lambda t: (bool(t.get("homework_pages")), len(t["evidence_refs"])), default=None)
        if not topic or not topic.get("evidence_refs"):
            print("[FAIL] 提炼结果中没有 profile=rop_normal 的考点：", [t.get("title") for t in topics])
            return 1
        print(f"  考点（共 {len(topics)} 个，选 rop_normal）：{topic.get('title')} · 模型出处 {corpus.topic_refs(topic, docs)}")
        links = example_refs(topic, docs, reference)
        sources = build_topic_sources(topic, docs, allow_reference=True)
        if not links or any(
            f"[{docs[r['doc_id']].name} p.{page}]" not in sources
            for r in links for page in r["pages"]
        ):
            print("[FAIL] 内置示例的题目或答案原页没有进入讲解与出题上下文")
            return 1
        homework = next(e for e in entries if e.role == "homework")
        if any(not all(phrase in text for phrase in ("What is the reorder point and why?", "delayed by one day"))
               for text in (corpus.document_materials(homework), sources)):
            print("[FAIL] 作业 Q4 跨页题干不完整")
            return 1
        print(f"  关联示例 {reference['question_id']} · {corpus.topic_refs({'evidence_refs': links}, docs)}")

        explanation, _ = timed("生成讲解", lambda: explain_topic(client, topic, docs, allow_reference=True))
        print(f"  讲解长度：{len(explanation)} 字符")
        if "sigma" not in explanation and "σ" not in explanation:
            print("  [WARN] 讲解中没有看到 σ 相关公式，请检查模型输出")

        (practice, solver, attempts), _ = timed(
            "生成首道同构仿题 + 可信复核",
            lambda: generate_practice(
                client, topic, docs, micro=False, demo_enabled=True, allow_reference=True, original_signatures=originals
            ),
        )
        print(f"  首题：{practice.get('question_id')} · 生成尝试 {attempts} 次 · 复核 {solver.status}")
        print(f"  复核值：{solver.values}")
        if solver.status != "verified":
            print("[FAIL] 首题没有通过可信复核")
            return 1

        session = new_session(topic)
        start_question(session, "practice", practice, solver.status)
        session.seen_questions.append(seen_record(practice, kind="practice"))
        (first_grade, first_problems), _ = timed(
            "批改首次提交",
            lambda: grade_answer(
                client, topic, practice, FIRST_ANSWER, hints_used=0, micro=False
            ),
        )
        first_outcome = record_grade(
            session, kind="practice", question=practice, answer=FIRST_ANSWER, grade=first_grade
        )
        print(f"  首次批改：{first_outcome.status_label} · 错误 {len(first_outcome.errors)} · 缺答 {first_outcome.missing_parts}")
        show_feedback(first_outcome)
        print(f"  冲突原因：{first_problems or '无'}")
        if first_problems or first_outcome.status_label != "待修正" or session.hints_used != 1:
            print("[FAIL] 首次错误应待修正且计一次帮助")
            return 1
        expected_errors = {"demand_std", "risk_window"}
        if (len(first_outcome.errors) != 2 or
                {e["ability_id"] for e in first_outcome.errors} != expected_errors or
                not first_outcome.missing_parts):
            print("[FAIL] 首次提交应指出累计标准差和风险窗口两处错误，并标记概率缺答")
            return 1

        (second_grade, second_problems), _ = timed(
            "批改完整修正",
            lambda: grade_answer(
                client, topic, practice, SECOND_ANSWER, hints_used=session.hints_used, micro=False,
                prior_attempts=[
                    {"answer": item.answer, "status_label": item.status_label, "hints_used": item.hints_used}
                    for item in session.attempts
                ],
            ),
        )
        second_outcome = record_grade(
            session, kind="practice", question=practice, answer=SECOND_ANSWER, grade=second_grade
        )
        print(f"  第二次批改：{second_outcome.status_label} · 下一步 {second_outcome.next_action}")
        show_feedback(second_outcome)
        print(f"  冲突原因：{second_problems or '无'}")

        if (not second_problems and second_outcome.status_label == "提示后改对"
                and second_outcome.next_action == "micro_practice" and session.hints_used == 1):
            prior_errors: list[dict] = []
            for attempt in session.attempts:
                if attempt.question_id == session.question_id:
                    prior_errors.extend(attempt.grade.get("errors") or [])
            plan = build_micro_plan(prior_errors).to_dict()
            (micro, micro_solver, micro_attempts), _ = timed(
                "生成首轮靶向微练 + 可信复核",
                lambda: generate_practice(
                    client,
                    topic,
                    docs,
                    micro=True,
                    demo_enabled=True,
                    demo_round=1,
                    micro_plan=plan,
                    prior_questions=session.seen_questions,
                    original_signatures=originals,
                    allow_reference=True,
                ),
            )
            print(f"  微练：{micro.get('question_id')} · 尝试 {micro_attempts} 次 · 复核 {micro_solver.status}")
            print(f"  微练参数：{micro.get('parameters')}")
            if micro_solver.status != "verified" or set(plan["target_abilities"]) != expected_errors:
                print("[FAIL] 靶向能力或复核状态不符合预期", plan["target_abilities"])
                return 1
            start_question(session, "micro", micro, micro_solver.status)
            session.seen_questions.append(seen_record(micro, kind="micro", target_abilities=plan["target_abilities"]))
            answer = "独立日需求方差相加，累计标准差为 6√9 = 18 kg。剩余风险窗口为配送5天+整理1天+延迟1天−已过2天=5天。"
            (grade, problems), _ = timed("提交微练", lambda: grade_answer(
                client, topic, micro, answer, hints_used=session.hints_used, micro=True))
            outcome = record_grade(session, kind="micro", question=micro, answer=answer, grade=grade)
            show_feedback(outcome)
            if (problems or outcome.status_label != "独立答对" or session.stage != "done"
                    or session.hints_used or session.total_hints_used != 1
                    or any(session.ability_status.get(a) != "verified" for a in plan["target_abilities"])):
                print("[FAIL] 微练未完成独立验证", outcome.status_label, session.ability_status, problems)
                return 1
            print("[PASS] 微练零提示通过，两项薄弱能力已有新题证据。")
        else:
            print("[FAIL] 完整修正后没有进入微练")
            return 1

        elapsed = time.perf_counter() - total_started
        print(f"\n真实 API 验收流程完成，总耗时 {elapsed:.1f}s。")
        print("请人工确认：逐问反馈是否无虚构错误、能力证据是否与作答一致。")
        return 0
    except LLMError as exc:
        print(f"[FAIL] LLM 调用失败：{exc}")
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] 验收流程异常：{exc}")
        return 1


CASES = {
    "calculation": "管理会计作业。仅考查盈亏平衡销量。单位贡献毛益为售价减单位变动成本，"
                   "将固定成本除以单位贡献毛益并向上取整。例题固定成本3000元，售价50元，变动成本20元。"
                   "评分要求：说明单位贡献毛益，列式并解释整数销量。",
    "open": "营销管理作业。仅考查市场细分的应用。根据消费者需求差异提出客群划分及产品建议。"
            "例题：校园咖啡店同时服务早课学生和晚间自习学生。评分要求：说明细分依据，引用案例事实，解释方案如何适应需求。"
}


def run_general(config, case):
    client = LLMClient(config)
    text = CASES[case]
    doc = PDFDocument("doc_1", case + ".pdf", text.encode(), 1, [text])
    entries = [corpus.BatchDocument("doc_1", doc.name, doc, "homework")]
    batch = corpus.extract_corpus_topics(client, entries)
    if batch.errors or not batch.topics:
        raise ValueError(f"提炼失败 {batch.errors}")
    topic = batch.topics[0]
    if topic.get("profile") != "general" or not topic.get("homework_pages"):
        raise ValueError("课程路由或页码错误")
    question, solver, _ = generate_practice(client, topic, corpus.documents_map(entries),
        demo_enabled=False, original_signatures=corpus.original_signatures(entries))
    if solver.status != "unsupported":
        raise ValueError("通用题不可标成程序验证")
    # 盲答调用只看到学生可见题文。此烟雾测试检查接口与证据分级，不衡量真实学习效果。
    prompt = question["stem"] + "\n" + "\n".join(p["prompt"] for p in question["parts"])
    answer = client.chat([{"role": "user", "content": "逐问作答，说明推导和依据。\n" + prompt
                          + "\n" + "\n".join(question["answer_requirements"])}],
                         temperature=0.2, max_tokens=1600)
    session = new_session(topic)
    start_question(session, "practice", question, solver.status)
    grade, problems = grade_answer(client, topic, question, answer, hints_used=0, micro=False)
    out = record_grade(session, kind="practice", question=question, answer=answer, grade=grade)
    print(case, out.status_label, session.ability_status, problems)
    return int(bool(problems or not out.is_correct or session.verified
                    or "model_correct" not in session.ability_status.values()))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=["rop", *CASES, "all"], default="rop")
    scenario = parser.parse_args().scenario
    config = LLMConfig.from_env()
    if not config.ready:
        print("SKIP 未配置 API Key，未运行真实验收。")
        return 2
    failures = []
    for item in (["rop", *CASES] if scenario == "all" else [scenario]):
        try:
            status = run_rop(config) if item == "rop" else run_general(config, item)
        except Exception as exc:
            print(f"[FAIL] {item} {exc}")
            status = 1
        if status:
            failures.append(item)
    if failures:
        print("未通过场景", failures)
    else:
        print("所选场景全部通过")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
