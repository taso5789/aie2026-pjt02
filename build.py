"""Build a local, self-contained enrollment report. No server or API needed."""
import argparse
import json
from pathlib import Path
from zipfile import BadZipFile

from cli_output import configure_output
from data02 import load_data

HERE = Path(__file__).resolve().parent


def render(data):
    template = (HERE / "page.html").read_text(encoding="utf-8")
    for name in ("style.css", "metrics.js", "forecast.js", "view.js"):
        template = template.replace("{{" + name + "}}", (HERE / name).read_text(encoding="utf-8"))
    # JSON is data, not executable source. Escape a possible closing script tag.
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    return template.replace("{{data}}", payload)


def main():
    parser = argparse.ArgumentParser(description="募集状況のオフライン画面を再生成します。")
    parser.add_argument("source", type=Path, help="配布 ZIP、PJT02 ZIP または4つの CSV があるフォルダ")
    parser.add_argument("-o", "--output", type=Path, default=Path("dashboard.html"),
                        help="出力 HTML（既定は作業フォルダの dashboard.html）")
    args = parser.parse_args()
    output = args.output
    if output.suffix.lower() != ".html" or output.resolve() == (HERE / "page.html").resolve():
        parser.error("テンプレート以外の .html ファイルを指定してください。")
    try:
        data = load_data(args.source)
        if not any(t["days"] for t in data["terms"]):
            parser.error("募集期間に該当するデータがありません。")
        document = render(data)
        output.write_text(document, encoding="utf-8")
    except (ValueError, OSError, BadZipFile, KeyError) as exc:
        parser.error(str(exc))
    print(f"{output}  {data['asOf']} 時点  {len(data['terms'])} 募集回")
    for warning in data["warnings"]:
        print(warning)


if __name__ == "__main__":
    configure_output()
    main()
