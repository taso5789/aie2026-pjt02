"""生成済み HTML の指標と、元の CSV から SQLite で別集計した値を照合する。"""

import argparse
import csv
import json
import re
import sqlite3
import subprocess
from contextlib import closing
from datetime import date, timedelta
from io import StringIO
from pathlib import Path

from cli_output import configure_output
from data02 import _read_files


HERE = Path(__file__).resolve().parent
CHANNELS = ("Paid Search", "Paid Social", "Organic Search", "Organic Social",
            "Direct", "Referral", "Unassigned")
PLATFORMS = {"Paid Search": ("Google広告",), "Paid Social": ("Meta広告", "X広告"),
             "all": ("Google広告", "Meta広告", "X広告")}
DAILY_FIELDS = ("sessions", "form", "submit", "cost")
AD_FIELDS = ("impressions", "clicks")

# HTML 内のスクリプトは実行しない。JSON だけを渡し、手元の同一の集計コードを使う。
MEASURE = """
const { totals, progress, previousComparison } = require('./metrics.js');
const data = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const result = data.terms.map(t => ({
  id: t.id, progress: progress(t, data.asOf),
  comparison: previousComparison(t, data.terms),
  windows: [t.days, t.days.slice(-7)].map(days => Object.fromEntries(
    ['all', ...data.channels].map(c => [c, totals(days, c)])
  ))
}));
process.stdout.write(JSON.stringify(result));
"""


def read_dashboard(path):
    html = path.read_text(encoding="utf-8")
    metrics = (HERE / "metrics.js").read_text(encoding="utf-8")
    if f"<script>{metrics}</script>" not in html:
        raise ValueError("画面の集計コードが metrics.js と一致しません。再生成してください")
    payloads = re.findall(r'<script id="source" type="application/json">(.*?)</script>', html, re.S)
    if len(payloads) != 1:
        raise ValueError("画面内のデータを特定できません")
    return json.loads(payloads[0])


def load_reference(db, source):
    # 共通処理は ZIP / フォルダからのバイト列取得のみ。CSV から必要な列を読み直す。
    files = _read_files(source)

    def rows(name):
        reader = csv.DictReader(StringIO(files[name].decode("utf-8-sig"), newline=""), strict=True)
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"{name} {reader.line_num} 行目の列数が一致しません")
            record = {k: v.strip() for k, v in row.items()}
            if name == "ads_daily.csv":
                for field in AD_FIELDS:
                    record.setdefault(field, None)
            yield record

    db.executescript("""
        CREATE TABLE master(term_id TEXT PRIMARY KEY, course_id TEXT, course_name TEXT, landing_page TEXT,
                            recruitment_start TEXT, recruitment_end TEXT, target_applications INTEGER);
        CREATE TABLE apps(day TEXT, term TEXT, course_id TEXT, n INTEGER, PRIMARY KEY(term, day));
        CREATE TABLE ga(day TEXT, lp TEXT, channel TEXT, visits INTEGER, form INTEGER,
                        completed INTEGER, PRIMARY KEY(lp, day, channel));
        CREATE TABLE ads(day TEXT, term TEXT, course_id TEXT, platform TEXT, cost INTEGER,
                         impressions INTEGER, clicks INTEGER);
        CREATE INDEX by_term ON ads(term, day);
    """)
    db.executemany("""
        INSERT INTO master VALUES (:term_id, :course_id, :course_name, :landing_page,
                                   :recruitment_start, :recruitment_end, :target_applications)
    """, rows("course_master.csv"))
    db.executemany("INSERT INTO apps VALUES (:date, :term_id, :course_id, :applications)",
                   rows("applications_daily.csv"))
    db.executemany("""
        INSERT INTO ga VALUES (
            substr(:date,1,4) || '-' || substr(:date,5,2) || '-' || substr(:date,7,2),
            :landingPage, :sessionDefaultChannelGroup, :sessions,
            :keyEvents_form_start, :keyEvents_application_submit)
    """, rows("ga4_daily.csv"))
    db.executemany("""
        INSERT INTO ads VALUES (:date, :term_id, :course_id, :platform, :cost_jpy, :impressions, :clicks)
    """, rows("ads_daily.csv"))
    check_daily_sources(db)
    latest, = db.execute("""
        SELECT max(day) FROM (
            SELECT day FROM apps UNION ALL SELECT day FROM ga UNION ALL SELECT day FROM ads)
    """).fetchone()
    records = db.cursor()
    records.row_factory = sqlite3.Row
    return date.fromisoformat(latest), records.execute("SELECT * FROM master").fetchall()


def check_daily_sources(db):
    """募集回ごとの集計で除外される行も含めて、日次表とマスタを照合する。"""
    mismatch = db.execute("""
        WITH daily(file, day, term, course_id) AS (
            SELECT 'applications_daily.csv', day, term, course_id FROM apps
            UNION ALL SELECT 'ads_daily.csv', day, term, course_id FROM ads
        )
        SELECT d.file, d.day, d.term, d.course_id, m.course_id
        FROM daily d LEFT JOIN master m ON d.term = m.term_id
        WHERE m.term_id IS NULL OR d.course_id <> m.course_id
           OR d.day NOT BETWEEN m.recruitment_start AND m.recruitment_end
        LIMIT 1
    """).fetchone()
    if mismatch:
        file, day, term, course, expected = mismatch
        if course != expected:
            raise ValueError(f"{file} {day} 募集回 {term} と講座 ID {course} がマスタと一致しません")
        raise ValueError(f"{file} {day} が募集回 {term} の募集期間外です")

    event = db.execute("""
        SELECT day, lp, channel FROM ga
        WHERE (form > 0 OR completed > 0) AND NOT EXISTS (
            SELECT 1 FROM master WHERE landing_page = ga.lp
            AND ga.day BETWEEN recruitment_start AND recruitment_end
        ) LIMIT 1
    """).fetchone()
    if event:
        day, lp, channel = event
        raise ValueError(f"ga4_daily.csv {day} {lp} {channel} に募集期間外の遷移または完了があります")


def applications(db, term, start, stop):
    apps, = db.execute("""
        SELECT CASE WHEN count(*) = ? THEN sum(n) END
        FROM apps WHERE term = ? AND day BETWEEN ? AND ?
    """, ((stop - start).days + 1, term, start.isoformat(), stop.isoformat())).fetchone()
    return apps


def window(db, master, start, stop):
    """別々の粒度で合算し、日数不足を検出する。広告は同じ日の同一媒体に複数行あり得る。"""
    days = (stop - start).days + 1
    apps = applications(db, master["term_id"], start, stop)
    bounds = (start.isoformat(), stop.isoformat())
    lp_bounds = (master["landing_page"], *bounds)
    observed, = db.execute("""
        SELECT count(DISTINCT day) FROM ga WHERE lp = ? AND day BETWEEN ? AND ?
    """, lp_bounds).fetchone()
    complete = observed == days
    visits = db.execute("""
        SELECT channel, sum(visits), sum(form), sum(completed) FROM ga
        WHERE lp = ? AND day BETWEEN ? AND ? GROUP BY channel
    """, lp_bounds).fetchall()
    # GA4 の欠測は広告費などの観測と独立。媒体ごとに、期間中の全日に行があるかを調べる。
    ads = {row[0]: row[1:] for row in db.execute("""
        SELECT platform, sum(cost),
               CASE WHEN count(impressions) = count(*) THEN sum(impressions) END,
               CASE WHEN count(clicks) = count(*) THEN sum(clicks) END
        FROM ads WHERE term = ? AND day BETWEEN ? AND ? GROUP BY platform
        HAVING count(DISTINCT day) = ?
    """, (master["term_id"], *bounds, days))}

    def ad_sum(key, index):
        if key not in PLATFORMS:
            return 0 if index == 0 else None
        values = [ads[p][index] if p in ads else None for p in PLATFORMS[key]]
        return None if None in values else sum(values)

    def ratio(numerator, denominator):
        return numerator / denominator if numerator is not None and denominator else None

    result = {}
    for key in ("all", *CHANNELS):
        subset = [v for v in visits if key == "all" or key == v[0]]
        sessions, form, submit = (sum(v[i] for v in subset) if complete else None
                                  for i in (1, 2, 3))
        paid = sum(v[3] for v in subset if v[0] in PLATFORMS) if complete else None
        spend = ad_sum(key, 0)
        result[key] = dict(apps=apps, sessions=sessions, form=form, submit=submit,
                           paidSubmit=paid, cost=spend, cvr=ratio(submit, sessions),
                           cpa=ratio(spend, paid), formRate=ratio(form, sessions),
                           completionRate=ratio(submit, form), impressions=ad_sum(key, 1),
                           clicks=ad_sum(key, 2))
    return result


def check(label, actual, expected):
    if actual != expected:
        raise ValueError(f"{label} が不一致（画面 {actual} / 元データ {expected}）")


def check_daily(db, master, day):
    """日ごとに申込実数と各チャネルの入力値を照合し、日付間の取り違えも検出する。"""
    stamp = date.fromisoformat(day["date"])
    label = f"{master['term_id']} {stamp}"
    expected = window(db, master, stamp, stamp)
    check(f"{label} apps", day["apps"], expected["all"]["apps"])
    check(f"{label} チャネル", sorted(day["channels"]), sorted(CHANNELS))
    n = 1
    for channel in CHANNELS:
        fields = DAILY_FIELDS + (AD_FIELDS if channel in PLATFORMS else ())
        actual = day["channels"][channel]
        check(f"{label} {channel} 項目数", len(actual), len(fields))
        for key, value in zip(fields, actual):
            check(f"{label} {channel} {key}", value, expected[channel][key])
        n += len(fields)
    return n


def previous_comparison(db, master, elapsed):
    """マスタ上の同じ講座から直近の終了回を選び、開始日からの日数を揃える。"""
    candidates = db.execute("""
        SELECT term_id, recruitment_start, recruitment_end, target_applications
        FROM master WHERE course_id = :course AND recruitment_end = (
            SELECT max(recruitment_end) FROM master
            WHERE course_id = :course AND recruitment_end < :start
        )
    """, {"course": master["course_id"], "start": master["recruitment_start"]}).fetchall()
    if not candidates:
        return None
    if len(candidates) > 1:
        # JavaScript の既定のソート順に合わせて UTF-16 のコード単位で比較する。
        ids = sorted((row[0] for row in candidates), key=lambda s: s.encode("utf-16-be"))
        return {"ambiguous": ids}
    tid, first, last, previous_target = candidates[0]
    length = min(elapsed, (date.fromisoformat(last) - date.fromisoformat(first)).days + 1)

    def snapshot(term, begin, target):
        start = date.fromisoformat(begin)
        apps = applications(db, term, start, start + timedelta(days=length - 1))
        return {"apps": apps, "rate": apps / target if apps is not None else None}

    current = snapshot(master["term_id"], master["recruitment_start"], master["target_applications"])
    return {"id": tid, "length": length, "current": current,
            "previous": snapshot(tid, first, previous_target)}


def compare(source, dashboard):
    data = read_dashboard(dashboard)
    with closing(sqlite3.connect(":memory:")) as db:
        today, master = load_reference(db, source)
        check("集計日", data["asOf"], today.isoformat())
        check("チャネル", sorted(data["channels"]), sorted(CHANNELS))
        check("募集回", sorted(t["id"] for t in data["terms"]), sorted(m["term_id"] for m in master))
        proc = subprocess.run(["node", "-e", MEASURE], cwd=HERE, check=True,
                              input=json.dumps(data).encode("ascii"), stdout=subprocess.PIPE)
        measured = {row["id"]: row for row in json.loads(proc.stdout)}
        terms = {t["id"]: t for t in data["terms"]}
        counts = {"terms": 0, "windows": 0, "values": 0, "ad_values": 0,
                  "days": 0, "daily_values": 0, "course_ids": 0, "with_previous": 0,
                  "ambiguous_previous": 0}
        for m in master:
            tid = m["term_id"]
            term = terms[tid]
            target = m["target_applications"]
            start = date.fromisoformat(m["recruitment_start"])
            end = date.fromisoformat(m["recruitment_end"])
            stop = min(end, today)
            elapsed = max(0, (stop - start).days + 1)
            check(f"{tid} 講座 ID", term["courseId"], m["course_id"])
            counts["course_ids"] += 1
            check(f"{tid} 講座名", term["name"], m["course_name"])
            check(f"{tid} 目標", term["target"], target)
            check(f"{tid} 募集期間", [term["start"], term["end"]], [start.isoformat(), end.isoformat()])
            check(f"{tid} 日付", [d["date"] for d in term["days"]],
                  [(start + timedelta(days=i)).isoformat() for i in range(elapsed)])
            if not elapsed:
                continue
            counts["terms"] += 1
            full = window(db, m, start, stop)
            recent = window(db, m, max(start, stop - timedelta(days=6)), stop)
            for i, ref in enumerate((full, recent)):
                for channel, values in ref.items():
                    actual = measured[tid]["windows"][i][channel]
                    for key, value in values.items():
                        label = ("全期間", "直近7日")[i]
                        check(f"{tid} {label} {channel} {key}", actual[key], value)
                        counts["ad_values" if key in AD_FIELDS else "values"] += 1
                    counts["windows"] += 1
            apps = full["all"]["apps"]
            left = (end - stop).days
            gap = apps - target if apps is not None else None
            required = (max(0, -gap) + left - 1) // left if left and gap is not None else None
            progress = dict(apps=apps, rate=apps / target if target and apps is not None else None,
                            pace=elapsed / (elapsed + left), remaining=left, gap=gap, perDay=required)
            for key, value in progress.items():
                check(f"{tid} 進捗 {key}", measured[tid]["progress"][key], value)
            counts["values"] += len(progress)
            for day in term["days"]:
                counts["daily_values"] += check_daily(db, m, day)
                counts["days"] += 1
            previous = previous_comparison(db, m, elapsed)
            check(f"{tid} 前回比較", measured[tid]["comparison"], previous)
            if previous is not None:
                counts["ambiguous_previous" if "ambiguous" in previous else "with_previous"] += 1
        if not counts["terms"]:
            raise ValueError("照合対象の募集回がありません")
        return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="4 CSV のフォルダまたは配布 ZIP")
    parser.add_argument("dashboard", type=Path, nargs="?", default=Path("dashboard.html"),
                        help="照合する HTML（既定は作業フォルダの dashboard.html）")
    args = parser.parse_args()
    try:
        counts = compare(args.source, args.dashboard)
    except (ValueError, KeyError, OSError, csv.Error, sqlite3.Error, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print("一致　進捗 {terms} 募集回と期間別 {windows} 条件で計 {values} 値".format(**counts))
    print("追加照合　期間別の広告表示・クリック {ad_values} 値、延べ {days} 日の日別データ "
          "{daily_values} 値、講座 ID {course_ids} 件、前回比較 {terms} 件（前回あり "
          "{with_previous} 件、候補重複で保留 {ambiguous_previous} 件）".format(**counts))


if __name__ == "__main__":
    configure_output()
    main()
