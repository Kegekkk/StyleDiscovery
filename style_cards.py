"""Versioned StyleDiscovery PNG cards. Only validated widget values cross the boundary."""
import base64
from hashlib import sha256
from io import BytesIO
import struct
from typing import Literal
from zlib import crc32

import httpx
from fastapi import Form, HTTPException, Response, UploadFile
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from check_comfy import FILES, file_matches, plan_workflow
from preferences import RenderSettings, fetch_catalog, workflow_choices

MAX_BYTES = 32 * 1024 * 1024
MAX_MANIFEST = 256 * 1024
PNG = b"\x89PNG\r\n\x1a\n"
CHUNK = b"sdCa"  # ancillary, private, immediately after the standard IHDR
HEADER = 33


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Recipe(Strict):
    strength: float = Field(ge=0, le=2)
    workflow_settings: RenderSettings
    positive: str | None = Field(default=None, min_length=1, max_length=20000)
    negative: str | None = Field(default=None, max_length=20000)
    seed: int | None = Field(default=None, ge=0, le=2**53 - 1)

    @model_validator(mode="after")
    def valid_prompt(self):
        if ((self.positive is None) != (self.negative is None)
                or self.positive is not None and not self.positive.strip()):
            raise ValueError("提示词不完整")
        return self


class Share(Strict):
    name: str = Field(min_length=1, max_length=80)
    author: str = Field(default="", max_length=60)
    tags: str = Field(default="", max_length=160)
    pixiv_id: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,17}$")
    recipe: Recipe

    @model_validator(mode="after")
    def valid_text(self):
        if not self.name.strip() or not (self.name + self.author + self.tags).isprintable():
            raise ValueError("请检查画风卡文字")
        return self


class Card(Share):
    version: Literal[1]
    workspace: Literal["anima", "moss"]
    source_digest: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def compatible(self):
        if self.workspace == "anima" and self.recipe.workflow_settings.pixel_decoder:
            raise ValueError("Anima 不支持 Pixel Decoder")
        return self


def is_card(data):
    return data.startswith(PNG) and data[HEADER+4:HEADER+8] == CHUNK


def pixels(data, *, preview=False):
    """Decode static pixels only. Never forward EXIF, ComfyUI JSON or nested cards."""
    try:
        with Image.open(BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as image:
            if image.width * image.height > 40_000_000 or getattr(image, "is_animated", False):
                raise ValueError("仅接受 4000 万像素以内的静态图")
            if preview:
                image.thumbnail((800, 800))
            mode = "RGBA" if not preview and ("A" in image.getbands() or "transparency" in image.info) else "RGB"
            clean = ImageOps.exif_transpose(image).convert(mode)
            clean.info.clear()
            out = BytesIO()
            if preview:
                clean.save(out, "JPEG", quality=88)
            else:
                clean.save(out, "PNG", compress_level=3)
            return out.getvalue()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError, OverflowError) as exc:
        raise ValueError("无法读取画风卡图片，请检查文件格式、完整性与尺寸") from exc


def pack(card, original, cover=None):
    reference = pixels(original)
    visible = pixels(cover) if cover is not None else reference
    meta = card.model_dump_json(exclude_none=True).encode()
    if len(meta) > MAX_MANIFEST or len(visible) + len(meta) + len(reference) + 16 > MAX_BYTES:
        raise ValueError("画风卡超过 32 MB，请缩小封面或参考图")
    body = CHUNK + struct.pack(">I", len(meta)) + meta + reference
    chunk = struct.pack(">I", len(body)-4) + body + struct.pack(">I", crc32(body))
    return visible[:HEADER] + chunk + visible[HEADER:]


def unpack(data):
    if len(data) > MAX_BYTES or len(data) < 49 or not is_card(data) or data[8:16] != b"\0\0\0\rIHDR":
        raise ValueError("没有找到画风卡数据，请使用未经压缩的原始 PNG 文件")
    size = int.from_bytes(data[33:37], "big")
    end = 41 + size
    n = int.from_bytes(data[41:45], "big")
    if (not 0 < n <= MAX_MANIFEST or end <= 45 + n or end+4 >= len(data)
            or crc32(data[37:end]) != int.from_bytes(data[end:end+4], "big")):
        raise ValueError("画风卡长度或校验值错误，请重新获取原文件")
    try:
        card = Card.model_validate_json(data[45:45+n])
    except ValidationError as exc:
        raise ValueError("画风卡版本或参数不受支持") from exc
    visible = data[:HEADER] + data[end+4:]
    try:
        with Image.open(BytesIO(visible), formats=["PNG"]) as im:
            im.verify()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, struct.error) as exc:
        raise ValueError("画风卡封面损坏") from exc
    return card, pixels(data[45+n:end]), pixels(visible, preview=True)


def portable(recipe):
    # Relative model subfolders are installation-specific. Keep only filenames.
    settings = recipe.workflow_settings.model_dump()
    def basename(name):
        return name.replace("\\", "/").rsplit("/", 1)[-1]
    for key in FILES:
        settings[key] = basename(settings[key])
    for layer in settings["loras"]:
        layer["lora_name"] = basename(layer["lora_name"])
    if decoder := settings["pixel_decoder"]:
        decoder["pid_name"] = basename(decoder["pid_name"])
    recipe.workflow_settings = RenderSettings.model_validate(settings)


def match_dependencies(card, template, catalog):
    """Map unique model filenames including LoRAs and the optional decoder."""
    settings = card.recipe.workflow_settings.model_dump()
    options = workflow_choices(template, catalog)
    for layer in settings["loras"]:
        matches = file_matches(layer["lora_name"], options["loras"]["files"])
        if len(matches) == 1:
            layer["lora_name"] = matches[0]
    if decoder := settings["pixel_decoder"]:
        matches = file_matches(decoder["pid_name"], options["pixel_decoder"]["files"])
        if len(matches) == 1:
            decoder["pid_name"] = matches[0]
    plan = plan_workflow(card.workspace, template, settings, catalog)
    card.recipe.workflow_settings = RenderSettings.model_validate(settings | plan["changes"])
    return plan["issues"]


def as_image(data):
    return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")


def install_card_routes(app, lib, client):
    workspace = "moss" if lib.prefix else "anima"

    def write_recipe(iid, recipe):
        try:
            lib.set_recommendation(iid, recipe.model_dump(exclude_none=True) if recipe else None)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"ok": True}

    @app.post("/api/styles/{iid}/recommendation")
    def save_recipe(iid: int, recipe: Recipe):
        return write_recipe(iid, recipe)

    @app.post("/api/styles/{iid}/recommendation/clear")
    def clear_recipe(iid: int):
        return write_recipe(iid, None)

    @app.post("/api/styles/{iid}/card")
    def export(iid: int, manifest: str = Form(), cover: UploadFile | None = None):
        row = lib.style_reference(iid)
        if not row:
            raise HTTPException(404, "画风不存在")
        try:
            options = Share.model_validate_json(manifest)
            portable(options.recipe)
            ref = (lib.media / row["file"]).read_bytes()
            visible = cover.file.read(MAX_BYTES + 1) if cover else None
            if visible and len(visible) > MAX_BYTES:
                raise ValueError("封面超过 32 MB")
            card = Card(**options.model_dump(), version=1, workspace=workspace, source_digest=sha256(ref).hexdigest())
            data = pack(card, ref, visible)
        except ValidationError as exc:
            raise HTTPException(422, "请检查画风名称、提示词和工作流设置") from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return Response(data, media_type="image/png", headers={
            "Content-Disposition": f'attachment; filename="StyleDiscovery-{iid}.sdcard.png"'})

    @app.post("/api/cards/{action}")
    def process(action: Literal["preview", "import"], file: UploadFile,
                mode: Literal["full", "reference"] = "full", prompts: bool = False,
                seed: bool = False, loras: bool = True):
        try:
            card, ref, preview = unpack(file.file.read(MAX_BYTES + 1))
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc
        compatible = card.workspace == workspace
        if not loras:
            card.recipe.workflow_settings.loras = []
        issues = []
        if not compatible:
            issues.append(f"此卡来自 {card.workspace}，当前库仅可导入参考图")
        elif action == "preview" or mode == "full":
            try:
                issues = match_dependencies(card, lib.workflow.graph, fetch_catalog(client))
            except (httpx.HTTPError, ValueError, KeyError, AttributeError, TypeError):
                issues.append("未能检查 ComfyUI 依赖。可先保存参数，上线后再核对文件")
        if action == "preview":
            return dict(card=card.model_dump(exclude={"source_digest"}, exclude_none=True),
                        preview=as_image(preview), reference=as_image(pixels(ref, preview=True)),
                        issues=issues, compatible=compatible)
        if not compatible and mode == "full":
            raise HTTPException(422, issues[0])
        origin = dict(kind="card", author=card.author, title=card.name, card_tags=card.tags,
                      workspace=card.workspace)
        if card.pixiv_id:
            origin.update(id=card.pixiv_id, url="https://www.pixiv.net/artworks/"+card.pixiv_id)
        recipe = None
        if mode == "full":
            recipe = card.recipe.model_dump(exclude_none=True)
            if not prompts:
                recipe.pop("positive", None)
                recipe.pop("negative", None)
            if not seed:
                recipe.pop("seed", None)
        try:
            status, iid = lib.add("StyleCard.png", ref, display_name=card.name, origin=origin,
                                  recommendation=recipe, source_digest=card.source_digest,
                                  card_preview=preview if mode == "full" else None)
        except (OSError, ValueError) as exc:
            raise HTTPException(422, "无法保存画风卡") from exc
        return {status: [iid], "issues": issues}
