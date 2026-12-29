"""题型 → 可信求解器注册表。"""

from __future__ import annotations

from collections.abc import Callable

from .base import VerificationResult

SolverFn = Callable[[dict], VerificationResult]
_SOLVERS: dict[str, SolverFn] = {}


def register(question_type: str):
    def decorator(fn: SolverFn) -> SolverFn:
        _SOLVERS[question_type] = fn
        return fn

    return decorator


def get_solver(question_type: str | None) -> SolverFn | None:
    return _SOLVERS.get(str(question_type or "").strip())


def registered_types() -> tuple[str, ...]:
    return tuple(_SOLVERS.keys())


def solve(question: dict) -> VerificationResult:
    question_type = str(question.get("question_type") or "").strip()
    solver = get_solver(question_type)
    if solver is None:
        return VerificationResult(
            status="unsupported",
            reason=f"暂无 {question_type or '该题型'} 的可信求解器，本题未独立复核。",
        )
    try:
        return solver(question)
    except Exception as exc:  # noqa: BLE001 - 求解器异常统一转为 failed
        return VerificationResult(status="failed", reason=f"可信求解器异常：{exc}")
