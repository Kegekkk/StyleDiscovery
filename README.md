<img src="docs/logo.svg" width="56" alt="Style Discovery">

# Style Discovery · 画风选片台

[English](README.en.md) · [模型与节点](docs/setup.md) · [完整使用手册](docs/guide.md) · [操作演示](docs/demo.gif) · [更新日志](CHANGELOG.md)

用同一组提示词、种子和参考强度，在本机批量比较不同画风。选中喜欢的结果后，可以换种子重抽、换场景复测，或把本次生成的工作流送回 ComfyUI。

![画风对照界面，左侧为海岸参考图，中间为 Moss 生成的海边电车，右侧为历史记录和重抽参数](docs/preview.png)

*图中使用同一幅海岸插画作画风参考。打开详情后按空格，即可将参考图与当前成图并排查看。*

## 适合怎样的工作流程

- **筛选画风**　拖入一批参考图，固定参数出图，用 A / S / D / F 依次标记为淘汰、待选、喜欢、收藏。每张画风可固定一张封面。
- **验证稳定性**　对同一批画风按轮次更换种子，或用多个固定场景复测。每次结果都保留当时的参数与工作流。
- **组合参考**　两个模型共用角色库，支持同一角色多图、多人参考和 2 至 7 张画风融合。角色图与画风图合计最多 8 张。
- **继续创作**　导出 API JSON、带占位符的模板或可编辑画布。两库共用一个串行生成队列。

## Windows 快速开始

1. 安装 [Python](https://www.python.org/downloads/)（推荐 3.11），下载并解压本项目。首次运行双击 **Install.cmd**，它会在项目的 `.venv` 中安装依赖。日常运行无需 Node.js。
2. 按[安装指南](docs/setup.md)为 ComfyUI 配好下面任一套模型并启动。默认服务地址为 `http://127.0.0.1:8188`。安装脚本不下载模型。
3. 双击 **Start.cmd**，打开 [Anima 画风库](http://127.0.0.1:8190/) 或 [Moss 画风库](http://127.0.0.1:8190/moss/)。停止服务请用 **Stop.cmd**。关闭浏览器后队列仍会运行。

| 画风库 | 默认组合 | 默认出图 | 适用提示词 |
| --- | --- | --- | --- |
| Anima | Anima Base 1.0 + SnapRef v3 FP8 | 1216 × 832，28 步 | 标签式提示词 |
| Moss | MOSS-Image Base BF16 + SnapRef v4 | 1088 × 960，28 步 | 自然语言描述 |

想先确认模型文件名和节点版本是否匹配，可在项目目录打开 PowerShell，运行对应命令。

```powershell
.\.venv\Scripts\python.exe check_comfy.py anima
.\.venv\Scripts\python.exe check_comfy.py moss
```

**实测环境**为 Windows、Python 3.11、ComfyUI 0.50.0、RTX 4070 Ti 12 GB。两套默认工作流均完成单图画风测试。显存需求随分辨率、模型精度和参考图数量变化，未测定最低配置。其他系统请看[命令行安装说明](docs/setup.md#其他系统)。

## 第一次比较画风

1. 拖入两张允许用于参考生成的 PNG、JPEG 或 WebP，勾选两张卡片。
2. 在「生成设置」里先不选择角色，保留默认提示词和种子，点击「批量生成」。
3. 点击成图，按空格对照原图，用左右方向键切换。按 F 收藏，按 Z 撤销上一次标记。
4. 想排除偶然性，可勾选两张画风，点击「批量重抽」，选择「统一使用生成设置」。同一轮会共用一个种子。

## 数据与隐私

- 图库、提示词、采集配置和生成历史存在 `data/`。迁移或升级前请先停服并备份整个目录，包括 `data/moss/`。
- 生成时会将参考图传给配置的 ComfyUI，副本存放在其 `input/StyleDiscovery/`。只连接可信服务，勿将选片台暴露到公网。
- 默认可以只用本地素材。可选的 Pixiv 采集会访问外部服务，使用前请确认[平台规则](https://policies.pixiv.net/)及作品授权。遇到登录或访问限制请改用本地导入。

## 许可与贡献

Style Discovery 自有代码采用 [Apache-2.0](LICENSE)。**Anima 与 SnapRef v3 权重另受非商业许可限制**。本仓库不含权重。使用前请阅读[第三方许可与致谢](THIRD_PARTY.md)和[工作流来源](NOTICE)。

[贡献与测试](CONTRIBUTING.md) · [安全报告](SECURITY.md) · [常见问题](docs/setup.md#常见问题)
