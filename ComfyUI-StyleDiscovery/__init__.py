import asyncio
import ipaddress
from urllib.parse import urlsplit

import numpy as np
import torch
from aiohttp import web
from PIL import Image, ImageOps
from comfy_api.latest import ComfyExtension, io
from server import PromptServer

from .catalog import CatalogError, catalog, resolve
from .mixer import StyleDiscoveryMixer

WEB_DIRECTORY = "./web"


class StyleDiscoveryLoader(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="StyleDiscoveryLoader",
            display_name="Style Discovery Loader · 画风选择（旧版）",
            is_deprecated=True,
            category="Style Discovery",
            description="浏览 Anima 和 MOSS 画风。可预览生成效果，IMAGE 始终输出画风参考原图。",
            inputs=[
                io.String.Input("style_key", default="", socketless=True, dynamic_prompts=False),
                io.Float.Input("strength", display_name="画风强度", default=1.0, min=0, max=2, step=0.05,
                               tooltip="将 STRENGTH 连接到 SnapRef 的相应强度输入后生效。"),
            ],
            outputs=[io.Image.Output(display_name="IMAGE"), io.Float.Output(display_name="STRENGTH"),
                     io.String.Output(display_name="STYLE_NAME")],
        )

    @classmethod
    def fingerprint_inputs(cls, style_key, **kwargs):
        path, name = resolve(style_key)
        stat = path.stat()
        return (name, stat.st_size, stat.st_mtime_ns)

    @classmethod
    def validate_inputs(cls, style_key):
        try:
            resolve(style_key)
        except CatalogError as exc:
            return str(exc)
        return True

    @classmethod
    def execute(cls, style_key, strength):
        path, name = resolve(style_key)
        with Image.open(path, formats=["PNG", "JPEG", "WEBP"]) as im:
            rgb = ImageOps.exif_transpose(im).convert("RGB")
            pixels = np.array(rgb, dtype=np.float32) / 255.0
        return io.NodeOutput(torch.from_numpy(pixels).unsqueeze(0), float(strength), name)


def local_only(request):
    if (not request.remote or not ipaddress.ip_address(request.remote).is_loopback
            or urlsplit("//" + request.host).hostname not in ("127.0.0.1", "localhost", "::1")):
        raise web.HTTPForbidden(text="请在本机使用 127.0.0.1 或 localhost 打开 ComfyUI")


async def list_styles(request):
    local_only(request)
    try:
        items = await asyncio.to_thread(catalog, request.match_info["space"])
    except CatalogError as exc:
        raise web.HTTPBadRequest(text=str(exc)) from exc
    return web.json_response(items, headers={"Cache-Control": "no-store"})


async def preview(request):
    local_only(request)
    try:
        path, _ = await asyncio.to_thread(resolve, request.query.get("key"), request.query.get("view", "ref"),
                                          request.query.get("thumb") == "1")
    except CatalogError as exc:
        raise web.HTTPNotFound(text=str(exc)) from exc
    return web.FileResponse(path, headers={"Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff"})


class StyleDiscoveryExtension(ComfyExtension):
    async def on_load(self):
        routes = PromptServer.instance.routes
        routes.get("/style-discovery/catalog/{space}")(list_styles)
        routes.get("/style-discovery/preview")(preview)

    async def get_node_list(self):
        return [StyleDiscoveryLoader, StyleDiscoveryMixer]


async def comfy_entrypoint():
    return StyleDiscoveryExtension()
