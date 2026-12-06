"""Use synthetic records and verified catalog IDs; no account or network access."""

import copy
import itertools
import json
import unittest

from observation_analysis import analyze_observations, enrich_observation


NOW = 1_700_000_000


def exported(record, index=0, rarity=3, *, pool=1001, stamp=NOW, **extra):
    reward = {3: (9, 10014), 4: (1, 101003), 5: (1, 101010), None: (9, 99999)}[rarity]
    source = {"pool_id": pool, "record_id": str(record), "reward_index": index,
              "item_type": reward[0], "item_id": str(reward[1])}
    if stamp is not None:
        source["gacha_time_raw"] = stamp
    return {"pool": f"观测池 #{pool}", "item": f"物品 #{reward[1]}", "source": source,
            "time": "", "rarity": None, "count": None, **extra}


def manual(name, count, stars, stamp="2023-11-15T06:13:20", **extra):
    return {"pool": name, "item": "手工登记", "source": None, "count": count,
            "rarity": stars, "time": stamp, **extra}


def only_pool(rows):
    [pool] = analyze_observations(rows)["pools"]
    return pool


def totals(pool):
    return pool["drawsMin"], pool["drawsMax"]


def progress(pool):
    return pool["sinceGoldMin"], pool["sinceGoldMax"]


class ObservationAnalysisTests(unittest.TestCase):
    def test_catalog_pool_types_and_rewards(self):
        ids = (1001, 2001, 8001, 9001, 10001)
        pools = analyze_observations(exported(1, pool=i) for i in ids)
        self.assertEqual(pools["highestRarity"], 5)
        self.assertEqual({p["poolId"]: (p["pool"], p["poolType"]) for p in pools["pools"]}, {
            "1001": ("桃笺为契", "弦定观测 · 限定角色"), "2001": ("绯影入怀", "羁点观测 · 限定灵子"),
            "8001": ("始源观测", "新手"), "9001": ("恒常观测", "常驻角色"), "10001": ("恒序观测", "常驻灵子"),
        })
        sample = exported("18446744073709551615", rarity=5)
        original = copy.deepcopy(sample)
        result = enrich_observation(sample)
        self.assertEqual(sample, original)
        self.assertEqual((result["item"], result["rarity"], result["count"]), ("涂山小玉", 5, None))
        self.assertEqual(result["source"], original["source"])
        spirit = exported(2, pool=2001)
        spirit["source"].update(item_type="09", item_id="010122")
        spirit["item"] = "物品 #010122"
        self.assertEqual(enrich_observation(spirit)["item"], "花之舞")
        self.assertEqual(enrich_observation(spirit)["rarity"], 5)
        self.assertEqual(enrich_observation(exported(3))["item"], "怀疑")

    def test_unknown_identifiers_and_user_fields(self):
        row = exported(1, pool=1099, rarity=5)
        row["source"]["item_type"] = 9  # Same numeric ID in a different namespace.
        self.assertEqual(enrich_observation(row), row)
        row["source"].pop("item_type")
        self.assertIsNone(enrich_observation(row)["rarity"])
        row = exported(1, rarity=5)
        row.update(pool="自订池名", item="已核对名称", rarity=4, count=7)
        self.assertEqual(enrich_observation(row), row)
        self.assertEqual(only_pool([row])["goldCount"], 0)
        self.assertEqual(enrich_observation(manual("池", 2, 5)), manual("池", 2, 5))

    def test_star_only_catalog_entries_do_not_invent_names(self):
        for item_id in (16001, 17001, 18001, 19001, 199999):
            row = exported(7, rarity=5)
            row["source"]["item_id"] = str(item_id)
            row["item"] = f"物品 #{item_id}"
            result = enrich_observation(row)
            self.assertEqual((result["item"], result["rarity"]), (row["item"], 5))
        row["source"]["item_type"] = 9
        self.assertIsNone(enrich_observation(row)["rarity"])

    def test_full_ten_in_reverse_index_order_and_lossless_identity(self):
        big_id = "900719925474099300000001"
        rows = [exported(big_id, i, 5 if i in (8, 2) else 3, count=10) for i in range(10)]
        rows.append(exported("900719925474099300000002", stamp=NOW + 1))
        expected = only_pool(rows)
        self.assertEqual(totals(expected), (11, 11))
        self.assertEqual(progress(expected), (3, 3))
        self.assertEqual(expected["goldCount"], 2)
        self.assertEqual(expected["lastGoldTime"], "2023-11-15T06:13:20")
        self.assertEqual(only_pool(list(reversed(rows)) + rows[:4]), expected)
        self.assertEqual(totals(only_pool([exported("01"), exported("1")])), (2, 2))

    def test_duplicate_index_completes_missing_fields_and_flags_conflicts(self):
        primary = exported(1, rarity=5)
        missing = copy.deepcopy(primary)
        del missing["source"]["item_type"]
        self.assertEqual(only_pool([missing, primary, missing]), only_pool([primary]))
        other_gold = copy.deepcopy(primary)
        other_gold["source"]["item_id"] = "101008"
        conflict_same_grade = only_pool([primary, other_gold])
        self.assertEqual(conflict_same_grade["goldCount"], 1)
        self.assertIn("冲突", conflict_same_grade["note"])
        conflict = exported(1, rarity=3)
        for rows in ([primary, conflict], [conflict, primary]):
            p = only_pool(rows)
            self.assertEqual(totals(p), (1, 1))
            self.assertEqual((p["goldCount"], *progress(p)), (0, None, None))
            self.assertIn("冲突", p["note"])

    def test_separate_batches_in_the_same_second_have_no_id_order(self):
        ten = [exported(10, i, 5 if i == 4 else 3) for i in range(10)]
        single_gold = exported(11, rarity=5)
        single_three = exported(12)
        for blocks in itertools.permutations([ten, [single_gold], [single_three]]):
            p = only_pool(itertools.chain.from_iterable(blocks))
            self.assertEqual((totals(p), progress(p), p["goldCount"]), ((12, 12), (0, 5), 2))
            self.assertIn("同秒", p["note"])

    def test_incomplete_and_unrecognized_batch_shapes(self):
        p = only_pool([exported(1, 0), exported(1, 3, 5)])
        self.assertEqual((totals(p), progress(p)), ((2, 10), (1, 3)))
        self.assertIn("缺项", p["note"])
        p = only_pool([exported(1, 0, 5), exported(2, 55, stamp=NOW + 1)])
        self.assertEqual((totals(p), progress(p)), ((2, None), (0, None)))
        self.assertIn("上限待核", p["note"])
        self.assertEqual(totals(only_pool([exported(9, 0)])), (1, 1))

    def test_unknown_rarity_later_can_narrow_to_a_range(self):
        p = only_pool([exported(1, rarity=5), exported(2, rarity=None, stamp=NOW + 1),
                       exported(3, rarity=4, stamp=NOW + 2)])
        self.assertEqual((totals(p), progress(p), p["goldCount"]), ((3, 3), (1, 2), 1))
        p = only_pool([exported(1, rarity=None), exported(2, rarity=5, stamp=NOW + 1)])
        self.assertEqual(progress(p), (0, 0))
        p = only_pool([exported(1, rarity=None)])
        self.assertEqual(progress(p), (None, None))
        self.assertIsNone(p["lastGoldTime"])

    def test_missing_or_conflicting_time(self):
        p = only_pool([exported(1, rarity=5, stamp=None), exported(2)])
        self.assertEqual(progress(p), (0, 1))
        self.assertIsNone(p["lastGoldTime"])
        p = only_pool([exported(1, i, 5 if i == 0 else 3, stamp=NOW + (i == 0)) for i in range(10)])
        self.assertEqual((totals(p), progress(p)), ((10, 10), (0, 0)))
        self.assertIsNone(p["lastGoldTime"])
        self.assertIn("时间", p["note"])
        p = only_pool([exported(1, rarity=5, stamp=10**15)])
        self.assertIsNone(p["lastGoldTime"])

    def test_manual_aggregates_and_distinct_ids(self):
        gold = manual("桃笺为契", 5, 5, id="A")
        next_reward = exported(3, rarity=4, stamp=NOW + 1)
        p = only_pool([gold, gold.copy(), next_reward])
        self.assertEqual((totals(p), progress(p), p["goldCount"]), ((6, 6), (1, 5), 1))
        p = only_pool([manual("A", 1, 5, id="1"), manual("A", 1, 5, id="2")])
        self.assertEqual((totals(p), progress(p), p["goldCount"]), ((2, 2), (0, 0), 2))
        p = only_pool([gold, manual("桃笺为契", None, 3, "2023-11-15T06:13:22")])
        self.assertEqual((totals(p), progress(p)), ((6, None), (0, None)))
        p = only_pool([manual("桃笺为契", None, 3, "2023-11-14T00:00:00"), gold])
        self.assertEqual((totals(p), progress(p)), ((6, None), (0, 4)))
        p = only_pool([manual("A", 1, 5, "2023-11-15T00:13:20+02:00"),
                       manual("A", 1, 3, "2023-11-14T22:13:21Z")])
        self.assertEqual(progress(p), (1, 1))

    def test_separate_pool_ids_even_with_identical_labels(self):
        a = exported(1, pool=1001, rarity=5)
        b = exported(1, pool=2001)
        a["pool"] = b["pool"] = "共同备注"
        rows = [a, b, manual("共同备注", 1, 3)]
        results = analyze_observations(rows)["pools"]
        self.assertEqual([(p["poolId"], p["goldCount"]) for p in results],
                         [(None, 0), ("1001", 1), ("2001", 0)])
        self.assertEqual(only_pool([manual("未知池", 1, 5)])["poolType"], None)
        empty = analyze_observations([])
        self.assertEqual(empty["pools"], [])
        self.assertIn("实时保底", empty["note"])
        json.dumps(empty, allow_nan=False)

    def test_all_three_single_draw_scenarios_against_possible_histories(self):
        # An independent enumerator checks ties, undated batches and unknown stars.
        orders = tuple(itertools.permutations(range(3)))
        for stars in itertools.product((3, 5, None), repeat=3):
            if 5 not in stars:
                continue
            variants = itertools.product(*((3, 5) if star is None else (star,) for star in stars))
            possibilities = list(variants)
            for times in itertools.product((None, NOW, NOW + 1), repeat=3):
                suffixes = []
                for order in orders:
                    ordered_times = [times[i] for i in order if times[i] is not None]
                    if ordered_times != sorted(ordered_times):
                        continue
                    for grades in possibilities:
                        last = max(j for j, i in enumerate(order) if grades[i] == 5)
                        suffixes.append(2 - last)
                rows = [exported(i, rarity=star, stamp=times[i]) for i, star in enumerate(stars)]
                self.assertEqual(progress(only_pool(rows)), (min(suffixes), max(suffixes)), (stars, times))


if __name__ == "__main__":
    unittest.main()
