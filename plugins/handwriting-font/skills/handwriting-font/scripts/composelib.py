"""書いた字と書いた部品から，書いていない漢字を組み立てる (compose.py・eval_compose.py から使う)．

- 字の分け方は IDS (data/ext/ids.txt．fetch_data.py で取る．[J] の分け方を優先)．
- 部品の出どころ (優先の順):
  1. 部品のテンプレートに書いた部品 (tparts．書いた位置と大きさのまま)
  2. 書いた字を墨の切れ目で左右・上下に切った半分 (harvest)
  3. 書いた字の丸ごと
  4. さらに組み立てた字
- 配置は手本の字 (日本語フォント) に合わせる (RefComposer)．手本の字を書いた字と同じ座標に描き，
  墨の切れ目で 2 つに分けた外接矩形に部品を置く．部品の候補は手本の部分との形の近さで選ぶ．
- 囲み (⿴⿵⿶⿷⿸⿹⿺) は，外側を書いた部品のまま置き，内側を外側の外接矩形から決めた領域に収める．
- 屋根の形の冠 (宀冖穴雨) は，屋根を横に広げ，下の部分を屋根の内側に少し重ねて置く．
- ゴミと突き抜けを防ぐ (ユーザの評価で「使える字でも明らかなゴミ・突き抜け・合っていない所は直す」とされた):
  書いた字から部品を切るときは切り口に接する小さな切れ端を捨て (drop_scraps)，組み立てた字からは浮いた小さな塊を消す
  (drop_specks)．左右の部品は，旁が偏の中へ食い込んでいれば離す (join)．
  部品そのものの形 (角が閉じていない・画が足りない) は直せないので，その字は手で書く．

試作で分かったこと (SKILL.md の「組み立て」も見る):
- 左右に分かれる字 (偏 + 旁) は使える字が多い．上下に重なる字・囲みの字は崩れやすい．
- 書いた字を隠して組み立て，手書きと比べる (eval_compose.py) と，手本の配置は前の方法 (比率の平均) より近い．
"""
import json
import re

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import common as K

PEN = 12          # 線の太さ (画素)．estimate_pen() で書いた字から決め直す
GAP_MAX = 15.0    # 書いた字から部品を切り出すときの，切れ目の墨の量 (5 列の平均) の上限
STRETCH = 1.6     # 領域に合わせて縦横の比を変える上限
BINARY = {"⿰": "LR", "⿱": "TB"}
IDC = set("⿰⿱⿲⿳⿴⿵⿶⿷⿸⿹⿺⿻")
CAPS = set("宀冖穴雨")   # 屋根の形の冠
CAP_WIDEN = 1.3          # 屋根の幅を何倍にするか
CAP_OVERLAP = 0.3        # 下の部分の上端を，屋根の高さのこの割合だけ屋根に重ねる
CAP_LIFT = 0.05          # 下の部分の下端を，字の高さのこの割合だけ上げる
# 囲み: 外側の外接矩形に対する内側の領域 (x0, y0, x1, y1 の比)
ENC_INNER = {
    "⿴": (0.22, 0.22, 0.78, 0.80),   # 囗
    "⿵": (0.22, 0.32, 0.78, 0.92),   # 門・冂
    "⿶": (0.22, 0.05, 0.78, 0.70),   # 凵
    "⿷": (0.28, 0.20, 1.00, 0.80),   # 匚
    "⿸": (0.30, 0.30, 0.98, 0.98),   # 广・疒・尸・厂
    "⿹": (0.02, 0.30, 0.70, 0.98),   # 勹・戈
    "⿺": (0.30, 0.02, 0.98, 0.72),   # 辶・廴・走
}
# 手本の配置の選択肢 (eval_compose.py --opt で切り替えて測る)
OPT = {
    "both": 2,     # 書いた部品が 2 つあるとき．0: 書いた位置のまま重ねる，1: 後ろだけ手本の領域へ，2: 両方を手本の領域へ
    "fit": True,   # 組み立てた字全体を手本の字の外接矩形に合わせる
}
GAP = -8      # 書いた部品と相手のすき間 (画素．負なら重ねる．手書きでは部分が触れ合う)
GOOD = 0.55   # 形の近さがこれ以上の候補が出たら，そこで決める
POOR = 0.15   # これ未満の候補しか無ければ組み立てない (崩れた字より，ほかのフォントの字のほうがよい)
BAND = {"LR": (0.30, 0.60), "TB": (0.30, 0.65)}   # 手本を切るときに切れ目を探す範囲


# ---------- IDS ----------
def load_ids(path=None):
    path = path or (K.DATA / "ext" / "ids.txt")
    if not path.exists():
        raise SystemExit(f"{path} が無い．先に fetch_data.py --ids を回す")
    ids = {}
    for ln in path.read_text(encoding="utf-8").splitlines():
        if ln.startswith("#") or "\t" not in ln:
            continue
        cols = ln.split("\t")
        if len(cols) < 3:
            continue
        ch, alts = cols[1], cols[2:]
        pick = None
        for s in alts:
            m = re.search(r"\[([A-Z]+)\]$", s)
            if m and "J" in m.group(1):
                pick = s
                break
        if pick is None:
            pick = next((s for s in alts if not re.search(r"\[[A-Z]+\]$", s)), alts[0])
        ids[ch] = re.sub(r"\[[A-Z]+\]$", "", pick)
    return ids


def parse(s, i=0):
    """IDS を木にする．葉は文字，節は (IDC, [子...])．"""
    c = s[i]
    if c in IDC:
        n = 3 if c in "⿲⿳" else 2
        kids, j = [], i + 1
        for _ in range(n):
            k, j = parse(s, j)
            kids.append(k)
        return (c, kids), j
    return c, i + 1


def top(ids, ch):
    s = ids.get(ch)
    if not s or s == ch or s[0] not in IDC:
        return None
    try:
        t, _ = parse(s)
    except IndexError:
        return None
    return t


# ---------- 画像 ----------
bbox = K.bbox


def estimate_pen(chars, n=200):
    """書いた字から線の太さ (画素) を見積もる (距離変換の上位の値の 2 倍の中央値)．"""
    ws = []
    for ch in sorted(chars)[:n]:
        ink = K.load_cell(ch)
        if ink is None or ink.sum() < 50:
            continue
        d = cv2.distanceTransform(ink, cv2.DIST_L2, 5)
        ws.append(2 * float(np.percentile(d[d > 0], 90)))
    return max(2, int(round(np.median(ws)))) if ws else PEN


def split_at(ink, axis):
    """軸に沿った墨の量が最も少ない位置 (25〜75%) を返す．戻り値: (位置, そこの墨の量)．"""
    prof = ink.sum(axis=0 if axis == "LR" else 1).astype(float)
    nz = np.nonzero(prof)[0]
    if len(nz) < 10:
        return None
    a, b = nz[0], nz[-1]
    lo, hi = a + int((b - a) * 0.25), a + int((b - a) * 0.75)
    if hi <= lo:
        return None
    seg = np.convolve(prof, np.ones(5) / 5, mode="same")[lo:hi]
    k = int(np.argmin(seg))
    return lo + k, float(seg[k])


SCRAP_FRAC = 0.08   # 切り口に接する塊が部品の墨のこの割合未満なら，相手の部品の画の切れ端として捨てる
SPECK = 1.7         # 離れて浮いた塊の面積がこれ (線の太さの 2 乗の倍数) 未満ならゴミ．本来の点 (氵・心) はこの 2 倍以上
JOIN_MAX = 0.5      # 旁が偏の中へ食い込んでよい行の数 (線の太さの倍数)


def drop_scraps(img, axis, pos, touch=4):
    """切り出した部品から，切り口に接する小さな塊 (相手の部品の画の切れ端．組み立てるとゴミになる) を除く．"""
    n, lab, st, _ = cv2.connectedComponentsWithStats(img.astype(np.uint8), connectivity=8)
    total = img.sum()
    if n <= 2 or total == 0:
        return img
    out = img.copy()
    for i in range(1, n):
        x, y, w, h, area = st[i]
        lo, hi = (x, x + w) if axis == "LR" else (y, y + h)
        if lo <= pos + touch and hi >= pos - touch and area < SCRAP_FRAC * total:
            out[lab == i] = 0
    return out


def drop_specks(img):
    """組み立てた字から，離れて浮いた小さな塊 (縮めたときに残った画の先・切れ端) を消す．"""
    n, lab, st, _ = cv2.connectedComponentsWithStats(img.astype(np.uint8), connectivity=8)
    out = img.copy()
    for i in range(1, n):
        if st[i, 4] < SPECK * PEN * PEN:
            out[lab == i] = 0
    return out


def shift_x(img, d):
    out = np.zeros_like(img)
    if d > 0:
        out[:, d:] = img[:, :-d]
    elif d < 0:
        out[:, :d] = img[:, -d:]
    else:
        out[:] = img
    return out


def interleave(Lf, R):
    """左の部品の右端より，右の部品の左端が線の太さの半分以上左へ入り込んでいる行の数 (食い込みの量)．"""
    rows = np.nonzero(Lf.any(axis=1) & R.any(axis=1))[0]
    if len(rows) == 0:
        return 0
    W = Lf.shape[1]
    lmax = W - 1 - np.argmax(Lf[rows, ::-1], axis=1)
    rmin = np.argmax(R[rows], axis=1)
    return int((rmin < lmax - PEN / 2).sum())


def join(Lf, R, axis="LR"):
    """2 つの部品を合わせる．左右のとき，旁が偏の中へ食い込んでいれば (突き抜け) 左右へ離し，
    合わせた外接矩形に収め直す．上下はそのまま重ねる (冠は重ねて置くため)．"""
    if axis != "LR":
        return Lf | R
    lim = JOIN_MAX * PEN
    if interleave(Lf, R) <= lim:
        return Lf | R
    box = bbox(Lf | R)
    d = 60
    for k in range(2, 61, 2):
        if interleave(shift_x(Lf, -(k // 2)), shift_x(R, k - k // 2)) <= lim:
            d = k
            break
    return place(shift_x(Lf, -(d // 2)) | shift_x(R, d - d // 2), box, Lf.shape)


def harvest(ids, written):
    """書いた字を切って部品にする．parts[(部品, 位置)] = [(切れ目の墨の量, 画像, 元の字, 比率)] (よい順)．"""
    parts = {}
    for ch in written:
        t = top(ids, ch)
        if not t or t[0] not in BINARY:
            continue
        axis = BINARY[t[0]]
        a, b = t[1]
        ink = K.load_cell(ch)
        r = split_at(ink, axis)
        if r is None:
            continue
        pos, q = r
        if q > GAP_MAX:   # 墨の切れ目がはっきりしない字からは部品を取らない
            continue
        size = ink.shape[1] if axis == "LR" else ink.shape[0]
        pa, pb = ink.copy(), ink.copy()
        if axis == "LR":
            pa[:, pos:] = 0
            pb[:, :pos] = 0
            keys = (("L", a), ("R", b))
        else:
            pa[pos:, :] = 0
            pb[:pos, :] = 0
            keys = (("T", a), ("B", b))
        for (p, comp), img in zip(keys, (pa, pb)):
            if isinstance(comp, str):
                parts.setdefault((comp, p), []).append((q, drop_scraps(img, axis, pos), ch, pos / size))
    for k in parts:
        parts[k].sort(key=lambda x: x[0])
    return parts


def load_tparts(shape):
    """部品のテンプレートに書いた部品．tparts[(部品, 位置)] = 画像 (書いた位置と大きさのまま)．
    data/tparts_bad.txt (部品 <タブ> 位置) に書いた部品は使わない (中身が欠けているなど)．"""
    tparts = {}
    pmap_p = K.DATA / "parts_map.json"
    if not pmap_p.exists():
        return tparts
    for pua, (cmp, pos, host) in json.loads(pmap_p.read_text(encoding="utf-8")).items():
        f = K.cell_path("parts", pua)
        if f.exists():
            m = K.read_bmp(f)
            fit = np.zeros(shape, np.uint8)   # 丸めの差 (1 画素) をそろえる
            h, w = min(shape[0], m.shape[0]), min(shape[1], m.shape[1])
            fit[:h, :w] = m[:h, :w]
            tparts[(cmp, pos)] = fit
    bad_p = K.DATA / "tparts_bad.txt"
    for ln in (bad_p.read_text(encoding="utf-8").splitlines() if bad_p.exists() else []):
        if "\t" in ln:
            tparts.pop(tuple(ln.split("\t")[:2]), None)
    return tparts


def place(src, region, shape):
    """src の墨の外接矩形を region (x0,y0,x1,y1) に収めて置く．縮めた分は太らせ，伸ばした分は細らせる．"""
    H, W = shape
    out = np.zeros(shape, np.uint8)
    bb = bbox(src)
    if bb is None:
        return out
    x0, y0, x1, y1 = bb
    rx0, ry0, rx1, ry1 = [int(round(v)) for v in region]
    sw, sh = max(rx1 - rx0, 1), max(ry1 - ry0, 1)
    crop = src[y0:y1, x0:x1].astype(np.float32)
    sx, sy = sw / crop.shape[1], sh / crop.shape[0]
    scale = min(sx, sy)
    sx, sy = min(sx, scale * STRETCH), min(sy, scale * STRETCH)
    nw, nh = max(int(crop.shape[1] * sx), 1), max(int(crop.shape[0] * sy), 1)
    g = float(np.sqrt(sx * sy))
    interp = cv2.INTER_AREA if g < 1 else cv2.INTER_LINEAR
    small = (cv2.resize(crop, (nw, nh), interpolation=interp) > 0.35).astype(np.uint8)
    r = int(round(PEN * abs(1 - g) / 2))
    if r >= 1:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
        small = cv2.dilate(small, k) if g < 1 else cv2.erode(small, k)
    ox, oy = rx0 + (sw - nw) // 2, ry0 + (sh - nh) // 2
    ox, oy = max(min(ox, W - nw), 0), max(min(oy, H - nh), 0)
    out[oy:oy + nh, ox:ox + nw] |= small[:H - oy, :W - ox]
    return out


class Composer:
    """手本を使わない組み立て (手本の字が無い・手本で分けられないときの受け皿)．"""

    def __init__(self, ids, parts, written, shape, tparts=None):
        self.ids, self.parts, self.written, self.shape = ids, parts, written, shape
        self.tparts = tparts or {}
        self.how = {}
        self.last = ""

    def source(self, comp, pos, depth):
        """部品 comp を位置 pos に置くための (画像, 元の比率, 由来) を返す．"""
        if (comp, pos) in self.tparts:
            T = self.tparts[(comp, pos)]
            x0, y0, x1, y1 = bbox(T)
            H, W = self.shape
            ratio = {"L": x1 / W, "R": x0 / W, "T": y1 / H, "B": y0 / H}.get(pos)
            return T, ratio, f"{comp}(部品)"
        if self.parts.get((comp, pos)):
            q, img, src, ratio = self.parts[(comp, pos)][0]
            return img, ratio, f"{src}の{pos}"
        if comp in self.written:
            return K.load_cell(comp), None, f"{comp}全体"
        if depth < 3:
            img = self.compose(comp, depth + 1)
            if img is not None:
                return img, None, f"{comp}(合成)"
        return None

    def compose(self, ch, depth=0):
        t = top(self.ids, ch)
        img = self.node(t, depth) if t else None
        if img is not None and depth == 0:
            self.how[ch] = self.last
        return img

    def tpart(self, comp, pos):
        return self.tparts.get((comp, pos)) if isinstance(comp, str) else None

    def get(self, k, pos, depth):
        return self.source(k, pos, depth) if isinstance(k, str) else self.sub(k, depth)

    def sub(self, t, depth):
        img = self.node(t, depth + 1)
        return (img, None, "(式)") if img is not None else None

    def node(self, t, depth):
        if not isinstance(t, tuple) or depth > 4:
            return None
        idc, kids = t
        H, W = self.shape
        m, g = 6, PEN // 2
        if idc in ENC_INNER:   # 囲み
            o, i = kids
            O = self.tpart(o, "O" + idc)
            if O is None:
                return None
            I = self.get(i, "I", depth)
            if I is None:
                return None
            x0, y0, x1, y1 = bbox(O)
            f = ENC_INNER[idc]
            w, h = x1 - x0, y1 - y0
            region = (x0 + f[0] * w, y0 + f[1] * h, x0 + f[2] * w, y0 + f[3] * h)
            self.last = f"{idc} {o}(部品) + {I[2]}"
            return O | place(I[0], region, self.shape)
        if idc not in BINARY:
            return None
        axis = BINARY[idc]
        a, b = kids
        pa, pb = ("L", "R") if axis == "LR" else ("T", "B")
        TA, TB = self.tpart(a, pa), self.tpart(b, pb)
        if TA is not None and TB is not None:
            self.last = f"{idc} {a}(部品) + {b}(部品)"
            return join(TA, TB, axis)
        if TA is not None or TB is not None:
            T = TA if TA is not None else TB
            x0, y0, x1, y1 = bbox(T)
            if axis == "TB" and TA is not None and a in CAPS:
                w, h = x1 - x0, y1 - y0
                cx, nw = (x0 + x1) / 2, min(CAP_WIDEN * w, W - 2 * m)
                x0, x1 = max(m, cx - nw / 2), min(W - m, cx + nw / 2)
                T = place(T, (x0, y0, x1, y1), self.shape)
                w = x1 - x0
                region = (x0 + 0.08 * w, y1 - CAP_OVERLAP * h, x1 - 0.08 * w, H - m - CAP_LIFT * H)
            elif axis == "LR":
                region = (x1 + g, m, W - m, H - m) if TA is not None else (m, m, x0 - g, H - m)
            else:
                region = (m, y1 + g, W - m, H - m) if TA is not None else (m, m, W - m, y0 - g)
            if (region[2] - region[0]) > 0.15 * W and (region[3] - region[1]) > 0.15 * H:
                other, opos = (b, pb) if TA is not None else (a, pa)
                X = self.get(other, opos, depth)
                if X is not None:
                    names = (f"{a}(部品)", X[2]) if TA is not None else (X[2], f"{b}(部品)")
                    self.last = f"{idc} {names[0]} + {names[1]}"
                    P = place(X[0], region, self.shape)
                    return join(T, P, axis) if TA is not None else join(P, T, axis)
        A = self.get(a, pa, depth)
        B = self.get(b, pb, depth)
        if A is None or B is None:
            return None
        ratios = [r for r in (A[1], B[1]) if r is not None]
        ratio = float(np.mean(ratios)) if ratios else 0.5
        if axis == "LR":
            s = W * ratio
            ra, rb = (m, m, s, H - m), (s, m, W - m, H - m)
        else:
            s = H * ratio
            ra, rb = (m, m, W - m, s), (m, s, W - m, H - m)
        self.last = f"{idc} {A[2]} + {B[2]} (比 {ratio:.2f})"
        return join(place(A[0], ra, self.shape), place(B[0], rb, self.shape), axis)


# ---------- 手本の字 ----------
class Ref:
    """手本の字を，書いた字と同じ座標 (セルの画素) に描く．対応は書いた字の外接矩形から最小二乗で求める．"""

    def __init__(self, shape, written, font_path=None):
        self.shape = shape
        self.font = ImageFont.truetype(font_path or K.find_jp_font(), 200)
        self.cache = {}
        xs, ys = [], []
        for ch in sorted(written):
            if ord(ch) < 0x4E00:
                continue
            w = K.load_cell(ch)
            rb, wb = bbox(self.raw(ch)), bbox(w)
            if rb is None or wb is None:
                continue
            xs += [(rb[0], wb[0]), (rb[2], wb[2])]
            ys += [(rb[1], wb[1]), (rb[3], wb[3])]
        if len(xs) < 6:
            raise SystemExit("手本との対応を求めるには，書いた漢字が 3 字以上要る")
        xs, ys = np.array(xs, float), np.array(ys, float)
        self.ax, self.bx = np.polyfit(xs[:, 0], xs[:, 1], 1)
        self.ay, self.by = np.polyfit(ys[:, 0], ys[:, 1], 1)

    def raw(self, ch):
        im = Image.new("L", (320, 320), 0)
        ImageDraw.Draw(im).text((60, 60), ch, font=self.font, fill=255)
        return (np.array(im) > 128).astype(np.uint8)

    def glyph(self, ch):
        if ch not in self.cache:
            H, W = self.shape
            M = np.float32([[self.ax, 0, self.bx], [0, self.ay, self.by]])
            g = cv2.warpAffine(self.raw(ch) * 255, M, (W, H), flags=cv2.INTER_AREA)
            self.cache[ch] = (g > 100).astype(np.uint8)
        return self.cache[ch]

    def split(self, ch, axis):
        """手本を墨の切れ目で 2 つに分け，(前の外接矩形, 後の外接矩形, 前の画像, 後の画像) を返す．"""
        g = self.glyph(ch)
        prof = g.sum(axis=0 if axis == "LR" else 1).astype(float)
        nz = np.nonzero(prof)[0]
        if len(nz) < 10:
            return None
        lo_f, hi_f = BAND[axis]
        lo, hi = nz[0] + int((nz[-1] - nz[0]) * lo_f), nz[0] + int((nz[-1] - nz[0]) * hi_f)
        if hi <= lo:
            return None
        seg = np.convolve(prof, np.ones(5) / 5, mode="same")[lo:hi]
        pos = lo + int(np.argmin(seg))
        a, b = g.copy(), g.copy()
        if axis == "LR":
            a[:, pos:] = 0
            b[:, :pos] = 0
        else:
            a[pos:, :] = 0
            b[:pos, :] = 0
        ba, bb = bbox(a), bbox(b)
        if ba is None or bb is None:
            return None
        return ba, bb, a, b


def shape_sim(img, ref):
    """墨の外接矩形どうしを 32 x 32 にそろえ，ぼかして相関をとる (縦横の比の違いも罰する)．"""
    bi, br = bbox(img), bbox(ref)
    if bi is None or br is None:
        return -1.0

    def norm(x, b):
        c = x[b[1]:b[3], b[0]:b[2]].astype(np.float32)
        k = max(3, int(min(c.shape) * 0.08) | 1)
        c = cv2.dilate(c, np.ones((k, k), np.uint8))
        c = cv2.resize(c, (32, 32), interpolation=cv2.INTER_AREA)
        c = cv2.GaussianBlur(c, (5, 5), 0)
        return (c - c.mean()) / (c.std() + 1e-6)

    corr = float((norm(img, bi) * norm(ref, br)).mean())
    ai = (bi[2] - bi[0]) / max(bi[3] - bi[1], 1)
    ar = (br[2] - br[0]) / max(br[3] - br[1], 1)
    return corr - 0.4 * abs(np.log(ai / ar))


class RefComposer(Composer):
    """手本の字の配置で組み立てる．手本で 2 つに分けられない字・囲み・屋根の冠は Composer の方法．"""

    def __init__(self, *args, ref=None, **kw):
        super().__init__(*args, **kw)
        self.ref = ref

    def candidates(self, comp, pos, depth):
        for q, img, src, ratio in self.parts.get((comp, pos), []):
            yield img, ratio, f"{src}の{pos}"
        if comp in self.written:
            yield K.load_cell(comp), None, f"{comp}全体"
        if depth < 3:
            img = self.compose(comp, depth + 1)
            if img is not None:
                yield img, None, f"{comp}(合成)"

    def pick(self, comp, pos, depth, refimg):
        """手本の部分 refimg に最も形の近い候補を選ぶ．書いた部品があればそれを使う．"""
        if not isinstance(comp, str):
            return self.sub(comp, depth)
        if (comp, pos) in self.tparts or refimg is None:
            return self.source(comp, pos, depth)
        best, best_s = None, -9.0
        for cand in self.candidates(comp, pos, depth):
            s = shape_sim(cand[0], refimg)
            if s > best_s:
                best, best_s = cand, s
            if s >= GOOD:
                break
        return best if best_s >= POOR else None

    def compose(self, ch, depth=0):
        t = top(self.ids, ch)
        img = self.node_ref(t, depth, ch) if t else None
        if img is not None and OPT["fit"] and self.ref is not None:
            img = place(img, bbox(self.ref.glyph(ch)), self.shape)
        if img is not None and depth == 0:
            self.how[ch] = self.last
        return img

    def node_ref(self, t, depth, ch):
        if not isinstance(t, tuple) or depth > 4 or t[0] not in BINARY or self.ref is None:
            return self.node(t, depth)
        idc, (a, b) = t
        axis = BINARY[idc]
        pa, pb = ("L", "R") if axis == "LR" else ("T", "B")
        if axis == "TB" and isinstance(a, str) and a in CAPS and (a, pa) in self.tparts:
            return self.node(t, depth)
        sp = self.ref.split(ch, axis)
        if sp is None:
            return self.node(t, depth)
        ra, rb, ia, ib = sp
        H, W = self.shape
        TA, TB = self.tpart(a, pa), self.tpart(b, pb)
        if TA is not None and TB is not None:
            if OPT["both"] == 2:
                self.last = f"{idc} {a}(部品) + {b}(部品) (手本)"
                return join(place(TA, ra, self.shape), place(TB, rb, self.shape), axis)
            if OPT["both"] == 1:
                TB = None
            else:
                self.last = f"{idc} {a}(部品) + {b}(部品)"
                return join(TA, TB, axis)
        G = bbox(self.ref.glyph(ch))   # 手本の字全体の外接矩形

        def crop(r):
            im = np.zeros(self.shape, np.uint8)
            x0, y0, x1, y1 = [int(v) for v in r]
            gl = self.ref.glyph(ch)
            im[y0:y1, x0:x1] = gl[y0:y1, x0:x1]
            return im
        # 書いた部品は書いた位置のまま．相手は手本の字全体の外接矩形から，書いた部品の側を除いた領域へ
        if TA is not None:
            x0, y0, x1, y1 = bbox(TA)
            reg = list(G)
            if axis == "LR":
                reg[0] = max(reg[0], x1 + GAP)
            else:
                reg[1] = max(reg[1], y1 + GAP)
            if reg[2] - reg[0] > 0.15 * W and reg[3] - reg[1] > 0.15 * H:
                X = self.pick(b, pb, depth, crop(reg))
                if X is not None:
                    self.last = f"{idc} {a}(部品) + {X[2]} (手本)"
                    return join(TA, place(X[0], reg, self.shape), axis)
        if TB is not None:
            x0, y0, x1, y1 = bbox(TB)
            reg = list(G)
            if axis == "LR":
                reg[2] = min(reg[2], x0 - GAP)
            else:
                reg[3] = min(reg[3], y0 - GAP)
            if reg[2] - reg[0] > 0.15 * W and reg[3] - reg[1] > 0.15 * H:
                X = self.pick(a, pa, depth, crop(reg))
                if X is not None:
                    self.last = f"{idc} {X[2]} + {b}(部品) (手本)"
                    return join(place(X[0], reg, self.shape), TB, axis)
        A = self.pick(a, pa, depth, ia)
        B = self.pick(b, pb, depth, ib)
        if A is None or B is None:
            return None
        self.last = f"{idc} {A[2]} + {B[2]} (手本)"
        return join(place(A[0], ra, self.shape), place(B[0], rb, self.shape), axis)


def setup(use_ref=True):
    """書いた字・部品・手本を読み込み，(composer, 書いた字, 切り出した部品, 書いた部品) を返す．"""
    global PEN
    ids = load_ids()
    written = K.written_chars()
    if not written:
        raise SystemExit("書いた字が無い．先に extract_cells.py で切り出す")
    shape = K.load_cell(next(iter(sorted(written)))).shape
    PEN = estimate_pen(written)
    parts = harvest(ids, written)
    tparts = load_tparts(shape)
    if use_ref:
        ref = Ref(shape, written)
        comp = RefComposer(ids, parts, set(written), shape, tparts, ref=ref)
    else:
        comp = Composer(ids, parts, set(written), shape, tparts)
    return comp, written, parts, tparts
