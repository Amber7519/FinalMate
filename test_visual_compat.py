"""本机回环接口测试。走实际 HTTP 请求与图片解码，不接触外部服务。"""
import base64
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
import json
from threading import Thread
import unittest
from unittest.mock import patch

from PIL import Image

from finalmate import visuals


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append((self.path, req))
        status, response = self.server.reply
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(response).encode())

    def log_message(self, *_):
        pass


class VisualCompatibility(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}/v1/"
        cls.provider = visuals.Provider(cls.base, "offline", "local-placeholder")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def setUp(self):
        self.server.seen = []

    @patch("finalmate.visuals.randbelow", return_value=234567)
    def test_vision_must_read_the_image(self, _draw):
        self.server.reply = 200, {"choices": [{"message": {"content": "334567"}, "finish_reason": "stop"}]}
        visuals.check_vision(self.provider)
        self.assertEqual(len(self.server.seen), 1)
        path, req = self.server.seen[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(len(req["messages"]), 2)
        content = req["messages"][-1]["content"]
        self.assertEqual(content[1]["type"], "image_url")
        uri = content[1]["image_url"]["url"]
        self.assertNotIn("334567", json.dumps(req).replace(uri, ""))
        prefix, encoded = uri.split(",", 1)
        self.assertEqual(prefix, "data:image/png;base64")
        with Image.open(BytesIO(base64.b64decode(encoded, validate=True))) as image:
            self.assertEqual(image.size, (600, 240))
            dark, light = image.convert("L").getextrema()
            self.assertGreater(light - dark, 200)  # 字体抗锯齿可能不产生纯黑像素
        self.server.reply = 200, {"choices": [{"message": {"content": "可以正常读图。"}}]}
        with self.assertRaisesRegex(ValueError, "未准确"):
            visuals.check_vision(self.provider)

    def test_both_request_modes_decode_images(self):
        buf = BytesIO()
        Image.new("RGB", (12, 12), "blue").save(buf, format="PNG")
        self.server.reply = 200, {"data": [{"b64_json": base64.b64encode(buf.getvalue()).decode()}]}
        for explicit in (True, False):
            png = visuals.illustrate(self.provider, "蓝色方块", explicit_format=explicit)
            self.assertTrue(png.startswith(b"\x89PNG"))
            path, req = self.server.seen[-1]
            self.assertEqual(path, "/v1/images/generations")
            if explicit:
                self.assertEqual(req["response_format"], "b64_json")
            else:
                self.assertNotIn("response_format", req)
        self.assertEqual(len(self.server.seen), 2)

    def test_link_only_no_download_no_retry(self):
        self.server.reply = 200, {"data": [{"url": "https://example.invalid/?private=secret"}]}
        with patch("httpx.get") as fetch, self.assertRaisesRegex(ValueError, "图片 URL") as error:
            visuals.illustrate(self.provider, "示意图")
        fetch.assert_not_called()
        self.assertNotIn("secret", str(error.exception))
        self.assertEqual(len(self.server.seen), 1)

    def test_actionable_http_status_without_body_or_credentials(self):
        for code, expected in ((401, "权限"), (404, "路径"), (422, "取消显式"), (429, "额度")):
            self.server.reply = code, {"error": "private-upstream-details"}
            with self.assertRaisesRegex(ValueError, expected) as error:
                visuals.illustrate(self.provider, "示意图")
            self.assertNotIn("private-upstream-details", str(error.exception))
            self.assertNotIn("local-placeholder", str(error.exception))
        self.server.reply = 400, {}
        with self.assertRaisesRegex(ValueError, "image_url"):
            visuals.check_vision(self.provider)
        self.assertEqual(len(self.server.seen), 5)

    def test_wrong_path_and_malformed_responses(self):
        with self.assertRaisesRegex(ValueError, "根地址"):
            visuals.check_vision(visuals.Provider(self.base + "chat/completions", "offline", ""))
        self.assertFalse(self.server.seen)
        for payload in ({}, {"data": []}, {"data": [{"b64_json": "bad!"}]}):
            self.server.reply = 200, payload
            with self.assertRaisesRegex(ValueError, r"data\[0\]|解码"):
                visuals.illustrate(self.provider, "示意图")


if __name__ == "__main__":
    unittest.main()
