"""生成、初回描画、期間・チャネル変更を再現可能な条件で測る。要 Playwright。"""
import argparse
import json
from math import ceil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from playwright.sync_api import sync_playwright
from manage import save_snapshot
from data02 import _read_files


def summary(samples):
    return {"n": len(samples), "median_ms": round(median(samples), 2),
            "p95_ms": round(sorted(samples)[ceil(0.95 * len(samples)) - 1], 2)}


# 変更イベントを発行してから、次の描画機会を挟む2回のフレームまで。
FRAMES = """() => new Promise(done => {
    requestAnimationFrame(() => requestAnimationFrame(() => done(performance.now())));
})"""
CHANGE = """async index => {
    const select = document.getElementById("channel");
    const start = performance.now();
    if (index % 2) {
        select.selectedIndex = (select.selectedIndex + 1) % select.options.length;
        select.dispatchEvent(new Event("change"));
    } else {
        document.querySelectorAll("#ranges button")[(index / 2) % 3].click();
    }
    const end = await (""" + FRAMES + """)();
    return end - start;
}"""


def measure(source, browser, rounds=20):
    builds, opens, changes, errors = [], [], [], []
    page = browser.new_page(viewport={"width": 1280, "height": 960}, locale="ja-JP", offline=True)
    page.on("pageerror", lambda e: errors.append(str(e)))
    for _ in range(rounds):
        with TemporaryDirectory() as tmp:
            start = perf_counter()
            folder, data = save_snapshot(_read_files(source), Path(tmp))
            builds.append(1000 * (perf_counter() - start))
            page.goto((folder / "dashboard.html").as_uri())
            opens.append(page.evaluate(FRAMES))
            assert page.locator("#chart svg").count() == 1, "グラフが未描画です"
            assert page.locator("#channels tr").count() == len(data["channels"])
    for i in range(rounds * 3):
        changes.append(page.evaluate(CHANGE, i))
        assert page.locator("#error").is_hidden()
        assert page.locator("#chart svg").count() == 1
    page.close()
    if errors:
        raise RuntimeError(errors)
    return {"terms": len(data["terms"]), "build": summary(builds),
            "load": summary(opens), "switch": summary(changes)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, nargs="+")
    parser.add_argument("--chrome", action="store_true", help="インストール済みの Chrome で実行")
    args = parser.parse_args()
    with sync_playwright() as engine:
        browser = engine.chromium.launch(channel="chrome" if args.chrome else None)
        result = {"browser": browser.version, "runs": [measure(s, browser) for s in args.source]}
        browser.close()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
