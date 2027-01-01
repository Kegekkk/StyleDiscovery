import io
import json
from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import httpx
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from collection_service import Collector, Source, next_daily
from comfy import Workflow
from library import Library
from pixiv_source import PixivSource


def image_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (160, 160), "red").save(buf, format="PNG")
    return buf.getvalue()


class SourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lib = Library(Path(temp.name), Workflow(ROOT/"workflow.json"))
        self.collector = Collector(self.lib)

    def scan(self, cfg, preview=False):
        self.assertTrue(self.collector.start(cfg, preview))
        self.collector.thread.join(6)
        self.assertIsNone(self.collector.progress)
        return self.lib.state()["reports"][0]

    def test_folder(self):
        root = self.collector.inbox
        p = root/"art.png"
        content = image_bytes()
        p.write_bytes(content)
        (root/"art.png.json").write_text(json.dumps(dict(category="pixiv", id=123,
            user={"name":"Anne","id":5},tags=[{"name":"blue"}])))
        cfg = Source(kind="folder", min_side=180, generate=True)
        self.assertEqual(self.scan(cfg)["skipped"], 1)
        cfg.min_side = 10
        cfg.exclude_tags = "pond,Blue"
        self.assertEqual(self.scan(cfg)["skipped"], 1)
        cfg.exclude_tags = ""
        self.assertEqual(self.scan(cfg, True)["added"], 1)
        self.assertFalse(self.lib.state()["items"])
        self.assertEqual(self.scan(cfg)["queued"], 1)
        item = self.lib.state()["items"][0]
        self.assertEqual(item["origin"]["artist"], "Anne")
        self.assertEqual(item["runs"][0]["params"], self.lib.state()["defaults"])
        (root/"copy.png").write_bytes(content)
        Image.open(p).resize((140,140)).save(root/"resize.png")
        self.assertEqual(self.scan(cfg)["skipped"], 3)
        self.assertEqual(len(self.lib.state()["items"]), 1)

    def test_daily_once(self):
        cfg = Source(kind="folder",enabled=True,time="12:00",min_side=0)
        self.assertEqual(next_daily(cfg, datetime(2026,12,31,15)), "2027-01-01")
        self.collector.configure(cfg)
        self.lib.setting("due","2025-01-01")
        now = datetime(2026,1,1,13)
        self.collector.check_due(now)
        self.collector.thread.join(5)
        self.collector.check_due(now)
        self.assertEqual(len(self.lib.state()["reports"]),1)
        self.assertEqual(self.lib.state()["reports"][0]["mode"],"daily")

    @patch("pixiv_source.MIN_INTERVAL", 0)
    def test_rank_import_and_duplicates(self):
        def respond(req):
            if req.url.path=="/ranking.php":
                self.assertNotIn("content", req.url.params)
                row = dict(illust_id=123,rank=1,illust_type=0,width=160,height=160,user_id=10)
                return httpx.Response(200,json=dict(mode="original",date="20261227",
                    contents=[row,dict(row,illust_id=124,illust_type=1),
                              dict(row,illust_id=125,x_restrict=1),dict(row,illust_id=126,rank=4)]))
            if req.url.path.startswith("/ajax/"):
                return httpx.Response(200,json={"body":dict(id="123",xRestrict=0,illustType=0,urls={
                    "original":"https://i.pximg.net/img-original/img/2026/12/22/01/02/03/123_p0.png"})})
            self.assertEqual(req.url.host,"i.pximg.net")
            return httpx.Response(200,headers={"content-type":"image/png"},content=image_bytes())
        def factory():
            return PixivSource(transport=httpx.MockTransport(respond))
        with patch("collection_service.PixivSource",factory):
            cfg=Source(ranking="original",min_side=100,per_artist=1,generate=True)
            self.assertEqual(self.scan(cfg,True)["added"],1)
            self.assertFalse(self.lib.state()["items"])
            result=self.scan(cfg)
            self.assertEqual((result["added"],result["queued"],result["skipped"]),(1,1,1))
            self.assertEqual(self.lib.state()["items"][0]["origin"]["id"],"123")
            self.assertEqual(self.scan(cfg.model_copy(update={"limit":1}),True)["rows"][0]["reason"],"作品已存在")

    @patch("pixiv_source.MIN_INTERVAL", 0)
    def test_keyword_search(self):
        word = "青い 空&花"
        calls = []
        def respond(req):
            calls.append(req.url.path)
            if req.url.path.startswith("/ajax/search/"):
                self.assertEqual(req.url.path, "/ajax/search/artworks/"+word)
                self.assertEqual(req.url.params["word"], word)
                self.assertEqual(req.url.params["mode"], "safe")
                self.assertEqual(req.url.params["s_mode"], "s_tag_full")
                row = dict(id="123",title="blue",userName="test",userId="9",illustType=0,
                           width=160,height=160,xRestrict=0,tags=["sky"])
                rows = [row,dict(row,id=124,xRestrict=1),dict(row,id=125,illustType=2),
                        dict(row,id=126,isMasked=True),dict(row,id=127,tags=["R-18"])]
                if req.url.params["p"]=="2":
                    rows = [row,dict(row,id=128,tags=["excluded"])]
                return httpx.Response(200,json={"body":{"illustManga":{"total":7,"data":rows}}})
            if req.url.path == "/ajax/illust/123":
                return httpx.Response(200,json={"body":dict(id="123",xRestrict=0,illustType=0,urls={
                    "original":"https://i.pximg.net/img-original/img/2026/12/22/01/02/03/123_p0.png"})})
            return httpx.Response(200,headers={"content-type":"image/png"},content=image_bytes())
        cfg = Source(kind="search",keyword=word,match="exact",min_side=100,per_artist=0,exclude_tags="excluded")
        with patch("collection_service.PixivSource",lambda:PixivSource(transport=httpx.MockTransport(respond))):
            result = self.scan(cfg,True)
            self.assertEqual(result["error"],"")
            self.assertEqual((result["added"],result["skipped"],len(calls)),(1,1,2))
            self.assertIn(word,result["folder"])
            self.assertFalse(self.lib.state()["items"])
            self.assertEqual(self.scan(cfg)["added"],1)
            self.assertEqual(self.lib.state()["items"][0]["origin"]["keyword"],word)
            self.assertEqual(self.scan(cfg,True)["added"],0)
        with self.assertRaises(ValueError):
            Source(kind="search",keyword="  ")
        with PixivSource(transport=httpx.MockTransport(lambda _:httpx.Response(403))) as p:
            with self.assertRaises(RuntimeError):
                list(p.search(word,"tag",1))

    def test_restrictions(self):
        for code in [302,401,403,429]:
            with PixivSource(transport=httpx.MockTransport(lambda _:httpx.Response(code))) as p:
                with self.assertRaises(RuntimeError):
                    list(p.ranking("daily","",1))
