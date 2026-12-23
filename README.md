# LocalMM-RAG · 带着原文读书的 AI 学习助手

我读专业书时，最怕遇到两件事。一个是公式看懂了，换个条件就不会用。另一个是 AI 讲得很顺，我却找不到书里哪句话能证明它。

我用 AI 辅助编程（Vibe Coding），把**选资料、看图提问、追问、回查原文和下次复习**做进同一个网页。下面是能在我电脑上运行的 Windows 个人项目，展示 V4 的 124e 工程版本。可以先看实拍，读文档和示例不需要装模型。

**直接体验**　[跟着 13 张实拍学操作 →](https://aetheriuslumina.github.io/LocalMM-RAG/)　·　[查询 200 轮实验结果 →](https://aetheriuslumina.github.io/LocalMM-RAG/results/)

两个页面都能在浏览器里直接打开，无需下载或登录。可以翻看真实操作、筛选问题、查看答复和用时。想上传自己的教材并提问，请先看[运行准备](#setup)。

<a id="guide"></a>

## 阅读导航

| 本页目录 | 想了解什么 | 延伸阅读 |
| --- | --- | --- |
| [01　产品实拍](#demo) | 它能怎样帮我读书？作者做了什么？ | [给读者与招聘方的一页介绍](docs/PROJECT.md) |
| [02　使用教程](#walkthrough) | 怎么导入、追问、查原文和复习？ | [在线翻页](https://aetheriuslumina.github.io/LocalMM-RAG/) · [图文手册](docs/START_HERE.md) · [原创练习](examples/weather-station/README.md) |
| [03　实验结果](#results) | 答对多少？等多久？哪些题没答好？ | [逐轮查询](https://aetheriuslumina.github.io/LocalMM-RAG/results/) · [九维详表](benchmarks/learner-v1/FINAL-123.md) · [27 项操作](https://aetheriuslumina.github.io/LocalMM-RAG/checks/) |
| [04　运行机制](#flow) | 怎样找依据？Qwen 和 Codex 如何分工？ | [展开机制图](https://aetheriuslumina.github.io/LocalMM-RAG/workflow/) · [问答代码](src/localmm_rag/engine.py) · [教学指令](src/localmm_rag/skills/guide-textbook-study/SKILL.md) |
| [05　运行准备](#setup) | 需要准备什么？怎么启动？ | [Windows 搭建](docs/usage/WINDOWS_QUICKSTART.md) · [启动器](deploy/windows/launcher/README.md) |
| [06　开发环境](#stack) | 用了哪些模型和软件版本？ | [模型版本](deploy/windows/models.lock.json) · [依赖](requirements/README.md) · [修改示例](examples/first_change.py) |
| [07　开发经历](#journey) | 我怎样和 AI 一起试错？ | [开发手记](docs/JOURNEY.md) · [逐版记录](benchmarks/learner-v1/LOG.md) · [后续计划](docs/ROADMAP.md) |
| [08　仓库目录](#files) | 想改一个功能，应该找哪个文件？ | [函数关系](docs/DEVELOPMENT.md) · [逐文件说明](docs/FILES.md) |
| [09　开源范围](#scope) | 哪些内容可以拿来用？ | [分发说明](docs/release/DISTRIBUTION.md) · [许可](LICENSE) |

<a id="demo"></a>
## 01　产品实拍 · 一道题，看看它怎么陪你学

### 先算出差值，再回原文核对条件

我放入一份[自写的观测手册](examples/weather-station/field.md)，问“两站降水量为什么可以比较，差多少？” 回答给出 **7 − 4 = 3 毫米**。往下看，能核对两站是否用了同一时段，还能打开最初的文件。

[![实拍。左边勾选野外观测手册，右边是 Codex 完成的答复，下方依次有原文、公式和笔记](docs/usage/chat.png)](docs/usage/chat.png)

**读图方法**　跟着正文的 `[E1]` 找到同号原文。点“原始 MD”核对上传的文件。这里的 PDF 是由 Markdown 转换的候选页，图片还没有核验。页面也会告诉你本轮是谁完成的。

### 两份资料都提到同一件事，哪一份补充了细节？

这次再勾选[观测交接单](examples/weather-station/shift.md)。手册要求两站使用相同的五分钟时段，交接单还交代了仪器停机时怎么填表。看下图，两条依据分别来自两份文件。

[![实拍。深色主题下，两份资料同时勾选，网页分列交接单和手册的原文](docs/usage/compare.png)](docs/usage/compare.png)

这也是使用时值得养成的习惯。两份资料都被选中，仍可能漏掉一份的条件。遇到分歧，先核对各自的适用范围，再决定能否合并。

### 这次接着问，下次再回来

| 没听懂时，选中刚才那轮 | 学完后，检查复习笔记 |
| --- | --- |
| [![实拍。本场原话搜降水量，选为追问背景](docs/usage/follow.png)](docs/usage/follow.png) | [![实拍。复习提要、完整草稿、纠错说明和撤回按钮](docs/usage/note.png)](docs/usage/note.png) |
| 在“本场原话”里搜关键词，点“作为本轮追问背景”，再改一个条件提问。 | 点“查看 / 纠错”。可以下载、标错或撤回推荐，之后核实了还能恢复。 |

[为什么有的答案没有笔记？怎样在新对话找回？](docs/START_HERE.md#review) · [看图提问和切换六种渐变主题](docs/START_HERE.md#image)

<a id="walkthrough"></a>

## 02　使用教程 · 从导入资料到下次复习

[打开在线教程，逐步翻页 →](https://aetheriuslumina.github.io/LocalMM-RAG/)　也可以留在本页，点击下方小三角展开实拍和说明。

**第 01 步　找到资料入口**　点输入框左下角的加号，选“添加到知识库”。

![教程窗口实拍。点击输入框的加号，选择添加到知识库](docs/usage/guide-window.png)

<details>
<summary><strong>第 02–03 步　导入手册，决定是否允许在线回答</strong></summary>

选 [field.md](examples/weather-station/field.md)，把资料名称填成“野外观测手册”，点“长期入库”。左栏能勾选这份资料，才表示可以提问。如果还没出现，先打开左下角的“导入任务”。

![填写资料名称和长期入库按钮](docs/usage/import.png)

点输入框右下的“回答设置”。勾选“仅本地回答”时，程序不请 Codex 作答。想做同样的协同示范，先配置自己的服务，使用上述可分享的原创文件。

<img src="docs/usage/settings.png" alt="在本机回答和允许协同之间选择" width="430">

</details>

<details>
<summary><strong>第 04–07 步　发出第一问，指定追问背景，再对照两份资料</strong></summary>

问“两个站为什么能比，差多少？” 先看 `[E1]`，点“原始 MD”回到手册。如果只想把一个条件改掉，在“本场原话”选中这一轮，点“作为本轮追问背景”，再问“一个站多记了五分钟呢？”

再把 [shift.md](examples/weather-station/shift.md) 取名为“观测交接单”入库。像下图一样勾选两份资料。问“仪器停机后两栏怎么填？”。检查答复下方有没有两份原文。上方[完整问答](#demo)展示了这一过程。

<img src="docs/usage/scope.png" width="320" alt="两份资料同时勾选">

</details>

<details>
<summary><strong>第 08–09 步　把错答暂停推荐，新开对话再找笔记</strong></summary>

在有笔记的回答下面点“查看 / 纠错”。写明原因后可暂停推荐，原稿仍保留。核对过后可以恢复。新开对话，选回同一份手册，换个问法找上次的记录。下图同一天就找到了卡片，正文仍然提醒要查原始记录。

![新会话中找回之前的学习卡片](docs/usage/recall.png)

</details>

<details>
<summary><strong>第 10–12 步　临时文件、图片和窄屏怎么用</strong></summary>

加号 → “本场附加文档”，放入 [fixture.md](examples/weather-station/fixture.md)。这份设备演练只供当前对话使用。想看一张图，另开对话选“添加图片”，使用 [observation.png](examples/weather-station/observation.png)。

![本场文档出现在输入框底部](docs/usage/temporary.png)

左图展示窄屏输入。右图来自另一次操作，清空文字、只发图片，看本机模型能读出什么。这张图用了十分钟，前面的手册用了五分钟，不能混用条件。

| 窄屏选择图片 | 仅本地读图 |
| --- | --- |
| <img src="docs/usage/compact.png" width="210" alt="窄屏选择图片"> | ![本机读取图片后给出的待核草稿](docs/usage/image.png) |

</details>

<details>
<summary><strong>第 13 步　换一种适合阅读的渐变配色</strong></summary>

点右上角“外观”。六套主题各自带有文字颜色，浏览器会记住选择。

<img src="docs/usage/palette.png" width="450" alt="六套渐变配色">

</details>

<a id="results"></a>

## 03　实验结果 · 答得准吗，要等多久？

[在线查询 200 轮答复和耗时 →](https://aetheriuslumina.github.io/LocalMM-RAG/results/)　选择“只看未完整答对”，就能逐条查看 11 轮失误。

[实验教材与附件](benchmarks/learner-v1/run-123/README.md) · [题目设计](benchmarks/learner-v1/README.md) · [全部原问与每轮选书](benchmarks/learner-v1/run-123/results.md#全部原问) · [11 轮失误](benchmarks/learner-v1/run-123/results.md#先看-11-轮没有完整答对的地方) · [复算程序](benchmarks/learner-v1/run-123/verify.py)

| 学生最后拿到的回答 | 一组五轮都答对 | 平均等待 | 九成请求用时不超过 |
| :---: | :---: | :---: | :---: |
| **189 / 200 完整正确** | **32 / 40 组** | **31.05 秒** | **50.33 秒** |

这是 123 版在两本天气学教材上的一次正式网页联测，按开发者初审统计。124e 用于上方实拍，工程修复后没有重跑整卷。**九个维度仍有未达标项**，成绩不能直接推算到新教材或其他机器。

<details>
<summary><strong>展开九个维度，查看每项的样本和结果</strong></summary>

| 检查什么 | 这次得到的结果 |
| --- | --- |
| 读图、表格与公式 | 52 轮中，156 个要素读对 143 个，91.7%。部分答案可从邻文获得。 |
| 找原文 | 预选 20 轮有 18 轮在前五段找到指定页，必要证据覆盖 77/84。 |
| 引用有用吗 | 抽查 208 条引用，205 条能支持对应表述。关键结论有依据 127/130。 |
| 回答是否完整 | 189/200，94.5%。11 轮仍有错误或缺失。 |
| 识别错误和缺失条件 | 34/35 次能适当澄清或拒答，41/42 次纠正错误前提。 |
| 追问与教学 | 151/160 次追问衔接正确，71/75 次给出可操作指导，13 次提示均未提前泄题。 |
| Qwen 与 Codex 分工 | 110 轮可比较前后稿，68 个明确错误纠正 65 个，26 个原本正确的回答未被改错。另有 2/70 个明确错误没有进入复核。 |
| 找回笔记 | 模拟换场复习 4 次，4 次都在前三条找到原卡。其中一轮正文仍未用到原错因。 |
| 速度与交付 | 全部 200 轮平均 31.046 秒，最慢 104.053 秒。有一轮在线已生成，网页却只交付了提示。 |

14 个重点综合任务中，8 个完整，43 个检查点覆盖 35 个。即使同时引用两份资料，仍会漏条件。

</details>

<details>
<summary><strong>展开耗时比较，看看时间花在哪里</strong></summary>

| 实际路径 | 样本 | 平均 | 九成用时不超过 |
| --- | ---: | ---: | ---: |
| 有在线调用 | 143 轮 | 40.462 秒 | 55.347 秒 |
| 无在线调用 | 57 轮 | 7.424 秒 | 14.480 秒 |
| 检索全程 | 194 轮 | 2.571 秒 | 3.366 秒 |
| 其中重排 | 194 轮 | 1.952 秒 | 2.997 秒 |
| 本机生成 | 156 轮 | 5.535 秒 | 8.971 秒 |
| 在线调用本身 | 143 轮 | 27.764 秒 | 37.566 秒 |

两条路径处理的问题难度不同。各步骤还可能重叠，不能直接相加或据此声称提速。

</details>

<details>
<summary><strong>展开实验窗口，看看 11 轮失误出在哪里</strong></summary>

这里把范围缩到同一组里没答完整的两轮。学生想知道怎样标线，第一轮只得到澄清提示，第二轮又混淆了图中符号。图中统计只对应这两轮。

![实测结果页按 W04 筛选，展示学生原问、实际交付文字和分项记录](benchmarks/learner-v1/run-123/preview.png)

| 没答完整的轮次 | 学习者遇到的困难 |
| --- | --- |
| W01-3、W35-5、W38-3、W38-4 | 换了条件后，之前说好的比较基准或已知信息丢了。 |
| W04-3、W04-4、W32-3 | 没能说清图例、位置和栏目的关系。 |
| W22-1、W22-5、W40-5 | 找到了笔记却没有解释当时的错因，或漏掉新的改判结果。 |
| W07-5 | 公式在交付时出错，网页没显示生成的答案。 |

</details>

[核对全部原问与逐轮结果](benchmarks/learner-v1/run-123/results.md) · [查看评分方法](benchmarks/learner-v1/METRICS.md) · [后续工程检查](benchmarks/learner-v1/ENGINEERING-124.md)

<a id="flow"></a>
## 04　运行机制 · 从输入问题到生成答案

[在线展开各个模块 →](https://aetheriuslumina.github.io/LocalMM-RAG/workflow/) · [网页源码](deploy/dify/frontend-overlay/web/app/components/localmm-chat) · [Dify 工作流](deploy/dify/library-v4/chatflow-8770.yml)

1. **把资料变成能找回的段落。** PDF 解析保留页序。Word 和 Markdown 保留结构和原件，另做候选页。表格和图片有自己的读取方式。
2. **用两种方法找依据。** BM25 找原词，BGE-M3 找意思相近的段落。合并后用 Qwen3-Reranker 重新排序。对照多份资料时，为不同来源留位置。
3. **决定谁来回答。** Dify 把问题、所选范围和附件交给后端。本地 Qwen3.5-9B 可先答。程序依据证据、条件和计算风险决定是否请求协助。已获允许时，Codex 可根据本题和有关原文定稿，程序把对应出处放在后面。缺依据时仍需核实。
4. **把这次学习接到下一次。** 当前对话用于追问。符合条件的笔记保留解释与来源，后续可找回。旧笔记只作线索，结论还要回教材查。

[![横向分层技术架构图，沿箭头阅读资料进入、证据筛选、回答分工和复习](docs/architecture/runtime.svg)](docs/architecture/runtime.svg)

[放大矢量图](docs/architecture/runtime.svg) · [早期横版设计](docs/architecture/workflow.svg) · [最初的构想](docs/architecture/overview.png)

<a id="setup"></a>

## 05　运行准备 · 我能用自己的电脑跑吗？

- **只想浏览**　[在线教程](https://aetheriuslumina.github.io/LocalMM-RAG/)和[实验结果](https://aetheriuslumina.github.io/LocalMM-RAG/results/)均可直接使用。需要离线阅读时，点仓库顶部 **Code → Download ZIP**，解压后打开 `docs/usage/tour.html` 或 `benchmarks/learner-v1/run-123/index.html`。

- **想先体验一个步骤**　有 Python 3.10 即可从项目根运行 `python -I -B -X utf8 examples/first_change.py`，观察同一句话改成“只要提示”后，程序怎样改变教学指令。这个例子不会调用模型。
- **想用完整网页**　需要自己准备 Dify、Docker、模型和文档解析工具。[按顺序准备环境](docs/usage/WINDOWS_QUICKSTART.md)。配好后可双击桌面图标或按 **Ctrl + Alt + F10**。我在现有电脑上验证过，没有验证另一台空白电脑从头安装。
- **资料含隐私**　先点输入框右下角，勾选“仅本地回答”。对于敏感资料，后端也应关闭在线能力。在线文字协作会使用相关摘录，在线视觉还可能传送图像。[各模式的资料边界](docs/START_HERE.md#privacy)

<a id="stack"></a>

## 06　技术栈与开发环境

验证环境使用 Windows x64、PowerShell 7 和 Docker Desktop 的 Linux 容器。本地推理使用支持 CUDA 的环境。网页基于 Dify 源码和固定依赖构建。复现时使用自己的服务地址、目录与账号，以下记录软件版本，不限定电脑型号。

| 位置 | 用到的技术 | 学习时能看到的效果 |
| --- | --- | --- |
| 浏览器 | Node.js 24.20.0、pnpm 12.3.4、TypeScript、React、Next.js 16.3.4、KaTeX、Dify Web 1.17.1 基础镜像 | 在同一页选资料、上传、追问和看公式，窄屏也能用 |
| 工作流与服务 | Dify Chatflow、CPython 3.10.19、SQLite、PyTorch 2.9.1+cu128、Transformers 5.1.0 | 把本题送到本机服务，跟踪进度、取消任务，区分个人资料和临时文件 |
| 读文件 | MinerU 4.0.10、Pandoc 3.13、Gotenberg 8.39.0、Poppler | 保存段落、表格、公式和文件页序，给出可点开的原件 |
| 找原文 | jieba 0.42.1、rank-bm25 0.2.2、BGE-M3 567M FP16、Qwen3-Reranker-0.6B | 同时找关键词和近义内容，再从多份资料里选出更相关的段落 |
| 问答与复核 | Ollama 0.40.2、Qwen3.5-9B、可选的 WSL Codex CLI 0.160.1 | 可以只在本机答题，也可以让 Codex 在需要时接手 |
| 日常启动 | Windows、PowerShell、Docker Desktop | 检查依赖和服务，准备好后打开浏览器 |

[Python 包版本](requirements/README.md) · [本机模型标识](deploy/windows/models.lock.json) · [重排模型版本](src/localmm_rag/model_integrity.py) · [前端构建版本](deploy/dify/frontend-overlay/README.md) · [在线协作配置](deploy/dify/library-v4/README.md)

<a id="journey"></a>

## 07　开发经历 · 我和 AI 怎样一起改这个产品

起初我想少翻几次书。后来我发现，两本书都讲同一个概念时，一本给了定义，另一本的图里还藏着适用条件。只看回答是否流畅，很容易漏掉这些细节。

我把验收方式改成连续追问。每轮都看学生在网页上实际收到了什么，能否点回原文，换个条件后还能不能接着答。这个过程里，AI 帮我写代码和排查问题，我负责提出学习场景、判断哪些改动可以迁移到其他教材，并保留失败记录。

[从第一版读到 V4](docs/JOURNEY.md) · [逐版试错记录](benchmarks/learner-v1/LOG.md) · [还要改什么](docs/ROADMAP.md)

<a id="files"></a>

## 08　仓库目录 · 从功能找到代码

```text
LocalMM-RAG/
├── README.md                         九节导航、使用演示和实测结果
├── docs/
│   ├── PROJECT.md                    产品、个人贡献和已知局限
│   ├── START_HERE.md                 图文操作手册
│   ├── usage/                        网页实拍、看图导览、Windows 自建
│   ├── architecture/                 运行机制网页与可编辑矢量图
│   ├── DEVELOPMENT.md · FILES.md     函数调用顺序、每个代码文件的用途
│   ├── JOURNEY.md · ROADMAP.md       开发经历与下一步
│   └── release/                      功能对照、开源范围与第三方许可
├── examples/                         免模型练习和 weather-station 原创样例
├── src/localmm_rag/                  问答服务、资料、记忆及 skills 教学指令
├── deploy/
│   ├── dify/
│   │   ├── frontend-overlay/         基于 Dify 改造的网页和网页测试
│   │   ├── library-v4/               工作流、后端入口、网络配置
│   │   └── session-history/          使用当前账号回看历史
│   └── windows/                      模型准备、launcher 快捷启动
├── requirements/                     版本表、依赖锁定文件
├── tools/                            资料检查、账号配对
│   ├── adapters/ · providers/         连接本机解析器
│   ├── offline/                       独立分批解析、分块、检索对比
│   ├── browser/                       真实网页检查
│   └── release/ · tests/              公开文件核验、网页生成和辅助测试
├── tests/                            后端功能与错误处理检查
├── benchmarks/
│   ├── learner-v1/                   教学题库、指标、工程结果和开发过程
│   │   └── run-123/                  整卷原问、逐轮结果、离线核验
│   ├── release/                      早期界面和取消任务记录
│   └── experiments/                  独立环境复现记录
├── .github/workflows/                自动检查与展示页发布
├── .gitattributes · .gitignore       文本格式与本机文件排除规则
└── LICENSE                           自写部分的许可
```

[按文件查用途和入口函数](docs/FILES.md) · [查看全部路径](tools/release/RELEASE_FILES.txt)

<a id="scope"></a>

## 09　开源范围与许可

[后端与算法](src/localmm_rag) · [前端及部署](deploy/dify) · [模型准备与快捷键](deploy/windows) · [依赖清单](requirements) · [离线资料工具](tools/offline/README.md) · [网页检查](tools/browser/README.md) · [工程测试](tests/README.md) · [实验总目录](benchmarks/README.md) · [开源文件清单](tools/release/RELEASE_FILES.txt)

这里保留我的实现、AI 协作过程总结、可复用样例和脱敏记录。模型权重由使用者自行取得。教材原件、私人对话、个人笔记、凭据和运行日志留在本机。自写部分采用 [MIT](LICENSE)，Dify 衍生文件等遵守[各自许可](docs/release/THIRD_PARTY.md)。[完整分发范围与检查方法](docs/release/DISTRIBUTION.md)

[返回阅读导航 ↑](#guide)
