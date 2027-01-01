"""Editable template inputs and local connection preferences."""
from copy import deepcopy
from pathlib import Path
import re
import socket
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator
from roles import SelectionError

# Only literal widget inputs are editable. Never accept a client-supplied graph.
WIDGETS = {"unet_name": "1", "clip_name": "2", "vae_name": "3",
           "width": "7", "height": "7", "adapter": "8", "fidelity": "8",
           "steps": "9", "cfg": "9", "sampler_name": "9", "scheduler": "9", "denoise": "9"}
CHOICES = ("unet_name", "clip_name", "vae_name", "adapter", "sampler_name", "scheduler")
PID_LOADER = "Flux2PixelDecoderLoader"
PID_DECODE = "Flux2PixelDecoderDecode"
PID_PRECISIONS = ("fp16", "bf16", "fp32")
LORA_START = 15
MAX_LORAS = 8
LORA_FIELDS = ("lora_name", "strength_model", "strength_clip")


def lora_nodes(graph):
    for number in range(LORA_START, LORA_START + MAX_LORAS):
        node = graph.get(str(number))
        if not node or node["class_type"] != "LoraLoader":
            break
        yield str(number), node["inputs"]


def relative_choice(value):
    path = value.replace("\\", "/")
    if (not path.strip() or len(path) > 1024 or path.startswith("/") or ":" in path
            or ".." in path.split("/") or not path.isprintable()):
        raise ValueError("请选择有效的文件名或采样选项")
    return value


def is_pid_file(name):
    # The loader lists every safetensors file under models/vae, including encoders.
    filename = name.replace("\\", "/").rsplit("/", 1)[-1]
    return bool(re.fullmatch(r"flux2[-_](?:lite|full)pid.*\.safetensors", filename, re.I))


class PixelDecoder(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    pid_name: str
    precision: Literal["fp16", "bf16", "fp32"] = "fp16"

    @field_validator("pid_name")
    @classmethod
    def validate_weight(cls, name):
        if not is_pid_file(relative_choice(name)):
            raise ValueError("请选择 Flux2 Pixel Decoder 权重")
        return name


class Lora(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    lora_name: str
    strength_model: float = Field(default=1, ge=-100, le=100)
    strength_clip: float = Field(default=0, ge=-100, le=100)

    @field_validator("lora_name")
    @classmethod
    def validate_name(cls, name):
        return relative_choice(name)


class RenderSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    unet_name: str
    clip_name: str
    vae_name: str
    adapter: str
    width: int = Field(ge=64, le=8192, multiple_of=16)
    height: int = Field(ge=64, le=8192, multiple_of=16)
    steps: int = Field(ge=1, le=1000)
    cfg: float = Field(ge=0, le=100)
    sampler_name: str
    scheduler: str
    denoise: float = Field(ge=0, le=1)
    fidelity: float = Field(ge=0, le=1)
    pixel_decoder: PixelDecoder | None = None
    loras: list[Lora] = Field(default_factory=list, max_length=MAX_LORAS)

    @field_validator(*CHOICES)
    @classmethod
    def validate_choice(cls, value):
        return relative_choice(value)

    @field_validator("vae_name")
    @classmethod
    def validate_vae(cls, name):
        if is_pid_file(name):
            raise ValueError("Pixel Decoder 只能解码，请为参考图选择常规 VAE")
        return name


def read_widgets(graph, fallback=None):
    # Pre-upgrade runs may predate an optional widget such as fidelity.
    if fallback is None:
        values = {key: graph[node]["inputs"][key] for key, node in WIDGETS.items()}
    else:
        values = {key: graph.get(node, {}).get("inputs", {}).get(key, fallback[key])
                  for key, node in WIDGETS.items()}
    if graph.get("10", {}).get("class_type") == PID_DECODE:
        values["pixel_decoder"] = graph["14"]["inputs"].copy()
    values["loras"] = [{k: inputs[k] for k in LORA_FIELDS} for _, inputs in lora_nodes(graph)]
    return values


def check_decoder(template, settings):
    if settings.get("pixel_decoder") and template["8"]["class_type"] != "SnapRefMoss":
        raise SelectionError("Flux2 Pixel Decoder 仅适用于 Moss 工作流")


def configure_graph(template, values):
    check_decoder(template, values)
    graph = deepcopy(template)
    for key, node in WIDGETS.items():
        if key in values:
            graph[node]["inputs"][key] = values[key]
    # Apply both outputs in the same order before SnapRef and prompt encoding.
    if stack := values.get("loras"):
        model = graph["8"]["inputs"]["model"]
        clip = graph["5"]["inputs"]["clip"]
        for number, layer in enumerate(stack, LORA_START):
            key = str(number)
            if key in graph:
                raise SelectionError(f"模板节点 {key} 已被占用，无法添加 LoRA")
            graph[key] = {"class_type": "LoraLoader", "inputs": dict(model=model, clip=clip, **layer)}
            model, clip = [key, 0], [key, 1]
        graph["8"]["inputs"]["model"] = model
        if "clip" in graph["8"]["inputs"]:
            graph["8"]["inputs"]["clip"] = clip
        for node in ("5", "6"):
            graph[node]["inputs"]["clip"] = clip
    if decoder := values.get("pixel_decoder"):
        # SnapRef still encodes references with the original VAE at node 3.
        graph["14"] = {"class_type": PID_LOADER, "inputs": decoder.copy()}
        graph["10"] = {"class_type": PID_DECODE,
                       "inputs": {"samples": graph["10"]["inputs"]["samples"], "flux2_pid": ["14", 0]}}
    return graph


def input_options(spec, key):
    inputs = spec.get("input", {})
    field = inputs.get("required", {}).get(key) or inputs.get("optional", {}).get(key)
    if not field:
        return None
    options = field[0]
    if options == "COMBO" and len(field) > 1:
        options = field[1].get("options")
    if isinstance(options, list):
        return [v for v in options if isinstance(v, str) and v]
    return None


def fetch_catalog(client):
    prefix = "" if client.base_url.path.rstrip("/").endswith("/api") else "/api"
    response = client.get(prefix + "/object_info", timeout=30)
    if response.status_code == 404:
        response = client.get("/object_info", timeout=30)
    catalog = response.raise_for_status().json()
    if not isinstance(catalog, dict) or "KSampler" not in catalog:
        raise ValueError("无法识别 ComfyUI 节点目录")
    return catalog


def workflow_choices(template, catalog):
    options = {}
    for key in CHOICES:
        kind = template[WIDGETS[key]]["class_type"]
        options[key] = input_options(catalog.get(kind, {}), key) or []
    missing = sorted({node["class_type"] for node in template.values()} - catalog.keys())
    options["vae_name"] = [name for name in options["vae_name"] if not is_pid_file(name)]
    result = dict(options=options, missing=missing, loras=dict(
        files=input_options(catalog.get("LoraLoader", {}), "lora_name") or [],
        missing="LoraLoader" not in catalog, limit=MAX_LORAS))
    if template["8"]["class_type"] == "SnapRefMoss":
        loader = catalog.get(PID_LOADER, {})
        names = input_options(loader, "pid_name") or []
        precisions = input_options(loader, "precision") or []
        result["pixel_decoder"] = dict(
            missing=[name for name in (PID_LOADER, PID_DECODE) if name not in catalog],
            files=[name for name in names if is_pid_file(name)],
            precisions=[p for p in PID_PRECISIONS if p in precisions])
    return result


class Connection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    comfy_url: str = "http://127.0.0.1:8188"
    port: int = Field(default=8190, ge=1, le=65535)

    @field_validator("comfy_url")
    @classmethod
    def validate_url(cls, value):
        value = value.strip().rstrip("/")
        if not value or any(c.isspace() or ord(c) < 32 or c in "\\?#@" for c in value):
            raise ValueError("请填写不含账号、密码、查询参数的 ComfyUI 地址")
        if "://" not in value:
            value = "http://" + value
        parts = urlsplit(value)
        if (parts.scheme not in ("http", "https") or not parts.hostname
                or parts.port == 0 or parts.netloc.endswith(":")):
            raise ValueError("请输入有效的 HTTP 或 HTTPS 地址和端口")
        try:
            url = httpx.URL(value)
        except httpx.InvalidURL as exc:
            raise ValueError("ComfyUI 地址格式错误") from exc
        if not url.host:
            raise ValueError("ComfyUI 地址缺少主机名")
        return str(url).rstrip("/")

    @classmethod
    def load(cls, data: Path):
        path = data / "connection.json"
        return cls.model_validate_json(path.read_text(encoding="utf-8-sig")) if path.exists() else cls()

    def check_port(self, current_port):
        dest = urlsplit(self.comfy_url)
        if dest.hostname in ("localhost", "127.0.0.1", "::1") and self.port == (
                dest.port or (443 if dest.scheme == "https" else 80)):
            raise ValueError("选片台与本机 ComfyUI 不能使用同一端口")
        if self.port != current_port:
            with socket.socket() as sock:
                try:
                    sock.bind(("127.0.0.1", self.port))
                except OSError as exc:
                    raise ValueError(f"端口 {self.port} 已被占用或不可用") from exc

    def save(self, data: Path):
        temp = data / f".connection-{uuid4().hex}.tmp"
        try:
            temp.write_text(self.model_dump_json(indent=2), encoding="utf-8")
            temp.replace(data / "connection.json")
        finally:
            temp.unlink(missing_ok=True)
