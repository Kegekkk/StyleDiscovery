# StyleDiscovery 本地安装与验收

适用于用户请求安装、配置或更新 StyleDiscovery 的场景。只读检查可单独执行。按用户指定的目录、版本和工作流操作。用户只提供仓库地址时，先了解其意图，避免把阅读代码当作安装授权。

## 安装

1. 首次部署优先选 [最新正式版](https://github.com/Kegekkk/StyleDiscovery/releases/latest) 的 StyleDiscovery-v*.zip 和同名 .sha256，核对 SHA-256 后解压到独立目录。已在用户指定的源码目录中时直接使用该目录。升级先检查本地修改、两库队列和采集状态，停服后备份 data/ 和自定义模板。保留两个 workflow*.json 模板。不要把图库、日志或含个人路径的检查报告上传到公共服务。
2. 进入项目根目录，确认 Python 3.11+。Windows 用 `py -3.11` 或可用的 `python`，其他系统用 `python3`。首次运行 `python -B agent_setup.py --install --json`。安装仅在本项目 .venv 中进行，不改 ComfyUI 的 Python 环境。安装完成后即使检查未通过，也可以直接用下文命令复查。
3. 下文用 PY 表示 Windows 的 `.\.venv\Scripts\python.exe` 或其他系统的 `.venv/bin/python`，实际运行时替换成对应路径。运行 `PY -B agent_setup.py --json`，解析 stdout 的 JSON，安装日志见 stderr。已配置的用户优先复用现有 ComfyUI 和已选文件，不要只看默认模板。
4. 若报告找不到服务，查看 discovery、local_gpu，核对本机已有安装或用户提供的地址。可用 `--comfy-dir 路径` 补充目录线索、`--comfy-url http://127.0.0.1:8188` 明确地址，或用 `--port 8192` 解决选片台端口冲突。检查工具不负责启动 ComfyUI。按已有安装方式启动可信实例，避免启动重复实例。不要仅凭目录名执行未知程序。
5. 结合 devices、可用权重及用户偏好，选择 `--workspace anima` 或 `--workspace moss`。默认 auto 只需一套，all 要求两套。workflows 中 files 是已有选择，changes 是可自动修正的路径，unresolved 列出缺失或多义文件，issues 与 sources 提供节点、版本和下载线索。先核对重命名文件与用户的其他模型目录。没有唯一匹配时在工作流界面手选，不能按类似文件名猜架构。
6. 依照 [配置说明](docs/setup.md) 和 [第三方授权](THIRD_PARTY.md) 补齐必要资源。大模型下载前说明来源、空间需求、许可及用途，取得用户同意。缺失节点的安装目标是对应 ComfyUI。无需为未启用的工作流安装权重或可选 Pixel Decoder。不要读取登录 Cookie 或绕过访问限制。

## 保存与验收

- 需要保存匹配结果或端口时，在选片台已停止且已备份的前提下执行 `PY -B agent_setup.py --workspace anima --apply --json`，按实际选择替换 anima，并带上之前指定的地址、端口和数据目录。若服务正在使用，可通过页面的连接设置和工作流设置操作，不要直接修改数据库或结束未知进程。
- 在项目根目录启动 `PY -B server.py --open`（Windows 也可运行 Start.cmd），按需传递一致的 `--data`。后台运行需保留服务进程。已有服务无需重复启动。确认页面可达后执行 `PY -B agent_setup.py --workspace anima --verify --json`。若返回 1，处理待修正路径或缺失依赖。若返回 2，核对 Python、连接和端口。复查直至所需工作流返回 0，或明确报告阻塞原因。
- 返回实际 ui_url、选用的工作流、未解决项及日常启动和停止方式。Windows 使用 Start.cmd / Stop.cmd，其他系统使用 `PY -B server.py --open` 和 `PY -B server.py --stop`。自定义数据目录要始终传递相同的 --data。不要把接口自检说成出图测试。需要验证显存和实际出图时，使用用户允许的参考图，单张试跑。
