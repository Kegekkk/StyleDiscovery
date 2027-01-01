"""Read the node catalogue for a workflow without uploading or submitting anything."""
import argparse
import json
from pathlib import Path

import httpx
from preferences import (CHOICES, Connection, RenderSettings, configure_graph, fetch_catalog,
                         input_options, read_widgets, workflow_choices)

ROOT = Path(__file__).resolve().parent
TEMPLATES = {"anima": "workflow.json", "moss": "workflow.moss.json"}
FILES = ("unet_name", "clip_name", "vae_name", "adapter")


def inspect_workflow(graph, catalog, fields=FILES):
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
        for key in fields:
            if key not in node["inputs"]:
                continue
            value = node["inputs"][key]
            options = input_options(catalog[name], key)
            if not isinstance(options, list):
                issues.append(f"{name}.{key} 无可用文件列表，请手动核对 {value}")
            elif value not in options:
                matched = next((p for p in options if p.replace("\\", "/") == value.replace("\\", "/")), None)
                hint = f"（可在工作流设置中选择 {matched}）" if matched else ""
                issues.append(f"{name}.{key} 找不到 {value}{hint}")
        if name in ("SnapRefMoss", "SnapRefSimple"):
            required = {"mix_roles", "mode", "reference_2"}
            required.update({"multi_character", "character_strength", "style_strength"}
                            if name == "SnapRefMoss" else {"two_characters"})
            for field in sorted(required - inputs.keys()):
                issues.append(f"{name} 缺少 {field}，请检查节点版本")
    return issues


# Download pages from docs/setup.md. A missing file may already exist under a
# custom name, so these are references, never automatic downloads.
SOURCES = {
    "anima": ("https://huggingface.co/circlestone-labs/Anima/tree/main/split_files",
              "https://huggingface.co/0ppxnhximxr/snapref-v3/tree/main",
              "https://github.com/ArcAnima/SnapRef"),
    "moss": ("https://huggingface.co/Comfy-Org/MOSS-Image/tree/main",
             "https://huggingface.co/0ppxnhximxr/SnapRef-Moss-v4/tree/main",
             "https://github.com/ArcAnima/SnapRef/blob/main/comfyui_nodes/snapref_moss/README.md"),
}
DECODER_SOURCE = "https://huggingface.co/NekoPatsu/Flux2VAE-to-PixelDecoder"


def file_matches(value, options):
    """Prefer exact path, then normalized path, then an unambiguous basename."""
    if value in options:
        return [value]
    def normalize(name):
        return name.replace("\\", "/").casefold()
    names = sorted(set(options))
    path = normalize(value)
    return ([n for n in names if normalize(n) == path] or
            [n for n in names if normalize(n).split("/")[-1] == path.split("/")[-1]])


def plan_workflow(key, template, saved, catalog):
    """Compute a patch, never guess an architecture from a partial filename."""
    base, adapter, snapref = SOURCES[key]
    options = workflow_choices(template, catalog)
    settings = RenderSettings.model_validate(read_widgets(template) | saved).model_dump()
    changes, unresolved, links = {}, {}, {}
    for field in FILES:
        choices = file_matches(settings[field], options["options"][field])
        if len(choices) != 1:
            unresolved[field] = dict(expected=settings[field], matches=choices)
            links[field] = adapter if field == "adapter" else base
        elif choices[0] != settings[field]:
            changes[field] = choices[0]
    proposed = RenderSettings.model_validate(settings | changes).model_dump()
    graph = configure_graph(template, proposed)
    fields = (*CHOICES, "pid_name", "precision", "lora_name")
    issues = inspect_workflow(graph, catalog, fields)
    if any("SnapRef" in issue for issue in issues):
        links["SnapRef"] = snapref
    if any("Flux2PixelDecoder" in issue for issue in issues):
        links["pixel_decoder"] = DECODER_SOURCE
    if options["missing"]:
        links["ComfyUI"] = "https://github.com/Comfy-Org/ComfyUI"
    return dict(ready=not (issues or unresolved), files={k: settings[k] for k in FILES},
                changes=changes, unresolved=unresolved, issues=issues, sources=links)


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
