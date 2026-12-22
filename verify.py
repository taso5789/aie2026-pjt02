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

from data02 import _read_files


HERE = Path(__file__).resolve().parent
CHANNELS = ("Paid Search", "Paid Social", "Organic Search", "Organic Social",
            "Direct", "Referral", "Unassigned")

# HTML 内のスクリプトは実行しない。JSON だけを渡し、手元の同一の集計コードを使う。
MEASURE = """
const { totals, progress } = require('./metrics.js');
const data = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const result = data.terms.map(t => ({
  id: t.id, progress: progress(t, data.asOf),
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
            yield {k: v.strip() for k, v in row.items()}

    db.executescript("""
        CREATE TABLE master(term_id TEXT PRIMARY KEY, course_name TEXT, landing_page TEXT,
                            recruitment_start TEXT, recruitment_end TEXT, target_applications INTEGER);
        CREATE TABLE apps(day TEXT, term TEXT, n INTEGER, PRIMARY KEY(term, day));
        CREATE TABLE ga(day TEXT, lp TEXT, channel TEXT, visits INTEGER, form INTEGER,
                        completed INTEGER, PRIMARY KEY(lp, day, channel));
        CREATE TABLE ads(day TEXT, term TEXT, platform TEXT, cost INTEGER);
        CREATE INDEX by_term ON ads(term, day);
    """)
    db.executemany("""
        INSERT INTO master VALUES (:term_id, :course_name, :landing_page,
                                   :recruitment_start, :recruitment_end, :target_applications)
    """, rows("course_master.csv"))
    db.executemany("INSERT INTO apps VALUES (:date, :term_id, :applications)",
                   rows("applications_daily.csv"))
    db.executemany("""
        INSERT INTO ga VALUES (
            substr(:date,1,4) || '-' || substr(:date,5,2) || '-' || substr(:date,7,2),
            :landingPage, :sessionDefaultChannelGroup, :sessions,
            :keyEvents_form_start, :keyEvents_application_submit)
    """, rows("ga4_daily.csv"))
    db.executemany("INSERT INTO ads VALUES (:date, :term_id, :platform, :cost_jpy)",
                   rows("ads_daily.csv"))
    latest, = db.execute("""
        SELECT max(day) FROM (
            SELECT day FROM apps UNION ALL SELECT day FROM ga UNION ALL SELECT day FROM ads)
    """).fetchone()
    records = db.cursor()
    records.row_factory = sqlite3.Row
    return date.fromisoformat(latest), records.execute("SELECT * FROM master").fetchall()


def window(db, master, start, stop):
    """別々の粒度で合算し、日数不足を検出する。広告は同じ日の同一媒体に複数行あり得る。"""
    days = (stop - start).days + 1
    bounds = (master["term_id"], start.isoformat(), stop.isoformat())
    apps, = db.execute("""
        SELECT CASE WHEN count(*) = ? THEN sum(n) END
        FROM apps WHERE term = ? AND day BETWEEN ? AND ?
    """, (days, *bounds)).fetchone()
    lp_bounds = (master["landing_page"], *bounds[1:])
    observed, = db.execute("""
        SELECT count(DISTINCT day) FROM ga WHERE lp = ? AND day BETWEEN ? AND ?
    """, lp_bounds).fetchone()
    complete = observed == days
    visits = db.execute("""
        SELECT channel, sum(visits), sum(form), sum(completed) FROM ga
        WHERE lp = ? AND day BETWEEN ? AND ? GROUP BY channel
    """, lp_bounds).fetchall()
    cost = dict(db.execute("""
        SELECT platform, CASE WHEN count(DISTINCT day) = ? THEN sum(cost) END
        FROM ads WHERE term = ? AND day BETWEEN ? AND ? GROUP BY platform
    """, (days, *bounds)))

    def ratio(numerator, denominator):
        return numerator / denominator if numerator is not None and denominator else None

    platforms = {"Paid Search": ("Google広告",), "Paid Social": ("Meta広告", "X広告"),
                 "all": ("Google広告", "Meta広告", "X広告")}
    result = {}
    for key in ("all", *CHANNELS):
        subset = [v for v in visits if key == "all" or key == v[0]]
        sessions, form, submit = (sum(v[i] for v in subset) if complete else None
                                  for i in (1, 2, 3))
        paid = sum(v[3] for v in subset if v[0] in platforms) if complete else None
        amounts = [cost.get(p) for p in platforms.get(key, ())]
        spend = None if None in amounts or (amounts and not complete) else sum(amounts)
        result[key] = dict(apps=apps, sessions=sessions, form=form, submit=submit,
                           paidSubmit=paid, cost=spend, cvr=ratio(submit, sessions),
                           cpa=ratio(spend, paid), formRate=ratio(form, sessions),
                           completionRate=ratio(submit, form))
    return result


def check(label, actual, expected):
    if actual != expected:
        raise ValueError(f"{label} が不一致（画面 {actual} / 元データ {expected}）")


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
        counts = {"terms": 0, "windows": 0, "values": 0}
        for m in master:
            tid = m["term_id"]
            term = terms[tid]
            target = m["target_applications"]
            start = date.fromisoformat(m["recruitment_start"])
            end = date.fromisoformat(m["recruitment_end"])
            stop = min(end, today)
            elapsed = max(0, (stop - start).days + 1)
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
                    counts["windows"] += 1
                    counts["values"] += len(values)
            apps = full["all"]["apps"]
            left = (end - stop).days
            gap = apps - target if apps is not None else None
            required = (max(0, -gap) + left - 1) // left if left and gap is not None else None
            progress = dict(apps=apps, rate=apps / target if target and apps is not None else None,
                            pace=elapsed / (elapsed + left), remaining=left, gap=gap, perDay=required)
            for key, value in progress.items():
                check(f"{tid} 進捗 {key}", measured[tid]["progress"][key], value)
            counts["values"] += len(progress)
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
    print("一致　進捗 {terms} 募集回、全期間と直近7日で計 {windows} 条件、計 {values} 値".format(**counts))


if __name__ == "__main__":
    main()
