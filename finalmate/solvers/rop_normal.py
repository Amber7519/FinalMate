"""正态需求下的再订货点可信求解器。

只读取题目结构化参数，独立计算并核对模型声明的参考值；不执行任何模型代码。
"""

from __future__ import annotations

import math
import re
import statistics

from .base import VerificationResult
from .registry import register

PARAMETER_ALIASES = {
    "mean_daily_demand": "daily_mean",
    "daily_demand_mean": "daily_mean",
    "demand_mean": "daily_mean",
    "sigma_daily": "daily_std",
    "std_daily": "daily_std",
    "demand_std": "daily_std",
    "delivery_time": "delivery_days",
    "delivery": "delivery_days",
    "preparation": "preparation_days",
    "prep_days": "preparation_days",
    "alpha": "stockout_probability",
    "stockout_rate": "stockout_probability",
    "delay": "delay_days",
    "elapsed": "elapsed_days",
    "consumed_demand": "yesterday_demand",
    "yesterday_consumed": "yesterday_demand",
    "inventory_at_order": "initial_inventory",
    "days": "horizon_days",
    "total_days": "horizon_days",
}

REFERENCE_ALIASES = {
    "mean_LT": "mean_lt",
    "mean_lt": "mean_lt",
    "sigma_LT": "std_lt",
    "sigma_lt": "std_lt",
    "std_lt": "std_lt",
    "z": "z_score",
    "z_value": "z_score",
    "reorder_point": "rop",
    "ROP": "rop",
    "remaining_window": "remaining_days",
    "remaining_days": "remaining_days",
    "current_stock": "remaining_stock",
    "remaining_inventory": "remaining_stock",
    "probability": "no_stockout_probability",
    "no_stockout_probability": "no_stockout_probability",
    "p_no_stockout": "no_stockout_probability",
    "service_level": "service_level",
    "lead_time": "lead_time",
    "rop_exact": "rop_exact",
}

INTEGER_KEYS = {"lead_time", "rop", "remaining_days"}
PROBABILITY_KEYS = {"no_stockout_probability", "service_level"}

REFERENCE_KEYS_BY_ABILITY = {
    "lead_time": {"lead_time"},
    "demand_mean": {"mean_lt"},
    "demand_std": {"std_lt"},
    "service_level": {"service_level"},
    "z_score": {"z_score"},
    "rop_calculation": {"rop", "rop_exact"},
    "rounding": {"rop"},
    "risk_window": {"remaining_days"},
    "remaining_stock": {"remaining_stock"},
    "stockout_probability": {"no_stockout_probability"},
}

NUMBER_WORDS = {
    0: "zero",
    1: "one",
    2: "two",
    3: "three",
    4: "four",
    5: "five",
    6: "six",
    7: "seven",
    8: "eight",
    9: "nine",
    10: "ten",
}


def _canonical_params(parameters: dict) -> dict[str, float | int]:
    result: dict[str, float | int] = {}
    for key, value in (parameters or {}).items():
        canonical = PARAMETER_ALIASES.get(str(key), str(key))
        if canonical in result:
            continue
        if canonical == "rounding":
            result["rounding"] = str(value).strip().lower()
            continue
        if isinstance(value, bool):
            raise ValueError(f"参数 {key} 不能是布尔值")
        if not isinstance(value, (int, float)):
            raise ValueError(f"参数 {key} 不是数值：{value!r}")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"参数 {key} 不是有限数值")
        if canonical.endswith("_days") and not number.is_integer():
            raise ValueError(f"{key} 仅支持整天，不可截断小数")
        result[canonical] = int(number) if canonical.endswith("_days") else number
    return result


def _validate_params(params: dict) -> list[str]:
    problems: list[str] = []
    if "daily_mean" in params and params["daily_mean"] <= 0:
        problems.append("日均需求必须大于 0")
    if "daily_std" in params and params["daily_std"] < 0:
        problems.append("日需求标准差不能为负")
    if "stockout_probability" in params and not 0 < params["stockout_probability"] < 1:
        problems.append("缺货概率必须在 (0, 1) 之间")
    for key in ("delivery_days", "preparation_days", "delay_days", "elapsed_days", "horizon_days"):
        if key in params and params[key] < 0:
            problems.append(f"{key} 不能为负")
    for key in ("yesterday_demand", "initial_inventory"):
        if key in params and params[key] < 0:
            problems.append(f"{key} 不能为负")
    if "horizon_days" in params and params["horizon_days"] == 0:
        problems.append("累计天数必须大于 0")
    if "daily_std" in params and params["daily_std"] == 0 and "stockout_probability" in params:
        problems.append("日需求标准差为 0 时无法定义正态分位数")
    return problems


def _has_number(text: str, value: float | int, *, percent: bool = False) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    candidates = [f"{number:g}", f"{number:.1f}", f"{number:.2f}"]
    if percent:
        candidates.extend([f"{number * 100:g}%", f"{number * 100:g} %", f"{number * 100:.1f}%"])
    if float(number).is_integer():
        word = NUMBER_WORDS.get(int(number))
        if word:
            candidates.append(word)
    for candidate in candidates:
        pattern = rf"(?<![0-9.]){re.escape(candidate)}(?![0-9])"
        if re.search(pattern, text or "", flags=re.IGNORECASE):
            return True
    return False


def _check_stem_consistency(question: dict, params: dict) -> list[str]:
    stem = str(question.get("stem") or "")
    part_texts = " ".join(
        f"{part.get('label', '')} {part.get('prompt', '')}"
        for part in (question.get("parts") or [])
        if isinstance(part, dict)
    )
    full_text = f"{stem}\n{part_texts}"
    problems: list[str] = []
    checks = [
        ("daily_mean", False),
        ("daily_std", False),
        ("delivery_days", False),
        ("preparation_days", False),
        ("stockout_probability", True),
        ("delay_days", False),
        ("elapsed_days", False),
        ("yesterday_demand", False),
        ("horizon_days", False),
    ]
    for key, percent in checks:
        if key not in params:
            continue
        value = params[key]
        if value == 0 and key not in {"stockout_probability"}:
            continue
        if not _has_number(full_text, value, percent=percent):
            problems.append(f"题干或小问中找不到参数 {key}={value:g}")
    return problems


def _tolerance(key: str) -> float:
    """容差属于独立验证方；模型返回的任何 tolerances 都不参与判定。"""
    if key in INTEGER_KEYS:
        return 0.0
    if key in {"z_score", "remaining_z_score"}:
        return 0.01
    if key == "rop_exact":
        return 0.01
    if key in PROBABILITY_KEYS:
        return 0.005
    return 1e-6


def _round_up(value: float) -> int:
    return int(math.ceil(value - 1e-12))


def _check_reference_coverage(question: dict, reference: dict) -> str:
    missing: list[str] = []
    for part in question.get("parts") or []:
        if not isinstance(part, dict):
            continue
        part_id = str(part.get("part_id") or "")
        for ability_id in part.get("ability_ids") or []:
            expected_keys = REFERENCE_KEYS_BY_ABILITY.get(str(ability_id))
            if expected_keys and not any(key in reference for key in expected_keys):
                missing.append(f"{part_id}:{ability_id}")
    if missing:
        return "数值小问缺少复核值：" + "、".join(missing)
    return ""


def _result_key(part: dict, reference: dict) -> str | None:
    """复合问题按最终要算的量核对，不能拿中间量冒充结论。"""
    abilities = set(part.get("ability_ids") or [])
    for ability, key in (
        ("stockout_probability", "no_stockout_probability"),
        ("rounding", "rop"), ("rop_calculation", "rop" if "rop" in reference else "rop_exact"),
        ("remaining_stock", "remaining_stock"), ("risk_window", "remaining_days"),
        ("z_score", "z_score"), ("service_level", "service_level"),
        ("demand_std", "std_lt"), ("demand_mean", "mean_lt"), ("lead_time", "lead_time"),
    ):
        if ability in abilities:
            return key
    return None


_NUMBER = r"([-−+]?(?:\d+(?:\.\d+)?|\.\d+))\s*(\\?[%％])?"


def _matches_result(match, key: str, values: dict) -> bool:
    number = float(match.group(1).replace("−", "-"))
    if match.group(2):
        if key not in PROBABILITY_KEYS:
            return False
        number /= 100
    if key not in values:
        return False
    return math.isclose(number, values[key], rel_tol=0, abs_tol=_tolerance(key))


def _labeled_error(text: str, values: dict) -> str:
    # 只取明确标注的结论。保留「stock = 180 - 15 = 165」这样的推导。
    for label, key in (
        (r"\bROP\b|再订货点|reorder\s+point", "rop"),
        (r"不缺货概率|(?<!缺货)概率|probability of no stockout|(?<!stockout )\bprobability\b|P\(\s*no stockout\s*\)", "no_stockout_probability"),
        (r"剩余库存|remaining stock", "remaining_stock"),
        (r"剩余风险窗口|remaining (?:risk )?window", "remaining_days"),
        (r"提前期|lead\s*time", "lead_time"),
        (r"服务水平|service level", "service_level"),
        (r"\bz\b", "z_score"),
    ):
        pattern = rf"(?:{label})\s*(?:[=≈:：]|为|is)\s*{_NUMBER}"
        for match in re.finditer(pattern, text, re.I):
            if re.match(r"\s*[+÷×*/^−-]", text[match.end():]):
                continue
            if key == "rop" and "." in match.group(1) and _matches_result(match, "rop_exact", values):
                continue
            if key == "z_score" and _matches_result(match, "remaining_z_score", values):
                continue
            if key == "no_stockout_probability" and key not in values:
                continue
            if not _matches_result(match, key, values):
                return key
    return ""


def _check_display_consistency(question: dict, values: dict, reference: dict) -> str:
    finals = question.get("final_answers") or {}
    parts = question.get("parts") or []
    if set(finals) != {part["part_id"] for part in parts}:
        return "final_answers 必须按 part_id 逐问给出结论"
    for part in parts:
        pid = part["part_id"]
        key = _result_key(part, reference)
        if not key or part.get("answer_key", key) != key:
            return f"final_answers.{pid} 的 answer_key 应为 {key}"
        text = str(finals[pid])
        numbers = list(re.finditer(_NUMBER, text))
        if not numbers or not _matches_result(numbers[-1], key, values) or _labeled_error(text, values):
            return f"final_answers.{pid} 必须以 {key} 的正确数值和单位结尾，与 Python 复核值冲突"
    error = _labeled_error(str(question.get("reference_answer") or ""), values)
    if error:
        return f"reference_answer 中 {error} 与 Python 复核值冲突"
    return ""


@register("rop_normal")
def solve_rop_normal(question: dict) -> VerificationResult:
    parameters = question.get("parameters")
    if not isinstance(parameters, dict) or not parameters:
        return VerificationResult(status="failed", reason="题目缺少结构化 parameters，无法复核")

    try:
        params = _canonical_params(parameters)
    except ValueError as exc:
        return VerificationResult(status="failed", reason=str(exc))

    problems = _validate_params(params)
    if problems:
        return VerificationResult(status="failed", reason="；".join(problems))

    values: dict[str, float | int] = {}
    delivery = params.get("delivery_days")
    preparation = params.get("preparation_days")
    horizon = params.get("horizon_days")
    daily_mean = params.get("daily_mean")
    daily_std = params.get("daily_std")
    stockout = params.get("stockout_probability")
    delay = params.get("delay_days", 0)
    elapsed = params.get("elapsed_days", 0)

    lead_time = None
    if delivery is not None and preparation is not None:
        lead_time = int(delivery) + int(preparation)
        values["lead_time"] = lead_time
    if horizon is None:
        horizon = lead_time
    if horizon is not None:
        values["horizon_days"] = int(horizon)
        if daily_mean is not None:
            values["mean_lt"] = float(daily_mean) * int(horizon)
        if daily_std is not None:
            values["std_lt"] = float(daily_std) * math.sqrt(int(horizon))

    if stockout is not None:
        service_level = 1.0 - float(stockout)
        values["service_level"] = service_level
        z_score = statistics.NormalDist().inv_cdf(service_level)
        values["z_score"] = z_score

    if all(key in values for key in ("mean_lt", "std_lt", "z_score")):
        rop_exact = values["mean_lt"] + values["z_score"] * values["std_lt"]
        values["rop_exact"] = rop_exact
        values["rop"] = _round_up(rop_exact)

    if lead_time is not None and delay is not None and elapsed is not None:
        remaining_days = int(lead_time) + int(delay) - int(elapsed)
        if remaining_days < 0:
            return VerificationResult(status="failed", reason="剩余风险窗口为负，参数不自洽")
        values["remaining_days"] = remaining_days

    initial_inventory = params.get("initial_inventory")
    yesterday_demand = params.get("yesterday_demand")
    if initial_inventory is None and "rop" in values:
        initial_inventory = values["rop"]
    if initial_inventory is not None and yesterday_demand is not None:
        remaining_stock = float(initial_inventory) - float(yesterday_demand)
        if remaining_stock < 0:
            return VerificationResult(status="failed", reason="剩余库存为负，参数不自洽")
        values["remaining_stock"] = remaining_stock

    if (
        "remaining_stock" in values
        and "remaining_days" in values
        and daily_mean is not None
        and daily_std is not None
    ):
        days = int(values["remaining_days"])
        mean_remaining = float(daily_mean) * days
        values["mean_remaining"] = mean_remaining
        if days == 0:
            probability = 1.0 if values["remaining_stock"] >= 0 else 0.0
        elif float(daily_std) == 0:
            probability = 1.0 if values["remaining_stock"] >= mean_remaining else 0.0
        else:
            sigma_remaining = float(daily_std) * math.sqrt(days)
            values["sigma_remaining"] = sigma_remaining
            remaining_z_score = (values["remaining_stock"] - mean_remaining) / sigma_remaining
            values["remaining_z_score"] = remaining_z_score
            probability = 0.5 * (
                1.0
                + math.erf(
                    (values["remaining_stock"] - mean_remaining)
                    / (sigma_remaining * math.sqrt(2.0))
                )
            )
        values["no_stockout_probability"] = probability

    raw_reference = question.get("reference_values")
    if not isinstance(raw_reference, dict) or not raw_reference:
        return VerificationResult(values=values, status="failed", reason="题目缺少 reference_values，无法复核")

    reference: dict[str, float] = {}
    for key, value in raw_reference.items():
        canonical = REFERENCE_ALIASES.get(str(key), str(key))
        if canonical in reference:
            return VerificationResult(values=values, status="failed", reason=f"参考值字段重复：{canonical}")
        if canonical not in {
            "lead_time",
            "mean_lt",
            "std_lt",
            "service_level",
            "z_score",
            "rop_exact",
            "rop",
            "remaining_days",
            "remaining_stock",
            "no_stockout_probability",
        }:
            return VerificationResult(
                values=values,
                status="failed",
                reason=f"求解器不认识参考值字段 {key}",
            )
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            return VerificationResult(values=values, status="failed", reason=f"参考值 {key} 不是有限数值")
        number = float(value)
        if canonical in INTEGER_KEYS and not number.is_integer():
            return VerificationResult(
                values=values,
                status="failed",
                reason=f"整数结果 reference_values.{key} 必须是整数，实际为 {number:g}",
            )
        reference[canonical] = number

    coverage_problem = _check_reference_coverage(question, reference)
    if coverage_problem:
        return VerificationResult(values=values, status="failed", reason=coverage_problem)

    missing = [key for key in reference if key not in values]
    if missing:
        return VerificationResult(
            values=values,
            status="failed",
            reason="参数不足，无法复核参考值：" + "、".join(missing),
        )

    mismatches = []
    for key, expected in reference.items():
        got = float(values[key])
        tolerance = _tolerance(key)
        if tolerance == 0:
            if int(round(got)) != int(round(expected)):
                mismatches.append(f"{key}: 求解器 {got:g} ≠ 参考 {expected:g}")
        elif not math.isclose(got, expected, rel_tol=1e-9, abs_tol=tolerance):
            mismatches.append(f"{key}: 求解器 {got:.6g} ≠ 参考 {expected:g}")
    if mismatches:
        return VerificationResult(
            values=values,
            status="failed",
            reason="参考值与可信求解器不一致：" + "；".join(mismatches),
        )

    display_problem = _check_display_consistency(question, values, reference)
    if display_problem:
        return VerificationResult(values=values, status="failed", reason=display_problem)

    stem_problems = _check_stem_consistency(question, params)
    if stem_problems:
        return VerificationResult(
            values=values,
            status="failed",
            reason="题干与结构化参数不一致：" + "；".join(stem_problems),
        )

    return VerificationResult(
        values=values,
        status="verified",
        reason="可信求解器复核通过：参考值与独立计算一致。",
    )
