"""日本語を出せない既定のコードページで、一連のコマンドをパイプ出力する。"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class TestCli(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(TemporaryDirectory()))

    def command(self, script, *args, expected=0):
        result = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve().with_name(script)), *args],
            cwd=self.work, env={**os.environ, "PYTHONIOENCODING": "cp1252"},
            capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, expected, result.stderr)
        return result.stderr if expected else result.stdout

    def test_generate_and_build(self):
        self.assertIn("架空データ", self.command("demo.py"))
        self.assertIn("募集回", self.command("build.py", "demo_data"))
        self.assertTrue((self.work / "dashboard.html").is_file())
        self.assertIn("出力先が既に存在", self.command("demo.py", expected=2))

    @unittest.skipUnless(shutil.which("node"), "照合には Node.js が必要です")
    def test_verify(self):
        self.command("demo.py")
        self.command("build.py", "demo_data")
        message = self.command("verify.py", "demo_data", "dashboard.html")
        self.assertIn("一致", message)
        self.assertIn("前回比較", message)
