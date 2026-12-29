"""能力体系：内置能力表、错因映射与微练选题蓝图。"""

from __future__ import annotations

from dataclasses import dataclass, field

ROP_ABILITIES: dict[str, dict[str, str]] = {
    "lead_time": {
        "name": "提前期组成",
        "description": "送货时间与到货后整理/可售准备时间共同构成提前期 L。",
    },
    "demand_mean": {
        "name": "累计需求均值",
        "description": "提前期内的期望需求为日均需求 × L。",
    },
    "demand_std": {
        "name": "累计需求标准差",
        "description": "独立日需求下，累计方差相加，累计标准差为 σ√L。",
    },
    "service_level": {
        "name": "服务水平转换",
        "description": "目标缺货概率 α 对应 service level = 1 − α。",
    },
    "z_score": {
        "name": "正态分位数选取",
        "description": "由 service level 查正态分布得到安全系数 z。",
    },
    "rop_calculation": {
        "name": "再订货点计算",
        "description": "ROP = 提前期均值 + z × 提前期标准差。",
    },
    "rounding": {
        "name": "向上取整",
        "description": "整件/整千克订货时，ROP 向上取整才能满足缺货概率上限。",
    },
    "risk_window": {
        "name": "延迟后的风险窗口",
        "description": "订单延迟后，剩余风险窗口 = 配送 + 整理 + 额外延迟 − 已过去天数。",
    },
    "remaining_stock": {
        "name": "剩余库存计算",
        "description": "当前库存 = 下单时库存 − 已消耗需求。",
    },
    "stockout_probability": {
        "name": "缺货与不缺货概率计算",
        "description": "用剩余库存与剩余窗口需求分布计算 Φ((库存 − 均值)/标准差)。",
    },
}

GENERAL_TUPLES: dict[str, tuple[str, str]] = {
    "concept": ("概念辨析", "准确解释定义并区分相近概念"),
    "conditions": ("适用条件", "判断前提、限制和例外"),
    "method": ("方法选择", "选择适用的理论、模型或方法"),
    "calculation": ("计算与推导", "检查推导、计算、量纲和单位"),
    "application": ("情境应用", "把理论应用于新的具体情境"),
    "evidence": ("证据使用", "选择相关事实或文本支持观点"),
    "reasoning": ("逻辑论证", "解释依据如何支持结论并处理反例"),
    "interpretation": ("结果解释", "解释结果的含义和局限"),
    "expression": ("表达与规范", "满足原作业的语言、格式或表达规范"),
}
GENERAL = GENERAL_TUPLES  # 兼容既有导入
GENERAL_ABILITIES: dict[str, dict[str, str]] = {
    key: {"name": name, "description": description}
    for key, (name, description) in GENERAL_TUPLES.items()
}
ABILITIES: dict[str, dict[str, str]] = {**ROP_ABILITIES, **GENERAL_ABILITIES}
ABILITY_REGISTRY: dict[str, dict[str, dict[str, str]]] = {
    "rop_normal": ROP_ABILITIES,
    "general": GENERAL_ABILITIES,
}
ABILITY_ORDER: tuple[str, ...] = tuple(ABILITIES.keys())
ABILITY_NAMES = {key: value["name"] for key, value in ABILITIES.items()}

ABILITY_STATUS_LABELS = {
    "model_correct": "零提示答对（模型评估，未独立复核）",
    "verified": "新题独立答对",
    "independent": "首次独立答对",
    "corrected": "提示后改对",
    "incorrect": "待验证（曾出错）",
    "partial": "待验证（部分作答）",
    "pending": "待验证",
}

ABILITY_BUCKETS = {
    "model_correct": "model_correct",
    "verified": "new_question",
    "independent": "first_independent",
    "corrected": "after_help",
    "incorrect": "pending",
    "partial": "pending",
    "pending": "pending",
}

BUCKET_LABELS = {
    "model_correct": "模型评估通过（未独立复核）",
    "new_question": "新题独立答对",
    "first_independent": "首次独立答对",
    "after_help": "提示后改对",
    "pending": "待验证",
}

ERROR_TAG_ABILITIES: dict[str, list[str]] = {
    "波动放大方式错误": ["demand_std"],
    "累计标准差错误": ["demand_std"],
    "漏算整理提前期": ["lead_time"],
    "提前期组成错误": ["lead_time"],
    "第二问风险窗口用错": ["risk_window"],
    "风险窗口错误": ["risk_window"],
    "z 值查表错误": ["z_score"],
    "分位数选取错误": ["z_score"],
    "服务水平转换错误": ["service_level"],
    "ROP 未向上取整": ["rounding"],
    "取整方向错误": ["rounding"],
    "ROP 计算错误": ["rop_calculation"],
    "剩余库存计算错误": ["remaining_stock"],
    "概率计算错误": ["stockout_probability"],
    "累计均值错误": ["demand_mean"],
}

MICRO_PRIORITY: tuple[str, ...] = (
    "demand_std",
    "risk_window",
    "lead_time",
    "service_level",
    "z_score",
    "rounding",
    "stockout_probability",
    "remaining_stock",
    "demand_mean",
    "rop_calculation",
)

MICRO_BLUEPRINTS: dict[str, str] = {
    "lead_time": "只问提前期组成：给定送货天数与到货后整理天数，求可售前的总天数，并要求说明两段都必须覆盖。",
    "demand_mean": "只问累计需求均值：给定日均需求与提前期天数，求提前期内期望需求。",
    "demand_std": "只问累计需求标准差：给定日需求标准差与天数，求累计标准差，并解释独立需求为什么是方差相加。",
    "service_level": "只问服务水平转换：给定缺货概率上限 α，写出 service level = 1 − α，并说明含义。",
    "z_score": "只问分位数选取：给定 service level，选出正确的 z 值，并说明查表方向。",
    "rop_calculation": "只问 ROP 计算：给定提前期均值、累计标准差与 z，写出 ROP 表达式并求值。",
    "rounding": "只问向上取整：给定 ROP 精确值与相邻两个整数，选择最小可行整数，并解释较小值为何不满足目标。",
    "risk_window": "只问延迟后的风险窗口：给定配送、整理、已过去天数与额外延迟，求剩余需要覆盖的天数。",
    "remaining_stock": "只问剩余库存：给定下单时库存与已经消耗的需求，求当前剩余库存。",
    "stockout_probability": "只问不缺货概率：给定剩余库存、剩余窗口的均值与标准差，求 Φ((库存−均值)/标准差)。",
}


MICRO_PRIORITY += tuple(GENERAL)
MICRO_BLUEPRINTS.update({k: "结合当前考点换一个短例，只检查：" + d for k, (_, d) in GENERAL.items()})


def ability_name(ability_id: str) -> str:
    return ABILITY_NAMES.get(ability_id, ability_id)


def is_valid_ability(ability_id: str) -> bool:
    return ability_id in ABILITIES


def normalize_ability_ids(values: object) -> list[str]:
    if not isinstance(values, (list, tuple, set)):
        return []
    result: list[str] = []
    for value in values:
        ability_id = str(value).strip()
        if ability_id in ABILITIES and ability_id not in result:
            result.append(ability_id)
    return result


def ability_table_text(general: bool = False) -> str:
    return "\n".join(
        f"- {ability_id}｜{meta['name']}：{meta['description']}"
        for ability_id, meta in ABILITIES.items() if (ability_id in GENERAL) == general
    )


def abilities_for_error_tags(tags: list[str] | tuple[str, ...]) -> list[str]:
    result: list[str] = []
    for tag in tags:
        for ability_id in ERROR_TAG_ABILITIES.get(str(tag).strip(), []):
            if ability_id not in result:
                result.append(ability_id)
    return result


def plan_target_abilities(errors: list[dict]) -> list[str]:
    found: list[str] = []
    for error in errors or []:
        ability_id = str(error.get("ability_id") or "").strip()
        if ability_id in ABILITIES and ability_id not in found:
            found.append(ability_id)
    return [ability_id for ability_id in MICRO_PRIORITY if ability_id in found]


@dataclass
class MicroPlan:
    mode: str  # targeted | same_topic
    target_abilities: list[str] = field(default_factory=list)
    reason: str = ""
    blueprints: list[str] = field(default_factory=list)

    @property
    def targeted(self) -> bool:
        return self.mode == "targeted"

    @property
    def ability_names(self) -> list[str]:
        return [ability_name(ability_id) for ability_id in self.target_abilities]

    def to_dict(self) -> dict:
        return {
            "mode": self.mode,
            "target_abilities": list(self.target_abilities),
            "reason": self.reason,
            "blueprints": list(self.blueprints),
        }


def build_micro_plan(errors: list[dict]) -> MicroPlan:
    targets = plan_target_abilities(errors)
    if not targets:
        return MicroPlan(
            mode="same_topic",
            target_abilities=[],
            reason="本题没有明确错因，下一题只换同考点条件，不虚构错因。",
            blueprints=["同考点新题：换一组条件，覆盖主要步骤，不缩小到单一错因。"],
        )
    selected = targets[:2]
    names = "、".join(ability_name(item) for item in selected)
    return MicroPlan(
        mode="targeted",
        target_abilities=selected,
        reason=f"你在本题暴露了「{names}」的问题，下一题只检查这 {len(selected)} 步。",
        blueprints=[MICRO_BLUEPRINTS[item] for item in selected],
    )


def build_plan_from_abilities(ability_ids: list[str], reason: str) -> MicroPlan:
    selected = [ability_id for ability_id in MICRO_PRIORITY if ability_id in set(ability_ids)][:2]
    if not selected:
        return MicroPlan(
            mode="same_topic",
            target_abilities=[],
            reason=reason or "本题没有明确错因，下一题只换同考点条件，不虚构错因。",
            blueprints=["同考点新题：换一组条件，覆盖主要步骤，不缩小到单一错因。"],
        )
    names = "、".join(ability_name(item) for item in selected)
    return MicroPlan(
        mode="targeted",
        target_abilities=selected,
        reason=reason or f"下一题只检查仍未验证的「{names}」。",
        blueprints=[MICRO_BLUEPRINTS[item] for item in selected],
    )
