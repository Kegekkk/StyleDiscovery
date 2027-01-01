"""All graph bindings and ComfyUI protocol details live here."""
import json
from pathlib import Path
import time
from uuid import uuid4

import httpx
from preferences import LORA_FIELDS, lora_nodes
from roles import check_selection, references


class Workflow:
    def __init__(self, path: Path):
        graph = json.loads(path.read_text(encoding="utf-8-sig"))
        nodes = {k: v["inputs"] for k, v in graph.items()}
        self.model = nodes["1"]["unet_name"]
        self.adapter = nodes["8"]["adapter"]
        self.moss = graph["8"]["class_type"] == "SnapRefMoss"
        self.defaults = dict(positive=nodes["5"]["text"], negative=nodes["6"]["text"],
                             seed=nodes["9"]["seed"], strength=nodes["8"]["strength"])
        self.graph = graph

    @staticmethod
    def bind(graph, reference, params, character_paths=(), extra=()):
        snap = graph["8"]["inputs"]
        moss = graph["8"]["class_type"] == "SnapRefMoss"
        refs = references(params)
        styles = [(reference, params["strength"]), *extra]
        multi = check_selection(refs, moss, len(styles))
        chars = [(path, ref["strength"]) for path,ref in zip(character_paths,refs,strict=True)]
        snap["mode"] = "Mix" if chars else "Style"
        snap["multi_character" if moss else "two_characters"] = multi
        if chars or moss and extra:
            snap["mix_roles"] = ",".join(["char"] * len(chars) + ["style"] * len(styles))
        if moss:
            # Single images use v4's branch gain. With several pictures in a
            # branch, expose one weight per picture and keep its gain neutral.
            snap["strength"] = 1.0 if chars or extra else params["strength"]
            if chars:
                snap.update(style_share=-1.0,
                            character_strength=chars[0][1] if len(chars)==1 else 1.0,
                            style_strength=1.0 if extra else params["strength"])
        for slot, (path, weight) in enumerate(chars + styles, 1):
            suffix = f"_{slot}" if moss or slot>1 else ""
            snap["reference"+suffix] = path
            if moss:
                count = len(chars) if slot<=len(chars) else len(styles)
                snap["weight"+suffix] = weight if count>1 else 1.0
            else:
                snap["strength"+suffix] = weight
        graph["5"]["inputs"]["text"] = params["positive"]
        graph["6"]["inputs"]["text"] = params["negative"]
        graph["9"]["inputs"]["seed"] = params["seed"]
        return graph

    @staticmethod
    def export_fields(graph):
        """Address values by node and input, never by a global string substitution."""
        fields = {
            "positive": ("5", "text"), "negative": ("6", "text"),
            "width": ("7", "width"), "height": ("7", "height"),
            "seed": ("9", "seed"), "steps": ("9", "steps"), "cfg": ("9", "cfg"),
            "sampler": ("9", "sampler_name"), "scheduler": ("9", "scheduler"),
            "denoise": ("9", "denoise"), "model": ("1", "unet_name"),
            "adapter": ("8", "adapter"), "fidelity": ("8", "fidelity"),
        }
        for index, (node, _) in enumerate(lora_nodes(graph), 1):
            for field in LORA_FIELDS:
                fields[f"{field}_{index}"] = (node, field)
        if graph.get("14", {}).get("class_type") == "Flux2PixelDecoderLoader":
            fields.update(pid_name=("14", "pid_name"), pid_precision=("14", "precision"))
        moss = graph["8"]["class_type"] == "SnapRefMoss"
        snap = graph["8"]["inputs"]
        roles = snap.get("mix_roles","").split(",")
        groups = {"character": [], "style": []}
        for slot in range(1,9):
            suffix = f"_{slot}" if moss or slot>1 else ""
            name = "reference"+suffix
            if snap.get(name) in (None, "", "none"):
                continue
            char = snap["mode"]=="Mix" and (roles[slot-1]=="char" if slot<=len(roles) and roles[slot-1] else slot==1)
            groups["character" if char else "style"].append((name,suffix))
        for group, slots in groups.items():
            key = "character_strength" if group=="character" else "strength"
            for index,(name,suffix) in enumerate(slots,1):
                tag = "" if index==1 else f"_{index}"
                weight = "strength"+suffix
                if moss:
                    weight = "weight"+suffix if len(slots)>1 else (
                        group+"_strength" if snap["mode"]=="Mix" else "strength")
                fields[group+tag] = ("8",name)
                fields[key+tag] = ("8",weight)
        return {key: pair for key, pair in fields.items() if pair[1] in graph[pair[0]]["inputs"]}

    @staticmethod
    def export(graph, placeholders):
        fields = Workflow.export_fields(graph)
        seen = set()
        for key, token in placeholders.items():
            if key not in fields:
                raise ValueError("当前工作流不支持此占位字段 · " + key)
            if not token.strip() or len(token) > 128 or token in seen:
                raise ValueError("占位符不能为空、重复或超过 128 个字符")
            seen.add(token)
            node, name = fields[key]
            graph[node]["inputs"][name] = token
        return graph


class Execution:
    """Optional live telemetry for one prompt. HTTP still owns job completion."""
    def __init__(self, run_id):
        self.run_id = run_id
        self.client_id = uuid4().hex
        self.socket = None
        self.stage = "preparing"
        self.started = self.first_step = None
        self.step = self.steps = self.sample_remaining = None

    def listen(self, url):
        try:
            from websockets.sync.client import connect
            ws = url.rstrip("/").replace("http", "ws", 1)
            self.socket = connect(f"{ws}/ws?clientId={self.client_id}", open_timeout=1.5,
                                  close_timeout=0.3, max_size=8 << 20, max_queue=64, compression=None)
        except Exception:
            # Remote deployments may expose HTTP only.
            self.socket = None

    def close(self):
        if self.socket:
            try:
                self.socket.close()
            except Exception:
                pass
            self.socket = None

    def running(self):
        if self.started is None:
            self.started = time.monotonic()
            self.stage = "running"

    def event(self, message, pid):
        data = message.get("data")
        if not isinstance(data, dict) or data.get("prompt_id") != pid:
            return
        kind = message.get("type")
        if kind in ("execution_start", "executing", "progress"):
            self.running()
        node = str(data.get("node"))
        if kind == "executing":
            self.stage = {"5":"encoding", "6":"encoding", "8":"reference", "9":"sampling",
                          "14":"decoding", "10":"decoding", "11":"saving", "None":"saving"}.get(node, "running")
        if kind == "progress" and node == "9":
            value, total = data.get("value"), data.get("max")
            if type(value) is not int or type(total) is not int or not 0 < value <= total:
                return
            self.stage = "sampling"
            self.step, self.steps = value, total
            now = time.monotonic()
            if self.first_step is None:
                self.first_step = (now, value)
            start, initial = self.first_step
            if value > initial and now - start >= 1:
                self.sample_remaining = (now - start) * (total - value) / (value - initial)

    def read(self, pid):
        if not self.socket:
            return
        try:
            for _ in range(128):
                message = self.socket.recv(timeout=0)
                if isinstance(message, str):
                    self.event(json.loads(message), pid)
        except TimeoutError:
            pass
        except Exception:
            self.close()
            self.step = self.steps = self.sample_remaining = None
            if self.started is not None:
                self.stage = "running"

    def elapsed(self):
        return round(time.monotonic() - self.started, 1) if self.started is not None else None

    def snapshot(self):
        return dict(id=self.run_id, stage=self.stage, elapsed=self.elapsed(), step=self.step,
                    steps=self.steps, sample_remaining=self.sample_remaining)


class Comfy:
    def __init__(self, url):
        self.url = url
        self.client = httpx.Client(base_url=url, timeout=45, trust_env=False)

    def device(self):
        stats = self.client.get("/system_stats", timeout=4).raise_for_status().json()
        if not isinstance(stats, dict) or not isinstance(stats.get("devices"), list):
            raise ValueError("无效的 ComfyUI 状态")
        gpu = (stats.get("devices") or [{}])[0]
        return gpu.get("name", "ComfyUI").split(" : ")[0].removeprefix("cuda:0 ")

    def upload(self, path):
        with path.open("rb") as image:
            response = self.client.post("/upload/image", files={"image": (path.name, image)},
                                        data={"type": "input", "subfolder": "StyleDiscovery"})
        result = response.raise_for_status().json()
        return "/".join(filter(None, [result.get("subfolder"), result["name"]]))

    def submit(self, graph, execution):
        payload = {"prompt": graph}
        if execution.socket:
            payload["client_id"] = execution.client_id
        response = self.client.post("/prompt", json=payload)
        if response.is_error:
            raise RuntimeError(f"ComfyUI {response.status_code} · {response.text[:900]}")
        return response.json()["prompt_id"]

    def poll(self, pid):
        history = self.client.get(f"/history/{pid}").raise_for_status().json()
        record = history.get(pid)
        if not record:
            q = self.client.get("/queue").raise_for_status().json()
            for key, stage in (("queue_running", "running"), ("queue_pending", "waiting")):
                if any(row[1] == pid for row in q.get(key, [])):
                    return stage, None
            return "missing", None
        status = record.get("status", {})
        if status.get("status_str") == "error":
            for event, data in reversed(status.get("messages", [])):
                if event == "execution_error":
                    raise RuntimeError(f'{data.get("node_type", "")} · {data.get("exception_message", "执行失败")}')
            raise RuntimeError("ComfyUI 已中断或执行失败")
        images = record.get("outputs", {}).get("11", {}).get("images")
        if not images:
            raise RuntimeError("工作流未返回图片，请检查输出节点 11")
        params = {k: v for k, v in images[0].items() if k in ("filename", "subfolder", "type")}
        return "done", self.client.get("/view", params=params).raise_for_status().content
