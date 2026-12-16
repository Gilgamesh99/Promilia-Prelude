"""Integration boundaries for backups, playtime and the localhost window."""

import copy
import http.client
import json
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import Mock, patch

import native
import website_art
from application import Application
from desktop_store import DesktopStore
from local_server import LocalServer


class DesktopTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.app = Application(self.root)

    def test_backup_captures_settings_and_time_and_restores_atomically(self):
        store = self.app.store
        store.update_settings({"screenshotDir": str(self.root)})
        session = store.start_session({"id": "example", "name": "旅人"})
        store.tick_session(session, finished=True)
        archive = store.export()
        store.update_settings({"screenshotDir": ""})
        store.restore(archive)
        self.assertEqual(store.settings()["screenshotDir"], str(self.root))
        self.assertEqual(store.sessions()[0]["account"], "旅人")
        self.assertEqual(store.export()["records"], archive["records"])
        bad = copy.deepcopy(archive)
        bad["settings"]["screenshotDir"] = ""
        bad["sessions"][0]["end"] = "broken"
        with self.assertRaises(ValueError):
            store.restore(bad)
        self.assertEqual(store.settings(), archive["settings"])
        self.assertEqual(store.sessions(), archive["sessions"])
        def reject_after_write(db, records):
            db.execute("DELETE FROM desktop_settings")
            raise ValueError("invalid record")
        with patch("records.restore_archive", side_effect=reject_after_write), self.assertRaises(ValueError):
            store.restore(archive)
        self.assertEqual(store.settings(), archive["settings"])

    def test_appearance_partial_update_reopen_and_archive_compatibility(self):
        initial = {"theme": "light", "rail": "compact", "material": "glass"}
        self.assertEqual(self.app.store.appearance(), initial)
        self.app.handle("appearance.set", {"theme": "system"})
        self.app.handle("appearance.set", {"rail": "expanded"})
        chosen = self.app.handle("appearance.set", {"material": "solid"})
        self.assertEqual(chosen, {"theme": "system", "rail": "expanded", "material": "solid"})
        self.assertEqual(DesktopStore(self.root).appearance(), chosen)
        archive = self.app.handle("backup.export", {})
        self.assertEqual(archive["appearance"], chosen)
        for change in ({"theme": "invalid", "rail": "expanded"}, {"rail": []}, {"folder": "somewhere"},
                       {"theme": "dark", "material": "acrylic"}, {"material": None}, {"material": {}}):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    self.app.handle("appearance.set", change)
                with self.assertRaises(ValueError):
                    self.app.handle("backup.import", {"backup": archive | {"appearance": change}})
                self.assertEqual(self.app.store.appearance(), chosen)
        legacy = dict(archive)
        del legacy["appearance"]
        self.app.handle("backup.import", {"backup": legacy})
        self.assertEqual(self.app.store.appearance(), initial)
        self.app.handle("backup.import", {"backup": archive})
        self.assertEqual(self.app.store.appearance(), chosen)

    def test_missing_theme_and_explicit_backup_preferences(self):
        for theme in (None, "dark", "light", "system"):
            with self.subTest(theme=theme):
                directory = self.root / (theme or "unselected")
                directory.mkdir()
                # A missing theme row and an explicit value in a backup are distinct.
                with closing(sqlite3.connect(directory / "prelude.sqlite3")) as db, db:
                    db.execute("CREATE TABLE desktop_settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
                    db.execute("INSERT INTO desktop_settings VALUES ('rail', 'compact')")
                    if theme is not None:
                        db.execute("INSERT INTO desktop_settings VALUES ('theme', ?)", (theme,))
                upgraded = Application(directory)
                expected = {"theme": theme or "light", "rail": "compact", "material": "glass"}
                self.assertEqual(upgraded.store.appearance(), expected)
                archive = upgraded.store.export() | {"appearance": {"theme": theme or "dark", "rail": "compact"}}
                upgraded.handle("appearance.set", {"material": "solid"})
                upgraded.handle("backup.import", {"backup": archive})
                self.assertEqual(DesktopStore(directory).appearance(), expected | {"theme": theme or "dark"})

    def test_concurrent_appearance_updates_preserve_each_field(self):
        changes = ({"theme": "dark"}, {"rail": "expanded"}, {"material": "solid"})
        ready = threading.Barrier(len(changes))

        def save(change):
            ready.wait(timeout=5)
            return self.app.handle("appearance.set", change)

        with ThreadPoolExecutor(max_workers=len(changes)) as pool:
            for change, saved in zip(changes, pool.map(save, changes)):
                key, value = next(iter(change.items()))
                self.assertEqual(saved[key], value)
        self.assertEqual(DesktopStore(self.root).appearance(), {"theme": "dark", "rail": "expanded", "material": "solid"})

    def test_frame_backup_is_portable_and_rolls_back_all_sections_on_bad_coordinates(self):
        row = next(r for r in website_art.artwork({}, self.root) if r["id"] == "web.abby")
        rows = {row["id"]: row}
        point = {"x": 17, "y": 92}
        archive_frames = {row["id"]: {row["sha256"]: point}}
        self.app.handle("accounts.create", {"name": "旅人甲", "id": "first"})
        with patch.object(self.app, "background_catalog", return_value=rows):
            self.app.handle("backgrounds.frame", {"id": row["id"], **point})
            self.app.handle("accounts.create", {"name": "旅人乙", "id": "second"})
            self.app.handle("accounts.switch", {"id": "second"})
            self.assertEqual(self.app.handle("backgrounds.list", {})["items"][0]["focus"], point)
        archive = self.app.handle("backup.export", {})
        self.assertEqual(archive["backgroundFrames"], archive_frames)
        reopened = Application(self.root)
        with patch.object(reopened, "background_catalog", return_value=rows):
            self.assertEqual(reopened.handle("backgrounds.list", {})["items"][0]["focus"], point)
        other = Application(self.root / "independent")
        with patch.object(other, "background_catalog", return_value=rows):
            initial = other.handle("backgrounds.list", {})["items"][0]
            self.assertEqual(initial["focus"], initial["defaultFocus"])
            other.handle("backup.import", {"backup": archive})
            self.assertEqual(other.handle("backgrounds.list", {})["items"][0]["focus"], point)
            other.handle("backgrounds.frame", {"id": row["id"], "x": 51, "y": 48})
        other.store.update_settings({"screenshotDir": str(self.root)})
        other.store.set_background(row["id"])
        other.handle("accounts.create", {"name": "现有档案", "id": "current"})
        session = other.store.start_session({"name": "当前会话", "id": "current"})
        other.store.tick_session(session, finished=True)
        before = other.store.export()
        malformed = [None, [], {"auto": archive_frames[row["id"]]}, {"../outside": archive_frames[row["id"]]},
                     {"web.bad": {}}, {"web.bad": {"bad digest": point}}]
        for bad_point in ({"x": 0}, {"x": 0, "y": True}, {"x": 0, "y": 101}, {"x": 0, "y": 1.0},
                          {"x": 0, "y": 1, "extra": 1}):
            # A valid row is imported before the bad one, after replacement of account data has begun.
            malformed.append(archive_frames | {"web.bad": {"a" * 64: bad_point}})
        for groups in malformed:
            with self.subTest(groups=groups), self.assertRaises(ValueError):
                other.handle("backup.import", {"backup": archive | {"backgroundFrames": groups}})
            after = other.store.export()
            self.assertEqual(after | {"exportedAt": before["exportedAt"]}, before)

    def test_databases_and_backups_without_frame_overrides(self):
        store = self.app.store
        self.app.handle("accounts.create", {"name": "旧档案", "id": "older"})
        store.set_background("web.abby")
        store.set_appearance({"theme": "light", "rail": "compact"})
        store.update_settings({"screenshotDir": str(self.root)})
        legacy = store.export()
        del legacy["backgroundFrames"]
        with store.transaction(write=True) as db:
            db.execute("DROP TABLE background_frames")  # Simulate a workspace without the optional table.
        upgraded = Application(self.root)
        exported = upgraded.store.export()
        self.assertEqual(exported, legacy | {"backgroundFrames": {}, "exportedAt": exported["exportedAt"]})
        row = next(r for r in website_art.artwork({}, self.root) if r["id"] == "web.abby")
        with patch.object(upgraded, "background_catalog", return_value={row["id"]: row}):
            upgraded.handle("backgrounds.frame", {"id": row["id"], "x": 100, "y": 0})
            upgraded.handle("backup.import", {"backup": legacy})
            item = upgraded.handle("backgrounds.list", {})["items"][0]
            self.assertEqual(item["focus"], item["defaultFocus"])
            self.assertEqual(upgraded.store.export()["backgroundFrames"], {})

    def test_explicit_cache_keeps_selection_and_accepts_only_catalog_website_images(self):
        rows = {"web.paint": {"kind": "image", "url": "https://example.com/paint.jpg"},
                "web.clip": {"kind": "video", "url": "https://example.com/clip.mp4"},
                "local.paint": {"kind": "image", "path": self.root / "paint.png"}}
        with patch.object(self.app, "background_catalog", return_value=rows), patch.object(self.app.backgrounds, "media") as fetch:
            self.assertEqual(self.app.handle("backgrounds.cache", {"id": "web.paint"}), {"id": "web.paint"})
            for identifier in ("web.clip", "local.paint", "unknown", []):
                with self.assertRaises(ValueError):
                    self.app.handle("backgrounds.cache", {"id": identifier})
        fetch.assert_called_once_with(rows, "web.paint")
        self.assertEqual(self.app.store.background(), "auto")

    def test_installation_check_identifies_missing_components(self):
        for name in ("AzurPromilia.exe", "UnityPlayer.dll", "GameAssembly.dll"):
            (self.root / name).touch()
        with patch.object(self.app, "installation", return_value={"gameDir": str(self.root)}):
            report = self.app.handle("installation.check", {})
            self.assertFalse(report["coreReady"])
            data = self.root / "AzurPromilia_Data"
            (data / "StreamingAssets").mkdir(parents=True)
            report = self.app.handle("installation.check", {})
            self.assertTrue(report["coreReady"])
            cache = next(row for row in report["items"] if row["path"] == str(data / ".res"))
            self.assertFalse(cache["available"])
            self.assertFalse(cache["required"])
            (data / ".res").mkdir()
            refreshed = self.app.handle("installation.check", {})
            self.assertTrue(next(row["available"] for row in refreshed["items"] if row["path"] == cache["path"]))

    def test_data_folder_does_not_depend_on_game_discovery(self):
        with patch.object(self.app, "installation") as locate, patch("native.open_folder") as show:
            self.assertEqual(self.app.handle("folder.open", {"target": "data"}), {})
            show.assert_called_once_with(self.app.data_dir)
            for target in ("unknown", str(self.root), ["data"], None):
                with self.assertRaises(ValueError):
                    self.app.handle("folder.open", {"target": target})
            locate.assert_not_called()
            show.assert_called_once()
            locate.return_value = {"gameDir": "game", "launcherDir": "launcher", "screenshotDir": "shots"}
            for target, value in (("game", "game"), ("launcher", "launcher"), ("screenshots", "shots")):
                self.app.handle("folder.open", {"target": target})
                show.assert_called_with(value)

    def test_windows_folder_activation_and_image_selection(self):
        host = self.root / "window.exe"
        host.touch()
        photo = self.root / "旅行 纪念.png"
        photo.touch()
        with (patch("native.sys.platform", "win32"), patch("native.window_host", return_value=host),
              patch("native.subprocess.run") as run, patch("game.media_path", return_value=photo)):
            run.return_value.returncode = 0
            self.app.handle("folder.open", {"target": "data"})
            self.assertEqual(run.call_args.args[0], [str(host), "--open-folder", str(self.root.resolve())])
            self.assertGreater(run.call_args.kwargs["timeout"], 0)
            for code, selected in ((0, True), (3, False)):
                run.return_value.returncode = code
                self.assertEqual(self.app.handle("shot.reveal", {"id": "photo"}), {"selected": selected})
                self.assertEqual(run.call_args.args[0], [str(host), "--select-file", str(photo.resolve())])
            with self.assertRaises(OSError):
                native.open_folder(self.root)
            run.return_value.returncode = 2
            with self.assertRaisesRegex(OSError, "文件资源管理器"):
                native.open_folder(self.root)
            run.side_effect = subprocess.TimeoutExpired("host", 10)
            with self.assertRaisesRegex(OSError, "未响应"):
                native.open_folder(self.root)
            with self.assertRaisesRegex(ValueError, "尚未找到"):
                native.open_folder(self.root / "missing")

    def test_shot_export_preserves_bytes_and_handles_cancel(self):
        shot = self.root / "photo.png"
        copy = self.root / "原图.png"
        shot.write_bytes(b"picture bytes")
        with patch("game.media_path", return_value=shot), patch("native._dialog", return_value=str(copy)):
            self.assertTrue(self.app.handle("shot.export", {"id": "photo"})["saved"])
        self.assertEqual(copy.read_bytes(), shot.read_bytes())
        with patch("game.media_path", return_value=shot), patch("native._dialog", return_value=""):
            self.assertFalse(self.app.handle("shot.export", {"id": "photo"})["saved"])
        with patch("game.media_path", return_value=None), self.assertRaises(ValueError):
            self.app.handle("shot.reveal", {"id": "missing"})

    def test_reopen_interrupted_session(self):
        self.app.store.start_session({})
        recovered = DesktopStore(self.root)
        row = recovered.sessions()[0]
        self.assertIsNotNone(row["end"])
        self.assertLessEqual(row["duration"], 2)

    def test_duplicate_launch_and_restore_while_game_running(self):
        finish = threading.Event()
        class Process:
            def wait(self, timeout):
                if not finish.wait(timeout):
                    raise subprocess.TimeoutExpired("game", timeout)
                return 0
        with patch("game.launch", return_value=Process()) as launch:
            try:
                self.app.handle("launch", {"target": "game"})
                self.assertTrue(self.app.running())
                with self.assertRaises(ValueError):
                    self.app.handle("launch", {"target": "game"})
                with self.assertRaises(ValueError):
                    self.app.handle("backup.import", {"backup": self.app.store.export()})
                self.assertEqual(launch.call_count, 1)
            finally:
                finish.set()
                deadline = time.monotonic() + 4
                while self.app.running() and time.monotonic() < deadline:
                    time.sleep(0.02)
        self.assertFalse(self.app.running())
        self.assertIsNotNone(self.app.store.sessions()[0]["end"])

    def test_started_game_remains_tracked_after_storage_failure(self):
        finished = threading.Event()
        class Child:
            def wait(self, timeout):
                finished.wait(timeout)
        with patch("game.launch", return_value=Child()), patch.object(self.app.store, "start_session", side_effect=OSError("disk full")):
            try:
                with self.assertLogs(level="ERROR"):
                    result = self.app.launch("game")
                self.assertIn("游戏已启动", result["message"])
                self.assertTrue(self.app.running())
                with self.assertRaises(ValueError):
                    self.app.launch("game")
            finally:
                finished.set()
        deadline = time.monotonic() + 4
        while self.app.running() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertFalse(self.app.running())
        self.assertEqual(self.app.store.sessions(), [])

    def test_double_launch_reuses_native_window_and_close_releases_it(self):
        from launcher import activate_existing

        closed = threading.Event()
        window = Mock(pid=123)
        window.poll.side_effect = lambda: 0 if closed.is_set() else None
        window.wait.side_effect = lambda: 0 if closed.wait(5) else 2
        web = Path(__file__).resolve().parents[1] / "web"
        with (LocalServer(self.app, web) as server,
              patch("native.app_window", return_value=window) as start,
              patch("native.focus_window") as focus, patch("native.browser_window") as fallback):
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                server.open_window()
                activate_existing(server.url)
                start.assert_called_once_with(server.url, self.root, "light")
                focus.assert_called_once_with(window.pid)
                closed.set()
                deadline = time.monotonic() + 3
                while server.desktop is not None and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertIsNone(server.desktop)
                self.assertTrue(server.had_window)
                fallback.assert_not_called()
            finally:
                closed.set()
                server.shutdown()
                worker.join(4)

    def test_native_window_starts_with_the_saved_theme(self):
        web = Path(__file__).resolve().parents[1] / "web"
        with (LocalServer(self.app, web) as server, patch("native.sys.platform", "win32"),
              patch.object(Path, "is_file", return_value=True), patch("native.subprocess.Popen", return_value=None) as start):
            for theme in ("dark", "system", "light"):
                self.app.handle("appearance.set", {"theme": theme})
                server.open_window()
                self.assertEqual(start.call_args.args[0][1:],
                                 [server.url + "/?window=desktop", str(self.root / "Window"), theme])
            native.app_window(server.url, self.root)
            self.assertEqual(start.call_args.args[0][-1], "light")

    def test_unavailable_native_runtime_falls_back_to_the_same_local_page(self):
        opened = threading.Event()
        failing = Mock()
        failing.wait.return_value = 2
        web = Path(__file__).resolve().parents[1] / "web"
        with (LocalServer(self.app, web) as server, patch("native.app_window", return_value=failing),
              patch("native.browser_window", side_effect=lambda url: opened.set()) as fallback,
              self.assertLogs(level="WARNING")):
            server.open_window()
            self.assertTrue(opened.wait(3))
            fallback.assert_called_once_with(server.url)
            self.assertIsNone(server.desktop)

    def test_parallel_window_bootstraps_can_queue_their_first_requests(self):
        web = Path(__file__).resolve().parents[1] / "web"
        with LocalServer(self.app, web) as server, ExitStack() as pending:
            for _ in range(16):
                pending.enter_context(socket.create_connection(server.server_address, timeout=2))

    def test_rejected_upload_can_arrive_after_response_headers(self):
        web = Path(__file__).resolve().parents[1] / "web"
        with LocalServer(self.app, web) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with socket.create_connection(server.server_address, timeout=3) as client:
                    client.sendall((f"POST /api HTTP/1.0\r\nHost: {server.authority}\r\n"
                                    "Content-Type: application/json\r\nContent-Length: 4\r\n\r\n").encode("ascii"))
                    with http.client.HTTPResponse(client) as response:
                        response.begin()
                        self.assertEqual(response.status, 403)
                        client.sendall(b"ab")
                        client.sendall(b"cd")
                        client.shutdown(socket.SHUT_WR)
                        self.assertFalse(json.load(response)["ok"])
            finally:
                server.shutdown()
                worker.join(4)

    def test_loopback_api_and_bootstrap(self):
        web = Path(__file__).resolve().parents[1] / "web"
        with LocalServer(self.app, web) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

            def api(action, payload):
                body = json.dumps({"action": action, "payload": payload}).encode()
                headers = {"Content-Type": "application/json", "X-Prelude-Key": server.key}
                request = urllib.request.Request(server.url + "/api", body, headers)
                with opener.open(request, timeout=4) as response:
                    return json.load(response)["data"]

            try:
                expected = {"theme": "light", "rail": "compact", "material": "glass"}
                routes = (("/", {}),
                          ("/?window=desktop", {"theme": "dark", "rail": "expanded", "material": "solid"}),
                          ("/index.html", {"theme": "system", "material": "glass"}))
                for route, change in routes:
                    expected.update(change)
                    if change:
                        self.assertEqual(api("appearance.set", change), expected)
                    with opener.open(server.url + route, timeout=4) as response:
                        page = response.read().decode()
                    root = page.split("<html", 1)[1].split(">", 1)[0]
                    self.assertIn(f'data-mode="{expected["theme"]}"', root)
                    self.assertIn(f'data-theme="{expected["theme"]}"', root)
                    self.assertIn(f'data-rail="{expected["rail"]}"', root)
                    self.assertIn(f'data-material="{expected["material"]}"', root)
                    self.assertNotIn("__PRELUDE_", page)
                self.assertLess(page.index("appearance.js"), page.index("style.css"))
                self.assertIn(server.key, page)
                self.assertIn("/lifecycle.js", page)
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    api("appearance.set", {"theme": "light", "material": False})
                with caught.exception as response:
                    self.assertEqual(response.code, 400)
                    self.assertFalse(json.load(response)["ok"])
                with patch.object(self.app, "installation", return_value={}):
                    state = api("state", {})
                self.assertEqual(state["appearance"], expected)
                self.assertEqual(state["version"], "0.0.1")
                request = urllib.request.Request(server.url + "/api", data=b'{"action":"accounts.list"}',
                    headers={"Content-Type": "application/json"})
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    opener.open(request, timeout=4)
                with caught.exception as response:
                    self.assertEqual(response.code, 403)
                request.add_header("X-Prelude-Key", server.key)
                with opener.open(request, timeout=4) as response:
                    self.assertTrue(json.load(response)["ok"])
                request.add_header("Origin", "https://example.org")
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    opener.open(request, timeout=4)
                with caught.exception as response:
                    self.assertEqual(response.code, 403)
            finally:
                server.shutdown()
                worker.join(4)
