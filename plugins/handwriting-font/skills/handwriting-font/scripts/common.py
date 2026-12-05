"""スクリプトで共通に使うもの (作業フォルダ・フォント探し・字の画像の読み書き)．
作業フォルダ (ROOT) は今いるフォルダ．data/・templates/・scans/・out/ はそこに置く．
out/cells/<段>/U+XXXX.bmp が 1 字の画像 (黒=墨)．段は data/layout.json の段 (stage1・stage2・追加の段・parts)．
- 書いた字の段: layout.json の段のうち parts 以外．後の段が先の段を上書きする．
- composed: 組み立てた字．approved: 組み立てた字のうち，評価で使えるとして固定した字．
"""
import json
import os
import sys
from pathlib import Path

import cv2
import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")   # SystemExit の日本語が Windows で化けないように
ROOT = Path.cwd()
DATA = ROOT / "data"
CELLS = ROOT / "out" / "cells"


def find_jp_font(env="HANDFONT_SAMPLE_FONT"):
    """見本・手本に使う日本語フォントを探す．環境変数 HANDFONT_SAMPLE_FONT (.ttf/.ttc/.otf のパス) が優先．"""
    cands = [os.environ.get(env, ""),
             "C:/Windows/Fonts/UDDigiKyokashoN-R.ttc", "C:/Windows/Fonts/yumin.ttf", "C:/Windows/Fonts/msgothic.ttc",
             "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc",
             "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf", "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf"]
    for p in cands:
        if p and os.path.exists(p):
            return p
    raise SystemExit("日本語フォントが見つからない．HANDFONT_SAMPLE_FONT にフォントのパスを入れる")


def layout():
    p = DATA / "layout.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def is_variant_stage(stage):
    """異体の段 (alt1・alt2 など．plan_variants.py．同じ字のもう 1 つの書き方で，1 つ目の形を上書きしない)．"""
    return stage.startswith("alt")


def is_parts_stage(stage):
    """部品の段 (parts・parts2 など．書いた字ではない)．"""
    return stage.startswith("parts")


def written_stages():
    """書いた字の段 (layout.json の順．部品の段を除く)．"""
    return [s for s in layout() if not is_parts_stage(s) and not is_variant_stage(s)]


def cell_path(stage, ch):
    return CELLS / stage / f"U+{ord(ch):04X}.bmp"


def read_bmp(p):
    img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_GRAYSCALE)
    return (img < 128).astype(np.uint8)   # 1 = 墨


def write_bmp(p, ink):
    p.parent.mkdir(parents=True, exist_ok=True)
    cv2.imencode(".bmp", np.where(ink > 0, 0, 255).astype(np.uint8))[1].tofile(str(p))


def written_chars():
    return {chr(int(p.stem[2:], 16)) for s in written_stages() for p in (CELLS / s).glob("U+*.bmp")}


def load_cell(ch):
    """書いた字の画像 (後の段を優先)．無ければ None．"""
    for s in reversed(written_stages()):
        p = cell_path(s, ch)
        if p.exists():
            return read_bmp(p)
    return None


def chars_in(stage):
    return {chr(int(p.stem[2:], 16)) for p in (CELLS / stage).glob("U+*.bmp")}


def bbox(img):
    ys, xs = np.nonzero(img)
    if len(xs) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def read_charset(path):
    """字の一覧のファイル (改行・空白は無視) を集合で返す．無ければ空．"""
    p = Path(path)
    if not p.exists():
        return set()
    return {c for c in p.read_text(encoding="utf-8") if not c.isspace()}


def read_charlist(path):
    """字の一覧のファイルを，並びを保ったまま重複なしのリストで返す．"""
    p = Path(path)
    out = []
    if p.exists():
        for c in p.read_text(encoding="utf-8"):
            if not c.isspace() and c not in out:
                out.append(c)
    return out


def add_chars(path, chars):
    """字の一覧のファイルに，まだ無い字を足す．"""
    cur = read_charlist(path)
    new = cur + [c for c in chars if c not in cur]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("".join(new) + "\n", encoding="utf-8")
    return len(new) - len(cur)
