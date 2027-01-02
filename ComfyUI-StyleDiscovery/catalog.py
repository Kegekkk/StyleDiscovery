"""Read both workspaces locally. Naming adapted from Style Discovery library.py (Apache-2.0)."""
import json
import math
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple


class CatalogError(ValueError):
    pass


def data_root():
    here = Path(__file__).resolve().parent
    path = os.getenv("STYLE_DISCOVERY_DATA")
    if not path and (here / "config.json").is_file():
        try:
            path = json.loads((here / "config.json").read_text(encoding="utf-8-sig"))["data_dir"]
            if not isinstance(path, str) or not path.strip():
                raise ValueError("data_dir")
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise CatalogError("请检查插件 config.json 的 data_dir 设置") from exc
    if path:
        return (here / path).resolve()
    return here.parent / "StyleDiscovery" / "data"


@contextmanager
def library(space):
    if space not in ("anima", "moss"):
        raise CatalogError("未知画风库")
    root = data_root()
    if space == "moss":
        root = root / "moss"
    path = root / "library.sqlite3"
    if not path.is_file():
        raise CatalogError(f"找不到 {space} 画风库，请检查插件 config.json 中的 data_dir")
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only = ON")
            db.execute("BEGIN")
            yield db, root / "media"
    except sqlite3.Error as exc:
        raise CatalogError("画风库读取失败，请检查 Style Discovery 版本和数据库状态") from exc


def _metadata(raw):
    try:
        value = json.loads(raw) if raw else None
        return value if isinstance(value, dict) else {}
    except ValueError:
        return {}


def _name(row, origin):
    if row["display_name"]:
        return row["display_name"]
    if origin.get("kind") == "blend":
        return row["name"]
    stem = Path(row["name"]).stem
    artist, title = (" ".join((origin.get(k) or "").split()) for k in ("artist", "title"))
    if artist or (title and title != stem):
        parts = [artist, title if title != stem or not origin.get("id") else ""]
        return " · ".join(dict.fromkeys(filter(None, parts)))
    if origin.get("id"):
        return f"作品 #{origin['id']}"
    pixiv = re.fullmatch(r"(?:\d{1,4}_|20\d{6}_\d{6}_)?([1-9]\d{3,17})_p(\d+)(?:_master\d+)?", stem, re.I)
    if pixiv:
        page = int(pixiv[2])
        return f"作品 #{pixiv[1]}" + (f" · 第 {page+1} 张" if page else "")
    clean = re.sub(r"[\s_]+", " ", stem).strip()
    if not clean or re.fullmatch(r"(?:ComfyUI )?[\d -]+|[a-f0-9-]{20,}", clean, re.I):
        return f"画风 #{row['id']}"
    return clean


def _key(space, row):
    # IDs alone can be reused in a different database. Blend filenames are run numbers.
    digest = sha256((row["blend_digest"] or row["file"]).encode()).hexdigest()[:16]
    return f"{space}:{row['id']}:{digest}"


_FIELDS = "id,name,display_name,file,rating,origin,cover,card_preview,blend_digest"


def _sources(space, rows, media, sources):
    layers = []
    for source in sources:
        iid = source.get("id")
        row = rows.get(iid) if type(iid) is int else None
        if row is None:
            raise CatalogError("配方中的源画风已移除，仍可将融合成图作为单张参考")
        _file(media, row["file"])
        layers.append(dict(key=_key(space, row), weight=source.get("strength")))
    parse_recipe(layers)
    return layers


def _recipe(space, row, rows, media, origin):
    sources = origin.get("sources")
    if not isinstance(sources, list) or not sources or not all(isinstance(s, dict) for s in sources):
        raise CatalogError("这张成图没有保存源画风信息")
    if all(s.get("id") is not None for s in sources):
        return _sources(space, rows, media, sources)
    # Style Discovery strips IDs during cross-library copies. Match the original
    # by its content digest and ordered recipe, never by display name alone.
    other = "moss" if space == "anima" else "anima"
    digest = Path(row["file"]).stem
    if re.fullmatch(r"[0-9a-f]{64}", digest):
        with library(other) as (db, other_media):
            matches = []
            for (raw,) in db.execute("SELECT origin FROM items WHERE blend_digest=?", (digest,)):
                old = _metadata(raw)
                if old.get("kind") != "blend":
                    continue
                layers = old.get("sources")
                if not isinstance(layers, list) or not all(isinstance(s, dict) for s in layers):
                    continue
                if [{k: v for k, v in s.items() if k != "id"} for s in layers] == sources:
                    matches.append(layers)
            if len(matches) == 1:
                other_rows = {r["id"]: r for r in db.execute(f"SELECT {_FIELDS} FROM items")}
                return _sources(other, other_rows, other_media, matches[0])
    raise CatalogError("跨库来源无法唯一确认，仍可将融合成图作为单张参考")


def parse_recipe(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError as exc:
            raise CatalogError("配方格式错误，请重新选择画风") from exc
    if not isinstance(value, list):
        raise CatalogError("配方格式错误，请重新选择画风")
    if len(value) > 8:
        raise CatalogError("最多 8 张画风参考图")
    for layer in value:
        if not isinstance(layer, dict) or not isinstance(layer.get("key"), str):
            raise CatalogError("画风图层格式错误")
        weight = layer.get("weight")
        if type(weight) not in (float, int) or not 0 <= weight <= 2:
            raise CatalogError("每张画风的权重须在 0 到 2 之间")
    return value


class StyleRef(NamedTuple):
    path: Path
    name: str
    weight: float


def references(value):
    refs = []
    for index, layer in enumerate(parse_recipe(value), 1):
        if layer["weight"] == 0:
            continue
        try:
            path, name = resolve(layer["key"])
        except CatalogError as exc:
            raise CatalogError(f"第 {index} 张画风不可用，{exc}") from exc
        refs.append(StyleRef(path, name, float(layer["weight"])))
    return refs


def catalog(space):
    with library(space) as (db, media):
        runs = {}
        for rid, item in db.execute("SELECT id,item FROM runs WHERE status='done' ORDER BY id DESC"):
            if (media / f"{rid}.png").is_file():
                runs.setdefault(item, []).append(rid)
        items = []
        rows = {r["id"]: r for r in db.execute(f"SELECT {_FIELDS},recommendation FROM items ORDER BY id DESC")}
        for row in rows.values():
            origin = _metadata(row["origin"])
            history = runs.get(row["id"], [])
            cover = row["cover"] if row["cover"] in history else None
            strength = _metadata(row["recommendation"]).get("strength")
            if not isinstance(strength, (float, int)) or not math.isfinite(strength) or not 0 <= strength <= 2:
                strength = None
            item = dict(key=_key(space, row), id=row["id"], name=_name(row, origin),
                        source=row["name"], rating=row["rating"], blend=origin.get("kind") == "blend",
                        cover=cover, history=history, card=bool(row["card_preview"]), recommended=strength)
            if item["blend"]:
                try:
                    item["layers"] = _recipe(space, row, rows, media, origin)
                except CatalogError as exc:
                    item["recipe_error"] = str(exc)
            items.append(item)
        return items


def _file(media, filename):
    if not filename or not re.fullmatch(r"[a-zA-Z0-9_-]+(?:\.thumb)?\.(?:png|jpg|jpeg|webp)", filename, re.I):
        raise CatalogError("无效的画风图片名称")
    path = (media / filename).resolve()
    if path.parent != media.resolve() or not path.is_file():
        raise CatalogError("画风图片已丢失，请刷新画风库或重新选择")
    return path


def resolve(key, view="ref", thumb=False):
    match = isinstance(key, str) and re.fullmatch(r"(anima|moss):([1-9]\d{0,17}):[0-9a-f]{16}", key)
    if not match:
        raise CatalogError("请在 Style Discovery 节点中选择画风")
    space, iid = match.groups()
    with library(space) as (db, media):
        row = db.execute(f"SELECT {_FIELDS} FROM items WHERE id=?", (iid,)).fetchone()
        if not row or _key(space, row) != key:
            raise CatalogError("画风已移除或库已变更，请重新选择")
        if view == "ref":
            filename = row["file"]
        elif view == "card":
            filename = row["card_preview"]
        elif re.fullmatch(r"[1-9]\d{0,17}", view) and db.execute(
            "SELECT 1 FROM runs WHERE item=? AND id=? AND status='done'", (iid, view)
        ).fetchone():
            filename = f"{view}.png"
        else:
            raise CatalogError("未找到该画风的预览图")
        image = _file(media, filename)
        if thumb and view != "card":
            small = image.with_suffix(".thumb.jpg")
            if small.is_file():
                image = _file(media, small.name)
        return image, _name(row, _metadata(row["origin"]))
