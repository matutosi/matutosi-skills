#!/usr/bin/env python3
"""check_boxes.py (標徴種・区分種の枠の検算) のテスト．表は架空．

    python tests/test_check_boxes.py
"""
import contextlib
import io
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'scripts'))

import check_boxes as cb  # noqa: E402

HEAD = 'item_ja\titem_de\tunit\t' + '\t'.join('123456') + '\n' \
       '群落区分\tSpalte\t\t1\t1\t1\t2\t2\t2\n' \
       '下位群落区分\t\t\t\t\t\ta\tb\tb\n'


def body(*rows):
    out = ['kind\tgroup_ja\tgroup_de\ts_name\tj_name\tlayer\t' + '\t'.join('123456') + '\tnote']
    for r in rows:
        if r.startswith('#'):
            out.append(f'group\t{r[1:]}\t')
        else:
            out.append('sp\t\t\tSpecies\tタネ\t\t' + '\t'.join('+' if c == '+' else '・' for c in r) + '\t')
    return '\n'.join(out) + '\n'


class CheckBoxes(unittest.TestCase):
    def run_check(self, rows, boxes):
        with tempfile.TemporaryDirectory() as d:
            for name, text in (('header.tsv', HEAD), ('body.tsv', body(*rows)),
                               ('boxes.tsv', 'row\tcolumns\tline\tnote\n' + boxes)):
                with open(os.path.join(d, name), 'w', encoding='utf-8', newline='') as f:
                    f.write(text)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                n = cb.check(d, 0.1)
            return n, buf.getvalue()

    def test_good(self):
        n, out = self.run_check(['#群集標徴種', '+++...', '++....', '#区分種', '....++', '#随伴種', '++++++'],
                                '2-3\t1-3\tsolid\t\n5\t5-6\tdashed\t\n')
        self.assertEqual(n, 0, out)

    def test_no_box_is_recorded(self):
        n, out = self.run_check(['#区分種', '+++...'], '2\t-\t\t枠の印字なし\n')
        self.assertEqual(n, 0, out)

    def test_missing_row(self):
        _, out = self.run_check(['#区分種', '+++...', '++....'], '2\t1-3\tsolid\t\n')
        self.assertIn('[未記録] 3 行', out)

    def test_unknown_column(self):
        _, out = self.run_check(['#区分種', '+++...'], '2\t1-9\tsolid\t\n')
        self.assertIn('[列]', out)

    def test_outside(self):
        _, out = self.run_check(['#区分種', '+++...'], '2\t4-6\tsolid\t\n')
        self.assertIn('[出方]', out)

    def test_shift(self):
        _, out = self.run_check(['#区分種', '...+++', '...+++', '...+++'], '2-4\t3-5\tsolid\t\n')
        self.assertIn('[ずれ]', out)
        self.assertIn('4-6 のほうが', out)

    def test_neighbour(self):
        _, out = self.run_check(['#区分種', '....++', '....++'], '2-3\t6\tsolid\t\n')
        self.assertIn('[隣]', out)

    def test_unit(self):
        _, out = self.run_check(['#区分種', '++....'], '2\t1-2\tsolid\t\n')
        self.assertIn('[単位]', out)
        n, out = self.run_check(['#区分種', '++++..'], '2\t1-4\tsolid\t\n')   # 1 と 2/a を合わせた枠
        self.assertEqual(n, 0, out)

    def test_two_boxes(self):
        n, out = self.run_check(['#区分種', '+++.++'], '2\t1-3\tsolid\t\n2\t5-6\tdashed\t2 か所目\n')
        self.assertEqual(n, 0, out)


if __name__ == '__main__':
    unittest.main()
