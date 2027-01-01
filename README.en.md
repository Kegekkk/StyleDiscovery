<img src="docs/logo.svg" width="56" alt="Style Discovery">

# Style Discovery

[简体中文](README.md) · [Demo](docs/demo.gif) · [Model file paths](docs/setup.md#默认目录) · [License and credits](THIRD_PARTY.md)

Compare reference styles in ComfyUI while keeping the prompt, seed and strength fixed. Rate the results, reroll your favorites across multiple scenes, and export the exact workflow for a previous image. The interface is in Chinese.

![Moss comparison view showing a reference painting, generated tram scene and saved settings](docs/preview.png)

Anima and MOSS-Image have separate galleries and generation settings. They share a character library and one serial GPU queue. Combine up to seven styles with character references, with a maximum of eight images per job.

## Quick start on Windows

1. Install Python 3.11, extract this project and run **Install.cmd**. It creates a local virtual environment. No Node.js installation is needed to run the app.
2. Install [ComfyUI](https://github.com/Comfy-Org/ComfyUI) and choose a stack below. The installer does not fetch any models. Keep both workflow JSON files in the project even if you only use one stack.
3. Start ComfyUI on `127.0.0.1:8188`. From the project folder run `.\.venv\Scripts\python.exe check_comfy.py anima` or substitute `moss` to check node availability and model filenames.
4. Run **Start.cmd** and open [Anima](http://127.0.0.1:8190/) or [Moss](http://127.0.0.1:8190/moss/). Drag in a few permitted reference images, select them and click **批量生成**. Open a result and press Space to compare. Press F to favorite it.
5. Run **Stop.cmd** to stop the server. Closing the browser leaves queued jobs running.

| Stack | Installation and files |
| --- | --- |
| Anima | Install [SnapRef](https://github.com/ArcAnima/SnapRef) and download [Anima Base 1.0](https://huggingface.co/circlestone-labs/Anima/tree/main/split_files) plus the [v3 FP8 adapter](https://huggingface.co/0ppxnhximxr/snapref-v3/tree/main). |
| Moss | Install the [Moss node](https://github.com/ArcAnima/SnapRef/tree/main/comfyui_nodes/snapref_moss) separately. Use [MOSS-Image Base BF16](https://huggingface.co/Comfy-Org/MOSS-Image/tree/main) and the [v4 FP32 adapter](https://huggingface.co/0ppxnhximxr/SnapRef-Moss-v4/tree/main). |

Match your [model directories](docs/setup.md#默认目录) to the templates or edit nodes 1, 2, 3 and 8 to use the relative names reported by ComfyUI. On other operating systems, check the path separators in the Moss template. Windows, Python 3.11, ComfyUI 0.50.0 and an RTX 4070 Ti with 12 GB were used for single-reference testing. Minimum VRAM has not been established.

## Data and licensing

Stop the service before backing up the entire `data/` folder. Generation sends images to the configured ComfyUI instance, which keeps copies under `input/StyleDiscovery/`. Use trusted local services only. Optional Pixiv collection requires permission under the [platform rules](https://policies.pixiv.net/) and the rights to use the artwork.

The original application code is licensed under [Apache-2.0](LICENSE). **Anima and SnapRef v3 weights have separate non-commercial terms.** No weights are included. See [third-party terms](THIRD_PARTY.md) and [workflow attribution](NOTICE).
