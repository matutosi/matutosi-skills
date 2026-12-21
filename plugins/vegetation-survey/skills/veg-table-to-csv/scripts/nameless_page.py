#!/usr/bin/env python3
"""種名の頁と値の頁が分かれた表 (左頁だけ種名・右頁は値だけ) の，値の頁を読む道具.

学会誌の付表などで，種名の列を持つ頁 (名前の頁) と，値だけが続く頁 (値の頁) に分かれることがある．
値の頁には名前が無いので，名前の頁と同じ行の並びで対応させる．行と列の格子を画像から当て，
印の位置を機械で決め，`+` は幅で，数字 (1〜5 など) は AI が拡大して読む．

    # 1. 検出: 値の頁の格子を当て，`+` 以外の印の切り出し画像 (sheet_N.png) を作る
    python nameless_page.py scan 値の頁.png --cols 28 --rows 73 --top 1195 --bottom 3974 --out work

    # 2. sheet_N.png の番号つきの印を読み，digits.tsv (番号<TAB>値) を書く
    # 3. 組み立て: 名前 (1 行 1 種) と合わせ，matrix.tsv を作る．列ごとの出現数を表頭の種数と照合する
    python nameless_page.py build work --names names.txt --expect 10,15,17,... --colnames GINO2,GINO3,...

`--top`・`--bottom` は値の本体の上端・下端の y (原寸の px．表頭の最終行より下，下端の罫線より上)．
`--x0`・`--x1` (0〜1) で，列を探す左右の範囲を絞れる (名前の列を巻き込むとき)．
必要なもの: Pillow・numpy・scipy (`pip install pillow numpy scipy`)．
"""

import argparse
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as ndi

Image.MAX_IMAGE_PIXELS = None
DOT_AREA = 40          # これ未満の黒い塊は「不在の点 (・)」
MIN_MARK_AREA = 40      # 印 (+・数字) の面積の下限
SHEET_COLS = 8
SHEET_PER = 48


def cluster_1d(v, k):
    """昇順の値を，大きな隙間で k 個の群に分けた中心."""
    v = np.sort(v)
    if len(v) < k:
        raise ValueError(f"点が {len(v)} 個しかなく，{k} 個の群に分けられない")
    gaps = np.diff(v)
    cut = np.sort(np.argsort(gaps)[-(k - 1):]) if k > 1 else np.array([], int)
    return np.array([g.mean() for g in np.split(v, cut + 1)])


def components(img, top, bottom, x0, x1):
    a = np.asarray(img.convert("L")) < 128
    h, w = a.shape
    lab, n = ndi.label(a)
    idx = range(1, n + 1)
    cy_cx = np.array(ndi.center_of_mass(a, lab, idx)).reshape(-1, 2)
    area = np.array(ndi.sum(a, lab, idx)).reshape(-1)
    sl = ndi.find_objects(lab)
    wid = np.array([s[1].stop - s[1].start for s in sl])
    hei = np.array([s[0].stop - s[0].start for s in sl])
    y, x = cy_cx[:, 0], cy_cx[:, 1]
    m = (y > top) & (y < bottom) & (x > w * x0) & (x < w * x1) & (area < 800)
    return a, np.column_stack([x[m], y[m], wid[m], hei[m], area[m]])


def fit_lattice(dots, ncols, nrows, top, bottom):
    """点 (不在の `・`) の位置から，列の中心と行の格子 (y0 + pitch*i) を当てる.

    行は上下端から初期の間隔を決め，外れた点を落としながら最小二乗で当てる
    (数字の欠片が点に混ざっても崩れない)."""
    cx = cluster_1d(dots[:, 0], ncols)
    pitch = (bottom - top) / nrows
    y0 = top + pitch / 2
    ys = dots[:, 1]
    keep = np.ones(len(ys), bool)
    for _ in range(4):
        idx = np.clip(np.round((ys - y0) / pitch).astype(int), 0, nrows - 1)
        pitch, y0 = np.polyfit(idx[keep], ys[keep], 1)
        res = np.abs(ys - (y0 + pitch * idx))
        keep = res < 0.2 * pitch
    lat = y0 + pitch * np.arange(nrows)
    return cx, lat, float(pitch)


def classify(comp, cx, lat):
    cell = {}
    for x, y, w, h, ar in comp:
        i = int(np.abs(lat - y).argmin())
        j = int(np.abs(cx - x).argmin())
        cell.setdefault((i, j), []).append((x, y, w, h, ar))
    marks = {k: v for k, v in cell.items()
             if sum(c[4] for c in v) >= MIN_MARK_AREA or len(v) > 1}
    return cell, marks


def cmd_scan(a):
    img = Image.open(a.image)
    _, comp = components(img, a.top, a.bottom, a.x0, a.x1)
    dots = comp[comp[:, 4] < DOT_AREA]
    cx, lat, pitch = fit_lattice(dots, a.cols, a.rows, a.top, a.bottom)
    cell, marks = classify(comp, cx, lat)
    # `+` は幅が広い (数字の約 2 倍)．幅の上位を `+` の基準にする
    widths = np.array([max(c[2] for c in v) for v in marks.values()])
    plus_w = float(np.percentile(widths, 90)) * a.plus_ratio
    kind = {}
    for k, v in marks.items():
        kind[k] = "+" if max(c[2] for c in v) >= plus_w else "digit"
    need = sorted(k for k, t in kind.items() if t == "digit")
    os.makedirs(a.out, exist_ok=True)
    gray = img.convert("L")
    for s in range(0, len(need), SHEET_PER):
        part = need[s:s + SHEET_PER]
        rows = (len(part) + SHEET_COLS - 1) // SHEET_COLS
        sheet = Image.new("L", (SHEET_COLS * 215, rows * 120), 255)
        dr = ImageDraw.Draw(sheet)
        hw, hh = int(pitch * 0.95), int(pitch * 0.5)
        for n, (i, j) in enumerate(part):
            x, y = cx[j], lat[i]
            t = gray.crop((int(x - hw), int(y - hh), int(x + hw), int(y + hh))).resize((200, 106), Image.LANCZOS)
            X, Y = (n % SHEET_COLS) * 215, (n // SHEET_COLS) * 120
            sheet.paste(t, (X + 8, Y + 12))
            dr.text((X + 8, Y + 1), str(s + n), fill=0)
        sheet.save(os.path.join(a.out, f"sheet_{s // SHEET_PER}.png"))
    state = {
        "cols": a.cols, "rows": a.rows, "cx": cx.tolist(), "lat": lat.tolist(), "pitch": pitch,
        "plus": sorted([i, j] for (i, j), t in kind.items() if t == "+"),
        "digits": [[i, j] for (i, j) in need],
        "multi": [[i, j] for (i, j), v in marks.items() if len(v) > 1],
        "off_grid": int(sum(1 for c in comp if np.abs(lat - c[1]).min() > pitch * 0.32)),
    }
    with open(os.path.join(a.out, "state.json"), "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)
    print(f"列 {a.cols}・行 {a.rows}・行間 {pitch:.1f}px．印 {len(marks)} 個 (+ {len(state['plus'])}・数字 {len(need)})")
    print(f"数字の画像: {a.out}/sheet_*.png (番号 0〜{len(need) - 1})．読んだ値を {a.out}/digits.tsv に `番号<TAB>値` で書く")
    if state["off_grid"]:
        print(f"注意: 格子から外れた成分が {state['off_grid']} 個ある (--top・--bottom・--rows を見直す)")
    if state["multi"]:
        print(f"注意: 1 つのセルに成分が複数ある印が {len(state['multi'])} 個 (印の汚れか 2 桁の値．sheet で確かめる)")
    return 0


def read_digits(path, n):
    got = {}
    if not os.path.exists(path):
        raise SystemExit(f"{path} が無い．sheet_*.png を読んで書く")
    for ln in open(path, encoding="utf-8"):
        ln = ln.rstrip("\n")
        if not ln.strip() or ln.startswith("#"):
            continue
        k, _, v = ln.partition("\t")
        if k == "番号":
            continue
        got[int(k)] = v.strip()
    miss = [i for i in range(n) if i not in got]
    if miss:
        raise SystemExit(f"digits.tsv に無い番号: {miss[:20]}{' …' if len(miss) > 20 else ''}")
    return got


def cmd_build(a):
    with open(os.path.join(a.work, "state.json"), encoding="utf-8") as f:
        st = json.load(f)
    digits = read_digits(os.path.join(a.work, "digits.tsv"), len(st["digits"]))
    mat = {}
    for i, j in st["plus"]:
        mat[(i, j)] = "+"
    for n, (i, j) in enumerate(st["digits"]):
        v = digits[n]
        if v in (".", "-", ""):        # 印ではなかった (汚れ) と読んだ
            continue
        mat[(i, j)] = v
    rows, cols = st["rows"], st["cols"]
    names = None
    if a.names:
        names = [ln.strip() for ln in open(a.names, encoding="utf-8") if ln.strip()]
        if len(names) != rows:
            raise SystemExit(f"名前が {len(names)} 行．--rows は {rows}")
    colnames = a.colnames.split(",") if a.colnames else [f"c{j + 1}" for j in range(cols)]
    if len(colnames) != cols:
        raise SystemExit(f"列名が {len(colnames)} 個．--cols は {cols}")
    out = os.path.join(a.work, "matrix.tsv")
    with open(out, "w", encoding="utf-8", newline="") as f:
        f.write("\t".join(["species"] + colnames) + "\n")
        for i in range(rows):
            nm = names[i] if names else f"row{i + 1}"
            f.write("\t".join([nm] + [mat.get((i, j), ".") for j in range(cols)]) + "\n")
    cnt = [sum(1 for (i, jj) in mat if jj == j) for j in range(cols)]
    print(f"{out} を書いた．印 {len(mat)} 個")
    if a.expect:
        exp = [int(x) for x in a.expect.split(",")]
        extra = [int(x) for x in a.extra.split(",")] if a.extra else [0] * cols
        if len(exp) != cols or len(extra) != cols:
            raise SystemExit("--expect と --extra は列数と同じ個数で書く")
        bad = [(colnames[j], cnt[j] + extra[j], exp[j]) for j in range(cols) if cnt[j] + extra[j] != exp[j]]
        if bad:
            print("出現数が表頭の種数と合わない列 (列, 数えた数, 表頭):")
            for b in bad:
                print("  ", b)
            print("→ 印の取りこぼし・汚れの印・数字の読み違い・表頭の印字の誤りを疑う (画像で数え直し，直せなければ印字の誤りとして記録)")
            return 1
        print(f"全 {cols} 列で出現数が表頭の種数と一致した")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="格子を当て，数字の画像を作る")
    s.add_argument("image")
    s.add_argument("--cols", type=int, required=True)
    s.add_argument("--rows", type=int, required=True)
    s.add_argument("--top", type=float, required=True)
    s.add_argument("--bottom", type=float, required=True)
    s.add_argument("--x0", type=float, default=0.0)
    s.add_argument("--x1", type=float, default=1.0)
    s.add_argument("--plus-ratio", type=float, default=0.75, help="幅が (幅の上位 10 パーセント点 × この値) 以上なら `+` (既定 0.75)")
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_scan)
    b = sub.add_parser("build", help="読んだ数字と名前を合わせて matrix.tsv を作り，出現数を照合する")
    b.add_argument("work")
    b.add_argument("--names")
    b.add_argument("--colnames")
    b.add_argument("--expect", help="列ごとの表頭の種数 (カンマ区切り)")
    b.add_argument("--extra", help="列ごとの，表の外 (脚注の Other companions など) の種数 (カンマ区切り)")
    b.set_defaults(fn=cmd_build)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
