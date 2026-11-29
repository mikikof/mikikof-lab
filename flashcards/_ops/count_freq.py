#!/usr/bin/env python3
"""単語帳の語が、問題集と共通テストに何回出てくるかを数え、terms.json の freq と imp を書く。

原本の置き場はこのリポジトリの外なので、道は引数で渡す。標準ライブラリだけで動く（python3 3.9 以上）。
PDF の字は macOS の PDFKit で取る（osascript）。字を取り出した .txt を渡してもよい。

  python3 count_freq.py --terms terms.json \\
      --bf <問題集の問題の docx のフォルダ> --bf <問題集の解答の docx のフォルダ> \\
      --kt R7本試=<PDF> --kt R7追試=<PDF> --kt R8本試=<PDF> --kt R8追試=<PDF> \\
      --detail <明細の JSON の書き出し先> [--write]

数え方
  - 字は NFKC にそろえ、空白を消し、カタカナの語の末尾の長音（サーバー → サーバ）を落としてから比べる。
  - 見出しの語と alt を、長い物から先に数える。数えた字は印を付け、短い語では数えない
    （「標本化周波数」の字は「周波数」「標本化」に数えない）。
  - 英字で始まる・終わる語は、前後に英字が続く所では数えない（HTTP と HTTPS）。
    カタカナで始まる・終わる語は、前後にカタカナが続く所では数えない（コア と スコア）。
  - 問題集の見出しの行（第N章…・p.N ▶…・節の題「NN 題」・思考のステップN …）は数えない。
  - ALIAS の呼び名（全加算器 など）は、対応する語の回数に入れる。値が None の形は、字だけ消してどの語にも数えない。
  - SCOPE の形は、決まった原本でだけ数える（一般の意味でしか出ない原本では数えない）。
  - KT_FIX は、共通テストの PDF の字の層で数字が記号になっている所の手直し（頁を画像にして確かめた物）。
  - EXCLUDE の語は、ほかの語の一部や一般の言葉として出る回数と分けられないので counted を false にする。
    数は明細には残すが、画面には出さない。
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
import zipfile

# 数えない語と理由（画面に数を出さない）
EXCLUDE = {
    '情報': '短い一般の語。ほかの語（情報社会・個人情報など）の一部と、地の文の言葉として出る回数を分けられない',
    'データ': '短い一般の語。地の文の言葉として出る回数を分けられない',
    '知識': '一般の語。用語として出る回数を分けられない',
    '知恵': '一般の語。用語として出る回数を分けられない',
    'メディア': '一般の語。用語として出る回数を分けられない',
    'モラル': '一般の語。情報モラルと分けて数えると、地の文の言葉が混ざる',
    'マナー': '一般の語',
    '匿名': '一般の語。匿名加工情報の一部としても出る',
    '問題': '設問の指示文（次の問題…）に毎回出る',
    '課題': '設問の指示文に出る一般の語',
    '相互理解': '空欄の答えだが一般の語',
    '人数': '空欄の答えだが一般の語',
    '位置関係': '空欄の答えだが一般の語',
    '利便性': '空欄の答えだが一般の語',
    '情報量': '一般の語。情報量の単位など地の文に広く出る',
    '伝達': '空欄の答えだが一般の語',
    '操作性': '空欄の答えだが一般の語',
    '属性': '一般の語。alt属性の一部としても出る',
    '位置': '空欄の答えだが一般の語',
    '時間': '空欄の答えだが一般の語',
    '階層': '空欄の答えだが一般の語',
    'デジタル': '一般の語。ほかの語（デジタル署名など）の一部として出る',
    'アナログ': '一般の語。ほかの語（アナログ信号など）の一部として出る',
    'グラフ': '一般の語。設問の図の呼び名として出る',
    'プログラム': '設問の指示文（次のプログラム…）に毎回出る',
    '入力': '一般の語。設問の文に広く出る',
    '計算': '一般の語。設問の文（計算せよ）に広く出る',
    '出力': '一般の語。設問の文に広く出る',
    '設計': '一般の語',
    '記述': '設問の指示文（次の記述のうち…）に毎回出る',
    '実行': '一般の語。設問の文に広く出る',
    '試験': '一般の語。試験問題などの言葉として出る',
    '要素': '一般の語',
    'アドレス': '短い語。IPアドレス・MACアドレスなどの一部として出る',
    'インターネット': '一般の語。設問の文に広く出る',
    'コア': '短い語',
}

# 数えるときだけ使う別名（画面には出さない）。問題集や共通テストが別の呼び名で書いている物。
# 値が None の形は、字を数えた扱いにして、どの語にも数えない。
ALIAS = {
    '半加算器': '半加算回路',
    '全加算器': '全加算回路',
    'ウイルス': 'コンピュータウイルス',
    'ラスタ': 'ラスタ形式',
    'ベクタ': 'ベクタ形式',
    '論理演算子': '演算子',   # 「論理演算」に数えない
    '電子署名': 'デジタル署名',  # 長い形から数えるので「電子署名法」の字は取られない
    '周期的': None,          # 一般の意味（周期的にずらす）
    '周期性': None,          # 統計の言い方（周期性が見られる）
}

# 見出しの語や alt のうち、決まった原本でだけ数える形。(語, 形): 原本の名（ファイル名か回の名）に当てる正規表現。
# 当たらない原本では、字を数えた扱いにして、どの語にも数えない（ほかの語にも回さない）。
SCOPE = {
    ('伸張', '復元'): r'^$',            # 一般の意味（バックアップから復元・パスワードを復元）だけなので数えない
    ('伸張', '展開'): r'2章07',         # 圧縮の意味で出るのは 2章07 だけ（ほかは「資源を展開」「サービスを展開」）
    ('標本化', 'サンプリング'): r'^(?!.*6章)',  # 6章は統計の標本調査の意味
}

# 共通テストの PDF の字の層で、数字が記号になっている所（頁を画像にして読んで確かめた物）。NFKC の後の字で置き換える。
KT_FIX = {
    'R8本試': [('%進法', '2進法'), ('"進法', '2進法')],
}

TOP = 0.2  # imp ★3 の線: 章の中で問題集の回数が上位 2 割

LATIN = re.compile(r'[A-Za-z]')
KATA = re.compile(r'[ァ-ヺー]')
HEADER = re.compile(r'^(第\d+章|p\.\d+|思考のステップ\d|(0[1-9]|1\d|20)\s+[^\d〈。,、=]+$)')

JXA = r'''
ObjC.import('Quartz');
function run(argv){
  const doc=$.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(argv[0]));
  let out=[];
  for(let i=0;i<doc.pageCount;i++){ out.push(ObjC.unwrap(doc.pageAtIndex(i).string)||''); }
  return out.join('\n');
}
'''


def docx_text(path):
    z = zipfile.ZipFile(path)
    parts = []
    for n in sorted(z.namelist()):
        if not re.match(r'word/(document|footnotes|endnotes)\.xml$', n):
            continue
        x = z.read(n).decode('utf-8')
        x = re.sub(r'<mc:Fallback>.*?</mc:Fallback>', '', x, flags=re.S)   # 図形の字の二重
        x = re.sub(r'<w:del\b.*?</w:del>', '', x, flags=re.S)               # 削除の履歴
        x = re.sub(r'<w:rt>.*?</w:rt>', '', x, flags=re.S)                  # ルビ
        x = re.sub(r'<w:instrText\b.*?</w:instrText>', '', x, flags=re.S)   # フィールドの命令
        x = x.replace('</w:p>', '\n').replace('<w:tab/>', ' ')
        x = re.sub(r'<[^>]+>', '', x)
        x = x.replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"').replace('&apos;', "'").replace('&amp;', '&')
        parts.append(x)
    return '\n'.join(parts)


def pdf_text(path):
    if path.lower().endswith('.txt'):
        with open(path, encoding='utf-8') as f:
            return f.read()
    with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as f:
        f.write(JXA)
        js = f.name
    try:
        r = subprocess.run(['osascript', '-l', 'JavaScript', js, os.path.abspath(path)],
                           capture_output=True, text=True, check=True)
    finally:
        os.unlink(js)
    return r.stdout


def norm(s):
    s = unicodedata.normalize('NFKC', s)
    s = re.sub(r'\s+', '', s)
    # カタカナの並びの末尾の長音を落とす（サーバー → サーバ）
    s = re.sub(r'(?<=[ァ-ヺ])ー(?![ァ-ヺー])', '', s)
    return s


def prep(text, drop_headers):
    lines = []
    for ln in text.split('\n'):
        t = unicodedata.normalize('NFKC', ln).strip()
        if drop_headers and HEADER.match(t):
            continue
        lines.append(ln)
    return norm('\n'.join(lines))


def build_forms(terms):
    """(形, 語の id, 数える原本の正規表現か None) の並び。長い形から"""
    forms = []
    for t in terms:
        seen = set()
        for s in [t['term']] + t['alt']:
            scope = SCOPE.get((t['term'], s))
            for v in (s, s.replace('・', '')):
                k = norm(v)
                if k and k not in seen:
                    seen.add(k)
                    forms.append((k, t['id'], scope))
    ids = {t['term']: t['id'] for t in terms}
    for s, term in ALIAS.items():
        if term and term not in ids:
            continue   # main() で先に止める。検査の小さな語の集まりでは飛ばす
        forms.append((norm(s), ids[term] if term else None, None))
    forms.sort(key=lambda f: -len(f[0]))
    return forms


def boundary_ok(text, i, j, form):
    a = text[i - 1] if i > 0 else ''
    b = text[j] if j < len(text) else ''
    if LATIN.match(form[0]) and a and LATIN.match(a):
        return False
    if LATIN.match(form[-1]) and b and LATIN.match(b):
        return False
    if form[0].isdigit() and a and a.isdigit():
        return False
    if KATA.match(form[0]) and a and KATA.match(a):
        return False
    if KATA.match(form[-1]) and b and KATA.match(b):
        return False
    return True


def count_doc(text, forms, doc=''):
    low = text.lower()
    used = bytearray(len(text))
    out = {}
    for form, tid, *rest in forms:
        scope = rest[0] if rest else None
        if scope is not None and not re.search(scope, doc):
            tid = None
        f = form.lower()
        start = 0
        while True:
            i = low.find(f, start)
            if i < 0:
                break
            j = i + len(f)
            if not any(used[i:j]) and boundary_ok(text, i, j, form):
                for k in range(i, j):
                    used[k] = 1
                if tid is not None:
                    out[tid] = out.get(tid, 0) + 1
                start = j
            else:
                start = i + 1
    return out


def apply_kt_fix(label, text):
    for bad, good in KT_FIX.get(label, []):
        if bad not in text:
            sys.exit('%s の手直し「%s」が字の中にありません（PDF が変わった？）' % (label, bad))
        text = text.replace(bad, good)
    return text


def assign_imp(terms):
    by_ch = {}
    for t in terms:
        if t['freq']['counted']:
            by_ch.setdefault(t['chapter'], []).append(t['freq']['bf'])
    line = {}
    for ch, vals in by_ch.items():
        vals = sorted(vals, reverse=True)
        k = max(1, int(round(len(vals) * TOP)))
        line[ch] = max(1, vals[k - 1])
    for t in terms:
        f = t['freq']
        if f['counted'] and (f['kt'] >= 1 or f['bf'] >= line[t['chapter']]):
            imp = 3
        elif f['counted'] and f['bf'] >= 1:
            imp = 2
        else:
            imp = 1
        if not f['counted'] and t['kind'] == 'yougo':
            imp = max(imp, 2)
        t['imp'] = imp
    return line


def main():
    ap = argparse.ArgumentParser(description='語の出現数を数える')
    ap.add_argument('--terms', required=True)
    ap.add_argument('--bf', action='append', default=[], help='docx のフォルダ（くり返し可）')
    ap.add_argument('--kt', action='append', default=[], help='回の名=PDF か .txt（くり返し可）')
    ap.add_argument('--detail', required=True, help='明細の JSON（公開しない所へ）')
    ap.add_argument('--write', action='store_true', help='terms.json の freq と imp を書き換える')
    a = ap.parse_args()

    with open(a.terms, encoding='utf-8') as f:
        data = json.load(f)
    terms = data['terms']
    names = {t['term'] for t in terms}
    unknown = sorted((set(EXCLUDE) | {v for v in ALIAS.values() if v} | {k[0] for k in SCOPE}) - names)
    alts = {(t['term'], s) for t in terms for s in [t['term']] + t['alt']}
    if set(SCOPE) - alts:
        sys.exit('SCOPE に terms.json に無い形があります: %s' % sorted(set(SCOPE) - alts))
    if unknown:
        sys.exit('EXCLUDE に terms.json に無い語があります: %s' % '・'.join(unknown))
    forms = build_forms(terms)

    detail = {t['id']: {'term': t['term'], 'bf': {}, 'kt': {}} for t in terms}
    nbf = 0
    for d in a.bf:
        files = sorted(x for x in os.listdir(d) if x.endswith('.docx') and not x.startswith('~$'))
        if not files:
            sys.exit('docx がありません: %s' % d)
        for fn in files:
            nbf += 1
            c = count_doc(prep(docx_text(os.path.join(d, fn)), True), forms, fn)
            for tid, n in c.items():
                detail[tid]['bf'][fn] = n
    labels = []
    for spec in a.kt:
        label, path = spec.split('=', 1)
        labels.append(label)
        text = prep(pdf_text(path), False)
        if len(text) < 5000:
            sys.exit('%s の字が少なすぎます（%d 字）。PDF の字が取れていません' % (label, len(text)))
        text = apply_kt_fix(label, text)
        c = count_doc(text, forms, label)
        for tid, n in c.items():
            detail[tid]['kt'][label] = n

    for t in terms:
        dd = detail[t['id']]
        counted = t['term'] not in EXCLUDE
        t['freq'] = {
            'bf': sum(dd['bf'].values()) if counted else 0,
            'kt': sum(dd['kt'].values()) if counted else 0,
            'kt_in': [l for l in labels if dd['kt'].get(l)] if counted else [],
            'counted': counted,
        }
    line = assign_imp(terms)

    rep = {
        'bf_files': nbf, 'kt_labels': labels, 'imp_line_by_chapter': line,
        'excluded': EXCLUDE, 'alias': ALIAS, 'scope': {'%s/%s' % k: v for k, v in SCOPE.items()}, 'kt_fix': KT_FIX, 'top': TOP,
        'terms': [dict(detail[t['id']], id=t['id'], counted=t['freq']['counted'], imp=t['imp'],
                       bf_total=sum(detail[t['id']]['bf'].values()),
                       kt_total=sum(detail[t['id']]['kt'].values())) for t in terms],
    }
    with open(a.detail, 'w', encoding='utf-8') as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    if a.write:
        with open(a.terms, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.write('\n')
    imp = {k: sum(1 for t in terms if t['imp'] == k) for k in (3, 2, 1)}
    print('問題集 %d 本・共通テスト %d 回・語 %d・数えない語 %d・★3 %d ★2 %d ★1 %d・★3 の線 %s' % (
        nbf, len(labels), len(terms), len(EXCLUDE), imp[3], imp[2], imp[1],
        ' '.join('%d章≥%d' % (k, v) for k, v in sorted(line.items()))))


if __name__ == '__main__':
    main()
