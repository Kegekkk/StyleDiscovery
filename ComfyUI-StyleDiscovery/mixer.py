"""In-memory bridge to the SnapRef extensions already registered in ComfyUI."""
import sys
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageOps

import folder_paths
import nodes
from comfy_api.latest import io
from comfy_execution.graph_utils import ExecutionBlocker

from .catalog import CatalogError, references


def adapter_choices():
    choices = {}
    for name in folder_paths.get_filename_list("loras"):
        lower = name.lower()
        if "moss" in lower and "snapref" in lower:
            choices["MOSS / loras/" + name] = ("moss", "loras/" + name)
        elif "snapref" in lower or "anima_ref_kv" in lower:
            choices["Anima / " + name] = ("anima", name)
    if "snapref_moss" in folder_paths.folder_names_and_paths:
        for name in folder_paths.get_filename_list("snapref_moss"):
            choices["MOSS / " + name] = ("moss", name)
    return choices


def backend(adapter):
    choice = adapter_choices().get(adapter)
    if not choice:
        raise CatalogError("找不到选定的 SnapRef 权重，请刷新节点并重新选择适配器")
    family, filename = choice
    node_id = "SnapRef" if family == "anima" else "SnapRefMoss"
    cls = nodes.NODE_CLASS_MAPPINGS.get(node_id)
    if cls is None:
        raise CatalogError(f"请先安装或启用 {node_id} 节点")
    module = sys.modules[cls.__module__]
    required = ("_mix_apply",) if family == "anima" else ("_apply", "Picture", "IM")
    if not all(hasattr(module, name) for name in required):
        raise CatalogError(f"{node_id} 接口不兼容，请检查插件版本")
    return family, filename, module


def style_image(path):
    with Image.open(path, formats=["PNG", "JPEG", "WEBP"]) as im:
        pic = ImageOps.exif_transpose(im)
        if pic.mode in ("RGBA", "LA", "P"):
            rgba = pic.convert("RGBA")
            pic = Image.new("RGB", rgba.size, "white")
            pic.paste(rgba, mask=rgba.getchannel("A"))
        return torch.from_numpy(np.array(pic.convert("RGB"), dtype=np.float32) / 255.0)[None]


def anima_mix(api, model, clip, vae, adapter, refs, chars, char_weight, gain, fidelity, first):
    if clip is None:
        raise CatalogError("Anima 融合需要连接 CLIP，请从文本编码器接入 clip")
    styles = [(first if i == 0 else style_image(ref.path), "style", ref.weight * gain)
              for i, ref in enumerate(refs)]
    if not chars and len(styles) <= 3:
        # Native Style mode uses per-image linear weights and a separate log gain.
        kwargs = {}
        for i, (image, _, weight) in enumerate(styles, 1):
            kwargs["image" if i == 1 else f"image_{i}"] = image
            kwargs[f"weight_{i}"] = weight
        return api.SnapRef().apply(model=model, clip=clip, vae=vae, adapter=adapter, mode="style",
                                   ref_in_uncond=False, ref_megapixels=1.0, strength=0.0,
                                   fidelity=fidelity, **kwargs)[0]
    pictures = [(image, "char", char_weight * gain) for image in chars] + styles
    return api._mix_apply(model, clip, vae, adapter, pictures, fidelity)


def moss_mix(api, model, vae, adapter, refs, chars, char_weight, gain, fidelity):
    # Match Style Discovery's single-picture branch gain vs. multi-picture weights.
    pictures = []
    for image in chars:
        rgb = api.IM.image_to_pil(image[0].detach().float().cpu().numpy())
        pictures.append(api.Picture(rgb, None, char_weight if len(chars) > 1 else 1.0, "character"))
    for i, ref in enumerate(refs, 1):
        rgb, alpha = api.IM.open_picture(ref.path)
        pictures.append(api.Picture(rgb, alpha, ref.weight if len(refs) > 1 else 1.0, f"style_{i}"))
    roles = ["char"] * len(chars) + ["style"] * len(refs)
    mode = "Mix" if chars and refs else ("Character" if chars else "Style")
    char_gain = char_weight if len(chars) == 1 else 1.0
    style_gain = refs[0].weight if len(refs) == 1 else 1.0
    if mode != "Mix":
        gain *= char_gain if chars else style_gain
    return api._apply(model, vae, adapter, list(enumerate(pictures, 1)), gain, fidelity, "auto",
                      mode=mode, mix_roles=",".join(roles), style_share=-1.0,
                      character_strength=char_gain, style_strength=style_gain)


class StyleDiscoveryMixer(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        choices = sorted(adapter_choices()) or ["请安装 SnapRef 适配器"]
        preferred = "Anima / snapref_v3_fp8.safetensors"
        return io.Schema(
            node_id="StyleDiscoveryMixer",
            display_name="Style Discovery · 画风选择与融合",
            search_aliases=["Style Discovery Mixer", "画风融合", "画风选择", "SnapRef"],
            category="Style Discovery",
            description="按启用的画风与角色自动切换模式。可只取原图和名称。接入底模后输出应用 SnapRef 的 MODEL，未启用参考时原模型直通。",
            inputs=[
                io.Model.Input("model", optional=True, tooltip="只取原图和名称时可留空"),
                io.Vae.Input("vae", optional=True, tooltip="向模型应用参考图时需要连接"),
                io.Combo.Input("adapter", display_name="适配器", options=choices,
                               default=preferred if preferred in choices else choices[0],
                               tooltip="按底模选择 Anima 或 MOSS 适配器，图库可跨库取图。"),
                io.String.Input("recipe", default="[]", socketless=True, dynamic_prompts=False),
                io.Float.Input("strength", display_name="整体强度", default=1.0, min=0, max=2, step=0.05,
                               tooltip="同时缩放角色与画风的强度。0 关闭全部参考。"),
                io.Float.Input("fidelity", display_name="保真度", default=1.0, min=0, max=1, step=0.05),
                io.Float.Input("character_strength", display_name="角色强度", default=1.0, min=0, max=2, step=0.05,
                               tooltip="仅在连接角色图时使用，0 关闭角色参考。"),
                io.Clip.Input("clip", optional=True, tooltip="Anima 应用参考图时必接，MOSS 无需连接"),
                io.Image.Input("character", optional=True, tooltip="可选角色图，批次中的图片作为同一个角色的不同参考。"),
            ],
            outputs=[
                io.Model.Output(),
                io.Image.Output(tooltip="第一张权重大于零的画风原图。无画风时跳过该分支。"),
                io.String.Output(display_name="STYLE_NAME", tooltip="启用的画风名称，按顺序用 + 连接。"),
            ],
        )

    @classmethod
    def validate_inputs(cls, recipe):
        try:
            references(recipe)
        except CatalogError as exc:
            return str(exc)
        return True

    @classmethod
    def fingerprint_inputs(cls, recipe, adapter, **kwargs):
        refs = references(recipe)
        files = [r.path for r in refs]
        choice = adapter_choices().get(adapter)
        if choice:
            family, filename = choice
            if family == "moss" and not filename.startswith("loras/"):
                path = folder_paths.get_full_path("snapref_moss", filename)
            else:
                path = folder_paths.get_full_path("loras", filename.removeprefix("loras/"))
            if path:
                files.append(Path(path))
        return ([r.name for r in refs], [(s.st_size, s.st_mtime_ns) for s in (f.stat() for f in files)])

    @classmethod
    def execute(cls, adapter, recipe, strength, fidelity, character_strength, model=None, vae=None,
                clip=None, character=None):
        refs = references(recipe)
        image = style_image(refs[0].path) if refs else ExecutionBlocker(None)
        name = " + ".join(r.name for r in refs)
        if model is None:
            return io.NodeOutput(ExecutionBlocker("使用 MODEL 输出时请连接底模"), image, name)
        chars = []
        if character is not None and character_strength > 0:
            chars = [character[i:i + 1] for i in range(character.shape[0])]
        if not strength or (not chars and not refs):
            return io.NodeOutput(model, image, name)
        if vae is None:
            raise CatalogError("使用画风或角色参考时，请将对应底模的 VAE 接入 vae")
        if len(chars) + len(refs) > 8:
            raise CatalogError(f"当前有 {len(refs)} 张画风图和 {len(chars)} 张角色图，请将启用的参考图减少到 8 张以内")
        family, filename, api = backend(adapter)
        if family == "anima":
            result = anima_mix(api, model, clip, vae, filename, refs, chars, character_strength, strength, fidelity, image)
        else:
            result = moss_mix(api, model, vae, filename, refs, chars, character_strength, strength, fidelity)
        return io.NodeOutput(result, image, name)
