#!/usr/bin/env python3
"""simple_to_long.py (簡易書式 → 縦持ち TSV) と，表頭の自由な項目のテスト.

    python tests/test_simple_to_long.py
"""

import contextlib
import csv
import io
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import simple_to_long as stl  # noqa: E402
import to_csv  # noqa: E402

TXT = """# source: 試験
@cols A B
@env 調査日 951005 -
@env 方形区_m 5x5 3x3
[H]
Imperata_cylindrica 4 .
Bidens_pilosa 1 +
[S]
Imperata_cylindrica . 2
"""


def run(fn, argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = fn(argv)
    return rc, out.getvalue()


class SimpleToLongTest(unittest.TestCase):
    def test_convert(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data"))
            with open(os.path.join(d, "data", "t1.txt"), "w", encoding="utf-8") as f:
                f.write(TXT)
            rc, out = run(stl.main, [d])
            self.assertEqual(rc, 0)
            with open(os.path.join(d, "all_long.tsv"), encoding="utf-8", newline="") as f:
                rows = list(csv.reader(f, delimiter="\t"))
            self.assertEqual(rows[0], ["table_id", "layer", "species", "unit", "value"])
            got = {tuple(r) for r in rows[1:]}
            self.assertIn(("t1", "env", "方形区 m", "B", "3x3"), got)       # _ は空白に戻る
            self.assertIn(("t1", "env", "調査日", "B", "-"), got)            # 欠 (-) は残る
            self.assertIn(("t1", "H", "Imperata cylindrica", "A", "4"), got)
            self.assertNotIn(("t1", "H", "Imperata cylindrica", "B", "."), got)  # 不在は出ない
            self.assertIn(("t1", "S", "Imperata cylindrica", "B", "2"), got)     # 層が違えば同じ種名が再び出る
            self.assertEqual(len(rows) - 1, 2 + 2 + 3 + 1)

    def test_column_mismatch_stops(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data"))
            with open(os.path.join(d, "data", "t1.txt"), "w", encoding="utf-8") as f:
                f.write("@cols A B\n[H]\nAaa 1\n")
            rc, out = run(stl.main, [d])
            self.assertEqual(rc, 1)
            self.assertIn("3 行目", out)


class FreeHeaderItemTest(unittest.TestCase):
    def test_free_item_reaches_sites(self):
        d = tempfile.mkdtemp()
        t = os.path.join(d, "transcripts", "Table.4")
        os.makedirs(t)
        def w(name, rows):
            with open(os.path.join(t, name), "w", encoding="utf-8", newline="") as f:
                f.write("\n".join("\t".join(r) for r in rows) + "\n")
        w("meta.tsv", [["key", "value"], ["table", "Table.4"]])
        w("header.tsv", [["item_ja", "item_de", "unit", "1", "2", "note"],
                         ["出現種数", "Artenzahl", "", "1", "1", ""],
                         ["Grad von Normalumwelt", "", "", "a", "b", ""]])
        w("body.tsv", [["kind", "group_ja", "group_de", "s_name", "j_name", "layer", "1", "2", "note"],
                       ["sp", "", "", "Aaa bbb", "", "", "+", "+", ""]])
        run(to_csv.main, [d])
        with open(os.path.join(d, "sites.csv"), encoding="utf-8-sig", newline="") as f:
            items = {r["item_ja"] for r in csv.DictReader(f)}
        self.assertIn("Grad von Normalumwelt", items)


if __name__ == "__main__":
    unittest.main()
