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


def _have_compose():
    for m in ("reportlab", "cv2", "pymupdf", "fontTools", "numpy", "PIL"):
        if importlib.util.find_spec(m) is None:
            return False
    return True


@unittest.skipUnless(_have_compose(), "reportlab・OpenCV などが無いので組み立ての試験は飛ばす")
class ComposeTest(unittest.TestCase):
    """小さな IDS と偽の筆跡で，組み立て → 見比べの画像 → 評価の PDF → 印の読み取り を通す．"""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        d = self.d
        run("chars.py", d, "--extra-chars", "木口日月林明", "--no-kana", "--no-alnum", "--no-symbols", "--no-stage2")
        os.makedirs(os.path.join(d, "data", "ext"))
        with open(os.path.join(d, "data", "ext", "ids.txt"), "w", encoding="utf-8") as f:
            f.write("# 試験用\nU+6797\t林\t⿰木木\nU+660E\t明\t⿰日月\nU+5446\t呆\t⿱口木\nU+6772\t杲\t⿱日木\nU+6773\t杳\t⿱木日\n")
        with open(os.path.join(d, "targets.txt"), "w", encoding="utf-8") as f:
            f.write("呆杲杳\n")
        for step in (["make_template.py"], ["make_fake.py", "--stage", "stage1", "--pages", "1", "--out", "fake.pdf"],
                     ["extract_cells.py", "--stage", "stage1", "--scan", "fake.pdf"]):
            r = run(*step[:1], d, *step[1:])
            self.assertEqual(r.returncode, 0, step[0] + "\n" + r.stdout + r.stderr)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_compose_and_review(self):
        d = self.d
        r = run("compose.py", d, "--targets", "targets.txt")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        made = os.listdir(os.path.join(d, "out", "cells", "composed"))
        self.assertTrue(made, r.stdout)
        r = run("review.py", d, "sheet")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(os.path.join(d, "out", "review", "check_01.png")))
        r = run("review.py", d, "pdf", "--out", "rv.pdf", "--mark", "ok")
        self.assertEqual(r.returncode, 0, r.stderr)
        # 最初の枠にペンの印を付けて読む: 印の字は固定，同じページの残りは外す
        import json
        import pymupdf
        with open(os.path.join(d, "rv.json"), encoding="utf-8") as f:
            cells = json.load(f)["cells"]
        doc = pymupdf.open(os.path.join(d, "rv.pdf"))
        x0, y0, x1, y1 = cells[0]["rect"]
        doc[0].add_ink_annot([[(x0 + 5 + i * (x1 - x0 - 10) / 10, y0 + 5 + i * (y1 - y0 - 10) / 10) for i in range(11)]])
        doc.saveIncr()
        doc.close()
        r = run("review.py", d, "read", "rv.pdf")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.listdir(os.path.join(d, "out", "cells", "approved")), [f"U+{ord(cells[0]['ch']):04X}.bmp"])
        skip = read(d, "data/compose_skip.txt")
        self.assertEqual(sorted("".join(skip)), sorted(c["ch"] for c in cells[1:]))
        # 外した字は組み立て直さず，固定した字も組み立て直さない
        r = run("compose.py", d, "--targets", "targets.txt")
        self.assertEqual(os.listdir(os.path.join(d, "out", "cells", "composed")), [])

    def test_scraps_specks_and_join(self):
        sys.path.insert(0, SCRIPTS)
        import numpy as np
        import composelib as L
        L.PEN = 10
        # 切り口 (x=50) に接する小さな切れ端は捨て，大きな画は残す
        img = np.zeros((100, 100), np.uint8)
        img[10:90, 60:70] = 1
        img[40:45, 50:55] = 1
        out = L.drop_scraps(img, "LR", 50)
        self.assertEqual(out[40:45, 50:55].sum(), 0)
        self.assertEqual(out[10:90, 60:70].sum(), 800)
        # 浮いた小さな点は消し，本来の点 (線の太さの 2 乗の数倍) は残す
        img = np.zeros((100, 100), np.uint8)
        img[5:9, 5:9] = 1
        img[50:70, 50:70] = 1
        out = L.drop_specks(img)
        self.assertEqual(out[5:9, 5:9].sum(), 0)
        self.assertEqual(out[50:70, 50:70].sum(), 400)
        # 旁が偏の中へ食い込んでいれば離す
        left = np.zeros((100, 120), np.uint8)
        right = np.zeros((100, 120), np.uint8)
        left[10:90, 20:30] = 1
        left[10:90, 50:60] = 1
        right[30:70, 35:100] = 1
        self.assertGreater(L.interleave(left, right), L.JOIN_MAX * L.PEN)
        joined = L.join(left, right)
        self.assertGreater(joined.sum(), 0)
        cols = np.nonzero(joined[50])[0]
        self.assertEqual(L.bbox(joined), L.bbox(left | right))
        self.assertTrue(len(cols) > 0)

    def test_template_for_extra_stage_keeps_other_stages(self):
        d = self.d
        with open(os.path.join(d, "data", "extra1.txt"), "w", encoding="utf-8") as f:
            f.write("呆\n杲\n")
        r = run("make_template.py", d, "--stage", "extra1")
        self.assertEqual(r.returncode, 0, r.stderr)
        import json
        with open(os.path.join(d, "data", "layout.json"), encoding="utf-8") as f:
            lay = json.load(f)
        self.assertEqual(list(lay), ["stage1", "extra1"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
