"""Regression tests for temporary storage, gallery previews and HTTP/1.1 reuse."""

import http.client
import io
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from PIL import Image

from application import Application
import game
import launcher
from local_server import LocalServer
import native
import thumbnails


class StartupTests(unittest.TestCase):
    def test_offline_is_per_launch_and_allows_local_maintenance(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Application(folder, offline=True)
            rows = {"web.test": {"url": "https://example.invalid/test"}, "local": {"path": "photo.png"}}
            with (patch.object(app, "installation", return_value={}),
                  patch.object(app.backgrounds, "catalog", return_value=rows),
                  patch("news.get_news") as news, patch.object(app.updates, "handle") as updates):
                self.assertTrue(app.state()["offline"])
                self.assertEqual(app.handle("news", {"refresh": True})["items"], [])
                news.assert_not_called()
                self.assertEqual(list(app.background_catalog()), ["local"])
                with self.assertRaises(FileNotFoundError):
                    app.background_file("web.test")
                for action in ("check", "start", "install"):
                    with self.assertRaisesRegex(ValueError, "离线模式"):
                        app.handle("updates." + action, {})
                updates.assert_not_called()
                for action in ("status", "recover", "clear"):
                    app.handle("updates." + action, {})
                    updates.assert_called_with(action, {})
            self.assertFalse(Application(folder).offline)

    def test_export_failure_preserves_original_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "备份.json"
            dest.write_bytes(b"old")
            with patch.object(native, "_dialog", return_value=str(dest)):
                with patch("atomic_io.os.replace", side_effect=PermissionError), self.assertRaises(PermissionError):
                    native.export_file(dest.name, "new")
                self.assertEqual(dest.read_bytes(), b"old")
                self.assertEqual(list(dest.parent.iterdir()), [dest])
                with patch("atomic_io.os.open", side_effect=PermissionError) as denied, self.assertRaises(PermissionError):
                    native.export_file(dest.name, "new")
                self.assertEqual(denied.call_count, 1)
                self.assertTrue(native.export_file(dest.name, "new"))
                self.assertEqual(dest.read_bytes(), b"new")

    def test_directory_denied_once_falls_back_for_this_process_only(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            rejected = root / "existing"
            rejected.mkdir()
            mkdir = Path.mkdir
            calls = []

            def denied(path, *args, **kw):
                if path.parent == rejected:
                    calls.append(path)
                    raise PermissionError("unwritable")
                return mkdir(path, *args, **kw)

            with (patch.object(Path, "mkdir", denied), patch.object(launcher.sys, "platform", "win32"),
                  patch.dict(os.environ, TMP=str(rejected), TEMP=str(rejected)), patch.object(tempfile, "tempdir", None)):
                launcher.prepare_temp(root)
                self.assertEqual(len(calls), 1)
                self.assertEqual(os.environ["TMP"], str(root / "Temp"))
                self.assertEqual(os.environ["TEMP"], tempfile.gettempdir())
                self.assertEqual(list((root / "Temp").iterdir()), [])

    def test_healthy_temp_path_stays_in_use(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            with (patch.object(launcher.sys, "platform", "win32"), patch.dict(os.environ, TMP=str(root), TEMP=str(root))):
                launcher.prepare_temp(root)
                self.assertEqual(os.environ["TEMP"], str(root))
                self.assertEqual(list(root.iterdir()), [])

    def test_native_dialog_result_and_cancellation(self):
        with (patch.object(native.sys, "platform", "win32"), patch.object(native.sys, "frozen", True, create=True),
              patch.object(native.subprocess, "run") as run):
            run.return_value.returncode = 0
            run.return_value.stdout = "文件夹 含空格"
            self.assertEqual(native.pick_folder(None, "选择游戏"), "文件夹 含空格")
            self.assertEqual(run.call_args.args[0][1:3], ["--folder", "选择游戏"])
            run.return_value.stdout = ""
            self.assertFalse(native.export_file("备份.json", "{}"))
            self.assertEqual(run.call_args.args[0][1], "--save")
            run.return_value.returncode = 2
            with self.assertRaises(OSError):
                native.pick_folder(None, "选择游戏")


class GalleryTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.app = Application(self.root / "data")
        self.app.store.update_settings({"screenshotDir": str(self.root)})
        self.server = LocalServer(self.app, Path(__file__).resolve().parents[1] / "web")
        worker = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(worker.join, 4)
        self.addCleanup(self.server.shutdown)
        self.conn = http.client.HTTPConnection(*self.server.server_address, timeout=5)
        self.addCleanup(self.conn.close)

    def get(self, path, status=200, method="GET"):
        self.conn.request(method, path)
        with self.conn.getresponse() as response:
            self.assertEqual(response.status, status)
            return response.read()

    def test_offline_does_not_reactivate_online_instance_or_load_remote_images(self):
        port_file = self.root / "instance.port"
        port_file.write_text(str(self.server.server_port), encoding="ascii")
        with self.assertRaisesRegex(RuntimeError, "离线模式"):
            launcher.existing_url(port_file, offline=True)
        self.app.offline = True
        self.assertEqual(launcher.existing_url(port_file, offline=True), self.server.url)
        self.conn.request("GET", "/")
        with self.conn.getresponse() as response:
            self.assertEqual(response.status, 200)
            self.assertNotIn("https:", response.getheader("Content-Security-Policy"))
            response.read()

    def test_gallery_preview_reuses_only_matching_original(self):
        path = self.root / "shot.png"
        Image.effect_noise((1024, 768), 80).save(path)
        original = path.read_bytes()
        self.assertGreater(len(original), 96 * 1024)
        shot, = self.app.handle("screenshots", {})
        url = "/api/media/thumb/" + shot["id"]
        with patch.object(thumbnails, "_render", wraps=thumbnails._render) as render:
            preview = self.get(url)
            sock = self.conn.sock
            self.assertIsNotNone(sock)
            self.assertEqual(self.get(url, method="HEAD"), b"")
            self.assertEqual(self.get(url), preview)
            self.assertIs(sock, self.conn.sock)
            self.assertEqual(render.call_count, 1)
        self.assertLess(len(preview), len(original))
        with Image.open(io.BytesIO(preview)) as image:
            self.assertEqual(image.format, "WEBP")
            self.assertLessEqual(image.width, thumbnails.SIZE[0])
        self.assertEqual(self.get("/api/media/shot/" + shot["id"]), original)
        path.write_bytes(b"changed")
        self.get(url, 404)
        self.assertIn(b"promilia-prelude", self.get("/health"))

    def test_missing_decoder_keeps_original_and_changing_paths_invalidates_discovery(self):
        path = self.root / "scene.png"
        Image.effect_noise((1024, 768), 80).save(path)
        shot, = self.app.handle("screenshots", {})
        with patch.object(thumbnails, "Image", None):
            self.assertEqual(self.get("/api/media/thumb/" + shot["id"]), path.read_bytes())
        with patch.object(game, "discover", side_effect=lambda s: dict(s)) as discover:
            for directory in (self.root, self.root, self.root / "another"):
                settings = {"screenshotDir": str(directory)}
                self.assertEqual(self.app.installation(settings), settings)
            self.assertEqual(discover.call_count, 2)

    def test_ambiguous_body_lengths_close_the_connection(self):
        self.conn.putrequest("POST", "/api")
        self.conn.putheader("Content-Length", "0")
        self.conn.putheader("Content-Length", "4")
        self.conn.endheaders()
        with self.conn.getresponse() as response:
            self.assertEqual(response.status, 400)
            self.assertTrue(response.will_close)
            response.read()
        self.assertIn(b"promilia-prelude", self.get("/health"))
