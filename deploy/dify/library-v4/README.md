# Dify V4 自建接入

**124 版先配对账号。** 按[资料目录配对步骤](../../../docs/usage/WINDOWS_QUICKSTART.md#配对本机资料目录)建立只读挂载，设置 `LOCALMM_OPERATOR_FILE`。每个目录仅支持一位资料所有者。后端和网页需要一起升级。

## 从空资料目录启动 V4 后端

在 Windows 上准备本项目的隔离 Python 环境、已固定的精排模型，以及现有的本地 Ollama 生成和嵌入端点（脚本单独运行时默认为 11436、11435。配套模型准备工具使用 12436、12435，下面已显式指定）。长文档导入需要本地解析服务（默认 8000）。下列入口不会安装依赖、拉取模型或启动 Dify，私有数据目录放在源码仓库之外。

```powershell
& .\deploy\dify\library-v4\start-backend.ps1 `
  -ProjectPython 'C:\LocalMM\venv\Scripts\python.exe' `
  -DataRoot 'C:\LocalMM\data' `
  -RerankerPath 'C:\LocalMM\data\models\reranker\e61197ed45024b0ed8a2d74b80b4d909f1255473' `
  -EmbeddingApi http://127.0.0.1:12435 -GenerationApi http://127.0.0.1:12436 `
  -Port 8770 -ChatOrigin 'http://127.0.0.1'
```

- 加 `-DryRun` 可先查看实际参数。启动后访问 `http://127.0.0.1:8770/health`。空库可启动；没有材料时会明确提示。
- 若要在本地推理开始后取消并继续提问，先核对生成和嵌入端点实际使用的 Ollama 进程均设置了 `OLLAMA_NUM_PARALLEL=1`。配套的 `deploy/windows/compose.models.yaml` 已声明此值。可用 `docker port <容器名> 11434/tcp` 核对两个运行容器各自的回环端口，并分别用 `docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' <容器名> | Select-String '^OLLAMA_NUM_PARALLEL=1$'` 核对值。确认后在后端启动命令中加入 `-SerialOllamaCancelFence`。取消已发出的请求时，后端用同一模型的一次短推理确认队列已腾出，再接收新题。无法确认原任务退出时，健康接口返回 `runtime_exit_unconfirmed`，此时应核对模型服务并重启该后端。
- `-PandocRoot` 启用 DOCX/Markdown，要求已有固定版本的 Pandoc、转换和 PDF 分析容器；`-PopplerBin` 指向含 `pdfinfo.exe` 与 `pdftoppm.exe` 的目录，用于原页定位与恢复。`-NativeRenderContainer` 只保留已有 CSV 导入适配。
- 永久资料、临时文档与笔记使用分开的私有目录。接到 Dify 时需要自己的已登录入口、正确的工作流变量和 Next 认证代理；后端不要直接暴露给局域网或公网。
- 不配置 Codex 时，仅使用本地文字问答；MinerU 的限制仍可单独查看。独立入口不会尝试读取作者的 WSL/Codex 目录。

### 可选：接入自己的 Codex

**先确定资料边界。** 填写完整 Codex 参数会开启在线能力。仅允许本机读上传图片时同时指定 `-LocalImageReading`。没有此限制的在线视觉路径可能发送所选图片或原页。只想离线使用时不要填写任何 Codex 参数。`-IncludeLessonGivens` 可让文字复核附上本题仍有效的必要条件。不要在题目里放私人信息。`-EnablePublicLookup` 是单独的公开查询开关。

在自己的 WSL 发行版准备 Codex CLI、Python 3、GNU timeout 和专属 Codex 目录。目录不要放进仓库，也不要复制其他人的登录文件。进入该发行版，用自己已安装的 CLI 登录；下面路径只是示例，请换成自己的绝对路径。

```sh
mkdir -p "$HOME/.localmm-codex"
chmod 700 "$HOME/.localmm-codex"
CODEX_HOME="$HOME/.localmm-codex" /opt/codex/codex login
CODEX_HOME="$HOME/.localmm-codex" /opt/codex/codex login status
realpath "$HOME/.localmm-codex"
```

将最后一行返回的绝对路径填入第三项。在上面的 PowerShell 启动命令中再加这三个参数：`-CodexWslDistro 'Ubuntu-24.04' -CodexWslCli '/opt/codex/codex' -CodexWslHome '替换为刚刚得到的绝对路径'`。实际发行版名可用 `wsl.exe --list --quiet` 核对。WSL 必须能从标准 `/mnt/<盘符>/...` 访问 Windows 源码和资料根。三项不全、路径不可用或专属登录未通过时，启动会报错；想继续本地文字，移除三项重启。

文字自动复核候选在 WSL 中使用 Python 3 和 Bubblewrap 隔离本次摘录，并核对实际 Codex CLI 版本。此候选验证的版本是 `codex-cli 0.160.1`。可在上面同一 WSL 中运行 `/opt/codex/codex --version`、`command -v bwrap` 和 `bwrap --ro-bind / / /usr/bin/true`，依次核对版本、程序位置与运行权限。纯本地文字模式用不到这个在线组件。

这三个参数用于模型目录、实际调用和停止请求。简易教材题仍由本地模型处理。还可加 `-EnablePublicLookup`，允许缺直接证据的普通概念题仅把当前问题交给 Codex 公开查证；上传图和需要核验的教材题沿用有证据的分工。模型目录和登录状态并不能证明某个模型有可用额度或推理权限。参见 [OpenAI CLI 登录文档](https://developers.openai.com/codex/cli/reference#codex-login) 和 [App Server 模型目录](https://developers.openai.com/codex/app-server)。

### 接入自己的 Dify

1. 按[前端覆盖说明](../frontend-overlay/README.md)构建独立镜像；默认标签是 `localmm/dify-web:local`，也可设自己的 `LOCALMM_WEB_IMAGE`。先确保已有自建 Dify 和登录账号。
2. 若后端用 8770，在自己的 Dify 导入 [V4 工作流](chatflow-8770.yml)，配合本目录的 `compose.override.yaml`。旧的 8769 模板仅供历史复现。若改用其他端口，从仓库根一次生成两份匹配的配置：

   ```powershell
   & 'C:\LocalMM\venv\Scripts\python.exe' -B .\deploy\dify\build_user_chatflow.py `
     --port 8870 --output 'C:\LocalMM\deploy\chatflow.yml' `
     --compose-output 'C:\LocalMM\deploy\compose.localmm.yaml'
   ```

   同时用 `-Port 8870` 启动后端，导入新生成的工作流，并用对应的覆盖文件。生成命令不会覆盖已有文件或创建 Dify 应用。
3. 记录导入后**自己的应用 ID**。在原 Dify Compose 目录设置 `LOCALMM_APP_ID`、`LOCALMM_SQUID_TEMPLATE`（本目录 `squid-common.conf.template` 的绝对路径）、`LOCALMM_SQUID_MAIN_TEMPLATE`（本目录 `squid-localmm.conf.template` 的绝对路径）和必要时的 `LOCALMM_PUBLIC_ORIGINS`（与你的登录入口一致）。代理只为指定端口的 `POST /chat` 开例外。用原 Compose 加覆盖文件先运行 `docker compose -f docker-compose.yaml -f <覆盖文件> config --quiet`。确认本机后端健康，再用相同文件参数启动或更新相关服务：`up -d --no-deps ssrf_proxy web nginx`。新安装须先按 Dify 自身步骤初始化其余服务。
4. 登录自己的 Dify 后打开 `/localmm/chat`，先试一个不依赖教材的空库请求，再导入自有资料测试。自定义页通过已认证的 Dify 草稿接口工作，无需把应用发布出去。

#### 空目录与非默认入口端口

- 用独立 Compose 项目和新数据库安装 Dify 时，从对应上游版本的完整 `docker` 目录开始，包含 Sandbox 的 `volumes/sandbox/conf/config.yaml` 模板。若模板被空目录挂载遮盖，Sandbox 会报缺少 `conf/config.yaml`；使用同版本上游模板或从对应镜像取默认模板，勿沿用另一套服务的私有配置。
- 自设 Redis 密码后，同时更新 `.env` 中的 `CELERY_BROKER_URL`（Compose 默认 Redis 库为 `/1`），并启动 `worker`。若 Sandbox 使用自设密钥，确保 `.env` 的 `SANDBOX_API_KEY` 与 `CODE_EXECUTION_API_KEY` 一致；如绑定的 `config.yaml` 显式设置 `app.key`，该值也须一致。`/health` 成功后仍须发一条空库问题，以确认队列和代码节点均能运行。
- 使用 `http://127.0.0.1:8080` 等带端口的入口时，`LOCALMM_PUBLIC_ORIGINS` 和 `-ChatOrigin` 都填完整入口。若该 Dify 版本的 `nginx/proxy.conf.template` 使用 `proxy_set_header Host $host;`，在自己的本机代理模板中替换为 `proxy_set_header Host $http_host;`，然后重启该项目的 Nginx。`$http_host` 保留浏览器请求的端口；应用仍检查配置的同源与登录。可用 `nginx -T` 核对已加载的配置，勿删除同源检查。自建测试只绑定回环地址。

已在作者机器用另一资料根和端口核对 Compose 解析、容器到后端、Dify 沙箱及 SSRF 代理、WSL 目录、原图入参和取消回执；原图入参及取消的早期验收使用离线模拟 Codex，没有验证另一台电脑或真实账号推理。

### 行内公式的显示

124 版的网页配置开启 `NEXT_PUBLIC_ENABLE_SINGLE_DOLLAR_LATEX`。这样，单美元包围的数学式、反斜线括号包围的行内式和双美元包围的独立公式均可排版。更新配置后需重建 Web 容器以读取环境变量，旧浏览器标签页要刷新。普通金额如需保留美元符号，请用行内代码或转义写法。
