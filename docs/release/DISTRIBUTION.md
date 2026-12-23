# LocalMM-RAG 公开源码与分发范围

**本地整理范围**　仅从审过的清单建立新目录。生成的文件清单用于复核，不携带本机 Git 历史。公开说明与汇总放在 [独立记录目录](../../benchmarks/README.md)。[GitHub 主页](https://github.com/AetheriusLumina/LocalMM-RAG)只包含审核清单中的项目文件。

仓库按源码、安装、使用、开发和实验五类整理。历史研究档案另存于作者的私有目录。交付前按清单导出一份独立副本。导出目录根部的 `RELEASE_MANIFEST.json` 列出每一份文件的路径、字节数与 SHA256。

| 范围 | 包含内容 | 使用方式 |
| --- | --- | --- |
| 自有项目的公开内容 | Python 业务后端、资料解析适配、检索与重排编排、学习笔记、工具与测试、自写部署指南、自制样例、逐轮成绩与已遮挡原文的答复 | 按文件清单导出，项目自写部分采用 MIT。 |
| Dify 适配 | 工作流、Compose 配置、前端覆盖，以及可选的历史只读适配 | Dify 衍生文件保留上游版权与许可。覆盖目录随附原许可。 |
| 使用者自行取得 | Dify、Ollama、MinerU、转换器、WSL Codex、BGE-M3、Qwen 重排与生成模型 | 候选提供配置、校验和安装入口。权重、镜像、依赖安装包与账号分别从原来源取得。 |
| 本地保留 | 教材原件、解析页图、向量/BM25 索引、会话、笔记、含私人资料的截图、测试账户、未脱敏模型输出、日志、运行数据、依赖缓存和完整实验档案 | 这些材料位于开发和实验目录。清单收录实测教材的文件信息与核验截图、自制练习、界面实拍、机制图、启动器图标和经处理的正式卷记录。 |

Windows 日常启动器收录通用 PowerShell 脚本、配置样例和脱敏实测摘要。桌面快捷方式、本机运行配置和启动日志留在各自的电脑上。[启动器说明](../../deploy/windows/launcher/README.md)

项目自写的代码、文档及自制样例采用 [MIT 许可](../../LICENSE)。Dify 衍生文件和 Qwen 适配中来自上游的部分适用各自的条款；模型和工具由使用者另行下载。[第三方来源与许可范围](THIRD_PARTY.md)

## 哪些代码应该保留

[代码文件索引](../FILES.md)覆盖当前网页、模型接入、检索算法、教学指令、前后端测试和部署工具。外部模型的权重不随库分发，加载模型、校验版本、构建索引及调用模型的代码均在项目里。Dify 使用固定上游版本加本项目的覆盖文件。

- [离线工具](../../tools/offline/README.md)保留从分批导入到关键词与语义比较的独立方法。旧版工作流只供对照。
- [整卷记录](../../benchmarks/learner-v1/run-123/README.md)按实验可见范围提供个人电脑上的真实结果。开放原问、分数和核验数据。原始题图、内部评分判据、保留题、个人账户文件和机器日志不进包。
- [实拍教程](../START_HERE.md)展示 124e 新页面。早期界面在历史记录中按原版本保留，用来说明功能演进。
- 略去生成已收录内容的一次性脚本、开发机专用桥接服务和重复构建目录。没有把失效的题册、定向补丁或所有历史版本堆进主程序。命令示例使用独立示范目录。

## 在线展示了哪些文件

[使用教程](https://aetheriuslumina.github.io/LocalMM-RAG/)和[实验查询](https://aetheriuslumina.github.io/LocalMM-RAG/results/)可直接浏览。GitHub Pages 仅接收六个静态页面、十三张操作截图和两张矢量图。问答服务、模型和用户资料均不在站点运行。筛选和文件比对在浏览器内完成。

[发布流程](../../.github/workflows/pages.yml)先核对公开清单，再运行[网页生成工具](../../tools/release/build_pages.py)。在仓库根目录执行 `python -I -B tools/release/build_pages.py ../localmm-preview`，可在一个新目录中生成同样的网页。打开其中的 `index.html` 查看。在线展示复用离线页的数据，源码与文档链接指向 GitHub。

## 如何复核交付物

在开发仓库执行以下命令，用新目录承接交付。复核命令从开发仓库读取已审清单，逐文件与候选目录比较，也会检查多余文件及清单内容。

```powershell
python -I -B tools/release/build_candidate.py --output ..\LocalMM-RAG-preview
python -I -B tools/release/build_candidate.py --verify ..\LocalMM-RAG-preview
```

工程测试在候选的独立副本运行，测试生成的缓存和夹具保留在试验区。Windows 建议使用较短的资料根，例如 `C:\LocalMM\data`。 [安装指南](../usage/WINDOWS_QUICKSTART.md) · [测试说明](../../tests/README.md)

仓库首页保留产品用途、截图、复现入口和实测局限，安装细节及函数说明按读者分开。文档之间使用仓库内的相对链接，下载后仍能找到对应文件。[GitHub 的 README 编写说明](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-readmes) · [GitHub 仓库维护建议](https://docs.github.com/en/repositories/creating-and-managing-repositories/best-practices-for-repositories)
