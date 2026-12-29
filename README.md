# FinalMate

基于课程资料的期末复习 Agent：上传课件 / 作业 / 答案，自动提炼考点、出题、批改并追踪错题，提供蓝白风格的 Streamlit 复习工作台。默认接入 DeepSeek API，支持文字对话与图文辅助。

## 快速开始

```bash
python -m pip install -r requirements.txt

# 复制配置模板并填入自己的 DeepSeek API Key
cp .env.example .env

python -m streamlit run app.py
```

- API Key 从 `.env` 的 `DEEPSEEK_API_KEY` 读取，也可在应用左侧栏临时填写（不写回 `.env`）。
- Base URL 填到接口根路径，如 `https://api.deepseek.com/v1`，应用自动追加 `/chat/completions`。
- 学习进度默认保存在项目目录 `.finalmate/progress.sqlite3`，可用环境变量 `FINALMATE_DB_PATH` 指定其他路径。
- 仓库内不含真实密钥（`.env` 已被 `.gitignore` 排除），也不含示例资料 `sample_data/`。

## 功能概览

- **资料导入与考点提炼**：支持 PDF / PPT / PPTX，按角色（课件、作业、答案、历年题、笔记、评分标准）处理并提炼考点。
- **个性化出题与批改**：结构化 JSON 输出 + JSON Schema 校验，验算断言脚本沙箱执行，失败自动重试。
- **学习进度存档**：SQLite 存档，手动保存保留上一版，支持恢复与备份；可选课程库支持多课程管理与今日计划。
- **图文辅助**：可选外部读图与插图服务（默认关闭）。
- **连接测试**：内置文字模型连接测试，四种状态展示与错误诊断。

> 2026-12-29 更新：移除了「一键加载示例」入口及内置示例数据加载逻辑，正式上线仅需上传真实课程资料即可使用。

## 项目结构

```
app.py                  # Streamlit 入口与工作台
finalmate/              # 核心包
  agent.py              # Agent 主流程
  state_machine.py      # 复习状态机
  llm.py                # DeepSeek 客户端封装
  prompts.py            # 全部提示词
  corpus.py             # 资料语料处理
  solvers/              # 学科求解器（如 ROP 常规题）
  grading.py            # 批改
  verification.py       # 验题 / 校验
  library.py / library_ui.py  # 课程库
  visuals.py / visual_ui.py   # 图文辅助
  web/                  # 工作台样式与交互脚本
```

## 文档与测试

- 设计、实施与验收记录见 `IMPLEMENTATION.md` 及根目录 `FinalMate_*.md` 系列文档。
- 单元与端到端测试：`python -m unittest selftest`、`python -m unittest test_v08`、`python -m unittest test_text_connection` 等（本机模拟接口，无需外部服务）。
