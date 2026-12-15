"""Round-trip the public wallpaper actions and media protocol, including offline replay."""

import hashlib
import io
import os
from concurrent.futures import ThreadPoolExecutor
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http import HTTPStatus
from pathlib import Path
from unittest.mock import Mock, patch

import thumbnails
import website_art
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

    def test_switch_reopen_and_restore_missing_selection(self):
        archive = self.app.store.export()
        archive.pop("background")  # Selection is optional in the archive.
        archive.pop("backgroundFrames")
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

    def test_frames_use_real_ids_and_leave_auto_or_manual_selection_intact(self):
        self.rows["launcher.current"]["path"].write_bytes(b"scene image")
        self.app.store.set_artwork_folder(str(self.root))
        with patch.object(self.app, "background_catalog", return_value=self.rows):
            handle = self.app.handle
            listing = handle("backgrounds.list", {})
            self.assertEqual(listing["folder"], str(self.root))
            self.assertTrue(all(row["focus"] == row["defaultFocus"] == {"x": 50, "y": 40}
                                for row in listing["items"]))
            target = {"id": listing["activeId"]}
            saved = handle("backgrounds.frame", target | {"x": 0, "y": 100})
            self.assertEqual(saved, handle("backgrounds.list", {}))
            self.assertEqual((saved["selection"], saved["activeId"], saved["folder"]),
                             ("auto", target["id"], str(self.root)))
            self.assertEqual(saved["items"][0]["focus"], {"x": 0, "y": 100})
            self.assertEqual(saved["items"][1], listing["items"][1])
            invalid = [None, {}, [], {"id": "auto", "reset": True}, {"id": "missing", "x": 0, "y": 0},
                       {"id": [], "reset": True}, target, target | {"x": 20}, target | {"y": 30},
                       target | {"reset": 1}, target | {"reset": False}, target | {"x": 1, "y": 2, "extra": 0},
                       target | {"x": 1, "y": 2, "reset": True}]
            for value in (None, True, False, "0", 0.0, float("inf"), float("nan"), -1, 101):
                invalid.extend((target | {"x": value, "y": 40}, target | {"x": 50, "y": value}))
            for payload in invalid:
                with self.subTest(payload=payload), self.assertRaises(ValueError):
                    handle("backgrounds.frame", payload)
            self.assertEqual(handle("backgrounds.list", {}), saved)
            handle("backgrounds.select", {"id": "game.scene"})
            reset = handle("backgrounds.frame", target | {"reset": True})
            self.assertEqual(reset["selection"], "game.scene")
            self.assertEqual(reset["items"], listing["items"])
            self.assertEqual(handle("backgrounds.frame", target | {"reset": True}), reset)
            self.assertEqual(self.app.store.export()["backgroundFrames"], {})

    def test_frames_follow_artwork_across_launcher_rotation_and_source_changes(self):
        original = self.rows["launcher.current"]
        original["path"].write_bytes(b"original artwork")
        rows = {original["id"]: original}
        point = {"x": 79, "y": 26}
        with patch.object(self.app, "background_catalog", return_value=rows):
            self.app.handle("backgrounds.frame", {"id": original["id"], **point})
            digest = hashlib.sha256(b"original artwork").hexdigest()
            previous = "launcher.cached-" + digest[:24]
            moved = original["path"].rename(self.root / "previous.jpg")
            rows[previous] = original | {"id": previous, "path": moved}
            rows["local.picture"] = original | {"id": "local.picture", "path": moved}
            original["path"].write_bytes(b"next artwork")
            listing = self.app.handle("backgrounds.list", {})
            current, cached, local = listing["items"]
            self.assertEqual(current["focus"], current["defaultFocus"])
            self.assertEqual(cached["focus"], point)
            self.assertEqual(local["focus"], local["defaultFocus"])
            self.app.handle("backgrounds.frame", {"id": "local.picture", "x": 15, "y": 8})
            other = self.root / "another" / moved.name
            other.parent.mkdir()
            other.write_bytes(b"different artwork under the same relative name")
            rows["local.picture"]["path"] = other
            changed = self.app.handle("backgrounds.list", {})["items"][2]
            self.assertEqual(changed["focus"], changed["defaultFocus"])
            other.write_bytes(moved.read_bytes())
            self.assertEqual(self.app.handle("backgrounds.list", {})["items"][2]["focus"], {"x": 15, "y": 8})
            self.app.handle("backgrounds.frame", {"id": previous, "reset": True})
            self.assertEqual(set(self.app.store.export()["backgroundFrames"]), {"local.picture"})

    def test_refresh_recognizes_artwork_replaced_with_its_original_size_and_timestamp(self):
        row = self.rows["launcher.current"]
        path = row["path"]
        path.write_bytes(b"first scene")
        info = path.stat()
        with (patch.object(self.app, "installation", return_value={}),
              patch("launcher_art.artwork", return_value=[row])):
            self.app.handle("backgrounds.frame", {"id": row["id"], "x": 4, "y": 93})
            path.write_bytes(b"other scene")
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
            refreshed = self.app.handle("backgrounds.list", {"refresh": True})["items"][0]
            self.assertEqual(refreshed["focus"], refreshed["defaultFocus"])
            path.write_bytes(b"first scene")
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
            self.assertEqual(self.app.handle("backgrounds.list", {"refresh": True})["items"][0]["focus"],
                             {"x": 4, "y": 93})
            with patch("backgrounds._read_local_digest", side_effect=AssertionError("repeat hash")):
                self.assertEqual(self.app.handle("backgrounds.list", {})["items"][0]["focus"], {"x": 4, "y": 93})
            path.write_bytes(b"other scene")
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
            saved = self.app.handle("backgrounds.frame", {"id": row["id"], "x": 80, "y": 7})
            self.assertEqual(saved["items"][0]["focus"], {"x": 80, "y": 7})
            expected = {hashlib.sha256(b"first scene").hexdigest(): {"x": 4, "y": 93},
                        hashlib.sha256(b"other scene").hexdigest(): {"x": 80, "y": 7}}
            self.assertEqual(self.app.store.export()["backgroundFrames"][row["id"]], expected)

    def test_parallel_windows_merge_frame_updates_to_different_images(self):
        rows = {r["id"]: r for r in website_art.artwork({}, self.root)}
        expected = {"web.home-kv": {"x": 100, "y": 0}, "web.abby": {"x": 0, "y": 100}}
        other = Application(self.root)
        ready = threading.Barrier(2)

        def save(app, identifier):
            ready.wait(timeout=5)
            return app.handle("backgrounds.frame", {"id": identifier, **expected[identifier]})

        with (patch.object(self.app, "background_catalog", return_value=rows),
              patch.object(other, "background_catalog", return_value=rows), ThreadPoolExecutor(2) as workers):
            writes = {identifier: workers.submit(save, app, identifier)
                      for app, identifier in zip((self.app, other), expected)}
            for identifier, write in writes.items():
                item = next(r for r in write.result(timeout=5)["items"] if r["id"] == identifier)
                self.assertEqual(item["focus"], expected[identifier])
            listing = self.app.handle("backgrounds.list", {})
            self.assertEqual({r["id"]: r["focus"] for r in listing["items"] if r["id"] in expected}, expected)

    def test_gallery_reads_all_frame_overrides_in_one_query(self):
        rows = {row["id"]: row for row in website_art.artwork({}, self.root)}
        first = next(iter(rows.values()))
        connect = self.app.store.connect
        statements = []

        def traced_connect():
            db = connect()
            db.set_trace_callback(statements.append)
            return db

        with (patch.object(self.app, "background_catalog", return_value=rows),
              patch.object(self.app.store, "connect", side_effect=traced_connect)):
            self.app.handle("backgrounds.frame", {"id": first["id"], "x": 28, "y": 63})
            statements.clear()
            self.app.handle("backgrounds.list", {})
            initial = list(statements)
            for offset in range(100):
                identifier = f"web.picture-{offset}"
                rows[identifier] = first | {"id": identifier}
            statements.clear()
            listing = self.app.handle("backgrounds.list", {})
            self.assertEqual(len(listing["items"]), len(rows))
            self.assertEqual(statements, initial)
            self.assertEqual(sum("FROM background_frames" in sql for sql in statements), 1)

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

    def test_uncached_website_list_and_selection_never_fetch_originals(self):
        rows = {r["id"]: r for r in website_art.artwork({}, self.root)}
        library = self.app.backgrounds
        with (patch.object(self.app, "background_catalog", return_value=rows),
              patch("socket.socket.connect", side_effect=AssertionError("network access")),
              patch("backgrounds.download", side_effect=AssertionError("original download")),
              patch("thumbnails._render", side_effect=AssertionError("eager thumbnail"))):
            listing = self.app.handle("backgrounds.list", {})
            for item in listing["items"]:
                identifier = item["id"]
                self.assertFalse(item["cached"])
                self.assertEqual(item["bytes"], rows[identifier]["size"])
                if item["kind"] == "image":
                    row = rows[identifier]
                    self.assertIn(f"{row['width']} × {row['height']}", item["description"])
                self.assertNotIn("previewUrl", item)
                selected = self.app.handle("backgrounds.select", {"id": identifier})
                self.assertEqual(selected["items"], listing["items"])
                framed = self.app.handle("backgrounds.frame", {"id": identifier, "x": 35, "y": 72})
                self.assertEqual(next(i["focus"] for i in framed["items"] if i["id"] == identifier), {"x": 35, "y": 72})
                self.assertEqual(self.app.handle("backgrounds.frame", {"id": identifier, "reset": True}), selected)
                with self.assertRaises(FileNotFoundError):
                    library.preview(rows, identifier)
            self.assertFalse((library.directory / "website").exists())
            self.assertFalse((library.directory / "previews").exists())

    def test_pending_explicit_download_does_not_block_or_fetch_during_selection(self):
        poster = next(r for r in website_art.artwork({}, self.root) if r["id"] == "web.home-kv")
        rows = {poster["id"]: poster}
        payload = {"id": poster["id"]}
        started, release = threading.Event(), threading.Event()

        def wait_for_network(*args, **kwargs):
            started.set()
            release.wait(15)
            raise OSError("offline")

        def browse():
            selected = self.app.handle("backgrounds.select", payload)
            self.assertNotIn("previewUrl", selected["items"][0])
            self.assertFalse(selected["items"][0]["cached"])
            with self.assertRaises(FileNotFoundError):
                self.app.backgrounds.preview(rows, poster["id"])

        opener = Mock()
        opener.open.side_effect = wait_for_network
        with (patch.object(self.app, "background_catalog", return_value=rows),
              patch("urllib.request.build_opener", return_value=opener), ThreadPoolExecutor(2) as workers):
            fetching = workers.submit(self.app.handle, "backgrounds.cache", payload)
            try:
                self.assertTrue(started.wait(3))
                workers.submit(browse).result(timeout=3)
                self.assertFalse(fetching.done())
            finally:
                release.set()
            with self.assertRaises(FileNotFoundError):
                fetching.result(timeout=3)
            opener.open.assert_called_once()

    @unittest.skipIf(thumbnails.Image is None, "requires Pillow")
    def test_http_preview_serves_only_the_static_thumbnail(self):
        original = self.rows["launcher.current"]["path"]
        thumbnails.Image.new("RGB", (1920, 1080), "#baddad").save(original)
        rows = self.rows | {r["id"]: r for r in website_art.artwork({}, self.root)}
        with (patch.object(self.app, "background_catalog", return_value=rows),
              patch.object(self.app.backgrounds, "media", side_effect=AssertionError("original media")),
              patch("backgrounds.download", side_effect=AssertionError("original download")),
              LocalServer(self.app, self.root) as server):
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            try:
                item = self.app.handle("backgrounds.select", {"id": "game.scene"})["items"][1]
                url = server.url + item["previewUrl"]
                with opener.open(url) as response:
                    body = response.read()
                    self.assertEqual(response.headers["Content-Type"], "image/webp")
                with thumbnails.Image.open(io.BytesIO(body)) as decoded:
                    self.assertEqual(decoded.size, (400, 225))
                self.assertLess(len(body), original.stat().st_size)
                with opener.open(urllib.request.Request(url, method="HEAD")) as response:
                    self.assertEqual((int(response.headers["Content-Length"]), response.read()), (len(body), b""))
                for identifier in ("game.scene", "web.home-kv", "missing"):
                    with self.assertRaises(urllib.error.HTTPError) as failure:
                        opener.open(server.url + "/api/media/preview/" + identifier)
                    self.assertEqual(failure.exception.code, 404)
                    failure.exception.close()
            finally:
                server.shutdown()
                worker.join()

    @unittest.skipIf(thumbnails.Image is None, "requires Pillow")
    def test_verified_website_poster_and_video_metadata_work_offline(self):
        artwork = website_art.artwork({}, self.root)
        poster = next(r for r in artwork if r["id"] == "web.home-kv")
        clip = next(r for r in artwork if r["id"] == "web.home-kv-loop")
        encoded = io.BytesIO()
        thumbnails.Image.new("RGB", (1920, 1080), "#30486a").save(encoded, "JPEG")
        jpeg = encoded.getvalue()
        poster = poster | {"size": len(jpeg), "sha256": hashlib.sha256(jpeg).hexdigest(), "description": "测试海报"}
        clip = clip | {"size": len(self.data), "sha256": hashlib.sha256(self.data).hexdigest()}
        rows = {r["id"]: r for r in (clip, poster)}  # The poster follows its video in the catalog.
        cache = self.root / "website"
        cache.mkdir()
        for row, data, suffix in ((clip, self.data, ".mp4"), (poster, jpeg, ".jpg")):
            target = cache / (hashlib.sha256(row["url"].encode()).hexdigest()[:24] + suffix)
            target.write_bytes(data)
        library = BackgroundLibrary(self.root)
        with (patch("socket.socket.connect", side_effect=AssertionError("network access")),
              patch("backgrounds.download", side_effect=AssertionError("original download"))):
            video, image = library.describe(rows, "auto")["items"]
            self.assertTrue(video["cached"] and image["cached"])
            self.assertEqual((video["bytes"], image["bytes"], image["description"]),
                             (len(self.data), len(jpeg), poster["description"]))
            self.assertEqual(video["previewUrl"], image["previewUrl"])
            self.assertEqual(image["previewUrl"], "/api/media/preview/web.home-kv?v=" + poster["sha256"])
            path, mime = library.preview(rows, poster["id"])
            with thumbnails.Image.open(path) as result:
                self.assertEqual((result.size, result.format, mime), ((400, 225), "WEBP", "image/webp"))
                self.assertAlmostEqual(result.getpixel((200, 100))[2], 106, delta=5)
            with self.assertRaises(FileNotFoundError):
                library.preview(rows, clip["id"])
            self.assertEqual(BackgroundLibrary(self.root).preview(rows, poster["id"]), (path, mime))
            with target.open("r+b") as changed:  # Same header and length, wrong digest.
                changed.seek(-3, 2)
                octet = changed.read(1)[0]
                changed.seek(-1, 1)
                changed.write(bytes([octet ^ 1]))
            video, image = library.describe(rows, "auto")["items"]
            self.assertTrue(video["cached"])
            self.assertFalse(image["cached"])
            for item in (video, image):
                self.assertNotIn("previewUrl", item)
            with self.assertRaises(FileNotFoundError):
                library.preview(rows, poster["id"])  # Even if its previous thumbnail still exists.

    @unittest.skipIf(thumbnails.Image is None, "requires Pillow")
    def test_local_preview_is_shared_atomically_and_tracks_revision(self):
        library = self.app.backgrounds
        image_id = "launcher.current"
        original = self.rows[image_id]["path"]
        rows = list(self.rows.values())
        thumbnails.Image.new("RGB", (1920, 1080), "#773311").save(original)
        with (patch("launcher_art.artwork", return_value=rows), patch("game_art.artwork", return_value=[]),
              patch("website_art.artwork", return_value=[]), patch("extracted_art.artwork", return_value=[]),
              patch("backgrounds.download", side_effect=AssertionError("original download"))):
            catalog = library.catalog({})
            image, video = library.describe(catalog, "auto")["items"]
            self.assertEqual(image["bytes"], original.stat().st_size)
            self.assertEqual(video["previewUrl"], image["previewUrl"])
            self.assertEqual(image["previewUrl"], f"/api/media/preview/{image_id}?v={image['revision']}")
            self.assertFalse((library.directory / "previews").exists())
            with patch("thumbnails._render", wraps=thumbnails._render) as render, ThreadPoolExecutor(8) as pool:
                results = list(pool.map(lambda i: library.preview(catalog, image_id), range(16)))
            self.assertEqual(len(set(results)), 1)
            self.assertEqual(render.call_count, 1)
            path, mime = results[0]
            stamp = path.stat().st_mtime_ns
            with patch("thumbnails._render", side_effect=AssertionError("re-encoded unchanged preview")):
                self.assertEqual(BackgroundLibrary(library.directory).preview(catalog, image_id), (path, mime))
                self.assertEqual(path.stat().st_mtime_ns, stamp)
            path.write_bytes(b"incomplete thumbnail")
            self.assertEqual(library.preview(catalog, image_id), (path, mime))
            with thumbnails.Image.open(path) as decoded:
                self.assertEqual(decoded.size, (400, 225))
            thumbnails.Image.new("RGB", (1440, 900), "#222266").save(original)
            with self.assertRaises(FileNotFoundError):
                library.preview(catalog, image_id)
            updated = library.catalog({}, refresh=True)
            self.assertNotEqual(library.describe(updated, "auto")["items"][0]["previewUrl"], image["previewUrl"])
            fresh, _ = library.preview(updated, image_id)
            self.assertNotEqual(fresh, path)
            with thumbnails.Image.open(fresh) as decoded:
                self.assertEqual(decoded.size, (384, 240))
            self.assertEqual(list(library.directory.rglob("*.tmp")), [])
            original.unlink()
            self.assertNotIn("previewUrl", library.describe(updated, "auto")["items"][0])
            for invalid in (image_id, "game.scene", "../poster.jpg", str(original)):
                with self.assertRaises(FileNotFoundError):
                    library.preview(updated, invalid)

    @unittest.skipIf(thumbnails.Image is None, "requires Pillow")
    def test_exif_rotation_and_pixel_limits(self):
        library = self.app.backgrounds
        image_id = "launcher.current"
        original = self.rows[image_id]["path"]
        orientation = thumbnails.Image.Exif()
        orientation[274] = 6
        thumbnails.Image.new("RGB", (1600, 1000)).save(original, exif=orientation)
        with patch("thumbnails.MAX_PIXELS", 1_000_000), patch.object(thumbnails.Image.Image, "thumbnail") as resize:
            with self.assertRaises(FileNotFoundError):
                library.preview(self.rows, image_id)
            resize.assert_not_called()
        path, _ = library.preview(self.rows, image_id)
        with thumbnails.Image.open(path) as result:
            self.assertEqual(result.size, (150, 240))
        original.write_bytes(b"not an image")
        with self.assertRaises(FileNotFoundError):
            library.preview(self.rows, image_id)
        self.assertEqual(list(library.directory.rglob("*.tmp")), [])

    def test_source_checkout_runs_without_pillow(self):
        self.rows["launcher.current"]["path"].write_bytes(b"local source")
        with patch("thumbnails.Image", None):
            items = self.app.backgrounds.describe(self.rows, "game.scene")["items"]
            self.assertTrue(all("previewUrl" not in item for item in items))
            self.assertEqual(items[0]["bytes"], len(b"local source"))
            with self.assertRaisesRegex(FileNotFoundError, "Pillow"):
                self.app.backgrounds.preview(self.rows, "launcher.current")
