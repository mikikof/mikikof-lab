#!/usr/bin/env python3
"""情報Ⅰ ハブ（joho1/index.html）の出荷の門。stdlib だけ（Python 3.9 でも動く）。

    python-sci _ops/check_hub.py [--file 別の写し.html] [--kai-dir 写しの台帳フォルダ] [--toml 写しの hub.toml] [--img-dir 写しの img]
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
  P  強調（授業で多く扱えなかった箇所）の見出し・札の字・data-until・4 つまでのリンクの行き先と並びが hub.toml の [pickup] と一致する
     （[pickup] が無ければ頁にも無い）。until が YYYY-MM-DD。期限で消す書き方（Asia/Tokyo・?today）が頁にある
  D  期限の日付（「12/6」「12月6日」の形。全角も）が、画面に出る字と alt・aria-label・title の中に無い
  I  <img> の src が img/ の webp で実物があり、width・height が実物の大きさと同じで、alt が書いてある。joho1/img/ の合計が 300KB 以下。
     hub.toml に書いていない絵が img/ に無い
  A  hub.toml に書いた Web資料・章・強調の道具の絵（2 つまでは art・art_wide、3 つからは tile）、章の枠の道具の絵（art・deco）と、頁の中の絵（[art]）が、その所に出ている
  U  ポータル（../。./../ や ../joho1/../ の形も）へのリンクが 0。この頁が生徒の入口で、上の階へは戻さない
  B  hub.toml から組み直した物と 1 バイトも違わない（頁を手で直していない・組み忘れていない。Python 3.11 未満では飛ばしてそう書く）
  G  git の索引に入っている index.html が指す img/ の絵が、索引にもある（頁だけを commit すると絵が全部落ちる。git が無ければ飛ばす）

--file で写しを渡すと、リンクは joho1/ に置いたものとして解決する（門を壊して鳴らす確かめに使う）。
"""

from __future__ import annotations

import argparse
import posixpath
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

OPS = Path(__file__).resolve().parent
HUB = OPS.parent
REPO = HUB.parent
TOML = OPS / "hub.toml"
MAX_BYTES = 120 * 1024
MAX_IMG = 300 * 1024
CHECKS = "LNKXHWSFJPDIAUBG"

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
        self.imgs: list[dict] = []          # 絵と、それを囲むリンク・節
        self.posters: list[str] = []        # 強調のリンクの行き先（並び順）
        self.pickups: list[dict] = []       # 強調の節の属性
        self.heading = ""                   # 強調の見出しの字
        self.sign = ""                      # 札の字
        self.shown: list[str] = []          # 画面に出る字と、読み上げに使う属性
        self._stack: list[tuple[str, dict]] = []
        self._in_pk_h = 0

    VOID = {"img", "meta", "link", "input", "br", "wbr", "hr", "source", "use", "path", "circle"}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag not in self.VOID:
            self._stack.append((tag, a))
        cls = (a.get("class") or "").split()
        inside = [x for _, x in self._stack]
        self.shown += [a[k] for k in ("alt", "aria-label", "title", "placeholder") if a.get(k)]
        if tag == "img" or (tag == "source" and "srcset" in a):
            self.imgs.append({
                "a": a, "src": (a.get("src") if tag == "img" else a.get("srcset")) or "", "img": tag == "img", "link": next((x.get("href") for t, x in reversed(self._stack) if t == "a"), None),
                "sec": [x.get("id") for t, x in self._stack if t in ("section", "div")],
                "cls": [c for t, x in self._stack for c in (x.get("class") or "").split()]})
        if a.get("id") == "pickup":
            self.pickups.append(a)
        if tag == "a" and any(x.get("id") == "pickup" for x in inside):
            self.posters.append(a.get("href") or "")
        if a.get("id") == "pk-h":
            self._in_pk_h = len(self._stack)
        elif self._in_pk_h and "vh" in cls:
            self._in_pk_h = -len(self._stack)      # 見出しの中の、読み上げだけの字は数えない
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
        if tag not in self.VOID and any(t == tag for t, _ in self._stack):
            while self._stack and self._stack.pop()[0] != tag:
                pass
            if self._in_pk_h < 0 and len(self._stack) < -self._in_pk_h:
                self._in_pk_h = 1
            if self._in_pk_h > 0 and not any(x.get("id") == "pk-h" for _, x in self._stack):
                self._in_pk_h = 0
        if tag == "title":
            self._in_title = False
        if tag == "script":
            self._in_script = False
        if tag == "style":
            self._in_style = False

    def handle_data(self, data):
        if self._in_pk_h > 0:
            self.heading += data
        if any(x.get("id") == "sign" for _, x in self._stack):
            self.sign += data
        if not self._in_script and not self._in_style:
            self.shown.append(data)
        if self._in_title:
            self.title += data
        if self._in_script:
            self.scripts[-1] += data
        if self._in_style:
            self.styles[-1] += data


def is_external(v: str) -> bool:
    v = v.strip().lower()
    return v.startswith(("http:", "https:", "//", "ftp:"))


def toml_blocks(text: str) -> list[tuple[str, dict]]:
    """hub.toml の表を (名, {鍵: 字・字の並び}) で読む。門で使う鍵だけ（3.9 には tomllib が無いので、書き方を決め打ちで読む）。"""
    out: list[tuple[str, dict]] = []
    name, kv = "", {}
    for line in text.splitlines():
        m = re.match(r"^\[+([a-z_.]+)\]+\s*(?:#.*)?$", line)
        if m:
            out.append((name, kv))
            name, kv = m.group(1), {}
            continue
        m = re.match(r'^(\w+)\s*=\s*"([^"]*)"\s*(?:#.*)?$', line)
        if m:
            kv[m.group(1)] = m.group(2)
            continue
        m = re.match(r"^(\w+)\s*=\s*\[([^\]]*)\]\s*(?:#.*)?$", line)
        if m:
            kv[m.group(1)] = re.findall(r'"([^"]*)"', m.group(2))
            continue
        m = re.match(r"^(\w+)\s*=\s*(\d+)\s*(?:#.*)?$", line)
        if m:
            kv[m.group(1)] = int(m.group(2))
    out.append((name, kv))
    return out


def webp_size(p: Path) -> tuple[int, int]:
    b = p.read_bytes()
    if b[:4] != b"RIFF" or b[8:12] != b"WEBP":
        raise ValueError("webp でない")
    if b[12:16] == b"VP8X":
        return 1 + int.from_bytes(b[24:27], "little"), 1 + int.from_bytes(b[27:30], "little")
    if b[12:16] == b"VP8 ":
        w, h = struct.unpack("<HH", b[26:30])
        return w & 0x3FFF, h & 0x3FFF
    n = int.from_bytes(b[21:25], "little")
    return (n & 0x3FFF) + 1, ((n >> 14) & 0x3FFF) + 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", type=Path, default=HUB / "index.html")
    ap.add_argument("--kai-dir", type=Path, default=KAI_DIR, help="回の台帳のフォルダ（壊して鳴らす確かめで写しを渡す）")
    ap.add_argument("--toml", type=Path, default=TOML, help="正本（壊して鳴らす確かめで写しを渡す）")
    ap.add_argument("--img-dir", type=Path, default=HUB / "img", help="絵のフォルダ（壊して鳴らす確かめで写しを渡す）")
    a = ap.parse_args()
    f = a.file
    if not f.is_file():
        print(f"[FAIL] {f} が無い")
        return 1
    raw = f.read_bytes()
    text = raw.decode("utf-8")
    s = Scan()
    s.feed(text)

    fails: dict[str, list[str]] = {k: [] for k in CHECKS}
    blocks = toml_blocks(a.toml.read_text(encoding="utf-8"))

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
    total = sum(len(v) for v in actual.values())
    for kind, n in [(k, len(v)) for k, v in actual.items()] + [("all", total)]:      # 帯から開く板のボタンも同じ数か
        for got in re.findall(rf'data-k="{kind}"[^>]*><span>[^<]*</span><span class="c">(\d+)</span>', text):
            if int(got) != n:
                fails["N"].append(f"{kind}: 切り替えの数 {got} ≠ 実物 {n}")
    m = re.search(r'data-k="all"[^>]*>.*?<span class="c">(\d+)</span>', text)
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

    # P 強調（hub.toml の [pickup] と頁）
    pk = [kv for n, kv in blocks if n == "pickup"]
    if len(pk) > 1:
        fails["P"].append("hub.toml の [pickup] が 2 つ以上ある")
    if pk:
        want_until, want_urls = pk[0].get("until"), pk[0].get("urls") or []
        want_href = [u if is_external(u) else "../" + u for u in want_urls]
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", str(want_until)):
            fails["P"].append(f"hub.toml の until が YYYY-MM-DD でない: {want_until!r}")
        if len(s.pickups) != 1:
            fails["P"].append(f"強調の節（#pickup）が {len(s.pickups)} 個")
        elif s.pickups[0].get("data-until") != want_until:
            fails["P"].append(f'data-until {s.pickups[0].get("data-until")!r} ≠ hub.toml {want_until!r}')
        if [unquote(x) for x in s.posters] != want_href:
            fails["P"].append(f"強調のリンク {s.posters} ≠ hub.toml {want_href}")
        if not 1 <= len(want_urls) <= 4:
            fails["P"].append(f"hub.toml の urls が {len(want_urls)} 本（1〜4 本）")
        if len(want_urls) > 2:                           # 3 つからはタイル。1 枚ずつ絵が要る
            tiles = {unquote(x["link"] or "") for x in s.imgs if "tile" in x["cls"] and "pickup" in x["sec"]}
            for u in want_href:
                if u not in tiles:
                    fails["P"].append(f"タイルの絵が無い: {u}")
        tool_urls = [kv.get("url") for n, kv in blocks if n == "tools"]
        for u in want_urls:
            if u not in tool_urls:
                fails["P"].append(f"hub.toml の urls の {u!r} が [[tools]] に無い")
        if s.heading.strip().replace("\xa0", " ") != pk[0].get("heading"):      # 見出しの半角空白は、折らない空白で出る
            fails["P"].append(f'強調の見出し {s.heading.strip()!r} ≠ hub.toml {pk[0].get("heading")!r}')
        if s.sign.strip() != pk[0].get("sign"):
            fails["P"].append(f'札の字 {s.sign.strip()!r} ≠ hub.toml {pk[0].get("sign")!r}')
        js = "\n".join(s.scripts)
        for need, why in (("data-until", "data-until を読む"), ("Asia/Tokyo", "日本の日付で比べる"), ("today=", "?today で確かめる"),
                          ("visibilitychange", "頁に戻ったときに確かめる"), ("pageshow", "戻るで開いたときに確かめる")):
            if need not in js:
                fails["P"].append(f"期限で消す書き方が無い（{why}: {need}）")
    elif s.pickups or s.posters:
        fails["P"].append("hub.toml に [pickup] が無いのに、頁に強調がある")

    # D 期限の日付を画面に出さない（札と見出しだけでなく、どこにも）
    until = (pk[0].get("until") if pk else "") or ""
    md = re.match(r"^\d{4}-(\d{2})-(\d{2})$", until)
    seen = unicodedata.normalize("NFKC", "\n".join(s.shown))
    if md:
        mo, da = int(md.group(1)), int(md.group(2))
        for rx in (rf"(?<!\d)0?{mo}\s*[/.・-]\s*0?{da}(?!\d)", rf"(?<!\d)0?{mo}\s*月\s*0?{da}\s*日"):
            for hit in re.findall(rx, seen):
                fails["D"].append(f"画面の字に期限の日付がある: {hit!r}")

    # I 絵
    for x in s.imgs:
        src = x["src"]
        if not re.match(r"^img/[a-z0-9][a-z0-9-]*\.webp$", src):
            fails["I"].append(f"<img src={src!r}> が img/名前.webp でない")
            continue
        p = a.img_dir / src[4:]
        if x["img"] and x["a"].get("alt") is None:
            fails["I"].append(f"{src}: alt が無い")
        if not p.is_file():
            fails["I"].append(f"{src}: 絵が無い")
            continue
        try:
            w, h = webp_size(p)
        except (ValueError, IndexError, struct.error) as e:
            fails["I"].append(f"{src}: 大きさが読めない（{e}）")
            continue
        if (x["a"].get("width"), x["a"].get("height")) != (str(w), str(h)):
            fails["I"].append(f'{src}: width・height {x["a"].get("width")}×{x["a"].get("height")} ≠ 実物 {w}×{h}')
    named = [v for n, kv in blocks for k, v in kv.items() if k in ("art", "art_wide", "deco", "tile") or n == "art"]
    used = {x[4:] for v in named for x in (v if isinstance(v, list) else [v]) if isinstance(x, str)}
    have = {p.name: p.stat().st_size for p in a.img_dir.glob("*") if p.is_file() and not p.name.startswith(".")} if a.img_dir.is_dir() else {}
    total_img = sum(have.values())
    if total_img > MAX_IMG:
        fails["I"].append(f"joho1/img の合計 {total_img:,} B > {MAX_IMG:,} B")
    for n in sorted(set(have) - used):
        fails["I"].append(f"img/{n}: hub.toml に書いていない")

    # A hub.toml の art が、その教材・章・道具の所と、頁の中のその場所に出ているか
    pk_urls = (pk[0].get("urls") or []) if pk else []
    chap_has = {str(kv.get("chapter")) for n, kv in blocks if n == "items"}
    nart = 0
    for n, kv, k, art in ((n, kv, k, kv[k]) for n, kv in blocks for k in ("art", "art_wide", "deco", "tile") if kv.get(k) and n != "art"):
        if n == "items":
            ok = any(unquote(x["link"] or "") == "../" + kv.get("path", "") and x["src"] == art for x in s.imgs)
            where = kv.get("path")
        elif n == "chapters":
            if str(kv.get("no")) not in chap_has:
                continue
            ok = any(f'ch{kv.get("no")}' in x["sec"] and x["src"] == art for x in s.imgs)
            where = f'{kv.get("no")}章'
        else:
            u = kv.get("url", "")
            link = u if is_external(u) else "../" + u
            if kv.get("chapter") and k != "tile":        # 章の中に大きく出す道具
                nart += 1
                if not any(f'ch{kv["chapter"]}' in x["sec"] and "lab" in x["cls"] and x["src"] == art
                           and unquote(x["link"] or "") == ("" if k == "deco" else link) for x in s.imgs):
                    fails["A"].append(f"tools {u}: 絵 {art} が {kv['chapter']}章の枠に出ていない")
            if u not in pk_urls or k == "deco" or (k == "tile") != (len(pk_urls) > 2):     # 3 つからはタイルの絵、2 つまでは画面の絵
                continue
            ok = any(unquote(x["link"] or "") == link and "pickup" in x["sec"] and x["src"] == art for x in s.imgs)
            where = u
        nart += 1
        if not ok:
            fails["A"].append(f"{n} {where}: 絵 {art} がその所に出ていない")
    place = {"sign": lambda x: "sg" in x["cls"] and "pickup" in x["sec"], "tango": lambda x: "tango" in x["cls"],
             "toc": lambda x: "th" in x["cls"], "kai": lambda x: "kai" in x["sec"], "tools": lambda x: "tools" in x["sec"],
             "none": lambda x: "nil" in x["sec"], "foot": lambda x: "line" in x["cls"]}
    for k, v in next((kv for n, kv in blocks if n == "art"), {}).items():
        for rel in (v if isinstance(v, list) else [v]):
            if k == "sign" and not pk:
                continue
            nart += 1
            if k not in place:
                fails["A"].append(f"[art] の {k} は知らない置き場")
            elif not any(x["src"] == rel and place[k](x) for x in s.imgs):
                fails["A"].append(f"[art] {k}: 絵 {rel} がその所に出ていない")

    # U ポータルへのリンク
    for tag, attr, v in s.links:
        if tag == "a" and attr == "href":
            p = unquote(v).split("#")[0].split("?")[0]
            if p and not is_external(p) and not p.startswith("/") and posixpath.normpath("/r/joho1/" + p) in ("/r", "/r/index.html"):
                fails["U"].append(f'ポータルへのリンク: href="{v}"')
            elif p in ("..", "../", "../index.html", "/", "/mikikof-lab/", "/mikikof-lab") \
                    or re.match(r"^https?://mikikof\.github\.io/(mikikof-lab/?(index\.html)?)?$", p):
                fails["U"].append(f'ポータルへのリンク: href="{v}"')

    # B 組み直した物と同じか
    bnote = ""
    if sys.version_info < (3, 11):
        bnote = "（Python 3.11 未満なので飛ばした）"
    else:
        with tempfile.TemporaryDirectory() as td:
            o = Path(td) / "index.html"
            r = subprocess.run([sys.executable, "-B", str(OPS / "build_hub.py"), "--toml", str(a.toml.resolve()), "--out", str(o)],
                               capture_output=True, text=True, encoding="utf-8")
            if r.returncode or not o.is_file():
                lines = r.stderr.strip().splitlines() or ["NG"]
                fails["B"].append(f"組み直せない: {lines[0]}")
            elif o.read_bytes() != raw:
                fails["B"].append("組み直した物と違う（hub.toml を直して build_hub.py で組む。index.html は手で直さない）")

    # G 索引に入っている頁の絵が、索引にもあるか
    gnote = ""

    def git(*args: str):
        try:
            return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True)
        except OSError:
            return None
    r = git("ls-files", "-z", "--", "joho1")
    if r is None or r.returncode:
        gnote = "（git が無いので飛ばした）"
    else:
        tracked = {x.decode("utf-8") for x in r.stdout.split(b"\0") if x}
        show = git("show", ":joho1/index.html") if "joho1/index.html" in tracked else None
        staged = set(re.findall(r'(?:src|srcset)="(img/[^"]+)"', show.stdout.decode("utf-8", "replace"))) if show and not show.returncode else set()
        for x in sorted(staged):
            if "joho1/" + x not in tracked:
                fails["G"].append(f"索引の index.html が指す {x} が索引に無い（joho1/img/ も一緒に commit する）")
        new = sorted(n for n in have if "joho1/img/" + n not in tracked)
        if new:
            gnote = f"（まだ git に入っていない絵 {len(new)} 枚。頁と一緒に commit する）"

    names = {"L": f"相対リンク {nrel} 本", "N": f"教材の数 実物 {total} 本",
             "K": f"授業の回 台帳 {len(want_kai)} 本・カード {len(got_kai)} 本",
             "X": "外部への読み込み", "H": "lang・viewport・title・color-scheme",
             "W": f"禁止語 {len(BANNED)} 語", "S": f"大きさ {len(raw):,} B", "F": "joho1/ のファイル名",
             "J": f"script {len(s.scripts)} 本の構文{jnote}",
             "P": f"強調 {len(s.posters)} 本" + (f"・{pk[0].get('until')} まで" if pk else "（なし）"),
             "D": f"画面に出る期限の日付（{until or 'なし'}）",
             "I": f"絵 {len(s.imgs)} 枚・img/ の合計 {total_img:,} B", "A": f"hub.toml の絵 {nart} 枚の置き場", "U": "ポータルへのリンク 0",
             "B": f"組み直した物と同じ{bnote}", "G": f"git の索引の絵{gnote}"}
    bad = 0
    print(f"check_hub: {f}")
    for k in CHECKS:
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
