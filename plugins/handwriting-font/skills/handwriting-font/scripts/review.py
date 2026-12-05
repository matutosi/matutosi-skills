"""組み立てた字を評価する (サブエージェントの見比べ → ユーザの印 → 固定・外す)．

python -I review.py pending                         まだ評価していない組み立ての字を out/review/pending.txt に書く
python -I review.py sheet [--chars-file F]           見比べの画像 out/review/check_NN.png (上: 組み立て，下: 手本) と .txt
python -I review.py reject --chars "字…"             サブエージェント (やユーザ) が使えないとした字を外す
python -I review.py pdf --out R.pdf [--chars-file F] ユーザが印を付ける PDF (枠の位置は R.json)
python -I review.py read R.pdf [--mark both|ok|ng]   PDF のペンの印 (Ink 注釈) を読み，固定・外すを反映する
--source ml (pending・sheet・pdf に付ける): 組み立ての字ではなく，ml_generate.py が作った AI の候補 (out/cells/ml) を評価する．
  PDF の枠には候補を大きく，組み立ての字があれば右下に小さく添える．read は PDF を作ったときの指定に従う．
  ◯ の字は approved に固定し，× の字は data/ml_skip.txt に足して候補を消す (以後 ml_generate.py で作らない)．

印の付け方 (pdf の --mark．既定 both): 使える字は ◯ で囲み，使えない字は × を書く．
丸と × は線の形で見分ける (まっすぐな線が × の画)．印の無い字は決めずに残す．
出っ張りの印 (どの --mark でも): 線の端の突起などを小さな ◯ (差し渡し 10 mm 未満) で囲むと，
その字は「使える」とし，固定する前に ◯ の中だけを削る (オープニングで細い突起を落とす)．
削る前後は out/review/bumps_<PDF の名前>.png，元の画像は out/review/bumps_backup/ に残る．

- 「外す」字は data/compose_skip.txt (以後組み立てない) と data/to_write.txt (手で書く候補) に足す．
- 「使える」字は out/cells/approved/ に画像を写して固定する (組み立て直しても形が変わらない)．
- 評価の結果は data/eval/<PDF の名前>_ok.txt・_ng.txt に残す．評価が済んだ PDF は消してよい．
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as K  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
REVIEW = K.ROOT / "out" / "review"


def pending(source="composed"):
    if source == "ml":
        return sorted(K.chars_in("ml") - K.chars_in("approved"))
    composed = K.chars_in("composed")
    rep = K.ROOT / "out" / "composed_report.txt"
    order = [ln.split("\t")[0] for ln in rep.read_text(encoding="utf-8").splitlines() if "\t" in ln] if rep.exists() else []
    order = [c for c in order if c in composed] + sorted(composed - set(order))
    return order


def cmd_pending(a):
    chars = pending(a.source)
    REVIEW.mkdir(parents=True, exist_ok=True)
    (REVIEW / "pending.txt").write_text("".join(chars) + "\n", encoding="utf-8")
    print(f"未評価 {len(chars)} 字 → {REVIEW / 'pending.txt'}")


def cmd_sheet(a):
    from PIL import Image, ImageDraw, ImageFont
    chars = K.read_charlist(a.chars_file) if a.chars_file else pending(a.source)
    chars = [c for c in chars if K.cell_path(a.source, c).exists()]
    font = ImageFont.truetype(K.find_jp_font(), 100)
    REVIEW.mkdir(parents=True, exist_ok=True)
    for f in REVIEW.glob("check_*"):
        f.unlink()
    cols, per = 10, 20
    for n, i in enumerate(range(0, len(chars), per), 1):
        page = chars[i:i + per]
        nr = -(-len(page) // cols)
        sheet = Image.new("L", (cols * 130, nr * 260), 255)
        d = ImageDraw.Draw(sheet)
        for j, ch in enumerate(page):
            r, c = divmod(j, cols)
            im = np.where(K.read_bmp(K.cell_path(a.source, ch)) > 0, 0, 255).astype(np.uint8)
            sheet.paste(Image.fromarray(cv2.resize(im, (120, 114), interpolation=cv2.INTER_AREA)), (c * 130 + 5, r * 260 + 8))
            d.text((c * 130 + 10, r * 260 + 130), ch, font=font, fill=0)
            d.line([(c * 130 + 128, r * 260), (c * 130 + 128, r * 260 + 255)], fill=200)
        sheet.save(REVIEW / f"check_{n:02d}.png")
        (REVIEW / f"check_{n:02d}.txt").write_text("".join(page) + "\n", encoding="utf-8")
    print(f"{len(chars)} 字・{-(-len(chars) // per)} 枚 → {REVIEW}")


def reject(chars, source="composed"):
    chars = [c for c in chars if not c.isspace()]
    if source == "ml":
        for c in chars:
            p = K.cell_path("ml", c)
            if p.exists():
                p.unlink()
        return K.add_chars(K.DATA / "ml_skip.txt", chars), 0
    n1 = K.add_chars(K.DATA / "compose_skip.txt", chars)
    n2 = K.add_chars(K.DATA / "to_write.txt", chars)
    for c in chars:
        p = K.cell_path("composed", c)
        if p.exists():
            p.unlink()
    return n1, n2


def approve(chars, source="composed"):
    n = 0
    for c in chars:
        src = K.cell_path(source, c)
        if src.exists():
            dst = K.cell_path("approved", c)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            n += 1
    return n


def cmd_reject(a):
    n1, n2 = reject(a.chars, a.source)
    print(f"外す字を {n1} 字足した (data/compose_skip.txt)．手で書く候補に {n2} 字足した (data/to_write.txt)")


def cmd_pdf(a):
    import pymupdf
    chars = K.read_charlist(a.chars_file) if a.chars_file else pending(a.source)
    chars = [c for c in chars if K.cell_path(a.source, c).exists()]
    if not chars:
        print("評価する字が無い" + (" (out/cells/ml が空．先に ml_generate.py を回す)" if a.source == "ml" else ""))
        return
    MM = 72 / 25.4
    COLS, ROWS = 6, 10
    X0, Y0, CW, CH = 12 * MM, 22 * MM, 31 * MM, 26 * MM
    font = K.find_jp_font()
    how = {"both": "使える字は ◯ で囲み，使えない字は × を書く",
           "ok": "使える字の枠に，ペンで ◯ を書く",
           "ng": "使えない字の枠に，ペンで × か斜線を書く"}[a.mark] + "．消したい出っ張りは小さな ◯ で囲む"
    doc = pymupdf.open()
    cells, per = [], COLS * ROWS
    for pi in range(0, len(chars), per):
        page = doc.new_page(width=595, height=842)
        page.insert_font(fontname="jp", fontfile=font)
        what = "AI (MX-Font) の候補の評価 (右下の小さい字は組み立て)" if a.source == "ml" else "組み立てた字の評価"
        page.insert_text((X0, 14 * MM), f"{what}  {pi // per + 1}/{-(-len(chars) // per)}  {how}",
                         fontname="jp", fontsize=10)
        for j, ch in enumerate(chars[pi:pi + per]):
            r, c = divmod(j, COLS)
            x, y = X0 + c * CW, Y0 + r * CH
            rect = pymupdf.Rect(x, y, x + CW - 2 * MM, y + CH - 2 * MM)
            page.draw_rect(rect, color=(0.6, 0.6, 0.6), width=0.6)
            im = np.where(K.read_bmp(K.cell_path(a.source, ch)) > 0, 0, 255).astype(np.uint8)
            g = 19 * MM
            page.insert_image(pymupdf.Rect(x + 2 * MM, y + 2 * MM, x + 2 * MM + g, y + 2 * MM + g * 114 / 120),
                              stream=cv2.imencode(".png", im)[1].tobytes())
            page.insert_text((x + 22 * MM, y + 13 * MM), ch, fontname="jp", fontsize=20, color=(0.35, 0.35, 0.35))
            cp = K.cell_path("composed", ch)
            if a.source == "ml" and cp.exists():   # 組み立ての字を小さく添える (見比べ用．印は候補に付ける)
                sm = np.where(K.read_bmp(cp) > 0, 0, 255).astype(np.uint8)
                page.insert_image(pymupdf.Rect(x + 22 * MM, y + 15 * MM, x + 29 * MM, y + 15 * MM + 7 * MM * 114 / 120),
                                  stream=cv2.imencode(".png", sm)[1].tobytes())
            page.insert_text((x + 0.8 * MM, y + 23.3 * MM) if a.source == "ml" else (x + 22 * MM, y + 21 * MM), str(pi + j + 1), fontname="jp", fontsize=8, color=(0.5, 0.5, 0.5))
            cells.append({"ch": ch, "page": pi // per + 1, "rect": [round(v, 2) for v in rect]})
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    doc.save(a.out)
    Path(a.out).with_suffix(".json").write_text(json.dumps({"mark": a.mark, "source": a.source, "cells": cells}, ensure_ascii=False), encoding="utf-8")
    print(f"{a.out} {len(chars)} 字 {doc.page_count} ページ (印: {how})")


STRAIGHT = 0.8   # 始点と終点の距離 / 線の長さ がこれを超える線は × の 1 画 (まっすぐ)．丸や丸に書き足した弧は下回る
BUMP_MM = 10     # 差し渡しがこれ未満の丸は出っ張りの印 (字を囲む丸は 15 mm 前後)
BUMP_KERNEL = 11  # 削るオープニングの径 (px)．書いた線の太さ (約 12 px) より少し細く
BUMP_MIN_AREA = 60  # 削ったあと離れて残った塊がこれ未満なら消す (px)


def stroke_kind(pts):
    """ペンの 1 画が × の 1 画 (まっすぐな線) か，丸 (曲がった線) か．
    始点と終点の近さでは見分けられない (一筆の × は端が近く，端の開いた丸は遠い) ので，まっすぐさで見る．"""
    import math
    length = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
    return "x" if math.dist(pts[0], pts[-1]) / max(length, 1e-6) > STRAIGHT else "o"


def marked(pdf, cells):
    """枠ごとの印の種類と，印が 1 つも無いページの番号を返す．
    印 = 点の半分以上が枠に入ったペンの線 (Ink 注釈)．返す辞書は {字: {"o": 丸の数, "x": まっすぐな線の数, "bumps": [出っ張りの丸の枠 (pt)]}}
    (印のある字だけ)．小さな丸 (BUMP_MM 未満) は o に数えず bumps に入れる．"""
    import pymupdf
    doc = pymupdf.open(pdf)
    mm = 72 / 25.4
    out = {}
    for c in cells:
        page = doc[c["page"] - 1]
        r = pymupdf.Rect(c["rect"])
        for an in page.annots(types=[pymupdf.PDF_ANNOT_INK]):
            for stroke in an.vertices or []:
                pts = [tuple(p) for p in stroke]
                if len(pts) < 2 or sum(1 for p in pts if pymupdf.Point(p) in r) < max(2, len(pts) // 2):
                    continue
                k = out.setdefault(c["ch"], {"o": 0, "x": 0, "bumps": []})
                kind = stroke_kind(pts)
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                box = (min(xs), min(ys), max(xs), max(ys))
                if kind == "o" and max(box[2] - box[0], box[3] - box[1]) < BUMP_MM * mm:
                    k["bumps"].append(box)
                else:
                    k[kind] += 1
    blank = {i + 1 for i, page in enumerate(doc) if not list(page.annots(types=[pymupdf.PDF_ANNOT_INK]))}
    return out, blank


def image_place(rect, shape):
    """cmd_pdf が枠に置いた字の画像の，左上 (pt) と 1 px あたりの pt．縦横比を保って枠の中央に置かれる．"""
    mm = 72 / 25.4
    H, W = shape
    g = 19 * mm
    bw, bh = g, g * 114 / 120
    s = min(bw / W, bh / H)
    return rect[0] + 2 * mm + (bw - W * s) / 2, rect[1] + 2 * mm + (bh - H * s) / 2, s


def remove_bumps(ink, circles):
    """circles [(cx, cy, 半径) (px)] の中だけ，細い突起をオープニングで削る．離れて残った小さな塊も消す．"""
    mask = np.zeros_like(ink)
    for cx, cy, rad in circles:
        cv2.circle(mask, (int(round(cx)), int(round(cy))), int(round(rad)), 1, -1)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (BUMP_KERNEL, BUMP_KERNEL))
    fixed = ink.copy()
    fixed[mask > 0] = cv2.morphologyEx(ink, cv2.MORPH_OPEN, k)[mask > 0]
    n, lab, st, _ = cv2.connectedComponentsWithStats(fixed, connectivity=8)
    for i in range(1, n):
        if st[i, cv2.CC_STAT_AREA] < BUMP_MIN_AREA and (mask[lab == i] > 0).any():
            fixed[lab == i] = 0
    return fixed


def apply_bumps(cells, hit, source, stem):
    """出っ張りの丸のある字の画像を削って上書きし (元は out/review/bumps_backup/ に控える)，前後の見比べ画像を書く．"""
    rows = []
    for c in cells:
        boxes = hit.get(c["ch"], {}).get("bumps")
        p = K.cell_path(source, c["ch"])
        if not boxes or not p.exists():
            continue
        ink = K.read_bmp(p)
        ox, oy, s = image_place(c["rect"], ink.shape)
        circles = [(((b[0] + b[2]) / 2 - ox) / s, ((b[1] + b[3]) / 2 - oy) / s,
                    max(b[2] - b[0], b[3] - b[1]) / 2 / s + 6) for b in boxes]   # 丸の半径 + 少しの余裕
        fixed = remove_bumps(ink, circles)
        bak = REVIEW / "bumps_backup" / p.name
        if not bak.exists():
            K.write_bmp(bak, ink)
        K.write_bmp(p, fixed)
        before = cv2.cvtColor(np.where(ink > 0, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
        for cx, cy, rad in circles:
            cv2.circle(before, (int(round(cx)), int(round(cy))), int(round(rad)), (110, 110, 255), 3)   # 明るい赤: 白黒でも黒い線と見分けられる (灰色で約 160)
        after = cv2.cvtColor(np.where(fixed > 0, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
        H = ink.shape[0]
        rows.append((c["ch"], int(ink.sum() - fixed.sum()), np.hstack([before, np.full((H, 10, 3), 255, np.uint8), after])))
    if rows:
        w = max(r[2].shape[1] for r in rows)
        sheet = np.vstack([np.vstack([np.pad(r[2], ((0, 0), (0, w - r[2].shape[1]), (0, 0)), constant_values=255),
                                      np.full((10, w, 3), 200, np.uint8)]) for r in rows])
        REVIEW.mkdir(parents=True, exist_ok=True)
        cv2.imencode(".png", sheet)[1].tofile(str(REVIEW / f"bumps_{stem}.png"))
    return rows


def judge(marks, mark):
    """印から 使える (ok)・使えない (ng)・決めない (None) を返す．
    both: 丸は使える，× (まっすぐな線) は使えない，印なしは決めない．
    ok: 丸は使える，× と印なしは使えない．ng: 印 (形を問わない) は使えない，印なしは使える．"""
    o, x = (marks or {}).get("o", 0), (marks or {}).get("x", 0)
    if (marks or {}).get("bumps") and not x:   # 出っ張りの印だけの字は使える (削ってから固定する)
        return "ok"
    if mark == "ng":
        return "ng" if (o or x) else "ok"
    if x:
        return "ng"
    if o:
        return "ok"
    return None if mark == "both" else "ng"


def cmd_read(a):
    meta = json.loads(Path(a.pdf).with_suffix(".json").read_text(encoding="utf-8"))
    cells = meta["cells"]
    mark = a.mark or meta.get("mark", "ng")
    source = meta.get("source", "composed")
    hit, blank = marked(a.pdf, cells)
    if blank:   # 印の無いページはまだ見ていないとみなす (使える字に印を付ける方式で，全部を使えないにしないため)
        print(f"印の無いページ {sorted(blank)} は評価していないものとして飛ばす")
        cells = [c for c in cells if c["page"] not in blank]
    allc = [c["ch"] for c in cells]
    res = {c: judge(hit.get(c), mark) for c in allc}
    ok = [c for c in allc if res[c] == "ok"]
    ng = [c for c in allc if res[c] == "ng"]
    undecided = [c for c in allc if res[c] is None]
    both_marks = [c for c in allc if hit.get(c, {}).get("o") and hit.get(c, {}).get("x")]
    ev = K.DATA / "eval"
    ev.mkdir(parents=True, exist_ok=True)
    stem = Path(a.pdf).stem
    (ev / f"{stem}_ok.txt").write_text("".join(ok) + "\n", encoding="utf-8")
    (ev / f"{stem}_ng.txt").write_text("".join(ng) + "\n", encoding="utf-8")
    bumped = apply_bumps([c for c in cells if res[c["ch"]] == "ok"], hit, source, stem)
    n_app = approve(ok, source)
    reject(ng, source)
    meaning = {"both": "丸は使える・× は使えない", "ok": "印は使える", "ng": "印は使えない"}[mark]
    print(f"枠 {len(allc)}・印のある字 {len(hit)} ({meaning})")
    print(f"使える {len(ok)} 字 → 固定 {n_app} 字 (out/cells/approved): {''.join(ok)}")
    where = "data/ml_skip.txt へ (候補を消した)" if source == "ml" else "data/compose_skip.txt と data/to_write.txt へ"
    print(f"使えない {len(ng)} 字 → {where}: {''.join(ng)}")
    if undecided:
        print(f"印の無い字 {len(undecided)} 字は決めずに残した: {''.join(undecided)}")
    if bumped:
        print(f"出っ張りを削った字 {len(bumped)} 字 ({sum(1 for c in allc for _ in hit.get(c, {}).get('bumps', []))} か所): "
              f"{''.join(r[0] for r in bumped)} → 前後は out/review/bumps_{stem}.png")
    if both_marks:
        print(f"丸と × の両方がある字 (使えないとした．PDF で確かめる): {''.join(both_marks)}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    src_help = "composed: 組み立てた字 (既定)，ml: ml_generate.py の AI の候補"
    s = sub.add_parser("pending")
    s.add_argument("--source", choices=["composed", "ml"], default="composed", help=src_help)
    s = sub.add_parser("sheet")
    s.add_argument("--chars-file")
    s.add_argument("--source", choices=["composed", "ml"], default="composed", help=src_help)
    s = sub.add_parser("reject")
    s.add_argument("--chars", required=True)
    s.add_argument("--source", choices=["composed", "ml"], default="composed", help=src_help)
    s = sub.add_parser("pdf")
    s.add_argument("--source", choices=["composed", "ml"], default="composed", help=src_help)
    s.add_argument("--out", required=True)
    s.add_argument("--chars-file")
    s.add_argument("--mark", choices=["both", "ok", "ng"], default="both",
                   help="both: 使える字に ◯・使えない字に × (既定)，ok: 使える字だけに ◯，ng: 使えない字だけに ×")
    s = sub.add_parser("read")
    s.add_argument("pdf")
    s.add_argument("--mark", choices=["both", "ok", "ng"], help="省略すると PDF を作ったときの指定")
    a = ap.parse_args()
    {"pending": cmd_pending, "sheet": cmd_sheet, "reject": cmd_reject, "pdf": cmd_pdf, "read": cmd_read}[a.cmd](a)


if __name__ == "__main__":
    main()
