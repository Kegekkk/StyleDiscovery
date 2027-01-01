"""Local visual search. Cache only image descriptors, never rating-dependent rankings."""
import json
import math
from threading import Lock

from PIL import Image, ImageChops, ImageFilter


def descriptor(path):
    with Image.open(path) as im:
        rgb = im.convert("RGB").resize((128, 128), Image.Resampling.LANCZOS)
    hsv = rgb.convert("HSV")
    gray = rgb.convert("L")
    hue, saturation, _ = hsv.split()
    vector = []

    def append(hist, weight):
        total = sum(hist) or 1
        vector.extend(round(math.sqrt(count*weight/total), 6) for count in hist)

    def channel(img, bins, weight):
        values = img.histogram()
        step = 256//bins
        append([sum(values[i:i+step]) for i in range(0, 256, step)], weight)

    # Low-chroma pixels should not count as red. Smooth neighboring hue bins
    # so the red seam and small palette shifts do not dominate the result.
    palette = [0]*17
    for h, s in zip(hue.tobytes(), saturation.tobytes()):
        chroma = min(1, s/80)
        i, f = divmod(h, 16)
        palette[i] += chroma*(1-f/16)
        palette[(i+1)%16] += chroma*f/16
        palette[16] += 1-chroma
    append(palette, .22)
    channel(saturation, 16, .16)
    channel(gray, 16, .16)
    for radius, weight in [(1,.16), (4,.13), (14,.10)]:
        detail = ImageChops.difference(gray, gray.filter(ImageFilter.GaussianBlur(radius)))
        hist = detail.histogram()
        bounds = [0,1,2,4,8,12,18,26,38,55,80,120,180,256]
        append([sum(hist[a:b]) for a,b in zip(bounds,bounds[1:])], weight)
    # Local light/dark transitions, independent of the dominant hue.
    small = gray.resize((32,32),Image.Resampling.BOX)
    detail = ImageChops.difference(small, small.filter(ImageFilter.MedianFilter(3)))
    channel(detail, 32, .07)
    return vector


def dot(left, right):
    return sum(a*b for a,b in zip(left, right))


def centroid(vectors, weights):
    total = sum(weights)
    return [sum(x*w for x,w in zip(axis,weights))/total for axis in zip(*vectors)] if total else None


class Discovery:
    def __init__(self, lib):
        self.lib = lib
        self.lock = Lock()
        with lib.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS visual_v1(
                item INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
                features TEXT NOT NULL)""")

    def entries(self):
        with self.lib.connect() as db:
            rows = db.execute("""SELECT id,file,rating,features FROM items
                LEFT JOIN visual_v1 ON item=id ORDER BY id DESC""").fetchall()
        entries, updates = {}, []
        for key, filename, rating, raw in rows:
            if raw:
                features = json.loads(raw)
            else:
                try:
                    features = descriptor(self.lib.media / (filename.split('.')[0]+'.thumb.jpg'))
                except (OSError, ValueError):
                    continue
                updates.append((key, json.dumps(features), key))
            entries[key] = (rating, features)
        if updates:
            with self.lib.connect() as db:
                db.executemany("""INSERT OR IGNORE INTO visual_v1
                    SELECT ?,? WHERE EXISTS (SELECT 1 FROM items WHERE id=?)""", updates)
        return entries

    def rank(self, target=None):
        with self.lock:
            items = self.entries()
        if target is not None and target not in items:
            raise LookupError("参考图已不可用")
        liked = [(v,2 if r=="favorite" else 1) for r,v in items.values() if r in ("like","favorite")]
        rejected = [v for r,v in items.values() if r=="reject"]
        good = centroid([v for v,_ in liked],[w for _,w in liked])
        bad = centroid(rejected,[1]*len(rejected))
        scores = []
        for key,(rating,v) in items.items():
            if target is not None:
                if key == target or rating=="reject":
                    continue
                score = dot(v,items[target][1])
            elif rating == "pending":
                score = (dot(v,good) if good else 0) - (dot(v,bad)*(.65 if good else 1) if bad else 0)
            else:
                continue
            scores.append((key,round(score,6)))
        scores.sort(key=lambda pair:pair[1],reverse=True)
        return dict(ranked=scores, positives=len(liked), negatives=len(rejected))
