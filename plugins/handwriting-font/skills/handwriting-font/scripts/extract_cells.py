"""書いたテンプレートのスキャン (PDF か画像フォルダ) から，1 文字ずつの 2 値画像を切り出す．
python -I extract_cells.py --stage stage1 --scan <scan.pdf | 画像フォルダ> [--dpi 400] [--no-align] [--raster] [--strokes-only]
- テンプレートの PDF にタブレットのペンで直接書いた (Ink 注釈がある) ときは，自動で線のデータから描く．
  線の色を問わず，枠の外へ出た線の先も欠けない (はみ出す字は枠に収まるだけ縮める)．--raster で画像からの切り出しに戻す．
--no-align: 画像から切り出すとき，四隅の印で位置を合わせない (ゆがみの無い PDF)．
--strokes-only: ペンの線 (Ink 注釈) のある PDF から，線のデータ (out/strokes/) だけを書く．字の画像 (out/cells/) には触らない
  (すでに取り込んだ段に，trace_font.py --from-strokes 用の線のデータを後から足すとき)．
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


def ink_strokes(page):
    """PDF のページのペンの線 (Ink 注釈)．[(点の配列 (pt), 線の太さ (pt)), ...]．"""
    out = []
    for an in page.annots(types=[pymupdf.PDF_ANNOT_INK]):
        w = (an.border or {}).get("width") or 1.0
        if w <= 0:
            w = 1.0
        for s in an.vertices or []:
            if len(s) >= 1:
                out.append((np.array([[float(p[0]), float(p[1])] for p in s]), float(w)))
    return out


def has_ink(scan: Path):
    if scan.is_dir() or scan.suffix.lower() != ".pdf":
        return False
    return any(True for page in pymupdf.open(str(scan)) for _ in page.annots(types=[pymupdf.PDF_ANNOT_INK]))


PT_MM = 25.4 / 72


def assign_strokes(strokes, boxes):
    """1 本の線を，点がいちばん多く入った枠 (半分以上が入ったときだけ) に割り当てる．枠どうしが接していても二重にしない．
    返り値: 枠の番号ごとの [(点の配列 (mm), 線の太さ (mm)), ...]．"""
    out = {i: [] for i in range(len(boxes))}
    for pts, w in strokes:
        mm = pts * PT_MM
        best, best_n = None, 0
        for i, (x0, y0, x1, y1) in enumerate(boxes):
            n = int(((mm[:, 0] >= x0) & (mm[:, 0] <= x1) & (mm[:, 1] >= y0) & (mm[:, 1] <= y1)).sum())
            if n > best_n:
                best, best_n = i, n
        if best is not None and best_n * 2 >= len(mm):
            out[best].append((mm, w * PT_MM))
    return out


def vector_cell(mine, box_mm, k):
    """枠 (x0, y0, x1, y1．mm，左上原点．内側の余白を除いた範囲) の字を，その枠に割り当てた線 (mm) から描く．
    枠の外へ出た部分も切らずに描き，はみ出すときは枠の中心に向けて収まるだけ縮める (縮めた割合を返す)．"""
    x0, y0, x1, y1 = box_mm
    W, H = round((x1 - x0) * k), round((y1 - y0) * k)
    img = np.zeros((H, W), np.uint8)
    if not mine:
        return img, 1.0, 0, None
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    scale = 1.0
    for mm, w in mine:   # 線の太さの半分と 0.2 mm の余裕も含めて枠に収める (端に接すると切れた線と見分けられない)
        dx = np.abs(mm[:, 0] - cx).max() + w / 2 + 0.2
        dy = np.abs(mm[:, 1] - cy).max() + w / 2 + 0.2
        scale = min(scale, (x1 - x0) / 2 / max(dx, 1e-6), (y1 - y0) / 2 / max(dy, 1e-6))
    strokes, wpx = [], []
    for mm, w in mine:
        q = np.stack([(cx + (mm[:, 0] - cx) * scale - x0) * k, (cy + (mm[:, 1] - cy) * scale - y0) * k], axis=1)
        th = max(1, round(w * scale * k))
        strokes.append([[round(float(x), 2), round(float(y), 2)] for x, y in q])
        wpx.append(float(w * scale * k))
        if len(q) == 1:
            cv2.circle(img, tuple(np.round(q[0]).astype(int)), max(1, th // 2), 255, -1, lineType=cv2.LINE_AA)
        else:
            cv2.polylines(img, [np.round(q * 4).astype(np.int32)], False, 255, thickness=th, lineType=cv2.LINE_AA, shift=2)
    # 線のデータ (画像と同じ画素の座標．y は上から)．trace_font.py --from-strokes が画像を通さずに輪郭を作る
    data = {"w": float(np.median(wpx)), "h": H, "wd": W, "strokes": strokes}
    return np.where(img >= 128, 255, 0).astype(np.uint8), scale, len(mine), data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True)
    ap.add_argument("--scan", required=True)
    ap.add_argument("--dpi", type=int, default=400)
    ap.add_argument("--thresh", type=int, default=None,
                    help="2 値化のしきい値 (0-255)．既定はページごとに大津法で決める (110-170 に収める)．以前の固定値は 135")
    ap.add_argument("--no-align", action="store_true",
                    help="位置合わせをしない．テンプレートの PDF にタブレットのペンで直接書いた (Ink 注釈) ときに使う")
    ap.add_argument("--raster", action="store_true",
                    help="ペンの線 (Ink 注釈) のある PDF でも，線のデータではなく画像にしてから切り出す")
    ap.add_argument("--strokes-only", action="store_true",
                    help="線のデータ (out/strokes/) だけを書き，字の画像 (out/cells/) には触らない (ペンの線のある PDF のみ)")
    a = ap.parse_args()
    if a.strokes_only and (a.raster or not has_ink(Path(a.scan))):
        raise SystemExit("--strokes-only はペンの線 (Ink 注釈) のある PDF だけで使える (--raster とは同時に使えない)")
    if not a.raster and has_ink(Path(a.scan)):
        return main_vector(a)
    layout_all = json.loads((ROOT / "data" / "layout.json").read_text(encoding="utf-8"))
    layout = layout_all[a.stage]
    out_cells = ROOT / "out" / "cells" / a.stage
    out_qa = ROOT / "out" / "qa"
    out_cells.mkdir(parents=True, exist_ok=True)
    out_qa.mkdir(parents=True, exist_ok=True)
    k = K_DPI / 25.4
    bw_mm, bh_mm = layout["box"]
    written, empty, thresholds = 0, [], []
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
        th = a.thresh if a.thresh is not None else page_threshold(norm)
        _, ink = cv2.threshold(norm, th, 255, cv2.THRESH_BINARY_INV)
        if a.thresh is None:
            thresholds.append(th)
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
    if thresholds:
        print(f"2 値化のしきい値 (大津法．ページごと): {' '.join(str(t) for t in thresholds)}")
    if empty:
        print("未記入:", "".join(empty[:200]))


def page_threshold(norm, lo=110, hi=170):
    """背景をならしたページ (flatten 後) のしきい値を大津法で決める．
    書き込みの少ないページや薄い鉛筆で外れた値にならないよう lo..hi に収める．"""
    t, _ = cv2.threshold(norm, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return int(min(max(t, lo), hi))


def save_cell(out_cells, ch, clean):
    # インクを黒，背景を白にして BMP で保存 (potrace 用．4 ピクセルの余白付き)
    img = cv2.copyMakeBorder(255 - clean, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    cv2.imencode(".bmp", img)[1].tofile(str(out_cells / f"U+{ord(ch):04X}.bmp"))


def main_vector(a):
    """テンプレートの PDF にペンで直接書いたもの: 線のデータ (Ink 注釈) から 1 字ずつ描く．
    線の色を問わず，枠の外へ出た線の先も欠けない．位置合わせは要らない．"""
    layout = json.loads((ROOT / "data" / "layout.json").read_text(encoding="utf-8"))[a.stage]
    out_cells = ROOT / "out" / "cells" / a.stage
    out_qa = ROOT / "out" / "qa"
    if not a.strokes_only:
        out_cells.mkdir(parents=True, exist_ok=True)
        out_qa.mkdir(parents=True, exist_ok=True)
    k = K_DPI / 25.4
    bw_mm, bh_mm = layout["box"]
    out_strokes = ROOT / "out" / "strokes" / a.stage
    out_strokes.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(a.scan)
    written, empty, shrunk = 0, [], []
    for pi, page in enumerate(doc, 1):
        if pi > len(layout["pages"]):
            print("ページが多すぎる:", pi)
            break
        cells = layout["pages"][pi - 1]["cells"]
        boxes = [(c["x"] + INSET_MM, 297 - c["y_bottom"] - bh_mm + INSET_MM,
                  c["x"] + bw_mm - INSET_MM, 297 - c["y_bottom"] - INSET_MM) for c in cells]
        assigned = assign_strokes(ink_strokes(page), boxes)
        sheet = np.full((layout["rows"] * 130, layout["cols"] * 130), 255, np.uint8)
        for ci, (cell, box) in enumerate(zip(cells, boxes)):
            clean, scale, n, sdata = vector_cell(assigned[ci], box, k)
            r, c = cell["row"], cell["col"]
            sheet[r * 130 + 8:r * 130 + 122, c * 130 + 5:c * 130 + 125] = cv2.resize(255 - clean, (120, 114), interpolation=cv2.INTER_AREA)
            if int((clean > 0).sum()) < INK_MIN_PIXELS:
                empty.append(cell["ch"])
                continue
            if scale < 0.999:
                shrunk.append(f"{cell['ch']}{scale:.0%}")
            if not a.strokes_only:
                save_cell(out_cells, cell["ch"], clean)
            cnts, _ = cv2.findContours((clean > 0).astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
            per = sum(cv2.arcLength(c, True) for c in cnts)
            if per:   # 画像で実測した線の太さ (2 x 面積 / 輪郭の長さ)．描画の縁の太りを含め，画像から作るフォントと太さをそろえる
                sdata["w"] = 2 * float((clean > 0).sum()) / per
            (out_strokes / f"U+{ord(cell['ch']):04X}.json").write_text(json.dumps(sdata), encoding="utf-8")   # 画像より後に書く
            written += 1
        if not a.strokes_only:
            cv2.imencode(".png", sheet)[1].tofile(str(out_qa / f"{a.stage}_p{pi:02d}.png"))
    print(f"書き出し {written} 字 (ペンの線のデータから" + ("．線のデータだけ" if a.strokes_only else "") + f")．未記入の文字 {len(empty)} 字")
    if shrunk:
        print(f"枠からはみ出したので縮めた字 {len(shrunk)}: {' '.join(shrunk)}")
    if empty:
        print("未記入:", "".join(empty[:200]))


if __name__ == "__main__":
    main()
