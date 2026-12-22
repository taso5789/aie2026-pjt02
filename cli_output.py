"""コマンドの日本語メッセージを端末とファイルの両方に出力する。"""
import sys


def configure_output():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            # リダイレクト時は Windows の既定のコードページに依存しない。
            encoding = stream.encoding if stream.isatty() else "utf-8"
            stream.reconfigure(encoding=encoding, errors="backslashreplace")
