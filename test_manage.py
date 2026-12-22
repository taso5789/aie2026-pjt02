"""運用画面と同じ編集・保存処理を、GUI と配布物に依存せずに検証する。"""
import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from data02 import _read_files, load_data
from manage import edit_master, replace_daily, save_snapshot
from test_data02 import APPS, EXAMPLE, GA4, MASTER


NEW = {
    "course_id": "c2", "course_name": "写真,入門", "landing_page": "/photo/",
    "term_id": "photo-01", "term_name": "春", "recruitment_start": "2024-03-01",
    "recruitment_end": "2024-03-10", "course_start": "2024-03-18",
    "target_applications": "50", "ad_budget_jpy": "12000",
}


class TestOperations(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.root / "input"
        self.source.mkdir()
        for name, text in EXAMPLE.items():
            (self.source / name).write_text(text, encoding="utf-8-sig")
        self.original = _read_files(self.source)

    def test_new_version_persists_without_changing_original(self):
        updated = edit_master(self.original, {"target_applications": "80"}, "t1")
        first, result = save_snapshot(updated, self.root)
        self.assertEqual([t["target"] for t in result["terms"]], [80, 25])
        self.assertEqual(load_data(first), result)
        self.assertIn("講座テスト", (first / "dashboard.html").read_text(encoding="utf-8"))
        second, _ = save_snapshot(_read_files(first), self.root)
        self.assertNotEqual(first, second)
        self.assertEqual(_read_files(second), _read_files(first))
        self.assertEqual(_read_files(self.source), self.original)
        self.assertEqual(load_data(self.source)["terms"][0]["target"], 15)

    def test_add_course_and_refresh_daily_tables(self):
        fields = edit_master(self.original, NEW)
        with (self.source / APPS).open("a", encoding="utf-8") as stream:
            stream.write("2024-03-01,c2,photo-01,17\n")
        with (self.source / GA4).open("a", encoding="utf-8") as stream:
            stream.write("20240301,/photo/,Direct,100,50,16\n")
        updated = replace_daily(fields, self.source)
        self.assertEqual(updated[MASTER], fields[MASTER])
        target, _ = save_snapshot(updated, self.root)
        new_term = load_data(target)["terms"][-1]
        self.assertEqual(new_term["name"], "写真,入門")
        self.assertEqual(new_term["target"], 50)
        day, = new_term["days"]
        self.assertEqual(day["apps"], 17)
        self.assertEqual(day["channels"]["Direct"], [100, 50, 16, 0])

    def test_full_master_preserves_optional_fields(self):
        master = self.source / MASTER
        with master.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(NEW))
            writer.writeheader()
            writer.writerow(NEW)
        files = edit_master(_read_files(self.source), {"target_applications": "71"}, "photo-01")
        self.assertIn(b"2024-03-18,71,12000", files[MASTER])
        for bad in [{"course_start": "20240318"}, {"ad_budget_jpy": "-1"}]:
            with self.assertRaises(ValueError):
                edit_master(files, {**NEW, "term_id": "different", "landing_page": "/new/", **bad})

    def test_invalid_edit_is_rejected(self):
        for bad in [{"term_id": "t2"}, {"landing_page": "/demo/"}, {"course_name": "=1+2"},
                    {"recruitment_start": "2024-02-30"}, {"recruitment_end": "2024-02-29"}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                edit_master(self.original, {**NEW, **bad})
        for value in ("", "1.4", "-1", "0", "１２"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                edit_master(self.original, {"target_applications": value}, "t1")
        with self.assertRaisesRegex(ValueError, "募集回"):
            edit_master(self.original, {"target_applications": "5"}, "unknown")

    def test_incomplete_daily_folder_leaves_master_intact(self):
        with self.assertRaises(FileNotFoundError):
            replace_daily(self.original, self.root)
        self.assertEqual(_read_files(self.source), self.original)

    def test_failed_validation_or_render_leaves_no_partial_report(self):
        with self.assertRaises(ValueError):
            save_snapshot({**self.original, GA4: b"bad row"}, self.root)
        with patch("manage.render", side_effect=OSError("render failed")), self.assertRaises(OSError):
            save_snapshot(self.original, self.root)
        self.assertEqual(list(self.root.iterdir()), [self.source])
        self.assertEqual(_read_files(self.source), self.original)


if __name__ == "__main__":
    unittest.main()
