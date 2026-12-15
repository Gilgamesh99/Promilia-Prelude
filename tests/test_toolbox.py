import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
from xml.etree import ElementTree

import toolbox
from application import Application, VERSION


class WebsiteTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.app = Application(self.root)
        self.site = {"kind": "guide", "title": "奇波手册", "description": "查找伙伴的进化条件。",
                     "url": "https://example.org/handbook?q=2#growth"}

    def call(self, name, **payload):
        return self.app.handle("tools." + name, payload)

    def test_website_directory(self):
        items = self.call("list")["items"]
        self.assertEqual(VERSION, "0.0.1")
        self.assertEqual({row["kind"] for row in items}, {"tool", "guide"})
        self.assertGreaterEqual(len(items), 10)
        self.assertGreaterEqual(len({urlsplit(row["url"]).hostname for row in items}), 4)
        self.assertEqual(len(items), len({row["id"] for row in items}))
        self.assertEqual(len(items), len({row["url"] for row in items}))
        sprite = ElementTree.parse(Path(toolbox.__file__).with_name("web") / "tool-art.svg")
        symbols = {row.attrib["id"] for row in sprite.getroot()}
        for row in items:
            self.assertIn(row["id"], symbols)
            self.assertGreater(len(row["description"]), 10)
            self.assertEqual(toolbox.website_url(row["url"]), row["url"])
            self.assertTrue(urlsplit(row["url"]).hostname.endswith(row["source"]))
            self.assertNotIn("/video/", row["url"])
            self.assertFalse(row["favorite"])

    @patch("native.open_external")
    def test_only_open_links_in_the_directory(self, browser):
        row = self.call("list")["items"][0]
        for bad in ({"id": "unknown"}, {"url": self.site["url"]}, {"id": row["id"], "url": self.site["url"]}):
            with self.assertRaises(ValueError):
                self.call("open", **bad)
        browser.assert_not_called()
        self.call("open", id=row["id"])
        browser.assert_called_once_with(row["url"])

    @patch("native.open_external")
    def test_alternate_uses_the_registered_destination(self, browser):
        items = self.call("list")["items"]
        with_links = [item for item in items if item.get("alternate")]
        self.assertTrue(with_links)
        for item in with_links:
            self.call("alternate", id=item["id"])
            browser.assert_called_with(item["alternate"])
        without = next(row for row in items if not row.get("alternate"))
        with self.assertRaises(ValueError):
            self.call("alternate", id=without["id"])
        with self.assertRaises(ValueError):
            self.call("alternate", id=with_links[0]["id"], url=self.site["url"])
        self.assertEqual(browser.call_count, len(with_links))

    def test_add_edit_delete(self):
        initial = self.call("list")
        row = self.call("save", **self.site)["items"][0]
        self.assertTrue(row["custom"])
        self.assertEqual(row["source"], "example.org")
        self.call("favorite", id=row["id"], favorite=True)
        self.app = Application(self.root)
        changed = self.call("save", **(self.site | {"id": row["id"], "kind": "tool", "title": "新手手册"}))
        latest = changed["items"][0]
        self.assertEqual((latest["id"], latest["title"], latest["kind"]), (row["id"], "新手手册", "tool"))
        self.assertTrue(latest["favorite"])
        with patch("native.open_external") as browser:
            self.call("open", id=row["id"])
            browser.assert_called_once_with(self.site["url"])
        self.assertEqual(self.call("delete", id=row["id"]), initial)
        self.assertEqual(self.app.store.export()["toolbox"]["favorites"], [])

    def test_duplicate_and_builtin_mutation_rejected(self):
        row = self.call("list")["items"][0]
        self.call("save", **self.site)
        before = self.call("list")
        with self.assertRaises(ValueError):
            self.call("delete", id=row["id"])
        for values in ({}, {"id": row["id"]}, {"url": row["url"]}, {"url": "https://EXAMPLE.ORG/handbook?q=2#growth"}):
            with self.assertRaises(ValueError):
                self.call("save", **(self.site | values))
        self.assertEqual(self.call("list"), before)

    def test_validate_inputs(self):
        invalid = ("", "javascript:alert(1)", "file:///tmp/page", "http://example.org", "https://user:pw@example.org",
                   "https://host", "https://127.0.0.1", "https://localhost:8000", "https://example.org\\@test.example",
                   "https://example.org/\tpath", "https://example.org:22", "https://[", 3, [], True)
        for url in invalid:
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.call("save", **(self.site | {"url": url}))
        for data in ({"kind": "other"}, {"title": " "}, {"description": "x" * 101}, {"extra": True}):
            with self.assertRaises(ValueError):
                self.call("save", **(self.site | data))

    def test_bookmarks_and_archive(self):
        key = self.call("list")["items"][0]["id"]
        with self.assertRaises(ValueError):
            self.call("favorite", id=key, favorite="false")
        for _ in range(2):
            self.call("favorite", id=key, favorite=True)
        self.call("save", **self.site)
        saved = self.call("list")
        archive = json.loads(json.dumps(self.app.store.export()))
        self.assertEqual(archive["toolbox"]["favorites"], [key])
        self.call("favorite", id=key, favorite=False)
        self.app.store.restore(archive)
        self.assertEqual(self.call("list"), saved)
        archive.pop("toolbox")
        self.app.store.restore(archive)
        self.assertFalse(any(row.get("custom") or row["favorite"] for row in self.call("list")["items"]))

    def test_bad_archive_keeps_existing_data(self):
        self.call("save", **self.site)
        archive = self.app.store.export()
        self.app.store.set_appearance({"theme": "dark"})
        archive["toolbox"]["custom"][0]["url"] = "file:///invalid"
        with self.assertRaises(ValueError):
            self.app.store.restore(archive)
        self.assertEqual(self.app.store.appearance()["theme"], "dark")
        self.assertEqual(self.call("list")["items"][0]["url"], self.site["url"])
