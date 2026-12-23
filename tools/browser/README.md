# 从真实网页取回原件

这是一个可以重复执行的小检查。它会新增一场练习对话，选择“仅本地回答”，仅使用自写的手册提问。检查的是原件能否从交付结果取回，**答复是否正确还要自己读**。与整卷历史成绩无关。

1. 先完成[本机搭建](../../docs/usage/WINDOWS_QUICKSTART.md)。使用独立的测试账号和资料目录。只导入这份 [field.md](../../examples/weather-station/field.md)，命名“野外观测手册”。如果已经添加了同目录的“观测交接单”也可以。保留原始字节，避免复制后换行变化。
2. 需要本机 Edge、Node 24 和 Playwright。为了不把依赖写进项目，把检查工具装在个人工具目录。已在本机配置 Playwright 时可以跳过安装。
3. 从仓库根目录执行。最后的地址填写你自己的本机登录入口，不要加聊天页路径。脚本只接受 127 网段的回环地址。

```powershell
$runner = Join-Path $env:LOCALAPPDATA 'LocalMM-Browser'
npm install --prefix $runner playwright
$env:NODE_PATH = Join-Path $runner 'node_modules'
node .\tools\browser\check.cjs http://127.0.0.1
```

4. 在打开的独立浏览器手动登录，按终端提示继续。网页出现“原始 MD”后，工具用同一登录会话下载文件，和仓库样例逐字节比较。这里计到校验完成，不能直接和正式卷的回答时间比较。
5. 如果本机模型没有交付原件链接，或未取得同一份文件，检查会失败。先阅读页面的待核说明、资料选择和权限。工具不会关闭登录保护，也不会输出对话内容、保存密码或截图。
