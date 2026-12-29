"""可信求解器包：导入具体题型以完成注册。"""

from __future__ import annotations

from .base import VerificationResult
from .registry import get_solver, registered_types, solve
from . import rop_normal  # noqa: F401 - 触发 @register("rop_normal")

__all__ = ["VerificationResult", "get_solver", "registered_types", "solve", "rop_normal"]
