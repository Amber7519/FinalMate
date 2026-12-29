# FinalMate v0.6.1 实施口径 · 批量可靠性修复

**状态**　已确认 · 2026-12-14 · v0.6.1（v0.6「批量资料」的 bugfix 轮）
**输入**　用户只读复核（2×P0 + 4×P1 + P2 若干）+ 三点确认答复 + 两条开工约束
**已收回的表述**　① `agent.extract_topics()` 被 `live_test.py:76` 使用，不是死代码；死代码仅 `apply_materials()` 与 `load_uploaded_docs()`。② 360 项测试在用户环境因缺 `jsonschema` 无法复跑（`pip install -r requirements.txt` 解决），数字采信。

## P0-1 · 删除文件不再清空全部考点

- `_remove_entry()` 禁止用默认参数调 `_set_corpus()`：把剩余文件的 `doc_topics` 显式传入（或手工更新），并同步重算 `fm_topics`、`fm_merge_log`、考点计数。
- 若被删文件是当前选中考点的**唯一**出处来源 → 清空 `fm_topic` / `fm_session`；否则选中考点保留（其 evidence_refs 自动少一段）。
- 测试断言：删 1 份后其余 4 份考点仍在、合并项正确、当前选中未受影响。

## P0-2 · 拆开持久化（no_merge）+ 恢复合并 UI

- 标记打在 `fm_doc_topics` 里的**原组件考点**上（如 `no_merge: true`），`_can_merge()` 尊重标记；不物理拆散。
- `fm_merge_log` 保存原 `merged_id` / `components` / `basis`，拆开时追加记录。
- 界面在被拆组件考点旁提供「恢复合并」按钮（依据 fm_merge_log 重建合并项、清除标记）——**有 UI 才允许文档写"可撤销"**。

## P1-3/4/9 · 角色判定收紧 + 关键词词边界匹配

- **非 high 一律需人工确认**（medium/low/default 都显示确认勾选框），确认前不可提炼；本轮不做 LLM 首屏判定（有 Key 后单独立项）。
- 文件名/首页关键词改为**词边界/分词匹配**，删除 `"ps"`、`"key"` 这类过宽子串（"chapters.pdf" 不得因含 "ps" 被判为作业）。

## P1-5 · 文档口径

统一改为「每份文件按角色独立配额：课件 3.2 万 / 作业 2.8 万 / 答案 2 万字」，删除"每份 8 万字"表述。

## P1-6 · 内置摘要门控参数化

- `agent.build_topic_sources()` / `build_materials()` 等改为接收 `allow_reference: bool` 参数；**函数内部不再无条件 `load_rop_reference(docs)`**。
- app 层从会话 `fm_reference`（已按 `is_sample` 门控，app.py:332）传入；上传资料恒为 False。
- `live_test.py` 走内置示例时显式传 `True`，保持原验收语义。
- 测试：字节与内置示例相同的上传文件不触发摘要注入。

## P2-7 · 装配配额修复

同一 `doc_id` 的多段 `evidence_refs` **先合并页数再算配额**；总额硬上限 30,000 字符，删除会突破上限的 1200 保底（改为 `min(保底, 剩余预算)` 或按页占比后归一化）。

## P2-8 · solutions 指纹收敛

仅含题目表述标记（`?` / `Find` / `Calculate` / `Determine` / `求` / `计算`）的答案块进入原题指纹；纯解答段落不入指纹。

## 死代码

删除 `app.py` 的 `apply_materials()` 与 `load_uploaded_docs()`；`agent.extract_topics()` 保留（live_test 使用）。

## 测试与版本

- 新增 AppTest：删除路径（5 份删 1）、拆开→重提炼仍保持拆开、恢复合并重建合并项、非 high 角色需确认、词边界匹配（chapters.pdf 不判 homework）、上传同字节文件不注入摘要、配额硬上限。
- 原有 360 项一条不删、不得退化。
- 版本 0.6.1；IMPLEMENTATION.md 顶部记录；live_test.py 继续 SKIP。


## 遗留（不阻塞）

1. 拆开仅适用于跨文件合并项；同文件分批合并在重建后 merged 标记重置，无拆开按钮。
2. no_merge 按考点 id 继承；重新提炼后模型给出的 id 变化时拆开状态丢失。
3. 非 high 一律人工确认：真实课程文件大概率落 medium，演示多一步操作；首屏 LLM 角色判定留待有 Key 后单独立项。
