<img src="docs/logo.svg" width="56" alt="Style Discovery">

# Style Discovery

[简体中文](README.md) · [Demo](docs/demo.gif) · [Model file paths](docs/setup.md#默认目录) · [License and credits](THIRD_PARTY.md)

Compare reference styles in ComfyUI while keeping the prompt, seed and strength fixed. Rate the results, reroll your favorites across multiple scenes, and export the exact workflow for a previous image. The interface is in Chinese.

![Style Discovery gallery with two styles selected and workflow settings on the right](docs/main.png)

Anima and MOSS-Image have separate galleries and generation settings. They share a character library and one serial GPU queue. Combine up to seven styles with character references, with a maximum of eight images per job.

## Choose styles on the ComfyUI canvas

The optional [ComfyUI-StyleDiscovery node](ComfyUI-StyleDiscovery/) lets you preview both galleries, switch styles and load saved blends. It reads the local library in read-only mode and works while the Style Discovery server is stopped.

[Download the source](https://github.com/Kegekkk/StyleDiscovery/archive/refs/heads/main.zip) and copy only the `ComfyUI-StyleDiscovery` subfolder into `ComfyUI/custom_nodes/`. In the copied folder, duplicate `config.example.json` as `config.json` and set `data_dir` to your Style Discovery `data` directory. Restart ComfyUI, refresh the browser and search for **Style Discovery**. Applying references to a model also requires the matching SnapRef nodes and weights.

## Install with a local agent

> Install and start the latest release of https://github.com/Kegekkk/StyleDiscovery using AGENTS.md. Reuse my ComfyUI installation and models. Configure one available workspace, ask before downloading large weights, verify the installation and give me the local URL.

With Python 3.11+, run `python -B agent_setup.py --install --json` from the project root to install dependencies in .venv and inspect the environment. [Agent guide](AGENTS.md) · [Check options](docs/setup.md#agent-安装助手)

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

## Share a style card

Open a style, adjust the workflow and strength, and choose **保存当前参数** to save its recommendation. In batch mode, **使用画风推荐参数** combines those settings with your own prompts, seed and character references.

Choose **分享画风卡** to export a PNG with a plain or labeled cover. Both variants embed the reference image. Only share images you have permission to redistribute. Prompts and seed are opt-in. Send the original file without recompression. Drop it into the matching gallery to review dependencies and import it. The other gallery can import the reference alone. No model weights or character reference files are bundled.

For Discord attachments and other CORS-enabled HTTPS direct links, choose **链接导入** and paste the full URL or Markdown link. Click **预览画风卡** to review it before importing. If the link expires, copy a fresh one. If the site blocks access or redirects, download the original PNG and drop it into the gallery.

![Style card export](docs/style-card.png)

## Choose models and sampling settings

Open **工作流** in the generation panel. Refresh the ComfyUI list and choose a diffusion model, CLIP, VAE and SnapRef adapter. Use **显示全部底模** for custom filenames. The filter uses filenames and directories, so check architecture compatibility separately. Adjust width and height in multiples of 16, steps, CFG, sampler, scheduler, denoise and fidelity. Each workspace saves its own settings. Queued jobs retain their snapshots. A reroll in the detail view can override historical settings without changing workspace defaults.

![Model selectors and sampling controls](docs/workflow.png)

The gear next to ComfyUI opens connection settings. Test the server URL and local port, save, then run **Stop.cmd** and **Start.cmd**. Both workspaces share this connection. Command-line flags override saved settings for one launch.

### LoRA stacks

Open **生成设置 → 工作流 → 添加 LoRA**. Choose up to eight compatible files from ComfyUI, set model and CLIP strengths independently, and use the arrows to change their order. CLIP defaults to zero. Each gallery has its own stack. Queued jobs, historical rerolls and workflow exports retain their original layers.

### Optional Flux2 Pixel Decoder for Moss

In the Moss workspace, open **工作流**, enable **Flux2 Pixel Decoder**, select a weight and precision, then save. The switch defaults to off. SnapRef keeps the regular VAE for reference encoding. Only output decoding changes. The 2× variants double both dimensions at decode time, so keep the sampling dimensions unchanged. See the [installation guide and screenshot](docs/setup.md#flux2-pixel-decoder) and [upstream model page](https://huggingface.co/NekoPatsu/Flux2VAE-to-PixelDecoder).

## Character references and bulk import

In **角色库**, importing files creates one character per file. Open a portrait and use **添加参考图** for more views of the same character. Choose references in the generation panel, adjust each weight, and compare several styles with the same seed. Multi-character mode uses one image per person. Anima supports two people and Moss supports up to seven, with eight total reference images including styles.

Open **素材采集** to scan a local folder or publicly accessible, all-ages Pixiv illustrations where permitted. Choose rankings or **Pixiv 关键词** for a keyword search by partial tag, exact tag or title and description. Filter by dimensions, tags and artist, set limits, and preview with **预扫描** before importing with **立即入库**. Optional daily scans require the local server to stay running. Automatic generation uses saved defaults for newly imported items only.

![Moss reference comparison](docs/preview.png)

## Data and licensing

Stop the service before backing up the entire `data/` folder. Generation sends images to the configured ComfyUI instance, which keeps copies under `input/StyleDiscovery/`. Use trusted local services only. Optional Pixiv collection requires permission under the [platform rules](https://policies.pixiv.net/) and the rights to use the artwork.

The original application code is licensed under [Apache-2.0](LICENSE). **Anima and SnapRef v3 weights have separate non-commercial terms.** No weights are included. See [third-party terms](THIRD_PARTY.md) and [workflow attribution](NOTICE).
