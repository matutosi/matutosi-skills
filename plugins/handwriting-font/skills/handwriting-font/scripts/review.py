"""組み立てた字を評価する (サブエージェントの見比べ → ユーザの印 → 固定・外す)．

python -I review.py pending                         まだ評価していない組み立ての字を out/review/pending.txt に書く
python -I review.py sheet [--chars-file F]           見比べの画像 out/review/check_NN.png (上: 組み立て，下: 手本) と .txt
python -I review.py reject --chars "字…"             サブエージェント (やユーザ) が使えないとした字を外す
python -I review.py pdf --out R.pdf [--chars-file F] ユーザが印を付ける PDF (枠の位置は R.json)
python -I review.py read R.pdf --mark ok|ng          PDF のペンの印 (Ink 注釈) を読み，固定・外すを反映する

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


def pending():
    composed = K.chars_in("composed")
    rep = K.ROOT / "out" / "composed_report.txt"
    order = [ln.split("\t")[0] for ln in rep.read_text(encoding="utf-8").splitlines() if "\t" in ln] if rep.exists() else []
    order = [c for c in order if c in composed] + sorted(composed - set(order))
    return order


def cmd_pending(a):
    chars = pending()
    REVIEW.mkdir(parents=True, exist_ok=True)
    (REVIEW / "pending.txt").write_text("".join(chars) + "\n", encoding="utf-8")
    print(f"未評価 {len(chars)} 字 → {REVIEW / 'pending.txt'}")


def cmd_sheet(a):
    from PIL import Image, ImageDraw, ImageFont
    chars = K.read_charlist(a.chars_file) if a.chars_file else pending()
    chars = [c for c in chars if K.cell_path("composed", c).exists()]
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
            im = np.where(K.read_bmp(K.cell_path("composed", ch)) > 0, 0, 255).astype(np.uint8)
            sheet.paste(Image.fromarray(cv2.resize(im, (120, 114), interpolation=cv2.INTER_AREA)), (c * 130 + 5, r * 260 + 8))
            d.text((c * 130 + 10, r * 260 + 130), ch, font=font, fill=0)
            d.line([(c * 130 + 128, r * 260), (c * 130 + 128, r * 260 + 255)], fill=200)
        sheet.save(REVIEW / f"check_{n:02d}.png")
        (REVIEW / f"check_{n:02d}.txt").write_text("".join(page) + "\n", encoding="utf-8")
    print(f"{len(chars)} 字・{-(-len(chars) // per)} 枚 → {REVIEW}")


def reject(chars):
    chars = [c for c in chars if not c.isspace()]
    n1 = K.add_chars(K.DATA / "compose_skip.txt", chars)
    n2 = K.add_chars(K.DATA / "to_write.txt", chars)
    for c in chars:
        p = K.cell_path("composed", c)
        if p.exists():
            p.unlink()
    return n1, n2


def approve(chars):
    n = 0
    for c in chars:
        src = K.cell_path("composed", c)
        if src.exists():
            dst = K.cell_path("approved", c)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            n += 1
    return n


def cmd_reject(a):
    n1, n2 = reject(a.chars)
    print(f"外す字を {n1} 字足した (data/compose_skip.txt)．手で書く候補に {n2} 字足した (data/to_write.txt)")


def cmd_pdf(a):
    import pymupdf
    chars = K.read_charlist(a.chars_file) if a.chars_file else pending()
    chars = [c for c in chars if K.cell_path("composed", c).exists()]
    MM = 72 / 25.4
    COLS, ROWS = 6, 10
    X0, Y0, CW, CH = 12 * MM, 22 * MM, 31 * MM, 26 * MM
    font = K.find_jp_font()
    how = "使える字の枠に，ペンで ◯ を書く" if a.mark == "ok" else "使えない字の枠に，ペンで × か斜線を書く"
    doc = pymupdf.open()
    cells, per = [], COLS * ROWS
    for pi in range(0, len(chars), per):
        page = doc.new_page(width=595, height=842)
        page.insert_font(fontname="jp", fontfile=font)
        page.insert_text((X0, 14 * MM), f"組み立てた字の評価  {pi // per + 1}/{-(-len(chars) // per)}  {how}",
                         fontname="jp", fontsize=10)
        for j, ch in enumerate(chars[pi:pi + per]):
            r, c = divmod(j, COLS)
            x, y = X0 + c * CW, Y0 + r * CH
            rect = pymupdf.Rect(x, y, x + CW - 2 * MM, y + CH - 2 * MM)
            page.draw_rect(rect, color=(0.6, 0.6, 0.6), width=0.6)
            im = np.where(K.read_bmp(K.cell_path("composed", ch)) > 0, 0, 255).astype(np.uint8)
            g = 19 * MM
            page.insert_image(pymupdf.Rect(x + 2 * MM, y + 2 * MM, x + 2 * MM + g, y + 2 * MM + g * 114 / 120),
                              stream=cv2.imencode(".png", im)[1].tobytes())
            page.insert_text((x + 22 * MM, y + 13 * MM), ch, fontname="jp", fontsize=20, color=(0.35, 0.35, 0.35))
            page.insert_text((x + 22 * MM, y + 21 * MM), str(pi + j + 1), fontname="jp", fontsize=8, color=(0.5, 0.5, 0.5))
            cells.append({"ch": ch, "page": pi // per + 1, "rect": [round(v, 2) for v in rect]})
    doc.save(a.out)
    Path(a.out).with_suffix(".json").write_text(json.dumps({"mark": a.mark, "cells": cells}, ensure_ascii=False), encoding="utf-8")
    print(f"{a.out} {len(chars)} 字 {doc.page_count} ページ (印: {how})")


def marked(pdf, cells):
    """ペンの印 (Ink 注釈) の点の半分以上が入った枠の字と，印が 1 つも無いページの番号を返す．"""
    import pymupdf
    doc = pymupdf.open(pdf)
    out = []
    for c in cells:
        page = doc[c["page"] - 1]
        r = pymupdf.Rect(c["rect"])
        for an in page.annots(types=[pymupdf.PDF_ANNOT_INK]):
            if any(sum(1 for p in stroke if pymupdf.Point(p) in r) >= max(2, len(stroke) // 2) for stroke in (an.vertices or [])):
                out.append(c["ch"])
                break
    blank = {i + 1 for i, page in enumerate(doc) if not list(page.annots(types=[pymupdf.PDF_ANNOT_INK]))}
    return out, blank


def cmd_read(a):
    meta = json.loads(Path(a.pdf).with_suffix(".json").read_text(encoding="utf-8"))
    cells = meta["cells"]
    mark = a.mark or meta.get("mark", "ng")
    hit, blank = marked(a.pdf, cells)
    hit = set(hit)
    if blank:   # 印の無いページはまだ見ていないとみなす (使える字に印を付ける方式で，全部を使えないにしないため)
        print(f"印の無いページ {sorted(blank)} は評価していないものとして飛ばす")
        cells = [c for c in cells if c["page"] not in blank]
    allc = [c["ch"] for c in cells]
    ok = [c for c in allc if (c in hit) == (mark == "ok")]
    ng = [c for c in allc if c not in ok]
    ev = K.DATA / "eval"
    ev.mkdir(parents=True, exist_ok=True)
    stem = Path(a.pdf).stem
    (ev / f"{stem}_ok.txt").write_text("".join(ok) + "\n", encoding="utf-8")
    (ev / f"{stem}_ng.txt").write_text("".join(ng) + "\n", encoding="utf-8")
    n_app = approve(ok)
    reject(ng)
    print(f"枠 {len(allc)}・印 {len(hit)} (印の意味: {'使える' if mark == 'ok' else '使えない'})")
    print(f"使える {len(ok)} 字 → 固定 {n_app} 字 (out/cells/approved)")
    print(f"使えない {len(ng)} 字 → data/compose_skip.txt と data/to_write.txt へ: {''.join(ng)}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pending")
    s = sub.add_parser("sheet")
    s.add_argument("--chars-file")
    s = sub.add_parser("reject")
    s.add_argument("--chars", required=True)
    s = sub.add_parser("pdf")
    s.add_argument("--out", required=True)
    s.add_argument("--chars-file")
    s.add_argument("--mark", choices=["ok", "ng"], default="ok", help="ok: 使える字に印，ng: 使えない字に印")
    s = sub.add_parser("read")
    s.add_argument("pdf")
    s.add_argument("--mark", choices=["ok", "ng"], help="省略すると PDF を作ったときの指定")
    a = ap.parse_args()
    {"pending": cmd_pending, "sheet": cmd_sheet, "reject": cmd_reject, "pdf": cmd_pdf, "read": cmd_read}[a.cmd](a)


if __name__ == "__main__":
    main()
