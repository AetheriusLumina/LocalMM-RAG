# 早期离线资料工具

记录从一份 PDF 走到双路检索的过程，保留可单独复用的算法与命令。**当前网页无需运行这些脚本。** 网页的检索与导入逻辑见 [retrieval.py](../../src/localmm_rag/retrieval.py) 和 [ingestion.py](../../src/localmm_rag/ingestion.py)。

| 想单独研究什么 | 建议顺序 |
| --- | --- |
| 单本与长文档 | [单文件导入](ingest_book.py) 或 [分批导入](ingest_book_batched.py)。[自动分批](run_batched_ingestion_auto.py) 调用后者。 |
| 跨页衔接 | [检查重叠页](validate_overlap_batching.py) 后阅读[合并实现](merge_batched_mineru.py)。 |
| 从段落到索引 | [切分段落](build_chunks.py)，分别研究 [BM25](bm25_retrieval.py) 和 [向量构建](build_dense_index.py)。 |
| 比较排序方法 | [检索对比](evaluate_hybrid_retrieval.py) 使用自己的问题和相关段落编号，比较关键词、向量与按名次融合。V4 常规主路另有模型重排。 |

使用项目 Python 环境，从仓库根执行 `python -B tools/offline/ingest_book.py --help` 查看必填项。其余入口同样支持 `--help`。请在仓库外使用独立数据目录，不指向在用书库。已去掉原机目录、特定书名和固定题数，复用上层目录里的解析工具。这一组只核对自建入口和参数读取，没有重跑早期整书实验。
