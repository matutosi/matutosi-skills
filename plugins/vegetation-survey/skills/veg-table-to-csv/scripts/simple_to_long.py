#!/usr/bin/env python3
"""簡易書式 (1 表 1 ファイルの txt) を縦持ちの TSV にする.

    python simple_to_long.py <作業ディレクトリ>

`<作業ディレクトリ>/data/*.txt` を読み，`<作業ディレクトリ>/all_long.tsv`
(table_id, layer, species, unit, value) を書く．書式は references/transcript-format.md の
「簡易書式」．層 (`[H]` など) ごとに同じ種名が再び出てよい．`@env` の行は layer=`env` で出る．
値は `.` (不在) だけ捨て，`?` (読めない)・`-` (欠) は残す．列数が合わない行があれば，ファイルと行を示して止まる．
"""

import csv
import glob
import os
import sys


def parse(path):
    """1 ファイルを (table_id, meta, rows) にする．rows は (layer, name, unit, value)."""
    tid = os.path.splitext(os.path.basename(path))[0]
    meta, cols, sec, rows = {}, [], "", []
    with open(path, encoding="utf-8") as f:
        for n, ln in enumerate(f, 1):
            ln = ln.rstrip("\r\n")
            if not ln.strip():
                continue
            if ln.startswith("# "):
                k, _, v = ln[2:].partition(":")
                meta[k.strip()] = v.strip()
                continue
            if ln.startswith("@cols"):
                cols = ln.split()[1:]
                continue
            if ln.startswith("["):
                sec = ln.strip("[] \t")
                continue
            p = ln.split()
            if ln.startswith("@env"):
                name, vals, layer = p[1].replace("_", " "), p[2:], "env"
            else:
                name, vals, layer = p[0].replace("_", " "), p[1:], sec
            if len(vals) != len(cols):
                raise ValueError(f"{tid} の {n} 行目: 値が {len(vals)} 個，列は {len(cols)} 個 ({ln[:40]})")
            for c, v in zip(cols, vals):
                if layer == "env" or v != ".":
                    rows.append((layer, name, c, v))
    return tid, meta, rows


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__)
        return 2
    root = argv[0]
    out = []
    for f in sorted(glob.glob(os.path.join(root, "data", "*.txt"))):
        try:
            tid, _, rows = parse(f)
        except ValueError as e:
            print(e)
            return 1
        out += [(tid,) + r for r in rows]
    with open(os.path.join(root, "all_long.tsv"), "w", encoding="utf-8", newline="") as g:
        w = csv.writer(g, delimiter="\t")
        w.writerow(["table_id", "layer", "species", "unit", "value"])
        w.writerows(out)
    print(len(out), "rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
