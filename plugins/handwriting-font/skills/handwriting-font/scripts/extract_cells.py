"""書いたテンプレートのスキャン (PDF か画像フォルダ) から，1 文字ずつの 2 値画像を切り出す．
python -I extract_cells.py --stage stage1 --scan <scan.pdf | 画像フォルダ> [--dpi 400] [--no-align]
--no-align: テンプレートの PDF にペンで直接書いた (Ink 注釈) とき．スキャンのゆがみが無いので位置合わせをしない．
出力: out/cells/<stage>/U+XXXX.bmp (黒=インク)，out/qa/<stage>_pNN.png (確認用．切り出し結果の一覧)
画像フォルダのときはファイル名の昇順がページ順．
"""
import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pymupdf

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path.cwd()   # 作業フォルダ (data/・templates/・scans/・out/ を置く場所)
K_DPI = 400
INSET_MM = 0.7
INK_MIN_PIXELS = 120   # これ未満は「書いていない」


def load_pages(scan: Path, dpi: int):
    if scan.is_dir():
        files = sorted(p for p in scan.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"))
        for f in files:
            data = np.fromfile(str(f), dtype=np.uint8)
            yield f.name, cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    else:
        d = pymupdf.open(str(scan))
        for i, page in enumerate(d, 1):
            pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
            yield f"p{i:02d}", img


def find_marks(gray):
    h, w = gray.shape
    _, bw = cv2.threshold(gray, 90, 255, cv2.THRESH_BINARY_INV)
    cnts, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cand = []
    for c in cnts:
        a = cv2.contourArea(c)
        if a < 0.0002 * w * h:
            continue
        x, y, bw_, bh_ = cv2.boundingRect(c)
        asp = bw_ / bh_
        # 輪郭が囲む面積ではなく，外接矩形の中の黒い画素の割合で見る (口・日 のような字を印と取り違えない)
        fill = float((bw[y:y + bh_, x:x + bw_] > 0).mean())
        if 0.7 < asp < 1.4 and fill > 0.85:
            cand.append((a, x + bw_ / 2, y + bh_ / 2))
    cand.sort(reverse=True)
    cand = cand[:4]
    if len(cand) < 4:
        raise RuntimeError(f"位置合わせの黒い四角が 4 つ見つからない (見つかったのは {len(cand)})")
    pts = np.array([[c[1], c[2]] for c in cand], dtype=np.float32)
    s = pts.sum(axis=1)
    d = pts[:, 0] - pts[:, 1]
    tl, br = pts[np.argmin(s)], pts[np.argmax(s)]
    tr, bl = pts[np.argmax(d)], pts[np.argmin(d)]
    return np.array([tl, tr, bl, br], dtype=np.float32)


def canonical(gray, layout):
    k = K_DPI / 25.4
    W, H = round(210 * k), round(297 * k)
    src = find_marks(gray)
    m = layout["mark"]
    # テンプレートの印の中心 (左上原点の mm)．順は TL, TR, BL, BR
    centers = []
    for (mx, my) in layout["marks"]:
        centers.append(((mx + m / 2), 297 - (my + m / 2)))
    # layout["marks"] の順は 左下, 右下, 左上, 右上 -> TL, TR, BL, BR に並べ替え
    bl_, br_, tl_, tr_ = centers
    dst = np.array([tl_, tr_, bl_, br_], dtype=np.float32) * k
    M = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(gray, M, (W, H), flags=cv2.INTER_CUBIC, borderValue=255)
    return warped


def flatten(gray):
    bg = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (41, 41)))
    bg = cv2.GaussianBlur(bg, (0, 0), 15)
    norm = np.clip(gray.astype(np.float32) * 255.0 / np.maximum(bg, 1), 0, 255).astype(np.uint8)
    return norm


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True)
    ap.add_argument("--scan", required=True)
    ap.add_argument("--dpi", type=int, default=400)
    ap.add_argument("--thresh", type=int, default=135)
    ap.add_argument("--no-align", action="store_true",
                    help="位置合わせをしない．テンプレートの PDF にタブレットのペンで直接書いた (Ink 注釈) ときに使う")
    a = ap.parse_args()
    layout_all = json.loads((ROOT / "data" / "layout.json").read_text(encoding="utf-8"))
    layout = layout_all[a.stage]
    out_cells = ROOT / "out" / "cells" / a.stage
    out_qa = ROOT / "out" / "qa"
    out_cells.mkdir(parents=True, exist_ok=True)
    out_qa.mkdir(parents=True, exist_ok=True)
    k = K_DPI / 25.4
    bw_mm, bh_mm = layout["box"]
    written, empty = 0, []
    for pi, (name, gray) in enumerate(load_pages(Path(a.scan), a.dpi), 1):
        if pi > len(layout["pages"]):
            print("ページが多すぎる:", name)
            break
        page = layout["pages"][pi - 1]
        if a.no_align:
            # PDF に直接書いたもの (ゆがみが無い)．四隅の印を探すと書いた線を印と取り違えることがあるので探さない
            can = cv2.resize(gray, (round(210 * k), round(297 * k)), interpolation=cv2.INTER_AREA)
        else:
            try:
                can = canonical(gray, layout)
            except RuntimeError as e:
                print(f"{name}: {e}")
                continue
        norm = flatten(can)
        _, ink = cv2.threshold(norm, a.thresh, 255, cv2.THRESH_BINARY_INV)
        sheet = np.full((layout["rows"] * 130, layout["cols"] * 130), 255, np.uint8)
        for cell in page["cells"]:
            x0 = round((cell["x"] + INSET_MM) * k)
            x1 = round((cell["x"] + bw_mm - INSET_MM) * k)
            ytop = round((297 - (cell["y_bottom"] + bh_mm) + INSET_MM) * k)
            ybot = round((297 - cell["y_bottom"] - INSET_MM) * k)
            crop = ink[ytop:ybot, x0:x1]
            # 小さなゴミを消す (面積 < 20 px)
            n, lab, stats, _ = cv2.connectedComponentsWithStats(crop, connectivity=8)
            clean = np.zeros_like(crop)
            for i in range(1, n):
                if stats[i, cv2.CC_STAT_AREA] >= 20:
                    clean[lab == i] = 255
            r, c = cell["row"], cell["col"]
            thumb = cv2.resize(255 - clean, (120, 114), interpolation=cv2.INTER_AREA)
            sheet[r * 130 + 8:r * 130 + 8 + 114, c * 130 + 5:c * 130 + 125] = thumb
            if int((clean > 0).sum()) < INK_MIN_PIXELS:
                empty.append(cell["ch"])
                continue
            # インクを黒，背景を白にして BMP で保存 (potrace 用．1 ピクセル余白付き)
            img = cv2.copyMakeBorder(255 - clean, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
            cp = ord(cell["ch"])
            cv2.imencode(".bmp", img)[1].tofile(str(out_cells / f"U+{cp:04X}.bmp"))
            written += 1
        cv2.imencode(".png", sheet)[1].tofile(str(out_qa / f"{a.stage}_{name}.png"))
    print(f"書き出し {written} 字．未記入の文字 {len(empty)} 字")
    if empty:
        print("未記入:", "".join(empty[:200]))


main()
