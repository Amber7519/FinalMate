# FinalMate v0.7 实施口径 · PPT 支持

**状态**　已确认 · 2026-12-17 · v0.7「PPT 支持」
**路线**　上传入口将 PPT 高保真转为 PDF，接入现有 PyMuPDF 管道；**不用 python-pptx 做正文降级**
**已确认决策**　①无转换器明确报错提示手动另存 PDF；②本轮不做演讲者备注；③`.pptx` 与 `.ppt` 均支持

## 1. 总体流程

```
上传 .pptx / .ppt（单文件 ≤100MB）
    ↓
按源文件 SHA-256 查询会话转换缓存（Streamlit 重跑不重复转换）
    ↓ 未命中，串行转换（在 LLM 并发提炼之前）
1. Windows + PowerPoint COM 导出 PDF（本机已确认可用）
2. LibreOffice soffice --headless 导出 PDF（跨平台兜底）
3. 均不可用 → 明确报错「未检测到 PowerPoint / LibreOffice，请先用 Office/WPS 另存为 PDF 后上传」
    ↓
PDF bytes → 现有 PDFDocument 加载
    ↓
后续角色判定 / 逐文件配额 / 分批 / evidence_refs / PNG 预览零改动复用
```

## 2. 新增模块 `finalmate/ppt_convert.py`

- **转换器探测**：`detect_converter()` 按 PowerPoint COM → LibreOffice → 无（抛 `PPTConversionError`）排序。
- **PowerPoint COM**（`pywin32`）：
  - 子线程必须 `pythoncom.CoInitialize()`，结束 `CoUninitialize()`；
  - `DispatchEx("PowerPoint.Application")` 独立实例；`Presentations.Open(..., ReadOnly=True, WithWindow=False)`；`SaveAs(pdf_path, 32)`（ppSaveAsPDF）；
  - `finally` 中强制 `Close()` / `Quit()`，防止残留 `POWERPNT.EXE`；
  - 全局锁串行执行；单文件 100MB 上限；超时看门狗（建议 120s）。
- **LibreOffice 兜底**：`soffice --headless --convert-to pdf --outdir <tmpdir> <src>`，subprocess 超时 120s，检查输出 PDF 非空且可被 PyMuPDF 打开。
- **缓存**：以源文件字节 SHA-256 为键缓存 PDF bytes（会话内 `st.session_state` + 模块内 LRU 可选），重绘不重复启动 PowerPoint。
- **清理**：每次转换使用独立临时目录，`finally` 清理；源文件名保留用于展示（可标注「由 PPT 转换」）。
- **异常隔离**：单份 PPT 转换失败标记该文件失败并展示原因，不影响同批其他文件。

## 3. 上传与依赖

- `app.py` 上传器接受 `["pdf", "pptx", "ppt"]`；`.pptm` 等宏格式拒收。
- 转换在资料导入阶段串行完成；UI 可显示「正在转换 PPT → PDF…」。
- `requirements.txt` 增加 `pywin32>=306; sys_platform == "win32"`。
- 不改动 `corpus.py` 配额/合并/预览逻辑、求解器、批改、状态机。

## 4. 保真边界（写入 IMPLEMENTATION.md）

- 原生 Office 公式导出 PDF 后为矢量路径，PyMuPDF 文本提取可能仍抓不全公式符号——与现有 PDF 同源，由现有「公式可能缺失提示 + 原页 PNG 核对」兜底。
- 本机 PowerPoint 若被激活/更新弹窗占用，COM 转换可能偶发失败 → 明确报错提示手动另存 PDF。
- 演讲者备注本轮不提取（记为后续 P2）。

## 5. 测试与版本

- **离线单测**（mock COM / subprocess）：转换器优先级、无转换器报错、SHA-256 缓存命中不重复转换、COM 异常时进程清理、100MB 上限、`.ppt/.pptx` 路由与 `.pptm` 拒收。
- **本机冒烟**（环境允许时）：构造最小 2 页 PPTX → 真实 COM 导出 PDF → PyMuPDF 读取页数与文本 → 清理临时文件与进程。
- **回归**：原有 430 项测试一条不删、全部通过。
- 版本 `0.7.0`；`IMPLEMENTATION.md` 顶部记录；`live_test.py` 保持可用。
