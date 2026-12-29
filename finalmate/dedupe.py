"""题目去重：比较文本 + 数值参数 + 任务签名。

v0.5.2 规则：
- 规范化文本保留数字、数学符号、否定词，并保留单字母变量的大小写
  （p < 0.05 与 p > 0.05 不同；P 与 p 不同）。
- 题干 + 小问文本完全相同 → 直接拒绝，无论答案如何变化。
- 数值题：关键参数与任务签名相同 → 拒绝；关键数据变化 → 放行。
- 概念题：答案与评分标准相同、题干高度相似且数字未变 → 拒绝；
  案例不同（文本相似度低）→ 放行。宁可漏判，不误杀不同案例。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from difflib import SequenceMatcher

PARAM_KEYS_BY_ABILITY: dict[str, set[str]] = {
    "lead_time": {"delivery_days", "preparation_days"},
    "demand_mean": {"daily_mean", "horizon_days", "delivery_days", "preparation_days"},
    "demand_std": {"daily_std", "horizon_days", "delivery_days", "preparation_days"},
    "service_level": {"stockout_probability"},
    "z_score": {"stockout_probability"},
    "rop_calculation": {
        "daily_mean",
        "daily_std",
        "delivery_days",
        "preparation_days",
        "stockout_probability",
    },
    "rounding": {
        "daily_mean",
        "daily_std",
        "delivery_days",
        "preparation_days",
        "stockout_probability",
    },
    "risk_window": {"delivery_days", "preparation_days", "delay_days", "elapsed_days"},
    "remaining_stock": {
        "daily_mean",
        "daily_std",
        "delivery_days",
        "preparation_days",
        "stockout_probability",
        "yesterday_demand",
        "initial_inventory",
    },
    "stockout_probability": {
        "daily_mean",
        "daily_std",
        "delivery_days",
        "preparation_days",
        "delay_days",
        "elapsed_days",
        "yesterday_demand",
        "initial_inventory",
    },
}

ALL_KEYS = {
    "daily_mean",
    "daily_std",
    "delivery_days",
    "preparation_days",
    "stockout_probability",
    "delay_days",
    "elapsed_days",
    "yesterday_demand",
    "horizon_days",
    "initial_inventory",
    "rounding",
}

_TOKEN_RE = re.compile(
    r"\d+(?:\.\d+)?|[A-Za-z]+(?:'[A-Za-z]+)?|[\u4e00-\u9fff]|[<>=≤≥≠±×÷+\-*/^√∑∫%]"
)
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_CRITICAL_SYMBOLS = set("<>=≤≥≠±×÷+-*/^√∑∫%")
_NEGATIONS = {
    "not", "no", "never", "without", "cannot", "can't", "n't",
    "不", "非", "无", "未", "没",
}
_SIMILARITY_THRESHOLD = 0.90


def _norm_value(value: object):
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        number = float(value)
        if not math.isfinite(number):
            return str(value)
        if abs(number - round(number)) < 1e-9:
            return int(round(number))
        return round(number, 6)
    return str(value).strip().lower()


def normalized_params(question: dict) -> dict:
    params = question.get("parameters")
    if not isinstance(params, dict):
        return {}
    result = {str(key): _norm_value(value) for key, value in params.items()}
    if "horizon_days" not in result:
        delivery = result.get("delivery_days")
        preparation = result.get("preparation_days")
        if isinstance(delivery, (int, float)) and isinstance(preparation, (int, float)):
            result["horizon_days"] = _norm_value(delivery + preparation)
    if "lead_time" not in result:
        delivery = result.get("delivery_days")
        preparation = result.get("preparation_days")
        if isinstance(delivery, (int, float)) and isinstance(preparation, (int, float)):
            result["lead_time"] = _norm_value(delivery + preparation)
    return result


def relevant_keys(target_abilities: list[str] | None) -> set[str]:
    if not target_abilities:
        return set(ALL_KEYS)
    keys: set[str] = set()
    for ability_id in target_abilities:
        keys |= PARAM_KEYS_BY_ABILITY.get(ability_id, set())
    return keys or set(ALL_KEYS)


def _norm_number(token: str) -> str:
    try:
        return f"{float(token):g}"
    except ValueError:
        return token


def normalize_comparison_text(value: object) -> str:
    """保留数字/数学符号/否定词；单字母变量保留大小写。"""
    text = unicodedata.normalize("NFKC", str(value or ""))
    tokens: list[str] = []
    for token in _TOKEN_RE.findall(text):
        if token[0].isdigit():
            tokens.append(_norm_number(token))
        elif re.fullmatch(r"[A-Za-z]+(?:'[A-Za-z]+)?", token):
            # 单字母变量/参数保留大小写；普通英文词大小写不敏感。
            tokens.append(token if len(token) == 1 else token.lower())
        else:
            tokens.append(token)
    return " ".join(tokens)


def _numbers(text: str) -> tuple[str, ...]:
    return tuple(sorted(_NUMBER_RE.findall(text or "")))


def _critical_tokens(text: object) -> tuple[str, ...]:
    normalized = normalize_comparison_text(text)
    tokens = []
    for token in normalized.split():
        if token in _CRITICAL_SYMBOLS or token in _NEGATIONS:
            tokens.append(token)
        elif len(token) == 1 and token.isascii() and token.isalpha():
            tokens.append(token)
    return tuple(sorted(set(tokens)))


def _normalize_answer(value: object) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _norm_number(str(value))
    return normalize_comparison_text(value)


def _task_signature(question: dict, target_abilities: list[str] | None) -> dict:
    parts = [part for part in question.get("parts") or [] if isinstance(part, dict)]
    part_tasks = [
        sorted(str(ability_id) for ability_id in part.get("ability_ids") or [])
        for part in parts
    ]
    return {
        "target": sorted(target_abilities or []),
        "parts": part_tasks,
    }


def _numeric_signature(question: dict, target_abilities: list[str] | None) -> dict:
    params = normalized_params(question)
    keys = set(params) if question.get("question_type") == "general" else relevant_keys(target_abilities)
    numeric = {key: params[key] for key in sorted(keys) if key in params}
    if question.get("question_type") == "general":
        reference_values = question.get("reference_values")
        if isinstance(reference_values, dict):
            for key, value in reference_values.items():
                numeric[f"ref:{key}"] = _norm_value(value)
    return numeric


def signature(question: dict, target_abilities: list[str] | None = None) -> dict:
    parts = [part for part in question.get("parts") or [] if isinstance(part, dict)]
    text = normalize_comparison_text(
        " ".join(
            [
                str(question.get("stem") or ""),
                *(str(part.get("prompt") or "") for part in parts),
            ]
        )
    )
    answers = {
        str(key): _normalize_answer(value)
        for key, value in (question.get("final_answers") or {}).items()
    }
    criteria = {
        str(part.get("part_id") or ""): [
            normalize_comparison_text(item) for item in part.get("criteria") or []
        ]
        for part in parts
    }
    return {
        "__question_type": str(question.get("question_type") or "").strip(),
        "text": text,
        "numbers": list(_numbers(text)),
        "critical": list(_critical_tokens(text)),
        "answers": answers,
        "criteria": criteria,
        "numeric": _numeric_signature(question, target_abilities),
        "task": _task_signature(question, target_abilities),
    }


def signature_key(sig: dict) -> str:
    return json.dumps(sig, ensure_ascii=False, sort_keys=True, default=str)


def _similarity(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right).ratio()


def _numeric_equal(new_numeric: dict, seen_numeric: dict) -> bool:
    return bool(new_numeric) and bool(seen_numeric) and new_numeric == seen_numeric


def _task_compatible(new_task: dict, seen_task: dict) -> bool:
    if not new_task or not seen_task:
        return True
    if not new_task.get("parts") and not new_task.get("target"):
        return True
    if not seen_task.get("parts") and not seen_task.get("target"):
        return True
    return new_task == seen_task


def original_text_signature(text: str) -> dict:
    normalized = normalize_comparison_text(text)
    return {
        "__question_type": "original",
        "__origin": True,
        "text": normalized,
        "numbers": list(_numbers(normalized)),
        "critical": list(_critical_tokens(normalized)),
        "answers": {},
        "criteria": {},
        "numeric": {},
        "task": {},
    }


def is_duplicate(
    new_signature: dict,
    seen_signatures: list[dict] | None,
    *,
    original_signature: dict | None = None,
    original_signatures: list[dict] | None = None,
) -> tuple[bool, dict | None]:
    originals = list(original_signatures or [])
    if original_signature:
        originals.append(original_signature)
    for seen in list(seen_signatures or []) + originals:
        if not isinstance(seen, dict) or not seen:
            continue
        if (
            not seen.get("__origin")
            and "__question_type" in new_signature
            and "__question_type" in seen
            and new_signature["__question_type"] != seen["__question_type"]
        ):
            continue

        # 题干 + 小问文本完全相同：无论答案如何变化都拒绝。
        if new_signature.get("text") and new_signature.get("text") == seen.get("text"):
            return True, seen

        new_numeric = new_signature.get("numeric") or {}
        seen_numeric = seen.get("numeric") or {}
        if (new_numeric or seen_numeric) and not (seen.get("__origin") and not seen_numeric):
            # 数值题：关键参数/参考值相同，且任务签名兼容 → 拒绝。
            if _numeric_equal(new_numeric, seen_numeric) and _task_compatible(
                new_signature.get("task") or {}, seen.get("task") or {}
            ):
                return True, seen
            continue

        if seen.get("__origin"):
            # 原题指纹：题干高度相似且数字未变 → 视为原题重复。
            if (
                new_signature.get("text")
                and new_signature.get("numbers") == seen.get("numbers")
                and _similarity(new_signature.get("text", ""), seen.get("text", "")) >= _SIMILARITY_THRESHOLD
            ):
                return True, seen
            continue

        # 概念题：答案与评分标准相同、数字未变、题干高度相似 → 拒绝；
        # 案例不同（相似度低）或关键数字变化 → 放行。
        if (
            new_signature.get("answers")
            and new_signature.get("criteria")
            and new_signature.get("answers") == seen.get("answers")
            and new_signature.get("criteria") == seen.get("criteria")
            and new_signature.get("numbers") == seen.get("numbers")
            and new_signature.get("critical") == seen.get("critical")
            and _similarity(
                new_signature.get("text", ""), seen.get("text", "")
            ) >= _SIMILARITY_THRESHOLD
        ):
            return True, seen
    return False, None


def seen_record(question: dict, *, kind: str, target_abilities: list[str] | None = None) -> dict:
    sig = signature(question, target_abilities)
    stem = str(question.get("stem") or "")
    return {
        "question_id": str(question.get("question_id") or ""),
        "kind": kind,
        "question_type": str(question.get("question_type") or ""),
        "ability_ids": list(target_abilities or []),
        "signature": sig,
        "signature_key": signature_key(sig),
        "stem_digest": hashlib.sha1(stem.encode("utf-8")).hexdigest()[:10],
        "parameters": normalized_params(question),
    }


def original_from_reference(reference: dict | None) -> dict | None:
    if not reference:
        return None
    params = reference.get("parameters")
    if not isinstance(params, dict) or not params:
        return None
    fake_question = {"question_type": "rop_normal", "parameters": params}
    sig = signature(fake_question, None)
    sig["__origin"] = True
    return sig


def previous_questions_text(seen: list[dict], limit: int = 6) -> str:
    if not seen:
        return "（暂无已见题）"
    lines = []
    for record in seen[-limit:]:
        lines.append(
            f"- {record.get('question_id')}（{record.get('kind')}）："
            f"{record.get('signature_key', '')[:500]}"
        )
    return "\n".join(lines)
