"""字ごとの状態を 1 か所で見る．
python -I status.py --summary              状態ごとの字数
python -I status.py --chars "字…"          字ごとの状態
python -I status.py --list <状態>          その状態の字を並べる (状態の名前は --summary の見出し)

フォントに入る形 (強い順．trace_font.py の重ね方と同じ):
  書いた字      out/cells/<書いた段>/ (後の段が優先)
  固定          out/cells/approved/ (評価で使えるとした組み立ての字)
  未評価        out/cells/composed/ (組み立てたが評価していない字)
  代わり        out/cells/fallback/ (fill_fallback.py が代わりのフォントから手書きの寸法で作った字)
  無し          フォントに入らない
印 (重なってもよい):
  外した        data/compose_skip.txt (評価で使えないとした．以後組み立てない)
  書く候補      data/to_write.txt のうち，まだ書いていない字
  不要          data/skip.txt (書かないと決めた字)
  未記入        テンプレートに載せたが書いていない字 (data/layout.json の段)
  大きさの外れ  out/size_outliers.tsv (trace_font.py が大きさ・位置を中央値へ半分寄せた字)
  AI 候補       out/cells/ml/ (ml_generate.py が作った候補．評価で ◯ にすると固定になる)
  要確認        out/size_outliers.tsv のうち，極端に外れて動かさなかった字 (切り出しの不具合を疑う)
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as K  # noqa: E402

SOURCES = ("書いた字", "固定", "未評価", "代わり", "無し")
FLAGS = ("外した", "書く候補", "不要", "未記入", "大きさの外れ", "要確認", "AI 候補")


def collect():
    """{字: {"形": 状態, "段": 書いた段, "印": set()}}"""
    lay = K.layout()
    stages = K.written_stages()
    written = {}
    for s in stages:   # 後の段が先の段を上書き
        for c in K.chars_in(s):
            written[c] = s
    approved, composed = K.chars_in("approved"), K.chars_in("composed")
    skip_c = K.read_charset(K.DATA / "compose_skip.txt")
    to_write = K.read_charset(K.DATA / "to_write.txt")
    not_needed = K.read_charset(K.DATA / "skip.txt")
    on_template = {cell["ch"] for s in stages for page in lay[s]["pages"] for cell in page["cells"]}
    outlier, check = set(), set()
    rep = K.CELLS.parent / "size_outliers.tsv"
    if rep.exists():
        for ln in rep.read_text(encoding="utf-8").splitlines()[1:]:
            f = ln.split("\t")
            if len(f) >= 3 and f[0]:
                (check if f[2].startswith("要確認") else outlier).add(f[0])
    ml = K.chars_in("ml")
    fallback = K.chars_in("fallback")
    allc = set(written) | ml | approved | composed | fallback | skip_c | to_write | not_needed | on_template
    out = {}
    for c in allc:
        if c in written:
            src = "書いた字"
        elif c in approved:
            src = "固定"
        elif c in composed:
            src = "未評価"
        elif c in fallback:
            src = "代わり"
        else:
            src = "無し"
        flags = set()
        if c in skip_c:
            flags.add("外した")
        if c in to_write and c not in written:
            flags.add("書く候補")
        if c in not_needed:
            flags.add("不要")
        if c in on_template and c not in written:
            flags.add("未記入")
        if c in outlier:
            flags.add("大きさの外れ")
        if c in check:
            flags.add("要確認")
        if c in ml and c not in written and c not in approved:
            flags.add("AI 候補")
        out[c] = {"形": src, "段": written.get(c, ""), "印": flags}
    return out


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--summary", action="store_true")
    g.add_argument("--chars")
    g.add_argument("--list", choices=SOURCES + FLAGS)
    a = ap.parse_args()
    st = collect()
    if a.summary:
        n = {k: sum(1 for v in st.values() if v["形"] == k) for k in SOURCES}
        print(f"フォントに入る字 {n['書いた字'] + n['固定'] + n['未評価'] + n['代わり']} "
              f"(書いた字 {n['書いた字']}・固定 {n['固定']}・未評価 {n['未評価']}・代わり {n['代わり']})．無し {n['無し']}")
        f = {k: sum(1 for v in st.values() if k in v["印"]) for k in FLAGS}
        print("印: " + "・".join(f"{k} {f[k]}" for k in FLAGS))
        per = {}
        for v in st.values():
            if v["段"]:
                per[v["段"]] = per.get(v["段"], 0) + 1
        if per:
            print("書いた字の段 (使われている字数): " + "・".join(f"{s} {per[s]}" for s in K.written_stages() if s in per))
    elif a.chars:
        for c in a.chars:
            if c.isspace():
                continue
            v = st.get(c)
            if v is None:
                print(f"{c}\t無し\t(どの一覧にも無い)")
                continue
            src = v["形"] + (f" ({v['段']})" if v["段"] else "")
            print(f"{c}\t{src}\t{'・'.join(sorted(v['印']))}")
    else:
        key = "形" if a.list in SOURCES else "印"
        chars = sorted(c for c, v in st.items() if (v[key] == a.list if key == "形" else a.list in v[key]))
        print(f"{a.list} {len(chars)} 字")
        print("".join(chars))


if __name__ == "__main__":
    main()
