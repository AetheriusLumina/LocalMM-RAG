# Windows GPU 后端依赖重建

这是 Windows x64、CPython 3.10 的已测版本锁，使用 Torch 2.9.1+cu128 与 Transformers 5.1.0。它复现已有运行版本，不表示这些版本最新，也不表示依赖已完成安全或许可审查。本机 CUDA 环境的验证范围见 [工程验收摘要](../benchmarks/release/README.md)。

在公开仓库根目录，用现有 **64 位 Python 3.10** 执行以下命令。将 `python` 换成自己的解释器路径；无需激活 PowerShell 脚本。

```powershell
python -I -B src/localmm_rag/environment_setup.py --dry-run
python -I -B src/localmm_rag/environment_setup.py
```

脚本要求新环境目录，默认 `.local/venv` 与专属 `.local/cache`；已存在的环境一律不覆盖。可以显式设置 `--env` 和 `--cache`。安装仅写入新环境，固定版本、校验哈希、禁用继承的 pip 配置与额外依赖解析，最后执行 `pip check` 和来源审计。原环境、系统 pip 和 PowerShell 策略不修改。失败日志保留在专属 cache 的 `rebuilds/` 子目录；重试请选择新环境路径。

离线重建需要事先准备与锁文件匹配的 wheelhouse，并包含两个锁中的全部包。以下路径是示例，不会下载模型：

```powershell
python -I -B src/localmm_rag/environment_setup.py --env .local/venv-offline --cache .local/cache-offline --offline --wheelhouse .local/wheelhouse
.local/venv-offline/Scripts/python.exe -I -B src/localmm_rag/environment_audit.py --versions requirements/backend-windows-cp310-cu128.versions.json --output .local/audit-offline.json
```

`bootstrap.lock` 固定安装工具；`backend-windows-cp310-cu128.lock` 固定 33 个运行依赖；两者合计 36 个分发包。`ARTIFACTS.windows-cp310-cu128.json` 记录官方源地址、大小、SHA256。jieba 的官方源码包和本机受控构建 wheel 均有哈希；离线可使用记录的 wheel，在线可从源码构建。不同构建工具产生的 wheel 不能冒充同一产物。

新 venv 不共享第三方 `site-packages`，仍依赖基础 Python 标准库、操作系统和 GPU 驱动。Dify、Ollama、WSL/Codex 登录、MinerU、PDF 渲染器、模型与资料配置是独立前置条件。本文件不提供这些服务的全栈安装或跨平台锁，也不表示软件安装包、干净机器端到端部署或整 V4 已完成。上游组件归属见 [第三方说明](../docs/release/THIRD_PARTY.md)。

参考：[Python venv](https://docs.python.org/3.10/library/venv.html)、[pip 可重复安装](https://pip.pypa.io/en/stable/topics/repeatable-installs/)、[PyTorch 历史版本](https://pytorch.org/get-started/previous-versions/)。
