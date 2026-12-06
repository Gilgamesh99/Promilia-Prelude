"""Round-trip the public wallpaper actions and media protocol, including offline replay."""

import hashlib
import io
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http import HTTPStatus
from pathlib import Path
from unittest.mock import Mock, patch

from application import Application
from backgrounds import BackgroundLibrary, OfficialRedirect
from local_server import LocalServer


class Reply(io.BytesIO):
    status = 200

    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


class BackgroundTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.app = Application(self.root)
        self.data = b"\x00\x00\x00\x18ftypisom" + bytes(range(128))
        self.clip = self.root / "scene.mp4"
        self.clip.write_bytes(self.data)
        self.rows = {"launcher.current": {"id": "launcher.current", "title": "版本主视觉", "source": "官方启动器",
                     "kind": "image", "mime": "image/jpeg", "path": self.root / "poster.jpg"},
                     "game.scene": {"id": "game.scene", "title": "游戏片段", "source": "游戏本体", "kind": "video",
                     "mime": "video/mp4", "path": self.clip, "posterId": "launcher.current"}}

    def test_switch_reopen_and_restore_v1(self):
        archive = self.app.store.export()
        archive.pop("background")  # Original v1.0.0 backup.
        archive["settings"].pop("artworkDir")
        with patch.object(self.app, "background_catalog", return_value=self.rows):
            listing = self.app.handle("backgrounds.list", {})
            self.assertEqual(listing["activeId"], "launcher.current")
            self.assertEqual(listing["selection"], "auto")
            self.assertEqual(listing["items"][1]["poster"], listing["items"][0]["url"])
            self.assertNotIn("path", listing["items"][0])
            chosen = self.app.handle("backgrounds.select", {"id": "game.scene"})
            self.assertEqual(chosen["activeId"], "game.scene")
            with self.assertRaises(ValueError):
                self.app.handle("backgrounds.select", {"id": "absent.png"})
            with self.assertRaises(ValueError):
                self.app.handle("backgrounds.select", {"id": []})
        restored = Application(self.root)
        self.assertEqual(restored.store.background(), "game.scene")
        current = restored.store.export()
        restored.store.restore(archive)
        self.assertEqual(restored.store.background(), "auto")
        restored.store.restore(current)
        with self.assertRaises(ValueError):
            restored.store.restore(current | {"background": "../tmp"})
        self.assertEqual(restored.store.background(), "game.scene")
        with patch.object(restored, "background_catalog", return_value={"launcher.current": self.rows["launcher.current"]}):
            moved = restored.handle("backgrounds.list", {})
            self.assertEqual((moved["selection"], moved["activeId"]), ("game.scene", "launcher.current"))

    def test_automatic_prefers_illustration_but_manual_selection_accepts_interface_texture(self):
        texture = self.rows["launcher.current"] | {"id": "game.fade", "automatic": False}
        artwork = self.rows["launcher.current"] | {"id": "web.poster"}
        rows = {item["id"]: item for item in (texture, artwork)}
        describe = self.app.backgrounds.describe
        self.assertEqual(describe(rows, "auto")["activeId"], "web.poster")
        self.assertEqual(describe(rows, "game.fade")["activeId"], "game.fade")
        self.assertFalse(describe(rows, "game.fade")["items"][0]["automatic"])
        self.assertIsNone(describe({"game.fade": texture}, "auto")["activeId"])
        clip = self.rows["game.scene"]
        self.assertEqual(describe({"game.fade": texture, clip["id"]: clip}, "auto")["activeId"], clip["id"])

    def test_link_cancel_and_detach_artwork_directory(self):
        with patch.object(self.app, "background_catalog", return_value={}), patch("native.pick_folder", side_effect=[str(self.root), ""]):
            self.assertEqual(self.app.handle("backgrounds.folder", {})["folder"], str(self.root))
            self.assertEqual(self.app.handle("backgrounds.folder", {})["folder"], str(self.root))
            self.app.store.set_background("local.scene")
            detached = self.app.handle("backgrounds.folder", {"clear": True})
            self.assertEqual((detached["folder"], detached["selection"]), ("", "auto"))

    def test_local_stream_ranges_head_and_missing(self):
        with patch.object(self.app, "background_catalog", return_value=self.rows), LocalServer(self.app, self.root) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            path = server.url + "/api/media/background/game.scene"
            try:
                for query, start, stop in [("bytes=0-1", 0, 2), ("bytes=-7", len(self.data)-7, len(self.data)),
                                           ("bytes=14-", 14, len(self.data)), ("bytes=9-9999", 9, len(self.data))]:
                    with opener.open(urllib.request.Request(path, headers={"Range": query})) as reply:
                        self.assertEqual(reply.status, HTTPStatus.PARTIAL_CONTENT)
                        self.assertEqual(reply.headers["Content-Range"], f"bytes {start}-{stop-1}/{len(self.data)}")
                        self.assertEqual(reply.read(), self.data[start:stop])
                with opener.open(urllib.request.Request(path, method="HEAD")) as reply:
                    self.assertEqual(reply.headers["Content-Type"], "video/mp4")
                    self.assertEqual(int(reply.headers["Content-Length"]), len(self.data))
                    self.assertEqual(reply.headers["Accept-Ranges"], "bytes")
                    self.assertEqual(reply.read(), b"")
                for invalid in ["bytes=5-4", "bytes=1000-", "bytes=0-1,3-4", "bytes=-0"]:
                    with self.assertRaises(urllib.error.HTTPError) as raised:
                        opener.open(urllib.request.Request(path, headers={"Range": invalid}))
                    self.assertEqual(raised.exception.code, 416)
                    self.assertEqual(raised.exception.headers["Content-Range"], f"bytes */{len(self.data)}")
                    raised.exception.close()
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    opener.open(path.replace("game.scene", "missing"))
                self.assertEqual(raised.exception.code, 404)
                raised.exception.close()
            finally:
                server.shutdown()
                worker.join()

    def test_website_cache_is_atomic_verified_and_reusable_offline(self):
        row = {"id": "web.loop", "kind": "video", "mime": "video/mp4", "url": "https://media.example/scene.mp4",
               "size": len(self.data), "sha256": hashlib.sha256(self.data).hexdigest()}
        rows, identifier = {row["id"]: row}, row["id"]
        opener = Mock()
        opener.open.side_effect = [Reply(b"error response"), Reply(self.data[:-1]), Reply(self.data)]
        with patch("website_art.TRUSTED_HOSTS", {"media.example"}), patch("urllib.request.build_opener", return_value=opener):
            for _ in range(2):
                library = BackgroundLibrary(self.root)
                with self.assertRaises(FileNotFoundError):
                    library.media(rows, identifier)
                self.assertEqual(list(self.root.rglob("*.tmp")), [])
                self.assertFalse((self.root / "website").exists() and any((self.root / "website").iterdir()))
            path, mime = BackgroundLibrary(self.root).media(rows, identifier)
            self.assertEqual((path.read_bytes(), mime), (self.data, "video/mp4"))
            self.assertEqual(BackgroundLibrary(self.root).media(rows, identifier), (path, mime))
            self.assertEqual(opener.open.call_count, 3)
            altered = self.data[:-1] + bytes([self.data[-1] ^ 1])
            path.write_bytes(altered)
            opener.open.side_effect = [Reply(self.data)]
            library = BackgroundLibrary(self.root)
            self.assertEqual(library.media(rows, identifier)[0].read_bytes(), self.data)
            self.assertEqual(library.media(rows, identifier)[0], path)
            self.assertEqual(opener.open.call_count, 4)
            with self.assertRaises(ValueError):
                OfficialRedirect().redirect_request(None, None, 302, "redirect", {}, "http://127.0.0.1/private")

    def test_refresh_exposes_new_content_under_the_same_saved_identifier(self):
        local = self.rows["launcher.current"]
        file = local["path"]
        file.write_bytes(b"old scene")
        with patch("launcher_art.artwork", return_value=[local]), patch("game_art.artwork", return_value=[]), \
             patch("website_art.artwork", return_value=[]):
            first = self.app.handle("backgrounds.select", {"id": local["id"]})
            old = first["items"][0]
            self.assertEqual(self.app.handle("backgrounds.list", {"refresh": True})["items"][0], old)
            file.write_bytes(b"current version scene")
            new = self.app.handle("backgrounds.list", {"refresh": True})
            self.assertEqual(new["selection"], first["selection"])
            self.assertEqual(new["items"][0]["url"], old["url"])
            self.assertRegex(new["items"][0]["revision"], r"^[a-f0-9]+$")
            self.assertNotEqual(new["items"][0]["revision"], old["revision"])

    def test_refresh_rescans_without_retaining_selections_from_another_install(self):
        self.rows["launcher.current"]["path"].write_bytes(b"artwork")
        with patch("launcher_art.artwork", return_value=[self.rows["launcher.current"]]) as scan, \
             patch("game_art.artwork", return_value=[]), patch("website_art.artwork", return_value=[]):
            library = self.app.backgrounds
            self.assertIn("launcher.current", library.catalog({"launcherDir": "a"}))
            library.catalog({"launcherDir": "a"})
            self.assertEqual(scan.call_count, 1)
            library.catalog({"launcherDir": "a"}, True)
            scan.return_value = []
            empty = library.catalog({"launcherDir": "b"})
            self.assertEqual(scan.call_count, 3)
            self.assertEqual(library.describe(empty, "launcher.current"),
                             {"items": [], "selection": "launcher.current", "activeId": None})
