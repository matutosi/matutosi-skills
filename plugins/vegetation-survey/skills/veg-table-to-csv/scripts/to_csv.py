"""転記表 (画像と同じ形に書き写した TSV) から，縦持ちの 2 つの CSV を作る．

    python scripts/to_csv.py <置き場>

<置き場>/transcripts/<表>/ の次のファイルを読み，<置き場>/sites.csv・composition.csv を書く．
書き方は references/transcript-format.md．

    meta.tsv    key<TAB>value (file・table・title_ja・title_raw)
    header.tsv  表頭．item_ja item_de unit <地点1> <地点2> …  (セルは印字のまま)
    body.tsv    本体．kind group_ja group_de s_name j_name layer <地点1> … note [status]
    once.tsv    1 回出現の種．plot s_name j_name layer value note [status]
    notes.tsv   注記．plot item_ja item_de value unit value_raw status note

値の分解 (`+・2` → 被度 `+`・群度 `2`，`+` → 群度 `1` を補う，`IV(+-3)` → 常在度) は
ここで行う．群度の印字が無いときの補い方は `--soc-default` で選ぶ
(`one` = 常に 1 (既定)．`cover` = 被度が 2〜5 なら被度と同じ値，`+`・`r`・`1` は 1)．階層が `S;K` の行は，note の `(K に下線)` と値の下線 (`2: 下線` か `±`) で 1 つに決める．
読めない値・末尾に `?` を付けた値は status=check，階層が `S;K` のように
1 つに決まらない行は status=multi にする．
"""
import argparse
import csv
import os
import re
import sys

SEP = r'\s*[・･·•∙.,;:-]\s*'
COV = r'[54321+r]'
UNDER_PART = re.compile(r'[(（]\s*([^()（）]*?)\s*に下線')
NO_UNDER = re.compile(r'階層の字に下線なし|[(（]\s*下線なし\s*[)）]')
ABSENT = {'', '・', '･', '·', '•', '∙', '.', '-', '—', '–'}
ROMAN = r'(?:V|IV|III|II|I)'
FIX = str.maketrans({'＋': '+', '十': '+', '，': ',', '．': '.', '－': '-', '―': '-', '—': '-',
                     '（': '(', '）': ')', '　': ' '})
MONTHS = {'jan': 1, 'feb': 2, 'mär': 3, 'mar': 3, 'märz': 3, 'apr': 4, 'mai': 5, 'may': 5,
          'jun': 6, 'juni': 6, 'jul': 7, 'juli': 7, 'aug': 8, 'sep': 9, 'sept': 9,
          'okt': 10, 'oct': 10, 'nov': 11, 'dez': 12, 'dec': 12}

SITE_COLS = ['file', 'region', 'table', 'plot', 'item_ja', 'item_de', 'value', 'unit',
             'value_raw', 'source', 'status', 'note']
COMP_COLS = ['file', 'region', 'table', 'plot', 'group_ja', 'group_de', 's_name', 'j_name',
             'layer', 'cover', 'sociability', 'constancy', 'value_raw', 'source',
             'status', 'note']


ARABIC_CONST = re.compile(rf'([1-9]\d*)(?:\s*\(\s*{COV}(?:\s*-\s*{COV})?\s*\))?')
ROMAN_CONST = re.compile(rf'(?:V|IV|III|II|I)(?:\s*\(\s*{COV}(?:\s*-\s*{COV})?\s*\))?')


def arabic_major_columns(body, n_plots):
    """規則 X8 の例外の列 {列: 算用数字の最大} を返す (0.5.43．九州 Tab.076 列 10 のユーザ回答)．
    調査区数 5 以上の列でも，算用数字の常在度 (`2(+)`) がローマ数字より多く (3 セル以上)，最大が調査区数より
    小さければ，算用数字は出現地点数の印字で，調査区数の印字のほうが誤りとみる．ローマ数字にそろえない"""
    out = {}
    for p, n in n_plots.items():
        if n < 5:
            continue
        vals = [(r.get(p) or '').translate(FIX).strip().rstrip('?') for r in body if r.get('kind') != 'group']
        arabic = [int(ARABIC_CONST.fullmatch(v).group(1)) for v in vals if ARABIC_CONST.fullmatch(v)]
        roman = [v for v in vals if ROMAN_CONST.fullmatch(v)]
        if len(arabic) >= 3 and len(arabic) > len(roman) and max(arabic) < n:
            out[p] = max(arabic)
    return out


def parse_value(raw, n_plots=0, keep_arabic=False):
    """印字の値を (cover, sociability, constancy, status, note) に分ける．非出現は None

    n_plots は列の調査区数．調査区の少ない列は常在度を出現地点数で印字する (`2(3)`・`1`)．
    keep_arabic は規則 X8 の例外の列 (算用数字をローマ数字に直さない．arabic_major_columns)"""
    s = raw.translate(FIX).strip()
    underlined = '±' in s                             # ± は下線付きの +
    s = s.replace('±', '+')
    unsure = s.endswith('?')
    s = s.rstrip('?').strip()
    if s in ABSENT:
        if unsure:                                    # ? だけ (読めない) か ・? (非出現か怪しい)
            return ('', '', '', 'check', '読めない' if not s else '非出現か自信なし')
        return None
    notes = ['下線'] if underlined else []
    if s in ('O', '○', '◯'):                          # コケ層などの出現の印 (被度なし)
        return ('O', '', '', 'check' if unsure else 'ok', ';'.join(notes + (['読みに自信なし'] if unsure else [])))
    if s == 'v':                                      # 小文字の v: 極めて微小 (規則 X16．地点の列にも常在度の列にも当てる)
        return ('v', '', '', 'check' if unsure else 'ok', ';'.join(notes + ['v は極めて微小の意味 (規則 X16)']))
    m = re.fullmatch(r'\((.+)\)', s)
    if m:                                             # (+) 括弧付き
        s = m.group(1).strip()
        notes.append('括弧付き')
    out = None
    over = False                                      # 出現地点数が調査区数を超える
    m = re.fullmatch(rf'([1-9]\d*)(?:\s*\(\s*({COV})(?:\s*-\s*({COV}))?\s*\))?', s) if n_plots else None
    if m and n_plots >= 5 and m.group(2) and 1 <= int(m.group(1)) <= 5 and not keep_arabic:
        # 調査区数 5 以上の列 (ローマ数字の列) の算用数字 1(+-2) は，ローマ数字 I(+-2) の誤植 (規則 X8・8.4)
        roman = ['I', 'II', 'III', 'IV', 'V'][int(m.group(1)) - 1]
        out = ((m.group(2) or '') + ('-' + m.group(3) if m.group(3) else ''), '', roman)
        notes.append(f'印字は算用数字の {m.group(1)}．調査区数 {n_plots} の列なので {roman} とした (規則 X8)')
        m = None
    if m and int(m.group(1)) <= n_plots:              # 出現地点数 2(3-4)
        out = ((m.group(2) or '') + ('-' + m.group(3) if m.group(3) else ''), '', m.group(1))
    elif m and int(m.group(1)) > n_plots:
        # 常在度の列の出現地点数が調査区数を超える (規則で直す前の転記．印字のまま check)．
        # 被度と読んで「列の種類と違う形のセル」にしない
        out = ((m.group(2) or '') + ('-' + m.group(3) if m.group(3) else ''), '', m.group(1))
        notes.append(f'出現地点数 {m.group(1)} が調査区数 {n_plots} を超える')
        over = True
    m = None if out else re.fullmatch(rf'({ROMAN})(?:\s*\(\s*({COV})(?:\s*-\s*({COV}))?\s*\))?', s)
    if m:                                             # 常在度 IV(+-3)
        cov = m.group(2) or ''
        if m.group(3):
            cov += '-' + m.group(3)
        out = (cov, '', m.group(1))
    m = None if (out or not n_plots) else re.fullmatch(rf'([+r])\s*\(\s*({COV})(?:\s*-\s*({COV}))?\s*\)', s)
    if m:                                             # 常在度の列の +(4-5)・r(+) は常在度 (群度の範囲と読まない)
        out = (m.group(2) + ('-' + m.group(3) if m.group(3) else ''), '', m.group(1))
    m = None if out else re.fullmatch(rf'({COV})\s*\(\s*([1-5])\s*-\s*([1-5])\s*\)', s)
    if m:                                             # 2(3-4) 単独地点の群度の範囲
        out = (m.group(1), f'{m.group(2)}-{m.group(3)}', '')
    m = None if out else re.fullmatch(rf'([+r])\s*\(\s*({COV})(?:\s*-\s*({COV}))?\s*\)', s)
    if m:                                             # 常在度が + や r: +(+) / +(1)
        out = (m.group(2) + ('-' + m.group(3) if m.group(3) else ''), '', m.group(1))
    if out is None and n_plots and s in ('+', 'r'):  # 常在度の列の + / r だけ: I より低い常在度の印 (被度ではない)
        out = ('', '', s)
    m = None if out else re.fullmatch(rf'({COV})(?:{SEP}([1-5]))?', s)
    if m:                                             # 4・2 / + / r
        soc = m.group(2)
        if not soc:
            soc = m.group(1) if SOC_DEFAULT == 'cover' and m.group(1) in '2345' else '1'
        out = (m.group(1), soc, '')
    if out is None and TWO_DIGIT:                     # 2 桁表記 (中黒なし) 11・22・+2．--allow-two-digit か meta.tsv の two_digit
        m = re.fullmatch(rf'({COV})([1-5])', s)
        if m:
            out = (m.group(1), m.group(2), '')
            notes.append('2 桁表記を被度・群度に分けた')
    if out is None:
        return ('', '', '', 'check', ';'.join(notes + [f'値として読めない: {raw}']))
    return out + ('check' if unsure or over else 'ok', ';'.join(notes + (['読みに自信なし'] if unsure else [])))


SOC_DEFAULT = 'one'                                   # 群度の印字が無いときの補い方: one | cover
TWO_DIGIT = False                                     # 2 桁表記 (11・22・+2) を被度と群度に分けるか (既定は読まない)
ARG_TWO_DIGIT = False                                 # コマンドライン (--allow-two-digit) の指定
ATTR_COLS = ('life_form', 'repro_form')               # body.tsv・once.tsv の任意の列 (種の属性: 生活型・繁殖型)
ATTR_SEEN = []                                        # 実際に使われた属性列 (composition.csv の末尾に足す)
PLOTS_SEEN = set()
INNER_CHECK = re.compile(r'[(（]\s*check\b')            # 括弧の中の check．書き方は「N: check …」にそろえる
CHECK_STYLE = []                                      # 括弧の中の check を check とみた行 (報告用)
NAMELESS = []                                         # 1 回出現の名前の無い値 (規則 X53)


def cell_note(note, plot):
    """行の note のうち，その地点に掛かるものだけを返す．`2: 下線` は地点 2 だけ"""
    out = []
    for part in (x.strip() for x in note.split(';')):
        m = re.match(r'^([^:：\s]+)\s*[:：]\s*(.*)$', part)
        if m and m.group(1) in PLOTS_SEEN:
            if m.group(1) == plot:
                out.append(m.group(2))
        elif part:
            out.append(part)
    return ';'.join(out)


def merge(status, note, row, plot=None):
    """行の status 列・note (地点の指定つき)・複数の階層を，セルの status と note に重ねる"""
    extra = cell_note(row.get('note', ''), plot) if plot is not None else row.get('note', '')
    notes = [x for x in (note, extra) if x]
    if row.get('status', '').strip() == 'check' or any(x.strip().startswith('check') for x in extra.split(';')):
        status = 'check'
    elif any(INNER_CHECK.search(x) for x in extra.split(';')):
        status = 'check'                              # 括弧の中の check (「二重下線 (check)」) も check (0.5.43)
        CHECK_STYLE.append(row.get('j_name') or row.get('item_ja') or row.get('s_name') or '')
    if ';' in row.get('layer', '') and status == 'ok':
        status = 'multi'                              # 値はあるが階層が 1 つに決まらない
    return status, ';'.join(notes)


HERB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'references', 'herb_species.tsv')


def load_herbs(path=HERB_FILE):
    """references/herb_species.tsv の学名 (草本で着生植物でない種) の集合"""
    if not os.path.exists(path):
        return set()
    with open(path, encoding='utf-8-sig') as f:
        return {r['s_name'].strip() for r in csv.DictReader(f, delimiter='	') if r.get('s_name')}


HERBS = load_herbs()


def herb_layer(s_name, layer):
    """階層が複数のまま (multi) で，種が草本 (着生植物でない) のときは K 層とする．K が候補にあるときだけ"""
    layers = layer.split(';')
    if len(layers) > 1 and 'K' in layers and s_name.strip() in HERBS:
        return 'K'
    return layer


def underlined_layers(note, layers):
    """行の note「印字は B2,S (S に下線．…)」から，階層の字に下線がある階層を返す．
    `(B2 と S に下線)`・`(B1,S に下線)` のように複数もよい．「両方に下線」「対象は読み取れず」
    「階層の字に下線なし」など，階層名が読み取れないときは空"""
    out = []
    for m in UNDER_PART.finditer(note):
        names = re.findall(r'[A-Za-z]+\d?', m.group(1))
        if names and all(n in layers for n in names):
            out += [n for n in names if n not in out]
    if not out and len(layers) > 1 and NO_UNDER.search(note):
        out = [layers[-1]]                            # どの階層の字にも下線が無いときは，後ろの階層を下線つきとみる
    return out


KIND_PART = re.compile(r'([A-Za-z]+\d?)\s*に\s*(二重|一重|波線の?)\s*下線|([A-Za-z]+\d?)\s*に\s*(波線)')


def kind_layers(note, layers):
    """3 つ書きの階層の行の note「(B1 に二重下線・K に一重下線)」から {'二重': 'B1', '一重': 'K'} を返す (0.5.32)．
    下線の種類で値と階層を対応させる表のため．波線は '波線'．階層名が行の階層に無ければ空"""
    out = {}
    for m in KIND_PART.finditer(note):
        name, kind = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        kind = '波線' if kind.startswith('波線') else kind
        if name in layers:
            out[kind] = name
    if out:                                           # 種類を書かない「X に下線」は，セルの「N: 下線」に当てる
        for m in re.finditer(r'([A-Za-z]+\d?)\s*に下線', note):
            if m.group(1) in layers and m.group(1) not in out.values():
                out['下線'] = m.group(1)
    return out


def has_mark(parts, word):
    """セルの note の断片に印 (`二重下線`・`下線`・`波線`) があるか．後ろに説明が続く形
    (`二重下線 (check)`・`下線．枠の破線に重なる`) も当てる．`下線なし` は当てない
    (0.5.43．九州 Tab.010 で「29: 二重下線 (check)」が効かず，層を誤った)"""
    for p in parts:
        p = p.strip()
        if p == word or (p.startswith(word) and p[len(word):len(word) + 1] in (' ', '(', '（', '．', '.', ',', '，', '、')):
            return True
    return False


CELL_LAYER = re.compile(r'層\s*[:：]?\s*([A-Z][A-Za-z]?\d?)')


def cell_layer_spec(row, plot):
    """セルの note の「N: 層 B1」(セルごとの階層の指定．0.5.43) を返す．無ければ ''"""
    for p in cell_note(row.get('note', ''), plot).split(';'):
        m = CELL_LAYER.fullmatch(p.strip())
        if m:
            return m.group(1)
    return ''


def cell_layer(row, plot):
    """複数の階層の行で，そのセルの階層を返す．下線の階層が分かれば，下線の値はその階層，
    下線の無い値は残りの階層 (残りが 1 つに決まるときだけ)．決まらなければ複数のまま (status=multi)．
    3 つ書きの行で note に「(B1 に二重下線・K に一重下線)」とあれば，セルの「N: 二重下線」「N: 一重下線」
    「N: 波線」でその階層，印の無いセルは残りの階層 (1 つに決まるとき) にする．
    セルの note に「N: 層 X」があれば，下線より先にその階層にする (行を階層ごとに分けずに書ける．0.5.43)"""
    spec = cell_layer_spec(row, plot)
    if spec:
        return spec
    layers = row.get('layer', '').split(';')
    kinds = kind_layers(row.get('note', ''), layers)
    if len(layers) >= 2 and kinds:
        parts = cell_note(row.get('note', ''), plot).split(';')
        for kind in ('二重', '一重', '波線'):
            if kind in kinds and (has_mark(parts, kind + '下線') or (kind == '波線' and has_mark(parts, '波線'))):
                return kinds[kind]
        if has_mark(parts, '下線') or '±' in row.get(plot, ''):
            return kinds.get('下線', row.get('layer', ''))   # 種類を書かない下線は「X に下線」の階層．無ければ決めない
        rest = [x for x in layers if x not in kinds.values()]
        return rest[0] if len(rest) == 1 else row.get('layer', '')
    under = underlined_layers(row.get('note', ''), layers)
    if len(layers) < 2 or not under or len(under) == len(layers):
        return row.get('layer', '')
    marked = '±' in row.get(plot, '') or has_mark(cell_note(row.get('note', ''), plot).split(';'), '下線')
    rest = [x for x in layers if x not in under]
    if marked:
        return under[0] if len(under) == 1 else row.get('layer', '')
    return rest[0] if len(rest) == 1 else ';'.join(rest)


DASH_LAYER = re.compile(r'階層の印字は\s*[-−―ー]')
NO_LAYER_NOTE = '階層の印字なし (つる・着生などで意図的に省いたとみる)'
EMPTY_CELL = {'', '・', '.', '･', '·', '-'}
ROMAN_HEAD = re.compile(r'(?:IV|V|I{1,3})(?![A-Za-z])')


def missing_layer_check(x):
    """「check 階層の印字が無い」のような，階層の欠けだけを言う check の断片か．
    ほかの理由 (種名の線・下線など) を含む check は残す (0.5.10．中部 Tab.116 で消えた)"""
    if not x.startswith('check'):
        return False
    rest = re.sub(r'^check[\s:：]*', '', x)
    return rest.startswith('階層の印字')


def constancy_columns(body, n_plots):
    """常在度の列 (調査区数が 1 以上か，本体の値の半分以上がローマ数字で始まる列) と，ほかの値のある列"""
    plots = [k for k in (body[0].keys() if body else []) if k.isdigit()]
    const, other = set(), set()
    for p in plots:
        vals = [(r.get(p) or '').strip() for r in body if r.get('kind') != 'group']
        vals = [v for v in vals if v not in EMPTY_CELL]
        if not vals:
            continue
        roman = sum(1 for v in vals if ROMAN_HEAD.match(v))
        if n_plots.get(p, 0) > 0 or roman * 2 >= len(vals):
            const.add(p)
        else:
            other.add(p)
    return const, other


def layer_from_below(body, n_plots=None):
    """階層の印字が無い行 (note に「階層の印字」とある) の階層を決める (2026-11-05 ユーザ指示)．
    1. すぐ下の行が階層を 1 つ持つときは，その階層とみる．ブロック (空き行・見出しで区切られる) では
       上の階層から順に書くので，階層の字が 1 行下にずれて印字されたとみる (層の位置の誤り)
    2. 階層の無い行が続くとき (続きの最後の行も．すぐ上も階層の無い行なら続きとみる．0.5.14)・すぐ下が見出しや表の終わりのときは，空欄のまま，確認にも出さない
       (つる植物・着生植物が大半で，わざと階層を書いていないとみる)．check を外し，note を簡潔にする
    3. 地点の列と常在度の列が混じる表で，値が常在度の列にしか無い行は，下の行の階層を当てない (2 と同じ扱い)．
       常在度の列は別の群落の要約なので，下の行の階層がその行の階層とは限らない (0.5.10．中部 Tab.103 カワヤナギ)"""
    const, other = constancy_columns(body, n_plots or {})

    def no_layer(k):                                     # 階層の無い行 (「階層の欄は空欄」と書いて避けた行も)
        if not 0 <= k < len(body):
            return False
        x = body[k]
        note = x.get('note') or ''
        return (x.get('kind') != 'group' and not (x.get('layer') or '').strip()
                and bool(x.get('s_name') or x.get('j_name'))
                and ('階層の印字' in note or '階層の欄は空欄' in note))

    out = list(body)
    for i, r in enumerate(body):
        if (r.get('kind') == 'group' or (r.get('layer') or '').strip()
                or '階層の印字' not in (r.get('note') or '') or not (r.get('s_name') or r.get('j_name'))):
            continue
        if DASH_LAYER.search(r.get('note') or ''):        # 階層の欄に「-」と明記された行は，変更せず確認にも出さない
            parts = [x.strip() for x in (r.get('note') or '').split(';')]
            parts = [x for x in parts if x and not missing_layer_check(x)]
            if not any(DASH_LAYER.search(x) for x in parts):
                parts.append('階層の印字は - (明記)')
            out[i] = dict(r, note=';'.join(parts))
            continue
        nxt = body[i + 1] if i + 1 < len(body) else {'kind': 'group'}
        below = (nxt.get('layer') or '').strip() if nxt.get('kind') != 'group' else ''
        parts = [x.strip() for x in (r.get('note') or '').split(';')]
        parts = [x for x in parts if x and not missing_layer_check(x)]
        filled = {p for p in const | other if (r.get(p) or '').strip() not in EMPTY_CELL}
        only_const = bool(other) and bool(filled) and filled <= const
        run = no_layer(i - 1)                             # 階層の無い行が続く最後の行 (0.5.14．下の行の階層を当てない)
        if below and ';' not in below and not only_const and not run:
            parts.append(f'階層の印字が無いので，下の行の階層 {below} とした (層の位置の誤りとみる)')
            out[i] = dict(r, layer=below, note=';'.join(parts))
        else:
            parts = [x for x in parts if not ('階層の印字' in x and len(x) <= 40 and '．' not in x)]
            parts.append(NO_LAYER_NOTE)
            out[i] = dict(r, note=';'.join(parts))
    return out


def plot_list(spec):
    """注記の地点の指定 `1,7-9` を ['1', '7', '8', '9'] にする．形が違えばそのまま．
    逆順の範囲 (`26-18`) は広げられないので，その部分を文字のまま残す (落とさない．build が check を付ける)"""
    if not re.fullmatch(r'\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*', spec):
        return [spec]
    out = []
    for part in spec.split(','):
        lo, _, hi = part.partition('-')
        if hi and int(hi) < int(lo):
            out.append(part)
            continue
        out += [str(i) for i in range(int(lo), int(hi or lo) + 1)]
    return out


REVERSED_RANGE = re.compile(r'^(\d+)-(\d+)$')


def read_tsv(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8-sig', newline='') as f:
        rows = [r for r in csv.reader(f, delimiter='\t') if r and not r[0].startswith('#')]
    if not rows:
        return []
    head = [h.strip() for h in rows[0]]
    return [dict(zip(head, [c.strip() for c in r] + [''] * (len(head) - len(r)))) for r in rows[1:]]


def plots_of(head, fixed):
    return [h for h in head if h not in fixed and h]


def plots_per_column(header):
    """表頭の「調査区数」の行から，常在度の列の調査区数を返す．{列: 数}

    `<5` は「調査区数の印字は無いが 5 未満の列」(値が全部 算用数字の出現地点数)．上限の 4 として扱う．"""
    for r in header:
        if r.get('item_ja') == '調査区数' or r.get('item_de', '').lower().startswith('zahl d. aufn'):
            return {p: (4 if v.strip() == '<5' else int(v)) for p, v in r.items()
                    if p.isdigit() and (v.isdigit() or v.strip() == '<5')}
    return {}


def norm_site(item_ja, item_de, raw, year=None):
    """表頭の値を整える．(value, status, note)"""
    s = raw.translate(FIX).strip()
    unsure = s.endswith('?')
    s = s.rstrip('?').strip()
    st = 'check' if unsure else 'ok'
    note = '読みに自信なし' if unsure else ''
    if s in ('-', '—', '–'):
        return '-', st, note
    key = item_ja + ' ' + item_de.lower()
    if s == 'L':                                      # L はレベル (傾斜 0 度で方位なし)．方位は -，傾斜は 0
        aspect = '方位' in item_ja or 'expos' in key
        slope = '傾斜' in item_ja or 'neig' in key or 'inclin' in key or 'inklin' in key
        if aspect != slope:
            note = ';'.join(x for x in (note, f"L (レベル) を{'方位なし' if aspect else '傾斜 0'}に自動変換") if x)
            return ('-' if aspect else '0'), st, note
    if '年月日' in key or '月日' in key or 'datum' in key:
        part = partial_date(s)
        if part:
            return part[0], st, ';'.join(x for x in (note, part[1]) if x)
        m = re.fullmatch(r'(\d{1,2})(?:\s+[-—–])+', s) if year else None
        if m and 1 <= int(m.group(1)) <= 12:          # `7 -` (日が -) で年は項目名にある (Datum d. Aufn. (1982))
            return f'{int(year):04d}-{int(m.group(1)):02d}', st, ';'.join(x for x in (note, '日の印字は -．年は項目名の印字') if x)
        d = norm_date(s, year)
        if d:
            return d, st, note
        return s, 'check', '日付として読めない'
    if '調査番号' in key or 'feld' in key:
        return re.sub(r'\s+', '-', s), st, note
    if re.fullmatch(r'\d+\s*[.・･·•]\s*\d+', s):     # 0. 5 / 1・8 (小数点が中黒の印字)
        return re.sub(r'\s*[.・･·•]\s*', '.', s), st, note
    return s, st, note


DASHES = {'-', '—', '–', '−', '―'}


def partial_date(s):
    """月や日が - の日付・月の範囲の日付を (値, note) にする．当たらなければ None (0.5.10．中部 Tab.77・104・121)
    `- - -` → `-`．`'80 - -` → `1980`．`'80 6 -` → `1980-06`．`'80 6-11` (6〜11 月) → `1980` (note に範囲)．
    `'60` → `1960` (年だけ)．`'77 10` → `1977-10` (年と月だけ．引用符か 4 桁の年のときだけ)"""
    t = s.replace('’', "'").replace('‘', "'").split()
    if t and all(x in DASHES for x in t):
        return '-', ''
    if not t or not re.fullmatch(r"'?\d{2}|\d{4}", t[0]):
        return None
    y = int(t[0].lstrip("'"))
    y = y + 1900 if y < 100 else y
    rest = t[1:]
    marked = t[0][0] == "'" or len(t[0]) == 4            # 年とはっきり分かる印字 ('60・1960．引用符の無い 2 桁は月日と紛れる)
    if marked and not rest:                            # '60 (年だけ)
        return f'{y:04d}', '年だけの印字'
    if marked and len(rest) == 1 and re.fullmatch(r'\d{1,2}', rest[0]) and 1 <= int(rest[0]) <= 12:
        return f'{y:04d}-{int(rest[0]):02d}', '日の印字なし'     # '77 10 (年と月だけ)
    if rest and all(x in DASHES for x in rest):
        return f'{y:04d}', '月日の印字は -'
    if len(rest) == 2 and re.fullmatch(r'\d{1,2}', rest[0]) and rest[1] in DASHES:
        return f'{y:04d}-{int(rest[0]):02d}', '日の印字は -'
    while rest and rest[-1] in DASHES:                # `'82 6-7 -` (日の - を外す．0.5.14)
        rest = rest[:-1]
    m = re.fullmatch(r'(\d{1,2})\s*[-~〜]\s*(\d{1,2})', ' '.join(rest)) if rest else None
    if m and len(rest) <= 3 and int(m.group(1)) <= 12 and int(m.group(2)) <= 12 and int(m.group(1)) < int(m.group(2)):
        return f'{y:04d}', f'月の範囲 {int(m.group(1))}-{int(m.group(2))} 月 (印字)'
    return None


APOS = "'’‘"
YEAR_TOKEN = rf"(?:[{APOS}](\d{{2}})(?!\d)|(\d{{4}}))"     # '78 (19xx とみる) か 1978
MONTH_DATE = re.compile(rf"(\d{{1,2}})\.?\s*[{APOS}]?([A-Za-zäÄ]+)\.?,?\s*{YEAR_TOKEN}")        # 6. Juli 1983・1. Mai '78
DAY_RANGE_WORD = re.compile(rf"(\d{{1,2}})\.?\s*[-—–－~～〜]+\s*(\d{{1,2}})\.?,?\s*[{APOS}]?([A-Za-zäÄ]+)\.?,?\s*{YEAR_TOKEN}")
DAY_RANGE_NUM = re.compile(rf"(?:[{APOS}]?(\d{{2}})|(\d{{4}}))\s*[-/年.]\s*(\d{{1,2}})\s*[-/月.]\s*(\d{{1,2}})\s*日?\s*[~～〜]\s*(\d{{1,2}})\s*日?")


def month_of(word):
    w = word.lower()
    return MONTHS.get(w) or MONTHS.get(w[:4]) or MONTHS.get(w[:3])


def year_of(two, four):
    """YEAR_TOKEN の組から 4 桁の年 ('78 は 1978)"""
    return 1900 + int(two) if two else int(four)


def date_range(y, mon, d1, d2):
    """日の範囲を 1979-10-19/1979-10-23 の形に (書き方は 1 つにそろえる)．日の順が逆・月が無効なら None"""
    if not (1 <= mon <= 12 and 1 <= d1 < d2 <= 31):
        return None
    return f'{y:04d}-{mon:02d}-{d1:02d}/{y:04d}-{mon:02d}-{d2:02d}'


def norm_date(s, year=None):
    """日付の印字を 1983-07-06 の形にする．日の範囲は 1979-10-19/1979-10-23．読めなければ None．
    2 桁の年は引用符つき ('78・’78) だけを 19xx とみる．月の名は独文と英語の略称の両方．
    日付が 2 つ以上ある印字 (19.-23. Okt. '78, u. 16. Dez. '78) は 1 つに決めない"""
    s = s.strip().rstrip('.')
    if len(MONTH_DATE.findall(s)) > 1:
        return None
    m = DAY_RANGE_WORD.fullmatch(s)                    # 19.-23. Okt. '78・19.—23., Okt. 1979
    if m and month_of(m.group(3)):
        return date_range(year_of(m.group(4), m.group(5)), month_of(m.group(3)), int(m.group(1)), int(m.group(2)))
    m = DAY_RANGE_NUM.fullmatch(s)                     # '75.11.7~9・1976-12-24～26
    if m:
        return date_range(year_of(m.group(1), m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)))
    m = MONTH_DATE.search(s)                           # 6. Juli 1983・28. Apr. '80
    if m:
        mon = month_of(m.group(2))
        if mon:
            return f'{year_of(m.group(3), m.group(4)):04d}-{mon:02d}-{int(m.group(1)):02d}'
    m = re.search(r'(\d{4})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})', s)
    if m:
        return f'{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}'
    nums = re.findall(r"'?\d+", s)
    if len(nums) == 3:                                # '83 8 3
        y, mo, d = nums
        y = int(y.lstrip("'"))
        y = y + 1900 if y < 100 else y
        return f'{y:04d}-{int(mo):02d}-{int(d):02d}'
    if len(nums) == 2 and year:                       # 年は見出しにある (Datum d. Aufn. (1983))
        return f'{int(year):04d}-{int(nums[0]):02d}-{int(nums[1]):02d}'
    return None


def build(tdir):
    meta = {r['key']: r['value'] for r in read_tsv(os.path.join(tdir, 'meta.tsv'))}
    file, table = meta.get('file', ''), meta.get('table', os.path.basename(tdir))
    global TWO_DIGIT
    TWO_DIGIT = ARG_TWO_DIGIT or meta.get('two_digit', '').strip().lower() in ('yes', 'true', '1', 'はい')
    sites, comp = [], []
    if meta.get('title_ja') or meta.get('title_raw'):
        sites.append(dict(file=file, table=table, plot='', item_ja='表題', item_de='Titel',
                          value=meta.get('title_ja', ''), unit='', value_raw=meta.get('title_raw', ''),
                          source='title', status='ok', note=''))

    header = read_tsv(os.path.join(tdir, 'header.tsv'))
    body = layer_from_below(read_tsv(os.path.join(tdir, 'body.tsv')), plots_per_column(header))
    fixed_head = {'item_ja', 'item_de', 'unit', 'note', 'status'}
    fixed_body = {'kind', 'group_ja', 'group_de', 's_name', 'j_name', 'layer', 'note', 'status', *ATTR_COLS}
    for c in ATTR_COLS:                                # 任意の属性列 (生活型・繁殖型) が body.tsv にあれば composition.csv に足す
        if c not in ATTR_SEEN and any(c in r for r in body[:1]):
            ATTR_SEEN.append(c)
    # meta.tsv の drop_plots (例: `31` / `30,31`) の地点は CSV に出さない．転記の列は残す (0.5.43．九州 Tab.010)
    drop = set(plot_list(meta.get('drop_plots', '').replace(' ', ''))) if meta.get('drop_plots', '').strip() else set()
    all_plots = []
    for rows, fixed in ((header, fixed_head), (body, fixed_body)):
        if rows:
            all_plots += [p for p in plots_of(list(rows[0].keys()), fixed) if p not in all_plots]
    PLOTS_SEEN.clear()
    PLOTS_SEEN.update(all_plots)
    all_plots = [p for p in all_plots if p not in drop]
    for p in sorted(drop, key=lambda x: int(x) if x.isdigit() else 0):
        sites.append(dict(file=file, table=table, plot=p, item_ja='外した地点', item_de='', value='外した',
                          unit='', value_raw='', source='derived', status='ok',
                          note=meta.get('drop_plots_note', '') or 'meta.tsv の drop_plots で外した'))
    if header:
        plots = [p for p in plots_of(list(header[0].keys()), fixed_head) if p not in drop]
        for r in header:
            ym = re.search(r'(19|20)\d\d', r.get('item_de', '') + r.get('item_ja', ''))
            for p in plots:
                raw = r.get(p, '')
                if raw == '':
                    continue
                v, st, note = norm_site(r['item_ja'], r['item_de'], raw, ym and ym.group(0))
                st, note = merge(st, note, r, p)
                sites.append(dict(file=file, table=table, plot=p, item_ja=r['item_ja'],
                                  item_de=r['item_de'], value=v, unit=r.get('unit', ''),
                                  value_raw=raw, source='header', status=st, note=note))

    for r in read_tsv(os.path.join(tdir, 'notes.tsv')):
        # plot が空 = 全地点に共通．地点ごとに展開する (地点が分からなければ空のまま)
        for p in (plot_list(r.get('plot', '')) if r.get('plot', '') or not all_plots else all_plots):
            if p in drop:
                continue
            st, note = r.get('status') or 'ok', r.get('note', '')
            m = REVERSED_RANGE.match(p)
            if m and int(m.group(2)) < int(m.group(1)):      # 逆順の範囲 (10,26-18 の 26-18)．地点に割り当てず check で残す
                st = 'check'
                note = ';'.join(x for x in (note, f'地点の範囲 {p} が逆順．地点に割り当てていない') if x)
            sites.append(dict(file=file, table=table, plot=p, item_ja=r.get('item_ja', ''),
                              item_de=r.get('item_de', ''), value=r.get('value', ''),
                              unit=r.get('unit', ''), value_raw=r.get('value_raw', ''),
                              source='note', status=st, note=note))

    n_plots = plots_per_column(header)                 # 常在度の列の調査区数 {列: 数} (1 回出現でも使う)
    keep_arabic = arabic_major_columns(body, n_plots)  # 規則 X8 の例外の列
    if body:
        plots = [p for p in plots_of(list(body[0].keys()), fixed_body) if p not in drop]
        g_ja = g_de = s_prev = j_prev = ''
        for r in body:
            if r.get('kind') == 'group':
                g_ja, g_de = r.get('group_ja', ''), r.get('group_de', '')
                continue
            s, j = r.get('s_name', ''), r.get('j_name', '')
            if not s and not j:                       # 階層ごとの続きの行
                s, j = s_prev, j_prev
            s_prev, j_prev = s, j
            for p in plots:
                pv = parse_value(r.get(p, ''), n_plots.get(p, 0), keep_arabic=p in keep_arabic)
                if pv is None:
                    continue
                cov, soc, const, st, note = pv
                layer = cell_layer(r, p)
                by_herb = herb_layer(s, layer)
                st, note = merge(st, note, dict(r, layer=by_herb), p)
                if cell_layer_spec(r, p):               # セルごとの階層の指定 (N: 層 X)．note の指定の断片は残っている
                    pass
                elif layer != r.get('layer', ''):       # 規則で階層を決めたものは note に残す
                    note = ';'.join(x for x in (note, f"下線の規則で階層を {layer} に決めた (印字は {r.get('layer', '').replace(';', ',')})") if x)
                if by_herb != layer:
                    note = ';'.join(x for x in (note, '草本のため K 層とした') if x)
                layer = by_herb
                comp.append(dict(file=file, table=table, plot=p, group_ja=g_ja, group_de=g_de,
                                 s_name=s, j_name=j, layer=layer, cover=cov,
                                 sociability=soc, constancy=const, value_raw=r.get(p, ''),
                                 source='body', status=st, note=note,
                                 **{c: r.get(c, '') for c in ATTR_COLS if c in r}))

    for r in read_tsv(os.path.join(tdir, 'once.tsv')):
        if r.get('plot', '') in drop:
            continue
        if not r.get('s_name', '').strip() and not r.get('j_name', '').strip():
            # 名前の無い値 (in 19: B2-1・2．規則 X53) は種に含めず，一覧 nameless.tsv に拾う
            NAMELESS.append(dict(file=file, table=table, plot=r.get('plot', ''), layer=r.get('layer', ''),
                                 value=r.get('value', ''), note=r.get('note', '')))
            continue
        pv = parse_value(r.get('value', ''), n_plots.get(r.get('plot', ''), 0)) or ('', '', '', 'check', '値が空')
        cov, soc, const, st, note = pv
        once_layer = herb_layer(r.get('s_name', ''), r.get('layer', ''))
        st, note = merge(st, note, dict(r, layer=once_layer))
        if once_layer != r.get('layer', ''):
            note = ';'.join(x for x in (note, '草本のため K 層とした') if x)
        comp.append(dict(file=file, table=table, plot=r.get('plot', ''),
                         group_ja=r.get('group', '') or r.get('group_ja', ''), group_de=r.get('group_de', ''),
                         s_name=r.get('s_name', ''), j_name=r.get('j_name', ''),
                         layer=once_layer, cover=cov, sociability=soc, constancy=const,
                         value_raw=r.get('value', ''), source='once', status=st, note=note,
                         **{c: r.get(c, '') for c in ATTR_COLS if c in r}))
        for c in ATTR_COLS:
            if c in r and c not in ATTR_SEEN:
                ATTR_SEEN.append(c)
    n_row = next((r for r in header if r.get('item_ja') == '調査区数'
                  or r.get('item_de', '').lower().startswith('zahl d. aufn')), None)
    for p in sorted(keep_arabic, key=lambda x: int(x) if x.isdigit() else 0):
        said = cell_note(n_row.get('note', ''), p) if n_row else ''
        done = 'ユーザ確認' in said                     # 調査区数の行の「N: ユーザ確認 …」で答え済み (0.5.44)
        sites.append(dict(file=file, table=table, plot=p, item_ja='調査区数の疑い', item_de='', value=str(n_plots.get(p, '')),
                          unit='', value_raw='', source='derived', status='ok' if done else 'check',
                          note=f'算用数字の常在度が多数で最大 {keep_arabic[p]} < 調査区数 {n_plots.get(p)}．'
                               'ローマ数字にそろえず，調査区数の印字を疑う (規則 X8 の例外)'
                               + (f'．{said}' if done else '')))
    add_column_kind(file, table, sorted(set(all_plots) | {c['plot'] for c in comp}), n_plots, comp, sites)
    # region は file の連番を除いた名前．meta.tsv の region で上書きできる (論文の表では論文 ID など．file も空でよい)
    region = meta['region'].strip() if meta.get('region', '').strip() else re.sub(r'_\d+$', '', file)
    if meta.get('partial', '').strip().lower() in ('yes', 'true', '1', 'はい'):
        sites.append(dict(file=file, table=table, plot='', item_ja='選抜表', item_de='Auswahl', value='はい',
                          unit='', value_raw='', source='derived', status='ok',
                          note='表は一部の種だけを載せる．check.py は出現種数の不一致を問題に数えない'))
    for row in sites + comp:
        row['region'] = region
    return sites, comp


def add_column_kind(file, table, plots, n_plots, comp, sites):
    """列ごとに「列の種類」の行を sites に足す．調査区 / 常在度 / 混在 (混在は check)．
    常在度 = 調査区数が 1 以上と書かれた列，または constancy の入ったセルがある列．
    constancy の入ったセルと入っていないセルが同じ列にあれば混在 (印字の読み違いを疑う)"""
    for p in plots:
        cells = [c for c in comp if c['plot'] == p and c['cover'] != 'v']   # v (極めて微小．X16) はどの列にも入る
        body = [c for c in cells if c.get('source') != 'once']
        with_c = sum(1 for c in cells if c['constancy'])
        body_c = sum(1 for c in body if c['constancy'])
        if body and body_c * 2 >= len(body):             # 本体の半分以上が常在度のセル = 常在度の列
            for c in body:                               # 常在度の列の + / r だけのセルは常在度の低い印 (被度ではない)
                if not c['constancy'] and c['value_raw'].strip() in ('+', 'r'):
                    c['constancy'], c['cover'], c['sociability'] = c['value_raw'].strip(), '', ''
                    c['note'] = (c['note'] + ';' if c['note'] else '') + '常在度の列の + は常在度の低い印とした'
            cells = [c for c in cells if c.get('source') != 'once']   # 1 回出現のセル (被度・群度の形) は列の種類に数えない
            with_c = sum(1 for c in cells if c['constancy'])
        kind = '常在度' if (n_plots.get(p, 0) > 0 or with_c) else '調査区'
        st, note = 'ok', ''
        if with_c and with_c < len(cells):
            n_plot = len(cells) - with_c
            if with_c == n_plot:                         # 同数なら決められないので混在のまま
                kind, st = '混在', 'check'
                note = f'常在度のセル {with_c} 個・調査区のセル {n_plot} 個が同じ列にある'
            else:                                        # 多数決で列の種類を決め，少ないほうのセルに印を付ける (0.5.9)
                kind = '常在度' if with_c > n_plot else '調査区'
                odd = [c for c in cells if bool(c['constancy']) != (kind == '常在度')]
                for c in odd:
                    if 'ユーザ確認' not in c['note']:     # 回答済みのセルは ok のまま
                        c['status'] = 'check'
                    c['note'] = (c['note'] + ';' if c['note'] else '') + f'列の種類 ({kind}) と違う形のセル'
                note = (f'常在度のセル {with_c} 個・調査区のセル {n_plot} 個．多数決で{kind}の列とし，'
                        f'少ないほうの {len(odd)} 個はセルに印を付けた')
        elif n_plots.get(p, 0) > 0 and not with_c and cells:
            st, note = 'check', '調査区数があるが常在度のセルが無い'
        elif kind == '常在度' and not n_plots.get(p, 0):
            note = '調査区数の印字が無い'
        sites.append(dict(file=file, table=table, plot=p, item_ja='列の種類', item_de='',
                          value=kind, unit='', value_raw='', source='derived', status=st, note=note))


def write(path, cols, rows):
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('dir')
    ap.add_argument('--soc-default', choices=('one', 'cover'), default='one',
                    help='群度の印字が無いときの補い方．one=常に 1 (既定)．cover=被度 2〜5 なら被度と同じ値')
    ap.add_argument('--allow-two-digit', action='store_true',
                    help='中黒の無い 2 桁表記 (11・22・+2) を被度と群度に分ける (既定は値として読めない check)．'
                         '表ごとには meta.tsv の `two_digit yes`')
    a = ap.parse_args(argv)
    global SOC_DEFAULT, ARG_TWO_DIGIT
    SOC_DEFAULT = a.soc_default
    ARG_TWO_DIGIT = a.allow_two_digit
    ATTR_SEEN.clear()
    root = os.path.join(a.dir, 'transcripts')
    if not os.path.isdir(root):
        sys.exit(f'転記表が無い: {root}')
    sites, comp = [], []
    NAMELESS.clear()
    CHECK_STYLE.clear()
    for name in sorted(os.listdir(root)):
        tdir = os.path.join(root, name)
        if os.path.isdir(tdir):
            s, c = build(tdir)
            sites += s
            comp += c
            print(f'{name}: sites {len(s)} 行・composition {len(c)} 行')
    write(os.path.join(a.dir, 'sites.csv'), SITE_COLS, sites)
    write(os.path.join(a.dir, 'composition.csv'), COMP_COLS + [c for c in ATTR_COLS if c in ATTR_SEEN], comp)
    print(f'計: sites {len(sites)} 行・composition {len(comp)} 行 → {a.dir}')
    path = os.path.join(a.dir, 'nameless.tsv')
    if NAMELESS:
        with open(path, 'w', encoding='utf-8', newline='') as f:
            w = csv.DictWriter(f, ['file', 'table', 'plot', 'layer', 'value', 'note'], delimiter='\t', lineterminator='\n')
            w.writeheader()
            w.writerows(NAMELESS)
        print(f'1 回出現の名前の無い値 {len(NAMELESS)} 件を種に含めず {path} に書いた (規則 X53)')
    elif os.path.exists(path):
        os.remove(path)
    if CHECK_STYLE:
        print(f'[check の書き方] 括弧の中の check を check とみたセル {len(CHECK_STYLE)} 個 '
              f'(例: {"・".join(sorted(set(CHECK_STYLE))[:5])})．note は「N: check …」の形にそろえる')


if __name__ == '__main__':
    main()
