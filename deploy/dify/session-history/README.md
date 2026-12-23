# 查看过往对话

已有 Dify 草稿会话和原始问答存储在 Dify 数据库。启用此扩展后，登录用户可从 LocalMM 聊天侧栏在新标签页打开“过往对话”，按页浏览，在选中的会话中阅读原始文字。列表按会话创建时间倒序，原话按时间正序。草稿调试会话在 Dify 的常规会话列表中不可见，此处使用单独的只读查询。

历史查看页与正在输入的聊天各自独立。原话作为纯文本显示，历史中的链接与图片标记作为文字呈现。需要参考本场已加载的原话时，仍可在聊天侧栏选择“本场原话”。原图和临时文件按原有附件流程重新选择。

## 接入本机 Dify

需要 Dify API 1.17.1、本仓库当前的 Web 覆盖源码及已导入的 LocalMM 草稿应用。请先按[聊天前端构建说明](../frontend-overlay/README.md)构建 Web，并按 [V4 部署说明](../library-v4/README.md)配置应用。以下命令使用 PowerShell，在仓库根目录运行。

```powershell
$historyDir = (Resolve-Path .\deploy\dify\session-history).Path
docker build -t localmm/dify-api:history $historyDir
```

在自己的 Dify Docker 项目目录内，在原有 Compose 文件参数之后追加历史覆盖文件。将 `C:\LocalMM\compose.override.yaml` 换成该实例现用的 LocalMM 覆盖文件。同一组 Compose 参数和项目名称应始终指向同一个实例。`LOCALMM_APP_ID` 取当前实例已导入的应用 ID，Web 与 API 共同使用。

```powershell
docker compose -f docker-compose.yaml -f C:\LocalMM\compose.override.yaml -f "$historyDir\compose.yaml" config --quiet
docker compose -f docker-compose.yaml -f C:\LocalMM\compose.override.yaml -f "$historyDir\compose.yaml" up -d --no-deps api web
```

本扩展增加两个 Dify 控制台只读路由，只返回当前登录账号在获准应用中的会话标题、时间及原始问答。查询校验应用权限、数据所属账号和未删除标记。消息查询独立检查消息归属，分页游标也在当前查询范围内解析。API 镜像构建时校验固定上游注册文件的 SHA-256。回退时使用原 Compose 参数重新启动 `api web` 即可。

## 在空库核验

在本目录运行以下命令。核验栈使用独立的内部网络和内存 PostgreSQL，以两个同工作区账号真实登录，访问正式 HTTP 路由。测试生成自制账号、会话和消息，由页面接口核对分页读取、归属和只读结果。运行前先构建上一节的 API 镜像。

```powershell
docker compose -p localmm-history-fixture -f verify.compose.yaml run --rm verify
docker compose -p localmm-history-fixture -f verify.compose.yaml down
```
