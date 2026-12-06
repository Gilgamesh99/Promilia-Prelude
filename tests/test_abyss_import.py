"""Synthetic offline yoyo-data exports. All identifiers are test values."""

from copy import deepcopy
import unittest

from abyss_import import parse_abyss


def export(abyss):
    return {
        "format": "yoyo-data", "schema_version": 1,
        "account": {"uid": "999999999999999999999999"},
        "characters": [], "items": [], "gacha": [],
        "promilia": {"schema_version": 1, "coverage": {}, "shops": [], "inventory": [],
                     "currencies": [], "handbook": [], "abyss": abyss},
    }


class AbyssImportTests(unittest.TestCase):
    def test_total_and_observed_stars_with_original_period_and_times(self):
        doc = export({"rotation_id": 27, "rotation_mode_end_time": 1700086400,
                      "overview": {"total_star": 12},
                      "rotation_mode_info": [{"star_num": 3}, {}, {"star_num": 3}]})
        doc["promilia"]["export_revision"] = 3
        doc["promilia"]["coverage"]["abyss"] = {"status": "observed", "observedAt": 1700000000}
        original = deepcopy(doc)
        row, = parse_abyss(doc)
        self.assertEqual(doc, original)
        self.assertEqual((row["period"], row["stage"], row["source"]), ("27", "轮换概览", "yoyo-data"))
        self.assertRegex(row["id"], r"^[a-zA-Z0-9_-]{1,80}$")
        self.assertEqual((row["stars"], row["total_stars"], row["observed_stars"]), (12, 12, 6))
        self.assertIsNone(row["score"])
        self.assertIn("总星数 12 星", row["result"])
        self.assertIn("已观测星数 6 星", row["result"])
        self.assertEqual((row["observed_at"], row["rotation_end_time"]), (1700000000, 1700086400))
        self.assertEqual(row["date"], "2023-11-15")
        self.assertIn("期次截止（北京时间）2023-11-16", row["note"])

    def test_observed_stars_alone_do_not_become_total_or_score(self):
        doc = export({"rotation_id": "42", "rotation_mode_end_time": 1700086400,
                      "overview": None, "rotation_mode_info": [{"star_num": 2}, {}]})
        doc["exported_at"] = "2023-11-21T10:00:00+08:00"
        row, = parse_abyss(doc)
        self.assertIsNone(row["stars"])
        self.assertIsNone(row["total_stars"])
        self.assertIsNone(row["score"])
        self.assertEqual(row["observed_stars"], 2)
        self.assertEqual(row["result"], "已观测星数 2 星")
        self.assertEqual(row["date"], "")

    def test_zero_requires_explicit_evidence(self):
        for total, observed, expected in [({}, [], (None, None)),
                                         ({"total_star": 0}, [], (0, None)),
                                         ({}, [{}, {"star_num": 0}], (None, 0)),
                                         ({"total_star": 0}, [{"star_num": 0}], (0, 0))]:
            with self.subTest(expected=expected):
                row, = parse_abyss(export({"rotation_id": 4, "overview": total,
                                          "rotation_mode_info": observed}))
                self.assertEqual((row["total_stars"], row["observed_stars"]), expected)
                self.assertEqual(row["stars"], expected[0])
        # Unknown extension keys and configuration identifiers are not gameplay results.
        row, = parse_abyss(export({"rotation_id": 4, "rotation_mode_end_time": 0,
                                  "rotation_mode_info": [{"level_id": 7654321, "score": 700}]}))
        self.assertIsNone(row["score"])
        self.assertIsNone(row["observed_stars"])
        self.assertIsNone(row["rotation_end_time"])
        self.assertEqual(row["result"], "星数未观测")
        self.assertNotIn("层", row["stage"])
        self.assertNotIn("7654321", str(row))

    def test_optional_or_explicitly_unobserved_sections_have_no_rows(self):
        doc = export({"rotation_id": 4, "overview": {"total_star": 8}})
        doc["promilia"]["coverage"]["abyss"] = {"status": "unobserved"}
        self.assertEqual(parse_abyss(doc), [])
        del doc["promilia"]["coverage"]["abyss"]
        del doc["promilia"]["abyss"]
        self.assertEqual(parse_abyss(doc), [])
        del doc["promilia"]
        self.assertEqual(parse_abyss(doc), [])
        self.assertEqual(parse_abyss(export({"overview": None, "rotation_mode_info": []})), [])

    def test_snapshot_id_uses_account_period_and_evidence(self):
        doc = export({"rotation_id": 7, "overview": {"total_star": 9},
                      "rotation_mode_info": [{"star_num": 2}, {"star_num": 1}]})
        doc["account"]["uid"] = 11
        original_id = parse_abyss(doc)[0]["id"]
        equivalent = deepcopy(doc)
        equivalent["account"]["uid"] = "0011"
        section = equivalent["promilia"]["abyss"]
        section["rotation_id"] = "007"
        section["rotation_mode_info"].reverse()
        section["rotation_mode_info"].append({})
        section["rotation_mode_end_time"] = 1700086400
        equivalent["promilia"]["coverage"]["abyss"] = {"status": "observed", "observedAt": 1700000000}
        self.assertEqual(parse_abyss(equivalent)[0]["id"], original_id)
        for path, value in [(('account', 'uid'), '12'),
                            (('promilia', 'abyss', 'rotation_id'), 8),
                            (('promilia', 'abyss', 'overview'), {"total_star": 8}),
                            (('promilia', 'abyss', 'rotation_mode_info'), [{"star_num": 2}])]:
            with self.subTest(path=path):
                changed = deepcopy(doc)
                obj = changed
                for key in path[:-1]:
                    obj = obj[key]
                obj[path[-1]] = value
                self.assertNotEqual(parse_abyss(changed)[0]["id"], original_id)
        unknown = parse_abyss(export({"rotation_id": 7}))[0]
        zero = parse_abyss(export({"rotation_id": 7, "overview": {"total_star": 0}}))[0]
        self.assertNotEqual(unknown["id"], zero["id"])

    def test_malformed_envelope_raises_chinese_error(self):
        for owner, field, value in [("top", "format", "other"), ("top", "schema_version", True),
                                    ("top", "gacha", {}), ("top", "account", {"uid": 2**53}),
                                    ("top", "account", {"uid": "0000"}), ("top", "promilia", []),
                                    ("extension", "schema_version", 2), ("extension", "export_revision", True),
                                    ("extension", "export_revision", 4), ("extension", "handbook", None),
                                    ("extension", "coverage", None), ("extension", "abyss", []),
                                    ("coverage", "abyss", {"status": "other"})]:
            with self.subTest(owner=owner, field=field, value=value):
                doc = export({"rotation_id": 1})
                target = {"top": doc, "extension": doc["promilia"], "coverage": doc["promilia"]["coverage"]}[owner]
                target[field] = value
                with self.assertRaisesRegex(ValueError, r"[一-鿿]"):
                    parse_abyss(doc)

    def test_period_cannot_be_inferred_from_time_or_configuration(self):
        for section in [{"rotation_mode_end_time": 1700086400},
                        {"overview": {"total_star": 0}, "rotation_mode_info": [{"level_id": 2}]},
                        {"rotation_mode_info": [{"star_num": 0}]}]:
            with self.subTest(section=section), self.assertRaisesRegex(ValueError, "期次"):
                parse_abyss(export(section))
        for bad_id in [0, True, -1, 1.5, 2**53, "000", " 12", "１２", "A-1"]:
            with self.subTest(bad_id=bad_id), self.assertRaisesRegex(ValueError, "期次"):
                parse_abyss(export({"rotation_id": bad_id}))
        row, = parse_abyss(export({"rotation_id": "9007199254740993"}))
        self.assertEqual(row["period"], "9007199254740993")

    def test_invalid_counts_and_unsafe_sum_are_rejected(self):
        for invalid in [True, None, "1", -1, 0.5, 2**53]:
            for details in [{"overview": {"total_star": invalid}},
                            {"rotation_mode_info": [{}, {"star_num": invalid}]}]:
                with self.subTest(invalid=invalid, details=details), self.assertRaisesRegex(ValueError, "星数"):
                    parse_abyss(export({"rotation_id": 1, **details}))
        for malformed in [{"overview": []}, {"rotation_mode_info": None}, {"rotation_mode_info": [1]},
                          {"rotation_mode_info": [{"star_num": 2**53 - 1}, {"star_num": 1}]}]:
            with self.subTest(malformed=malformed), self.assertRaisesRegex(ValueError, "轮换"):
                parse_abyss(export({"rotation_id": 1, **malformed}))

    def test_observation_and_expiry_timestamps(self):
        doc = export({"rotation_id": 1, "rotation_mode_end_time": None})
        coverage = doc["promilia"]["coverage"]["abyss"] = {"status": "observed", "observedAt": 0}
        row, = parse_abyss(doc)
        self.assertEqual((row["observed_at"], row["date"], row["rotation_end_time"]), (None, "", None))
        coverage["observedAt"] = 1700000000.5
        self.assertEqual(parse_abyss(doc)[0]["observed_at"], 1700000000.5)
        # Fractional seconds just before midnight still belong to the earlier Beijing date.
        coverage["observedAt"] = 57599.9999999
        self.assertEqual(parse_abyss(doc)[0]["date"], "1970-01-01")
        for invalid in [True, "1", None, -1, float("nan"), float("inf"), 8_640_000_000_001]:
            coverage["observedAt"] = invalid
            with self.subTest(observed_at=invalid), self.assertRaisesRegex(ValueError, "观测时间"):
                parse_abyss(doc)
        del coverage["observedAt"]
        for invalid in [True, "1", 12.5, -1, 8_640_000_000_001]:
            doc["promilia"]["abyss"]["rotation_mode_end_time"] = invalid
            with self.subTest(end_time=invalid), self.assertRaisesRegex(ValueError, "截止时间"):
                parse_abyss(doc)
        doc["promilia"]["abyss"]["rotation_mode_end_time"] = 8_640_000_000_000
        self.assertIn("8640000000000", parse_abyss(doc)[0]["note"])


if __name__ == "__main__":
    unittest.main()
