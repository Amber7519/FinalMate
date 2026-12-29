"""跨课程路由、求解器结论、进度和本地存档的离线回归。"""
import json
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from finalmate import corpus, progress, prompts
from finalmate.agent import apply_criteria_source, build_topic_sources
from finalmate.dedupe import signature, is_duplicate
from finalmate.llm import LLMClient
from finalmate.config import LLMConfig
from finalmate.materials import detect_language, resolve_language
from finalmate.pdf_utils import PDFDocument
from finalmate.schemas import TOPIC_SCHEMA, ValidationError, validate_json
from finalmate.solvers import solve
from finalmate.state_machine import new_session, start_question, record_grade
from selftest import GENERAL_TOPIC, GENERAL_QUESTION, PRACTICE, MICRO, TOPIC, WRONG, CORRECT, load_docs


class CrossCourse(unittest.TestCase):
    def setUp(self):
        self.docs = {
            "doc_1": PDFDocument("a", "one.pdf", b"pdf-private", 2,
                                 ["English notes " * 100, "评分要求：请结合原文说明理由。"]),
            "doc_2": PDFDocument("b", "two.pdf", b"pdf-other", 1, ["Demonstrate your reasoning."]),
        }
        self.ref = dict(doc_id="doc_1", role="homework", pages=[2])
        self.topic = dict(GENERAL_TOPIC, evidence_refs=[self.ref])

    def test_t29_profiles(self):
        for messages in (prompts.topics_messages(""), prompts.file_topics_messages("a", "slides", "a", "")):
            for name in ("application", "concept", "demand_std", "skill_goals"):
                self.assertIn(name, messages[-1]["content"])
        for topic, wrong in ((self.topic, "demand_std"), (TOPIC, "concept")):
            with self.assertRaises(ValidationError):
                validate_json({"material_summary": "合法长度的文档资料提炼内容", "topics": [
                    dict(topic, ability_ids=[wrong])]}, TOPIC_SCHEMA)

    def test_t29_mixed_profile_retry(self):
        client = LLMClient(LLMConfig(api_key="offline"))
        def reply(ids):
            return json.dumps({"material_summary": "正态需求下的库存控制和安全库存",
                               "topics": [dict(TOPIC, ability_ids=ids)]})
        client.chat = Mock(side_effect=[reply(["interpretation"]), reply(["demand_std", "interpretation"])])
        result = client.chat_json([], deepcopy(TOPIC_SCHEMA), temperature=0, max_tokens=500)
        self.assertEqual(client.chat.call_count, 2)
        self.assertEqual(result["topics"][0]["ability_ids"], ["demand_std"])
        self.assertEqual(result["topics"][0]["_excluded_abilities"], ["interpretation"])

    def test_t29_mixed_abilities_through_batch(self):
        client = LLMClient(LLMConfig(api_key="offline"))
        doc = self.docs["doc_1"]
        entry = corpus.BatchDocument("doc_1", doc.name, doc, "homework")
        topic = dict(TOPIC, ability_ids=["lead_time", "demand_std", "interpretation"],
                     evidence_refs=[self.ref], skill_goals=[
                         dict(ability_id="interpretation", skill="解释数值", success="说明结果"),
                         dict(ability_id="demand_std", skill="累计波动", success="说明独立性")])
        client.chat = Mock(return_value=json.dumps(
            {"material_summary": "模拟原先批量资料出现的跨组能力", "topics": [topic]}))
        batch = corpus.extract_corpus_topics(client, [entry])
        self.assertFalse(batch.errors)
        self.assertEqual(entry.status, "done")
        self.assertEqual(client.chat.call_count, 1)
        self.assertEqual(batch.topics[0]["_excluded_abilities"], ["interpretation"])
        self.assertEqual(set(batch.topics[0]["ability_ids"]), {"lead_time", "demand_std"})
        self.assertEqual([g["ability_id"] for g in batch.topics[0]["skill_goals"]], ["demand_std"])

    def test_long_homework_page_and_example_links(self):
        docs = {"sample_" + k: v for k, v in load_docs().items()}
        docs["solutions"] = docs["sample_solutions"]
        topic = dict(TOPIC, evidence_refs=[dict(doc_id="sample_slides", role="slides", pages=[33])],
                     homework_refs=[], homework_pages=[], solution_pages=[])
        hw = docs["sample_homework"]
        entry = corpus.BatchDocument("sample_homework", hw.name, hw, "homework")
        material = corpus.document_materials(entry)
        sources = build_topic_sources(topic, docs, allow_reference=True)
        for text in (material, sources):
            self.assertIn("What is the reorder point and why?", text.split("[rop_homework.pdf p.2]")[0])
            self.assertIn("delayed by one day", text)
        self.assertIn("[rop_homework_solutions.pdf p.3]", sources)
        self.assertEqual(len(topic["evidence_refs"]), 1)
        self.assertNotIn("rop_homework.pdf", build_topic_sources(topic, docs))
        self.assertNotIn("rop_homework.pdf", build_topic_sources(dict(topic, profile="general"), docs,
                                                                allow_reference=True))
        hw.data += b" changed"
        self.assertNotIn("rop_homework.pdf", build_topic_sources(topic, docs, allow_reference=True))

    def test_page_budget_retains_labels_and_ends(self):
        doc = PDFDocument("doc", "notes.pdf", b"", 3, ["start" + "x"*5000 + "end", "short", "y"*5000+"tail"])
        text = corpus.pages_text(doc, [1, 2, 3], budget=300)
        self.assertLessEqual(len(text), 300)
        for target in ("start", "end", "short", "tail", "已截断", "p.3"):
            self.assertIn(target, text)
        self.assertEqual(corpus.pages_text(doc, [1], budget=0), "")

    def test_t30_language(self):
        self.topic["evidence_refs"].insert(0, dict(doc_id="doc_2", role="slides", pages=[1]))
        self.assertEqual(detect_language(self.docs, self.topic), "中文")
        self.assertEqual(resolve_language("English", self.docs, self.topic), "English")
        self.ref["pages"] = [1]
        self.assertEqual(detect_language(self.docs, self.topic), "English")

    def test_t31_criteria(self):
        evidence = dict(doc_id="doc_1", role="homework", page=2, excerpt="评分要求：请结合原文说明理由。")
        for change in ({}, {"doc_id": "doc_2"}, {"role": "slides"}, {"page": 1},
                       {"excerpt": "评分要求：提交一段文字。"}, {"doc_id": ""}):
            part = dict(criteria_source="teacher", criteria_evidence=evidence | change)
            apply_criteria_source({"parts": [part]}, self.docs, self.topic)
            self.assertEqual(part["criteria_source"], "model_generated" if change else "teacher")
        self.ref["pages"] = [1]
        part = dict(criteria_source="teacher", criteria_evidence=evidence)
        apply_criteria_source({"parts": [part]}, self.docs, self.topic)
        self.assertIn("不属于当前考点", part["criteria_downgrade_reason"])

    def test_t31_refs(self):
        mock = Mock()
        mock.chat_json.return_value = {"topics": [dict(self.topic, evidence_refs=[
            self.ref, dict(self.ref, doc_id="doc_2"), dict(self.ref, role="slides")])]}
        doc = corpus.BatchDocument("doc_1", "one.pdf", self.docs["doc_1"], "homework")
        result = corpus._extract_one_batch(mock, doc, [1], batch_index=1)
        self.assertEqual(result[0]["evidence_refs"], [])

    def test_t32_semantics(self):
        topics = [dict(self.topic, id=name, title=name, title_en=name, ability_ids=["concept", "application"],
                       key_formulas=["x"], evidence_refs=[dict(self.ref, doc_id=name)])
                  for name in ("SWOT", "STP", "Five Forces")]
        for cross in (False, True):
            self.assertEqual(len(corpus.merge_topics(topics, cross_file_only=cross)[0]), 3)
        topics[1]["canonical_concept"] = "市场细分、目标选择和定位"
        topics[1]["concept_aliases"] = ["STP"]
        topics.append(dict(topics[1], id="another", title="STP模型",
                           evidence_refs=[dict(self.ref, doc_id="another")]))
        self.assertEqual(len(corpus.merge_topics(topics, cross_file_only=True)[0]), 3)

    def test_t33_outputs(self):
        for field, value in (("a", "165 kg"), ("a", "180.1"), ("b", "0.975"), ("b", "87.8")):
            q = deepcopy(PRACTICE)
            q["final_answers"][field] = value
            self.assertEqual(solve(q).status, "failed")
        q = deepcopy(MICRO)
        q["final_answers"] = {"a": "5", "b": "18"}
        self.assertEqual(solve(q).status, "failed")
        q = dict(PRACTICE, reference_answer="ROP=165 kg")
        self.assertEqual(solve(q).status, "failed")

    def test_t35_unreadable(self):
        mock = Mock()
        entries = [corpus.BatchDocument(str(i), "bad", PDFDocument("x","bad",b"",i,[" "] * i),
                                        "slides", error="原始错误") for i in range(2)]
        result = corpus.extract_corpus_topics(mock, entries)
        self.assertEqual(result.errors, {"0":"原始错误", "1":"原始错误"})
        mock.chat_json.assert_not_called()

    def test_same_result_different_inputs(self):
        first = dict(GENERAL_QUESTION, stem="计算 2 × 6", parameters={"x": 2, "y": 6}, reference_values={"r": 12})
        second = dict(first, stem="计算 3 × 4", parameters={"x": 3, "y": 4})
        self.assertFalse(is_duplicate(signature(first), [signature(second)])[0])

    def test_save_reload(self):
        session = new_session(TOPIC)
        start_question(session, "practice", PRACTICE, "verified")
        outcome = record_grade(session, kind="practice", question=PRACTICE, answer="215", grade=WRONG)
        journal = {}
        progress.record(journal, session, PRACTICE, "215", outcome)
        key = progress.topic_key(TOPIC)
        workspace = {key: dict(session=session, draft="订正", outcome_practice=outcome,
                               practice_solver=solve(PRACTICE), cfg_api_key="test-secret")}
        entry = corpus.BatchDocument("doc_1", "one.pdf", self.docs["doc_1"], "homework")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.sqlite3"
            progress.save([entry], {}, [], TOPIC["id"], workspace, journal, path)
            self.assertNotIn(b"test-secret", path.read_bytes())
            self.assertNotIn(b"pdf-private", path.read_bytes())
            restored = progress.load([entry], path)
            state = restored["workspace"][key]
            self.assertEqual(state["draft"], "订正")
            self.assertEqual(state["session"], session)
            self.assertEqual(state["outcome_practice"], outcome)
            self.assertEqual(state["practice_solver"], solve(PRACTICE))
            self.assertEqual(progress.describe(TOPIC, restored["workspace"], journal)[0], 0)
            entry.role = "slides"
            self.assertIsNone(progress.load([entry], path))

    def test_review_intervals(self):
        journal, day = {}, date(2026, 1, 1)
        for days in (1, 3, 7, 7):
            session = new_session(TOPIC)
            start_question(session, "practice", PRACTICE, "verified")
            out = record_grade(session, kind="practice", question=PRACTICE, answer="180", grade=CORRECT)
            progress.record(journal, session, PRACTICE, "180", out, day)
            progress.record(journal, session, PRACTICE, "180", out, day)
            day += timedelta(days=days)
            self.assertEqual(progress.describe(TOPIC, {}, journal, day)[1]["复习日期"], day.isoformat())
            self.assertEqual(progress.describe(TOPIC, {}, journal, day)[0], 3)


if __name__ == "__main__":
    unittest.main()
