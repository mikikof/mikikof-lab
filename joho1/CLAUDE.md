# joho1 — 情報Ⅰの一覧（学習ノート・ベストフィット・Web資料）

公開 URL は https://mikikof.github.io/mikikof-lab/joho1/ 。
lectures（学習ノート）・practices（ベストフィット）・`情報Ⅰ_2学期/web資料/`（2学期に作った解説web）に公開済みの頁を、
章と POINT の順に 1 枚へ並べる頁。教材の実体は持たない。スマホで開く前提で作ってある。

## 正本と組み方

- **正本は `_ops/hub.toml`**（章・POINT の題・教材の行・ほかの道具）。確かめた方法の要約はコメントに書いてある。
- **`index.html` は生成物。手で直さない。** 次の 2 本で組んで門を通す（tomllib が要るので python-sci。my-company の 3.13 の Python）。

```bash
python-sci _ops/build_hub.py      # hub.toml → index.html（--date YYYY-MM-DD で更新日）
python-sci _ops/check_hub.py      # 出荷の門。exit 0 でなければ出さない
```

- build は lectures/articles・practices/articles・web資料 の各フォルダを実際に見て、hub.toml に 1 回ずつ載っていなければ止まる。
  載っているのに実物が無い行でも止まる。必須キー（kind・path・title など）が欠けた行は、組む前に「items[N]: path が無い」の形で止まる。
  頁の題と hub.toml の題が食い違えば警告する。
- 2学期の授業の回は `情報Ⅰ_2学期/_ops/kai/*.toml` をそのまま読む（ここに写さない）。
- 門（check_hub）は 相対リンクの実在・教材の数・授業の回の数（台帳 `kai/*.toml` と回の頁へのリンク）・外部の読み込み 0・lang/viewport/title・禁止語・120KB 以下・ファイル名・JS の構文 を数える。
  門を直したら、写しを壊して鳴ることを確かめてから使う（`--file 写し.html`・`--kai-dir 写しの台帳`。build は `--toml 写し --out 写し`）。
- 種類の切り替えとリードの並びは「学習ノート・ベストフィット・Web資料」。同じ POINT の中のカードは 学習ノート → Web資料 → ベストフィット の順（build の `SEG_ORDER` と `KIND_ORDER`）。
- 検索は教材のほか、授業の回とほかの道具のカードも当てる。17-18 の下の旧い版は 1 行ずつ当て、結果の数は見えているリンクの数と同じにする。
- 原本のファイル名・誌面の見出し・対応の根拠は公開リポに書かない。細目は my-company の `education/high-school/資料/joho1_hub/出典.md`（private）に置く。

## 新しい教材を出したら

学習ノート・ベストフィット・Web資料のどれでも、**hub.toml の `[[items]]` に 1 行足して組み直す。**
章・POINT（`points`）・題・一行の説明を書く。ベストフィットは `label`（「3章 09」）、Web資料は `rank`（上の棚の並び。1 が最新）を付ける。
同じ POINT を新しくまとめ直した Web資料を出したら、旧い版は `parent` と `sub_label` で新しい版の下に小さく置く（17・18 → 17-18 の例）。
説明は 360px 幅のカードで 2 行に収まる長さにする（build が超えたら警告する）。

## 単語帳の入口（`[tango]`）

hub.toml の `[tango]` は、上の「続きから」の下の入口と「ほかの道具」の先頭の 1 行を組む。

- `build_hub.py` が `flashcards/_ops/terms.json`（単語帳の語の正本）を読み、語の数と POINT の範囲（全部の語の `points` の最小と最大）を数えて「POINT 1〜31・361 語」のように出す。hub.toml に数を書かない。
- `flashcards/index.html` か terms.json が無い・読めない・語が 0 のときは、組む前に止まる。
- 単語帳で語を足した・消したときは、この一覧も組み直す（`python-sci _ops/build_hub.py` → `check_hub.py`）。語の中身だけを直したときは数が変わらないので組み直さなくてよい。
- 単語帳そのものの決まりは `flashcards/CLAUDE.md`。

## 戻る導線（各教材 → この頁）

各教材から `../../../joho1/` へ戻るリンクを、印で囲んだ塊として足してある。教材の中身には触れない。

- 学習ノート・ベストフィット: `_ops/inject_backlinks.py`（印 `joho1-hub`）。新しい頁を足したら流し直し、`--check` を通す。
- Web資料: 正本 `education/high-school/情報Ⅰ_web資料/_build/<NN>-web/src/parts.js` の印 `@@joho1-hub` の塊。組み直して公開の写しへ cp する。

## 公開安全と文章

- mikikof-lab は PUBLIC。解答・原本（学習ノート／ベストフィットの PDF・docx・誌面の画像）を持ち込まない。
  このフォルダのファイル名は ASCII にし、「学習ノート」「ベストフィット」「_source」を入れない（`check_public.py` §2 がファイル名で鳴る）。
- push の前に `情報Ⅰ_2学期/_ops/check_public.py` も通す。
- 画面の文章はルートの `CLAUDE.md`「文章トーン」に従う（です・ます体で短く）。学校名・学年・クラス・人の名前を出さない。
  「ほかの道具」のリンク先のうち、別のリポのもの（解説ツール・スピードテスト・フローチャート 第1〜4回・プログラミング実験室）は `url` に https の道、このリポの中のもの（Turtle Lab・サブネットマスク特講）はリポの根からの道を書く。プログラミング実験室とフローチャートは、中に解答 PDF へのリンクがある（載せることは本人が決めた）。
- 見た目: 地は白、種類ごとのくすみパステルの平塗り（学習ノート＝青灰、Web資料＝桃茶、ベストフィット＝緑灰）。
  グラデーション・発光・強い影・Web フォントは使わない。本文 15px 以上・札 12px 以上・押せる所 44px 以上。
