"""LLM 结构化输出的 JSON Schema 与校验入口（v0.4）。"""

from __future__ import annotations

from .abilities import ABILITY_REGISTRY, ABILITIES
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

# 扩展方式：新增题型 = 在 topic.profile 的 enum 中增加一个值，并在
# finalmate/solvers/registry.py 注册同名求解器。未完成求解器注册的新枚举
# 不得加入这里；缺少 profile 的考点必须被 Schema 拒绝，不能靠标题猜测路由。
TOPIC_SCHEMA = {
    "x-finalmate-filter": "topic",
    "type": "object",
    "required": ["material_summary", "topics"],
    "properties": {
        "material_summary": {"type": "string", "minLength": 10},
        "topics": {
            "type": "array",
            "minItems": 1,
            "maxItems": 4,
            "items": {
                "type": "object",
                "required": [
                    "id",
                    "profile",
                    "title",
                    "title_en",
                    "summary",
                    "evidence_refs",
                    "ability_ids",
                    "homework_refs",
                    "answer_requirements",
                    "key_formulas",
                ],
                "properties": {
                    "id": {"type": "string", "minLength": 1},
                    "title": {"type": "string", "minLength": 2},
                    "title_en": {"type": "string"},
                    "canonical_concept": {"type": "string"},
                    "concept_aliases": {"type": "array", "items": {"type": "string"}},
                    "skill_goals": {"type": "array", "maxItems": 6, "items": {
                        "type": "object", "required": ["ability_id", "skill", "success"],
                        "properties": {key: {"type": "string", "minLength": 1}
                                       for key in ("ability_id", "skill", "success")},
                    }},
                    "profile": {
                        "type": "string",
                        "enum": ["rop_normal", "general"],
                    },
                    "summary": {"type": "string", "minLength": 5},
                    "evidence_refs": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["doc_id", "role", "pages"],
                            "properties": {
                                "doc_id": {"type": "string", "minLength": 1},
                                "role": {
                                    "type": "string",
                                    "enum": ["slides", "homework", "solutions"],
                                },
                                "pages": {
                                    "type": "array",
                                    "items": {"type": "integer", "minimum": 1},
                                },
                            },
                            "additionalProperties": True,
                        },
                    },
                    "ability_ids": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"type": "string"},
                    },
                    "slide_pages": {
                        "type": "array",
                        "items": {"type": "integer", "minimum": 1},
                    },
                    "homework_pages": {
                        "type": "array",
                        "items": {"type": "integer", "minimum": 1},
                    },
                    "solution_pages": {
                        "type": "array",
                        "items": {"type": "integer", "minimum": 1},
                    },
                    "homework_refs": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "answer_requirements": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"type": "string"},
                    },
                    "key_formulas": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                },
                "additionalProperties": True,
            },
        },
    },
    "additionalProperties": True,
}


PRACTICE_SCHEMA = {
    "type": "object",
    "required": [
        "question_type",
        "question_id",
        "stem",
        "parts",
        "answer_requirements",
        "parameters",
        "reference_values",
        "final_answers",
        "reference_answer",
        "reused_requirements",
        "target_error_tags",
        "difficulty",
    ],
    "properties": {
        "question_type": {"type": "string", "minLength": 2},
        "question_id": {"type": "string", "minLength": 1},
        "stem": {"type": "string", "minLength": 40},
        "parts": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["part_id", "label", "prompt", "ability_ids"],
                "properties": {
                    "part_id": {"type": "string", "minLength": 1},
                    "label": {"type": "string", "minLength": 1},
                    "prompt": {"type": "string", "minLength": 4},
                    "ability_ids": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"type": "string"},
                    },
                },
                "additionalProperties": True,
            },
        },
        "answer_requirements": {
            "type": "array",
            "minItems": 1,
            "items": {"type": "string"},
        },
        "parameters": {
            "type": "object",
            "minProperties": 1,
            "additionalProperties": {"type": ["number", "string"]},
        },
        "reference_values": {
            "type": "object",
            "minProperties": 1,
            "additionalProperties": {"type": "number"},
        },
        "final_answers": {
            "type": "object",
            "minProperties": 1,
            "additionalProperties": {"type": ["string", "number"]},
        },
        "reference_answer": {"type": "string", "minLength": 30},
        "reused_requirements": {
            "type": "array",
            "minItems": 1,
            "items": {"type": "string"},
        },
        "target_error_tags": {
            "type": "array",
            "items": {"type": "string"},
        },
        "difficulty": {"type": "string"},
        "source_alignment": {"type": "string"},
    },
    "additionalProperties": True,
}


GRADE_SCHEMA = {
    "type": "object",
    "required": [
        "part_results",
        "correct_parts",
        "errors",
        "hint_or_followup",
        "error_tag",
    ],
    "properties": {
        "part_results": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["part_id", "verdict", "evidence", "ability_ids", "review_note"],
                "properties": {
                    "part_id": {"type": "string", "minLength": 1},
                    "verdict": {
                        "type": "string",
                        "enum": ["correct", "incorrect", "missing", "uncertain"],
                    },
                    "evidence": {"type": "string"},
                    "ability_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "review_note": {"type": "string"},
                },
                "additionalProperties": True,
            },
        },
        "correct_parts": {
            "type": "array",
            "items": {"type": "string"},
        },
        "errors": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["part_id", "ability_id", "issue", "reason"],
                "properties": {
                    "part_id": {"type": "string"},
                    "ability_id": {"type": "string"},
                    "issue": {"type": "string", "minLength": 1},
                    "reason": {"type": "string", "minLength": 1},
                },
                "additionalProperties": True,
            },
        },
        "hint_or_followup": {"type": "string"},
        "error_tag": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "additionalProperties": True,
}


def filter_mixed_topic_abilities(data: dict) -> None:
    """只移除跨表混入的已知 ID，不猜测题型、补齐能力或掩盖未知字段。"""
    topics = data.get("topics")
    if not isinstance(topics, list):
        return
    for topic in topics:
        if not isinstance(topic, dict):
            continue
        topic.pop("_excluded_abilities", None)
        allowed = ABILITY_REGISTRY.get(str(topic.get("profile")))
        ids = topic.get("ability_ids")
        if not allowed or not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            continue
        excluded = [i for i in ids if i in ABILITIES and i not in allowed]
        if excluded and any(i in allowed for i in ids):
            topic["ability_ids"] = [i for i in ids if i not in excluded]
            topic["_excluded_abilities"] = excluded


def validate_json(data: object, schema: dict) -> None:
    """抛出带路径的 ValidationError，便于把错误回喂给模型。"""
    Draft202012Validator(schema).validate(data)


__all__ = [
    "TOPIC_SCHEMA",
    "PRACTICE_SCHEMA",
    "GRADE_SCHEMA",
    "validate_json",
    "ValidationError",
]

# 非数值题可以没有参数和数值答案，每个小问必须有独立的评分要点。
from copy import deepcopy

topic_item = TOPIC_SCHEMA["properties"]["topics"]["items"]
topic_item["allOf"] = [
    {"if": {"properties": {"profile": {"const": profile}}},
     "then": {"properties": {"ability_ids": {"items": {"enum": list(table)}}}}}
    for profile, table in ABILITY_REGISTRY.items()
]

GENERAL_SCHEMA = deepcopy(PRACTICE_SCHEMA)
PRACTICE_SCHEMA["properties"]["parts"]["items"]["properties"]["answer_key"] = {
    "type": "string", "enum": ["lead_time", "mean_lt", "std_lt", "service_level", "z_score",
                              "rop", "rop_exact", "remaining_days", "remaining_stock",
                              "no_stockout_probability"],
}
general_fields = GENERAL_SCHEMA["properties"]
general_fields["question_type"] = {"const": "general"}
for field in ("parameters", "reference_values"):
    general_fields[field].pop("minProperties")
general_fields["stem"]["minLength"] = 4
general_fields["reference_answer"]["minLength"] = 5
general_part = general_fields["parts"]["items"]
general_part["required"].append("criteria")
general_part["required"] += ["criteria_source", "criteria_evidence"]
general_part["properties"]["criteria"] = {
    "type": "array", "minItems": 1, "items": {"type": "string", "minLength": 2}
}
general_part["properties"]["criteria_source"] = {
    "type": "string",
    "enum": ["teacher", "reference_inferred", "model_generated"],
}
general_part["properties"]["criteria_evidence"] = {
    "type": "object",
    "properties": {
        "doc_id": {"type": "string", "minLength": 1},
        "role": {"enum": ["slides", "homework", "solutions"]},
        "document": {"type": "string", "enum": ["slides", "homework", "solutions"]},
        "page": {"type": "integer", "minimum": 1},
        "excerpt": {"type": "string"},
    },
    "additionalProperties": True,
}
