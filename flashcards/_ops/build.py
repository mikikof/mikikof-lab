#!/usr/bin/env python3
"""単語帳の画面を組む。

terms.json（語の正本）を読み、形を確かめ、app.html（画面の型）の /*__TERMS__*/ に差し込んで書き出す。
stdlib だけで動く（python3 3.9 以上）。同じ入力からは同じ出力になる。

  python3 build.py                      # terms.json → ../index.html
  python3 build.py --data X.json --out Y.html
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEF_DATA = os.path.join(HERE, 'terms.json')
DEF_OUT = os.path.join(HERE, '..', 'index.html')
TEMPLATE = os.path.join(HERE, 'app.html')
MARK = '/*__TERMS__*/'

TERM_KEYS = {
    'id': int, 'term': str, 'yomi': str, 'alt': list, 'en': str, 'point': int, 'points': list,
    'chapter': int, 'sub': str, 'no': str, 'kind': str, 'def': str, 'q': str, 'group': str,
    'confuse': list, 'imp': int, 'freq': dict, 'legacy_ids': list,
}
TOP_KEYS = {'version': int, 'storage_key': str, 'legacy_storage_key': str, 'chapters': list,
            'points': list, 'freq_note': str, 'terms': list}
# 画面に要らない項目（出典・迷った点・日付）は埋め込まない
DROP_TERM_KEYS = ('src', 'note')
DROP_TOP_KEYS = ('updated',)


def validate(data):
    """形を確かめる。(errors, warnings) を返す。"""
    err, warn = [], []
    if not isinstance(data, dict):
        return ['最上位が object ではありません'], warn
    for k, ty in TOP_KEYS.items():
        if k not in data:
            err.append('最上位に %s がありません' % k)
        elif not isinstance(data[k], ty) or isinstance(data[k], bool):
            err.append('最上位の %s の型が違います' % k)
    if err:
        return err, warn
    chs = {}
    for c in data['chapters']:
        if not isinstance(c, dict) or not isinstance(c.get('no'), int) or not str(c.get('title', '')).strip():
            err.append('chapters の形が違います: %r' % (c,))
            continue
        if c['no'] in chs:
            err.append('章 %d が重複しています' % c['no'])
        chs[c['no']] = c
    pts = {}
    for p in data['points']:
        if not isinstance(p, dict) or not isinstance(p.get('no'), int) or not isinstance(p.get('chapter'), int) \
                or not str(p.get('title', '')).strip():
            err.append('points の形が違います: %r' % (p,))
            continue
        if p['no'] in pts:
            err.append('POINT %d が重複しています' % p['no'])
        if p['chapter'] not in chs:
            err.append('POINT %d の章 %d が chapters にありません' % (p['no'], p['chapter']))
        pts[p['no']] = p
    ids = {}
    legacy_seen = {}
    for i, t in enumerate(data['terms']):
        where = 'terms[%d]' % i
        if not isinstance(t, dict):
            err.append('%s が object ではありません' % where)
            continue
        if isinstance(t.get('id'), int):
            where = 'id %d' % t['id']
        for k, ty in TERM_KEYS.items():
            if k not in t:
                err.append('%s: %s がありません' % (where, k))
            elif not isinstance(t[k], ty) or (ty is int and isinstance(t[k], bool)):
                err.append('%s: %s の型が違います' % (where, k))
        if any(e.startswith(where + ':') for e in err):
            continue
        if t['id'] < 1:
            err.append('%s: id は 1 以上にします' % where)
        if t['id'] in ids:
            err.append('%s: id が重複しています' % where)
        ids[t['id']] = t
        for k in ('term', 'def', 'q'):
            if not t[k].strip():
                err.append('%s: %s が空です' % (where, k))
        if t['kind'] not in ('yougo', 'extra'):
            err.append('%s: kind は yougo か extra です' % where)
        if t['imp'] not in (1, 2, 3):
            err.append('%s: imp は 1・2・3 のどれかです' % where)
        if t['point'] not in pts:
            err.append('%s: point %d が points にありません' % (where, t['point']))
        elif pts[t['point']]['chapter'] != t['chapter']:
            err.append('%s: chapter %d が POINT %d の章と違います' % (where, t['chapter'], t['point']))
        if t['point'] not in t['points']:
            err.append('%s: points に point が入っていません' % where)
        for p in t['points']:
            if p not in pts:
                err.append('%s: points の %r が points にありません' % (where, p))
        for a in t['alt']:
            if not isinstance(a, str) or not a.strip():
                err.append('%s: alt に空か文字でない物があります' % where)
        f = t['freq']
        for k in ('bf', 'kt'):
            if not isinstance(f.get(k), int) or isinstance(f.get(k), bool) or f.get(k) < 0:
                err.append('%s: freq.%s は 0 以上の整数です' % (where, k))
        if not isinstance(f.get('kt_in'), list):
            err.append('%s: freq.kt_in がありません' % where)
        if not isinstance(f.get('counted'), bool):
            err.append('%s: freq.counted は true か false です' % where)
        for lid in t['legacy_ids']:
            if not isinstance(lid, int) or isinstance(lid, bool) or lid < 1:
                err.append('%s: legacy_ids の %r は 1 以上の整数です' % (where, lid))
            elif lid in legacy_seen:
                err.append('%s: legacy_ids の %d が id %d と重複しています' % (where, lid, legacy_seen[lid]))
            else:
                legacy_seen[lid] = t['id']
        if not t['q'].rstrip().endswith('。'):
            warn.append('%s: q が「。」で終わっていません' % where)
        if len(t['term']) >= 2 and t['term'] in t['def']:
            warn.append('%s: def に語そのもの「%s」が入っています' % (where, t['term']))
        if len(t['term']) >= 2 and t['term'] in t['q']:
            warn.append('%s: q に語そのもの「%s」が入っています' % (where, t['term']))
    for tid, t in ids.items():
        if not isinstance(t.get('confuse'), list):
            continue
        for c in t['confuse']:
            if not isinstance(c, int) or isinstance(c, bool):
                err.append('id %d: confuse の %r が整数ではありません' % (tid, c))
            elif c == tid:
                err.append('id %d: confuse に自分が入っています' % tid)
            elif c not in ids:
                err.append('id %d: confuse の id %d がありません' % (tid, c))
    order = [t['id'] for t in data['terms'] if isinstance(t, dict) and isinstance(t.get('id'), int)]
    if order != sorted(order):
        warn.append('terms が id の順に並んでいません（出力では並べ直します）')
    return err, warn


def embed_json(data):
    out = {k: v for k, v in data.items() if k not in DROP_TOP_KEYS}
    terms = []
    for t in sorted(data['terms'], key=lambda x: x['id']):
        terms.append({k: v for k, v in t.items() if k not in DROP_TERM_KEYS})
    out['terms'] = terms
    s = json.dumps(out, ensure_ascii=False, separators=(',', ':'))
    # <script> の中で閉じタグや注記に見えないようにする（JSON として同じ値）
    return s.replace('</', '<\\/').replace('<!--', '<\\u0021--')


def build(data_path, out_path, template=TEMPLATE, quiet=False):
    with open(data_path, encoding='utf-8') as f:
        data = json.load(f)
    err, warn = validate(data)
    for w in warn:
        if not quiet:
            print('注意: ' + w, file=sys.stderr)
    if err:
        for e in err:
            print('誤り: ' + e, file=sys.stderr)
        return 1
    with open(template, encoding='utf-8') as f:
        tpl = f.read()
    if tpl.count(MARK) != 1:
        print('誤り: app.html の %s が 1 か所ではありません' % MARK, file=sys.stderr)
        return 1
    html = tpl.replace(MARK, embed_json(data))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(html)
    if not quiet:
        print('書き出しました: %s（%d 語・%d バイト）' % (out_path, len(data['terms']), len(html.encode('utf-8'))))
    return 0


def main():
    ap = argparse.ArgumentParser(description='単語帳の画面を組む')
    ap.add_argument('--data', default=DEF_DATA)
    ap.add_argument('--out', default=DEF_OUT)
    a = ap.parse_args()
    sys.exit(build(a.data, a.out))


if __name__ == '__main__':
    main()
