# 运行后端检查

[逐文件找检查项](../docs/FILES.md#part9) · [浏览器核对原件](../tools/browser/README.md) · [前后端与 27 项操作记录](../benchmarks/learner-v1/ENGINEERING-124.md)

## Windows 第一次跑

先按[环境准备](../docs/usage/WINDOWS_QUICKSTART.md)建立项目 Python 环境，在仓库根目录另开 PowerShell 7 窗口。命令使用独立的短路径放测试数据。示例默认 C 盘，如果没有写入权限，改成自己可写的短目录。不要指向真实书库。

```powershell
$python = 'C:\LocalMM\venv\Scripts\python.exe'
$root = Join-Path 'C:\LocalMM' ('qa-' + [guid]::NewGuid().ToString('N').Substring(0,8))
foreach ($kind in 'ING','STORE','BOOK','NAV','TEMP','API') {
  [Environment]::SetEnvironmentVariable("LOCALMM_${kind}_TEST_ARTIFACTS",(Join-Path $root $kind),'Process')
}
& $python -B -X utf8 -m unittest discover -s tests -v
```

不设这些变量时，很多用例会在项目的 `.test-artifacts` 创建模拟书库。如果 Windows 提示 `WinError 3`，尤其是路径以 `dense_index.npz` 结束，请先检查文件夹层数。实际复跑时，深目录出现 8 个错误，系统临时目录也因过长失败。换到独立短目录后，同一批 1,372 项中 Windows 执行的 1,362 项通过，另 10 项需 Linux。历史 Linux 补测见上方工程记录。路径设置仅影响这个终端。

## 只改一个功能时怎么选

- 改选书或导入，先看 `test_book_runtime.py`、`test_library_*.py`、`test_ingestion.py` 与 `test_corpus_v2.py`。
- 改教学策略，先看 `test_study_task.py`。改协作输入或定稿，先看 `test_codex_*.py`、`test_source_review_boundaries.py` 与 `test_upstream.py`。
- 改笔记推荐或撤回，先看 `test_note_*.py` 与 `test_notes_http.py`。只跑一份时，在命令末尾加 `-p test_study_task.py` 并替换文件名。
- 改界面，按[网页覆盖说明](../deploy/dify/frontend-overlay/README.md)在固定版本的上游源码中检查。项目仓库未附带第三方前端环境。

这里包括模拟数据、错误注入和协议检查。真实模型问答的成绩见[独立实验目录](../benchmarks/README.md)。
