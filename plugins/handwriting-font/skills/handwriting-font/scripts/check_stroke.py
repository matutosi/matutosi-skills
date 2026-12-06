"""線の太さを段ごと・種類ごとに点検する (書いた日やペンが違う段で太さがずれていないかを報告)．
python -I check_stroke.py [--tol 0.15] [--chars-tol 0.35] [--min 8] [--all]
- 太さは 2 x 面積 / 輪郭の長さ (px．fill_fallback.py・ml_generate.py と同じ測り方)．かな・漢字・英数の種類ごとに，
  全体の中央値と各段の中央値を比べる．--tol (既定 15%) を超えてずれた段に「ずれ」を付ける．
- 対象は書いた段・異体の段 (alt*)・AI の異体 (alt_ml)・代わりの字 (fallback)．部品の段 (parts*) と評価で固定した字は除く．
- 段の字数が --min 未満の種類は比べない．--chars-tol (既定 35%) を超えて太い・細い字は，書き直しの候補として一覧にする (--all で全部)．
- 太さがずれた段は，書き直すか (ペンを合わせる)，trace_font.py の `--no-normalize` ではなく fill_fallback.py のように太さを合わせる．
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as K  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")


def stroke(ink):
    """線の太さ (2 x 面積 / 輪郭の長さ)．ink: 1=墨"""
    cnts, _ = cv2.findContours(ink.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    per = sum(cv2.arcLength(c, True) for c in cnts)
    return 2 * float(ink.sum()) / per if per else 0.0


def klass(ch):
    o = ord(ch)
    if 0x3041 <= o <= 0x30FF or ch == "ー":
        return "かな"
    if 0x4E00 <= o <= 0x9FFF:
        return "漢字"
    if 0x21 <= o <= 0x7E:
        return "英数"
    return None


def stages():
    out = list(K.written_stages())
    out += sorted(d.name for d in K.CELLS.glob("alt*") if d.is_dir() and d.name not in out)
    if (K.CELLS / "fallback").is_dir():
        out.append("fallback")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tol", type=float, default=0.15, help="段の中央値が全体の中央値からずれてよい割合")
    ap.add_argument("--chars-tol", type=float, default=0.35, help="字ごとに外れとする割合")
    ap.add_argument("--min", type=int, default=8, help="比べる最小の字数 (段・種類ごと)")
    ap.add_argument("--all", action="store_true", help="外れた字をすべて出す")
    a = ap.parse_args()

    data = {}   # (段, 種類) → [(字, 太さ)]
    for st in stages():
        for p in sorted((K.CELLS / st).glob("U+*.bmp")):
            ch = chr(int(p.stem[2:], 16))
            k = klass(ch)
            if not k:
                continue
            w = stroke(K.read_bmp(p))
            if w > 0:
                data.setdefault((st, k), []).append((ch, w))
    if not data:
        raise SystemExit("測れる字が無い (out/cells/ に書いた段が無い)")

    # 種類ごとの基準 = 書いた段 (異体・代わりは除く) の中央値．書いた段が無ければ全部
    base = {}
    written = set(K.written_stages())
    for k in ("かな", "漢字", "英数"):
        ws = [w for (st, kk), v in data.items() if kk == k and st in written for _, w in v]
        if not ws:
            ws = [w for (st, kk), v in data.items() if kk == k for _, w in v]
        if ws:
            base[k] = float(np.median(ws))

    print("太さ (px) = 2 x 面積 / 輪郭の長さ．基準は書いた段の中央値: " + "・".join(f"{k} {v:.1f}" for k, v in base.items()))
    print(f"\n{'段':<10}{'種類':<6}{'字数':>5}{'中央値':>8}{'基準比':>8}")
    bad = []
    for (st, k), v in sorted(data.items()):
        if len(v) < a.min or k not in base:
            continue
        m = float(np.median([w for _, w in v]))
        r = m / base[k]
        flag = ""
        if abs(r - 1) > a.tol:
            flag = "  ずれ"
            bad.append((st, k, r))
        print(f"{st:<10}{k:<6}{len(v):>5}{m:>8.1f}{r * 100:>7.0f}%{flag}")

    odd = []
    for (st, k), v in data.items():
        if k not in base or st not in written:
            continue
        for ch, w in v:
            r = w / base[k]
            if abs(r - 1) > a.chars_tol:
                odd.append((r, st, ch))
    odd.sort(key=lambda t: -abs(t[0] - 1))
    print()
    if bad:
        print("太さがずれた段: " + "、".join(f"{st} の{k} ({r * 100:.0f}%)" for st, k, r in bad))
    else:
        print(f"段ごとの太さのずれは {a.tol * 100:.0f}% 以内．")
    if odd:
        shown = odd if a.all else odd[:30]
        print(f"基準から {a.chars_tol * 100:.0f}% を超えて外れた字 {len(odd)} 字 (書いた段のみ．書き直しの候補):")
        print("  " + "  ".join(f"{ch}({st} {r * 100:.0f}%)" for r, st, ch in shown))
        if len(odd) > len(shown):
            print(f"  … 残り {len(odd) - len(shown)} 字 (--all で全部)")
    else:
        print("太さの極端に外れた字はありません．")


if __name__ == "__main__":
    main()
