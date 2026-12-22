"""自作データで画面操作を確認する。要 Playwright。"""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from build import render
from data02 import load_data
from demo import generate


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
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome", action="store_true", help="インストール済みの Chrome を使う")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, sync_playwright() as engine:
        browser = engine.chromium.launch(channel="chrome" if args.chrome else None)
        check(browser, Path(tmp))
        print("画面操作の確認に合格", browser.version)
        browser.close()
