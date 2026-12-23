# V4 本机功能验收 · 2026-12-12

> 本页是早期功能对照。后续工程改动与 27 项操作请查看 [124 版记录](../../benchmarks/learner-v1/ENGINEERING-124.md)。问答结果保留 123 版原始口径。

**2026 年 12 月 23 日更新**　[123 版单次评测](../../benchmarks/learner-v1/FINAL-123.md) · [27 项逐条检查](../../benchmarks/learner-v1/ENGINEERING-123.md)。本机候选和日常桌面分开。以下旧记录只适用于各自的版本，不能据此认定整版通过。

> 日常版本和研究候选分别记录。本页下表保留此前单项操作的条件。见[项目书对照](V4_REQUIREMENTS.md)。

本次覆盖带认证的 Dify 草稿应用及本地 Python 后端。当前桌面服务为后端 053，前端 006 已更新为六套渐变的聊天页。原教材和真实账号数据保存在资料所有者的机器上。下面的范围可用于解读演示、工程测试和回答质量。

| 用户要完成的事 | 实际验证 | 证据 |
| --- | --- | --- |
| 导入资料，回到原件 | 此前分别验证 PDF、Word、Markdown、表格导入和缺图阻断。本次用原创 PDF 经过真实 MinerU 和索引，认证问答后按公式链接下载，57,946 字节全部相同。 | [PDF 原页验收](../../benchmarks/release/pdf-cancellation/README.md) |
| 使用本地教材问答、连问 | 真实网页已分组试答，需逐项评阅。 | [学习评测](../../benchmarks/learner-v1/LOG.md) |
| 根据图像或公式作答 | 原页选择和图文结合需要分开核查。正文下标专项保留组件回放。 | [复核记录](../../benchmarks/learner-v1/JOINT.md) |
| 添加临时材料、选范围、停止任务 | 受账号及会话约束的临时材料可与已选教材联合检索。取消覆盖生成前、生成中和结束后。经核实的串行 Ollama 可取得退出确认，缺少该确认时锁住下一请求。 | [取消复核](../../benchmarks/release/pdf-cancellation/README.md) · [启动配置](../../deploy/dify/library-v4/README.md) |
| 查看历史与复习 | 两个账号验证只读历史、分页及所有者边界。合格的教材回答可保存为带来源的复习提要、下载、回查、纠错。生成式凝练曾丢失数值和条件，目前默认关闭。 | [历史验证](../../deploy/dify/session-history/README.md) · [两轮学习流程](../../benchmarks/experiments/CLEAN-20261112-001/README.md) |
| 从桌面进入聊天、切换外观 | 在 Windows 从 13 个停用组件恢复，约 55 秒到达网页就绪。四种浏览器验证六套渐变、刷新记忆及四种窗口宽度。 | [桌面与浏览器实测](../../benchmarks/release/desktop-acceptance/README.md) |
| 配置自己的系统 | 同机新建资料根、数据库和应用，验证独立端口、模型指纹、授权场景及离线和真实 CLI。Windows 全量回归与 Linux 进程监督分别执行。 | [独立部署记录](../../benchmarks/experiments/CLEAN-20261112-001/README.md) · [Windows 指南](../usage/WINDOWS_QUICKSTART.md) |

## 仍有明确边界的能力

- 科学回答、来源和延时按[九项标准](../../benchmarks/learner-v1/METRICS.md)分别记录。
- **正文公式。** 已在 053 修复两条实际答复中的下标。冻结的原答复经隔离 HTTP 及浏览器组件回放，静态和流式显示均保留单位、两处引文和数学下标。原页摘录继续可查。任意手写公式、复杂 OCR 公式的正确率尚无系统结论。
- **历史与记忆。** 已保存的问答可以回看。历史附件重新绑定、旧会话原地续聊、手动继续以及自动生成的凝练笔记仍属暂缓或实验项。
- 本阶段只验收本机现有环境。源码与许可见[分发说明](DISTRIBUTION.md)。

[可展开的系统机理图](../architecture/index.html) · [逐功能验收表](FEATURE_MATRIX.md) · [本机运行记录](../../benchmarks/release/README.md)
