# 第三方来源与分发范围

根目录的 [MIT 许可](../../LICENSE) 适用于项目自写代码、文档及自制样例。保留有上游版权或改编来源的文件应结合下表判断。

| 组件 | 本候选交付 | 归属 |
| --- | --- | --- |
| Dify | 前端覆盖、工作流、代理以及可选的会话只读 API 适配 | Dify 衍生部分保留[随附上游许可](../../deploy/dify/frontend-overlay/UPSTREAM_LICENSE)。Dify 许可对前端标识、版权信息和多租户服务有额外条款。 |
| Qwen 适配 | [嵌入适配](../../src/localmm_rag/embeddings.py)标明来自 Qwen3-VL-Embedding 的模型封装，[重排](../../src/localmm_rag/rerank.py)采用 Qwen3-Embedding 的问答打分模板 | 上游部分保留 [Apache 2.0](licenses/APACHE-2.0.txt)。嵌入适配是仓库中的实验接口，默认检索使用 BGE-M3。[Qwen 嵌入上游](https://github.com/QwenLM/Qwen3-VL-Embedding/tree/393e2978d27852b0d0230d6994f37f9c15bed73c) · [重排上游](https://github.com/QwenLM/Qwen3-Embedding) |
| Ollama 和三个本地模型 | 版本、镜像指纹、模型哈希及初始化脚本 | Ollama 镜像和模型由使用者从上游获取。 |
| MinerU、Pandoc、Gotenberg 与 Poppler | 安装指引及调用适配 | 解析器和转换依赖由使用者从上游获取。 |
| Codex | 可选接入代码 | 使用者自行安装并登录自己的账号。 |

发布范围以实际候选文件清单为准。 [Dify 上游许可](https://github.com/langgenius/dify/blob/main/LICENSE) · [Ollama](https://github.com/ollama/ollama) · [MinerU](https://github.com/opendatalab/MinerU)
