#!/usr/bin/env python3
"""handwriting-font のスクリプトの自己テスト.

    python tests/test_handwriting_font.py

文字表の選び方 (chars.py) を試す．reportlab・OpenCV・PyMuPDF・fontTools・potrace が揃っていれば，
偽の筆跡で テンプレート → 切り出し → TTF までを通しで試す (揃っていなければ飛ばす)．
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")


def run(script, cwd, *args):
    return subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, script), *args], cwd=cwd,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


def read(cwd, rel):
    with open(os.path.join(cwd, rel), encoding="utf-8") as f:
        return [ln for ln in f.read().split("\n") if ln]


class CharsTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_text_picks_kanji_by_frequency(self):
        with open(os.path.join(self.d, "a.txt"), "w", encoding="utf-8") as f:
            f.write("山山山川川海 abc 漢字ではない㊗")
        r = run("chars.py", self.d, "--freq-text", os.path.join(self.d, "a.txt"))
        self.assertEqual(r.returncode, 0, r.stderr)
        s1, s2 = read(self.d, "data/stage1.txt"), read(self.d, "data/stage2.txt")
        for ch in "山川海漢字":
            self.assertIn(ch, s1)
            self.assertNotIn(ch, s2)
        self.assertLess(s1.index("山"), s1.index("川"))
        self.assertNotIn("㊗", s1 + s2)
        self.assertIn("あ", s1)
        self.assertGreater(len(s2), 2000)

    def test_directory_and_options(self):
        sub = os.path.join(self.d, "docs")
        os.makedirs(sub)
        with open(os.path.join(sub, "b.md"), "w", encoding="utf-8") as f:
            f.write("森林")
        r = run("chars.py", self.d, "--freq-text", sub, "--extra-chars", "龍☆", "--no-kana", "--no-alnum",
                "--no-symbols", "--no-stage2")
        self.assertEqual(r.returncode, 0, r.stderr)
        s1 = read(self.d, "data/stage1.txt")
        self.assertEqual(sorted(s1), sorted(["森", "林", "☆", "龍"]))
        self.assertEqual(read(self.d, "data/stage2.txt"), [])

    def test_nothing_to_write_is_an_error(self):
        r = run("chars.py", self.d, "--no-kana", "--no-alnum", "--no-symbols")
        self.assertNotEqual(r.returncode, 0)


def _have_pipeline():
    if not shutil.which("potrace"):
        return False
    for m in ("reportlab", "cv2", "pymupdf", "fontTools", "numpy"):
        if importlib.util.find_spec(m) is None:
            return False
    return True


@unittest.skipUnless(_have_pipeline(), "potrace などが無いので通しの試験は飛ばす")
class PipelineTest(unittest.TestCase):
    def test_fake_handwriting_to_ttf(self):
        d = tempfile.mkdtemp()
        try:
            run("chars.py", d, "--extra-chars", "山", "--no-stage2")
            for step in (["make_template.py"], ["make_fake.py", "--stage", "stage1", "--pages", "1", "--out", "fake.pdf"],
                         ["extract_cells.py", "--stage", "stage1", "--scan", "fake.pdf"], ["trace_font.py"]):
                r = run(*step[:1], d, *step[1:])
                self.assertEqual(r.returncode, 0, step[0] + "\n" + r.stdout + r.stderr)
            self.assertTrue(os.path.getsize(os.path.join(d, "out", "MyHand.ttf")) > 1000)
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
