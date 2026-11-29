#!/usr/bin/env python3
"""情報Ⅰの一覧(joho1/)へ戻るリンクを、学習ノート(lectures)・ベストフィット(practices)・
Turtle Lab(turtle-lab)・サブネットマスク特講(subnet-mask)の頁に差し込む。

差し込むのは印で囲んだ塊だけ。教材の中身には触れない。
  lectures・practices
    HTML: <!-- joho1-hub:start --> 〜 <!-- joho1-hub:end -->（行頭から書き、改行まで含めて 1 塊）
    CSS : /* joho1-hub:start */ 〜 /* joho1-hub:end */（</head> の直前の </style> の前）
  turtle-lab・subnet-mask（用意された 1 本をそのまま置いた頁）
    HTML: <!-- joho1-hub:start --> 〜 <!-- joho1-hub:end --> を 2 つ（</head> の前に <style>、<body> の直後に帯）。
          前の改行 1 つまでが塊なので、塊を外すと置いた 1 本と 1 バイトも違わない。
          改行は頁のもの（LF か CRLF）に合わせ、</style> の形・前後の改行・最後の改行の有無には頼らない。

使い方（python3 3.9 の標準ライブラリだけで動く）:
  python3 inject_backlinks.py            # 塊を外してから入れ直す（何度流しても同じ結果。1 頁でも入らなければ何も書かない）
  python3 inject_backlinks.py --check    # 次の 3 つがそろえば exit 0（下の表の頁が無いときも止まる）
      1. どの頁にも塊が置き場の数だけある（CSS と HTML の数は下の表）
      2. 塊の中身と位置が正本どおり（塊を外して入れ直すと今の頁と同じになる）
      3. 塊を外した本文が、git の HEAD の版から塊を外したものとバイト単位で同じ
         （HEAD に無い頁は新しい頁として 3 だけ飛ばす。教材の中身を直した頁は commit するまで 3 で止まる）
  python3 inject_backlinks.py --remove   # 全部外す
  --root DIR      頁を読む場所（既定は mikikof-lab の根）。写しで検査を壊して試すときに使う
  --git-root DIR  HEAD の版を読む git の場所（既定は --root と同じ）。頁の相対パスをここからの相対パスとして読む

置き場ごとの塊:
  lectures/articles/*/index.html  … CSS 1・上の帯 1（目次ボタンの前。721px 以上で出す）・目次の引き出し 1
  practices/articles/*/index.html … CSS 1・上の帯 1（やり直しボタンの前。721px 以上で出す）・目次の aside 1
  lectures/index.html, practices/index.html … CSS 1・単元一覧の前の案内 1
  turtle-lab/index.html, subnet-mask/index.html … HTML 2（<style> 1・頁のいちばん上の帯 1）。印つきの CSS は 0
lectures・practices の頁の上の帯の家のリンクは 721px 以上でだけ出す。狭い幅では帯の題と進み具合の欄を押し縮めるので、
720px 以下は目次の中のリンクから戻る。
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

LABEL = "情報Ⅰの一覧へ"
SUB_ITEMS = ["学習ノート", "ベストフィット", "Web資料"]
# 項目の途中で折れないよう、項目ごとに nowrap の span に入れる（折れるのは「・」の後だけ）
SUB = "".join('<span>%s%s</span>' % (w, "・" if i < len(SUB_ITEMS) - 1 else "") for i, w in enumerate(SUB_ITEMS))
HOUSE = ('<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
         '<path d="M3.5 11.2 12 4l8.5 7.2"/><path d="M6 9.6V20h4.4v-5.6h3.2V20H18V9.6"/></svg>')

H_START = "<!-- joho1-hub:start -->"
H_END = "<!-- joho1-hub:end -->"
C_START = "/* joho1-hub:start */"
C_END = "/* joho1-hub:end */"
RE_HTML = re.compile(r"^[ \t]*" + re.escape(H_START) + r".*?" + re.escape(H_END) + r"\n", re.S | re.M)
RE_CSS = re.compile(r"^" + re.escape(C_START) + r".*?" + re.escape(C_END) + r"\n", re.S | re.M)
RE_STYLE_END = re.compile(r"</style>\s*</head>")
# 置いた 1 本の頁（KINDS の "bar"）。塊は前の改行 1 つから終わりの印まで
RE_BAR = re.compile(r"(?:\r\n|\n|\r)" + re.escape(H_START) + r".*?" + re.escape(H_END), re.S)
RE_HEAD_BODY = re.compile(r"</head\s*>\s*<body\b[^>]*>", re.I)
RE_NL = re.compile(r"\r\n|\n|\r")

# ---------------------------------------------------------------- CSS
CSS_LECTURE = """
.j1hub-top { display: inline-flex; align-items: center; justify-content: center; width: 40px; height: 40px; margin-left: 10px; flex-shrink: 0; color: #FFFFFF; text-decoration: none; border-radius: 50%; }
.j1hub-top-c { display: inline-flex; align-items: center; justify-content: center; width: 30px; height: 30px; border-radius: 50%; background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.22); transition: background-color 0.2s, border-color 0.2s; }
.j1hub-top svg, .j1hub-menu-ic svg { fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
.j1hub-top svg { width: 16px; height: 16px; }
.j1hub-top:hover .j1hub-top-c { background: rgba(201,169,97,0.25); border-color: #C9A961; }
.j1hub-top:focus-visible { outline: 2px solid #C9A961; outline-offset: -2px; }
.j1hub-menu { display: flex; align-items: center; gap: 12px; margin: 14px 22px 0; padding: 10px 14px; min-height: 54px; flex-shrink: 0; background: #EDF2F8; border: 1px solid #D4E1EF; border-radius: 8px; color: #1A2332; text-decoration: none; font-family: 'Noto Sans JP', 'Hiragino Sans', sans-serif; -webkit-font-smoothing: auto; transition: background-color 0.2s, border-color 0.2s; }
.j1hub-menu:hover { background: #E3EBF5; border-color: #2C5F8D; }
.j1hub-menu:focus-visible { outline: 2px solid #2C5F8D; outline-offset: 2px; }
.j1hub-menu-ic { flex: 0 0 34px; width: 34px; height: 34px; border-radius: 8px; background: #FFFFFF; color: #2C5F8D; display: flex; align-items: center; justify-content: center; }
.j1hub-menu-ic svg { width: 18px; height: 18px; }
.j1hub-menu-tx { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; line-height: 1.4; }
.j1hub-menu-t { font-size: 14.5px; font-weight: 700; color: #0F2847; }
.j1hub-menu-s { font-size: 12px; font-weight: 500; color: #3F4A5C; }
.j1hub-menu-s > span { white-space: nowrap; }
.j1hub-menu-ar { flex-shrink: 0; font-size: 15px; font-weight: 700; color: #2C5F8D; }
@media (max-width: 720px) { .j1hub-top { display: none; } }
"""

# ベストフィットの目次は 280px 幅。下の行（12px）が「学習ノート・／ベストフィット・Web資料」の 2 行に収まるよう、
# 目次の中のリンクは余白と間隔を詰めてある（文字の幅は 150px 弱）。
CSS_PRACTICE = """
.j1hub-top { display: inline-flex; align-items: center; justify-content: center; width: 40px; height: 40px; margin: -2px 0; flex-shrink: 0; color: #475673; text-decoration: none; border-radius: 999px; }
.j1hub-top-c { display: inline-flex; align-items: center; justify-content: center; width: 36px; height: 36px; border-radius: 999px; background: #FFFFFF; border: 1px solid #D8E2EE; transition: background-color 0.2s, color 0.2s, border-color 0.2s; }
.j1hub-top svg, .j1hub-menu-ic svg { fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
.j1hub-top svg { width: 16px; height: 16px; }
.j1hub-top:hover .j1hub-top-c { background: #DAE6F5; color: #2E5894; }
.j1hub-top:focus-visible { outline: 2px solid #4A78C8; outline-offset: 0; }
.j1hub-menu { display: flex; align-items: center; gap: 0.55rem; margin: 0.9rem 1.25rem 0.15rem; padding: 0.6rem 0.7rem; min-height: 54px; flex-shrink: 0; background: #E8F0F9; border: 1px solid #D8E2EE; border-radius: 10px; color: #1A2B47; text-decoration: none; font-family: 'Zen Kaku Gothic New', 'Hiragino Sans', sans-serif; -webkit-font-smoothing: auto; transition: background-color 0.2s, border-color 0.2s; }
.j1hub-menu:hover { background: #DAE6F5; border-color: #4A78C8; }
.j1hub-menu:focus-visible { outline: 2px solid #4A78C8; outline-offset: 2px; }
.j1hub-menu-ic { flex: 0 0 32px; width: 32px; height: 32px; border-radius: 8px; background: #FFFFFF; color: #2E5894; display: flex; align-items: center; justify-content: center; }
.j1hub-menu-ic svg { width: 17px; height: 17px; }
.j1hub-menu-tx { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; line-height: 1.45; }
.j1hub-menu-t { font-size: 0.9rem; font-weight: 700; color: #122E55; letter-spacing: 0.02em; }
.j1hub-menu-s { font-size: 0.75rem; font-weight: 500; color: #3E4C66; letter-spacing: 0; }
.j1hub-menu-s > span { white-space: nowrap; }
.j1hub-menu-ar { flex-shrink: 0; font-size: 0.9rem; font-weight: 700; color: #2E5894; }
@media (max-width: 720px) { .j1hub-top { display: none; } }
"""

CSS_LECTURE_INDEX = """
.j1hub-banner { display: flex; align-items: center; justify-content: space-between; gap: 20px; margin: 0 0 56px; padding: 20px 24px; background: #E8EEF5; border: 1px solid #D4E1EF; border-radius: 8px; color: #1A2332; text-decoration: none; -webkit-font-smoothing: auto; transition: border-color 0.2s; }
.j1hub-banner:hover { border-color: #2C5F8D; }
.j1hub-banner:focus-visible { outline: 2px solid #2C5F8D; outline-offset: 3px; }
.j1hub-banner-tx { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.j1hub-banner-k { font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 700; letter-spacing: 0.2em; color: #2C5F8D; }
.j1hub-banner-p { font-size: 15px; font-weight: 500; line-height: 1.7; color: #1A2332; }
.j1hub-banner-p > span { white-space: nowrap; }
.j1hub-banner-go { flex-shrink: 0; display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-height: 44px; padding: 0 18px; background: #FFFFFF; border: 1px solid #B9CBE0; border-radius: 6px; font-size: 14px; font-weight: 700; color: #1B3A5B; white-space: nowrap; transition: background-color 0.2s; }
.j1hub-banner:hover .j1hub-banner-go { background: #F3F6FB; }
@media (max-width: 768px) {
  .j1hub-banner { flex-direction: column; align-items: stretch; gap: 14px; margin-bottom: 40px; padding: 18px; }
}
"""

CSS_PRACTICE_INDEX = """
.j1hub-banner { display: flex; align-items: center; justify-content: space-between; gap: 1.25rem; margin: 0 0 2.75rem; padding: 1.25rem 1.5rem; background: #E4ECF6; border: 1px solid #D8E2EE; border-radius: 14px; color: #1A2B47; text-decoration: none; -webkit-font-smoothing: auto; transition: border-color 0.2s; }
.j1hub-banner:hover { border-color: #4A78C8; }
.j1hub-banner:focus-visible { outline: 2px solid #4A78C8; outline-offset: 3px; }
.j1hub-banner-tx { display: flex; flex-direction: column; gap: 0.25rem; min-width: 0; }
.j1hub-banner-k { font-family: 'DM Sans', system-ui, sans-serif; font-size: 0.7rem; font-weight: 700; letter-spacing: 0.32em; text-transform: uppercase; color: #122E55; }
.j1hub-banner-p { font-size: 0.95rem; font-weight: 500; line-height: 1.8; color: #1A2B47; }
.j1hub-banner-p > span { white-space: nowrap; }
.j1hub-banner-go { flex-shrink: 0; display: inline-flex; align-items: center; justify-content: center; gap: 0.4rem; min-height: 44px; padding: 0 1.1rem; background: #FFFFFF; border: 1px solid #B8C5D7; border-radius: 999px; font-size: 0.88rem; font-weight: 700; color: #122E55; white-space: nowrap; transition: background-color 0.2s; }
.j1hub-banner:hover .j1hub-banner-go { background: #F4F8FC; }
@media (max-width: 720px) {
  .j1hub-banner { flex-direction: column; align-items: stretch; gap: 0.9rem; margin-bottom: 2rem; padding: 1.1rem 1.1rem 1.15rem; }
}
"""

# 置いた 1 本の頁の帯。色と書体は情報Ⅰの一覧の上の帯（紺・金の二重線・淡い金の明朝）に、左右の余白は頁の .shell に合わせる。
# 字は明朝を名指しする（頁の書体は欧文が先で、「Ⅰ」が細い縦棒になって読みにくい）。
CSS_BAR = """
.j1hub-bar { box-sizing: border-box; background: #1F3648; border-bottom: 3px double #C9A54E; }
.j1hub-bar-in { box-sizing: border-box; display: flex; width: calc(100%% - %(gut)s); max-width: %(max)s; margin: 0 auto; }
.j1hub-home { box-sizing: border-box; display: flex; align-items: center; gap: 9px; min-height: 44px; margin-left: -10px; padding: 0 10px; color: #E3C77D; font-family: 'Hiragino Mincho ProN', 'Hiragino Mincho Pro', 'Yu Mincho', YuMincho, 'Noto Serif JP', serif; font-size: 16px; font-weight: 600; line-height: 1.4; letter-spacing: 0.1em; white-space: nowrap; text-decoration: none; }
.j1hub-home svg { flex: none; width: 17px; height: 17px; fill: none; stroke: #C9A54E; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
.j1hub-home:hover { background: #34506A; }
.j1hub-home:focus-visible { outline: 2px solid #E3C77D; outline-offset: -3px; }
"""

# 拡大表示（body.zoomed）の間は、頁が後ろの見出しなどを inert にするのに合わせて、帯も押せなくする（場所は残すので頁は動かない）。
# 背の低い窓（740px 以下）では頁がキャンバスの高さを 100dvh から引いて決めているので、帯の 47px も引く。
# 320px では頁の見出しの帯が元から 1px あまり右へ出るので、すき間を 4px 詰めて収める。
CSS_TURTLE = CSS_BAR % {"gut": "clamp(48px, 8vw, 124px)", "max": "1488px"} + """\
body.zoomed .j1hub-bar { visibility: hidden; }
@media (max-width: 1110px) { .j1hub-bar-in { width: calc(100% - 48px); } }
@media (max-width: 840px) { .j1hub-bar-in { width: calc(100% - 30px); } }
@media (max-width: 390px) { .j1hub-bar-in { width: calc(100% - 20px); } }
@media (max-width: 330px) { .j1hub-bar ~ .masthead .mast-inner { gap: 16px; } }
@media (min-width: 840px) and (max-height: 740px) { .j1hub-bar ~ main .drawing { height: clamp(205px, calc(100dvh - 444px), 315px); } }
@media print { .j1hub-bar { display: none; } }
"""

CSS_SUBNET = CSS_BAR % {"gut": "clamp(48px, 8vw, 136px)", "max": "1460px"} + """\
@media (max-width: 1110px) { .j1hub-bar-in { width: calc(100% - 44px); } }
@media (max-width: 860px) { .j1hub-bar-in { width: calc(100% - 32px); } }
@media (max-width: 700px) { .j1hub-bar-in { width: calc(100% - 26px); } }
@media print { .j1hub-bar { display: none; } }
"""

# ---------------------------------------------------------------- HTML
def top_link(href):
    return ('<a class="j1hub-top" href="%s" aria-label="%s" title="%s"><span class="j1hub-top-c">%s</span></a>'
            % (href, LABEL, LABEL, HOUSE))


def menu_link(href, ind):
    return "\n".join([
        '<a class="j1hub-menu" href="%s">' % href,
        ind + '  <span class="j1hub-menu-ic" aria-hidden="true">%s</span>' % HOUSE,
        ind + '  <span class="j1hub-menu-tx"><span class="j1hub-menu-t">%s</span><span class="j1hub-menu-s">%s</span></span>' % (LABEL, SUB),
        ind + '  <span class="j1hub-menu-ar" aria-hidden="true">→</span>',
        ind + '</a>',
    ])


# 一覧頁の案内の文。句ごとに nowrap にして、スマホで「す。」だけが次の行に落ちないようにする
BANNER_PHRASES = ["学習ノート・", "ベストフィット・", "Web資料を、", "章と POINT の順に", "まとめた一覧があります。"]


def banner(href, kicker, ind):
    return "\n".join([
        '<a class="j1hub-banner" href="%s">' % href,
        ind + '  <span class="j1hub-banner-tx">',
        ind + '    <span class="j1hub-banner-k">%s</span>' % kicker,
        ind + '    <span class="j1hub-banner-p">%s</span>' % "".join("<span>%s</span>" % w for w in BANNER_PHRASES),
        ind + '  </span>',
        ind + '  <span class="j1hub-banner-go">%s<span aria-hidden="true">→</span></span>' % LABEL,
        ind + '</a>',
    ])


def bar_lines(href):
    """頁のいちばん上の帯。<nav> は頁の CSS が要素名で装飾しているので使わない。"""
    return [
        '<div class="j1hub-bar" role="navigation" aria-label="情報Ⅰの教材"><div class="j1hub-bar-in">',
        '<a class="j1hub-home" href="%s" aria-label="%s">%s<span>情報Ⅰ</span></a>' % (href, LABEL, HOUSE),
        '</div></div>',
    ]


# 置き場ごとの段取り。slot = (名前, 前に差し込む目印の正規表現, 中身を作る関数(字下げ))。
# 目印の行の行頭に、同じ字下げで塊を入れる。index は <main> の次の行の頭に入れる。
# "bar" のある頁は、用意された 1 本をそのまま置いたもの。slots を使わず、</head> の前と <body> の直後に塊を入れる。
KINDS = {
    "lecture": {
        "glob": "lectures/articles/*/index.html",
        "css": CSS_LECTURE,
        "slots": [
            ("topbar", r'<button class="menu-toggle"', lambda ind: top_link("../../../joho1/")),
            ("menu", r'<button class="menu-reset-btn"', lambda ind: menu_link("../../../joho1/", ind)),
        ],
    },
    "practice": {
        "glob": "practices/articles/*/index.html",
        "css": CSS_PRACTICE,
        "slots": [
            ("topbar", r'<button class="topbar-btn" id="btn-restart-top"', lambda ind: top_link("../../../joho1/")),
            ("menu", r'<div class="sidebar-content">', lambda ind: menu_link("../../../joho1/", ind)),
        ],
    },
    "lecture-index": {
        "glob": "lectures/index.html",
        "css": CSS_LECTURE_INDEX,
        "slots": [("banner", r"(?<=<main>\n)", lambda ind: banner("../joho1/", "INDEX", ind))],
        "indent": "  ",
    },
    "practice-index": {
        "glob": "practices/index.html",
        "css": CSS_PRACTICE_INDEX,
        "slots": [("banner", r"(?<=<main>\n)", lambda ind: banner("../joho1/", "Index", ind))],
        "indent": "  ",
    },
    "turtle": {"glob": "turtle-lab/index.html", "css": CSS_TURTLE, "bar": "../joho1/"},
    "subnet": {"glob": "subnet-mask/index.html", "css": CSS_SUBNET, "bar": "../joho1/"},
}


def want_blocks(kind):
    """その置き場の塊の数（HTML, CSS）。"""
    return (2, 0) if "bar" in KINDS[kind] else (len(KINDS[kind]["slots"]), 1)


def strip(text, kind):
    if "bar" in KINDS[kind]:
        return RE_BAR.sub("", text)
    return RE_CSS.sub("", RE_HTML.sub("", text))


def html_block(ind, body):
    return "%s%s\n%s%s\n%s%s\n" % (ind, H_START, ind, body, ind, H_END)


def inject_bar(text, spec):
    """置いた 1 本の頁に塊を 2 つ入れる。塊 = 改行 1 つ ＋ 印から印まで（strip はこれをそのまま取り除く）。"""
    if H_START in text or H_END in text:
        raise ValueError("塊を外した本文に印が残っている")
    ms = list(RE_HEAD_BODY.finditer(text))
    if len(ms) != 1:
        raise ValueError("</head> に続く <body> が %d 個" % len(ms))
    m = RE_NL.search(text)
    nl = m.group() if m else "\n"

    def block(lines):
        return nl + nl.join([H_START] + lines + [H_END])

    head = len(text[:ms[0].start()].rstrip())   # </head> の前の最後の字の後ろ（</style> の形に頼らない）
    body = ms[0].end()                          # <body …> の直後
    style = ["<style>"] + spec["css"].strip("\n").split("\n") + ["</style>"]
    return text[:head] + block(style) + text[head:body] + block(bar_lines(spec["bar"])) + text[body:]


def inject(text, kind):
    """塊の無い本文に塊を入れる。目印が 1 つでなければ ValueError。"""
    spec = KINDS[kind]
    if "bar" in spec:
        return inject_bar(text, spec)
    out = text
    # CSS: </head> の直前の </style> の行頭
    ms = list(RE_STYLE_END.finditer(out))
    if len(ms) != 1:
        raise ValueError("</style></head> が %d 個" % len(ms))
    pos = ms[0].start()
    ls = out.rfind("\n", 0, pos) + 1
    if out[ls:pos].strip():
        raise ValueError("</style> が行頭にない")
    out = out[:ls] + C_START + spec["css"] + C_END + "\n" + out[ls:]
    for name, pat, make in spec["slots"]:
        ms = list(re.finditer(pat, out))
        if len(ms) != 1:
            raise ValueError("目印 %s が %d 個" % (name, len(ms)))
        pos = ms[0].start()
        ls = out.rfind("\n", 0, pos) + 1 if pos > 0 else 0
        if "indent" in spec:
            ind = spec["indent"]
        else:
            ind = out[ls:pos]
            if ind.strip():
                raise ValueError("目印 %s が行頭にない" % name)
        out = out[:ls] + html_block(ind, make(ind)) + out[ls:]
    return out


def pages(root):
    """(置き場, 頁) の並びと、あるはずなのに無い頁。"""
    res, missing = [], []
    for kind, spec in KINDS.items():
        found = sorted(root.glob(spec["glob"]))
        if not found:
            missing.append(spec["glob"])
        res += [(kind, p) for p in found]
    return res, missing


# 改行を変換せずに読み書きする（塊の外をバイト単位で変えないため）
def read(p):
    return p.read_bytes().decode("utf-8")


def git(git_root, *args):
    return subprocess.run(["git", "-C", str(git_root)] + list(args),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def head_paths(git_root):
    """HEAD にあるファイルの、git_root からの相対パスの集合。HEAD が読めなければ None。"""
    if git(git_root, "rev-parse", "--verify", "-q", "HEAD^{commit}").returncode != 0:
        return None
    r = git(git_root, "ls-tree", "-r", "-z", "--name-only", "HEAD")
    if r.returncode != 0:
        return None
    return {s for s in r.stdout.decode("utf-8").split("\0") if s}


def head_text(git_root, rel):
    r = git(git_root, "show", "HEAD:./" + rel)
    if r.returncode != 0:
        raise RuntimeError("git show HEAD:%s が失敗: %s" % (rel, r.stderr.decode("utf-8", "replace").strip()))
    return r.stdout.decode("utf-8")


def main():
    here = Path(__file__).resolve().parents[2]
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true")
    g.add_argument("--remove", action="store_true")
    ap.add_argument("--root", default=str(here))
    ap.add_argument("--git-root", default=None)
    a = ap.parse_args()
    root = Path(a.root).resolve()
    git_root = Path(a.git_root).resolve() if a.git_root else root

    plist, missing = pages(root)
    for pat in missing:
        print("NG 頁が見つかりません: %s（%s）" % (pat, root))
    if not plist:
        return 1

    if a.check:
        in_head = head_paths(git_root)
        if in_head is None:
            print("git の HEAD が読めません: %s（HEAD の版と比べられないので止める）" % git_root)
            return 1
        bad = len(missing)
        new_pages = []
        counts = {}
        for kind, p in plist:
            rel = p.relative_to(root).as_posix()
            counts[kind] = counts.get(kind, 0) + 1
            cur = read(p)
            probs = []
            nh_s, nh_e = cur.count(H_START), cur.count(H_END)
            nc_s, nc_e = cur.count(C_START), cur.count(C_END)
            want_h, want_c = want_blocks(kind)
            if (nh_s, nh_e) != (want_h, want_h):
                probs.append("HTML の塊 %d/%d（欲しいのは %d 組）" % (nh_s, nh_e, want_h))
            if (nc_s, nc_e) != (want_c, want_c):
                probs.append("CSS の塊 %d/%d（欲しいのは %d 組）" % (nc_s, nc_e, want_c))
            base = strip(cur, kind)
            if rel not in in_head:
                new_pages.append(rel)
            else:
                try:
                    if base != strip(head_text(git_root, rel), kind):
                        probs.append("塊を除いた本文が HEAD の版（塊を除いたもの）と違う")
                except (RuntimeError, UnicodeDecodeError) as e:
                    probs.append(str(e))
            if not probs:
                try:
                    if inject(base, kind) != cur:
                        probs.append("塊の中身か位置が正本と違う（流し直すと直る）")
                except ValueError as e:
                    probs.append(str(e))
            if probs:
                bad += 1
                print("NG %s: %s" % (rel, " / ".join(probs)))
        for rel in new_pages:
            print("新しい頁（HEAD に無いので HEAD との比較は飛ばした）: %s" % rel)
        total = sum(counts.values())
        print("check: %d 頁（%s）中 NG %d・新しい頁 %d" % (
            total, ", ".join("%s %d" % kv for kv in counts.items()), bad, len(new_pages)))
        return 1 if bad else 0

    # 全部の頁の書き換えを先に作り、1 頁でも作れなければ何も書かない
    todo, bad = [], 0
    for kind, p in plist:
        try:
            cur = read(p)
            base = strip(cur, kind)
            new = base if a.remove else inject(base, kind)
        except (ValueError, UnicodeDecodeError) as e:
            print("NG %s: %s" % (p.relative_to(root).as_posix(), e))
            bad += 1
            continue
        if new != cur:
            todo.append((p, new))
    if bad:
        print("%d 頁で止まったので、何も書いていません" % bad)
        return 1
    for p, new in todo:
        p.write_bytes(new.encode("utf-8"))
    print("%s: %d 頁を書き換え（全 %d 頁）" % ("remove" if a.remove else "inject", len(todo), len(plist)))
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
