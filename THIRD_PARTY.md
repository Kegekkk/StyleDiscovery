# 第三方组件与素材来源

Style Discovery 自有代码采用 [Apache-2.0](LICENSE)，与 [ArcAnima/SnapRef 的代码许可证](https://github.com/ArcAnima/SnapRef/blob/main/LICENSE)一致。仓库不打包 ComfyUI、节点实现、Python 依赖、模型权重或上游示例图。请分别查看实际安装版本的条款。

## 运行服务与模型

| 项目 | 用途 | 上游条款 |
| --- | --- | --- |
| [ComfyUI](https://github.com/Comfy-Org/ComfyUI) | 独立运行，通过 HTTP 和 WebSocket 调用 | [GPL v3](https://github.com/Comfy-Org/ComfyUI/blob/master/LICENSE) |
| [SnapRef](https://github.com/ArcAnima/SnapRef) | Anima 节点及 [Moss 节点](https://github.com/ArcAnima/SnapRef/tree/main/comfyui_nodes/snapref_moss) | [Apache-2.0](https://github.com/ArcAnima/SnapRef/blob/main/LICENSE) |
| [Anima Base 1.0](https://huggingface.co/circlestone-labs/Anima) | Anima 基础模型 | [CircleStone Labs 非商业许可](https://huggingface.co/circlestone-labs/Anima/tree/main)，请同时查看模型卡及上游附加条款 |
| [SnapRef v3](https://huggingface.co/0ppxnhximxr/snapref-v3) | Anima 参考适配器 | CircleStone Labs Non-Commercial License v1.2，见[权重声明](https://huggingface.co/0ppxnhximxr/snapref-v3/blob/main/NOTICE.txt) |
| [MOSS-Image Base](https://huggingface.co/OpenMOSS-Team/MOSS-Image-Base) | Moss 基础模型 | [Comfy-Org 打包仓库](https://huggingface.co/Comfy-Org/MOSS-Image)标注 Apache-2.0 |
| [SnapRef Moss v4](https://huggingface.co/0ppxnhximxr/SnapRef-Moss-v4) | Moss 参考适配器 | Apache-2.0 |
| [Flux2 Pixel Decoder](https://huggingface.co/NekoPatsu/Flux2VAE-to-PixelDecoder#license) | Moss 可选出图解码器 | NekoPatsu 的 ComfyUI 节点和 LitePiD 权重采用 MIT。FullPiD 权重沿用上游 FLUX.2 VAE 的许可条款。 |
| [isnetis](https://huggingface.co/skytnt/anime-seg) | Moss 人物参考的可选抠图组件 | [上游说明](https://github.com/ArcAnima/SnapRef/blob/main/comfyui_nodes/snapref_moss/README.md)标注 Apache-2.0，节点可能在首次使用时下载 |

编码器、VAE 和替代权重请按各自来源核对许可。应用的代码许可不授予模型商用权。使用 Anima 或 SnapRef v3 前，尤其要核对非商业限制。

## 工作流与演示

- `workflow.json` 参考 [SnapRef v3 的双角色 Mix 示例](https://huggingface.co/0ppxnhximxr/snapref-v3)改写。此处使用 API 节点图、FP8 适配器、画风模式、动态角色绑定、独立提示词与预览输出。原始素材与画布不随附。
- `workflow.moss.json` 使用 [SnapRef Moss v4 节点接口](https://github.com/ArcAnima/SnapRef/tree/main/comfyui_nodes/snapref_moss)，配置 Base BF16、跳层引导和独立分支强度。详见 [NOTICE](NOTICE)。
- 文档演示使用为本项目生成的海岸插画和本机测试结果。第三方权利由原权利人保留。采集或发布其他图片前，请确认作品授权及[平台规则](https://policies.pixiv.net/)。

## Python 运行依赖

下表按本次测试环境的包元数据整理。实际安装以 [requirements.txt](requirements.txt) 和相应版本的许可证为准。

| 项目 | 许可证 |
| --- | --- |
| [FastAPI](https://github.com/fastapi/fastapi)、[Pydantic](https://github.com/pydantic/pydantic) | MIT |
| [Uvicorn](https://github.com/encode/uvicorn)、[HTTPX](https://github.com/encode/httpx)、[websockets](https://github.com/python-websockets/websockets) | BSD-3-Clause |
| [Pillow](https://github.com/python-pillow/Pillow) | MIT-CMU |
| [python-multipart](https://github.com/Kludex/python-multipart) | Apache-2.0 |
