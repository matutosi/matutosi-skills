"""動作確認用: テンプレート PDF に，手書き風 (ゆがみ・濃淡・傾き付き) の文字を重ねたスキャンを偽造する．
python -I make_fake.py --stage stage1 --pages 1 --out <pdf>
筆跡の代わりに游明朝を使い，枠の中でわずかに回転・移動させる．
"""
import argparse
import io
import json
import random
import sys
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
import os


def find_jp_font(env="HANDFONT_SAMPLE_FONT"):
    """見本・偽造に使う日本語フォントを探す．環境変数 HANDFONT_SAMPLE_FONT (.ttf/.ttc/.otf のパス) が優先．"""
    cands = [os.environ.get(env, ""),
             "C:/Windows/Fonts/UDDigiKyokashoN-R.ttc", "C:/Windows/Fonts/yumin.ttf", "C:/Windows/Fonts/msgothic.ttc",
             "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc",
             "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"]
    for p in cands:
        if p and os.path.exists(p):
            return p
    raise SystemExit("日本語フォントが見つからない．HANDFONT_SAMPLE_FONT にフォントのパスを入れる")

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path.cwd()   # 作業フォルダ (data/・templates/・scans/・out/ を置く場所)
_f = find_jp_font()
pdfmetrics.registerFont(TTFont("FAKE", _f, **({"subfontIndex": 0} if _f.lower().endswith(".ttc") else {})))

ap = argparse.ArgumentParser()
ap.add_argument("--stage", default="stage1")
ap.add_argument("--pages", type=int, default=1)
ap.add_argument("--out", required=True)
a = ap.parse_args()
layout = json.loads((ROOT / "data" / "layout.json").read_text(encoding="utf-8"))[a.stage]
random.seed(1)

# 文字だけを描いた PDF を作り，テンプレートに重ねる
buf = io.BytesIO()
c = canvas.Canvas(buf, pagesize=A4)
bw, bh = layout["box"]
for page in layout["pages"][:a.pages]:
    for cell in page["cells"]:
        ch = cell["ch"]
        size = 12.5 * mm if not ch.isascii() else 11 * mm
        cx = (cell["x"] + bw / 2 + random.uniform(-0.8, 0.8)) * mm
        by = (cell["y_bottom"] + layout["baseline"] + (0 if ch.isascii() else 1.0) + random.uniform(-0.6, 0.6)) * mm
        c.saveState()
        c.translate(cx, by)
        c.rotate(random.uniform(-4, 4))
        c.setFont("FAKE", size)
        c.setFillColorRGB(0.05, 0.05, 0.05)
        c.setStrokeColorRGB(0.05, 0.05, 0.05)
        c.setLineWidth(0.5)
        t = c.beginText()
        t.setTextRenderMode(2)   # 塗り + 線で少し太く
        t.setFont("FAKE", size)
        w = pdfmetrics.stringWidth(ch, "FAKE", size)
        t.setTextOrigin(-w / 2, 0)
        t.textOut(ch)
        c.drawText(t)
        c.restoreState()
    c.showPage()
c.save()
over = pymupdf.open(stream=buf.getvalue(), filetype="pdf")
tpl = pymupdf.open(str(ROOT / "templates" / f"{a.stage}.pdf"))
out = pymupdf.open()
rng = np.random.default_rng(3)
for i in range(a.pages):
    tp = tpl[i]
    tp.show_pdf_page(tp.rect, over, i)
    pix = tp.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).astype(np.float32)
    h, w = img.shape
    # 傾き・平行移動・影・ノイズ
    M = cv2.getRotationMatrix2D((w / 2, h / 2), 1.3, 1.0)
    M[:, 2] += (14, -9)
    img = cv2.warpAffine(img, M, (w, h), borderValue=235)
    yy, xx = np.mgrid[0:h, 0:w]
    shade = 0.88 + 0.12 * (xx / w)
    img = img * shade + rng.normal(0, 3, img.shape)
    img = np.clip(img, 0, 255).astype(np.uint8)
    ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])
    out_page = out.new_page(width=A4[0], height=A4[1])
    out_page.insert_image(out_page.rect, stream=jpg.tobytes())
out.save(a.out)
print(a.out)
