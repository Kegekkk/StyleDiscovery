"""Read the node catalogue for a workflow without uploading or submitting anything."""
import argparse
import json
from pathlib import Path

import httpx
from preferences import Connection, fetch_catalog, input_options

ROOT = Path(__file__).resolve().parent
TEMPLATES = {"anima": "workflow.json", "moss": "workflow.moss.json"}
FILES = ("unet_name", "clip_name", "vae_name", "adapter")


def inspect_workflow(graph, catalog):
    issues = []
    for name in dict.fromkeys(node["class_type"] for node in graph.values()):
        if name not in catalog:
            issues.append(f"缺少节点 {name}")
    for node in graph.values():
        name = node["class_type"]
        if name not in catalog:
            continue
        spec = catalog[name]["input"]
        inputs = {**spec.get("required", {}), **spec.get("optional", {})}
        for key in FILES:
            if key not in node["inputs"]:
                continue
            value = node["inputs"][key]
            options = input_options(catalog[name], key)
            if not isinstance(options, list):
                issues.append(f"{name}.{key} 无可用文件列表，请手动核对 {value}")
            elif value not in options:
                matched = next((p for p in options if p.replace("\\", "/") == value.replace("\\", "/")), None)
                hint = f"（请在模板中改成 {matched}）" if matched else ""
                issues.append(f"{name}.{key} 找不到 {value}{hint}")
        if name in ("SnapRefMoss", "SnapRefSimple"):
            required = {"mix_roles", "mode", "reference_2"}
            required.update({"multi_character", "character_strength", "style_strength"}
                            if name == "SnapRefMoss" else {"two_characters"})
            for field in sorted(required - inputs.keys()):
                issues.append(f"{name} 缺少 {field}，请检查节点版本")
    return issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", choices=[*TEMPLATES, "all"], nargs="?", default="all")
    parser.add_argument("--comfy-url")
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    try:
        base = args.comfy_url or Connection.load(args.data).comfy_url
        with httpx.Client(base_url=base.rstrip("/").removesuffix("/api"), timeout=30, trust_env=False) as client:
            catalog = fetch_catalog(client)
    except (httpx.HTTPError, ValueError) as exc:
        print(f"无法读取 ComfyUI 节点，请检查地址及服务状态。{exc}")
        return 2
    failed = False
    for key, filename in TEMPLATES.items():
        if args.workspace not in ("all", key):
            continue
        try:
            graph = json.loads((ROOT / filename).read_text(encoding="utf-8-sig"))
            issues = inspect_workflow(graph, catalog)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
            issues = [f"无法检查 {filename}，请核对模板和节点格式。{exc}"]
        print(f"[{key}] " + ("需要检查" if issues else "节点和模型文件名检查通过"))
        for issue in issues:
            print("  - " + issue)
        failed |= bool(issues)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
