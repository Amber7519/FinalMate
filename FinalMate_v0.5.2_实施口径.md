# FinalMate v0.5.2 实施口径

**状态**　已确认 · 2026-12-14 · v0.5.2「跨课程可靠性修复」
**输入**　用户只读审查报告（六问题 + T15–T26）+ 本文件四点最终决策
**定位**　本轮独立作答验证范围的文案与机制收敛；不为每门课开发求解器

## 决策 1 · 容差由 Python 全权管理（修订 v0.4 旧口径）

v0.5.2 覆盖 v0.4「题目可声明 tolerances」的约定。**容差属于评判规则，由独立验证方掌握。**

| 数值类型 | 容差 |
|---|---|
| 整数结果（ROP、剩余天数） | 严格相等，且参考值必须为整数 |
| 概率 | `abs_tol=0.005` |
| z 值 | `abs_tol=0.01` |
| 未取整 ROP | `abs_tol=0.01` |
| 其他连续数值 | `abs_tol=1e-6` |

- 出题 Schema 与提示词删除 `tolerances`；求解器删除读取模型容差的逻辑；模型额外返回该字段不得影响判定。
- 检查每个数值小问都有对应复核值（覆盖完整性）。
- `reference_values` vs `final_answers`/`reference_answer` 一致性校验：求解器通过后，Python 计算值成为批改的权威数值源；冲突 → 重新生成一次，再失败不展示。
- 两份口径文档加修订注记，保留历史决策记录。

## 决策 2 · criteria_source 每小问声明，Python 校验来源证据

```json
{
  "part_id": "a",
  "criteria": ["正确识别企业内部优势", "引用案例事实支持判断"],
  "criteria_source": "teacher",
  "criteria_evidence": {
    "document": "solutions",
    "page": 3,
    "excerpt": "Identify internal strengths and justify..."
  }
}
```

| 来源 | 判定条件 | 批改方式 |
|---|---|---|
| `teacher` | 教师明确提供评分规则，能核对原文 | 优先遵循明确要求 |
| `reference_inferred` | 根据参考答案归纳评分要点 | 允许等价方法及合理替代论证 |
| `model_generated` | 模型自行制定或来源无法核实 | 重点评价概念、逻辑、证据和完整性 |

- teacher 校验不止页码：文档存在、页码在范围内、引用片段能在对应原页文本中核对；无法核对 → 降级 `model_generated` 并记录降级原因。仅有教师参考答案 ≠ 教师明确给出评分标准。
- **所有来源均允许符合要求的替代解法**：即使 teacher，只要未明确限定方法或结论，不得仅因与参考答案不同而判错。确认成立判 correct，依据不足才 uncertain。

## 决策 3 · 概念题去重优先避免误杀

| 条件 | 处理 |
|---|---|
| 规范化题干与小问完全相同 | 拒绝，无论答案如何变化 |
| 答案和评分标准相同，但案例不同 | 放行 |
| 答案、评分标准相同，题干高度相似且关键条件未变 | 拒绝 |
| 题干高度相似，但关键数据或情境实质变化 | 放行 |
| 仅改题号、空格、标点 | 拒绝 |

- 比较文本 = `stem + parts.prompt`，不只比背景题干。
- 规范化保留数字、数学符号、否定词、大小写有意义的变量/代码（`p < 0.05` vs `p > 0.05` 不是同一题）。
- 数值题保留参数+任务签名；v0.5.2 不引入向量检索，轻量文本比较，后续按真实案例调阈值。
- **T17 必须补齐**：`test_general.py` 与页面一致写入 `seen_questions`。

## 决策 4 · 保留 ROP 证据等级，文案限定本轮验证范围

状态机验证等级不变（`verified`/`independent`/`model_correct`/`corrected`/`pending`），仅调整展示：

**ROP 专用题**：🟢 已验证 ｜ 新题独立答对 ｜ 本轮已验证：靶向新题 0 提示答对 ｜ 复核方式：参考数值经程序独立复核，作答步骤由模型评价

**通用题**：🔵 模型评估通过 ｜ 新题独立答对（模型评估） ｜ 本轮零提示答对，未经程序独立复核 ｜ 复核方式：依据教师评分标准 / 参考答案归纳 / 模型拟定标准

## P0 任务清单

1. **去重重构**（dedupe.py）：按决策 3 实现；T15（不同 SWOT 案例同答案放行）、T16（同题干换答案表述拒绝）、T17（测试补 seen_questions）。
2. **求解器加固**（solvers/rop_normal.py、schemas.py、prompts.py）：按决策 1；T18（模型声明过大容差拒绝）、T19（reference_values 与 final_answers 冲突拒绝）、T20（ROP 整数 180.4 不通过）。
3. **帮助计数解耦**（state_machine.py、app.py）：纠错反馈展示给学生即 +1（无论整体状态是否待核实）；仅待核实/仅缺答/结构冲突未展示反馈 → +0；结构冲突时隐藏不可信的错误分析。T21（一问有错+一问待核实 → +1）。
4. **同能力多条不同错误**（grading.py）：重复判断键改为 `part_id + ability_id + 规范化 issue`。T22。

## P1 任务清单

5. **能力按题型隔离**（abilities.py、state_machine.py）：`ABILITY_REGISTRY = {"rop_normal": ROP_ABILITIES, "general": GENERAL_ABILITIES}`；证据卡显示「当前题覆盖能力 ∪ 本轮历史题实际涉及能力」。T23。
6. **criteria_source 落地**：出题 Schema 每小问加 `criteria_source`/`criteria_evidence`；Python 校验与降级；批改提示词按来源调整替代解法宽容度。T25。
7. **演示参数默认规则**（app.py、prompts.py）：内置示例默认开演示；上传资料默认关；出题语言继承原作业语言，可手动切换中英。T24。
8. **model_correct 独立分组**（abilities.py）：不被归入待验证组。
9. **新建 `apptest_general_e2e.py`**：通用课程从加载资料到微练的完整页面流程（模拟模型）。T26。

## 回归测试

新增 T15–T26 全部落入 selftest 或 apptest；全部既有测试一条不删（受影响断言按新契约更新）。版本号 0.5.2；`live_test.py` 继续 SKIP（无 Key，不标记通过）。

---

## 实施修订注记（容差，2026-12-14）

本轮按决策 1 实施并确认：整数结果严格相等且参考值必须为整数；概率 `abs_tol=0.005`；z 值 `abs_tol=0.01`；未取整 ROP `abs_tol=0.01`；其他连续值 `abs_tol=1e-6`。`tolerances` 已从出题 Schema 与提示词删除，模型额外返回该字段不生效。该决定覆盖 v0.4 的旧容差约定。

---

## v0.6 修订注记（批量资料引用）

批量场景下考点出处以带文档身份的 `evidence_refs`（`[{doc_id, role, pages}]`）取代 `slide_pages` / `homework_pages` / `solution_pages` 三组裸页码字段；旧字段仅保留用于兼容内置示例与旧数据，新代码一律通过 `evidence_refs` 装配、预览与合并。以 `FinalMate_v0.6_实施口径.md` 为准。

