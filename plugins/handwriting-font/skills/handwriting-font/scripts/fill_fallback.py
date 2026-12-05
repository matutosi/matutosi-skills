"""手書きに無い字を，代わりのフォントから手書きの寸法に合わせて作る (out/cells/fallback/)．

python -I fill_fallback.py [--set joyo,jis1,kana] [--chars "字…"] [--chars-file F] [--font 代わりのフォント]

- 書いた字と同じ種類 (かな・漢字) の字を代わりのフォントで測り，種類ごとに 1 つの倍率と位置の
  ずれを決めて当てる (字ごとに枠へ合わせないので，「一」と「鬱」の大きさの違いは残る)．
- 線の太さは，書いた字の中央値に合わせる (灰色で描いてからしきい値を選び，足りなければ縁から削るか太らせる)．
- 書いた字・組み立てた字・固定した字・AI の候補がある字は作らない．
- trace_font.py は fallback をいちばん弱い段として入れる (`--no-fallback` で外す)．
  書き込みの側で「代わりのフォントで書く」字が手書きの大きさ・太さにそろう．形は代わりのフォントのまま．
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as K  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).resolve().parent.parent
SMALL_KANA = set("ぁぃぅぇぉっゃゅょゎゕゖァィゥェォッャュョヮヵヶ")
EM = 1000      # 測るときの字の大きさ (px)
SS = 4         # 描くときの拡大 (縁をなめらかにする)
MIN_CLASS = 10  # 種類の書いた字がこれ未満なら，その種類は作らない


def glyph_class(ch):
    cp = ord(ch)
    if ch in SMALL_KANA:
        return None
    if 0x3041 <= cp <= 0x3096 or 0x30A1 <= cp <= 0x30FA:
        return "kana"
    if 0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF or 0xF900 <= cp <= 0xFAFF:
        return "kanji"
    return None


def stroke(ink):
    """線の太さ (2 x 面積 / 輪郭の長さ)．ink: 1=墨"""
    cnts, _ = cv2.findContours(ink.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    per = sum(cv2.arcLength(c, True) for c in cnts)
    return 2 * float(ink.sum()) / per if per else 0.0


def ink_box(ink):
    ys, xs = np.nonzero(ink)
    if len(xs) < 20:
        return None
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


def spread(ink):
    """墨の重心 (x, y) と広がり (座標の標準偏差の幾何平均)．墨の枠 (端の点) で測ると，
    手書きの長い払いだけで大きく見積もり，代わりの字が大きくなりすぎるので，墨全体の散らばりで測る．"""
    ys, xs = np.nonzero(ink)
    if len(xs) < 20:
        return None
    return float(xs.mean()), float(ys.mean()), float(np.sqrt(xs.std() * ys.std()))


MEASURE = 400   # 代わりのフォントを測るときに描く大きさ (px)
_measure_font = {}


def font_spread(font, ch):
    """代わりのフォントでの字の重心と広がり (基準線の左端が原点．EM の大きさに換算)．"""
    f = _measure_font.setdefault(font.path, ImageFont.truetype(font.path, MEASURE))
    ox, oy = MEASURE // 2, MEASURE * 3 // 2
    img = Image.new("L", (MEASURE * 2, MEASURE * 2), 255)
    ImageDraw.Draw(img).text((ox, oy), ch, font=f, fill=0, anchor="ls")
    sp = spread(np.array(img) < 128)
    if not sp:
        return None
    k = EM / MEASURE
    return (sp[0] - ox) * k, (sp[1] - oy) * k, sp[2] * k


def font_cmap(path):
    """代わりのフォントにある字の符号の集合 (.ttc は 1 つ目のフォント)．"""
    from fontTools.ttLib import TTFont
    return set(TTFont(path, fontNumber=0, lazy=True).getBestCmap())


def fit_class(font, written):
    """{種類: (倍率, x のずれ, y のずれ, 線の太さ, 字数)}．書いた字と代わりのフォントの字の重心・広がりを中央値で結ぶ．"""
    out = {}
    by = {}
    for ch, p in written.items():
        cls = glyph_class(ch)
        if cls:
            by.setdefault(cls, []).append((ch, p))
    for cls, items in by.items():
        hs, fs, hc, fc, ws = [], [], [], [], []
        for ch, p in items:
            ink = K.read_bmp(p)
            hb, fb = spread(ink), font_spread(font, ch)
            if not hb or not fb:
                continue
            hs.append(hb[2])
            fs.append(fb[2])
            hc.append(hb[:2])
            fc.append(fb[:2])
            ws.append(stroke(ink))
        if len(hs) < MIN_CLASS:
            continue
        s = float(np.median(np.array(hs) / np.array(fs)))   # 字ごとの比の中央値 (大きさの違う字が混じっても安定)
        hc, fc = np.array(hc), np.array(fc)
        dx = float(np.median(hc[:, 0] - s * fc[:, 0]))
        dy = float(np.median(hc[:, 1] - s * fc[:, 1]))
        out[cls] = (s, dx, dy, float(np.median(ws)), len(hs))
    return out


def match_stroke(gray, target):
    """灰色の字 (0=墨) を 2 値にし，線の太さを target (px) に合わせる．1=墨 を返す．"""
    lo, hi, th = 30.0, 230.0, 128.0
    for _ in range(12):   # しきい値を上げると線が太る
        th = (lo + hi) / 2
        if stroke(gray < th) > target:
            hi = th
        else:
            lo = th
    ink = (gray < th).astype(np.uint8)
    s = stroke(ink)
    if s > target + 1:   # しきい値で細りきらない分は縁から削る
        dt = cv2.distanceTransform(ink, cv2.DIST_L2, 5)
        thin = (dt > (s - target) / 2 + 0.5).astype(np.uint8)
        if thin.sum() > 0.3 * ink.sum():
            ink = thin
    elif s < target - 1:   # 細すぎる分は太らせる
        r = max(1, int(round((target - s) / 2)))
        ink = cv2.dilate(ink, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
    return ink


def render(font_path, ch, fit, shape):
    """代わりのフォントの字を，書いた字の画像と同じ大きさ・位置・線の太さで描く．1=墨"""
    s, dx, dy, target, _ = fit
    H, W = shape
    f = ImageFont.truetype(font_path, max(1, int(round(EM * s * SS))))
    img = Image.new("L", (W * SS, H * SS), 255)
    ImageDraw.Draw(img).text((dx * SS, dy * SS), ch, font=f, fill=0, anchor="ls")
    gray = cv2.resize(np.array(img), (W, H), interpolation=cv2.INTER_AREA).astype(np.float32)
    return match_stroke(gray, target)


def targets(a, cmap):
    if a.chars or a.chars_file:
        cs = list(a.chars or "") + (K.read_charlist(a.chars_file) if a.chars_file else [])
        return list(dict.fromkeys(c for c in cs if not c.isspace()))
    sets = set(a.set.split(","))
    cs = []
    if "kana" in sets:
        cs += [chr(c) for c in range(0x3041, 0x3097)] + [chr(c) for c in range(0x30A1, 0x30FB)]
    if "joyo" in sets:
        cs += [c for c in (HERE / "data" / "joyo.txt").read_text(encoding="utf-8").split("\n") if c]
    if "jis1" in sets or "jis2" in sets:   # JIS X 0208 の第 1・第 2 水準 (EUC-JP の 1 バイト目 0xB0-0xCF・0xD0-0xF4)
        rows = (range(0xB0, 0xD0) if "jis1" in sets else range(0)), (range(0xD0, 0xF5) if "jis2" in sets else range(0))
        for rng in rows:
            for b1 in rng:
                for b2 in range(0xA1, 0xFF):
                    try:
                        cs.append(bytes([b1, b2]).decode("euc_jp"))
                    except UnicodeDecodeError:
                        pass
    have = set()
    for st in ["composed", "approved", "ml"] + K.written_stages():
        have |= K.chars_in(st)
    return [c for c in dict.fromkeys(cs) if c not in have and ord(c) in cmap]


def written_cells():
    out = {}
    for s in K.written_stages():
        for p in sorted((K.CELLS / s).glob("U+*.bmp")):
            out[chr(int(p.stem[2:], 16))] = p
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="joyo,jis1,kana", help="作る字の集まり (joyo・jis1・jis2・kana をカンマで)．--chars を使えば無視")
    ap.add_argument("--chars", help="作る字 (書いた字があっても作り直す．かなと漢字だけ)")
    ap.add_argument("--chars-file")
    ap.add_argument("--font", help="代わりのフォント (既定: 見本のフォント．HANDFONT_SAMPLE_FONT)")
    a = ap.parse_args()
    font_path = a.font or K.find_jp_font()
    font = ImageFont.truetype(font_path, EM)
    written = written_cells()
    if not written:
        raise SystemExit("書いた字がまだ無い (先に extract_cells.py)")
    fits = fit_class(font, written)
    for cls, (s, dx, dy, w, n) in fits.items():
        print(f"{cls}: 書いた字 {n} 字で合わせた．倍率 {s:.3f}・位置 ({dx:.0f}, {dy:.0f}) px・線の太さ {w:.1f} px")
    shape = K.read_bmp(next(iter(written.values()))).shape
    out_dir = K.CELLS / "fallback"
    out_dir.mkdir(parents=True, exist_ok=True)
    made, skipped = [], []
    for ch in targets(a, font_cmap(font_path)):
        cls = glyph_class(ch)
        if cls not in fits:
            skipped.append(ch)
            continue
        ink = render(font_path, ch, fits[cls], shape)
        if ink.sum() == 0:
            skipped.append(ch)
            continue
        K.write_bmp(out_dir / f"U+{ord(ch):04X}.bmp", ink)
        made.append(ch)
    print(f"代わりのフォント {Path(font_path).name} から {len(made)} 字を作った → out/cells/fallback/")
    if skipped:
        print(f"作らなかった字 {len(skipped)} 字 (かな・漢字でない，またはその種類の書いた字が {MIN_CLASS} 字未満): {''.join(skipped[:40])}"
              + (" …" if len(skipped) > 40 else ""))


if __name__ == "__main__":
    main()
