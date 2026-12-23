# LocalMM-RAG 开发指南

**当前阅读入口**　[运行机制](architecture/index.html) · [开发手记](JOURNEY.md) · [124 版操作及工程记录](../benchmarks/learner-v1/ENGINEERING-124.md)。核心分工由 Python 和 Dify 工作流执行。普通说明文档不会改变运行逻辑。教学 Skill 由程序实际读取，下面可以亲手试一次。

如果你准备改代码，建议先跟一次“上传资料 → 提问 → 点开来源”。这样能分清问题出在资料导入、检索、回答，还是页面显示。第一次搭环境可以先完成 Windows 自建，再用仓库里的虚构气象站做这次练习。[Windows 自建指南](usage/WINDOWS_QUICKSTART.md) · [气象站样例与预期结果](../examples/weather-station/README.md)

## 先亲手改一次教学方式

[每个文件具体做什么](FILES.md) · [从学生视角走一遍](START_HERE.md) · [看真实调用顺序](architecture/index.html)

只要 Python 3.10。在仓库根目录打开终端，运行下面的命令。不会下载模型，也不需要连接 Dify。

```powershell
python -I -B -X utf8 examples/first_change.py
python -I -B -X utf8 examples/first_change.py "只给一个提示"
```

第一条会选出“提示与练习、复述与变式、复习与记录、资料对照”。第二条只显示这句话选中的教学要求。

1. 在自己的代码副本打开 [教学指令](../src/localmm_rag/skills/guide-textbook-study/SKILL.md)。找到“提示与练习”，在正文末尾加一句“让学生自己说出下一步需要什么条件。”保留原有标题、文件头和 LF 换行。
2. 再跑第二条。新句子应当出现。把问题换为“帮我找上次的笔记”，不应看到那句话。试完撤销刚加的文字即可。指令文件不能超过 16,384 字节。
3. [study_task.py](../src/localmm_rag/study_task.py) 的 `plan_turn` 先分辨任务，`teaching_prompt` 再装入对应小节。这个练习验证选中了哪一段，没有模拟生成或证明回答变好。要改何时找笔记、何时联网或哪些资料能访问，需改对应的程序和测试。
4. 如果修改的是正式问答逻辑，建议在隔离资料库用[原创样例](../examples/weather-station/README.md)和[网页检查工具](../tools/browser/README.md)重走真实操作。对比修改前后相同条件下的表现，再换一个学科验证。

## 先区分两种启动入口

[配套启动脚本](../deploy/dify/library-v4/start-backend.ps1)明确以独立书库模式启动。只在传齐操作者自己的三项 WSL 设置后启用 Codex。早期兼容入口按调用者指定的工作根目录定位工具和专用配置。开源整理时移除了开发机路径，独立书库继续使用自己的配置。新项目从 [Windows 指南](usage/WINDOWS_QUICKSTART.md)进入。

## 目录怎么读

```text
LocalMM-RAG/
├─ src/localmm_rag/                 Python 后端。资料入库、检索、回答、原页和学习笔记
├─ deploy/
│  ├─ dify/
│  │  ├─ frontend-overlay/web/      加到指定版本 Dify 上的网页源码
│  │  ├─ library-v4/                聊天工作流、后端启动脚本和容器接入配置
│  │  ├─ build_user_chatflow.py     生成工作流中的请求编码和结果解码节点
│  │  └─ session-history/           过往对话的只读 API、部署说明和空库验证
│  └─ windows/                     模型准备工具和桌面启动器 launcher/
├─ requirements/                   后端依赖和版本约束
├─ tests/                          按功能组织的 Python 回归测试
├─ examples/                       可以自己导入的资料与样题
├─ benchmarks/learner-v1/          正式题册、逐轮结果和开发记录
└─ tools/                          文档解析和审计工具，以及发布候选打包工具
```

后端源码随这个仓库提供。网页目录只包含项目增加或替换的文件，改网页时还需要将它们覆盖到对应的 Dify 源码副本，测试和构建都在该副本运行。请把自己的资料根放在仓库外，教材、索引、问答轨迹和登录配置会留在自己的机器上。[前端覆盖与构建说明](../deploy/dify/frontend-overlay/README.md) · [分发清单](release/DISTRIBUTION.md)

## 跟一次提问，从输入框到原页

以“这份记录里复测间隔是多久？”为例。即使答错，沿下面的顺序也能找到应修改哪一层。

1. **聊天页整理本题输入。** `LocalMMChat` 中的 `send` 收集问题、选中的资料版本、本题附件和联网选项。`buildConversationContext` 从当前已加载的聊天里挑出完整问答对，用来理解“它”“刚才那个”等指代。显式选择的旧轮次与最近几轮共用最多 8 条消息、6,000 个字符的预算。随后 `useChat` 的 `handleSend` 把请求送往已登录的 Dify 草稿聊天接口。[聊天组件](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/index.tsx) · [上下文选择](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/conversation-context.ts)
2. **Dify 把聊天请求交给 Python。** 工作流中的 `encode` 节点整理字段，`request` 节点向后端的 `POST /chat` 发出请求。后端 `make_handler` 内的 `do_POST` 调用 `parse_chat_envelope` 检查输入，再让 `BookRuntime.resolve` 选定可用的书和版本。如果含临时文档，服务器还会核对当前账号和会话，再交给 `RagEngine.chat`。[工作流源文件](../deploy/dify/build_user_chatflow.py) · [HTTP 入口](../src/localmm_rag/server.py) · [资料版本选择](../src/localmm_rag/book_runtime.py)
3. **先找可能有答案的段落，再决定给模型看哪些。** `RetrievalIndex.search` 为每本书取两组候选。一组按语义相似度找，另一组用 BM25 按词匹配。`CompositeIndex.search` 保留每个片段来自哪本书、哪个版本，以及它在该书的名次。`RagEngine.retrieve` 合并候选，`RagEngine.rank` 调用 `LocalReranker.score` 重新打分。引擎再选片段、补相关引用，交给 `evidence_bundle` 编成 E1、E2 等本题证据。[两路检索](../src/localmm_rag/retrieval.py) · [精排模型](../src/localmm_rag/rerank.py) · [选证据的主流程](../src/localmm_rag/engine.py)
4. **用证据回答。** `RagEngine._chat` 决定本题走哪条路线。普通文字题由 `LocalGenerator.generate` 请求本地模型。有图片或需进一步核验的题，还受本题联网选项与操作者配置约束，符合条件才会调用 `CodexFallback.generate`。后端返回回答、状态、来源和 `trace_id`。Dify 的 `decode` 节点整理结果，聊天页通过 Dify 的流式连接接收最终回答。[本地生成](../src/localmm_rag/generation.py) · [可选 Codex 调用](../src/localmm_rag/codex_fallback.py) · [工作流配置](../deploy/dify/library-v4/chatflow-8770.yml)
5. **点来源检查原文。** `RagEngine._source_line` 整理可见引用，公式和图表补充信息由 `build_supplements` 组织。用户打开教材 PDF 时，`BookRuntime.source_pdf` 按书和版本取文件，`checked_asset_bytes` 校验实际内容。下载原始文件走 `BookRuntime.source_original`。链接中的 `#page=64` 指 PDF 的第 64 页。Word 或 Markdown 转换得到的 PDF 可能只有候选位置，应结合原件核查。[图表与公式定位](../src/localmm_rag/supplements.py) · [版本与原件](../src/localmm_rag/book_runtime.py) · [文件内容核验](../src/localmm_rag/evidence.py)

### 看清一次错误发生在哪一步

每次引擎问答都会把过程写到资料根内的 `workspace/data/rag/traces/`。用该次后端响应中的 `trace_id` 找同名 JSON。下面的命令在本机查看本题实际选中的片段。

```powershell
$dataRoot = 'C:\LocalMM\data'   # 换成启动时指定的资料根
$traceId = Read-Host '输入本题后端响应中的 trace_id'
$file = Join-Path $dataRoot "workspace/data/rag/traces/$traceId.json"
$record = Get-Content -LiteralPath $file -Raw -Encoding utf8 | ConvertFrom-Json
$record.retrieval.selected_ids
$record.evidence | Select-Object id, chunk_id, pdf_pages
```

先在原文件里找到能回答问题的句子，再对照三处记录。若目标片段没进 `retrieval.routes`，先查导入后的切段和两路检索。若进了候选却没进 `evidence`，看 `retrieval.original_order` 与 `selected_ids`。若证据里已经写明条件，回答却漏掉，重点就转到生成和引用。空库、取消或早期失败的题可能没有这些字段。轨迹包含当时的原话和资料，公开比较可另用自制样本复现。[切段代码](../src/localmm_rag/corpus_v2.py) · [公开的学习题评测材料](../benchmarks/learner-v1/README.md)

## 另外三条容易混淆的路径

| 操作 | 实际保存或读取什么 | 从哪里改起 |
| --- | --- | --- |
| **添加长期资料** | 上传后建立任务。`LibraryRuntime.run_one` 校验原件并运行 `ingest_source`，生成文档结构、段落和索引。候选索引校验通过才登记为可用的书版本。可用格式随解析组件配置而变。 | [资料库接口](../src/localmm_rag/library_http.py) → [任务执行](../src/localmm_rag/library_runtime.py) → [导入流程](../src/localmm_rag/ingestion.py) |
| **添加本场文档** | 文件走独立临时资料区。`TemporaryDocuments.create_context` 绑定账号、会话、本次选择的文档和教材版本。`TemporaryDocuments.resolve_context` 在读取时再次核验。新建聊天会重置页面上的临时文档选择。 | [临时资料服务](../src/localmm_rag/temporary_documents.py) · [页面选择与重置](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/use-temporary-documents.ts) |
| **保存笔记或查看过往对话** | 合格教材答复可由 `NotesStore.capture` 保存为待核的复习草稿，并记录原片段的引用。带历史上下文或临时文档的题会跳过这项自动保存。侧栏“过往对话”读取 Dify 已保存的问答，显示为原始文字，打开时不会把历史附到正在输入的问题上。 | [学习笔记](../src/localmm_rag/learning_notes.py) · [历史查看页](../deploy/dify/frontend-overlay/web/app/localmm/history/page.tsx) · [历史查询与权限](../deploy/dify/session-history/localmm_history.py) |

## 按改动选择入口和小测试

下表中的 Python 文件名都在 `tests/` 下。网页测试文件都在前端覆盖目录的 `web/app/components/localmm-chat/__tests__/` 下。先运行最贴近改动的一组，再用自制资料走一次用户入口。

| 想改什么 | 推荐起点 | 小测试 |
| --- | --- | --- |
| 聊天布局、侧栏、输入区 | 先改 [聊天组件](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/index.tsx) 和 [聊天页样式](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/workspace.module.css)。模型选项和资料选择各有独立组件。 | `chat-page.spec.tsx`，回到真实聊天页检查窄屏下的输入和按钮 |
| 本地答案该直接显示还是交给 Codex | 从 [逐句查证](../src/localmm_rag/source_support.py) 的 `assess_support` 看转交原因，再查 [文字复核](../src/localmm_rag/source_review.py) 的 `select_review_input` 和 `run_source_review`，看实际送了哪些证据、回来的引文怎样核对。 | 在[评测记录](../benchmarks/learner-v1/JOINT.md)里对照本地草稿、实际送审与最终交付。 |
| 关键词召回、精排、选段 | 改分词或两路候选从 [检索](../src/localmm_rag/retrieval.py) 开始。改候选如何进最终材料则看 [问答引擎](../src/localmm_rag/engine.py) 的 `retrieve`。 | `test_retrieval.py`、`test_rerank.py`。另用有已知原页的问题比较新旧候选 |
| 导入新资料后遗漏段落或公式 | 先确认任务在哪一步失败，再查 [文档结构解析](../src/localmm_rag/native_document.py)、[切段](../src/localmm_rag/corpus_v2.py) 或 [图表公式补充](../src/localmm_rag/supplements.py)。 | `test_corpus_v2.py`、`test_supplements.py`。用带已知公式的小文档实际导入并打开候选页 |
| 停止按钮、进度、取消后能否继续发题 | 页面 `stopDisplay` 停止当前显示并调用 `requestCancellation`。后端的 `CancelRegistry.cancel` 根据本题控制信息处理取消。进度通过单独接口轮询。 | [前端取消请求](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/request-control.ts) · [服务器取消管理](../src/localmm_rag/cancellation.py)。运行 `test_cancel_http.py` 和 `use-request-progress.spec.tsx` |
| 后端如何启动、桌面图标打开什么 | 后端参数从 [start-backend.ps1](../deploy/dify/library-v4/start-backend.ps1) 传给 [server.py](../src/localmm_rag/server.py) 的 `main`。独立资料库由 `create_library_engine` 组装。桌面入口另有自己的启动与就绪检查。 | [独立引擎](../src/localmm_rag/library_bootstrap.py) · [桌面启动器](../deploy/windows/launcher/Start-LocalMM.ps1)。运行 `test_library_bootstrap.py`，改启动器时再按其 [使用说明](../deploy/windows/launcher/README.md) 检查 |

### 在 Windows 运行测试

**Python。** 在仓库根的 PowerShell 中使用按自建指南装好的项目 Python。替换测试名即可验证其他模块。修改跨越多个模块时，可依次运行关联文件，再运行整个 `tests` 目录。

```powershell
$python = 'C:\LocalMM\venv\Scripts\python.exe'
& $python -I -B -m unittest discover -s tests -p test_retrieval.py -v
& $python -I -B -m unittest discover -s tests -p test_cancel_http.py -v
```

**网页。** 先按前端构建说明准备 Dify 源码副本，应用当前覆盖文件，并安装包含开发测试工具的依赖。下面以其中一个页面测试为例。源码和依赖使用相同的 Linux 容器环境，测试显式设为 `NODE_ENV=test`。

```powershell
$difySource = 'C:\LocalMM\frontend-build\dify'
docker run --rm --user 0 --entrypoint sh -e NODE_ENV=test -v "${difySource}:/workspace" -w /workspace/web langgenius/dify-web:1.17.1 -ec '/workspace/node_modules/.bin/vp test run --project unit app/components/localmm-chat/__tests__/session-history-page.spec.tsx'
```

历史页涉及账号隔离，再按其说明在一次性空库里用两个账号查同一批自制数据。改了网页后，还要重新构建并启用自己的 Web 镜像，浏览器才会看到修改。涉及入库质量或回答内容的改动，最后用真实入口记录“问题、预期原页、实际引用、回答是否支持、耗时”。这会把页面能否运行与答复能否从原件得到支持分别检验。[前端构建](../deploy/dify/frontend-overlay/README.md) · [双账号空库核验](../deploy/dify/session-history/README.md) · [工程测试说明](../tests/README.md)

### 修改自动复核和笔记写入

在 [source_support.py](../src/localmm_rag/source_support.py) 找到 `assess_support`，可以看到程序如何逐条对照回答与引文。[source_review.py](../src/localmm_rag/source_review.py) 的 `select_review_input` 选出复核所需摘录，`independent_input` 只保留允许的内容，`deliver_codex_final` 按顺序输出定稿并绑定原文。`reviewable_parts` 属于旧处理逻辑，不能据此解释 123 版独立文字复核。[engine.py](../src/localmm_rag/engine.py) 决定走本地还是在线。[server.py](../src/localmm_rag/server.py) 在向用户交付时处理复习笔记；尚待证据复核的本地答案跳过自动保存，不会生成对应的笔记向量。可运行 `python -B -m unittest discover -s tests -p test_notes_http.py` 核对，随后按[实测方法](../benchmarks/learner-v1/JOINT.md)从聊天页实际操作。

如果追问把“去掉”说成了“保留”，检查 `conversation.py` 里的 `excluded_terms` 和 `resolve_question`。程序会对照被去掉的对象，出现冲突时改用本轮原话重新检索。文字原文中明确给出的条件可由 `source_review.py` 的 `cited_context` 随回答显示，程序会标出原文和来源编号。草稿内算式的检查在 `source_support.py` 的 `arithmetic_conflict`，只核对算式本身。

若要增加一种能根据原文重新计算的题型，查看 [source_calculations.py](../src/localmm_rag/source_calculations.py) 的 `calculate_from_sources`。它只读当前问题和本轮已引的段落。先找出公式及其适用对象，再把数值、前后顺序和单位一一配对。现有两类支持是固定分子的比例变化、常数偏差校正。缺一项就不替换原答。即使复算成功也保留待核状态，已经允许的在线复核照常执行。若提问的秤与资料中校准的秤不同，`calibration_mismatch` 会提示所缺的校准记录。独立在线定稿后不再套用这条本地语义判断。该规则只覆盖可明确提取设备名称和常数偏差的表述。

先用 `python -I -B -m unittest discover -s tests -p test_source_calculations.py` 运行[正反例](../tests/test_source_calculations.py)。每新增一种公式，至少用不同对象、不同单位和缺少必要条件的例子检查是否误算。

如果比较题的两个定义明明在资料里，送审时却只剩分类或例子，可看 `source_review.py` 的 `paired_definition_ranges`。它只在已经入选的资料候选里找两句分别点名术语的定义，保持原页编号与传送数量限制。修改后用 `test_scoped_review_certificates.py` 测试。

## 123 版新增的几条排查路线

| 你看到的现象 | 按调用顺序查看 | 需要确认什么 |
|---|---|---|
| 追问保留了错误条件 | [plan_turn](../src/localmm_rag/study_task.py) → [extract 与 carry](../src/localmm_rag/lesson_givens.py) → notice | 同一题只继承学生还在使用的条件。更正、清空或换话题后要重新判断。不要把私人记录和上一轮回答拼进请求 |
| 第二份资料的补充没进答案 | [CompositeIndex.search](../src/localmm_rag/book_runtime.py) → [RagEngine.rank](../src/localmm_rag/engine.py) → [select_review_input](../src/localmm_rag/source_review.py) | 对照分书候选、重排、证据编号和最终引用。统一检索规则应可以换资料复用 |
| 本地答不稳却没转交 | [assess_support](../src/localmm_rag/source_support.py) → [local_source_gaps](../src/localmm_rag/source_review.py) → [RagEngine._chat](../src/localmm_rag/engine.py) | 检查本地直接回答的依据、联网许可、剩余时间、附件与身份限制 |
| Codex 已生成但界面不完整 | [run_source_review](../src/localmm_rag/source_review.py) → [受限执行](../src/localmm_rag/source_transport.py) → deliver_codex_final → source_quote_blocks → [聊天页](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/index.tsx) | 区分传输、返回格式、原文链接与网页渲染。任何一段中断都要保留原始结果供本机排查 |
| 找回了卡片却没讲出错因 | [note_search.py](../src/localmm_rag/note_search.py) → [note_reviews.py](../src/localmm_rag/note_reviews.py) → [server.py](../src/localmm_rag/server.py) | 区分召回、允许推荐、正文使用。按账号与版本校验，相似卡片不能替代本轮原文 |
| 用户点击停止后不能继续 | [cancellation.py](../src/localmm_rag/cancellation.py) → [server.py](../src/localmm_rag/server.py) → [启动器](../deploy/windows/launcher/README.md) | 若模型退出未确认，后端会拒绝新请求。先确认真实任务已停止，不能只看按钮恢复 |

### 复查风险与权限

124 版通过登录账号打开原件，旧的本机裸链接不能再用于直接取件。部署前请按[配对步骤](usage/WINDOWS_QUICKSTART.md#配对本机资料目录)配置自己的账号。下面是排查入口。

新增功能优先使用与原问题不同的原创材料做正反例。把科学评分和工程测试分开。核对发布包用 [独立导出指南](release/DISTRIBUTION.md)。

## 124 版工程改动从哪里看

| 看见的现象 | 从哪个文件追下去 | 必须保留的条件 |
| --- | --- | --- |
| 打开网页后，回答区域白屏或代码迟迟不显示 | `deploy/dify/frontend-overlay/web/app/components/base/markdown/index.tsx` 加载正文，`streamdown-wrapper.tsx` 给重型代码组件提供纯代码占位 | 服务端不渲染浏览器专用内容。正文和公式不必等图表组件。 |
| 已登录但读不到原文 | `tools/pair_operator.py` 写私有配置 → `app/localmm/api/library/proxy.ts` 核对实际登录账号 → `resources/[...path]/route.ts` 限制可取路径 → `src/localmm_rag/server.py` 检查服务身份 | 浏览器不能指定自己的身份或得到服务密钥。后端仍核对资料版本。 |
| 按发送或重新生成没反应 | `components/localmm-chat/index.tsx` 的 `send` → `request-control.ts` 的 `admitTurn` → `operator_access.py` 的 `admit` 和 `consume` | 只接受配对账号与一次有效请求。换资料范围时清除旧追问背景。重新生成保留原答，使用新请求。 |
| 图片选错、需要本机处理 | `attachment-composer.tsx` 提供预览，`use-codex-settings.ts` 记录浏览器偏好，`server.py` 再决定是否允许调用 | 浏览器选择不等于服务端授权。仅本机部署不要设置在线运行参数。 |
| 停止后还不能发下一题 | `http_cancel.py` 等待推理退出，`server.py` 返回取消进度 | 未确认退出时继续等待，单并发屏障只适用于串行配置。 |
| 想撤销或恢复推荐 | `learning-note-detail.tsx` → `note_reviews.py` 的 `change` → `note_search.py` | 对同一账号、相同问法追加操作记录。版本冲突先刷新。恢复只允许再次参与找回，原稿和纠错说明都不会变成教材证据。 |
| 要移除导错的版本 | `library-controls.tsx` 二次确认 → `library/remove/route.ts` → `library_removal.py` | 保护其他版本与仍被引用的文件。被占用的文件会排队等待下次启动清理。删除不包含 Dify 历史与既有笔记。 |

表中前端短路径从 `deploy/dify/frontend-overlay/web/app/` 起算，后端短路径从 `src/localmm_rag/` 起算。当前部署适用于可信个人电脑，Dify 管理员、宿主机和容器运行环境均属于信任范围，不提供公共多租户隔离。
