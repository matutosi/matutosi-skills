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
            ttf = os.path.join(d, "out", "MyHand.ttf")
            self.assertTrue(os.path.getsize(ttf) > 1000)
            # 和文フォントの寸法: USE_TYPO_METRICS (fsSelection の bit 7) と BASE 表 (ideo -120・romn 0)
            from fontTools.ttLib import TTFont
            f = TTFont(ttf)
            self.assertTrue(f["OS/2"].fsSelection & 0x80)
            self.assertGreaterEqual(f["OS/2"].version, 4)
            self.assertIn("BASE", f)
            self.assertTrue(f["OS/2"].ulCodePageRange1 & (1 << 17))   # 日本語 (JIS) 対応の宣言 (無いと Word は和文に別のフォントを使う)
            axis = f["BASE"].table.HorizAxis
            self.assertEqual(axis.BaseTagList.BaselineTag, ["ideo", "romn"])
            # 大きさ・位置の寄せの一覧ができる (偽の筆跡では字が少なく，寄せる字は無くてよい)
            self.assertTrue(os.path.exists(os.path.join(d, "out", "size_outliers.tsv")))
            # 補助線を消したテンプレートも作れる
            r = run("make_template.py", d, "--no-guides")
            self.assertEqual(r.returncode, 0, r.stderr)
            # 異体の段 (alt1): 1 つ目の形を上書きせず，私用領域に入り，表 (_variants.json) が出る
            import json
            lay_p = os.path.join(d, "data", "layout.json")
            with open(lay_p, encoding="utf-8") as fh:
                lay = json.load(fh)
            lay["alt1"] = dict(lay["stage1"])
            with open(lay_p, "w", encoding="utf-8") as fh:
                json.dump(lay, fh, ensure_ascii=False)
            src = os.path.join(d, "out", "cells", "stage1")
            name = sorted(os.listdir(src))[0]
            ch = chr(int(name[2:-4], 16))
            os.makedirs(os.path.join(d, "out", "cells", "alt1"))
            shutil.copyfile(os.path.join(src, name), os.path.join(d, "out", "cells", "alt1", name))
            r = run("trace_font.py", d)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(d, "out", "MyHand_variants.json"), encoding="utf-8") as fh:
                self.assertEqual(json.load(fh), {ch: [chr(0xE000)]})
            cmap = TTFont(ttf).getBestCmap()
            self.assertEqual(cmap[0xE000], f"uni{ord(ch):04X}.alt1")
            self.assertEqual(cmap[ord(ch)], f"uni{ord(ch):04X}")
            # layout に無い out/cells/alt_ml (ml_generate.py --variant の置き場) も異体として読む
            os.makedirs(os.path.join(d, "out", "cells", "alt_ml"))
            shutil.copyfile(os.path.join(src, name), os.path.join(d, "out", "cells", "alt_ml", name))
            r = run("trace_font.py", d)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(d, "out", "MyHand_variants.json"), encoding="utf-8") as fh:
                self.assertEqual(json.load(fh), {ch: [chr(0xE000), chr(0xE001)]})
            self.assertEqual(TTFont(ttf).getBestCmap()[0xE001], f"uni{ord(ch):04X}.alt_ml")
            # --from-strokes: 線のデータ (画像より新しいもの) がある字は，画像と potrace を通さず線から輪郭を作る
            try:
                import shapely  # noqa: F401
            except ImportError:
                shapely = None
            if shapely:
                import cv2
                import numpy as np
                # 線から直接輪郭を作る．線を描いた画像 (4 画素の余白つき) を用意し，json は同じ線．画像と合えば使う・ずれていれば potrace に戻る
                strokes = [[[40, 60], [120, 70], [200, 60]], [[100, 30], [110, 120]]]
                h, wd, w = 150, 240, 10
                mine = np.zeros((h, wd), np.uint8)
                for pts in strokes:
                    cv2.polylines(mine, [np.round(np.array(pts) * 4).astype(np.int32)], False, 255, thickness=w, shift=2)
                bmp = os.path.join(src, name)
                cv2.imencode(".bmp", cv2.copyMakeBorder(255 - mine, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255))[1].tofile(bmp)
                sdir = os.path.join(d, "out", "strokes", "stage1")
                os.makedirs(sdir)
                jp = os.path.join(sdir, name[:-4] + ".json")

                def write_json(strokes_):
                    with open(jp, "w", encoding="utf-8") as fh:
                        json.dump({"w": float(w), "h": h, "wd": wd, "strokes": strokes_}, fh)
                write_json(strokes)   # 画像より後に書く (古い線は使わない)
                r = run("trace_font.py", d, "--from-strokes")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("線から直接 1 字", r.stdout)
                self.assertIn(f"uni{ord(ch):04X}", TTFont(ttf).getGlyphOrder())
                write_json([[[x + 60, y + 40] for x, y in pts] for pts in strokes])   # 画像とずれた線 → potrace に戻る
                r = run("trace_font.py", d, "--from-strokes")
                self.assertIn("線から直接 0 字", r.stdout)
                r = run("trace_font.py", d)   # 付けなければ画像から (線のデータは使わない)
                self.assertNotIn("線から直接", r.stdout)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_ingest_in_one_command(self):
        """ingest.py: scans/ へ写す → 切り出し → TTF → 状態の集計．--move で元を消し，--skip-unwritten で書かなかった字を不要に．"""
        d = tempfile.mkdtemp()
        try:
            run("chars.py", d, "--extra-chars", "山", "--no-stage2")
            run("make_template.py", d)
            r = run("make_fake.py", d, "--stage", "stage1", "--pages", "1", "--out", "fake.pdf")
            self.assertEqual(r.returncode, 0, r.stderr)
            r = run("ingest.py", d, "--stage", "stage1", "--scan", "fake.pdf", "--move", "--skip-unwritten", "--no-polish", "--name", "T")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue(os.path.exists(os.path.join(d, "scans", "stage1.pdf")))
            self.assertFalse(os.path.exists(os.path.join(d, "fake.pdf")))
            self.assertTrue(os.path.getsize(os.path.join(d, "out", "T.ttf")) > 1000)
            self.assertIn("フォントに入る字", r.stdout)
            # 偽の筆跡は 1 ページ目だけなので，2 ページ目以降の字は書かなかった字として不要になる
            skip = "".join(read(d, "data/skip.txt"))
            s1 = read(d, "data/stage1.txt")
            self.assertTrue(skip and set(skip) <= set(s1), skip)
            r = run("status.py", d, "--chars", s1[0] + skip[0])
            self.assertEqual(r.returncode, 0, r.stderr)
            lines = r.stdout.strip().split("\n")
            self.assertIn("書いた字 (stage1)", lines[0])
            self.assertIn("不要", lines[1])
            self.assertIn("未記入", lines[1])
        finally:
            shutil.rmtree(d, ignore_errors=True)


def _load(script):
    spec = importlib.util.spec_from_file_location(script[:-3], os.path.join(SCRIPTS, script))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@unittest.skipUnless(_have_pipeline(), "OpenCV・fontTools などが無いので飛ばす")
class QualityTest(unittest.TestCase):
    def test_glyph_class(self):
        tf = _load("trace_font.py")
        self.assertEqual(tf.glyph_class(ord("あ")), "kana")
        self.assertEqual(tf.glyph_class(ord("ア")), "kana")
        self.assertEqual(tf.glyph_class(ord("山")), "kanji")
        for ch in "っャーA1、「":
            self.assertIsNone(tf.glyph_class(ord(ch)), ch)

    def test_plan_normalize_moves_only_outliers_half_way(self):
        """大きさ・位置が中央値から外れた字だけを，中央値へ半分寄せる．字数の少ない種類は寄せない．"""
        tf = _load("trace_font.py")
        boxes = {0x4E00 + i: ("kanji", 700.0, 500.0, 380.0) for i in range(11)}
        boxes[0x5000] = ("kanji", 1000.0, 500.0, 380.0)   # 大きすぎる
        boxes[0x5001] = ("kanji", 700.0, 500.0, 600.0)    # 上にずれた
        boxes[0x3042] = ("kana", 1000.0, 500.0, 380.0)    # かなは 1 字だけ (中央値を出さない)
        plan = tf.plan_normalize(boxes)
        self.assertEqual(set(plan), {0x5000, 0x5001})
        self.assertAlmostEqual(plan[0x5000][0], 0.85)      # (1000 + 700) / 2 / 1000
        self.assertEqual(plan[0x5000][3], 0.0)
        self.assertAlmostEqual(plan[0x5001][3], -110.0)    # (380 - 600) / 2
        self.assertEqual(plan[0x5001][0], 1.0)

    def test_page_threshold_is_clamped(self):
        import numpy as np
        ec = _load("extract_cells.py")
        img = np.full((200, 200), 250, np.uint8)
        img[50:150, 50:150] = 20
        t = ec.page_threshold(img)
        self.assertTrue(110 <= t <= 170, t)
        self.assertEqual(ec.page_threshold(np.full((50, 50), 255, np.uint8)), 110)   # 何も書いていないページ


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
        r = run("review.py", d, "pdf", "--out", "rv.pdf")   # 既定は both (使える字に ◯・使えない字に ×)
        self.assertEqual(r.returncode, 0, r.stderr)
        import json
        import math
        import pymupdf
        with open(os.path.join(d, "rv.json"), encoding="utf-8") as f:
            cells = json.load(f)["cells"]
        self.assertGreaterEqual(len(cells), 2, r.stdout)
        doc = pymupdf.open(os.path.join(d, "rv.pdf"))
        # 1 つ目の枠に丸 (端が少し開いた丸)，2 つ目の枠に一筆ずつの × を書く．3 つ目以降は印なし
        x0, y0, x1, y1 = cells[0]["rect"]
        cx, cy, rr = (x0 + x1) / 2, (y0 + y1) / 2, min(x1 - x0, y1 - y0) / 2 - 4
        doc[0].add_ink_annot([[(cx + rr * math.cos(t / 20 * 5.8), cy + rr * math.sin(t / 20 * 5.8)) for t in range(21)]])
        x0, y0, x1, y1 = cells[1]["rect"]
        doc[0].add_ink_annot([[(x0 + 5 + i * (x1 - x0 - 10) / 10, y0 + 5 + i * (y1 - y0 - 10) / 10) for i in range(11)],
                              [(x1 - 5 - i * (x1 - x0 - 10) / 10, y0 + 5 + i * (y1 - y0 - 10) / 10) for i in range(11)]])
        doc.saveIncr()
        doc.close()
        r = run("review.py", d, "read", "rv.pdf")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.listdir(os.path.join(d, "out", "cells", "approved")), [f"U+{ord(cells[0]['ch']):04X}.bmp"])
        self.assertEqual(read(d, "data/compose_skip.txt"), [cells[1]["ch"]])
        # 外した字は組み立て直さず，固定した字も組み立て直さない．印の無い字は決めずに残るので組み立て直す
        r = run("compose.py", d, "--targets", "targets.txt")
        self.assertEqual(sorted(os.listdir(os.path.join(d, "out", "cells", "composed"))),
                         sorted(f"U+{ord(c['ch']):04X}.bmp" for c in cells[2:]))

    def test_review_ml_candidates(self):
        """AI の候補 (out/cells/ml．ここでは書いた字を写して代わりにする) を評価: ◯ は固定，× は ml_skip へ．"""
        import json
        import math
        import pymupdf
        d = self.d
        src = os.path.join(d, "out", "cells", "stage1")
        ml = os.path.join(d, "out", "cells", "ml")
        os.makedirs(ml)
        for ch in "呆杲杳":
            shutil.copyfile(os.path.join(src, sorted(os.listdir(src))[0]), os.path.join(ml, f"U+{ord(ch):04X}.bmp"))
        r = run("review.py", d, "pdf", "--source", "ml", "--out", "ml.pdf")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(d, "ml.json"), encoding="utf-8") as f:
            meta = json.load(f)
        self.assertEqual(meta["source"], "ml")
        cells = meta["cells"]
        self.assertEqual([c["ch"] for c in cells], sorted("呆杲杳"))
        doc = pymupdf.open(os.path.join(d, "ml.pdf"))
        x0, y0, x1, y1 = cells[0]["rect"]
        cx, cy, rr = (x0 + x1) / 2, (y0 + y1) / 2, min(x1 - x0, y1 - y0) / 2 - 4
        doc[0].add_ink_annot([[(cx + rr * math.cos(t / 20 * 5.8), cy + rr * math.sin(t / 20 * 5.8)) for t in range(21)]])
        x0, y0, x1, y1 = cells[1]["rect"]
        doc[0].add_ink_annot([[(x0 + 5 + i * (x1 - x0 - 10) / 10, y0 + 5 + i * (y1 - y0 - 10) / 10) for i in range(11)],
                              [(x1 - 5 - i * (x1 - x0 - 10) / 10, y0 + 5 + i * (y1 - y0 - 10) / 10) for i in range(11)]])
        doc.saveIncr()
        doc.close()
        r = run("review.py", d, "read", "ml.pdf")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.listdir(os.path.join(d, "out", "cells", "approved")), [f"U+{ord(cells[0]['ch']):04X}.bmp"])
        self.assertEqual(read(d, "data/ml_skip.txt"), [cells[1]["ch"]])
        self.assertFalse(os.path.exists(os.path.join(ml, f"U+{ord(cells[1]['ch']):04X}.bmp")))
        self.assertFalse(os.path.exists(os.path.join(d, "data", "compose_skip.txt")))   # 組み立ての「外した」には足さない
        r = run("status.py", d, "--chars", cells[2]["ch"])
        self.assertIn("AI 候補", r.stdout)

    def test_review_bump_marks(self):
        """小さな ◯ (出っ張りの印) は，その字を使えるとし，◯ の中の細い突起だけを削ってから固定する．"""
        import json
        import math
        import cv2
        import numpy as np
        import pymupdf
        d = self.d
        ml = os.path.join(d, "out", "cells", "ml")
        os.makedirs(ml)
        ink = np.zeros((300, 270), np.uint8)
        cv2.line(ink, (40, 150), (230, 150), 1, 12)    # 横線
        cv2.line(ink, (135, 40), (135, 150), 1, 12)    # 縦線 (横線で止まる)
        cv2.line(ink, (135, 150), (135, 175), 1, 4)    # 横線の下へ出た細い突起 (消したい)
        for ch in "呆杲":
            cv2.imencode(".bmp", np.where(ink > 0, 0, 255).astype(np.uint8))[1].tofile(os.path.join(ml, f"U+{ord(ch):04X}.bmp"))
        r = run("review.py", d, "pdf", "--source", "ml", "--out", "ml.pdf", "--mark", "ng")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(d, "ml.json"), encoding="utf-8") as f:
            cells = json.load(f)["cells"]
        doc = pymupdf.open(os.path.join(d, "ml.pdf"))
        c = cells[0]
        mm = 72 / 25.4
        s = 19 * mm * 114 / 120 / 300   # 画像 1 px あたりの pt (高さで決まる)
        ox = c["rect"][0] + 2 * mm + (19 * mm - 270 * s) / 2
        oy = c["rect"][1] + 2 * mm
        cx, cy, rr = ox + 135 * s, oy + 168 * s, 3 * mm   # 突起を囲む差し渡し 6 mm の丸
        doc[0].add_ink_annot([[(cx + rr * math.cos(t / 20 * 6.0), cy + rr * math.sin(t / 20 * 6.0)) for t in range(21)]])
        doc.saveIncr()
        doc.close()
        r = run("review.py", d, "read", "ml.pdf")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("出っ張りを削った字 1 字", r.stdout)
        appr = os.path.join(d, "out", "cells", "approved")
        self.assertEqual(sorted(os.listdir(appr)), sorted(f"U+{ord(ch):04X}.bmp" for ch in "呆杲"))   # --mark ng: 印なしと出っ張りだけは使える
        got = cv2.imdecode(np.fromfile(os.path.join(appr, f"U+{ord(c['ch']):04X}.bmp"), np.uint8), 0) < 128
        self.assertFalse(got[165:178, 130:141].any())   # 突起は消えた
        self.assertTrue(got[150, 60] and got[100, 135])   # 横線と縦線は残る
        other = [x for x in cells if x["ch"] != c["ch"]][0]
        got2 = cv2.imdecode(np.fromfile(os.path.join(appr, f"U+{ord(other['ch']):04X}.bmp"), np.uint8), 0) < 128
        self.assertTrue(got2[165:178, 130:141].any())   # 印の無い字はそのまま
        self.assertTrue(os.path.exists(os.path.join(d, "out", "review", "bumps_ml.png")))
        self.assertTrue(os.path.exists(os.path.join(d, "out", "review", "bumps_backup", f"U+{ord(c['ch']):04X}.bmp")))

    def test_plan_variants_and_alt_stage_is_not_written(self):
        """plan_variants: 資料によく出る書いた字を選んで data/alt1・alt2 に．異体の段は書いた字の段に数えない．"""
        d = self.d
        txt = os.path.join(d, "memo.txt")
        with open(txt, "w", encoding="utf-8") as f:
            f.write("林林林林明明明木木口。ーっ龍龍龍龍龍")   # 龍は書いていないので選ばない
        r = run("plan_variants.py", d, "--freq-text", txt, "--top", "2", "--copies", "2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(read(d, "data/alt1.txt"), ["林", "明"])
        self.assertEqual(read(d, "data/alt2.txt"), ["林", "明"])
        r = run("make_template.py", d, "--stage", "alt1")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = run("status.py", d, "--summary")
        self.assertNotIn("alt1", r.stdout)   # 書いた字の段に数えない

    def test_check_stroke_flags_a_stage_with_different_pen(self):
        """check_stroke.py: 段ごと・種類ごとの太さを基準 (書いた段の中央値) と比べ，ペンの違う段に「ずれ」を付ける．"""
        import json
        import cv2
        import numpy as np
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        os.makedirs(os.path.join(d, "data"))
        with open(os.path.join(d, "data", "layout.json"), "w", encoding="utf-8") as f:
            json.dump({"stage1": {}, "stage2": {}}, f)

        def put(stage, ch, width):
            img = np.full((300, 300), 255, np.uint8)
            cv2.line(img, (60, 70), (240, 70), 0, width)
            cv2.line(img, (60, 150), (240, 150), 0, width)
            cv2.line(img, (60, 230), (240, 230), 0, width)
            os.makedirs(os.path.join(d, "out", "cells", stage), exist_ok=True)
            cv2.imencode(".bmp", img)[1].tofile(os.path.join(d, "out", "cells", stage, f"U+{ord(ch):04X}.bmp"))
        for i, ch in enumerate("山川木林森田町村花草空海"):
            put("stage1", ch, 6)    # ふつうの太さ
        for i, ch in enumerate("日月火水土金石竹"):
            put("stage2", ch, 12)   # 太いペン
        r = run("check_stroke.py", d, "--min", "8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("太さがずれた段: stage2 の漢字", r.stdout)
        self.assertNotIn("stage1 の漢字", r.stdout.split("太さがずれた段:")[1])

    def test_fill_fallback_matches_written_geometry(self):
        """fill_fallback: 書いた字の大きさ・位置・線の太さを種類ごとに測り，代わりのフォントの字をそれに合わせて作る．"""
        import json
        import cv2
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont
        common = _load("common.py")
        ff = _load("fill_fallback.py")
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        os.makedirs(os.path.join(d, "data"))
        with open(os.path.join(d, "data", "layout.json"), "w", encoding="utf-8") as f:
            json.dump({"stage1": {}}, f)
        cells = os.path.join(d, "out", "cells", "stage1")
        os.makedirs(cells)
        fp = common.find_jp_font()
        font = ImageFont.truetype(fp, round(ff.EM * 0.2))
        for ch in "山川木林森田町村花草空":   # 見本の書体を 0.2 倍・(30, 230) に置き，太らせたものを「書いた字」の代わりにする
            img = Image.new("L", (270, 300), 255)
            ImageDraw.Draw(img).text((30, 230), ch, font=font, fill=0, anchor="ls")
            ink = cv2.dilate((np.array(img) < 128).astype(np.uint8), np.ones((5, 5), np.uint8))
            cv2.imencode(".bmp", np.where(ink > 0, 0, 255).astype(np.uint8))[1].tofile(os.path.join(cells, f"U+{ord(ch):04X}.bmp"))
        r = run("fill_fallback.py", d, "--chars", "森林竹")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("kanji: 書いた字 11 字", r.stdout)
        s = float(r.stdout.split("倍率 ")[1].split("・")[0])
        self.assertAlmostEqual(s, 0.2, delta=0.01)
        out = os.path.join(d, "out", "cells", "fallback")
        self.assertEqual(sorted(os.listdir(out)), sorted(f"U+{ord(c):04X}.bmp" for c in "森林竹"))   # --chars は書いた字も作る
        want = cv2.imdecode(np.fromfile(os.path.join(cells, f"U+{ord('森'):04X}.bmp"), np.uint8), 0) < 128
        got = cv2.imdecode(np.fromfile(os.path.join(out, f"U+{ord('森'):04X}.bmp"), np.uint8), 0) < 128
        for a, b in zip(ff.ink_box(want), ff.ink_box(got)):
            self.assertLessEqual(abs(int(a) - int(b)), 4)   # 大きさと位置がそろう
        self.assertAlmostEqual(ff.stroke(got), ff.stroke(want), delta=1.5)   # 線の太さもそろう
        r = run("fill_fallback.py", d, "--set", "kana")   # かなの書いた字が無ければかなは作らない
        self.assertIn("作らなかった字", r.stdout)

    def test_ml_post_matches_written_geometry(self):
        """ml_generate.post: 128px の出力を，書いた字の大きさ・中心・線の太さに合わせ，隅の点を消す．"""
        import cv2
        import numpy as np
        mg = _load("ml_generate.py")
        g = np.full((128, 128), 255, np.uint8)
        cv2.line(g, (30, 40), (100, 40), 0, 6)
        cv2.line(g, (64, 20), (64, 110), 0, 6)
        g[3, 3] = 120   # 隅の薄い点 (ごみ)
        st = dict(shape=(300, 270), size=220.0, cx=135.0, cy=150.0, stroke=12.0)
        ink = mg.post(g, st)
        self.assertEqual(ink.shape, (300, 270))
        ys, xs = np.nonzero(ink)
        self.assertAlmostEqual(max(xs.max() - xs.min(), ys.max() - ys.min()), 220, delta=8)
        self.assertAlmostEqual((xs.max() + xs.min()) / 2, 135, delta=4)
        self.assertAlmostEqual(mg.stroke(ink), 12.0, delta=1.5)

    def test_mark_kinds(self):
        sys.path.insert(0, SCRIPTS)
        import review as R
        # 一筆の × (端が近い) は × の画が混じるので使えない．端の開いた丸と，丸に書き足した弧は丸
        line = [(0, 0), (5, 5), (10, 10)]
        self.assertEqual(R.stroke_kind(line), "x")
        import math
        arc = [(math.cos(t / 10 * 5.0), math.sin(t / 10 * 5.0)) for t in range(11)]
        self.assertEqual(R.stroke_kind(arc), "o")
        self.assertEqual(R.judge({"o": 1, "x": 0}, "both"), "ok")
        self.assertEqual(R.judge({"o": 1, "x": 2}, "both"), "ng")
        self.assertIsNone(R.judge(None, "both"))
        self.assertEqual(R.judge({"o": 0, "x": 2}, "ok"), "ng")   # ok の方式でも × は使えない
        self.assertEqual(R.judge(None, "ok"), "ng")
        self.assertEqual(R.judge({"o": 1, "x": 0}, "ng"), "ng")
        self.assertEqual(R.judge(None, "ng"), "ok")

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

    def test_extract_from_pen_strokes(self):
        """テンプレートの PDF にペンで書いた線 (Ink 注釈) から切り出す: 色を問わず，枠の外へ出た線も欠けない．"""
        import json
        import pymupdf
        d = self.d
        with open(os.path.join(d, "data", "layout.json"), encoding="utf-8") as f:
            lay = json.load(f)["stage1"]
        bw, bh = lay["box"]
        cell = lay["pages"][0]["cells"][0]
        MM = 72 / 25.4
        x0, x1 = cell["x"] * MM, (cell["x"] + bw) * MM
        ytop, ybot = (297 - cell["y_bottom"] - bh) * MM, (297 - cell["y_bottom"]) * MM
        doc = pymupdf.open(os.path.join(d, "templates", "stage1.pdf"))
        ym = (ytop + ybot) / 2
        # 横画は枠の右へ 3 mm はみ出す (点の半分以上は枠の中)．縦画は枠の中．緑の線
        an = doc[0].add_ink_annot([[(x0 + 3 * MM, ym), (x1 + 3 * MM, ym)], [((x0 + x1) / 2, ytop + 3 * MM), ((x0 + x1) / 2, ybot - 3 * MM)]])
        an.set_colors(stroke=(0, 0.7, 0.2))
        an.set_border(width=2)
        an.update()
        doc.save(os.path.join(d, "pen.pdf"))
        doc.close()
        shutil.rmtree(os.path.join(d, "out", "cells", "stage1"))   # setUp で偽の筆跡から切り出した字を消す
        r = run("extract_cells.py", d, "--stage", "stage1", "--scan", "pen.pdf")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ペンの線のデータから", r.stdout)
        self.assertIn("縮めた字 1", r.stdout)
        sys.path.insert(0, SCRIPTS)
        import cv2
        import numpy as np
        p = os.path.join(d, "out", "cells", "stage1", f"U+{ord(cell['ch']):04X}.bmp")
        ink = cv2.imdecode(np.fromfile(p, np.uint8), 0) < 128
        self.assertEqual(sorted(os.listdir(os.path.join(d, "out", "cells", "stage1"))), [os.path.basename(p)])
        # 縮めたので，線は切り出しの端の列 (右の余白 4 px の内側) に届かない = 切れていない
        self.assertFalse(ink[:, -5:].any())
        self.assertTrue(ink[:, -12:-5].any())   # 横画は右端近くまで伸びている (縮めすぎていない)
        self.assertTrue(ink.any())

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
