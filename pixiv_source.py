"""Sequential, anonymous access to public Pixiv rankings and search results."""
from datetime import date as Date
from io import BytesIO
import json
import re
import time
from threading import Lock
from urllib.parse import quote

import httpx
from PIL import Image


SITE = "https://www.pixiv.net"
MODES = {"daily", "weekly", "monthly", "rookie", "original"}
SEARCH_MODES = {"tag": "s_tag", "exact": "s_tag_full", "text": "s_tc"}
MAX_IMAGE = 32 * 1024 * 1024
MAX_JSON = 4 * 1024 * 1024
MIN_INTERVAL = 1.3


def _id(value):
    return bool(re.fullmatch(r"[1-9][0-9]{0,17}", str(value)))


def _entry(row, mode, date):
    if not isinstance(row, dict) or not _id(row.get("illust_id")) or not _id(row.get("rank")):
        return
    if (str(row.get("illust_type")) != "0" or row.get("is_masked")
            or str(row.get("x_restrict", 0)) != "0"):
        return
    tags = [t for t in row.get("tags") or [] if isinstance(t, str)]
    if any(t.upper().replace("-", "") in {"R18", "R18G"} for t in tags):
        return
    iid, rank = str(row["illust_id"]), int(row["rank"])
    return dict(id=iid, name=f"{rank:03d}_{iid}_p0.jpg", rank=rank,
                url=f"{SITE}/artworks/{iid}", title=str(row.get("title") or ""),
                artist=str(row.get("user_name") or ""), artist_id=str(row.get("user_id") or ""),
                width=int(row.get("width") or 0), height=int(row.get("height") or 0),
                tags=tags, mode=mode, date=date)


class PixivSource:
    # Both workspaces may have scheduled scans at the same local time.
    gate = Lock()
    next_request = 0

    def __init__(self, *, transport=None):
        self.client = httpx.Client(transport=transport, follow_redirects=False,
                                   timeout=httpx.Timeout(20, connect=8))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.client.close()

    def _read(self, url, limit, *, params=None, referer=SITE + "/", single=False, image=False):
        with PixivSource.gate:
            delay = PixivSource.next_request - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            PixivSource.next_request = time.monotonic() + MIN_INTERVAL
        self.client.cookies.clear()
        headers = {"Referer": referer, "Accept": "image/*" if image else "application/json"}
        error = ValueError if single else RuntimeError
        try:
            with self.client.stream("GET", url, params=params, headers=headers) as response:
                code = response.status_code
                if code in (401, 403, 429) or response.is_redirect:
                    raise RuntimeError(f"Pixiv 限制访问（HTTP {code}），已停止采集，请稍后再试")
                if code in (404, 410):
                    if "/ajax/search/" in url:
                        raise RuntimeError("Pixiv 检索不可用，请检查关键词或稍后再试")
                    raise error("作品已不可用" if single else "未找到公开榜单，请检查日期和榜单类型")
                if code != 200:
                    raise RuntimeError(f"Pixiv 请求失败（HTTP {code}），已停止采集")
                mime = response.headers.get("content-type", "").partition(";")[0].lower()
                if mime == "text/html":
                    raise RuntimeError("Pixiv 返回网页，可能需要登录或验证，已停止采集")
                if image and mime not in ("image/jpeg", "image/png", "image/webp"):
                    raise ValueError("图片格式不受支持")
                too_big = "图片超过 32 MB" if image else "Pixiv 元数据过大"
                size = response.headers.get("content-length", "")
                if size.isdigit() and int(size) > limit:
                    raise error(too_big)
                data = bytearray()
                for chunk in response.iter_bytes(chunk_size=65536):
                    if len(data) + len(chunk) > limit:
                        raise error(too_big)
                    data.extend(chunk)
                return bytes(data)
        except httpx.HTTPError as exc:
            raise RuntimeError("连接 Pixiv 失败，请检查网络后重试") from exc

    def _json(self, path, **options):
        content = self._read(SITE + path, MAX_JSON, **options)
        try:
            data = json.loads(content)
        except ValueError as exc:
            raise RuntimeError("Pixiv 返回的内容不是有效 JSON，已停止采集") from exc
        if not isinstance(data, dict):
            raise RuntimeError("Pixiv 返回数据异常")
        return data

    def search(self, keyword, match, pages):
        keyword = keyword.strip()
        if (not keyword or keyword in (".", "..") or len(keyword) > 100 or not keyword.isprintable()
                or match not in SEARCH_MODES or not 1 <= pages <= 10):
            raise RuntimeError("请检查 Pixiv 关键词、匹配方式和页数")
        params = dict(word=keyword, order="date_d", mode="safe", type="all", s_mode=SEARCH_MODES[match])
        path = "/ajax/search/artworks/" + quote(keyword, safe="")
        seen, position = set(), 0
        for page in range(1, pages + 1):
            response = self._json(path, params=dict(params, p=page))
            body = response.get("body")
            group = body.get("illustManga") if isinstance(body, dict) else None
            rows = group.get("data") if isinstance(group, dict) else None
            if response.get("error") or not isinstance(rows, list):
                raise RuntimeError("Pixiv 未提供公开检索结果，可能需要登录或接口已变更，已停止采集")
            before = len(seen)
            for row in rows:
                position += 1
                if not isinstance(row, dict) or not _id(row.get("id")):
                    continue
                iid = str(row["id"])
                if iid in seen:
                    continue
                seen.add(iid)
                if (str(row.get("xRestrict")) != "0" or str(row.get("restrict", 0)) != "0"
                        or row.get("isMasked") or row.get("isUnlisted") or row.get("isAdContainer")):
                    continue
                try:
                    entry = _entry(dict(row, illust_id=iid, rank=position, illust_type=row.get("illustType"),
                                        user_name=row.get("userName"), user_id=row.get("userId")),
                                   "search", str(row.get("createDate") or "")[:10])
                except (TypeError, ValueError):
                    continue
                if entry:
                    yield dict(entry, keyword=keyword, match=match)
            if len(seen) == before or (isinstance(group.get("total"), int) and position >= group["total"]):
                break

    def ranking(self, mode, date, pages):
        if mode not in MODES or not 1 <= pages <= 10:
            raise RuntimeError("不支持的榜单或页数")
        params = {"mode": mode, "format": "json"}
        # The original-work chart is mixed. Pixiv rejects its content=illust variant.
        if mode != "original":
            params["content"] = "illust"
        if date:
            try:
                parsed = Date.fromisoformat(date)
                if parsed.isoformat() != date:
                    raise ValueError
            except ValueError as exc:
                raise RuntimeError("榜单日期应为 YYYY-MM-DD") from exc
            params["date"] = date.replace("-", "")
        seen = set()
        for p in range(1, pages + 1):
            response = self._json("/ranking.php", params={**params, "p": p})
            rows = response.get("contents")
            if not isinstance(rows, list) or response.get("mode", mode) != mode:
                raise RuntimeError("无法读取该公开榜单，请检查日期、榜单类型和网络")
            # Pin the first page's date so the daily rollover cannot mix different days.
            snapshot = str(response.get("date") or params.get("date", ""))
            if re.fullmatch(r"[0-9]{8}", snapshot):
                if params.get("date", snapshot) != snapshot:
                    raise RuntimeError("Pixiv 返回的榜单日期与请求不符")
                params["date"] = snapshot
                date = f"{snapshot[:4]}-{snapshot[4:6]}-{snapshot[6:]}"
            for row in rows:
                try:
                    entry = _entry(row, mode, date)
                except (TypeError, ValueError):
                    continue
                if entry and entry["id"] not in seen:
                    seen.add(entry["id"])
                    yield entry
            if not rows or not response.get("next"):
                break

    def image(self, entry):
        iid = str(entry["id"])
        if not _id(iid):
            raise ValueError("作品 ID 无效")
        page = f"{SITE}/artworks/{iid}"
        result = self._json(f"/ajax/illust/{iid}", referer=page, single=True)
        body = result.get("body")
        if result.get("error") or not isinstance(body, dict):
            raise ValueError("作品详情未公开")
        if (str(body.get("id")) != iid or str(body.get("xRestrict")) != "0"
                or str(body.get("illustType")) != "0" or str(body.get("restrict", 0)) != "0"
                or body.get("isMasked") or body.get("isUnlisted")):
            raise ValueError("已跳过非公开、受限或非插画作品")
        urls = body.get("urls")
        if not isinstance(urls, dict):
            raise ValueError("作品未提供可用图片地址")
        url = urls.get("original") or urls.get("regular")
        pattern = (r"https://i\.pximg\.net/(?:img-original|img-master)/img/"
                   rf"(?:[0-9]+/){{6}}{iid}_p0(?:_master1200)?\.(?:jpg|jpeg|png|webp)")
        if not isinstance(url, str) or not re.fullmatch(pattern, url):
            raise ValueError("作品首图地址不符合公开图片格式")
        content = self._read(url, MAX_IMAGE, referer=page, single=True, image=True)
        try:
            with Image.open(BytesIO(content), formats=["PNG", "JPEG", "WEBP"]) as im:
                if im.width * im.height > 40_000_000 or getattr(im, "is_animated", False):
                    raise ValueError("图片过大或为动图")
                ext = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}[im.format]
                im.verify()
        except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
            raise ValueError("无法读取图片内容") from exc
        entry["name"] = f"{entry['rank']:03d}_{iid}_p0.{ext}"
        return content
