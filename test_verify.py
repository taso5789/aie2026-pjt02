"""自作 CSV と一時フォルダだけで、生成画面の数値照合を検査する。"""

import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from build import render
from data02 import load_data
from demo import generate
from test_data02 import EXAMPLE
from verify import compare


@unittest.skipUnless(shutil.which("node"), "画面の集計には Node.js が必要です")
class TestVerify(unittest.TestCase):
    def setUp(self):
        self.source = Path(self.enterContext(TemporaryDirectory()))
        for name, text in EXAMPLE.items():
            (self.source / name).write_text(text, encoding="utf-8-sig")
        self.data = load_data(self.source)
        self.html = self.source / "report.html"

    def verify(self):
        self.html.write_text(render(self.data), encoding="utf-8")
        return compare(self.source, self.html)

    def test_zero_missing_and_partial_weeks(self):
        self.assertEqual(self.verify(), {"terms": 2, "windows": 32, "values": 332})

    def test_zero_in_place_of_missing_ad_cost_is_detected(self):
        self.data["terms"][1]["days"][0]["channels"]["Paid Search"][3] = 0
        with self.assertRaisesRegex(ValueError, "Paid Search cost"):
            self.verify()

    def test_shift_between_channels_is_detected_even_if_total_unchanged(self):
        channels = self.data["terms"][1]["days"][0]["channels"]
        channels["Direct"][0] -= 1
        channels["Referral"][0] += 1
        with self.assertRaisesRegex(ValueError, "Direct sessions"):
            self.verify()

    def test_same_totals_on_wrong_dates_are_detected(self):
        self.data["terms"][0]["days"].reverse()
        with self.assertRaisesRegex(ValueError, "日付"):
            self.verify()

    def test_recent_week_is_checked_independently(self):
        self.source = self.source / "demo"
        generate(self.source)
        self.data = load_data(self.source)
        days = self.data["terms"][0]["days"]
        days[-8]["apps"] -= 1
        days[-7]["apps"] += 1
        with self.assertRaisesRegex(ValueError, "直近7日 all apps"):
            self.verify()

    def test_stale_script_is_rejected(self):
        changed = render(self.data).replace("function totals(", "function obsolete(")
        self.html.write_text(changed, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "metrics.js"):
            compare(self.source, self.html)


if __name__ == "__main__":
    unittest.main()
