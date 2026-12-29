"""跨课程离线流程测试。模拟模型不衡量真实批改准确率。"""
import unittest
from copy import deepcopy

from finalmate import agent, prompts
from finalmate.dedupe import seen_record
from finalmate.abilities import build_micro_plan
from finalmate.schemas import validate_json
from finalmate.state_machine import new_session, start_question, record_grade, ability_snapshot


class CrossCourse(unittest.TestCase):
    def chat_json(self, messages, schema, **kwargs):
        self.prompt = messages[-1]["content"]
        for unrelated in ("DOTE6100", "rop_normal", "累计需求标准差"):
            self.assertNotIn(unrelated, self.prompt)
        validate_json(self.payload, schema)
        return deepcopy(self.payload)

    def test_routing(self):
        self.assertFalse(agent.is_rop_topic({"title": "Property rights", "profile": "general"}))
        self.assertFalse(agent.is_rop_topic({"title": "Reorder point", "profile": "general"}))
        self.assertFalse(agent.is_rop_topic({"title": "Reorder point under EOQ"}))
        self.assertTrue(agent.is_rop_topic({"title": "任意标题", "profile": "rop_normal"}))
        self.assertTrue(agent.is_rop_topic({"title": "正态需求下的再订货点", "profile": "rop_normal"}))

    def test_courses(self):
        for title, ability, stem, criterion, wrong, second in [
            ("假设检验", "interpretation", "双尾检验得到 p=0.03，显著性水平为 0.05。",
             "拒绝原假设，p 值不表示原假设为真的概率", "原假设有3%概率成立", "检验得到 p=0.02，显著性水平为 0.05。"),
            ("SWOT 分析", "application", "企业拥有独家专利。", "内部有利因素属于优势",
             "属于外部机会", "企业拥有领先的自研技术。"),
        ]:
            with self.subTest(title=title):
                topic = {"title": title, "profile": "general"}
                self.assertNotIn("ROP", prompts.explain_messages(topic, stem)[1]["content"])
                session = new_session(topic)
                part = dict(part_id="a", label="(a)", prompt="请解释并给出依据。",
                            criteria=[criterion], ability_ids=[ability],
                            criteria_source="model_generated", criteria_evidence={})
                question = dict(question_type="general", question_id="q", stem=stem, parts=[part],
                                parameters={}, reference_values={}, final_answers={"a": criterion},
                                reference_answer=criterion, answer_requirements=["说明原因"],
                                reused_requirements=["说明原因"], target_error_tags=[], difficulty="same")
                self.payload = question
                q, result, _ = agent.generate_practice(self, topic, {})
                session.seen_questions.append(seen_record(q, kind="practice"))
                self.assertTrue(session.seen_questions)
                self.assertEqual(result.status, "unsupported")
                start_question(session, "practice", q, result.status)
                error = dict(part_id="a", ability_id=ability, issue="错误归类", reason=criterion)
                for kind, answer in [("practice", wrong), ("practice", criterion), ("micro", criterion)]:
                    if kind == "micro":
                        self.payload = dict(question, stem=second)
                        plan = build_micro_plan([error]).to_dict()
                        self.assertEqual(plan["target_abilities"], [ability])
                        q, result, _ = agent.generate_practice(self, topic, {}, micro=True,
                            prior_questions=session.seen_questions, micro_plan=plan)
                        session.seen_questions.append(seen_record(q, kind="micro"))
                        start_question(session, kind, q, result.status)
                    correct = answer == criterion
                    self.payload = dict(part_results=[dict(part_id="a", evidence=answer,
                        verdict="correct" if correct else "incorrect", ability_ids=[ability], review_note="")],
                        correct_parts=[], errors=[] if correct else [error], hint_or_followup="",
                        error_tag=[] if correct else ["错误归类"])
                    grade, problems = agent.grade_answer(self, topic, q, answer,
                        hints_used=session.hints_used, micro=kind == "micro")
                    self.assertIn(criterion, self.prompt)
                    self.assertFalse(problems)
                    outcome = record_grade(session, kind=kind, question=q, answer=answer, grade=grade)
                    self.assertEqual(outcome.next_action, "finish" if kind == "micro"
                                     else "micro_practice" if correct else "revise")
                self.assertFalse(session.verified)
                self.assertEqual(session.ability_status, {ability: "model_correct"})
                self.assertEqual(len(ability_snapshot(session)["items"]), 1)


if __name__ == "__main__":
    unittest.main()
