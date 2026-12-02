"""手で書く字を選んで，追加の段の字の一覧を作る (make_template.py --stage で表にする)．
python -I plan_write.py --stage extra1 [--max-strokes 6] [--to-write] [--freq] [--top 0] [--targets <字の一覧>]

選ぶ字 (フォントにまだ無い漢字だけ．書いた字・固定した字・組み立てた字・data/skip.txt の字は除く):
- --max-strokes N : 総画数が N 以下の字．画数の少ない字は部品から組み立てるより書くほうが速く，形もよい
                    (data/ext/Unihan_IRGSources.txt が要る)
- --to-write      : 評価で使えないとした字 (data/to_write.txt)．組み直してもうまくいかない字は書く
- --freq          : 残りの字すべてを，新聞での使用頻度の高い順に足す (data/ext/kanjidic2.xml が要る)．
                    --top で先頭の字数を絞る．並びも頻度順にするので，前のページほどよく使う字になる
対象の字は，既定で data/ の段の字の一覧 (stage1.txt・stage2.txt・追加の段) の漢字．
出力: data/<stage>.txt．書かない字は data/skip.txt に入れておくと，以後どの選び方でも除く．
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as K  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")


def strokes():
    p = K.DATA / "ext" / "Unihan_IRGSources.txt"
    if not p.exists():
        raise SystemExit(f"{p} が無い．先に fetch_data.py --strokes を回す")
    out = {}
    for ln in p.read_text(encoding="utf-8").splitlines():
        m = re.match(r"U\+([0-9A-F]+)\tkTotalStrokes\t(\d+)", ln)
        if m:
            out[chr(int(m.group(1), 16))] = int(m.group(2))
    return out


def freq():
    p = K.DATA / "ext" / "kanjidic2.xml"
    if not p.exists():
        raise SystemExit(f"{p} が無い．先に fetch_data.py --freq を回す")
    out = {}
    for m in re.finditer(r"<literal>(.)</literal>.*?</character>", p.read_text(encoding="utf-8"), re.S):
        f = re.search(r"<freq>(\d+)</freq>", m.group(0))
        if f:
            out[m.group(1)] = int(f.group(1))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, help="追加の段の名前 (例: extra1)")
    ap.add_argument("--max-strokes", type=int)
    ap.add_argument("--to-write", action="store_true")
    ap.add_argument("--freq", action="store_true")
    ap.add_argument("--top", type=int, default=0)
    ap.add_argument("--targets")
    a = ap.parse_args()
    have = K.written_chars() | K.chars_in("approved") | K.chars_in("composed") | K.read_charset(K.DATA / "skip.txt")
    if a.targets:
        pool = K.read_charlist(a.targets)
    else:
        pool = []
        for s in K.written_stages():
            pool += [c for c in K.read_charlist(K.DATA / f"{s}.txt") if c not in pool]
    pool = [c for c in pool if ord(c) >= 0x4E00 and c not in have]
    pick = []
    if a.to_write:
        tw = K.read_charlist(K.DATA / "to_write.txt")
        pick += [c for c in tw if c not in have and c not in pick]
        print(f"評価で使えないとした字: {sum(c not in have for c in tw)} 字")
    if a.max_strokes:
        sk = strokes()
        low = sorted((c for c in pool if 0 < sk.get(c, 99) <= a.max_strokes and c not in pick),
                     key=lambda c: (sk[c], ord(c)))
        pick += low
        print(f"{a.max_strokes} 画以下: {len(low)} 字")
    if a.freq:
        fq = freq()
        rest = sorted((c for c in pool if c not in pick), key=lambda c: (fq.get(c, 9999), ord(c)))
        if a.top:
            rest = rest[:a.top]
        ranked = [c for c in rest if c in fq]
        for lim in (500, 1000, 1500, 2000):
            print(f"  新聞の上位 {lim} 位まで: {sum(fq[c] <= lim for c in ranked)} 字")
        pick += rest
    if not pick:
        raise SystemExit("選ぶ字が無い (--max-strokes・--to-write・--freq のどれかを付ける)")
    out = K.DATA / f"{a.stage}.txt"
    out.write_text("\n".join(pick) + "\n", encoding="utf-8")
    print(f"{len(pick)} 字 → {out}．次: make_template.py --stage {a.stage}")
    print("先頭:", "".join(pick[:60]))


if __name__ == "__main__":
    main()
