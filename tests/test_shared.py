"""Offline upgrade checks for pre-shared Moss databases."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from comfy import Workflow
from library import Library, OLD_MOSS_PROMPT
from test_api import png


class SharedLibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.anima = Library(self.root, Workflow(ROOT / "workflow.json"))
        self.moss_flow = Workflow(ROOT / "workflow.moss.json")

    def upgrade(self):
        return Library(self.root / "moss", self.moss_flow, "/moss", characters=self.anima)

    def test_prompt_migration_preserves_custom_fields_and_history(self):
        import json
        _, cid = self.anima.add("A.png", png("red"), character=True)
        _, iid = self.anima.add("scene.png", png("white"))
        old = dict(self.anima.workflow.defaults, character_id=cid, negative="custom", seed=42)
        self.anima.enqueue([iid], old)
        with self.anima.connect() as db:
            db.execute("DELETE FROM settings WHERE key='prompt_defaults'")
            db.execute("UPDATE settings SET value=? WHERE key='defaults'", (json.dumps(old),))
        new = Library(self.root, self.anima.workflow)
        state = new.state()
        self.assertEqual(state["defaults"],dict(old,positive=state["prompt_examples"]["1"]["positive"]))
        self.assertEqual(state["prompt_defaults"]["1"]["negative"],"custom")
        self.assertEqual(state["prompt_defaults"]["0"]["positive"],old["positive"])
        self.assertEqual(state["items"][0]["runs"][0]["params"],old)
        new.save_prompt(1,dict(positive=old["positive"],negative=""))
        self.assertEqual(Library(self.root,self.anima.workflow).state()["defaults"]["positive"],old["positive"])

    def test_merge_conflicting_ids_and_duplicates(self):
        old = Library(self.root / "moss", self.moss_flow)
        _, alice = self.anima.add("Alice.png", png("red"), character=True)
        _, bee = old.add("Bee.png", png("blue"), character=True)
        _, duplicate = old.add("Duplicate.png", png("red"), character=True)
        self.assertEqual(alice, bee)
        _, iid = old.add("123_456789_p0.jpg", png("yellow"), origin=dict(id="456789",artist="ABP_ART",title="Pearl"))
        params = dict(self.moss_flow.defaults, positive=OLD_MOSS_PROMPT, character_id=bee, seed=500)
        old.setting("defaults", params)
        old.enqueue([iid], params)
        old.enqueue([iid], dict(params, character_id=duplicate))
        new = self.upgrade()
        state = new.state()
        self.assertEqual(state["characters"], self.anima.state()["characters"])
        role, first = state["characters"]
        self.assertEqual(first["name"], "Alice")
        self.assertEqual(role["name"], "Bee")
        self.assertEqual((self.root / role["ref"].lstrip("/")).read_bytes(), png("blue"))
        self.assertEqual(state["defaults"], dict(params, character_id=role["id"], positive=self.moss_flow.defaults["positive"]))
        item, = state["items"]
        self.assertEqual(item["name"], "ABP_ART · Pearl")
        self.assertEqual(item["runs"][0]["params"]["character_id"], alice)
        self.assertEqual(item["runs"][1]["params"], dict(params, character_id=role["id"]))
        job = new.claim()
        self.assertEqual(job["character_id"], role["id"])
        self.assertIn(job["character_file"], role["ref"])
        # A second boot must not reimport the legacy files or reset a saved prompt.
        new.setting("defaults", dict(state["defaults"], positive=OLD_MOSS_PROMPT))
        again = self.upgrade().state()
        self.assertEqual(again["characters"], state["characters"])
        self.assertEqual(again["defaults"]["positive"], OLD_MOSS_PROMPT)

    def test_keep_user_prompt_and_style_name(self):
        old = Library(self.root / "moss", self.moss_flow)
        customized = dict(self.moss_flow.defaults, positive="My own prompt", negative="custom negative")
        old.setting("defaults", customized)
        _, iid = old.add("ComfyUI_00012_.png", png("cyan"))
        old.rename_style(iid, " 清晨 ")
        state = self.upgrade().state()
        item, = state["items"]
        self.assertEqual(item["name"], "清晨")
        self.assertEqual(item["auto_name"], f"画风 #{iid}")
        self.assertEqual(state["defaults"], customized)
        self.assertFalse(self.anima.state()["items"])

    def test_deleted_role_never_links_to_same_anima_id(self):
        old = Library(self.root / "moss", self.moss_flow)
        _, cid = old.add("Old.png", png("yellow"), character=True)
        _, iid = old.add("City.png", png("green"))
        rid, = old.enqueue([iid], dict(self.moss_flow.defaults, character_id=cid))
        old.finish(rid, png("purple"))
        old.update_character(cid, None, True)
        old.delete([cid], character=True)
        _, current = self.anima.add("New.png", png("blue"), character=True)
        self.assertEqual(current, cid)
        run, = self.upgrade().state()["items"][0]["runs"]
        self.assertTrue(run["character_deleted"])
        self.assertEqual(run["character_name"], "Old")
        self.assertEqual(run["params"]["character_id"], cid)
