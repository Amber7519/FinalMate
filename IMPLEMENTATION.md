# FinalMate v0.9.0｜存档隔离、课程库与图文辅助

默认仍可使用单门课的手动存档。课程库、外部读图和插图服务分别开启。下方 v0.8 及更早记录保留当时的验收范围。

## 蓝白复习工作台

在项目目录执行 `python -m pip install -r requirements.txt`，再用 `python -m streamlit run app.py` 启动。工作台使用 Streamlit 1.68 的 HTML 接口加载项目自带的样式和交互脚本。旧环境请先更新依赖并重启服务。

- 拖动面板标题栏或右上角六个点，蓝线表示放下后的位置。宽屏支持左右换栏、上下排序，窄屏按单列排序。聚焦六点按钮后也可以用方向键移动面板。拖动中按 Esc 取消。
- 点击标题栏的小箭头可折叠或展开面板。点击顶部模型状态可直接定位到文字模型配置。「重置布局」恢复默认位置并展开面板。
- 布局保存在同一浏览器、同一站点的本地存储中。宽屏和窄屏各自记住顺序，折叠状态共用。布局只涉及面板编号，不保存文件、密钥或答题内容。移动不会重新上传资料、提交答案或调用模型。
- 「导入资料」中的虚线区域接受 PDF、PPT 和 PPTX。选中文件后点击「读取文件并判定角色」，再从「课程文件」核对资料并提炼考点。仅拖动面板时请握住标题栏，避免误选文件。

## 文字模型连接测试

点击右上角状态，或展开「模型设置 → 文字模型」。填写 API Key、Base URL 和模型名，点击「测试连接」。Base URL 填写到服务的接口根路径，例如 `https://api.deepseek.com/v1`，应用自动追加 `/chat/completions`。

| 顶栏状态 | 含义 |
| --- | --- |
| 未配置 | 有一项或多项为空。设置面板会指出缺少的字段，测试按钮暂不可用。 |
| 已配置未测试 | 三项已填，但当前配置还没有测试结果。 |
| 连接成功 | 最近一次手动测试收到有效文字回复。 |
| 连接失败 | 测试未通过。打开文字模型设置查看具体原因，或将鼠标悬停在状态上查看。 |

点击一次只发出一次短对话请求，沿用当前的模型、地址、密钥与推理设置。测试固定要求模型回复 OK，输出预算 64 个 token，SDK 超时参数为 20 秒，不自动重试。请求不含课件、作业、答案或学生对话，服务商仍可能收取少量费用。测试通过仅代表当时的短对话可用，不能保证长文提炼、JSON 格式和判分质量。

修改密钥、地址或模型名并提交输入后，旧结果立即清除，改回原值也需要重新测试。配置和结果只保留在当前会话，不写回 `.env` 或课程存档。正常提炼和练习不会更新手动测试状态。测试结果独立于读图和插图服务。

本机执行 `python -m unittest test_text_connection` 可验证四种状态、配置变化、请求次数、错误诊断和密钥保护。测试通过本机模拟接口调用实际 SDK，无需外部服务。

## 本机存档与真人试点

普通模式按资料内容、顺序、名称和角色匹配记录。手动保存会在同一 SQLite 写事务中保留上一份不同的记录，相同内容再次保存不会挤掉上一版。「恢复上一版并替换当前进度」先读回页面，再手动保存才能让它成为最新版本。老数据库在下次保存时建立历史表。恢复仍只接受白名单字段。

未设置 `FINALMATE_DB_PATH` 时使用 `.finalmate/progress.sqlite3`。配置指向数据库文件，父目录自动创建。真人试点同机多人必须为每位参与者指定独立目录和数据库路径，并在各自的 PowerShell 终端运行独立进程。例如在项目目录分别执行以下两组命令。

```powershell
$env:FINALMATE_DB_PATH = "D:\FinalMateTrials\P001\progress.sqlite3"
python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501
```

```powershell
$env:FINALMATE_DB_PATH = "D:\FinalMateTrials\P002\progress.sqlite3"
python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8502
```

同一进程的浏览器标签页和隐私窗口共享数据库。不同端口便于分流，仍需由试点组织者控制访问权限。共享机器优先采用独立系统账户或轮流启动服务。数据库和备份均未加密，项目外的路径需自行限制权限。试点结束后按参与者约定处理数据库、备份及转换临时文件。

若存档版本不兼容、JSON 损坏或缺失必要内容，读取时将原始记录写到数据库同目录的 `backups/`，页面提示备份位置。可尝试上一版或重新提炼。备份失败时禁止覆盖坏档。整份 SQLite 文件无法打开、文件系统损坏或缺失 PDF 时无法依靠这份 JSON 还原全部数据。

## 可选课程库

1. 在「我的课程」面板的「课程库与今日计划」中创建空课，或将当前工作区另存为新课。已有手动记录可先载入相同资料并恢复，再另存。勾选同意后，系统才会在本机保存该课的 PDF、PPT 转换件与学习记录。密钥、原始 PPT、图片生成缓存和视觉对话不写入课程表。
2. 课程按独立编号保存，即使资料相同也不共用进度。课程库在页面交互时自动保存，保留最近两版。出现并发修改时拒绝覆盖，可将本次内容另存为新课程，或重新打开最新版本。在课程库中恢复上一版会自动保存为当前版。
3. 已有上传资料的课程支持追加文件，按源文件内容跳过重复项。「只提炼新增资料」保留已有练习的考点边界，如需合并，请在「考点列表」确认。示例课单独保留，避免示例摘要进入其他课程。历年试题沿用作业处理，笔记和考试范围沿用课件处理，评分标准沿用答案处理，提炼时附上具体用途。
4. 打开「查看今日计划与跨课错题」，填写开始时间和总分钟数，可优先选择或跳过部分课程。计划最多排三门，每门尽量预留 15 分钟，课间 5 分钟计入总预算。可手动调时、开始练习、标为完成或撤销。重排会清除当天完成标记。已过考试日期的课仍可手动打开。
5. 排序按 30 天内的考试临近程度、已作答但未独立答对的比例、未作答比例、到期比例、手动重要程度加权，权重依次为 30%、25%、20%、15%、10%。分数只用于排序。跨课错题支持课程、日期、错因和订正状态筛选。同名错因可以汇总，验证证据只属于对应课程的具体练习。

## 图文辅助

- 加载后即可选「对照原图」。已有讲解时左右对照，优先展示考点引用的课件页。引用页按 PDF 物理页标记。图片、矢量图和疑似公式区域按需定位，可用横向、纵向范围微调。无文本扫描件可看图，仍不进入文字提炼队列。
- 「交互图示」提供正态分布、库存与提前期、供需均衡、盈亏平衡、现金流及分析步骤。程序只绘制固定模板与范围内的参数。默认数值是教学示例，不代表原题。练习时隐藏自由读图和生成入口。当前题「查看思路图」成功展示后计一次帮助，重绘不重复累计。题目帮助和完整解法仍按原有规则处理。
- 「模型设置」中的「读图与 AI 插图」默认关闭。分别填写服务根地址、模型名和独立密钥。外部地址使用 HTTPS，本机可用 localhost HTTP。读图需兼容 `/chat/completions` 的图片消息。仅当点击发送按钮时发送所选图片、问题与同选区最近两轮同类追问，整页模式会发送整页。核对公式会要求转写并说明不确定之处。
- 插图需兼容 `/images/generations` 并返回 `b64_json`。仅发送手填描述与固定教学指令，不上传课件，不下载响应中的链接。读图与生成内容均有独立标记，不参与判分、教师依据和能力证据。发送前确认材料可供对应服务使用，远程调用可能收费。

### 换机安装与视觉接口自检

在项目目录使用同一个 Python 环境安装依赖并启动。`requirements.txt` 已包含 `httpx` 和 `Pillow`。

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

首次接入时，先在「模型设置」中的「读图与 AI 插图」填写服务根地址、模型名和密钥。根地址填写到服务提供的 API 前缀，例如 `https://example.org/v1`，应用会追加具体路径。可在加载课件前完成测试。勾选服务或修改配置不会发送请求，点击一次测试按钮会发出一次请求，可能产生费用。更改配置后旧测试结果失效。

| 按钮 | 发送内容 | 通过条件 |
| --- | --- | --- |
| 测试读图接口 | `/chat/completions` 的 `image_url` 消息，图片为内嵌的 Base64 PNG 随机数字图 | 服务准确读出图中数字。未读对时仅表明本次未通过，不代表能确定具体原因 |
| 测试插图接口 | `/images/generations` 的固定几何图形描述，申请一张图 | `data[0].b64_json` 可解码为 800 万像素以内的 PNG、JPEG 或 WebP |

若服务默认返回 `b64_json`，却拒绝 `response_format` 参数，可取消勾选「显式指定返回格式 b64_json」后手动再测。正式生成会沿用此选项。若只返回 `url`，请在提供方调整返回类型或更换模型，应用不会自动访问链接或重试。超时也可能已计费，重试前先看服务记录。

测试请求不发送课程资料，测试结果不进入课程、错题或帮助计数。读图测试通过后，核对公式时仍须逐项比对原页数字、小数点、正负号、上下标和单位。识别结果只供参考，不参与判分。

使用 `python -m unittest test_visual_compat` 可在本机回环地址运行 HTTP 协议测试。该测试验证请求格式、图片解码和失败处理。具体供应商的实际兼容性需用相应账户和模型点击上述按钮验证。

## 可靠性边界

- 通过 `x-finalmate-filter` 标识考点 Schema，复制后仍过滤混入其他能力表的已知编号。结构化输出连续两次因长度被截断时拒绝解析，即使片段看似合法。纯文本仍保留告警。
- T36 超时只回收本程序的转换子进程。COM 启动的 `POWERPNT.EXE` 可能继续运行并占用临时文件。遇到超时先保存自己的文稿，关闭能确认属于本次转换的窗口，再在任务管理器核对启动时间和进程。不能确认归属时保留进程，联系管理员或在保存工作后重启。文件释放后只清理 `%TEMP%` 下确认属于本次转换的 `fm_ppt_*` 目录。不要按进程名批量结束 PowerPoint。
- 本轮离线回归使用 `python selftest.py`、`python -m unittest test_general test_v08 test_reliability test_visual_compat test_text_connection` 和 `apptest_*.py`。`apptest_visual.py` 覆盖原图、读图模拟、图示计数、回滚、跨课切换和今日计划。超时用睡眠子进程复现，未故意卡死真实 Office。视觉服务用模拟响应，未外发课程材料。

## v0.9 离线验收结果

| 检查 | 本轮结果 |
| --- | --- |
| 本地自测 | 287 项通过，包括转换子进程超时后临时目录清理 |
| 单元及集成测试 | 38 项通过，包括 6 项文字模型连接测试和 5 项视觉 HTTP 兼容性测试 |
| 文字模型浏览器检查 | 使用本机模拟接口和虚拟密钥，检查未配置、已配置未测试、连接成功、连接失败及改回原配置后重新测试的流程。360 像素宽的顶栏可显示完整状态 |
| 接入自检页面复测 | `apptest_visual.py`、`apptest_e2e.py`、`apptest_v08.py` 通过，覆盖配置变化后清除旧测试结果、公式核对提示和自检不写入学习记录 |
| 页面流程 | 10 组通过，包含原有 9 组及新增的 `apptest_visual.py` |
| 转换超时边界 | 模拟转换子进程阻塞。整轮测试前后 `POWERPNT.EXE` 进程数与 `fm_ppt_*` 目录数均为 0，未启动真实 COM 进行卡死试验 |

本轮没有调用真实外部模型，也没有进行真人试学。课程切换测试使用合成的课程记录，不能据此判断不同学科的教学效果。

## 使用方法

执行 `streamlit run app.py`。导入一门课的 PDF 或 PPT 后确认资料角色，提炼考点。页面上方可查看资料覆盖、复习建议与各考点的进度。搜索只筛选考点列表，选择其他考点才会切换当前作答。

切换考点时，本次会话自动保留当前题、草稿、讲解、追问、帮助次数和批改结果。需要跨会话使用时，在「课程文件」中的「本地学习记录」点击「保存当前进度」。下次按原顺序加载同名、相同内容和角色的文件，点击「恢复存档并替换当前进度」。上传资料可在重新提炼前恢复。

普通模式的手动存档包含资料摘录、题目、答题内容和对话，不保存原始文件、连接配置、转换缓存和异常消息。课程库另行保存用户同意留存的 PDF。多人共享服务器仍需账号和权限隔离。

## v0.7.1 修复与验收对应关系

| 编号 | 当前行为 |
| --- | --- |
| T27 | 作答时仅显示复核状态。当前题完整答对或已计入完整解法帮助后才渲染参考数值。 |
| T28 | 作答时可回看讲解，新的追问从本题入口提交。成功返回有效帮助后计数，重绘不重复累计。 |
| T29 | 提炼提示分别列出通用和 ROP 能力表，结构校验限制跨组能力。混合列表保留本组合法项并在页面列出已移除的跨组项。全错组或未知 ID 仍需重试。 |
| T30 | 出题语言优先取当前考点的作业原页，其次为课件与答案，支持手动选择中文或英文。 |
| T31 | 逐文件、逐段约束证据出处。教师评分依据要求文档编号、角色、页码和原文可核对，否则降级并说明原因。原文匹配不保证评分解读完全正确。 |
| T32 | 跨文件、长文分段合并需匹配具体概念或同义名。仅有相同公式或通用能力时保留独立考点。支持手动合并不同文件的同类考点及拆分。 |
| T33 | ROP 按每问的最终结果键校验数值、单位中的百分号和明确标注的结论。旧题缺少 `answer_key` 时按能力推定。求解器未验证自然语言推导的每一步。通用数值题去重纳入课程自定义参数。 |
| T34 | 搜索不会改选首项，切回已作答考点时恢复草稿与证据。 |
| T35 | 零页及没有可提取文本的文件不进入模型队列。转换失败保留原始原因，其他文件可继续。 |
| T36 | PowerPoint COM 由独立 Python 子进程调用，超时只回收转换子进程，COM 进程可能残留。回退到 LibreOffice 时使用不同的工作目录。人工清理步骤见上方可靠性边界。 |
| T37 | `python live_test.py --scenario all` 按批量路径运行三个场景。ROP 检查首次纠错、订正、去重记录、微练提交和零提示能力证据。缺 Key 返回 2，验收失败返回 1。 |
| T38 | 证据卡与本轮结论分开列出模型评估通过、程序复核参考数值和仍待验证的能力。学生推导与开放题由模型评价。 |

## v0.8 复习功能

- 考点可附具体技能和可观察的达标要求。通用能力编号仍用于归类。新题证据只关联本次靶向练习对应的错题及有实际作答证据的能力。
- 进度面板优先推荐待订正、待补充、待核实及未完成的练习，再考虑到期复习与新考点。按本机日期计算，跨日独立通过后依次间隔 1、3、7 天，出现明确错误后重置间隔。同日反复通过不会连续延长间隔。
- 错题本位于对应考点下方，记录首次错答、原因、帮助、订正及后续新题证据。原题重做仅更新订正记录。针对错因重新出题时保留已见题历史。
- 覆盖面板按文件显示总页数、有文本页、引用页、关联考点及疑似公式缺失情况。引用页数不能代表全部知识点均已覆盖。

## v0.8 历史验收记录

| 范围 | 结果 |
| --- | --- |
| `python selftest.py` | 286 项通过 |
| `python -m unittest test_general test_v08` | 16 个测试通过，覆盖跨组能力、长页题干、示例来源隔离及文本配额 |
| `apptest_e2e.py`、`apptest_t06.py`、`apptest_t08.py`、`apptest_isolation.py` | 43、23、19、17 项通过 |
| `apptest_batch_e2e.py`、`apptest_general_e2e.py`、`apptest_v061.py`、`apptest_v07.py` | 16、22、35、13 项通过 |
| `apptest_v08.py` | 两次独立启动之间读回草稿，合并、拆分与参考值隔离检查通过 |
| 本机 PowerPoint | 两页临时演示稿通过新转换子进程导出，两页文字均可读取 |

真实模型验收使用 `deepseek-flash`。首次网络请求超时，随后一次三场景运行全部通过。内置 ROP 示例经批量提炼、讲解、同构题复核，首次提交发现两个错误并计一次帮助，订正后进入靶向微练，零提示作答通过。管理会计盈亏平衡计算和营销市场细分案例使用合成的单页文本。同一模型在独立请求中仅根据学生可见题文作答，通用题结果记录为 `model_correct`。这些结果用于验证应用流程，尚无学生学习成效或跨课程评分准确率数据。

再次运行时，两个通用场景通过，ROP 课件提炼混入 `interpretation`，严格校验拒绝了整份文件。已增加混合能力过滤、无合法能力时重试、排除项展示和批量回归测试。

### T37 最终真实 API 复验（2026-12-27，本机日期）

经用户明确授权，使用 `python -u -X utf8 live_test.py --scenario rop` 向 DeepSeek 发送内置示例的提取文本和相关提示。两次运行均通过。第一次耗时 53.2 秒，发现选中考点的作业题号为空。检查原页发现，作业第 1 页共 2,439 个字符，Q4 从第 1,601 个字符开始。原提炼逻辑仅保留每页前 1,600 字符，出题时的 2,200 字符上限也会截断题目。

现按来源总配额分配文本，短页优先保留全文，长页在确需截断时保留首尾并标记省略处。内置示例另按文件哈希、资料角色和题型关联作业第 1、2 页与答案第 3 页。界面将示例关联页与模型提炼的出处分别展示。未启用示例、文件变更或题型不匹配时不添加这些关联。

**修改后复验通过，耗时 46.3 秒，退出码为 0。** 模型为 `deepseek-flash`。

| 阶段 | 观察结果 |
| --- | --- |
| 批量提炼 | 三份文件共提炼 16 个考点。真实响应再次混入 `interpretation`，系统过滤成功，所有保留的能力均属于对应题型。 |
| 原文核对 | 选中的 ROP 考点由模型定位到作业第 1、2 页。程序另核对了 Q4 跨页题干和答案第 3 页已进入上下文。 |
| 同构仿题 | 首次生成即通过程序复核。再订货点 180 kg，剩余风险窗口 4 天，剩余库存 165 kg，不缺货概率约 0.8783。 |
| 首次批改 | 识别累计标准差和剩余风险窗口两处错误，同时标记第二问缺答。未重复计算连带的 ROP 数值偏差。纠错计 1 次帮助。 |
| 订正及微练 | 完整订正后进入靶向微练，微练首次生成通过复核。累计标准差 18 kg、剩余风险窗口 5 天两问均正确，微练 0 提示，全轮累计 1 次帮助。两项能力均取得新题证据。 |

本轮使用预设学生答案验证流程。课件第 39 页无可提取文字，答案第 3 页存在公式提取缺失提示，已匹配人工核对摘要。原始 PDF 未修改。

**外发范围**　`live_test.py` 的 `rop` 和 `all` 会将 `sample_data` 三份示例资料的提取文本等内容发送至配置的模型服务并可能产生费用。使用前请确认有权将这些材料发送至该服务。`calculation` 与 `open` 使用脚本内的合成资料。离线测试不需要发送课程材料。

---

# FinalMate v0.7.0｜批量资料：索引全部、按需装配（支持 PPT）

## v0.7.0 PPT 支持（2026-12-17）

本轮按 `FinalMate_v0.7_实施口径.md` 在上传入口增加 `.pptx` / `.ppt` 高保真转 PDF，接入现有 PyMuPDF 管道；不做 python-pptx 正文降级，不提取演讲者备注。

- **新增 `finalmate/ppt_convert.py`**：
  - `detect_converter()` 按 Windows PowerPoint COM（`pywin32`）→ LibreOffice `soffice` → 无转换器顺序探测；均不可用时抛出 `PPTConversionError`，提示“未检测到 PowerPoint / LibreOffice，请先用 Office/WPS 另存为 PDF 后上传”。
  - PowerPoint COM：转换工作线程内 `pythoncom.CoInitialize()` / `CoUninitialize()`；`DispatchEx("PowerPoint.Application")` 独立实例；`Presentations.Open(..., ReadOnly=True, WithWindow=False)`；`SaveAs(pdf_path, 32)`；`finally` 强制 `Close()` / `Quit()`；全局锁串行；120 秒超时看门狗。
  - LibreOffice 兜底：`subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", tmpdir, src], timeout=120)`；校验退出码、输出非空且可被 PyMuPDF 打开。
  - 源字节 SHA-256 缓存：会话 `fm_ppt_cache` + 模块内 LRU（最多 8 份）；相同源字节重绘/重试不重复启动 PowerPoint。
  - 每次转换使用独立临时目录并在 `finally` 清理；单文件超过 100MB、`.pptm` 等宏格式、非 `.ppt/.pptx` 均明确报错；COM/转换失败不影响同批其他文件。
- **上传入口（`app.py`）**：上传器接受 `["pdf", "pptx", "ppt"]`；导入阶段串行转换 PPT 并显示“正在转换 PPT → PDF…”进度；转换后仍按原文件名加载到现有 `PDFDocument`，文件列表标注“由 PPT 转换”；单份转换失败标记该文件失败并显示原因，其余文件继续加载；无页失败占位文件不参与原页预览；`corpus` 配额/合并/预览、求解器、批改、状态机未改动。
- **依赖**：`requirements.txt` 增加 `pywin32>=306; sys_platform == "win32"`。
- **保真边界**：
  - 原生 Office 公式导出 PDF 后为矢量路径，PyMuPDF 文本提取可能仍抓不全公式符号，由现有“公式可能缺失提示 + 原页 PNG 核对”兜底。
  - 本机 PowerPoint 若被激活/更新弹窗占用，COM 转换可能偶发失败，会明确报错并提示手动另存 PDF。
  - 演讲者备注本轮不提取，记为后续 P2。
- **测试**：`selftest.py` 新增离线单测（mock COM / subprocess）：转换器优先级、无转换器报错、SHA-256 会话/模块缓存命中、COM 异常时 Close/Quit/CoUninitialize 与临时目录清理、超时看门狗、100MB 上限、`.ppt/.pptx` 路由与 `.pptm` 拒收、LibreOffice 命令及坏 PDF 校验；新增 `apptest_v07.py` 覆盖上传器路由、失败隔离与会话缓存；并执行本机真实 PowerPoint COM 冒烟。

本机真实 COM 冒烟（2026-12-17）：本机 PowerPoint COM 可用（`detect_converter() == "powerpoint"`，LibreOffice 未安装）；用 PowerPoint COM 构造 2 页 `.pptx`（34,952 字节）→ 调用 `ppt_convert.convert_ppt_to_pdf` 真实导出 PDF（22,940 字节，耗时 7.16s）→ PyMuPDF 读取 2 页且文本包含 “Reorder Point” / “Safety Stock” → 清理临时文件后无 `POWERPNT.EXE` 残留、无 `fm_ppt_*` 临时目录残留。

测试结果（本轮实际运行）：

| 套件 | 结果 |
|---|---|
| `python selftest.py` | **285 项全部通过**（原 262 项未删，新增 PPT 转换 23 项） |
| `python apptest_e2e.py` | 43 项全部通过 |
| `python apptest_t06.py` | 19 项全部通过 |
| `python apptest_t08.py` | 19 项全部通过 |
| `python apptest_isolation.py` | 15 项全部通过 |
| `python apptest_general_e2e.py` | 19 项全部通过 |
| `python test_general.py` | 2 项全部通过 |
| `python apptest_batch_e2e.py` | 16 项全部通过 |
| `python apptest_v061.py` | 35 项全部通过 |
| `python apptest_v07.py` | **13 项全部通过**（.pptx 上传路由、源文件名展示、会话缓存、单份失败隔离、上传器类型不含 .pptm） |
| `python live_test.py` | 真实 API 验收通过（总耗时 29.2s） |
| `streamlit run app.py` 冒烟 | 健康检查 `200 / ok` |

合计 466 项通过（285 离线 + 179 页面 + 2 test_general）；原 430 项一条不删且全部未退化。

## v0.6.2 真实 DeepSeek 验收与推理模型兼容（2026-12-16）

配置 `.env` 后实测运行 `python live_test.py`，**全流程通过，总耗时 31.9 秒**（此前无 Key 一直 SKIP）。实测暴露并修复了 6 个离线 mock 无法覆盖的问题：

1. **推理模型思考链耗尽 token**：`deepseek-flash` 默认开启思考链，提炼（1536）与讲解（2048）预算被 `reasoning_tokens` 全部耗光，返回空内容。`LLMConfig` 新增 `reasoning_effort`（环境变量 `DEEPSEEK_REASONING_EFFORT`，默认 `"none"`），`llm.py` 通过 `extra_body` 透传；提炼/讲解 max_tokens 调整为 4096（修订 v0.4 旧口径）。同时 `live_test.py` 改为显式选择 `profile=rop_normal` 考点（模型会同时提炼出报童、EOQ 等 general 考点，原脚本误取 `topics[0]`）。
2. **延迟题中间量误拒**：第 2 问的 `mean_remaining`、`sigma_remaining`、`remaining_z_score`（如 1.1667）原为局部变量未入 `values`，模型写"z = 1.1667"会被误判冲突。现全部纳入 Python 权威复核值。
3. **概率百分数尺度**：模型写 `87.8%` 时，0–100 尺度的容差同步放大 100 倍（0.005 × 100）。
4. **题干一致性搜索范围**：`_check_stem_consistency` 从仅搜总题干扩展为 `stem + 全部小问 prompt`（第 2 问的 `15 kg`、`one day` 常只出现在小问文本中）。
5. **参考解答结论校验**：`reference_answer` 不再全文扫所有数字，改为只校验显式结论标签（ROP/提前期/概率/z）后的数值，避免 `(165−144)/18 = 21/18` 这类中间算术被误杀；`final_answers` 仍严格校验。
6. 修复 `live_test.py` 四处 `timed()` 返回值解包错误。
7. `llm.py` 检查 `finish_reason`：空内容报错携带 `finish_reason` 便于诊断；撞 `length` 上限自动重试一次，仍截断则记录告警日志并保留已生成内容。

实测节点耗时与结果：提炼考点 5.4s → 生成讲解 11.1s（5768 字符）→ 首题出题+复核 6.5s（1 次通过，verified）→ 首次批改 2.9s（待修正，错误 2 + 缺答 ['b']，无虚构错因，冲突无）→ 完整修正批改 1.7s（提示后改对 → micro_practice）→ 首轮微练+复核 4.1s（1 次通过，verified，参数与演示脚本一致）。

测试结果：`selftest.py` **262 项全部通过**（新增 8 项真实回归与 `finish_reason` 断言），全部 AppTest 与 `test_general.py` 通过（合计 430 项）。通用课程的真实模型批改质量仍待上传非 ROP 资料后人工验收。

---

# 历史版本记录


运行 `streamlit run app.py`，可在左侧一次上传多份课程 PDF（课件、作业、参考答案可多份混合），确认或修正角色后逐文件提炼考点，再按 `evidence_refs` 按需装配所选考点的原页证据。选择考点后查看讲义、生成仿题、提交答案。切换资料会重置本轮记录。一键加载 `sample_data` 示例走同一套批量管道。

| 路径 | 选用条件 | 评分与复核 |
|---|---|---|
| 专用练习 | 正态日需求、固定提前期的再订货点 | 保留原有 ROP 求解器，程序复核参考数值，模型评价学生步骤 |
| 通用练习 | 其他课程和考点 | 按作业语言出题，模型按每问评分要点批改。零提示答对保留模型评价，不授予程序验证 |

通用题支持计算、概念解释和案例分析。评分要点由模型根据资料整理，可能不同于教师评分标准。按实际小问展示概念、条件、方法、推导、应用、证据、论证、解释和表达等能力。微练结合具体错误和目标能力，迁移题改变情境。通用题按题干、小问文本、`final_answers` 与每问 `criteria` 去重；仍不能保证识别所有语义改写。

运行 `python test_general.py` 检查题型选择和统计学、SWOT 两个模拟案例。模拟测试覆盖出题、错答、修正、微练和证据状态，未验证真实模型对其他课程 PDF 的识别和评分质量。`live_test.py` 仍为原有 ROP 专项验收。

## v0.6.1 批量资料可靠性修复（2026-12-14）

本轮按 `FinalMate_v0.6.1_实施口径.md` 修复 v0.6 批量链路的 2 个 P0 与若干 P1/P2 问题；批改、求解器、状态机、微练判定链路未改。

- **删除文件保留其余考点**：`_remove_entry()` 不再用默认参数清空 `fm_doc_topics`，改为显式保留剩余文件考点并同步重算 `fm_topics`、`fm_merge_log` 与考点计数；被删文件是当前选中考点的唯一出处时清空 `fm_topic` / `fm_session`（且重绘后不自动重选），否则保留选中并同步更新其 `evidence_refs` 与会话绑定考点。
- **拆开持久化与恢复合并**：拆开改为在 `fm_doc_topics` 原组件考点上写 `no_merge: true`，`corpus._can_merge()` 尊重该标记；`fm_merge_log` 记录 `merged_id / components / basis`，拆开时追加 `action=split` 记录；被拆组件旁提供「恢复合并」按钮，清除标记并依据日志重建合并项；重新提炼时保留原组件的 `no_merge` 标记与拆开记录。
- **角色判定收紧**：非 `high`（medium / low / default）角色一律需人工确认，确认勾选框显示在文件列表中，确认前提炼按钮禁用；关键词改为词边界匹配（英文按词边界及复数后缀匹配），删除过宽子串 `ps` 与 `key`，`chapters.pdf` 不再被判为作业。
- **配额口径统一**：每份文件按角色独立配额：课件 3.2 万 / 作业 2.8 万 / 答案 2 万字（`corpus.ROLE_BUDGETS`），删除“每份 8 万字”表述；截断文本长度不超过角色配额。
- **内置摘要门控参数化**：`agent.build_materials()`、`build_topic_sources()`、`explain_topic()`、`extract_topics()`、`generate_practice()` 统一接收 `allow_reference: bool`（默认 `False`），内部不再无条件 `load_rop_reference(docs)`；app 层从会话 `fm_reference` 传入（上传资料恒为 `False`），`live_test.py` 内置示例显式传 `True`。同字节上传文件不触发人工核对摘要注入。
- **装配配额修复**：`corpus.assemble_topic_sources()` 先按 `doc_id` 合并多段 `evidence_refs` 的页数再按页占比分配配额；删除会突破上限的 1200 保底，输出总额硬上限 `total_chars`（默认 30,000 字符）。
- **solutions 原题指纹收敛**：`corpus.original_signatures()` 对 solutions 文件仅保留含题目表述标记（`?` / `？` / `Find` / `Calculate` / `Determine` / `求` / `计算`）的答案块，纯解答段落不进入指纹。
- **死代码清理**：删除 `app.py` 的 `apply_materials()` 与 `load_uploaded_docs()`；保留 `agent.extract_topics()` 供 `live_test.py` 使用。
- **新增/改动文件**：改动 `finalmate/corpus.py`、`finalmate/agent.py`、`app.py`、`selftest.py`、`live_test.py`、`finalmate/__init__.py`（0.6.1）、口径文档与 `IMPLEMENTATION.md`；新增 `apptest_v061.py`。

测试结果（本轮实际运行）：

| 套件 | 结果 |
|---|---|
| `python selftest.py` | **254 项全部通过**（原 227 项未删，新增 v0.6.1 可靠性 27 项） |
| `python apptest_e2e.py` | 43 项全部通过 |
| `python apptest_t06.py` | 19 项全部通过 |
| `python apptest_t08.py` | 19 项全部通过 |
| `python apptest_isolation.py` | 15 项全部通过 |
| `python apptest_general_e2e.py` | 19 项全部通过 |
| `python test_general.py` | 2 项全部通过 |
| `python apptest_batch_e2e.py` | 16 项全部通过 |
| `python apptest_v061.py` | **35 项全部通过**（删除路径、拆开重提炼、恢复合并、非 high 确认、词边界、同字节上传不注入摘要、配额硬上限） |
| `python live_test.py` | **未运行（无 Key，SKIP）**，不标记通过 |
| `streamlit run app.py` 冒烟 | 健康检查 `200 / ok` |

合计 422 项通过（254 离线 + 166 页面 + 2 test_general）；原 360 项一条不删且全部未退化。

## v0.6 批量资料：索引全部、按需装配（2026-12-14）

本轮按 `FinalMate_v0.6_实施口径.md` 改造证据装配层；批改、求解器、状态机、微练判定链路未改。

- **evidence_refs 贯穿三处**：`TOPIC_SCHEMA` 必填 `evidence_refs: [{doc_id, role, pages}]` 与 `ability_ids`；`corpus.normalize_topics()` 统一归一化并回填旧 `slide_pages/homework_pages/solution_pages` 仅作兼容；`app.py` 的 `topic_refs()`、原页预览从 `evidence_refs` 取对应文档与页码，旧数据与内置示例可自动桥接为 legacy 文档身份。
- **批量上传与角色确认**：多文件上传上限 20 份 / 500 页（演示建议 10 份 / 200 页），超限明确提示分批上传，不静默截断。角色判定结合文件名启发式与首屏文本；低置信度/冲突标「待确认」，确认或修改角色后才能开始提炼；角色修改会重新提炼该文件。
- **逐文件独立提炼**：每份文件按角色独立配额：课件 3.2 万 / 作业 2.8 万 / 答案 2 万字（文件内按课件 40 / 作业 35 / 答案 25 分配），不跨文件均分；并发不超过 3；单文件失败自动重试一次后标红跳过，不影响其他文件，可在列表中单独重试；≥40 页或 ≥30,000 字符的文件按 20 页分批提炼并合并，结果标记 `batched`。
- **严格双门槛跨文件合并**：仅当 `profile` 相同且（`key_formulas` 有交集 或 `ability_ids` 集合相同）且出处跨文件时合并；标题/摘要相似不足以合并。合并项保留全部 `evidence_refs`、`components` 与 `merge_basis`，记入 `fm_merge_log`，支持「拆开为独立考点」。
- **按需装配与配额**：所选考点只装配 `evidence_refs` 指向的页，总预算 30,000 字符；单出处吃满全配额，多出处按相关页数占比分配，超出截断并提示；未确认页码的考点标注「出处待核实」。
- **批量界面**：考点可按来源文件分组折叠，独立「跨文件」组展示合并依据与拆开按钮，顶部搜索框按标题/摘要过滤；删除文件会同步移除其考点并重算合并项（出处清空则合并项解散）；逐文件显示空页/公式可能缺失提示。
- **去重跨文件、去身份**：原题指纹从所有 homework/solutions 文件生成，签名不含 `doc_id`，跨文件同题可命中；已见题去重维持 v0.5.2 规则。
- **内置示例隔离**：`rop_reference.json` 哈希绑定仅在 `is_sample` 时生效，上传资料即使哈希巧合命中也不会绑定人工核对摘要，摘要不进入上传资料的提炼上下文。
- **新增/改动文件**：新增 `finalmate/corpus.py`（批量文档、角色判定、配额、分批、合并/拆开、装配、原题指纹）与 `apptest_batch_e2e.py`；改动 `finalmate/schemas.py`、`finalmate/prompts.py`、`finalmate/agent.py`、`finalmate/dedupe.py`、`app.py`、`selftest.py`、`finalmate/__init__.py`（0.6.0）、`live_test.py` 及口径文档修订注记。

测试结果（本轮实际运行）：

| 套件 | 结果 |
|---|---|
| `python selftest.py` | **227 项全部通过**（原 196 项未删，新增角色/分批/失败重试/合并/配额/evidence_refs/去重 31 项） |
| `python apptest_e2e.py` | 43 项全部通过 |
| `python apptest_t06.py` | 19 项全部通过 |
| `python apptest_t08.py` | 19 项全部通过 |
| `python apptest_isolation.py` | 15 项全部通过 |
| `python apptest_general_e2e.py` | 19 项全部通过 |
| `python test_general.py` | 2 项全部通过 |
| `python apptest_batch_e2e.py` | **16 项全部通过**（5 份文件→角色确认→逐文件提炼→跨文件合并→选题→仿题/批改/微练全流程） |
| `python live_test.py` | **未运行（无 Key，SKIP）**，不标记通过 |
| `streamlit run app.py` 冒烟 | 健康检查 `200 / ok` |

合计 360 项通过（227 离线 + 131 页面 + 2 test_general）。`live_test.py` 无 Key 时继续明确 SKIP，不标记通过。

## v0.5.2 跨课程可靠性修复（2026-12-14）

本轮按 `FinalMate_v0.5.2_实施口径.md` 修复跨课程可靠性，不扩展求解器覆盖范围。

- **去重重构**：比较文本 = stem + parts.prompt；规范化保留数字、数学符号、否定词与单字母变量大小写（`p<0.05` ≠ `p>0.05`）。题干小问全同直接拒绝；数值题比较参数+任务签名；概念题仅在答案/criteria 相同、数字未变且题干高度相似时拒绝，不同案例放行。`test_general.py` 与页面一致写入 `seen_questions`。
- **求解器加固**：删除 Schema/提示词中的 `tolerances`，容差由 Python 固定表管理（整数严格且参考值必须整数、概率 0.005、z 0.01、未取整 ROP 0.01、其他 1e-6）；增加数值小问复核覆盖检查、`reference_values` 与 `final_answers`/`reference_answer` 一致性检查；Python 复核值成为批改权威数值源。
- **帮助计数解耦**：纠错反馈实际展示即 +1（即使整体状态为待核实）；仅缺答、仅待核实、结构冲突未展示反馈 → +0；结构冲突时 UI 隐藏不可信错误分析。
- **同能力多条错误**：重复键改为 `part_id + ability_id + 规范化 issue`。
- **能力按题型隔离**：新增 `ABILITY_REGISTRY`（10 ROP + 9 通用）；证据卡显示当前题覆盖 ∪ 本轮历史涉及；`model_correct` 独立分组，不归入待验证。
- **criteria_source**：通用题每问声明 `criteria_source`/`criteria_evidence`；teacher 来源校验文档、页码和 excerpt 原文，无法核对降级 `model_generated` 并记录原因；仅有参考答案不等于教师评分标准；GENERAL_GRADE 按来源调整替代解法宽容度，所有来源均允许成立的替代解法。
- **演示/语言**：内置示例默认开启演示，上传资料默认关闭；出题语言继承原作业（检测 homework/slides），可手动切换中文/English。
- **新增页面测试** `apptest_general_e2e.py`（T26）：通用课程从加载资料→错答→改对→微练→模型评估通过。

测试结果：

| 套件 | 结果 |
|---|---|
| `python selftest.py` | **196 项全部通过**（既有 155 项未删，受影响断言按新契约更新） |
| `python apptest_e2e.py` | 43 项全部通过 |
| `python apptest_t06.py` | 19 项全部通过 |
| `python apptest_t08.py` | 19 项全部通过 |
| `python apptest_isolation.py` | 15 项全部通过 |
| `python apptest_general_e2e.py` | 19 项全部通过 |
| `python test_general.py` | 2 项全部通过 |
| `python live_test.py` | **未运行（无 Key，SKIP）**，不标记通过 |

合计 313 项通过（196 离线 + 115 页面 + 2 test_general）。真实模型验收仍未运行。

当前定位一句话：**通用课程可生成、可诊断、可练习；只有 `rop_normal` 提供可信程序复核与掌握判定，其他课程诚实地标注“模型评估、未经程序独立复核”。**

## v0.5.1 修复记录

本轮只修审计确认的两个 P0 断点与三个 P1 小 bug，不改变通用/ROP 的产品边界。

- **断点 1（P0）**：`TOPIC_SCHEMA` 将 `profile` 设为必填枚举 `["rop_normal", "general"]`；`is_rop_topic()` 只读取 `profile == "rop_normal"`，彻底删除标题正则。缺 profile 的考点在 Schema 层被拒绝，不再被标题误判成 ROP。
- **断点 2（P0）**：`GENERAL_GRADE` 改为独立完整模板，不再从 `GRADE_TEMPLATE` 截断拼接。模板明确包含 Python 强校验的两条规则：`part_results` 恰好覆盖全部 `part_id`；`errors` 只能指向 `incorrect`/`missing` 小问，且 `ability_id` 必须出现在该小问 `part_result.ability_ids` 中。
- **P1 小 bug**：`ABILITY_ORDER` 移到 `ABILITIES.update(GENERAL)` 之后，现为 19 项（10 ROP + 9 通用）；`build_materials()` 增加 `topic` 门控，只有 ROP profile 才注入 Q4 人工核对摘要；通用题去重签名加入规范化后的 `final_answers` 与每问 `criteria`，并在答案要点与评分标准同时相同时识别改写题。
- **文案与版本**：删除 ROP 提示词中的课程名与版本字样；公式缺失检测改为通用「等号后缺值/行尾孤立运算符」模式；示例标签去 DOTE6100；`__version__ = "0.5.1"`。

测试结果（本轮实际运行）：

| 套件 | 结果 |
|---|---|
| `python selftest.py` | **155 项全部通过**（原 127 项 + 断点/小 bug 回归） |
| `python apptest_e2e.py` | 41 项全部通过 |
| `python apptest_t06.py` | 19 项全部通过 |
| `python apptest_t08.py` | 19 项全部通过 |
| `python apptest_isolation.py` | 15 项全部通过 |
| `python test_general.py` | 2 项全部通过 |
| `python live_test.py` | **未运行（无 Key，SKIP）**，不标记通过 |

当前定位一句话：**通用的复习内容生成器 + 练习演示器；只有 `rop_normal` 提供可信程序复核与掌握判定，其他课程诚实地标注“未独立复核”。**

## v0.4 历史实现记录

以下保留原始版本说明。仅支持 ROP 的范围和测试结果对应 v0.4。

> 版本：v0.4 · DOTE6100 再订货点 Demo · 2026-12-14  
> 规格依据：`FinalMate｜期末复习_Agent_Demo_(v0.4)_修改清单.md`、`FinalMate_v0.4_实施口径.md`  
> v0.3 产品方案 `FinalMate｜期末复习_Agent_Demo_(v0.3).md` 保留，用于版本对照。

## 1. 交付状态

| 验收类型 | 入口 | 状态 |
|---|---|---|
| 离线测试 | `python selftest.py` | **127 项全部通过** |
| 页面测试 T14 | `python apptest_e2e.py` | **41 项全部通过**（模拟模型，不依赖 Key） |
| 页面测试 T06 | `python apptest_t06.py` | **19 项全部通过**（分级提示/完整解法/本题追问计数） |
| 页面测试 T08 | `python apptest_t08.py` | **19 项全部通过**（微练失败保留证据、手动重试只加一轮） |
| 页面测试 T12/T13 | `python apptest_isolation.py` | **15 项全部通过**（切换考点隔离、演示开关持久化） |
| Streamlit 启动冒烟 | `streamlit run app.py` | 健康检查 `200 / ok` |
| 真实 DeepSeek 验收 | `python live_test.py` | **未运行（未配置 DEEPSEEK_API_KEY，脚本明确 SKIP）** |

真实模型验收没有运行，因此不标记为通过；页面测试使用模拟模型，不替代真实 API 验收。

## 2. v0.4 的主要变化

1. **批改只输出逐问事实**。LLM 的 `GRADE_SCHEMA` 只包含 `part_results`、`correct_parts`、`errors`、`hint_or_followup`、`error_tag`（数组）。`is_correct`、`is_complete`、`missing_parts`、`status_label`、`next_action`、`decision_reason`、`hints_used` 全部由 Python 计算。
2. **新增「待补充」**。只有缺答、没有明确错误时进入待补充；缺答同时有错误时仍为待修正，并同时展示缺答和错误。修复 v0.3「`errors=[]` + 模型声称待修正 → 被误判独立答对」的 T02 问题。
3. **逐问一致性校验**。`part_results` 必须恰好覆盖题目全部 `part_id`，不能重复/未知；`allocated ability_ids` 必须是题目声明能力的子集；`errors` 只能引用 `incorrect` / `missing` 小问，且错误能力必须出现在该小问的 `ability_ids` 中。冲突时携带原因重试一次，仍冲突进入待核实，不累计错因。
4. **能力证据**。新增 10 项 ROP 能力；题目按小问声明 `ability_ids`，批改必须给出作答证据。覆盖能力不等于掌握，只有实际声明证据的步骤才会更新能力状态。
5. **可信求解器替代模型脚本**。默认流程不再执行模型生成的 Python；`verification_code` 从出题 Schema、提示词、Agent 和前端删除。`rop_normal` 由项目内函数独立计算并核对参考值。
6. **题目去重**。会话保存已见题的关键参数签名；改题号、单位、故事背景不算新题。首题/微练自动重生一次，仍重复则拒绝并保留上一题证据。
7. **固定演示参数**。首道仿题与首轮微练使用文档第 5 节参数；第二轮微练换参。演示开关存放在独立 session 字段，控件隐藏后仍保持。
8. **资料核对**。新增 `sample_data/rop_reference.json`，以答案 PDF 的 SHA-256 绑定人工核对摘要；空页、公式疑似缺失、无效页码都会显式提示，不默认引用第 1 页。
9. **分级提示与帮助记录**。思路 → 公式 → 代入 → 完整解法，一次一级；新增 `help_events`，只在成功展示帮助时计数，重绘不重复累计。
10. **页面布局**。证据卡按能力展示四类证据；进入微练收起旧题，保留回看入口；复核细节进折叠区。

## 3. 文件结构

```
D:/finalmate-demo/
├── app.py                         # Streamlit 单页界面
├── selftest.py                    # 离线自测（127 项）
├── apptest_e2e.py                 # T14 端到端 AppTest（模拟模型）
├── apptest_t06.py                 # T06 分级提示/帮助计数 AppTest
├── apptest_t08.py                 # T08 微练失败→手动重试 AppTest
├── apptest_isolation.py           # T12/T13 切换隔离与演示开关 AppTest
├── live_test.py                   # 真实 DeepSeek 验收（无 Key 时 SKIP）
├── IMPLEMENTATION.md              # 本文档
├── FinalMate｜...v0.3.md          # v0.3 产品方案（保留）
├── FinalMate｜...v0.4 修改清单.md
├── FinalMate_v0.4_实施口径.md
├── requirements.txt
├── .env.example
├── .gitignore
├── sample_data/
│   ├── rop_slides.pdf
│   ├── rop_homework.pdf
│   ├── rop_homework_solutions.pdf
│   └── rop_reference.json         # 人工核对 Q4 摘要 + 文件哈希
└── finalmate/
    ├── config.py                  # LLM 配置、温度/max_tokens、轮次上限
    ├── llm.py                     # OpenAI 兼容客户端、重试、JSON Schema
    ├── schemas.py                 # 考点 / 出题 / 逐问批改 Schema
    ├── prompts.py                 # 全部提示词、演示参数、分级提示
    ├── pdf_utils.py               # PDF 文本/PNG/空页检测
    ├── materials.py               # 人工摘要哈希绑定、资料健康、上下文配额
    ├── abilities.py               # 10 项能力、错因映射、微练蓝图
    ├── grading.py                 # 逐问一致性校验、missing/is_complete/is_correct
    ├── dedupe.py                  # 关键参数签名与重复题判断
    ├── state_machine.py           # 证据卡、帮助事件、能力状态、下一步
    ├── agent.py                   # 解析/讲解/出题/批改/提示编排
    ├── verification.py            # LEGACY v0.3 沙箱（保留历史测试）
    └── solvers/
        ├── __init__.py
        ├── base.py                # VerificationResult：verified/failed/unsupported
        ├── registry.py            # 题型注册表
        └── rop_normal.py          # 正态需求 ROP 可信求解器
```

## 4. 批改 JSON 与 Python 分工

LLM 输出（`GRADE_SCHEMA`）：

```json
{
  "part_results": [
    {
      "part_id": "a",
      "verdict": "incorrect",
      "evidence": "学生写了 sigma_LT = 9 x 4 = 36",
      "ability_ids": ["lead_time", "demand_mean", "demand_std", "z_score", "rounding"],
      "review_note": ""
    }
  ],
  "correct_parts": ["(a) L = 3 + 1 = 4"],
  "errors": [
    {"part_id": "a", "ability_id": "demand_std", "issue": "累计标准差错误", "reason": "应为 9 x sqrt(4) = 18"}
  ],
  "hint_or_followup": "独立需求相加时，标准差还是方差相加？",
  "error_tag": ["波动放大方式错误"]
}
```

- `verdict` 只能是 `correct` / `incorrect` / `missing` / `uncertain`。
- `ability_ids` 只填本小问实际有作答证据的能力；做对的步骤也要声明。
- `errors` 不允许虚构：学生已写 `L=3+1=4` 时，不能再判“漏算整理时间”。
- 缺答的小问可以同时带一个已写错部分的 error（T04 的“两项错误 + 一项缺答”）。
- Python 不信任任何整体结论，只根据逐问结果计算：
  - `missing_parts`：`verdict=missing`；
  - `is_complete`：没有 missing/uncertain；
  - `is_correct`：全部 correct 且无 errors；
  - `status_label` / `next_action` / `decision_reason`；
  - `hints_used` / `help_events`。
- `validate_grade()` 检查小问齐全、无重复、无未知 ID；`ability_ids` 必须是题目声明能力的子集；errors 与 verdict 一致。冲突重试一次，仍冲突 → 待核实，不累计错因。

## 5. 状态机（`state_machine.py`）

按下表从上到下判断：

| 条件 | 状态 | 下一步 |
|---|---|---|
| 一致性冲突重试后仍冲突，或存在 `uncertain` | 待核实 | `review`：补充说明/重新核验，不授予验证 |
| 有明确错误 | 待修正 | `revise`：指出错误并给最小提示 |
| 无明确错误但缺答 | 待补充 | `complete`：指出缺答小问 |
| 全部正确且本题获得过帮助 / 已展示完整解法 | 提示后改对 | `micro_practice`；两轮上限则 `finish` 并保留未验证 |
| 全部正确、零提示、可信复核通过 | 独立答对 | `finish`，只验证实际覆盖且有证据的能力 |

- 微练成功展示后才调用 `start_question()`，才会增加微练轮次、清空本题提示。生成失败、重复题或复核失败都不增加轮次，保留上一题证据。
- 进入微练后证据卡保留上一题的「提示后改对」，不会显示「0 提示」；下一步文案改为「完成本题后换新题验证」或「两轮已用完，本题仅作练习」。
- 能力状态：`verified`（新题独立答对）/ `independent`（首次独立答对）/ `corrected`（提示后改对）/ `incorrect` / `partial` / `pending`。勾选证据卡可展开查看四类能力、证据数和最近证据。
- 迁移练习：独立答对后可主动选择；只支持 `rop_normal`；保留上一轮摘要与已见题签名，但新题重置提示与能力证据。

### 5.1 提示计数（与实施口径第 2 节一致）

| 行为 | 提示变化 |
|---|---:|
| 首次提交完整正确答案 | +0 |
| 提交错误答案收到纠错反馈 | +1（一次反馈无论几个错误只加 1） |
| 只缺答、无明确错误 | +0 |
| 缺答 + 明确错误 | +1 |
| 待核实、仅要求澄清 | +0 |
| 主动请求一级提示 | +1 |
| 查看完整参考解法 | +1 |
| 作答期间针对当前题追问并获得帮助 | +1 |
| 做题前的讲解/自由追问 | +0 |
| API 失败或自动重试 | +0 |
| 页面刷新/组件重绘 | +0 |

`help_events` 每条记录：`{question_id, source, hint_level, timestamp}`；`source` 为 `grading_feedback` / `active_hint` / `full_solution` / `question_followup`。只在成功展示帮助的按钮处理里写入，因此重绘不会重复累计。

## 6. 可信求解器接口

```python
@dataclass
class VerificationResult:
    status: str          # verified | failed | unsupported
    values: dict
    reason: str
```

- `registered_types()` 当前为 `("rop_normal",)`；新增题型只需在 `finalmate/solvers/` 注册。
- `solve(question)`：
  - 没有注册题型 → `unsupported`，界面显示「未独立复核」，不能显示“验题通过”或授予数值验证。
  - `rop_normal` 参数非法、参考值无法计算、题干参数不一致、参考值与独立计算矛盾 → `failed`，Agent 自动重生成一次；第二次仍失败则不展示题目。
- `rop_normal` 的固定假设：
  - 固定提前期、独立同分布日需求：`L=delivery+preparation`，`sigma_LT=sigma*sqrt(L)`；
  - 整千克订货：`ROP=ceil(mean_LT+z*sigma_LT)`；
  - 延迟题：`remaining_days=L+delay-elapsed`，`remaining_stock=initial_stock-consumed`，`P=Phi((stock-mean)/sigma)`。
- 参考值比较：整数（`lead_time`、`rop`、`remaining_days`）精确比较；概率默认 `abs_tol=0.005`，`z` 默认 `0.01`，其他默认 `1e-6`；题目可声明 `tolerances`。
- **默认路径不执行模型 Python**。`verification.py` 标记为 LEGACY，仅保留 v0.3 的 AST/子进程历史测试；`PRACTICE_SCHEMA` 不再有 `verification_code`，前端不再展示脚本，改为可信复核值。
- 这解决了 T10：模型脚本和错误答案可以互相自洽，但可信求解器会按独立公式拒绝错误结果。

## 7. 出题、去重与演示参数

### 7.1 固定演示数据

| 项目 | 首道仿题 | 首轮微练 | 备用第二轮 |
|---|---|---|---|
| 日需求均值 | 36 kg | — | — |
| 日需求标准差 | 9 kg | 6 kg | 7 kg |
| 累计天数 | L=3+1=4 | 9 天 | 4 天 |
| 配送/整理 | 3 + 1 天 | 5 + 1 天 | 6 + 2 天 |
| 目标缺货概率 | 2.5% | — | — |
| 延迟/已过 | 1 / 1 天 | 1 / 2 天 | 1 / 3 天 |
| 昨日需求 | 15 kg | — | — |
| 验收结果 | ROP=180, P≈0.8783 | 18 kg, 5 天 | 14 kg, 6 天 |

- 原作业 Q4 的 158 kg / 91.92% 仅作为原题对照与 `rop_reference.json` 人工摘要。
- 演示开关保存在 `fm_demo_enabled` 独立字段；控件隐藏后不会恢复默认 True（T13）。
- 第二轮微练必须换参；首轮使用提示后才进入第二轮。

### 7.2 去重

- 会话 `seen_questions` 保存：`question_id`、`kind`、`question_type`、`ability_ids`、关键参数签名、题干摘要。
- ROP 关键参数：日均需求、日标准差、配送/整理天数、缺货概率、延迟、已过天数、昨日需求、horizon、初始库存、rounding。
- 微练只比较与目标能力相关的参数；改题号/单位/背景不算新题。
- 与原作业签名和本轮全部已见题比较；重复时自动重生一次，仍重复则 UI 提供手动重试，且不消耗微练轮次（T07/T08）。

### 7.3 微练选题

| 错误能力 | 微练只检查 |
|---|---|
| `demand_std` | 多日累计需求标准差与方差相加 |
| `risk_window` | 延迟后的剩余风险窗口 |
| `lead_time` | 提前期组成 |
| `service_level` / `z_score` | 服务水平与分位数 |
| `rounding` | 相邻整数之间的向上取整 |
| `remaining_stock` / `stockout_probability` | 剩余库存与不缺货概率 |

- 生成前显示选题理由；多个错因合并为一道两问微练，最多两个目标能力。
- 只使用过提示但没有明确错因 → 同考点新题，不虚构错因。
- 新题没有实际测到的能力继续标记为待验证；两轮用尽显示已验证/未验证清单（T09）。

## 8. 资料核对与上下文配额

- `sample_data/rop_reference.json` 绑定答案 PDF 的 SHA-256；只有哈希匹配时才向提示词注入人工核对摘要。
- 摘要包含：来源 Homework 2 Solutions PDF 第 3 页、参数、结果、公式转写和 91.92% 精确值。
- `material_health()` 检测：
  - 空页（示例课件 p.39）；
  - 公式疑似缺失（示例答案 p.3 的 `ROP=` 后无数字）；
  - 未绑定人工摘要时的资料限制。
- `build_materials()` 与 `build_topic_sources()` 按课件 40% / 作业 35% / 答案 25% 分配上下文，长课件不会挤掉作业与答案。
- 无效页码归一化为空数组，界面显示「出处待核实」，不默认引用第 1 页（T11）。
- 深色文本模型只读取 PyMuPDF 文本；公式提取不可靠时以原页 PNG 与人工摘要为准，不声称已读取完整公式。

## 9. 页面布局

- **左侧栏**：模型配置 → 资料导入（含资料核对/配额提示）→ 考点列表 → 原页核对（单页 + 连续相关页 + 自定义页码范围）。
- **右侧主区**：常驻「本轮学习证据卡」→ 讲解（自由追问不计提示）→ 同构仿题/作答/逐问批改 → 靶向微练（旧题收起为回看入口）→ 已验证/未验证清单 → 作答记录。
- 证据卡按能力展示：新题独立答对 / 首次独立答对 / 提示后改对 / 待验证；可展开查看能力表、证据数和帮助记录。
- 待补充、待核实期间隐藏完整参考答案；查看完整解法计 1 次帮助；独立答对后不再提供“免费看答案”入口。
- 可信复核详情、English answer requirements、帮助记录均放在折叠区，主区域优先展示题目、作答框和下一步理由。

## 10. 测试记录

### 10.1 离线测试（`python selftest.py`，127 项全部通过）

覆盖：
- 模块导入与 24 个文件 `py_compile`；
- PDF 页数/文本/PNG、空页检测、人工摘要哈希绑定、资料健康、上下文配额、无效页码；
- LEGACY v0.3 沙箱历史测试（正确/断言失败/超时/AST 拦截）；
- v0.4 Schema 与逐问一致性（T01、T02、T03、T04）；
- `rop_normal` 求解器（演示题、微练、错误参考值 T10、缺参数、题干不一致、unsupported）；
- 10 项能力、错因映射、微练选题 T04/T09；
- 去重 T07、Agent 自动重生成、T08 状态契约、T10 默认不执行脚本；
- 状态机 T01–T06、T09、T12 迁移摘要、覆盖≠掌握；
- LLM API/JSON 重试；
- T13 首轮/第二轮/关闭演示模式的提示词差异。

### 10.2 页面测试（模拟模型，不依赖 Key）

- `apptest_e2e.py`（T14，41 项）：加载示例 → 讲解 → 首题可信复核 → 首次提交待修正（2 错误 + 1 缺答）→ 完整改对提示后改对 → 首轮微练（18kg/5天）→ 零提示独立答对；证据卡状态链与能力证据一致。
- `apptest_t06.py`（T06，19 项）：1→2→3→4 级提示、完整解法、本题追问；每次成功帮助 +1，重绘不重复；source 记录正确。
- `apptest_t08.py`（T08，19 项）：微练生成失败时保留上一题两次提交与能力证据，不增加轮次；手动重试成功后只增加一轮。
- `apptest_isolation.py`（T12/T13，15 项）：切换考点后旧作答/提示/能力证据/题目全部不串入；关闭演示模式后，控件隐藏、进入微练仍保持关闭。

### 10.3 Streamlit 启动冒烟

`streamlit run app.py` 后台启动，健康检查返回 `200 / ok`；AppTest 初次打开无异常。

### 10.4 真实模型验收

`python live_test.py` 当前输出：

```
SKIP: 未配置 DEEPSEEK_API_KEY（.env 或环境变量）。真实 DeepSeek 验收未运行。
```

因此真实 API 的耗时、失败节点、重试次数与三分钟演示完成情况**未验收**，不标记通过。配置 Key 后可运行该脚本，按脚本打印的逐问结果人工确认。

## 11. T01–T14 覆盖映射

| 编号 | 覆盖位置 | 状态 |
|---|---|---|
| T01 | `selftest.py` 状态机：只答第一问 → 待补充 | 离线通过 |
| T02 | `selftest.py` 一致性校验 + 状态机：冲突 → 待核实 | 离线通过 |
| T03 | `selftest.py` 状态机：uncertain → 待核实 | 离线通过 |
| T04 | `selftest.py` 状态机 + `apptest_e2e.py` | 离线/页面通过 |
| T05 | `selftest.py` 状态机 + `apptest_e2e.py` | 离线/页面通过 |
| T06 | `apptest_t06.py` + `selftest.py` help_events | 页面/离线通过 |
| T07 | `selftest.py` 去重签名 + Agent 重复拒绝 | 离线通过 |
| T08 | `apptest_t08.py` + `selftest.py` 状态契约 | 页面/离线通过 |
| T09 | `selftest.py` 两轮微练都使用提示 | 离线通过 |
| T10 | `selftest.py` 求解器拒绝错误参考值 + 默认不执行脚本 | 离线通过 |
| T11 | `selftest.py` 空页/公式缺失/无效页码/配额 + `apptest_e2e.py` 资料提示 | 离线/页面通过 |
| T12 | `apptest_isolation.py` + `selftest.py` 迁移摘要 | 页面/离线通过 |
| T13 | `apptest_isolation.py` + `selftest.py` 提示词参数 | 页面/离线通过 |
| T14 | `apptest_e2e.py` | 页面通过 |

## 12. 已知边界

- **真实 DeepSeek API 未验收**：无 Key；默认模型名 `deepseek-flash` 按文档设置，若账户不支持需在左侧栏覆盖。
- **可信求解器只覆盖 `rop_normal`**：其他题型返回 `unsupported`，界面标注“未独立复核”，不授予数值验证；新增题型需实现新 solver。
- **求解器校验的是结构化参数与参考值**：题干一致性检查基于数字是否出现，不能理解任意自然语言改写；复杂表述仍可能被拒绝并触发重生。
- **公式提取**：答案 PDF 的公式文本可能缺失；内置示例通过哈希绑定人工摘要兜底，上传资料只能提示“公式需人工核对”，不能保证模型读到完整公式。
- **能力证据依赖逐问批改**：模型若少声明做对步骤的 `ability_ids`，对应能力会保持待验证；这是“覆盖≠掌握”的保守处理，但会降低证据覆盖率。
- **会话级记录**：刷新/新会话会丢失本轮证据；未实现长期画像、多课程管理或整套模拟考试。
- **迁移练习**只覆盖 `rop_normal` 的条件变化，不跨章节。
- **LEGACY 沙箱**仍保留在 `verification.py`，不进入默认流程；它不是操作系统级隔离，若未来恢复脚本执行，需要独立隔离、资源限制和权限控制。

### v0.6 / v0.6.1 批量场景遗留

- **拆开仅适用于跨文件合并项**：长文件分批提炼产生的"同文件合并考点"在 `_rebuild_topics()` 重建后 merged 标记被重置，不进"跨文件"组、无「拆开」按钮。口径中"合并项可拆开"仅指跨文件合并。
- **`no_merge` 标记按考点 id 继承**：重新提炼后模型给出的考点 id 变化时，拆开状态会丢失（`_apply_no_merge` 只按 id 匹配）。
- **角色确认门槛副作用**：仅"文件名与首页文本一致"判 high，真实课程文件大概率落 medium、需逐个手动确认——符合 v0.6.1 口径，但演示多一步操作。首屏 LLM 角色判定留待有 Key 后单独立项。

## 13. 运行方式

```bash
cd D:/finalmate-demo
python -m pip install -r requirements.txt
# 复制 .env.example 为 .env，填写 DEEPSEEK_API_KEY（也可在左侧栏临时填写）
streamlit run app.py

python selftest.py              # 离线 127 项
python apptest_e2e.py           # T14 页面级
python apptest_t06.py           # T06 页面级
python apptest_t08.py           # T08 页面级
python apptest_isolation.py     # T12/T13 页面级
python live_test.py             # 真实 API；无 Key 时 SKIP
```
