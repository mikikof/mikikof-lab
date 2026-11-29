#!/usr/bin/env python3
"""情報Ⅰ 2学期 — 回フォルダを正本から組む。

回フォルダは派生物。ここで組み直せる形を保つ（手でコピーして育てない）。
台帳は 2 つに分かれている。共有の設定（paths / hubs / anchor_map）は _ops/manifest.toml、
回ごとのデータは _ops/kai/NN-<slug>.toml。回を別ファイルにしてあるのは、別々のチャットで
別の回を同時に作っても、同じファイルを奪い合わないようにするため。
読み込みは stdlib の tomllib（外部依存を足さない）。

    python3 _ops/build_kai.py 1        1回ぶんを組む
    python3 _ops/build_kai.py --all    全回を組み直す
    python3 _ops/build_kai.py --index  ハブの index.html だけ作り直す

公開安全: 02_プリント/ と _teacher/ は .gitignore で外してある（解答・原本由来）。
組んだあとは必ず `python3 _ops/check_public.py` を通す。
"""

from __future__ import annotations

import html
import shutil
import sys
import tomllib
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent          # 情報Ⅰ_2学期/
MANIFEST = HUB / "_ops" / "manifest.toml"
KAI_SRC = HUB / "_ops" / "kai"


# --------------------------------------------------------------------------- 読み込み

def die(msg: str) -> None:
    print(f"[中断] {msg}", file=sys.stderr)
    sys.exit(1)


def load() -> dict:
    if not MANIFEST.exists():
        die(f"台帳が無い: {MANIFEST}")
    with MANIFEST.open("rb") as fh:
        try:
            m = tomllib.load(fh)
        except tomllib.TOMLDecodeError as e:
            die(f"manifest.toml の書式が壊れている: {e}")

    # 旧形式の番人。古い手順（manifest に直接書き足す）で作業したセッションがあっても、
    # 黙って取りこぼさずにここで止める。
    if "kai" in m:
        die("manifest.toml に [[kai]] が残っている。\n"
            "       回の台帳は _ops/kai/NN-<slug>.toml に移した（同時作業での衝突を避けるため）。\n"
            "       そのブロックを回のファイルへ移して、manifest からは消す。")
    if "existing" in m:
        die("manifest.toml に [existing] が残っている。\n"
            "       作成済みの lectures / practices は articles/ を実際に見て判定するので持たない。消す。")

    m["kai"] = load_kai()
    return m


def load_kai() -> list[dict]:
    """回の台帳を _ops/kai/*.toml から集める。1回1ファイル（同時に別の回を作っても衝突しない）。"""
    out: list[dict] = []
    seen: dict[int, str] = {}
    for path in sorted(KAI_SRC.glob("*.toml")):
        with path.open("rb") as fh:
            try:
                k = tomllib.load(fh)
            except tomllib.TOMLDecodeError as e:
                die(f"{path.name} の書式が壊れている: {e}")
        for key in ("no", "slug"):
            if key not in k:
                die(f"{path.name} に {key} が無い")
        if not isinstance(k["no"], int):
            die(f"{path.name} の no が整数でない: {k['no']!r}")
        if k["no"] in seen:
            die(f"回番号 {k['no']} が 2 つのファイルにある: {seen[k['no']]} と {path.name}")
        seen[k["no"]] = path.name
        expect = f"{k['no']:02d}-{k['slug']}.toml"
        if path.name != expect:
            die(f"ファイル名と中身が食い違う: {path.name} は {expect} にする")
        out.append(k)
    if not out:
        die(f"回の台帳が1つも無い: {KAI_SRC}/NN-<slug>.toml")
    return sorted(out, key=lambda k: k["no"])


def company_root(m: dict) -> Path:
    """my-company/.company を返す。単独 clone では解決できないので明示的に止まる。"""
    root = (HUB / m["paths"]["company_root"]).resolve()
    if not (root / "media").is_dir():
        die(
            f"正本の置き場が見つからない: {root}\n"
            "       mikikof-lab を単独で clone した環境では回フォルダを組めない。\n"
            "       my-company の submodule として配置した状態で実行する。"
        )
    return root


def kai_dirname(k: dict) -> str:
    return f"第{k['no']:02d}回_{k['slug']}"


# --------------------------------------------------------------------------- 部品

def copy_one(src: Path, dst_dir: Path, label: str, warn: list[str]) -> Path | None:
    if not src.exists():
        warn.append(f"{label}: 正本が無い → {src}")
        return None
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / src.name
    if src.is_dir():
        # 解説ツールが複数ページのシリーズになった回は、正本がディレクトリになる。
        # 残りの回も順に同じ形へ移るので、回ごとの特別扱いにしない。
        # 入れ替えなので、古い版が残らないよう一度消してから写す。
        if dst.exists():
            shutil.rmtree(dst)
        # ★ _src は生成器の入力（body/mat/series.toml）。mikikof-lab は public なので
        #   写してはいけない。公開するのは対話型ツールそのものだけ。
        shutil.copytree(src, dst,
                        ignore=shutil.ignore_patterns("_src", ".DS_Store", "*.py"))
    else:
        shutil.copy2(src, dst)
    return dst


def pick(*cands: Path) -> Path | None:
    for c in cands:
        if c.exists():
            return c
    return None


def anchor_title(m: dict, kind: str, ident) -> str:
    for ch in m.get("anchor_map", {}).values():
        for p in ch.get("points", []):
            if kind == "lec" and p["lec"] == ident:
                return p["title"]
            if kind == "practice" and p["practices"] == str(ident):
                return p["practices_title"]
    return ""


# --------------------------------------------------------------------------- HTML

CSS = """
:root{--navy:#0F2847;--blue:#2f6da8;--pale:#e4ecf5;--ink:#16202c;--sub:#4c5a6b;--bg:#f7f9fc}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
 font-family:"Hiragino Sans","Hiragino Kaku Gothic ProN","Yu Gothic Medium",sans-serif;
 font-weight:500;line-height:1.75;-webkit-text-size-adjust:100%}
.wrap{max-width:760px;margin:0 auto;padding:32px 20px 80px}
header{border-bottom:2px solid var(--navy);padding-bottom:14px;margin-bottom:26px}
.term{font-size:13px;letter-spacing:.14em;color:var(--blue);font-weight:700}
h1{font-size:26px;margin:6px 0 4px;color:var(--navy);line-height:1.4}
.lead{font-size:15px;color:var(--sub);margin:0}
h2{font-size:17px;color:var(--navy);margin:32px 0 12px;
 border-left:4px solid var(--blue);padding-left:10px}
.card{display:block;background:#fff;border:1px solid var(--pale);border-radius:10px;
 padding:16px 18px;margin-bottom:12px;text-decoration:none;color:inherit;
 transition:border-color .15s,transform .15s}
a.card:hover{border-color:var(--blue);transform:translateY(-1px)}
.card .no{font-size:12px;letter-spacing:.1em;color:var(--blue);font-weight:700}
.card .ttl{font-size:17px;color:var(--navy);font-weight:700;margin:2px 0 4px}
.card .meta{font-size:13px;color:var(--sub)}
.blk{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0 0}
.blk div{flex:1 1 150px;background:#fff;border:1px solid var(--pale);border-radius:8px;padding:12px 14px}
.blk .m{font-size:12px;color:var(--blue);font-weight:700;letter-spacing:.08em}
.blk .n{font-size:15px;color:var(--navy);font-weight:700}
.empty{background:#fff;border:1px dashed var(--pale);border-radius:10px;padding:22px;
 color:var(--sub);font-size:14px}
footer{display:flex;flex-wrap:wrap;gap:12px;margin-top:44px;padding-top:18px;border-top:1px solid var(--pale)}
footer a{display:inline-flex;align-items:center;min-height:48px;padding:0 18px;background:#fff;color:#1f3648;
 border:2px solid #1f3648;border-bottom-width:4px;border-radius:6px;font-size:16px;font-weight:700;text-decoration:none}
footer a:hover{background:#e3f4fb}
.home{background:#1f3648;border-bottom:3px double #c9a54e}
.home div{max-width:760px;margin:0 auto;padding:0 20px}
.home a{display:inline-flex;align-items:center;gap:9px;min-height:44px;margin-left:-10px;padding:0 10px;color:#e3c77d;
 font:600 16px/1.4 "Hiragino Mincho ProN","Hiragino Mincho Pro","Yu Mincho",YuMincho,"Noto Serif JP",serif;
 letter-spacing:.1em;text-decoration:none}
.home svg{flex:none;width:17px;height:17px;fill:none;stroke:#c9a54e;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.home a:hover{background:#34506a}
.home a:focus-visible{outline:2px solid #e3c77d;outline-offset:-3px}
@media(max-width:720px){.wrap{padding:22px 16px 64px}h1{font-size:22px}.home div{padding:0 16px}}
"""


HOUSE = ('<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
         '<path d="M3.5 11.2 12 4l8.5 7.2"/><path d="M6 9.6V20h4.4v-5.6h3.2V20H18V9.6"/></svg>')


def page(title: str, body: str, home: str, subject: str, extra_css: str = "") -> str:
    # home はいちばん上の帯（家の印＋科目名）の行き先 = 情報Ⅰの一覧。帯の色は joho1 の紺と金にそろえてある
    # （Turtle Lab・サブネットマスク特講に joho1/_ops/inject_backlinks.py が入れる帯と同じ）。
    # extra_css は回の一覧（hub_index_html）だけが使う。回のランディングは既定の空のままで、出力は変わらない。
    return (
        "<!DOCTYPE html>\n<html lang=\"ja\">\n<head>\n"
        "<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1,viewport-fit=cover\">\n"
        f"<title>{html.escape(title)}</title>\n"
        f"<style>{CSS}{extra_css}</style>\n</head>\n<body>\n"
        f'<nav class="home" aria-label="{html.escape(subject)}の教材"><div><a href="{html.escape(home)}" aria-label="{html.escape(subject)}の一覧へ">{HOUSE}<span>{html.escape(subject)}</span></a></div></nav>\n'
        f"<div class=\"wrap\">\n{body}\n</div>\n</body>\n</html>\n"
    )


def kai_index_html(m: dict, k: dict, links: dict) -> str:
    e = html.escape
    blocks = "".join(
        f'<div><div class="m">{b["min"]}分</div><div class="n">{e(b["label"])}</div></div>'
        for b in m["lesson"]["blocks"]
    )
    rows = []
    for label, url, note in links["public"]:
        if url:
            rows.append(
                f'<a class="card" href="{e(url)}"><div class="ttl">{e(label)}</div>'
                f'<div class="meta">{e(note)}</div></a>'
            )
        else:
            rows.append(
                f'<div class="card"><div class="ttl">{e(label)}</div>'
                f'<div class="meta">{e(note)}</div></div>'
            )
    body = (
        "<header>"
        f'<div class="term">{e(m["term"])} · {e(m["subject"])}</div>'
        f'<h1>第{k["no"]}回　{e(k["theme"])}</h1>'
        f'<p class="lead">{m["lesson"]["total_min"]}分</p>'
        "</header>"
        f'<div class="blk">{blocks}</div>'
        "<h2>授業で使うもの</h2>" + "".join(rows[:2]) +
        "<h2>自分で進めるもの</h2>" + "".join(rows[2:]) +
        f'<footer><a href="../">回の一覧へ</a><a href="../{e(JOHO1_URL)}">{e(m["subject"])}へ</a></footer>'
    )
    return page(f"第{k['no']}回 {k['theme']}", body, "../" + JOHO1_URL, m["subject"])


# 情報Ⅰの一覧（mikikof-lab/joho1/。学習ノート・ベストフィット・Web資料を章と POINT の順に並べる）への入口。
# 正本は joho1/_ops/hub.toml、組むのは joho1/_ops/build_hub.py。ここは案内のカードを 1 枚置くだけ。
# 「いつでも使えるもの」には重ねて置かない（同じ頁に同じ行き先を 2 つ並べない。2026-11-27）。
# 頁のいちばん上の帯（家の印）と、いちばん下の戻る道もここへ向ける（回の一覧＝「情報Ⅰへ」、回の頁＝「回の一覧へ」の隣の
# 「情報Ⅰへ」。回の頁は 1 つ深いので、前に ../ を足して使う）。
JOHO1_URL = "../joho1/"

HUB_CSS = """
.card.hub{display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:14px;align-items:center;
 background:#e8f1ee;border-color:#c3dbd3;margin-bottom:6px}
.card.hub>div{grid-column:1}
a.card.hub:hover{border-color:#17675c}
.card.hub .no{color:#17675c}
.card.hub .ttl{color:var(--ink)}
.card.hub .meta{color:#34433f}
.card.hub .go{grid-column:2;grid-row:1/span 3;font-size:20px;font-weight:700;color:#17675c}
.card.hub .ttl span{display:inline-block}
.lead,.card .ttl{text-wrap:pretty;word-break:auto-phrase}
"""


def hub_index_html(m: dict) -> str:
    e = html.escape
    kais = sorted(m.get("kai", []), key=lambda x: x["no"])
    if not kais:
        cards = '<div class="empty">回はまだ登録されていない。<br>'\
                '<code>_ops/kai/NN-&lt;slug&gt;.toml</code> を起こして '\
                '<code>build_kai.py</code> を走らせる。</div>'
    else:
        cards = "".join(
            f'<a class="card" href="{e(kai_dirname(k))}/">'
            f'<div class="no">第{k["no"]:02d}回</div>'
            f'<div class="ttl">{e(k["theme"])}</div>'
            f'<div class="meta">{e(k.get("date",""))}'
            f'{"　·　準備中" if k.get("status") != "done" else ""}</div></a>'
            for k in kais
        )
    body = (
        "<header>"
        f'<div class="term">{e(m["term"])}</div>'
        f'<h1>{e(m["subject"])}</h1>'
        '<p class="lead">授業で使うものと、自分で進めるものをまとめてある。</p>'
        "</header>"
        f'<a class="card hub" href="{e(JOHO1_URL)}">'
        f'<div class="no">{e(m["subject"])}の一覧</div>'
        '<div class="ttl"><span>学習ノート・</span><span>ベストフィット・</span><span>Web資料</span></div>'
        '<div class="meta">章と POINT の順に探せる</div>'
        '<span class="go" aria-hidden="true">→</span></a>'
        f"<h2>回の一覧</h2>{cards}"
        "<h2>いつでも使えるもの</h2>"
        f'<a class="card" href="{e(m["hubs"]["lectures"]["public_url"])}">'
        '<div class="ttl">学習ノート</div><div class="meta">単元ごとの解説スライド</div></a>'
        f'<a class="card" href="{e(m["hubs"]["practices"]["public_url"])}">'
        '<div class="ttl">ベストフィット</div><div class="meta">採点つきの演習</div></a>'
        f'<a class="card" href="{e(m["hubs"]["explainer"]["public_url"])}">'
        '<div class="ttl">解説ツール</div><div class="meta">動かして確かめる</div></a>'
        f'<a class="card" href="{e(m["hubs"]["quiz"]["public_url"])}">'
        '<div class="ttl">スピードテスト</div><div class="meta">速さと正答率で復習する</div></a>'
        f'<footer><a href="{e(JOHO1_URL)}">{e(m["subject"])}へ</a></footer>'
    )
    return page(f'{m["subject"]} {m["term"]}', body, JOHO1_URL, m["subject"], HUB_CSS)


# --------------------------------------------------------------------------- 本体

def build_kai(m: dict, k: dict) -> list[str]:
    warn: list[str] = []
    root = company_root(m)
    p = m["paths"]
    d = HUB / kai_dirname(k)
    art = k.get("artifacts", {})

    for sub in ("01_解説", "02_プリント", "03_速テスト", "04_個人学習", "_teacher"):
        (d / sub).mkdir(parents=True, exist_ok=True)

    public: list[tuple[str, str, str]] = []

    # ① 解説ツール（自作・公開ハブでも配信済み → 追跡してよい）
    exp_url = ""
    name = art.get("explainer")
    if name:
        src = pick(root / p["explainer_dist"] / name,
                   root / "media/webツール/情報" / name)
        if src is None:
            warn.append(f"解説ツール: 正本が無い → {p['explainer_dist']}/{name}")
        else:
            copy_one(src, d / "01_解説", "解説ツール", warn)
            exp_url = m["hubs"]["explainer"]["public_url"] + name
    public.append(("解説ツール", exp_url, "授業の前半で動かす" if exp_url else "未作成"))

    # ③ スピードテスト（リンクのみ。配布リンクは _teacher へ）
    quiz = art.get("quiz") or {}
    quiz_url = ""
    if quiz.get("set_index") is not None:
        quiz_url = f'{m["hubs"]["quiz"]["public_url"]}?s={quiz["set_index"]}'
    public.append(("スピードテスト", quiz_url, "授業の最後に実施する" if quiz_url else "未作成"))

    # ④ 個人学習（相対だと階層を間違えるので公開 URL で持つ）
    lec = art.get("lecture")
    lec_url = ""
    if lec is not None:
        hits = sorted((HUB / p["lectures_articles"]).glob(f"{int(lec):02d}-*"))
        if hits:
            lec_url = f'{m["hubs"]["lectures"]["public_url"]}articles/{hits[0].name}/'
        else:
            warn.append(f"lectures: lec{lec} が未作成（この回のフローで作る）")
    public.append(("学習ノート", lec_url,
                   f"POINT {lec}　{anchor_title(m,'lec',lec)}" if lec else "対応なし"))

    pra = art.get("practice")
    pra_url = ""
    if pra:
        # 思考のステップは番号のあとに slug を持たない（例: 03-thinking-step-4）。名前が一致するものも拾う
        base = HUB / p["practices_articles"]
        hits = sorted(x for x in base.iterdir() if x.is_dir() and (x.name == pra or x.name.startswith(pra + "-")))
        if hits:
            pra_url = f'{m["hubs"]["practices"]["public_url"]}articles/{hits[0].name}/'
        else:
            warn.append(f"practices: {pra} が未作成（この回のフローで作る）")
    public.append(("ベストフィット", pra_url,
                   f"{pra}　{anchor_title(m,'practice',pra)}" if pra else "対応なし"))

    # ② 印刷プリント（解答を含む → 非追跡ディレクトリへ）
    if unit := art.get("print"):
        for suffix in ("問題", "解答"):
            fn = f"{unit}_{suffix}.html"
            src = pick(root / p["print_dist"] / fn, root / p["print_examples"] / fn)
            if src:
                copy_one(src, d / "02_プリント", f"プリント({suffix})", warn)
            else:
                warn.append(f"プリント({suffix}): 正本が無い → {p['print_dist']}/{fn}")

    # ②' B4 配布プリント（/jugyo）。解答解説を含むので 02_プリント/ の中へ置く（非追跡）。
    #     正本は my-company の 資料/配布用_情報Ⅰ_2学期/第NN回_<slug>/。回フォルダと同じ名前にしてある。
    #     作っていない回のほうが多いので、フォルダが無いときは黙って飛ばす。
    jugyo_src = root / p["jugyo_dist"] / kai_dirname(k)
    jugyo_dst = d / "02_プリント" / "B4配布"
    if jugyo_dst.exists():
        shutil.rmtree(jugyo_dst)        # 入れ替え。前の版を残さない
    if jugyo_src.is_dir():
        pdfs = sorted(x for x in jugyo_src.iterdir()
                      if x.is_file() and x.name.endswith(("_B5.pdf", "_B4面付け.pdf")))
        if pdfs:
            jugyo_dst.mkdir(parents=True, exist_ok=True)
            for x in pdfs:
                shutil.copy2(x, jugyo_dst / x.name)
            # 印刷のしかたと変更点（A／B／C 群）。当日そばに無いと B4 両面・短辺とじを間違える
            if (readme := jugyo_src / "README.md").exists():
                shutil.copy2(readme, jugyo_dst / "README.md")
            print(f"[写した] {kai_dirname(k)}/02_プリント/B4配布/ ← PDF {len(pdfs)} 本")
        else:
            warn.append(f"B4 配布プリント: {p['jugyo_dist']}/{kai_dirname(k)}/ に "
                        "*_B5.pdf / *_B4面付け.pdf が無い（/jugyo の build.sh を通す）")

    # 進行台本（設計の正本は _ops/kai/。ここへは複製を置く）
    src_md = KAI_SRC / f"{k['no']:02d}-{k['slug']}.md"
    if src_md.exists():
        shutil.copy2(src_md, d / "_teacher" / "進行台本.md")
    else:
        warn.append(f"進行台本が無い → _ops/kai/{k['no']:02d}-{k['slug']}.md"
                    "（_templates/kai.template.md から起こす）")

    # 配布リンク（クラス別・非追跡）
    if quiz_url:
        lines = [f"# 第{k['no']}回 配布リンク（クラス内限定）", ""]
        for cls in m["hubs"]["quiz"].get("classes", []):
            lines.append(f"- {cls}: {quiz_url}&g={cls}")
        lines += ["", f"- 先生用コンソール: {m['hubs']['quiz']['teacher_url']}",
                  "", "> このファイルは .gitignore で外してある（公開しない）。"]
        (d / "_teacher" / "配布リンク.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 案内文（追跡してよい）
    (d / "03_速テスト" / "README.md").write_text(
        f"# 第{k['no']}回 スピードテスト\n\n"
        f"- 公開 URL: {quiz_url or '（未作成）'}\n"
        f"- クラス別の配布リンクは `_teacher/配布リンク.md`（非公開）\n",
        encoding="utf-8")
    (d / "04_個人学習" / "README.md").write_text(
        f"# 第{k['no']}回 個人学習\n\n"
        f"- 学習ノート: {lec_url or '（未作成）'}\n"
        f"- ベストフィット: {pra_url or '（未作成）'}\n\n"
        "授業内では使わない。復習と自習に使う。\n",
        encoding="utf-8")

    (d / "index.html").write_text(kai_index_html(m, k, {"public": public}), encoding="utf-8")
    return warn


def main() -> None:
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(0)
    m = load()
    kais = {k["no"]: k for k in m.get("kai", [])}

    if args[0] == "--index":
        targets = []
    elif args[0] == "--all":
        targets = sorted(kais)
    else:
        try:
            n = int(args[0])
        except ValueError:
            die(f"回番号か --all / --index を渡す（受け取った値: {args[0]}）")
        if n not in kais:
            die(f"第{n}回が台帳に無い。_ops/kai/{n:02d}-<slug>.toml を作る"
                "（雛形: _templates/kai.template.toml）")
        targets = [n]

    all_warn: list[str] = []
    for n in targets:
        w = build_kai(m, kais[n])
        print(f"[組んだ] {kai_dirname(kais[n])}")
        all_warn += [f"  第{n}回 {x}" for x in w]

    (HUB / "index.html").write_text(hub_index_html(m), encoding="utf-8")
    print("[組んだ] index.html（回の一覧）")

    if all_warn:
        print("\n[未完]")
        for w in all_warn:
            print(w)
    print(f"\n次: python3 {Path(__file__).parent.name}/check_public.py")


if __name__ == "__main__":
    main()
