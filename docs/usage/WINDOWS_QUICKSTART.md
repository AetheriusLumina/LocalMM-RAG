# LocalMM-RAG V4 Windows 自建指南

**个人电脑使用。** 124 版在现有 Windows 电脑上验证。每个私人资料目录只允许一个已配对的 Dify 账号。已有服务请先看[日常使用](../START_HERE.md)。

[只看实拍](../START_HERE.md) · [只试教学代码](../DEVELOPMENT.md) · [首页](../../README.md)

**顺序**　先准备 Python、模型与解析服务。再构建网页、登录 Dify、导入工作流、配对账号。最后启动后端，接通聊天页，装快捷方式。下列例子使用 PowerShell 7，均从解压后的仓库根目录开始。

当前验证目标为 Windows x64、Docker Desktop 的 Linux 容器和 NVIDIA GPU，以及 64 位 Python 3.10。首次准备需要下载项目依赖和模型，三个主模型约 9 GB，Docker 镜像、解析器和缓存另计。

1. **准备独立 Python 环境。** 在仓库根用自己的 64 位 Python 3.10 执行下列命令。路径示例可替换。

   ```powershell
   python -I -B .\src\localmm_rag\environment_setup.py --env C:\LocalMM\venv --cache C:\LocalMM\python-cache
   ```

2. **准备模型服务。** 第一条命令显示将使用的路径、端口和版本。第二条命令启动独立 Ollama 服务，按需下载并校验模型。运行前请先启动 Docker Desktop。

   ```powershell
   python -I -B .\deploy\windows\prepare_models.py --data-root C:\LocalMM\data
   python -I -B .\deploy\windows\prepare_models.py --data-root C:\LocalMM\data --start --fetch-missing
   ```

   默认嵌入和生成端口分别是 12435、12436。模型位于数据根的 `models` 子目录。已下载且通过校验的模型会被复用。已有自己的端点时可用 `--verify-running`，配合 `--embedding-port`、`--generation-port` 和 `--reranker-path`。模型版本见 [锁文件](../../deploy/windows/models.lock.json) 和 [精排校验源](../../src/localmm_rag/model_integrity.py)。上游标签变化时，校验会要求恢复已验证的模型副本。 [Ollama Docker 文档](https://docs.ollama.com/docker) · [精排模型官方版本](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B/tree/e61197ed45024b0ed8a2d74b80b4d909f1255473)

3. **准备文档解析。** 自制样例是 Markdown，这条路线同时准备 MinerU API 和 Word/Markdown 转换工具。如果已有兼容的解析容器，可以沿用其实际名称。新建时，把上游源码和下载放在自己的工具目录。

   ```powershell
   $toolRoot = 'C:\LocalMM\tools'
   New-Item -ItemType Directory -Path $toolRoot -Force | Out-Null
   $mineruSource = Join-Path $toolRoot 'mineru-4.0.10'
   git clone --depth 1 --branch mineru-4.0.10-released https://github.com/opendatalab/MinerU.git $mineruSource
   $dockerfile = Join-Path $mineruSource 'docker/global/Dockerfile'
   $recipe = Get-Content -LiteralPath $dockerfile -Raw
   $range = 'mineru[torch]>=4.0,<5'
   if (-not $recipe.Contains($range)) { throw 'MinerU build recipe differs from the pinned source' }
   $pinnedRecipe = Join-Path $toolRoot 'Dockerfile.mineru-4.0.10'
   $recipe.Replace($range, 'mineru[torch]==4.0.10') | Set-Content -LiteralPath $pinnedRecipe -Encoding utf8
   docker build -f $pinnedRecipe -t localmm-v4/mineru:4.0.10 $mineruSource
   docker run -d --name localmm-v4-parser --gpus all -p 127.0.0.1:8000:8000 localmm-v4/mineru:4.0.10 mineru-kit api-server --host 0.0.0.0 --port 8000 --tier standard
   Invoke-RestMethod http://127.0.0.1:8000/v1/health
   docker exec localmm-v4-parser python3 -c "import PIL, pypdf"
   ```

   继续准备固定版本的 Pandoc 和 Gotenberg。只从压缩包提取后端用到的 Linux 可执行文件。 [MinerU 上游构建配方](https://github.com/opendatalab/MinerU/blob/mineru-4.0.10-released/docker/global/Dockerfile) · [MinerU API](https://opendatalab.github.io/MinerU/usage/cli_tools/)

   ```powershell
   $bundle = Join-Path $toolRoot 'pandoc-3.13-linux-amd64.tar.gz'
   Invoke-WebRequest 'https://github.com/jgm/pandoc/releases/download/3.13/pandoc-3.13-linux-amd64.tar.gz' -OutFile $bundle
   if ((Get-FileHash -LiteralPath $bundle -Algorithm SHA256).Hash.ToLowerInvariant() -ne '38aa33b325a2bc96a4c39409631212db55702f564250bcdbead180b3bf646389') {
     throw 'Pandoc archive hash differs'
   }
   tar -xzf $bundle -C $toolRoot pandoc-3.13/bin/pandoc
   docker pull gotenberg/gotenberg@sha256:4c0eb92ef22e5d5fb0a49eac924b63d85d0b0334ea3365a1f5ca428f367b3054
   ```

   如果只导入 PDF，可以单独运行本机 MinerU V1 API。使用下方示例时保留转换参数。 [Pandoc 3.13](https://github.com/jgm/pandoc/releases/tag/3.13) · [Gotenberg 8.39.0](https://github.com/gotenberg/gotenberg/releases/tag/v8.39.0)

## 4　先让本机 Dify 能登录

首次搭建需要一份自己的 Dify 1.17.1 环境。如果已有可登录的隔离实例，继续使用自己的目录。否则在仓库根的 PowerShell 7 中准备独立副本。先完成[前端源码构建](../../deploy/dify/frontend-overlay/README.md)中的构建命令，得到 `localmm/dify-web:local` 和上游源码目录。构建指南结尾的接入操作留到第 6 步。

```powershell
$repo = (Get-Location).Path
$dockerDir = 'C:\LocalMM\frontend-build\dify\docker'
$overlay = Join-Path $repo 'deploy\dify\library-v4'
$webOrigin = 'http://127.0.0.1'
$envFile = Join-Path $dockerDir '.env'
if (-not (Test-Path -LiteralPath $envFile)) {
  Copy-Item -LiteralPath (Join-Path $dockerDir '.env.example') -Destination $envFile
}
```

在你自己的 `.env` 里设置密码、密钥和仅本机的入口。不要上传这个文件。已有 Dify 请将 `$dockerDir` 设为自己的 Compose 目录，保留原来的项目名和启动参数。新建实例先按[固定版本的部署说明](https://github.com/langgenius/dify/tree/1.17.1/docker)初始化。先检查本地端口映射，不要覆盖现有服务。下列命令仅示范独立的标准目录。

```powershell
Push-Location $dockerDir
try {
  docker compose -f docker-compose.yaml config --quiet
  if ($LASTEXITCODE) { throw '请检查本机 Dify 的 .env 和 Compose 配置' }
  docker compose -f docker-compose.yaml up -d
} finally { Pop-Location }
```

在浏览器打开 `http://127.0.0.1`，首次使用先在本机创建管理员并登录。在工作室中选择导入 DSL 文件，选本项目 [chatflow-8770.yml](../../deploy/dify/library-v4/chatflow-8770.yml)。打开导入的应用，记下浏览器地址中 `/app/` 后面的应用标识。保存草稿即可。后端还未启动，这一步无需试答。

| 要找的值 | 在哪里看 | 用来干什么 |
| --- | --- | --- |
| 应用 ID | 导入后的应用地址 | 告诉网页要运行哪个工作流 |
| 账号 ID | 当前登录账号的 profile 响应 | 指定哪位用户能读写本机资料 |
| 聊天入口 | 登录时浏览器的协议、主机和端口 | 保证网页请求来自同一个入口，不能带路径 |

### 配对本机资料目录

先在本机 Dify 登录自己的账号。打开浏览器开发者工具，在“网络”里刷新并选中 `/console/api/account/profile`，只取响应里的账号 `id`。不要复制 Cookie、口令或整段响应。这个值和应用 ID 用途不同。

在项目根目录的 PowerShell 里，用你的账号 ID 和私人数据目录替换示例值，执行一次。

```powershell
python -I -B .\tools\pair_operator.py C:\LocalMM\data "替换为本机 Dify 账号 ID"
$env:LOCALMM_OPERATOR_FILE = "C:/LocalMM/data/operator.json"
```

将相同的 `LOCALMM_OPERATOR_FILE` 配置在启动 Dify 的终端或私有环境配置里。网页服务只读挂载这一份文件。数据目录与源码分开，限制为本机本人可读，文件不可上传。已配对的目录直接复用，脚本会拒绝覆盖。遇到 403，先核对登录账号、后端数据目录和 Web 容器挂载是否对应。启用历史还需加载[历史服务](../../deploy/dify/session-history/README.md)。旧版直连服务请勿对外开放。

## 5　启动后端

如使用第 2 步的默认端口，运行以下命令。

   ```powershell
   & .\deploy\dify\library-v4\start-backend.ps1 `
     -ProjectPython C:\LocalMM\venv\Scripts\python.exe `
     -DataRoot C:\LocalMM\data `
     -RerankerPath C:\LocalMM\data\models\reranker\e61197ed45024b0ed8a2d74b80b4d909f1255473 `
     -EmbeddingApi http://127.0.0.1:12435 -GenerationApi http://127.0.0.1:12436 `
     -PandocRoot C:\LocalMM\tools\pandoc-3.13 -MineruAnalysisContainer localmm-v4-parser -LocalImageReading -StudyBookmarks
   ```

   如果要检查原 PDF 页，准备含 `pdfinfo.exe` 与 `pdftoppm.exe` 的 Poppler 目录，追加 `-PopplerBin` 指定该目录。CSV 适配另需 `-NativeRenderContainer`。命令可先追加 `-DryRun` 看参数，再去掉它正式启动。若已验证 Ollama 服务的串行配置，请按[取消与重试说明](../../deploy/dify/library-v4/README.md)决定是否启用 `-SerialOllamaCancelFence`。如果另用解析端口，请加 `-MineruApi`。启动后访问 `http://127.0.0.1:8770/health`。

## 6　接通网页，实际走一轮

后端启动后保持它运行。另开 PowerShell 7，在 LocalMM-RAG 根目录运行。示例使用默认 8770 和入口 `http://127.0.0.1`，按实际环境替换目录及应用 ID。自定端口请先看[非默认端口](../../deploy/dify/library-v4/README.md#空目录与非默认入口端口)。

```powershell
$dockerDir = 'C:\LocalMM\frontend-build\dify\docker'
$overlay = (Resolve-Path .\deploy\dify\library-v4).Path
$env:LOCALMM_APP_ID = Read-Host '粘贴导入后自己的应用 ID'
$env:LOCALMM_OPERATOR_FILE = 'C:/LocalMM/data/operator.json'
$env:LOCALMM_PUBLIC_ORIGINS = 'http://127.0.0.1'
$env:LOCALMM_SQUID_TEMPLATE = Join-Path $overlay 'squid-common.conf.template'
$env:LOCALMM_SQUID_MAIN_TEMPLATE = Join-Path $overlay 'squid-localmm.conf.template'
$extra = Join-Path $overlay 'compose.override.yaml'
Invoke-RestMethod http://127.0.0.1:8770/health -ErrorAction Stop
Push-Location $dockerDir
try {
  docker compose -f docker-compose.yaml -f $extra config --quiet
  if ($LASTEXITCODE) { throw '检查应用 ID、账号文件和代理模板绝对路径' }
  docker compose -f docker-compose.yaml -f $extra up -d --no-deps ssrf_proxy web nginx
  if ($LASTEXITCODE) { throw '网页服务未就绪' }
} finally { Pop-Location }
```

以上环境变量只在当前窗口有效。要重新创建容器，请在自己的私有配置中保留对应值。浏览器再次登录同一账号，打开 `http://127.0.0.1/localmm/chat`。空库能看到“尚无可提问资料”。试发一个问题后，按[实拍教程](../START_HERE.md)导入 [field.md](../../examples/weather-station/field.md)，检查原件链接。只想使用本机文字就到这里。要联机复核，请另按[可选 Codex 设置](../../deploy/dify/library-v4/README.md#可选接入自己的-codex)配置账号和允许的资料范围。

## 7　以后用快捷键启动

首次安装并确认能登录聊天后，按[桌面启动器说明](../../deploy/windows/launcher/README.md)填写本机配置并安装快捷方式。以后登录 Windows，可以双击桌面图标进入聊天。

如自设聊天端口、Redis 密码或 Sandbox 密钥，请完成 [空目录与非默认入口端口](../../deploy/dify/library-v4/README.md#空目录与非默认入口端口) 的检查。当前验证复用本机已有镜像和已锁模型，整套依赖首次下载及另一台电脑的显卡和解析环境仍需复验。

需要从侧栏查看以前的学习对话时，按[过往对话组件](../../deploy/dify/session-history/README.md)配套启用 API 和 Web。查看历史使用当前登录身份，原话按页展示。
