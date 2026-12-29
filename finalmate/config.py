"""项目级配置：路径、DeepSeek 参数与生成预算。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DATA_DIR = PROJECT_ROOT / "sample_data"

load_dotenv(PROJECT_ROOT / ".env")

DEFAULT_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
DEFAULT_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
# deepseek-flash 是推理模型，思考 token 计入 max_tokens；默认关闭思考以保证低延迟与稳定输出。
DEFAULT_REASONING_EFFORT = os.getenv("DEEPSEEK_REASONING_EFFORT", "none")

TEMPERATURE_STRUCTURED = 0.2
TEMPERATURE_GENERATIVE = 0.7

MAX_TOKENS_EXPLAIN = 4096
MAX_TOKENS_STRUCTURED = 4096
MAX_TOKENS_SUMMARY = 4096

VERIFICATION_TIMEOUT_SECONDS = 3.0
MAX_MICRO_ROUNDS = 2


@dataclass(frozen=True)
class LLMConfig:
    """一次运行使用的模型连接信息；界面中的「模型设置」可以覆盖。"""

    api_key: str = field(repr=False)
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    reasoning_effort: str = DEFAULT_REASONING_EFFORT

    @property
    def missing_fields(self) -> list[str]:
        fields = (("API Key", self.api_key), ("Base URL", self.base_url), ("模型名", self.model))
        return [name for name, value in fields if not value.strip()]

    @property
    def ready(self) -> bool:
        return not self.missing_fields

    @classmethod
    def from_env(cls) -> "LLMConfig":
        return cls(
            api_key=os.getenv("DEEPSEEK_API_KEY", ""),
            base_url=DEFAULT_BASE_URL,
            model=DEFAULT_MODEL,
            reasoning_effort=DEFAULT_REASONING_EFFORT,
        )
