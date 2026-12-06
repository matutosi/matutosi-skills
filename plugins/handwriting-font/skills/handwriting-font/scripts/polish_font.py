"""FontForge で仕上げる (ffpython で実行)．trace_font.py が作った TTF を読み，
重なりの除去・極値の追加・点の整理・向きの修正を行い，必要なら字間を詰め，TTF と OTF で書き出す．
ffpython scripts/polish_font.py [--in out/MyHand.ttf] [--out out/MyHand_ff] [--tight | --palt] [--side 80] [--min-adv 700]
  --tight: かな・漢字を可変幅にする (文字の幅 + 左右 side，最低 min-adv)．既定は全角 1000 の固定幅．
  --palt:  全角幅 1000 のまま，詰めた形を OpenType の palt (プロポーショナル詰め) に入れる．縦書き・表・等幅で崩れず，
           Word・InDesign・ブラウザでは palt (「文字の間隔を詰める」) を選ぶと詰まる．palt を使わない書き込み (PyMuPDF など) は全角幅になる．
出力: <out>.ttf, <out>.otf
"""
import argparse
import sys

import fontforge

sys.stdout.reconfigure(encoding="utf-8")
ap = argparse.ArgumentParser()
ap.add_argument("--in", dest="src", default="out/MyHand.ttf")
ap.add_argument("--out", default="out/MyHand_ff")
ap.add_argument("--tight", action="store_true")
ap.add_argument("--palt", action="store_true")
ap.add_argument("--side", type=int, default=80)
ap.add_argument("--min-adv", type=int, default=700)
a = ap.parse_args()
if a.tight and a.palt:
    raise SystemExit("--tight と --palt は同時に使えない (幅を直接詰めるか，palt に持つか)")

f = fontforge.open(a.src)
palt_sub = None
if a.palt:
    f.addLookup("palt", "gpos_single", (), (("palt", (("DFLT", ("dflt",)), ("kana", ("dflt", "JAN ")), ("hani", ("dflt", "JAN ")), ("latn", ("dflt",)))),))
    f.addLookupSubtable("palt", "palt-1")
    palt_sub = "palt-1"
palts = 0
n = 0
tight = 0
for g in f.glyphs():
    if g.glyphname in (".notdef", "space", "uni3000") or not g.isWorthOutputting():
        continue
    g.removeOverlap()
    g.addExtrema()
    g.simplify(1.0)
    g.round()
    g.correctDirection()
    n += 1
    cp = g.unicode
    name = g.glyphname
    if "." in name and name.startswith("uni"):   # 異体 (uni0041.alt1 など): 元の字に従う (英数の異体は詰めない)
        try:
            cp = int(name[3:].split(".")[0], 16)
        except ValueError:
            pass
    if (a.tight or a.palt) and cp > 0x7E:
        xmin, ymin, xmax, ymax = g.boundingBox()
        if xmax > xmin:
            adv = max(int(xmax - xmin + 2 * a.side), a.min_adv)
            dx = a.side + (adv - 2 * a.side - (xmax - xmin)) / 2 - xmin
            if a.palt:
                if adv < g.width:   # 全角幅より詰まる字だけ．字の位置を dx ずらし，送りを (adv - 全角幅) 縮める
                    g.addPosSub(palt_sub, int(round(dx)), 0, int(adv - g.width), 0)
                    palts += 1
            else:
                g.transform((1, 0, 0, 1, dx, 0))
                g.width = adv
                tight += 1
f.fontname = f.fontname  # 名前はそのまま
if hasattr(f, "os2_use_typo_metrics"):
    f.os2_use_typo_metrics = True   # 行の高さを sTypo* で決める (和文では必須．trace_font.py と同じ)
f.generate(a.out + ".ttf")
f.generate(a.out + ".otf")
print(f"仕上げ {n} 字 (字間を詰めた {tight} 字" + (f"・palt に入れた {palts} 字" if a.palt else "") + f") → {a.out}.ttf / .otf")
