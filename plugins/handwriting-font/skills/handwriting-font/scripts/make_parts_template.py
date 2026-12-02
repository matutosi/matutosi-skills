"""部品 (偏・冠・囲みなど) を書くテンプレートを作る．書いていない漢字の組み立てに使う．
python -I make_parts_template.py [--min 4] [--min-outer 2] [--targets <字の一覧>]

- 書いていない漢字を IDS で分け，(部品, 位置) ごとに使う字数を数え，多いもの (--min 字以上．
  囲みの外側は --min-outer 字以上) を選ぶ．見本のフォントに無い珍しい部品は外す．
- 各枠に，その部品を含む字 (例字) を薄い灰色で印字し，**枠の上 (枠の外) に黒で「部品・位置」**を書く．
  書く人は，例字の中のその部品だけを，例字の中の位置と大きさで書く．囲み (「囲」) は外側だけを書く．
  色 (水色など) で区別しない．白黒の画面や印刷で見る人がいる．
- 枠の字は私用領域の符号 (U+E000〜) にし，extract_cells.py --stage parts でそのまま切り出せるようにする．
出力: templates/parts.pdf，data/layout.json の "parts"，data/parts_map.json ({私用の字: [部品, 位置, 例字]})，
      out/parts_needs.tsv (部品・位置・字数・例)
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

from fontTools.ttLib import TTCollection, TTFont as FTFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as K  # noqa: E402
import composelib as L  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
FONT = K.find_jp_font()
pdfmetrics.registerFont(TTFont("JP", FONT, **({"subfontIndex": 0} if FONT.lower().endswith(".ttc") else {})))
CMAP = set((TTCollection(FONT).fonts[0] if FONT.lower().endswith(".ttc") else FTFont(FONT)).getBestCmap())

COLS, ROWS = 10, 10
PITCH_X, PITCH_Y = 18.0, 25.0   # 枠の上に 4 mm の帯 (ラベル．読み取りの外)
BOX_W, BOX_H = 18.0, 20.0       # 段 1 のテンプレートと同じ枠 (書いた字と部品の大きさをそろえる)
X0, Y_TOP = 15.0, 297.0 - 30.0
SAMPLE_GRAY = 0.80
MARK = 8.0
MARK_POS = [(8, 8), (210 - 8 - MARK, 8), (8, 297 - 8 - MARK), (210 - 8 - MARK, 297 - 8 - MARK)]
BASELINE_MM = 3.5
PER_PAGE = COLS * ROWS
FRAME = (0.62, 0.82, 0.95)   # 枠は薄い線 (2 値化で消える明るさ)
POS_JA = {"L": "左", "R": "右", "T": "上", "B": "下", "M": "中", "C": "中"}
POS = {"⿰": "LR", "⿱": "TB", "⿲": "LMR", "⿳": "TMB"}
ENC = set("⿴⿵⿶⿷⿸⿹⿺")


def needs(ids, targets):
    need = defaultdict(list)
    for ch in targets:
        t = L.top(ids, ch)
        if not t:
            continue
        idc, kids = t
        if idc in POS:
            for p, k in zip(POS[idc], kids):
                if isinstance(k, str):
                    need[(k, p if p != "M" else ("C" if idc == "⿲" else "M"))].append(ch)
        elif idc in ENC:
            o, i = kids
            if isinstance(o, str):
                need[(o, "O" + idc)].append(ch)
    return need


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min", type=int, default=4)
    ap.add_argument("--min-outer", type=int, default=2)
    ap.add_argument("--targets")
    ap.add_argument("--force", action="store_true", help="書いた部品があっても作り直す (書いた部品との対応が切れる)")
    a = ap.parse_args()
    if K.chars_in("parts") and not a.force:
        raise SystemExit("部品をもう書いて切り出してある．作り直すと data/parts_map.json との対応が切れる．"
                         "作り直すなら out/cells/parts を別の場所へ移してから --force を付ける")
    ids = L.load_ids()
    written = K.written_chars()
    if a.targets:
        targets = K.read_charlist(a.targets)
    else:
        targets = []
        for s in K.written_stages():
            targets += [c for c in K.read_charlist(K.DATA / f"{s}.txt") if c not in targets]
    targets = [c for c in targets if ord(c) >= 0x4E00 and c not in written]
    need = needs(ids, targets)
    rows = sorted(need.items(), key=lambda kv: -len(kv[1]))
    (K.ROOT / "out").mkdir(exist_ok=True)
    (K.ROOT / "out" / "parts_needs.tsv").write_text(
        "部品\t位置\t字数\t例\n" + "".join(f"{c}\t{p}\t{len(v)}\t{''.join(v[:12])}\n" for (c, p), v in rows), encoding="utf-8")
    pick = [(c, p, v) for (c, p), v in rows
            if ord(c) in CMAP and ((p.startswith("O") and len(v) >= a.min_outer) or len(v) >= a.min)]
    order = {"L": 0, "T": 1, "O": 2, "R": 3, "B": 4, "M": 5, "C": 5}
    pick.sort(key=lambda r: (order[r[1][0]], -len(r[2])))
    if not pick:
        raise SystemExit("書く部品が無い (--min を下げる)")
    pmap, chars = {}, []
    for i, (comp, pos, v) in enumerate(pick):
        pua = chr(0xE000 + i)
        pmap[pua] = [comp, pos, v[0]]
        chars.append(pua)
    pages = [chars[i:i + PER_PAGE] for i in range(0, len(chars), PER_PAGE)]
    (K.ROOT / "templates").mkdir(exist_ok=True)
    c = canvas.Canvas(str(K.ROOT / "templates" / "parts.pdf"), pagesize=A4)
    c.setTitle("手書きフォント 部品のテンプレート")
    lay = {"pitch": [PITCH_X, PITCH_Y], "box": [BOX_W, BOX_H], "x0": X0, "y_top": Y_TOP,
           "marks": MARK_POS, "mark": MARK, "baseline": BASELINE_MM, "cols": COLS, "rows": ROWS, "pages": []}
    for pi, page in enumerate(pages, 1):
        c.setFillColorRGB(0, 0, 0)
        for (mx, my) in MARK_POS:
            c.rect(mx * mm, my * mm, MARK * mm, MARK * mm, stroke=0, fill=1)
        c.setFillColorRGB(0.2, 0.2, 0.2)
        c.setFont("JP", 10)
        c.drawString(20 * mm, (297 - 13) * mm, f"手書きフォント 部品  {pi}/{len(pages)} ページ")
        c.setFont("JP", 7.5)
        c.drawString(20 * mm, (297 - 17.5) * mm, "枠の上の黒い字が，書く部品と位置．枠の中の薄い字は例字．その部品だけを，例字の中の位置と大きさで書く．")
        c.drawString(20 * mm, (297 - 21.3) * mm, "「囲」は外側 (門・辶・广など) だけを書く．枠の外と薄い字は読み取りに入らない．")
        cells = []
        for idx, ch in enumerate(page):
            r, k = divmod(idx, COLS)
            x = X0 + k * PITCH_X
            y_top = Y_TOP - r * PITCH_Y
            y_bottom = y_top - BOX_H
            comp, pos, host = pmap[ch]
            size = 15.5
            c.setFillColorRGB(SAMPLE_GRAY, SAMPLE_GRAY, SAMPLE_GRAY)
            c.setFont("JP", size * 72 / 25.4)
            c.drawCentredString((x + BOX_W / 2) * mm, (y_bottom + BOX_H / 2 - 0.36 * size) * mm, host)
            c.setFillColorRGB(0, 0, 0)
            c.setFont("JP", 8)
            c.drawString((x + 0.8) * mm, (y_top + 1.0) * mm, comp)
            c.setFont("JP", 6.5)
            c.drawString((x + 4.5) * mm, (y_top + 1.0) * mm, "囲" if pos.startswith("O") else POS_JA.get(pos, pos))
            c.setStrokeColorRGB(*FRAME)
            c.setLineWidth(0.6)
            c.rect(x * mm, y_bottom * mm, BOX_W * mm, BOX_H * mm, stroke=1, fill=0)
            cells.append({"ch": ch, "col": k, "row": r, "x": x, "y_bottom": y_bottom})
        lay["pages"].append({"page": pi, "cells": cells})
        c.showPage()
    c.save()
    allay = K.layout()
    allay["parts"] = lay
    (K.DATA / "layout.json").write_text(json.dumps(allay, ensure_ascii=False), encoding="utf-8")
    (K.DATA / "parts_map.json").write_text(json.dumps(pmap, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"対象 {len(targets)} 字．部品と位置の組 {len(rows)}．書く部品 {len(chars)} 個・{len(pages)} ページ → templates/parts.pdf")


if __name__ == "__main__":
    main()
