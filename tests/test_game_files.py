"""Read-only launcher integration tests. Game processes are always replaced by mocks."""

import base64
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import game


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value.encode("utf-8") if isinstance(value, str) else value)
    return path


def png():
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\0\0\0\0")) + chunk(b"IEND", b""))


JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwg"
    "JC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIy"
    "MjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAAAA"
    "AAAAAAAAAAAAb/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFAEBAAAAAAAAAAAAAAAAAAAABf/EABQRAQAAAAAAAAAAAAAA"
    "AAAAAAD/2gAMAwEAAhEDEQA/AIYAoLf/2Q=="
)
WEBP = base64.b64decode("UklGRjQAAABXRUJQVlA4ICgAAACQAQCdASoBAAEAAUAmJYgCdLoAA5gA/vS+79H1wiyMv8b4gvakwAAA")


def make_pe(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32" / "where.exe", path)
        return path
    # Linux/macOS CI only reads these headers. Its OS loader is never called.
    dos = bytearray(64)
    dos[:2] = b"MZ"
    struct.pack_into("<I", dos, 60, len(dos))
    coff = struct.pack("<HHIIIHH", 0x8664, 1, 0, 0, 0, 240, 0x22)
    return put(path, dos + b"PE\0\0" + coff + struct.pack("<H", 0x20b) + bytes(238))


class GameFilesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.install = self.root / "Official Install"
        self.game = self.install / "AzurPromilia_Game"
        self.exe = make_pe(self.game / "AzurPromilia.exe")
        self.product = put(self.game / "AzurPromilia_Data" / "app.info", "manjuu\nAzurPromilia\n")
        put(self.game / "_index" / "version", '{"version":"1.0.0.30","versionName":"1.0.0"}')
        self.manifest = put(self.game / "_index" / "paths", '{"screenshot":[{"path":"{user}/Pictures/LSXY_PHOTO"}]}')
        self.launcher = self.make_launcher("1.0.2.2")
        self.cache = put(self.install / "AppData/data/cache.json", '{"bgName":"bg_17.png"}')
        self.art = put(self.install / "AppData/MediaCache/bg_17.png", png())
        self.profile = self.root / "Profile"
        self.gallery = self.profile / "Pictures" / "LSXY_PHOTO"
        self.mock_reg = patch.object(game, "_registrations", return_value=[(self.game, self.install, "1.0.2.2")])
        self.mock_common = patch.object(game, "_common_roots", return_value=[])
        self.mock_home = patch.object(Path, "home", return_value=self.profile)
        for active in (self.mock_reg, self.mock_common, self.mock_home):
            active.start()
            self.addCleanup(active.stop)

    def make_launcher(self, version):
        build = self.install / version
        put(build / "res/app_config.dat", b"config")
        put(build / "resources/app.asar", b"bundle")
        return make_pe(build / "launcher.exe")

    def test_registered_install_version_art_and_absent_album(self):
        self.make_launcher("1.10.0.0")
        state = game.discover({})
        self.assertEqual(Path(state["gameDir"]), self.game)
        self.assertEqual(Path(state["gameExe"]), self.exe)
        self.assertEqual(Path(state["launcherExe"]), self.launcher)
        self.assertEqual(Path(state["launcherDir"]), self.launcher.parent)
        self.assertEqual((state["version"], state["versionName"], state["launcherVersion"]), ("1.0.0.30", "1.0.0", "1.0.2.2"))
        self.assertTrue(state["artAvailable"])
        self.assertEqual(game.media_path({}, "hero"), self.art)
        self.assertEqual(state["screenshotDir"], "")
        self.assertEqual(Path(state["screenshotExpectedDir"]), self.gallery)
        self.assertIn("screenshotDir", state["issues"])
        self.assertEqual(game.screenshots({}), [])
        self.assertFalse(self.gallery.exists())

    def test_install_root_and_specific_build_overrides(self):
        latest = self.make_launcher("1.10.0.0")
        selected = game.discover({"gameDir": str(self.install), "launcherDir": str(latest.parent)})
        self.assertEqual(Path(selected["gameExe"]), self.exe)
        self.assertEqual(Path(selected["launcherExe"]), latest)
        self.launcher.unlink()
        fallback = game.discover({"launcherDir": str(self.install)})
        self.assertEqual(Path(fallback["launcherExe"]), latest)
        stale = game.discover({"launcherDir": str(self.launcher.parent)})
        self.assertEqual(stale["launcherExe"], "")
        self.assertIn("launcherDir", stale["issues"])

    def test_invalid_overrides_do_not_pick_another_registered_install(self):
        bad = str(self.root / "missing place")
        for value in (bad, "relative", 37):
            with self.subTest(value=value):
                settings = {"gameDir": value, "launcherDir": value, "screenshotDir": value}
                state = game.discover(settings)
                self.assertEqual([state[k] for k in ("gameDir", "launcherDir", "gameExe", "launcherExe", "version", "screenshotDir")], [""] * 6)
                self.assertEqual(set(state["issues"]), set(settings))
                self.assertFalse(state["artAvailable"])
                for target in ("game", "launcher"):
                    with self.assertRaises(FileNotFoundError):
                        game.launch(settings, target)
                self.assertIsNone(game.media_path(settings, "hero"))
        recovered = game.discover(dict.fromkeys(("gameDir", "launcherDir", "screenshotDir"), ""))
        self.assertEqual(Path(recovered["gameExe"]), self.exe)

    def test_product_structure_and_executable_image(self):
        self.exe.write_bytes(b"MZ" + bytes(300))
        self.assertFalse(game.discover({"gameDir": str(self.game)})["gameExe"])
        make_pe(self.exe)
        self.product.write_text("Other Studio\nOther Game", encoding="utf-8")
        self.assertFalse(game.discover({"gameDir": str(self.game)})["gameExe"])
        self.product.unlink()
        for name in ("UnityPlayer.dll", "GameAssembly.dll"):
            put(self.game / name, b"runtime")
        self.assertEqual(Path(game.discover({"gameDir": str(self.game)})["gameExe"]), self.exe)
        self.launcher.write_bytes(b"pretend to be an executable")
        self.assertFalse(game.discover({"launcherDir": str(self.launcher.parent)})["launcherExe"])

    def test_launch_targets_return_child_with_verified_absolute_argv_and_cwd(self):
        for target, args, cwd in (("game", [str(self.exe)], self.game),
                                  ("launcher", [str(self.launcher), "source=2"], self.launcher.parent)):
            with self.subTest(target=target), patch.object(game.subprocess, "Popen") as spawn:
                self.assertIs(game.launch({}, target), spawn.return_value)
                spawn.assert_called_once_with(args, cwd=str(cwd), shell=False)
        with patch.object(game.subprocess, "Popen") as spawn:
            with self.assertRaises(ValueError):
                game.launch({}, str(self.exe))
            spawn.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows process handles")
    def test_uac_consent_fallback_preserves_actual_process_handle(self):
        error = OSError("Elevation required")
        error.winerror = 740
        # Supply a handle to a harmless Python child in place of the UAC dialog.
        process = subprocess.Popen([sys.executable, "-c", "raise SystemExit(7)"])
        self.addCleanup(process.wait)
        import _winapi
        current = _winapi.GetCurrentProcess()
        handle = _winapi.DuplicateHandle(current, int(process._handle), current, 0, False, _winapi.DUPLICATE_SAME_ACCESS)
        calls = []
        shell = Mock()
        original_load = game.ctypes.WinDLL

        def launch_by_consent(info):
            spec = info._obj
            calls.append((spec.verb, spec.file, spec.args, spec.cwd, spec.show))
            spec.process = handle
            return True

        def cancel(info):
            game.ctypes.set_last_error(1223)
            return False

        def load(name, **options):
            return shell if name == "shell32" else original_load(name, **options)

        with patch.object(game.subprocess, "Popen", side_effect=error), patch.object(game.ctypes, "WinDLL", side_effect=load):
            shell.ShellExecuteExW.side_effect = launch_by_consent
            tracked = game.launch({}, "launcher")
            shell.ShellExecuteExW.side_effect = cancel
            with self.assertRaisesRegex(PermissionError, "已取消"):
                game.launch({}, "launcher")
        self.assertEqual(calls, [("runas", str(self.launcher), "source=2", str(self.launcher.parent), 1)])
        self.assertIsInstance(tracked, subprocess.Popen)
        self.assertEqual(tracked.pid, process.pid)
        self.assertEqual(tracked.wait(timeout=10), 7)
        self.assertEqual(tracked.poll(), 7)

    def test_verified_screenshots_have_stable_opaque_ids_and_utc_times(self):
        self.gallery.mkdir(parents=True)
        for name, data, mtime in (("旧.jpg", JPEG, 1577836800), ("拍摄.PNG", png(), 1704067200), ("new.webp", WEBP, 1704067201)):
            path = put(self.gallery / name, data)
            os.utime(path, (mtime, mtime))
        put(self.gallery / "renamed.jpg", png())
        put(self.gallery / "fake.png", b"\x89PNG\r\n\x1a\n<html>")
        put(self.gallery / "cut.png", png()[:40])
        put(self.gallery / "not-a-photo.svg", b"<svg></svg>")
        put(self.gallery / "nested" / "image.png", png())
        photos = game.screenshots({})
        self.assertEqual([p["name"] for p in photos], ["new.webp", "拍摄.PNG", "旧.jpg"])
        self.assertEqual(game.screenshots({}), photos)
        for photo in photos:
            self.assertEqual(set(photo), {"id", "name", "modified", "size"})
            self.assertRegex(photo["id"], r"^[0-9a-f]{64}$")
            path = self.gallery / photo["name"]
            self.assertEqual(photo["size"], path.stat().st_size)
            self.assertEqual(datetime.fromisoformat(photo["modified"]), datetime.fromtimestamp(path.stat().st_mtime, timezone.utc))
            self.assertEqual(game.media_path({}, "shot", photo["id"]), path)
        self.assertEqual(Path(game.discover({})["screenshotDir"]), self.gallery)

    def test_ids_cannot_authorize_another_folder_or_replaced_file(self):
        path = put(self.gallery / "image.png", png())
        original = game.screenshots({})[0]["id"]
        other = self.root / "Other shots"
        put(other / "image.png", png())
        settings = {"screenshotDir": str(other)}
        self.assertNotEqual(game.screenshots(settings)[0]["id"], original)
        self.assertIsNone(game.media_path(settings, "shot", original))
        self.assertEqual(game.media_path({}, "shot", original), path)
        replacement = put(self.gallery / "new name.png", png())
        os.replace(replacement, path)
        self.assertIsNone(game.media_path({}, "shot", original))
        for identifier in ("../image.png", str(path), "0" * 64, "", 17):
            self.assertIsNone(game.media_path({}, "shot", identifier))
        self.assertIsNone(game.media_path({}, "hero", "extra"))
        self.assertIsNone(game.media_path({}, "unknown", original))

    def test_manifest_and_art_must_stay_in_their_own_directories(self):
        outside = put(self.root / "outside.png", png())
        for value in (str(outside.parent), "{user}/Pictures/LSXY_PHOTO/../../..", "{user}/Documents"):
            self.manifest.write_text(json.dumps({"screenshot": [{"path": value}]}), encoding="utf-8")
            self.assertEqual(game.screenshots({}), [])
        self.manifest.write_text('{"screenshot":[{"path":"{user}/Pictures/LSXY_PHOTO/Album"}]}', encoding="utf-8")
        put(self.gallery / "Album" / "allowed.png", png())
        self.assertEqual([i["name"] for i in game.screenshots({})], ["allowed.png"])
        for name in (str(outside), "../../outside.png", "logo_17.png", "bg_17.png:stream", ["bg_17.png"]):
            self.cache.write_text(json.dumps({"bgName": name}), encoding="utf-8")
            self.assertIsNone(game.media_path({}, "hero"))
        self.cache.write_text('{"bgName":"bg_17.png"}', encoding="utf-8")
        self.art.write_bytes(b"html")
        self.assertFalse(game.discover({})["artAvailable"])

    def test_hardlinks_and_linked_gallery_ancestors_are_excluded(self):
        outside = put(self.root / "Outside" / "image.png", png())
        self.gallery.mkdir(parents=True)
        os.link(outside, self.gallery / "hardlink.png")
        self.assertEqual(game.screenshots({}), [])
        (self.gallery / "hardlink.png").unlink()
        link = self.root / "linked"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside.parent), str(link))
        else:
            link.symlink_to(outside.parent, target_is_directory=True)
        self.assertEqual(game.screenshots({"screenshotDir": str(link)}), [])
        self.assertEqual(game.discover({"screenshotDir": str(link)})["screenshotDir"], "")


if __name__ == "__main__":
    unittest.main()
