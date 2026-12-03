"""切り出した文字画像 (out/cells/*/U+XXXX.bmp) を potrace で輪郭にして，TTF を作る．
python -I trace_font.py [--name MyHand] [--out out/MyHand.ttf]
- 座標: 枠の幅 18 mm = 1000 単位．ベースラインが y=0．
- 英数字・ASCII 記号は文字幅 (字間は左右 70 単位) の可変幅，かな・漢字・全角記号は 1000 の固定幅．
- かな・漢字は，ほかのフォントと上下の位置が合うよう，枠の中心が 380 になるよう持ち上げる．
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.ttGlyphPen import TTGlyphPen

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path.cwd()   # 作業フォルダ (data/・templates/・scans/・out/ を置く場所)
K_DPI = 400
INSET_MM = 0.7
PAD = 4
UNITS_PER_MM = 1000 / 18.0
SIDE = 70           # ASCII の左右の余白
CJK_CENTER = 380    # かな・漢字の枠の中心の高さ
ASCENT, DESCENT = 880, -120

NUM = re.compile(r"-?\d+(?:\.\d+)?")


def parse_potrace_svg(svg: str):
    """potrace の SVG から，輪郭の列 [[('M',(x,y)), ('C',(p1,p2,p3)), ('L',p), ..., 'Z'], ...] を返す．
    座標は potrace の内部単位 (ピクセル x 10，y は下から上)．"""
    paths = re.findall(r'<path d="([^"]+)"', svg)
    contours = []
    for d in paths:
        toks = re.findall(r"[MmCcLlZz]|-?\d+(?:\.\d+)?", d)
        i, cur, start, cmd = 0, (0.0, 0.0), (0.0, 0.0), None
        segs = []
        while i < len(toks):
            t = toks[i]
            if t in "MmCcLlZz":
                cmd = t
                i += 1
                if cmd in "Zz":
                    segs.append(("Z", None))
                    cur = start
                    continue
            if cmd in "Mm":
                x, y = float(toks[i]), float(toks[i + 1]); i += 2
                cur = (x, y) if cmd == "M" else (cur[0] + x, cur[1] + y)
                start = cur
                segs.append(("M", cur))
                cmd = "L" if cmd == "M" else "l"   # 続く座標は線分
            elif cmd in "Cc":
                v = [float(toks[i + j]) for j in range(6)]; i += 6
                if cmd == "c":
                    p1 = (cur[0] + v[0], cur[1] + v[1]); p2 = (cur[0] + v[2], cur[1] + v[3]); p3 = (cur[0] + v[4], cur[1] + v[5])
                else:
                    p1, p2, p3 = (v[0], v[1]), (v[2], v[3]), (v[4], v[5])
                segs.append(("C", (p1, p2, p3)))
                cur = p3
            elif cmd in "Ll":
                x, y = float(toks[i]), float(toks[i + 1]); i += 2
                cur = (x, y) if cmd == "L" else (cur[0] + x, cur[1] + y)
                segs.append(("L", cur))
            else:
                i += 1
        contours.append(segs)
    return contours


def to_font_xy(p, baseline_mm, shift_y):
    px, py = p[0] / 10.0, p[1] / 10.0   # ピクセル
    x_mm = INSET_MM + (px - PAD) * 25.4 / K_DPI
    y_mm = INSET_MM + (py - PAD) * 25.4 / K_DPI
    return (x_mm * UNITS_PER_MM, (y_mm - baseline_mm) * UNITS_PER_MM + shift_y)


def signed_area(contour_pts):
    a = 0.0
    n = len(contour_pts)
    for i in range(n):
        x1, y1 = contour_pts[i]
        x2, y2 = contour_pts[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return a / 2


def make_glyph(contours, baseline_mm, shift_y, dx, flip):
    pen = TTGlyphPen(None)
    cpen = Cu2QuPen(pen, max_err=1.5, reverse_direction=flip)
    for segs in contours:
        open_ = False
        for kind, val in segs:
            if kind == "M":
                if open_:
                    cpen.closePath()
                x, y = to_font_xy(val, baseline_mm, shift_y)
                cpen.moveTo((x + dx, y))
                open_ = True
            elif kind == "L":
                x, y = to_font_xy(val, baseline_mm, shift_y)
                cpen.lineTo((x + dx, y))
            elif kind == "C":
                pts = [to_font_xy(p, baseline_mm, shift_y) for p in val]
                cpen.curveTo(*[(x + dx, y) for x, y in pts])
            elif kind == "Z":
                if open_:
                    cpen.closePath()
                    open_ = False
        if open_:
            cpen.closePath()
    return pen.glyph()


def bounds_x(contours, baseline_mm, shift_y):
    xs = []
    for segs in contours:
        for kind, val in segs:
            if kind in ("M", "L"):
                xs.append(to_font_xy(val, baseline_mm, shift_y)[0])
            elif kind == "C":
                xs.extend(to_font_xy(p, baseline_mm, shift_y)[0] for p in val)
    return (min(xs), max(xs)) if xs else (0, 0)


def contour_orientation_is_ccw(contours, baseline_mm, shift_y):
    """最大の輪郭の向きが反時計回り (y 上向き) か．"""
    best, best_a = None, 0
    for segs in contours:
        pts = []
        for kind, val in segs:
            if kind in ("M", "L"):
                pts.append(to_font_xy(val, baseline_mm, shift_y))
            elif kind == "C":
                pts.append(to_font_xy(val[2], baseline_mm, shift_y))
        if len(pts) >= 3:
            a = signed_area(pts)
            if abs(a) > abs(best_a):
                best, best_a = pts, a
    return best_a > 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="MyHand")
    ap.add_argument("--out", default=str(ROOT / "out" / "MyHand.ttf"))
    ap.add_argument("--turd", type=int, default=8)
    ap.add_argument("--alpha", type=float, default=1.0)
    ap.add_argument("--no-pending", action="store_true", help="評価していない組み立ての字 (out/cells/composed) を入れない")
    a = ap.parse_args()
    layout = json.loads((ROOT / "data" / "layout.json").read_text(encoding="utf-8"))
    stages = [s for s in layout if not s.startswith("parts")]   # 書いた字の段 (layout.json の順．部品の段 parts* を除く)
    baseline_mm = layout[stages[0]]["baseline"]
    box_h_mm = layout[stages[0]]["box"][1]

    # 弱い順に重ねる: 組み立てた字 (未評価) → 評価で固定した字 → 書いた字 (後の段が先の段を上書き)
    order_dirs = ([] if a.no_pending else ["composed"]) + ["approved"] + stages
    cell_files = {}
    for stage in order_dirs:
        for f in sorted((ROOT / "out" / "cells" / stage).glob("U+*.bmp")):
            cell_files[int(f.stem[2:], 16)] = f
    glyphs, metrics, cmap = {}, {}, {}
    order = [".notdef", "space", "uni3000"]
    # .notdef: 枠
    p = TTGlyphPen(None)
    p.moveTo((80, -100)); p.lineTo((80, 780)); p.lineTo((720, 780)); p.lineTo((720, -100)); p.closePath()
    p.moveTo((140, -40)); p.lineTo((660, -40)); p.lineTo((660, 720)); p.lineTo((140, 720)); p.closePath()
    glyphs[".notdef"] = p.glyph(); metrics[".notdef"] = (800, 80)
    glyphs["space"] = TTGlyphPen(None).glyph(); metrics["space"] = (320, 0)
    glyphs["uni3000"] = TTGlyphPen(None).glyph(); metrics["uni3000"] = (1000, 0)
    cmap[0x20] = "space"; cmap[0xA0] = "space"; cmap[0x3000] = "uni3000"

    ok, fail = 0, []
    for cp, f in sorted(cell_files.items()):
        ch = chr(cp)
        with tempfile.TemporaryDirectory() as td:
            svg_path = Path(td) / "g.svg"
            r = subprocess.run(["potrace", "--svg", "-t", str(a.turd), "-a", str(a.alpha), "-O", "0.4",
                                "-r", str(K_DPI), str(f), "-o", str(svg_path)], capture_output=True, text=True)
            if r.returncode != 0 or not svg_path.exists():
                fail.append(ch); continue
            contours = parse_potrace_svg(svg_path.read_text(encoding="utf-8"))
        if not contours:
            fail.append(ch); continue
        ascii_ = 0x21 <= cp <= 0x7E
        shift_y = 0 if ascii_ else CJK_CENTER - (box_h_mm / 2 - baseline_mm) * UNITS_PER_MM
        xmin, xmax = bounds_x(contours, baseline_mm, shift_y)
        flip = contour_orientation_is_ccw(contours, baseline_mm, shift_y)
        if ascii_:
            dx = SIDE - xmin
            adv = max(int(round(xmax - xmin + 2 * SIDE)), 360)
        else:
            dx, adv = 0, 1000
        g = make_glyph(contours, baseline_mm, shift_y, dx, flip)
        name = f"uni{cp:04X}" if cp <= 0xFFFF else f"u{cp:X}"
        glyphs[name] = g
        lsb = int(min(x for x, _ in g.coordinates)) if len(g.coordinates) else 0
        metrics[name] = (adv, lsb)
        cmap[cp] = name
        order.append(name)
        ok += 1
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(list(glyphs.keys()))
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=ASCENT, descent=DESCENT)
    fb.setupNameTable({"familyName": a.name, "styleName": "Regular",
                       "uniqueFontIdentifier": f"{a.name}-Regular", "fullName": f"{a.name} Regular",
                       "psName": f"{a.name}-Regular", "version": "Version 1.000"})
    fb.setupOS2(sTypoAscender=ASCENT, sTypoDescender=DESCENT, sTypoLineGap=0,
                usWinAscent=ASCENT + 120, usWinDescent=-DESCENT + 120, fsType=0, achVendID="MTUH")
    fb.setupPost()
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    fb.save(a.out)
    print(f"グリフ {ok} 字を書き出し → {a.out}．失敗 {len(fail)} 字 {''.join(fail)}")


main()
