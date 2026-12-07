"""切り出した文字画像 (out/cells/*/U+XXXX.bmp) を potrace で輪郭にして，TTF を作る．
python -I trace_font.py [--name MyHand] [--out out/MyHand.ttf] [--upscale 2] [--no-normalize]
- 座標: 枠の幅 18 mm = 1000 単位．ベースラインが y=0．
- 英数字・ASCII 記号は文字幅 (字間は左右 70 単位) の可変幅，かな・漢字・全角記号は 1000 の固定幅．
- かな・漢字は，ほかのフォントと上下の位置が合うよう，枠の中心が 380 になるよう持ち上げる．
- 輪郭にする前に字の画像を --upscale 倍に拡大し (少しぼかしてから)，2 値に戻す．縁の段差が減り，細い払いが切れにくい．
- 書いた字のうち，大きさ・位置が同じ種類 (かな・漢字) の中央値から大きく外れた字だけを，中央値へ半分寄せる．
  すべてをそろえると手書きのばらつきが消えるので，外れた字だけにする．一覧は out/size_outliers.tsv．
  組み立てた字・評価で固定した字は動かさない．--no-normalize で寄せない．
- 和文フォントとして，OS/2 の USE_TYPO_METRICS (fsSelection の bit 7) と BASE 表 (ideo -120・romn 0) を入れる．
"""
import argparse
import json
import re
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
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

# 大きさ・位置の寄せ (書いた字のかな・漢字だけ)
SIZE_OUT = 0.25     # 大きさ (外接枠の長いほうの辺) が中央値の ±25% を超えたら外れ
POS_OUT = 120       # 中心が中央値から 120 単位 (字の幅の 12%) を超えてずれたら外れ
MIN_CLASS = 10      # 中央値を出すのに要る字数
VARIANT_PUA = 0xE000  # 異体を割り当てる私用領域の最初の符号
SMALL_KANA = set("ぁぃぅぇぉっゃゅょゎゕゖァィゥェォッャュョヮヵヶ")

# 和文の基準線 (BASE 表)．仮想ボディの下端 (ideo) は DESCENT と同じ．
BASE_FEA = f"""table BASE {{
  HorizAxis.BaseTagList ideo romn;
  HorizAxis.BaseScriptList DFLT romn {DESCENT} 0, hani ideo {DESCENT} 0, kana ideo {DESCENT} 0, latn romn {DESCENT} 0;
}} BASE;
"""

NUM = re.compile(r"-?\d+(?:\.\d+)?")


def glyph_class(cp: int):
    """大きさをそろえる対象の種類．対象外は None (英数・記号・小さいかな・長音など)．"""
    ch = chr(cp)
    if ch in SMALL_KANA:
        return None
    if 0x3041 <= cp <= 0x3096 or 0x30A1 <= cp <= 0x30FA:
        return "kana"
    if 0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF or 0xF900 <= cp <= 0xFAFF:
        return "kanji"
    return None


def prep_bitmap(src: Path, up: int, dst: Path) -> Path:
    """字の画像を up 倍に拡大して 2 値に戻す (縁の段差を減らす)．up=1 なら元のまま．"""
    if up <= 1:
        return src
    img = cv2.imdecode(np.fromfile(str(src), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    img = cv2.GaussianBlur(img, (0, 0), 0.6)
    img = cv2.resize(img, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC)
    img = np.where(img < 128, 0, 255).astype(np.uint8)
    cv2.imencode(".bmp", img)[1].tofile(str(dst))
    return dst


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


def stroke_contours(jpath: Path):
    """ペンの線のデータ (out/strokes/<段>/U+XXXX.json．extract_cells.py が書く) から，画像と potrace を通さずに輪郭を作る．
    線を一定の太さ (ペンの太さ) の丸い筆にして重ね，potrace と同じ形式の輪郭 (座標は画素 x 10 x UP，y は下から上) で返す．"""
    import json as _json
    from shapely.geometry import LineString, Point
    from shapely.geometry.polygon import orient
    from shapely.ops import unary_union
    d = _json.loads(jpath.read_text(encoding="utf-8"))
    w, h = float(d["w"]), int(d["h"])
    geoms = []
    for pts in d["strokes"]:
        a = np.array(pts, float)
        for _ in range(2 if len(a) >= 5 else 0):   # 手の震えを均す (端の点は動かさない)
            b = a.copy()
            b[1:-1] = (a[:-2] + 2 * a[1:-1] + a[2:]) / 4
            a = b
        geoms.append(Point(a[0]).buffer(w / 2, quad_segs=8) if len(a) == 1 else LineString(a).buffer(w / 2, quad_segs=8))
    if not geoms:
        return []
    u = unary_union(geoms).simplify(0.25)
    polys = [u] if u.geom_type == "Polygon" else list(getattr(u, "geoms", []))

    def pt(q):
        return ((q[0] + PAD) * 10 * UP, (h + PAD - q[1]) * 10 * UP)
    contours = []
    for poly in polys:
        if poly.is_empty:
            continue
        poly = orient(poly, 1.0)   # 外側と穴で向きを逆に (塗りつぶしの規則のため)
        for ring in [poly.exterior, *poly.interiors]:
            q = list(ring.coords)[:-1]
            if len(q) < 3:
                continue
            contours.append([("M", pt(q[0]))] + [("L", pt(x)) for x in q[1:]] + [("Z", None)])
    return contours


def strokes_for(f: Path):
    """セルの画像 f に対応する，画像より新しい線のデータの輪郭 (無い・古いときは None)．"""
    j = ROOT / "out" / "strokes" / f.parent.name / (f.stem + ".json")
    if not j.exists() or j.stat().st_mtime < f.stat().st_mtime - 2:
        return None
    try:
        if strokes_match(j, f) < STROKES_IOU:   # 画像と合わない (画像から切り出した段・手直しした字) は potrace に戻す
            return None
        return stroke_contours(j) or None
    except Exception:
        return None


STROKES_IOU = 0.7   # 線を描き直した画像と，セルの画像の重なり (IoU) がこれ未満なら線のデータを使わない


def strokes_match(jpath: Path, bmp: Path) -> float:
    """線のデータ (jpath) を描き直した墨と，セルの画像 (bmp．4 画素の余白つき) の IoU．"""
    import json as _json
    d = _json.loads(jpath.read_text(encoding="utf-8"))
    h, wd, w = int(d["h"]), int(d["wd"]), float(d["w"])
    img = cv2.imdecode(np.fromfile(str(bmp), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    if img is None or img.shape != (h + 2 * PAD, wd + 2 * PAD):
        return 0.0
    ink = img[PAD:-PAD, PAD:-PAD] < 128
    mine = np.zeros((h, wd), np.uint8)
    th = max(1, round(w))
    for pts in d["strokes"]:
        q = np.round(np.array(pts) * 4).astype(np.int32)
        if len(q) == 1:
            cv2.circle(mine, tuple((q[0] // 4).tolist()), max(1, th // 2), 255, -1)
        else:
            cv2.polylines(mine, [q], False, 255, thickness=th, shift=2)
    mine = mine > 0
    union = int((mine | ink).sum())
    return float((mine & ink).sum()) / union if union else 0.0


UP = 1   # main() が --upscale を入れる (potrace の座標を元の画素に戻す割り)


def to_font_xy(p, baseline_mm, shift_y):
    px, py = p[0] / 10.0 / UP, p[1] / 10.0 / UP   # 元の画像のピクセル
    x_mm = INSET_MM + (px - PAD) * 25.4 / K_DPI
    y_mm = INSET_MM + (py - PAD) * 25.4 / K_DPI
    return (x_mm * UNITS_PER_MM, (y_mm - baseline_mm) * UNITS_PER_MM + shift_y)


def all_points(contours, baseline_mm, shift_y):
    pts = []
    for segs in contours:
        for kind, val in segs:
            if kind in ("M", "L"):
                pts.append(to_font_xy(val, baseline_mm, shift_y))
            elif kind == "C":
                pts.extend(to_font_xy(p, baseline_mm, shift_y) for p in val)
    return pts


def ink_box(contours, baseline_mm, shift_y):
    """字の外接枠 (フォントの単位)．(大きさ = 長いほうの辺, 中心 x, 中心 y)．"""
    pts = all_points(contours, baseline_mm, shift_y)
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    return max(w, h), (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2


EXTREME = (0.5, 1.6)   # 見本で補正しても中央値のこの範囲を外れる字は，切り出しの不具合を疑って動かさない


def ref_boxes(cps):
    """見本のフォント (テンプレートの見本と同じ) での字の外接枠 {cp: (大きさ, 中心 x, 中心 y)}．
    「口」は小さく「ド」は濁点で右に寄る，のような字ごとの本来の大きさ・位置を知るため．見本が無ければ {}．"""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))   # python -I では自分の置き場が検索に入らない
        from common import find_jp_font
        from fontTools.ttLib import TTFont
        from PIL import ImageFont
        path = find_jp_font()
        cmap = TTFont(path, fontNumber=0, lazy=True).getBestCmap()
        font = ImageFont.truetype(path, 1000, index=0)
    except (Exception, SystemExit) as e:
        print(f"見本のフォントが使えないので，字ごとの本来の大きさを見ずに寄せる ({e})")
        return {}
    out = {}
    for cp in cps:
        if cp not in cmap:
            continue
        l, t, r, b = font.getbbox(chr(cp), anchor="ls")   # y は下向き
        if r <= l or b <= t:
            continue
        out[cp] = (max(r - l, b - t), (l + r) / 2 - font.getlength(chr(cp)) / 2, -(t + b) / 2)
    return out


def plan_normalize(boxes, ref=None):
    """boxes: {cp: (class, size, cx, cy)}，ref: 見本のフォントでの {cp: (size, cx, cy)}．
    外れた字の寄せ方 {cp: (倍率, 中心, 移動 dx, dy, 理由)} を返す (動かさず報告だけの字は倍率 1・移動 0)．
    見本があれば，その字の本来の大きさの比・中心のずれを差し引いてから外れを判定する．"""
    ref = ref or {}
    plan = {}
    for cls in ("kana", "kanji"):
        items = {cp: b for cp, b in boxes.items() if b[0] == cls}
        if len(items) < MIN_CLASS:
            continue
        med_s = statistics.median(b[1] for b in items.values())
        med_x = statistics.median(b[2] for b in items.values())
        med_y = statistics.median(b[3] for b in items.values())
        rs = [ref[cp] for cp in items if cp in ref]
        use_ref = len(rs) >= MIN_CLASS
        if use_ref:
            rm_s = statistics.median(r[0] for r in rs)
            rm_x = statistics.median(r[1] for r in rs)
            rm_y = statistics.median(r[2] for r in rs)
        for cp, (_, s, cx, cy) in items.items():
            er, ex, ey = 1.0, 0.0, 0.0   # 本来の大きさの比・中心のずれ (見本の字から)
            if use_ref and cp in ref:
                er, ex, ey = ref[cp][0] / rm_s, ref[cp][1] - rm_x, ref[cp][2] - rm_y
            rel = s / med_s / er if s > 0 else 0
            if not (EXTREME[0] <= rel <= EXTREME[1]):
                plan[cp] = (1.0, (cx, cy), 0.0, 0.0, f"要確認 (大きさ {rel:.0%}．切り出しの不具合か．動かさない)")
                continue
            why, scale, dx, dy = [], 1.0, 0.0, 0.0
            if abs(rel - 1) > SIZE_OUT:
                target = med_s * er
                scale = (s + target) / 2 / s   # 本来の大きさへ半分寄せる
                why.append(f"大きさ {rel:.0%}")
            dev_x, dev_y = (cx - med_x) - ex, (cy - med_y) - ey
            if abs(dev_x) > POS_OUT:
                dx = -dev_x / 2
                why.append(f"左右 {dev_x:+.0f}")
            if abs(dev_y) > POS_OUT:
                dy = -dev_y / 2
                why.append(f"上下 {dev_y:+.0f}")
            if why:
                plan[cp] = (scale, (cx, cy), dx, dy, "・".join(why))
    return plan


def moves(p):
    return p is not None and (abs(p[0] - 1) > 1e-6 or p[2] or p[3])


def signed_area(contour_pts):
    a = 0.0
    n = len(contour_pts)
    for i in range(n):
        x1, y1 = contour_pts[i]
        x2, y2 = contour_pts[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return a / 2


def make_glyph(contours, baseline_mm, shift_y, dx, flip, norm=None):
    """norm: (倍率, (中心 x, y), 移動 dx, dy) で字を中心のまわりに拡大・縮小して動かす (寄せ)．"""
    pen = TTGlyphPen(None)
    cpen = Cu2QuPen(pen, max_err=1.5, reverse_direction=flip)

    def xy(p):
        x, y = to_font_xy(p, baseline_mm, shift_y)
        if norm:
            s, (cx, cy), mx, my = norm
            x, y = cx + (x - cx) * s + mx, cy + (y - cy) * s + my
        return (x + dx, y)

    for segs in contours:
        open_ = False
        for kind, val in segs:
            if kind == "M":
                if open_:
                    cpen.closePath()
                cpen.moveTo(xy(val))
                open_ = True
            elif kind == "L":
                cpen.lineTo(xy(val))
            elif kind == "C":
                cpen.curveTo(*[xy(p) for p in val])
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
    ap.add_argument("--upscale", type=int, default=2, help="輪郭にする前に字の画像を何倍にするか (1 で拡大しない)")
    ap.add_argument("--no-normalize", action="store_true", help="大きさ・位置の外れた字を寄せない")
    ap.add_argument("--no-fallback", action="store_true", help="代わりのフォントから作った字 (out/cells/fallback．fill_fallback.py) を入れない")
    ap.add_argument("--skip-composed", default=str(ROOT / "data" / "compose_skip.txt"),
                    help="この一覧の字は組み立ての字 (out/cells/composed) を入れない (既定: 評価で外した字 data/compose_skip.txt)")
    ap.add_argument("--no-variants", action="store_true", help="異体 (段 alt*) を入れない")
    ap.add_argument("--from-strokes", action="store_true",
                    help="ペンの線のデータ (out/strokes/．extract_cells.py が書く) がある字は，画像と potrace を通さず線から直接輪郭を作る (要 shapely)")
    a = ap.parse_args()
    sp = Path(a.skip_composed)
    skip_composed = {c for c in sp.read_text(encoding="utf-8") if not c.isspace()} if sp.exists() else set()
    global UP
    UP = max(1, a.upscale)
    layout = json.loads((ROOT / "data" / "layout.json").read_text(encoding="utf-8"))
    stages = [s for s in layout if not s.startswith(("parts", "alt"))]   # 書いた字の段 (layout.json の順．部品の段 parts* と異体の段 alt* を除く)
    baseline_mm = layout[stages[0]]["baseline"]
    box_h_mm = layout[stages[0]]["box"][1]

    # 弱い順に重ねる: 代わりのフォントから作った字 → 組み立てた字 (未評価) → 評価で固定した字 → 書いた字 (後の段が先の段を上書き)
    order_dirs = ([] if a.no_fallback else ["fallback"]) + ([] if a.no_pending else ["composed"]) + ["approved"] + stages
    cell_files, written = {}, set()
    for stage in order_dirs:
        for f in sorted((ROOT / "out" / "cells" / stage).glob("U+*.bmp")):
            cp_ = int(f.stem[2:], 16)
            if stage == "composed" and chr(cp_) in skip_composed:
                continue
            cell_files[cp_] = f
            if stage in stages:
                written.add(cp_)
            else:
                written.discard(cp_)   # 後から重ねた組み立て・固定の字は寄せない
    # 異体 (段 alt*．plan_variants.py): 私用領域 (U+E000 から順) に割り当て，<出力>_variants.json に {字: [異体の符号…]} を書く．
    # PyMuPDF などは OpenType の自動の切り替えを使わないので，書き込む側がこの表で形を選ぶ
    # 段は layout の alt* と，テンプレートを使わない out/cells/alt* (ml_generate.py --variant の alt_ml など)
    variants, var_names, base_of, pua = {}, {}, {}, VARIANT_PUA
    alt_stages = [s for s in layout if s.startswith("alt")]
    alt_stages += sorted(d.name for d in (ROOT / "out" / "cells").glob("alt*") if d.is_dir() and d.name not in alt_stages)
    for stage in alt_stages if not a.no_variants else []:
        for f in sorted((ROOT / "out" / "cells" / stage).glob("U+*.bmp")):
            base = int(f.stem[2:], 16)
            if base not in cell_files:   # 1 つ目の形が無い字の異体は入れない
                continue
            cell_files[pua] = f
            base_of[pua] = base   # 字の幅・高さの扱いは元の字に従う (英数の異体も英数として組む)
            var_names[pua] = f"uni{base:04X}.{stage}" if base <= 0xFFFF else f"u{base:X}.{stage}"
            variants.setdefault(chr(base), []).append(chr(pua))
            pua += 1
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

    # 1. 輪郭にする (拡大してから potrace．小さな点を消す -t は面積なので倍率の 2 乗で)
    ok, fail, traced, from_strokes = 0, [], {}, 0
    for cp, f in sorted(cell_files.items()):
        if a.from_strokes:
            sc = strokes_for(f)
            if sc:
                traced[cp] = sc
                from_strokes += 1
                continue
        with tempfile.TemporaryDirectory() as td:
            src = prep_bitmap(f, UP, Path(td) / "up.bmp")
            svg_path = Path(td) / "g.svg"
            r = subprocess.run(["potrace", "--svg", "-t", str(a.turd * UP * UP), "-a", str(a.alpha), "-O", "0.4",
                                "-r", str(K_DPI * UP), str(src), "-o", str(svg_path)], capture_output=True, text=True)
            if r.returncode != 0 or not svg_path.exists():
                fail.append(chr(cp)); continue
            contours = parse_potrace_svg(svg_path.read_text(encoding="utf-8"))
        if not contours:
            fail.append(chr(cp)); continue
        traced[cp] = contours

    def shift_of(cp):
        cp = base_of.get(cp, cp)
        return 0 if 0x21 <= cp <= 0x7E else CJK_CENTER - (box_h_mm / 2 - baseline_mm) * UNITS_PER_MM

    # 2. 書いた字の大きさ・位置を測り，外れた字の寄せ方を決める
    plan = {}
    if not a.no_normalize:
        boxes = {}
        for cp in written & traced.keys():
            cls = glyph_class(cp)
            b = ink_box(traced[cp], baseline_mm, shift_of(cp)) if cls else None
            if b:
                boxes[cp] = (cls,) + b
        plan = plan_normalize(boxes, ref_boxes(boxes.keys()))
        rep = ROOT / "out" / "size_outliers.tsv"
        rep.parent.mkdir(parents=True, exist_ok=True)
        rep.write_text("字\t種類\t外れ方\t倍率\t左右の移動\t上下の移動\n" + "".join(
            f"{chr(cp)}\t{boxes[cp][0]}\t{p[4]}\t{p[0]:.2f}\t{p[2]:+.0f}\t{p[3]:+.0f}\n"
            for cp, p in sorted(plan.items())), encoding="utf-8")

    # 3. 字形にする
    for cp, contours in sorted(traced.items()):
        ascii_ = 0x21 <= base_of.get(cp, cp) <= 0x7E
        shift_y = shift_of(cp)
        flip = contour_orientation_is_ccw(contours, baseline_mm, shift_y)
        p = plan.get(cp)
        norm = (p[0], p[1], p[2], p[3]) if moves(p) else None
        if ascii_:
            xmin, xmax = bounds_x(contours, baseline_mm, shift_y)
            dx = SIDE - xmin
            adv = max(int(round(xmax - xmin + 2 * SIDE)), 360)
        else:
            dx, adv = 0, 1000
        g = make_glyph(contours, baseline_mm, shift_y, dx, flip, norm)
        name = var_names.get(cp) or (f"uni{cp:04X}" if cp <= 0xFFFF else f"u{cp:X}")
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
    # fsSelection: bit 6 REGULAR + bit 7 USE_TYPO_METRICS (行の高さを sTypo* で決める．和文では必須．版 4 以降)
    fb.setupOS2(version=4, fsSelection=0x00C0, sTypoAscender=ASCENT, sTypoDescender=DESCENT, sTypoLineGap=0,
                usWinAscent=ASCENT + 120, usWinDescent=-DESCENT + 120, fsType=0, achVendID="MTUH",
                ulCodePageRange1=(1 << 0) | (1 << 17))   # Latin 1 と 日本語 (JIS) に対応と宣言 (無いと Word は和文に別のフォントを使う)
    fb.setupPost()
    addOpenTypeFeaturesFromString(fb.font, BASE_FEA)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    fb.save(a.out)
    print(f"グリフ {ok} 字を書き出し → {a.out}．失敗 {len(fail)} 字 {''.join(fail)}" + (f"．線から直接 {from_strokes} 字" if a.from_strokes else ""))
    vj = Path(a.out).with_name(Path(a.out).stem + "_variants.json")
    if variants:
        vj.write_text(json.dumps(variants, ensure_ascii=False), encoding="utf-8")
        print(f"異体 {sum(map(len, variants.values()))} 個 ({len(variants)} 字) を U+{VARIANT_PUA:04X} から割り当てた → {vj.name}")
    elif vj.exists():
        vj.unlink()
    if not a.no_normalize:
        moved = [c for c in sorted(plan) if moves(plan[c])]
        check = [c for c in sorted(plan) if not moves(plan[c])]
        print(f"大きさ・位置の外れた字を寄せた: {len(moved)} 字 {''.join(map(chr, moved))[:80]}"
              f" (一覧 out/size_outliers.tsv．寄せないときは --no-normalize)")
        if check:
            print(f"大きさが極端に外れた字 (切り出しの不具合か．動かさない．out/qa で確かめる): {''.join(map(chr, check))}")


if __name__ == "__main__":
    main()
