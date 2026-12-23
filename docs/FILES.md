# 代码文件逐个查

[回到首页](../README.md) · [一次提问的调用顺序](DEVELOPMENT.md) · [完整文件清单](../tools/release/RELEASE_FILES.txt)

想改一个功能时，先找下面相应的区域。用 Ctrl + F 搜文件名或中文用途，点文件名直达源码。Python 列出最多两个可从这里读起的函数或类。网页组件在文件内按导出的名称阅读。检查文件与正常运行的文件分开列。

[问答与资料处理](#part0) · [教学指令](#part1) · [网页入口](#part2) · [聊天界面](#part3) · [共用网页组件](#part4) · [网页和后台接口](#part5) · [启动和部署](#part6) · [配套工具与自动检查](#part7) · [实验和文档](#part8) · [后端检查](#part9) · [前端检查](#part10) · [网页翻译](#part11)

<a id="part0"></a>
## 问答与资料处理


**`src/localmm_rag/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`__init__.py`](../src/localmm_rag/__init__.py) | 声明后端模块包 | — |
| [`adaptive_reader.py`](../src/localmm_rag/adaptive_reader.py) | 按问题补看候选材料 | `bind_page_evidence`、`run_reader` |
| [`annotations.py`](../src/localmm_rag/annotations.py) | 在原文旁保存校正标记，保留原识别内容 | `validate_annotations` |
| [`attachments.py`](../src/localmm_rag/attachments.py) | 保存、检查本轮图片 | `validate_attachment_ids`、`AttachmentStore` |
| [`book_runtime.py`](../src/localmm_rag/book_runtime.py) | 读取已登记的资料版本和索引 | `CompositeIndex`、`BookRuntime` |
| [`bounded_reader.py`](../src/localmm_rag/bounded_reader.py) | 限制一次可以补读的内容 | `reader_schema`、`ReadSession` |
| [`cancellation.py`](../src/localmm_rag/cancellation.py) | 记录停止请求及退出结果 | `RequestCancelled`、`parse_cancel_control` |
| [`catalog_snapshot.py`](../src/localmm_rag/catalog_snapshot.py) | 留下本次任务选用的模型信息 | `create_catalog_bundle`、`snapshot_catalog` |
| [`codex_catalog.py`](../src/localmm_rag/codex_catalog.py) | 读取可用的 Codex 模型与推理选项 | `choice_shape`、`CodexCatalog` |
| [`codex_fallback.py`](../src/localmm_rag/codex_fallback.py) | 处理在线协助的备用路径 | `attachment_rule`、`transport_diagnostics` |
| [`codex_runtime.py`](../src/localmm_rag/codex_runtime.py) | 启动和管理 Codex 命令行任务 | `WslCodexRuntime` |
| [`conversation.py`](../src/localmm_rag/conversation.py) | 识别代词、追问和前后文关系 | `excluded_terms`、`validate_conversation` |
| [`corpus_v2.py`](../src/localmm_rag/corpus_v2.py) | 把资料组织成段落、图表等内容块 | `CorpusPolicyError`、`build_chunks` |
| [`degraded_answer.py`](../src/localmm_rag/degraded_answer.py) | 在线失败时组织待核的本机答复 | `online_outage`、`local_after_outage` |
| [`document_converter.py`](../src/localmm_rag/document_converter.py) | 转换文档以便查看候选页 | `canonical_docx`、`DockerDocumentConverter` |
| [`embedding_index.py`](../src/localmm_rag/embedding_index.py) | 构建或读取语义索引 | `build_embedding_index` |
| [`embeddings.py`](../src/localmm_rag/embeddings.py) | 将文字转换成向量 | `linear_patch_projection`、`channels_last_patch_projection` |
| [`engine.py`](../src/localmm_rag/engine.py) | 组织一次检索、回答和补查 | `select_evidence_ids`、`requires_visual` |
| [`environment_audit.py`](../src/localmm_rag/environment_audit.py) | 核对当前依赖和版本 | `validate_snapshot`、`collect_snapshot` |
| [`environment_setup.py`](../src/localmm_rag/environment_setup.py) | 从锁定清单建立 Python 环境 | `build_plan`、`main` |
| [`evidence.py`](../src/localmm_rag/evidence.py) | 整理可引用的原文和来源编号 | `allowed_asset_paths`、`allowed_assets` |
| [`generation.py`](../src/localmm_rag/generation.py) | 向本机模型发起生成请求 | `validate_plan`、`chat_payload` |
| [`http_cancel.py`](../src/localmm_rag/http_cancel.py) | 停止进行中的网络请求 | `loopback_json` |
| [`indexing.py`](../src/localmm_rag/indexing.py) | 组织资料索引的生成 | `sha256_file`、`remaining_timeout` |
| [`ingestion.py`](../src/localmm_rag/ingestion.py) | 协调资料接收、解析、分块和入库 | `IngestionError`、`safe_extract_zip` |
| [`learning.py`](../src/localmm_rag/learning.py) | 处理学习与复习任务 | `visual_count`、`visual_task` |
| [`learning_notes.py`](../src/localmm_rag/learning_notes.py) | 保存带来源的学习草稿 | `note_context`、`topic_parts` |
| [`lesson_givens.py`](../src/localmm_rag/lesson_givens.py) | 提取本题仍然有效的用户条件 | `changed_motion`、`comparison_setup` |
| [`lesson_map.py`](../src/localmm_rag/lesson_map.py) | 从候选段落组织阅读顺序和步骤 | `connect`、`first_pair` |
| [`library_bootstrap.py`](../src/localmm_rag/library_bootstrap.py) | 初始化书库和资料目录 | `create_library_engine` |
| [`library_http.py`](../src/localmm_rag/library_http.py) | 处理书库的网页请求 | `LibraryAPI` |
| [`library_removal.py`](../src/localmm_rag/library_removal.py) | 移除指定资料版本 | `cleanup_removed`、`remove_version` |
| [`library_runtime.py`](../src/localmm_rag/library_runtime.py) | 连接书库任务与问答服务 | `validate_candidate_index`、`LibraryRuntime` |
| [`library_scope.py`](../src/localmm_rag/library_scope.py) | 限制可读取的资料集合 | `default_search_scope` |
| [`library_selection.py`](../src/localmm_rag/library_selection.py) | 解释用户勾选的资料 | `parse_book_selections` |
| [`library_store.py`](../src/localmm_rag/library_store.py) | 保存书目、版本和处理任务 | `LibraryStore` |
| [`library_visibility.py`](../src/localmm_rag/library_visibility.py) | 判断资料是否应出现在列表 | `visible_library_records` |
| [`linux_supervisor.py`](../src/localmm_rag/linux_supervisor.py) | 跟踪 Linux 子进程及退出 | `live_session`、`stop_session` |
| [`local_answer.py`](../src/localmm_rag/local_answer.py) | 整理本地生成的内容与引用 | `local_evidence_context`、`local_system` |
| [`local_certificates.py`](../src/localmm_rag/local_certificates.py) | 用于离线分流对照的局部结构检查 | `quantity_rows`、`closed_sum` |
| [`model_integrity.py`](../src/localmm_rag/model_integrity.py) | 核对模型文件和版本 | `validate_reranker_directory` |
| [`native_csv.py`](../src/localmm_rag/native_csv.py) | 读取表头、行列与单元格 | `csv_rows`、`validate_csv_cells` |
| [`native_document.py`](../src/localmm_rag/native_document.py) | 保留文档原始结构 | `preflight_native`、`native_atoms` |
| [`native_document_ingestion.py`](../src/localmm_rag/native_document_ingestion.py) | 把 Word 和 Markdown 导入书库 | `prepare_native`、`validate_native_ready` |
| [`native_document_worker.py`](../src/localmm_rag/native_document_worker.py) | 执行独立的文档结构读取任务 | `sha`、`compact` |
| [`native_markdown_audit.py`](../src/localmm_rag/native_markdown_audit.py) | 检查 Markdown 内容是否保留 | `worker_sha`、`collect_markdown_audit` |
| [`native_markdown_audit_worker.py`](../src/localmm_rag/native_markdown_audit_worker.py) | 在独立任务中运行 Markdown 检查 | `sha`、`masked_code` |
| [`native_math_guard.py`](../src/localmm_rag/native_math_guard.py) | 核对转换中的数学表达式 | `tex_witness`、`omml_witness` |
| [`native_pdf_worker.py`](../src/localmm_rag/native_pdf_worker.py) | 在独立任务中处理转换页 | `main` |
| [`native_word_guard.py`](../src/localmm_rag/native_word_guard.py) | 检查 Word 对象与原文的一致性 | `source_structure`、`validate_structure` |
| [`navigation.py`](../src/localmm_rag/navigation.py) | 处理进一步定位资料的线索 | `NavigationIndex` |
| [`note_candidates.py`](../src/localmm_rag/note_candidates.py) | 筛选可推荐的复习记录 | `collect_note_candidates` |
| [`note_reviews.py`](../src/localmm_rag/note_reviews.py) | 保存笔记纠错、暂停与恢复记录 | `ReviewConflict`、`NoteReviews` |
| [`note_search.py`](../src/localmm_rag/note_search.py) | 检索相近的学习笔记 | `related_markdown`、`attempt_lesson` |
| [`operator_access.py`](../src/localmm_rag/operator_access.py) | 核对资料目录的配对账号 | `OperatorAccess` |
| [`pages.py`](../src/localmm_rag/pages.py) | 查找 PDF 页与图像资源 | `figure_rect`、`exercise_region` |
| [`public_answer.py`](../src/localmm_rag/public_answer.py) | 组织公开资料的回答 | `public_input`、`strict_book_request` |
| [`public_chat.py`](../src/localmm_rag/public_chat.py) | 编排可选的公开查询 | `configure_public_lookup`、`public_eligible` |
| [`public_references.py`](../src/localmm_rag/public_references.py) | 将公开来源编号绑定到返回的链接 | `reference_schema`、`validate_reference_public` |
| [`query_audit.py`](../src/localmm_rag/query_audit.py) | 记录实际查询路径供本机排查 | `RetainedLibraryEngine` |
| [`range_table.py`](../src/localmm_rag/range_table.py) | 根据数值在有效表格中查范围 | `guided_lookup`、`changed_grids` |
| [`reasoning_routing.py`](../src/localmm_rag/reasoning_routing.py) | 判断推理任务如何分工 | `inference_audit` |
| [`request_progress.py`](../src/localmm_rag/request_progress.py) | 传递当前任务阶段和临时状态 | `RequestProgress`、`local_draft_preview` |
| [`rerank.py`](../src/localmm_rag/rerank.py) | 用重排模型比较段落与问题的相关性 | `assemble_qwen_input`、`rank_scores` |
| [`rescue.py`](../src/localmm_rag/rescue.py) | 处理材料不足时的补查 | `restore_compact_navigation`、`compact_codex_input` |
| [`retrieval.py`](../src/localmm_rag/retrieval.py) | 关键词和向量召回、合并与排序 | `checked_document_vectors`、`vector_ranking` |
| [`runtime_process.py`](../src/localmm_rag/runtime_process.py) | 管理外部进程的运行与退出 | `RuntimeExitUnconfirmed`、`linux_path` |
| [`scientific_review.py`](../src/localmm_rag/scientific_review.py) | 按条件展示可选的核对信息 | `scientific_schema`、`materialize_scientific_answer` |
| [`server.py`](../src/localmm_rag/server.py) | 提供后台入口，交付答案、来源与笔记 | `parse_question`、`parse_request` |
| [`service_limits.py`](../src/localmm_rag/service_limits.py) | 说明当前服务的使用限制 | `codex_limits`、`mineru_limits` |
| [`source_calculations.py`](../src/localmm_rag/source_calculations.py) | 检查数值、单位与计算条件 | `calibration_mismatch`、`calculate_from_sources` |
| [`source_navigation.py`](../src/localmm_rag/source_navigation.py) | 定位材料中的原始位置 | `load_source_document`、`heading_navigation_rows` |
| [`source_review.py`](../src/localmm_rag/source_review.py) | 选择复核所需原文并交付 Codex 定稿 | `complete_derivation`、`antecedent_start` |
| [`source_support.py`](../src/localmm_rag/source_support.py) | 检查本地答案和原文是否对应 | `normalize`、`compact` |
| [`source_transport.py`](../src/localmm_rag/source_transport.py) | 控制复核输入输出及传输范围 | `restricted_model`、`selected_model` |
| [`structure.py`](../src/localmm_rag/structure.py) | 处理标题层次和材料结构 | `table_units`、`glossary_context` |
| [`study_task.py`](../src/localmm_rag/study_task.py) | 判断学习情境并选择教学指令 | `plan_turn`、`topic_terms` |
| [`supplements.py`](../src/localmm_rag/supplements.py) | 为回答查找补充内容 | `source_companion_images`、`source_formula_blocks` |
| [`temporary_documents.py`](../src/localmm_rag/temporary_documents.py) | 存放本场临时文档和关联范围 | `actor`、`validate_document_ids` |
| [`temporary_http.py`](../src/localmm_rag/temporary_http.py) | 处理临时文件上传与取回 | `DocumentBytes`、`TemporaryDocumentAPI` |
| [`upstream.py`](../src/localmm_rag/upstream.py) | 审查上游依据的可用性与来源 | `local_draft_input`、`codex_review_schema` |
| [`vision.py`](../src/localmm_rag/vision.py) | 组织图片和原页的视觉读取 | `validate_observations`、`read_visual` |

<a id="part1"></a>
## 教学指令


**`src/localmm_rag/skills/guide-textbook-study/`**

| 文件 | 用途 |
| --- | --- |
| [`SKILL.md`](../src/localmm_rag/skills/guide-textbook-study/SKILL.md) | 按任务提供教学指令 |

**`src/localmm_rag/skills/guide-textbook-study/agents/`**

| 文件 | 用途 |
| --- | --- |
| [`openai.yaml`](../src/localmm_rag/skills/guide-textbook-study/agents/openai.yaml) | 描述教学工具的界面元信息 |

<a id="part2"></a>
## 网页入口


**`deploy/dify/frontend-overlay/web/app/localmm/chat/`**

| 文件 | 用途 |
| --- | --- |
| [`page.tsx`](../deploy/dify/frontend-overlay/web/app/localmm/chat/page.tsx) | 打开学习聊天 |

**`deploy/dify/frontend-overlay/web/app/localmm/history/`**

| 文件 | 用途 |
| --- | --- |
| [`page.tsx`](../deploy/dify/frontend-overlay/web/app/localmm/history/page.tsx) | 打开过往对话 |

**`deploy/dify/frontend-overlay/web/app/localmm/notes/[noteId]/`**

| 文件 | 用途 |
| --- | --- |
| [`page.tsx`](../deploy/dify/frontend-overlay/web/app/localmm/notes/%5BnoteId%5D/page.tsx) | 打开复习与纠错页 |

<a id="part3"></a>
## 聊天界面


**`deploy/dify/frontend-overlay/web/app/components/localmm-chat/`**

| 文件 | 用途 |
| --- | --- |
| [`appearance.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/appearance.tsx) | 显示与选择渐变主题 |
| [`attachment-composer.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/attachment-composer.tsx) | 图片添加和预览 |
| [`attachment-contract.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/attachment-contract.ts) | 图片信息格式 |
| [`backend-status.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/backend-status.ts) | 后端就绪状态 |
| [`backend-url.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/backend-url.ts) | 限定服务连接地址 |
| [`codex-controls.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/codex-controls.tsx) | 回答设置、模型与思考强度 |
| [`codex-settings.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/codex-settings.ts) | 保存回答选项 |
| [`composer-hint.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/composer-hint.tsx) | 输入提示 |
| [`conversation-context.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/conversation-context.ts) | 收集本场追问背景 |
| [`conversation-history.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/conversation-history.tsx) | 查找与阅读对话 |
| [`import-history.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/import-history.ts) | 导入记录 |
| [`index.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/index.tsx) | 聊天页主体与发送操作 |
| [`ingestion-tasks.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/ingestion-tasks.tsx) | 导入进度、失败与重试 |
| [`learning-note-contract.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/learning-note-contract.ts) | 笔记数据格式 |
| [`learning-note-detail.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/learning-note-detail.tsx) | 复习草稿和纠错 |
| [`library-contract.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/library-contract.ts) | 书库数据格式 |
| [`library-controls.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/library-controls.tsx) | 选书、上传和删除按钮 |
| [`request-control.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/request-control.ts) | 发送与停止控制 |
| [`request-progress-status.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/request-progress-status.tsx) | 当前处理阶段的说明 |
| [`request-progress.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/request-progress.ts) | 更新任务进度 |
| [`service-limits.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/service-limits.tsx) | 功能限制提示 |
| [`temporary-document-composer.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/temporary-document-composer.tsx) | 本场文档输入区 |
| [`temporary-document-contract.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/temporary-document-contract.ts) | 临时文档的数据格式 |
| [`use-attachments.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/use-attachments.ts) | 更新图片选择状态 |
| [`use-backend-status.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/use-backend-status.ts) | 更新后端状态 |
| [`use-chat-palette.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/use-chat-palette.ts) | 保存主题选择 |
| [`use-codex-settings.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/use-codex-settings.ts) | 更新回答设置 |
| [`use-library.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/use-library.ts) | 管理书库和上传状态 |
| [`use-request-progress.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/use-request-progress.ts) | 轮询并恢复回答进度 |
| [`use-temporary-documents.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/use-temporary-documents.ts) | 管理本场文档 |
| [`workspace.module.css`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/workspace.module.css) | 聊天页布局、字号、主题和窄屏样式 |

<a id="part4"></a>
## 共用网页组件


**`deploy/dify/frontend-overlay/web/app/components/base/chat/chat/answer/`**

| 文件 | 用途 |
| --- | --- |
| [`operation.tsx`](../deploy/dify/frontend-overlay/web/app/components/base/chat/chat/answer/operation.tsx) | 回答区 · 操作按钮 |

**`deploy/dify/frontend-overlay/web/app/components/base/chat/chat/chat-input-area/`**

| 文件 | 用途 |
| --- | --- |
| [`hooks.ts`](../deploy/dify/frontend-overlay/web/app/components/base/chat/chat/chat-input-area/hooks.ts) | 输入区 · 界面联动逻辑 |
| [`index.tsx`](../deploy/dify/frontend-overlay/web/app/components/base/chat/chat/chat-input-area/index.tsx) | 输入区 · 组件入口 |
| [`operation.tsx`](../deploy/dify/frontend-overlay/web/app/components/base/chat/chat/chat-input-area/operation.tsx) | 输入区 · 操作按钮 |

**`deploy/dify/frontend-overlay/web/app/components/base/chat/chat/`**

| 文件 | 用途 |
| --- | --- |
| [`hooks.ts`](../deploy/dify/frontend-overlay/web/app/components/base/chat/chat/hooks.ts) | 基础聊天 · 界面联动逻辑 |
| [`index.tsx`](../deploy/dify/frontend-overlay/web/app/components/base/chat/chat/index.tsx) | 基础聊天 · 组件入口 |

**`deploy/dify/frontend-overlay/web/app/components/base/markdown-blocks/`**

| 文件 | 用途 |
| --- | --- |
| [`link.tsx`](../deploy/dify/frontend-overlay/web/app/components/base/markdown-blocks/link.tsx) | 排版与公式 · 正文内的链接 |

**`deploy/dify/frontend-overlay/web/app/components/base/markdown/`**

| 文件 | 用途 |
| --- | --- |
| [`index.tsx`](../deploy/dify/frontend-overlay/web/app/components/base/markdown/index.tsx) | 排版与公式 · 组件入口 |
| [`streamdown-wrapper.tsx`](../deploy/dify/frontend-overlay/web/app/components/base/markdown/streamdown-wrapper.tsx) | 排版与公式 · 流式回答的格式、公式和代码显示 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/learning-notes/`**

| 文件 | 用途 |
| --- | --- |
| [`shared.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/learning-notes/shared.ts) | 同目录接口复用的请求处理 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/library/`**

| 文件 | 用途 |
| --- | --- |
| [`operator.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/library/operator.ts) | 账号与资料目录的绑定 |
| [`proxy.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/library/proxy.ts) | 书库请求转发 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/temporary-documents/`**

| 文件 | 用途 |
| --- | --- |
| [`shared.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/temporary-documents/shared.ts) | 同目录接口复用的请求处理 |

**`deploy/dify/frontend-overlay/web/`**

| 文件 | 用途 |
| --- | --- |
| [`next.config.ts`](../deploy/dify/frontend-overlay/web/next.config.ts) | 网页构建与运行配置 |

<a id="part5"></a>
## 网页和后台接口


**`deploy/dify/frontend-overlay/web/app/localmm/api/chat-attachments/[attachmentId]/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/chat-attachments/%5BattachmentId%5D/route.ts) | 按标识访问本轮图片 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/chat-attachments/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/chat-attachments/route.ts) | 上传图片 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/chat/admit/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/chat/admit/route.ts) | 接收本轮请求并检查是否可开始 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/chat/cancel/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/chat/cancel/route.ts) | 请求取消本轮处理 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/chat/progress/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/chat/progress/route.ts) | 查询本题的最新进度 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/codex/models/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/codex/models/route.ts) | 查询可选模型和推理设置 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/learning-notes/[noteId]/details/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/learning-notes/%5BnoteId%5D/details/route.ts) | 读取笔记详情和纠错状态 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/learning-notes/[noteId]/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/learning-notes/%5BnoteId%5D/route.ts) | 访问指定笔记 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/learning-notes/[noteId]/sources/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/learning-notes/%5BnoteId%5D/sources/route.ts) | 找到原笔记对应的来源 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/library/remove/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/library/remove/route.ts) | 删除指定版本 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/library/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/library/route.ts) | 获取当前资料库 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/library/tasks/[taskId]/retry/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/library/tasks/%5BtaskId%5D/retry/route.ts) | 重新尝试导入失败的文件 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/library/tasks/[taskId]/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/library/tasks/%5BtaskId%5D/route.ts) | 读取单项任务状态 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/library/tasks/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/library/tasks/route.ts) | 创建资料处理任务 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/library/uploads/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/library/uploads/route.ts) | 处理资料原件上传 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/resources/[...path]/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/resources/%5B...path%5D/route.ts) | 经过身份检查后访问资源 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/service-limits/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/service-limits/route.ts) | 查看本机功能与限制 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/status/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/status/route.ts) | 获取服务状态 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/temporary-contexts/[contextId]/[...source]/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/temporary-contexts/%5BcontextId%5D/%5B...source%5D/route.ts) | 核对本场临时文档的原件 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/temporary-documents/[documentId]/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/temporary-documents/%5BdocumentId%5D/route.ts) | 处理已选的临时文档 |

**`deploy/dify/frontend-overlay/web/app/localmm/api/temporary-documents/`**

| 文件 | 用途 |
| --- | --- |
| [`route.ts`](../deploy/dify/frontend-overlay/web/app/localmm/api/temporary-documents/route.ts) | 添加本场临时文档 |

<a id="part6"></a>
## 启动和部署


**`deploy/dify/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`build_user_chatflow.py`](../deploy/dify/build_user_chatflow.py) | 生成与指定端口一致的工作流和配置 | `configure`、`portable_documents` |

**`deploy/dify/frontend-overlay/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`BUILD_FINGERPRINTS.json`](../deploy/dify/frontend-overlay/BUILD_FINGERPRINTS.json) | 记录网页构建版本和覆盖文件指纹 | — |
| [`Dockerfile.overlay`](../deploy/dify/frontend-overlay/Dockerfile.overlay) | 将构建出的网页装入运行镜像 | — |
| [`compose.example.yaml`](../deploy/dify/frontend-overlay/compose.example.yaml) | 前端覆盖接入示例 | — |

**`deploy/dify/library-v4/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`chatflow-8770.yml`](../deploy/dify/library-v4/chatflow-8770.yml) | 运行 8770 后端的 Dify 工作流 | — |
| [`compose.override.yaml`](../deploy/dify/library-v4/compose.override.yaml) | 为 Dify 接上网页、账号文件和本机代理 | — |
| [`squid-common.conf.template`](../deploy/dify/library-v4/squid-common.conf.template) | 设置代理通用访问规则 | — |
| [`squid-localmm.conf.template`](../deploy/dify/library-v4/squid-localmm.conf.template) | 代理入口和本机工作流例外 | — |
| [`start-backend.ps1`](../deploy/dify/library-v4/start-backend.ps1) | 检查本机参数并启动 Python 后端 | — |

**`deploy/dify/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`localmm_rag_chatflow_v1.yml`](../deploy/dify/localmm_rag_chatflow_v1.yml) | 早期工作流留作演变对照，新部署使用 V4 | — |

**`deploy/dify/session-history/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`Dockerfile`](../deploy/dify/session-history/Dockerfile) | 为过往对话准备镜像 | — |
| [`compose.yaml`](../deploy/dify/session-history/compose.yaml) | 挂载历史会话只读扩展 | — |
| [`localmm_history.py`](../deploy/dify/session-history/localmm_history.py) | 为当前账号列出可读的历史会话 | `history_page`、`History` |
| [`verify.compose.yaml`](../deploy/dify/session-history/verify.compose.yaml) | 历史组件专用检查环境 | — |
| [`verify_fixture.py`](../deploy/dify/session-history/verify_fixture.py) | 用自建记录验证历史读取范围 | `new_id`、`check` |

**`deploy/windows/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`compose.models.yaml`](../deploy/windows/compose.models.yaml) | 分开运行嵌入和生成两个模型服务 | — |

**`deploy/windows/launcher/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`Install-Shortcut.ps1`](../deploy/windows/launcher/Install-Shortcut.ps1) | 安装桌面图标和快捷键 | — |
| [`Start-LocalMM.ps1`](../deploy/windows/launcher/Start-LocalMM.ps1) | 按顺序启动服务，检查就绪后打开聊天页 | — |
| [`profile.example.json`](../deploy/windows/launcher/profile.example.json) | 给启动器填写本机参数的样例 | — |

**`deploy/windows/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`models.lock.json`](../deploy/windows/models.lock.json) | 固定模型标签与文件校验值 | — |
| [`prepare_models.py`](../deploy/windows/prepare_models.py) | 按锁定版本准备和核对模型 | `load_lock`、`prepare_plan` |

<a id="part7"></a>
## 配套工具与自动检查


**`.github/workflows/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`check-candidate.yml`](../.github/workflows/check-candidate.yml) | 自动检查可导出的内容与测试 | — |
| [`pages.yml`](../.github/workflows/pages.yml) | 从主分支提取公开演示文件，更新在线教程和实验查询页 | — |

**`examples/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`first_change.py`](../examples/first_change.py) | 不调用模型，直接预览教学任务选择 | `preview` |

**`tests/windows/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`launcher-smoke.ps1`](../tests/windows/launcher-smoke.ps1) | 检查启动器参数及运行行为 | — |

**`tools/adapters/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`__init__.py`](../tools/adapters/__init__.py) | 组织同目录工具的导入 | — |
| [`base.py`](../tools/adapters/base.py) | 规定解析器接收和返回的数据 | `ParsedSegment`、`ParserAdapter` |
| [`existing_mineru.py`](../tools/adapters/existing_mineru.py) | 读取已有的解析结果 | `ExistingMinerUAdapter` |
| [`mineru.py`](../tools/adapters/mineru.py) | 适配文档解析器 | `MinerU4Adapter` |

**`tools/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`audit_retrieval_corpus.py`](../tools/audit_retrieval_corpus.py) | 检查待检索的段落与来源 | `load_json`、`load_jsonl` |
| [`book_paths.py`](../tools/book_paths.py) | 检查资料命名和存储范围 | `contained_path`、`staging_book_root` |

**`tools/browser/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`check.cjs`](../tools/browser/check.cjs) | 浏览器内实际提问并下载原件比对 | — |

**`tools/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`localmm_artifacts.py`](../tools/localmm_artifacts.py) | 处理本机资料产物 | `write_artifact`、`unwrap_markdown` |
| [`normalize_mineru4.py`](../tools/normalize_mineru4.py) | 将解析输出转成统一结构 | `utc_now`、`load_json` |

**`tools/offline/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`bm25_retrieval.py`](../tools/offline/bm25_retrieval.py) | 构建与查询离线关键词索引 | `read_jsonl`、`sha256_file` |
| [`build_chunks.py`](../tools/offline/build_chunks.py) | 把标准化资料切分成可查段落 | `utc_now`、`load_json` |
| [`build_dense_index.py`](../tools/offline/build_dense_index.py) | 把分块转成向量并写入离线索引 | `sha256_file`、`get_json` |
| [`evaluate_hybrid_retrieval.py`](../tools/offline/evaluate_hybrid_retrieval.py) | 对比关键词、语义与按名次融合 | `digest_file`、`json_read` |
| [`ingest_book.py`](../tools/offline/ingest_book.py) | 单个文件试导入 | `utc_now`、`sha256_file` |
| [`ingest_book_batched.py`](../tools/offline/ingest_book_batched.py) | 分批解析较大的文件 | `utc_now`、`sha256_file` |
| [`merge_batched_mineru.py`](../tools/offline/merge_batched_mineru.py) | 拼接分批解析的内容 | `utc_now`、`load_json` |
| [`run_batched_ingestion_auto.py`](../tools/offline/run_batched_ingestion_auto.py) | 调用分批工具执行导入 | `load_manifest`、`manifest_progress` |
| [`validate_overlap_batching.py`](../tools/offline/validate_overlap_batching.py) | 检查分批交界的重叠页 | `load_json`、`write_json` |

**`tools/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`pair_operator.py`](../tools/pair_operator.py) | 将私有资料目录配对给一个登录账号 | `pair` |

**`tools/providers/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`__init__.py`](../tools/providers/__init__.py) | 组织同目录工具的导入 | — |
| [`mineru_http.py`](../tools/providers/mineru_http.py) | 连接本机 MinerU 解析接口 | `MinerUHTTPError`、`MinerUHTTPProvider` |

**`tools/release/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`build_candidate.py`](../tools/release/build_candidate.py) | 按审核清单生成干净副本并逐项核对 | `release_entries`、`build` |
| [`build_pages.py`](../tools/release/build_pages.py) | 把离线导览、实验记录和机制图整理成静态网页，只收录指定文件 | `render`、`build` |

**`tools/tests/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`ingest_cli_runner.py`](../tools/tests/ingest_cli_runner.py) | 模拟缺少 PDF 解析依赖的情况 | `NoPdfParser` |

**`tools/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`validate_book.py`](../tools/validate_book.py) | 检查资料文件是否满足处理条件 | `fail`、`ok` |

<a id="part8"></a>
## 实验和文档


**`benchmarks/learner-v1/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`check.py`](../benchmarks/learner-v1/check.py) | 检查题册、情境和评分规则的对应 | `require`、`load` |
| [`followups.py`](../benchmarks/learner-v1/followups.py) | 汇总后续复测 | `read`、`require` |
| [`index.html`](../benchmarks/learner-v1/index.html) | 查看课程题册与情境 | — |
| [`outcomes.py`](../benchmarks/learner-v1/outcomes.py) | 核实历史批次的回答交付 | `context_report`、`timings` |
| [`results-123.html`](../benchmarks/learner-v1/results-123.html) | 筛选网页联测与早期操作记录 | — |
| [`results-124.html`](../benchmarks/learner-v1/results-124.html) | 按功能查看工程操作结果 | — |

**`benchmarks/learner-v1/run-123/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`index.html`](../benchmarks/learner-v1/run-123/index.html) | 按条件筛选整卷实测，离线比对原书 | — |
| [`verify.py`](../benchmarks/learner-v1/run-123/verify.py) | 逐轮对齐原问题并复算整卷指标 | `load`、`check` |

**`benchmarks/learner-v1/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`score.py`](../benchmarks/learner-v1/score.py) | 汇总分子分母、等待时间并判断各项标准 | `times`、`score` |

**`docs/architecture/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`index.html`](../docs/architecture/index.html) | 按技术模块展开问答运行机制 | — |

**`docs/usage/`**

| 文件 | 用途 | 可从这里读起 |
| --- | --- | --- |
| [`tour.html`](../docs/usage/tour.html) | 跟着实拍图学习操作 | — |

<a id="part9"></a>
## 后端检查


**`tests/`**

| 文件 | 用途 |
| --- | --- |
| [`test_adaptive_engine.py`](../tests/test_adaptive_engine.py) | 验证自适应补读与问答衔接 |
| [`test_annotations.py`](../tests/test_annotations.py) | 验证在原文旁保存校正标记，保留原识别内容 |
| [`test_answer_delivery.py`](../tests/test_answer_delivery.py) | 验证答案完整交付到用户 |
| [`test_attachment_engine.py`](../tests/test_attachment_engine.py) | 验证图片参与问答 |
| [`test_attachment_http.py`](../tests/test_attachment_http.py) | 验证图片上传与取回 |
| [`test_attachments.py`](../tests/test_attachments.py) | 验证保存、检查本轮图片 |
| [`test_book_runtime.py`](../tests/test_book_runtime.py) | 验证读取已登记的资料版本和索引 |
| [`test_bounded_reader.py`](../tests/test_bounded_reader.py) | 验证限制一次可以补读的内容 |
| [`test_cancel_http.py`](../tests/test_cancel_http.py) | 验证通过网页停止请求 |
| [`test_cancellation.py`](../tests/test_cancellation.py) | 验证记录停止请求及退出结果 |
| [`test_catalog_snapshot.py`](../tests/test_catalog_snapshot.py) | 验证留下本次任务选用的模型信息 |
| [`test_codex_completion.py`](../tests/test_codex_completion.py) | 验证在线任务完成 |
| [`test_codex_controls.py`](../tests/test_codex_controls.py) | 验证模型和推理选项 |
| [`test_codex_fallback.py`](../tests/test_codex_fallback.py) | 验证处理在线协助的备用路径 |
| [`test_compact_input.py`](../tests/test_compact_input.py) | 验证精简输入 |
| [`test_compact_review.py`](../tests/test_compact_review.py) | 验证精简复核内容 |
| [`test_conversation.py`](../tests/test_conversation.py) | 验证识别代词、追问和前后文关系 |
| [`test_conversation_focus.py`](../tests/test_conversation_focus.py) | 验证显式指定某一轮追问 |
| [`test_corpus_v2.py`](../tests/test_corpus_v2.py) | 验证把资料组织成段落、图表等内容块 |
| [`test_course_links.py`](../tests/test_course_links.py) | 验证课程资料链接 |
| [`test_degraded_answer.py`](../tests/test_degraded_answer.py) | 验证在线失败时组织待核的本机答复 |
| [`test_direct_subject.py`](../tests/test_direct_subject.py) | 验证识别本题对象 |
| [`test_direct_uploaded_images.py`](../tests/test_direct_uploaded_images.py) | 验证本轮上传图的直接使用 |
| [`test_document_converter.py`](../tests/test_document_converter.py) | 验证转换文档以便查看候选页 |
| [`test_document_ingestion.py`](../tests/test_document_ingestion.py) | 验证文档导入 |
| [`test_embedding_index.py`](../tests/test_embedding_index.py) | 验证构建或读取语义索引 |
| [`test_embeddings.py`](../tests/test_embeddings.py) | 验证将文字转换成向量 |
| [`test_engine.py`](../tests/test_engine.py) | 验证组织一次检索、回答和补查 |
| [`test_environment_audit.py`](../tests/test_environment_audit.py) | 验证核对当前依赖和版本 |
| [`test_environment_setup.py`](../tests/test_environment_setup.py) | 验证从锁定清单建立 Python 环境 |
| [`test_evidence.py`](../tests/test_evidence.py) | 验证整理可引用的原文和来源编号 |
| [`test_evidence_routes.py`](../tests/test_evidence_routes.py) | 验证证据分流 |
| [`test_followup_evidence.py`](../tests/test_followup_evidence.py) | 验证追问时沿用证据 |
| [`test_generation.py`](../tests/test_generation.py) | 验证向本机模型发起生成请求 |
| [`test_generation_residency.py`](../tests/test_generation_residency.py) | 验证本机模型驻留 |
| [`test_http_interrupt.py`](../tests/test_http_interrupt.py) | 验证网络中断 |
| [`test_indexing.py`](../tests/test_indexing.py) | 验证组织资料索引的生成 |
| [`test_ingestion.py`](../tests/test_ingestion.py) | 验证协调资料接收、解析、分块和入库 |
| [`test_learning_notes.py`](../tests/test_learning_notes.py) | 验证保存带来源的学习草稿 |
| [`test_legend_context.py`](../tests/test_legend_context.py) | 验证图例与附近文字 |
| [`test_lesson_balance.py`](../tests/test_lesson_balance.py) | 验证多份教材之间的取舍 |
| [`test_lesson_continuity.py`](../tests/test_lesson_continuity.py) | 验证学习任务的连续性 |
| [`test_lesson_givens.py`](../tests/test_lesson_givens.py) | 验证提取本题仍然有效的用户条件 |
| [`test_library_bootstrap.py`](../tests/test_library_bootstrap.py) | 验证初始化书库和资料目录 |
| [`test_library_http.py`](../tests/test_library_http.py) | 验证处理书库的网页请求 |
| [`test_library_runtime.py`](../tests/test_library_runtime.py) | 验证连接书库任务与问答服务 |
| [`test_library_selection.py`](../tests/test_library_selection.py) | 验证解释用户勾选的资料 |
| [`test_library_server.py`](../tests/test_library_server.py) | 验证书库服务入口 |
| [`test_library_store.py`](../tests/test_library_store.py) | 验证保存书目、版本和处理任务 |
| [`test_library_visibility.py`](../tests/test_library_visibility.py) | 验证判断资料是否应出现在列表 |
| [`test_linux_supervisor.py`](../tests/test_linux_supervisor.py) | 验证跟踪 Linux 子进程及退出 |
| [`test_local_answer.py`](../tests/test_local_answer.py) | 验证整理本地生成的内容与引用 |
| [`test_measurement_rules.py`](../tests/test_measurement_rules.py) | 验证评测计数规则 |
| [`test_model_setup.py`](../tests/test_model_setup.py) | 验证模型准备与校验 |
| [`test_native_csv.py`](../tests/test_native_csv.py) | 验证读取表头、行列与单元格 |
| [`test_native_document.py`](../tests/test_native_document.py) | 验证保留文档原始结构 |
| [`test_native_source_contract.py`](../tests/test_native_source_contract.py) | 验证原件来源规则 |
| [`test_navigation.py`](../tests/test_navigation.py) | 验证处理进一步定位资料的线索 |
| [`test_note_candidates.py`](../tests/test_note_candidates.py) | 验证筛选可推荐的复习记录 |
| [`test_note_recall_http.py`](../tests/test_note_recall_http.py) | 验证自动找回的网页请求 |
| [`test_note_reviews.py`](../tests/test_note_reviews.py) | 验证保存笔记纠错、暂停与恢复记录 |
| [`test_note_reviews_http.py`](../tests/test_note_reviews_http.py) | 验证笔记纠错接口 |
| [`test_note_search.py`](../tests/test_note_search.py) | 验证检索相近的学习笔记 |
| [`test_notes_dsl.py`](../tests/test_notes_dsl.py) | 验证工作流中的笔记信息 |
| [`test_notes_http.py`](../tests/test_notes_http.py) | 验证笔记接口 |
| [`test_pages.py`](../tests/test_pages.py) | 验证查找 PDF 页与图像资源 |
| [`test_personal_library.py`](../tests/test_personal_library.py) | 验证个人书库隔离 |
| [`test_picture_scope.py`](../tests/test_picture_scope.py) | 验证图片范围限制 |
| [`test_portable_codex.py`](../tests/test_portable_codex.py) | 验证独立 Codex 配置 |
| [`test_portable_dify.py`](../tests/test_portable_dify.py) | 验证独立 Dify 工作流配置 |
| [`test_practice_sources.py`](../tests/test_practice_sources.py) | 验证练习引用来源 |
| [`test_progress_http.py`](../tests/test_progress_http.py) | 验证查询当前进度的接口 |
| [`test_public_answer.py`](../tests/test_public_answer.py) | 验证组织公开资料的回答 |
| [`test_public_configuration.py`](../tests/test_public_configuration.py) | 验证对外配置样例 |
| [`test_public_references.py`](../tests/test_public_references.py) | 验证将公开来源编号绑定到返回的链接 |
| [`test_public_route.py`](../tests/test_public_route.py) | 验证公开查询分流 |
| [`test_public_transport.py`](../tests/test_public_transport.py) | 验证公开查询传输 |
| [`test_query_audit.py`](../tests/test_query_audit.py) | 验证记录实际查询路径供本机排查 |
| [`test_reasoning_routing.py`](../tests/test_reasoning_routing.py) | 验证判断推理任务如何分工 |
| [`test_recall_alignment.py`](../tests/test_recall_alignment.py) | 验证找回笔记与本题匹配 |
| [`test_recap_delivery.py`](../tests/test_recap_delivery.py) | 验证复习提要交付 |
| [`test_request_progress.py`](../tests/test_request_progress.py) | 验证传递当前任务阶段和临时状态 |
| [`test_rerank.py`](../tests/test_rerank.py) | 验证用重排模型比较段落与问题的相关性 |
| [`test_rescue.py`](../tests/test_rescue.py) | 验证处理材料不足时的补查 |
| [`test_rescue_engine.py`](../tests/test_rescue_engine.py) | 验证补查与主流程衔接 |
| [`test_retrieval.py`](../tests/test_retrieval.py) | 验证关键词和向量召回、合并与排序 |
| [`test_review_resolution.py`](../tests/test_review_resolution.py) | 验证复核结果处理 |
| [`test_runtime_process.py`](../tests/test_runtime_process.py) | 验证管理外部进程的运行与退出 |
| [`test_scientific_engine.py`](../tests/test_scientific_engine.py) | 验证科学核查与问答衔接 |
| [`test_scientific_review.py`](../tests/test_scientific_review.py) | 验证按条件展示可选的核对信息 |
| [`test_scoped_review_certificates.py`](../tests/test_scoped_review_certificates.py) | 验证复核范围的依据 |
| [`test_scoped_source_review.py`](../tests/test_scoped_source_review.py) | 验证复核来源范围 |
| [`test_second_source.py`](../tests/test_second_source.py) | 验证第二份来源 |
| [`test_server.py`](../tests/test_server.py) | 验证提供后台入口，交付答案、来源与笔记 |
| [`test_service_limits.py`](../tests/test_service_limits.py) | 验证说明当前服务的使用限制 |
| [`test_source_calculations.py`](../tests/test_source_calculations.py) | 验证检查数值、单位与计算条件 |
| [`test_source_navigation.py`](../tests/test_source_navigation.py) | 验证定位材料中的原始位置 |
| [`test_source_review_boundaries.py`](../tests/test_source_review_boundaries.py) | 验证复核证据边界 |
| [`test_source_transport.py`](../tests/test_source_transport.py) | 验证控制复核输入输出及传输范围 |
| [`test_structure.py`](../tests/test_structure.py) | 验证处理标题层次和材料结构 |
| [`test_study_task.py`](../tests/test_study_task.py) | 验证判断学习情境并选择教学指令 |
| [`test_supplement_engine.py`](../tests/test_supplement_engine.py) | 验证主流程补充材料 |
| [`test_supplements.py`](../tests/test_supplements.py) | 验证为回答查找补充内容 |
| [`test_temporary_documents.py`](../tests/test_temporary_documents.py) | 验证存放本场临时文档和关联范围 |
| [`test_temporary_http.py`](../tests/test_temporary_http.py) | 验证处理临时文件上传与取回 |
| [`test_temporary_scope.py`](../tests/test_temporary_scope.py) | 验证临时文档范围 |
| [`test_temporary_server.py`](../tests/test_temporary_server.py) | 验证临时服务 |
| [`test_temporary_transport.py`](../tests/test_temporary_transport.py) | 验证临时资料传输 |
| [`test_transport_diagnostics.py`](../tests/test_transport_diagnostics.py) | 验证调用异常诊断 |
| [`test_upstream.py`](../tests/test_upstream.py) | 验证审查上游依据的可用性与来源 |
| [`test_user_chatflow.py`](../tests/test_user_chatflow.py) | 验证用户侧工作流 |
| [`test_vision.py`](../tests/test_vision.py) | 验证组织图片和原页的视觉读取 |
| [`test_visual_continuity.py`](../tests/test_visual_continuity.py) | 验证连续图片提问 |

<a id="part10"></a>
## 前端检查


**`deploy/dify/frontend-overlay/web/app/components/base/chat/chat/__tests__/`**

| 文件 | 用途 |
| --- | --- |
| [`hooks.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/base/chat/chat/__tests__/hooks.spec.tsx) | 检查基础聊天 · 界面联动逻辑 |
| [`index.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/base/chat/chat/__tests__/index.spec.tsx) | 检查基础聊天 · 组件入口 |

**`deploy/dify/frontend-overlay/web/app/components/base/chat/chat/answer/__tests__/`**

| 文件 | 用途 |
| --- | --- |
| [`regenerate-availability.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/base/chat/chat/answer/__tests__/regenerate-availability.spec.tsx) | 检查回答区 · 重做按钮可用性 |

**`deploy/dify/frontend-overlay/web/app/components/base/chat/chat/chat-input-area/__tests__/`**

| 文件 | 用途 |
| --- | --- |
| [`hooks.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/base/chat/chat/chat-input-area/__tests__/hooks.spec.ts) | 检查输入区 · 界面联动逻辑 |
| [`index.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/base/chat/chat/chat-input-area/__tests__/index.spec.tsx) | 检查输入区 · 组件入口 |
| [`operation.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/base/chat/chat/chat-input-area/__tests__/operation.spec.tsx) | 检查输入区 · 操作按钮 |

**`deploy/dify/frontend-overlay/web/app/components/base/markdown/__tests__/`**

| 文件 | 用途 |
| --- | --- |
| [`streamdown-wrapper.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/base/markdown/__tests__/streamdown-wrapper.spec.tsx) | 检查排版与公式 · 流式回答的格式、公式和代码显示 |

**`deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/`**

| 文件 | 用途 |
| --- | --- |
| [`appearance.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/appearance.spec.tsx) | 检查显示与选择渐变主题 |
| [`attachment-routes.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/attachment-routes.spec.ts) | 检查图片上传接口 |
| [`attachments.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/attachments.spec.tsx) | 检查图片操作 |
| [`backend-url.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/backend-url.spec.ts) | 检查限定服务连接地址 |
| [`cancel-route.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/cancel-route.spec.ts) | 检查停止接口 |
| [`catalog-route.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/catalog-route.spec.ts) | 检查模型目录接口 |
| [`chat-page.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/chat-page.spec.tsx) | 检查聊天页 |
| [`chat-rendering.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/chat-rendering.spec.tsx) | 检查网页显示结果 |
| [`codex-controls.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/codex-controls.spec.tsx) | 检查回答设置、模型与思考强度 |
| [`codex-settings.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/codex-settings.spec.ts) | 检查保存回答选项 |
| [`composer-hint.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/composer-hint.spec.tsx) | 检查输入提示 |
| [`conversation-context.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/conversation-context.spec.ts) | 检查收集本场追问背景 |
| [`conversation-history-ui.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/conversation-history-ui.spec.tsx) | 检查过往对话界面 |
| [`conversation-history.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/conversation-history.spec.ts) | 检查查找与阅读对话 |
| [`conversation-send.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/conversation-send.spec.tsx) | 检查对话发送 |
| [`delivery-contract.json`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/delivery-contract.json) | 检查交付内容测试样例 |
| [`ingestion-summary.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/ingestion-summary.spec.tsx) | 检查导入状态概览 |
| [`learning-note-detail.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/learning-note-detail.spec.tsx) | 检查复习草稿和纠错 |
| [`learning-note-links.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/learning-note-links.spec.tsx) | 检查笔记链接 |
| [`learning-note-route.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/learning-note-route.spec.ts) | 检查笔记接口 |
| [`library-page.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/library-page.spec.tsx) | 检查资料页面 |
| [`library-routes.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/library-routes.spec.ts) | 检查书库接口 |
| [`note-review-routes.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/note-review-routes.spec.ts) | 检查笔记复核请求 |
| [`progress-route.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/progress-route.spec.ts) | 检查进度接口 |
| [`request-control.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/request-control.spec.ts) | 检查发送与停止控制 |
| [`request-progress-status.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/request-progress-status.spec.tsx) | 检查当前处理阶段的说明 |
| [`request-progress.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/request-progress.spec.ts) | 检查更新任务进度 |
| [`session-history-page.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/session-history-page.spec.tsx) | 检查过往对话页面 |
| [`status-route.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/status-route.spec.ts) | 检查服务状态接口 |
| [`temporary-document-routes.spec.ts`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/temporary-document-routes.spec.ts) | 检查临时文档接口 |
| [`temporary-documents.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/temporary-documents.spec.tsx) | 检查临时资料操作 |
| [`use-request-progress.spec.tsx`](../deploy/dify/frontend-overlay/web/app/components/localmm-chat/__tests__/use-request-progress.spec.tsx) | 检查轮询并恢复回答进度 |

<a id="part11"></a>
## 网页翻译


**`deploy/dify/frontend-overlay/web/i18n/ar-TN/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/ar-TN/share.json) | 提供 ar-TN 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/de-DE/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/de-DE/share.json) | 提供 de-DE 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/en-US/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/en-US/share.json) | 提供 en-US 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/es-ES/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/es-ES/share.json) | 提供 es-ES 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/fa-IR/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/fa-IR/share.json) | 提供 fa-IR 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/fr-FR/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/fr-FR/share.json) | 提供 fr-FR 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/hi-IN/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/hi-IN/share.json) | 提供 hi-IN 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/id-ID/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/id-ID/share.json) | 提供 id-ID 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/it-IT/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/it-IT/share.json) | 提供 it-IT 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/ja-JP/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/ja-JP/share.json) | 提供 ja-JP 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/ko-KR/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/ko-KR/share.json) | 提供 ko-KR 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/lo-LA/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/lo-LA/share.json) | 提供 lo-LA 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/nl-NL/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/nl-NL/share.json) | 提供 nl-NL 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/pl-PL/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/pl-PL/share.json) | 提供 pl-PL 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/pt-BR/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/pt-BR/share.json) | 提供 pt-BR 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/ro-RO/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/ro-RO/share.json) | 提供 ro-RO 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/ru-RU/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/ru-RU/share.json) | 提供 ru-RU 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/sl-SI/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/sl-SI/share.json) | 提供 sl-SI 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/th-TH/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/th-TH/share.json) | 提供 th-TH 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/tr-TR/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/tr-TR/share.json) | 提供 tr-TR 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/uk-UA/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/uk-UA/share.json) | 提供 uk-UA 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/vi-VN/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/vi-VN/share.json) | 提供 vi-VN 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/zh-Hans/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/zh-Hans/share.json) | 提供 zh-Hans 对应语言的界面文字 |

**`deploy/dify/frontend-overlay/web/i18n/zh-Hant/`**

| 文件 | 用途 |
| --- | --- |
| [`share.json`](../deploy/dify/frontend-overlay/web/i18n/zh-Hant/share.json) | 提供 zh-Hant 对应语言的界面文字 |
