#!/usr/bin/env python3
"""情報Ⅰ ハブ（joho1/index.html）の出荷の門。stdlib だけ（Python 3.9 でも動く）。

    python-sci _ops/check_hub.py [--file 別の写し.html] [--kai-dir 写しの台帳フォルダ]
    （python-sci は my-company の 3.13 の Python。この門は 3.9 の python3 でも動く）

数えるもの（1 件でも外れたら exit 1）:
  L  相対リンクがリポの中の実在するファイル／フォルダ（index.html を持つ）を指す。#id は頁の中にある
  N  教材の数が実物と一致する（lectures/articles・practices/articles・情報Ⅰ_2学期/web資料 の各フォルダが一覧に 1 回ずつ）
  K  授業の回のカードのうち回の頁（情報Ⅰ_2学期/第NN回_<slug>/）へのリンクの数が、回の台帳（情報Ⅰ_2学期/_ops/kai/*.toml）の数と一致し、
     番号と slug も 1 本ずつ合う
  X  外部への読み込みが 0（script src・link href・@import・url()・@font-face・img/iframe などの src）
  H  viewport・lang="ja"・<title>・color-scheme がある
  W  禁止語が 0（ルートの CLAUDE.md「文章トーン」の禁止語・対象の冠・学校名・人の名前・「先生」）。注記と属性も含めて全文で数える
  S  ファイルが 120KB 以下
  F  joho1/ の下のファイル名が ASCII で、「学習ノート」「ベストフィット」「_source」を含まない
  J  <script> の中身が node --check を通る（node は PATH から探す。無ければ飛ばしてそう書く）

--file で写しを渡すと、リンクは joho1/ に置いたものとして解決する（門を壊して鳴らす確かめに使う）。
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

OPS = Path(__file__).resolve().parent
HUB = OPS.parent
REPO = HUB.parent
MAX_BYTES = 120 * 1024

SOURCES = {"note": "lectures/articles", "bf": "practices/articles", "web": "情報Ⅰ_2学期/web資料"}
KAI_DIR = REPO / "情報Ⅰ_2学期" / "_ops" / "kai"
KAI_HREF = re.compile(r"^\.\./情報Ⅰ_2学期/第(\d{2})回_([^/]+)/$")
NOT_MATERIAL = {"ソース", "絵"}

BANNED = [
    # 文章トーン（ルートの CLAUDE.md と column/CLAUDE.md §7）
    "深掘り", "詰め込", "満載", "凝縮", "余すところなく", "立体化", "紐解", "ひもと", "別のかたちで", "学びのハブ",
    # 対象の冠
    "受験生のための", "受験生向け", "大学生向け", "高校生向け", "高校生のための",
    # 励まし・宣伝の調子
    "やってみよう", "頑張ろう", "がんばろう", "しっかり", "ぜひ", "重要なポイント",
    # 学校・学年・人
    "栄東", "先生", "小船", "幹生", "Kofune", "kofune", "高1", "高校1年", "1年生",
]


class Scan(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str, str]] = []   # (tag, attr, value)
        self.ids: set[str] = set()
        self.html_lang = None
        self.metas: dict[str, str] = {}
        self.title = ""
        self._in_title = False
        self._in_script = False
        self.scripts: list[str] = []
        self.styles: list[str] = []
        self._in_style = False
        self.rows: list[dict] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        if tag == "html":
            self.html_lang = a.get("lang")
        if tag == "meta" and a.get("name"):
            self.metas[a["name"]] = a.get("content", "")
        if tag == "title":
            self._in_title = True
        if tag == "script":
            self._in_script = True
            self.scripts.append("")
        if tag == "style":
            self._in_style = True
            self.styles.append("")
        for k in ("href", "src", "action", "data", "poster", "srcset"):
            if k in a and a[k] is not None:
                self.links.append((tag, k, a[k]))
        if tag == "link":
            self.links.append(("link-rel:" + (a.get("rel") or ""), "href", a.get("href") or ""))
        if tag == "a" and "data-rec" in a and "data-q" in a:
            self.rows.append({"kind": a.get("data-kind"), "href": a.get("href")})
        if "style" in a and a["style"]:
            self.styles.append(a["style"])

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag == "script":
            self._in_script = False
        if tag == "style":
            self._in_style = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._in_script:
            self.scripts[-1] += data
        if self._in_style:
            self.styles[-1] += data


def is_external(v: str) -> bool:
    v = v.strip().lower()
    return v.startswith(("http:", "https:", "//", "ftp:"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", type=Path, default=HUB / "index.html")
    ap.add_argument("--kai-dir", type=Path, default=KAI_DIR, help="回の台帳のフォルダ（壊して鳴らす確かめで写しを渡す）")
    a = ap.parse_args()
    f = a.file
    if not f.is_file():
        print(f"[FAIL] {f} が無い")
        return 1
    raw = f.read_bytes()
    text = raw.decode("utf-8")
    s = Scan()
    s.feed(text)

    fails: dict[str, list[str]] = {k: [] for k in "LNKXHWSFJ"}

    # L 相対リンク
    nrel = 0
    for tag, attr, v in s.links:
        if tag.startswith("link-rel:"):
            continue
        if attr == "srcset" or not v or v.startswith(("mailto:", "tel:", "data:", "javascript:")) or is_external(v):
            continue
        if v == "#":
            continue
        if v.startswith("#"):
            nrel += 1
            if v[1:] not in s.ids:
                fails["L"].append(f'{tag} {attr}="{v}" の id が頁に無い')
            continue
        nrel += 1
        path = unquote(urlsplit(v).path)
        target = (HUB / path).resolve()
        try:
            target.relative_to(REPO)
        except ValueError:
            fails["L"].append(f'{tag} {attr}="{v}" がリポの外を指す')
            continue
        if path.endswith("/") or target.is_dir():
            if not (target / "index.html").is_file():
                fails["L"].append(f'{tag} {attr}="{v}" のフォルダに index.html が無い')
        elif not target.is_file():
            fails["L"].append(f'{tag} {attr}="{v}" が無い')

    # N 教材の数
    actual: dict[str, set[str]] = {}
    for kind, base in SOURCES.items():
        actual[kind] = set()
        for d in sorted((REPO / base).iterdir()):
            if d.is_dir() and not d.name.startswith((".", "_")) and d.name not in NOT_MATERIAL \
                    and (d / "index.html").is_file():
                actual[kind].add(f"../{base}/{d.name}/")
    listed: dict[str, list[str]] = {k: [] for k in SOURCES}
    for r in s.rows:
        if r["kind"] not in listed:
            fails["N"].append(f"種類が不明な行: {r}")
            continue
        listed[r["kind"]].append(unquote(r["href"] or ""))
    for kind in SOURCES:
        got, want = listed[kind], actual[kind]
        for p in sorted(want - set(got)):
            fails["N"].append(f"{kind}: 一覧に無い {p}")
        for p in sorted(set(got) - want):
            fails["N"].append(f"{kind}: 実物に無い行 {p}")
        for p in sorted({x for x in got if got.count(x) > 1}):
            fails["N"].append(f"{kind}: 2 回以上載っている {p}")
    # ボタンの数字も実物と合っているか
    for kind in SOURCES:
        m = re.search(rf'data-k="{kind}"[^>]*>.*?<span class="c">(\d+)</span>', text)
        if not m or int(m.group(1)) != len(actual[kind]):
            fails["N"].append(f"{kind}: 切り替えの数 {m.group(1) if m else '無し'} ≠ 実物 {len(actual[kind])}")
    m = re.search(r'data-k="all"[^>]*>.*?<span class="c">(\d+)</span>', text)
    total = sum(len(v) for v in actual.values())
    if not m or int(m.group(1)) != total:
        fails["N"].append(f"all: 切り替えの数 {m.group(1) if m else '無し'} ≠ 実物 {total}")

    # K 授業の回の数（台帳 kai/*.toml の no・slug と、回の頁へのリンクを 1 本ずつ突き合わせる）
    want_kai: dict[tuple[int, str], str] = {}
    for t in sorted(a.kai_dir.glob("*.toml")):
        body = t.read_text(encoding="utf-8")
        mn = re.search(r"^no\s*=\s*(\d+)\s*$", body, flags=re.M)
        ms = re.search(r'^slug\s*=\s*"([^"]+)"', body, flags=re.M)
        if not mn or not ms:
            fails["K"].append(f"台帳 {t.name} の no・slug が読めない")
            continue
        want_kai[(int(mn.group(1)), ms.group(1))] = t.name
    got_kai: list[tuple[int, str]] = []
    for tag, attr, v in s.links:
        if tag == "a" and attr == "href":
            mk = KAI_HREF.match(unquote(v))
            if mk:
                got_kai.append((int(mk.group(1)), mk.group(2)))
    if len(got_kai) != len(want_kai):
        fails["K"].append(f"回のカードのリンク {len(got_kai)} 本 ≠ 台帳 {len(want_kai)} 本")
    for key in sorted(set(want_kai) - set(got_kai)):
        fails["K"].append(f"第{key[0]}回（{want_kai[key]}）のカードが無い")
    for key in sorted(set(got_kai) - set(want_kai)):
        fails["K"].append(f"第{key[0]}回_{key[1]} のカードに台帳が無い")
    for key in sorted({x for x in got_kai if got_kai.count(x) > 1}):
        fails["K"].append(f"第{key[0]}回 のカードが 2 枚以上ある")

    # X 外部への読み込み
    for tag, attr, v in s.links:
        if tag.startswith("link-rel:"):
            if is_external(v):
                fails["X"].append(f"<link rel={tag[9:]!r}> が外を読む: {v}")
            continue
        if tag in ("script", "img", "iframe", "video", "audio", "source", "embed", "object", "input", "track") \
                and attr in ("src", "data", "poster", "srcset") and (is_external(v) or "http" in v.lower()):
            fails["X"].append(f"<{tag} {attr}> が外を読む: {v}")
    css = "\n".join(s.styles)
    for rx, why in ((r"@import", "@import"), (r"@font-face", "@font-face"),
                    (r"url\(\s*['\"]?\s*(?:https?:|//)", "url() で外を読む")):
        for _ in re.finditer(rx, css, flags=re.I):
            fails["X"].append(f"CSS の {why}")
    for js in s.scripts:
        for rx in (r"\bfetch\s*\(", r"XMLHttpRequest", r"import\s*\(", r"\.src\s*=", r"https?://"):
            if re.search(rx, js):
                fails["X"].append(f"<script> に外へ出る書き方: {rx}")
    if re.search(r"fonts\.googleapis|fonts\.gstatic|use\.typekit", text):
        fails["X"].append("Web フォントの読み込み")

    # H 頁の骨
    if s.html_lang != "ja":
        fails["H"].append(f'<html lang> が "ja" でない: {s.html_lang!r}')
    if "width=device-width" not in s.metas.get("viewport", ""):
        fails["H"].append("viewport が無い")
    if not s.title.strip():
        fails["H"].append("<title> が空")
    if s.metas.get("color-scheme") != "light":
        fails["H"].append('color-scheme が "light" でない')

    # W 禁止語（全文）
    for w in BANNED:
        n = text.count(w)
        if n:
            fails["W"].append(f"「{w}」 {n} 回")

    # S 大きさ
    if len(raw) > MAX_BYTES:
        fails["S"].append(f"{len(raw):,} B > {MAX_BYTES:,} B")

    # F ファイル名
    for p in sorted(HUB.rglob("*")):
        if "__pycache__" in p.parts:
            continue
        rel = p.relative_to(HUB).as_posix()
        if not rel.isascii():
            fails["F"].append(f"ASCII でない名前: {rel}")
        if any(k in rel for k in ("学習ノート", "ベストフィット", "_source")):
            fails["F"].append(f"公開の門（check_public.py §2）で鳴る名前: {rel}")

    # J JS の構文
    node = shutil.which("node")
    jnote = ""
    if node:
        with tempfile.TemporaryDirectory() as td:
            for i, js in enumerate(s.scripts):
                p = Path(td) / f"s{i}.js"
                p.write_text(js, encoding="utf-8")
                r = subprocess.run([node, "--check", str(p)], capture_output=True, text=True)
                if r.returncode:
                    lines = [x for x in r.stderr.splitlines() if "Error" in x] or ["NG"]
                    fails["J"].append(f"script[{i}]: {lines[0].strip()}")
    else:
        jnote = "（node が無いので飛ばした）"

    names = {"L": f"相対リンク {nrel} 本", "N": f"教材の数 実物 {total} 本",
             "K": f"授業の回 台帳 {len(want_kai)} 本・カード {len(got_kai)} 本",
             "X": "外部への読み込み", "H": "lang・viewport・title・color-scheme",
             "W": f"禁止語 {len(BANNED)} 語", "S": f"大きさ {len(raw):,} B", "F": "joho1/ のファイル名",
             "J": f"script {len(s.scripts)} 本の構文{jnote}"}
    bad = 0
    print(f"check_hub: {f}")
    for k in "LNKXHWSFJ":
        if fails[k]:
            bad += len(fails[k])
            print(f"  [FAIL] {k} {names[k]}: {len(fails[k])} 件")
            for m in fails[k][:20]:
                print(f"         - {m}")
        else:
            print(f"  [ok]   {k} {names[k]}")
    print("合格" if not bad else f"不合格 {bad} 件")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
