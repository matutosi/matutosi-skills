"""組み立て方の良し悪しを，書いた字で測る．書いた字を 1 字ずつ隠して組み立て，その字の手書きと比べる．
python -I eval_compose.py [--methods plain,ref] [--opt both=1,fit=0] [--gap -8] [--stretch 1.6] [--min-strokes 7] [--sheet 60]

点数 (2 点満点): shape (墨の形の近さ．外接矩形をそろえた相関から縦横の比の違いを引く)
               + iou (外接矩形の重なり．字の中での位置と大きさ)．
- 規則を変えたら，同じ字で点数を比べる (共通の字での平均)．
- --min-strokes は画数の少ない字を測りから外す (手で書く字なので．data/ext/Unihan_IRGSources.txt が要る)．
- 点の低い字の見比べの画像を out/review/loo_NN.png に作る (段: 方法ごとの組み立て・手書き・手本)．
  サブエージェントに見せて，違いの型と直し方を出してもらう．
- 試作では，規則を直しても点数は数 % しか上がらなかった．数回で伸びなくなったら止め，その字は手で書く．
"""
import argparse
import re
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as K  # noqa: E402
import composelib as L  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")


def iou(p, q):
    bp, bq = K.bbox(p), K.bbox(q)
    if bp is None or bq is None:
        return 0.0
    ix = max(0, min(bp[2], bq[2]) - max(bp[0], bq[0]))
    iy = max(0, min(bp[3], bq[3]) - max(bp[1], bq[1]))
    inter = ix * iy
    area = lambda b: (b[2] - b[0]) * (b[3] - b[1])  # noqa: E731
    return inter / (area(bp) + area(bq) - inter)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--methods", default="plain,ref")
    ap.add_argument("--opt", default="", help="composelib.OPT を変える．例: both=1,fit=0")
    ap.add_argument("--gap", type=float)
    ap.add_argument("--stretch", type=float)
    ap.add_argument("--min-strokes", type=int, default=0)
    ap.add_argument("--chars", help="この字だけを測る")
    ap.add_argument("--sheet", type=int, default=60)
    a = ap.parse_args()
    for kv in filter(None, a.opt.split(",")):
        k, v = kv.split("=")
        L.OPT[k] = int(v)
    if a.gap is not None:
        L.GAP = a.gap
    if a.stretch:
        L.STRETCH = a.stretch
    methods = a.methods.split(",")
    comps = {}
    for m in methods:
        comp, written, parts, tparts = L.setup(use_ref=(m == "ref"))
        comps[m] = comp
    tests = sorted(c for c in written if ord(c) >= 0x4E00 and (t := L.top(comp.ids, c)) and t[0] in L.BINARY)
    if a.chars:
        tests = [c for c in tests if c in a.chars]
    if a.min_strokes:
        p = K.DATA / "ext" / "Unihan_IRGSources.txt"
        if not p.exists():
            raise SystemExit(f"{p} が無い．fetch_data.py --strokes を回すか，--min-strokes を外す")
        sk = {}
        for ln in p.read_text(encoding="utf-8").splitlines():
            mm = re.match(r"U\+([0-9A-F]+)\tkTotalStrokes\t(\d+)", ln)
            if mm:
                sk[chr(int(mm.group(1), 16))] = int(mm.group(2))
        tests = [c for c in tests if sk.get(c, 0) >= a.min_strokes]
    rows, imgs = [], {}
    for ch in tests:
        hand = K.load_cell(ch)
        row = {"ch": ch}
        for name, comp in comps.items():
            comp.written = written - {ch}
            comp.parts = {k: lst for k, v in parts.items() if (lst := [e for e in v if e[2] != ch])}
            comp.last = ""
            img = comp.compose(ch)
            if img is None or img.sum() < 200:
                continue
            s, o = L.shape_sim(img, hand), iou(img, hand)
            row[name] = (s, o, s + o, comp.last)
            imgs[(ch, name)] = img
        rows.append(row)
    out = K.ROOT / "out" / "eval_compose.tsv"
    with out.open("w", encoding="utf-8") as f:
        f.write("ch\t" + "\t".join(f"{m}_shape\t{m}_iou\t{m}_score\t{m}_how" for m in comps) + "\n")
        for r in rows:
            cells = []
            for m in comps:
                v = r.get(m)
                cells += ["", "", "", ""] if v is None else [f"{v[0]:.3f}", f"{v[1]:.3f}", f"{v[2]:.3f}", v[3]]
            f.write(r["ch"] + "\t" + "\t".join(cells) + "\n")
    common = [r for r in rows if all(m in r for m in comps)]
    print(f"測った字 {len(tests)}・すべての方法で組み立てられた字 {len(common)}")
    for m in comps:
        cm = [r[m] for r in common]
        if cm:
            print(f"{m}\t組み立て {sum(m in r for r in rows)}\t共通の字での平均: shape {np.mean([v[0] for v in cm]):.3f}"
                  f"  iou {np.mean([v[1] for v in cm]):.3f}  score {np.mean([v[2] for v in cm]):.3f}")
    if not a.sheet or not common:
        return
    last = list(comps)[-1]
    worst = sorted(common, key=lambda r: r[last][2])[:a.sheet]
    font = ImageFont.truetype(K.find_jp_font(), 100)
    d_out = K.ROOT / "out" / "review"
    d_out.mkdir(parents=True, exist_ok=True)
    for f in d_out.glob("loo_*"):
        f.unlink()
    nrow = len(comps) + 2
    for n, i in enumerate(range(0, len(worst), 10), 1):
        grp = worst[i:i + 10]
        sheet = Image.new("L", (10 * 130, nrow * 130), 255)
        dr = ImageDraw.Draw(sheet)
        for j, r in enumerate(grp):
            x = j * 130
            ims = [imgs[(r["ch"], m)] for m in comps] + [K.load_cell(r["ch"])]
            for k, im in enumerate(ims):
                im = np.where(im > 0, 0, 255).astype(np.uint8)
                sheet.paste(Image.fromarray(cv2.resize(im, (120, 114), interpolation=cv2.INTER_AREA)), (x + 5, k * 130 + 8))
            dr.text((x + 10, (nrow - 1) * 130 + 5), r["ch"], font=font, fill=0)
            dr.line([(x + 128, 0), (x + 128, nrow * 130)], fill=200)
        for k in range(1, nrow):
            dr.line([(0, k * 130), (1300, k * 130)], fill=220)
        sheet.save(d_out / f"loo_{n:02d}.png")
        (d_out / f"loo_{n:02d}.txt").write_text(
            "".join(r["ch"] for r in grp) + "\n段: " + "・".join(list(comps) + ["手書き", "手本"]) + "\n", encoding="utf-8")
    print(f"見比べの画像 {-(-len(worst) // 10)} 枚 → {d_out}")


if __name__ == "__main__":
    main()
