"""Scheduled and manual collection. The GPU worker operates independently."""
from collections import Counter
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from threading import Event, Lock, Thread
from typing import Literal

from PIL import Image, ImageOps
from pydantic import BaseModel, Field, field_validator, model_validator

from pixiv_source import PixivSource

CHARTS = {"daily": "日榜", "weekly": "周榜", "monthly": "月榜", "rookie": "新人榜", "original": "原创榜"}

class Source(BaseModel):
    kind: Literal["pixiv", "search", "folder"] = "pixiv"
    keyword: str = Field(default="", max_length=100)
    match: Literal["tag", "exact", "text"] = "tag"
    ranking: Literal["daily", "weekly", "monthly", "rookie", "original"] = "daily"
    date: str = Field(default="", pattern=r"^(?:\d{4}-\d{2}-\d{2})?$")
    pages: int = Field(default=3, ge=1, le=10)
    folder: str = Field(default="", max_length=1024)
    recursive: bool = False
    min_side: int = Field(default=768, ge=0, le=10000)
    max_ratio: float = Field(default=2.5, ge=1, le=100)
    per_artist: int = Field(default=1, ge=0, le=500)
    exclude_tags: str = Field(default="", max_length=3000)
    similarity: int = Field(default=4, ge=-1, le=12)
    limit: int = Field(default=50, ge=1, le=500)
    time: str = Field(default="13:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    enabled: bool = False
    generate: bool = False

    @model_validator(mode="after")
    def valid_search(self):
        self.keyword = self.keyword.strip()
        if self.kind == "search" and (self.keyword in ("", ".", "..") or not self.keyword.isprintable()):
            raise ValueError("请输入有效的 Pixiv 检索关键词")
        return self

    @field_validator("date")
    @classmethod
    def valid_date(cls, value):
        if value:
            datetime.strptime(value, "%Y-%m-%d")
        return value

    @field_validator("folder")
    @classmethod
    def local_path(cls, value):
        value = value.strip().strip('"')
        if value and (not Path(value).is_absolute() or value.startswith(("\\\\", "//"))):
            raise ValueError("请输入本机绝对目录，留空使用 data/inbox")
        return value


def image_info(stream):
    with Image.open(stream, formats=["PNG", "JPEG", "WEBP"]) as image:
        if image.width * image.height > 40_000_000 or getattr(image, "is_animated", False):
            raise ValueError("仅接受 4000 万像素以内的静态图")
        size = image.size
        image.thumbnail((256, 256))
        small = ImageOps.exif_transpose(image).convert("L").resize((9, 8), Image.Resampling.LANCZOS)
        pixels = small.tobytes()
        bits = sum((pixels[y*9+x] > pixels[y*9+x+1]) << (y*8+x) for y in range(8) for x in range(8))
        return size, f"{bits:016x}"


def local_metadata(path):
    record = dict(name=path.name, artist="", artist_id="", tags=[], id="", url="", title=path.stem)
    for sidecar in (path.with_suffix(path.suffix + ".json"), path.with_suffix(".json")):
        if sidecar.is_symlink() or not sidecar.is_file() or sidecar.stat().st_size > 2_000_000:
            continue
        data = json.loads(sidecar.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("元数据格式有误")
        artist = data.get("user")
        artist = artist if isinstance(artist, dict) else {}
        tags = data.get("tags") or []
        if isinstance(tags, dict):
            tags = tags.get("tags", [])
        if isinstance(tags, str):
            tags = re.split("[,，]", tags)
        record.update(artist=str(artist.get("name") or data.get("artist") or data.get("userName") or "")[:200],
                      artist_id=str(artist.get("id") or data.get("userId") or "")[:64],
                      title=str(data.get("title") or path.stem)[:255],
                      tags=[str(x.get("name") or x.get("tag") or "") if isinstance(x, dict) else str(x)
                            for x in tags[:200]])
        pid = str(data.get("illust_id") or data.get("illustId") or
                  (data.get("id") if data.get("category") == "pixiv" else "") or "")
        if re.fullmatch(r"[1-9]\d{0,14}", pid):
            record.update(id=pid, url="https://www.pixiv.net/artworks/" + pid)
        break
    return record


def files_in(root, recursive, media, excluded=()):
    root = root.resolve()
    blocked = [path.resolve() for path in (media, *excluded)]
    if not root.is_dir() or any(root.is_relative_to(path) for path in blocked):
        raise ValueError("目录不存在或是画风库内部的媒体目录")
    for path in (root.rglob("*") if recursive else root.iterdir()):
        if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
            actual = path.resolve()
            if not actual.is_relative_to(root) or any(actual.is_relative_to(folder) for folder in blocked):
                continue
            yield dict(local_metadata(path), path=path)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            yield dict(name=path.name, invalid=f"无法读取文件或元数据 · {exc}")


def next_daily(settings, now):
    # A newly enabled schedule never starts retroactively.
    if not settings.enabled:
        return ""
    today = now.date() if now.strftime("%H:%M") < settings.time else now.date() + timedelta(days=1)
    return today.isoformat()


class Collector:
    def __init__(self, lib, excluded=()):
        self.lib = lib
        self.excluded = excluded
        self.inbox = lib.media.parent / "inbox"
        self.inbox.mkdir(exist_ok=True)
        self.lock = Lock()
        self.stop = Event()
        self.cancel = Event()
        self.progress = None
        self.thread = None
        with lib.connect() as db:
            db.executemany("INSERT OR IGNORE INTO settings VALUES (?,?)",
                           [("source", Source().model_dump_json()), ("due", '""')])

    def configure(self, settings):
        with self.lock, self.lib.connect() as db:
            db.execute("UPDATE settings SET value=? WHERE key='source'", (settings.model_dump_json(),))
            db.execute("UPDATE settings SET value=? WHERE key='due'", (json.dumps(next_daily(settings, datetime.now())),))

    def timer(self):
        while not self.stop.is_set():
            self.check_due(datetime.now())
            self.stop.wait(15)

    def check_due(self, now):
        with self.lock, self.lib.connect() as db:
            if self.stop.is_set() or self.progress is not None:
                return
            values = dict(db.execute("SELECT key,value FROM settings WHERE key IN ('source','due')"))
            due = json.loads(values["due"])
            if not due or due > now.date().isoformat():
                return
            config = Source.model_validate_json(values["source"])
            if not config.enabled or now.strftime("%H:%M") < config.time:
                return
            tomorrow = (now.date() + timedelta(days=1)).isoformat()
            db.execute("UPDATE settings SET value=? WHERE key='due'", (json.dumps(tomorrow),))
            db.commit()
            self._start(config, "daily")

    def start(self, settings, preview):
        with self.lock:
            if self.progress is not None:
                return False
            self._start(settings, "preview" if preview else "manual")
            return True

    def _start(self, settings, mode):
        self.cancel.clear()
        self.progress = dict(added=0, queued=0, errors=0, skipped=0, name="准备中", stopping=False)
        self.thread = Thread(target=self.collect, args=(settings, mode), daemon=True)
        self.thread.start()

    def cancel_scan(self):
        with self.lock:
            if self.progress is not None:
                self.progress["stopping"] = True
                self.cancel.set()

    def known(self, use_hash):
        with self.lib.connect() as db:
            defaults = json.loads(db.execute("SELECT value FROM settings WHERE key='defaults'").fetchone()[0])
            defaults["workflow_settings"] = self.lib.current_workflow(db)
            rows = db.execute("SELECT file,dhash,origin,blend_digest FROM items").fetchall()
        contents, ids, hashes = set(), set(), []
        for file, fingerprint, origin, blend_digest in rows:
            if self.cancel.is_set():
                break
            contents.add(blend_digest or file.split(".")[0])
            if origin:
                ids.add(json.loads(origin).get("id"))
            if use_hash and not fingerprint:
                try:
                    _, fingerprint = image_info(self.lib.media / file)
                    with self.lib.connect() as db:
                        db.execute("UPDATE items SET dhash=? WHERE file=?", (fingerprint, file))
                except (OSError, ValueError):
                    continue
            if fingerprint:
                hashes.append(int(fingerprint, 16))
        return contents, ids, hashes, defaults

    def collect(self, config, mode):
        preview = mode == "preview"
        online = config.kind != "folder"
        root = Path(config.folder) if config.folder else self.inbox
        label = f"Pixiv · {CHARTS[config.ranking]} · {config.date or '最新'}" if online else str(root)
        if config.kind == "search":
            match = {"tag":"标签包含", "exact":"标签完全匹配", "text":"标题与说明"}[config.match]
            label = f"Pixiv · {match} · {config.keyword}"
        report = dict(mode=mode, folder=label, created=datetime.now(timezone.utc).isoformat(), rows=[], error="")
        progress = self.progress
        def note(entry, reason, category):
            progress[category] += 1
            if len(report["rows"]) < 200 or category == "added":
                title = entry["name"]
                if online and entry.get("title"):
                    title = f'#{entry["rank"]} · {entry["title"][:120]}'
                report["rows"].append(dict(name=title, reason=reason, accepted=category=="added",
                                           url=entry.get("url", "")))
        try:
            excluded = {x.strip().casefold() for x in re.split(r"[,，\n]", config.exclude_tags) if x.strip()}
            counts = Counter()
            contents, ids, hashes, defaults = self.known(config.similarity >= 0 and not (online and preview))
            with (PixivSource() if online else nullcontext()) as source:
                if config.kind == "search":
                    entries = source.search(config.keyword, config.match, config.pages)
                elif online:
                    entries = source.ranking(config.ranking, config.date, config.pages)
                else:
                    entries = files_in(root, config.recursive, self.lib.media, self.excluded)
                for entry in entries:
                    if self.cancel.is_set():
                        break
                    if config.kind == "pixiv" and entry.get("date"):
                        report["folder"] = f"Pixiv · {CHARTS[config.ranking]} · {entry['date']}"
                    progress["name"] = entry["name"]
                    try:
                        if entry.get("invalid"):
                            raise ValueError(entry["invalid"])
                        artist = entry["artist_id"] or entry["artist"]
                        if entry["id"] and entry["id"] in ids:
                            note(entry, "作品已存在", "skipped")
                            continue
                        if artist and config.per_artist and counts[artist] >= config.per_artist:
                            note(entry, "画师数量上限", "skipped")
                            continue
                        if excluded.intersection(tag.strip().casefold() for tag in entry["tags"]):
                            note(entry, "命中排除标签", "skipped")
                            continue
                        if online:
                            width, height = entry["width"], entry["height"]
                            if width and height and not self.matches(config, width, height):
                                note(entry, f"尺寸不符 · {width}×{height}", "skipped")
                                continue
                        if not (preview and online):
                            if online:
                                content = source.image(entry)
                            else:
                                with entry["path"].open("rb") as f:
                                    content = f.read(32*1024*1024 + 1)
                            if self.cancel.is_set():
                                break
                            if len(content) > 32*1024*1024:
                                raise ValueError("文件超过 32 MB")
                            digest = sha256(content).hexdigest()
                            if digest in contents:
                                note(entry, "文件重复", "skipped")
                                continue
                            (width, height), fingerprint = image_info(BytesIO(content))
                            if not self.matches(config, width, height):
                                note(entry, f"尺寸不符 · {width}×{height}", "skipped")
                                continue
                            value = int(fingerprint, 16)
                            if config.similarity >= 0 and any((value ^ prev).bit_count() <= config.similarity for prev in hashes):
                                note(entry, "近似图片", "skipped")
                                continue
                            if not preview:
                                origin = {k:entry[k] for k in ("id", "artist", "artist_id", "title", "url",
                                                               "rank", "date", "mode", "keyword", "match") if k in entry}
                                origin.update(kind=config.kind, width=width, height=height, tags=[t[:100] for t in entry["tags"][:50]])
                                result, _ = self.lib.add(entry["name"], content, origin=origin, dhash=fingerprint,
                                                         generate=defaults if config.generate else None)
                                if result == "duplicates":
                                    note(entry, "文件重复", "skipped")
                                    continue
                                progress["queued"] += int(config.generate)
                            contents.add(digest)
                            hashes.append(value)
                        if entry["id"]:
                            ids.add(entry["id"])
                        counts[artist] += 1
                        note(entry, ("候选" if preview else "已导入") + (" · "+entry["artist"] if entry["artist"] else ""), "added")
                        if progress["added"] >= config.limit:
                            break
                    except (ValueError, OSError, Image.DecompressionBombError) as exc:
                        note(entry, str(exc)[:180], "errors")
        except Exception as exc:
            report["error"] = str(exc)[:400] or type(exc).__name__
        finally:
            with self.lock:
                if self.cancel.is_set():
                    report["error"] = "已停止，保留已完成的项目"
                report.update({k:progress[k] for k in ("added","queued","skipped","errors")})
                try:
                    with self.lib.connect() as db:
                        db.execute("INSERT INTO scans(report) VALUES(?)", (json.dumps(report,ensure_ascii=False),))
                        db.execute("DELETE FROM scans WHERE id <= (SELECT max(id)-10 FROM scans)")
                finally:
                    self.progress = None

    @staticmethod
    def matches(config, w, h):
        return min(w, h) >= config.min_side and max(w, h) <= min(w, h)*config.max_ratio
