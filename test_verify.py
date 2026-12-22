"""自作 CSV と一時フォルダだけで、生成画面の数値照合を検査する。"""

import shutil
import sqlite3
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from build import render
from data02 import load_data
from demo import generate
from test_data02 import ADS, APPS, EXAMPLE, GA4, MASTER
from verify import compare, load_reference, previous_comparison, window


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
        self.assertEqual(self.verify(), {"terms": 2, "windows": 32, "values": 332, "ad_values": 64,
                                         "days": 3, "daily_values": 99, "course_ids": 2,
                                         "with_previous": 1, "ambiguous_previous": 0})

    def test_source_daily_ids_are_checked_before_aggregation(self):
        self.html.write_text(render(self.data), encoding="utf-8")
        for name in (APPS, ADS):
            for changed in ("c2,t1", "c1,unknown"):
                with self.subTest(file=name, changed=changed):
                    text = EXAMPLE[name].replace("c1,t1", changed, 1)
                    (self.source / name).write_text(text, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, f"{name} .*講座 ID"):
                        compare(self.source, self.html)
            (self.source / name).write_text(EXAMPLE[name], encoding="utf-8")

    def test_daily_rows_outside_term_are_detected_even_if_totals_match(self):
        for name in (APPS, ADS):
            with self.subTest(file=name):
                extra = EXAMPLE[name].splitlines()[1].replace("2024-02-28", "2024-02-27")
                (self.source / name).write_text(EXAMPLE[name] + extra, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, f"{name} .*募集期間外"):
                    self.verify()
                (self.source / name).write_text(EXAMPLE[name], encoding="utf-8")

    def test_only_visits_are_allowed_outside_ga_term(self):
        # 募集開始前にアクセスだけがある元の行は有効。
        self.verify()
        for events in ("1,0", "0,1"):
            with self.subTest(events=events):
                ga = EXAMPLE[GA4].replace("999,0,0", f"999,{events}")
                (self.source / GA4).write_text(ga, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "ga4_daily.csv 2024-02-27 /demo/ Direct .*募集期間外"):
                    self.verify()

    def test_ga_gap_preserves_daily_and_weekly_ads(self):
        self.source = self.source / "demo"
        generate(self.source)
        ga = self.source / GA4
        lines = ga.read_text(encoding="utf-8").splitlines(keepends=True)
        ga.write_text("".join(row for row in lines if not row.startswith("20300225,/demo/LAB01/")),
                      encoding="utf-8")
        self.data = load_data(self.source)
        with closing(sqlite3.connect(":memory:")) as db:
            end, master = load_reference(db, self.source)
            term = next(m for m in master if m["term_id"] == "LAB01-2030")
            for start in (end, date(2030, 2, 19)):
                all_channels = window(db, term, start, end)["all"]
                for key in ("cost", "impressions", "clicks", "apps"):
                    self.assertGreater(all_channels[key], 0)
                for key in ("sessions", "submit", "paidSubmit", "cpa", "cvr"):
                    self.assertIsNone(all_channels[key])
        self.assertEqual(self.verify()["values"], 1660)
        term = next(t for t in self.data["terms"] if t["id"] == "LAB01-2030")
        term["days"][-1]["channels"]["Paid Search"][3] = None
        with self.assertRaisesRegex(ValueError, "all cost"):
            self.verify()

    def test_missing_ad_day_preserves_ga(self):
        with closing(sqlite3.connect(":memory:")) as db:
            end, master = load_reference(db, self.source)
            row = window(db, master[1], end, end)["all"]
            self.assertEqual(row["submit"], 2)
            self.assertEqual(row["cvr"], 0.1)
            for key in ("cost", "impressions", "clicks", "cpa"):
                self.assertIsNone(row[key])

    def test_only_one_optional_column_and_incomplete_platforms(self):
        rows = EXAMPLE[ADS].splitlines()
        ads = [rows[0] + ",clicks"] + [line + ",3" for line in rows[1:] if "X広告" not in line]
        (self.source / ADS).write_text("\n".join(ads), encoding="utf-8")
        self.data = load_data(self.source)
        self.verify()
        channels = self.data["terms"][0]["days"][0]["channels"]
        self.assertEqual(channels["Paid Search"][3:], [0, None, 3])
        self.assertEqual(channels["Paid Social"][3:], [None, None, None])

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

    def test_swap_preserving_week_and_total_is_detected(self):
        self.source = self.source / "demo"
        generate(self.source)
        self.data = load_data(self.source)
        first, second = self.data["terms"][1]["days"][:2]
        for key, index in (("apps", None), ("sessions", 0), ("impressions", 4), ("clicks", 5)):
            with self.subTest(field=key):
                if index is None:
                    a, b, index = first, second, "apps"
                else:
                    a, b = (d["channels"]["Paid Search"] for d in (first, second))
                self.assertNotEqual(a[index], b[index])
                a[index], b[index] = b[index], a[index]
                with self.assertRaisesRegex(ValueError, f"2030-01-01 .*{key}"):
                    self.verify()
                a[index], b[index] = b[index], a[index]

    def test_course_id_is_verified_against_master(self):
        self.data["terms"][1]["courseId"] = "wrong"
        with self.assertRaisesRegex(ValueError, "講座 ID"):
            self.verify()

    def test_same_elapsed_days_and_unexpected_previous_id(self):
        with closing(sqlite3.connect(":memory:")) as db:
            _, master = load_reference(db, self.source)
            self.assertIsNone(previous_comparison(db, master[0], 2))
            expected = previous_comparison(db, master[1], 1)
        self.assertEqual(expected, {"id": "t1", "length": 1,
                                    "current": {"apps": 0, "rate": 0},
                                    "previous": {"apps": 2, "rate": 2/15}})
        with patch("verify.previous_comparison", side_effect=[None, {**expected, "id": "wrong"}]):
            with self.assertRaisesRegex(ValueError, "t2 前回比較"):
                self.verify()

    def test_tied_latest_end_is_not_resolved_by_csv_order(self):
        header, first, current = EXAMPLE[MASTER].splitlines()
        other = first.replace("t1,", "t0,").replace("/demo/", "/other/")
        apps = EXAMPLE[APPS].replace("t2,0", "t2,10") + "2024-02-28,c1,t0,16\n"
        (self.source / APPS).write_text(apps, encoding="utf-8")
        for rows in ((first, other), (other, first)):
            with self.subTest(first=rows[0]):
                text = "\n".join((header, *rows, current))
                (self.source / MASTER).write_text(text, encoding="utf-8")
                self.data = load_data(self.source)
                counts = self.verify()
                self.assertEqual(counts["with_previous"], 0)
                self.assertEqual(counts["ambiguous_previous"], 1)
                with closing(sqlite3.connect(":memory:")) as db:
                    _, master = load_reference(db, self.source)
                    self.assertEqual(previous_comparison(db, master[-1], 1), {"ambiguous": ["t0", "t1"]})

    def test_ambiguous_ids_match_javascript_utf16_order(self):
        header, first, current = EXAMPLE[MASTER].splitlines()
        extra = [first.replace("t1,", f"{tid},").replace("/demo/", f"/{tid}/")
                 for tid in ("\ue000", "\U00010000")]
        text = "\n".join((header, first, *extra, current))
        (self.source / MASTER).write_text(text, encoding="utf-8")
        self.data = load_data(self.source)
        with closing(sqlite3.connect(":memory:")) as db:
            _, master = load_reference(db, self.source)
            self.assertEqual(previous_comparison(db, master[-1], 1),
                             {"ambiguous": ["t1", "\U00010000", "\ue000"]})
        self.assertEqual(self.verify()["ambiguous_previous"], 1)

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
