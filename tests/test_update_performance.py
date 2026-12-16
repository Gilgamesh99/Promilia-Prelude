"""Offline regression tests for update planning and bounded cache verification."""

import hashlib
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import game
import game_manifest as manifest
import game_transfer as transfer
import game_updates as updates


def item(name, data=b"data"):
    return manifest.File(name, len(data), hashlib.md5(data).hexdigest(),
                         "azurpromilia/pg_item_v2/target/c000_2/" + name)


class UpdatePlanningTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.release = manifest.Release("2.0", "2.0", item("2.0"), manifest.CDNS,
                                        ("mj_sdk/res/skip/", "mj_sdk/res/single.bin"))

    def plan(self, new, old=(), checkpoint=lambda: None):
        inventories = [{entry.name.casefold(): entry for entry in group} for group in (new, old)]
        with patch.object(manifest, "inventory", side_effect=inventories):
            return updates._changed_files(self.root, self.root, "1.0", self.release, self.root / "index", checkpoint)

    def test_missing_folders_are_checked_once_per_plan_and_do_not_hide_later_changes(self):
        entries = [item(f"AzurPromilia_Data/StreamingAssets/.res/sub{i % 3}/part{i}.r") for i in range(60)]
        checkpoint = Mock()
        with patch.object(game, "_dir", wraps=game._dir) as check:
            self.assertEqual(self.plan(entries, checkpoint=checkpoint), (entries, []))
        self.assertEqual(check.call_count, 3)
        self.assertEqual(checkpoint.call_count, len(entries))
        path = self.root / entries[0].name
        path.parent.mkdir(parents=True)
        path.write_bytes(b"data")
        self.assertEqual(self.plan(entries), (entries[1:], []))
        path.write_bytes(b"oops")
        self.assertEqual(self.plan(entries), (entries, []))

    def test_both_exclusion_types_respect_path_boundaries_for_changes_and_removals(self):
        excluded = [item("MJ_SDK/res/SKIP/deep/file.bin"), item("mj_sdk/res/Single.bin")]
        included = [item("mj_sdk/res/skip2/file.bin"), item("mj_sdk/res/single.bin/child.bin"),
                    item("mj_sdk/res/skip"), item("AzurPromilia.exe")]
        self.assertEqual(self.plan(excluded + included), (included, []))
        self.assertEqual(self.plan([], excluded + included), ([], included))

    def test_non_directory_parent_fails_closed(self):
        (self.root / "mj_sdk").write_bytes(b"unexpected file")
        with self.assertRaises(ValueError):
            self.plan([item("mj_sdk/game.dll")])


class CacheVerificationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.files = self.root / ".prelude-update/files"
        self.files.mkdir(parents=True)
        self.entries = []
        for i, size in enumerate([transfer._BLOCK + 13] * 10 + [9, 0]):
            data = bytes([i]) * size
            entry = item(f"mj_sdk/res/file{i}.bin", data)
            (self.files / entry.md5).write_bytes(data)
            self.entries.append(entry)
        network = patch.object(transfer, "HTTPSConnection", side_effect=AssertionError("unexpected network"))
        network.start()
        self.addCleanup(network.stop)

    def test_mixed_hits_report_each_blob_once_on_the_caller_thread(self):
        caller = threading.get_ident()
        reports = []

        def report(done, total):
            self.assertEqual(threading.get_ident(), caller)
            reports.append((done, total))

        transfer.transfer(self.entries, self.files, manifest.CDNS, lambda: None, report)
        total = sum(entry.size for entry in self.entries)
        self.assertEqual(reports[-1], (total, total))
        self.assertEqual(len(reports), len(self.entries) + 1)
        self.assertEqual(reports, sorted(reports))

    def test_pause_during_background_hashing_preserves_the_cache(self):
        caller = threading.get_ident()

        def pause():
            if threading.get_ident() != caller:
                raise updates._Paused

        with self.assertRaises(updates._Paused):
            transfer.transfer(self.entries, self.files, manifest.CDNS, pause, Mock())
        self.assertEqual({p.name for p in self.files.iterdir()}, {i.md5 for i in self.entries})

    def test_install_counts_unique_bytes_and_rejects_corrupt_large_file_before_writes(self):
        task = updates.GameUpdates(SimpleNamespace(lock=threading.RLock()))
        task.root = task.build = self.root
        task.work = self.files.parent
        task.current = "1.0"
        task.target = manifest.Release("2.0", "2.0", item("2.0"), manifest.CDNS)
        task.ready = True
        entries = self.entries + [self.entries[0]]
        with patch.object(updates, "_changed_files", return_value=(entries, [])), \
                patch.object(updates, "_game_closed", side_effect=ValueError("verified")) as closed:
            with self.assertRaisesRegex(ValueError, "verified"):
                task._install(task.target)
            self.assertEqual(task.done, task.total)
            self.assertEqual(task.total, sum(i.size for i in self.entries))
            bad = self.entries[1]
            (self.files / bad.md5).write_bytes(b"x" * bad.size)
            with self.assertRaisesRegex(ValueError, "缓存"):
                task._install(task.target)
            self.assertFalse(task.ready)
            closed.assert_called_once()

    def test_a_file_replaced_during_verification_is_not_unlinked(self):
        entry = self.entries[0]
        path = self.files / entry.md5
        path.write_bytes(b"x" * entry.size)
        original = transfer._matches

        def replace_after_hash(target, *args):
            valid = original(target, *args)
            if target == path:
                path.rename(self.files / "before")
                path.write_bytes(b"replacement")
            return valid

        with patch.object(transfer, "_matches", replace_after_hash), self.assertRaisesRegex(ValueError, "变更"):
            transfer.transfer(self.entries, self.files, manifest.CDNS, lambda: None, Mock())
        self.assertEqual(path.read_bytes(), b"replacement")

    def test_promoting_a_verified_partial_file_never_overwrites_a_new_cache_entry(self):
        entry = self.entries[0]
        final = self.files / entry.md5
        partial = final.with_suffix(".part")
        final.rename(partial)
        caller = threading.get_ident()

        def interfere():
            if threading.get_ident() != caller and not final.exists():
                final.write_bytes(b"other file")

        with self.assertRaisesRegex(ValueError, "变更"):
            transfer.transfer([entry], self.files, manifest.CDNS, interfere, Mock())
        self.assertEqual(final.read_bytes(), b"other file")
        self.assertEqual(hashlib.md5(partial.read_bytes()).hexdigest(), entry.md5)
