"""Regression cases for community imports and guarded profile deletion."""

import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import records


def community():
    return {"format": "yoyo-data", "schema_version": 1, "account": {"uid": "17"},
            "characters": [], "items": [], "gacha": []}


def snapshot(observed=None, deadline=None, stars=0):
    doc = community()
    abyss = {"rotation_id": 7, "overview": {"total_star": stars}}
    coverage = {"abyss": {"status": "observed"}}
    if observed is not None:
        coverage["abyss"]["observedAt"] = observed
    if deadline is not None:
        abyss["rotation_mode_end_time"] = deadline
    doc["promilia"] = {"schema_version": 1, "coverage": coverage, "shops": [], "inventory": [],
                       "currencies": [], "handbook": [], "abyss": abyss}
    return doc


class ProfileRegressions(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.owner = self.call("accounts.create", name="主档", uid="17", region="东")["id"]
        self.other = self.call("accounts.create", name="副档", uid="17", region="西")["id"]

    def call(self, action, **payload):
        return records.handle(self.directory, action, payload)

    def rows(self, kind, owner=None):
        return self.call("records.export", kind=kind, accountId=owner or self.owner)["records"]

    def load(self, kind, document, owner=None):
        return self.call("records.import", kind=kind, accountId=owner or self.owner, document=document)

    def preview(self, owner=None):
        return self.call("accounts.deletePreview", id=owner or self.owner)

    def guarded_delete(self, token, owner=None):
        return self.call("accounts.delete", id=owner or self.owner, confirmation=token)

    def test_opaque_batch_identity_is_scoped_to_pool_reward_and_account(self):
        def reward(value, index=0, pool=3):
            return {"record_id": value, "reward_index": index, "pool_id": pool}

        doc = community()
        doc["gacha"] = [reward("0017"), reward(17), reward("17"), reward("0017", 1), reward("0017", pool=4)]
        self.assertEqual(self.load("observations", doc), {"inserted": 4, "skipped": 1})
        doc["gacha"].reverse()
        self.assertEqual(self.load("observations", doc), {"inserted": 0, "skipped": 5})
        self.assertEqual(self.load("observations", doc, self.other)["inserted"], 4)
        sources = [row["source"] for row in self.rows("observations")]
        self.assertEqual({(s["pool_id"], s["record_id"], s["reward_index"]) for s in sources},
                         {(3, "0017", 0), (3, "17", 0), (3, "0017", 1), (4, "0017", 0)})

    def test_dust_time_fields_fill_independently_and_later_files_preserve_evidence(self):
        self.assertEqual(self.load("dust", snapshot())["inserted"], 1)
        self.assertEqual(self.load("dust", snapshot(deadline=1700100000))["skipped"], 1)
        row, = self.rows("dust")
        self.assertIsNone(row["observed_at"])
        self.assertEqual(row["date"], "")
        self.assertIn("期次截止", row["note"])
        self.load("dust", snapshot(observed=1700000000.25))
        enriched, = self.rows("dust")
        self.assertEqual((enriched["id"], enriched["observed_at"], enriched["rotation_end_time"], enriched["date"]),
                         (row["id"], 1700000000.25, 1700100000, "2023-11-15"))
        self.assertIn("观测时间", enriched["note"])
        self.assertIn("期次截止", enriched["note"])
        self.assertEqual((enriched["total_stars"], enriched["observed_stars"]), (0, None))
        for repeated in (snapshot(), snapshot(1700200000, 1700300000), snapshot(1700000000.25, 1700100000)):
            self.assertEqual(self.load("dust", repeated), {"inserted": 0, "skipped": 1})
            self.assertEqual(self.rows("dust"), [enriched])
        self.assertEqual(self.load("dust", snapshot(stars=2))["inserted"], 1)

    def test_dust_enrichment_preserves_manual_edits_and_other_account(self):
        for owner in (self.owner, self.other):
            self.load("dust", snapshot(), owner)
        original, = self.rows("dust", self.other)
        self.call("records.update", kind="dust", accountId=self.owner, id=original["id"],
                  record={"note": "自己的记录", "result": "手工核对", "score": 0})
        self.load("dust", snapshot(1700000000.25, 1700100000))
        row, = self.rows("dust")
        self.assertEqual((row["note"], row["result"], row["score"], row["date"]),
                         ("自己的记录", "手工核对", 0, "2023-11-15"))
        self.assertEqual([original], self.rows("dust", self.other))

    def test_conflicting_portable_snapshot_rolls_back_partial_enrichment(self):
        self.load("dust", snapshot())
        original, = self.rows("dust")
        exported = self.call("records.export", kind="dust", accountId=self.owner)
        exported["records"] = [{**original, "observed_at": 1700000000}, {**original, "total_stars": 9}]
        with self.assertRaisesRegex(ValueError, "快照"):
            self.load("dust", exported)
        self.assertEqual([original], self.rows("dust"))

    def test_delete_preview_detects_growth_edit_and_equal_count_replacement(self):
        empty = self.preview()
        self.assertEqual((empty["name"], empty["count"]), ("主档", 0))
        event = self.call("records.create", kind="events", accountId=self.owner, record={"title": "活动甲"})
        with self.assertRaisesRegex(ValueError, "重新确认"):
            self.guarded_delete(empty["token"])
        first = self.preview()
        self.assertEqual(first["count"], 1)
        self.call("records.update", kind="events", accountId=self.owner, id=event["id"], record={"note": "新批注"})
        with self.assertRaisesRegex(ValueError, "重新确认"):
            self.guarded_delete(first["token"])
        edited = self.preview()
        self.call("records.delete", kind="events", accountId=self.owner, id=event["id"])
        self.call("records.create", kind="events", accountId=self.owner, record={"title": "活动乙"})
        with self.assertRaisesRegex(ValueError, "重新确认"):
            self.guarded_delete(edited["token"])
        self.assertEqual(self.rows("events")[0]["title"], "活动乙")
        self.assertEqual(self.preview()["count"], 1)

    def test_delete_confirmation_validates_target_and_preserves_other_profile(self):
        gate = self.preview()["token"]
        with self.assertRaisesRegex(ValueError, "重新确认"):
            self.guarded_delete(gate, self.other)
        for bad in (None, "", False):
            with self.assertRaisesRegex(ValueError, "重新确认"):
                self.guarded_delete(bad)
        self.call("accounts.update", id=self.owner, name="新名称")
        with self.assertRaisesRegex(ValueError, "重新确认"):
            self.guarded_delete(gate)
        fresh = self.preview()
        self.assertEqual(fresh["name"], "新名称")
        self.call("records.create", kind="events", accountId=self.other, record={"title": "副档活动"})
        self.assertEqual(self.guarded_delete(fresh["token"]), {"deleted": 1, "activeId": self.other})
        self.assertEqual(len(self.rows("events", self.other)), 1)

    def test_guarded_delete_serializes_against_concurrent_insertion(self):
        gate = self.preview()["token"]
        start = threading.Barrier(2)

        def attempt(fn):
            start.wait(timeout=10)
            try:
                fn()
                return True
            except ValueError:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            deletion = pool.submit(attempt, lambda: self.guarded_delete(gate))
            insertion = pool.submit(attempt, lambda: self.call("records.create", kind="events", accountId=self.owner,
                                                                record={"title": "并发新增"}))
            deleted, inserted = deletion.result(), insertion.result()
        self.assertNotEqual(deleted, inserted)
        self.assertEqual(any(row["id"] == self.owner for row in self.call("accounts.list")["accounts"]), inserted)
        if inserted:
            self.assertEqual(self.rows("events")[0]["title"], "并发新增")


if __name__ == "__main__":
    unittest.main()
