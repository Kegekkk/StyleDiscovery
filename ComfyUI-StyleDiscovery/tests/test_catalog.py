import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from catalog import CatalogError, catalog, library, references, resolve


class CatalogTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.dict(os.environ, STYLE_DISCOVERY_DATA=temp.name))
        for root in (self.root, self.root / "moss"):
            media = root / "media"
            media.mkdir(parents=True)
            db = sqlite3.connect(root / "library.sqlite3")
            db.executescript("""
                CREATE TABLE items(id INTEGER,name,display_name,file,rating,origin,cover,card_preview,blend_digest,recommendation);
                CREATE TABLE runs(id INTEGER, item INTEGER, status);
                INSERT INTO items VALUES (1,'a.png','晴天','a.png','favorite',null,8,null,null,'{"strength":0.65}');
                INSERT INTO items VALUES (2,'Rain',null,'10.png','like','{"kind":"blend"}',null,'card-2.jpg','abc',null);
                INSERT INTO runs VALUES (8,1,'done'),(9,1,'done'),(10,2,'done'),(11,1,'failed');
            """)
            db.close()
            for name in ('a.png', 'a.thumb.jpg', '8.png', '9.png', '10.png', '11.png', 'card-2.jpg'):
                (media / name).touch()

    def test_selection_and_previews(self):
        for space in ('anima', 'moss'):
            blend, item = catalog(space)
            self.assertTrue(blend['blend'])
            self.assertEqual(item['history'], [9, 8])
            self.assertEqual(item['cover'], 8)
            self.assertEqual(item['recommended'], 0.65)
            self.assertEqual(resolve(item['key'])[1], '晴天')
            self.assertEqual(resolve(item['key'])[0].name, 'a.png')
            self.assertEqual(resolve(item['key'], thumb=True)[0].name, 'a.thumb.jpg')
            self.assertEqual(resolve(item['key'], '8', True)[0].name, '8.png')
            self.assertEqual(resolve(blend['key'], 'card')[0].name, 'card-2.jpg')
            self.assertEqual(resolve(blend['key'])[0].parent.parent, self.root / 'moss' if space=='moss' else self.root)

    def test_no_writes_or_cross_item_access(self):
        with library('anima') as (db, _):
            with self.assertRaises(sqlite3.OperationalError):
                db.execute('DELETE FROM items')
        key = catalog('anima')[1]['key']
        for view in ('10', '11', 'card', '../a.png'):
            with self.assertRaises(CatalogError):
                resolve(key, view)
        for bad_key in ('', None, key + '1', key.replace('anima', '../moss')):
            with self.assertRaises(CatalogError):
                resolve(bad_key)

    def test_rename_preserves_choice_and_replacement_invalidates_it(self):
        key = catalog('anima')[0]['key']
        db = sqlite3.connect(self.root / 'library.sqlite3')
        self.addCleanup(db.close)
        with db:
            db.execute("UPDATE items SET display_name='冬天' WHERE id=2")
        self.assertEqual(resolve(key)[1], '冬天')
        with db:
            db.execute("UPDATE items SET blend_digest='def' WHERE id=2")
        with self.assertRaises(CatalogError):
            resolve(key)

    def test_does_not_create_missing_database(self):
        with patch.dict(os.environ, STYLE_DISCOVERY_DATA=str(self.root / 'missing')):
            with self.assertRaises(CatalogError):
                catalog('anima')
        self.assertFalse((self.root / 'missing').exists())

    def test_weighted_references_and_invalid_recipes(self):
        blend, item = catalog('anima')
        recipe = [dict(key=item['key'], weight=0.8), dict(key=blend['key'], weight=0.3)]
        loaded = references(json.dumps(recipe))
        self.assertEqual([(r.path.name, r.name, r.weight) for r in loaded],
                         [('a.png', '晴天', 0.8), ('10.png', 'Rain', 0.3)])
        self.assertEqual(references([dict(key='missing', weight=0)]), [])
        self.assertEqual(len(references(recipe * 4)), 8)
        self.assertEqual(references('[]'), [])
        for invalid in [recipe * 5, '{}', 'null', 1, '[', [None], [dict(key='../p', weight=1)]]:
            with self.assertRaises(CatalogError):
                references(invalid)
        for weight in [True, -0.2, 3, '0.5', float('nan'), None]:
            with self.assertRaises(CatalogError):
                references([dict(key=item['key'], weight=weight)])

    def test_cross_library_copy_requires_original_digest_and_ordered_recipe(self):
        from hashlib import sha256
        digest = sha256(b'').hexdigest()
        copied = digest + '.png'
        (self.root / 'moss' / 'media' / copied).touch()
        for space, filename, source in [('anima', '10.png', dict(id=1)), ('moss', copied, {})]:
            root = self.root / 'moss' if space == 'moss' else self.root
            db = sqlite3.connect(root / 'library.sqlite3')
            self.addCleanup(db.close)
            origin = dict(kind='blend', sources=[dict(**source, name='A', strength=0.7)])
            with db:
                db.execute('UPDATE items SET origin=?,file=?,blend_digest=? WHERE id=2',
                           (json.dumps(origin), filename, digest if space == 'anima' else None))
        key = catalog('anima')[1]['key']
        for space in ['anima', 'moss']:
            self.assertEqual(catalog(space)[0]['layers'], [dict(key=key, weight=0.7)])
        with db:
            db.execute("UPDATE items SET origin=replace(origin,'0.7','0.6') WHERE id=2")
        self.assertIn('recipe_error', catalog('moss')[0])
        (self.root / 'media' / 'a.png').unlink()
        self.assertIn('recipe_error', catalog('anima')[0])


if __name__ == '__main__':
    unittest.main()
