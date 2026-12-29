"""离线验收。所有数据库、图片和外部响应均为临时测试数据。"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date, timedelta
import base64
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

from finalmate import progress, charts, visuals, library, corpus
from finalmate.config import LLMConfig
from finalmate.llm import LLMClient, LLMError
from finalmate.pdf_utils import png_size, pymupdf, load_pdf_bytes
from finalmate.schemas import TOPIC_SCHEMA
from selftest import TOPIC


class Persistence(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "p001" / "progress.sqlite3"

    def save(self, marker):
        progress.save([], {}, [], marker, {}, {}, self.path)

    def test_two_processes(self):
        script = """
from finalmate import progress
import sys
progress.save([], {}, [], sys.argv[1], {}, {})
assert progress.load([])['selected'] == sys.argv[1]
"""
        def run(name):
            env = dict(os.environ, FINALMATE_DB_PATH=str(self.path.parent.parent / name / self.path.name))
            subprocess.run([sys.executable, "-X", "utf8", "-c", script, name], env=env,
                           cwd=Path(__file__).parent, check=True, timeout=50)
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(run, ("p001", "p002")))
        self.assertEqual(progress.load([], self.path)["selected"], "p001")
        self.assertEqual(progress.load([], self.path.parent.parent / "p002" / self.path.name)["selected"], "p002")

    def test_previous_and_concurrent_writes(self):
        self.save("first")
        self.save("second")
        self.save("second")
        self.assertEqual(progress.load([], self.path, previous=True)["selected"], "first")
        self.assertEqual(progress.load([], self.path)["selected"], "second")
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(self.save, ("a", "b")))
        self.assertEqual({progress.load([], self.path, previous=p)["selected"] for p in (True, False)}, {"a", "b"})

    def test_legacy_schema_and_exact_raw_copy(self):
        self.path.parent.mkdir()
        old = progress.encode([], {}, [], "old", {}, {})
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE courses (course TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            db.execute("INSERT INTO courses VALUES (?,?)", (progress.course_key([]), old))
        db.close()
        self.assertIsNone(progress.load([], self.path, previous=True))
        self.save("new")
        for raw in ('  {"version": 999, "data": "含有中文"}\n', "{oops", "null",
                    old.replace('"workspace": {}', '"workspace": {"a":{}}')):
            with sqlite3.connect(self.path) as db:
                db.execute("UPDATE courses SET payload=?", (raw,))
            db.close()
            with self.assertRaisesRegex(ValueError, "已备份"):
                progress.load([], self.path)
            self.assertIn(raw.encode(), [p.read_bytes() for p in (self.path.parent / "backups").glob("*.json")])
            self.assertEqual(progress.load([], self.path, previous=True)["selected"], "old")
        self.save("recovered")
        self.assertEqual(progress.load([], self.path, previous=True)["selected"], "old")

    def test_backup_failure_preserves_original(self):
        self.save("first")
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE courses SET payload='broken'")
        db.close()
        (self.path.parent / "backups").write_text("blocked")
        with self.assertRaisesRegex(ValueError, "备份失败"):
            self.save("new")
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT payload FROM courses").fetchone()[0], "broken")
        db.close()


class Reliability(unittest.TestCase):
    @patch("finalmate.llm.time.sleep")
    def test_second_truncation_rejects_even_valid_json(self, _sleep):
        client = LLMClient(LLMConfig("test"))
        client._client = Mock()
        call = client._client.chat.completions.create
        call.return_value.choices = [SimpleNamespace(finish_reason="length", message=SimpleNamespace(content='{"ok":1}'))]
        with self.assertRaisesRegex(LLMError, "截断"):
            client.chat_json([], {"type": "object"}, temperature=0, max_tokens=10)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(client.chat([], temperature=0, max_tokens=10), '{"ok":1}')

    def test_copied_schema_filters_on_first_attempt(self):
        client = LLMClient(LLMConfig("test"))
        client.chat = Mock(return_value=json.dumps({"material_summary": "正态需求下的库存控制和安全库存",
                        "topics": [dict(TOPIC, ability_ids=["demand_std", "interpretation"])]}))
        result = client.chat_json([], deepcopy(TOPIC_SCHEMA), temperature=0, max_tokens=500)
        self.assertEqual(result["topics"][0]["ability_ids"], ["demand_std"])
        self.assertEqual(client.chat.call_count, 1)


class Courses(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "progress.db"
        self.day = date(2026, 6, 1)
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((40, 40), "Shared file")
            doc = load_pdf_bytes(pdf.tobytes(), "same.pdf", "pdf1")
        self.entry = corpus.BatchDocument("slides", "same.pdf", doc, "slides")
        self.topic = dict(TOPIC, id="same", evidence_refs=[dict(doc_id="slides", role="slides", pages=[1])])

    def save(self, name, days, **options):
        meta = library.metadata(name, exam=self.day + timedelta(days=days))
        return library.save(meta, [self.entry], [self.topic], {"slides": [self.topic]}, [], "same", {}, {},
                            path=self.path, **options)

    def test_five_courses_same_sources_conflict_and_rollback(self):
        courses = [self.save(f"C{i}", i) for i in range(5)]
        self.assertEqual(len({cid for cid, _ in courses}), 5)
        first = courses[0][0]
        self.save("changed", 2, course_id=first, revision=1)
        with self.assertRaisesRegex(ValueError, "其他会话"):
            self.save("stale", 2, course_id=first, revision=1)
        rev, info, entries, state = library.load(first, previous=True, path=self.path)
        self.assertEqual((rev, info["name"], entries[0].pdf.data), (2, "C0", self.entry.pdf.data))
        self.assertEqual(state["selected"], "same")
        self.assertEqual(library.load(first, path=self.path)[1]["name"], "changed")
        self.assertEqual(library.load(courses[1][0], path=self.path)[1]["name"], "C1")
        self.assertIsNone(progress.load([self.entry], self.path))

    def test_scheduling(self):
        courses = [self.save(f"C{i}", i) for i in (-1, 1, 3, 8, 15)]
        ranked = library.priorities(library.catalog(self.path), self.day)
        for minutes in [5, 15, 34, 35, 54, 55, 90, 720]:
            tasks = library.schedule(ranked, minutes)
            self.assertLessEqual(len(tasks), 3)
            self.assertEqual(sum(t["minutes"] for t in tasks) + 5*(len(tasks) - 1), minutes)
            self.assertEqual(tasks[0]["id"], courses[1][0])
        pinned = courses[-1][0]
        tasks = library.schedule(ranked, 100, skip=[courses[1][0]], pinned=[pinned])
        self.assertEqual(tasks[0]["id"], pinned)
        self.assertNotIn(courses[1][0], [t["id"] for t in tasks])
        library.daily_plan(tasks, path=self.path, today=self.day)
        self.assertEqual(library.daily_plan(path=self.path, today=self.day), tasks)
        self.assertIsNone(library.daily_plan(path=self.path, today=self.day + timedelta(days=1)))


class Visuals(unittest.TestCase):
    def setUp(self):
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=400, height=200)
            page.insert_text((50, 50), "F = ma")
            page.draw_rect((25, 80, 160, 160))
            self.pdf = pdf.tobytes()

    def test_regions_and_bounds(self):
        regions = visuals.regions(self.pdf, 1)
        self.assertIn("疑似公式", [label for _, label in regions])
        self.assertEqual(png_size(visuals.crop_png(self.pdf, 1, (0, 0, 50, 50), 72)), (200, 100))
        for bad in ((0, 0, 0, 4), (-1, 2, 100, 5), (10, 13, 50, 101)):
            with self.assertRaises(visuals.PDFError):
                visuals.crop_png(self.pdf, 1, bad)

    def test_charts(self):
        for name, params in charts.TEMPLATES.items():
            for pos in (1, 2, 3):
                svg, note = charts.chart(name, [p[pos] for p in params])
                ET.fromstring(svg)
                self.assertTrue(note)
            self.assertEqual(charts.chart(name, hint=True), charts.chart(name, [0], hint=True))
        self.assertIn("0.8413", charts.chart("正态分布")[1])
        self.assertIn("60", charts.chart("库存与提前期")[1])
        with self.assertRaises(ValueError):
            charts.chart("正态分布", [0, 0, 0])

    def test_providers(self):
        provider = Mock()
        raw = visuals.crop_png(self.pdf, 1, (25, 0, 75, 100), 72)
        provider.request.return_value = {"choices": [{"message": {"content": "F = ma"}, "finish_reason": "stop"}]}
        self.assertEqual(visuals.ask_image(provider, raw, "?", "核对公式"), "F = ma")
        msg = provider.request.call_args.kwargs["messages"][-1]["content"][-1]["image_url"]["url"]
        self.assertEqual(base64.b64decode(msg.split(",")[1]), raw)
        provider.request.return_value["choices"][0]["finish_reason"] = "length"
        with self.assertRaises(ValueError):
            visuals.ask_image(provider, raw, "?", "核对公式")
        provider.request.return_value = {"data": [{"b64_json": base64.b64encode(raw).decode()}]}
        self.assertEqual(png_size(visuals.illustrate(provider, "图例")), (200, 200))
        provider.request.return_value = {"data": [{"url": "https://example.invalid"}]}
        with self.assertRaises(ValueError):
            visuals.illustrate(provider, "图例")
        with self.assertRaises(ValueError):
            visuals.Provider("http://external.invalid", "model", "key").request("/test")


if __name__ == "__main__":
    unittest.main()
