"""Style Discovery: one loopback server, one serial ComfyUI worker."""
import argparse
from contextlib import asynccontextmanager, ExitStack
import json
import os
from pathlib import Path
import sqlite3
from threading import Event, Thread
import time
from typing import Literal
from uuid import uuid4
import webbrowser

import httpx
import uvicorn
from fastapi import APIRouter, FastAPI, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from comfy import Comfy, Execution, Workflow
from library import Library
from discovery import Discovery
from canvas import canvas
from collection_service import Collector, Source
from roles import SelectionError
from preferences import Connection, RenderSettings, fetch_catalog, workflow_choices
from style_cards import install_card_routes, is_card

ROOT = Path(__file__).resolve().parent
MAX_FILE = 32 * 1024 * 1024


class CharacterRef(BaseModel):
    character_id: int = Field(gt=0, le=2**53-1, strict=True)
    ref_id: int = Field(default=0, ge=0, le=2**53-1, strict=True)
    strength: float = Field(default=1.0, ge=0, le=2, allow_inf_nan=False)


class PromptPair(BaseModel):
    positive: str = Field(min_length=1, max_length=20000)
    negative: str = Field(max_length=20000)

    @field_validator("positive")
    @classmethod
    def check_positive(cls, value):
        if not value.strip():
            raise ValueError("请填写正向提示词")
        return value


class Params(PromptPair):
    workflow_settings: RenderSettings | None = None
    seed: int = Field(ge=0, le=2**53 - 1, strict=True)
    strength: float = Field(ge=0, le=2, allow_inf_nan=False)
    character_id: int | None = Field(default=None, gt=0, le=2**53 - 1, strict=True)
    character_strength: float = Field(default=1.0, ge=0, le=2, allow_inf_nan=False)
    character_refs: list[CharacterRef] = Field(default_factory=list, max_length=7)

    def snapshot(self):
        if self.character_refs:
            if self.character_id:
                raise SelectionError("请勿同时指定单图角色和角色参考列表")
            return self.model_dump(exclude={"character_id", "character_strength"}, exclude_none=True)
        fields = {"character_refs"}
        if not self.character_id:
            fields.update({"character_id", "character_strength"})
        return self.model_dump(exclude=fields, exclude_none=True)


class StyleEdit(BaseModel):
    id: int = Field(gt=0, le=2**53 - 1, strict=True)
    name: str = Field(max_length=80)


class CharacterEdit(BaseModel):
    id: int = Field(gt=0, le=2**53 - 1, strict=True)
    name: str | None = Field(default=None, max_length=80)
    archived: bool | None = Field(default=None, strict=True)


class Batch(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)


class Generate(Batch):
    params: Params
    recommended: bool = False


class RerollTarget(BaseModel):
    id: int = Field(gt=0, le=2**53-1, strict=True)
    run: int | None = Field(default=None, gt=0, le=2**53-1, strict=True)


class Reroll(BaseModel):
    recommended: bool = False
    targets: list[RerollTarget] = Field(min_length=1, max_length=500)
    params: Params | None = None
    count: int = Field(ge=1, le=500, strict=True)
    start_seed: int | None = Field(default=None, ge=0, le=2**53-1, strict=True)


class Layer(BaseModel):
    id: int = Field(ge=1, le=2**53-1, strict=True)
    strength: float = Field(gt=0, le=2, allow_inf_nan=False)


class Blend(BaseModel):
    id: int = Field(ge=1, le=2**53-1, strict=True)
    name: str = Field(default="", max_length=80)
    params: Params
    layers: list[Layer] = Field(min_length=1, max_length=6)


class References(Batch):
    kind: Literal["style", "character"]

    @field_validator("ids")
    @classmethod
    def valid_ids(cls, ids):
        if any(i < 1 or i > 2**53 - 1 for i in ids):
            raise ValueError("无效的条目编号")
        return ids


class Export(BaseModel):
    placeholders: dict[str, str] = Field(default_factory=dict, max_length=64)


class Scene(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    positive: str = Field(min_length=1, max_length=20000)
    seed: int = Field(ge=0, le=2**53-1, strict=True)
    enabled: bool = True

    @field_validator("name", "positive")
    @classmethod
    def nonempty(cls, text):
        if not text.strip():
            raise ValueError("请输入场景名称和提示词")
        return text.strip()


class Scenes(BaseModel):
    scenes: list[Scene] = Field(min_length=1, max_length=8)


class Retest(Generate, Scenes):
    pass


class Scan(BaseModel):
    preview: bool
    source: Source


class Rate(BaseModel):
    id: int
    rating: Literal["pending", "like", "favorite", "reject"]


class Pause(BaseModel):
    paused: bool


class Cover(BaseModel):
    id: int
    run: int | None


class Worker:
    def __init__(self, libraries, comfy):
        self.libraries = libraries
        self.lib = next((lib for lib in libraries if lib.busy_count(running_only=True)), libraries[0])
        self.comfy = comfy
        self.stop = Event()
        self.online = False
        self.device = ""
        self.missing = {}
        self.execution = None

    def progress(self, lib):
        current = self.execution
        return current.snapshot() if current and self.lib is lib else None

    def end_execution(self):
        current, self.execution = self.execution, None
        if current:
            current.close()

    def reference(self, job, character=False, refresh=False):
        cached = job["remote"]
        if cached and not refresh:
            return cached
        owner = self.lib.roles if character else self.lib
        remote = self.comfy.upload(owner.media / job["file"])
        with owner.connect() as db:
            if character and job["ref_id"]:
                db.execute("UPDATE character_images SET remote=? WHERE id=?", (remote, job["ref_id"]))
            elif character:
                db.execute("UPDATE characters SET remote=? WHERE id=?", (remote, job["character_id"]))
            else:
                db.execute("UPDATE items SET remote=? WHERE id=?", (remote, job["item"]))
        return remote

    def submit(self, job):
        # Only retry a definite validation failure for a cached input.
        params = json.loads(job["params"])
        with self.lib.connect() as db:
            refs = self.lib.resolve_characters(db, params)
        for attempt in range(2):
            remote = self.reference(job, refresh=bool(attempt))
            paths = [self.reference(ref, character=True, refresh=bool(attempt)) for ref in refs]
            extra = []
            for layer in params.get("blend", []):
                other = self.lib.style_reference(layer["id"])
                if not other:
                    raise RuntimeError("融合画风已删除")
                extra.append((self.reference(other, refresh=bool(attempt)), layer["strength"]))
            graph = Workflow.bind(json.loads(job["graph"]), remote, params, paths, extra)
            try:
                if not attempt:
                    self.execution.listen(self.comfy.url)
                pid = self.comfy.submit(graph, self.execution)
                break
            except RuntimeError as exc:
                cached = job["remote"] or any(ref["remote"] for ref in refs) or extra
                message = str(exc).lower()
                if attempt or not cached or "400" not in message or not (
                    "reference" in message or "invalid image file" in message
                ):
                    raise
        with self.lib.connect() as db:
            db.execute("UPDATE runs SET pid=?,graph=? WHERE id=?", (pid, json.dumps(graph), job["id"]))
        self.execution.stage = "waiting"

    def tick(self, job):
        if self.execution is None:
            self.execution = Execution(job["id"])
            if job["pid"]:
                self.execution.stage = "waiting"
        if not job["pid"]:
            self.submit(job)
            return
        self.execution.read(job["pid"])
        status, result = self.comfy.poll(job["pid"])
        if status == "missing":
            # /history and /queue are not an atomic snapshot.
            if time.monotonic() - self.missing.setdefault(job["id"], time.monotonic()) > 12:
                raise RuntimeError("在 ComfyUI 队列及历史中均未找到任务，请检查后重抽")
        else:
            self.missing.pop(job["id"], None)
            if status == "running":
                self.execution.running()
            elif status == "done":
                self.execution.stage = "saving"
                self.lib.finish(job["id"], result, self.execution.elapsed())
                self.end_execution()

    def run(self):
        check_at = 0
        while not self.stop.is_set():
            if time.monotonic() >= check_at:
                try:
                    self.device = self.comfy.device()
                    self.online = True
                    check_at = time.monotonic() + 12
                except Exception:
                    self.online = False
                    self.stop.wait(3)
                    continue
            # Drain one model's queue before switching to avoid repeatedly
            # unloading the diffusion model. Only this thread submits GPU jobs.
            job = self.lib.claim()
            if not job:
                for candidate in self.libraries:
                    if candidate is self.lib:
                        continue
                    job = candidate.claim()
                    if job:
                        self.lib = candidate
                        break
            if job:
                try:
                    self.tick(job)
                except Exception as exc:
                    if isinstance(exc, httpx.TransportError):
                        self.online = False
                        check_at = 0
                        if job["pid"]:
                            self.stop.wait(3)
                            continue
                    self.missing.pop(job["id"], None)
                    self.end_execution()
                    with self.lib.connect() as db:
                        db.execute("UPDATE runs SET status='failed',error=? WHERE id=?",
                                   (str(exc)[:1000] or type(exc).__name__, job["id"]))
                        if db.execute("SELECT 1 FROM runs WHERE status='queued'").fetchone():
                            db.execute("UPDATE settings SET value='true' WHERE key='paused'")
            self.stop.wait(0.7)
        self.end_execution()


def create_app(data, comfy_url, open_url=None, port=8190):
    active = Connection(comfy_url=comfy_url, port=port)
    comfy_url = active.comfy_url
    anima = Library(data, Workflow(ROOT / "workflow.json"))
    moss = Library(data / "moss", Workflow(ROOT / "workflow.moss.json"), prefix="/moss", characters=anima)
    worker = Worker([anima, moss], Comfy(comfy_url))
    for library in worker.libraries:
        library.prepare_endpoint(comfy_url)
    collectors = [Collector(anima, [moss.media.parent]), Collector(moss, [anima.media, data / "inbox"])]

    @asynccontextmanager
    async def lifespan(app):
        thread = Thread(target=worker.run, daemon=True)
        thread.start()
        timers = [Thread(target=c.timer, daemon=True) for c in collectors]
        for timer in timers:
            timer.start()
        if open_url:
            webbrowser.open(open_url)
        yield
        for collector in collectors:
            collector.stop.set()
            collector.cancel_scan()
        worker.stop.set()
        for timer, collector in zip(timers, collectors):
            timer.join(timeout=2)
            if collector.thread:
                collector.thread.join(timeout=4)
        thread.join(timeout=5)
        if not thread.is_alive():
            worker.comfy.client.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        host = request.headers.get("host", "")
        origin = request.headers.get("origin")
        if host.split(":")[0] not in {"127.0.0.1", "localhost"} or (
            request.method == "POST" and origin and origin != "http://" + host
        ):
            return JSONResponse({"detail": "仅支持本地同源请求"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "private, max-age=86400" if request.url.path.startswith(("/media/", "/moss/media/")) else "no-cache"
        return response

    @app.exception_handler(SelectionError)
    async def invalid_selection(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        err = exc.errors()[0]
        return JSONResponse({"detail": f"{err['loc'][-1]} · {err['msg']}"}, status_code=422)

    # Both workspaces share the same service and the same startup configuration.
    @app.get("/api/connection")
    def connection():
        saved = Connection.load(data) if (data / "connection.json").exists() else active
        return dict(active=active, saved=saved)

    @app.post("/api/connection/test")
    def test_connection(config: Connection):
        try:
            config.check_port(active.port)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        probe = Comfy(config.comfy_url)
        try:
            return dict(device=probe.device())
        except (httpx.HTTPError, ValueError, AttributeError, TypeError) as exc:
            raise HTTPException(502, "无法读取 ComfyUI 状态，请检查服务地址和端口") from exc
        finally:
            probe.client.close()

    @app.post("/api/connection")
    def save_connection(config: Connection):
        try:
            config.check_port(active.port)
            if config.comfy_url != active.comfy_url and (
                any(c.progress is not None for c in collectors) or any(lib.busy_count() for lib in worker.libraries)
            ):
                raise HTTPException(409, "请先结束采集并完成或取消两库中的任务，再切换 ComfyUI 地址")
            config.save(data)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, "无法写入连接设置，请检查数据目录权限") from exc
        return dict(restart=config != active, saved=config)

    for collector, other in zip(collectors, [moss, anima]):
        lib = collector.lib
        router = APIRouter(prefix=lib.prefix)
        install_routes(router, lib, other, collector, worker, comfy_url, collectors)
        app.include_router(router)
        app.mount(lib.prefix + "/media", StaticFiles(directory=lib.media))
    app.mount("/static", StaticFiles(directory=ROOT / "static"))
    return app


def install_routes(app, lib, other, collector, worker, comfy_url, collectors):
    discovery = Discovery(lib)
    install_card_routes(app, lib, worker.comfy.client)

    @app.get("/api/workflow-options")
    def workflow_options():
        try:
            return workflow_choices(lib.workflow.graph, fetch_catalog(worker.comfy.client))
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise HTTPException(502, "无法读取 ComfyUI 节点目录，请检查连接后刷新") from exc

    @app.post("/api/workflow-settings")
    def save_workflow(settings: RenderSettings):
        lib.set_workflow(settings.model_dump())
        return dict(ok=True)

    @app.get("/api/discover")
    def discover(target: int | None = None):
        try:
            return discovery.rank(target)
        except LookupError as exc:
            raise HTTPException(404, str(exc))

    @app.get("/")
    def home():
        return FileResponse(ROOT / "static/index.html")

    @app.get("/api/state")
    def state():
        progress = collector.progress
        return dict(lib.state(), online=worker.online, device=worker.device, comfy_url=comfy_url,
                    workspace="moss" if lib.prefix else "anima", other_jobs=other.busy_count(), execution=worker.progress(lib),
                    scanning=progress is not None, progress=progress and progress.copy())

    @app.get("/api/revision")
    def revision():
        return {"rev": f"{lib.revision}/{other.revision}/{worker.online}/{worker.device}/{hash(str(collector.progress))}",
                "execution": worker.progress(lib)}

    @app.post("/api/source")
    def source(settings: Source):
        collector.configure(settings)
        return {"ok": True}

    @app.post("/api/scan")
    def scan(request: Scan):
        if not collector.start(request.source, request.preview):
            raise HTTPException(409, "已有采集任务正在运行")
        return {"ok": True}

    @app.post("/api/scan/stop")
    def stop_scan():
        collector.cancel_scan()
        return {"ok": True}

    @app.post("/api/scenes")
    def save_scenes(request: Scenes):
        lib.setting("scenes", [s.model_dump() for s in request.scenes])
        return {"ok": True}

    @app.post("/api/retest")
    def retest(request: Retest):
        scenes = [s.model_dump() for s in request.scenes if s.enabled]
        if not scenes or len(scenes)*len(set(request.ids)) > 500:
            raise HTTPException(422, "至少启用一个场景，单次最多生成 500 张")
        batch = uuid4().hex
        try:
            tasks = lib.enqueue(request.ids, request.params.snapshot(), scenes, batch, recommended=request.recommended)
            return dict(queued=tasks, batch=batch)
        except (LookupError, sqlite3.IntegrityError):
            raise HTTPException(404, "未找到画风或角色")

    def import_images(files, *, character=False, attach_to=None):
        if len(files) > 20:
            raise HTTPException(413, "请每次最多上传 20 张")
        result = dict(added=[], duplicates=[], errors=[])
        for file in files:
            name = Path(file.filename or "image").name[:255]
            try:
                content = file.file.read(MAX_FILE + 1)
                if len(content) > MAX_FILE:
                    raise ValueError("文件超过 32 MB")
                if is_card(content):
                    raise ValueError("请在画风库中预览并确认导入画风卡")
                key, iid = lib.add(name, content, character=character, attach_to=attach_to)
                result[key].append(iid)
            except Exception as exc:
                msg = str(exc) if isinstance(exc, ValueError) else "无法读取或保存，请检查格式、文件完整性和磁盘"
                result["errors"].append(f"{name} · {msg}")
        return result

    @app.post("/api/import")
    def upload(files: list[UploadFile]):
        return import_images(files)

    @app.post("/api/characters/import")
    def upload_characters(files: list[UploadFile]):
        return import_images(files, character=True)

    @app.post("/api/characters/{cid}/images")
    def attach_images(cid: int, files: list[UploadFile]):
        if not 0 < cid < 2**53:
            raise HTTPException(422, "无效的角色编号")
        return import_images(files, character=True, attach_to=cid)

    @app.post("/api/copy")
    def copy_references(request: References):
        if request.kind == "character":
            raise HTTPException(409, "Anima 和 Moss 共用角色库，无需复制角色")
        return lib.copy_to(other, request.ids)

    @app.post("/api/styles/rename")
    def rename_style(edit: StyleEdit):
        try:
            lib.rename_style(edit.id, edit.name)
        except LookupError as exc:
            raise HTTPException(404, str(exc))
        return {"ok": True}

    @app.post("/api/characters/update")
    def update_character(edit: CharacterEdit):
        name = edit.name.strip() if edit.name is not None else None
        if name == "" or (name is None and edit.archived is None):
            raise HTTPException(422, "请输入角色名或选择归档状态")
        try:
            lib.update_character(edit.id, name, edit.archived)
        except LookupError as exc:
            raise HTTPException(404, str(exc))
        return {"ok": True}

    @app.post("/api/generate")
    def generate(batch: Generate):
        try:
            return dict(queued=lib.enqueue(batch.ids, batch.params.snapshot(), recommended=batch.recommended))
        except LookupError as exc:
            raise HTTPException(404, str(exc))
        except sqlite3.IntegrityError:
            raise HTTPException(404, "参考图不存在")

    @app.post("/api/reroll")
    def reroll(request: Reroll):
        targets = [(target.id, target.run) for target in request.targets]
        params = request.params.snapshot() if request.params else None
        try:
            queued, seeds = lib.reroll(targets, params, request.count, request.start_seed, recommended=request.recommended)
            return dict(queued=queued, seeds=seeds)
        except LookupError as exc:
            raise HTTPException(404, str(exc))

    @app.post("/api/blend")
    def blend(request: Blend):
        if len({request.id, *(x.id for x in request.layers)}) != len(request.layers)+1:
            raise HTTPException(422, "融合画风不能重复")
        if request.params.strength <= 0:
            raise HTTPException(422, "主画风强度需大于 0")
        try:
            return dict(queued=lib.enqueue([request.id], request.params.snapshot(),
                                          blend=[x.model_dump() for x in request.layers],
                                          blend_name=request.name.strip()))
        except (LookupError, sqlite3.IntegrityError):
            raise HTTPException(404, "未找到参与融合的画风或角色")

    @app.post("/api/prompts/{count}")
    def save_prompt(count: int, prompt: PromptPair):
        lib.save_prompt(count, prompt.model_dump())
        return {"ok": True}

    @app.post("/api/defaults")
    def defaults(params: Params):
        try:
            values = params.snapshot()
            values.pop("workflow_settings", None)
            lib.setting("defaults", values)
        except LookupError as exc:
            raise HTTPException(404, str(exc))
        return {"ok": True}

    @app.post("/api/rate")
    def rate(r: Rate):
        with lib.connect() as db:
            if not db.execute("UPDATE items SET rating=? WHERE id=?", (r.rating, r.id)).rowcount:
                raise HTTPException(404, "参考图不存在")
        return {"ok": True}

    @app.post("/api/pause")
    def pause(p: Pause):
        lib.setting("paused", p.paused)
        return {"ok": True}

    @app.post("/api/cover")
    def cover(c: Cover):
        with lib.connect() as db:
            changed = db.execute("""UPDATE items SET cover=? WHERE id=? AND
                (? IS NULL OR EXISTS(SELECT 1 FROM runs WHERE id=? AND item=? AND status='done'))""",
                (c.run, c.id, c.run, c.run, c.id)).rowcount
            if not changed:
                raise HTTPException(404, "未找到对应版本")
        return {"ok": True}

    @app.post("/api/characters/{cid}/images/{ref_id}/remove")
    def remove_image(cid: int, ref_id: int):
        if not 0 < cid < 2**53 or not 0 < ref_id < 2**53:
            raise HTTPException(422, "只能移除附加参考图")
        return delete_references(References(kind="character",ids=[cid]), ref_id)

    @app.post("/api/delete")
    def delete(request: References):
        return delete_references(request)

    def delete_references(request, ref_id=None):
        affected = collectors if request.kind == "character" else [collector]
        with ExitStack() as stack:
            for source in affected:
                stack.enter_context(source.lock)
            if any(source.progress is not None for source in affected):
                raise HTTPException(409, "采集期间请稍后再删除")
            try:
                return lib.delete(request.ids, character=request.kind == "character", ref_id=ref_id)
            except ValueError as exc:
                raise HTTPException(409, str(exc))

    @app.post("/api/cancel")
    def cancel(batch: Batch):
        with lib.connect() as db:
            db.executemany("UPDATE runs SET status='cancelled' WHERE id=? AND status='queued'",
                           [(rid,) for rid in batch.ids])
        return {"ok": True}

    def read_graph(rid):
        with lib.connect() as db:
            row = db.execute("SELECT graph FROM runs WHERE id=? AND status='done'", (rid,)).fetchone()
            if not row:
                raise HTTPException(404, "未找到工作流")
            return json.loads(row[0])

    def download(graph, rid):
        prefix = "moss-" if lib.prefix else ""
        return JSONResponse(graph, headers={
            "Content-Disposition": f'attachment; filename="{prefix}style-{rid}.json"'})

    @app.get("/api/workflow/{rid}")
    def workflow(rid: int):
        return download(read_graph(rid), rid)

    @app.get("/api/workflow/{rid}/fields")
    def export_fields(rid: int):
        graph = read_graph(rid)
        return {key: dict(node=node, input=name, value=graph[node]["inputs"][name])
                for key, (node, name) in Workflow.export_fields(graph).items()}

    @app.get("/api/workflow/{rid}/canvas")
    def editor_workflow(rid: int):
        return download(canvas(read_graph(rid)), rid)

    @app.post("/api/workflow/{rid}/send")
    def send_workflow(rid: int):
        document = canvas(read_graph(rid))
        model = "Moss" if lib.prefix else "Anima"
        name = f"StyleDiscovery-{model}-{rid}-{uuid4().hex[:8]}.json"
        try:
            worker.comfy.client.post("/userdata/workflows%2F"+name,
                                     params={"overwrite":"false"}, json=document).raise_for_status()
        except httpx.HTTPError as exc:
            raise HTTPException(502, "无法写入 ComfyUI 工作流目录，请检查连接或下载画布 JSON") from exc
        return dict(filename=name)

    @app.post("/api/workflow/{rid}/export")
    def export(rid: int, options: Export):
        try:
            return download(Workflow.export(read_graph(rid), options.placeholders), rid)
        except ValueError as exc:
            raise HTTPException(422, str(exc))


def lock_library(data):
    """Hold a process lock so a second server can't claim the same GPU job."""
    data.mkdir(parents=True, exist_ok=True)
    handle = (data / ".lock").open("a+b")
    handle.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return handle


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, help="Override the saved local port for this launch")
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--comfy-url", help="Override the saved ComfyUI URL for this launch")
    parser.add_argument("--open", action="store_true", help="Open the WebUI in the default browser")
    parser.add_argument("--stop", action="store_true", help="Stop the server for this data folder")
    args = parser.parse_args()
    stop_file = args.data / ".stop"
    port_file = args.data / ".running-port"
    try:
        lock = lock_library(args.data)
    except (PermissionError, BlockingIOError):
        if args.stop:
            stop_file.touch()
        elif args.open:
            port = int(port_file.read_text()) if port_file.exists() else args.port or 8190
            webbrowser.open(f"http://127.0.0.1:{port}/")
        else:
            raise SystemExit("This library is already in use.")
        return
    with lock:
        if args.stop:
            return
        try:
            saved = Connection.load(args.data)
            config = Connection(port=args.port if args.port is not None else saved.port,
                                comfy_url=args.comfy_url if args.comfy_url is not None else saved.comfy_url)
            config.check_port(None)
        except (OSError, ValueError) as exc:
            parser.error(f"请检查 {args.data / 'connection.json'} 或启动参数。{exc}")
        url = f"http://127.0.0.1:{config.port}/"
        stop_file.unlink(missing_ok=True)
        app = create_app(args.data, config.comfy_url, url if args.open else None, config.port)
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=config.port, access_log=False))

        def watch_stop():
            while not server.should_exit:
                time.sleep(1)
                if stop_file.exists():
                    server.should_exit = True
                    break

        Thread(target=watch_stop, daemon=True).start()
        port_file.write_text(str(config.port))
        try:
            server.run()
        finally:
            port_file.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
