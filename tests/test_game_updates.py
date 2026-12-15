"""Synthetic CN release feed and CDN. No game files or network are required."""

import hashlib
import io
import json
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

from application import Application
import game
import game_manifest as manifest
import game_transfer as transfer
import game_updates as updates


PREFIX = "azurpromilia/pg_item_v2/"
BUILD = "1.0.0.30"
NEXT = "1.0.0.31"
ASSET = "AzurPromilia_Data/StreamingAssets/.res/new data.r"
OLD = "AzurPromilia_Data/StreamingAssets/old.bin"


def digest(data):
    return hashlib.md5(data).hexdigest()


def fake_exe():
    header = bytearray(64)
    header[:2] = b"MZ"
    struct.pack_into("<I", header, 60, 64)
    return header + b"PE\0\0" + struct.pack("<HHIIIHHH", 0x8664, 1, 0, 0, 0, 240, 0x22, 0x20b) + bytes(238)


def package(version, contents, cdn):
    rows = [f"{len(contents) + 1},{len(contents)},1", "0,0," + "0" * 32 + ",AzurPromilia_Data,"]
    for i, (name, data) in enumerate(contents.items(), 1):
        remote = f"{PREFIX}target/c000_{version.replace('.', '_')}/{name}"
        cdn[remote] = data
        local = name.replace("/", "\\")
        rows.append(f"{i},{len(data)},{digest(data)},{local},{remote},")
    index = "\r\n".join(rows).encode()
    address = PREFIX + "c000/release/" + version + ".txt"
    cdn[address] = index
    return {"versionCode": version, "versionName": "1.0.0", "domainList": list(manifest.CDNS),
            "gamePackageList": [{"packageType": 1}, {"packageType": 2, "fileSize": len(index),
                                "fileMd5": digest(index), "downloadUrl": address}]}


class Reply(io.BytesIO):
    def __init__(self, data, start=0):
        super().__init__(data[start:])
        self.status = 206 if start else 200
        self.range = f"bytes {start}-{len(data) - 1}/{len(data)}"
        self.length = len(data) - start

    def getheader(self, key, default=None):
        return self.range if key == "Content-Range" else default


class FakeCDN:
    def __init__(self):
        self.content = {}
        self.requests = []
        self.reply = Reply

    def connection(self, host, timeout):
        cdn = self

        class Connection:
            def request(self, method, path, headers):
                self.name = unquote(path[1:])
                self.start = int(headers.get("Range", "bytes=0-")[6:-1])
                cdn.requests.append((host, self.name, self.start))

            def getresponse(self):
                return cdn.reply(cdn.content[self.name], self.start)

            def close(self):
                pass

        return Connection()


class UpdateTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.temp = Path(folder.name).resolve()
        self.root = self.temp / "游戏"
        self.build = self.temp / "1.0.2.2"
        self.cache = self.root / ".prelude-update"
        self.cdn = FakeCDN()
        self.before = {"AzurPromilia.exe": fake_exe(), "GameAssembly.dll": b"old", "UnityPlayer.dll": b"unity",
                       "AzurPromilia_Data/app.info": b"manjuu\nAzurPromilia", OLD: b"managed"}
        for name, value in self.before.items():
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(value)
        self.after = dict(self.before)
        del self.after[OLD]
        self.after.update({"GameAssembly.dll": b"new", ASSET: b"data",
                           "AzurPromilia_Data/StreamingAssets/also.bin": b"data",
                           "AzurPromilia_Data/StreamingAssets/empty.r": b""})
        self.live = package(BUILD, self.before, self.cdn.content)
        self.next = package(NEXT, self.after, self.cdn.content)
        self.feed = {"released": self.live, "preload": self.next}
        (self.root / "_index").mkdir()
        (self.root / "_index/version").write_text(json.dumps({"version": BUILD, "versionName": "1.0.0"}))
        (self.root / "_index" / BUILD).write_bytes(self.cdn.content[self.live["gamePackageList"][1]["downloadUrl"]])
        (self.build / "resources").mkdir(parents=True)
        (self.build / "res").mkdir()
        (self.build / "resources/app.asar").write_bytes(b"data")
        (self.build / "res/app_config.dat").write_bytes(b"config")
        (self.build / "launcher.exe").write_bytes(fake_exe())
        self.patch(game, "_registrations", return_value=[])
        self.patch(game, "_common_roots", return_value=[])
        self.check_process = self.patch(updates, "_game_closed")
        self.registration = self.patch(updates, "_registration")
        self.bridge = self.patch(manifest, "_bridge", side_effect=lambda build, op, data=None:
                                 json.dumps(self.feed).encode() if op == "catalog" else data)
        self.patch(transfer, "HTTPSConnection", side_effect=self.cdn.connection)
        self.app = Application(self.temp / "launcher")
        self.app.save_settings({"gameDir": str(self.root), "launcherDir": str(self.build)})
        self.addCleanup(lambda: self.app.updates.close())

    def patch(self, module, key, **kwargs):
        mock = patch.object(module, key, **kwargs)
        self.addCleanup(mock.stop)
        return mock.start()

    def task(self, action, **payload):
        self.app.handle("updates." + action, payload)
        self.app.updates.thread.join(10)
        result = self.app.handle("updates.status", {})
        self.assertFalse(result["busy"], result)
        return result

    def download(self, kind="preload"):
        self.assertTrue(self.task("check")["canStart"])
        result = self.task("start", kind=kind, version=NEXT)
        self.assertEqual(result["phase"], "ready", result)
        self.assertEqual(result["total"], 7)  # duplicate content and unchanged files cost no bandwidth
        self.assertEqual(result["done"], 7)
        return result

    def test_preload_restart_publish_and_install(self):
        result = self.download()
        self.assertFalse(result["canInstall"])
        self.assertEqual((self.root / "GameAssembly.dll").read_bytes(), b"old")
        self.assertFalse((self.root / ASSET).exists())
        self.assertEqual(len(self.cdn.requests), 3)
        with self.assertRaises(ValueError):
            self.app.handle("updates.install", {"version": NEXT})
        self.app.updates.close()
        self.app = Application(self.temp / "launcher")
        self.assertEqual(self.task("check")["phase"], "ready")
        self.feed = {"released": self.next}
        self.assertTrue(self.task("check")["canInstall"])
        result = self.task("install", version=NEXT)
        self.assertEqual(result["phase"], "installed", result)
        self.assertEqual(len(self.cdn.requests), 3)
        self.assertEqual(result["cached"], 0)
        self.assertFalse((self.root / OLD).exists())
        for name, content in self.after.items():
            self.assertEqual((self.root / name).read_bytes(), content)
        self.assertEqual(self.app.state()["game"]["version"], NEXT)
        self.assertFalse(self.task("check")["canStart"])
        self.registration.assert_any_call(self.root, manifest._release(self.next))

    def test_only_the_current_public_release_can_be_installed(self):
        self.feed = {"released": self.next}
        self.download("update")
        self.feed = {"released": self.live, "preload": self.next}
        result = self.task("install", version=NEXT)
        self.assertEqual(result["phase"], "error")
        self.assertFalse(result["canInstall"])
        self.assertEqual(self.app.state()["game"]["version"], BUILD)
        self.check_process.assert_not_called()

    def test_tampered_cache_must_be_downloaded_again(self):
        self.feed = {"released": self.next}
        self.download("update")
        (self.cache / "files" / digest(b"new")).write_bytes(b"bad")
        result = self.task("install", version=NEXT)
        self.assertTrue(result["canStart"])
        self.assertEqual((self.root / "GameAssembly.dll").read_bytes(), b"old")
        self.download("update")
        self.assertEqual(len(self.cdn.requests), 4)
        (self.root / OLD).write_bytes(b"custom!")
        self.assertEqual(self.task("install", version=NEXT)["phase"], "installed")
        self.assertEqual((self.root / OLD).read_bytes(), b"custom!")

    def test_no_update_no_downgrade_and_offline(self):
        self.feed = {"released": self.live}
        self.assertFalse(self.task("check")["canStart"])
        self.feed["released"]["versionCode"] = "1.0.0.9"
        self.assertEqual(self.task("check")["kind"], "")
        self.assertFalse(self.cache.exists())
        self.bridge.side_effect = ValueError("网络不可用")
        self.assertEqual(self.task("check")["phase"], "error")
        self.app.updates.guard()
        self.assertFalse(self.cache.exists())

    def test_invalid_packages_paths_and_incomplete_lists_fail_closed(self):
        item = self.next["gamePackageList"][1]
        valid = self.cdn.content[item["downloadUrl"]].decode()
        for number, content in enumerate([valid[:-90], valid.replace("new data.r", "../unsafe.bin"),
                        valid.replace("AzurPromilia.exe", "../../../new.exe"),
                        valid.replace("/target/", "/../"), valid.replace("empty.r", "also.bin")]):
            with self.subTest(number=number), self.assertRaises(ValueError):
                manifest.parse_index(content)
        for field, value in [("downloadUrl", "https://example.org/x"), ("downloadUrl", PREFIX + "c000/../bad"),
                             ("fileSize", -1), ("fileMd5", "bad")]:
            with patch.dict(item, {field: value}):
                self.assertEqual(self.task("check")["phase"], "error")
        self.next["domainList"] = ["https://syncstation.manjuu.com.example.org/"]
        self.assertFalse(self.task("check")["canStart"])
        self.assertFalse(self.cdn.requests)

    def test_wrong_action_and_inactive_target(self):
        self.task("check")
        for args in [{"kind": "update", "version": NEXT}, {"kind": "preload", "version": "2.0"}]:
            with self.assertRaises(ValueError):
                self.app.handle("updates.start", args)
        self.assertFalse(self.cache.exists())

    def test_pause_locks_directory_and_clear_is_scoped(self):
        waiting = threading.Event()
        release = threading.Event()

        def delay(data, start):
            waiting.set()
            release.wait(5)
            return Reply(data, start)

        self.cdn.reply = delay
        self.task("check")
        self.app.handle("updates.start", {"kind": "preload", "version": NEXT})
        try:
            self.assertTrue(waiting.wait(5))
            with self.assertRaises(ValueError):
                self.app.save_settings({"gameDir": ""})
            with self.assertRaises(ValueError):
                self.app.handle("updates.start", {"kind": "preload", "version": NEXT})
            self.app.updates.guard()  # Still playable during a preload.
            self.app.handle("updates.pause", {})
        finally:
            release.set()
        self.app.updates.thread.join(5)
        self.assertEqual(self.task("check")["phase"], "paused")
        self.download()
        unrelated = self.cache / "files/keep.txt"
        unrelated.write_bytes(b"keep")
        self.assertEqual(self.task("clear")["cached"], 0)
        self.assertEqual(unrelated.read_bytes(), b"keep")
        self.assertTrue(self.task("check")["canStart"])

    def test_cannot_launch_during_install_or_install_during_play(self):
        self.feed = {"released": self.next}
        self.app.process = object()
        self.assertFalse(self.download("update")["canInstall"])
        with self.assertRaises(ValueError):
            self.app.handle("updates.install", {"version": NEXT})
        self.app.process = None
        self.assertTrue(self.app.handle("updates.status", {})["canInstall"])
        self.check_process.side_effect = ValueError("游戏尚未退出")
        self.assertEqual(self.task("install", version=NEXT)["phase"], "error")
        self.assertEqual(self.app.state()["game"]["version"], BUILD)
        entered, leave = threading.Event(), threading.Event()
        self.check_process.side_effect = lambda path: (entered.set(), leave.wait(5))
        self.app.handle("updates.install", {"version": NEXT})
        try:
            self.assertTrue(entered.wait(5))
            with patch.object(game, "launch") as start:
                for target in ("game", "launcher"):
                    with self.assertRaises(ValueError):
                        self.app.launch(target)
                start.assert_not_called()
        finally:
            leave.set()
        self.app.updates.thread.join(5)
        self.assertEqual(self.app.handle("updates.status", {})["phase"], "installed")

    def test_incomplete_install_without_exe_blocks_launch_and_cleanup(self):
        self.cache.mkdir()
        journal = self.cache / "install.json"
        journal.write_bytes(b"corrupt")
        (self.root / "AzurPromilia.exe").unlink()
        self.app.discovery = None
        self.assertEqual(self.app.handle("updates.status", {})["phase"], "recovery")
        with self.assertRaises(ValueError):
            self.app.launch("launcher")
        with self.assertRaises(ValueError):
            self.app.handle("updates.clear", {})
        self.assertEqual(self.task("recover")["phase"], "recovery")
        self.assertTrue(journal.exists())


class TransferTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve()
        self.cdn = FakeCDN()
        self.data = b"0123456789"
        self.item = manifest.File(ASSET, len(self.data), digest(self.data), PREFIX + "target/c000_01/" + ASSET)
        self.cdn.content[self.item.remote] = self.data
        self.part = self.directory / (self.item.md5 + ".part")
        self.final = self.directory / self.item.md5
        self.events = []

    def fetch(self, checkpoint=lambda: None):
        with patch.object(transfer, "HTTPSConnection", side_effect=self.cdn.connection):
            transfer.transfer([self.item], self.directory, manifest.CDNS, checkpoint,
                              lambda n, total: self.events.append((n, total)))

    def test_range_and_ignored_range(self):
        for supported in (True, False):
            with self.subTest(supported=supported):
                self.part.write_bytes(self.data[:4])
                self.cdn.reply = Reply if supported else lambda data, start: Reply(data)
                self.fetch()
                self.assertEqual(self.cdn.requests[-1][-1], 4)
                self.assertEqual(self.final.read_bytes(), self.data)
                self.assertEqual(self.events[-1], (10, 10))
                self.final.unlink()

    def test_partial_response_is_retained_and_retried_on_backup_cdn(self):
        def reply(data, start):
            r = Reply(data, start)
            if not start:
                r.truncate(4)
            return r
        self.cdn.reply = reply
        self.fetch()
        first, second = self.cdn.requests
        self.assertEqual(second[-1], 4)
        self.assertNotEqual(first[0], second[0])
        self.assertEqual(self.final.read_bytes(), self.data)

    def test_bad_range_or_redirect_does_not_append_or_follow(self):
        for code in (206, 301, 302, 307):
            def reply(data, start):
                r = Reply(data, start)
                r.status = code
                r.range = "bytes 0-9/10"
                return r
            self.cdn.reply = reply
            self.part.write_bytes(self.data[:4])
            with self.assertRaises(ValueError):
                self.fetch()
            self.assertEqual(self.part.read_bytes(), self.data[:4])
            self.assertFalse(self.final.exists())

    def test_invalid_digest_never_committed(self):
        self.cdn.content[self.item.remote] = b"x" * len(self.data)
        with self.assertRaisesRegex(ValueError, "校验"):
            self.fetch()
        self.assertFalse(self.final.exists())
        self.assertFalse(self.part.exists())

    def test_previously_downloaded_content_and_empty_files_do_not_hit_network(self):
        self.final.write_bytes(self.data)
        self.fetch()
        self.item = manifest.File(ASSET, 0, digest(b""), self.item.remote)
        self.fetch()
        self.assertEqual((self.directory / digest(b"")).read_bytes(), b"")
        self.assertFalse(self.cdn.requests)

    def test_low_space_and_linked_part_cannot_damage_other_files(self):
        with patch("shutil.disk_usage") as usage:
            usage.return_value.free = 1
            with self.assertRaisesRegex(ValueError, "空间"):
                self.fetch()
        other = self.directory / "preserve"
        other.write_bytes(b"keep")
        self.part.hardlink_to(other)
        with self.assertRaisesRegex(ValueError, "链接"):
            self.fetch()
        self.assertEqual(other.read_bytes(), b"keep")
        self.assertFalse(self.cdn.requests)
