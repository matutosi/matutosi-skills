"""文字表を作る．段 1 = かな・英数記号・(資料に出る) 漢字，段 2 = 残りの常用漢字．
python -I chars.py [--freq-text 資料 ...] [--extra-chars 文字列] [--no-kana] [--no-alnum] [--no-symbols] [--no-stage2]
  --freq-text  : 作りたいフォントで使う文章の資料 (UTF-8 のテキストか .md のファイル，またはそれを入れたフォルダ．複数可)．
                 そこに出る常用漢字を，多い順に段 1 へ入れる．資料に出ない漢字は段 2 になる．
  --extra-chars: 資料に無くても必ず段 1 へ入れたい文字 (常用漢字以外の字・記号もここで足せる)．
  --no-kana / --no-alnum / --no-symbols: ひらがな・カタカナ / 英数字 / 記号を段 1 から外す．
  --no-stage2  : 段 2 (残りの常用漢字) を作らない．資料に出る漢字だけを書く．
作業フォルダ (cwd) の data/ に stage1.txt, stage2.txt (1 行 1 文字)，chars_report.txt を書く．
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).resolve().parent.parent
ROOT = Path.cwd()

ap = argparse.ArgumentParser()
ap.add_argument("--freq-text", nargs="*", default=[])
ap.add_argument("--extra-chars", default="")
ap.add_argument("--no-kana", action="store_true")
ap.add_argument("--no-alnum", action="store_true")
ap.add_argument("--no-symbols", action="store_true")
ap.add_argument("--no-stage2", action="store_true")
a = ap.parse_args()

joyo = [ln for ln in (HERE / "data" / "joyo.txt").read_text(encoding="utf-8").split("\n") if ln]  # 常用漢字 2,140 字 (Unihan の kJoyoKanji)
joyo_set = set(joyo)

hira = [] if a.no_kana else [chr(c) for c in range(0x3041, 0x3094)]  # ぁ-ゔ
kata = [] if a.no_kana else [chr(c) for c in range(0x30A1, 0x30F5)] + ["ー"]
alnum = [] if a.no_alnum else list("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")
syms = [] if a.no_symbols else list(dict.fromkeys("，．、。・「」『』()（）[]［］？?！!：:；;〜～…―-/%＋+=×÷※★○◎△□→←↑↓＊*＃#＆&@＜＞<>"))

files = []
for p in map(Path, a.freq_text):
    if p.is_dir():
        files += sorted(f for f in p.rglob("*") if f.suffix.lower() in (".txt", ".md", ".csv"))
    else:
        files.append(p)
cnt = Counter()
for f in files:
    cnt.update(ch for ch in f.read_text(encoding="utf-8", errors="ignore") if ch in joyo_set)
stage1_k = [ch for ch, _ in cnt.most_common()]
base = set(hira + kata + alnum + syms + stage1_k)
extra = [ch for ch in dict.fromkeys(a.extra_chars) if ch.strip() and ch not in base]
stage1_k += [ch for ch in extra if ch in joyo_set]
stage1_other = [ch for ch in extra if ch not in joyo_set]
stage2_k = [] if a.no_stage2 else [ch for ch in joyo if ch not in set(stage1_k)]

(ROOT / "data").mkdir(exist_ok=True)
s1 = hira + kata + alnum + syms + stage1_other + stage1_k
if not s1:
    raise SystemExit("書く文字が 1 字も無い．--freq-text か --extra-chars を指定するか，--no-* を外す")
(ROOT / "data" / "stage1.txt").write_text("\n".join(s1) + "\n", encoding="utf-8")
(ROOT / "data" / "stage2.txt").write_text("\n".join(stage2_k) + ("\n" if stage2_k else ""), encoding="utf-8")
rep = (f"資料 {len(files)} ファイル．資料に出た常用漢字 {len(cnt)} 種\n"
       f"ひらがな・カタカナ {len(hira) + len(kata)}・英数 {len(alnum)}・記号 {len(syms)}・追加 {len(stage1_other)}\n"
       f"段1: 漢字 {len(stage1_k)} 字 (合計 {len(s1)} 字，{-(-len(s1) // 120)} ページ)\n"
       f"段2: 漢字 {len(stage2_k)} 字 ({-(-len(stage2_k) // 120)} ページ)\n"
       f"頻度上位: {''.join(ch for ch, _ in cnt.most_common(60))}\n")
(ROOT / "data" / "chars_report.txt").write_text(rep, encoding="utf-8")
print(rep)
