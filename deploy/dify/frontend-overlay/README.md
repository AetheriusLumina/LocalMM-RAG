# Dify 用户聊天源码覆盖

本目录保留 LocalMM-RAG 对现成 Dify Chat、输入框、Markdown、认证和 SSE 的复用改动：独立 `/localmm/chat` 页面、官方 Codex 模型目录/思考强度控件、状态检查，以及24种语言的消息。不是完整 Dify 源码或预编译发行包。

## 固定基础与隔离

聊天页保留连续的阅读栏，输入区按两行排列。上方输入问题，下方左侧的加号打开文件与图片菜单，右侧显示当前可用回答模式，点开可选模型和推理强度。临时文档与长期入库分别命名，已选文件、上传错误和取消回执持续可见。桌面资料栏可以收起，窄屏从顶部按钮打开。

布局参考了 ChatGPT 的对话输入栏、Gemini 的附件入口、WorkBuddy 将工作资料放在手边的工作台，以及 Apple 对侧栏层级和窄屏布局的处理。[ChatGPT 更新说明](https://help.openai.com/en/articles/6825453-chatgpt-release-notes) · [Gemini 对话与文件](https://support.google.com/gemini/answer/13275745) · [腾讯 WorkBuddy](https://copilot.tencent.com/work/) · [Apple 侧栏指南](https://developer.apple.com/design/human-interface-guidelines/sidebars)

- Dify 源码提交：`8387590ace4a094de812b7847fc6a4c3a27cd52b`。
- 基础运行/构建镜像：`langgenius/dify-web:1.17.1`；公开镜像摘要 `sha256:6353fe8e04481aaef873ef7317507bfa9ac862572118fd037563a71bff9f4d08`。源码提交与发布标签分别记录，不据此推断完全相等。
- 实际构建 Node24.20.0、pnpm12.3.4、Next16.3.4；沿用上游锁文件，不向系统或原Python环境安装依赖。
- 上游文件和版权信息见 [UPSTREAM_LICENSE](UPSTREAM_LICENSE)。本目录的 Dify 衍生文件沿用上游许可。项目自写部分依照 [MIT 许可](../../../LICENSE) 分发，范围见[第三方说明](../../../docs/release/THIRD_PARTY.md)。
- 124 版网页构建和覆盖文件摘要见 [BUILD_FINGERPRINTS.json](BUILD_FINGERPRINTS.json)。Dify 基础镜像和依赖由你在本机准备。部署前设置 [个人账号配对文件](../../../docs/usage/WINDOWS_QUICKSTART.md#配对本机资料目录)，并保持前后端版本一致。

## 在独立源码副本构建

在 LocalMM-RAG 仓库根打开 PowerShell。下面的命令创建独立 Dify 源码副本和缓存。容器中的 Corepack 按上游锁使用 pnpm 12.3.4，构建产物由 Linux 打包以保留依赖符号链接。构建容器无需提交代码，安装时只在容器内关闭 Git 钩子安装，保留前端开发依赖和各工作包的构建步骤。

```powershell
$overlay = (Resolve-Path .\deploy\dify\frontend-overlay).Path
$buildRoot = 'C:\LocalMM\frontend-build'
$difySource = Join-Path $buildRoot 'dify'
$pnpmCache = Join-Path $buildRoot 'pnpm-cache'
New-Item -ItemType Directory -Path $pnpmCache -Force | Out-Null
git clone --depth 1 --branch 1.17.1 https://github.com/langgenius/dify.git $difySource
if ((git -C $difySource rev-parse HEAD) -ne '8387590ace4a094de812b7847fc6a4c3a27cd52b') { throw 'Dify source fingerprint differs' }
Copy-Item -Path (Join-Path $overlay 'web\*') -Destination (Join-Path $difySource 'web') -Recurse -Force
Copy-Item -LiteralPath (Join-Path $overlay 'Dockerfile.overlay') -Destination $difySource
$builder = @('run', '--rm', '--user', '0', '--entrypoint', '/bin/sh',
  '--mount', "type=bind,source=$difySource,target=/workspace",
  '--mount', "type=bind,source=$pnpmCache,target=/pnpm-store",
  '-e', 'COREPACK_HOME=/pnpm-store/corepack', '-e', 'NEXT_TELEMETRY_DISABLED=1',
  '-e', 'NODE_OPTIONS=--max-old-space-size=4096')
docker @builder -w /workspace langgenius/dify-web:1.17.1 -lc 'VP_GIT_HOOKS=0 HUSKY=0 NODE_ENV=development corepack pnpm install --frozen-lockfile --store-dir /pnpm-store/store'
if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency installation failed' }
docker @builder -w /workspace/web langgenius/dify-web:1.17.1 -lc 'corepack pnpm exec next build && tar -C /workspace -cf /workspace/context.tar Dockerfile.overlay web/.next/standalone web/.next/static web/public'
if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed' }
python -I -B -c 'import subprocess,sys; f=open(sys.argv[1],"rb"); subprocess.run(["docker","build","-f","Dockerfile.overlay","-t","localmm/dify-web:local","-"], stdin=f, check=True)' (Join-Path $difySource 'context.tar')
```

然后按 [V4 配套启动与导入步骤](../library-v4/README.md) 接入本机构建的镜像和工作流。默认用 8770，改端口时一起生成工作流和 Compose 覆盖文件。

## 回退与边界

保留原镜像。需要回退时，在原Dify docker目录使用原compose、不叠加覆盖文件，执行 `docker compose -f docker-compose.yaml up -d --no-deps web`。只回退web，不删除数据库、模型或任何实验原件。

当前页面沿用本机管理员登录、运行已认证的草稿聊天API，适合单机私有原型；没有公开分享入口，不宣称完成多用户发布部署。用户从 `/localmm/chat` 提问，无需进入工作流编辑器。界面历史不代表跨轮语义，停止显示不保证取消后台推理。

[124 版真实网页与回归记录](../../../benchmarks/learner-v1/ENGINEERING-124.md) · [早期界面记录](../../../benchmarks/release/README.md) · [当前网页实拍及步骤](../../../docs/START_HERE.md)

复用现有 Windows 电脑和已配置服务验证，未在另一台空白电脑独立安装。
