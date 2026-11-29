#!/usr/bin/env python3
"""情報Ⅰ ハブ（joho1/index.html）を組む。

    python-sci _ops/build_hub.py [--date YYYY-MM-DD]

正本は _ops/hub.toml。index.html は生成物なので手で直さない。
stdlib だけで動く（tomllib が要るので Python 3.11 以上。python-sci は my-company の 3.13 の Python）。

止まる条件（exit 1）:
  - hub.toml の必須キーが欠けている（「[止める] items[N]: path が無い」の形で、組む前に止まる）
  - lectures/articles/*/・practices/articles/*/・情報Ⅰ_2学期/web資料/*/ の教材が hub.toml に 1 回ずつ載っていない
  - hub.toml にあるのに実物（<path>/index.html）が無い
  - 章・POINT・種類・親の指定が食い違う
  - 回の台帳に対応する回のフォルダが無い
  - [pickup] の urls が [[tools]] の url に無い・until が "YYYY-MM-DD" でない・見出しが 1 行 7 字か札が 1 行 5 字を超える（どちらも 2 行まで）
  - updated が "YYYY-MM-DD" の字でない・[[tools]] の url が重なる
  - 絵（[art] と、教材・章・道具の art・art_wide）が joho1/img/ に無い・joho1/img/ の合計が 300KB を超える
警告だけ（exit 0）:
  - 各頁の題と hub.toml の題が大きく食い違う
  - 説明がスマホ幅の 2 行に収まる目安（DESC_MAX）を超える
  - 題の文節が長く、320px で語の途中で折れる（LEX・CUTS に切れ目を足す）
  - [pickup] の期限が過ぎている（頁からは期限の翌日に自動で消える）

出力は決定的（同じ入力なら同じバイト）。日付は --date で渡す。既定は hub.toml の updated。
"""

from __future__ import annotations

import argparse
import datetime
import html
import json
import re
import struct
import sys
import unicodedata
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.9 など
    print("[中断] tomllib がありません。Python 3.11 以上（python-sci）で動かしてください:\n"
          f"  python-sci {Path(__file__).resolve()}", file=sys.stderr)
    sys.exit(2)

OPS = Path(__file__).resolve().parent          # joho1/_ops/
HUB = OPS.parent                               # joho1/
REPO = HUB.parent                              # mikikof-lab/
TOML = OPS / "hub.toml"
OUT = HUB / "index.html"

# 教材の置き場（ここにあるフォルダはすべて hub.toml に載っていなければならない）
SOURCES = {
    "note": "lectures/articles",
    "bf": "practices/articles",
    "web": "情報Ⅰ_2学期/web資料",
}
NOT_MATERIAL = {"ソース", "絵"}               # web資料/ の下の素材フォルダ（教材ではない）
KIND_ORDER = {"note": 0, "web": 1, "bf": 2}   # 種類の鍵（数えるときの並び）
SEG_ORDER = ("note", "bf", "web")             # 切り替えのボタンの並び

# 必須キー（欠けたら組む前に止める。KeyError の traceback にしない）
TOP_KEYS = ("updated", "title", "page_title", "lead", "kinds", "chapters", "items", "kai", "tango", "tools")
KIND_KEYS = ("key", "label", "hash")
CHAPTER_KEYS = ("no", "name", "points")
POINT_KEYS = ("no", "title")
ITEM_KEYS = ("kind", "path", "chapter", "title", "desc")
KAI_KEYS = ("dir", "hub")
TOOL_KEYS = ("title", "url", "desc")
TANGO_KEYS = ("path", "terms", "title", "desc")
PICKUP_KEYS = ("heading", "sign", "until", "urls")    # [pickup] は無くてもよい（無ければ強調を出さない）

IMG_MAX = 300 * 1024                          # joho1/img/ の合計の上限

errors: list[str] = []
warns: list[str] = []


def err(msg: str) -> None:
    errors.append(msg)


def warn(msg: str) -> None:
    warns.append(msg)


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def norm(s: str) -> str:
    """検索用の正規化（JS 側の norm と同じ: NFKC・小文字・空白を除く）。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s).lower())


def loose(s: str) -> str:
    """題の突き合わせ用（記号と空白を落とす）。"""
    s = unicodedata.normalize("NFKC", s).lower()
    return re.sub(r"[\s|｜()（）\[\]「」『』—―\-・/／:：]", "", s)


DESC_MAX = 38   # 和字 1・英数字と半角空白 0.55 で数えた幅。360px 幅のカードの 2 行（本文 15px）に収まる目安


def desc_width(s: str) -> float:
    return sum(0.55 if ord(ch) < 128 else 1 for ch in s)


def point_label(ps: list[int]) -> str:
    if not ps:
        return ""
    if len(ps) == 1:
        return f"POINT {ps[0]}"
    consecutive = ps == list(range(ps[0], ps[0] + len(ps)))
    if len(ps) >= 3 and consecutive:
        return f"POINT {ps[0]}〜{ps[-1]}"
    return "POINT " + "・".join(str(p) for p in ps)


def page_title(kind: str, index_html: Path) -> str | None:
    s = index_html.read_text(encoding="utf-8", errors="replace")
    if kind == "note":
        m = re.search(r'class="topbar-title"[^>]*>([^<]*)<', s)
        if m:
            return html.unescape(m.group(1)).strip()
    m = re.search(r"<title>([^<]*)</title>", s)
    if not m:
        return None
    t = html.unescape(m.group(1)).strip()
    if kind == "bf":
        t = re.sub(r"\s*\|\s*Practice Lab\s*$", "", t)
    elif kind == "web":
        t = t.split("｜", 1)[1] if "｜" in t else t
    elif kind == "note":
        t = re.split(r"\s*[|｜]\s*", t)[0]
    return t.strip()


def load(path: Path = TOML) -> dict:
    with path.open("rb") as f:
        return tomllib.load(f)


def require(cfg: dict) -> list[str]:
    """組む前に必須キーの欠けを数える。返すのは「items[N]: path が無い」の形の文。"""
    miss: list[str] = []

    def rows(name: str, keys: tuple[str, ...]) -> None:
        v = cfg.get(name)
        if not isinstance(v, list):
            return
        for i, row in enumerate(v):
            if not isinstance(row, dict):
                miss.append(f"{name}[{i}]: 表（{{…}}）になっていない")
                continue
            for k in keys:
                if k not in row:
                    miss.append(f"{name}[{i}]: {k} が無い")

    for k in TOP_KEYS:
        if k not in cfg:
            miss.append(f"{k} が無い")
    for k in ("kinds", "chapters", "items", "tools"):
        if k in cfg and not isinstance(cfg[k], list):
            miss.append(f"{k} が [[{k}]] の並びになっていない")
    rows("kinds", KIND_KEYS)
    rows("chapters", CHAPTER_KEYS)
    rows("items", ITEM_KEYS)
    rows("tools", TOOL_KEYS)
    for i, c in enumerate(cfg.get("chapters") or []):
        if isinstance(c, dict) and isinstance(c.get("points"), list):
            for j, pt in enumerate(c["points"]):
                for k in POINT_KEYS:
                    if not isinstance(pt, dict) or k not in pt:
                        miss.append(f"chapters[{i}].points[{j}]: {k} が無い")
    if "updated" in cfg and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(cfg["updated"]) if isinstance(cfg["updated"], str) else ""):
        miss.append(f'updated は "YYYY-MM-DD"（引用符つき）で書く: {cfg["updated"]!r}')
    tu = [t.get("url") for t in cfg.get("tools") or [] if isinstance(t, dict)]
    for u in sorted({str(x) for x in tu if tu.count(x) > 1}):
        miss.append(f"tools: url {u!r} が 2 回以上ある")
    if isinstance(cfg.get("kai"), dict):
        for k in KAI_KEYS:
            if k not in cfg["kai"]:
                miss.append(f"kai: {k} が無い")
    elif "kai" in cfg:
        miss.append("kai が [kai] の表になっていない")
    if isinstance(cfg.get("tango"), dict):
        for k in TANGO_KEYS:
            if k not in cfg["tango"]:
                miss.append(f"tango: {k} が無い")
    elif "tango" in cfg:
        miss.append("tango が [tango] の表になっていない")
    if isinstance(cfg.get("pickup"), dict):
        for k in PICKUP_KEYS:
            if k not in cfg["pickup"]:
                miss.append(f"pickup: {k} が無い")
    elif "pickup" in cfg:
        miss.append("pickup が [pickup] の表になっていない")
    return miss


def validate(cfg: dict) -> tuple[dict, dict, list[dict]]:
    kinds = {k["key"]: k for k in cfg["kinds"]}
    if set(kinds) != set(KIND_ORDER):
        err(f"kinds が note/web/bf の 3 つではない: {sorted(kinds)}")
    chapters = {c["no"]: c for c in cfg["chapters"]}
    point_ch = {}
    for c in cfg["chapters"]:
        for p in c["points"]:
            if p["no"] in point_ch:
                err(f"POINT {p['no']} が 2 つの章にある")
            point_ch[p["no"]] = c["no"]

    items = cfg["items"]
    seen: dict[str, int] = {}
    ranks: dict[int, str] = {}
    by_path = {it["path"]: it for it in items}
    for i, it in enumerate(items):
        it["_i"] = i
        p = it.get("path", "")
        where = f"items[{i}] {p}"
        if not p.endswith("/"):
            err(f"{where}: path の末尾は / にする")
        seen[p] = seen.get(p, 0) + 1
        if it.get("kind") not in KIND_ORDER:
            err(f"{where}: kind が不明 {it.get('kind')!r}")
            continue
        if not p.startswith(SOURCES[it["kind"]] + "/"):
            err(f"{where}: {it['kind']} の教材は {SOURCES[it['kind']]}/ の下に置く")
        if it.get("chapter") not in chapters:
            err(f"{where}: chapter {it.get('chapter')!r} が章の一覧にない")
        for pt in it.get("points", []):
            if point_ch.get(pt) != it.get("chapter"):
                err(f"{where}: POINT {pt} は {it.get('chapter')}章 の POINT ではない")
        if it.get("points") != sorted(it.get("points", [])):
            err(f"{where}: points は小さい順に書く")
        for key in ("title", "desc"):
            if not it.get(key):
                err(f"{where}: {key} が空")
        if it["kind"] == "bf" and not it.get("label"):
            err(f"{where}: ベストフィットには label（例「3章 09」）を付ける")
        if it["kind"] in ("note",) and not it.get("points"):
            err(f"{where}: 学習ノートには POINT が要る")
        if "parent" in it:
            par = by_path.get(it["parent"])
            if it["kind"] != "web":
                err(f"{where}: parent は Web資料だけ")
            elif par is None or par.get("kind") != "web" or "parent" in par:
                err(f"{where}: parent {it['parent']} が主の Web資料として載っていない")
            if "rank" in it:
                err(f"{where}: 旧い版（parent あり）は棚に出さないので rank を付けない")
            if not it.get("sub_label"):
                err(f"{where}: 旧い版には sub_label（例「POINT 17 だけの版」）を付ける")
        elif it["kind"] == "web":
            r = it.get("rank")
            if not isinstance(r, int):
                err(f"{where}: Web資料には rank（棚の並び。1 が最新）を付ける")
            elif r in ranks:
                err(f"{where}: rank {r} が {ranks[r]} と重なる")
            else:
                ranks[r] = p
        n = desc_width(it.get("desc", ""))
        if n > DESC_MAX:
            warn(f"{where}: 説明が {n:.1f}（目安 {DESC_MAX} 以下。360px 幅のカードで 2 行を超えて切れる）")
    for p, n in seen.items():
        if n > 1:
            err(f"{p} が hub.toml に {n} 回載っている")
    return kinds, chapters, items


def reconcile(items: list[dict]) -> None:
    listed = {it["path"] for it in items}
    actual: set[str] = set()
    for kind, base in SOURCES.items():
        for d in sorted((REPO / base).iterdir()):
            if not d.is_dir() or d.name.startswith((".", "_")) or d.name in NOT_MATERIAL:
                continue
            if not (d / "index.html").is_file():
                continue
            actual.add(f"{base}/{d.name}/")
    for p in sorted(actual - listed):
        err(f"実物があるのに hub.toml に無い: {p}（[[items]] に 1 行足す）")
    for p in sorted(listed - actual):
        err(f"hub.toml にあるのに実物が無い: {p}index.html")
    for it in items:
        f = REPO / it["path"] / "index.html"
        if not f.is_file():
            continue
        t = page_title(it["kind"], f)
        if t is None:
            warn(f"{it['path']}: 頁の題が読めない")
            continue
        a, b = loose(it["title"]), loose(t)
        if a not in b and b not in a:
            warn(f"{it['path']}: 題が食い違う（hub.toml「{it['title']}」／頁「{t}」）")


def load_tango(cfg: dict) -> dict:
    """単語帳の入口に出す語の数と POINT の範囲を、語の正本から数える。"""
    t = cfg["tango"]
    if not (REPO / t["path"] / "index.html").is_file():
        err(f"tango: {t['path']}index.html が無い")
    try:
        data = json.loads((REPO / t["terms"]).read_text(encoding="utf-8"))
        terms = data["terms"]
        pts = sorted({p for x in terms for p in (x.get("points") or [x["point"]])})
    except (OSError, ValueError, KeyError, TypeError) as e:
        err(f"tango: {t['terms']} が読めない（{e}）")
        return dict(t, n=0, lo=0, hi=0)
    if not terms or not pts:
        err(f"tango: {t['terms']} に語が無い")
        return dict(t, n=0, lo=0, hi=0)
    return dict(t, n=len(terms), lo=pts[0], hi=pts[-1])


def check_pickup(cfg: dict) -> None:
    """「授業で多く扱えなかった箇所」の期限と行き先を確かめる。"""
    pk = cfg.get("pickup")
    if not pk:
        return
    for k in ("heading", "sign"):
        if not isinstance(pk[k], str) or not pk[k].strip():
            err(f"pickup: {k} が空")
        elif re.search(r"\d+\s*[/／月]\s*\d+", pk[k]):
            err(f"pickup: {k} に日付を書かない（画面に日付は出さない）: {pk[k]!r}")
    urls, known = pk["urls"], {t["url"] for t in cfg["tools"]}
    if not isinstance(urls, list) or not 1 <= len(urls) <= 4 or len(set(map(str, urls))) != len(urls):
        err(f"pickup: urls は 1〜4 つ（重なりなし）で書く: {urls!r}")
    else:
        for u in urls:
            if u not in known:
                err(f"pickup: urls の {u!r} が [[tools]] の url に無い")
        for t in (x for x in cfg["tools"] if len(urls) > 2 and x["url"] in urls):      # 3 つからはタイル。正方形の絵が要る
            for k in ("pick", "pick_sub"):
                if k in t and not isinstance(t[k], str):
                    err(f'pickup: {t["url"]} の {k} は字で書く: {t[k]!r}')
            rel = t.get("tile")
            try:
                if not rel or len(set(img_size(rel))) != 1:
                    err(f'pickup: {t["url"]} に tile（正方形の絵）が要る: {rel!r}')
            except (OSError, ValueError, IndexError, struct.error, TypeError):
                err(f'pickup: {t["url"]} の tile が読めない: {rel!r}')
    until = pk["until"]
    try:
        if not isinstance(until, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", until):
            raise ValueError
        last = datetime.date.fromisoformat(until)
    except ValueError:
        err(f'pickup: until は "YYYY-MM-DD"（引用符つき）で書く: {until!r}')
        return
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date()
    if today > last:
        warn(f"pickup: 期限 {until} を過ぎている（頁には出ない）。hub.toml の [pickup] を消すか、until を替える")


def load_kai(cfg: dict) -> list[dict]:
    kdir = REPO / cfg["kai"]["dir"]
    out = []
    for f in sorted(kdir.glob("*.toml")):
        with f.open("rb") as fh:
            k = tomllib.load(fh)
        no, slug, theme = k.get("no"), k.get("slug"), k.get("theme", "")
        folder = f"情報Ⅰ_2学期/第{no:02d}回_{slug}/"
        if not (REPO / folder / "index.html").is_file():
            err(f"回の台帳 {f.name} に対応する {folder}index.html が無い")
        parts = re.split(r"\s*―\s*", theme, maxsplit=1)
        title, sub = (parts[1], parts[0]) if len(parts) == 2 else (theme, "")
        anchor = k.get("anchor", {})
        pt = anchor.get("id") if anchor.get("kind") == "lec" else None
        out.append({"no": no, "path": folder, "title": title, "sub": sub, "point": pt})
    out.sort(key=lambda x: x["no"])
    if not out:
        err(f"回の台帳が 1 本も無い: {kdir}")
    return out


# ---------------------------------------------------------------------------
# 見た目と動き（1 つずつの文字列）

FAVICON = ("data:image/svg+xml,"
           "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
           "%3Cpath fill='%231f3648' d='M0 0h32v32H0z'/%3E"
           "%3Cpath fill='%23e3c77d' d='M9 5h14v3h-4.5v16H23v3H9v-3h4.5V8H9z'/%3E"
           "%3Cpath fill='none' stroke='%23c9a54e' d='M2.5 2.5h27v27h-27z'/%3E%3C/svg%3E")

CSS = r"""
/* 色・書体・線の太さ。金の字は紺の地にだけ置く（スチールブルーの地では白だけ）。赤は「いま押してほしい所」だけ */
:root{color-scheme:light;
 --ink:#1f3648;--ink2:#4a5d6e;--line:#b7c6d3;--soft:#eef3f7;--mist:#dfe8ef;
 --navy:#1f3648;--navy2:#14273a;--navy3:#34506a;--steel:#456d8f;--deep:#396683;
 --gold:#c9a54e;--goldt:#e3c77d;--red:#d42b23;--red-dk:#9e1c16;--sky:#9fd9f0;--sky1:#e3f4fb;--sky-dk:#4fa7cf;
 --jp:-apple-system,BlinkMacSystemFont,"Hiragino Sans","Hiragino Kaku Gothic ProN","Noto Sans JP","Noto Sans CJK JP","Yu Gothic UI","Yu Gothic",Meiryo,sans-serif;
 --min:"Hiragino Mincho ProN","Hiragino Mincho Pro","Yu Mincho",YuMincho,"Noto Serif JP","Noto Serif CJK JP",serif;
 --disp:"Bodoni 72",Didot,"Bodoni MT","Times New Roman","Noto Serif",serif;
 --gut:16px;--rad:6px;--H:59px;--T:54px}
*{box-sizing:border-box}
[hidden]{display:none!important}
html{-webkit-text-size-adjust:100%;text-size-adjust:100%;background:#fff;scroll-padding-top:calc(var(--H) + var(--T))}
@media(prefers-reduced-motion:no-preference){html{scroll-behavior:smooth}}
body{margin:0;background:#fff;color:var(--ink);font:16px/1.6 var(--jp);font-variant-numeric:tabular-nums;line-break:strict;word-break:keep-all;overflow-wrap:anywhere;-webkit-tap-highlight-color:transparent}
a{color:inherit;text-decoration:none}
button,input{font:inherit;color:inherit}button{cursor:pointer}
h1,h2,h3,p,ul,ol{margin:0;padding:0}ul,ol{list-style:none}
img{display:block}
b.n,.n{font-family:var(--disp);font-weight:700;line-height:1;white-space:nowrap;font-variant-numeric:lining-nums tabular-nums}
.t{font-weight:700;text-wrap:balance}
:focus-visible{outline:3px solid var(--navy);outline-offset:2px}
.bar :focus-visible,.resume:focus-visible,.pk :focus-visible,.wb:focus-visible,.fb[aria-expanded=true]:focus-visible{outline-color:var(--goldt)}
.resume:focus-visible{outline-offset:-4px}
.vh{position:absolute!important;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
html:not(.js) .js{display:none!important}
svg.a{flex:none;width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}

/* 紺の帯 */
.bar{position:sticky;top:0;z-index:20;background:var(--navy);color:#fff;border-bottom:3px double var(--gold)}
.bar-in{max-width:1180px;height:56px;margin:0 auto;padding:0 var(--gut);display:flex;align-items:center}
.bar h1{flex:1;min-width:0;font:600 22px/1.2 var(--min);letter-spacing:.14em;color:var(--goldt);white-space:nowrap}
.bar h1::before{content:"";display:inline-block;width:8px;height:8px;margin:0 13px 0 3px;border:1.5px solid var(--gold);transform:rotate(45deg);vertical-align:4px}
.go{display:flex;align-items:center;gap:7px;min-height:44px;margin-right:-8px;padding:0 8px;font-size:16px;font-weight:700;border-radius:var(--rad)}
.go svg.a{width:22px;height:22px}
.go:active{background:var(--navy3)}

/* 続きから */
.resume{display:block;background:var(--navy2);color:#fff}
.resume .in{max-width:1180px;height:44px;margin:0 auto;padding:0 10px 0 var(--gut);display:flex;align-items:center;gap:10px}
.resume .k{flex:none;font:600 15px/1 var(--min);letter-spacing:.06em;color:var(--goldt)}
.resume .l{flex:none;font-size:13px;display:flex;align-items:baseline;gap:5px}.resume .l b{font-size:17px}
.resume .t{flex:1;min-width:0;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.resume:active{background:var(--navy3)}

/* 主役の区画 */
.pk{background:var(--steel);color:#fff;border-bottom:3px double var(--gold);padding:10px var(--gut) 14px}
.hd{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:end;--sg:clamp(90px,27.4vw,112px)}
.hd h2{padding-bottom:17px;font:600 clamp(31px,10.25vw,44px)/1.27 var(--min);letter-spacing:.01em;white-space:nowrap}
.hd h2 i{display:block;font-style:normal}
.sg{position:relative;z-index:1;width:var(--sg);margin-bottom:-1px}
.sg img{width:100%;height:auto}
.sg p{position:absolute;left:3.8%;top:4.4%;width:91%;height:26%;background:#fbf3e1;display:flex;flex-direction:column;align-items:center;justify-content:center;color:var(--navy);font:800 max(12px,calc(var(--sg)*.126))/1.26 var(--jp);letter-spacing:-.04em;font-feature-settings:"palt";white-space:nowrap}
.fr{position:relative;display:grid;gap:6px;margin:0 -8px;padding:5px;border:3px double var(--gold);border-radius:var(--rad)}
.card{display:grid;grid-template-columns:clamp(104px,36vw,140px) minmax(0,1fr);min-height:160px;border:2px solid var(--navy);border-bottom-width:4px;border-radius:var(--rad);background:#fff;color:var(--navy);overflow:hidden}
.sc{position:relative;min-height:100%;border-right:2px solid var(--navy);background:#141c39}
.sc picture{display:contents}.sc img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.sc.fit img{object-fit:contain;inset:8px;width:calc(100% - 16px);height:calc(100% - 16px)}
.sc::after{content:"";position:absolute;inset:4px;border:1px solid var(--goldt);border-radius:2px}
.tx{display:flex;flex-direction:column;min-width:0;padding:8px 10px 9px}
.tx .t{font-size:18px;font-weight:800;line-height:1.3;font-feature-settings:"palt"}
.tx .d{margin:2px 0 8px;font-size:15px;line-height:1.45;color:var(--ink2);font-feature-settings:"palt"}
.op{position:relative;display:flex;align-items:center;justify-content:center;gap:4px;height:42px;margin-top:auto;border:2px solid var(--red-dk);border-bottom-width:4px;border-radius:var(--rad);background:var(--red);color:#fff;font-size:17px;font-weight:800;line-height:1;letter-spacing:.04em;text-indent:.04em;padding-top:2px}
.op::after{content:"";position:absolute;inset:2px;border:1px solid #f7c6bf;border-radius:3px}
.card:active{background:var(--sky1)}.card:active .op{background:#bb251e}
.many .hd{--sg:clamp(92px,24.6vw,104px)}
.many .hd h2{font-size:clamp(19px,calc((100vw - 148px)/8),36px);padding-bottom:14px}
.fr.q{grid-template-columns:repeat(2,minmax(0,1fr))}
.tile{grid-template-columns:auto minmax(0,1fr)!important;grid-template-rows:1fr auto!important;align-items:center;gap:6px 8px;min-height:0;padding:7px}
.tile .sc{width:60px;height:60px;min-height:0;border:2px solid var(--navy);border-radius:4px;overflow:hidden;background:#fff}
.tile .sc::after{content:none}
.tile .tx{padding:0}.tile .tx .t{font-size:17px;line-height:1.28}
.tile .u{font-size:13px;line-height:1.3;color:var(--ink2);font-feature-settings:"palt"}
.tile .op{grid-column:1/-1;height:34px;margin:0;font-size:15px;border-bottom-width:3px;padding-top:1px}
.q .tile:nth-child(odd):last-child{grid-column:1/-1}
.alt{display:none}
.past #pickup{display:none}.past .alt{display:block}.past .tango{display:none}

.card.np{grid-template-columns:minmax(0,1fr)!important;grid-template-rows:auto!important;min-height:0}
.hd .h{padding-bottom:12px;font:600 clamp(34px,11vw,48px)/1.2 var(--min);letter-spacing:.06em}
.alt .hd{--sg:clamp(84px,25vw,104px)}.alt .sg{margin-right:6px}
.bn{display:flex;align-items:baseline;font-size:18px;font-weight:700}.bn{white-space:nowrap}.bn .n{font-size:clamp(66px,21.5vw,84px);line-height:.95;margin-right:8px}
.bn .rg{margin-left:auto;font-size:16px;font-weight:400;color:var(--ink2);white-space:nowrap}
.alt .tx{padding:12px 16px 14px}.alt .tx .t{display:none}.alt .tx .d{margin:6px 0 12px;font-size:16px}.alt .op{height:52px;font-size:18px}

/* 単語帳 */
.tango{position:relative;display:grid;grid-template-columns:auto minmax(0,1fr) auto 20px;align-items:center;gap:0 12px;min-height:84px;margin:22px var(--gut) 0;padding:0 10px 0 12px;border:2px solid var(--navy);border-bottom-width:4px;border-radius:var(--rad);background:#fff}
.tango .bk{align-self:end;width:auto;height:72px;margin-bottom:-1px}
.tango .t{display:block;font-size:22px;font-weight:800;line-height:1.3;letter-spacing:.04em}
.tango .rg{font-size:15px;line-height:1.4;color:var(--ink2);white-space:nowrap}
.tango .tn{font-size:16px;font-weight:700;white-space:nowrap}.tango .tn .n{font-size:50px;margin-right:4px}
.tango .td{display:none}
.tango:active{background:var(--sky1)}

/* 見出し（紺の縁の吹き出し） */
.sh{position:relative;display:flex;align-items:flex-end;justify-content:space-between;gap:12px;margin-bottom:18px}
.sh h2{position:relative;padding:4px 14px;border:2px solid var(--navy);border-radius:8px;background:#fff;font:800 19px/1.4 var(--jp);letter-spacing:.04em;white-space:nowrap}
.sh h2::before,.sh h2::after{content:"";position:absolute;width:0;height:0;border:solid transparent;border-bottom:0}
.sh h2::before{left:16px;bottom:-11px;border-width:11px 9px 0;border-top-color:var(--navy)}
.sh h2::after{left:18px;bottom:-8px;border-width:9px 7px 0;border-top-color:#fff}
.sh p{font-size:15px;color:var(--ink2)}
.web,.kai,.tools{padding:28px var(--gut) 0}

/* 2学期のWeb資料 */
.wl{border-top:2px solid var(--navy)}
.w{display:grid;grid-template-columns:minmax(74px,max-content) minmax(0,1fr) 46px 18px;align-items:center;gap:0 6px;min-height:68px;border-bottom:1.5px solid var(--line)}
.w .n{font-size:27px;letter-spacing:-.01em;white-space:nowrap}
.w .t{padding:8px 0;font-size:16.5px;line-height:1.36;font-feature-settings:"palt"}
.w .p{align-self:end;justify-self:center;margin-bottom:-1.5px}
.w .p img{width:auto;max-width:54px;height:50px;object-fit:contain;object-position:bottom}
.w svg.a,.it svg.a,.kr svg.a,.tr svg.a,.r svg.a{width:18px;height:18px}
.subs{display:grid;grid-template-columns:1fr 1fr;border-bottom:1.5px solid var(--line);background:var(--soft)}
.subs a{padding:7px 8px 8px 10px;font-size:15px;line-height:1.35;font-feature-settings:"palt"}
.subs a+a{border-left:1.5px solid var(--line)}
.subs .s{display:block;text-wrap:balance}
.subs small,.wk small{display:block;font-size:13px;color:var(--ink2)}
.w:active,.it:active,.kr:active,.tr:active,.r:active,.subs a:active{background:var(--sky1)}

/* 章と POINT */
.toc,.top{display:contents}
.th{padding:32px var(--gut) 0}.th:focus{outline:0}
.th .sh{margin-bottom:0}
.th .sh img{width:auto;height:62px;margin:0 14px -3px 0;position:relative;z-index:1}
.th h2{margin-bottom:16px}
.sb{padding:0 var(--gut);background:#fff}
.qb{position:relative;display:flex;align-items:center;height:52px;border:2px solid var(--navy);border-bottom-width:4px;border-radius:var(--rad);background:#fff}
.qb>svg.a{position:absolute;left:13px;width:22px;height:22px;pointer-events:none}
.qb input{flex:1;min-width:0;height:100%;padding:0 48px 0 46px;border:0;border-radius:4px;background:none;font-size:17px;-webkit-appearance:none;appearance:none;outline:0}
.qb input::placeholder{color:#5d6d7d;opacity:1}
.qb input::-webkit-search-cancel-button{display:none}
.qb:focus-within{outline:3px solid var(--navy);outline-offset:2px}
.qb button{position:absolute;right:2px;width:44px;height:44px;display:flex;align-items:center;justify-content:center;border:0;background:none;padding:0}
.sgw{padding:10px var(--gut) 0}
.seg{display:flex;border:2px solid var(--navy);border-radius:var(--rad);overflow:hidden;background:#fff}
.seg button{position:relative;flex:1 1 auto;min-height:54px;padding:3px 4px 5px;border:0;border-left:2px solid var(--navy);background:#fff;font-size:14px;line-height:1.3;white-space:nowrap;color:var(--navy);font-feature-settings:"palt"}
.seg button:first-child{border-left:0}
.seg button span{display:block}.seg .c{font:700 20px/1.1 var(--disp)}
.seg button[aria-pressed=true]{background:var(--sky);font-weight:800}
.seg button[aria-pressed=true]::after{content:"";position:absolute;left:0;right:0;bottom:0;height:4px;background:var(--navy)}
.seg button:focus-visible{outline-offset:-5px;outline-color:var(--navy)}

/* 章へ飛ぶ帯 */
.tabs{position:sticky;top:var(--H);z-index:10;margin-top:12px;background:#fff;border-bottom:1px solid var(--gold)}
.tabs ul{display:flex;height:calc(var(--T) - 1px);margin-right:var(--gut);padding:0 0 0 4px;overflow-x:auto;scrollbar-width:none}
.tabs ul::-webkit-scrollbar{display:none}
.tabs li{flex:1 0 0;min-width:38px;display:flex}.tabs li.js{position:sticky;right:0;z-index:1;background:#fff}
.tabs li>a,.tabs li>button{position:relative;flex:1;display:flex;align-items:center;justify-content:center;min-height:44px;padding:0 2px;border:0;background:none;font-size:15px;font-weight:700;white-space:nowrap;color:var(--navy)}
.tabs .n{font-size:21px}.tabs .ln,.tabs .cn{display:none}
.tabs a.on{background:var(--sky1)}
.tabs a.on::after{content:"";position:absolute;left:0;right:0;bottom:0;height:4px;background:var(--navy)}
.tabs a.off{color:#65768a;font-weight:400}
.tabs :focus-visible{outline-offset:-4px}
.fb{border:2px solid var(--navy)!important;border-radius:4px;margin:4px 0 4px 2px;min-height:0!important;padding:0 2px!important;font-size:14px!important}
.fb[data-f]{background:var(--sky)!important;font-feature-settings:"palt";letter-spacing:-.04em}
.fb[aria-expanded=true]{background:var(--navy)!important;color:#fff!important}
.fp{position:absolute;left:0;right:0;top:100%;padding:10px var(--gut) 12px;background:#fff;border-top:1px solid var(--gold);border-bottom:3px double var(--gold)}

/* 結果 */
.rs{display:flex;align-items:center;justify-content:space-between;gap:12px;min-height:56px;padding:8px var(--gut)}
.rs p{font-size:17px;font-weight:800;line-height:1.35;font-feature-settings:"palt"}
.rs p .n{font-size:26px;margin:0 3px 0 5px}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:46px;padding:0 14px;border:2px solid var(--navy);border-bottom-width:4px;border-radius:var(--rad);background:#fff;font-size:16px;font-weight:700;color:var(--navy);white-space:nowrap}
.btn:active{background:var(--sky1)}
.res{margin:0 var(--gut);border-top:2px solid var(--navy)}
.r{display:grid;grid-template-columns:96px minmax(0,1fr) 18px;align-items:center;gap:0 8px;min-height:60px;border-bottom:1.5px solid var(--line)}
.r .k{padding:6px 0 7px;font-size:13px;font-weight:700;line-height:1.25;color:var(--ink2);white-space:nowrap;font-feature-settings:"palt"}.r .k small{display:block;font-size:13px;font-weight:400;letter-spacing:-.02em}
.r .k .n{display:block;font-size:24px;color:var(--navy)}
.r .x{padding:8px 0}.r .t{display:block;font-size:17px;line-height:1.36;font-feature-settings:"palt"}.r .m{display:block;font-size:15px;line-height:1.45;color:var(--ink2)}
.nil{padding:26px var(--gut) 20px}
.nil>div{display:flex;align-items:flex-end;border-bottom:1px solid var(--gold)}
.nil img{width:auto;height:84px;margin-bottom:-2px}
.nil p{margin:14px 0 14px;font-size:18px;font-weight:800;line-height:1.4}.nil p span{white-space:nowrap}
.nil .btn+.btn{margin-left:8px}

/* 章の表 */
.ch{padding:0 var(--gut)}
.cl{display:flex;justify-content:flex-end;align-items:flex-end;height:66px;border-bottom:1px solid var(--gold);padding-right:8px}
.cl:empty{height:44px}.ch:first-child .cl:empty{height:14px;border:0}[data-f] .ch:first-child .cl:empty{height:0;border-bottom:1px solid var(--gold)}.ch:first-child .cl:empty+.rib{margin-top:0}[data-f] .ch:first-child .cl:empty+.rib{margin-top:10px}
.cl img{width:auto;height:54px;margin-bottom:-2px}
.ch:nth-child(even) .cl{padding-right:68px}
.lab{position:relative;margin-top:10px;padding:10px 10px 12px;background:var(--steel);color:#fff;border:3px double var(--gold);border-radius:var(--rad)}
.lh{display:flex;align-items:flex-end;justify-content:space-between}
.lh .h{padding:0 0 9px 2px;font:600 clamp(20px,7.2vw,28px)/1.28 var(--min);letter-spacing:.02em;overflow-wrap:normal}
.lh img{position:relative;z-index:1;width:auto;height:clamp(56px,17.4vw,68px);margin:0 4px -1px 4px}
.lab .card::after{content:"";position:absolute;inset:0}
.lab .card{scroll-margin:10px;grid-template-columns:clamp(104px,34vw,132px) minmax(0,1fr);grid-template-rows:auto;min-height:150px}
.lab .sc{min-height:100%;border:0;border-right:2px solid var(--navy);background:#fff}
.lab .sc::after{border-color:var(--gold)}
.lab .tx{justify-content:center;padding:10px 12px}.lab .tx .d{margin:0 0 10px;font-size:16px}.lab .op{margin-top:0}
.lab :focus-visible{outline-color:var(--goldt)}
[data-f] .lab{display:none}
html:not([data-f]) .hl .col span:nth-child(n+3){display:none}
.rib{display:flex;align-items:baseline;width:fit-content;max-width:100%;margin:10px 0 8px;padding:3px 26px 4px 12px;background:var(--sky);font:800 17px/1.4 var(--jp);color:var(--navy);clip-path:polygon(0 0,100% 0,calc(100% - 10px) 50%,100% 100%,0 100%)}
.rib .n{font-size:24px;margin-right:11px}
.col{display:grid;grid-template-columns:minmax(0,1fr) var(--bf);font-size:13px;font-weight:700;line-height:1.2;color:var(--ink2);padding-bottom:5px}
.ch{--bf:120px;--no:38px}.col span:nth-child(n+3){display:none}
.col>span:first-child{padding-left:9px}.col .cb{padding-left:10px}
.blk{display:grid;grid-template-columns:minmax(0,1fr) var(--bf);margin-bottom:6px;border:1.5px solid var(--line);border-radius:4px;background:#fff;overflow:hidden}
.ns{display:grid}
.it{display:grid;align-items:center;min-height:52px;padding:4px 6px 4px 9px}
.it .t{line-height:1.32;font-size:16px;font-feature-settings:"palt"}
.it .d{display:none}
.it:focus-visible{outline-offset:-4px}
.nt{grid-template-columns:minmax(var(--no),max-content) minmax(0,1fr) 16px}
.nt+.nt{border-top:1.5px solid var(--line)}
.nt .n{font-size:25px}
.it svg.a{width:16px;height:16px}
.bf{grid-template-columns:minmax(0,1fr) 16px;align-content:center;gap:1px 2px;border-left:1.5px solid var(--sky-dk);background:var(--sky1);box-shadow:inset 0 -4px 0 var(--sky-dk);padding:5px 6px 9px 9px}
.bf .lb{font-size:13px;font-weight:700;line-height:1.1;white-space:nowrap}.bf .lb .n{font-size:21px;margin-right:4px}
.bf .t{grid-column:1/-1;font-size:14px;line-height:1.36}.bf.s .t{font-size:13px;letter-spacing:-.02em}
.bf .pp2{grid-column:1/-1;font-size:13px;line-height:1.3;color:var(--ink2)}
.bf.same .t,.bf.cov .pp2{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.bf.wide{grid-column:1/-1;grid-template-columns:auto minmax(0,1fr) auto 16px;gap:0 10px;border-left:0}.bf.wide>*{grid-row:1}.bf.wide .t{grid-column:2;font-size:16px}.bf.wide .pp2{grid-column:3}.bf.wide svg.a{grid-column:4}
.st{grid-column:1/-1;grid-template-columns:auto minmax(0,1fr) 16px;gap:0 12px;border-left:0;padding:5px 6px 8px 9px}
.st .t{grid-column:auto;font-size:16px}
.wb{grid-column:1/-1;grid-template-columns:auto minmax(0,1fr) 16px;gap:0 9px;min-height:48px;background:var(--steel);color:#fff}
.ns+.wb,.bf+.wb{margin-top:0}
.wb small{font-size:13px;font-weight:700;margin-right:6px}.wb .n{font-size:21px}
.wb+.wb{border-top:1.5px solid #fff}
.wb:active{background:var(--deep)}
.kids{grid-column:1/-1;display:grid;grid-template-columns:1fr 1fr;background:var(--soft)}
.wk{display:block;padding:7px 8px 8px 9px}.wk .t{font-size:15px;font-weight:400;display:block}
.wk+.wk{border-left:1.5px solid var(--line)}
[data-f] .blk{grid-template-columns:minmax(0,1fr)}
[data-f] .col,[data-f] .kids[hidden]{display:none}
[data-f] .rib{margin-bottom:10px}
[data-f=bf] .bf:not(.st){border-left:0;grid-template-columns:minmax(var(--no),max-content) minmax(0,1fr) 16px;padding:5px 6px 8px 9px}
[data-f=bf] .bf:not(.st) .lb{grid-row:1/span 2}[data-f=bf] .bf .lb .n{font-size:25px}[data-f=bf] .bf .q{display:none}
[data-f=bf] .bf:not(.st) .t,[data-f=bf] .bf .pp2{position:static;width:auto;height:auto;clip-path:none;grid-column:2}
[data-f=bf] .bf:not(.st) .t{font-size:16px;grid-row:1}[data-f=bf] .bf .pp2{grid-row:2}
[data-f=bf] .bf:not(.st) svg.a{grid-column:3;grid-row:1/span 2}
[data-f=web] .kids .wk{min-height:52px}

/* 授業の回・ほかの道具 */
.kai,.tools{padding-top:40px;scroll-margin-top:-14px}
.kai .sh img,.tools .sh img{width:auto;height:58px;margin:0 10px -20px 0}
.kl,.tl{border-top:2px solid var(--navy)}
.kr{display:grid;grid-template-columns:38px minmax(0,1fr) auto 18px;align-items:center;gap:0 6px;min-height:54px;border-bottom:1.5px solid var(--line)}
.kr>.n{font-size:25px}.kr .t{display:block;font-size:16.5px;line-height:1.36;font-feature-settings:"palt"}
.kr .x{padding:5px 0}.kr .d{display:none}
.kr .p{font-size:13px;color:var(--ink2);white-space:nowrap}.kr .p .n{font-size:19px;margin-left:4px;color:var(--navy)}
.more{display:flex;justify-content:space-between;width:100%;margin-top:14px;min-height:52px;font-size:17px}
.tr{display:grid;grid-template-columns:minmax(0,1fr) 18px;align-items:center;gap:0 10px;min-height:68px;padding:9px 0;border-bottom:1.5px solid var(--line)}
.tr .t{display:block;font-size:17px;line-height:1.36}.tr .d{display:block;font-size:15px;line-height:1.5;color:var(--ink2);font-feature-settings:"palt"}

/* いちばん下 */
footer{max-width:1180px;margin:34px auto 0;padding:0}
.fl{display:grid;gap:10px;padding:0 var(--gut)}
.fl .btn{justify-content:space-between;min-height:52px;font-size:17px}
footer p{padding:12px var(--gut) 0;font-size:15px;color:var(--ink2)}
.line{position:relative;z-index:1;display:flex;justify-content:center;align-items:flex-end;gap:2.4vw;margin-top:26px;padding:0 var(--gut)}
.line img{width:auto;height:clamp(37px,11.7vw,48px);margin-bottom:-1px}
.end{height:26px;border-top:3px double var(--gold);background:var(--navy)}

/* 検索しているあいだは、欄のすぐ下から結果を並べる */
.srch .idx{min-height:calc(100vh - var(--H))}
.srch .sb{position:sticky;top:var(--H);z-index:9;margin-top:-8px;padding-top:8px;padding-bottom:8px;border-bottom:1px solid var(--gold)}
.srch .sgw,.srch .tabs,.srch .lists{display:none}
.srch .res{margin-bottom:24px}

@media(hover:hover){.card:hover .t,.tango:hover .t,.w:hover .t,.subs a:hover,.it:hover .t,.kr:hover .t,.tr:hover .t,.r:hover .t,.resume:hover .t,.lab:hover .h{text-decoration:underline;text-decoration-thickness:2px;text-underline-offset:4px}.btn:hover{background:var(--sky1)}}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}
@media(max-width:379px){
 .tabs ul{padding-left:0}
 .ch{--bf:111px;--no:31px}.it{padding-left:7px}.it .t{font-size:15px}.nt .n{font-size:22px}.bf .t{font-size:13px}.bf.s .t{font-size:12.5px;letter-spacing:-.03em}
 .w{grid-template-columns:minmax(66px,max-content) minmax(0,1fr) 42px 16px}.w .n{font-size:24px}.w .t{font-size:16px}
 .tango{gap:0 9px;padding:0 6px 0 9px}.tango .bk{height:62px}.tango .tn .n{font-size:42px}.tango .t{font-size:20px}
 .seg button{font-size:13px;padding-left:1px;padding-right:1px}
.tile{padding:6px;column-gap:7px}.tile .sc{width:54px;height:54px}.tile .tx .t{font-size:15.5px}.tile .u{font-size:12px}
}
@media(max-width:359px){
 .tile{padding:5px;column-gap:5px}.tile .sc{width:48px;height:48px}.tile .tx .t{font-size:15px;letter-spacing:-.02em}
}
@media(max-width:339px){
 .tabs li{min-width:0;flex-grow:1}.tabs a{font-size:14px!important}
 :root{--gut:12px}
 .sh h2{font-size:17px;padding:4px 10px}
 .ch{--bf:105px;--no:28px}.nt{grid-template-columns:minmax(var(--no),max-content) minmax(0,1fr);padding-right:4px;gap:0 3px}.nt svg.a{display:none}.nt .t{letter-spacing:-.02em}
 .bf{padding-left:7px;padding-right:4px}
 .rib{font-size:16px;padding-left:10px;padding-right:20px}.rib .n{margin-right:8px;font-size:22px}
 .tx{padding:7px 8px 8px}.tx .t{font-size:17px}
.tile{padding:5px;column-gap:5px}.tile .sc{width:44px;height:44px}.tile .tx .t{font-size:15px;letter-spacing:-.02em}
 .resume .l{display:none}
 .seg button{font-size:12px;letter-spacing:-.04em}
 .tango .t{font-size:18px;letter-spacing:0}.tango .rg{font-size:14px}.tango .tn .n{font-size:38px}
}
@media(min-width:720px){
 :root{--gut:24px}
 main{max-width:760px;margin:0 auto}
 .bar-in,.resume .in{max-width:760px}
 .pk{margin:22px var(--gut) 0;padding:10px 18px 18px;border:3px double var(--gold);border-radius:var(--rad)}
 .hd h2{font-size:44px;padding-bottom:16px}.hd h2 i{display:inline}.hd{--sg:112px}
 .fr{grid-template-columns:1fr 1fr;gap:12px;margin:0;padding:0;border:0}
 .card{grid-template-columns:minmax(0,1fr);grid-template-rows:200px auto}
 .sc{min-height:0;border-right:0;border-bottom:2px solid var(--navy)}
 .tx{padding:10px 14px 14px}.tx .t{font-size:20px}.tx .d{margin-bottom:12px}
 .many .hd{--sg:100px}.many .hd h2{font-size:clamp(31px,calc((100vw - 230px)/13),40px);padding-bottom:14px}
.fr.q{gap:10px}.tile{padding:10px;column-gap:14px}.tile .sc{width:72px;height:72px;border:2px solid var(--navy)}.tile .tx{padding:0}.tile .tx .t{font-size:20px}.tile .u{font-size:15px}.tile .op{height:38px;font-size:16px}
.fr.one{grid-template-columns:minmax(0,1fr)}
.fr.one .card{grid-template-columns:240px minmax(0,1fr);grid-template-rows:auto}
 .fr.one .sc{border-bottom:0;border-right:2px solid var(--navy);min-height:180px}
 .tango{grid-template-columns:auto auto minmax(0,1fr) auto 20px;gap:0 18px;padding:0 16px 0 18px}
 .tango .td{display:block;font-size:15px;color:var(--ink2);line-height:1.5}
 .w{grid-template-columns:minmax(92px,max-content) minmax(0,1fr) 70px 20px;min-height:66px}.w .n{font-size:31px}.w .t{font-size:18px}
 .subs a{padding-left:16px}.subs a:first-child{padding-left:94px}
 .sh h2{font-size:20px}
 .seg button{font-size:16px}.seg .c{font-size:22px}
 .seg button span{display:inline}.seg .c{margin-left:8px}
  .tabs ul{padding-left:12px}.tabs li{flex:1 0 auto}.tabs .ln{display:inline}.tabs .sn{display:none}
 .kr{grid-template-columns:44px minmax(0,1fr) auto 20px;min-height:58px}.kr .d{display:block;font-size:15px;line-height:1.45;color:var(--ink2)}
 .tl{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));column-gap:24px}.tr{height:100%;align-items:start;padding-top:11px}.tr svg.a{margin-top:3px}
 .fl{grid-template-columns:1fr 1fr}
 footer{max-width:760px}
 .line{gap:22px}.line img{height:56px}.fb{margin-left:8px}
 .r{grid-template-columns:120px minmax(0,1fr) 20px}
}
/* 章の表が 2 列に割れる幅では、列の名も 2 組出す */
@media(min-width:720px) and (max-width:959px),(min-width:1140px){
 .ch{--bf:114px;--no:34px}.nt .n{font-size:23px}.bf{padding-left:8px;padding-right:4px}
 .col{grid-template-columns:minmax(0,1fr) var(--bf) minmax(0,1fr) var(--bf)}
 .col span:nth-child(n+3):not([hidden]){display:block}
 .col span:nth-child(2){margin-right:24px;margin-left:-12px}.col span:nth-child(3){margin-left:12px;padding-left:9px}
.bs{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));column-gap:24px;align-items:start}
html:not([data-f]) .hl{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));grid-template-rows:auto auto auto 1fr;column-gap:24px}
.hl .cl{grid-column:1/-1}.hl .rib,.hl .col,.hl .bs{grid-column:1}
html:not([data-f]) .hl .bs{display:block}
html:not([data-f]) .hl .col{grid-template-columns:minmax(0,1fr) var(--bf)}html:not([data-f]) .hl .col span:nth-child(2){margin:0}
.hl .lab{grid-area:2/2/span 3;align-self:start;margin-top:10px;padding:6px 10px 10px}
.hl .lh .h{font-size:22px;padding-bottom:8px}.hl .lh img{height:54px;margin-right:2px}
.hl .card{grid-template-columns:104px minmax(0,1fr);min-height:140px}
.hl .tx{padding:8px 10px 9px}.hl .tx .d{font-size:15px;margin-bottom:8px}
}
@media(min-width:960px) and (max-width:1139px){
.hl .tx{flex-direction:row;align-items:center;justify-content:space-between;gap:16px;padding:10px 16px}.hl .tx .d{margin:0}.hl .op{flex:none;width:150px}
}
@media(min-width:340px) and (max-width:359px),(min-width:720px) and (max-width:739px),(min-width:1140px) and (max-width:1199px){.nt .t{letter-spacing:-.03em}}
@media(min-width:960px){
 main,.bar-in,.resume .in,footer{max-width:1180px}
 main{display:grid;grid-template-columns:340px minmax(0,1fr);grid-template-rows:auto auto 1fr auto;column-gap:44px;padding:0 var(--gut)}
 .side{grid-area:1/1;min-width:0}
 .idx{display:contents}
 .toc{display:block;grid-area:1/2/span 3;min-width:0}
 .kai{grid-area:2/1}
 .tools{grid-area:4/1/auto/span 2}
 .tl{grid-template-columns:repeat(3,minmax(0,1fr))}
 .tabs{margin-top:14px}
 .pk{margin:22px 0 0;padding:8px 14px 14px}
 .hd{--sg:98px}.hd h2{font-size:32px;padding-bottom:12px}.hd h2 i{display:block}
 .fr{grid-template-columns:minmax(0,1fr);gap:10px}
 .card{grid-template-columns:112px minmax(0,1fr);grid-template-rows:auto}
 .sc{min-height:100%;border-bottom:0;border-right:2px solid var(--navy)}
 .tx{padding:8px 10px 10px}.tx .t{font-size:18px}.tx .d{margin-bottom:8px}
 .fr.one .card{grid-template-columns:112px minmax(0,1fr)}.fr.one .sc{min-height:100%}
.many .hd{--sg:98px}.many .hd h2{font-size:24px;padding-bottom:16px}
.fr.q{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.tile{padding:6px;column-gap:7px}.tile .sc{width:46px;height:46px;min-height:0;border:2px solid var(--navy)}.tile .tx{padding:0}.tile .tx .t{font-size:15.5px}.tile .u{font-size:12px;letter-spacing:-.02em}.tile .op{height:34px;font-size:15px}
 .tango{margin:22px 0 0;grid-template-columns:auto minmax(0,1fr) auto 20px;gap:0 12px;padding:0 10px 0 12px}
 .tango .td{display:none}
 .web,.kai,.tools,.th,.sb,.sgw,.ch,.rs,.nil{padding-left:0;padding-right:0}
 .th{padding-top:22px}.res{margin:0}
 .w{grid-template-columns:minmax(74px,max-content) minmax(0,1fr) 46px 18px}.w .n{font-size:27px}.w .t{font-size:16.5px}
 .kr{grid-template-columns:38px minmax(0,1fr) auto 18px;min-height:54px}.kr .d{display:none}
 .subs a,.subs a:first-child{padding-left:10px}
 .tabs ul{margin:0;padding:0}.fp{padding-left:0;padding-right:0}
 .tabs .cn{display:none}
 .srch .toc{min-height:calc(100vh - 160px)}.srch .th .sh img{z-index:10}
}
/* 章の表が 1 列のままの幅では、ほかの道具も左の列へ入れて、左右の長さをそろえる */
@media(min-width:960px) and (max-width:1139px){
 .tools{grid-area:3/1}.toc{grid-row:1/span 3}
 .tl{display:block}.tr{height:auto}
 .tango .tn .n{font-size:44px}.w .p img{height:46px}
}
@media(min-width:1140px){
 main{grid-template-columns:372px minmax(0,1fr)}
 .hd{--sg:108px}.hd h2{font-size:37px}
.many .hd{--sg:100px}.many .hd h2{font-size:28px;padding-bottom:16px}.tile .sc{width:54px;height:54px}.tile .tx .t{font-size:16.5px}.tile .u{font-size:13px}
 .card{grid-template-columns:132px minmax(0,1fr)}
 .fr.one .card{grid-template-columns:132px minmax(0,1fr)}
}
/* 横向きの電話: 最初の 1 画面に、見出しと 2 枚の札が入るように */
@media(max-height:480px) and (min-width:640px) and (max-width:959px){
 .pk{padding-top:6px;padding-bottom:12px}
 .hd{--sg:84px}.hd h2{font-size:34px;padding-bottom:10px}.hd h2 i{display:inline}
 .fr{grid-template-columns:1fr 1fr;gap:10px}
 .card{grid-template-columns:128px minmax(0,1fr);grid-template-rows:auto;min-height:0}
 .sc{min-height:100%;border-bottom:0;border-right:2px solid var(--navy)}
 .tx{padding:7px 10px 9px}.tx .t{font-size:17px}.tx .d{margin-bottom:7px}
 .fr.one{grid-template-columns:minmax(0,1fr)}
 .many .hd{--sg:94px}.many .hd h2{font-size:29px;padding-bottom:8px}.fr.q{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
 .tile{padding:6px 8px;grid-template-columns:auto minmax(0,1fr) 92px!important;grid-template-rows:auto!important}.tile .sc{width:56px;height:56px;min-height:0;border:2px solid var(--navy)}
 .tile .tx{padding:0}.tile .tx .t{font-size:16.5px}.tile .u{font-size:13px}.tile .op{grid-column:auto;height:38px}
}
@media(max-height:480px) and (min-width:720px) and (max-width:959px){.pk{margin-top:10px}}
/* 1 倍の画面では細い数字がかすれるので、少し大きくする */
@media(max-resolution:1.5dppx){.kr>.n,.w .n{font-weight:800}}
"""

# 続きからの行の場所を、描く前に空けておく（あとで JS が中身を入れるか、しまう）
JS_EARLY = r"""(function(){try{var v=localStorage.getItem('joho1.last');if(v&&/^\.\.\/[^/]/.test(v))document.getElementById('resume').hidden=false}catch(e){}})()"""

# 期限（Asia/Tokyo の日付で data-until を過ぎたら消す。?today=YYYY-MM-DD で確かめられる）
JS_DUE = r"""window.__due=function(){var s=document.getElementById('pickup'),m=/[?&]today=(\d{4}-\d\d-\d\d)(?:&|$)/.exec(location.search),t;if(!s)return;
try{t=m?m[1]:new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Tokyo',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date())}catch(e){t=''}
if(!/^\d{4}-\d\d-\d\d$/.test(t))t=new Date(Date.now()+324e5).toISOString().slice(0,10);
document.documentElement.classList.toggle('past',t>s.getAttribute('data-until'))};__due();"""

# __PT__ は POINT の題と章名に替わる
JS = r"""
(function(){
'use strict';
var d=document,w=window,root=d.documentElement;
function $(s,r){return (r||d).querySelector(s)}
function $$(s,r){return [].slice.call((r||d).querySelectorAll(s))}
var head0=$('.bar');
function H(){return head0.offsetHeight}

/* 続きから（この頁にある教材と授業の回だけを覚える・出す。読めない端末では何もしない） */
var KEY='joho1.last',known={};
$$('a[data-rec][data-q],a[data-kai]').forEach(function(a){known[a.getAttribute('href')]=a});
function get(){try{return w.localStorage.getItem(KEY)}catch(e){return null}}
function set(v){try{w.localStorage.setItem(KEY,v)}catch(e){}}
function resume(){
 var v=get(),a=v&&Object.prototype.hasOwnProperty.call(known,v)?known[v]:null,b=$('#resume');
 if(!a){b.hidden=true;return}
 b.setAttribute('href',v);
 $('.t',b).textContent=$('.t',a).textContent;
 var k=a.hasAttribute('data-kai'),l=$('.l',b),n=a.getAttribute('data-n');
 l.textContent=k?'第':SHORT[a.getAttribute('data-kind')]+' ';b.setAttribute('aria-label','続きから　'+a.getAttribute('data-m')+'　'+$('.t',a).textContent);
 if(n){var x=d.createElement('b');x.className='n';x.textContent=n;l.appendChild(x)}
 if(k)l.appendChild(d.createTextNode('回'));
 b.hidden=false;
}
var LAB={all:'すべて',note:'学習ノート',bf:'ベストフィット',web:'Web資料'},SHORT={note:'ノート',bf:'問題',web:'Web'};
d.addEventListener('click',function(e){
 var a=e.target&&e.target.closest?e.target.closest('a[data-rec],a[data-kai],a[data-go]'):null;
 if(a&&Object.prototype.hasOwnProperty.call(known,a.getAttribute('href')))set(a.getAttribute('href'));
},true);
resume();

/* 期限（__due は強調の区画のすぐ後ろで定義してある） */
function due(){if(w.__due)w.__due()}
w.addEventListener('pageshow',function(){resume();due()});
d.addEventListener('visibilitychange',function(){if(!d.hidden){resume();due()}});
w.setInterval(due,60000);

/* 探す・絞る */
var q=$('#q'),qx=$('#qx'),bar=$('#bar'),rs=$('#rs'),res=$('#res'),nil=$('#nil'),live=$('#live'),fb=$('#fb'),fp=$('#fp');
var st={q:'',k:'all'};
function kana(s){return s.replace(/[ァ-ヶ]/g,function(c){return String.fromCharCode(c.charCodeAt(0)-0x60)})}
function base(s){s=String(s||'');if(s.normalize)s=s.normalize('NFKC');return s.toLowerCase()}
var PT=__PT__;
var ent=$$('a[data-q]').map(function(a){
 var k=a.getAttribute('data-kind')||(a.hasAttribute('data-kai')?'kai':'tool'),p=(a.getAttribute('data-p')||'').split(' '),c=a.getAttribute('data-c'),no=a.getAttribute('data-kai');
 var t=[$('.t',a).textContent,($('.d',a)||{}).textContent||'',a.getAttribute('data-s')||'',a.getAttribute('data-q'),LAB[k]||'',c?c+'章 '+PT.c[c]:'',no?'第'+no+'回':''].concat(p.map(function(n){return PT.p[n]?'point'+n+' '+PT.p[n]:''}));
 var r=base(t.join(' ')).replace(/[\s⁠]+/g,''),b=/(?:^| )(\d\d)$/.exec(a.getAttribute('data-s')||'');
 return{a:a,k:k,p:p,c:c,no:no,b:k==='bf'&&b?b[1]:null,r:r,q:kana(r)};
});
function words(s){
 return base(s).replace(/(^|\s)(point|p|ポイント|ぽいんと)[\s.．。]*(?=\d)/g,'$1p').replace(/(第|問題)\s+(?=\d)/g,'$1')
  .replace(/(\d)\s+(?=(?:[章回]|問題)(\s|$))/g,'$1').replace(/(\d)\s*([-‐‑–—−~〜・、])\s*(?=\d)/g,'$1$2').split(/\s+/).filter(Boolean);
}
function span(x){var m=/^p?0*(\d{1,2})[-‐‑–—−~〜・、ー]p?0*(\d{1,2})$/.exec(x);return m?[Math.min(m[1],m[2]),Math.max(m[1],m[2])]:null}
function qno(x){var m=/^(?:問題0*(\d{1,2})|0*(\d{1,2})問題)$/.exec(x);return m?('0'+(m[1]||m[2])).slice(-2):null}
function num(x){var m=/^p?0*(\d{1,2})$/.exec(x);return m?m[1]:null}
function chap(x){var m=/^第?0*(\d)章$/.exec(x);return m?m[1]:null}
function kai(x){var m=/^第?0*(\d{1,2})回$/.exec(x);return m?m[1]:null}
function hit(e,ws){
 return ws.every(function(x){
  var n;
  if((n=span(x)))return e.p.some(function(p){return p&&+p>=n[0]&&+p<=n[1]});
  if((n=qno(x)))return e.b===n;
  if((n=num(x)))return e.p.indexOf(n)>=0||e.b===x;
  if((n=chap(x)))return e.c===n;
  if((n=kai(x)))return e.no===n;
  n=kana(x);                                   /* カタカナだけの語は、カタカナのまま探す（「カメ」を「確かめ」に当てない） */
  return n!==x&&!/[ぁ-ゖ]/.test(x)?e.r.indexOf(x)>=0:e.q.indexOf(n)>=0;
 });
}
function head(ws){
 var n;
 if(ws.length===1){
  if((n=span(ws[0])))return 'POINT '+n[0]+'–'+n[1];
  if((n=qno(ws[0])))return 'ベストフィット '+n;
  if((n=num(ws[0]))&&PT.p[n]&&!ent.some(function(e){return e.b===ws[0]}))return 'POINT '+n+'　'+PT.p[n];
  if((n=chap(ws[0]))&&PT.c[n])return n+'章　'+PT.c[n];
  if(kai(ws[0]))return '第'+kai(ws[0])+'回';
 }
 return '「'+st.q.trim()+'」';
}
function row(e){
 var r=d.createElement('a'),a=e.a,arw=$('svg',a);
 r.className='r k-'+e.k;r.href=a.getAttribute('href');r.setAttribute('data-go','');
 var mm=a.getAttribute('data-m').split('　'),k=d.createElement('span');k.className='k';k.textContent=mm[0];
 var b=d.createElement('b');b.className='n';b.textContent=a.getAttribute('data-n')||'';if(b.textContent)k.appendChild(b);
 if(e.k==='bf'&&mm[1]){var pt=d.createElement('small');pt.textContent=mm[1];k.appendChild(pt)}
 var x=d.createElement('span');x.className='x';x.innerHTML='<b class="t">'+$('.t',a).innerHTML+'</b>';
 var m=$('.d',a);if(m){var s=d.createElement('span');s.className='m';s.innerHTML=m.innerHTML;x.appendChild(s)}
 r.appendChild(k);r.appendChild(x);arw=arw.cloneNode(true);arw.removeAttribute('hidden');r.appendChild(arw);
 return r;
}
function count(t,n,u){var p=rs.firstChild;p.textContent=t+' ';
 var b=d.createElement('b');b.className='n';b.textContent=n;p.appendChild(b);p.appendChild(d.createTextNode(u))}
/* 「ベストフィットに／「語」は／見つかりません」の切れ目でだけ折る（長い語は途中で折ってよい） */
function none(t,k){
 var p=$('#nt');p.textContent='';if(!t)return;
 [k==='all'?'':LAB[k]+'に',t,'見つかりません'].forEach(function(x){
  if(!x)return;
  var s=d.createElement('span');s.textContent=x;if(x.length>16)s.style.whiteSpace='normal';
  if(p.firstChild)p.appendChild(d.createElement('wbr'));
  p.appendChild(s);
 });
}
function apply(){
 var ws=words(st.q),on=ws.length>0,k=st.k;
 root.classList.toggle('srch',on);
 if(k==='all')root.removeAttribute('data-f');else root.setAttribute('data-f',k);
 $$('[data-k]').forEach(function(b){b.setAttribute('aria-pressed',String(b.getAttribute('data-k')===k))});
 fb.innerHTML=k==='all'?'<span class="sn">絞る</span><span class="ln">種類で絞る</span>':'<span class="sn">'+SHORT[k]+'</span><span class="ln">'+LAB[k]+'</span>';
 if(k==='all')fb.removeAttribute('data-f');else fb.setAttribute('data-f',k);
 qx.hidden=!q.value;
 res.textContent='';
 var n=0;
 if(on){
  var f=d.createDocumentFragment();
  ent.forEach(function(e){if((k==='all'||e.k===k)&&hit(e,ws)){f.appendChild(row(e));n++}});
  res.appendChild(f);
  count(head(ws)+(k==='all'?'':'　'+LAB[k]),n,'件');
 }else{
  ent.forEach(function(e){
   if(e.k==='tool'&&e.a.closest('.ch'))e.a.hidden=k!=='all';
   if(e.k==='kai'||e.k==='tool')return;
   var v=k==='all'||e.k===k;e.a.hidden=!v;if(v)n++;
  });
  $$('.ns,.kids').forEach(function(x){x.hidden=!$('a:not([hidden])',x)});
  $$('.blk,.bc').forEach(function(x){x.hidden=!$('a:not([hidden])',x)});
  $$('.ch').forEach(function(x){x.hidden=!$('a:not([hidden])',x)});
  $('#kai').hidden=$('#tools').hidden=k!=='all';
  $$('a[href^="#"]',bar).forEach(function(a){
   var t=$(a.getAttribute('href')),off=!t||t.hidden;a.classList.toggle('off',off);
   if(off){a.setAttribute('aria-disabled','true');a.setAttribute('tabindex','-1')}else{a.removeAttribute('aria-disabled');a.removeAttribute('tabindex')}
  });
  if(k!=='all')count(LAB[k],n,'本');
 }
 res.hidden=!on||!n;nil.hidden=n>0;rs.hidden=!(on||k!=='all')||!n;$('#rx').hidden=on&&k==='all';
 none(on?head(ws)+'は':'',k);$('#nk').hidden=!(on&&k!=='all');
 live.textContent=on||k!=='all'?(n?rs.firstChild.textContent:'見つかりません'):'';
 try{history.replaceState({q:st.q,k:k},'')}catch(e){}
 spy();
}
function go(y){try{w.scrollTo({top:y,left:0,behavior:'instant'})}catch(e){w.scrollTo(0,y)}}
function top(el){return el.getBoundingClientRect().top+w.pageYOffset}
/* 語があるときは欄を紺の帯のすぐ下へ、無いときと広い画面では見出しごと出す。広い画面で欄がもう上の方に見えているときは動かさない */
function toField(){
 var s=$('#sbo'),big=w.innerWidth>=960,y=s.getBoundingClientRect().top;
 if(big&&y>=H()+60&&y<=w.innerHeight*.4)return;
 go(Math.max(0,Math.round(!big&&st.q?top(s)-H()-8:top($('#toc'))-H()+(big?0:18))));
}
function typed(){st.q=q.value;apply();toField()}
q.addEventListener('input',typed);
q.addEventListener('keydown',function(e){if(e.isComposing||e.keyCode===229)return;if(e.key==='Escape'&&q.value){e.preventDefault();clear()}else if(e.key==='Enter'){e.preventDefault();q.blur()}});
function clear(){q.value='';st.q='';apply();toField();q.focus({preventScroll:true})}
qx.addEventListener('click',clear);
function open(v){fp.hidden=!v;fb.setAttribute('aria-expanded',String(v))}
fb.addEventListener('click',function(){open(fp.hidden)});
d.addEventListener('click',function(e){if(!fp.hidden&&!(e.target.closest&&e.target.closest('#bar')))open(false)});
bar.addEventListener('focusout',function(e){if(!fp.hidden&&e.relatedTarget&&!bar.contains(e.relatedTarget))open(false)});
d.addEventListener('keydown',function(e){if(e.key==='Escape'&&!fp.hidden){open(false);fb.focus({preventScroll:true})}});
function stuck(){return bar.getBoundingClientRect().top<=H()+1}
function kind(k,keep){
 if(!LAB[k])k='all';
 var deep=!st.q&&stuck(),cur=$('.on',bar),id=cur&&cur.getAttribute('href');
 st.k=k;apply();open(false);
 if(k==='all'&&/^#(note|bf|web|all)$/.test(location.hash))try{history.replaceState(history.state,'',location.pathname+location.search)}catch(e){}
 if(keep)return;
 if(st.q)toField();
 else if(deep){var t=id&&$(id);go((t&&!t.hidden&&t.classList.contains('ch')?top(t)-bar.offsetHeight:top($('#baro')))-H())}
}
$$('[data-k]').forEach(function(b){b.addEventListener('click',function(){
 var pan=!!b.closest('#fp');kind(b.getAttribute('data-k'));if(pan)fb.focus({preventScroll:true});
 try{history.replaceState(history.state,'',st.k==='all'?location.pathname+location.search:'#'+st.k)}catch(e){}
})});
function reset(){q.value='';st.q='';kind('all',true);toField();$('#toc').focus({preventScroll:true})}
$('#rx').addEventListener('click',reset);$('#nx').addEventListener('click',reset);
$('#nk').addEventListener('click',function(){kind('all');$('#toc').focus({preventScroll:true})});
$('#go').addEventListener('click',function(e){e.preventDefault();toField();q.focus({preventScroll:true})});
$('#sf').addEventListener('submit',function(e){e.preventDefault();q.blur()});

/* 帯の、いま見ている所（頁の底に当たったときは、押した所） */
var links=$$('a[href^="#"]',bar),secs=links.map(function(a){return $(a.getAttribute('href'))}),tick=false,want=-1;
links.forEach(function(a,i){a.addEventListener('click',function(e){if(a.classList.contains('off'))e.preventDefault();else want=i})});
['wheel','touchmove'].forEach(function(t){w.addEventListener(t,function(){want=-1},{passive:true})});
function spy(){
 tick=false;var b=bar.getBoundingClientRect(),y=b.bottom+40,cur=-1,best=-1e9;
 if(b.height&&stuck())secs.forEach(function(s,i){var t=s&&!s.hidden?s.getBoundingClientRect().top:1e9;if(t<=y&&t>best+1){cur=i;best=t}});
 if(want>=0&&b.height&&stuck()&&!secs[want].hidden&&w.pageYOffset+w.innerHeight>=root.scrollHeight-2)cur=want;
 links.forEach(function(a,i){a.classList.toggle('on',i===cur);if(i===cur)a.setAttribute('aria-current','true');else a.removeAttribute('aria-current')});
}
w.addEventListener('scroll',function(){if(!tick){tick=true;w.requestAnimationFrame(spy)}},{passive:true});

/* 教材から戻ったときは、絞り込みと検索の語も戻す。#note などで開いたときは、その種類に絞る */
function fromHash(){var h=location.hash.slice(1);if(/^(note|bf|web|all)$/.test(h))kind(h,true)}
w.addEventListener('hashchange',fromHash);
var s0=null;try{s0=history.state}catch(e){}
if(s0&&typeof s0.q==='string'&&LAB[s0.k]){q.value=st.q=s0.q;st.k=s0.k}
else{q.value='';var h0=location.hash.slice(1);if(/^(note|bf|web)$/.test(h0))st.k=h0}
apply();
})();
"""


# ---------------------------------------------------------------------------
# 絵（joho1/img/*.webp）。どこにどの絵を置くかは hub.toml（[art] と、教材・章・道具の art）に書く

def img_size(rel: str) -> tuple[int, int]:
    """webp の幅と高さ（読めなければ ValueError）。"""
    b = (HUB / rel).read_bytes()
    if b[:4] != b"RIFF" or b[8:12] != b"WEBP":
        raise ValueError("webp でない")
    if b[12:16] == b"VP8X":
        return 1 + int.from_bytes(b[24:27], "little"), 1 + int.from_bytes(b[27:30], "little")
    if b[12:16] == b"VP8 ":
        w, h = struct.unpack("<HH", b[26:30])
        return w & 0x3fff, h & 0x3fff
    n = int.from_bytes(b[21:25], "little")
    return (n & 0x3fff) + 1, ((n >> 14) & 0x3fff) + 1


WIDE = "(min-width:720px) and (max-width:959px) and (min-height:481px)"


def check_art(cfg: dict) -> None:
    """hub.toml に書いた絵を確かめる（無い・名前が違う・大きすぎる → 止める）。"""
    rows = [(f"items[{i}] {x.get('path', '')}", x) for i, x in enumerate(cfg["items"])]
    rows += [(f"chapters[{i}]", x) for i, x in enumerate(cfg["chapters"])]
    rows += [(f"tools[{i}] {x.get('url', '')}", x) for i, x in enumerate(cfg["tools"])]
    use = [(w, x[k]) for w, x in rows for k in ("art", "art_wide", "deco", "tile") if k in x]
    for k, v in (cfg.get("art") or {}).items():
        use += [(f"art.{k}", r) for r in (v if isinstance(v, list) else [v])]
    for where, rel in use:
        if not re.fullmatch(r"img/[a-z0-9][a-z0-9\-]*\.webp", str(rel)):
            err(f'{where}: 絵は "img/名前.webp"（英小文字・数字・-）の形で書く: {rel!r}')
        elif not (HUB / rel).is_file():
            err(f"{where}: {rel} が無い")
        else:
            try:
                img_size(rel)
            except (ValueError, IndexError, struct.error) as e:
                err(f"{where}: {rel} の大きさが読めない（{e}）")
    have = {it.get("chapter") for it in cfg["items"]}
    for i, t in enumerate(cfg["tools"]):
        if "chapter" in t and (type(t["chapter"]) is not int or t["chapter"] not in have):
            err(f'tools[{i}] {t.get("url", "")}: chapter {t["chapter"]!r} の章が無い（教材のある章の番号を書く）')
        elif "chapter" in t and any(x.get("chapter") == t["chapter"] for x in cfg["tools"][:i]):
            err(f'tools[{i}] {t.get("url", "")}: {t["chapter"]}章の枠は 1 つまで')
        for k in ("title", "desc"):
            if not str(t.get(k, "")).strip():
                err(f'tools[{i}] {t.get("url", "")}: {k} が空')
        if "art" in t and not str(t.get("art_alt", "")).strip():
            err(f'tools[{i}] {t.get("url", "")}: art には art_alt（絵の説明）を付ける')
        if not isinstance(t.get("terms", []), list) or any(not isinstance(x, str) or not x.strip() for x in t.get("terms", [])):
            err(f'tools[{i}] {t.get("url", "")}: terms は字の並びで書く: {t["terms"]!r}')
            t["terms"] = []
        if "deco" in t and "chapter" not in t:
            err(f'tools[{i}] {t.get("url", "")}: deco は chapter と一緒に書く')
        if "art_bg" in t and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(t["art_bg"])):
            err(f'tools[{i}] {t.get("url", "")}: art_bg は "#rrggbb" の形で書く: {t["art_bg"]!r}')
    total = sum(p.stat().st_size for p in (HUB / "img").glob("*") if p.is_file()) if (HUB / "img").is_dir() else 0
    if total > IMG_MAX:
        err(f"joho1/img の合計が {total:,} B（上限 {IMG_MAX:,} B）")


def img(rel: str, alt: str = "", cls: str = "", lazy: bool = True) -> str:
    w, h = img_size(rel)
    return (f'<img src="{esc(rel)}" width="{w}" height="{h}" alt="{esc(alt)}"' + (f' class="{cls}"' if cls else "")
            + (' loading="lazy"' if lazy else "") + ' decoding="async">')


# ---------------------------------------------------------------------------
# 文節で折る（iPhone の Safari は word-break:auto-phrase が効かないので、組む側で <wbr> を入れる）

# カタカナの続きを割る語（長い複合語だけに使う）。ここに無い長い語の題は、build が警告する
LEX = ["サブネット", "マスク", "ネットワーク", "セキュリティ", "ハードウェア", "ソフトウェア", "インタフェース", "コンピュータ",
       "プログラミング", "プログラム", "シミュレーション", "コミュニケーション", "アルゴリズム", "データベース", "データ",
       "デジタル", "アナログ", "メディア", "リテラシー", "デザイン", "ビット", "バイト", "アドレス", "プロトコル", "サーバ", "サービス",
       "クライアント", "ルータ", "パケット", "ドメイン", "ユニバーサル", "アクセシビリティ", "アクセス", "キャッシュ", "メモリ", "クロック",
       "フローチャート", "スピード", "テスト", "モデル", "システム", "インターネット", "メール", "ページ", "ファイル", "オペレーティング"]
# 規則では正しく切れない題（題の全体 → | で切り方を書く）
CUTS = {"情報セキュリティと法規": "情報セキュリティ|と法規",
        "デジタル化された情報とその表し方": "デジタル化された|情報と|その表し方",
        "授業で多く扱えなかった箇所": "授業で多く|扱えなかった箇所", "期末テスト応援してます！": "期末テスト|応援してます！"}
TITLE_EM = 10      # 題の 1 文節の幅の上限（和字 1・英数字 0.55）。超えると 320px で語の途中で折れる
BF_EM = 7.5        # ベストフィットの欄（表の右の細い列）の上限。超える題は字を 13px にする（8.5 まで）
BF_MAX = 8.5
TILE_EM, TILE_SUB = 5, 7  # 強調を 3 つ以上並べるときの、タイルの名前の 1 行と、その下の 1 行の上限
HEAD_EM, SIGN_EM = 8, 7   # 強調の見出しと札の 1 行の上限（どちらも 2 行まで）
NBSP, WJ = " ", "⁠"
_HEAD = "一-龥々〇ァ-ヶA-Za-z0-9「『（("


def em(s: str) -> float:
    return sum(0.55 if ord(c) < 128 or c == NBSP else 1 for c in s if c != WJ)


def _kata(run: str) -> list[str]:
    """カタカナの続きを LEX の語だけで割り切れるときに割る。"""
    best: dict[int, list[str]] = {0: []}
    for i in range(1, len(run) + 1):
        for wd in LEX:
            j = i - len(wd)
            if j in best and run[j:i] == wd and (i not in best or len(best[j]) + 1 < len(best[i])):
                best[i] = best[j] + [wd]
    return best.get(len(run), [run])


def phrases(s: str) -> list[str]:
    """題や説明を、折ってよい文節に分ける。"""
    if s in CUTS:
        return CUTS[s].split("|")
    t = re.sub(r"(?<=[!-~]) (?=[^\x00-\x7f])", NBSP, s)
    cut = {m.start() for m in re.finditer(rf"(?<=[のとにをはがでへもやなたてるくすむぶつぐうか])(?<![0-9一二三四五六七八九]つ)(?=[{_HEAD}])", t)}
    cut |= {m.end() for m in re.finditer(r"[、。／・]", t)}
    cut |= {m.start() for m in re.finditer(r"(?<=[のとにをはがでた])(?=その|この|どの|あの)", t)}
    cut |= {m.end() for m in re.finditer(r"て(?=おく)", t)}
    cut |= {m.start() + 1 for m in re.finditer(r" (?=\S)", t)}
    for m in re.finditer(r"[ァ-ヴー]{8,}", t):            # 長いカタカナの続き
        i = m.start()
        for part in _kata(m.group())[:-1]:
            i += len(part)
            cut.add(i)

    def split(pts: set[int]) -> list[str]:
        ps = sorted({0, len(t)} | {p for p in pts if 0 < p < len(t)})
        return [t[a:b] for a, b in zip(ps, ps[1:])]
    # まだ長い文節は、漢字とカタカナの変わり目でも切る
    more, i = set(), 0
    for p in split(cut):
        if em(p) >= 8:
            for m in re.finditer(r"(?<=[一-龥々]{2})(?=[ァ-ヴー]{3})|(?<=[ァ-ヴー])(?=[一-龥々]{2})", p):
                if 2 <= m.start() <= len(p) - 2:
                    more.add(i + m.start())
        i += len(p)
    ps = split(cut | more)
    # 最後の文節が 1 字なら、前とくっつける（1 字だけ次の行に落とさない）。前後が短すぎる文節もくっつける
    while len(ps) > 1 and em(ps[-1]) <= 1:
        ps[-2:] = [ps[-2] + ps[-1]]
    return ps


def ph(s: str) -> str:
    return "<wbr>".join(esc(p) for p in phrases(s)).replace("／", "&#8288;／")


def heading2(s: str) -> list[str]:
    """強調の見出しを、長さの近い 2 行に分ける（狭い幅で 2 行、広い幅で 1 行）。"""
    ps = phrases(s)
    if len(ps) < 2:
        return ps
    i = min(range(1, len(ps)), key=lambda k: (max(em("".join(ps[:k])), em("".join(ps[k:]))), -k))
    return ["".join(ps[:i]), "".join(ps[i:])]


def phrases_sign(s: str) -> list[str]:
    """札の字を 2 行に分ける（札は横 7 字・縦 2 行まで）。短ければ 1 行。漢字とカタカナの変わり目・ひらがなの後ろを優先する。"""
    if em(s) <= 5:
        return [s]
    if s in CUTS:
        return CUTS[s].split("|")
    cut = [i for i in range(1, len(s)) if not re.match(r"[ァ-ヴー]{2}", s[i - 1:i + 1]) and s[i] not in "！？!?ーっッゃゅょャュョ、。"
           and not re.match(r"[一-龥々]{2}", s[i - 1:i + 1])]
    cut = cut or list(range(1, len(s)))
    i = min(cut, key=lambda k: (max(em(s[:k]), em(s[k:])), -k))
    return [s[:i], s[i:]]


def check_titles(cfg: dict, kai: list[dict]) -> None:
    for k, v in CUTS.items():
        if v.replace("|", "") != k:
            err(f"build_hub.py の CUTS「{k}」の切り方が題と合わない: {v!r}")
    rows = [(f"items[{i}]", x["title"], BF_MAX if x["kind"] == "bf" and x.get("points") else TITLE_EM) for i, x in enumerate(cfg["items"])]
    rows += [(f"chapters[{i}]", x["name"], TITLE_EM) for i, x in enumerate(cfg["chapters"])]
    rows += [(f"tools[{i}]", x["title"], TITLE_EM) for i, x in enumerate(cfg["tools"])]
    rows += [(f"第{x['no']}回", x["title"], TITLE_EM) for x in kai]
    pk = cfg.get("pickup")
    if pk:                                    # 枠が決まっている所は、はみ出す長さなら止める
        h, sg = heading2(str(pk["heading"])), phrases_sign(str(pk["sign"]))
        if len(h) > 2 or any(em(x) > HEAD_EM for x in h):
            err(f"pickup: 見出しは 2 行・1 行 {HEAD_EM} 字まで（いまは {'／'.join(h)}）")
        if len(sg) > 2 or any(em(x) > SIGN_EM for x in sg):
            err(f"pickup: 札は 2 行・1 行 {SIGN_EM} 字まで（いまは {'／'.join(sg)}）")
        if isinstance(pk.get("urls"), list) and len(pk["urls"]) > 2:         # タイルの名前は 2 行・1 行 5 字、下の 1 行は 7 字まで
            for t in (x for x in cfg["tools"] if x["url"] in pk["urls"]):
                n, sub = phrases(str(t.get("pick") or t["title"])), str(t.get("pick_sub", ""))
                if len(n) > 2 or any(em(x.strip()) > TILE_EM for x in n) or em(sub) > TILE_SUB or (len(n) == 2 and sub and em("".join(n)) > TILE_EM + .6):
                    err(f'pickup: タイルの名前は 2 行・1 行 {TILE_EM} 字まで、pick_sub は {TILE_SUB} 字まで（2 行の名前には付けない）: {"／".join(n)} {sub}')
    for where, t, lim in rows:
        for p in phrases(t):
            if em(p) > lim:
                warn(f"{where}: 題の「{p.strip()}」が長くて折れない（{em(p):.1f}、目安 {lim}）。build_hub.py の LEX（割ってよい語）か CUTS（題ごとの切れ目）に足す")


# ---------------------------------------------------------------------------
# HTML

SYMBOLS = ('<svg width="0" height="0" style="position:absolute" aria-hidden="true"><symbol id="i-go" viewBox="0 0 24 24">'
           '<path d="m9 4.5 7.5 7.5L9 19.5"/></symbol><symbol id="i-ext" viewBox="0 0 24 24"><path d="M7 17 17.5 6.5M9 6h9v9"/></symbol></svg>')
ARW = '<svg class="a" aria-hidden="true"><use href="#i-go"/></svg>'
EXT = '<svg class="a" role="img" aria-label="外のサイト"><use href="#i-ext"/></svg>'
LENS = '<svg class="a" viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m15.5 15.5 5 5"/></svg>'
XX = '<svg class="a" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6 18 18M18 6 6 18"/></svg>'


def href(path: str) -> str:
    return path if path.startswith("http") else "../" + path


def rng(ps: list[int]) -> str:
    """POINT の範囲（表の数字）。"""
    if not ps:
        return ""
    if len(ps) == 1:
        return str(ps[0])
    if ps == list(range(ps[0], ps[0] + len(ps))):
        return f"{ps[0]}–{ps[-1]}"
    return "・".join(str(p) for p in ps)


def minify(css: str) -> str:
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return re.sub(r"\s*\n\s*", "\n", css).strip()


def render(cfg: dict, kinds: dict, chapters: dict, items: list[dict], kai: list[dict], tango: dict, date: str) -> str:
    ptitle = {p["no"]: p["title"] for c in cfg["chapters"] for p in c["points"]}
    tools = {t["url"]: t for t in cfg["tools"]}
    deco = cfg.get("art") or {}
    subs: dict[str, list[dict]] = {}
    for it in items:
        if "parent" in it:
            subs.setdefault(it["parent"], []).append(it)
    for v in subs.values():
        v.sort(key=lambda x: x.get("points", []))
    counts = {k: sum(1 for it in items if it["kind"] == k) for k in KIND_ORDER}
    total = len(items)

    def pic(key: str, cls: str = "", lazy: bool = True) -> str:
        """hub.toml の [art] に書いた絵（無ければ何も出さない）。脇役なので読み上げない。"""
        v = deco.get(key) or []
        return "".join(img(r, "", cls, lazy) for r in (v if isinstance(v, list) else [v]))

    def meta(it: dict) -> str:
        pl = point_label(it.get("points", []))
        lb = it["label"].split(" ", 1)[-1] if it["kind"] == "bf" and not it.get("points") else ""
        return "　".join(x for x in (kinds[it["kind"]]["label"], lb, pl) if x)

    def rec(it: dict) -> str:
        """目次の教材の 1 本（数える・探す・覚えるの元）。data-n は続きからと検索の結果に出す番号。"""
        m = re.search(r"(?:^| )(\d\d)$", it.get("label", "")) if it["kind"] == "bf" else None
        n = m.group(1) if m else rng(it.get("points", []))
        s = it["label"] if it["kind"] == "bf" else it.get("sub_label", "")
        return (f'href="{esc(href(it["path"]))}" data-rec data-kind="{it["kind"]}" data-c="{it["chapter"]}"'
                f' data-p="{" ".join(str(p) for p in it.get("points", []))}" data-n="{n}"'
                f' data-m="{esc(meta(it))}"' + (f' data-s="{esc(s)}"' if s else "") + ' data-q')

    def desc(x: dict) -> str:
        return f'<span class="d">{ph(x["desc"])}</span>'

    def screen(t: dict, lazy: bool = False) -> str:
        """道具の画面の絵。"""
        if "art" not in t:
            return ""
        fit = f' fit" style="background:{esc(t["art_bg"])}' if "art_bg" in t else ""     # 地の色がある絵は、端まで収める
        im = img(t["art"], t.get("art_alt", ""), lazy=lazy)
        if "art_wide" in t:                                                              # 絵が上・字が下の札になる幅（CSS の 720〜959px）
            w, h = img_size(t["art_wide"])
            im = (f'<picture><source media="{WIDE}" srcset="{esc(t["art_wide"])}" width="{w}" height="{h}">{im}</picture>')
        return f'<span class="sc{fit}">{im}</span>'

    def card(h: str, t: dict, body: str = "") -> str:
        s = screen(t)
        return (f'<a class="card{"" if s else " np"}" href="{esc(h)}">{s}<span class="tx"><b class="t">{ph(t["title"])}</b>{body}'
                f'<span class="d">{ph(t["desc"])}</span><span class="op">開く</span></span></a>')

    def tile(h: str, t: dict) -> str:
        """強調を 3 つ以上並べるときの小さなタイル（絵・名前・下の 1 行・「開く」）。"""
        n, sub = t.get("pick") or t["title"], t.get("pick_sub", "")
        im = f'<span class="sc">{img(t["tile"], "", lazy=False)}</span>' if "tile" in t else ""
        full = "" if n == t["title"] else f'<span class="vh">（{esc(t["title"])}）</span>'
        return (f'<a class="card tile" href="{esc(h)}">{im}<span class="tx"><b class="t">{ph(n)}</b>{full}'
                + (f'<span class="u">{ph(sub)}</span>' if sub else "") + '</span><span class="op">開く</span></a>')

    o: list[str] = []
    w = o.append
    pk = cfg.get("pickup")
    past = "" if pk else ' class="past"'      # 強調が無いときは、期限を過ぎたあとの形で組む
    w(f'<!DOCTYPE html>\n<html lang="ja"{past}>\n<head>\n<meta charset="utf-8">\n')
    w('<meta name="viewport" content="width=device-width,initial-scale=1">\n')
    w('<meta name="color-scheme" content="light">\n<meta name="theme-color" content="#1f3648">\n')
    w('<meta name="apple-mobile-web-app-title" content="情報Ⅰ">\n')
    w(f'<meta name="description" content="{esc(cfg["lead"])}">\n')
    w(f'<title>{esc(cfg["page_title"])}</title>\n')
    w(f'<link rel="icon" type="image/svg+xml" href="{FAVICON}">\n')
    w('<!-- 生成物: joho1/_ops/build_hub.py が _ops/hub.toml から組む。手で直さない。 -->\n')
    w(f"<style>{minify(CSS)}</style>\n<script>document.documentElement.classList.add('js')</script>\n</head>\n<body>\n{SYMBOLS}\n")

    # 紺の帯と、続きから
    w(f'<header class="bar"><div class="bar-in"><h1>{esc(cfg["title"])}</h1><a class="go" id="go" href="#toc">{LENS}<span>探す</span></a></div></header>\n')
    w(f'<a class="resume" id="resume" href="#toc" data-go hidden><span class="in"><span class="k">続きから</span><span class="l"></span>'
      f'<b class="t"></b>{ARW}</span></a>\n<script>{JS_EARLY}</script>\n<main>\n<div class="side">\n')

    # 主役の区画（期限まで）と、期限を過ぎたあとに替わる単語帳の区画
    def panel(attrs: str, hid: str, head: list[str], side: str, body: str, one: bool) -> str:
        h = "".join(f"<i>{esc(x)}</i>" for x in head)
        return (f'<section class="pk{attrs} aria-labelledby="{hid}"><div class="hd"><h2 id="{hid}">{h}</h2>{side}</div>'
                f'<div class="fr{" one" if one else " q" if many else ""}">{body}</div></section>\n')
    many = bool(pk) and len(pk["urls"]) > 2
    if pk:
        sg = ""
        if "sign" in deco:
            lines = "".join(f"<span>{esc(x)}</span>" for x in phrases_sign(pk["sign"]))
            sg = f'<div class="sg">{img(deco["sign"], "", lazy=False)}<p id="sign">{lines}</p></div>'
        cards = "".join((tile if many else card)(href(u), tools[u]) for u in pk["urls"])
        w(panel(f'{" many" if many else ""}" id="pickup" data-until="{esc(pk["until"])}"', "pk-h", heading2(pk["heading"]), sg, cards, len(pk["urls"]) == 1))
        w(f"<script>{JS_DUE}</script>\n")
    rg = f'POINT {tango["lo"]}〜{tango["hi"]}'
    big = f'<span class="bn"><b class="n">{tango["n"]}</b>語<span class="rg">{rg}</span></span>'
    book = f'<div class="sg bk">{img(deco["tango"], "", lazy=False)}</div>' if "tango" in deco else ""
    w(f'<section class="pk alt" aria-label="{esc(tango["title"])}"><div class="hd"><p class="h">{esc(tango["title"])}</p>{book}</div><div class="fr one">'
      f'<a class="card np" href="{esc(href(tango["path"]))}"><span class="tx">{big}<span class="d">{ph(tango["desc"])}</span><span class="op">開く</span></span></a></div></section>\n')
    w(f'<a class="tango" href="{esc(href(tango["path"]))}" data-p="" data-m="ほかの道具" data-q="ほかの道具 用語">{pic("tango", "bk", False)}'
      f'<span class="tt"><b class="t">{esc(tango["title"])}</b><span class="rg">{rg}</span></span>'
      f'<span class="d td">{ph(tango["desc"])}</span><span class="tn"><b class="n">{tango["n"]}</b>語</span>{ARW}</a>\n')

    # 2学期のWeb資料
    shelf = sorted((it for it in items if it["kind"] == "web" and "parent" not in it), key=lambda x: x["rank"])
    if shelf:
        w('<section class="web" id="shelf" aria-labelledby="web-h"><div class="sh"><h2 id="web-h">2学期のWeb資料</h2><p>新しい順</p></div><div class="wl">')
        for it in shelf:
            p = f'<span class="p">{img(it["art"], it.get("art_alt", ""))}</span>' if "art" in it else "<span></span>"
            w(f'<a class="w" href="{esc(href(it["path"]))}" data-rec><span><span class="vh">POINT </span><b class="n">{rng(it["points"])}</b></span>'
              f'<b class="t">{ph(it["title"])}</b>{p}{ARW}</a>')
            ks = subs.get(it["path"], [])
            if ks:
                w('<div class="subs">' + "".join(f'<a href="{esc(href(x["path"]))}" data-rec><small>{esc(x["sub_label"])}</small><span class="s">{ph(x["title"])}</span></a>' for x in ks) + '</div>')
        w('</div></section>\n')
    w('</div>\n')

    # 章と POINT（見出し・検索・種類）
    segs = [("all", "すべて", total)] + [(k, kinds[k]["label"], counts[k]) for k in SEG_ORDER]
    seg = "".join(f'<button type="button" data-k="{k}" aria-pressed="{"true" if k == "all" else "false"}"><span>{esc(l)}</span>'
                  f'<span class="c">{n}</span></button>' for k, l, n in segs)
    used = [c for c in cfg["chapters"] if any(it["chapter"] == c["no"] for it in items)]
    w(f'<div class="idx" id="idx"><div class="toc"><div class="top"><div class="th" id="toc" tabindex="-1"><div class="sh"><h2>章とPOINT</h2>{pic("toc")}</div></div><div id="sbo"></div>\n')
    w(f'<form class="sb js" id="sf" role="search"><div class="qb">{LENS}<label class="vh" for="q">探す</label>'
      '<input id="q" type="search" placeholder="題・POINT 番号・章名" autocomplete="off" autocapitalize="off" enterkeyhint="search">'
      f'<button type="button" id="qx" aria-label="検索語を消す" hidden>{XX}</button></div></form>\n')
    w(f'<div class="sgw js"><div class="seg" role="group" aria-label="種類で絞る">{seg}</div></div></div>\n')
    w('<div id="baro"></div><nav class="tabs" id="bar" aria-label="章へ移動"><ul>')
    for c in used:
        w(f'<li><a href="#ch{c["no"]}"><b class="n">{c["no"]}</b><span class="vh">章 {esc(c["name"])}</span></a></li>')
    w('<li><a href="#kai"><span class="sn">回</span><span class="ln">授業の回</span></a></li>'
      '<li><a href="#tools"><span class="sn">道具</span><span class="ln">ほかの道具</span></a></li>'
      '<li class="js"><button type="button" class="fb" id="fb" aria-expanded="false" aria-controls="fp"><span class="sn">絞る</span><span class="ln">種類で絞る</span></button></li></ul>')
    w(f'<div class="fp js" id="fp" hidden><div class="seg" role="group" aria-label="種類で絞る">{seg}</div></div></nav>\n')
    w('<div class="out"><p class="vh" id="live" role="status" aria-live="polite"></p>\n')
    w('<div class="rs" id="rs" hidden><p></p><button type="button" class="btn" id="rx">条件を消す</button></div>\n<div class="res" id="res" hidden></div>\n')
    w(f'<div class="nil" id="nil" hidden><div>{pic("none")}</div><p id="nt"></p><button type="button" class="btn" id="nx">条件を消す</button>'
      '<button type="button" class="btn" id="nk" hidden>すべての種類で探す</button></div>\n')

    # 章ごとの表
    def bf_cell(it: dict, notes: list[dict], wide: bool = False) -> str:
        same = any(x["title"] == it["title"] for x in notes)
        cov = it["points"] == [p for x in notes for p in x["points"]]
        long = not wide and any(em(x) > BF_EM for x in phrases(it["title"]))
        cls = "".join(c for c, f in ((" same", same), (" cov", cov), (" wide", wide), (" s", long)) if f)
        return (f'<a class="it bf{cls}" {rec(it)}><span class="lb"><span class="vh">ベストフィット </span>'
                f'<b class="n">{esc(it["label"].split(" ", 1)[-1])}</b><span class="q">問題</span></span>{ARW}'
                f'<span class="t">{ph(it["title"])}</span><span class="pp2">{esc(point_label(it["points"]))}</span>{desc(it)}</a>')

    def web_row(it: dict) -> str:
        s = (f'<a class="it wb" {rec(it)}><span><small>Web<span class="vh">資料 POINT</span></small> <b class="n">{rng(it["points"])}</b></span>'
             f'<span class="t">{ph(it["title"])}</span>{ARW}{desc(it)}</a>')
        ks = "".join(f'<a class="it wk" {rec(x)}><small>{esc(x["sub_label"])}</small><span class="t">{ph(x["title"])}</span>{desc(x)}{ARW.replace("<svg", "<svg hidden")}</a>'
                     for x in subs.get(it["path"], []))
        return s + (f'<div class="kids">{ks}</div>' if ks else "")

    def lab(t: dict) -> str:
        """章の中に枠つきで大きく出す道具（hub.toml の [[tools]] の chapter）。"""
        s = screen(t, True)
        m = f'{t["chapter"]}章の道具'
        return (f'<div class="lab"><div class="lh"><p class="h" aria-hidden="true">{ph(t["title"])}</p>{img(t["deco"]) if "deco" in t else ""}</div>'
                f'<a class="card{"" if s else " np"}" href="{esc(href(t["url"]))}" data-c="{t["chapter"]}" data-p="" data-m="{m}" data-q="{esc(" ".join([m, *t.get("terms", [])]))}">{s}'
                f'<span class="tx"><b class="t vh">{ph(t["title"])}</b><span class="d">{ph(t["desc"])}</span><span class="op">開く</span></span>'
                f'{(EXT if t["url"].startswith("http") else ARW).replace("<svg", "<svg hidden")}</a></div>')

    def chapter(c: dict) -> str:
        its = [it for it in items if it["chapter"] == c["no"] and "parent" not in it]
        pts = [it for it in its if it.get("points")]
        # ベストフィットが束ねる POINT をつなげて、1 つのかたまりにする（Web資料は表の行をつなげない）
        par = {p: p for it in pts for p in it["points"]}

        def root(p: int) -> int:
            while par[p] != p:
                p = par[p]
            return p
        for it in pts:
            if it["kind"] == "bf":
                for a, b in zip(it["points"], it["points"][1:]):
                    x, y = root(a), root(b)
                    par[max(x, y)] = min(x, y)
        blocks: dict[int, dict[str, list[dict]]] = {}
        loose_web: list[dict] = []
        for it in pts:
            if it["kind"] != "web":
                blocks.setdefault(root(it["points"][0]), {"note": [], "bf": [], "web": []})[it["kind"]].append(it)
        for it in sorted((x for x in pts if x["kind"] == "web"), key=lambda x: (x["points"][0], len(x["points"]))):
            home = [r for r in blocks if any(root(p) == r for p in it["points"])]
            (blocks[home[-1]]["web"] if home else loose_web).append(it)
        rows: list[tuple[int, str]] = []               # （高さの見積もり px, HTML）

        def split(rs: list[tuple[int, str]]) -> str:
            """2 列の幅で左右に並べる分け方（並びはそのまま、高いほうの列がいちばん低くなる所で割る）。CSS の段組は Safari で偏るので使わない。"""
            h = [x for x, _ in rs]
            i = min(range(1, len(rs)), key=lambda k: (max(sum(h[:k]), sum(h[k:])), -k)) if len(rs) > 1 else len(rs)
            return "".join(f'<div class="bc">{"".join(x for _, x in part)}</div>' for part in (rs[:i], rs[i:]) if part)
        for r in sorted(blocks):
            b = blocks[r]
            notes = sorted(b["note"], key=lambda x: x["points"])
            cells = "".join(f'<a class="it nt" {rec(x)}><b class="n">{rng(x["points"])}</b><span class="vh">学習ノート </span>'
                            f'<span class="t">{ph(x["title"])}</span>{ARW}{desc(x)}</a>' for x in notes)
            if b["note"] and b["bf"]:
                inner = f'<div class="ns">{cells}</div>' + bf_cell(b["bf"][0], notes)
                extra = b["bf"][1:]
            else:
                inner, extra = (f'<div class="ns" style="grid-column:1/-1">{cells}</div>' if cells else ""), b["bf"]
            inner += "".join(bf_cell(x, [], True) for x in extra) + "".join(web_row(x) for x in b["web"])
            hi = max(52 * len(notes), 77 if any(x["title"] not in [y["title"] for y in notes] for x in b["bf"][:1]) else 52)
            hi += 52 * len(extra) + sum(52 + (70 if subs.get(x["path"]) else 0) for x in b["web"])
            rows.append((hi, f'<div class="blk">{inner}</div>'))
        rows += [(53, f'<div class="blk">{web_row(x)}</div>') for x in loose_web]
        for x in (it for it in its if not it.get("points")):
            lb = x["label"].split(" ", 1)[-1] if x.get("label") else kinds[x["kind"]]["label"]
            rows.append((55, f'<div class="blk"><a class="it bf st" {rec(x)}><span class="lb"><span class="vh">ベストフィット </span>{esc(lb)}</span>'
                             f'<span class="t">{ph(x["title"])}</span>{ARW}{desc(x)}</a></div>'))
        two = any(it["kind"] == "note" for it in pts) and any(it["kind"] == "bf" for it in pts)
        col = '<span>POINT　学習ノート</span><span class="cb">ベストフィット</span>'
        col = (f'<div class="col" aria-hidden="true">{col}{col.replace("<span", "<span hidden") if len(rows) < 2 else col}</div>' if two else "")
        p = img(c["art"], c.get("art_alt", "")) if "art" in c else ""
        labs = [t for t in cfg["tools"] if t.get("chapter") == c["no"]]
        return (f'<section class="ch{" hl" if labs else ""}" id="ch{c["no"]}" aria-labelledby="ch{c["no"]}-h"><div class="cl">{p}</div>'
                f'<h3 class="rib" id="ch{c["no"]}-h"><b class="n">{c["no"]}</b><span class="vh">章 </span><span class="cn">{ph(c["name"])}</span></h3>'
                f'{col}<div class="bs">{split(rows)}</div>{"".join(lab(t) for t in labs)}</section>')

    w('<div class="lists">' + "\n".join(chapter(c) for c in used) + '</div></div></div>\n')

    # 授業の回
    w(f'<section class="kai lists" id="kai" aria-labelledby="kai-h"><div class="sh"><h2 id="kai-h">2学期の授業の回</h2>{pic("kai")}</div><ol class="kl">')
    for k in kai:
        pt = f'<span class="p">POINT<b class="n">{k["point"]}</b></span>' if k["point"] else "<span></span>"
        m = f'授業の回　第{k["no"]}回' + (f'　POINT {k["point"]}' if k["point"] else "")
        w(f'<li><a class="kr" href="{esc(href(k["path"]))}" data-kai="{k["no"]}" data-p="{k["point"] or ""}" data-n="{k["no"]}" data-m="{esc(m)}"'
          f' data-q="授業の回"><b class="n"><span class="vh">第</span>{k["no"]}<span class="vh">回</span></b>'
          f'<span class="x"><span class="t">{ph(k["title"])}</span><span class="d">{ph(k["sub"])}</span></span>{pt}{ARW}</a></li>')
    w(f'</ol><a class="btn more" href="{esc(href(cfg["kai"]["hub"]))}">2学期の回の一覧{ARW}</a></section>\n')

    # ほかの道具
    w(f'<section class="tools lists" id="tools" aria-labelledby="tools-h"><div class="sh"><h2 id="tools-h">ほかの道具</h2>{pic("tools")}</div><ul class="tl">')
    for t in (x for x in cfg["tools"] if "chapter" not in x):
        w(f'<li><a class="tr" href="{esc(href(t["url"]))}" data-p="" data-m="ほかの道具" data-q="{esc(" ".join(["ほかの道具", *t.get("terms", [])]))}"><span class="x"><b class="t">{ph(t["title"])}</b>'
          f'<span class="d">{ph(t["desc"])}</span></span>{EXT if t["url"].startswith("http") else ARW}</a></li>')
    w('</ul></section>\n</div>\n</main>\n')

    w(f'<footer><div class="fl"><a class="btn" href="../lectures/">学習ノートの一覧{ARW}</a><a class="btn" href="../practices/">ベストフィットの一覧{ARW}</a></div>'
      f'<p>更新 <time datetime="{esc(date)}">{esc(date)}</time></p><div class="line">{pic("foot")}</div></footer><div class="end"></div>\n')
    pt = {"p": {str(k): v for k, v in ptitle.items()}, "c": {str(c["no"]): c["name"] for c in cfg["chapters"]}}
    js = JS.replace("__PT__", json.dumps(pt, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"))
    w(f"<script>{js}</script>\n</body>\n</html>\n")
    return "".join(o)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--date", help="更新日（YYYY-MM-DD）。既定は hub.toml の updated")
    ap.add_argument("--out", type=Path, default=OUT, help="書き出し先（既定 joho1/index.html）")
    ap.add_argument("--toml", type=Path, default=TOML, help="正本（既定 _ops/hub.toml。壊して鳴らす確かめで写しを渡す）")
    a = ap.parse_args()

    cfg = load(a.toml)
    miss = require(cfg)
    if miss:
        for m in miss:
            print("[止める] " + m, file=sys.stderr)
        print(f"[中断] 必須キーの欠け {len(miss)} 件（{a.toml}）。index.html は書いていない。", file=sys.stderr)
        return 1
    date = a.date or cfg["updated"]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        print(f"[中断] --date は YYYY-MM-DD: {date}", file=sys.stderr)
        return 2
    kinds, chapters, items = validate(cfg)
    reconcile(items)
    kai = load_kai(cfg)
    tango = load_tango(cfg)
    check_pickup(cfg)
    check_art(cfg)
    check_titles(cfg, kai)

    for m in warns:
        print("[警告] " + m)
    if errors:
        for m in errors:
            print("[止める] " + m, file=sys.stderr)
        print(f"[中断] {len(errors)} 件。index.html は書いていない。", file=sys.stderr)
        return 1

    out = render(cfg, kinds, chapters, items, kai, tango, date)
    data = out.encode("utf-8")
    old = a.out.read_bytes() if a.out.exists() else None
    if old != data:
        a.out.write_bytes(data)
    counts = {k: sum(1 for it in items if it["kind"] == k) for k in KIND_ORDER}
    print(f"[ok] {a.out.relative_to(REPO) if a.out.is_relative_to(REPO) else a.out}"
          f" {len(data):,} B（{'変更なし' if old == data else '書いた'}）"
          f" 教材 {len(items)} 本（学習ノート {counts['note']}・Web資料 {counts['web']}・ベストフィット {counts['bf']}）"
          f" 授業の回 {len(kai)} 回 単語帳 {tango['n']} 語 更新 {date}"
          + (f" 強調 {'・'.join(cfg['pickup']['urls'])}（{cfg['pickup']['until']} まで）" if cfg.get("pickup") else " 強調なし"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
