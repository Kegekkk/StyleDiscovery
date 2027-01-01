# 模型与节点配置

[返回首页](../README.md) · [使用手册](guide.md) · [授权与来源](../THIRD_PARTY.md)

先安装 [ComfyUI](https://github.com/Comfy-Org/ComfyUI)，确认能打开它的本地界面。按需要准备下面的一套或两套模型。只安装其中一套时，请在对应的画风库里生成。两个 JSON 模板都要保留，服务启动时会读取它们。

## Anima + SnapRef v3

1. 按 [SnapRef 安装指南](https://github.com/ArcAnima/SnapRef)安装 Anima 节点。在 `ComfyUI/custom_nodes` 中克隆该仓库即可安装 Anima 版本。已有同名节点时请避免重复安装。
2. 从 [Anima split_files](https://huggingface.co/circlestone-labs/Anima/tree/main/split_files) 下载主模型、文本编码器和 VAE，从 [SnapRef v3](https://huggingface.co/0ppxnhximxr/snapref-v3/tree/main) 下载 FP8 适配器。两者权重均受非商业许可限制。
3. 按下表放置，重启 ComfyUI，检查能否找到 `SnapRefSimple`。

## Moss + SnapRef v4

1. 按 [SnapRef Moss 安装指南](https://github.com/ArcAnima/SnapRef/blob/main/comfyui_nodes/snapref_moss/README.md)将仓库内的 `comfyui_nodes/snapref_moss` 子目录复制到 `ComfyUI/custom_nodes/`。也可使用 [Moss v4 发布页](https://huggingface.co/0ppxnhximxr/SnapRef-Moss-v4/tree/main)中的节点压缩包。两种方式选一种。
2. 从 [MOSS-Image](https://huggingface.co/Comfy-Org/MOSS-Image/tree/main) 获取 BF16 基础模型、量化文本编码器与小 VAE，从上述 Moss v4 发布页下载默认的 FP32 适配器。模板不需要 DMD LoRA。
3. 按下表放置，重启 ComfyUI，检查 `SnapRefMoss`、`EmptyFlux2LatentImage` 和 `SkipLayerGuidanceDiTSimple`。若缺少独立角色或画风强度，请更新 Moss 节点。自动抠图的可选依赖安装在 **ComfyUI 的 Python 环境** 中。

## Flux2 Pixel Decoder

此项只适用于 Moss。需要解码器时再安装，原有的 Moss 工作流可以独立运行。

1. 从 [NekoPatsu 的模型仓库](https://huggingface.co/NekoPatsu/Flux2VAE-to-PixelDecoder/tree/main) 下载 `comfyui-flux2-pixel-decoder.zip`，解压到 `ComfyUI/custom_nodes/comfyui-flux2-pixel-decoder/`。确认该目录下直接包含 `__init__.py` 和 `nodes.py`。
2. 将 `flux2_litepid*.safetensors` 或 `flux2_fullpid*.safetensors` 放入 `ComfyUI/models/vae/` 或它的子目录，保留原始文件名。重启 ComfyUI。
3. 在选片台切到 Moss，点「工作流 → 刷新列表」。勾选 **Flux2 Pixel Decoder**，选择权重和精度。默认使用 FP16，也可选 BF16 或 FP32。上方的 VAE 仍应选常规编码器，例如 `flux2-vae_small.safetensors`。
4. 点击「保存工作流」。如只想对一张历史成图试用，打开其详情，在重抽工作流中启用即可。关闭开关后会恢复普通 VAE 解码。

![Moss 工作流面板中启用 Flux2 Pixel Decoder，选择 anime2x 和 FP16](moss-decoder.png)

如开关不可用，请检查 `Flux2PixelDecoderLoader` 和 `Flux2PixelDecoderDecode` 两个节点是否加载成功，以及权重是否出现在加载节点的下拉框中。界面会将识别出的解码权重从常规 VAE 列表中分离。若历史文件已移除，请重新选择权重或关闭开关。

## 默认目录

以下均为相对 `ComfyUI/models/` 的路径。大小写和子目录应与 ComfyUI 下拉框一致。

| 节点 | Anima | Moss |
| --- | --- | --- |
| 1 主模型 | `diffusion_models/anima-base-v1.0.safetensors` | `diffusion_models/MOSS-Image/moss_image_base_bf16.safetensors` |
| 2 编码器 | `text_encoders/qwen_3_06b_base.safetensors` | `text_encoders/MOSS-Image/qwen3.5_9b_w4a8_gptq.safetensors` |
| 3 VAE | `vae/qwen_image_vae.safetensors` | `vae/MOSS-Image/flux2-vae_small.safetensors` |
| 8 适配器 | `loras/snapref_v3_fp8.safetensors` | `snapref_moss/snapref_moss_v4.safetensors` |

自定义目录可直接改 [Anima 模板](../workflow.json) 或 [Moss 模板](../workflow.moss.json) 的 `unet_name`、`clip_name`、`vae_name` 和 `adapter`。填写加载器列出的相对名称。Windows 模板中路径分隔符写成 `\\`，若 ComfyUI 返回 `/`，按返回值调整。重启选片台后提交新任务，历史快照不会改变。

通常无需手改 JSON。在「生成设置 → 工作流」直接选择 ComfyUI 返回的文件名即可。若要改用更新过的模板，点击「恢复模板」并保存。

## Agent 安装助手

首次运行用 Python 3.11+。安装脚本只在项目的 .venv 安装 Python 依赖，ComfyUI、节点和权重请另行准备。已有可用虚拟环境时跳过第一行。其他系统把下文解释器路径换成 `.venv/bin/python`。

```powershell
python -B agent_setup.py --install --json
.\.venv\Scripts\python.exe -B agent_setup.py --json
.\.venv\Scripts\python.exe -B agent_setup.py --workspace anima --apply --json
.\.venv\Scripts\python.exe -B server.py --open
# 服务启动后，另开终端执行
.\.venv\Scripts\python.exe -B agent_setup.py --workspace anima --verify --json
```

默认只检查。脚本从已运行的选片台、保存的连接、可识别的本机 ComfyUI Python 进程或默认端口 8188 获取地址。指定 `--comfy-url` 优先。检查常用目录、COMFYUI_HOME、`--comfy-dir` 以及可见的 Python 进程路径，不扫描全盘。路径和显卡信息仅供参考，可能识别不到便携版或特殊启动器。模型列表以 ComfyUI 接口为准。

| 选项 | 作用 |
| --- | --- |
| `--workspace auto` | 默认检查两库，有一套可用即可。可改为 anima、moss 或要求两套的 all。 |
| `--data` / `--port` | 指定选片台数据目录或端口。端口冲突时查看 suggested_port。 |
| `--apply` | 停服备份后使用。保存连接并为通过检查的库修正同名模型路径。建议指定单库。已有采样参数和模板保留，图库初始化可能执行正常版本迁移。 |
| `--verify` | 同时验证运行中的连接与两个画风库接口，不上传图片、不提交任务。 |
| `--json` | 单行 JSON 便于脚本读取。退出码 0 表示所需检查通过，1 表示工作流待处理，2 表示环境、连接或端口异常。 |

检查会读取已保存的工作流。若有多个同名候选或权重改过名，请手选。只有 ComfyUI 提供的文件名和节点可被检查，实际兼容性和显存需求仍需试跑。详细流程见 [AGENTS.md](../AGENTS.md)。

## 检查安装

在项目目录运行下列命令。只检查一套时传入 `anima` 或 `moss`，省略参数会检查两套。

```powershell
.\.venv\Scripts\python.exe check_comfy.py anima
.\.venv\Scripts\python.exe check_comfy.py moss --comfy-url http://127.0.0.1:8188
```

脚本使用当前数据目录保存的 ComfyUI 地址，可用 `--data` 或 `--comfy-url` 指定。它只检查模板与节点目录，不提交任务。若已在界面另选文件，在「工作流」点「刷新列表」核对当前选择。通过后用一张图试跑，验证权重可加载且显存足够。

## 常见问题

| 现象 | 处理 |
| --- | --- |
| 选片台显示离线 | 确认 ComfyUI 已启动，检查端口。地址有变化时用 `.\.venv\Scripts\python.exe server.py --comfy-url http://127.0.0.1:8189 --open`，按实际端口修改。 |
| 端口 8190 已占用 | 用 `.\.venv\Scripts\python.exe server.py --port 8192 --open`，停服时使用相同数据目录。 |
| 缺少节点或文件 | 查看 ComfyUI 启动日志中的导入错误，核对模型版本、目录及文件名，然后重新运行检查脚本。 |
| 显存不足 | 先关闭其他 GPU 任务，再降低模板节点 7 的宽高。模型、精度、分辨率和参考图数量都会影响峰值。 |
| 失败后队列不再前进 | 在「最近任务」查看失败原因，修复后到队列恢复并重试。 |
| Pixiv 无法访问 | 改用本地导入。遇到登录、限流或权限限制时停止采集。 |

## 其他系统

启动脚本面向 Windows。其他系统可尝试以下命令，尚未在 Linux 或 macOS 做完整出图验证。

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python check_comfy.py anima
.venv/bin/python server.py --open
# 从另一个终端停止服务
.venv/bin/python server.py --stop
```
