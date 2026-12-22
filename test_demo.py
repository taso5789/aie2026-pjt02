"""架空データの再現性とダッシュボード用の入力条件を確認する。"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from data02 import CHANNELS, FILES, load_data
from demo import generate


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())) / "demo"

    def test_previous_and_active_terms_with_both_pace_outcomes(self):
        generate(self.folder)
        data = load_data(self.folder)
        self.assertEqual(data["asOf"], "2030-02-25")
        self.assertEqual(len(data["terms"]), 10)
        active = [t for t in data["terms"] if t["end"] >= data["asOf"]]
        past = [t for t in data["terms"] if t["end"] < data["asOf"]]
        self.assertEqual(len(active), 5)
        self.assertCountEqual([t["name"] for t in active], [t["name"] for t in past])
        self.assertTrue(all(len(t["days"]) == 84 for t in past))
        self.assertTrue(all(len(t["days"]) == 56 for t in active))
        rates = [sum(d["apps"] for d in t["days"]) / t["target"] for t in active]
        self.assertLess(min(rates), 56 / 84)
        self.assertGreater(max(rates), 56 / 84)

    def test_single_platform_gap_retains_search_and_all_traffic(self):
        generate(self.folder)
        data = load_data(self.folder)
        self.assertEqual(len(data["warnings"]), 1)
        self.assertIn("LAB05-2030 2030-01-17", data["warnings"][0])
        term = next(t for t in data["terms"] if t["id"] == "LAB05-2030")
        channels = term["days"][16]["channels"]
        self.assertIsNone(channels["Paid Social"][3])
        self.assertGreater(channels["Paid Search"][3], 0)
        self.assertTrue(all(channels[c][0] > 0 for c in CHANNELS))

    def test_scale_and_repeatability(self):
        generate(self.folder, scale=2)
        other = self.folder.parent / "copy"
        generate(other, scale=2)
        self.assertEqual(len(load_data(other)["terms"]), 20)
        for filename in FILES:
            self.assertEqual((self.folder / filename).read_bytes(), (other / filename).read_bytes())

    def test_reject_bad_scale_and_existing_destination(self):
        for value in (0, 11, 1.5):
            with self.assertRaises(ValueError):
                generate(self.folder, scale=value)
        self.assertFalse(self.folder.exists())
        self.folder.mkdir()
        master = self.folder / "course_master.csv"
        master.write_bytes(b"keep me")
        with self.assertRaises(FileExistsError):
            generate(self.folder)
        self.assertEqual(master.read_bytes(), b"keep me")
        self.assertEqual(list(self.folder.iterdir()), [master])


if __name__ == "__main__":
    unittest.main()
