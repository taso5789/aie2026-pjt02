"""自作データで画面操作を確認する。要 Playwright。"""
import argparse
import csv
import re
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from build import render
from data02 import load_data
from demo import AS_OF, generate


def check_ad_totals(page, rows):
    """表示期間と広告チャネルを絞った元の広告 CSV から期待値を求める。"""
    cost = sum(int(r["cost_jpy"]) for r in rows)
    assert page.inner_text("[data-key=cpa] small") == f"広告費 {cost:,}円"
    assert page.is_visible("#adDetails")
    details = page.inner_text("#adDetails")
    for label, column in (("表示回数", "impressions"), ("クリック数", "clicks")):
        total = sum(int(r[column]) for r in rows)
        assert re.search(rf"{label}\s*{total:,}(?![\d,])", details), (label, total, details)


def check_missing_ga4(page, folder):
    # 一時デモで LAB01 の最終日だけ、GA4 の全 7 チャネルを取り込み前に除く。
    source = folder / "missing_ga4"
    generate(source)
    ga4 = source / "ga4_daily.csv"
    lines = ga4.read_text(encoding="utf-8").splitlines(keepends=True)
    prefix = f"{AS_OF:%Y%m%d},/demo/LAB01/,"
    kept = [line for line in lines if not line.startswith(prefix)]
    assert len(lines) - len(kept) == 7
    ga4.write_text("".join(kept), encoding="utf-8")

    start = (AS_OF - timedelta(days=6)).isoformat()
    end = AS_OF.isoformat()

    def week(name):
        with (source / name).open(encoding="utf-8", newline="") as stream:
            return [r for r in csv.DictReader(stream)
                    if r["term_id"] == "LAB01-2030" and start <= r["date"] <= end]

    ads = week("ads_daily.csv")
    apps = week("applications_daily.csv")
    assert len(ads) == 7 * 3 and len(apps) == 7
    html = source / "dashboard.html"
    html.write_text(render(load_data(source)), encoding="utf-8")
    page.goto(html.as_uri())
    page.locator("#terms tr", has_text="LAB01-2030").click()
    page.click("#ranges [data-count='7']")
    actual = sum(int(r["applications"]) for r in apps)
    assert f"申込実績 {actual:,} 件" in page.inner_text("#reconciliation")
    check_ad_totals(page, ads)
    assert page.inner_text("[data-key=cpa] strong") == "—"
    assert "GA4" in page.inner_text("#reason")
    page.click("#records summary")
    last = page.locator("#dailyBody tr").last
    assert last.locator("th").inner_text() == end
    last_cost = sum(int(r["cost_jpy"]) for r in ads if r["date"] == end)
    assert last.locator("td").all_inner_texts()[6:8] == [f"{last_cost:,}", "—"]

    for channel, platforms in (("Paid Search", {"Google広告"}), ("Paid Social", {"Meta広告", "X広告"})):
        page.select_option("#channel", channel)
        check_ad_totals(page, [r for r in ads if r["platform"] in platforms])
        assert page.inner_text("[data-key=cpa] strong") == "—"
    page.select_option("#channel", "Direct")
    assert page.is_hidden("#adDetails")


def check_tied_previous(page, folder, data):
    # 別 LP の過去回を同一講座にまとめ、同じ締切日の候補を2つ作る。
    terms = [{**t, "courseId": "LAB01"} if t["id"] == "LAB02-2029" else t
             for t in data["terms"]]
    for order, rows in enumerate((terms, terms[::-1])):
        html = folder / f"tied-{order}.html"
        html.write_text(render({**data, "terms": rows}), encoding="utf-8")
        page.goto(html.as_uri())
        page.locator("#terms tr", has_text="LAB01-2030").click()
        comparison = page.inner_text("#comparison")
        assert page.is_visible("#comparison") and "保留" in comparison
        assert "LAB01-2029、LAB02-2029" in comparison and "前回比" not in comparison
        page.locator("#terms tr", has_text="LAB03-2030").click()
        assert "前回比" in page.inner_text("#comparison")
        assert "保留" not in page.inner_text("#comparison")


def check(browser, folder):
    source = folder / "sample"
    generate(source)
    data = load_data(source)
    # 締切日と広告完了ゼロも同じ画面で確認する。
    first = next(t for t in data["terms"] if t["id"] == "LAB01-2030")
    first["end"] = data["asOf"]
    for d in first["days"]:
        d["channels"]["Paid Social"][2] = 0
    html = folder / "dashboard.html"
    html.write_text(render(data), encoding="utf-8")
    page = browser.new_page(offline=True, locale="ja-JP")
    page.set_default_timeout(4000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(html.as_uri())
    page.wait_for_selector("#chart svg")
    assert page.locator("#terms tr").count() == 5
    assert page.locator("#channels tr").count() == 7
    assert "56 日間" in page.inner_text("#comparison")
    assert "LAB01-2029" in page.inner_text("#comparison")
    page.click("#forecast summary")
    assert page.locator("#pastForecasts tr").count() == 5
    page.click("#forecast summary")
    initial = page.inner_text("#terms .selected")
    assert "本日締切" in initial
    page.click("#ranges button:first-child")
    page.click("#records summary")
    assert page.locator("#dailyBody tr").count() == 7
    for i, channel in enumerate(data["channels"]):
        page.select_option("#channel", channel)
        if channel == "Paid Social":
            assert "0 件のため" in page.inner_text("#reason")
            assert page.inner_text("[data-key=cpa] strong") == "—"
        assert initial == page.inner_text("#terms .selected")
        assert page.inner_text("[data-key=cvr] strong") == page.locator("#channels .conversion").nth(i).inner_text()
    page.click("[data-key=cpa]")
    assert "対象外" in page.inner_text("#chart")
    page.click("#channels tr:first-child button")
    assert page.input_value("#channel") == "Paid Search"
    for metric in ("cpa", "formRate", "completionRate", "cvr", "sessions", "form", "submit"):
        page.select_option("#trend", metric)
        assert page.locator("#chart svg").count() == 1
    page.fill("#end", "2030-01-15")
    page.locator("#end").blur()
    assert page.is_visible("#error") and page.is_hidden("#channelPanel")
    page.click("#ranges button:last-child")
    page.locator("#terms tr", has_text="LAB05-2030").click()
    assert "円" in page.inner_text("[data-key=cpa] strong")
    page.select_option("#channel", "Paid Social")
    assert page.inner_text("[data-key=cpa] strong") == "欠測"
    page.click("#ranges button:first-child")
    assert "円" in page.inner_text("[data-key=cpa] strong")
    page.check("#past")
    assert page.locator("#terms tr").count() == 10
    page.locator("#terms tr", has_text="LAB05-2029").click()
    assert page.is_hidden("#comparison")
    page.uncheck("#past")
    assert "LAB01-2030" in page.inner_text("#analysisTitle")
    for w in (320, 390, 768, 1024):
        page.set_viewport_size({"width": w, "height": 800})
        page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
        assert page.evaluate("""document.querySelector('#chart svg').viewBox.baseVal.width ===
                                document.querySelector('#chart').clientWidth""")
        assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
    check_tied_previous(page, folder, data)
    check_missing_ga4(page, folder)
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome", action="store_true", help="インストール済みの Chrome を使う")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, sync_playwright() as engine:
        browser = engine.chromium.launch(channel="chrome" if args.chrome else None)
        check(browser, Path(tmp))
        try:
            print("画面操作の確認に合格", browser.version)
        except UnicodeEncodeError:
            print("Browser checks passed", browser.version)
        browser.close()
