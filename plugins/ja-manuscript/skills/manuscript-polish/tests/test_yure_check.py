import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))
import yure_check as y  # noqa: E402

TEXT = '''本文の後から直します．`後` は対象外．<!-- 後 -->

```r
x <- "#後"  # 後で描く
## 後の出力
```
その後の話．
'''

VARIANTS = [{'label': '後', 'pattern': '後', 'stem': '後'},
            {'label': 'あと', 'pattern': 'あと', 'stem': 'あと'}]


def quiet(f, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        f(*args)
    return out.getvalue()


class MaskTest(unittest.TestCase):
    def test_body_excludes_code_and_comments(self):
        m = y.masked_lines(TEXT.split('\n'), 'body')
        self.assertEqual(sum(x.count('後') for x in m), 2)

    def test_comment_only(self):
        lines = TEXT.split('\n')
        m = y.masked_lines(lines, 'comment')
        self.assertEqual([x.strip() for x in m if x.strip()], ['# 後で描く'])
        self.assertEqual([len(x) for x in m], [len(x) for x in lines])


class CollectTest(unittest.TestCase):
    def test_groups_and_conversion(self):
        lines = ['後から，その後．']
        files = {'a.md': (lines, y.masked_lines(lines))}
        config = {'items': [{'title': '後/あと', 'variants': VARIANTS,
                             'groups': [{'name': '後から', 'match': r'\|後\|から', 'rec': 'あと'}]}]}
        subs = y.collect(config, files)[0]['subs']
        self.assertEqual([s['id'] for s in subs], ['1a', '1b'])
        self.assertEqual(subs[0]['hits'][0]['to']['あと'], 'あと')
        self.assertEqual(subs[0]['choices'][0], 'あと')
        self.assertEqual(subs[1]['choices'][0], y.KEEP)


class ApplyTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, 'a.md')
        with open(self.path, 'w', encoding='utf-8', newline='') as f:
            f.write('後から調べます．\r\n次の行\r\n')

    def result(self, *edits):
        path = os.path.join(self.dir.name, 'result.txt')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('結果\nbase: ' + self.dir.name + '\n')
            for col, old, new in edits:
                f.write(f'    @a.md:1:{col} {json.dumps(old, ensure_ascii=False)} => '
                        f'{json.dumps(new, ensure_ascii=False)}\n')
        return path

    def read(self):
        with open(self.path, encoding='utf-8', newline='') as f:
            return f.read()

    def test_dry_run_then_write(self):
        path = self.result((0, '後', 'あと'))
        quiet(y.apply, path, None, False)
        self.assertTrue(self.read().startswith('後'))
        quiet(y.apply, path, None, True)
        self.assertEqual(self.read(), 'あとから調べます．\r\n次の行\r\n')

    def test_larger_edit_wins(self):
        path = self.result((0, '後', 'あと'), (0, '後から調べます', 'あとで調べます'))
        quiet(y.apply, path, None, True)
        self.assertTrue(self.read().startswith('あとで調べます．'))

    def test_changed_source_writes_nothing(self):
        before = self.read()
        with self.assertRaises(SystemExit):
            quiet(y.apply, self.result((0, '後', 'あと'), (3, 'ない', 'x')), None, True)
        self.assertEqual(self.read(), before)


class BuildTest(unittest.TestCase):
    def test_build_writes_page(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'a.md'), 'w', encoding='utf-8') as f:
                f.write('後から．\n')
            config = os.path.join(d, 'config.json')
            with open(config, 'w', encoding='utf-8') as f:
                json.dump({'files': ['*.md'], 'items': [{'title': 't', 'variants': VARIANTS}]}, f)
            page = os.path.join(d, 'p.html')
            quiet(y.build, config, page)
            with open(page, encoding='utf-8') as f:
                html = f.read()
            self.assertNotIn('__DATA__', html)
            self.assertIn('a.md', html)


if __name__ == '__main__':
    unittest.main()
