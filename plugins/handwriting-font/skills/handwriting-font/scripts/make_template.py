"""手書きテンプレート (A4 縦．10 列 x 12 行 = 120 字/ページ) を作る．
python -I make_template.py                 段 1・段 2 (data/stage1.txt・stage2.txt)
python -I make_template.py --stage extra1  追加の段 (data/extra1.txt．plan_write.py で作る)
- 枠・ガイドは薄い線 (白黒の 2 値化で消える)．説明は色の名前を使わない (白黒で見る人がいる)．四隅の黒い四角は位置合わせ用．
- 枠の中に見本の文字 (薄い灰色) を印字する (切り出しで消える)．
出力: templates/<段>.pdf, data/layout.json (ほかの段はそのまま残す)
"""
import argparse
import json
import sys
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
import os


def find_jp_font(env="HANDFONT_SAMPLE_FONT"):
    """見本・偽造に使う日本語フォントを探す．環境変数 HANDFONT_SAMPLE_FONT (.ttf/.ttc/.otf のパス) が優先．"""
    cands = [os.environ.get(env, ""),
             "C:/Windows/Fonts/UDDigiKyokashoN-R.ttc", "C:/Windows/Fonts/yumin.ttf", "C:/Windows/Fonts/msgothic.ttc",
             "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc",
             "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf", "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf"]
    for p in cands:
        if p and os.path.exists(p):
            return p
    raise SystemExit("日本語フォントが見つからない．HANDFONT_SAMPLE_FONT にフォントのパスを入れる")

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path.cwd()   # 作業フォルダ (data/・templates/・scans/・out/ を置く場所)

_f = find_jp_font()
pdfmetrics.registerFont(TTFont("UD", _f, **({"subfontIndex": 0} if _f.lower().endswith(".ttc") else {})))

COLS, ROWS = 10, 12
PITCH_X, PITCH_Y = 18.0, 21.0      # mm
BOX_W, BOX_H = 18.0, 20.0          # 書く枠 (mm)．見本は枠の中に薄い灰色で入れる
X0, Y_TOP = 15.0, 297.0 - 26.0     # 左端と，最上段の枠の上端 (mm)
SAMPLE_GRAY = 0.80                 # 見本の灰色 (約 204/255)．2 値化 (しきい値は 110-170) で消える明るさ
GUIDES = True                      # 枠の中の十字の補助線 (--no-guides で消す)
MARK = 8.0                         # 位置合わせの四角 (mm)
MARK_POS = [(8, 8), (210 - 8 - MARK, 8), (8, 297 - 8 - MARK), (210 - 8 - MARK, 297 - 8 - MARK)]  # 左下原点
BASELINE_MM = 3.5                # 枠の下からベースラインまで (mm)．g・y などの下の突き出しの余裕
PER_PAGE = COLS * ROWS
BLUE = (0.62, 0.82, 0.95)


def build(stage: str, chars: list[str]):
    pages = [chars[i:i + PER_PAGE] for i in range(0, len(chars), PER_PAGE)]
    (ROOT / "templates").mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(ROOT / "templates" / f"{stage}.pdf"), pagesize=A4)
    c.setTitle(f"手書きフォント テンプレート {stage}")
    layout = {"pitch": [PITCH_X, PITCH_Y], "box": [BOX_W, BOX_H], "x0": X0, "y_top": Y_TOP,
              "marks": MARK_POS, "mark": MARK, "baseline": BASELINE_MM, "cols": COLS, "rows": ROWS, "pages": []}
    for pi, page in enumerate(pages, 1):
        # 位置合わせの印
        c.setFillColorRGB(0, 0, 0)
        for (mx, my) in MARK_POS:
            c.rect(mx * mm, my * mm, MARK * mm, MARK * mm, stroke=0, fill=1)
        # 見出し
        c.setFillColorRGB(0.2, 0.2, 0.2)
        c.setFont("UD", 10)
        c.drawString(20 * mm, 297 * mm - 13 * mm, f"手書きフォント {stage}  {pi}/{len(pages)} ページ")
        notes = ("黒の太めのペンで，薄い字の見本はなぞらず枠いっぱいに書く (枠・補助線・見本の薄い線は読み取りで消える)．"
                 "英字・数字は下の太めの線 (ベースライン) に底をそろえ，大きめに．かな・漢字は枠に収める．四隅の黒い四角は隠さない．")
        c.setFont("UD", 7.5)
        line, y = "", 297 - 17.5
        limit = 168 * mm   # 本文の幅．四隅の黒い四角 (x 194 mm から) に掛からない範囲
        for chx in notes:
            if pdfmetrics.stringWidth(line + chx, "UD", 7.5) > limit:
                c.drawString(20 * mm, y * mm, line)
                line, y = "", y - 3.8
            line += chx
        if line:
            c.drawString(20 * mm, y * mm, line)
        cells = []
        for idx, ch in enumerate(page):
            r, k = divmod(idx, COLS)
            x = X0 + k * PITCH_X
            y_box_top = Y_TOP - r * PITCH_Y
            y_box_bottom = y_box_top - BOX_H
            # 見本 (枠の中．薄い灰色．枠線より先に描く)
            c.setFillColorRGB(SAMPLE_GRAY, SAMPLE_GRAY, SAMPLE_GRAY)
            if ch.isascii():
                size = 14.0
                c.setFont("UD", size * 72 / 25.4)
                c.drawCentredString((x + BOX_W / 2) * mm, (y_box_bottom + BASELINE_MM) * mm, ch)
            else:
                size = 15.5
                c.setFont("UD", size * 72 / 25.4)
                c.drawCentredString((x + BOX_W / 2) * mm, (y_box_bottom + BOX_H / 2 - 0.36 * size) * mm, ch)
            # 枠
            c.setStrokeColorRGB(*BLUE)
            c.setLineWidth(0.6)
            c.rect(x * mm, y_box_bottom * mm, BOX_W * mm, BOX_H * mm, stroke=1, fill=0)
            if GUIDES:   # 中心の十字の補助線 (スキャンに残るときは --no-guides で消す)
                c.setLineWidth(0.3)
                c.setDash(1.2, 1.2)
                c.line((x + BOX_W / 2) * mm, y_box_bottom * mm, (x + BOX_W / 2) * mm, y_box_top * mm)
                c.line(x * mm, (y_box_bottom + BOX_H / 2) * mm, (x + BOX_W) * mm, (y_box_bottom + BOX_H / 2) * mm)
                c.setDash()
            # ベースライン (枠の下から 2 mm)
            c.setLineWidth(0.5)
            c.line(x * mm, (y_box_bottom + BASELINE_MM) * mm, (x + BOX_W) * mm, (y_box_bottom + BASELINE_MM) * mm)
            cells.append({"ch": ch, "col": k, "row": r, "x": x, "y_bottom": y_box_bottom})
        layout["pages"].append({"page": pi, "cells": cells})
        c.showPage()
    c.save()
    return layout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", help="この段だけを作る (data/<段>.txt の字．追加の段は plan_write.py で作る)")
    ap.add_argument("--chars-file", help="段の字の一覧を別のファイルから読む")
    ap.add_argument("--no-guides", action="store_true",
                    help="枠の中の十字の補助線を描かない (スキャンで補助線が字に残るとき．枠とベースラインは残す)")
    a = ap.parse_args()
    global GUIDES
    GUIDES = not a.no_guides
    lay_p = ROOT / "data" / "layout.json"
    out = json.loads(lay_p.read_text(encoding="utf-8")) if lay_p.exists() else {}   # ほかの段 (parts など) は残す
    for stage in ([a.stage] if a.stage else ["stage1", "stage2"]):
        src = Path(a.chars_file) if a.chars_file else ROOT / "data" / f"{stage}.txt"
        if not src.exists():
            continue
        chars = [ch for ch in src.read_text(encoding="utf-8").split("\n") if ch]
        if not chars:
            continue   # 段 2 を作らないとき
        out[stage] = build(stage, chars)
        print(stage, len(chars), "字", len(out[stage]["pages"]), "ページ")
    lay_p.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")


main()
