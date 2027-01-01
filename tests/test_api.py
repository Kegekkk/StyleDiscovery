"""HTTP integration tests with an isolated SQLite store and a local ComfyUI stub."""

import io
import json
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
PARAMS = dict(positive="a blue vase, 白瓷", negative="text", seed=9876543210, strength=0.7)
PID_FILE = r"MOSS-Image\flux2_fullpid_anime2x.safetensors"


def png(color):
    buf = io.BytesIO()
    Image.new("RGB", (64, 96), color).save(buf, format="PNG")
    return buf.getvalue()


class ComfyStub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, payload, status=200):
        binary = isinstance(payload, bytes)
        raw = payload if binary else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "image/png" if binary else "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/system_stats":
            self.respond({"system": {}, "devices": [{"name": "Fake GPU", "vram_total": 12 << 30}]})
        elif path == "/api/object_info":
            def node(**fields):
                return {"input": {"required": {key: [values] for key, values in fields.items()}}}
            self.respond({
                "UNETLoader": node(unet_name=["Anima/blue.safetensors", "MOSS-Image/green.safetensors"]),
                "CLIPLoader": node(clip_name=["clip.safetensors"]),
                "VAELoader": node(vae_name=["vae.safetensors", PID_FILE]),
                "LoraLoader": node(lora_name=["ink.safetensors","vivid.safetensors"]),
                "Flux2PixelDecoderLoader": node(pid_name=["vae.safetensors", PID_FILE],
                                                precision=["fp16", "bf16", "fp32"]),
                "Flux2PixelDecoderDecode": node(samples="LATENT", flux2_pid="FLUX2_PID"),
                "KSampler": node(sampler_name=["euler", "heun"], scheduler=["simple", "normal"]),
                "SnapRefSimple": node(adapter=["v3.safetensors"]),
                "SnapRefMoss": node(adapter=["v4.safetensors"]),
            })
        elif path == "/queue":
            queue = {"queue_running": [], "queue_pending": []}
            if self.server.phase:
                queue[self.server.phase].append([1, str(len(self.server.prompts))])
            self.respond(queue)
        elif path.startswith("/history/"):
            if self.server.phase:
                return self.respond({})
            key = path.split("/")[-1]
            image = {"filename": key + ".png", "subfolder": "", "type": "temp"}
            self.respond({key: {"status": {"status_str": "success", "completed": True},
                                "outputs": {"11": {"images": [image]}}}})
        elif path == "/view":
            self.respond(png("gold"))
        else:
            self.send_error(404)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/upload/image" and b'name="image"' in raw:
            name = f"ref{len(self.server.uploads) + 1}.png"
            self.server.uploads["StyleDiscovery/" + name] = raw
            self.respond({"name": name,
                          "subfolder": "StyleDiscovery", "type": "input"})
        elif self.path.startswith("/userdata/workflows%2FStyleDiscovery-") and self.path.endswith("?overwrite=false"):
            self.server.canvas = json.loads(raw)
            self.respond({"ok":True})
        elif self.path == "/prompt":
            self.server.prompts.append(json.loads(raw)["prompt"])
            if self.server.reject_next:
                self.server.reject_next = False
                self.respond({"error": {"message": "Invalid adapter"}, "node_errors": {}}, 400)
            else:
                self.respond({"prompt_id": str(len(self.server.prompts)), "node_errors": {}})
        else:
            self.send_error(404)


class TestStyleAPI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        self.stub = ThreadingHTTPServer(("127.0.0.1", 0), ComfyStub)
        self.stub.prompts, self.stub.uploads, self.stub.reject_next = [], {}, False
        self.stub.phase = None
        threading.Thread(target=self.stub.serve_forever, daemon=True).start()
        self.addCleanup(self.stub.server_close)
        self.addCleanup(self.stub.shutdown)
        self.start_app()

    def start_app(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.client = httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False)
        self.addCleanup(self.client.close)
        self.proc = subprocess.Popen(
            [sys.executable, "-B", "server.py", "--port", str(port), "--data", str(self.data),
             "--comfy-url", f"http://127.0.0.1:{self.stub.server_port}"],
            cwd=ROOT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.addCleanup(self.stop_app, self.proc)
        self.wait_for(lambda state: state["online"])

    @staticmethod
    def stop_app(proc):
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)

    def state(self):
        return self.client.get("/api/state").raise_for_status().json()

    def wait_for(self, done):
        deadline = time.monotonic() + 20
        state = None
        while time.monotonic() < deadline:
            self.assertIsNone(self.proc.poll(), "server.py exited unexpectedly")
            try:
                state = self.state()
                if done(state):
                    return state
            except httpx.ConnectError:
                pass
            time.sleep(0.12)
        self.fail(f"Timed out waiting for state: {state!r}")

    def post(self, endpoint, **body):
        return self.client.post("/api/" + endpoint, json=body).raise_for_status().json()

    def upload(self, *images, characters=False):
        files = [("files", (f"参考图-{i}.png", content, "image/png"))
                 for i, content in enumerate(images)]
        endpoint = "/api/characters/import" if characters else "/api/import"
        return self.client.post(endpoint, files=files).raise_for_status().json()

    def assert_style_params(self, actual, expected):
        # v0.2 records do not carry the optional v0.25 character fields.
        params = dict(actual)
        self.assertIsNone(params.pop("character_id", None))
        self.assertEqual(params.pop("character_strength", 1), 1)
        self.assertEqual(params, expected)

    def test_cards_preview_import_and_privacy(self):
        a, = self.upload(png("navy"))["added"]
        settings = self.state()["workflow_settings"]
        recipe = dict(strength=0.6,workflow_settings=dict(settings,unet_name="local/blue.safetensors",
            loras=[dict(lora_name="ink.safetensors",strength_model=0.8,strength_clip=0.0)]),
            seed=0,positive="card prompt",negative="no")
        path = f"/api/styles/{a}/card"
        options = dict(name="黑白",author="Studio",recipe=recipe,pixiv_id="123456")
        r = self.client.post(path,data={"manifest":json.dumps(options)},files={"cover":("a.png",png("red"))})
        r.raise_for_status()
        file = dict(file=("sample.png",r.content))
        self.assertEqual(r.headers["content-type"],"image/png")
        self.assertNotIn(b"local/",r.content)
        self.assertEqual(Image.open(io.BytesIO(r.content)).getpixel((0,0)),(255,0,0))
        self.assertTrue(self.upload(r.content)["errors"])
        preview = self.client.post("/api/cards/preview",files=file).raise_for_status().json()
        self.assertEqual(preview["card"]["recipe"]["workflow_settings"]["unet_name"],"Anima/blue.safetensors")
        self.assertTrue(preview["issues"])
        self.assertFalse(self.stub.prompts or self.stub.uploads)
        self.assertEqual(self.client.post("/api/cards/import",files=file).json()["duplicates"],[a])
        self.assertIsNone(self.state()["items"][0]["recommendation"])
        self.assertEqual(self.client.post("/moss/api/cards/import",files=file).status_code,422)
        self.assertEqual(self.client.post("/moss/api/cards/import?mode=reference",files=file).status_code,200)
        other = self.client.get("/moss/api/state").json()["items"][0]
        self.assertIsNone(other["recommendation"])
        self.assertIsNone(other["card_preview"])
        self.assertEqual(Image.open(io.BytesIO(self.client.get(other["ref"]).content)).getpixel((0,0)),(0,0,128))
        self.post("rate",id=a,rating="reject")
        self.post("delete",kind="style",ids=[a])
        result = self.client.post("/api/cards/import?seed=true&loras=false",files=file).raise_for_status().json()
        item = self.state()["items"][0]
        self.assertEqual(result["added"],[item["id"]])
        self.assertEqual(item["recommendation"]["seed"],0)
        self.assertNotIn("positive",item["recommendation"])
        self.assertEqual(item["recommendation"]["workflow_settings"]["loras"],[])
        self.assertEqual(item["origin"]["id"],"123456")
        self.assertEqual(item["runs"],[])
        self.assertEqual(self.client.get(item["card_preview"]).status_code,200)
        self.assertEqual(self.state()["workflow_settings"],settings)
        self.post("rate",id=item["id"],rating="reject")
        self.post("delete",kind="style",ids=[item["id"]])
        self.assertEqual(self.client.get(item["card_preview"]).status_code,404)

    def test_recommended_batch_and_reroll_snapshots(self):
        a,b = self.upload(png("red"),png("green"))["added"]
        cid, = self.upload(png("blue"),characters=True)["added"]
        base = self.state()["workflow_settings"]
        params = dict(PARAMS,character_id=cid)
        path = f"styles/{a}/recommendation"
        recipe = dict(strength=0.31,workflow_settings=dict(base,steps=11),seed=3,positive="card",negative="")
        self.post(path,**recipe)
        self.post("pause",paused=True)
        self.post("generate",ids=[a,b],params=params,recommended=True)
        self.post(path+"/clear")
        self.post("pause",paused=False)
        s = self.wait_for(lambda s:all(i["runs"][0]["status"]=="done" for i in s["items"]))
        for item in s["items"]:
            run = item["runs"][0]
            self.assertEqual(run["params"]["seed"],params["seed"])
            self.assertEqual(run["params"]["character_id"],cid)
            self.assertEqual(run["params"]["positive"],params["positive"])
            self.assertEqual(run["params"]["strength"],0.31 if item["id"]==a else params["strength"])
            self.assertEqual(run["workflow_settings"]["steps"],11 if item["id"]==a else base["steps"])
        self.post(path,**recipe)
        self.post("reroll",targets=[dict(id=a),dict(id=b)],params=params,recommended=True,count=2,start_seed=16)
        s = self.wait_for(lambda s:all(i["runs"][0]["status"]=="done" for i in s["items"]))
        for item in s["items"]:
            self.assertEqual([r["params"]["seed"] for r in item["runs"][:2]],[17,16])
            self.assertEqual(item["runs"][0]["workflow_settings"]["steps"],11 if item["id"]==a else base["steps"])
        self.assertEqual(s["workflow_settings"],base)

    def test_lora_stack_snapshot_and_canvas(self):
        for prefix in ("/api/", "/moss/api/"):
            def state():
                return self.client.get(prefix+"state").raise_for_status().json()

            def post(path, **body):
                return self.client.post(prefix+path,json=body).raise_for_status().json()

            original = state()["workflow_settings"]
            opts = self.client.get(prefix+"workflow-options").json()["loras"]
            self.assertFalse(opts["missing"])
            layers = [dict(lora_name=name, strength_model=0.75, strength_clip=-0.25*i)
                      for i, name in enumerate(opts["files"])]
            custom = dict(original, loras=layers)
            if prefix.startswith("/moss"):
                custom["pixel_decoder"] = dict(pid_name=PID_FILE,precision="fp16")
            for bad in (layers*5, [dict(layers[0],lora_name="../bad")],
                        [dict(layers[0],strength_model=101)], [dict(layers[0],model=["1",0])]):
                response = self.client.post(prefix+"workflow-settings",json=dict(custom,loras=bad))
                self.assertEqual(response.status_code,422)
            post("workflow-settings",**custom)
            iid, = self.client.post(prefix+"import",files={"files": ("style.png",png("blue"))}).json()["added"]
            post("pause",paused=True)
            rid, = post("generate",ids=[iid],params=PARAMS)["queued"]
            post("workflow-settings",**original)
            post("pause",paused=False)
            self.wait_for(lambda s:state()["items"][0]["runs"][0]["status"]=="done")
            self.assertEqual(state()["items"][0]["runs"][0]["workflow_settings"],custom)
            path = f"workflow/{rid}"
            graph = self.client.get(prefix+path).json()
            for node, model, clip in (("15",["1",0],["2",0]),("16",["15",0],["15",1])):
                self.assertEqual(graph[node]["inputs"],dict(layers[int(node)-15],model=model,clip=clip))
            self.assertEqual(graph["8"]["inputs"]["model"],["16",0])
            if prefix == "/api/":
                self.assertEqual(graph["8"]["inputs"]["clip"],["16",1])
            for node in ("5","6"):
                self.assertEqual(graph[node]["inputs"]["clip"],["16",1])
            exported = post(path+"/export",placeholders=dict(lora_name_2="WEIGHT",strength_clip_1="GAIN"))
            self.assertEqual(exported["16"]["inputs"]["lora_name"],"WEIGHT")
            self.assertEqual(exported["15"]["inputs"]["strength_clip"],"GAIN")
            canvas = self.client.get(prefix+path+"/canvas").json()
            links = [link[1:] for link in canvas["links"]]
            self.assertIn([15,1,16,1,"CLIP"],links)
            self.assertIn([16,0,8,0,"MODEL"],links)
            post("reroll",targets=[dict(id=iid,run=rid)],count=1)
            self.wait_for(lambda s:state()["items"][0]["runs"][0]["status"]=="done")
            self.assertEqual(self.stub.prompts[-1]["16"],graph["16"])
            self.assertEqual(state()["workflow_settings"],original)

    def test_moss_pixel_decoder_roundtrip(self):
        def post(path, **data):
            return self.client.post("/moss/api/"+path, json=data).raise_for_status().json()

        def state():
            return self.client.get("/moss/api/state").raise_for_status().json()

        opts = self.client.get("/moss/api/workflow-options").json()
        self.assertEqual(opts["pixel_decoder"], dict(files=[PID_FILE],precisions=["fp16","bf16","fp32"],missing=[]))
        self.assertEqual(opts["options"]["vae_name"], ["vae.safetensors"])
        self.assertNotIn("pixel_decoder", self.client.get("/api/workflow-options").json())
        original = state()["workflow_settings"]
        pid = dict(pid_name=PID_FILE, precision="bf16")
        custom = dict(original,pixel_decoder=pid)
        bad = [dict(custom,vae_name=PID_FILE), dict(custom,pixel_decoder=dict(pid,precision="int8")),
               dict(custom,pixel_decoder=dict(pid,pid_name="vae.safetensors")),
               dict(custom,pixel_decoder=dict(pid,pid_name="../"+PID_FILE))]
        for settings in bad:
            self.assertEqual(self.client.post("/moss/api/workflow-settings",json=settings).status_code,422)
        self.assertEqual(self.client.post("/api/workflow-settings",json=custom).status_code,422)
        post("workflow-settings",**custom)
        self.stop_app(self.proc)
        self.start_app()
        self.assertEqual(state()["workflow_settings"],custom)
        iid, = self.client.post("/moss/api/import",files={"files": ("style.png",png("red"))}).json()["added"]
        post("pause",paused=True)
        first, = post("generate",ids=[iid],params=PARAMS)["queued"]
        post("workflow-settings",**original)
        post("pause",paused=False)
        self.wait_for(lambda s:s["other_jobs"]==0)
        run = state()["items"][0]["runs"][0]
        self.assertEqual(run["workflow_settings"],custom)
        path = run["workflow"]
        graph = self.client.get(path).json()
        self.assertEqual(graph["14"],dict(class_type="Flux2PixelDecoderLoader",inputs=pid))
        self.assertEqual(graph["10"],dict(class_type="Flux2PixelDecoderDecode",
                                         inputs=dict(samples=["9",0],flux2_pid=["14",0])))
        self.assertEqual(graph["8"]["inputs"]["vae"],["3",0])
        self.assertEqual(graph["11"]["inputs"]["images"],["10",0])
        doc = self.client.get(path+"/canvas").json()
        self.assertIn([14,0,10,1,"FLUX2_PID"],[link[1:] for link in doc["links"]])
        self.assertEqual(next(n for n in doc["nodes"] if n["id"]==14)["widgets_values"],[PID_FILE,"bf16"])
        tokens = {"pid_name":"WEIGHT","pid_precision":"PRECISION"}
        exported = self.client.post(path+"/export",json=dict(placeholders=tokens)).json()
        self.assertEqual(exported["14"]["inputs"],dict(pid_name="WEIGHT",precision="PRECISION"))
        post("reroll",targets=[dict(id=iid,run=first)],count=1)
        self.wait_for(lambda s:s["other_jobs"]==0)
        self.assertEqual(self.stub.prompts[-1]["14"]["inputs"],pid)
        post("generate",ids=[iid],params=PARAMS)
        self.wait_for(lambda s:s["other_jobs"]==0)
        self.assertNotIn("14",self.stub.prompts[-1])
        self.assertEqual(self.stub.prompts[-1]["10"]["class_type"],"VAEDecode")
        self.assertEqual(state()["workflow_settings"],original)

    def test_workflow_selection_and_queue_snapshot(self):
        original = self.state()["workflow_settings"]
        moss = self.client.get("/moss/api/state").json()["workflow_settings"]
        options = self.client.get("/api/workflow-options").raise_for_status().json()["options"]
        self.assertEqual(options["sampler_name"], ["euler", "heun"])
        self.assertEqual(options["adapter"], ["v3.safetensors"])
        self.assertEqual(self.client.get("/moss/api/workflow-options").json()["options"]["adapter"],
                         ["v4.safetensors"])
        custom = original | {k: v[0] for k, v in options.items()}
        custom.update(width=1024, height=768, steps=16, cfg=3.5, fidelity=0.75,
                      sampler_name="heun", scheduler="normal", denoise=0.65)
        for bad in (dict(width=1031), dict(steps=0), dict(vae_name="../bad"), dict(cfg=1000),
                    dict(denoise=1.1), dict(sampler_name=""), dict(graph={})):
            self.assertEqual(self.client.post("/api/workflow-settings",json=custom | bad).status_code,422)
        self.assertEqual(self.state()["workflow_settings"], original)
        self.post("workflow-settings", **custom)
        self.stop_app(self.proc)
        self.start_app()
        self.assertEqual(self.state()["workflow_settings"], custom)
        self.assertEqual(self.client.get("/moss/api/state").json()["workflow_settings"], moss)
        iid, = self.upload(png("cyan"))["added"]
        self.post("pause", paused=True)
        rid, = self.post("generate", ids=[iid],params=PARAMS)["queued"]
        self.post("workflow-settings", **original)
        self.post("pause", paused=False)
        s = self.wait_for(lambda s:s["items"][0]["runs"][0]["status"]=="done")
        self.assertEqual(s["items"][0]["runs"][0]["workflow_settings"],custom)
        graph = self.client.get(f"/api/workflow/{rid}").json()
        for key, node in (("unet_name","1"), ("clip_name","2"), ("vae_name","3"),
                          ("width","7"), ("height","7"), ("adapter","8"), ("fidelity","8"),
                          ("steps","9"), ("cfg","9"), ("sampler_name","9"), ("scheduler","9"), ("denoise","9")):
            self.assertEqual(graph[node]["inputs"][key],custom[key])
        self.post("reroll",targets=[dict(id=iid,run=rid)],count=1)
        self.wait_for(lambda s:s["items"][0]["runs"][0]["status"]=="done")
        self.assertEqual(self.stub.prompts[-1]["9"]["inputs"]["steps"],16)
        override = dict(custom, steps=35)
        self.post("generate",ids=[iid],params=dict(PARAMS,workflow_settings=override))
        self.wait_for(lambda s:s["items"][0]["runs"][0]["status"]=="done")
        self.assertEqual(self.stub.prompts[-1]["9"]["inputs"]["steps"],35)
        self.assertEqual(self.state()["workflow_settings"],original)
        self.assertEqual(self.client.get(f"/api/workflow/{rid}").json(),graph)

    def test_connection_settings(self):
        active = self.client.get("/api/connection").json()["active"]
        self.assertEqual(self.post("connection/test", **active)["device"],"Fake GPU")
        for bad in (dict(port=0), dict(port=65536),dict(port=self.stub.server_port),
                    dict(comfy_url="file:///test"),dict(comfy_url="https://u:p@example.org/")):
            self.assertEqual(self.client.post("/api/connection", json=active | bad).status_code,422)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            self.assertEqual(self.client.post("/api/connection",json=dict(active,port=port)).status_code,422)
        saved = dict(active,port=port)
        self.assertTrue(self.post("connection",**saved)["restart"])
        self.assertEqual(self.client.get("/api/connection").json(),dict(active=active,saved=saved))
        self.assertEqual(json.loads((self.data/"connection.json").read_text()),saved)
        self.post("pause",paused=True)
        self.post("generate",ids=self.upload(png("blue"))["added"],params=PARAMS)
        blocked = dict(saved,comfy_url="localhost:8188")
        self.assertEqual(self.client.post("/api/connection",json=blocked).status_code,409)
        self.assertEqual(self.client.get("/api/connection").json()["saved"],saved)

    def test_batch_and_reroll(self):
        ids = self.upload(png("red"), png("blue"))["added"]
        self.assertEqual(len(ids), 2)
        self.post("defaults", **PARAMS)
        self.post("pause", paused=True)
        batch = self.post("generate", ids=ids, params=PARAMS)["queued"]
        self.assertEqual(len(batch), 2)
        changed = dict(positive="a green leaf", negative="", seed=42, strength=1.2)
        self.post("defaults", **changed)
        self.assertTrue(all(i["runs"][0]["status"] == "queued" for i in self.state()["items"]))
        self.post("pause", paused=False)
        state = self.wait_for(lambda s: all(i["runs"][0]["status"] == "done" for i in s["items"]))
        self.assertEqual(len(self.stub.prompts), 2)
        refs = set()
        for graph in self.stub.prompts:
            snap = graph["8"]["inputs"]
            self.assertEqual(snap["mode"], "Style")
            self.assertFalse(snap.get("two_characters", False))
            refs.add(snap["reference"])
            self.assertEqual(snap["strength"], PARAMS["strength"])
            self.assertEqual(graph["5"]["inputs"]["text"], PARAMS["positive"])
            self.assertEqual(graph["6"]["inputs"]["text"], PARAMS["negative"])
            self.assertEqual(graph["9"]["inputs"]["seed"], PARAMS["seed"])
        self.assertEqual(len(refs), 2)
        item = state["items"][0]
        run = item["runs"][0]
        for url in [item["ref"], item["thumb"], run["image"], run["thumb"]]:
            content = self.client.get(url).raise_for_status().content
            Image.open(io.BytesIO(content)).verify()
        self.client.get(run["workflow"]).raise_for_status().json()
        self.post("rate", id=item["id"], rating="favorite")
        self.post("cover", id=item["id"], run=run["id"])
        self.assertEqual(self.client.post("/api/cover", json={
            "id": state["items"][1]["id"], "run": run["id"]
        }).status_code, 404)
        self.post("generate", ids=[item["id"]], params=changed)
        self.wait_for(lambda s: s["items"][0]["runs"][0]["status"] == "done")
        graph = self.stub.prompts[-1]
        self.assertEqual(graph["5"]["inputs"]["text"], changed["positive"])
        self.assertEqual(graph["9"]["inputs"]["seed"], changed["seed"])
        self.assertEqual(graph["8"]["inputs"]["strength"], changed["strength"])

        self.stop_app(self.proc)
        self.start_app()
        state = self.state()
        self.assert_style_params(state["defaults"], changed)
        item = state["items"][0]
        self.assertEqual(item["rating"], "favorite")
        self.assertEqual(item["cover"], run["id"])
        self.assertEqual(len(item["runs"]), 2)
        self.assert_style_params(item["runs"][0]["params"], changed)
        self.assert_style_params(item["runs"][1]["params"], PARAMS)
        self.assertEqual(item["runs"][1]["id"], run["id"])
        self.assertEqual(len(self.stub.prompts), 3)

    def test_reroll_from_distinct_results(self):
        a, b = self.upload(png("red"), png("blue"))["added"]
        red, pp = self.upload(png("purple"), png("green"), characters=True)["added"]
        refs = [dict(character_id=c, ref_id=0, strength=s) for c,s in [(pp,0.6),(red,0.9)]]
        configs = [dict(PARAMS, seed=5), dict(PARAMS, positive="two people drawing",
                   negative="noise", strength=1.2, character_refs=refs, seed=6)]
        sources = [self.post("generate", ids=[i], params=p)["queued"][0] for i,p in zip([a,b],configs)]
        self.wait_for(lambda s: all(i["runs"][0]["status"]=="done" for i in s["items"]))
        self.post("cover", id=a, run=sources[0])
        before = self.state()
        targets = [dict(id=i,run=rid) for i,rid in zip([a,b],sources)]
        result = self.post("reroll", targets=targets, count=2)
        self.assertEqual(len(result["queued"]),4)
        seeds = result["seeds"]
        self.assertEqual(len(set(seeds)),2)
        self.assertFalse(set(seeds) & {5,6})
        after = self.wait_for(lambda s: all(r["status"]=="done" for i in s["items"] for r in i["runs"]))
        self.assertEqual(after["defaults"],before["defaults"])
        for item,original in zip(after["items"],before["items"]):
            self.assertEqual(item["cover"],original["cover"])
            self.assertEqual(item["runs"][2:],original["runs"])
            for r,seed in zip(reversed(item["runs"][:2]),seeds):
                self.assertEqual(r["params"],dict(original["runs"][0]["params"],seed=seed))
                self.assertIsNone(r["batch"])
        self.assertEqual([g["9"]["inputs"]["seed"] for g in self.stub.prompts[-4:]],seeds*2)
        self.assertEqual(self.stub.prompts[-1]["8"]["inputs"]["mode"],"Mix")

    def test_reroll_limits_and_atomicity(self):
        a,b = self.upload(png("red"),png("blue"))["added"]
        self.post("pause",paused=True)
        def reject(code=422, **changes):
            data = dict(targets=[dict(id=a),dict(id=b)],count=2,params=PARAMS)
            data.update(changes)
            self.assertEqual(self.client.post("/api/reroll",json=data).status_code,code)
        reject(count=0)
        reject(count=251)
        reject(count=1.5)
        reject(start_seed=2**53-1)
        reject(targets=[])
        reject(targets=[dict(id=a),dict(id=a)])
        reject(targets=[dict(id=a,run=1)])
        reject(params=None)
        reject(404,targets=[dict(id=a),dict(id=999)])
        self.assertFalse(any(i["runs"] for i in self.state()["items"]))
        first=self.post("reroll",targets=[dict(id=b)],params=PARAMS,count=3,start_seed=0)
        self.assertEqual(first["seeds"],[0,1,2])
        reject()  # b is busy, a must stay untouched
        self.post("cancel",ids=first["queued"])
        reject(404,targets=[dict(id=b,run=first["queued"][0])],params=None)
        self.assertEqual(sum(len(i["runs"]) for i in self.state()["items"]),3)
        self.post("copy",kind="style",ids=[a,b])
        self.client.post("/moss/api/pause",json={"paused":True}).raise_for_status()
        state = lambda: self.client.get("/moss/api/state").raise_for_status().json()
        data = dict(targets=[dict(id=i["id"]) for i in state()["items"]], params=PARAMS,
                    count=2,start_seed=2**53-2)
        self.client.post("/moss/api/reroll",json=data).raise_for_status()
        for item in state()["items"]:
            self.assertEqual([r["params"]["seed"] for r in item["runs"]],[2**53-1,2**53-2])
        self.assertFalse(self.stub.prompts)

    def test_reroll_concurrent_submit_failure_and_recovery(self):
        item, = self.upload(png("red"))["added"]
        self.post("pause", paused=True)
        payload = dict(targets=[dict(id=item)], params=PARAMS, count=3, start_seed=42)
        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = [pool.submit(self.client.post, "/api/reroll", json=payload) for _ in range(2)]
            self.assertEqual(sorted(r.result().status_code for r in requests), [200, 422])
        jobs = self.state()["items"][0]["runs"]
        self.assertEqual(len(jobs), 3)
        self.stub.reject_next = True
        self.post("pause", paused=False)
        failed = self.wait_for(lambda s: s["paused"] and s["items"][0]["runs"][-1]["status"]=="failed")
        self.assertEqual([r["status"] for r in failed["items"][0]["runs"]], ["queued","queued","failed"])
        self.post("cancel", ids=[jobs[0]["id"]])
        self.stop_app(self.proc)
        self.start_app()
        self.assertTrue(self.state()["paused"])
        self.post("pause", paused=False)
        final = self.wait_for(lambda s: s["items"][0]["runs"][1]["status"]=="done")
        runs = final["items"][0]["runs"]
        self.assertEqual([r["status"] for r in runs], ["cancelled","done","failed"])
        self.assertEqual([g["9"]["inputs"]["seed"] for g in self.stub.prompts], [42,43])

    def test_reroll_deleted_reference_and_maximum_batch(self):
        a,b = self.upload(png("red"),png("blue"))["added"]
        cid, = self.upload(png("green"),characters=True)["added"]
        r1, = self.post("generate",ids=[a],params=PARAMS)["queued"]
        r2, = self.post("generate",ids=[b],params=dict(PARAMS,character_id=cid))["queued"]
        self.wait_for(lambda s: all(i["runs"][0]["status"]=="done" for i in s["items"]))
        self.post("characters/update", id=cid, archived=True)
        self.post("delete",kind="character",ids=[cid])
        self.post("pause",paused=True)
        targets = [dict(id=a,run=r1),dict(id=b,run=r2)]
        response = self.client.post("/api/reroll",json=dict(targets=targets,count=2))
        self.assertEqual(response.status_code,422)
        self.assertTrue(all(len(i["runs"])==1 for i in self.state()["items"]))
        batch = self.post("reroll", targets=targets[:1], count=500)
        self.assertEqual(len(set(batch["queued"])),500)
        self.assertEqual(len(set(batch["seeds"])),500)
        self.post("cancel",ids=batch["queued"])
        self.assertEqual(len(self.stub.prompts),2)

    def test_reroll_saved_blend_is_an_independent_style(self):
        a,b = self.upload(png("red"),png("blue"))["added"]
        self.post("blend",id=a,name="mix",params=PARAMS,layers=[dict(id=b,strength=0.4)])
        item = self.wait_for(lambda s: len(s["items"])==3)["items"][0]
        source = item["runs"][0]
        self.assertEqual(source["status"],"done")
        bad = dict(targets=[dict(id=a,run=source["id"])],count=1)
        self.assertEqual(self.client.post("/api/reroll",json=bad).status_code,404)
        self.post("reroll",targets=[dict(id=item["id"],run=source["id"])],count=2,start_seed=20)
        state = self.wait_for(lambda s: all(r["status"]=="done" for i in s["items"] for r in i["runs"]))
        self.assertEqual(len(state["items"]),3)
        new,older,original=state["items"][0]["runs"]
        self.assertEqual(original,source)
        self.assertEqual(new["params"],dict(PARAMS,seed=21))
        self.assertEqual(older["params"],dict(PARAMS,seed=20))
        self.assertNotIn("reference_2",self.stub.prompts[-1]["8"]["inputs"])

    def test_scenes(self):
        ids = self.upload(png("blue"), png("red"))["added"]
        cid, = self.upload(png("green"), characters=True)["added"]
        params = dict(PARAMS, character_id=cid, character_strength=0.9)
        scenes = self.state()["scenes"][:3]
        scenes[1]["enabled"] = False
        self.post("scenes", scenes=scenes)
        self.assertEqual(self.state()["scenes"], scenes)
        invalid = self.client.post("/api/retest",json=dict(ids=ids+[999],params=params,scenes=scenes))
        self.assertEqual(invalid.status_code,404)
        self.assertFalse(any(item["runs"] for item in self.state()["items"]))
        result = self.post("retest",ids=ids,params=params,scenes=scenes)
        self.assertEqual(len(result["queued"]),4)
        state = self.wait_for(lambda s: all(len(i["runs"])==2 and all(r["status"]=="done"
                                  for r in i["runs"]) for i in s["items"]))
        for item in state["items"]:
            for j,run in enumerate(reversed(item["runs"])):
                scene = scenes[2*j]
                self.assertEqual((run["scene"],run["scene_index"],run["batch"]),
                                 (scene["name"],j,result["batch"]))
                self.assertEqual(run["params"],dict(params,seed=scene["seed"],positive=scene["positive"]))

    def test_independent_prompt_defaults(self):
        a,b,c = self.upload(png("red"),png("blue"),png("gold"),characters=True)["added"]
        image, = self.client.post(f"/api/characters/{a}/images",
            files={"files":("extra.png",png("green"))}).json()["added"]
        one = [dict(character_id=a,ref_id=i,strength=0.8) for i in (0,image)]
        two = [dict(character_id=cid,ref_id=0,strength=1.0) for cid in (a,b)]
        moss = lambda: self.client.get("/moss/api/state").raise_for_status().json()
        before = self.state()
        other = moss()
        for state in (before,other):
            presets = state["prompt_defaults"]
            self.assertEqual(presets,state["prompt_examples"])
            self.assertEqual(len({presets[k]["positive"] for k in "012"}),3)
            for key in ("1","2"):
                self.assertNotRegex(str(presets[key]).lower(),r"hair|eyes|shirt|clothing|outfit|sleeves")
            self.assertNotIn("solo",presets["2"]["positive"])
        custom = [dict(positive=f"{k} 人，独立设置",negative="test" if k else "") for k in range(3)]
        for n,pair in enumerate(custom):
            self.post(f"prompts/{n}",**pair)
        self.assertEqual(self.state()["defaults"],dict(before["defaults"],**custom[0]))
        self.assertEqual(moss()["prompt_defaults"],other["prompt_defaults"])
        mixed = dict(PARAMS,character_refs=one)
        self.post("defaults",**mixed)
        self.assertEqual(self.state()["prompt_defaults"]["1"]["positive"],PARAMS["positive"])
        self.post("prompts/2",positive="second pair",negative="")
        self.assertEqual(self.state()["defaults"],mixed)
        self.post("prompts/1",**custom[1])
        self.assertEqual(self.state()["defaults"],dict(mixed,**custom[1]))
        self.post("defaults",**dict(PARAMS,character_refs=two,**custom[2]))
        for n,p in [(1,dict(positive="  ",negative="")),(-1,custom[1]),(3,custom[1])]:
            self.assertEqual(self.client.post(f"/api/prompts/{n}",json=p).status_code,422)
        group = dict(PARAMS,character_refs=[*two,dict(character_id=c,ref_id=0,strength=1.0)])
        self.client.post("/moss/api/defaults",json=group).raise_for_status()
        self.stop_app(self.proc)
        self.start_app()
        self.assertEqual(self.state()["prompt_defaults"],dict(zip("012",custom)))
        self.assertEqual(self.state()["defaults"],dict(PARAMS,character_refs=two,**custom[2]))
        self.assertEqual(moss()["prompt_defaults"]["3"]["positive"],PARAMS["positive"])
        self.assertEqual(moss()["prompt_defaults"]["2"],other["prompt_defaults"]["2"])
        self.post("characters/update",id=b,archived=True)
        self.post("delete",kind="character",ids=[b])
        self.assertEqual(self.state()["defaults"],dict(PARAMS,**custom[0]))
        self.assertEqual(self.state()["prompt_defaults"],dict(zip("012",custom)))
        self.assertEqual(moss()["defaults"]["positive"],other["prompt_defaults"]["0"]["positive"])

    def test_delete_archived_and_rejected(self):
        shared, other = png("blue"), png("red")
        no_role = self.state()["prompt_defaults"]["0"]
        iid, = self.upload(shared)["added"]
        cid, = self.upload(shared, characters=True)["added"]
        params = dict(PARAMS, character_id=cid, character_strength=1.2)
        self.post("defaults", **params)
        self.post("pause", paused=True)
        for kind, key in (("style", iid), ("character", cid)):
            self.assertEqual(self.client.post("/api/delete", json=dict(kind=kind, ids=[key])).status_code, 409)
        rid, = self.post("generate", ids=[iid], params=params)["queued"]
        self.post("rate", id=iid, rating="reject")
        self.post("characters/update", id=cid, archived=True)
        for kind, key in (("style", iid), ("character", cid)):
            self.assertEqual(self.client.post("/api/delete", json=dict(kind=kind, ids=[key])).status_code, 409)
        self.post("pause", paused=False)
        item = self.wait_for(lambda s:s["items"][0]["runs"][0]["status"]=="done")["items"][0]
        self.post("cover", id=iid, run=rid)
        self.assertEqual(self.post("delete",kind="character",ids=[cid]),dict(deleted=1,remaining=0))
        state = self.state()
        self.assertFalse(state["characters"])
        self.assertEqual(state["defaults"], dict(PARAMS,**no_role))
        self.assertEqual(state["items"][0]["cover"], rid)
        self.assertEqual(state["items"][0]["runs"], [dict(item["runs"][0], character_deleted=True)])
        self.assertEqual(self.client.get(item["ref"]).content, shared)
        self.assertGreater(self.upload(other, characters=True)["added"][0], cid)
        self.assertEqual(self.client.post("/api/delete", json=dict(kind="style",ids=[iid,999])).status_code,409)
        self.assertEqual(self.post("delete",kind="style",ids=[iid]),dict(deleted=1,remaining=0))
        self.assertFalse(self.state()["items"])
        run = item["runs"][0]
        for url in [item["ref"],item["thumb"],run["image"],run["thumb"],run["workflow"]]:
            self.assertEqual(self.client.get(url).status_code,404)
        new_id, = self.upload(other)["added"]
        self.assertGreater(new_id,iid)
        self.assertGreater(self.post("generate",ids=[new_id],params=PARAMS)["queued"][0],rid)

    def test_shared_roles_and_style_names(self):
        def moss():
            return self.client.get("/moss/api/state").raise_for_status().json()

        def update(path, **data):
            return self.client.post("/moss/api/"+path, json=data).raise_for_status().json()

        self.assertIn("anime illustration", moss()["defaults"]["positive"])
        cid, = self.client.post("/moss/api/characters/import", files={"files": ("red.png",png("red"))}).json()["added"]
        self.assertEqual(self.upload(png("red"), characters=True)["duplicates"], [cid])
        self.assertEqual(self.state()["characters"], moss()["characters"])
        self.assertEqual(self.client.get(moss()["characters"][0]["ref"]).content, png("red"))
        iid, = self.client.post("/api/import", files={"files": ("12345678_p0.png",png("blue"))}).json()["added"]
        item, = self.state()["items"]
        self.assertEqual(item["name"], "作品 #12345678")
        self.post("styles/rename", id=iid, name="  海风 & 夏  ")
        named, = self.state()["items"]
        self.assertEqual(named["name"], "海风 & 夏")
        self.assertEqual(named["source_name"], "12345678_p0.png")
        self.assertEqual(named["ref"], item["ref"])
        self.post("copy", kind="style", ids=[iid])
        other, = moss()["items"]
        self.assertEqual(other["name"], named["name"])
        update("styles/rename", id=other["id"], name="")
        self.assertEqual(moss()["items"][0]["name"], item["auto_name"])
        self.assertEqual(self.state()["items"][0]["name"], named["name"])
        update("characters/update", id=cid, name="小红", archived=True)
        self.assertEqual(self.state()["characters"][0]["name"], "小红")
        self.assertTrue(self.state()["characters"][0]["archived"])
        params = dict(PARAMS, character_id=cid, character_strength=1.25)
        self.post("defaults", **params)
        self.assertIsNone(moss()["defaults"].get("character_id"))
        update("defaults", **params)
        update("pause", paused=True)
        rid, = update("generate", ids=[other["id"]], params=params)["queued"]
        denied = self.client.post("/api/delete", json=dict(kind="character", ids=[cid]))
        self.assertEqual(denied.status_code, 409)
        self.assertEqual(self.state()["defaults"], params)
        update("cancel", ids=[rid])
        update("delete", kind="character", ids=[cid])
        for state in (self.state(), moss()):
            self.assertFalse(state["characters"])
            self.assertNotIn("character_id", state["defaults"])
        self.assertEqual(moss()["items"][0]["runs"][0]["character_name"], "小红")

    def test_moss_isolation_copy_mix_and_export(self):
        def moss_state():
            return self.client.get("/moss/api/state").raise_for_status().json()

        def moss_post(path, **data):
            return self.client.post("/moss/api/"+path, json=data).raise_for_status().json()

        self.client.get("/moss/").raise_for_status()
        self.assertEqual(moss_state()["workspace"], "moss")
        self.assertEqual(self.state()["workspace"], "anima")
        style, = self.upload(png("blue"))["added"]
        cid, = self.upload(png("green"), characters=True)["added"]
        self.post("characters/update", id=cid, name="R.1")
        self.post("rate", id=style, rating="favorite")
        self.post("pause", paused=True)
        self.assertEqual(moss_state()["items"], [])
        self.assertEqual(moss_state()["characters"], self.state()["characters"])
        self.assertFalse(moss_state()["paused"])
        self.assertEqual(self.post("copy",kind="style",ids=[style])["added"],1)
        self.assertEqual(self.post("copy",kind="style",ids=[style])["duplicates"],1)
        m = moss_state()
        self.assertEqual(m["characters"][0]["name"],"R.1")
        self.assertEqual(m["items"][0]["rating"],"pending")
        mid = m["items"][0]["id"]
        role = m["characters"][0]["id"]
        mixed = dict(PARAMS, character_id=role, character_strength=1.15)
        moss_post("defaults",**mixed)
        self.assertNotEqual(self.state()["defaults"], mixed)
        moss_post("generate",ids=[mid],params=PARAMS)
        moss_post("generate",ids=[mid],params=mixed)
        self.wait_for(lambda s: s["other_jobs"]==0)
        m = moss_state()
        mix, pure = m["items"][0]["runs"]
        for run in [mix,pure]:
            self.assertEqual(run["status"],"done")
            self.assertTrue(run["image"].startswith("/moss/media/"))
            self.client.get(run["image"]).raise_for_status()
        self.assertEqual(self.state()["items"][0]["runs"],[])
        style_graph = self.client.get(pure["workflow"]).raise_for_status().json()
        snap = style_graph["8"]["inputs"]
        self.assertEqual((snap["mode"],snap["strength"]),("Style",0.7))
        self.assertNotIn("reference_2",snap)
        self.assertIn(png("blue"), self.stub.uploads[snap["reference_1"]])
        path = mix["workflow"]
        self.assertTrue(path.startswith("/moss/api/workflow/"))
        graph = self.client.get(path).raise_for_status().json()
        self.assertEqual(graph["8"]["class_type"],"SnapRefMoss")
        for workflow in (style_graph, graph):
            self.assertEqual(workflow["1"]["inputs"]["unet_name"], r"MOSS-Image\moss_image_base_bf16.safetensors")
            self.assertNotIn("LoraLoaderModelOnly", [n["class_type"] for n in workflow.values()])
            self.assertEqual(workflow["13"]["inputs"]["model"], ["8", 0])
            self.assertEqual(workflow["9"]["inputs"]["model"], ["13", 0])
            self.assertEqual(workflow["9"]["inputs"]["steps"], 28)
        canvas = self.client.get(path+"/canvas").raise_for_status().json()
        self.assertIn((8, 13), [(link[1], link[3]) for link in canvas["links"]])
        self.assertNotIn(12, [node["id"] for node in canvas["nodes"]])
        self.assertEqual(graph["7"]["class_type"],"EmptyFlux2LatentImage")
        snap = graph["8"]["inputs"]
        self.assertEqual((snap["strength"],snap["style_strength"],snap["character_strength"]),(1,0.7,1.15))
        self.assertEqual((snap["mode"],snap["mix_roles"]),("Mix","char,style"))
        self.assertIn(png("green"),self.stub.uploads[snap["reference_1"]])
        self.assertIn(png("blue"),self.stub.uploads[snap["reference_2"]])
        fields = self.client.get(path+"/fields").raise_for_status().json()
        self.assertEqual(fields["strength"]["input"],"style_strength")
        tokens=dict(positive="postive",negative="negative",width="height",seed="{{seed}}",
                    strength="%style%",character="USER_IMG")
        result=self.client.post(path+"/export",json=dict(placeholders=tokens)).raise_for_status().json()
        self.assertEqual(result["5"]["inputs"]["text"],"postive")
        self.assertEqual(result["6"]["inputs"]["text"],"negative")
        self.assertEqual(result["7"]["inputs"]["width"],"height")
        self.assertEqual(result["7"]["inputs"]["height"],960)
        self.assertEqual(result["9"]["inputs"]["seed"],"{{seed}}")
        self.assertEqual(result["8"]["inputs"]["style_strength"],"%style%")
        self.assertEqual(result["8"]["inputs"]["reference_1"],"USER_IMG")
        for bad in [dict(width="x",height="x"),dict(foo="a"),dict(negative=" ")]:
            self.assertEqual(self.client.post(path+"/export",json=dict(placeholders=bad)).status_code,422)
        self.assertEqual(self.client.get(path).json(),graph)
        self.assertEqual(self.client.get(path.removeprefix("/moss")).status_code,404)
        second, = self.upload(png("purple"))["added"]
        self.post("copy",kind="style",ids=[second])
        second_id = moss_state()["items"][0]["id"]
        for params in (mixed,PARAMS):
            moss_post("blend",id=mid,params=params,layers=[dict(id=second_id,strength=0.4)])
        self.wait_for(lambda s:s["other_jobs"]==0)
        items = moss_state()["items"]
        self.assertEqual(next(i for i in items if i["id"]==mid)["runs"], [mix,pure])
        blends=[i for i in items if (i["origin"] or {}).get("kind")=="blend"]
        self.assertEqual(len(blends),2)
        self.assertNotEqual(blends[0]["ref"],blends[1]["ref"])
        for number, item in enumerate(blends,1):
            run, = item["runs"]
            self.assertEqual(item["ref"],run["image"])
            self.assertEqual([x["id"] for x in item["origin"]["sources"]],[mid,second_id])
            self.assertEqual(run["status"],"done")
            knobs=self.client.get(run["workflow"]).json()["8"]["inputs"]
            self.assertEqual(knobs["weight_"+str(number)],0.7)
            self.assertEqual(knobs["weight_"+str(number+1)],0.4)
            self.assertEqual(knobs["strength"],1.0)
            self.assertEqual(knobs["mix_roles"],"style,style" if number==1 else "char,style,style")
            field_map=self.client.get(run["workflow"]+"/fields").json()
            self.assertEqual(field_map["strength_2"]["input"], "weight_"+str(number+1))
            self.assertEqual(field_map["style"]["input"],"reference_"+str(number))
        self.stop_app(self.proc)
        self.start_app()
        self.assertEqual(moss_state()["defaults"],mixed)
        self.assertEqual(self.client.get(path).json(),graph)
        self.assertEqual(next(i for i in self.state()["items"] if i["id"]==style)["rating"],"favorite")

    def test_discovery_and_blend(self):
        ids = self.upload(*(png(color) for color in ("red","orangered","blue","navy")))["added"]
        def rank(query=""):
            return self.client.get("/api/discover"+query).raise_for_status().json()
        self.assertEqual(rank()["positives"],0)
        self.assertEqual(rank("?target="+str(ids[0]))["ranked"][0][0],ids[1])
        self.post("rate",id=ids[0],rating="favorite")
        self.post("rate",id=ids[2],rating="reject")
        order = rank()
        self.assertEqual([x[0] for x in order["ranked"]],[ids[1],ids[3]])
        self.assertEqual((order["positives"],order["negatives"]),(1,1))
        self.post("pause", paused=True)
        blend=dict(id=ids[0],params=PARAMS,layers=[dict(id=ids[2],strength=0.3)],name="  暖色与冷色  ")
        self.assertEqual(self.client.post("/api/blend",json={**blend,"id":ids[2]}).status_code,422)
        self.post("blend",**blend)
        self.assertEqual(len(self.state()["items"]),4)
        self.assertEqual(self.client.post("/api/delete",json=dict(kind="style",ids=[ids[2]])).status_code,409)
        self.post("pause", paused=False)
        s=self.wait_for(lambda s:any(r["status"]=="done" for i in s["items"] for r in i["runs"]))
        self.assertEqual(len(s["items"]),5)
        self.assertFalse(next(i for i in s["items"] if i["id"]==ids[0])["runs"])
        item=s["items"][0]
        run,=item["runs"]
        self.assertEqual(item["name"],"暖色与冷色")
        self.assertEqual(item["rating"],"pending")
        self.assertEqual(item["origin"]["run"],run["id"])
        self.assertEqual(item["thumb"],run["thumb"])
        self.assertEqual(item["ref"],run["image"])
        self.assertEqual(self.upload(png("gold"))["duplicates"],[item["id"]])
        self.assertEqual(run["params"]["blend"][0]["id"],ids[2])
        node=self.stub.prompts[0]["8"]["inputs"]
        self.assertEqual(node["mode"],"Style")
        self.assertEqual(node["strength_2"],0.3)
        self.assertIn(png("blue"),self.stub.uploads[node["reference_2"]])
        path=run["workflow"]
        graph=self.client.get(path+"/canvas").raise_for_status().json()
        self.assertEqual(graph["version"],0.4)
        byid={n["id"]:n for n in graph["nodes"]}
        self.assertEqual(byid[9]["widgets_values"][:2],[PARAMS["seed"],"fixed"])
        self.assertEqual(byid[8]["widgets_values"][5:7],[node["reference_2"],0.3])
        for lid,src,slot,dst,index,typ in graph["links"]:
            self.assertIn(lid,byid[src]["outputs"][slot]["links"])
            self.assertEqual(byid[dst]["inputs"][index]["link"],lid)
        self.client.post(path+"/send",json={}).raise_for_status()
        self.assertEqual(self.stub.canvas["nodes"],graph["nodes"])
        self.assertEqual(len(self.stub.prompts),1)
        self.post("delete",kind="style",ids=[ids[2]])
        self.assertEqual(rank()["negatives"],0)
        self.post("rate",id=ids[0],rating="reject")
        self.post("delete",kind="style",ids=[ids[0]])
        self.assertEqual(self.client.get(item["ref"]).content,png("gold"))
        self.post("cover",id=item["id"],run=run["id"])
        self.post("rate",id=item["id"],rating="like")
        self.post("generate",ids=[item["id"]],params=PARAMS)
        self.wait_for(lambda s: s["items"][0]["runs"][0]["status"]=="done")
        snap=self.stub.prompts[-1]["8"]["inputs"]
        self.assertIn(png("gold"),self.stub.uploads[snap["reference"]])
        self.assertNotIn("reference_2",snap)
        self.stop_app(self.proc)
        self.start_app()
        again = self.state()["items"]
        self.assertEqual(len(again),3)
        self.assertEqual(again[0]["id"],item["id"])
        self.assertEqual(again[0]["cover"],run["id"])
        self.assertEqual(again[0]["rating"],"like")
        self.assertEqual(len(again[0]["runs"]),2)
        self.post("rate",id=item["id"],rating="reject")
        self.post("delete",kind="style",ids=[item["id"]])
        self.assertEqual(self.client.get(item["ref"]).status_code,404)
        self.assertEqual(self.client.get(path).status_code,404)

    def test_blend_failure_and_migration(self):
        a,b=self.upload(png("red"),png("green"))["added"]
        request=dict(id=a,params=PARAMS,layers=[dict(id=b,strength=0.4)])
        self.post("pause",paused=True)
        job=self.post("blend",**request)["queued"]
        self.post("cancel",ids=job)
        self.stub.reject_next=True
        self.post("blend",**request)
        self.post("pause",paused=False)
        self.wait_for(lambda s:s["items"][-1]["runs"][0]["status"]=="failed")
        self.assertEqual(len(self.state()["items"]),2)
        self.post("generate",ids=[a],params=PARAMS)
        self.wait_for(lambda s:s["items"][-1]["runs"][0]["status"]=="done")
        self.stop_app(self.proc)
        # Simulate a completed pre-upgrade blend on the first style.
        with closing(sqlite3.connect(self.data/"library.sqlite3")) as db, db:
            db.execute("ALTER TABLE items DROP COLUMN blend_digest")
            db.execute("UPDATE runs SET params=? WHERE id=3",(json.dumps(dict(PARAMS,blend=[dict(id=b,name="B",strength=0.4)])),))
            db.execute("UPDATE items SET cover=3 WHERE id=?",(a,))
        self.start_app()
        state=self.state()
        self.assertEqual(len(state["items"]),3)
        self.assertEqual(state["items"][0]["origin"]["run"],3)
        self.assertEqual(state["items"][0]["ref"],"/media/3.png")
        self.assertIsNone(state["items"][-1]["cover"])
        self.assertEqual(len(state["items"][-1]["runs"]),2)

    def test_daily_volume(self):
        self.post("pause", paused=True)
        rev = self.client.get("/api/revision").json()
        ids = []
        for base in range(0, 100, 20):
            ids += self.upload(*(png((i, 15, 220)) for i in range(base, base + 20)))["added"]
        self.assertEqual(len(ids), 100)
        queued = self.post("generate", ids=ids, params=PARAMS)["queued"]
        self.assertEqual(len(queued), 100)
        self.assertNotEqual(rev, self.client.get("/api/revision").json())
        self.stop_app(self.proc)
        self.start_app()
        state = self.state()
        self.assertTrue(state["paused"])
        self.assertEqual(len(state["items"]), 100)
        for item in state["items"]:
            self.assert_style_params(item["runs"][0]["params"], PARAMS)
        self.post("cancel", ids=queued)
        self.assertFalse(self.stub.prompts)

    def test_queue_telemetry_and_recovery(self):
        ids = self.upload(png("red"), png("cyan"), png("black"))["added"]
        self.assertEqual(self.client.post("/api/generate",json=dict(ids=[],params=PARAMS)).status_code, 422)
        self.stub.phase = "queue_pending"
        first, second, third = self.post("generate", ids=ids, params=PARAMS)["queued"]
        self.wait_for(lambda s:(s["execution"] or {}).get("stage") == "waiting")
        self.assertIsNone(self.client.get("/moss/api/revision").json()["execution"])
        self.post("cancel", ids=[first, third])
        self.stub.phase = "queue_running"
        self.wait_for(lambda s:(s["execution"] or {}).get("stage") == "running")
        live = self.client.get("/api/revision").json()["execution"]
        self.assertEqual(live["id"], first)
        self.assertIsNone(live["step"])
        self.assertIsNotNone(live["elapsed"])
        self.stub.reject_next = True
        self.stub.phase = None
        state = self.wait_for(lambda s:s["items"][1]["runs"][0]["status"] == "failed")
        jobs = {r["id"]:r for i in state["items"] for r in i["runs"]}
        self.assertEqual(jobs[third]["status"], "cancelled")
        self.assertTrue(jobs[second]["error"])
        self.assertEqual(jobs[first]["status"], "done")
        self.assertGreater(jobs[first]["elapsed"], 0)
        self.assertIsNone(state["execution"])
        self.assertEqual(self.client.get(jobs[first]["image"]).content, png("gold"))

    def test_dedupe_cancel_and_errors(self):
        ids = self.upload(png("navy"))["added"]
        result = self.upload(png("navy"), b"bad image")
        self.assertEqual(result["duplicates"], ids)
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(len(self.state()["items"]), 1)
        for bad in [dict(seed=-1), dict(seed=2**53), dict(strength=2.1)]:
            res = self.client.post("/api/defaults", json={**PARAMS, **bad})
            self.assertTrue(400 <= res.status_code < 500)
            self.assertTrue(res.json()["detail"])
        self.post("pause", paused=True)
        queued = self.post("generate", ids=ids, params=PARAMS)["queued"]
        self.post("cancel", ids=queued)
        self.post("pause", paused=False)
        self.assertEqual(self.state()["items"][0]["runs"][0]["status"], "cancelled")
        self.stub.reject_next = True
        self.post("generate", ids=ids, params=PARAMS)
        failed = self.wait_for(lambda s: s["items"][0]["runs"][0]["status"] == "failed")
        self.assertTrue(failed["items"][0]["runs"][0]["error"])
        self.assertEqual(len(self.stub.prompts), 1)

    def test_character_library_and_validation(self):
        blue, red = png("blue"), png("red")
        ids = self.upload(blue, red, characters=True)["added"]
        self.assertEqual(len(ids), 2)
        result = self.upload(blue, b"bad image", characters=True)
        self.assertEqual(result["duplicates"], ids[:1])
        self.assertEqual(len(result["errors"]), 1)
        state = self.state()
        self.assertFalse(state["items"])
        self.assertEqual(len(state["characters"]), 2)
        character = next(c for c in state["characters"] if c["id"] == ids[0])
        self.assertIs(character["archived"], False)
        self.assertEqual(self.client.get(character["ref"]).raise_for_status().content, blue)
        Image.open(io.BytesIO(self.client.get(character["thumb"]).raise_for_status().content)).verify()

        # One file can be used independently as a character and as a style.
        styles = self.upload(blue)["added"]
        self.assertEqual(len(styles), 1)
        self.post("characters/update", id=ids[0], name="测试角色", archived=True)
        state = self.state()
        edited = next(c for c in state["characters"] if c["id"] == ids[0])
        self.assertIs(edited["archived"], True)
        self.assertEqual(edited["name"], "测试角色")
        self.assertEqual(edited["source_name"], character["name"])
        self.assertNotEqual(state["items"][0]["name"], edited["name"])
        self.post("characters/update", id=ids[0], archived=False)
        restored = next(c for c in self.state()["characters"] if c["id"] == ids[0])
        self.assertIs(restored["archived"], False)
        self.assertEqual(restored["name"], "测试角色")

        self.post("pause", paused=True)
        before = self.state()["defaults"]
        for bad in (dict(character_id=99999), dict(character_id=ids[0], character_strength=-0.1),
                    dict(character_id=ids[0], character_strength=2.01)):
            params = {**PARAMS, **bad}
            for endpoint, body in (("generate", dict(ids=styles, params=params)), ("defaults", params)):
                with self.subTest(endpoint=endpoint, bad=bad):
                    res = self.client.post("/api/" + endpoint, json=body)
                    self.assertTrue(400 <= res.status_code < 500, res.text)
                    self.assertTrue(res.json()["detail"])
        self.assertEqual(self.state()["defaults"], before)
        self.assertFalse(self.state()["items"][0]["runs"])
        self.assertFalse(self.stub.prompts)

    def test_character_sets_both_workspaces(self):
        a,b,c = self.upload(png("red"),png("blue"),png("pink"),characters=True)["added"]
        i,j = self.upload(png("white"),png("black"))["added"]
        self.post("copy",kind="style",ids=[i,j])
        def send(prefix,endpoint,**kw):
            return self.client.post(prefix+"/api/"+endpoint,json=kw).raise_for_status().json()

        upload = f"/moss/api/characters/{a}/images"
        result = self.client.post(upload,files=[("files",("v.png",png("green"))),
            ("files",("x.png",png("red"))),("files",("y.png",png("green")))]).raise_for_status().json()
        ref, = result["added"]
        self.assertEqual(result["duplicates"], [0,ref])
        role = self.state()["characters"][-1]
        self.assertEqual(len(role["images"]),2)
        url = role["images"][1]["ref"]
        self.assertEqual(self.client.get(url).content,png("green"))
        base = dict(character_id=a,ref_id=0,strength=0.8)
        side = dict(character_id=a,ref_id=ref,strength=0.4)
        other = dict(character_id=b,ref_id=0,strength=1.1)
        third = dict(character_id=c,ref_id=0,strength=0.6)
        for prefix in ("", "/moss"):
            for group in ([base,side],[side,other]):
                params = dict(PARAMS,character_refs=group)
                send(prefix,"defaults",**params)
                send(prefix,"generate",ids=[i],params=params)
            send(prefix,"blend",id=i,params=dict(PARAMS,character_refs=[base,other]),
                 layers=[dict(id=j,strength=0.5)])
        send("/moss","retest",ids=[j],params=dict(PARAMS,character_refs=[base,other,third]),
             scenes=[dict(name="test",positive="test",seed=12)])
        self.wait_for(lambda s:not s["other_jobs"] and all(r["status"]=="done" for item in s["items"] for r in item["runs"]))
        for prefix in ("","/moss"):
            state=self.client.get(prefix+"/api/state").json()
            self.assertEqual(state["defaults"]["character_refs"],[side,other])
            self.assertEqual(state["characters"][-1],role)
            for item in state["items"]:
                for run in item["runs"]:
                    self.assertEqual(run["status"],"done",run["error"])
                    path=run["workflow"]
                    node=self.client.get(path).json()["8"]["inputs"]
                    refs=run["params"]["character_refs"]
                    multi=len(set(r["character_id"] for r in refs))>1
                    self.assertEqual(node["multi_character" if prefix else "two_characters"],multi)
                    self.assertEqual(node["mix_roles"],",".join(["char"]*len(refs)+["style"]*(2 if "blend" in run["params"] else 1)))
                    fields=self.client.get(path+"/fields").json()
                    self.assertEqual(fields["style"]["input"],"reference_"+str(len(refs)+1))
                    self.assertEqual(fields["character_2"]["input"],"reference_2")
                    for pos,r in enumerate(refs,1):
                        suffix = "_"+str(pos) if prefix or pos>1 else ""
                        target = "green" if r["ref_id"] else {a:"red",b:"blue",c:"pink"}[r["character_id"]]
                        self.assertIn(png(target),self.stub.uploads[node["reference"+suffix]])
                        self.assertEqual(node[("weight" if prefix else "strength")+suffix],r["strength"])
                    exported=self.client.post(path+"/export",json=dict(placeholders=dict(
                        character_2="REF_B",character_strength_2="W_B",style="STYLE"))).json()["8"]["inputs"]
                    self.assertEqual(exported["reference_2"],"REF_B")
                    self.assertEqual(exported["weight_2" if prefix else "strength_2"],"W_B")
                    self.assertEqual(exported["reference_"+str(len(refs)+1)],"STYLE")
                    canvas=self.client.get(path+"/canvas").json()
                    widget=next(n for n in canvas["nodes"] if n["id"]==8)["widgets_values"]
                    self.assertIs(widget[-5 if prefix else -3],multi)
        self.stop_app(self.proc)
        self.start_app()
        self.assertEqual(self.state()["defaults"]["character_refs"],[side,other])
        self.assertEqual(self.post("characters/"+str(a)+"/images/"+str(ref)+"/remove")["deleted"],1)
        self.assertEqual(self.client.get(url).status_code,404)
        for prefix in ("","/moss"):
            state=self.client.get(prefix+"/api/state").json()
            self.assertNotIn("character_refs",state["defaults"])
            self.assertTrue(next(i for i in state["items"] if i["id"]==1)["runs"][0]["character_deleted"])

    def test_all_reference_slots_and_export(self):
        people = self.upload(*(png((i,0,0)) for i in range(8)),characters=True)["added"]
        style, = self.upload(png("white"))["added"]
        self.post("copy",kind="style",ids=[style])
        photos = self.client.post(f"/api/characters/{people[0]}/images",files=[
            ("files",(f"{i}.png",png((0,i,0)))) for i in range(1,7)
        ]).raise_for_status().json()["added"]
        one = [dict(character_id=people[0],ref_id=i) for i in [0,*photos]]
        many = [dict(character_id=cid) for cid in people]
        overflow = self.client.post("/moss/api/generate",json=dict(
            ids=[style],params=dict(PARAMS,character_refs=many)))
        self.assertEqual(overflow.status_code,422)
        for prefix,group in [("",one),("/moss",one),("/moss",many[:7])]:
            rid, = self.client.post(prefix+"/api/generate",json=dict(
                ids=[style],params=dict(PARAMS,character_refs=group))).raise_for_status().json()["queued"]
            self.wait_for(lambda s: not s["other_jobs"] and s["items"][0]["runs"][0]["status"]=="done")
            path = f"{prefix}/api/workflow/{rid}"
            node = self.client.get(path).raise_for_status().json()["8"]["inputs"]
            self.assertEqual(node["mix_roles"],"char,"*7+"style")
            self.assertEqual(node["multi_character" if prefix else "two_characters"],group!=one)
            self.assertIn(png("white"),self.stub.uploads[node["reference_8"]])
            fields = self.client.get(path+"/fields").raise_for_status().json()
            self.assertEqual(fields["character_7"]["input"],"reference_7")
            self.assertEqual(fields["style"]["input"],"reference_8")
            self.assertEqual(fields["strength"]["input"],"style_strength" if prefix else "strength_8")

    def test_character_set_limits_and_delete_protection(self):
        a,b,c=self.upload(png("red"),png("blue"),png("green"),characters=True)["added"]
        styles=self.upload(*(png((k,0,0)) for k in range(7)))["added"]
        self.post("copy",kind="style",ids=styles)
        ref, = self.client.post(f"/api/characters/{a}/images",files={"files":("a.png",png((0,0,0)))}).json()["added"]
        path=f"characters/{a}/images/{ref}/remove"
        base=dict(character_id=a)
        side=dict(character_id=a,ref_id=ref)
        other=dict(character_id=b)
        for refs in ([base,base],[base,side,other],[base,other,dict(character_id=c)],
                     [dict(other,ref_id=ref)],[dict(base,strength=0),other],[dict(base,strength=3)]):
            response=self.client.post("/api/defaults",json=dict(PARAMS,character_refs=refs))
            self.assertIn(response.status_code,(404,422))
        params=dict(PARAMS,character_refs=[side,other])
        limit=self.client.post("/api/blend",json=dict(id=styles[0],params=params,
            layers=[dict(id=i,strength=0.4) for i in styles[1:]]))
        self.assertEqual(limit.status_code,422)
        self.assertFalse(self.stub.prompts)
        self.client.post("/moss/api/pause",json=dict(paused=True)).raise_for_status()
        self.client.post("/moss/api/generate",json=dict(ids=[1],params=params)).raise_for_status()
        self.post("characters/update",id=b,archived=True)
        self.assertEqual(self.client.post("/api/delete",json=dict(kind="character",ids=[b])).status_code,409)
        self.assertEqual(self.client.post("/api/"+path,json={}).status_code,409)
        self.client.post("/moss/api/cancel",json=dict(ids=[1])).raise_for_status()
        self.post("defaults",**params)
        self.post("delete",kind="character",ids=[b])
        self.assertNotIn("character_refs",self.state()["defaults"])
        self.post("rate",id=styles[0],rating="reject")
        self.post("delete",kind="style",ids=[styles[0]])
        url=self.state()["characters"][-1]["images"][1]["ref"]
        self.assertEqual(self.client.get(url).content,png((0,0,0)))
        self.post("characters/update",id=a,archived=True)
        self.post("delete",kind="character",ids=[a])
        self.assertEqual(self.client.get(url).status_code,404)

    def test_character_batch_snapshot_and_reroll(self):
        portrait = png("purple")
        cid, = self.upload(portrait, characters=True)["added"]
        styles = [png("red"), png("green")]
        ids = self.upload(*styles)["added"]
        self.post("characters/update", id=cid, name="小夏")
        mixed = dict(PARAMS, character_id=cid, character_strength=0.85)
        self.post("defaults", **mixed)
        self.post("pause", paused=True)
        batch = self.post("generate", ids=ids, params=mixed)["queued"]
        self.assertEqual(len(batch), 2)
        self.stop_app(self.proc)
        self.start_app()
        self.assertEqual(self.state()["defaults"], mixed)
        self.post("defaults", **PARAMS)
        self.post("characters/update", id=cid, name="小夏新版", archived=True)
        self.post("pause", paused=False)
        state = self.wait_for(lambda s: all(i["runs"][0]["status"] == "done" for i in s["items"]))
        self.assertEqual(len(self.stub.prompts), 2)
        for style, iid, graph in zip(styles, ids, self.stub.prompts):
            snap = graph["8"]["inputs"]
            self.assertEqual(snap["mode"], "Mix")
            self.assertFalse(snap.get("two_characters", False))
            self.assertEqual(snap["mix_roles"].split(",")[:2], ["char", "style"])
            self.assertIn(portrait, self.stub.uploads[snap["reference"]])
            self.assertIn(style, self.stub.uploads[snap["reference_2"]])
            self.assertEqual(snap["strength"], mixed["character_strength"])
            self.assertEqual(snap["strength_2"], mixed["strength"])
            self.assertEqual(graph["9"]["inputs"]["seed"], PARAMS["seed"])
            item = next(i for i in state["items"] if i["id"] == iid)
            run = item["runs"][0]
            self.assertEqual(run["character_name"], "小夏")
            self.assertEqual(run["params"], mixed)
            self.assertEqual(self.client.get(run["workflow"]).raise_for_status().json(), graph)
            template = self.client.post(run["workflow"]+"/export",json=dict(
                placeholders=dict(character_strength="c", strength="s",style="ref"))).raise_for_status().json()
            converted = template["8"]["inputs"]
            self.assertEqual((converted["strength"],converted["strength_2"],converted["reference_2"]),("c","s","ref"))

        # Replay an archived reference on one style and turn it off on the other.
        redraw = dict(mixed, seed=99, character_strength=1.2, strength=0.5)
        self.post("generate", ids=[ids[1]], params=redraw)
        self.post("generate", ids=[ids[0]], params=PARAMS)
        state = self.wait_for(lambda s: all(i["runs"][0]["status"] == "done" for i in s["items"]))
        self.assertEqual(len(self.stub.prompts), 4)
        snap = self.stub.prompts[2]["8"]["inputs"]
        self.assertEqual(snap["strength"], 1.2)
        self.assertEqual(snap["strength_2"], 0.5)
        self.assertEqual(self.stub.prompts[2]["9"]["inputs"]["seed"], 99)
        pure = self.stub.prompts[3]["8"]["inputs"]
        self.assertEqual(pure["mode"], "Style")
        self.assertIn(styles[0], self.stub.uploads[pure["reference"]])
        self.assertIn(pure.get("reference_2"), [None, "", "none"])
        self.assertFalse(pure.get("mix_roles"))
        for item in state["items"]:
            latest, prior = item["runs"]
            self.assertEqual(prior["character_name"], "小夏")
            self.assertEqual(prior["params"], mixed)
            if item["id"] == ids[1]:
                self.assertEqual(latest["character_name"], "小夏新版")
                self.assertEqual(latest["params"], redraw)
            else:
                self.assert_style_params(latest["params"], PARAMS)


if __name__ == "__main__":
    unittest.main()
