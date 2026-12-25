"""標徴種・区分種の枠の記録 (boxes.tsv) を，値の出方と表頭の群落区分に照らして検算する．

    python scripts/check_boxes.py <置き場>/transcripts            # すべての表
    python scripts/check_boxes.py <置き場>/transcripts/Tab.034    # 1 つの表

boxes.tsv は，body.tsv と同じフォルダに置く (書き方は references/diagnostic-species.md)．

    row     columns  line    note
    2-8     1-31     solid
    10-18   11-20    dashed
    10-18   32-46    dashed  2 か所目の枠
    20-23   -                枠の印字なし

row は body.tsv の見出しの次を 1 とした行の番号 (見出しの行 group も数え，# の行と空行は数えない)．
columns は地点の列の名前 (「3-8;12」のように書ける．枠の印字が無いことを確かめた行は「-」)．

見るもの (どれも読み違いの手がかりで，出たら画像に戻って確かめる)．

1. [列]    columns・row に書いた名前が表に無い
2. [未記録] 標徴種・区分種の見出しの下にあって，boxes.tsv に無い行 (群団・オーダー・クラスは，枠の無いことが多いので見ない)
3. [出方]  枠の中より外に多く出る種 (φ が --phi 未満．既定 0.1)．枠が全列のときは見ない
4. [ずれ]  枠を左か右へ 1 列動かすか，1 列伸び縮みさせると，その枠の種のほとんどで出方がよく合う (1 列の数え違いの疑い)
5. [隣]    枠のすぐ外の列にも，枠の中と同じくらい出る．隣り合う 2 つの枠の片側だけを拾ったか，端を取り違えた疑い
6. [単位]  枠の列に合う群落区分・下位群落区分が無い (帯の読み違いか，名前の無い単位)

終わりに件数を出す．0 件でも，枠が正しいことの証明にはならない．
"""
import argparse
import csv
import math
import os
import re
import sys

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

EMPTY = {'', '・', '.', '．', '·', '-', '—', '−'}
DIAG = re.compile(r'標徴|表徴|区分種|分区種|識別|Kenn|Trenn|[Cc]haracter|[Dd]ifferential')
HIGHER = re.compile(r'群団|オーダー|クラス|上級単位|Verb|Ordn|Klass|[Aa]lliance|[Oo]rder|[Cc]lass')
FIXED = {'kind', 'group_ja', 'group_de', 's_name', 'j_name', 'layer', 'note', 'status', 'life_form', 'repro_form'}
BAND = re.compile(r'群落区分|群集区分|亜群集|変群集|下位群落|下位単位')


def read(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        rows = [r for r in csv.reader(f, delimiter='\t', quoting=csv.QUOTE_NONE)
                if any(c.strip() for c in r) and not r[0].startswith('#')]
    head = rows[0]
    return head, [dict(zip(head, r + [''] * (len(head) - len(r)))) for r in rows[1:]]


def span(text, names):
    """「3-8;12」→ 位置の集合．無い名前があれば KeyError"""
    out = set()
    for part in filter(None, (p.strip() for p in re.split(r'[;；]', text))):
        if part in names:
            out.add(names.index(part))
            continue
        a, sep, b = part.partition('-')
        a, b = a.strip(), b.strip()
        if not sep or a not in names or b not in names or names.index(a) > names.index(b):
            raise KeyError(part)
        out |= set(range(names.index(a), names.index(b) + 1))
    return out


def phi(inside, outside, n1, n0):
    """枠の中の n1 列のうち inside 列，外の n0 列のうち outside 列に出る種の φ 係数 (列の数をそろえた値)"""
    if not n1 or not n0:
        return None
    p, q = inside / n1, outside / n0
    m = (p + q) / 2
    return 0.0 if m in (0, 1) else (p - q) / 2 / math.sqrt(m * (1 - m))


def fit(present, box, n):
    return phi(len(present & box), len(present - box), len(box), n - len(box))


def runs(box):
    """列の集合 → 続きのまとまり [(始め, 終わり)]"""
    out = []
    for c in sorted(box):
        if out and c == out[-1][1] + 1:
            out[-1][1] = c
        else:
            out.append([c, c])
    return out


def units(folder, plots):
    """表頭の帯 → {列の集合: 記号}．上の段と下の段を重ねた単位も作る"""
    path = os.path.join(folder, 'header.tsv')
    if not os.path.exists(path):
        return {}
    _, rows = read(path)
    out, keys = {}, [''] * len(plots)
    for r in rows:
        if not BAND.search(r.get('item_ja', '')) or '名' in r.get('item_ja', ''):
            continue
        for i, p in enumerate(plots):
            v = (r.get(p) or '').strip()
            if v and v not in EMPTY:
                keys[i] += '/' + v
        level = {}
        for i, k in enumerate(keys):
            if k:
                level.setdefault(k, set()).add(i)
        for k, s in level.items():
            out.setdefault(frozenset(s), k.strip('/'))
    return out


def check(folder, limit):
    name = os.path.basename(os.path.normpath(folder))
    head, body = read(os.path.join(folder, 'body.tsv'))
    plots = [h for h in head if h not in FIXED]
    n = len(plots)
    present = {i: {j for j, p in enumerate(plots) if (r.get(p) or '').strip() not in EMPTY}
               for i, r in enumerate(body, 1) if r['kind'] == 'sp'}
    label, last = {}, ''
    diag, on = set(), False
    for i, r in enumerate(body, 1):
        if r['kind'] == 'group':
            text = r.get('group_ja', '') + r.get('group_de', '')
            on = bool(DIAG.search(text)) and not HIGHER.search(text)
            continue
        last = r.get('j_name') or r.get('s_name') or last
        label[i] = last
        if on:
            diag.add(i)
    rownames = [str(i) for i in range(1, len(body) + 1)]
    band = units(folder, plots)
    msgs, boxes, seen = [], {}, set()
    for r in read(os.path.join(folder, 'boxes.tsv'))[1]:
        try:
            rows = {i + 1 for i in span(r['row'], rownames)}
            cols = set() if r['columns'].strip() in ('-', '—', '') else span(r['columns'], plots)
        except KeyError as e:
            msgs.append(f'[列] {r["row"]} 行 {r["columns"]}: 表に無い名前 {e}')
            continue
        rows = {i for i in rows if i in present}
        seen |= rows
        if cols:
            for i in rows:
                boxes.setdefault(i, set()).update(cols)
    miss = sorted(diag - seen)
    if miss:
        msgs.append('[未記録] ' + ';'.join(f'{a}-{b}' if a != b else str(a) for a, b in runs(miss)) + ' 行')
    groups = {}
    for i, cols in boxes.items():
        groups.setdefault(frozenset(cols), []).append(i)
    for cols, rows in sorted(groups.items(), key=lambda z: min(z[1])):
        rows.sort()
        text = ';'.join(plots[a] if a == b else f'{plots[a]}-{plots[b]}' for a, b in runs(cols))
        where = f'{rows[0]}-{rows[-1]} 行 ({len(rows)} 行) の枠 {text}'
        if band and cols not in band and len(cols) < n:
            parts = [s for s in band if s <= cols]
            if frozenset().union(*parts) != cols:
                msgs.append(f'[単位] {where}: 合う群落区分が無い')
        if len(cols) == n:
            continue
        base = {i: fit(present[i], cols, n) for i in rows}
        low = [i for i in rows if base[i] < limit and present[i]]
        for i in low:
            msgs.append(f'[出方] {i} 行 {label[i]}: 枠 {text} の中 {len(present[i] & cols)}/{len(cols)}，'
                        f'外 {len(present[i] - cols)}/{n - len(cols)} (φ {base[i]:.2f})')
        if len(runs(cols)) > 1:
            continue
        a, b = min(cols), max(cols)
        mean = sum(base.values()) / len(rows)
        best = None
        for x, y in ((a - 1, b - 1), (a + 1, b + 1), (a - 1, b), (a, b + 1), (a + 1, b), (a, b - 1)):
            if not 0 <= x <= y < n or y - x + 1 == n:
                continue
            alt = set(range(x, y + 1))
            got = [fit(present[i], alt, n) for i in rows]
            up = sum(g > base[i] for g, i in zip(got, rows))
            if len(rows) >= 3 and up >= 0.8 * len(rows) and sum(got) / len(rows) > mean + 0.1:
                if best is None or sum(got) > best[0]:
                    best = (sum(got), x, y)
        if best:
            msgs.append(f'[ずれ] {where}: {plots[best[1]]}-{plots[best[2]]} のほうが出方に合う')
        if len(rows) >= 2:
            inside = sum(len(present[i] & cols) for i in rows) / len(rows) / len(cols)
            for c in (a - 1, b + 1):
                if 0 <= c < n:
                    near = sum(c in present[i] for i in rows) / len(rows)
                    if inside > 0 and near >= 0.8 and near >= inside:
                        msgs.append(f'[隣] {where}: すぐ外の {plots[c]} 列にも {near:.0%} の種が出る')
    for m in msgs:
        print(f'{name} {m}')
    return len(msgs)


def main():
    ap = argparse.ArgumentParser(description='標徴種・区分種の枠の記録を検算する')
    ap.add_argument('path')
    ap.add_argument('--phi', type=float, default=0.1, help='これ未満を [出方] に出す (既定 0.1)')
    a = ap.parse_args()
    if os.path.exists(os.path.join(a.path, 'body.tsv')):
        folders = [a.path]
    else:
        folders = [os.path.join(a.path, d) for d in sorted(os.listdir(a.path))]
    folders = [f for f in folders if os.path.exists(os.path.join(f, 'boxes.tsv')) and os.path.exists(os.path.join(f, 'body.tsv'))]
    if not folders:
        sys.exit('boxes.tsv のある表が見つからない')
    total = sum(check(f, a.phi) for f in folders)
    print(f'枠の検算: {len(folders)} 表，手がかり {total} 件')


if __name__ == '__main__':
    main()
