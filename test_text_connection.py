"""主文字模型连接测试。用本机回环接口走真实 SDK，不访问外部模型或用户数据库。"""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import socket
import ssl
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

from finalmate.config import LLMConfig
from finalmate.llm import LLMClient, LLMError


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, self.headers.get("Authorization"), body))
        status, payload = self.server.reply
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

    def log_message(self, *_):
        pass


def reply(text="OK", finish="stop"):
    return 200, {"choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                              "finish_reason": finish}]}


class TextConnection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = Thread(target=cls.server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}/v1/"
        cls.config = LLMConfig("local-test-key", cls.base, "local-chat", "none")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def setUp(self):
        self.server.calls = []
        self.server.reply = reply()
        self.env = patch.dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_uses_current_chat_endpoint_and_only_one_short_prompt(self):
        LLMClient(self.config).test_connection()
        self.assertEqual(len(self.server.calls), 1)
        path, auth, body = self.server.calls[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(auth, "Bearer local-test-key")
        self.assertEqual(body["model"], "local-chat")
        self.assertEqual(body["messages"], [{"role": "user", "content": "请只回复 OK。"}])
        self.assertEqual(body["reasoning_effort"], "none")
        self.assertLessEqual(body["max_tokens"], 64)

    def test_diagnoses_errors_without_leaking_server_text_or_retrying(self):
        client = LLMClient(self.config)
        cases = [(401, "", "API Key"), (402, "", "余额"), (403, "", "权限"),
                 (404, "", "Base URL"), (404, "model_not_found", "模型不存在"),
                 (429, "insufficient_quota", "额度"), (429, "", "频率"), (503, "", "网关")]
        for status, code, expected in cases:
            with self.subTest(status=status, code=code):
                self.server.reply = status, {"error": {"message": "private local-test-key", "code": code}}
                with self.assertRaisesRegex(LLMError, expected) as caught:
                    client.test_connection()
                error = str(caught.exception)
                self.assertIn(str(status), error)
                self.assertNotIn("private", error)
                self.assertNotIn(self.config.api_key, error)
        self.assertEqual(len(self.server.calls), len(cases))

    def test_bad_or_incomplete_response_fails(self):
        client = LLMClient(self.config)
        for result in (reply(" "), reply("partial", "length"), reply("", "content_filter"),
                       (200, {"choices": []}), (200, {"unexpected": True})):
            self.server.reply = result
            with self.assertRaises(LLMError):
                client.test_connection()
        self.assertEqual(len(self.server.calls), 5)

    def test_network_diagnostics(self):
        client = LLMClient(self.config)
        client._client = Mock()
        for error, message in ((TimeoutError(), "超时"), (socket.gaierror(), "域名"),
                               (ConnectionRefusedError(), "拒绝连接"), (ssl.SSLError(), "TLS")):
            client._client.chat.completions.create.side_effect = error
            with self.assertRaisesRegex(LLMError, message):
                client.test_connection()

    def test_missing_fields_and_bad_addresses_send_nothing(self):
        for fields in [("", self.base, "test"), ("key", " ", "test"), ("key", self.base, "")]:
            config = LLMConfig(*fields)
            self.assertFalse(config.ready)
            with self.assertRaises(LLMError):
                LLMClient(config).test_connection()
        for base in ("bad-url", self.base + "chat/completions", self.base + "?key=secret"):
            with self.assertRaisesRegex(LLMError, "Base URL"):
                LLMClient(LLMConfig("test", base, "test")).test_connection()
        self.assertFalse(self.server.calls)

    def test_page_status_and_invalidation(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ,
                FINALMATE_DB_PATH=str(Path(directory) / "test.sqlite3")), patch.object(
                LLMConfig, "from_env", return_value=LLMConfig("", self.base, "local-chat", "none")):
            app = AppTest.from_file("app.py", default_timeout=45).run()

            def check(label, disabled=False):
                self.assertFalse(app.exception, [e.value for e in app.exception])
                nav = next(el.proto.body for el in app.get("html") if '<div class="fm-nav">' in el.proto.body)
                self.assertIn(f"<i></i>{label}</button>", nav)
                self.assertNotIn("local-test-key", nav)
                self.assertEqual(app.button(key="test_text_connection").disabled, disabled)

            def edit(key, value):
                app.text_input(key=key).set_value(value).run()

            def test():
                app.button(key="test_text_connection").click().run()

            check("未配置", True)
            edit("cfg_api_key", "local-test-key")
            check("已配置未测试")
            self.assertEqual(len(self.server.calls), 0)
            test()
            check("连接成功")
            app.run()
            check("连接成功")
            self.assertEqual(len(self.server.calls), 1)
            for key, value in (("cfg_model", "another-model"), ("cfg_base_url", self.base + "custom"),
                               ("cfg_api_key", "local-test-key-2")):
                edit(key, value)
                check("已配置未测试")
                self.assertFalse(app.success or app.error)
                test()
                check("连接成功")
            self.assertEqual(len(self.server.calls), 4)
            path, auth, body = self.server.calls[-1]
            self.assertEqual((path, auth, body["model"]),
                             ("/v1/custom/chat/completions", "Bearer local-test-key-2", "another-model"))
            self.server.reply = 401, {"error": {"message": "private local-test-key-2"}}
            test()
            check("连接失败")
            self.assertIn("401", app.error[0].value)
            self.assertNotIn("private", app.error[0].value)
            self.server.reply = reply()
            test()
            check("连接成功")
            self.assertFalse(app.error)
            for key in ("cfg_api_key", "cfg_base_url", "cfg_model"):
                old = app.text_input(key=key).value
                edit(key, "")
                check("未配置", True)
                edit(key, old)
                check("已配置未测试")
            self.assertEqual(len(self.server.calls), 6)
            self.assertFalse(Path(directory, "test.sqlite3").exists())


if __name__ == "__main__":
    unittest.main()
