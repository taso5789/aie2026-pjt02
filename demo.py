"""動作確認用に、毎回同じ架空の募集データを新しいフォルダに作る。"""

import argparse
import csv
from contextlib import ExitStack
from datetime import date, timedelta
from pathlib import Path
from random import Random

from cli_output import configure_output
from data02 import ADS


AS_OF = date(2030, 2, 25)
# 講座名、目標件数、前年を100とした今年の流入量の目安
COURSES = (
    ("星空観察入門", 3400, 75),
    ("木工の基礎", 3100, 118),
    ("草花スケッチ", 3700, 97),
    ("野鳥の調べ方", 2900, 110),
    ("海辺の地形", 3200, 93),
)
BASE_SESSIONS = {
    "Paid Search": 145, "Paid Social": 110, "Organic Search": 125, "Organic Social": 92,
    "Direct": 70, "Referral": 45, "Unassigned": 21,
}
HEADERS = {
    "course_master.csv": "course_id,course_name,landing_page,term_id,term_name,"
                         "recruitment_start,recruitment_end,course_start,target_applications,ad_budget_jpy",
    "ga4_daily.csv": "date,landingPage,sessionDefaultChannelGroup,sessions,totalUsers,newUsers,"
                     "engagedSessions,keyEvents_form_start,keyEvents_application_submit",
    "applications_daily.csv": "date,course_id,term_id,applications",
    "ads_daily.csv": "date,platform,campaign_name,course_id,term_id,impressions,clicks,cost_jpy,platform_conversions",
}


def _write_term(writers, number, year):
    master, ga4 = writers["course_master.csv"], writers["ga4_daily.csv"]
    applications, ads = writers["applications_daily.csv"], writers["ads_daily.csv"]
    group, subject = divmod(number, len(COURSES))
    name, target, traffic = COURSES[subject]
    if group:
        name += f" {group + 1}組"
    course = f"LAB{number + 1:02d}"
    term, lp = f"{course}-{year}", f"/demo/{course}/"
    start, end = date(year, 1, 1), date(year, 3, 25)
    master.writerow([course, name, lp, term, f"{year}年春", start, end,
                     date(year, 4, 10), target, 1450000])

    rng = Random(term)
    for offset in range((min(AS_OF, end) - start).days + 1):
        day = start + timedelta(days=offset)
        # 週末は流入を増やす。チャネルごとに到達・フォーム遷移・申込完了を順に生成する。
        demand = (traffic if year == AS_OF.year else 100) * (1.2 if day.weekday() >= 5 else 1)
        submits = 0
        for channel, baseline in BASE_SESSIONS.items():
            sessions = round(baseline * demand / 100 * rng.uniform(0.7, 1.3))
            forms = round(sessions * rng.uniform(0.14, 0.26))
            completed = round(forms * rng.uniform(0.17, 0.33))
            submits += completed
            ga4.writerow([day.strftime("%Y%m%d"), lp, channel, sessions, int(sessions * 0.9),
                          sessions // 2, int(sessions * 0.65), forms, completed])

            platforms = ADS.get(channel, ())
            for platform in platforms:
                # 1セットにつき1行を欠落させ、検索広告の集計とSNSの欠測を同時に試せるようにする。
                if subject == 4 and day == date(AS_OF.year, 1, 17) and platform == "X広告":
                    continue
                clicks = sessions // len(platforms) + rng.randint(1, 8)
                ads.writerow([day, platform, f"{term}_{platform}", course, term,
                              clicks * 24, clicks, clicks * rng.randint(33, 57),
                              round(completed / len(platforms)) + rng.randint(0, 2)])
        # 計測外の申込や計測日のずれを模擬する。
        applications.writerow([day, course, term, max(0, submits + rng.randint(-2, 12))])


def generate(directory: Path, scale: int = 1):
    if type(scale) is not int or not 1 <= scale <= 10:
        raise ValueError("規模は1〜10の整数を指定してください。")
    directory.mkdir(parents=True, exist_ok=False)
    with ExitStack() as stack:
        writers = {}
        for filename, header in HEADERS.items():
            stream = stack.enter_context((directory / filename).open("x", encoding="utf-8", newline=""))
            writer = csv.writer(stream)
            writer.writerow(header.split(","))
            writers[filename] = writer
        for number in range(len(COURSES) * scale):
            for year in (AS_OF.year - 1, AS_OF.year):
                _write_term(writers, number, year)


if __name__ == "__main__":
    configure_output()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=Path("demo_data"),
                        help="新規フォルダ名（既定 demo_data）")
    parser.add_argument("--scale", type=int, choices=range(1, 11), default=1, help="5講座を1組とする組数")
    args = parser.parse_args()
    try:
        generate(args.directory, args.scale)
    except FileExistsError:
        parser.error("出力先が既に存在します。新しいフォルダ名を指定してください。")
    except OSError as exc:
        parser.error(str(exc))
    print(f"{args.directory} に {len(COURSES) * args.scale} 講座の架空データを作成しました。")
