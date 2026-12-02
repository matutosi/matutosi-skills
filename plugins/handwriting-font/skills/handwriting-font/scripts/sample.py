"""作ったフォントで文字列を描画して確認する (PNG)．
python -I sample.py --font out/MyHand.ttf --text "..." --out out/sample.png [--size 64]
"""
import argparse
import sys

from PIL import Image, ImageDraw, ImageFont

sys.stdout.reconfigure(encoding="utf-8")
ap = argparse.ArgumentParser()
ap.add_argument("--font", required=True)
ap.add_argument("--text", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--size", type=int, default=64)
a = ap.parse_args()
font = ImageFont.truetype(a.font, a.size)
lines = a.text.split("|")
img = Image.new("RGB", (1500, (a.size + 24) * len(lines) + 20), "white")
d = ImageDraw.Draw(img)
y = 10
for ln in lines:
    d.text((20, y), ln, font=font, fill=(200, 30, 30))
    y += a.size + 24
img.save(a.out)
print(a.out)
