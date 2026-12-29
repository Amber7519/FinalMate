# FinalMate v0.4 实施口径

**状态**　已确认 · 2026-12-14 · 作为 v0.4 唯一开发依据
**输入**　[修改清单](./FinalMate｜期末复习_Agent_Demo_(v0.4)_修改清单.md) + 本文件（消除歧义后的最终决定）

**核心设计原则**：让 LLM 负责理解、生成和诊断，让 Python 负责计算、验证、状态流转和学习证据管理。

## 1. 批改 JSON 的字段去留

**LLM 输出 Schema 彻底删除 `status_label` 和 `next_action`**（状态机和前端仍保留这两个字段）。

最终批改 JSON 结构（LLM 输出）：

```json
{
  "part_results": [
    {
      "part_id": "a",
      "verdict": "incorrect",
      "evidence": "学生写出了 σ_LT = 10×4",
      "ability_ids": ["demand_std"],
      "review_note": ""
    }
  ],
  "correct_parts": [],
  "errors": [
    {
      "part_id": "a",
      "ability_id": "demand_std",
      "issue": "累计标准差计算错误",
      "reason": "独立需求应先累加方差"
    }
  ],
  "hint_or_followup": "独立随机变量相加时，什么量可以直接相加？",
  "error_tag": ["波动放大方式错误"]
}
```

字段职责分工：

| 字段 | 负责方 |
|---|---|
| `part_results` | LLM |
| `correct_parts` | LLM |
| `errors` | LLM |
| `hint_or_followup` | LLM |
| `error_tag` | LLM，Python 校验 |
| `is_correct` / `is_complete` / `missing_parts` | Python |
| `hints_used` / `status_label` / `next_action` | Python |
| `decision_reason` | Python 根据判定结果和错因生成 |

- 判定值限定 `correct` / `incorrect` / `missing` / `uncertain`。
- 修改清单 2.2 中「模型错误判断下一步动作的纠正逻辑」删除。
- 一致性校验（小问齐全无重复无未知标识、errors 与逐问判定一致）失败重试一次，仍冲突进入「待核实」，不累计学生错因。
- 批改历史只传当前题目的提交；允许明确保留上一版正确内容；不自动把空白小问当作已答。
- 待补充 / 待核实期间隐藏完整参考答案。

## 2. 提示计数的精确语义

**按收到的实际帮助计数**：

| 行为 | 提示变化 |
|---|---:|
| 首次提交完整正确答案 | +0 |
| 提交错误答案收到纠错反馈 | +1 |
| 一次提交发现三个错误统一反馈 | +1 |
| 只缺答、无明确错误 | +0 |
| 同时缺答和明确错误并收到纠错反馈 | +1 |
| 解法待核实、仅要求澄清 | +0 |
| 主动请求提示 | +1 |
| 查看完整参考解法 | +1 |
| 作答期间针对当前题追问并获得帮助 | +1 |
| 做题前的讲解和自由追问 | +0 |
| API 失败或自动重试 | +0 |
| 页面刷新、组件重绘 | +0 |

补充规则：
- 同一次反馈无论多少错误只计一次；同一份已展示的完整解法反复展开不重复计数。
- 新题开始清零本题提示数，保留本轮累计。
- 新增 `help_events`，每次帮助记录来源，便于调试与证据卡展示：

```json
{"question_id": "practice_001", "source": "grading_feedback", "hint_level": 1}
```

## 3. 能力清单的来源

**混合方案：内置能力映射表 + 模型声明本题实际覆盖范围。**

新增 `finalmate/abilities.py`，ROP 首版内置：

| ability_id | 能力名称 |
|---|---|
| `lead_time` | 提前期组成 |
| `demand_mean` | 累计需求均值 |
| `demand_std` | 累计需求标准差 |
| `service_level` | 服务水平转换 |
| `z_score` | 正态分位数选取 |
| `rop_calculation` | 再订货点计算 |
| `rounding` | 向上取整 |
| `risk_window` | 延迟后的风险窗口 |
| `remaining_stock` | 剩余库存计算 |
| `stockout_probability` | 缺货与不缺货概率计算 |

- 出题模型按小问声明 `ability_ids`；Python 校验 ID 合法性并维护能力状态。
- **题目覆盖某项能力 ≠ 学生已证明掌握**：批改必须给出对应作答证据（如只写 ROP=180 无推导，不能认定标准差/分位数/提前期正确）。

## 4. 可信求解器的接口形态

**题型注册表**：

```text
finalmate/solvers/
├── __init__.py
├── registry.py
├── base.py
└── rop_normal.py
```

统一返回：

```python
@dataclass
class VerificationResult:
    status: str          # verified | failed | unsupported
    values: dict
    reason: str
```

| 状态 | 含义 | 后续行为 |
|---|---|---|
| `verified` | 可信求解器复核通过 | 正常展示与批改 |
| `failed` | 计算结果矛盾 | 重新生成一次 |
| `unsupported` | 暂无求解器 | 标注「未独立复核」，仍允许讲解/出题/模型辅助批改，但无可信数值验证标记 |

明确假设与单位：固定提前期、独立同分布日需求 → 累计标准差 σ√L；整千克订货向上取整；延迟题明确下单时库存、已过去天数、已消耗数量。参数范围/数值有限性/题干与参数一致性校验；整数精确比较，概率允许声明过的舍入误差。参考答案与复核不符 → 重新生成一次，再失败不展示该题。

未来新增考点（EOQ、排队论等）只需注册新求解器。

## 5. verification_code 的处理

| 位置 | 处理方式 |
|---|---|
| 出题 JSON Schema | 删除 `verification_code` |
| 出题提示词 | 删除生成 Python 脚本的要求 |
| 默认 Agent 流程 | 删除脚本执行调用 |
| 前端 | 删除脚本展示，改为可信复核结果 |
| 原 verification.py | 保留，标记 legacy |
| 原沙箱测试 | 保留为独立历史测试 |
| 新可信求解器测试 | 新增，纳入默认自测 |

页面不提供「启用旧沙箱」开关。收益：出题不再需要长段 Python，减少输出 Token、等待时间与 JSON 错误。

## 6. 迁移练习的范围

**v0.4 实现轻量级、真正可用的迁移练习**（完善 v0.3 已有入口）：

| 类型 | 目的 | 变化内容 |
|---|---|---|
| 同构仿题 | 检查基础应用 | 改变数值 |
| 靶向微练 | 验证具体薄弱点 | 缩小考查范围 |
| 迁移练习 | 检查知识迁移 | 改变情境或条件表达 |

要求：独立答对后可主动选择；保留上一轮学习摘要；新题重新计算提示数；沿用相同批改与验证流程；v0.4 仅覆盖 `rop_normal` 支持的条件；不扩展跨章节迁移。

## 7. 内置 Q4 公式摘要

新增 `sample_data/rop_reference.json`（人工核对转写，渲染答案 p.3 原图核对）：

```json
{
  "source_file": "rop_homework_solutions.pdf",
  "source_page": 3,
  "question_id": "Q4",
  "verification": "人工核对",
  "parameters": {
    "daily_mean": 30, "daily_std": 10,
    "delivery_days": 3, "preparation_days": 1,
    "stockout_probability": 0.03, "yesterday_demand": 10
  },
  "results": {
    "lead_time": 4, "mean_lt": 120, "std_lt": 20,
    "z_score": 1.88, "rop": 158,
    "remaining_stock": 148, "no_stockout_probability": 0.9192
  }
}
```

- 标注「人工核对 · 来源 Homework 2 Solutions，PDF 第 3 页」；原答案显示 91.9%，精确值约 91.92%，一致。
- **通过文件哈希绑定内置示例文件**，用户上传同名不同内容 PDF 时不引用该摘要。
- 上传资料出现空页/公式疑似缺失/截断时明确提示；课件/作业/答案分上下文配额；无效页码显示「出处待核实」，不默认引用第 1 页。

## 8. 实施节奏

本轮完成 P0–P2 与 T01–T14 全部内容：

| 阶段 | 内容 |
|---|---|
| 一 | 批改 Schema、状态机、提示计数（T01–T05） |
| 二 | 可信求解器、题目去重、演示参数（T07、T08、T10、T13） |
| 三 | 能力映射、靶向微练、迁移练习（T06、T09） |
| 四 | PDF 公式摘要与资料可靠性（T11） |
| 五 | 分级提示、证据卡、界面优化（P2） |
| 六 | T01–T14 + 可重复 AppTest（T14，模拟模型，不依赖 Key）+ 清空/切换隔离（T12） |
| 七 | 更新 IMPLEMENTATION.md，分别记录离线测试、页面测试、真实模型验收结果与未解决限制 |
| 八 | 真实 DeepSeek 验收：独立 `live_test.py`，未配置 Key 时明确跳过 |

要求：保留 v0.3 原始产品文档；真实 API 验收前不把未运行的测试标记为通过。

## 演示数据（固定）

**同构仿题**（第二幕）：μ=36 kg、σ=9 kg、配送 3 天 + 整理 1 天、整千克、缺货概率 ≤2.5%；(b) 下单时库存恰为 ROP，延迟 1 天，昨日需求 15 kg。
- 首次提交（待诊断）：(a) σ_LT=9×4=36、z≈1.96、ROP=215；(b) 剩余窗口 3 天。预期：肯定提前期/均值/分位数/取整方向；指出标准差累加错误 + 剩余窗口错误 + 第二问缺最终概率；**不指责漏算整理时间**；最小提示示例「每天需求相互独立时，可以直接相加的是标准差还是方差？」
- 第二次提交（完整修正）：σ_LT=9√4=18，ROP=⌈144+1.96×18⌉=180；(b) 剩余 4+1−1=4 天、剩余库存 180−15=165，P=Φ((165−144)/18)≈0.8783。状态：提示后改对。

**首轮微练**：(a) σ=6 kg 日标准差、9 天累计 → 6√9=18 kg；(b) 配送 5 天+整理 1 天、已过 2 天、延迟 1 天 → 剩余窗口 5 天。两问零提示答对仅将「累计需求标准差」「延迟后的风险窗口」标记为新题独立答对。

**备用第二轮**（首轮用了提示）：σ=7 kg、累计 4 天 → 14 kg；配送 6 天、整理 2 天、延迟 1 天、已过 3 天 → 6 天。按尚未验证的能力选取小问。

---

## v0.5.2 修订注记（容差）

本文件第 4 节关于“题目可声明 `tolerances`”的旧约定已被 v0.5.2 决策 1 覆盖：容差属于独立验证方，由 Python 固定表管理；出题 Schema 与提示词不再声明容差，模型返回的 `tolerances` 不参与判定。涉及容差的实现以 `FinalMate_v0.5.2_实施口径.md` 为准。

---

## v0.6 修订注记（批量资料引用）

批量场景下考点出处以带文档身份的 `evidence_refs`（`[{doc_id, role, pages}]`）取代 `slide_pages` / `homework_pages` / `solution_pages` 三组裸页码字段；旧字段仅保留用于兼容内置示例与旧数据，新代码一律通过 `evidence_refs` 装配、预览与合并。以 `FinalMate_v0.6_实施口径.md` 为准。



## 修订注记（2026-12-16 · v0.6.2 真实验收）

`deepseek-flash` 为推理模型，思考 token 计入 max_tokens。本轮修订：
1. `LLMConfig` 新增 `reasoning_effort`（`DEEPSEEK_REASONING_EFFORT`，默认 `none` 关闭思考链），由 `llm.py` 通过 `extra_body` 透传；如需保留思考链可设为 `low` / `minimal` / `high`。
2. `MAX_TOKENS_SUMMARY` 1536 → 4096，`MAX_TOKENS_EXPLAIN` 2048 → 4096（覆盖关闭思考后的长 JSON 与中文 LaTeX 讲义）。
3. 容差表不变；延迟题中间量 `mean_remaining` / `sigma_remaining` / `remaining_z_score` 纳入 Python 复核值，百分数写法的容差按 100 倍尺度计算。
