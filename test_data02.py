"""配布物や外部サービスに依存しない PJT02 の読込テスト。"""

import json
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from data02 import load_data


MASTER = "course_master.csv"
GA4 = "ga4_daily.csv"
APPS = "applications_daily.csv"
ADS = "ads_daily.csv"
EXAMPLE = {
    MASTER: """term_id,course_id,course_name,landing_page,recruitment_start,recruitment_end,target_applications
t1,c1,講座テスト,/demo/,2024-02-28,2024-02-29,15
t2,c1,講座テスト,/demo/,2024-03-01,2024-03-10,25
""",
    GA4: """date,landingPage,sessionDefaultChannelGroup,sessions,keyEvents_form_start,keyEvents_application_submit
20240301,/demo/,Direct,20,5,2
20240228,/demo/,Paid Social,18,4,3
20240228,/demo/,Direct,8,1,1
20240227,/demo/,Direct,999,0,0
""",
    APPS: """date,course_id,term_id,applications
2024-02-28,c1,t1,2
2024-03-01,c1,t2,0
""",
    ADS: """date,course_id,term_id,platform,campaign_name,cost_jpy
2024-02-28,c1,t1,Google広告,t1_検索,0
2024-02-28,c1,t1,Meta広告,t1_SNS,44
2024-02-28,c1,t1,Meta広告,t1_新規,2
2024-02-28,c1,t1,X広告,t1_SNS,5
""",
}


class TestData02(unittest.TestCase):
    def setUp(self):
        self.source = Path(self.enterContext(TemporaryDirectory()))
        for name, text in EXAMPLE.items():
            self.write(name, text)

    def write(self, name, text):
        (self.source / name).write_text(text, encoding="utf-8-sig")

    def test_period_is_inclusive_and_bounded_by_as_of(self):
        data = load_data(self.source)
        self.assertEqual(data["asOf"], "2024-03-01")
        first, second = data["terms"]
        self.assertEqual(first["target"], 15)
        self.assertEqual(first["courseId"], second["courseId"])
        self.assertEqual([d["date"] for d in first["days"]], ["2024-02-28", "2024-02-29"])
        self.assertEqual(second["end"], "2024-03-10")
        self.assertEqual([d["date"] for d in second["days"]], ["2024-03-01"])
        self.assertEqual(second["days"][0]["channels"]["Direct"], [20, 5, 2, 0])
        self.assertEqual(second["days"][0]["apps"], 0)

    def test_ga4_visits_outside_periods_and_events_on_all_boundaries(self):
        self.write(GA4, EXAMPLE[GA4] +
                   "20240229,/demo/,Direct,30,7,4\n"
                   "20240310,/demo/,Direct,40,8,5\n"
                   "20240311,/demo/,Direct,50,0,0\n")
        data = load_data(self.source)
        self.assertEqual(data["asOf"], "2024-03-11")
        first, second = data["terms"]
        for term, starts, ends in ((first, [8, 1, 1], [30, 7, 4]),
                                   (second, [20, 5, 2], [40, 8, 5])):
            self.assertEqual(term["days"][0]["channels"]["Direct"][:3], starts)
            self.assertEqual(term["days"][-1]["channels"]["Direct"][:3], ends)

    def test_ga4_wrong_year_reports_csv_line_even_if_other_channels_remain(self):
        self.write(GA4, EXAMPLE[GA4].replace("20240228,/demo/,Paid Social",
                                             "\n20230228,/demo/,Paid Social"))
        with self.assertRaisesRegex(ValueError,
                                    r"ga4_daily\.csv 4 行目.*2023-02-28 /demo/ Paid Social.*募集期間外"):
            load_data(self.source)

    def test_ga4_event_in_gap_rejected_even_while_other_lp_is_recruiting(self):
        self.write(MASTER, EXAMPLE[MASTER].replace("2024-02-29", "2024-02-28") +
                   "t3,c2,別の講座,/other/,2024-02-29,2024-03-01,15\n")
        for forms, submits in ((1, 0), (0, 1)):
            with self.subTest(forms=forms, submits=submits):
                self.write(GA4, EXAMPLE[GA4] + f"20240229,/demo/,Direct,8,{forms},{submits}\n")
                with self.assertRaisesRegex(ValueError, fr"募集期間外.*フォーム遷移 {forms} 件、申込完了 {submits} 件"):
                    load_data(self.source)

    def test_real_applications_are_not_allocated_or_inflated(self):
        data = load_data(self.source)
        day = data["terms"][0]["days"][0]
        self.assertEqual(day["apps"], 2)
        self.assertEqual(sum(row[2] for row in day["channels"].values()), 4)
        self.assertEqual(set(day["channels"]), set(data["channels"]))
        self.assertEqual(day["channels"]["Paid Social"], [18, 4, 3, 51, None, None])
        self.assertEqual(day["channels"]["Paid Search"], [0, 0, 0, 0, None, None])

    def test_missing_day_is_not_zero(self):
        data = load_data(self.source)
        absent = data["terms"][0]["days"][1]
        self.assertIsNone(absent["apps"])
        self.assertEqual(absent["channels"]["Paid Search"], [None] * 6)
        self.assertEqual(absent["channels"]["Direct"], [None, None, None, 0])
        warnings = "\n".join(data["warnings"])
        self.assertIn("2024-02-29 GA4", warnings)
        self.assertIn("2024-02-29 申込", warnings)
        self.assertIn("2024-03-01 広告 3 媒体", warnings)

    def test_missing_single_platform_preserves_ga4_and_other_costs(self):
        self.write(ADS, EXAMPLE[ADS].split("2024-02-28,c1,t1,X広告")[0])
        data = load_data(self.source)
        channels = data["terms"][0]["days"][0]["channels"]
        self.assertEqual(channels["Paid Social"], [18, 4, 3, None, None, None])
        self.assertEqual(channels["Paid Search"][3], 0)
        self.assertIn("2024-02-28 広告 1 媒体（X広告）", "\n".join(data["warnings"]))

    def test_nested_zip_is_equivalent_and_stays_in_memory(self):
        inner = BytesIO()
        with ZipFile(inner, "w") as z:
            for name, text in EXAMPLE.items():
                z.writestr("subdir/" + name, text.encode())
        path = self.source / "bundle.zip"
        with ZipFile(path, "w") as z:
            z.writestr("配布/PJT02_サンプル.zip", inner.getvalue())
            z.writestr("配布/PJT04_サンプル.zip", b"other")
        data = load_data(path)
        self.assertEqual(json.loads(json.dumps(data, allow_nan=False)), load_data(self.source))
        self.assertEqual(set(p.name for p in self.source.iterdir()), {*EXAMPLE, path.name})
        path.write_bytes(inner.getvalue())
        self.assertEqual(load_data(path), data)

    def test_ambiguous_or_corrupt_archive_rejected(self):
        path = self.source / "broken.zip"
        path.write_bytes(b"invalid")
        with self.assertRaisesRegex(ValueError, "ZIP"):
            load_data(path)
        with ZipFile(path, "w") as z:
            z.writestr("PJT02_A.zip", b"")
            z.writestr("PJT02_B.zip", b"")
        with self.assertRaisesRegex(ValueError, "検出 2 件"):
            load_data(path)

    def test_empty_daily_tables_rejected(self):
        for name in (GA4, APPS, ADS):
            self.write(name, EXAMPLE[name].splitlines()[0] + "\n")
        with self.assertRaisesRegex(ValueError, "日次データ"):
            load_data(self.source)

    def test_latest_observation_may_be_in_only_one_table(self):
        self.write(APPS, EXAMPLE[APPS] + "2024-03-02,c1,t2,1\n")
        data = load_data(self.source)
        self.assertEqual(data["asOf"], "2024-03-02")
        day = data["terms"][1]["days"][-1]
        self.assertEqual((day["date"], day["apps"]), ("2024-03-02", 1))
        self.assertEqual(day["channels"]["Paid Social"], [None] * 6)

    def test_ga4_outage_keeps_platform_measures_across_campaigns(self):
        self.write(GA4, "\n".join(r for r in EXAMPLE[GA4].splitlines() if not r.startswith("20240228")))
        rows = EXAMPLE[ADS].splitlines()
        self.write(ADS, "\n".join([rows[0] + ",impressions,clicks"] +
                                  [r + ",200,4" for r in rows[1:]]))
        day = load_data(self.source)["terms"][0]["days"][0]
        self.assertEqual(day["channels"]["Paid Social"], [None, None, None, 51, 600, 12])
        self.assertEqual(day["channels"]["Paid Search"], [None, None, None, 0, 200, 4])
        self.assertEqual(day["apps"], 2)

    def test_ad_count_columns_are_validated_if_present(self):
        header, row = EXAMPLE[ADS].splitlines()[:2]
        for key in ("impressions", "clicks"):
            self.write(ADS, f"{header},{key}\n{row},-1\n")
            with self.assertRaisesRegex(ValueError, key):
                load_data(self.source)

    def test_duplicate_keys_rejected_in_all_four_tables(self):
        for name, text in EXAMPLE.items():
            with self.subTest(file=name):
                self.write(name, text + text.splitlines()[1] + "\n")
                with self.assertRaisesRegex(ValueError, "重複"):
                    load_data(self.source)
                self.write(name, text)

    def test_malformed_values_and_ambiguous_references_rejected(self):
        cases = [
            (MASTER, "target_applications", "unknown"),
            (MASTER, ",15\n", ",0\n"),
            (MASTER, "course_name", "term_id"),
            (MASTER, "2024-03-01", "2024-02-29"),  # LP の重複
            (MASTER, "2024-03-10", "2024-02-28"),
            (GA4, "20240301", "2024-03-01"),
            (GA4, "20240301", "20240230"),
            (GA4, "/demo/", "/unknown/"),
            (GA4, "Direct", "Other"),
            (GA4, "20,5", "-1,5"),
            (APPS, "2024-02-28", "20240228"),
            (APPS, "2024-02-28", "2024-03-01"),
            (APPS, "t1,2", "t1,2.5"),
            (APPS, "t1,2", "t1,"),
            (APPS, "t1,2", "t1,2,3"),
            (APPS, "t1,2", "t1"),
            (APPS, "c1,t1", "c2,t1"),
            (APPS, "c1,t1", "c1,t3"),
            (ADS, "Meta広告", "未知の媒体"),
            (ADS, "t1_新規,2", "t1_新規,-2"),
        ]
        for name, before, after in cases:
            with self.subTest(file=name, change=after):
                self.write(name, EXAMPLE[name].replace(before, after, 1))
                with self.assertRaises(ValueError):
                    load_data(self.source)
                self.write(name, EXAMPLE[name])


if __name__ == "__main__":
    unittest.main()
