# FinalMate 项目全程工作记录

> 记录周期：2026-12-14 ～ 2026-12-18
> 起点：v0.3 DOTE6100 再订货点单页 Demo（仅有项目说明与 3 份 PDF）
> 当前版本：**v0.7.0**（支持批量上传 PDF/PPT、跨课程通用练习、可信数值复核、分级提示与能力证据卡）
> 验证状态：离线 + 页面模拟测试 **466 项通过**；真实 DeepSeek 验收 `live_test.py` **通过**（约 29–32s）

---

## 一、项目最终形态与核心原则

### 1. 核心设计原则（用户在 v0.4 轮确立）

> **让 LLM 负责理解、生成和诊断，让 Python 负责计算、验证、状态流转和学习证据管理。**

围绕这一原则，后续每一轮修改都在收紧同一条边界：

1. **状态不由模型决定**：批改 JSON 不含 `status_label` / `next_action`，由 Python 状态机依据证据计算。
2. **覆盖 ≠ 掌握**：题目涉及某项能力不代表学生掌握，批改必须给出作答证据。
3. **提示计数按实际帮助**：只要向学生展示了纠错反馈就计帮助，无论整体状态是「待修正」还是「待核实」。
4. **诚实降级，不伪造验证**：
   - 只有 ROP（`rop_normal`）有程序独立复核求解器，且容差由 Python 全权掌握；
   - 通用课程答对记为「模型评估通过 / `model_correct`」，明确标注未经程序独立复核；
   - 产品文案收敛为「**本轮独立作答验证**」，不通过单次作答推算整章掌握率。
5. **按投入排序、先修 bug 再加功能**：多轮采用「只读审查 → 确认口径 → 小步修复 → 独立复跑回归」的协作节奏。

### 2. 最终架构与文件地图

```text
D:/finalmate-demo/
├── app.py                     Streamlit 单页界面（模型配置、批量上传、考点分组、证据卡、作答流转）
├── finalmate/
│   ├── config.py              DeepSeek 配置、温度/max_tokens、reasoning_effort
│   ├── llm.py                 OpenAI 兼容客户端、重试、finish_reason 检查、JSON Schema 校验
│   ├── prompts.py             ROP 专用 + 通用两套提示词（提炼/讲解/出题/批改/分级提示）
│   ├── schemas.py             考点（含 evidence_refs）/ 仿题 / 逐问批改 JSON Schema
│   ├── corpus.py              批量文档注册表、角色判定、独立配额、长文件分批、合并/拆开、跨文件指纹
│   ├── ppt_convert.py         PPT → PDF（PowerPoint COM / LibreOffice）+ SHA-256 缓存
│   ├── abilities.py           能力注册表（10 ROP + 9 通用）、错因映射、微练蓝图
│   ├── grading.py             逐问一致性校验，Python 计算缺答/完整性/正确性
│   ├── dedupe.py              题目规范化签名与去重（保留数字/符号/关键条件差异）
│   ├── materials.py           角色配额、内置摘要哈希绑定、资料健康检查、语言继承
│   ├── solvers/               可信求解器注册表（registry/base/rop_normal）
│   ├── state_machine.py       状态流转、帮助事件（help_events）、能力证据、迁移摘要
│   ├── pdf_utils.py           PyMuPDF 文本提取与 PNG 渲染
│   └── verification.py        LEGACY v0.3 沙箱（默认流程不调用）
├── sample_data/               内置 6100 示例 PDF + rop_reference.json（人工核对摘要）
├── selftest.py                285 项离线测试
├── apptest_*.py               8 套 Streamlit AppTest 页面级模拟测试
├── test_general.py            跨课程通用路径测试
├── live_test.py               真实 DeepSeek API 验收脚本（内置 ROP 链路）
└── requirements.txt / .env.example / .gitignore
```

---

## 二、版本演进总表

| 版本 | 主题 | 关键产出 | 测试记录 |
|---|---|---|---|
| **v0.3** | 从零实现 ROP 单页 Demo | `app.py` + `finalmate/` 核心包；批改改报全部错误（`errors` 数组） | 76 项离线通过 |
| **v0.4** | 结论可信化改造 | 逐问批改 `part_results`；求解器注册表；能力体系；去重；帮助事件；AppTest | 127 离线 + 94 页面通过 |
| **v0.5** | 跨课程通用化（用户手动改） | ROP / 通用双分支、通用能力、通用 Schema | 用户自测通过 |
| **v0.5.1** | 通用性修复 | `profile` 必填单信号路由；独立 `GENERAL_GRADE`；能力顺序/摘要注入/去重小修 | 251 项通过 |
| **v0.5.2** | 跨课程可靠性修复 | 概念题去重防误杀；求解器容差收回；混合判定帮助计数；`criteria_source`；通用全流程 AppTest | 313 项通过 |
| **v0.6** | 批量资料 | `corpus.py`；多文件上传；`evidence_refs`；逐文件独立配额；跨文件合并；分组折叠+搜索 | 360 项通过 |
| **v0.6.1** | 批量可靠性修复 | 删除文件保留其余考点；拆开持久化+恢复合并 UI；非 high 角色确认；摘要门控参数化 | 422 项通过 |
| **v0.6.2** | 真实 API 验收与排障 | 推理模型 `reasoning_effort`；求解器误杀修复；`finish_reason` 检查 | 430 项通过 + **真实验收 31.9s** |
| **v0.7.0** | PPT 支持 | `ppt_convert.py`（PowerPoint COM / LibreOffice 转 PDF + 缓存） | 466 项通过 + 真实 COM 冒烟 + live 29.2s |

---

## 三、逐轮工作记录

### 第 1 轮：项目理解与 v0.3 从零落地

**你的提问与要求**
- 上传 v0.3 项目说明，要求先通读理解目标与结构，**先不要动手**，给出理解与疑问。
- 我提出 6 个疑问后，你给出明确决策：
  1. 统一 DeepSeek API（`deepseek-flash`，`https://api.deepseek.com/v1`），Key 从 `.env` 读取，提供 `.env.example` 与 `.gitignore`；
  2. 温度：结构化 0.2 / 生成 0.7；max_tokens：讲解 2048、结构化 4096、摘要 1536；失败重试一次，沙箱 3s 超时；
  3. 「待核实」简化为提示信息；考点由 LLM 自动提炼不硬编码；JSON 加 Schema 校验+重试；
  4. 代码放在现有 `D:/finalmate-demo/`；
  5. **批改一次性报告所有错误**，据此修改文档第 3 节 `first_error` 语义与第 4 节第三幕台词。

**我的工作**
- 修改 v0.3 项目文档：`first_error` → `errors` 数组（part/issue/reason）；第三幕台词改为列出三处错误（σ_LT=σ×L、提前期漏算 1 天、第二问风险窗口用错）；第 5 节补模型配置约定。
- 派发 coder 子代理从零实现 Python + Streamlit 应用：资料解析与原页 PNG 预览、讲解补齐推导、仿题生成+沙箱验题、结构化批改与靶向微练。
- 审查关键模块（`state_machine.py`、`schemas.py`、`verification.py`）并独立复跑 `selftest.py`（76 项通过）。
- 应你要求编写 `IMPLEMENTATION.md`。

---

### 第 2 轮：v0.4 修改清单与 8 项实施口径

**你的提问与要求**
- 提供 `FinalMate｜期末复习_Agent_Demo_(v0.4)_修改清单.md`，要求先谈理解与疑问。
- 我核实发现目录中**没有可重复运行的 AppTest 用例**，并提出 8 个编码前问题。
- 你逐条给出 8 项最终决定：
  1. 批改 LLM Schema 彻底删除 `status_label`/`next_action`，补 `part_results`；`is_correct`/`is_complete`/`missing_parts` 等全由 Python 计算；
  2. 提示计数按收到的实际帮助（明确表格），新增 `help_events`；
  3. 混合能力方案：新增 `abilities.py`（10 项 ROP 能力）+ 模型按小问声明覆盖，强调「覆盖≠掌握」；
  4. 可信求解器采用题型注册表 `finalmate/solvers/`，三态 `verified / failed / unsupported`；
  5. 默认路径不再执行模型 Python，`verification_code` 从 Schema/提示词/流程删除，`verification.py` 转 legacy；
  6. 实现轻量可用的迁移练习；
  7. 新增 `sample_data/rop_reference.json`（人工核对 Q4，SHA-256 绑定内置文件）；
  8. 本轮完成 P0–P2 与 T01–T14，新增 `live_test.py`（无 Key 明确跳过）。

**我的工作**
- 落盘 `FinalMate_v0.4_实施口径.md`。
- 恢复同一 coder 子代理实施 v0.4：新增 `abilities.py`、`grading.py`、`dedupe.py`、`materials.py`、`solvers/`、`apptest_e2e.py` 等。
- 修复已复现 bug：`errors=[]` + 待修正不再被误判为独立答对；新增「待补充」状态；讲解固定演示参数与去重。
- 独立复跑：离线 127 项 + 页面 94 项全部通过；更新 `IMPLEMENTATION.md`。

---

### 第 3 轮：v0.5 通用化可行性审查与 v0.5.1 修复

**你的提问与要求**
- 你手动将项目通用化，要求**只读不改**，判断通用化是否可行。
- 我给出结论后，你提供 `FinalMate_通用性审计.md`（合并版），要求说明修改方向与困惑。
- 我提出 7 个困惑，你给出 v0.5.1 执行口径：
  1. 本轮只做两个 P0 + 三个小 bug，能力清单外置与通用验题层单独立项；顺手清理课程名与公式检测需限定改动面；
  2. 必须新增回归测试（缺 profile 的 "Reorder point under EOQ" 走 general；通用批改一致性断言）；
  3. `profile` 固定 `{rop_normal, general}`，路由必须写 `profile == "rop_normal"`（不能用 `!= "general"`），彻底删除标题正则 fallback；
  4. 通用验题层区分 A（程序结构自检）/B（第二 LLM 比对）/C（混合），未来先做 A，不回到脚本执行；
  5. 能力外置放侧栏、默认不拦路、仅教师/演示者确认；本轮不做；
  6. 真实 API 验收挂起（无 `.env`）；
  7. 版本号定 **v0.5.1**，分类清理版本残留。

**我的工作**
- 派出 explore 子代理（agent-1）通读 6846 行代码并用 mock 实测，确认内容生成链路通用，但存在两个 P0：
  - 断点 1：`profile` 非必填 + 标题正则导致库存类课件误走 ROP 求解器而硬失败；
  - 断点 2：`GENERAL_GRADE` 从 ROP 模板字符串截断，缺两条 Python 强校验规则，易卡「待核实」。
- 派 coder 修复：Schema 强制 `profile`、`GENERAL_GRADE` 独立成文、`ABILITY_ORDER` 移到合并后、`build_materials()` 加门控、通用去重加入答案与 criteria 摘要、限定文案清理。
- 新增 28 项测试，独立复跑 **251 项通过**。

---

### 第 4 轮：你的只读复核与 v0.5.2 跨课程可靠性修复

**你的提问与要求**
- 你对 v0.5.1 做了只读静态审查，指出 6 大问题（部分为本次修改引入的新问题）：
  - **P0-1**：通用去重「答案+criteria 相同即拒」会误杀不同 SWOT 案例；且 `test_general.py` 没写 `seen_questions`，绕过了真实页面的去重路径；
  - **P0-2**：ROP 求解器允许模型声明容差、整数四舍五入比较、`reference_values`/`final_answers`/`reference_answer` 可能不一致；
  - **P0-3**：一问明确错误 + 一问待核实时，学生看到了纠错反馈，但 `hints_used` 仍为 0；
  - **P1**：能力应按题型隔离、同一能力允许多条不同错误、通用批改需明确允许替代答案并区分 `criteria_source`。
- 你同时修正了我审计中的三点：profile 必填只解决结构不解决语义误判；不必为每门课写求解器；建议收敛为「本轮独立作答验证」。
- 我提出 4 个口径问题，你确认最终方案：容差由 Python 全权管理（附容差表）；`criteria_source` 按小问声明且 `teacher` 必须能核对原文（文档存在/页码范围/excerpt 匹配），无法核对降级 `model_generated`，**所有来源均允许成立的替代解法**；概念题去重优先防误杀但保留关键条件差异；ROP 保留绿色已验证标签但文案注明「参考数值经程序独立复核，作答步骤由模型评价」，通用题显示「模型评估通过」。

**我的工作**
- 先独立核实两项关键指控（测试绕过 `seen_questions`、`register_help` 仅在 `STATUS_REVISE` 触发），确认属实。
- 落盘 `FinalMate_v0.5.2_实施口径.md`，派 coder 实施：
  - 去重重构：比较 `stem + parts.prompt`，保留数字/符号/否定词，概念题同答案放行；
  - 求解器删除模型容差，整数严格比较，三处答案一致性校验，Python 复核值成为批改权威数值源；
  - 帮助计数与整体状态解耦，结构冲突时隐藏不可信错误分析；
  - 能力注册表按题型隔离、`model_correct` 独立分组、每小问 `criteria_source` 原文核对与降级、上传资料默认关演示；
  - 新建 `apptest_general_e2e.py`。
- 独立复跑 **313 项通过**。

---

### 第 5 轮：批量上传方案与 v0.6「索引全部、按需装配」

**你的提问与要求**
- 你希望一次上传很多 PPT 和作业并生成，要求**先列方案审查**。
- 我提出从「全量装入上下文」改为「**索引全部、按需装配**」（逐文件提炼 → 跨文件考点索引 → 选中考点只装相关页证据包，不引入向量库）。
- 你认可方向，但纠正 1 处表述并补充 4 个细节：
  - **纠正**：「核心链路零改动」仅指批改/求解器/状态机/微练；证据引用结构必须改为 `evidence_refs: [{doc_id, role, pages}]`，同步改 Schema、`_normalize_topics()`、`topic_refs()` 与原页预览；
  - 配额按**每份文件独立预算**，不能均分；长文件分批摘要需写死触发阈值；
  - 跨文件合并设硬门槛：`profile` 相同 + 关键公式或能力项一致，存疑分开，保留合并依据并支持拆开；
  - `rop_reference.json` 明确仅绑内置示例；原题指纹跨文件但去掉 `doc_id`；并发 2–3，单份失败标红可重试；
  - 四点拍板：①PDF-only；②自动判定角色+提炼前人工确认，低置信度标待确认；③严格合并；④按来源分组折叠+独立「跨文件」组+搜索框。

**我的工作**
- 落盘 `FinalMate_v0.6_实施口径.md`，派 coder 实施：
  - 新增 `finalmate/corpus.py`：批量文档模型、角色判定、每文件独立预算、≥40 页或 ≥3 万字符按 20 页分批、并发 ≤3、双门槛合并与拆开；
  - `TOPIC_SCHEMA` 引入 `evidence_refs`；原题指纹跨文件生成；
  - UI 支持多文件上传、角色确认、失败重试、来源分组折叠+跨文件组+搜索；
  - 新增 `apptest_batch_e2e.py`。
- 独立复跑 **360 项通过**。

---

### 第 6 轮：你的只读复核与 v0.6.1 批量可靠性修复

**你的提问与要求**
- 你复核 v0.6 代码，指出 2 个 P0 bug 与若干口径不一致：
  - **P0-1**：删除任意文件会把剩余所有文件的考点清空（`_remove_entry` 未传 `doc_topics` 给 `_set_corpus`）；
  - **P0-2**：「拆开为独立考点」不持久，后续 `_remerge()` 会重新合并；
  - 角色判定只有关键词没有 LLM、medium 置信度静默放行、「每份 8 万字」表述误导、摘要隔离未看 `is_sample`、装配配额覆盖 bug、`"ps"`/`"key"` 关键词过宽、死代码等。
- 我逐条独立验证：**10 项成立**，并修正你两处表述——`extract_topics()` 被 `live_test.py` 使用不是死代码；你本地缺 `jsonschema` 无法复跑是环境依赖问题，非测试数字失实。
- 你确认三点：非 high 一律人工确认+关键词词边界匹配；`no_merge` 标记打在原组件考点上，**必须有「恢复合并」UI 才称可撤销**；配额统一表述为「课件 3.2 万 / 作业 2.8 万 / 答案 2 万字」。并补充 P0-1 传参与 P1-6 `allow_reference` 参数约束。

**我的工作**
- 落盘 `FinalMate_v0.6.1_实施口径.md`，派 coder 修复：
  - `_remove_entry()` 保留剩余考点并重算合并项，唯一出处被删时清空当前会话；
  - `no_merge` 持久化 + `fm_merge_log` 记录 + 「恢复合并」按钮；
  - 非 high 角色必须确认，关键词改词边界匹配；`allow_reference` 显式门控；装配配额同 doc_id 合并页数+硬上限；solutions 指纹只收含题目表述的块；删除死代码。
- 新增 `apptest_v061.py`，独立复跑 **422 项通过**。
- 你随后补充 3 条不阻塞边界（同文件合并无法拆开、`no_merge` 按 id 继承、角色确认变严的演示副作用），我记入 `IMPLEMENTATION.md` 已知边界并收紧口径文档措辞。

---

### 第 7 轮：本地环境排障与 openai 版本兼容

**你的问题**
- PowerShell 执行策略拦截 `.venv\Scripts\Activate.ps1`，你直接 `pip install` 到了全局 Python 3.13，导致全局 `openai` 从 3.68.0 被 `openai<3` 约束降级到 2.54.0。

**我的工作**
- 用 2.54.0 全量复跑 422 项测试通过；给出执行策略三种解法（`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` / Bypass / 直接调用 venv python）与全局降级风险提示。
- 你随后将 `requirements.txt` 改为 `openai>=1.40,<4` 并恢复全局 3.68.0，验证不再降级，并清理了个人配置文件。
- 我用恢复后的 **openai 3.68.0** 复跑 422 项全部通过，删除空壳 `.venv`，明确说明：离线测试均为 mock，真实 HTTP 调用仍待 Key 验证。

---

### 第 8 轮：首次真实 DeepSeek 验收与 v0.6.2 排障

**你的反馈**
- 填好 `.env` 后运行 `python live_test.py`，报：
  `[FAIL] LLM 调用失败：LLM 调用失败（已自动重试 1 次）：模型返回了空内容`

**我的工作（直接用本地 Key 做最小化诊断，不输出 Key）**
1. **定位根因**：`deepseek-flash` 是推理模型，提炼考点时 `finish_reason=length`，1536 个 token **全部耗在 `reasoning_tokens` 上，正文 0 字节**；讲解节点（2048）同样被截断。修复：新增 `reasoning_effort`（默认 `"none"` 关闭思考链，`DEEPSEEK_REASONING_EFFORT` 可调），提炼/讲解 max_tokens 调为 4096，并在 v0.4 口径补修订注记。
2. **修正验收脚本选题**：模型实际提炼出 4 个考点（报童、EOQ、缺货模型、ROP），脚本误取 `topics[0]`（general 报童）。改为显式选 `profile == "rop_normal"`。
3. **修复求解器三类真实误杀**：
   - 第 2 问中间量 `mean_remaining` / `sigma_remaining` / `remaining_z_score`（如 1.1667）未入 `values`，导致模型写「z = 1.1667」被误判冲突 → 全部纳入 Python 复核值；
   - 概率百分数写法 `87.8%` 的容差按 100 倍尺度计算；
   - 题干一致性检查从仅搜总题干扩展为 `stem + 全部小问 prompt`（`15 kg` 常只出现在小问里）；参考解答只校验结论标签后的数字，避免中间算术 `21/18` 被误杀（`final_answers` 仍严格校验）。
4. **修复 `live_test.py` 4 处 `timed()` 返回值解包错误**。
5. **结果**：`live_test.py` 全流程通过，总耗时 **31.9s**：
   - 提炼 5.4s → 讲解 11.1s（5768 字符）→ 首题出题+复核 6.5s（1 次通过）→ 首次批改 2.9s（待修正，错误 2 + 缺答 b，无虚构错因、无冲突）→ 完整修正 1.7s（提示后改对）→ 微练+复核 4.1s（1 次通过，参数与演示脚本一致）。
6. 新增 5 条真实回归断言，文档更新为 v0.6.2。

---

### 第 9 轮：收尾边界（`finish_reason` 检查）

**你的反馈**
- 指出 3 个小问题：全项目未检查 `finish_reason == "length"`；本地 `.env` 缺新变量行；`IMPLEMENTATION.md` 写「5 个问题」实际列了 6 条。并确认侧栏 `LLMConfig` 走 dataclass 默认值非 bug。

**我的工作**
- `llm.py` 补 `finish_reason` 检查：空内容报错携带原因；撞 `length` 上限自动重试一次，仍截断则记告警日志并保留已生成内容。
- 在不读取、不打印内容的前提下，静默为本地 `.env` 追加 `DEEPSEEK_REASONING_EFFORT=none`。
- 修正文档数字并补记改进，新增 3 条断言（离线 262 项，总计 430 项通过）。

---

### 第 10 轮：PPT 识读方案探讨（三轮问答，未改代码）

**你的提问与要求**
- 你提出「现在只能识别 PDF，想加 PPT 识读；当初设计时担心 PPT 试读不准」，问有什么方法，**先不改代码**。

**我的工作（第一轮：拆解担忧）**
- 先厘清「PPT 转 PDF（格式转换）」与「PDF 抽文本（内容识别）」是两段，你担心的「不准」发生在后者，与前者无关；列出转 PDF 可能踩坑的 5 类（公式是图片、文本框溢出、特殊字体、SmartArt、动画/备注）。
- 给出 4 种转换方案并排序：A LibreOffice 无头转换（推荐）/ B PowerPoint COM（最保真）/ C 纯 Python 库（不可无损）/ D 云 API（有隐私顾虑）；建议转换后加「页数 + 空白页」校验。

**你的追问**
- 「不改代码能直接加 PPT 识读吗？」→ 我回答：**不能真正实现**（`.pptx` 是 zip+XML，现有解析器读不懂），但给了一个零改动变通——**你手动把 PPT 另存为 PDF 再上传**；并预告若要自动识读，只需动「入口 + 前置转换」两处、核心逻辑不动。

**你的追问（第二轮）**
- 「先不改代码，加一个 PPT 识读可以吗？」→ 我回答：**可以，且是低成本加法**，明确三处改动点（入口 / 转换器 / 交接复用），代价是新增「本机要有能把 PPT 转 PDF 的工具」。

**你的追问（第三轮）**
- 「不通过 PPT 转换实现呢？（直接读 pptx 本体）」→ 我回答：**技术上可行但对本场景是下策**——用表格对比「转 PDF vs 直接读 XML」两条路，指出直接读 XML 读不出公式（OMML）、阅读顺序要自己重建、图片型内容全丢，而你的课件核心正是 EOQ/ROP/z 值这些公式，绕开现有已调好的 PDF 抽取器反而更不准。

**我的补充建议**
- 提醒：判断两条路哪条能走通，取决于你课件里的公式是「插入的 Office 公式」还是「截图图片」——这决定直接读 XML 是否可行。

---

### 第 11 轮：v0.7.0 PPT 支持实施

**你的提问与要求**
- 你把开发方的 v0.7 方案发来，要求我核实技术判断并给出对 3 个确认点的建议。

**我的工作（先审方案，再给口径）**
- 逐条核实开发方判断全部成立：否决 `python-pptx`（丢公式、无法渲染 PNG 会让「原页核对」失效）、本机有 PowerPoint 无 LibreOffice、一页幻灯片=一页 PDF 后续管道零改动、COM 三坑（`CoInitialize`、进程泄漏、串行转换）、SHA-256 哈希缓存（Streamlit 每次点击重跑）都对。
- 对 3 个确认点给出明确建议：①无转换器时**明确报错 + 手动另存 PDF**，不做 python-pptx 纯文本降级（违背「诚实降级」原则）；②演讲者备注**本轮不做**（可能污染 `evidence_refs`，留作 P2）；③`.pptx` 和 `.ppt` **都收**（成本近零）。

**你的确认**
- 按我的建议三点都采纳，认可方案，开工 v0.7「PPT 支持」。

**实施结果（开发方完成 + 我复跑验收）**
- 落盘 `FinalMate_v0.7_实施口径.md`，实现：
  - 新增 `finalmate/ppt_convert.py`：PowerPoint COM（工作线程初始化、`DispatchEx`、`SaveAs(..., 32)`、`finally` Close/Quit、全局锁串行、120s 看门狗）→ LibreOffice 兜底 → 明确报错；SHA-256 会话缓存 + 模块 LRU；100MB 上限；
  - 上传器支持 `.pdf/.pptx/.ppt`（拒 `.pptm`），单份失败隔离；
  - `requirements.txt` 加 `pywin32>=306; sys_platform == "win32"`。
- **本机真实 COM 冒烟**：构造 2 页 PPTX → 导出 PDF（7.16s）→ PyMuPDF 读出文本，无 `POWERPNT.EXE` 残留。
- 独立复跑 **466 项通过**，真实 `live_test.py` 通过（29.2s）。

---

### 第 12 轮：Streamlit 首次启动邮箱提示

**你的反馈**
- 运行 `python -m streamlit run app.py`，弹出 Streamlit 首次运行的邮箱订阅提示（`Email:`），你截图问怎么处理。

**我的工作**
- 说明这是首次运行的一次性提示（非报错），回车跳过即可。
- 帮你在 `C:\Users\Panasonic\.streamlit\credentials.toml` 写入 `email = ""`，永久关闭该提示；给出后续启动、访问 `http://localhost:8501`、以及界面手动三幕验证的完整步骤。

---

## 四、典型问题与经验教训（值得保留的排障记录）

1. **「模拟全绿 ≠ 真实可用」**
   - 最典型的例子是 `test_general.py` 未写 `seen_questions`，导致去重在测试中从未触发；以及离线 mock 永远测不出 `deepseek-flash` 是推理模型、思考 token 会计入 `max_tokens`。
   - 教训：关键用户路径（删除、拆开、角色确认、选题）必须有与页面一致的 AppTest；真实 API 验收不可长期挂起。
2. **单一信号源原则**
   - 路由双信号（标题正则 + profile）、状态双判定（模型 status_label + Python 状态机）都引发过 bug。最终都收敛为 Python 单一权威来源。
3. **提示计数看「学生收到了什么」而非「状态叫什么」**
   - 只要展示了纠错反馈就计帮助；结构冲突时先隐藏不可信反馈再谈计数。
4. **程序校验要区分「最终结论」与「中间过程」**
   - 对自由文本解答逐数字扫冲突会误杀正常算术（如 `21/18`）；但 `final_answers` 与结论标签后的数字必须严格匹配 Python 复核值。
5. **Windows + Streamlit 的 COM 集成要点**
   - 子线程 `CoInitialize`、独立实例防误关用户文档、全局锁串行、SHA-256 缓存防 Streamlit 重绘重复转换。

---

## 五、项目文档索引

| 文件 | 用途 |
|---|---|
| `FinalMate｜期末复习_Agent_Demo_(v0.3).md` | 原始产品方案（已同步 v0.3 全部错误批改口径） |
| `FinalMate｜期末复习_Agent_Demo_(v0.4)_修改清单.md` | v0.4 需求与 T01–T14 验收表 |
| `FinalMate_v0.4_实施口径.md` | v0.4 八项决策（含后续 v0.5.2 / v0.6 / v0.6.2 修订注记） |
| `FinalMate_通用性审计.md` | v0.5 跨课程通用性审计（合并版） |
| `FinalMate_v0.5.2_实施口径.md` | 跨课程可靠性修复口径（去重/容差/帮助计数/criteria_source） |
| `FinalMate_v0.6_实施口径.md` | 批量资料架构与 evidence_refs 口径 |
| `FinalMate_v0.6.1_实施口径.md` | 批量可靠性修复口径与遗留边界 |
| `FinalMate_v0.7_实施口径.md` | PPT → PDF 转换方案与保真边界 |
| `IMPLEMENTATION.md` | 实现说明主文档（含各版本变更记录、测试映射、已知边界） |
| `FinalMate_项目全程工作记录.md` | 本文档：全周期协作与修改编年史 |

---

## 六、当前遗留事项与后续路线

### 待真实环境验收
- **通用课程真实模型质量**：`live_test.py` 目前只覆盖内置 ROP；需上传非 6100 真实课程资料（建议含一份标题带 "reorder point" 的非 6100 课件，验证路由与降级），检查考点提炼、通用出题、开放题批改与 `criteria_source` 判定质量。
- **批量 PPT 真实验收**：当前 `.pptx` 转换仅做了「2 页冒烟 + 13 项 mock 上传路由」，尚未用真实课程 PPT（含公式、SmartArt、图表）批量上传验证转换保真度与批量管道；尤其需确认公式导出后 PyMuPDF 能否抓全、以及多份 PPT 并发转换的稳定性。

### 已立项未做（P2 / 后续）
- **通用验题层 A（程序结构自检）**：检查 `final_answers` 键覆盖、`criteria` 非空、题干数字与参数一致、能力 ID 合法；结论标「结构自检通过（未独立复核）」，不授予 `verified`。
- **课程专属能力清单外置**：侧栏「考点配置」由教师勾选/补充，确认后锁定到会话（不做学生勾选，避免删弱项作弊）。
- **PPT 演讲者备注提取**：作为 P2 增强，需验证不污染 `evidence_refs` 对应关系。
- **首屏 LLM 角色判定**：当前为文件名+首页关键词规则，非 high 一律人工确认。

### 已知小边界（不阻塞）
- 同文件分批合并项不提供「拆开」（仅跨文件合并可拆）；
- `no_merge` 标记按考点 id 继承，重新提炼后 id 变化会丢失拆开状态；
- 角色确认收紧后，真实文件多落 medium，演示需逐个确认；
- 会话记录仅存于 `st.session_state`，刷新不保留；无长期画像与多课程管理。
