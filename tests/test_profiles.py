"""Contract tests for the desktop application's accounts.* and records.* actions."""

import copy
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import records


def community(rows, uid="123456789012345678901234"):
    return {"format": "yoyo-data", "schema_version": 1, "account": {"uid": uid},
            "characters": [], "items": [], "gacha": rows}


def gacha(pool=3, reward=0, record="90071992547409930001", **extra):
    return {"pool_id": pool, "record_id": record, "reward_index": reward, **extra}


class ProfileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def call(self, action, **payload):
        answer = records.handle(self.directory, action, payload)
        json.dumps(answer, ensure_ascii=False, allow_nan=False)
        return answer

    def profile(self, name="主档", **fields):
        return self.call("accounts.create", name=name, **fields)["id"]

    def rec(self, action, kind, owner, **payload):
        return self.call("records." + action, kind=kind, accountId=owner, **payload)

    def test_empty_accounts_selection_restart_edit_and_cascade(self):
        self.assertEqual(self.call("accounts.list"), {"accounts": [], "activeId": None})
        with self.assertRaisesRegex(ValueError, "档案"):
            self.call("records.list", kind="observations")
        main = self.profile(uid="123", region="东")
        self.assertEqual(main, self.profile(uid="123", region="东"))
        alt = self.profile("副档", uid="123", region="西")
        self.assertEqual(self.call("accounts.list")["activeId"], main)
        self.call("accounts.switch", id=alt)
        self.call("accounts.update", id=alt, name="旅行档", note="稍后继续")
        with self.assertRaisesRegex(ValueError, "UID"):
            self.profile("重复", uid="123", region="东")
        with self.assertRaisesRegex(ValueError, "UID"):
            self.call("accounts.update", id=alt, region="东")
        self.call("records.create", kind="events", record={"title": "旧港庆典"})
        listed = self.call("accounts.list")
        self.assertEqual([a["counts"]["events"] for a in listed["accounts"]], [0, 1])
        self.assertEqual(listed["accounts"][1]["name"], "旅行档")
        self.assertEqual(self.call("accounts.delete", id=alt), {"deleted": 1, "activeId": main})
        self.assertEqual(self.call("accounts.delete", id=alt)["deleted"], 0)
        with self.assertRaises(ValueError):
            self.rec("list", "events", alt)
        with closing(sqlite3.connect(self.directory / "prelude.sqlite3")) as db:
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 0)
        self.call("accounts.delete", id=main)
        self.assertIsNone(self.call("accounts.list")["activeId"])

    def test_observation_history_scoping_dates_search_trend_and_distinct_rows(self):
        owner, other = self.profile(), self.profile("副档")
        same = {"pool": "港口", "time": "2026-02-01T19:30:00Z", "item": "样本", "rarity": "5", "count": "2"}
        first = self.rec("create", "observations", owner, record={**same, "id": "twinA"})
        self.assertEqual(first["time"], "2026-02-02T03:30:00")
        self.assertEqual(first, self.rec("create", "observations", owner, record={**same, "id": "twinA"}))
        self.rec("create", "observations", owner, record={**same, "id": "twinB", "count": None})
        self.rec("create", "observations", owner, record={**same, "id": "later", "pool": "岛屿", "item": "星石", "note": "保管", "time": "2026-02-04T01:15", "rarity": None, "count": 3})
        with self.assertRaises(ValueError):
            self.rec("update", "observations", other, id="twinA", record={"item": "不可见"})
        self.assertEqual(self.rec("delete", "observations", other, id="twinA"), {"deleted": 0})
        self.assertEqual(self.rec("list", "observations", other)["total"], 0)
        data = self.rec("list", "observations", owner, pageSize=1, page=999)
        self.assertEqual((data["total"], data["page"], data["pages"]), (3, 3, 3))
        stats = data["stats"]
        self.assertEqual((stats["confirmed"], stats["unknown"], len(stats["pools"])), (5, 1, 2))
        self.assertEqual(stats["rarities"], {"5": 2, "unknown": 1})
        earlier, latest = stats["trend"][-3], stats["trend"][-1]
        self.assertEqual((earlier["date"], earlier["count"], earlier["unknown"]), ("2026-02-02", 2, 1))
        self.assertEqual((latest["date"], latest["drawsMin"], latest["drawsMax"]), ("2026-02-04", 3, 3))
        self.assertEqual(len(stats["trend"]), 7)
        self.assertEqual(self.rec("list", "observations", owner, query="样", pool="港口")["total"], 2)
        self.assertEqual(self.rec("list", "observations", owner, query="保管")["records"][0]["id"], "later")
        self.assertEqual(self.rec("update", "observations", owner, id="twinA", record={"item": "订正"})["rarity"], 5)
        self.assertEqual(self.rec("delete", "observations", owner, id="later")["deleted"], 1)

    def test_validates_manual_rows_and_roundtrips_events_and_dust(self):
        owner = self.profile()
        for kind, row in (("events", {"title": "A", "end": "2026-02-30"}),
                          ("events", {"title": "A", "start": "2026-03-01", "end": "2026-02-28"}),
                          ("events", {"title": "A", "status": "未知"}),
                          ("dust", {"period": "1", "stage": "甲", "date": "2026-02-28"}),
                          ("dust", {"period": "1", "stage": "甲", "date": "2026-02-28", "stars": -1}),
                          ("observations", {"item": "X", "pool": "P", "time": "2026-02-01", "count": 0})):
            with self.subTest(kind=kind, row=row), self.assertRaises(ValueError):
                self.rec("create", kind, owner, record=row)
        event = self.rec("create", "events", owner, record={"title": "活动", "start": "2026-03-01", "status": "进行中"})
        self.rec("update", "events", owner, id=event["id"], record={"end": "2026-03-10", "status": "已完成"})
        self.assertEqual(self.rec("list", "events", owner)["stats"]["statuses"], {"已完成": 1})
        dust = self.rec("create", "dust", owner, record={"period": "第二期", "stage": "第二关", "date": "2026-02-28", "stars": 0, "score": 0})
        self.rec("update", "dust", owner, id=dust["id"], record={"score": "123", "result": "通关"})
        data = self.rec("list", "dust", owner)
        self.assertEqual((data["stats"]["periods"], data["stats"]["bestScore"], data["records"][0]["stars"]), (1, 123, 0))
        for kind in ("events", "dust"):
            document = self.rec("export", kind, owner)
            self.rec("delete", kind, owner, id=document["records"][0]["id"])
            self.assertEqual(self.rec("import", kind, owner, document=document), {"inserted": 1, "skipped": 0})
            self.assertEqual(document, self.rec("export", kind, owner))
            self.assertEqual(self.rec("import", kind, owner, document=document)["skipped"], 1)
        with self.assertRaises(ValueError):
            self.rec("import", "events", owner, document=self.rec("export", "dust", owner))

    def test_public_observations_preserve_evidence_and_enrich_partial_rows(self):
        owner = self.profile(uid="123456789012345678901234")
        rows = [gacha(), gacha(reward=1), gacha(pool=7), gacha()]
        first = self.rec("import", "observations", owner, document=community(rows))
        self.assertEqual(first, {"inserted": 3, "skipped": 1})
        enhanced = gacha(item_id="123456789123456789123456", item_type=5, gacha_time_raw=1700000000)
        self.assertEqual(self.rec("import", "observations", owner, document=community([enhanced]))["skipped"], 1)
        data = self.rec("list", "observations", owner)
        row, = [r for r in data["records"] if "item_id" in r["source"]]
        self.assertEqual((row["time"], row["count"], row["rarity"]), ("2023-11-15T06:13:20", None, None))
        self.assertEqual(row["source"]["record_id"], "90071992547409930001")
        self.assertEqual(row["source"]["item_type"], "5")
        self.assertEqual((data["stats"]["confirmed"], data["stats"]["unknown"]), (0, 3))
        self.rec("update", "observations", owner, id=row["id"], record={"item": "手工核实名称", "count": 1})
        self.rec("import", "observations", owner, document=community([enhanced]))
        self.assertEqual(self.rec("list", "observations", owner, query="手工")["total"], 1)
        with self.assertRaisesRegex(ValueError, "矛盾"):
            self.rec("import", "observations", owner, document=community([gacha(pool=30), {**enhanced, "item_type": 9}]))
        self.assertEqual(self.rec("list", "observations", owner)["total"], 3)
        exported = self.rec("export", "observations", owner)
        with self.assertRaisesRegex(ValueError, "来源"):
            self.rec("update", "observations", owner, id=row["id"], record={"source": None})
        self.assertEqual(exported, self.rec("export", "observations", owner))

    def test_public_file_validation_uid_binding_rolls_back_and_unknown_fields_are_ignored(self):
        owner = self.profile()
        for uid in (True, 0, "000", " 17", 2**53):
            with self.subTest(uid=uid), self.assertRaisesRegex(ValueError, "UID"):
                self.rec("import", "observations", owner, bindUid=True, document=community([], uid))
        valid = community([gacha()], "17")
        with self.assertRaisesRegex(ValueError, "绑定"):
            self.rec("import", "observations", owner, document=valid)
        for bad in (gacha(pool="3"), gacha(reward=True), gacha(record=2**53), gacha(gacha_time_raw=-1), {"pool_id": 1}):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "第 2 条"):
                self.rec("import", "observations", owner, bindUid=True, document=community([gacha(), bad], "17"))
            self.assertEqual(self.call("accounts.list")["accounts"][0]["uid"], "")
            self.assertEqual(self.rec("list", "observations", owner)["total"], 0)
        valid["account"]["unrelated"] = valid["gacha"][0]["unrelated"] = "discard-this-field"
        valid["characters"].append({"irrelevant": "discard-this-field"})
        self.rec("import", "observations", owner, bindUid=True, document=valid)
        self.assertEqual(self.call("accounts.list")["accounts"][0]["uid"], "17")
        self.assertNotIn("discard-this-field", json.dumps(self.call("accounts.export")))
        with self.assertRaisesRegex(ValueError, "UID"):
            self.rec("import", "observations", owner, document=community([], "18"))
        with self.assertRaises(ValueError):
            self.rec("import", "observations", owner, document={**valid, "items": {}})
        with self.assertRaises(ValueError):
            self.rec("import", "observations", owner, document={**valid, "schema_version": True})

    def test_real_public_abyss_schema_roundtrip_unknown_stars_timestamps_and_idempotency(self):
        owner = self.profile(uid="17")
        doc = community([], "17")
        self.assertEqual(self.rec("import", "dust", owner, document=doc), {"inserted": 0, "skipped": 0})
        extension = doc["promilia"] = {"schema_version": 1, "coverage": {"abyss": {"status": "observed", "observedAt": 1700000000.25}},
                                     "shops": [], "inventory": [], "currencies": [], "handbook": [],
                                     "abyss": {"rotation_id": 4, "rotation_mode_end_time": 1700090000,
                                               "overview": {"total_star": 1200}, "rotation_mode_info": [{"star_num": 2}, {}]}}
        self.assertEqual(self.rec("import", "dust", owner, document=doc)["inserted"], 1)
        self.assertEqual(self.rec("import", "dust", owner, document=doc)["skipped"], 1)
        row, = self.rec("list", "dust", owner)["records"]
        self.assertEqual((row["period"], row["total_stars"], row["observed_stars"], row["score"]), ("4", 1200, 2, None))
        self.assertEqual((row["date"], row["observed_at"], row["rotation_end_time"]), ("2023-11-15", 1700000000.25, 1700090000))
        self.rec("update", "dust", owner, id=row["id"], record={"note": "留存"})
        with self.assertRaisesRegex(ValueError, "快照"):
            self.rec("update", "dust", owner, id=row["id"], record={"total_stars": 6})
        del extension["abyss"]["overview"]
        extension["abyss"]["rotation_mode_info"] = [{"star_num": 0}]
        del extension["coverage"]["abyss"]["observedAt"]
        self.assertEqual(self.rec("import", "dust", owner, document=doc)["inserted"], 1)
        newest = next(r for r in self.rec("export", "dust", owner)["records"] if r["total_stars"] is None)
        self.assertEqual((newest["date"], newest["stars"], newest["observed_stars"]), ("", None, 0))
        archive = self.call("accounts.export")
        self.call("accounts.delete", id=owner)
        self.call("accounts.import", document=archive)
        self.assertEqual(self.call("accounts.export"), archive)

    def test_portable_archive_identity_binding_and_caller_owned_rollback(self):
        owner = self.profile("原始", uid="555", region="东")
        alt = self.profile("无 UID")
        self.rec("create", "events", owner, record={"title": "集市"})
        self.call("accounts.switch", id=alt)
        archive = self.call("accounts.export")
        with tempfile.TemporaryDirectory() as other_dir:
            target = Path(other_dir)
            target_id = records.handle(target, "accounts.create", {"name": "已有档", "region": "东", "uid": "555"})["id"]
            imported = records.handle(target, "accounts.import", {"document": archive})
            self.assertEqual((imported["inserted"], imported["skipped"], imported["recordsInserted"]), (1, 1, 1))
            self.assertEqual(records.handle(target, "accounts.list", {})["activeId"], target_id)
            self.assertEqual(records.handle(target, "accounts.import", {"document": archive})["recordsInserted"], 0)
        anonymous = self.rec("export", "events", alt)
        with self.assertRaisesRegex(ValueError, "标识"):
            self.rec("import", "events", owner, document=anonymous)
        with closing(sqlite3.connect(self.directory / "prelude.sqlite3")) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("CREATE TABLE sentinel (value TEXT)")
            damaged = copy.deepcopy(archive)
            damaged["accounts"][1]["records"]["events"] = [{"id": "bad", "title": ""}]
            with self.assertRaises(ValueError), db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("INSERT INTO sentinel VALUES ('temporary')")
                records.restore_archive(db, damaged)
            self.assertEqual(db.execute("SELECT count(*) FROM sentinel").fetchone()[0], 0)
            self.assertEqual(records.export_archive(db), archive)
            with db:
                db.execute("BEGIN IMMEDIATE")
                records.restore_archive(db, archive)
                self.assertTrue(db.in_transaction)
            self.assertEqual(records.export_archive(db), archive)

    def test_public_dictionary_batch_counts_and_progress_use_the_whole_account(self):
        owner = self.profile(uid="17")
        other = self.profile("另一个账号", uid="18")
        stamp = 1700000000
        ten = [gacha(pool=1001, reward=i, record="11", gacha_time_raw=stamp,
                     item_type=1 if i == 2 else 9, item_id=101010 if i == 2 else 10014) for i in range(10)]
        single = gacha(pool=1001, record="12", gacha_time_raw=stamp + 86400, item_type=9, item_id=10014)
        self.rec("import", "observations", owner, document=community(ten + [single], "17"))
        data = self.rec("list", "observations", owner, query="小玉", pool="桃笺为契", pageSize=1)
        row, = data["records"]
        self.assertEqual((data["total"], row["item"], row["rarity"], row["count"]), (1, "涂山小玉", 5, None))
        stats = data["stats"]
        pool, = stats["analysis"]["pools"]
        self.assertEqual((stats["total"], stats["drawsMin"], stats["drawsMax"]), (11, 11, 11))
        self.assertEqual((pool["pool"], pool["goldCount"], pool["sinceGoldMin"], pool["sinceGoldMax"]), ("桃笺为契", 1, 3, 3))
        self.assertEqual([(d["drawsMin"], d["drawsMax"]) for d in stats["trend"][-2:]], [(10, 10), (1, 1)])
        self.assertEqual(stats["rarities"], {"3": 10, "5": 1})
        self.assertEqual(self.rec("list", "observations", other)["stats"]["analysis"]["pools"], [])
        exported = self.rec("export", "observations", owner)
        raw = next(r for r in exported["records"] if r["id"] == row["id"])
        self.assertEqual((raw["item"], raw["rarity"], raw["source"]["reward_index"]), ("物品 #101010", None, 2))
        self.rec("update", "observations", owner, id=row["id"], record={"note": "自己核对"})
        self.assertEqual(self.rec("list", "observations", owner, query="自己核对")["records"][0]["item"], "涂山小玉")

    def test_calendar_conflicts_and_numerically_equivalent_uids(self):
        owner = self.profile(uid="00017", region="东")
        anonymous = self.profile("无 UID", region="东")
        rows = [gacha(reward=0, gacha_time_raw=1700000000), gacha(reward=1, gacha_time_raw=1700086400)]
        self.rec("import", "observations", owner, document=community(rows, "17"))
        data = self.rec("list", "observations", owner)["stats"]
        self.assertEqual(data["undatedBatches"], 1)
        self.assertTrue(all(point["drawsMin"] == point["drawsMax"] == 0 for point in data["trend"]))
        self.assertGreater(data["drawsMin"], 0)
        with self.assertRaisesRegex(ValueError, "UID"):
            self.profile("重号", region="东", uid="17")
        with self.assertRaisesRegex(ValueError, "UID"):
            self.rec("import", "observations", anonymous, bindUid=True, document=community(rows, 17))
        self.assertEqual(self.rec("list", "observations", anonymous)["total"], 0)

    def test_public_batch_identifiers_and_catalog_id_spellings(self):
        owner = self.profile(uid="17")
        first = gacha(record="0017", item_type="09", item_id="010014")
        second = gacha(record="17", item_type=9, item_id=10014)
        rows = [first, second, {**second, "record_id": 17}, {**first, "item_id": 10014}]
        self.assertEqual(self.rec("import", "observations", owner, document=community(rows, "17")),
                         {"inserted": 2, "skipped": 2})
        stats = self.rec("list", "observations", owner)["stats"]
        self.assertEqual((stats["drawsMin"], stats["drawsMax"], stats["total"]), (2, 2, 2))
        exported = self.rec("export", "observations", owner)
        self.assertEqual([row["source"]["record_id"] for row in exported["records"]], ["0017", "17"])
        self.assertEqual(exported["records"][0]["source"]["item_id"], "010014")
        collision = {**exported, "records": [{**exported["records"][0], "source": None, "time": "2026-01-01T00:00"}]}
        with self.assertRaisesRegex(ValueError, "来源冲突"):
            self.rec("import", "observations", owner, document=collision)

    def test_existing_dust_archive_upgrades_without_losing_manual_rows(self):
        with closing(sqlite3.connect(self.directory / "prelude.sqlite3")) as db, db:
            db.execute("CREATE TABLE accounts (id TEXT PRIMARY KEY, name TEXT NOT NULL, region TEXT NOT NULL, uid TEXT NOT NULL, note TEXT NOT NULL)")
            db.execute("INSERT INTO accounts VALUES ('legacy', '已有档案', '', '', '')")
            db.execute("CREATE TABLE dust (account_id TEXT REFERENCES accounts(id) ON DELETE CASCADE, id TEXT, "
                       "period TEXT, stage TEXT, date TEXT, stars INTEGER, score INTEGER, result TEXT, note TEXT, "
                       "PRIMARY KEY(account_id, id))")
            db.execute("INSERT INTO dust VALUES ('legacy', 'row', '第一期', '第二关', '2026-02-28', 0, 3, '通关', '')")
        one, = self.rec("list", "dust", "legacy")["records"]
        self.assertEqual((one["period"], one["source"], one["stars"], one["score"]), ("第一期", None, 0, 3))
        self.assertTrue(all(one[key] is None for key in ("total_stars", "observed_stars", "observed_at", "rotation_end_time")))
        self.assertEqual(self.rec("export", "dust", "legacy")["records"], [one])

    def test_concurrent_import_is_atomic_and_retryable(self):
        owner = self.profile(uid="17")
        doc = community([gacha(reward=i) for i in range(24)], "17")
        with ThreadPoolExecutor(max_workers=6) as pool:
            answers = list(pool.map(lambda _: self.rec("import", "observations", owner, document=doc), range(6)))
        self.assertEqual(sum(r["inserted"] for r in answers), 24)
        self.assertEqual(sum(r["skipped"] for r in answers), 24 * 5)
        self.assertEqual(self.rec("list", "observations", owner, pageSize=100)["total"], 24)


if __name__ == "__main__":
    unittest.main()
