# 参与开发

请先说明想解决的问题。界面改动可附使用临时图库拍摄的截图。问题报告、提交和附件中请移除私人图片、提示词、绝对路径及凭据。

## 在本机测试

安装 Python 3.11 和 Node.js 22 或更高版本。Node.js 只用于测试。在 Windows 上先运行 `Install.cmd`，再执行以下命令。

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
node --test tests/gallery.test.js
```

Python 测试用临时数据库与模拟服务，需要允许本机回环通信，无需 GPU 或 Pixiv 账户。修改工作流、引用顺序或节点绑定时，请同时覆盖 Anima 和 Moss，并核对导出的历史快照。

手动试用时，用独立目录启动，避免影响正式图库。

```powershell
.\.venv\Scripts\python.exe server.py --data .smoke-dev --port 8192 --open
.\.venv\Scripts\python.exe server.py --data .smoke-dev --stop
```

提交前请检查 `git diff --cached` 与 `git status`。新依赖请更新清单和第三方许可说明。不要提交模型、数据库、缓存、日志或未授权的演示素材。
