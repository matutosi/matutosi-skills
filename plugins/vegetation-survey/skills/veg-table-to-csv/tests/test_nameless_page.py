#!/usr/bin/env python3
"""nameless_page.py (名前の無い値の頁を読む道具) のテスト.

    python tests/test_nameless_page.py
"""

import contextlib
import io
import os
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import nameless_page as npg  # noqa: E402

PITCH_X, PITCH_Y = 60, 40
X0, Y0 = 100, 120


def make_page(grid):
    """grid: 文字の二次元配列 ('.' は不在の点，'+' は十字，それ以外は数字)."""
    nr, nc = len(grid), len(grid[0])
    img = Image.new("L", (X0 + nc * PITCH_X + 60, Y0 + nr * PITCH_Y + 60), 255)
    dr = ImageDraw.Draw(img)
    for i, row in enumerate(grid):
        for j, ch in enumerate(row):
            x, y = X0 + j * PITCH_X, Y0 + i * PITCH_Y
            if ch == ".":
                dr.ellipse((x - 2, y - 2, x + 2, y + 2), fill=0)
            elif ch == "+":
                dr.line((x - 11, y, x + 11, y), fill=0, width=2)
                dr.line((x, y - 11, x, y + 11), fill=0, width=2)
            else:
                dr.rectangle((x - 4, y - 9, x + 4, y + 9), outline=0, width=2)  # 数字の代わりの細長い枠
    return img, nr, nc


def run(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = npg.main(argv)
    return rc, out.getvalue()


class TestNamelessPage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.grid = [
            list("5.+.1"),
            list("..+1."),
            list("+.2.."),
            list("1+..3"),
            list("..1.+"),
            list(".4..."),
        ]
        img, self.nr, self.nc = make_page(self.grid)
        self.image = os.path.join(self.dir, "page.png")
        img.save(self.image)
        self.work = os.path.join(self.dir, "work")
        self.top = Y0 - PITCH_Y / 2
        self.bottom = Y0 + self.nr * PITCH_Y - PITCH_Y / 2

    def scan(self):
        return run(["scan", self.image, "--cols", str(self.nc), "--rows", str(self.nr),
                    "--top", str(self.top), "--bottom", str(self.bottom), "--out", self.work])

    def write_digits(self, vals):
        with open(os.path.join(self.work, "digits.tsv"), "w", encoding="utf-8") as f:
            f.write("番号\t値\n")
            for n, v in enumerate(vals):
                f.write(f"{n}\t{v}\n")

    def test_scan_finds_plus_and_digits(self):
        rc, out = self.scan()
        self.assertEqual(rc, 0)
        import json
        st = json.load(open(os.path.join(self.work, "state.json"), encoding="utf-8"))
        n_plus = sum(row.count("+") for row in self.grid)
        n_dig = sum(1 for row in self.grid for c in row if c not in ".+")
        self.assertEqual(len(st["plus"]), n_plus)
        self.assertEqual(len(st["digits"]), n_dig)
        self.assertTrue(os.path.exists(os.path.join(self.work, "sheet_0.png")))

    def test_build_reproduces_grid_and_checks_counts(self):
        self.scan()
        import json
        st = json.load(open(os.path.join(self.work, "state.json"), encoding="utf-8"))
        vals = [self.grid[i][j] for i, j in st["digits"]]
        self.write_digits(vals)
        names = os.path.join(self.dir, "names.txt")
        with open(names, "w", encoding="utf-8") as f:
            f.write("\n".join(f"sp{i}" for i in range(self.nr)) + "\n")
        expect = ",".join(str(sum(1 for r in self.grid if r[j] != ".")) for j in range(self.nc))
        rc, out = run(["build", self.work, "--names", names, "--expect", expect])
        self.assertEqual(rc, 0, out)
        self.assertIn("一致した", out)
        lines = open(os.path.join(self.work, "matrix.tsv"), encoding="utf-8").read().split("\n")
        self.assertEqual(lines[1].split("\t")[1:], self.grid[0])
        self.assertEqual(lines[4].split("\t")[1:], self.grid[3])

    def test_build_reports_column_mismatch(self):
        self.scan()
        import json
        st = json.load(open(os.path.join(self.work, "state.json"), encoding="utf-8"))
        self.write_digits([self.grid[i][j] for i, j in st["digits"]])
        expect = [sum(1 for r in self.grid if r[j] != ".") for j in range(self.nc)]
        expect[2] += 1                      # 表頭の種数が 1 多い (印字の誤りの想定)
        rc, out = run(["build", self.work, "--expect", ",".join(map(str, expect))])
        self.assertEqual(rc, 1)
        self.assertIn("c3", out)

    def test_missing_digits_is_an_error(self):
        self.scan()
        self.write_digits(["1"])
        with self.assertRaises(SystemExit):
            run(["build", self.work])


if __name__ == "__main__":
    unittest.main()
