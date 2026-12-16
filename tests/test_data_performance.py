"""Regression checks for bounded observation lookups and consistent desktop snapshots."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import records
from desktop_store import DesktopStore


class DataPerformanceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = DesktopStore(self.root)
        self.call("accounts.create", id="main", name="主档", uid="17")

    def call(self, action, **payload):
        return records.handle(self.root, action, payload)

    def observations(self, action="list", accountId="main", **payload):
        return self.call("records." + action, kind="observations", accountId=accountId, **payload)

    def add(self, uid, account="main", **fields):
        row = {"id": uid, "pool": "观测", "item": "Straße", "time": "2026-01-01T09:00", "rarity": 4}
        return self.observations("create", account, record=row | fields)

    def test_warm_pages_read_only_matching_rows_and_keep_whole_profile_stats(self):
        doc = {"format": "yoyo-data", "schema_version": 1, "account": {"uid": "17"},
               "characters": [], "items": [], "gacha": [
                   {"pool_id": 1001, "record_id": str(i), "reward_index": 0, "item_type": 1,
                    "item_id": 101010, "gacha_time_raw": 1700000000} for i in range(105)]}
        self.observations("import", document=doc)
        self.add("manual", note="私人备注")
        first = self.observations()
        first["stats"]["analysis"]["pools"].clear()
        with patch.object(records, "_observation_stats", side_effect=AssertionError("reanalyzed")), \
                patch.object(records, "_public_row", wraps=records._public_row) as read:
            page = self.observations(pool="桃笺为契", query="小玉", pageSize=5, page=2)
            self.assertEqual(read.call_count, 5)
            self.assertEqual((page["total"], page["pages"], page["stats"]["total"]), (105, 21, 106))
            self.assertEqual(len(page["stats"]["analysis"]["pools"]), 2)
            self.assertEqual([r["source"]["record_id"] for r in page["records"]], ["99", "98", "97", "96", "95"])
            self.assertEqual(self.observations(query="STRASSE")["records"][0]["id"], "manual")
            self.assertEqual(self.observations(query="测Straße")["total"], 0)
            self.assertEqual(self.observations(page=1000)["page"], 6)

    def test_snapshot_token_handles_uncommitted_edits_rollback_and_restore(self):
        self.add("first")
        original = self.observations()
        archive = self.store.export()
        with self.assertRaisesRegex(ValueError, "abort"), self.store.transaction(write=True) as db:
            db.execute("UPDATE observations SET rarity = 5")
            self.assertEqual(self.observations(), original)
            raise ValueError("abort")
        self.assertEqual(self.observations(), original)
        with self.store.transaction() as reader:
            # A reader can finish on its older WAL snapshot after another writer commits.
            reader.execute("SELECT count(*) FROM observations").fetchone()
            with self.store.transaction(write=True) as db:
                db.execute("UPDATE observations SET rarity = 5, note = '已核对'")
            current = self.observations(query="已核对")
            self.assertEqual((current["total"], current["stats"]["rarities"]), (1, {"5": 1}))
            self.assertEqual(records._list_records(reader, "observations", "main", {}), original)
        self.assertEqual(self.observations(query="已核对"), current)
        self.store.restore(archive)
        self.assertEqual(self.observations(), original)
        self.call("accounts.delete", id="main")
        self.call("accounts.create", id="main", name="重建")
        self.assertEqual(self.observations()["total"], 0)

    def test_cache_is_bounded_and_separates_profiles_and_databases(self):
        self.call("accounts.create", id="other", name="副档")
        self.add("same", note="第一条")
        self.add("same", "other", note="第二条")
        with patch.object(records, "_MAX_INDEX_CHARS", 1), \
                patch.object(records, "_observation_stats", wraps=records._observation_stats) as stats:
            self.assertEqual(self.observations(), self.observations())
            self.assertEqual(stats.call_count, 2)
        self.assertEqual(self.observations(query="第一条")["total"], 1)
        self.assertEqual(self.observations(accountId="other", query="第一条")["total"], 0)
        other = self.root / "other"
        records.handle(other, "accounts.create", {"id": "other", "name": "别处同名"})
        result = records.handle(other, "records.list", {"kind": "observations", "accountId": "other"})
        self.assertEqual(result["total"], 0)

    def test_missing_revision_falls_back_to_fresh_data(self):
        self.add("before")
        self.assertEqual(self.observations()["total"], 1)
        with self.store.transaction(write=True) as db:
            db.execute("DELETE FROM observation_revision")
        self.add("after")
        self.assertEqual(self.observations()["total"], 2)
        self.observations("delete", id="before")
        self.assertEqual(self.observations()["records"][0]["id"], "after")

    def test_public_display_limit_still_rolls_back_earlier_rows(self):
        reward = {"pool_id": 1001, "record_id": "001", "reward_index": 0}
        doc = {"format": "yoyo-data", "schema_version": 1, "account": {"uid": "17"},
               "characters": [], "items": [], "gacha": [reward, reward | {"item_id": "1" * 120}]}
        with self.assertRaisesRegex(ValueError, "第 2 条记录.*观测物品"):
            self.observations("import", document=doc)
        self.assertEqual(self.observations()["total"], 0)

    def test_schema_setup_preserves_transaction_ownership(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("BEGIN IMMEDIATE")
            records.initialize(db)
            self.assertTrue(db.in_transaction)
            db.rollback()
            self.assertEqual(db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0], 0)
            records.initialize(db)
            self.assertFalse(db.in_transaction)

    def test_desktop_snapshot_and_archive_retain_profile_and_session_order(self):
        self.call("accounts.create", id="other", name="副档")
        self.add("z")
        self.add("b", "other")
        self.add("a")
        self.call("accounts.switch", id="other")
        selected = self.call("accounts.list")["accounts"][1]
        self.assertEqual(self.store.active_account(), selected)
        with patch.object(self.store, "connect", wraps=self.store.connect) as connect:
            state = self.store.state_snapshot()
            connect.assert_called_once_with()
        self.assertEqual(state, {"activeAccount": selected, "sessions": [], "settings": self.store.settings(),
                                 "appearance": self.store.appearance()})
        with patch("desktop_store.time.time", return_value=1700000000):
            for name in ("第一局", "第二局"):
                self.store.tick_session(self.store.start_session({"name": name}), finished=True)
        backup = self.store.export()
        for account in backup["records"]["accounts"]:
            self.assertEqual(account["records"]["observations"], self.observations("export", account["id"])["records"])
        self.store.restore(backup)
        self.assertEqual(self.store.sessions(), backup["sessions"])
        invalid = {"start": "9999-12-31T23:59:59-08:00", "end": "9999-12-31T23:59:59-08:00"}
        with self.assertRaisesRegex(ValueError, "游玩时间"):
            self.store.restore(backup | {"sessions": [invalid]})
        self.assertEqual(self.store.sessions(), backup["sessions"])


if __name__ == "__main__":
    unittest.main()
