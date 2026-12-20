#!/usr/bin/env python3
"""学会誌の論文中の表 (1 論文 1 表・調査日や県が無い・選抜種だけ・2 桁の値) を読むための追加機能のテスト.

    python tests/test_journal_tables.py
"""

import contextlib
import csv
import importlib
import io
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import check as chk  # noqa: E402
import to_csv  # noqa: E402


def run(fn, argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = fn(argv)
    return rc, out.getvalue()


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def tsv(path, lines):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join("\t".join(r) for r in lines) + "\n")


def make(meta, body, header_extra=(), name="Table.4"):
    """論文の表 1 つだけの置き場を作る (2 地点．出現種数は印字 3 と 3)"""
    d = tempfile.mkdtemp()
    t = os.path.join(d, "transcripts", name)
    os.makedirs(t)
    tsv(os.path.join(t, "meta.tsv"), [["key", "value"]] + [list(m) for m in meta])
    tsv(os.path.join(t, "header.tsv"), [["item_ja", "item_de", "unit", "1", "2", "note"],
                                        ["出現種数", "Artenzahl", "", "3", "3", ""]] + [list(h) for h in header_extra])
    tsv(os.path.join(t, "body.tsv"), body)
    return d


BODY = [["kind", "group_ja", "group_de", "s_name", "j_name", "layer", "1", "2", "note"],
        ["sp", "", "", "Aaa bbb", "アア", "", "+", "2・2", ""],
        ["sp", "", "", "Ccc ddd", "イイ", "", "1・1", "・", ""]]


class TableNameTest(unittest.TestCase):
    def test_table_dir(self):
        for modname in ("check_cells", "check_grid", "shift_check", "sparse", "marks_grid"):
            try:
                mod = importlib.import_module(modname)
            except ImportError:                       # Pillow などが無い環境
                continue
            self.assertEqual(mod.table_dir("Table.4"), "Table.4", modname)    # 自由な名前はそのまま
            self.assertEqual(mod.table_dir("Tabelle 1"), "Tabelle 1", modname)
            self.assertEqual(mod.table_dir("Tab.4"), "Tab.004", modname)      # 従来の形は変わらない
            self.assertEqual(mod.table_dir("kanto_Tab.12"), "kanto_Tab.012", modname)

    def test_free_table_name_in_csv(self):
        d = make([("table", "Table.4")], BODY)
        run(to_csv.main, [d])
        self.assertEqual({r["table"] for r in rows(os.path.join(d, "composition.csv"))}, {"Table.4"})


class OptionalSiteColumnsTest(unittest.TestCase):
    def test_no_file_no_date_no_prefecture(self):
        """meta.tsv に file が無く，表頭に調査日・県が無くても通り，check も通る"""
        d = make([("table", "Table.4")], BODY)
        rc, out = run(to_csv.main, [d])
        self.assertTrue(os.path.exists(os.path.join(d, "sites.csv")))
        self.assertEqual({r["region"] for r in rows(os.path.join(d, "sites.csv"))}, {""})
        rc, out = run(chk.main, [d, "--partial", "Table.4"])      # 種数の不一致以外の問題が無い
        self.assertEqual(rc, 0, out)

    def test_region_from_meta(self):
        d = make([("file", "15_6364"), ("table", "Table.4"), ("region", "vegsci_15")], BODY)
        run(to_csv.main, [d])
        self.assertEqual({r["region"] for r in rows(os.path.join(d, "composition.csv"))}, {"vegsci_15"})
        self.assertEqual({r["file"] for r in rows(os.path.join(d, "composition.csv"))}, {"15_6364"})

    def test_region_default_unchanged(self):
        d = make([("file", "kanto_002"), ("table", "Tab.4")], BODY, name="Tab.004")
        run(to_csv.main, [d])
        self.assertEqual({r["region"] for r in rows(os.path.join(d, "sites.csv"))}, {"kanto"})


class TwoDigitTest(unittest.TestCase):
    def test_default_is_check(self):
        for raw in ("11", "22", "+2"):
            r = to_csv.parse_value(raw)
            self.assertEqual((r[0], r[3]), ("", "check"), raw)
            self.assertIn("値として読めない", r[4])

    def test_allowed(self):
        to_csv.TWO_DIGIT = True
        try:
            for raw, cov, soc in [("11", "1", "1"), ("22", "2", "2"), ("+2", "+", "2"), ("r1", "r", "1"), ("43", "4", "3")]:
                self.assertEqual(to_csv.parse_value(raw)[:4], (cov, soc, "", "ok"), raw)
            self.assertEqual(to_csv.parse_value("4・2")[:3], ("4", "2", ""))   # 中黒つきは従来どおり
            self.assertEqual(to_csv.parse_value("+")[:3], ("+", "1", ""))
            self.assertEqual(to_csv.parse_value("66")[3], "check")           # 範囲外は読めないまま
        finally:
            to_csv.TWO_DIGIT = False

    def _body(self):
        return [["kind", "group_ja", "group_de", "s_name", "j_name", "layer", "1", "2", "note"],
                ["sp", "", "", "Aaa bbb", "アア", "", "11", "+2", ""],
                ["sp", "", "", "Ccc ddd", "イイ", "", "22", "・", ""]]

    def test_option_and_meta(self):
        d = make([("table", "Table.3")], self._body(), name="Table.3")
        run(to_csv.main, [d])
        self.assertEqual({r["status"] for r in rows(os.path.join(d, "composition.csv"))}, {"check"})   # 既定
        run(to_csv.main, [d, "--allow-two-digit"])
        got = {(r["plot"], r["s_name"]): (r["cover"], r["sociability"], r["status"])
               for r in rows(os.path.join(d, "composition.csv"))}
        self.assertEqual(got[("1", "Aaa bbb")], ("1", "1", "ok"))
        self.assertEqual(got[("2", "Aaa bbb")], ("+", "2", "ok"))
        d = make([("table", "Table.3"), ("two_digit", "yes")], self._body(), name="Table.3")
        run(to_csv.main, [d])
        self.assertEqual({r["status"] for r in rows(os.path.join(d, "composition.csv"))}, {"ok"})
        run(to_csv.main, [make([("table", "Table.3")], self._body(), name="Table.3")])   # 次の表には持ち越さない
        self.assertFalse(to_csv.TWO_DIGIT)


class PartialTableTest(unittest.TestCase):
    # 出現種数の印字は 3 と 3．読んだ種は地点 1 が 2 種・地点 2 が 1 種 (選抜種だけ)
    def test_mismatch_is_problem_by_default(self):
        d = make([("table", "Table.3")], BODY, name="Table.3")
        run(to_csv.main, [d])
        rc, out = run(chk.main, [d])
        self.assertEqual(rc, 1, out)
        self.assertIn("[種数]", out)

    def test_partial_option(self):
        d = make([("table", "Table.3")], BODY, name="Table.3")
        run(to_csv.main, [d])
        rc, out = run(chk.main, [d, "--partial", "Table.3"])
        self.assertEqual(rc, 0, out)
        self.assertIn("[選抜表]", out)
        self.assertNotIn("[種数]", out)

    def test_partial_in_meta(self):
        d = make([("table", "Table.3"), ("partial", "yes")], BODY, name="Table.3")
        run(to_csv.main, [d])
        sites = [r for r in rows(os.path.join(d, "sites.csv")) if r["item_ja"] == "選抜表"]
        self.assertEqual(len(sites), 1)
        rc, out = run(chk.main, [d])
        self.assertEqual(rc, 0, out)
        self.assertIn("選抜表 1", out)


class AttributeColumnsTest(unittest.TestCase):
    def test_life_and_repro_form(self):
        body = [["kind", "group_ja", "group_de", "s_name", "j_name", "layer", "1", "2", "life_form", "repro_form", "note"],
                ["sp", "", "", "Aaa bbb", "アア", "", "+", "2・2", "Mo", "Fl", ""],
                ["sp", "", "", "Ccc ddd", "イイ", "", "1・1", "・", "Le", "", ""]]
        d = make([("table", "Table.3")], body, name="Table.3")
        run(to_csv.main, [d])
        comp = rows(os.path.join(d, "composition.csv"))
        self.assertEqual(list(comp[0].keys())[-2:], ["life_form", "repro_form"])
        by = {(r["plot"], r["s_name"]): (r["life_form"], r["repro_form"]) for r in comp}
        self.assertEqual(by[("1", "Aaa bbb")], ("Mo", "Fl"))
        self.assertEqual(by[("1", "Ccc ddd")], ("Le", ""))
        self.assertEqual({r["plot"] for r in comp}, {"1", "2"})            # 属性の列を地点と取り違えない
        rc, out = run(chk.main, [d])
        self.assertNotIn("[列]", out)

    def test_no_attr_columns_when_absent(self):
        d = make([("table", "Table.3")], BODY, name="Table.3")
        run(to_csv.main, [d])
        self.assertEqual(list(rows(os.path.join(d, "composition.csv"))[0].keys()), to_csv.COMP_COLS)


if __name__ == "__main__":
    unittest.main(verbosity=1)
