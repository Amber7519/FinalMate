"""可信求解器公共接口。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class VerificationResult:
    status: str  # verified | failed | unsupported
    values: dict = field(default_factory=dict)
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "verified"

    @property
    def label(self) -> str:
        return {
            "verified": "可信复核通过",
            "failed": "可信复核失败",
            "unsupported": "未独立复核",
        }.get(self.status, self.status)
