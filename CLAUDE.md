# PANDORA Reps — 作業ルール

日本語のレプリカファッション アフィリエイトカタログ。
商品 21,284件、生成ページ 19,352枚の静的サイト。
本番 https://pandora-doj.pages.dev/ ／ Cloudflare Pages（main への push で自動デプロイ）

**詳しい構造・経緯は [BUILD.md](BUILD.md) に書いてある。作業前に読む。**

## 必ず守ること

### 1. コミット前に検査を走らせる

```
python check_site.py     # 76項目。中で node test_ui.js（158項目）も呼ぶ
```

落ちたら直すまでコミットしない。同じ正規表現が3ファイルに写してあって
一部だけ直した結果、2,245件の商品名から日本語が静かに消えた事故があって
作られたもの。各項目は、わざと壊して落ちることを確認してある。

### 2. 生成物には生成する側がある

手で直すと**次のビルドで黙って消える**。実際に一度やって、
「直した」と報告したまま本番に出ていなかった。

| 生成物 | 生成するところ |
|---|---|
| `_headers` | `build_static.py` の `build_headers()` |
| `index.html` の件数 | `patch_counts()` / `patch_index()` |
| `products/` `category/` `brand/` `luxury/` `popular/` | `build_static.py` |
| `catalog.html` / `index.html` / `search.html` の配色とカードCSS | `sync_shared_css()` |

CSS やテンプレートを触ったら `python build_static.py` で再生成する。

### 3. push は利用者に渡す

私が判断して打つ `git push` は分類器に拒否される。
`git checkout -- <file>` も同じ。
コミットまで済ませ、`cd /d/pandora-main && git push` を提示して終わる。
**push されるまで本番は変わらない。**

検査をわざと壊して確かめるときは、先に `cp` でバックアップを取る。

## 商品データの性質

```
21,284件 = yupoo 19,264件（もとから追加）+ uufinds 2,020件（後から合流）
重複なし。どちらでもない商品もなし。
qc_photos は uufinds の 2,020件にしか無い。
```

- **既定の表示は「品質優先」= yupoo のみ、ランダム順。**
  ランダムは読み込み時に決める `_r` を使う。`applyFilters` ごとに
  `shuffle()` すると絞り込みを変えるだけで並びが飛ぶ。
- chips やセレクトの件数は `modePool()` から出す。`ALL` を直接使うと
  出せない件数を表示してしまう。
- `?new=1` はモードの絞り込みを飛ばす。末尾の新着は全部 uufinds 側なので
  絞ると必ず0件になる。
- 116ブランドのうち20ブランドは yupoo 商品を持たない（Jordan / Yeezy /
  Rolex など）。空のときはコスパへ誘導する。
- **トップの「新着商品」セクションは 2026-12-08 に畳んだ。** 出していた12件は
  一覧の先頭へ移した（`index.html` の `pinnedFirst` ＋ `catalog-ui.js` の
  `pinFirst`）。モードの絞り込みより**後ろ**で足す。新着は全部 uufinds 側なので、
  絞りに任せると品質優先で消える。
  **`ALL` の並び順に頼らないこと**（`buildPageOrder` で並べ替えた後の配列）。
  `_i` の降順で取る。やらかすと無関係な商品が「新着」として先頭に出る。
  絞っている間と並びを明示した間は固定しない。`test_ui.js` の「先頭固定」が18項目で見張る。

## 価格（2026-12-08 に判明したこと）

**日次ワークフローは名前に反して価格を更新していない。**
`fetch_prices.py` / `fetch_kb_prices.py` は `price_cny is None` の商品しか見ない
**backfill 専用**で、既存価格を再取得するコードはリポジトリに無い。
`daily_price_update.yml` は実際に停止している（`disabled_inactivity`）が、
**再有効化しても取得に失敗し続ける436件を毎日試すだけ。** 詳細は BUILD.md。

- サイトの価格はレート **23.32** で作られている。実レートは **24.09**（2026-12-08）。
  再計算すると全19,364件が変わり **+2.77%**。**値上げの判断なので独断でやらない**
- レート取得は `fx_rate.py` に一本化。**取れなければ中止する。**
  既定値へ落とす実装を書き戻さないこと（検査項目14 が落ちる）。
  レートを渡したいときは `--rate 24.09`
- **3つ目のレート源**: `uufinds/normalize.py` の `RATE = 23.32` は手動更新。
  変えると次の `merge_uufinds.py` で uufinds 商品の価格が動く
- 価格を書くコードは `price_updated`（UTCの日付）も入れる。既存価格には無い

## レイアウト（2026-12-08 に uufinds を実測して差し替えた）

**レイアウト・配色・寸法は uufinds の実測値。** 根拠は
`C:\Users\soram\Downloads\_uufinds_レイアウト実測_2026-12-08.md`。
それまで似せていたのは uufinds ではなく自作テンプレートだった（§31.1）。

- **正本は `fluid_css.py` の1箇所**（配色 `TOKENS_CSS` / 拡縮 `UI_UNIT_CSS` /
  変換 `fluidize`）。手書き3ページへは `build_static.py` の `sync_shared_css()` が
  マーカーの間に書き込む。**マーカーの中を手で書かない**（検査項目15c が落ちる）
- **CSS に素の px を書かない。** `write_html()` が `fluidize_html()` を通す。
  例外は `border`/`outline` の太さ・`999px`・`@media` の条件式だけ
- 比例拡縮は `unit(w) = w<768 ? clamp(.82,w/390,1.15) : min(1,w/1920)`。
  uufinds は JS でやっているが、こちらは CSS だけで同値を出している
- **`.card` `.btn-buy` `.btn-qc` のクラス名を変えない。**
  `click-tracker.js` が見ているので、変えるとクリック計測が黙って止まる
- **寸法とレイアウトは uufinds、ブランド色は PANDORA。**
  地・面・罫線・本文は uufinds の実測値（白 #ffffff / 暗 #191a1a / 本文 #333333）、
  アクセントは紫 **#4f39d9**（暗側 #8b78ff）。2026-12-08 に一度 青 #1260ff に
  したが利用者の指示で戻した。**青を書き戻さないこと**（検査項目8 が落ちる）
- `#8b78ff` / カード面(暗) `#252626` のコントラストは **4.50** でぎりぎり。
  カード面を明るくすると AA を割る。逃げるなら紫を #9385ff にして 5.09
- 既知の副作用: **768〜1236px で題名の2行が切れる。** 字だけ 14px で下限が効き、
  行送りと枠高には下限が無いため。uufinds 自身も同じ挙動。直すなら
  `card_css()` の `.card-title` の `line-height` と `height` にも `max()` を足す

## 触ってはいけないもの

- `D:\pandora` — 16コミット古い別の複製。こちらの `D:\pandora-main` を使う
- `D:\pandora\kakobuy_auth.json` — 認証情報。読まない、コミットに入れない
- `search.html` / `tools.html` の `.tag*` — 同じクラス名だがページごとに
  CSS を持っている。横断で消すと壊れる
- モデル別の「帯」（`.model-band-*`）— 2026-12-07 に削除した。戻さない。
  検査項目4 が落ちる

## その他

- `/catalog-ui.js` は `defer` を付けず、インライン `<script>` より先に読む
- トップレベルの `const` / `let` は共有される。両方で同じ名前を宣言すると
  SyntaxError
- `<head>` に `<script>` を足すと「最初の script を取る」実装が全部壊れる。
  `function init(` を持つ方だと明示して探す
- デプロイのファイル数は 19,474 / 20,000（無料枠の上限）
