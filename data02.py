"""PJT02 配布 CSV を、申込実績とチャネル指標が独立した日別データにする。"""

import csv
from collections import defaultdict
from datetime import date, timedelta
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile


CHANNELS = ("Paid Search", "Paid Social", "Organic Search", "Organic Social",
            "Direct", "Referral", "Unassigned")
ADS = {"Paid Search": ("Google広告",), "Paid Social": ("Meta広告", "X広告")}
AD_FIELDS = ("cost_jpy", "impressions", "clicks")
PLATFORMS = {platform for group in ADS.values() for platform in group}
FILES = ("course_master.csv", "ga4_daily.csv", "applications_daily.csv", "ads_daily.csv")


def _member(archive, name):
    matches = [m for m in archive.infolist() if not m.is_dir() and Path(m.filename).match(name)]
    if len(matches) != 1:
        raise ValueError(f"ZIP 内の {name} は 1 件必要です（検出 {len(matches)} 件）")
    return archive.read(matches[0])


def _read_files(source):
    if source.is_dir():
        return {name: (source / name).read_bytes() for name in FILES}
    try:
        with ZipFile(source) as bundle:
            if any(Path(n).name == FILES[0] for n in bundle.namelist()):
                return {name: _member(bundle, name) for name in FILES}
            payload = _member(bundle, "PJT02_*.zip")
        with ZipFile(BytesIO(payload)) as archive:
            return {name: _member(archive, name) for name in FILES}
    except BadZipFile as exc:
        raise ValueError("配布 ZIP を読み込めません") from exc


def _day(text, compact):
    day = date.fromisoformat(text)
    iso = day.isoformat()
    if text != (iso.replace("-", "") if compact else iso):
        raise ValueError(f"日付の書式が不正です（{text}）")
    return day


def _rows(files, name, fields, numbers, dates=("date",), *, optional_numbers=()):
    """使用する列の型を検査し、CSV の行番号と行データを返す。"""
    reader = csv.DictReader(StringIO(files[name].decode("utf-8-sig"), newline=""), strict=True)
    try:
        header = reader.fieldnames or []
        numbers = (*numbers, *(k for k in optional_numbers if k in header))
        required = (*fields, *numbers, *dates)
        missing = set(required).difference(header)
        if missing:
            raise ValueError(f"列がありません（{', '.join(sorted(missing))}）")
        if len(set(header)) != len(header) or "" in header:
            raise ValueError("列名の重複または空欄があります")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError("行の列数が一致しません")
            for field in required:
                row[field] = row[field].strip()
                if not row[field]:
                    raise ValueError(f"{field} が空欄です")
            for field in numbers:
                value = row[field]
                if not (value.isascii() and value.isdecimal()):
                    raise ValueError(f"{field} は 0 以上の整数で指定してください")
                row[field] = int(value)
            for field in dates:
                row[field] = _day(row[field], name == "ga4_daily.csv")
            yield reader.line_num, row
    except (csv.Error, ValueError) as exc:
        raise ValueError(f"{name} {reader.line_num} 行目付近: {exc}") from exc


def _master(files):
    terms = {}
    for _, row in _rows(files, "course_master.csv",
                        ("term_id", "course_id", "course_name", "landing_page"),
                        ("target_applications",), ("recruitment_start", "recruitment_end")):
        tid = row["term_id"]
        start, end = row["recruitment_start"], row["recruitment_end"]
        if tid in terms:
            raise ValueError(f"募集回 ID の重複: {tid}")
        if row["target_applications"] == 0:
            raise ValueError(f"目標申込数は1以上で指定してください: {tid}")
        if start > end:
            raise ValueError(f"募集期間が逆転しています: {tid}")
        for other in terms.values():
            if (row["landing_page"] == other["landing_page"]
                    and start <= other["recruitment_end"] and other["recruitment_start"] <= end):
                raise ValueError(f"同じ LP の募集期間が重複しています: {other['term_id']}, {tid}")
        terms[tid] = row
    if not terms:
        raise ValueError("募集回がありません")
    return terms


def _term_day(terms, row):
    tid, day = row["term_id"], row["date"]
    if tid not in terms or terms[tid]["course_id"] != row["course_id"]:
        raise ValueError(f"募集回と講座 ID がマスタと一致しません: {tid}, {row['course_id']}")
    term = terms[tid]
    if not term["recruitment_start"] <= day <= term["recruitment_end"]:
        raise ValueError(f"募集期間外の広告または申込: {tid}, {day}")
    return tid, day


def _daily(files, terms):
    periods = defaultdict(list)
    for term in terms.values():
        periods[term["landing_page"]].append((term["recruitment_start"], term["recruitment_end"]))
    ga4 = defaultdict(dict)
    metrics = ("sessions", "keyEvents_form_start", "keyEvents_application_submit")
    for line, row in _rows(files, "ga4_daily.csv", ("landingPage", "sessionDefaultChannelGroup"), metrics):
        lp, day = row["landingPage"], row["date"]
        channel = row["sessionDefaultChannelGroup"]
        if lp not in periods or channel not in CHANNELS:
            raise ValueError(f"未知の LP またはチャネル: {lp}, {channel}")
        # 募集期間外でも LP への訪問はあるが、申込フォームは閉じている。
        forms, submits = row["keyEvents_form_start"], row["keyEvents_application_submit"]
        if (forms or submits) and not any(start <= day <= end for start, end in periods[lp]):
            raise ValueError(
                f"ga4_daily.csv {line} 行目　{day} {lp} {channel} は募集期間外ですが、"
                f"フォーム遷移 {forms} 件、申込完了 {submits} 件があります。"
                "日付、LP、マスタの募集期間を確認してください。")
        if channel in ga4[lp, day]:
            raise ValueError(f"GA4 の重複: {lp}, {day}, {channel}")
        ga4[lp, day][channel] = [row["sessions"], forms, submits]

    apps = {}
    for _, row in _rows(files, "applications_daily.csv", ("term_id", "course_id"), ("applications",)):
        key = _term_day(terms, row)
        if key in apps:
            raise ValueError(f"申込の重複: {key[0]}, {key[1]}")
        apps[key] = row["applications"]

    ads = defaultdict(lambda: defaultdict(dict))
    seen = set()
    for _, row in _rows(files, "ads_daily.csv",
                        ("term_id", "course_id", "platform", "campaign_name"), ("cost_jpy",),
                        optional_numbers=("impressions", "clicks")):
        key = _term_day(terms, row)
        platform = row["platform"]
        if platform not in PLATFORMS:
            raise ValueError(f"未知の広告媒体: {platform}")
        campaign = row["date"], platform, row["campaign_name"]
        if campaign in seen:
            raise ValueError(f"広告の重複: {key[1]}, {platform}, {row['campaign_name']}")
        seen.add(campaign)
        amounts = ads[key][platform]
        for field in AD_FIELDS:
            if field in row:
                amounts[field] = amounts.get(field, 0) + row[field]
    return ga4, apps, ads


def _channels(observed, ads):
    """GA4 の観測有無によらず、対象の媒体がそろった広告指標を保持する。"""
    channels = {}
    for channel in CHANNELS:
        # GA4 は行を省略したチャネルだけゼロ。全チャネルが欠けた日は不明。
        traffic = observed.get(channel, (0, 0, 0)) if observed else (None, None, None)
        platforms = ADS.get(channel, ())
        if not platforms:
            channels[channel] = [*traffic, 0]
            continue
        values = []
        for field in AD_FIELDS:
            amounts = [ads.get(p, {}).get(field) for p in platforms]
            values.append(None if None in amounts else sum(amounts))
        channels[channel] = [*traffic, *values]
    return channels


def load_data(source: Path) -> dict:
    """配布 ZIP または CSV フォルダを読み、募集期間内の各暦日を返す。"""
    files = _read_files(source)
    terms = _master(files)
    ga4, apps, ads = _daily(files, terms)
    as_of = max((day for table in (ga4, apps, ads) for _, day in table), default=None)
    if as_of is None:
        raise ValueError("日次データがありません")

    warnings = []
    result = []
    for tid, term in terms.items():
        start, end = term["recruitment_start"], term["recruitment_end"]
        days = []
        for offset in range((min(end, as_of) - start).days + 1):
            day = start + timedelta(days=offset)
            actual = apps.get((tid, day))
            observed = ga4.get((term["landing_page"], day))
            spend = ads.get((tid, day), {})
            if actual is None:
                warnings.append(f"{tid} {day} 申込実績が未記録です。")
            if not observed:
                warnings.append(f"{tid} {day} GA4 が全チャネルで未記録です。")
            missing = sorted(PLATFORMS.difference(spend))
            if missing:
                warnings.append(f"{tid} {day} 広告 {len(missing)} 媒体（{'・'.join(missing)}）が"
                                "未記録のため、該当チャネルの費用は不明です。")
            days.append({"date": day.isoformat(), "apps": actual,
                         "channels": _channels(observed, spend)})
        result.append({"id": tid, "courseId": term["course_id"],
                       "name": term["course_name"], "start": start.isoformat(),
                       "end": end.isoformat(), "target": term["target_applications"], "days": days})
    return {"asOf": as_of.isoformat(), "channels": list(CHANNELS),
            "terms": result, "warnings": warnings}
