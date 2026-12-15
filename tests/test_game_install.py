"""Exercise the installer only inside a synthetic temporary game tree."""

import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import game_install as installer


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def entry(name, data):
    return SimpleNamespace(name=name, size=len(data), md5=hashlib.md5(data).hexdigest())


def junction(path, target):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(path))
    else:
        path.symlink_to(target, target_is_directory=True)


class Interrupted(BaseException):
    """Simulate forced exit, bypassing ordinary exception handling."""


class InstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "测试 游戏"
        self.work = self.root / ".prelude-update"
        self.log = self.work / "install.json"
        self.index = put(self.work / "indices/2.0.0.31", b"raw-new-index")
        self.old = b'{"version":"1.0.0.30","versionName":"1.0.0","extra":[1,2]}'
        self.meta = put(self.root / "_index/version", self.old)
        self.old_index = put(self.root / "_index/1.0.0.30", b"raw-old-index")
        self.new_index = self.root / "_index/2.0.0.31"
        self.a = self.cached("AzurPromilia.exe", b"new-contents")
        self.b = self.cached("AzurPromilia_Data/StreamingAssets/.res/sub dir/shared.r", b"new-contents")
        self.exe = put(self.root / self.a.name, b"old-contents")
        self.extra = self.root / self.b.name
        self.removed = entry("AntiCheatExpert/old.sys", b"old")
        self.sys = put(self.root / self.removed.name, b"old")

    def cached(self, name, data):
        file = entry(name, data)
        put(self.work / "files" / file.md5, data)
        return file

    def update(self, files=None, progress=None, obsolete=None, **changes):
        options = dict(root=self.root, work=self.work, entries=[self.a, self.b] if files is None else files,
                       index=self.index, version="2.0.0.31", version_name="2.0.0", progress=progress or Mock(),
                       obsolete=[self.removed] if obsolete is None else obsolete)
        installer.install(**{**options, **changes})

    def check_original(self):
        self.assertEqual(self.exe.read_bytes(), b"old-contents")
        self.assertFalse(self.extra.exists())
        self.assertEqual(self.sys.read_bytes(), b"old")
        self.assertEqual(self.meta.read_bytes(), self.old)
        self.assertEqual(self.old_index.read_bytes(), b"raw-old-index")
        self.assertEqual((self.work / "files" / self.a.md5).read_bytes(), b"new-contents")
        self.assertEqual(self.index.read_bytes(), b"raw-new-index")
        self.assertFalse(installer.interrupted(self.work))

    def interrupt(self):
        # Stop after all writes, right at the commit boundary.
        with patch.object(Path, "unlink", side_effect=Interrupted), self.assertRaises(Interrupted):
            self.update()
        self.assertTrue(installer.interrupted(self.work))
        self.assertEqual(self.exe.read_bytes(), b"new-contents")
        self.assertFalse(self.sys.exists())
        self.assertTrue(self.new_index.exists())
        self.assertEqual(json.loads(self.meta.read_bytes())["version"], "2.0.0.31")

    def test_publish_integrity_deletions_and_progress(self):
        empty = self.cached("AzurPromilia_Data/StreamingAssets/empty.r", b"")
        unrelated = put(self.root / "_index/paths", b"users")
        modified = put(self.root / "mj_sdk/res/modified.bin", b"own")
        obsolete = [self.removed, entry("mj_sdk/res/modified.bin", b"old"), entry("mj_sdk/gone.dll", b"old")]
        calls = []

        def progress(done, total):
            self.assertEqual(self.meta.read_bytes(), self.old)
            self.assertFalse(self.new_index.exists())
            calls.append((done, total))

        self.update([self.a, self.b, empty], progress, obsolete)
        self.assertEqual(calls, [(12, 24), (24, 24), (24, 24)])
        self.assertEqual(self.exe.read_bytes(), b"new-contents")
        self.assertEqual(self.extra.read_bytes(), self.exe.read_bytes())
        self.assertEqual(self.extra.stat().st_nlink, 1)
        self.assertEqual((self.root / empty.name).read_bytes(), b"")
        self.assertEqual(modified.read_bytes(), b"own")
        self.assertFalse(self.sys.exists())
        self.assertEqual(self.new_index.read_bytes(), self.index.read_bytes())
        self.assertEqual(self.old_index.read_bytes(), b"raw-old-index")
        self.assertEqual(json.loads(self.meta.read_bytes()),
                         {"version": "2.0.0.31", "versionName": "2.0.0", "extra": [1, 2]})
        self.assertEqual(unrelated.read_bytes(), b"users")
        self.assertEqual((self.work / "files" / self.a.md5).read_bytes(), b"new-contents")
        self.assertFalse(installer.interrupted(self.work))

    def test_rollback_on_write_failure_then_reuse_cache(self):
        put(self.new_index, b"previous")
        original = installer._write

        def stop_at_metadata(path, source, digest):
            if isinstance(source, bytes) and b"versionName" in source:
                raise OSError("simulated full disk")
            return original(path, source, digest)

        with patch.object(installer, "_write", stop_at_metadata), self.assertRaises(OSError):
            self.update()
        self.check_original()
        self.assertEqual(self.new_index.read_bytes(), b"previous")
        self.update()
        self.assertEqual(self.new_index.read_bytes(), self.index.read_bytes())

    def test_recovery_after_exit_and_repeated_recovery(self):
        self.interrupt()
        with self.assertRaises(ValueError):
            self.update()
        replace = os.replace

        def stop_after_move(old, dest):
            replace(old, dest)
            raise Interrupted

        with patch.object(os, "replace", stop_after_move), self.assertRaises(Interrupted):
            installer.recover(self.root, self.work)
        self.assertTrue(installer.interrupted(self.work))
        installer.recover(self.root, self.work)
        installer.recover(self.root, self.work)
        self.check_original()
        self.assertFalse(self.new_index.exists())

    def test_recovery_does_not_overwrite_an_external_edit(self):
        self.interrupt()
        self.extra.write_bytes(b"external")
        with self.assertRaises(ValueError):
            installer.recover(self.root, self.work)
        self.assertEqual(self.extra.read_bytes(), b"external")
        self.assertTrue(installer.interrupted(self.work))
        self.extra.write_bytes(b"new-contents")
        installer.recover(self.root, self.work)
        self.check_original()

    def test_validate_names(self):
        for name in ("AzurPromilia.exe", "GameAssembly.dll", "AntiCheatExpert/x.sys2",
                     "mj_sdk/res/asset.json", "AzurPromilia_Data/StreamingAssets/abc",
                     "AzurPromilia_Data/StreamingAssets/.res/asset dir/0-1.r",
                     "AzurPromilia_Data/Plugins/x86_64/plugin.dll", "AzurPromilia_Data/app.info",
                     "AzurPromilia_Data/Resources/unity default resources", "AzurPromilia_Data/globalgamemanagers"):
            with self.subTest(name=name):
                self.assertEqual(installer.validate_name(name), name)
        for name in (None, 1, "", "../AzurPromilia.exe", "wrong.exe", "unknown.dll", "_index/1.0.0",
                     "_index/version", ".prelude-update/files/a", "UserData/save.bin", "mj_sdk/config/user.json",
                     "AzurPromilia_Data/.res/save.r", "AzurPromilia_Data/Save/account.bin", "//host/share/file",
                     r"D:\test.dll", r"AzurPromilia_Data\a.r", "AzurPromilia_Data/StreamingAssets/..",
                     "AzurPromilia_Data/StreamingAssets/.res/.git/key", "AzurPromilia_Data/Plugins/a.bat",
                     "AzurPromilia_Data/StreamingAssets/file:stream", "mj_sdk/../a.bin", "mj_sdk//file",
                     "mj_sdk/COM1.dat", "mj_sdk/nuL .bin", "mj_sdk/res/aux", "mj_sdk/res/name.",
                     "mj_sdk/res/name ", "mj_sdk/res/a~1", "mj_sdk/res/a\0b", "mj_sdk/res/test.ps1"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                installer.validate_name(name)

    def test_conflicting_names_abort_before_installation(self):
        first = self.cached("AzurPromilia_Data/StreamingAssets/name", b"a")
        child = self.cached(first.name + "/child.r", b"b")
        for files, obsolete in (([first, child], []), ([child, first], []),
                                 ([self.a, entry(self.a.name.lower(), b"new-contents")], []),
                                 ([self.a], [self.a]), ([self.a], [entry("../outside", b"x")])):
            with self.subTest(files=files), self.assertRaises(ValueError):
                self.update(files, obsolete=obsolete)
        self.check_original()

    def test_incomplete_and_corrupt_inputs(self):
        for args in ({"version": "../unmanaged"}, {"version_name": "x"}, {"index": self.old_index},
                     {"files": [entry(self.a.name, b"missing")]},
                     {"files": [SimpleNamespace(name=self.a.name, size=100, md5=self.a.md5)]},
                     {"files": [SimpleNamespace(name=self.a.name, size=0, md5="../version")]}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.update(**args)
        self.check_original()
        changed = self.cached("mj_sdk/res/test.bin", b"good")
        (self.work / "files" / changed.md5).write_bytes(b"oops")
        with self.assertRaisesRegex(ValueError, "校验失败"):
            self.update([self.a, changed])
        self.check_original()
        self.meta.write_bytes(b"{invalid")
        with self.assertRaises(ValueError):
            self.update()
        self.assertEqual(self.meta.read_bytes(), b"{invalid")

    def test_space_check_accounts_for_duplicate_bytes(self):
        shared = b"d" * 65536
        files = [self.cached(name, shared) for name in (self.a.name, self.b.name)]
        with patch.object(installer.shutil, "disk_usage", return_value=SimpleNamespace(free=100000)):
            with self.assertRaisesRegex(OSError, "空间不足"):
                self.update(files)
        self.check_original()

    def test_hardlinks_and_unrelated_work_are_rejected(self):
        alias = self.root.parent / "other"
        for file in (self.exe, self.sys, self.meta, self.index, self.work / "files" / self.a.md5):
            with self.subTest(file=file):
                os.link(file, alias)
                with self.assertRaises(ValueError):
                    self.update()
                alias.unlink()
        with self.assertRaises(ValueError):
            self.update(work=self.root.parent)
        self.check_original()

    def test_directory_junctions_do_not_redirect_writes(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        for path in (self.root / "AzurPromilia_Data", self.work / "rollback"):
            with self.subTest(path=path):
                junction(path, outside)
                with self.assertRaises(ValueError):
                    self.update()
                self.assertEqual(list(outside.iterdir()), [])
                if os.name == "nt":
                    path.rmdir()
                else:
                    path.unlink()
        self.check_original()

    def test_corrupt_or_forged_journal_never_redirects_recovery(self):
        self.interrupt()
        raw = self.log.read_bytes()
        outside = put(self.root.parent / "outside", b"new-contents")
        for name in ("../outside", "_index/paths", "_index/version", "mj_sdk/run.cmd", "AzurPromilia_Data/.res/user.r",
                     "AzurPromilia.exe", "mj_sdk/res/a.bin"):
            with self.subTest(name=name):
                plan = json.loads(raw)
                plan[2][1][0] = name
                self.log.write_bytes(json.dumps(plan).encode())
                with self.assertRaises(ValueError):
                    installer.recover(self.root, self.work)
                self.assertEqual(outside.read_bytes(), b"new-contents")
                self.assertEqual(self.exe.read_bytes(), b"new-contents")
                self.assertTrue(installer.interrupted(self.work))
        self.log.write_bytes(raw[:10])
        with self.assertRaises(ValueError):
            installer.recover(self.root, self.work)
        self.log.write_bytes(raw)
        installer.recover(self.root, self.work)
        self.check_original()

    def test_journal_and_backup_links_must_not_be_followed(self):
        self.interrupt()
        first_backup = next((self.work / "rollback").iterdir()) / "0"
        alias = self.root.parent / "link"
        for file in (self.log, first_backup):
            with self.subTest(file=file):
                os.link(file, alias)
                self.assertTrue(installer.interrupted(self.work))
                with self.assertRaises(ValueError):
                    installer.recover(self.root, self.work)
                self.assertEqual(self.exe.read_bytes(), b"new-contents")
                alias.unlink()
        installer.recover(self.root, self.work)
        self.check_original()

    def test_interruption_after_original_was_moved_but_before_replacement(self):
        def stop_at_backup(dest, pending, old):
            os.replace(dest, old)
            raise Interrupted

        with patch.object(installer, "_replace", stop_at_backup), self.assertRaises(Interrupted):
            self.update()
        self.assertFalse(self.exe.exists())
        self.assertTrue(installer.interrupted(self.work))
        installer.recover(self.root, self.work)
        self.check_original()

    def test_journal_failure_and_locked_backup_have_distinct_outcomes(self):
        with patch.object(os, "replace", side_effect=PermissionError), self.assertRaises(OSError):
            self.update()
        self.check_original()
        unlink = Path.unlink

        def block_backup_cleanup(path):
            if path != self.log:
                raise PermissionError
            unlink(path)

        with patch.object(Path, "unlink", block_backup_cleanup):
            self.update()
        self.assertFalse(installer.interrupted(self.work))
        installer.recover(self.root, self.work)
        self.assertEqual(self.exe.read_bytes(), b"new-contents")
        self.assertEqual(self.new_index.read_bytes(), self.index.read_bytes())

    def test_recovery_rejects_redirected_game_directory(self):
        self.interrupt()
        directory = self.extra.parent
        external = self.root.parent / "outside"
        directory.rename(external)
        junction(directory, external)
        with self.assertRaises(ValueError):
            installer.recover(self.root, self.work)
        self.assertTrue(installer.interrupted(self.work))
        self.assertEqual((external / self.extra.name).read_bytes(), b"new-contents")
        self.assertEqual(json.loads(self.meta.read_bytes())["version"], "2.0.0.31")
        self.assertTrue(self.new_index.exists())
        if os.name == "nt":
            directory.rmdir()
        else:
            directory.unlink()
        external.rename(directory)
        installer.recover(self.root, self.work)
        self.check_original()

    def test_recovery_rechecks_files_after_verification(self):
        self.interrupt()
        digest = installer._digest

        def change_during_hash(path):
            if path == self.exe:
                self.extra.write_bytes(b"edited during recovery")
            return digest(path)

        with patch.object(installer, "_digest", change_during_hash), self.assertRaises(ValueError):
            installer.recover(self.root, self.work)
        self.assertEqual(self.extra.read_bytes(), b"edited during recovery")
        self.assertTrue(installer.interrupted(self.work))
        self.extra.write_bytes(b"new-contents")
        installer.recover(self.root, self.work)
        self.check_original()


if __name__ == "__main__":
    unittest.main()
