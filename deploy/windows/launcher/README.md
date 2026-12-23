# Windows 桌面启动器

![LocalMM-RAG 桌面图标](icon-preview.png)

完成首次安装后，双击桌面上的 **LocalMM-RAG**，或按 **Ctrl + Alt + F10**。启动器会等待 Docker、资料解析、模型服务、后端与聊天页就绪，再调用默认浏览器。尚未登录的用户会看到 Dify 登录页。

## 第一次配置

1. 按 [Windows 自建指南](../../../docs/usage/WINDOWS_QUICKSTART.md) 完成安装，实际登录聊天页并测试资料导入。记录可用的端口、容器名以及后端启动参数。
2. 将同目录的 `profile.example.json` 复制为个人配置。若放在其他目录，将 `backendScript` 改成指向本仓库 `deploy/dify/library-v4/start-backend.ps1` 的绝对路径。相对路径从个人配置所在目录解析。
3. 运行 `docker ps -a --format "{{.Names}}"`，将 `containers` 的示例名替换成该安装实际使用的容器名。先列模型、解析器、数据库、队列等依赖，最后列 Web 和 Nginx。在 `backendArguments` 填写已验证的 Python、模型、资料目录及端口。如果使用非默认聊天端口，同步设置 `chatUrl`、`ChatOrigin` 和控制台探测地址。Docker Desktop 安装在自定义目录时，可填写 `dockerDesktop` 和 `dockerCli` 两个绝对路径。
4. 在仓库根运行以下命令。第一条适于首次诊断，第二条安装桌面图标。可通过安装脚本的 `-Hotkey` 参数改用其他空闲按键组合。

```powershell
$configPath = 'C:\LocalMM\settings\workstation.json'
& .\deploy\windows\launcher\Start-LocalMM.ps1 -ProfilePath $configPath -NoBrowser
& .\deploy\windows\launcher\Install-Shortcut.ps1 -ProfilePath $configPath
```

## 日常行为

- 已运行的服务会被复用。启动途中连续点击，同一份配置只会启动一个后端。完成后再次点击，可重新打开聊天入口。
- 每次启动记录写入个人配置旁的 `launcher-logs`。缺少容器、端口占用或超时，可从记录定位到具体依赖。由桌面图标启动失败时也会显示提示。
- 桌面图标按当前机器上的路径生成。迁移到另一台电脑后，用当地的安装路径和端口重新配置，再运行安装脚本。快捷键通过 Windows Shell 注册。[Microsoft 快捷方式说明](https://learn.microsoft.com/en-us/windows/win32/api/shobjidl_core/nf-shobjidl_core-ishelllinka-sethotkey)

开发者可从仓库根运行 `.\tests\windows\launcher-smoke.ps1`。它使用临时配置检查参数传递、防止重复启动、地址范围和图标绑定。

[实机启动、快捷键与浏览器验收记录](../../../benchmarks/release/desktop-acceptance/README.md)

### 124 版启动前检查

先按[Windows 指南](../../../docs/usage/WINDOWS_QUICKSTART.md#配对本机资料目录)配对账号。把私人配置放在源码目录之外。若更换配置文件所在位置，请把 `backendScript` 写成后端启动脚本的绝对路径。将示例容器名、端口及模型目录全部替换为本机现值。

`LocalImageReading` 和 `StudyBookmarks` 控制本机读图和学习记录。只在生成服务明确限制单个并发请求时，才将 `SerialOllamaCancelFence` 设为 true。可选的 `IncludeLessonGivens` 允许文字复核使用本题仍必要的用户条件。配置自己的 WSL 和 Codex 后才有在线答题能力。允许普通概念题在缺证时公开查证还需要 `EnablePublicLookup`。启动器只启动配置中已有的容器和后端，不负责下载模型或创建 Dify 应用。
