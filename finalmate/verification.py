"""LEGACY（v0.3 历史模块）：运行模型给出、仅依赖标准库的断言脚本。

v0.4 默认 Agent 流程已改用 `finalmate.solvers` 的可信求解器，不再执行模型生成的
Python。本模块与原有 AST/子进程测试保留，仅用于版本对照和历史回归。

不是操作系统级沙箱，但通过 AST 白名单、3 秒超时、隔离解释器
（python -I）和最小环境变量把风险控制在演示可接受范围内。
"""

from __future__ import annotations

import ast
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

ALLOWED_IMPORTS = {"math", "json", "statistics", "decimal", "fractions"}
ALLOWED_DUNDER_NAMES = {"__name__"}
FORBIDDEN_NAMES = {
    "open",
    "exec",
    "eval",
    "compile",
    "__import__",
    "input",
    "globals",
    "locals",
    "vars",
    "getattr",
    "setattr",
    "delattr",
    "breakpoint",
    "exit",
    "quit",
    "help",
    "memoryview",
    "type",
    "object",
}
MAX_CODE_CHARS = 24_000


@dataclass
class VerificationResult:
    ok: bool
    reason: str
    values: dict[str, float] = field(default_factory=dict)
    stdout: str = ""
    stderr: str = ""
    duration: float = 0.0

    @property
    def summary(self) -> str:
        if self.ok:
            return f"验算通过（{self.duration:.2f}s）"
        return f"验算失败：{self.reason}"


class _Guard(ast.NodeVisitor):
    def __init__(self) -> None:
        self.problems: list[str] = []
        self.assert_count = 0
        self.has_json_dumps = False

    def visit_Import(self, node: ast.Import) -> None:  # noqa: N802
        for alias in node.names:
            root = alias.name.split(".")[0]
            if root not in ALLOWED_IMPORTS:
                self.problems.append(f"不允许 import {alias.name}（仅允许 {sorted(ALLOWED_IMPORTS)}）")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:  # noqa: N802
        module = (node.module or "").split(".")[0]
        if node.level or module not in ALLOWED_IMPORTS:
            self.problems.append(f"不允许 from {node.module} import ...")
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:  # noqa: N802
        if node.id in FORBIDDEN_NAMES:
            self.problems.append(f"不允许使用名称 {node.id}")
        if node.id.startswith("__") and node.id not in ALLOWED_DUNDER_NAMES:
            self.problems.append(f"不允许使用双下划线名称 {node.id}")
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:  # noqa: N802
        if node.attr.startswith("__"):
            self.problems.append(f"不允许访问双下划线属性 {node.attr}")
        self.generic_visit(node)

    def visit_Assert(self, node: ast.Assert) -> None:  # noqa: N802
        self.assert_count += 1
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:  # noqa: N802
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and func.attr == "dumps"
            and isinstance(func.value, ast.Name)
            and func.value.id == "json"
        ):
            self.has_json_dumps = True
        self.generic_visit(node)


def inspect_code(code: str, min_asserts: int = 1) -> tuple[bool, str, int]:
    if len(code) > MAX_CODE_CHARS:
        return False, f"验算脚本过长（>{MAX_CODE_CHARS} 字符）", 0
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return False, f"验算脚本语法错误：{exc}", 0
    guard = _Guard()
    guard.visit(tree)
    if guard.problems:
        unique = list(dict.fromkeys(guard.problems))
        return False, "；".join(unique[:4]), guard.assert_count
    if guard.assert_count < max(1, min_asserts):
        return False, f"断言数量不足：需要至少 {max(1, min_asserts)} 个 assert，实际 {guard.assert_count} 个", guard.assert_count
    if not guard.has_json_dumps:
        return False, "脚本必须用 json.dumps 输出验算结果", guard.assert_count
    return True, "", guard.assert_count


def _extract_payload(stdout: str) -> dict | None:
    text = (stdout or "").strip()
    if not text:
        return None
    candidates = [text]
    candidates.extend(reversed([line.strip() for line in text.splitlines() if line.strip()]))
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    start = text.rfind("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(text[start : end + 1])
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            return None
    return None


def verify_script(
    code: str,
    expected_values: dict[str, float] | None = None,
    *,
    min_asserts: int = 1,
    timeout: float = 3.0,
) -> VerificationResult:
    ok, reason, _ = inspect_code(code, min_asserts=min_asserts)
    if not ok:
        return VerificationResult(ok=False, reason=reason)

    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="finalmate_verify_") as tmpdir:
        script_path = Path(tmpdir) / "verification.py"
        script_path.write_text(code, encoding="utf-8")
        env = {
            key: value
            for key, value in os.environ.items()
            if key.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "COMSPEC", "PATHEXT"}
        }
        env["PYTHONIOENCODING"] = "utf-8"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            completed = subprocess.run(
                [sys.executable, "-I", "-B", str(script_path)],
                cwd=tmpdir,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=creationflags,
                check=False,
            )
        except subprocess.TimeoutExpired:
            duration = time.perf_counter() - started
            return VerificationResult(
                ok=False,
                reason=f"验算脚本超时（>{timeout:g} 秒）",
                duration=duration,
            )
        except Exception as exc:  # noqa: BLE001
            duration = time.perf_counter() - started
            return VerificationResult(ok=False, reason=f"无法启动验算进程：{exc}", duration=duration)

    duration = time.perf_counter() - started
    if completed.returncode != 0:
        stderr = (completed.stderr or "").strip()
        tail = stderr[-900:] if stderr else "没有 stderr 输出"
        return VerificationResult(
            ok=False,
            reason=f"断言或运行时错误（exit {completed.returncode}）：{tail}",
            stdout=completed.stdout or "",
            stderr=stderr,
            duration=duration,
        )

    payload = _extract_payload(completed.stdout or "")
    if payload is None:
        return VerificationResult(
            ok=False,
            reason="脚本没有输出可解析的 JSON 结果",
            stdout=completed.stdout or "",
            stderr=completed.stderr or "",
            duration=duration,
        )
    if payload.get("ok") is not True:
        return VerificationResult(
            ok=False,
            reason=f"脚本自检未通过：{payload.get('reason') or payload}",
            stdout=completed.stdout or "",
            stderr=completed.stderr or "",
            duration=duration,
        )
    raw_values = payload.get("values")
    if not isinstance(raw_values, dict) or not raw_values:
        return VerificationResult(
            ok=False,
            reason="JSON 结果缺少非空的 values 对象",
            stdout=completed.stdout or "",
            stderr=completed.stderr or "",
            duration=duration,
        )
    values: dict[str, float] = {}
    for key, value in raw_values.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return VerificationResult(
                ok=False,
                reason=f"values.{key} 不是数值：{value!r}",
                stdout=completed.stdout or "",
                stderr=completed.stderr or "",
                duration=duration,
            )
        values[str(key)] = float(value)

    if expected_values:
        for key, expected in expected_values.items():
            if key not in values:
                return VerificationResult(
                    ok=False,
                    reason=f"验算结果缺少参考答案键 {key}",
                    values=values,
                    stdout=completed.stdout or "",
                    stderr=completed.stderr or "",
                    duration=duration,
                )
            got = values[key]
            if not math.isclose(float(expected), got, rel_tol=1e-4, abs_tol=1e-3):
                return VerificationResult(
                    ok=False,
                    reason=f"{key} 与参考答案矛盾：脚本算出 {got:g}，参考答案 {float(expected):g}",
                    values=values,
                    stdout=completed.stdout or "",
                    stderr=completed.stderr or "",
                    duration=duration,
                )

    return VerificationResult(
        ok=True,
        reason="数值与参考答案一致",
        values=values,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
        duration=duration,
    )
