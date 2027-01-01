"""Prepare a local StyleDiscovery install, or audit one without generating images."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import platform
import re
import shutil
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def install():
    """Keep pip output off stdout so --json always produces one document."""
    if sys.version_info < (3, 11):
        raise ValueError("需要 Python 3.11 或更高版本")
    if not PYTHON.exists():
        subprocess.run([sys.executable, "-m", "venv", ROOT / ".venv"], check=True, stdout=sys.stderr)
    for args in (["install", "-r", ROOT / "requirements.txt"], ["check"]):
        subprocess.run([PYTHON, "-m", "pip", *args], check=True, stdout=sys.stderr)


def output(command):
    try:
        return subprocess.check_output(command, timeout=6, stderr=subprocess.DEVNULL).decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return ""


def python_processes():
    # Inspect Python main.py launches only. Never include command lines in the report.
    if os.name == "nt":
        script = """[Console]::OutputEncoding=[Text.Encoding]::UTF8
Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
Where-Object { $_.CommandLine -match 'main\\.py' } |
ForEach-Object { $_.ExecutablePath + "\t" + $_.CommandLine }"""
        for line in output(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]).splitlines():
            exe, _, command = line.partition("\t")
            if exe and command:
                yield Path(exe).parent, command
    elif Path("/proc").is_dir():
        for item in Path("/proc").glob("[0-9]*/comm"):
            try:
                if item.read_text().strip().startswith("python"):
                    args = (item.parent / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
                    yield (item.parent / "cwd").resolve(), args
            except OSError:
                continue


def discover(folder=None):
    roots = [ROOT.parent, Path.home(), Path.home() / "Desktop", Path.home() / "Documents"]
    if folder:
        roots.insert(0, folder)
    if os.getenv("COMFYUI_HOME"):
        roots.insert(0, Path(os.environ["COMFYUI_HOME"]))
    ports = set()
    for base, command in python_processes():
        match = re.search(r'(?:"([^"]*main\.py)"|([^\s"]*main\.py))(?=\s|$)', command, re.I)
        if not match:
            continue
        main = base / (match[1] or match[2])
        roots.extend([main.parent, base.parent, base.parent.parent])
        if "comfyui" in str(main).lower() or (main.parent / "comfy").is_dir():
            port = re.search(r"(?:^|\s)--port(?:=|\s+)(\d+)\b", command)
            if port and 0 < int(port[1]) <= 65535:
                ports.add(int(port[1]))
    paths = set()
    for root in roots:
        for directory in (root, root / "ComfyUI", root / "ComfyUI_windows_portable" / "ComfyUI"):
            if (directory / "main.py").is_file() and (directory / "comfy").is_dir():
                paths.add(str(directory.resolve()))
    return dict(paths=sorted(paths), ports=sorted(ports))


def local_gpu():
    if not shutil.which("nvidia-smi"):
        return []
    rows = output(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
    return [dict(name=name.strip(), vram_mib=int(size)) for row in rows.splitlines()
            for name, _, size in [row.rpartition(",")] if size.strip().isdigit()]


def saved_workflow(data, key):
    path = (data / "moss" if key == "moss" else data) / "library.sqlite3"
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT value FROM settings WHERE key='workflow_settings'").fetchone()
        return json.loads(row[0]) if row else {}


def load_catalog(url):
    import httpx
    from preferences import fetch_catalog
    with httpx.Client(base_url=url, trust_env=False, timeout=4) as client:
        stats = client.get("/system_stats").raise_for_status().json()
        if not isinstance(stats, dict) or not isinstance(stats.get("devices"), list):
            raise ValueError("无效的 ComfyUI 状态")
        devices = [dict(name=d.get("name"), type=d.get("type"),
                        vram_mib=int(d.get("vram_total") or 0) // 1048576) for d in stats["devices"]]
        return fetch_catalog(client), devices


def running_config(data):
    import httpx
    from preferences import Connection
    marker = data / ".running-port"
    if not marker.exists():
        return None
    try:
        port = int(marker.read_text())
        if not 0 < port <= 65535:
            return None
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=3) as client:
            config = Connection.model_validate(client.get("/api/connection").raise_for_status().json()["active"])
            if config.port == port and all(client.get(path).raise_for_status().json().get("rev")
                                           for path in ("/api/revision", "/moss/api/revision")):
                return config
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def apply_plan(data, config, plans, saved):
    from check_comfy import TEMPLATES
    from comfy import Workflow
    from library import Library
    from preferences import Connection
    from server import lock_library

    with lock_library(data):
        config.check_port(None)
        if Connection.load(data) != saved:
            raise ValueError("连接设置已改变，请重新检查")
        changes = {k: p["changes"] for k, p in plans.items() if p["ready"] and p["changes"]}
        if changes or config.comfy_url != saved.comfy_url:
            anima = Library(data, Workflow(ROOT / TEMPLATES["anima"]))
            moss = Library(data / "moss", Workflow(ROOT / TEMPLATES["moss"]), "/moss", characters=anima)
            if config.comfy_url != saved.comfy_url and (anima.busy_count() or moss.busy_count()):
                raise ValueError("仍有未完成的队列任务，不能切换 ComfyUI")
            for key, patch in changes.items():
                lib = anima if key == "anima" else moss
                with lib.connect() as db:
                    current = lib.current_workflow(db)
                if any(current[k] != v for k, v in plans[key]["files"].items()):
                    raise ValueError("工作流已改变，请重新检查")
                lib.set_workflow(current | patch)
        if config != saved or not (data / "connection.json").exists():
            config.save(data)


def check(args, report):
    import httpx
    from check_comfy import TEMPLATES, plan_workflow
    from preferences import Connection

    saved = Connection.load(args.data)
    running = running_config(args.data)
    active = running or saved
    url = args.comfy_url or active.comfy_url
    port = active.port if args.port is None else args.port
    config = Connection(comfy_url=url, port=port)
    errors = report["errors"]
    report.update(running=bool(running), connection=config.model_dump())
    if running and args.apply:
        errors.append("选片台正在运行。请在界面中保存设置，或停服后再执行 --apply")
    if args.verify and config != running:
        errors.append("选片台未启动或实际连接与指定值不符，请检查数据目录和启动参数")
    if not args.comfy_url and not running and not any((args.data / name).exists()
                                                     for name in ("connection.json", "library.sqlite3")):
        ports = report["discovery"]["ports"]
        if len(ports) == 1:
            config = Connection(comfy_url=f"http://127.0.0.1:{ports[0]}", port=port)
        elif len(ports) > 1:
            errors.append("发现多个 ComfyUI 端口，请用 --comfy-url 指定")
            return 2
    report["connection"] = config.model_dump()
    try:
        config.check_port(running.port if running else None)
    except ValueError as exc:
        errors.append(str(exc))
        for candidate in range(8190, 8201):
            try:
                Connection(comfy_url=config.comfy_url, port=candidate).check_port(None)
            except ValueError:
                continue
            report["suggested_port"] = candidate
            break
    report["ui_url"] = f"http://127.0.0.1:{port}/"
    try:
        catalog, report["devices"] = load_catalog(config.comfy_url)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
        errors.append(f"无法读取 ComfyUI 状态或节点目录（{type(exc).__name__}），请启动服务或指定 --comfy-url")
        report["setup"] = "docs/setup.md"
        return 2
    plans = report["workflows"] = {}
    for key, filename in TEMPLATES.items():
        if args.workspace not in ("auto", "all", key):
            continue
        template = json.loads((ROOT / filename).read_text(encoding="utf-8-sig"))
        plans[key] = plan_workflow(key, template, saved_workflow(args.data, key), catalog)
    if errors:
        return 2
    ready = [key for key, plan in plans.items() if plan["ready"]]
    if not ready or (args.workspace == "all" and len(ready) != len(plans)):
        errors.append("所需工作流尚不完整，请核对缺失项、文件名和 docs/setup.md")
    if ready:
        # Prefer a working setup over a pending change. Anima is the lighter
        # default when both are available, not a prediction that a job fits.
        best = min(ready, key=lambda k: bool(plans[k]["changes"]))
        report["recommended"] = best
        report["recommendation"] = ("优先复用已就绪的配置。Anima 默认使用较小的文本编码器，适合先试。"
                                    if best == "anima" else "Moss 配置可用，适合自然语言提示词。")
        if report["devices"] and report["devices"][0]["type"] == "cpu":
            report["recommendation"] += " ComfyUI 当前使用 CPU，请先核对 GPU 配置。"
        if best == "moss":
            report["ui_url"] += "moss/"
    if errors:
        return 1
    pending = [key for key in ready if plans[key]["changes"]]
    if args.apply:
        apply_plan(args.data, config, plans, saved)
        report["applied"] = ready
    elif pending and (args.workspace != "auto" or len(pending) == len(ready)):
        errors.append("匹配到不同的模型路径。请在界面选择，或停服后执行 --apply 并重新检查")
        return 1
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", choices=("auto", "all", "anima", "moss"), default="auto")
    parser.add_argument("--comfy-dir", type=Path, help="ComfyUI or portable installation folder")
    parser.add_argument("--comfy-url", help="Trusted ComfyUI endpoint")
    parser.add_argument("--port", type=int, help="Local StyleDiscovery port")
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--json", action="store_true", help="Emit one machine-readable report")
    parser.add_argument("--install", action="store_true", help="Install requirements in the project .venv")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="Save verified paths and connection while stopped")
    mode.add_argument("--verify", action="store_true", help="Also require both gallery APIs to be running")
    args = parser.parse_args(argv)
    report = dict(python=platform.python_version(), interpreter=sys.executable, os=platform.system(), errors=[])
    code = 2
    try:
        if args.install:
            install()
            rest = [a for a in (sys.argv[1:] if argv is None else argv) if a != "--install"]
            return subprocess.call([PYTHON, "-B", Path(__file__).resolve(), *rest])
        report.update(discovery=discover(args.comfy_dir), local_gpu=local_gpu())
        code = check(args, report)
    except ImportError as exc:
        report["errors"].append(f"缺少 Python 依赖 {exc.name}，请使用 --install 或项目 .venv")
    except (OSError, subprocess.SubprocessError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError) as exc:
        report["errors"].append(f"{type(exc).__name__}: {exc}")
    report["exit_code"] = code
    print(json.dumps(report, ensure_ascii=args.json, indent=None if args.json else 2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
