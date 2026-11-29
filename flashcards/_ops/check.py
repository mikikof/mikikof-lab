#!/usr/bin/env python3
"""単語帳の出荷の門。

  python3 check.py                                  # terms.json と ../index.html を確かめる
  python3 check.py --data X.json --html Y.html
  python3 check.py --selftest --workdir DIR          # 写しを壊して、門が鳴ることを確かめる

確かめること:
  1. 語の正本の形（build.validate と同じ）。埋め込んだデータが正本と同じ
  2. 外部の読み込み 0（src・href・CSS の url()・@import・fetch など）
  3. 禁止語 0（文章トーン・励まし・宣伝。「頻出」「よく出る」は数え方の説明と決まった札の外で 0。学校名・人名・「先生」・手元の道）
  4. 注記（<!-- -->）と日付 0
  5. 見た目の決まり（影・グラデーション・antialiased なし。字は 12px 以上。色の組み合わせのコントラスト 4.5 以上）
  6. 必要な要素（下のタブ 5 つ・範囲の札・データの入れ物・一覧へのリンク）
  7. 各 <script> が node --check を通る
  8. ファイルは 700KB 以下
stdlib だけで動く（python3 3.9 以上）。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build  # noqa: E402

MAX_BYTES = 700 * 1024
TABS = ['home', 'card', 'red', 'test', 'dict']
BANNED = ['やってみよう', 'やってみましょう', '頑張ろう', '頑張りましょう', 'がんばろう', 'がんばりましょう', 'しっかり', 'ぜひ',
          '深掘り', '詰め込', '満載', '凝縮', '余すところなく', '立体化', '紐解', 'ひもと', '学びのハブ', '別のかたちで',
          'いかがでしょう', 'さあ、', 'さあ!', 'さあ！', 'マスターしよう', '完璧', '最強', '一気に覚え']
PEOPLE = ['先生', '栄東', '埼玉栄', '平成国際', '青山学院', '青学', '東進', '小船', '幹生', 'mikio', 'Mikio', 'kofune', 'Kofune']
FREQ_WORDS = ['頻出', 'よく出る', 'よく出て', 'よく問われる']
FREQ_ALLOWED = ['頻出順']          # 並びの札（本人の決めた名前）
PATH_LEAK = ['/' + 'Users/',   # 字を分けて書く（この台本自身が手元の道の検索に当たらないように）
             r'/private/tmp', r'C:\\Users', r'my-company', r'scratchpad', r'_source']
# 色の組み合わせ（字の色, 地の色）。どれも 4.5:1 以上
CONTRAST_PAIRS = [('--ink', '--bg'), ('--ink-2', '--bg'), ('--ink-3', '--bg'), ('--ink', '--panel'), ('--ink-2', '--panel'),
                  ('--ink-3', '--panel'), ('--ink-2', '--panel-2')] + \
    [('--c%d-ink' % i, '--c%d' % i) for i in range(1, 7)] + [('--c%d-ink' % i, '--bg') for i in range(1, 7)] + \
    [('--ink', '--c%d' % i) for i in range(1, 7)] + [('--ink-2', '--c%d' % i) for i in range(1, 7)] + \
    [('--ok-ink', '--ok'), ('--amb-ink', '--amb'), ('--ng-ink', '--ng'), ('--ok-ink', '--bg'), ('--ng-ink', '--bg'),
     ('#ffffff', '--ink'), ('#ffffff', '--c1-ink'), ('--c1-ink', '--c1')]


def lum(hexc):
    h = hexc.lstrip('#')
    if len(h) == 3:
        h = ''.join(c * 2 for c in h)
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    la, lb = lum(a), lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def css_vars(html):
    m = re.search(r':root\s*\{(.*?)\}', html, re.S)
    out = {}
    if m:
        for k, v in re.findall(r'(--[\w-]+)\s*:\s*(#[0-9a-fA-F]{3,6})\b', m.group(1)):
            out[k] = v
    return out


def scripts(html):
    """(属性, 中身) の並び"""
    return re.findall(r'<script([^>]*)>(.*?)</script>', html, re.S)


def check_html(html_path, data, node=None):
    errs = []
    raw = open(html_path, 'rb').read()
    if len(raw) > MAX_BYTES:
        errs.append('大きさ: %d バイト（%d 以下にします）' % (len(raw), MAX_BYTES))
    html = raw.decode('utf-8')

    # 1. 埋め込んだデータ
    blocks = [(a, b) for a, b in scripts(html) if 'application/json' in a]
    if len(blocks) != 1 or 'id="terms"' not in blocks[0][0]:
        errs.append('データの入れ物 <script type="application/json" id="terms"> が 1 つではありません')
        emb = None
    else:
        try:
            emb = json.loads(blocks[0][1])
        except ValueError as e:
            errs.append('埋め込んだデータが JSON として読めません: %s' % e)
            emb = None
    if emb is not None and data is not None:
        e2, _ = build.validate(dict(emb, **{}))
        if e2:
            errs.append('埋め込んだデータの形: ' + '; '.join(e2[:5]))
        want = json.loads(build.embed_json(data).replace('<\\/', '</'))
        if emb != want:
            errs.append('埋め込んだデータが正本と違います（build し直す）')

    # 2. 外部の読み込み
    ext = [
        (r'''<(?:script|img|iframe|video|audio|source|embed|object|link)\b[^>]*\s(?:src|href|data|srcset|poster)\s*=\s*["']?\s*(?:https?:)?//''', '外部の src/href'),
        (r'''<link\b[^>]*rel\s*=\s*["']?(?:stylesheet|preload|preconnect|dns-prefetch|modulepreload|icon)''', '<link> の読み込み'),
        (r'@import', 'CSS の @import'),
        (r'url\(\s*["\']?\s*(?:https?:)?//', 'CSS の外部 url()'),
        (r'\bfetch\s*\(', 'fetch()'), (r'XMLHttpRequest', 'XMLHttpRequest'), (r'\bimport\s*\(', 'import()'),
        (r'new\s+(?:Worker|WebSocket|EventSource)\b', 'Worker/WebSocket'), (r'sendBeacon', 'sendBeacon'),
        (r'<script\b[^>]*\bsrc\s*=', '<script src>'),
    ]
    for pat, name in ext:
        for m in re.finditer(pat, html, re.I):
            errs.append('外部の読み込み（%s）: %s' % (name, html[m.start():m.start() + 80].replace('\n', ' ')))
    for m in re.finditer(r'''<a\b[^>]*href\s*=\s*["']([^"']*)''', html, re.I):
        if m.group(1) != '../joho1/':
            errs.append('リンク先が決まった物ではありません: %s' % m.group(1))

    # 3. 禁止語
    note = (data or emb or {}).get('freq_note', '') if (data or emb) else ''
    note_js = json.dumps(note, ensure_ascii=False)[1:-1] if note else ''
    scan = html
    if note_js:
        scan = scan.replace(note_js, '')
    if note:
        scan = scan.replace(note, '')
    for w in BANNED:
        for m in re.finditer(re.escape(w), scan):
            errs.append('禁止語「%s」: …%s…' % (w, scan[max(0, m.start() - 20):m.end() + 20].replace('\n', ' ')))
    for w in PEOPLE:
        for m in re.finditer(re.escape(w), scan):
            errs.append('学校名・人名「%s」: …%s…' % (w, scan[max(0, m.start() - 20):m.end() + 20].replace('\n', ' ')))
    scan_f = scan
    for a in FREQ_ALLOWED:
        scan_f = scan_f.replace(a, '')
    for w in FREQ_WORDS:
        for m in re.finditer(re.escape(w), scan_f):
            errs.append('「%s」は数え方の説明と並びの札の外で使いません: …%s…' % (w, scan_f[max(0, m.start() - 20):m.end() + 20].replace('\n', ' ')))
    for p in PATH_LEAK:
        if re.search(p, html):
            errs.append('手元の道・作業の名前「%s」が入っています' % p.replace('\\\\', '\\'))

    # 4. 注記と日付
    if '<!--' in html:
        errs.append('HTML の注記 <!-- --> が残っています')
    for m in re.finditer(r'(?<!\d)20\d\d[-/.年]\s?\d{1,2}[-/.月]\s?\d{1,2}', html):
        errs.append('日付が入っています: %s' % m.group(0))

    # 5. 見た目の決まり
    styles = '\n'.join(re.findall(r'<style[^>]*>(.*?)</style>', html, re.S))
    inline = ' '.join(re.findall(r'''style\s*=\s*["']([^"']*)''', html))
    css = styles + '\n' + inline
    for pat, name in [(r'box-shadow\s*:\s*(?!none)', '影 box-shadow'), (r'text-shadow\s*:\s*(?!none)', '影 text-shadow'),
                      (r'gradient\s*\(', 'グラデーション'), (r'-webkit-font-smoothing\s*:\s*antialiased', 'antialiased'),
                      (r'filter\s*:\s*drop-shadow', '影 drop-shadow'), (r'@font-face', 'Web フォント')]:
        if re.search(pat, css, re.I):
            errs.append('見た目の決まり: %s を使っています' % name)
    for m in re.finditer(r'font-size\s*:\s*([\d.]+)px', css):
        if float(m.group(1)) < 12:
            errs.append('字が小さすぎます: font-size %spx' % m.group(1))
    if not re.search(r'body\s*\{[^}]*font-weight\s*:\s*500', styles):
        errs.append('本文の font-weight が 500 ではありません')
    if 'prefers-reduced-motion' not in styles:
        errs.append('prefers-reduced-motion の決まりがありません')
    if ':focus-visible' not in styles:
        errs.append(':focus-visible の輪がありません')
    vs = css_vars(html)
    for a, b in CONTRAST_PAIRS:
        ca = a if a.startswith('#') else vs.get(a)
        cb = b if b.startswith('#') else vs.get(b)
        if not ca or not cb:
            errs.append('色の変数がありません: %s / %s' % (a, b))
            continue
        r = contrast(ca, cb)
        if r < 4.5:
            errs.append('コントラスト不足: %s(%s) と %s(%s) は %.2f:1' % (a, ca, b, cb, r))

    # 6. 必要な要素
    for t in TABS:
        if not re.search(r'<button[^>]*class="tab"[^>]*data-tab="%s"' % t, html):
            errs.append('下のタブ「%s」がありません' % t)
        if not re.search(r'<section[^>]*data-view="%s"' % t, html):
            errs.append('「%s」の画面の入れ物がありません' % t)
    if len(re.findall(r'class="tab"', html)) != 5:
        errs.append('下のタブが 5 つではありません')
    for sel, name in [('id="scopeLabel"', '範囲の札'), ('href="../joho1/"', '情報Ⅰの一覧へのリンク'), ('<title>情報Ⅰ 単語帳</title>', '題'),
                      ('name="viewport"', 'viewport'), ('lang="ja"', 'lang')]:
        if sel not in html:
            errs.append('%s がありません' % name)
    if '/*__TERMS__*/' in html:
        errs.append('データが差し込まれていません（/*__TERMS__*/ が残っています）')

    # 7. node --check
    node = node or shutil.which('node') or (os.path.expanduser('~/.local/bin/node') if os.path.exists(os.path.expanduser('~/.local/bin/node')) else None)
    js = [b for a, b in scripts(html) if 'application/json' not in a]
    if not js:
        errs.append('<script> がありません')
    if not node:
        errs.append('node が見つかりません（node --check を回せません）')
    else:
        with tempfile.TemporaryDirectory() as td:
            for i, src in enumerate(js):
                p = os.path.join(td, 's%d.js' % i)
                with open(p, 'w', encoding='utf-8') as f:
                    f.write(src)
                r = subprocess.run([node, '--check', p], capture_output=True, text=True)
                if r.returncode != 0:
                    msg = [ln for ln in (r.stderr or r.stdout).splitlines() if 'Error' in ln][:1] or (r.stderr or r.stdout).strip().splitlines()[-1:]
                    errs.append('node --check（%d 本目の script）: %s' % (i + 1, msg[0] if msg else '?'))
    return errs


def run(data_path, html_path, quiet=False):
    errs = []
    data = None
    try:
        with open(data_path, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        errs.append('正本が読めません: %s' % e)
    if data is not None:
        e1, w1 = build.validate(data)
        errs += ['正本の形: ' + e for e in e1]
        if not quiet:
            for w in w1:
                print('注意: ' + w)
    if not os.path.exists(html_path):
        errs.append('HTML がありません: %s' % html_path)
    else:
        errs += check_html(html_path, data if data is not None and not errs else data)
    return errs


def selftest(workdir, data_path, html_path):
    """正しい写しが通り、壊した写しがそれぞれ鳴ることを確かめる"""
    os.makedirs(workdir, exist_ok=True)
    base_html = open(html_path, encoding='utf-8').read()
    base_data = json.load(open(data_path, encoding='utf-8'))
    ok_errs = run(data_path, html_path, quiet=True)
    print('壊す前: %s' % ('通る' if not ok_errs else '鳴る ' + str(ok_errs[:3])))
    if ok_errs:
        return 1

    def html_case(name, fn):
        return name, (lambda: fn(base_html)), None

    def data_case(name, fn):
        return name, None, (lambda: fn(json.loads(json.dumps(base_data))))

    def dup_id(d):
        d['terms'][1]['id'] = d['terms'][0]['id']; return d

    def bad_conf(d):
        d['terms'][0]['confuse'] = [999999]; return d

    def dup_legacy(d):
        lid = next(t['legacy_ids'][0] for t in d['terms'] if t['legacy_ids'])
        t2 = next(t for t in d['terms'] if not t['legacy_ids'])
        t2['legacy_ids'] = [lid]; return d

    def miss_def(d):
        del d['terms'][2]['def']; return d

    def bad_point(d):
        d['terms'][0]['point'] = 9999; return d

    cases = [
        html_case('外部の script', lambda h: h.replace('</head>', '<script src="https://cdn.example.com/x.js"></script></head>')),
        html_case('Web フォント', lambda h: h.replace('</head>', '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Noto+Sans+JP"></head>')),
        html_case('CSS の外部 url', lambda h: h.replace('body{', 'body{background-image:url(https://x.example/a.png);', 1)),
        html_case('fetch', lambda h: h.replace("'use strict';\n  var C", "'use strict';\n  fetch('x');\n  var C", 1)),
        html_case('禁止語 しっかり', lambda h: h.replace('めくって<wbr>覚えます', 'しっかり<wbr>覚えます')),
        html_case('頻出の言い切り', lambda h: h.replace('並べて<wbr>読みます', '頻出の語から<wbr>読みます')),
        html_case('よく出る', lambda h: h.replace('確認テストです', 'よく出る語の<wbr>確認テストです')),
        html_case('先生', lambda h: h.replace('隠した<wbr>一覧で', '先生の<wbr>一覧で')),
        html_case('学校名', lambda h: h.replace('情報Ⅰ 単語帳</h1>', '栄東 情報Ⅰ 単語帳</h1>')),
        html_case('手元の道', lambda h: h.replace('<main id="main">', '<main id="main" data-x="/' + 'Users/someone/x">')),
        html_case('注記', lambda h: h.replace('<main id="main">', '<!-- memo --><main id="main">')),
        html_case('日付', lambda h: h.replace('<main id="main">', '<main id="main" data-d="2026-11-27">')),
        html_case('影', lambda h: h.replace('.card{position:relative;', '.card{box-shadow:0 4px 8px #000;position:relative;')),
        html_case('グラデーション', lambda h: h.replace('.today{', '.today{background:linear-gradient(#fff,#eee);')),
        html_case('antialiased', lambda h: h.replace('body{margin:0;', 'body{-webkit-font-smoothing:antialiased;margin:0;')),
        html_case('小さい字', lambda h: h.replace('.tab{min-height', '.tab{font-size:10px;min-height')),
        html_case('コントラスト不足', lambda h: h.replace('--ink-3:#5f6670;', '--ink-3:#b0b4ba;')),
        html_case('タブが 4 つ', lambda h: re.sub(r'<button class="tab" type="button" data-tab="test">.*?</button>', '', h, flags=re.S)),
        html_case('範囲の札がない', lambda h: h.replace('id="scopeLabel"', 'id="scopeLabelX"')),
        html_case('JS の書き損じ', lambda h: h.replace("function today() {", "function today( {", 1)),
        html_case('大きすぎる', lambda h: h.replace('</body>', '<p hidden>' + ('あ' * 260000) + '</p></body>')),
        html_case('データが違う', lambda h: h.replace('"term":"データ"', '"term":"でーた"', 1)),
        html_case('データが入っていない', lambda h: re.sub(r'(<script type="application/json" id="terms">).*?(</script>)', r'\1/*__TERMS__*/\2', h, flags=re.S)),
        data_case('id の重複', dup_id),
        data_case('confuse の id がない', bad_conf),
        data_case('legacy_ids の重複', dup_legacy),
        data_case('項目の欠け', miss_def),
        data_case('point がない', bad_point),
    ]
    fails = 0
    for name, hf, df in cases:
        hp = os.path.join(workdir, 'case.html')
        dp = os.path.join(workdir, 'case.json')
        if hf:
            new = hf()
            if new == base_html:
                print('  [作れず] %s（壊す置き換えが当たりません）' % name); fails += 1; continue
            open(hp, 'w', encoding='utf-8').write(new)
            shutil.copy(data_path, dp)
        else:
            json.dump(df(), open(dp, 'w', encoding='utf-8'), ensure_ascii=False)
            shutil.copy(html_path, hp)
        e = run(dp, hp, quiet=True)
        print('  [%s] %s%s' % ('鳴る' if e else '鳴らない', name, '' if not e else ' … ' + e[0][:70]))
        if not e:
            fails += 1
    print('壊した %d 件のうち鳴った %d 件' % (len(cases), len(cases) - fails))
    return 1 if fails else 0


def main():
    ap = argparse.ArgumentParser(description='単語帳の出荷の門')
    ap.add_argument('--data', default=build.DEF_DATA)
    ap.add_argument('--html', default=build.DEF_OUT)
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--workdir', default=None)
    a = ap.parse_args()
    if a.selftest:
        wd = a.workdir or tempfile.mkdtemp(prefix='tango-break-')
        sys.exit(selftest(wd, a.data, a.html))
    errs = run(a.data, a.html)
    for e in errs:
        print('NG ' + e)
    print('OK（%s）' % os.path.basename(a.html) if not errs else 'NG %d 件' % len(errs))
    sys.exit(1 if errs else 0)


if __name__ == '__main__':
    main()
