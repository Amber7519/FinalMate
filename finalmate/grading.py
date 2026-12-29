"""v0.4 批改 JSON 的语义校验与 Python 侧汇总。"""

from __future__ import annotations

import re

from .abilities import is_valid_ability

VALID_VERDICTS = {"correct", "incorrect", "missing", "uncertain"}


def _as_list(value: object) -> list:
    return value if isinstance(value, list) else []


def normalize_error_tags(raw: object) -> list[str]:
    if isinstance(raw, str):
        chunks = re.split(r"[；;、,，/]+", raw)
    elif isinstance(raw, (list, tuple)):
        chunks = [str(item) for item in raw]
    else:
        chunks = []
    result: list[str] = []
    for chunk in chunks:
        tag = str(chunk).strip()
        if tag and tag not in result:
            result.append(tag)
    return result


def question_parts(question: dict) -> list[dict]:
    return [part for part in (question.get("parts") or []) if isinstance(part, dict)]


def part_ids(question: dict) -> list[str]:
    return [str(part.get("part_id") or "").strip() for part in question_parts(question)]


def validate_grade(grade: dict, question: dict) -> list[str]:
    """返回冲突原因列表；空列表表示逐问结果自洽。"""
    problems: list[str] = []
    ids = part_ids(question)
    if not ids or any(not item for item in ids):
        return ["题目缺少稳定的 part_id"]
    if len(set(ids)) != len(ids):
        return ["题目 part_id 存在重复"]

    part_results = grade.get("part_results")
    if not isinstance(part_results, list):
        return ["part_results 必须是数组"]
    result_ids = [str(item.get("part_id") or "").strip() for item in part_results if isinstance(item, dict)]
    if len(result_ids) != len(part_results):
        problems.append("part_results 中存在非对象项")
    if sorted(result_ids) != sorted(ids):
        problems.append(f"part_results 未恰好覆盖全部小问：需要 {ids}，实际 {result_ids}")

    by_id: dict[str, dict] = {}
    parts_by_id = {
        str(part.get("part_id") or "").strip(): part for part in question_parts(question)
    }
    for item in part_results:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("part_id") or "").strip()
        if pid not in ids:
            problems.append(f"part_results 指向未知小问：{pid}")
            continue
        if pid in by_id:
            problems.append(f"part_results 中 {pid} 重复")
            continue
        by_id[pid] = item
        verdict = str(item.get("verdict") or "").strip()
        if verdict not in VALID_VERDICTS:
            problems.append(f"{pid} 的 verdict 非法：{verdict}")
            continue
        evidence = str(item.get("evidence") or "").strip()
        ability_ids = item.get("ability_ids")
        if not isinstance(ability_ids, list):
            problems.append(f"{pid} 的 ability_ids 必须是数组")
            ability_ids = []
        normalized = [str(value).strip() for value in ability_ids]
        for ability_id in normalized:
            if not is_valid_ability(ability_id):
                problems.append(f"{pid} 使用了未知 ability_id：{ability_id}")
        declared = set(parts_by_id.get(pid, {}).get("ability_ids") or [])
        extra = [value for value in normalized if value not in declared]
        if extra:
            problems.append(f"{pid} 的 ability_ids 超出题目声明：{extra}")
        if verdict in {"correct", "incorrect"} and not normalized:
            problems.append(f"{pid} 判定为 {verdict} 但没有声明任何能力证据")
        if verdict in {"correct", "incorrect"} and not evidence:
            problems.append(f"{pid} 判定为 {verdict} 但 evidence 为空")

    errors = grade.get("errors")
    if not isinstance(errors, list):
        problems.append("errors 必须是数组")
        errors = []
    seen_errors: set[tuple[str, str, str]] = set()
    errors_by_part: dict[str, list[dict]] = {}
    for error in errors:
        if not isinstance(error, dict):
            problems.append("errors 中存在非对象项")
            continue
        pid = str(error.get("part_id") or "").strip()
        ability_id = str(error.get("ability_id") or "").strip()
        issue = str(error.get("issue") or "").strip()
        reason = str(error.get("reason") or "").strip()
        if pid not in ids:
            problems.append(f"error 指向未知小问：{pid}")
            continue
        if not is_valid_ability(ability_id):
            problems.append(f"error 使用了未知 ability_id：{ability_id}")
        part_result = by_id.get(pid)
        if part_result is None:
            problems.append(f"error 指向没有 part_result 的小问：{pid}")
        else:
            verdict = str(part_result.get("verdict") or "").strip()
            if verdict not in {"incorrect", "missing"}:
                problems.append(f"{pid} 的 verdict={verdict}，不能同时有明确错误")
            result_abilities = {str(value).strip() for value in part_result.get("ability_ids") or []}
            if ability_id not in result_abilities:
                problems.append(f"{pid} 的错误能力 {ability_id} 未出现在 part_result.ability_ids 中")
        if not issue or not reason:
            problems.append(f"{pid} 的错误缺少 issue 或 reason")
        normalized_issue = " ".join(issue.casefold().split())
        key = (pid, ability_id, normalized_issue)
        if key in seen_errors:
            problems.append(f"{pid} 的 {ability_id} 同一问题重复")
        seen_errors.add(key)
        errors_by_part.setdefault(pid, []).append(error)

    for pid, part_result in by_id.items():
        verdict = str(part_result.get("verdict") or "").strip()
        part_errors = errors_by_part.get(pid, [])
        if verdict == "correct" and part_errors:
            problems.append(f"{pid} 判定正确但仍有错误")
        if verdict == "uncertain" and part_errors:
            problems.append(f"{pid} 判定待核实但仍列为明确错误")
        if verdict == "incorrect" and not part_errors:
            problems.append(f"{pid} 判定错误但没有对应 error")

    if not isinstance(grade.get("correct_parts"), list):
        problems.append("correct_parts 必须是数组")
    if not isinstance(grade.get("hint_or_followup"), str):
        problems.append("hint_or_followup 必须是字符串")
    raw_tags = grade.get("error_tag")
    if not isinstance(raw_tags, list):
        problems.append("error_tag 必须是数组")
    else:
        for tag in raw_tags:
            if not isinstance(tag, str) or not tag.strip():
                problems.append("error_tag 中存在空值")
                break

    return list(dict.fromkeys(problems))


def summarize_grade(grade: dict, question: dict, *, conflict: bool = False) -> dict:
    """Python 计算缺答、完整性与逐问判定，不信任模型给的整体结论。"""
    ids = part_ids(question)
    part_results = [item for item in (grade.get("part_results") or []) if isinstance(item, dict)]
    by_id = {str(item.get("part_id") or "").strip(): item for item in part_results}
    verdicts = {
        pid: str(by_id.get(pid, {}).get("verdict") or "missing").strip()
        for pid in ids
    }
    errors = [item for item in (grade.get("errors") or []) if isinstance(item, dict)]
    error_abilities_by_part: dict[str, set[str]] = {}
    for error in errors:
        pid = str(error.get("part_id") or "").strip()
        ability_id = str(error.get("ability_id") or "").strip()
        error_abilities_by_part.setdefault(pid, set()).add(ability_id)

    missing = [pid for pid in ids if verdicts.get(pid) == "missing"]
    uncertain = [pid for pid in ids if verdicts.get(pid) == "uncertain"]
    is_complete = not missing and not uncertain
    is_correct = is_complete and all(verdicts.get(pid) == "correct" for pid in ids) and not errors
    tags = normalize_error_tags(grade.get("error_tag"))
    return {
        "conflict": conflict,
        "part_results_by_id": by_id,
        "verdicts": verdicts,
        "errors": errors,
        "error_abilities_by_part": error_abilities_by_part,
        "missing_parts": missing,
        "uncertain_parts": uncertain,
        "is_complete": is_complete,
        "is_correct": is_correct,
        "error_tags": tags,
        "correct_parts": [str(item) for item in (grade.get("correct_parts") or [])],
    }
