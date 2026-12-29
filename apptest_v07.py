"""v0.7 PPT 上传集成 AppTest（模拟转换器，不需要 Key / PowerPoint）。

运行：python apptest_v07.py
覆盖：.pptx/.ppt 上传路由、会话缓存重试不重复转换、.pptm 拒收、单份转换失败隔离。
"""

from __future__ import annotations

import sys

from streamlit.testing.v1 import AppTest

import finalmate.ppt_convert as ppt_convert

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT_PDF = open("sample_data/rop_homework.pdf", "rb").read()
CALLS: list[str] = []


def fake_convert(data, name, *, cache=None, timeout=120, converter=None):
    CALLS.append(name)
    if "broken" in name:
        raise ppt_convert.PPTConversionError("模拟转换失败：未检测到 PowerPoint / LibreOffice")
    if cache is not None:
        cache[ppt_convert.source_sha256(data)] = ROOT_PDF
    return ROOT_PDF


ppt_convert.convert_ppt_to_pdf = fake_convert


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

    def report(self) -> None:
        print("\n" + "=" * 60)
        if self.failed:
            print(f"v0.7 PPT 上传集成失败：{self.passed} 项通过，{len(self.failed)} 项失败")
            for item in self.failed:
                print(f"  - {item}")
            raise SystemExit(1)
        print(f"v0.7 PPT 上传集成全部通过：{self.passed} 项检查")


CHECKS = Checks()


def setup() -> AppTest:
    at = AppTest.from_file("app.py", default_timeout=90).run()
    at.text_input(key="cfg_api_key").set_value("test-key").run()
    if at.exception:
        raise AssertionError([item.value for item in at.exception])
    return at


def click_label(at: AppTest, label: str) -> None:
    for button in at.button:
        if button.label == label:
            button.click().run()
            if at.exception:
                raise AssertionError(f"点击 {label} 异常：{[item.value for item in at.exception]}")
            return
    raise AssertionError(f"找不到按钮：{label}")


def main() -> None:
    global CALLS
    # 场景 A：上传 .pptx，转换成功、源文件名展示与缓存复用
    CALLS = []
    at = setup()
    uploader = at.file_uploader[0]
    uploader.upload("slides.pptx", b"fake-pptx-bytes").run()
    click_label(at, "读取文件并判定角色")
    entries = at.session_state["fm_batch_docs"]
    CHECKS.check(len(entries) == 1, "上传 .pptx 后生成 1 份批量文档")
    entry = entries[0]
    CHECKS.check(entry.name == "slides.pptx", "转换后保留源文件名用于展示")
    CHECKS.check(entry.page_count == 2 and entry.pdf.data == ROOT_PDF, "PPT 转换结果接入现有 PDFDocument")
    CHECKS.check(entry.status == "pending" and not entry.error, "转换成功的 PPT 不标记失败")
    CHECKS.check(CALLS == ["slides.pptx"], "首次读取触发 1 次 PPT 转换")
    digest = ppt_convert.source_sha256(b"fake-pptx-bytes")
    CHECKS.check(
        digest in (at.session_state.get("fm_ppt_cache") or {}),
        "转换结果写入会话 fm_ppt_cache（SHA-256 键）",
    )
    CHECKS.check(
        any("由 PPT 转换" in item.value for item in at.caption),
        "文件列表展示“由 PPT 转换”标注",
    )
    click_label(at, "读取文件并判定角色")
    CHECKS.check(CALLS == ["slides.pptx"], "重复读取同字节 PPT 命中会话缓存，不重复转换")

    # 场景 B：单份转换失败不影响同批 PDF；上传器类型不含 .pptm
    CALLS = []
    at = setup()
    uploader = at.file_uploader[0]
    uploader.set_value([
        ("notes.pdf", ROOT_PDF, "application/pdf"),
        ("broken.pptx", b"broken-pptx-bytes", "application/octet-stream"),
    ]).run()
    click_label(at, "读取文件并判定角色")
    entries = at.session_state["fm_batch_docs"]
    CHECKS.check(len(entries) == 2, "PDF / 失败 PPT 均进入文件列表")
    by_name = {item.name: item for item in entries}
    CHECKS.check(
        by_name["notes.pdf"].page_count == 2 and by_name["notes.pdf"].status == "pending",
        "单份 PPT 转换失败不影响同批 PDF 正常加载",
    )
    broken = by_name["broken.pptx"]
    CHECKS.check(
        broken.status == "failed" and broken.page_count == 0 and "模拟转换失败" in broken.error,
        "转换失败文件标记失败并保留失败原因",
    )
    CHECKS.check(not at.exception, "包含失败文件时页面无异常")
    CHECKS.check(
        {str(item).lstrip(".").lower() for item in uploader.allowed_type} == {"pdf", "pptx", "ppt"},
        "上传器仅接受 PDF / .pptx / .ppt（不含 .pptm）",
    )
    CHECKS.report()


if __name__ == "__main__":
    main()
