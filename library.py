"""Disk-backed reference library and FIFO. Never hold SQLite locks during inference."""
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import random
import re
import shutil
import sqlite3
from threading import Lock
from uuid import uuid4

from PIL import Image, ImageOps
import prompt_defaults
from preferences import check_decoder, configure_graph, read_widgets
from roles import SelectionError, references, check_selection, clear_references

OLD_MOSS_PROMPT = "A single adult woman sitting beside a sunlit cafe window, holding a porcelain teacup. She looks at the viewer with a gentle smile. A small vase of blue flowers stands beside her. Waist-up portrait, warm afternoon light, softly shaded background."


def auto_style_name(row, origin):
    if origin and origin.get("kind") == "blend":
        return row["name"]
    stem = Path(row["name"]).stem
    if origin:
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


def style_info(row):
    origin = json.loads(row["origin"]) if row["origin"] else None
    auto = auto_style_name(row, origin)
    return dict(name=row["display_name"] or auto, auto_name=auto, custom_name=row["display_name"],
                source_name=row["name"], origin=origin)

SCENES = [
    dict(name="窗边半身", positive="1girl, solo, adult woman, upper body, sitting by a window, gentle smile, soft morning sunlight, potted plants", seed=114514, enabled=True),
    dict(name="街头全身", positive="1girl, solo, adult woman, full body, walking on a city street, looking back, wind, trees, afternoon", seed=246810, enabled=True),
    dict(name="雨夜霓虹", positive="1girl, solo, adult woman, medium shot, holding a transparent umbrella, neon signs, rainy night, reflections", seed=135791, enabled=True),
    dict(name="远景山湖", positive="1girl, solo, adult woman, wide shot, standing by a lake, distant mountains, wildflowers, sunset", seed=314159, enabled=False),
]

def thumbnail(content, dest):
    with Image.open(BytesIO(content), formats=["PNG", "JPEG", "WEBP"]) as im:
        if im.width * im.height > 40_000_000 or getattr(im, "is_animated", False):
            raise ValueError("仅接受 4000 万像素以内的静态图")
        fmt = im.format
        im.thumbnail((640, 640))
        ImageOps.exif_transpose(im).convert("RGB").save(dest, "JPEG", quality=87)
        return {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}[fmt]


class Library:
    def __init__(self, root, workflow, prefix="", characters=None):
        self.prefix = prefix
        self.roles = characters or self
        self.role_table = "shared.characters" if characters else "characters"
        self.image_table = "shared.character_images" if characters else "character_images"
        self.peer = None
        if characters:
            characters.peer = self
        self.media = root / "media"
        self.media.mkdir(parents=True, exist_ok=True)
        self.path = root / "library.sqlite3"
        self.workflow = workflow
        self.template_settings = read_widgets(workflow.graph)
        self.prompt_examples = prompt_defaults.examples(workflow)
        self.revision = uuid4().hex
        self.import_lock = Lock()
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS items(
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL, file TEXT NOT NULL UNIQUE,
                    remote TEXT, rating TEXT DEFAULT 'pending', cover INTEGER);
                CREATE TABLE IF NOT EXISTS runs(
                    id INTEGER PRIMARY KEY, item INTEGER NOT NULL REFERENCES items(id),
                    status TEXT DEFAULT 'queued', params TEXT NOT NULL, graph TEXT NOT NULL,
                    pid TEXT, error TEXT DEFAULT '', created TEXT DEFAULT CURRENT_TIMESTAMP);
                CREATE INDEX IF NOT EXISTS queue ON runs(status,id);
                CREATE TABLE IF NOT EXISTS scans(id INTEGER PRIMARY KEY AUTOINCREMENT, report TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS retired_ids(entity TEXT PRIMARY KEY, highest INTEGER NOT NULL);
            """)
            db.execute("BEGIN IMMEDIATE")
            if not characters:
                db.execute("""CREATE TABLE IF NOT EXISTS characters(
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL, file TEXT NOT NULL UNIQUE,
                    remote TEXT, archived INTEGER NOT NULL DEFAULT 0)""")
                db.execute("""CREATE TABLE IF NOT EXISTS character_images(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
                    file TEXT NOT NULL, source_name TEXT NOT NULL, remote TEXT,
                    UNIQUE(character_id,file))""")
            migrations = {
                "items": {"cover": "INTEGER", "origin": "TEXT", "dhash": "TEXT",
                          "display_name": "TEXT", "blend_digest": "TEXT", "recommendation": "TEXT",
                          "card_preview": "TEXT"},
                "runs": {"character_id": "INTEGER" if characters else "INTEGER REFERENCES characters(id)", "character_name": "TEXT",
                         "batch": "TEXT", "scene": "TEXT", "scene_index": "INTEGER", "elapsed": "REAL"}
            }
            if not characters:
                migrations["characters"] = {"source_name": "TEXT"}
            for table, additions in migrations.items():
                columns = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
                for key, kind in additions.items():
                    if key not in columns:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {key} {kind}")
                        if key == "blend_digest":
                            # One-time migration. The original result and thumbnail
                            # already live under the run id, so no file moves are needed.
                            rows = db.execute("""SELECT id FROM runs WHERE status='done'
                                AND json_array_length(params,'$.blend')>0 ORDER BY id""").fetchall()
                            for (rid,) in rows:
                                image = self.media / f"{rid}.png"
                                if image.is_file():
                                    self._save_blend(db, rid, sha256(image.read_bytes()).hexdigest())
            db.executemany("INSERT OR IGNORE INTO settings VALUES (?,?)",
                           [("defaults", json.dumps(workflow.defaults)), ("paused", "false"),
                            ("scenes", json.dumps(SCENES)), ("workflow_settings", "{}")])
            if characters and db.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='characters'").fetchone():
                self._merge_roles(db)
            if prefix == "/moss" and not db.execute("PRAGMA user_version").fetchone()[0]:
                db.execute("""UPDATE settings SET value=json_set(value,'$.positive',?)
                    WHERE key='defaults' AND json_extract(value,'$.positive')=?""",
                    (workflow.defaults["positive"], OLD_MOSS_PROMPT))
                db.execute("PRAGMA user_version=1")
            prompt_defaults.initialize(db, self.prompt_examples)
            # A crash during POST /prompt could leave a job without a known id.
            db.execute("""UPDATE runs SET status='failed',error='提交时服务退出，请检查 ComfyUI 后重抽'
                          WHERE status='running' AND pid IS NULL""")

    def _merge_roles(self, db):
        """Migrate the former Moss-only table once, retaining history and files."""
        # SQLite cannot reference a foreign key in an attached database. Build
        # the new ids separately, so a remapped id can never be remapped twice.
        db.execute("ALTER TABLE runs ADD COLUMN shared_id INTEGER")
        highest = max(self._next_id(db, "characters") - 1,
                      db.execute("SELECT coalesce(max(id),0) FROM shared.characters").fetchone()[0])
        db.execute("""INSERT INTO shared.retired_ids VALUES ('characters',?)
                      ON CONFLICT(entity) DO UPDATE SET highest=max(highest,excluded.highest)""", (highest,))
        next_id = db.execute("SELECT highest+1 FROM shared.retired_ids WHERE entity='characters'").fetchone()[0]
        defaults = json.loads(db.execute("SELECT value FROM settings WHERE key='defaults'").fetchone()[0])
        selected = defaults.get("character_id")
        for row in db.execute("SELECT * FROM main.characters ORDER BY id").fetchall():
            old, file = row["id"], row["file"]
            match = db.execute("SELECT id FROM shared.characters WHERE file=?", (file,)).fetchone()
            for filename in (file, file.split(".")[0] + ".thumb.jpg"):
                dest = self.roles.media / filename
                if not dest.exists():
                    shutil.copyfile(self.media / filename, dest)
            if match:
                cid = match[0]
                if not row["archived"]:
                    db.execute("UPDATE shared.characters SET archived=0 WHERE id=?", (cid,))
            else:
                cid = next_id
                next_id += 1
                db.execute("""INSERT INTO shared.characters(id,name,file,remote,archived,source_name)
                              VALUES(?,?,?,?,?,?)""", (cid,row["name"],file,row["remote"],row["archived"],row["source_name"]))
            db.execute("""UPDATE runs SET shared_id=?,params=json_set(params,'$.character_id',?)
                          WHERE character_id=?""", (cid,cid,old))
            if selected == old:
                defaults["character_id"] = cid
                db.execute("UPDATE settings SET value=? WHERE key='defaults'", (json.dumps(defaults),))
        db.execute("ALTER TABLE runs DROP COLUMN character_id")
        db.execute("ALTER TABLE runs RENAME COLUMN shared_id TO character_id")
        db.execute("DROP TABLE main.characters")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("PRAGMA foreign_keys=ON")
                if self.roles is not self:
                    db.execute("ATTACH DATABASE ? AS shared", (str(self.roles.path),))
                yield db
            if db.total_changes:
                self.revision = uuid4().hex
        finally:
            db.close()

    def current_workflow(self, db):
        row = db.execute("SELECT value FROM settings WHERE key='workflow_settings'").fetchone()
        return self.template_settings | json.loads(row[0])

    def set_workflow(self, settings):
        check_decoder(self.workflow.graph, settings)
        # Unchanged fields continue to follow future template updates.
        self.setting("workflow_settings", {k: v for k, v in settings.items() if self.template_settings.get(k) != v})

    def set_recommendation(self, item, recipe):
        if recipe:
            check_decoder(self.workflow.graph, recipe["workflow_settings"])
        with self.connect() as db:
            if not db.execute("UPDATE items SET recommendation=? WHERE id=?",
                              (json.dumps(recipe) if recipe else None, item)).rowcount:
                raise LookupError("画风不存在")

    @staticmethod
    def recommended_params(db, item, params):
        row = db.execute("SELECT recommendation FROM items WHERE id=?", (item,)).fetchone()
        if not row:
            raise LookupError("画风不存在")
        if not row[0]:
            return params
        # Shared prompts, character references and seeds always belong to this batch.
        recipe = json.loads(row[0])
        return dict(params, strength=recipe["strength"], workflow_settings=recipe["workflow_settings"])

    def prepare_endpoint(self, url):
        # An upload path belongs to one ComfyUI instance, including character images.
        with self.connect() as db:
            previous = db.execute("SELECT value FROM settings WHERE key='upload_endpoint'").fetchone()
            if previous and json.loads(previous[0]) == url:
                return
            db.execute("UPDATE items SET remote=NULL WHERE remote IS NOT NULL")
            if self.roles is self:
                db.execute("UPDATE characters SET remote=NULL WHERE remote IS NOT NULL")
                db.execute("UPDATE character_images SET remote=NULL WHERE remote IS NOT NULL")
            db.execute("INSERT OR REPLACE INTO settings VALUES ('upload_endpoint',?)", (json.dumps(url),))

    def setting(self, key, value):
        with self.connect() as db:
            if key == "defaults":
                db.execute("BEGIN IMMEDIATE")
                self.resolve_characters(db, value)
                prompt_defaults.update(db, prompt_defaults.prompt_key(value), prompt_defaults.pair(value), value)
                return
            db.execute("UPDATE settings SET value=? WHERE key=?", (json.dumps(value), key))

    def save_prompt(self, count, prompt):
        key = str(count)
        if key not in self.prompt_examples:
            raise SelectionError("当前模型不支持该角色人数")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            prompt_defaults.update(db, key, prompt)

    def resolve_characters(self, db, params):
        refs = references(params)
        check_selection(refs, self.workflow.moss, 1 + len(params.get("blend", [])))
        rows = []
        for ref in refs:
            cid, image = ref["character_id"], ref["ref_id"]
            if image:
                row = db.execute(f"""SELECT c.name, i.file, i.remote FROM {self.image_table} i
                    JOIN {self.role_table} c ON c.id=i.character_id WHERE c.id=? AND i.id=?""", (cid,image)).fetchone()
            else:
                row = db.execute(f"SELECT name,file,remote FROM {self.role_table} WHERE id=?", (cid,)).fetchone()
            if not row:
                raise LookupError("角色或参考图不存在，请重新选择")
            if any(prev["file"] == row["file"] for prev in rows):
                raise SelectionError("不同角色不能使用同一张参考图")
            rows.append(dict(row, character_id=cid, ref_id=image))
        return rows

    def update_character(self, character_id, name, archived):
        with self.roles.connect() as db:
            changed = db.execute("""UPDATE characters SET source_name=coalesce(source_name,name),
                name=coalesce(?,name),
                archived=coalesce(?,archived) WHERE id=?""", (name, archived, character_id)).rowcount
            if not changed:
                raise LookupError("角色不存在，请刷新角色库")

    def rename_style(self, iid, name):
        with self.connect() as db:
            if not db.execute("UPDATE items SET display_name=? WHERE id=?", (name.strip() or None, iid)).rowcount:
                raise LookupError("画风不存在，请刷新画风库")

    @staticmethod
    def _next_id(db, table):
        # Older libraries use INTEGER PRIMARY KEY without AUTOINCREMENT. Never
        # recycle an ID referenced by another tab, a snapshot or a cached URL.
        return db.execute(f"""SELECT max(coalesce((SELECT max(id) FROM {table}),0),
            coalesce((SELECT highest FROM retired_ids WHERE entity=?),0))+1""", (table,)).fetchone()[0]

    def delete(self, ids, character=False, ref_id=None):
        if character and self.roles is not self:
            return self.roles.delete(ids, character=True, ref_id=ref_id)
        table = "characters" if character else "items"
        field = "character_id" if character else "item"
        ids = list(dict.fromkeys(ids))
        marks = ",".join("?" for _ in ids)
        files = set()
        with self.import_lock:
            # Always lock databases in Moss -> Anima order. For a shared
            # deletion check both queues before clearing either selection.
            paired = character and self.peer is not None
            with (self.peer if paired else self).connect() as db:
                db.execute("BEGIN IMMEDIATE")
                owner = "shared." if paired else ""
                allowed = "archived=1" if character else "rating='reject'"
                if ref_id:
                    rows = db.execute(f"SELECT file FROM {owner}character_images WHERE character_id=? AND id=?",
                                      (ids[0],ref_id)).fetchall()
                    if not rows:
                        raise ValueError("未找到附加参考图，请刷新角色库")
                else:
                    rows = db.execute(f"SELECT file FROM {owner}{table} WHERE {allowed} AND id IN ({marks})", ids).fetchall()
                if len(rows) != len(ids):
                    raise ValueError("仅能删除已归档的角色或已淘汰的画风，请刷新后重试")
                schemas = ("main.", "shared.") if paired else ("main.",)
                if character:
                    clear_references(db, schemas, ids, ref_id)
                else:
                    if db.execute(f"""SELECT 1 FROM runs WHERE {field} IN ({marks})
                            AND status IN ('queued','running') LIMIT 1""", ids).fetchone():
                        raise ValueError("仍有相关任务在排队或运行，请等待完成或取消排队")
                    pending = db.execute("SELECT params FROM runs WHERE status IN ('queued','running')")
                    if any(layer["id"] in ids for r in pending for layer in json.loads(r[0]).get("blend", [])):
                        raise ValueError("该画风正用于融合任务，请等待完成或取消排队")

                retired = [(table, max(ids))]
                if ref_id:
                    db.execute(f"DELETE FROM {owner}character_images WHERE id=?", (ref_id,))
                elif character:
                    rows.extend(db.execute(f"SELECT file FROM {owner}character_images WHERE character_id IN ({marks})", ids))
                    # Keep the immutable params, name and workflow of completed runs.
                    for schema in schemas:
                        db.execute(f"UPDATE {schema}runs SET character_id=NULL WHERE character_id IN ({marks})", ids)
                else:
                    files.update(r[0] for r in db.execute(
                        f"SELECT card_preview FROM items WHERE id IN ({marks}) AND card_preview IS NOT NULL", ids))
                    runs = [r[0] for r in db.execute(f"SELECT id FROM runs WHERE item IN ({marks})", ids)]
                    if runs:
                        retired.append(("runs", max(runs)))
                        for rid in runs:
                            files.update((f"{rid}.png", f"{rid}.thumb.jpg"))
                    db.execute(f"DELETE FROM runs WHERE item IN ({marks})", ids)
                if not ref_id:
                    db.executemany(f"""INSERT INTO {owner}retired_ids VALUES (?,?) ON CONFLICT(entity)
                                      DO UPDATE SET highest=max(highest,excluded.highest)""", retired)
                    db.execute(f"DELETE FROM {owner}{table} WHERE id IN ({marks})", ids)
                for (file,) in rows:
                    if self.roles is not self or not any(db.execute(
                            f"SELECT 1 FROM {owner}{t} WHERE file=?", (file,)).fetchone()
                            for t in ("items", "characters", "character_images")):
                        files.update((file, file.split(".")[0] + ".thumb.jpg"))

            # Commit first. Don't remove shared references or touch external sources.
            remaining = 0
            for file in files:
                path = self.media / file
                try:
                    if path.parent != self.media or path.name != file:
                        raise ValueError("Invalid media path")
                    path.unlink(missing_ok=True)
                except (OSError, ValueError):
                    remaining += 1
        return dict(deleted=len(ids), remaining=remaining)

    def add(self, name, content, *, character=False, origin=None, dhash=None, generate=None,
            display_name=None, attach_to=None, recommendation=None, card_preview=None, source_digest=None):
        if character and self.roles is not self:
            return self.roles.add(name, content, character=True, attach_to=attach_to)
        # The two libraries deduplicate independently but share immutable image files.
        table = "characters" if character else "items"
        digest = sha256(content).hexdigest()
        with self.import_lock, self.connect() as db:
            if attach_to:
                base = db.execute("SELECT file FROM characters WHERE id=?", (attach_to,)).fetchone()
                if not base:
                    raise ValueError("角色不存在")
                if base["file"].startswith(digest + "."):
                    return "duplicates", 0
                row = db.execute("SELECT id FROM character_images WHERE character_id=? AND file GLOB ?",
                                 (attach_to,digest + ".*")).fetchone()
            else:
                row = db.execute(f"SELECT id FROM {table} WHERE file GLOB ?", (digest + ".*",)).fetchone()
            if not character and not row:
                row = db.execute("SELECT id FROM items WHERE blend_digest=?", (digest,)).fetchone()
            if source_digest and not row:
                row = db.execute("SELECT id FROM items WHERE file GLOB ? OR blend_digest=?",
                                 (source_digest + ".*", source_digest)).fetchone()
            if row:
                return "duplicates", row[0]
            thumb = self.media / (digest + ".thumb.jpg")
            existing = next((self.media / (digest + ext) for ext in (".png", ".jpg", ".webp")
                            if (self.media / (digest + ext)).is_file()), None)
            if existing and thumb.is_file():
                filename = existing.name
            else:
                filename = digest + thumbnail(content, thumb)
                (self.media / filename).write_bytes(content)
            if attach_to:
                cursor = db.execute("INSERT INTO character_images(character_id,file,source_name) VALUES(?,?,?)",
                                    (attach_to, filename, name))
                return "added", cursor.lastrowid
            if character:
                name = Path(name).stem.strip()[:80] or "未命名角色"
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute(f"INSERT INTO {table}(id,name,file) VALUES(?,?,?)",
                                (self._next_id(db, table), name, filename))
            if display_name:
                db.execute("UPDATE items SET display_name=? WHERE id=?", (display_name, cursor.lastrowid))
            if recommendation:
                db.execute("UPDATE items SET recommendation=? WHERE id=?",
                           (json.dumps(recommendation), cursor.lastrowid))
            if card_preview:
                preview = f"card-{cursor.lastrowid}.jpg"
                (self.media / preview).write_bytes(card_preview)
                db.execute("UPDATE items SET card_preview=? WHERE id=?", (preview, cursor.lastrowid))
            if origin:
                db.execute("UPDATE items SET origin=?,dhash=? WHERE id=?",
                           (json.dumps(origin), dhash, cursor.lastrowid))
            if generate:
                self._enqueue(db, [cursor.lastrowid], generate)
            return "added", cursor.lastrowid

    def enqueue(self, ids, params, scenes=None, batch=None, blend=None, blend_name="", *, recommended=False):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if recommended:
                return [rid for iid in dict.fromkeys(ids)
                        for rid in self._enqueue(db, [iid], self.recommended_params(db, iid, params), scenes, batch)]
            if blend:
                layers = []
                for layer in blend:
                    row = db.execute("SELECT * FROM items WHERE id=?", (layer["id"],)).fetchone()
                    if not row:
                        raise LookupError("融合画风已删除，请重新选择")
                    layers.append(dict(layer, name=style_info(row)["name"]))
                params = dict(params, blend=layers)
                if blend_name:
                    params["blend_name"] = blend_name
            return self._enqueue(db, ids, params, scenes, batch)

    def reroll(self, targets, params, count, start_seed=None, *, recommended=False):
        """One atomic submission. Each style gets the same ordered set of seeds."""
        ids = [item for item, _ in targets]
        if not 1 <= len(ids)*count <= 500:
            raise SelectionError("单次重抽最多 500 张")
        if len(set(ids)) != len(ids):
            raise SelectionError("画风不能重复")
        if (recommended and params is None) or any((run is None) != (params is not None) for _, run in targets):
            raise SelectionError("请选择统一参数或为每个画风指定一张成图")
        if start_seed is not None and start_seed + count > 2**53:
            raise SelectionError("连续种子超出范围，请调低起始种子")

        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            marks = ",".join("?" for _ in ids)
            if db.execute(f"SELECT count(*) FROM items WHERE id IN ({marks})", ids).fetchone()[0] != len(ids):
                raise LookupError("画风已删除，请重新选择")
            if db.execute(f"SELECT 1 FROM runs WHERE status IN ('queued','running') AND item IN ({marks}) LIMIT 1", ids).fetchone():
                raise SelectionError("部分画风已加入队列，请重新选择")

            groups = []
            if recommended:
                groups.extend(([iid], self.recommended_params(db, iid, params)) for iid in ids)
            elif params is not None:
                groups.append((ids, params))
            else:
                for item, rid in targets:
                    row = db.execute("""SELECT params, character_id, graph FROM runs
                                      WHERE id=? AND item=? AND status='done'""", (rid, item)).fetchone()
                    if not row:
                        raise LookupError(f"画风 #{item} 的成图不可用，请重新选择")
                    config = json.loads(row["params"])
                    config["workflow_settings"] = read_widgets(json.loads(row["graph"]), self.template_settings)
                    if references(config) and row["character_id"] is None:
                        raise SelectionError(f"画风 #{item} 的历史角色已删除，请重新选择")
                    # A saved blend is now a style of its own. Use its image,
                    # never replay its original recipe or create a second item.
                    config.pop("blend", None)
                    config.pop("blend_name", None)
                    groups.append(([item], config))

            if start_seed is None:
                old = {config["seed"] for _, config in groups}
                choices = random.sample(range(2**32), count + len(old))
                seeds = [s for s in choices if s not in old][:count]
            else:
                seeds = list(range(start_seed, start_seed + count))
            queued = []
            for items, config in groups:
                queued.extend(self._enqueue(db, items, config, seeds=seeds))
            return queued, seeds

    def style_reference(self, iid):
        with self.connect() as db:
            return db.execute("SELECT id AS item,file,remote FROM items WHERE id=?", (iid,)).fetchone()

    def _enqueue(self, db, ids, params, scenes=None, batch=None, *, seeds=None):
        roles = self.resolve_characters(db, params)
        character_id = roles[0]["character_id"] if roles else None
        names = {r["character_id"]:r["name"] for r in roles}
        name = " + ".join(names.values()) or None
        if len(names)==1 and len(roles)>1:
            name += f" · {len(roles)} 图"
        params = params.copy()
        settings = params.pop("workflow_settings", None) or self.current_workflow(db)
        graph = json.dumps(configure_graph(self.workflow.graph, settings))
        if scenes:
            variants = [(dict(params, positive=s["positive"], seed=s["seed"]), s["name"], i)
                        for i, s in enumerate(scenes)]
        elif seeds:
            variants = [(dict(params, seed=seed), None, None) for seed in seeds]
        else:
            variants = [(params, None, None)]
        tasks = []
        first_id = self._next_id(db, "runs")
        for item in dict.fromkeys(ids):
            for config, scene, index in variants:
                cursor = db.execute("""INSERT INTO runs(id,item,params,graph,character_id,character_name,
                                    batch,scene,scene_index) VALUES(?,?,?,?,?,?,?,?,?)""",
                                    (first_id + len(tasks), item, json.dumps(config), graph, character_id, name, batch,
                                     scene, index))
                tasks.append(cursor.lastrowid)
        return tasks

    def claim(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            job = db.execute(f"""SELECT runs.*, items.file, items.remote,
                    c.file AS character_file, c.remote AS character_remote FROM runs
                JOIN items ON item=items.id
                LEFT JOIN {self.role_table} c ON runs.character_id=c.id
                WHERE status='running' OR (status='queued' AND
                    (SELECT value FROM settings WHERE key='paused')='false')
                ORDER BY status DESC,runs.id LIMIT 1""").fetchone()
            if job and job["status"] == "queued":
                db.execute("UPDATE runs SET status='running' WHERE id=?", (job["id"],))
            return job

    def _save_blend(self, db, run_id, digest):
        row = db.execute("""SELECT r.item,r.params,i.* FROM runs r
                         JOIN items i ON r.item=i.id WHERE r.id=?""", (run_id,)).fetchone()
        params = json.loads(row["params"])
        filename = f"{run_id}.png"
        if not params.get("blend") or row["file"] == filename:
            return
        first = dict(id=row["item"], name=style_info(row)["name"], strength=params["strength"])
        sources = [first, *params["blend"]]
        origin = dict(kind="blend", run=run_id, sources=sources)
        name = params.get("blend_name") or f"融合 #{run_id} · " + " + ".join(str(s["id"]) for s in sources)
        iid = self._next_id(db, "items")
        # The new item owns both the original output file and its run. Even
        # identical cached outputs get independent identities and histories.
        db.execute("""INSERT INTO items(id,name,file,origin,blend_digest) VALUES(?,?,?,?,?)""",
                   (iid, name, filename, json.dumps(origin), digest))
        db.execute("UPDATE runs SET item=? WHERE id=?", (iid, run_id))
        db.execute("UPDATE items SET cover=NULL WHERE id=? AND cover=?", (row["item"], run_id))

    def finish(self, run_id, content, elapsed=None):
        thumbnail(content, self.media / f"{run_id}.thumb.jpg")
        (self.media / f"{run_id}.png").write_bytes(content)
        with self.connect() as db:
            db.execute("UPDATE runs SET status='done',elapsed=? WHERE id=?", (elapsed, run_id))
            if db.execute("SELECT 1 FROM runs WHERE id=? AND json_array_length(params,'$.blend')>0",
                          (run_id,)).fetchone():
                self._save_blend(db, run_id, sha256(content).hexdigest())

    def busy_count(self, running_only=False):
        with self.connect() as db:
            if running_only:
                return db.execute("SELECT count(*) FROM runs WHERE status='running'").fetchone()[0]
            return db.execute("SELECT count(*) FROM runs WHERE status IN ('queued','running')").fetchone()[0]

    def copy_to(self, destination, ids):
        """Copy immutable references, never model-specific results, ratings or settings."""
        report = dict(added=0, duplicates=0, failed=0)
        query = "SELECT name,file,origin,dhash,display_name FROM items WHERE id=?"
        with self.connect() as db:
            for key in dict.fromkeys(ids):
                row = db.execute(query, (key,)).fetchone()
                if not row:
                    report["failed"] += 1
                    continue
                try:
                    extras = dict(origin=json.loads(row["origin"]) if row["origin"] else None,
                                  dhash=row["dhash"], display_name=row["display_name"])
                    if (extras.get("origin") or {}).get("kind") == "blend":
                        # A run id or item id from this library cannot identify
                        # a source in the destination library.
                        extras["origin"].pop("run", None)
                        for layer in extras["origin"]["sources"]:
                            layer.pop("id", None)
                    status, _ = destination.add(row["name"], (self.media / row["file"]).read_bytes(), **extras)
                    report[status] += 1
                except (ValueError, OSError, sqlite3.Error):
                    report["failed"] += 1
        return report

    def state(self):
        media = self.prefix + "/media/"
        role_media = self.roles.prefix + "/media/"
        with self.connect() as db:
            db.execute("BEGIN")
            state = {k: json.loads(v) for k, v in db.execute("SELECT key,value FROM settings")}
            state.pop("upload_endpoint", None)
            state["template_settings"] = self.template_settings
            settings = state["workflow_settings"] = self.template_settings | state["workflow_settings"]
            state["prompt_examples"] = self.prompt_examples
            state["characters"] = [
                dict(id=cid, name=name, source_name=source_name or name, archived=bool(archived), ref=role_media + file,
                     thumb=role_media + file.split(".")[0] + ".thumb.jpg")
                for cid, name, file, archived, source_name in db.execute(
                    f"SELECT id,name,file,archived,source_name FROM {self.role_table} ORDER BY id DESC")
            ]
            people = {c["id"]:c for c in state["characters"]}
            for c in people.values():
                c["images"] = [dict(id=0, ref=c["ref"], thumb=c["thumb"], source_name=c["source_name"])]
            valid = {(cid,0) for cid in people}
            for image,cid,file,name in db.execute(
                    f"SELECT id,character_id,file,source_name FROM {self.image_table} ORDER BY id"):
                valid.add((cid,image))
                people[cid]["images"].append(dict(id=image, ref=role_media+file,
                    thumb=role_media+file.split(".")[0]+".thumb.jpg", source_name=name))
            items = {}
            for row in db.execute("SELECT id,name,file,rating,cover,origin,display_name,recommendation,card_preview FROM items ORDER BY id DESC"):
                file = row["file"]
                items[row["id"]] = dict(id=row["id"], **style_info(row), rating=row["rating"], cover=row["cover"],
                    recommendation=json.loads(row["recommendation"]) if row["recommendation"] else None,
                    card_preview=media + row["card_preview"] if row["card_preview"] else None,
                    ref=media + file, thumb=media + file.split(".")[0] + ".thumb.jpg", runs=[])
            for row in db.execute("""SELECT id,item,status,params,error,created,character_id,character_name,batch,scene,scene_index,elapsed,graph
                                     FROM runs ORDER BY id DESC"""):
                run = dict(row)
                graph = run.pop("graph")
                if run["status"] == "done":
                    run["workflow_settings"] = read_widgets(json.loads(graph), self.template_settings)
                rid = run["id"]
                done = run["status"] == "done"
                run.update(params=json.loads(run["params"]), created=run["created"].replace(" ", "T") + "Z",
                           thumb=f"{media}{rid}.thumb.jpg" if done else None,
                           image=f"{media}{rid}.png" if done else None,
                           workflow=f"{self.prefix}/api/workflow/{rid}" if done else None)
                # A deleted pre-merge Moss id can now belong to an unrelated
                # Anima role. Preserve the snapshot without linking to that role.
                primary = run.pop("character_id")
                refs = references(run["params"])
                if refs and (primary is None or any((r["character_id"],r["ref_id"]) not in valid for r in refs)):
                    run["character_deleted"] = True
                items[run.pop("item")]["runs"].append(run)
            state["reports"] = [dict(json.loads(report), id=rid) for rid, report in
                                db.execute("SELECT id,report FROM scans ORDER BY id DESC LIMIT 10")]
            return dict(state, items=list(items.values()), model=settings["unet_name"], adapter=settings["adapter"])
