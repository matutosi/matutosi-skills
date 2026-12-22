#!/usr/bin/env python3
"""表記ゆれを HTML で 1 件ずつ選び，結果を原稿へ反映する．

  python yure_check.py build config.json -o yure.html   確認用ページを作る
  python yure_check.py apply result.txt [--write]       ページの「結果をコピー」を反映する

config.json の形は ../references/yure_check.md を参照．
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys

KEEP = 'そのまま'
HOLD = '保留'
REWRITE = '別の表現に修正'
HERE = os.path.dirname(os.path.abspath(__file__))

# 文字列を飛ばして，行内の最初の # (コメントの始まり)を探す
_CODE_BEFORE_COMMENT = re.compile(r'''^(?:[^#"'`]|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`[^`]*`)*(?=#)''')
_INLINE = re.compile(r'`[^`]*`|\]\([^)]*\)|\{#[^}]*\}')


def _blank(chars, i, j):
    chars[i:j] = ' ' * (j - i)


def masked_lines(lines, target='body', skip_comment=r'^## '):
    """検索の対象でない文字を空白にした行を返す(桁の位置は変えない)．

    target: 'body' は本文(コード・インラインコード・リンク先・見出しラベル・
    HTML コメント・YAML ヘッダーを除く)，'comment' はコード内の # コメントだけ．
    """
    out = []
    code = html = False
    front = bool(lines) and lines[0].strip() == '---'
    for n, line in enumerate(lines):
        chars = [' '] * len(line)
        if front:
            front = not (n > 0 and line.strip() in ('---', '...'))
        elif not html and line.lstrip().startswith(('```', '~~~')):
            code = not code
        elif code:
            if target == 'comment':
                m = _CODE_BEFORE_COMMENT.match(line)
                if m and not (skip_comment and re.match(skip_comment, line[m.end():])):
                    chars[m.end():] = line[m.end():]
        elif target == 'body':
            chars = list(line)
            for m in _INLINE.finditer(line):
                _blank(chars, m.start(), m.end())
            i = 0
            while i < len(line):
                if html or (line.startswith('<!--', i) and chars[i] != ' '):
                    end = line.find('-->', i)
                    j = len(line) if end < 0 else end + 3
                    _blank(chars, i, j)
                    html = end < 0
                    i = j
                else:
                    i += 1
        out.append(''.join(chars))
    return out


def read_lines(path):
    with open(path, encoding='utf-8', newline='') as f:
        return f.read().split('\n')


def load(config, base):
    names = []
    for pattern in config['files']:
        names += sorted(glob.glob(os.path.join(base, pattern)))
    skip = {os.path.normpath(p) for e in config.get('exclude', [])
            for p in glob.glob(os.path.join(base, e))}
    files = {}
    for path in dict.fromkeys(os.path.normpath(p) for p in names):
        if path in skip:
            continue
        lines = [x.rstrip('\r') for x in read_lines(path)]
        name = os.path.relpath(path, base).replace(os.sep, '/')
        files[name] = (lines, masked_lines(lines, config.get('target', 'body'),
                                           config.get('skip_comment', r'^## ')))
    return files


def convert(hit, variants, label):
    """hit の表記を label の表記へ．stem が無く機械で直せないときは None．"""
    src = next(v for v in variants if v['label'] == hit['variant'])
    dst = next(v for v in variants if v['label'] == label)
    if src is dst:
        return hit['m']
    if 'stem' not in src or 'stem' not in dst or src['stem'] not in hit['m']:
        return None
    return hit['m'].replace(src['stem'], dst['stem'], 1)


def matches(group, hit):
    """group の条件(variant・at・match)をすべて満たすか．条件が無ければ真．"""
    if 'variant' in group and hit['variant'] not in group['variant']:
        return False
    if 'at' in group:
        here = f"{hit['file']}:{hit['line']}"
        if here not in group['at'] and f"{here}:{hit['col']}" not in group['at']:
            return False
    if 'match' in group:
        if not re.search(group['match'], f"{hit['a']}|{hit['m']}|{hit['b']}"):
            return False
    return True


def collect(config, files):
    """項目ごと・用法ごとの該当箇所を集める．"""
    items = []
    for number, item in enumerate(config['items'], 1):
        no = str(item.get('no', number))
        variants = item['variants']
        hits, seen = [], set()
        for v in variants:
            for name, (lines, masked) in files.items():
                for i, text in enumerate(masked):
                    for x in re.finditer(v['pattern'], text):
                        a, b = x.span()
                        if a == b or (name, i, a, b) in seen:
                            continue
                        seen.add((name, i, a, b))
                        raw = lines[i]
                        hits.append({'file': name, 'line': i + 1, 'col': a, 'variant': v['label'],
                                     'm': raw[a:b], 'a': raw[max(0, a - 32):a], 'b': raw[b:b + 32]})
        hits.sort(key=lambda h: (h['file'], h['line'], h['col']))
        groups = list(item.get('groups', []))
        rest = {'name': 'それ以外' if groups else 'すべて', 'rec': item.get('rec', KEEP)}
        subs = [dict(g, hits=[]) for g in groups + [rest]]
        for h in hits:
            next(s for s in subs if matches(s, h))['hits'].append(h)
        subs = [s for s in subs if s['hits']]
        out = []
        for k, s in enumerate(subs):
            labels = [v['label'] for v in variants]
            props = []
            for p in s.get('props', []):
                name, line = p['at'].rsplit(':', 1)
                raw = files[name][0][int(line) - 1]
                if raw.count(p['old']) != 1:
                    raise SystemExit(f"props の old が 1 か所に定まりません: {p['at']} {p['old']}")
                a = raw.index(p['old'])
                props.append({'file': name, 'line': int(line), 'col': a, 'old': p['old'],
                              'a': raw[:a], 'b': raw[a + len(p['old']):], 'alts': p['alts']})
            rec = s.get('rec', KEEP)
            if rec not in labels + [KEEP, HOLD, REWRITE]:
                raise SystemExit(f"rec が不正です: {item['title']} {rec}")
            for h in s['hits']:
                h['to'] = {x: convert(h, variants, x) for x in labels}
            choices = [rec] + (labels if len(labels) > 1 else []) + [REWRITE, KEEP, HOLD]
            out.append({'id': no + (chr(ord('a') + k) if len(subs) > 1 else ''),
                        'name': s['name'], 'why': s.get('why', ''), 'choices': list(dict.fromkeys(choices)),
                        'props': props, 'hits': s['hits']})
        if out:
            items.append({'no': no, 'title': item['title'], 'subs': out})
    return items


def build(config_path, output):
    with open(config_path, encoding='utf-8') as f:
        config = json.load(f)
    base = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(config_path)),
                                         config.get('base', '.')))
    items = collect(config, load(config, base))
    key = hashlib.sha1(os.path.abspath(output).encode('utf-8')).hexdigest()[:10]
    data = {'title': config.get('title', '表記ゆれの確認'), 'key': key, 'root': base.replace(os.sep, '/'),
            'answers': config.get('answers', {}), 'items': items}
    with open(os.path.join(HERE, 'yure_template.html'), encoding='utf-8') as f:
        html = f.read()
    html = html.replace('__DATA__', json.dumps(data, ensure_ascii=False).replace('</', '<\\/'))
    with open(output, 'w', encoding='utf-8', newline='\n') as f:
        f.write(html)
    subs = [s for i in items for s in i['subs']]
    print(f"{len(items)} 項目 {len(subs)} 行 {sum(len(s['hits']) for s in subs)} か所 -> {output}")


_EDIT = re.compile(r'^\s*@(.+?):(\d+):(\d+) (".*") => (".*")\s*$')
_BASE = re.compile(r'^base: (.+?)\s*$', re.M)


def parse_result(text):
    edits = []
    for line in text.split('\n'):
        m = _EDIT.match(line)
        if m:
            old, new = json.loads(m.group(4)), json.loads(m.group(5))
            edits.append((m.group(1), int(m.group(2)), int(m.group(3)), old, new))
        elif line.lstrip().startswith('@'):
            raise SystemExit(f'読めない行があります: {line}')
    return edits


def apply_edits(edits, base):
    """(直した後の行, 失敗の一覧, 省いた数) を返す．大きい範囲に含まれる修正は省く．"""
    by_line = {}
    for name, line, col, old, new in dict.fromkeys(edits):
        by_line.setdefault((name, line), []).append((col, col + len(old), old, new))
    changed, errors, dropped, cache = {}, [], 0, {}
    for (name, line), es in by_line.items():
        if name not in cache:
            cache[name] = read_lines(os.path.join(base, name))
        lines = cache[name]
        raw = lines[line - 1] if line <= len(lines) else ''
        keep = []
        for e in sorted(es, key=lambda e: (e[0], -e[1])):
            if raw[e[0]:e[1]] != e[2]:
                errors.append(f'{name}:{line} 原稿が変わっています: {e[2]}')
            elif keep and e[1] <= keep[-1][1]:
                if e[0] == keep[-1][0] and e[1] == keep[-1][1]:
                    errors.append(f'{name}:{line} 同じ箇所に 2 通りの修正があります: {e[2]}')
                dropped += 1
            elif keep and e[0] < keep[-1][1]:
                errors.append(f'{name}:{line} 修正の範囲が一部だけ重なっています: {e[2]}')
            else:
                keep.append(e)
        for a, b, _, new in reversed(keep):
            raw = raw[:a] + new + raw[b:]
        changed.setdefault(name, {})[line] = raw
    return changed, errors, dropped


def apply(result_path, base, write):
    with open(result_path, encoding='utf-8-sig') as f:
        text = f.read().replace('\r', '')
    if base is None:
        m = _BASE.search(text)
        if not m:
            raise SystemExit('base が分かりません．--base で原稿のフォルダを指定してください')
        base = m.group(1)
    edits = parse_result(text)
    changed, errors, dropped = apply_edits(edits, base)
    if errors:
        print('\n'.join(errors))
        raise SystemExit(f'{len(errors)} 件の問題があるので，何も書き換えていません')
    print(f'修正 {len(edits)} 件，{sum(map(len, changed.values()))} 行，{len(changed)} ファイル'
          + (f' (ほかの修正に含まれる {dropped} 件は省略)' if dropped else ''))
    if not write:
        print('確認だけです．書き込むには --write を付けます')
        return
    for name, new in changed.items():
        path = os.path.join(base, name)
        lines = read_lines(path)
        for n, text in new.items():
            lines[n - 1] = text + ('\r' if lines[n - 1].endswith('\r') and not text.endswith('\r') else '')
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write('\n'.join(lines))
    print('書き込みました')


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='command', required=True)
    b = sub.add_parser('build')
    b.add_argument('config')
    b.add_argument('-o', '--output', default='yure.html')
    a = sub.add_parser('apply')
    a.add_argument('result')
    a.add_argument('--base')
    a.add_argument('--write', action='store_true')
    args = p.parse_args(argv)
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, 'reconfigure'):
            s.reconfigure(encoding='utf-8')
    if args.command == 'build':
        build(args.config, args.output)
    else:
        apply(args.result, args.base, args.write)


if __name__ == '__main__':
    main()
