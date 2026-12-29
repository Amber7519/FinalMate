"""DeepSeek（OpenAI 兼容）调用封装：自动重试 + JSON Schema 校验。"""

from __future__ import annotations

import json
import logging
import re
import socket
import ssl
import time
from urllib.parse import urlsplit
from typing import Any

from .config import LLMConfig
from .schemas import filter_mixed_topic_abilities, validate_json

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


def _connection_failure(exc: Exception) -> str:
    """只输出已知诊断，SDK 原始报错可能包含请求信息、密钥或供应商回显。"""
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        code = getattr(exc, "code", None)
        param = getattr(exc, "param", None)
        if code in ("model_not_found", "invalid_model", "model_not_exist") or param == "model":
            reason = "模型不存在或当前账号不可用，请核对模型名和访问权限。"
        elif status == 402 or code in ("insufficient_quota", "insufficient_balance"):
            reason = "账户余额或可用额度不足，请检查服务商账户。"
        elif status == 401 or code == "invalid_api_key":
            reason = "身份验证失败，请检查 API Key 是否正确、已过期或与当前服务不匹配。"
        elif status == 403:
            reason = "服务拒绝访问，请检查账号权限和模型授权。"
        elif status == 404:
            reason = "未找到对话接口或模型，请核对 Base URL 的版本路径和模型名。"
        elif status in (400, 415, 422):
            if param in ("temperature", "max_tokens", "reasoning_effort"):
                reason = f"服务拒绝了参数 {param}，请检查模型对该参数的支持。"
            else:
                reason = "服务拒绝请求参数，请核对模型名及 /chat/completions 的兼容性。"
        elif status == 429:
            reason = "请求受限，请检查调用频率及账户配额，稍后重试。"
        elif status in (408, 504):
            reason = "服务或网关响应超时，请稍后重试。"
        elif status >= 500:
            reason = "模型服务或网关异常，请稍后重试。"
        else:
            reason = "对话请求未成功，请核对接口地址及服务状态。"
        return f"HTTP {status} · {reason}"
    cause = exc
    for _ in range(6):
        if isinstance(cause, (TimeoutError, socket.timeout)) or "timeout" in type(cause).__name__.lower():
            return "连接或等待回复超时，请检查网络、代理及模型服务状态。"
        if isinstance(cause, ssl.SSLError):
            return "TLS 握手失败，请检查服务地址、证书和本机时间。"
        if isinstance(cause, socket.gaierror):
            return "无法解析服务域名，请检查 Base URL 和 DNS 设置。"
        if isinstance(cause, ConnectionRefusedError):
            return "目标拒绝连接，请确认服务已启动并检查端口。"
        if cause.__cause__ is None:
            break
        cause = cause.__cause__
    if isinstance(exc, (ValueError, UnicodeError)) or type(exc).__name__ == "InvalidURL":
        return "请求地址或格式无效，请检查 Base URL 及接口返回的 JSON。"
    return "无法与文字模型正常通信，请检查服务地址、网络和代理设置。"


class LLMClient:
    def __init__(self, config: LLMConfig):
        self.config = config
        self._client: Any | None = None

    @property
    def ready(self) -> bool:
        return self.config.ready

    def _ensure_client(self) -> Any:
        if not self.config.ready:
            raise LLMError("请先在「模型设置」填写" + "、".join(self.config.missing_fields))
        if self._client is None:
            try:
                from openai import OpenAI
            except ImportError as exc:  # pragma: no cover - 依赖缺失时给出可读错误
                raise LLMError("缺少 openai 依赖，请先 pip install -r requirements.txt") from exc
            self._client = OpenAI(
                api_key=self.config.api_key.strip(),
                base_url=self.config.base_url.strip(),
                timeout=120.0,
                max_retries=0,
            )
        return self._client

    def _chat_parameters(self, messages, temperature, max_tokens) -> dict[str, Any]:
        params = {"model": self.config.model.strip(), "messages": messages,
                  "temperature": temperature, "max_tokens": max_tokens}
        if self.config.reasoning_effort:
            params["extra_body"] = {"reasoning_effort": self.config.reasoning_effort}
        return params

    def test_connection(self) -> None:
        """按当前对话配置发送一次短请求。没有资料、会话历史或自动重试。"""
        if not self.ready:
            raise LLMError("还需填写" + "、".join(self.config.missing_fields))
        try:
            url = urlsplit(self.config.base_url.strip())
            valid = (url.scheme in ("http", "https") and url.hostname and url.port != 0
                     and not any(ch.isspace() for ch in url.netloc)
                     and url.username is None and not url.query and not url.fragment)
        except ValueError:
            valid = False
        if not valid:
            raise LLMError("Base URL 格式不正确，请填写以 https:// 或 http:// 开头的接口根地址。")
        if url.path.rstrip("/").endswith("/chat/completions"):
            raise LLMError("Base URL 已包含 /chat/completions，请移除此后缀，应用会自动追加。")
        if any(not 33 <= ord(c) <= 126 for c in self.config.api_key.strip()):
            raise LLMError("API Key 含有空格、换行或异常字符，请重新粘贴。")
        params = self._chat_parameters([{"role": "user", "content": "请只回复 OK。"}], 0, 64)
        try:
            response = self._ensure_client().chat.completions.create(**params, timeout=20.0)
        except LLMError:
            raise
        except Exception as exc:
            raise LLMError(_connection_failure(exc)) from None
        choices = getattr(response, "choices", None)
        if not isinstance(choices, (list, tuple)) or not choices:
            raise LLMError("服务未返回有效的对话结果，请检查 Base URL 是否指向兼容的对话接口。")
        choice = choices[0]
        finish = getattr(choice, "finish_reason", None)
        if finish == "length":
            raise LLMError("测试回复达到长度上限，请检查模型的推理和输出设置。")
        if finish == "content_filter":
            raise LLMError("服务的内容过滤器拦截了测试回复。")
        content = getattr(getattr(choice, "message", None), "content", None)
        if finish not in (None, "stop") or not isinstance(content, str) or not content.strip():
            raise LLMError("服务返回了空内容或非文本结果，请检查模型是否支持文字对话。")

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float,
        max_tokens: int,
        json_mode: bool = False,
    ) -> str:
        """单次对话；任何调用失败自动重试一次。"""
        client = self._ensure_client()
        last_error: Exception | None = None
        for attempt in range(2):
            kwargs = self._chat_parameters(messages, temperature, max_tokens)
            if json_mode and attempt == 0:
                kwargs["response_format"] = {"type": "json_object"}
            try:
                response = client.chat.completions.create(**kwargs)
                choice = response.choices[0]
                finish_reason = getattr(choice, "finish_reason", None)
                message = choice.message
                content = getattr(message, "content", None) or ""
                if not content.strip():
                    raise LLMError(f"模型返回了空内容（finish_reason={finish_reason}）")
                if finish_reason == "length":
                    if attempt == 0:
                        last_error = LLMError(f"输出撞 max_tokens={max_tokens} 上限被截断")
                        time.sleep(1.2)
                        continue
                    if json_mode:
                        raise LLMError("JSON 重试后仍被截断（finish_reason=length），已丢弃，请减少输入或拆分资料")
                    logger.warning("LLM 输出重试后仍因 finish_reason=length 截断（max_tokens=%s）", max_tokens)
                return content
            except Exception as exc:  # noqa: BLE001 - SDK 异常类型较多
                last_error = exc
                if attempt == 0:
                    time.sleep(1.2)
        raise LLMError(f"LLM 调用失败（已自动重试 1 次）：{last_error}") from last_error

    def chat_json(
        self,
        messages: list[dict[str, str]],
        schema: dict,
        *,
        temperature: float,
        max_tokens: int,
    ) -> dict:
        """调用并校验 JSON；解析或 Schema 失败时携带错误重试一次。"""
        last_error: Exception | None = None
        retry_messages = list(messages)
        for attempt in range(2):
            raw = self.chat(
                retry_messages,
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=True,
            )
            try:
                data = parse_json_response(raw)
                if not isinstance(data, dict):
                    raise ValueError("顶层必须是 JSON 对象")
                if schema.get("x-finalmate-filter") == "topic":
                    filter_mixed_topic_abilities(data)
                validate_json(data, schema)
                return data
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                retry_messages = list(messages) + [
                    {"role": "assistant", "content": raw[:6000]},
                    {
                        "role": "user",
                        "content": (
                            "上面的输出没有通过 JSON Schema 校验。"
                            f"错误：{exc}。\n"
                            "请重新输出一份完整、字段齐全、类型正确的 JSON。"
                            "只输出 JSON 本体，不要 Markdown 代码块，不要解释。"
                        ),
                    },
                ]
        raise LLMError(f"JSON 输出校验失败（已自动重试 1 次）：{last_error}") from last_error


def parse_json_response(raw: str) -> Any:
    """兼容 ```json 代码块和前后说明文字。"""
    text = (raw or "").strip().lstrip("\ufeff")
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise
        return json.loads(text[start : end + 1])
