"""異体 (同じ字のもう 1 つの書き方) を書く字を選び，異体の段の字の一覧を作る (make_template.py --stage で表にする)．

python -I plan_variants.py --freq-text <資料のファイルかフォルダ> [...] [--top 60] [--copies 2] [--no-kana] [--no-kanji]

- 資料 (フォントで書く予定の文面) に多く出る字ほど，同じ形が並んで手書きらしさが消える．よく出る字から --top 字を選ぶ．
- 選ぶのはかなと漢字で，すでに書いた字 (異体の元になる 1 つ目) があるものだけ．小さいかな・長音・記号は選ばない．
- 出力: data/alt1.txt … data/alt<copies>.txt (同じ字の並び)．段ごとに 1 回ずつ書く (同じ字を 2 回書くなら --copies 2)．
- 異体の段 (alt1・alt2 …) は書いた字の段に数えない (フォントの 1 つ目の形を上書きしない)．
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as K  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
SMALL = set("ぁぃぅぇぉっゃゅょゎゕゖァィゥェォッャュョヮヵヶー")


def kind(ch):
    cp = ord(ch)
    if ch in SMALL:
        return None
    if 0x3041 <= cp <= 0x3096 or 0x30A1 <= cp <= 0x30FA:
        return "kana"
    if 0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF or 0xF900 <= cp <= 0xFAFF:
        return "kanji"
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--freq-text", nargs="+", required=True, help="資料のファイルかフォルダ (.txt・.md など．フォルダは中のテキストを全部)")
    ap.add_argument("--top", type=int, default=60, help="選ぶ字数 (既定 60．1 ページ 120 字なので 2 回書いても 1 ページ)")
    ap.add_argument("--copies", type=int, default=2, help="1 字あたり何通り書き足すか (段の数．既定 2)")
    ap.add_argument("--no-kana", action="store_true")
    ap.add_argument("--no-kanji", action="store_true")
    a = ap.parse_args()
    files = []
    for t in a.freq_text:
        p = Path(t)
        files += sorted(f for f in p.rglob("*") if f.is_file() and f.suffix.lower() in (".txt", ".md", ".csv", ".tsv")) if p.is_dir() else [p]
    cnt = Counter()
    for f in files:
        cnt.update(f.read_text(encoding="utf-8", errors="ignore"))
    written = K.written_chars()
    allow = {k for k, off in (("kana", a.no_kana), ("kanji", a.no_kanji)) if not off}
    pick = [c for c, _ in cnt.most_common() if kind(c) in allow and c in written][:a.top]
    if not pick:
        raise SystemExit("選べる字が無い (資料にかな・漢字が無いか，書いた字がまだ無い)")
    total = sum(n for c, n in cnt.items() if kind(c))
    cover = sum(cnt[c] for c in pick) / total if total else 0
    for i in range(1, a.copies + 1):
        (K.DATA / f"alt{i}.txt").write_text("\n".join(pick) + "\n", encoding="utf-8")
    print(f"資料 {len(files)} ファイル．よく出る {len(pick)} 字を選んだ (資料のかな・漢字の {cover:.0%} がこの字): {''.join(pick)}")
    print(f"data/alt1.txt … alt{a.copies}.txt に書いた．テンプレートは make_template.py --stage alt1 (… alt{a.copies})")


if __name__ == "__main__":
    main()
