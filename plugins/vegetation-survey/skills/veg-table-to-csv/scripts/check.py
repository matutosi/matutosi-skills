"""読み取った 2 つの CSV (sites.csv・composition.csv) を検算する．

    python scripts/check.py <置き場>          # <置き場>/sites.csv と composition.csv を見る

見るもの (どれも「読み違いの手がかり」で，出たら**画像に戻って確かめる**)．

1. 列がそろっているか
2. 値の形: 被度 (`5 4 3 2 1 + r`)・群度 (`1`〜`5`)・常在度 (`I`〜`V`)・階層・和名
3. 同じ (表・地点・学名・和名・階層) の重複
4. composition の地点が sites にあるか．本体の外 (1 回出現・注記) の地点が表頭にあるか
   (表頭に無い番号は，誤植とは限らず，表の右端の切れを疑う)
5. **地点ごとの種数と，表頭の「出現種数」(Artenzahl) が合うか** (いちばん効く検算)．
   種は学名 (無ければ和名) で数え，階層が違っても 1 種と数える．1 回出現の種も含める．
   出現種数が 2 行 (維管束とコケなど) に分かれる表は，2 行の合計と比べる．
   出現種数の項目名に「ohne Moos」「蘚苔類を除く」とある表は，蘚苔類・地衣類の行 (群の見出しが蘚苔・コケ・地衣か，
   階層 M) を数えない (`--no-moss` で全部の表に当てる)．書き添えの無い表で，合わなかった地点が蘚苔類を除くと
   すべて合うときは `[数え方]` に `--no-moss` を勧める行を出す (別の数え方にも「蘚苔類を除く」を並べる)．
   常在度の列は地点ではないので比べない．
   合わないときは，別の数え方 (種 × 階層，本体だけ，見出し × 種 × 和名) の数も並べる．
   `--list 表:地点` で，その地点で数えた種の一覧を出せる．
   どれかと合えば読みではなく数え方の違い，どれとも合わなければ読み落としか行のずれを疑う．
   合う数え方は各行の末尾に「本体だけと合う」のように書く．本体だけで合う地点のある表は
   `[数え方]` の行に「本体 + 1 回出現で合う地点・本体だけで合う地点・どちらとも合わない地点」を並べる．
   「以下略」(u. a.) で種の一部を載せていない表は，種数が合わなくて当たり前なので問題に数えず `[以下略]` の行に出す
   (`--abridged Tab.15,Tab.2` で指定．sites.csv の値・備考に「以下略」とある表は指定しなくても同じ)
   選抜した種だけを載せる表 (選抜表) も同じ扱いで，不一致は `[選抜表]` の行に記録だけする
   (`--partial Table.3` で指定．meta.tsv に `partial yes` と書いた表 (sites.csv の項目「選抜表」) は指定しなくても同じ)
6. 1 回出現の種が，本体の同じ地点に同じ種として出ていないか

終わりに件数を表示する．問題が 0 件でも，読み違いが無いことの証明にはならない
(正しい形になる読み違い，たとえば `+` と `1` の取り違えは形では見つからない)．
"""
import argparse
import csv
import os
import re
import sys
from collections import defaultdict

SITE_COLS = ['file', 'region', 'table', 'plot', 'item_ja', 'item_de', 'value', 'unit',
             'value_raw', 'source', 'status', 'note']
COMP_COLS = ['file', 'region', 'table', 'plot', 'group_ja', 'group_de', 's_name', 'j_name',
             'layer', 'cover', 'sociability', 'constancy', 'value_raw', 'source',
             'status', 'note']

COVER = re.compile(r'^(?:O|v|[54321+r](?:-[54321+r])?)$')       # 範囲 (+-3)・出現の印 O・極めて微小 v (X16) も認める
SOC = re.compile(r'^[1-5](?:-[1-5])?$')
CONST = re.compile(r'^(?:V|IV|III|II|I|\+|r|\d+)$')    # 数字は出現地点数
LAYER = re.compile(r'^(?:(?:[TBSKH][12]?|M|L)(?:;(?:[TBSKH][12]?|M|L))*)$')   # L はツル植物 (X15)
JNAME = re.compile(r'^[゠-ヿー・一-鿿\dA-Za-z .()（）の？?]+$')
COUNT_JA = ('出現種数', '種数')
COUNT_DE = ('artenzahl',)
NO_MOSS = re.compile(r'ohne\s*moos|ohne\s*bryo|蘚苔[類]?を除|コケ[類植物]*を除', re.I)   # 出現種数が蘚苔類を数えない表
MOSS = re.compile(r'蘚|苔|コケ|地衣|moos|bryo|flecht|lichen|musci|hepat', re.I)
MOSS_NOTE = re.compile(r'蘚苔|地衣|moose|flechten', re.I)    # note は「コケシノブ」などに当たらないよう語を絞る


ABRIDGED = '以下略'


def tkey(t):
    """表の名前の比べ方．`Tab.15`・`Tab.015`・`15` を同じとみる"""
    t = t.strip()
    if t.isdigit():
        t = 'Tab.' + t
    return re.sub(r'\d+', lambda m: str(int(m.group())), t).lower()


def is_moss(r):
    """蘚苔類・地衣類の行か (群の見出し・階層 M・1 回出現の note「蘚苔・地衣類の段落」で見る)"""
    g = (r.get('group_ja', '') + ' ' + r.get('group_de', ''))
    return (bool(MOSS.search(g)) or r.get('layer', '').strip() == 'M'
            or bool(MOSS_NOTE.search(r.get('note', ''))))


def spkey(r):
    """種を数える鍵．学名を小文字にし，`subsp.`・`ssp.` や `v.`・`var.` の書き分け，空白の違いを同一視する"""
    s = r['s_name'].strip().lower()
    if not s:
        return r['j_name'].strip().replace('　', '')
    s = re.sub(r'\bsubsp\.', 'ssp.', s)
    s = re.sub(r'\bv\.', 'var.', s)
    return re.sub(r'\s+', '', s)


def read(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def clues(comp, diffs):
    """種数のずれの原因の手がかり．問題の件数には数えない"""
    out = []
    order = defaultdict(list)                         # 1 回出現の段落に地点が出てくる順
    for r in comp:
        if r.get('source') == 'once' and r['plot'].isdigit():
            if not order[r['table']] or order[r['table']][-1] != r['plot']:
                order[r['table']].append(r['plot'])
    for table, plots in order.items():
        twice = sorted({p for p in plots if plots.count(p) > 1}, key=int)
        if len(twice) <= 3:                           # 多ければ，維管束とコケで段落が 2 周している
            out += [f'{table}: in {p} が 1 回出現の段落の 2 か所にある．見出しの誤りを疑う' for p in twice]
    for table, d in diffs.items():
        big = sorted(p for p, (got, want) in d.items() if abs(got - want) >= 3)
        for i, a in enumerate(big):
            for b in big[i + 1:]:
                (ga, wa), (gb, wb) = d[a], d[b]
                if abs(ga - wb) <= 2 and abs(gb - wa) <= 2:
                    out.append(f'{table}: 地点 {a} と {b} の印字の種数を入れ替えると合う')
                elif b == a + 1 and (ga - wa) * (gb - wb) < 0 and abs(ga - wa + gb - wb) <= 1:
                    out.append(f'{table}: 地点 {a} ({ga - wa:+d}) と {b} ({gb - wb:+d}) は差が打ち消し合う．'
                               'in N: の見出しの欠けを疑う')
    return out


def heading_shifts(body, once, want, max_len=15):
    """1 回出現の見出しのずれ (規則 X35) を種数で試す．続いた地点 s〜e の 1 回出現の段落を d (±1) 地点ずらすと，
    関わる地点 (s〜e と s+d〜e+d) の種数がすべて印字と合い，今より合う地点が 2 つ以上増える組を返す．
    body・once: 地点 (int) → 種の集合．want: 地点 → 印字の種数．戻り: [(s, e, d, 合う地点)]"""
    plots = sorted(once)
    if not plots:
        return []

    def n_ok(q, src):
        return len(body.get(q, set()) | src.get(q, set())) == want[q]

    out = []
    lo, hi = plots[0], plots[-1]
    for d in (-1, 1):
        for s in range(lo, hi + 1):
            for e in range(s, min(hi, s + max_len - 1) + 1):
                if s not in once or e not in once:
                    continue
                moved = {q: v for q, v in once.items() if not s <= q <= e}
                for q in range(s, e + 1):
                    if q in once:
                        moved.setdefault(q + d, set())
                        moved[q + d] = moved[q + d] | once[q]
                touched = set(range(s, e + 1)) | set(range(s + d, e + d + 1))
                if any(q not in want and moved.get(q) for q in touched):   # 表に無い地点に種が残る
                    continue
                checked = [q for q in touched if q in want]
                if not checked or not all(n_ok(q, moved) for q in checked):
                    continue
                gain = sum(1 for q in checked if not n_ok(q, once))
                if gain >= 2:
                    out.append((s, e, d, sorted(checked), gain))
    best = {}
    for s, e, d, ok, gain in out:                     # 同じ向きでは，合う地点の最も多い (同数なら短い) 組だけ
        k = d
        if k not in best or (gain, -(e - s)) > (best[k][4], -(best[k][1] - best[k][0])):
            best[k] = (s, e, d, ok, gain)
    return [v[:4] for v in best.values()]


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('dir')
    ap.add_argument('--list', metavar='表:地点',
                    help='その地点で数えた種の一覧を出して終わる (例: Tab.12:5)．出現種数が合わないときに使う')
    ap.add_argument('--no-moss', action='store_true',
                    help='どの表でも蘚苔類・地衣類の行を種数から外す (既定では，出現種数の項目名に'
                         '「ohne Moos」「蘚苔類を除く」とある表だけ外す)')
    ap.add_argument('--abridged', metavar='表,表',
                    help='「以下略」(u. a.) で種の一部を載せていない表 (例: Tab.15,Tab.2)．種数の不一致を問題に数えず'
                         '[以下略] として出す．sites.csv に「以下略」とある表は指定しなくても同じに扱う')
    ap.add_argument('--no-abridged-auto', action='store_true',
                    help='sites.csv の「以下略」から以下略の表を自動で決めない (--abridged だけ使う)')
    ap.add_argument('--partial', metavar='表,表',
                    help='一部の種だけを載せた選抜表 (例: Table.3)．出現種数の不一致を問題に数えず [選抜表] として記録だけする．'
                         'meta.tsv の `partial yes` (sites.csv の「選抜表」) の表は指定しなくても同じ')
    a = ap.parse_args(argv)
    sites = read(os.path.join(a.dir, 'sites.csv'))
    comp = read(os.path.join(a.dir, 'composition.csv'))
    probs = []

    if a.list:
        table, plot = a.list.rsplit(':', 1)
        rows = [r for r in comp if r['table'] == table and r['plot'] == plot]
        for i, r in enumerate(sorted(rows, key=lambda r: (r['source'], r['s_name'].lower())), 1):
            print(f"{i:3d} {r['source']:4s} {r['layer']:5s} {r['s_name']} {r['j_name']} "
                  f"{r['value_raw']}  [{r['group_ja']}]")
        return 0

    def bad(kind, msg):
        probs.append((kind, msg))

    # 1. 列
    for name, rows, cols in (('sites', sites, SITE_COLS), ('composition', comp, COMP_COLS)):
        if rows:
            miss = [c for c in cols if c not in rows[0]]
            if miss:
                bad('列', f'{name}.csv に列が無い: {miss}')

    # 2. 値の形
    for i, r in enumerate(comp, 2):
        where = f"composition {i} 行 ({r.get('table')} 地点 {r.get('plot')} {r.get('s_name') or r.get('j_name')})"
        cv, sc, ct, ly = (r.get(k, '').strip() for k in ('cover', 'sociability', 'constancy', 'layer'))
        if not cv and not ct:
            bad('値', f'{where}: 被度も常在度も空 (非出現の行は書かない)')
        if cv and not COVER.match(cv):
            bad('値', f'{where}: 被度 {cv!r} が 5 4 3 2 1 + r でない')
        if sc and not SOC.match(sc):
            bad('値', f'{where}: 群度 {sc!r} が 1〜5 でない')
        if ct and not CONST.match(ct):
            bad('値', f'{where}: 常在度 {ct!r} が I〜V・+・r・数字でない')
        if ly and not LAYER.match(ly):
            bad('値', f'{where}: 階層 {ly!r} の形が違う (T1 T2 B1 B2 S K H M．複数は ;)')
        jn = r.get('j_name', '').strip()
        if jn and not JNAME.match(jn):
            bad('値', f'{where}: 和名 {jn!r} にカタカナ・漢字以外の字がある')
        if not r.get('s_name', '').strip() and not jn:
            bad('値', f'{where}: 学名も和名も空')
        if r.get('source') not in ('body', 'once'):
            bad('値', f"{where}: source {r.get('source')!r} は body か once")

    # 3. 重複
    seen = defaultdict(int)
    for r in comp:
        seen[(r['table'], r['plot'], r['s_name'].strip(), r['j_name'].strip(), r['layer'].strip())] += 1
    for k, n in seen.items():
        if n > 1:
            bad('重複', f'{k} が {n} 行')

    # 4. 地点
    plots = {(r['table'], r['plot']) for r in sites if r.get('plot', '').strip()}
    for k in sorted({(r['table'], r['plot']) for r in comp}):
        if k not in plots:
            bad('地点', f'composition の {k} が sites.csv に無い')
    head = defaultdict(set)
    for r in sites:
        if r.get('source') == 'header' and r.get('plot', '').strip():
            head[r['table']].add(r['plot'])
    outside = {(r['table'], r['plot']) for r in comp + sites
               if r['table'] in head and r['plot'].isdigit() and r['plot'] not in head[r['table']]}
    for t, p in sorted(outside):
        bad('地点', f'{t} の地点 {p} は表頭に無い．誤植と決めず，表の右端が切れていないかを確かめる')

    # 5. 出現種数
    no_moss = {r['table'] for r in sites
               if (any(w in r.get('item_ja', '') for w in COUNT_JA) or 'artenzahl' in r.get('item_de', '').lower())
               and NO_MOSS.search(r.get('item_ja', '') + ' ' + r.get('item_de', ''))}
    if a.no_moss:
        no_moss |= {r['table'] for r in comp}
    n_moss = 0
    counted = defaultdict(set)          # 種 (本体 + 1 回出現)
    by_layer = defaultdict(set)         # 種 × 階層
    body_only = defaultdict(set)        # 種 (本体だけ)
    once_only = defaultdict(set)        # 種 (1 回出現だけ)
    by_row = defaultdict(set)           # 見出し × 学名 × 和名 (同じ種が 2 つの見出しに載ると 2)
    no_moss_sp = defaultdict(set)       # 種 (蘚苔類・地衣類を除く)．項目名に書き添えの無い表の手がかり (四国 Tab.148)
    const_cols = set()
    for r in comp:
        key = (r['table'], r['plot'])
        if r.get('constancy', '').strip():
            const_cols.add(key)
            continue                                  # 常在度の列は地点ではない
        moss = is_moss(r)
        if r['table'] in no_moss and moss:
            n_moss += 1
            continue                                  # 出現種数が蘚苔類を数えない表
        sp = spkey(r)
        if not moss:
            no_moss_sp[key].add(sp)
        counted[key].add(sp)
        by_layer[key].add((sp, r['layer'].strip()))
        by_row[key].add((r.get('group_ja', ''), sp, r['j_name'].strip()))
        if r.get('source') == 'body':
            body_only[key].add(sp)
        else:
            once_only[key].add(sp)
    n_ok = n_ng = n_const = 0
    diffs = defaultdict(dict)                         # 表 → 地点 → (読んだ種, 印字の種数)
    with_count = set()
    wants = defaultdict(list)                         # 維管束とコケのように 2 行あれば 2 つ
    for r in sites:
        ja, de = r.get('item_ja', ''), r.get('item_de', '').lower()
        if not (any(w in ja for w in COUNT_JA) or any(w in de for w in COUNT_DE)):
            continue
        if '印字' in ja:
            continue                                  # 「出現種数の印字」は備考の行で，照合に足さない
        try:
            want = int(float(r['value']))
        except ValueError:
            continue
        with_count.add(r['table'])
        wants[(r['table'], r['plot'])].append(want)
    abridged = {tkey(t) for t in (a.abridged or '').split(',') if t.strip()}
    auto_abr = set()
    if not a.no_abridged_auto:                        # 注記・表頭に「以下略」(u. a.) と書かれた表
        auto_abr = {tkey(r['table']) for r in sites
                    if any(ABRIDGED in r.get(k, '') for k in ('value', 'value_raw', 'item_ja', 'note'))}
    abridged |= auto_abr
    partial = {tkey(t) for t in (a.partial or '').split(',') if t.strip()}
    partial |= {tkey(r['table']) for r in sites if r.get('item_ja') == '選抜表'}
    abridged |= partial
    n_abr = 0
    n_part = 0
    abr_msgs = []
    part_msgs = []
    how = defaultdict(lambda: defaultdict(list))     # 表 → 数え方 → [地点]．地点ごとに，どの数え方で印字と合うか
    moss_fits = defaultdict(list)                     # 表 → 蘚苔類を除くと印字と合う (合わなかった) 地点
    ng_plots = defaultdict(list)                      # 表 → 合わなかった地点
    for key, vals in wants.items():
        if key in const_cols and key not in counted:
            n_const += 1
            continue
        want, got = sum(vals), len(counted.get(key, ()))
        n_body = len(body_only.get(key, ()))
        how[key[0]]['本体 + 1 回出現' if got == want else '本体だけ' if n_body == want else 'どちらとも合わない'].append(key[1])
        if got == want:
            n_ok += 1
        else:
            n_ng += 1
            n_nm = len(no_moss_sp.get(key, ()))
            moss_alt = n_nm != got                    # 蘚苔類の行がある地点だけ並べる
            alt = (f"種×階層 {len(by_layer.get(key, ()))}・本体だけの種 {n_body}・"
                   f"見出し×種×和名 {len(by_row.get(key, ()))}" + (f"・蘚苔類を除く {n_nm}" if moss_alt else ''))
            match = [name for name, v in (('本体だけ', n_body), ('種×階層', len(by_layer.get(key, ()))),
                                          ('見出し×種×和名', len(by_row.get(key, ()))),
                                          ('蘚苔類を除く', n_nm if moss_alt else -1)) if v == want]
            if moss_alt and n_nm == want:
                moss_fits[key[0]].append(key[1])
            hit = f"．{'・'.join(match)}と合う" if match else ''
            rows_of = defaultdict(set)                # 同じ種が表の 2 か所 (見出し違い) に印字されていれば，1 種と数えている
            for g, sp, jn in by_row.get(key, ()):
                rows_of[sp].add(g)
            dup = sorted(sp for sp, gs in rows_of.items() if len(gs) > 1)
            if dup:
                hit += f"．2 か所に印字された種 {len(dup)} ({', '.join(dup[:4])}{' …' if len(dup) > 4 else ''}) は 1 種と数えた"
            sum_note = f' ({len(vals)} 行の合計)' if len(vals) > 1 else ''
            msg = (f"{key[0]} 地点 {key[1]}: 出現種数 {want}{sum_note} に対し読んだ種 {got} "
                   f"({got - want:+d})．別の数え方: {alt}{hit}")
            if tkey(key[0]) in partial:               # 選抜表は種数が合わなくて当たり前．記録だけして問題に数えない
                n_part += 1
                part_msgs.append(msg)
                continue
            if tkey(key[0]) in abridged:              # 以下略の表は種数が合わなくて当たり前．問題に数えない
                n_abr += 1
                abr_msgs.append(msg)
                continue
            if key[1].isdigit():
                diffs[key[0]][int(key[1])] = (got, want)
            ng_plots[key[0]].append(key[1])
            bad('種数', msg)

    # 6. 1 回出現の種が本体にも
    body = {(r['table'], r['plot'], spkey(r))
            for r in comp if r.get('source') == 'body'}
    for r in comp:
        if r.get('source') == 'once':
            k = (r['table'], r['plot'], spkey(r))
            if k in body:
                bad('1回出現', f'{k} が本体にもある')

    for kind, msg in probs:
        print(f'[{kind}] {msg}')
    for msg in clues(comp, diffs):
        print(f'[手がかり] {msg}')
    for table in sorted(diffs, key=lambda t: (len(t), t)):   # 1 回出現の見出しのずれを種数で試す (規則 X35)
        if len(diffs[table]) < 2:
            continue
        num = lambda d: {int(k[1]): v for k, v in d.items() if k[0] == table and k[1].isdigit()}
        want = {int(k[1]): sum(v) for k, v in wants.items() if k[0] == table and k[1].isdigit()}
        for s, e, d, ok in heading_shifts(num(body_only), num(once_only), want):
            print(f'[見出しのずれ] {table}: 1 回出現の見出し in {s}〜{e} を {d:+d} 地点ずらす (in {s} → 地点 {s + d}) と，'
                  f'地点 {" ".join(map(str, ok))} の種数がすべて印字と合う (規則 X35．画像で見出しを確かめてから移す)')
    for table in sorted(moss_fits, key=lambda t: (len(t), t)):   # 項目名に書き添えの無い，蘚苔類を数えない表 (四国 Tab.148)
        if sorted(moss_fits[table]) == sorted(ng_plots[table]):
            ps = ' '.join(sorted(moss_fits[table], key=lambda p: (len(p), p)))
            print(f'[数え方] {table}: 蘚苔類・地衣類を除くと，合わなかった地点 {ps} がすべて印字と合う．'
                  f'出現種数が蘚苔類を数えない表とみて `--no-moss` で照合し直す (log.md にそう書く)')
    for msg in abr_msgs:
        print(f'[以下略] {msg}')
    for msg in part_msgs:
        print(f'[選抜表] {msg}')
    for table in sorted(how, key=lambda t: (len(t), t)):   # 数え方が地点で分かれる表 (印字の取り違えか見出しのずれの手がかり)
        h = how[table]
        if not h.get('本体だけ') or tkey(table) in abridged:
            continue
        parts = [f"{name}{'' if name.startswith('どちら') else 'で合う'} {len(h[name])} 地点 "
                 f"({' '.join(sorted(h[name], key=lambda p: (len(p), p)))})"
                 for name in ('本体 + 1 回出現', '本体だけ', 'どちらとも合わない') if h.get(name)]
        print(f"[数え方] {table}: {'・'.join(parts)}")
    n_check = sum(1 for r in comp + sites if r.get('status', '').strip() == 'check')
    n_multi = sum(1 for r in comp if r.get('status', '').strip() == 'multi')
    print(f'--- sites {len(sites)} 行・composition {len(comp)} 行 '
          f'(本体 {sum(r.get("source") == "body" for r in comp)}・'
          f'1 回出現 {sum(r.get("source") == "once" for r in comp)})')
    print(f'--- 出現種数の照合: 一致 {n_ok}・不一致 {n_ng}．問題 {len(probs)} 件．'
          f'status=check {n_check} 行・multi {n_multi} 行')
    if n_const:
        print(f'--- 常在度の列 {n_const} 列は，出現種数と比べていない')
    if partial & {tkey(r['table']) for r in comp + sites}:
        names = sorted({r['table'] for r in comp + sites if tkey(r['table']) in partial}, key=lambda t: (len(t), t))
        print(f'--- 選抜表 {len(names)}: {" ".join(names)}．種数の不一致 {n_part} 地点は記録だけで，問題に数えない')
    if (abridged - partial) & {tkey(r['table']) for r in comp + sites}:
        names = sorted({r['table'] for r in comp + sites if tkey(r['table']) in abridged - partial}, key=lambda t: (len(t), t))
        auto = sorted({r['table'] for r in comp + sites if tkey(r['table']) in auto_abr}, key=lambda t: (len(t), t))
        print(f'--- 以下略の表 {len(names)}: {" ".join(names)}' + (f' (自動: {" ".join(auto)})' if auto else '')
              + f'．種数の不一致 {n_abr} 地点は問題に数えない')
    if no_moss:
        print(f'--- 蘚苔類・地衣類の行 ({n_moss} 行) を種数から外した表 {len(no_moss)}: {" ".join(sorted(no_moss))}')
    if n_ng:
        print('    合わない地点は `--list 表:地点` で数えた種の一覧を出し，画像の列と突き合わせる')
    no_count = sorted({r['table'] for r in comp} - with_count)
    if no_count:
        print(f'--- 出現種数の無い表 {len(no_count)}: {" ".join(no_count)}')
        print('    照合が効かないので，種の数を数え直すか，1 行ずつ画像と突き合わせる')
    return 1 if probs else 0


if __name__ == '__main__':
    sys.exit(main())
