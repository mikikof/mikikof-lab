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
警告だけ（exit 0）:
  - 各頁の題と hub.toml の題が大きく食い違う
  - 説明がスマホ幅の 2 行に収まる目安（DESC_MAX）を超える

出力は決定的（同じ入力なら同じバイト）。日付は --date で渡す。既定は hub.toml の updated。
"""

from __future__ import annotations

import argparse
import html
import json
import re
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
KIND_ORDER = {"note": 0, "web": 1, "bf": 2}   # 同じ POINT の中のカードの並び
SEG_ORDER = ("note", "bf", "web")             # 切り替えのボタンの並び（リードの並びと同じ）

# 必須キー（欠けたら組む前に止める。KeyError の traceback にしない）
TOP_KEYS = ("updated", "title", "page_title", "lead", "kinds", "chapters", "items", "kai", "tango", "tools")
KIND_KEYS = ("key", "label", "hash")
CHAPTER_KEYS = ("no", "name", "points")
POINT_KEYS = ("no", "title")
ITEM_KEYS = ("kind", "path", "chapter", "title", "desc")
KAI_KEYS = ("dir", "hub")
TOOL_KEYS = ("title", "url", "desc")
TANGO_KEYS = ("path", "terms", "title", "desc")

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
# HTML

FAVICON = ("data:image/svg+xml,"
           "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
           "%3Crect width='32' height='32' rx='8' fill='%23ffffff'/%3E"
           "%3Crect x='5' y='7' width='22' height='5' rx='2.5' fill='%23253a5c'/%3E"
           "%3Crect x='5' y='14' width='16' height='5' rx='2.5' fill='%236b3622'/%3E"
           "%3Crect x='5' y='21' width='19' height='5' rx='2.5' fill='%2322513a'/%3E"
           "%3C/svg%3E")

CSS = r"""
:root{
 --ink:#23272e;--sub:#4a515c;--mute:#565e6b;--line:#e1e4e9;--soft:#f3f4f6;--focus:#2f5fa3;
 --note-bg:#e2e9f3;--note-fg:#253a5c;--note-tint:#f6f8fb;--note-line:#d6dfec;
 --web-bg:#f2e3da;--web-fg:#6b3622;--web-tint:#fcf7f4;--web-line:#ecdcd2;
 --bf-bg:#dcebe1;--bf-fg:#22513a;--bf-tint:#f5f9f6;--bf-line:#d2e3d7;
 --tg-bg:#e9e5f1;--tg-hover:#dfd9eb;--tg-fg:#3b3262;
 --stick:122px;
}
*{box-sizing:border-box}
[hidden]{display:none!important}
html{-webkit-text-size-adjust:100%;text-size-adjust:100%}
@media (prefers-reduced-motion:no-preference){html{scroll-behavior:smooth}}
body{margin:0;background:#fff;color:var(--ink);line-break:strict;overflow-wrap:anywhere;
 font-family:"Hiragino Sans","Hiragino Kaku Gothic ProN","Noto Sans JP","Yu Gothic",Meiryo,sans-serif;
 font-weight:500;font-size:16px;line-height:1.7}
a{color:inherit}
:focus-visible{outline:3px solid var(--focus);outline-offset:2px;border-radius:8px}
.vh{position:absolute!important;width:1px;height:1px;margin:-1px;padding:0;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0}
/* 折り返し: 文節で折り（auto-phrase）、最後の行に 1 字だけ残さない（pretty）。
   教材のカードの説明は pretty だけにする（auto-phrase を当てると 360px で 8 枚が 2 行を超えて切れた） */
h1,.lead,h2,.ttl,.vt,.note,.empty p,.k-kai .desc{word-break:auto-phrase;text-wrap:pretty}
.desc{text-wrap:pretty}
.wrap{max-width:960px;margin:0 auto;padding:0 16px 48px;
 padding-left:max(16px,env(safe-area-inset-left));padding-right:max(16px,env(safe-area-inset-right))}

/* 上 */
.top{padding:10px 0 12px}
.crumb{display:flex;align-items:center;gap:6px;font-size:14px;color:var(--sub);margin:0}
.crumb a{display:inline-flex;align-items:center;min-height:44px;color:var(--sub);text-underline-offset:3px}
.crumb .sep{color:#8a919c}
h1{font-size:28px;line-height:1.3;margin:0 0 4px;font-weight:700;letter-spacing:.02em}
.lead{margin:0;color:var(--sub);font-size:15px}
.resume{display:flex;align-items:center;gap:8px;margin:12px 0 0;padding:0 0 0 12px;
 border:1px solid var(--line);border-radius:12px;background:var(--soft)}
.resume a{flex:1;min-width:0;display:block;min-height:48px;padding:7px 0 8px;text-decoration:none}
.resume .rl{display:block;font-size:13px;color:var(--sub);font-weight:700;line-height:1.4;margin-bottom:2px}
.resume .rrow{display:flex;align-items:flex-start;gap:8px}
.resume .tag{flex:none;margin-top:1px}
.resume .rt{min-width:0;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;font-size:15px;font-weight:700;line-height:1.45}
.tango{display:flex;align-items:center;gap:10px;margin:12px 0 0;min-height:56px;padding:10px 12px 11px 14px;
 border-radius:12px;background:var(--tg-bg);color:var(--ink);text-decoration:none}
.tango:hover{background:var(--tg-hover)}
.tg-b{flex:1;min-width:0;display:block}
.tg-t{display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 10px;font-size:17px;font-weight:700;line-height:1.45;color:var(--tg-fg)}
.tg-n{font-size:13px;font-weight:700;color:var(--sub)}
.ttl .tg-n{margin-left:8px}
.tg-d{display:block;font-size:14px;color:var(--sub);line-height:1.5;margin-top:1px;word-break:auto-phrase;text-wrap:pretty}
.tg-go{flex:none;font-size:24px;line-height:1;color:var(--tg-fg)}
.xbtn{flex:none;width:44px;height:44px;border:0;background:transparent;border-radius:10px;color:var(--sub);
 font:inherit;font-size:20px;line-height:1;cursor:pointer}
.xbtn:hover{background:#e7e9ed}

/* 貼りつく帯（種類の切り替えと検索） */
.bar{position:sticky;top:0;z-index:5;background:#fff;border-bottom:1px solid var(--line);
 margin:0 -16px;padding:8px 16px;display:grid;gap:8px}
.seg{display:flex;gap:3px;padding:3px;background:var(--soft);border-radius:12px}
.seg button{flex:1 1 auto;min-height:44px;margin:0;border:0;border-radius:9px;background:transparent;white-space:nowrap;
 font:inherit;font-size:14px;font-weight:700;color:var(--sub);cursor:pointer;padding:3px 6px;
 display:flex;flex-direction:column;align-items:center;justify-content:center;line-height:1.25}
.seg button .c{font-size:12px;font-weight:600;color:var(--mute);font-variant-numeric:tabular-nums}
.seg button[aria-pressed="true"]{background:#fff;color:var(--ink);box-shadow:0 0 0 1px #d5d9df}
.seg button[aria-pressed="true"] .c{color:var(--ink)}
.search{position:relative}
.search svg{position:absolute;left:12px;top:50%;width:18px;height:18px;margin-top:-9px;color:var(--mute);pointer-events:none}
.search input{width:100%;height:44px;margin:0;padding:0 46px 0 40px;border:1px solid #c9ced6;border-radius:10px;
 background:#fff;color:var(--ink);font:inherit;font-size:16px;-webkit-appearance:none;appearance:none}
.search input::placeholder{color:#6b7380}
.search input::-webkit-search-cancel-button{-webkit-appearance:none;appearance:none}
.search .xbtn{position:absolute;right:0;top:0}

/* 章へ飛ぶ札 */
.jump{margin:0 -16px}
.jump ul{list-style:none;margin:0;padding:12px 16px 4px;display:flex;gap:8px;overflow-x:auto;scrollbar-width:none;
 -webkit-overflow-scrolling:touch}
.jump ul::-webkit-scrollbar{display:none}
.jump a{display:inline-flex;align-items:center;gap:6px;min-height:44px;padding:0 14px;border:1px solid var(--line);
 border-radius:999px;background:#fff;text-decoration:none;font-size:14px;white-space:nowrap;color:var(--ink)}
.jump a:hover{border-color:#b9c0ca}
.jump .cn{display:none;color:var(--sub)}

/* 絞り込みの結果 */
.result{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:12px 0 0;
 padding:4px 4px 4px 12px;background:var(--soft);border-radius:12px;font-size:15px}
.result button,.empty button{min-height:44px;padding:0 14px;border:1px solid #c9ced6;border-radius:10px;background:#fff;
 font:inherit;font-size:14px;font-weight:700;color:var(--ink);cursor:pointer;flex:none}
.empty{margin:16px 0 0;padding:20px 16px;border:1px dashed #c9ced6;border-radius:12px;text-align:center;color:var(--sub);font-size:15px}
.empty p{margin:0 0 12px}

/* 見出し */
h2{font-size:19px;line-height:1.4;font-weight:700;margin:0;display:flex;align-items:baseline;gap:10px}
h2 .chname{flex:1;min-width:0}
h2 .chno,h2 .chn,h2 small{flex:none;white-space:nowrap}
.sec{margin-top:28px;scroll-margin-top:calc(var(--stick) + 8px)}
.sec > h2{padding-bottom:8px;border-bottom:1px solid var(--line);margin-bottom:12px}
h2:focus{outline:none}
h2 .chno{font-size:14px;padding:1px 9px;border-radius:7px;background:var(--soft);color:var(--ink)}
h2 .chn,h2 small{margin-left:auto;font-size:13px;font-weight:600;color:var(--mute)}

/* 2学期のWeb資料の棚 */
.shelf ul{list-style:none;margin:0 -16px;padding:0 16px 6px;display:grid;grid-auto-flow:column;grid-auto-columns:80%;gap:10px;
 overflow-x:auto;scroll-snap-type:x mandatory;scroll-padding:0 16px;scrollbar-width:thin}
.shelf li{scroll-snap-align:start;display:flex}

/* 教材の行 */
.list{list-style:none;margin:0;padding:0;display:grid;gap:10px}
.item{display:flex;flex-direction:column;min-width:0}
.card{flex:1;display:block;min-height:56px;padding:12px 14px 13px;border:1px solid var(--line);border-radius:12px;
 text-decoration:none;color:var(--ink);background:#fff}
.card:hover{border-color:#a9b1bc}
.card.k-note{background:var(--note-tint);border-color:var(--note-line)}
.card.k-web{background:var(--web-tint);border-color:var(--web-line)}
.card.k-bf{background:var(--bf-tint);border-color:var(--bf-line)}
.card.k-note:hover{border-color:#9fb0c8}.card.k-web:hover{border-color:#cdb2a3}.card.k-bf:hover{border-color:#9fbfaa}
.card.k-kai{background:var(--soft);border-color:var(--line)}
.shelf .card{width:100%}
.shelf .desc{-webkit-line-clamp:3}
.tags{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 5px}
.tag{display:inline-block;font-size:12.5px;line-height:1.35;padding:2px 8px;border-radius:6px;font-weight:700;white-space:nowrap}
.t-note{background:var(--note-bg);color:var(--note-fg)}
.t-web{background:var(--web-bg);color:var(--web-fg)}
.t-bf{background:var(--bf-bg);color:var(--bf-fg)}
.t-pt{background:#fff;color:var(--sub);box-shadow:inset 0 0 0 1px #d9dde3;font-weight:600}
.t-kai{background:#e6e8ec;color:var(--ink)}
.ttl{display:block;font-size:17px;font-weight:700;line-height:1.45}
.desc{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;
 margin-top:3px;font-size:15px;line-height:1.6;color:var(--sub)}
.ext{display:inline-block;width:13px;height:13px;margin-left:4px;vertical-align:-1px;color:var(--mute)}

/* まとめた版の下に置く旧い版 */
.vers{list-style:none;margin:6px 0 0 12px;padding:0 0 0 10px;border-left:2px solid var(--web-line);display:grid;gap:6px}
.ver{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;min-height:44px;padding:6px 12px;border:1px solid var(--line);border-radius:10px;
 background:#fff;text-decoration:none;color:var(--ink);font-size:15px;line-height:1.45}
.ver:hover{border-color:#cdb2a3}
.ver .vt{min-width:0}

.note{margin:0 0 12px;font-size:15px;color:var(--sub)}
.more{display:inline-flex;align-items:center;min-height:44px;padding:0 14px;margin:0 0 12px;border:1px solid var(--line);
 border-radius:10px;text-decoration:none;font-size:15px;color:var(--ink)}
.more:hover{border-color:#b9c0ca}

footer{margin-top:40px;padding-top:12px;border-top:1px solid var(--line);font-size:14px;color:var(--sub)}
footer ul{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;column-gap:20px}
footer a{display:inline-flex;align-items:center;min-height:44px;text-underline-offset:3px}
footer p{margin:6px 0 0}

@media (max-width:400px){
 h2{font-size:17.5px}
 .seg{gap:2px;padding:2px}
 .seg button{font-size:13px;padding:3px 4px;letter-spacing:-.01em}
}
@media (max-width:340px){
 .desc,.shelf .desc{-webkit-line-clamp:3}
}
@media (min-width:560px){
 .seg button{flex-direction:row;gap:6px}
}
@media (min-width:720px){
 h1{font-size:32px}
 .shelf ul{grid-auto-flow:row;grid-auto-columns:auto;grid-template-columns:repeat(2,minmax(0,1fr));overflow:visible;margin:0;padding:0}
}
@media (min-width:820px){
 .list{grid-template-columns:repeat(2,minmax(0,1fr))}
 .item:has(.vers){grid-column:1/-1}
 .vers{grid-template-columns:repeat(2,minmax(0,1fr))}
 .jump .cn{display:inline}
 .jump ul{flex-wrap:wrap;overflow:visible}
}
@media (min-width:900px){
 :root{--stick:68px}
 .bar{grid-template-columns:auto minmax(0,1fr);align-items:center}
 .seg button{flex:none;padding:3px 10px}
 .shelf ul{grid-template-columns:repeat(3,minmax(0,1fr))}
}
@media (prefers-reduced-motion:reduce){
 *,*::before,*::after{animation:none!important;transition:none!important;scroll-behavior:auto!important}
}
"""

JS = r"""
(function(){
'use strict';
var d=document;
var LABEL={all:'すべて',note:'学習ノート',web:'Web資料',bf:'ベストフィット'};
var KEY='joho1.last';
var bar=d.getElementById('bar');
var q=d.getElementById('q'),qx=d.getElementById('qx');
var btns=[].slice.call(bar.querySelectorAll('button[data-k]'));
var items=[].slice.call(d.querySelectorAll('main .grp .item'));
var secs=[].slice.call(d.querySelectorAll('main .grp'));
var chips=[].slice.call(d.querySelectorAll('.jump a'));
var shelf=d.getElementById('shelf'),intro=[].slice.call(d.querySelectorAll('[data-intro]'));
var result=d.getElementById('result'),rtext=d.getElementById('rtext'),live=d.getElementById('live');
var empty=d.getElementById('empty');
var state={k:'all',q:''};
bar.hidden=false;

/* 狭い幅では検索の仮文字を短く */
var mq=window.matchMedia?window.matchMedia('(max-width:340px)'):null;
function ph(){q.setAttribute('placeholder',q.getAttribute(mq&&mq.matches?'data-ph-s':'data-ph'));}
if(mq){ph();if(mq.addEventListener)mq.addEventListener('change',ph);else if(mq.addListener)mq.addListener(ph);}

function terms(s){s=String(s||'');if(s.normalize)s=s.normalize('NFKC');return s.toLowerCase().split(/\s+/).filter(Boolean);}
function hit(a,ts){
 if(!a)return false;
 var hay=a.getAttribute('data-q')||'',ps=' '+(a.getAttribute('data-p')||'')+' ';
 for(var i=0;i<ts.length;i++){
  var m=/^(?:point|p)?0*(\d{1,2})$/.exec(ts[i]);
  if(m){if(ps.indexOf(' '+m[1]+' ')<0)return false;}
  else if(hay.indexOf(ts[i])<0)return false;
 }
 return true;
}
/* 数えるのは見えるリンクの数（カード 1 枚と旧い版 1 行をそれぞれ 1 と数える。切り替えの数と同じ数え方） */
function apply(){
 var ts=terms(state.q),total=0,filtering=state.k!=='all'||ts.length>0;
 items.forEach(function(li){
  var ok=state.k==='all'||li.getAttribute('data-kind')===state.k;
  var c=ok&&hit(li.querySelector('.card'),ts),nv=0;
  [].forEach.call(li.querySelectorAll('.vers > li'),function(v){
   var h=ok&&hit(v.querySelector('a'),ts);v.hidden=!h;if(h)nv++;
  });
  var vs=li.querySelector('.vers');if(vs)vs.hidden=nv===0;
  var n=(c||nv>0)?1+nv:0;   /* 旧い版だけが当たったときも、親のカードは文脈として見せて数える */
  li.hidden=n===0;li.setAttribute('data-n',n);total+=n;
 });
 secs.forEach(function(sec){
  var n=0;[].forEach.call(sec.querySelectorAll('.item'),function(li){n+=+li.getAttribute('data-n');});
  sec.hidden=n===0;
  var c=sec.querySelector('.chn');if(c)c.textContent=n+' 本';
 });
 shelf.hidden=filtering;
 intro.forEach(function(el){el.hidden=filtering;});
 chips.forEach(function(a){
  var t=d.getElementById(a.getAttribute('href').slice(1));
  a.parentNode.hidden=!t||t.hidden;
 });
 btns.forEach(function(b){b.setAttribute('aria-pressed',b.getAttribute('data-k')===state.k?'true':'false');});
 var msg='';
 if(filtering){
  var w=[];if(state.k!=='all')w.push(LABEL[state.k]);if(ts.length)w.push('「'+state.q.trim()+'」');
  msg=w.join('・')+' '+total+' 件';
 }
 rtext.textContent=msg;live.textContent=total===0&&filtering?'合うものはありません':msg;
 result.hidden=!filtering||total===0;
 empty.hidden=total!==0;
 qx.hidden=!q.value;
}
function setKind(k,write){
 if(!LABEL[k])k='all';state.k=k;apply();
 if(write&&history.replaceState){
  try{history.replaceState(null,'',k==='all'?location.pathname+location.search:'#'+k);}catch(e){}
 }
}
function fromHash(){var h=location.hash.slice(1);if(h==='note'||h==='web'||h==='bf'||h==='all')setKind(h,false);}
btns.forEach(function(b){b.addEventListener('click',function(){setKind(b.getAttribute('data-k'),true);});});
q.addEventListener('input',function(){state.q=q.value;apply();});
q.addEventListener('keydown',function(e){if(e.key==='Escape'&&q.value){q.value='';state.q='';apply();}});
function clearQ(){q.value='';state.q='';apply();q.focus();}
qx.addEventListener('click',clearQ);
function resetAll(){q.value='';state.q='';setKind('all',true);}
d.getElementById('reset').addEventListener('click',resetAll);
d.getElementById('reset2').addEventListener('click',resetAll);
window.addEventListener('hashchange',fromHash);

var reduce=window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches;
chips.forEach(function(a){
 a.addEventListener('click',function(e){
  var t=d.getElementById(a.getAttribute('href').slice(1));if(!t)return;
  e.preventDefault();
  t.scrollIntoView({behavior:reduce?'auto':'smooth',block:'start'});
  var h=t.querySelector('h2');if(h){try{h.focus({preventScroll:true});}catch(x){}}
 });
});

/* 続きから */
function store(){try{var s=window.localStorage;s.getItem(KEY);return s;}catch(e){return null;}}
var S=store();
d.addEventListener('click',function(e){
 var a=e.target&&e.target.closest?e.target.closest('a[data-rec]'):null;
 if(!a||!S)return;
 try{S.setItem(KEY,a.getAttribute('href'));}catch(x){}
});
(function(){
 if(!S)return;var h;try{h=S.getItem(KEY);}catch(e){return;}
 if(!h)return;
 var src=null;[].some.call(d.querySelectorAll('a[data-rec]'),function(a){if(a.getAttribute('href')===h){src=a;return true;}return false;});
 if(!src)return;
 var box=d.getElementById('resume'),link=box.querySelector('a');
 link.setAttribute('href',h);
 var tag=link.querySelector('.tag');tag.textContent=LABEL[src.getAttribute('data-kind')]||'';
 tag.className='tag t-'+src.getAttribute('data-kind');
 link.querySelector('.rt').textContent=src.getAttribute('data-t');
 box.hidden=false;
 box.querySelector('button').addEventListener('click',function(){box.hidden=true;try{S.removeItem(KEY);}catch(e){}});
})();

fromHash();apply();
})();
"""

SEARCH_ICON = ('<svg viewBox="0 0 20 20" aria-hidden="true" focusable="false"><circle cx="8.5" cy="8.5" r="5.75" '
               'fill="none" stroke="currentColor" stroke-width="2"/><path d="M13 13l4.5 4.5" stroke="currentColor" '
               'stroke-width="2" stroke-linecap="round"/></svg>')
EXT_ICON = ('<svg class="ext" viewBox="0 0 12 12" aria-hidden="true" focusable="false"><path d="M4 2h6v6M10 2L3 9" '
            'fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>')


def href(path: str) -> str:
    return "../" + path


def search_text(it: dict, kinds: dict, chapters: dict, ptitle: dict) -> str:
    ch = chapters[it["chapter"]]
    bits = [it["title"], it["desc"], kinds[it["kind"]]["label"], f"{ch['no']}章", ch["name"],
            it.get("label", ""), it.get("sub_label", "")]
    for p in it.get("points", []):
        bits += [f"point{p}", ptitle.get(p, "")]
    return norm(" ".join(b for b in bits if b))


def kai_text(k: dict, ptitle: dict) -> str:
    """授業の回のカードの検索の文（題・説明・POINT・回の番号）。"""
    bits = [k["title"], k["sub"], f"第{k['no']}回", "2学期の授業の回"]
    if k["point"]:
        bits += [f"point{k['point']}", ptitle.get(k["point"], "")]
    return norm(" ".join(b for b in bits if b))


def card(it: dict, kinds: dict, chapters: dict, ptitle: dict, *, shelf: bool = False) -> str:
    k = it["kind"]
    tags = []
    if not shelf:
        tags.append(f'<span class="tag t-{k}">{esc(kinds[k]["label"])}</span>')
    if k == "bf":
        tags.append(f'<span class="tag t-pt">{esc(it["label"])}</span>')
    pl = point_label(it.get("points", []))
    if pl:
        tags.append(f'<span class="tag t-pt">{esc(pl)}</span>')
    attrs = (f'href="{esc(href(it["path"]))}" data-rec data-kind="{k}" data-t="{esc(it["title"])}"')
    if not shelf:
        attrs += (f' data-q="{esc(search_text(it, kinds, chapters, ptitle))}"'
                  f' data-p="{" ".join(str(p) for p in it.get("points", []))}"')
    return (f'<a class="card k-{k}" {attrs}><span class="tags">{"".join(tags)}</span>'
            f'<span class="ttl">{esc(it["title"])}</span><span class="desc">{esc(it["desc"])}</span></a>')


def ver(it: dict, kinds: dict, chapters: dict, ptitle: dict) -> str:
    return (f'<li><a class="ver" href="{esc(href(it["path"]))}" data-rec data-kind="web" data-t="{esc(it["title"])}"'
            f' data-q="{esc(search_text(it, kinds, chapters, ptitle))}"'
            f' data-p="{" ".join(str(p) for p in it.get("points", []))}">'
            f'<span class="tag t-pt">{esc(it["sub_label"])}</span><span class="vt">{esc(it["title"])}</span></a></li>')


def render(cfg: dict, kinds: dict, chapters: dict, items: list[dict], kai: list[dict], tango: dict, date: str) -> str:
    ptitle = {p["no"]: p["title"] for c in cfg["chapters"] for p in c["points"]}
    subs: dict[str, list[dict]] = {}
    for it in items:
        if "parent" in it:
            subs.setdefault(it["parent"], []).append(it)
    counts = {k: sum(1 for it in items if it["kind"] == k) for k in KIND_ORDER}
    total = len(items)

    def sort_key(it: dict):
        ps = it.get("points") or [999]
        return (ps[0], KIND_ORDER[it["kind"]], ps[-1], it["_i"])   # 同じ POINT・同じ種類なら範囲の狭い物が先

    o: list[str] = []
    w = o.append
    w('<!DOCTYPE html>\n<html lang="ja">\n<head>\n<meta charset="utf-8">\n')
    w('<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">\n')
    w('<meta name="color-scheme" content="light">\n<meta name="theme-color" content="#ffffff">\n')
    w('<meta name="apple-mobile-web-app-title" content="情報Ⅰ">\n')
    w(f'<meta name="description" content="{esc(cfg["lead"])}">\n')
    w(f'<title>{esc(cfg["page_title"])}</title>\n')
    w(f'<link rel="icon" type="image/svg+xml" href="{FAVICON}">\n')
    w('<!-- 生成物: joho1/_ops/build_hub.py が _ops/hub.toml から組む。手で直さない。 -->\n')
    w(f"<style>{CSS}</style>\n</head>\n<body>\n<div class=\"wrap\">\n")

    # 上
    w('<header class="top">\n')
    w('<nav aria-label="現在地"><p class="crumb"><a href="../">mikikof.lab</a>'
      '<span class="sep" aria-hidden="true">›</span><span aria-current="page">情報Ⅰ</span></p></nav>\n')
    w(f'<h1>{esc(cfg["title"])}</h1>\n<p class="lead">{esc(cfg["lead"])}</p>\n')
    w('<div class="resume" id="resume" hidden>'
      '<a href="#" data-rec><span class="rl">続きから</span><span class="rrow"><span class="tag"></span>'
      '<span class="rt"></span></span></a>'
      '<button type="button" class="xbtn" aria-label="続きからの表示を消す">×</button></div>\n')
    tg_n = f'POINT {tango["lo"]}〜{tango["hi"]}・{tango["n"]} 語'
    w(f'<a class="tango" href="{esc(href(tango["path"]))}"><span class="tg-b">'
      f'<span class="tg-t">{esc(tango["title"])}<span class="tg-n">{esc(tg_n)}</span></span>'
      f'<span class="tg-d">{esc(tango["desc"])}</span></span><span class="tg-go" aria-hidden="true">›</span></a>\n')
    w('</header>\n')

    # 貼りつく帯
    w('<div class="bar" id="bar" hidden>\n<div class="seg" role="group" aria-label="種類で絞る">')
    w(f'<button type="button" data-k="all" aria-pressed="true"><span>すべて</span><span class="c">{total}</span></button>')
    for k in SEG_ORDER:
        w(f'<button type="button" data-k="{k}" aria-pressed="false"><span>{esc(kinds[k]["label"])}</span>'
          f'<span class="c">{counts[k]}</span></button>')
    w('</div>\n<div class="search" role="search">' + SEARCH_ICON +
      '<label class="vh" for="q">教材を探す</label>'
      '<input id="q" type="search" placeholder="題・POINT 番号・章名で探す" data-ph="題・POINT 番号・章名で探す"'
      ' data-ph-s="題・POINT で探す" autocomplete="off" enterkeyhint="search">'
      '<button type="button" class="xbtn" id="qx" aria-label="検索語を消す" hidden>×</button></div>\n</div>\n')

    # 章へ飛ぶ札
    used_ch = [c for c in cfg["chapters"] if any(it["chapter"] == c["no"] and "parent" not in it for it in items)]
    w('<nav class="jump" aria-label="章へ移動"><ul>')
    for c in used_ch:
        w(f'<li><a href="#ch{c["no"]}"><span>{c["no"]}章</span><span class="cn">{esc(c["name"])}</span></a></li>')
    w('<li><a href="#kai">授業の回</a></li><li><a href="#tools">ほかの道具</a></li>')
    w('</ul></nav>\n')

    w('<p class="vh" id="live" role="status" aria-live="polite"></p>\n')
    w('<div class="result" id="result" hidden><span id="rtext"></span>'
      '<button type="button" id="reset">絞り込みを解除</button></div>\n')
    w('<div class="empty" id="empty" hidden><p>合うものはありません。</p>'
      '<button type="button" id="reset2">絞り込みを解除</button></div>\n')

    w('<main id="main">\n')
    # 2学期のWeb資料の棚
    shelf = sorted((it for it in items if it["kind"] == "web" and "parent" not in it), key=lambda x: x["rank"])
    w('<section class="sec shelf" id="shelf" aria-labelledby="shelf-h">')
    w('<h2 id="shelf-h">2学期のWeb資料<small>新しい順</small></h2><ul>')
    for it in shelf:
        w(f'<li>{card(it, kinds, chapters, ptitle, shelf=True)}</li>')
    w('</ul></section>\n')

    # 章ごと
    for c in used_ch:
        rows = sorted((it for it in items if it["chapter"] == c["no"] and "parent" not in it), key=sort_key)
        n = sum(1 + len(subs.get(it["path"], [])) for it in rows)
        w(f'<section class="sec ch grp" id="ch{c["no"]}" aria-labelledby="ch{c["no"]}-h">')
        w(f'<h2 id="ch{c["no"]}-h" tabindex="-1"><span class="chno">{c["no"]}章</span>'
          f'<span class="chname">{esc(c["name"])}</span><span class="chn">{n} 本</span></h2><ul class="list">')
        for it in rows:
            w(f'<li class="item" data-kind="{it["kind"]}">{card(it, kinds, chapters, ptitle)}')
            vs = subs.get(it["path"], [])
            if vs:
                w('<ul class="vers">' + "".join(ver(v, kinds, chapters, ptitle)
                                                for v in sorted(vs, key=lambda x: x.get("points", []))) + '</ul>')
            w('</li>')
        w('</ul></section>\n')

    # 授業の回
    w('<section class="sec grp" id="kai" aria-labelledby="kai-h">')
    w('<h2 id="kai-h" tabindex="-1">2学期の授業の回</h2>')
    w('<div data-intro><p class="note">各回の頁から、授業で使った解説ツールとスピードテストを開けます。</p>'
      f'<a class="more" href="{esc(href(cfg["kai"]["hub"]))}">2学期の回の一覧へ</a></div><ul class="list">')
    for k in kai:
        tags = f'<span class="tag t-kai">第{k["no"]}回</span>'
        if k["point"]:
            tags += f'<span class="tag t-pt">POINT {k["point"]}</span>'
        w(f'<li class="item" data-kind="kai"><a class="card k-kai" href="{esc(href(k["path"]))}"'
          f' data-q="{esc(kai_text(k, ptitle))}" data-p="{k["point"] or ""}"><span class="tags">{tags}</span>'
          f'<span class="ttl">{esc(k["title"])}</span><span class="desc">{esc(k["sub"])}</span></a></li>')
    w('</ul></section>\n')

    # ほかの道具
    w('<section class="sec grp" id="tools" aria-labelledby="tools-h">')
    w('<h2 id="tools-h" tabindex="-1">ほかの道具</h2><ul class="list">')
    w(f'<li class="item" data-kind="tool"><a class="card k-kai" href="{esc(href(tango["path"]))}"'
      f' data-q="{esc(norm(" ".join((tango["title"], tg_n, tango["desc"], "ほかの道具"))))}" data-p="">'
      f'<span class="ttl">{esc(tango["title"])}<span class="tg-n">{esc(tg_n)}</span></span>'
      f'<span class="desc">{esc(tango["desc"])}</span></a></li>')
    for t in cfg["tools"]:
        ext = t["url"].startswith("http")   # http で始まるものは外のサイト、それ以外はリポの根からの道
        link = t["url"] if ext else href(t["url"])
        w(f'<li class="item" data-kind="tool"><a class="card k-kai" href="{esc(link)}"'
          f' data-q="{esc(norm(" ".join((t["title"], t["desc"], "ほかの道具"))))}" data-p="">'
          f'<span class="ttl">{esc(t["title"])}{EXT_ICON if ext else ""}</span><span class="desc">{esc(t["desc"])}</span></a></li>')
    w('</ul></section>\n')
    w('</main>\n')

    w('<footer><ul><li><a href="../">mikikof.lab のトップへ</a></li>'
      '<li><a href="../lectures/">学習ノートの一覧</a></li><li><a href="../practices/">ベストフィットの一覧</a></li></ul>'
      f'<p>更新 <time datetime="{esc(date)}">{esc(date)}</time></p></footer>\n')
    w('</div>\n')
    w(f"<script>{JS}</script>\n</body>\n</html>\n")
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
          f" 授業の回 {len(kai)} 回 単語帳 {tango['n']} 語 更新 {date}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
