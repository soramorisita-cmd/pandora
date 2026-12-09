# PANDORA Reps — 作業ルール

日本語のレプリカファッション アフィリエイトカタログ。
商品 21,284件、生成ページ 19,352枚の静的サイト。
本番 https://pandora-doj.pages.dev/ ／ Cloudflare Pages（main への push で自動デプロイ）

**詳しい構造・経緯は [BUILD.md](BUILD.md) に書いてある。作業前に読む。**

## 必ず守ること

### 1. コミット前に検査を走らせる

```
python check_site.py           # 98項目。中で node test_ui.js（197項目）も呼ぶ
python check_site.py --live    # 102項目。push とデプロイのあとに、本番の配信も見る
```

`--live` は push の後。push 前の検査は外に出ない（落ちた理由が自分の変更なのか
まだデプロイされていないのか、区別できなくなるため）。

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
| 購入リンク（全ページ・`data/cat/*.json`・`product-lookup.json`） | `oopbuy.py` → `build_static.py` |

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

**レイアウトと寸法は uufinds の実測値。配色は明度だけ実測値で、色相は紫。** 根拠は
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
- **寸法とレイアウトは uufinds、色は PANDORA。** 灰まで含めて、明度は実測値、
  色相は紫。アクセントは **#4f39d9**（暗側 #8b78ff）、地は **#f6f6f8**（暗 #16161d）。
  2026-12-08 に一度 アクセントを青 #1260ff・灰を無彩色にしたが、どちらも
  利用者の指示で紫にした。**青と無彩色の灰を書き戻さないこと**（検査項目8 が落ちる）
- 灰は**色相 240°・彩度 12%・明度は実測値のまま**で作る。248.25°（アクセントの
  色相）は使えない。明るい灰は 8bit に丸めた時点で色相が飛ぶ。240° なら R==G に
  なるのでずれない。計算は `scratchpad/work/tint.py`、由来は `fluid_css.py` の注
- カード面（明）とヘッダだけは白のまま。**紫がかった地の上に白いカードが浮く**
- `#8b78ff` / カード面(暗) `#21212a` のコントラストは **4.73** で最小。
  カード面を明るくすると AA を割る。逃げるなら紫を #9385ff にして 5.09
- **絞り込み（カテゴリ・ブランド・仕入先）は重ねられる。片方を選び直したとき
  もう片方を `clear()` しない**（2026-12-09 の利用者の指摘。chips のクリックが
  `selBrands`/`selSellers` を、ブランドの変更が `selSellers` を消していた）。
  選択肢の件数は `facetPool('<自分の次元>')` で「自分以外」を掛けた残りから
  数える。そうしておけば、1件以上と書いてあるものを選んだ先が0件にならない。
  0件のカテゴリは `disabled` にして押させない（選択中のものは除く）。
  検査項目15(c)(c2) と `test_ui.js` の「絞り込みが重なるか」が見ている
- **価格（`#p1`/`#p2`）と QC写真の枚数（`#qc`）の絞り込みは消した**（2026-12-08、
  利用者の指示）。戻すときは markup・`getFiltered`・`pinFirst`・`resetFilters`・
  変更の束ね・`CONTROLS`・`CASES`/`BASELINE` の8箇所を揃えて戻す。
  **部品を消して JS を直し忘れると一覧が丸ごと白くなる**（`null.value`）。
  検査項目3 が `catalog-ui.js` の `getElementById` と markup を突き合わせている
- **スマホで購入ボタンと QCボタンを縦に積まない。** `.card-actions` に
  `flex-direction:column` を書き戻さないこと（検査項目15 が落ちる）。QCボタンが5文字だった
  頃の名残で、虫眼鏡+「QC」の今の形（約49px）なら 390px の2列でも横に並ぶ
- **スマホで `.browse`（絞り込み）を貼り付けない**（検査項目15 が落ちる）。
  uufinds のスマホ版で貼り付くのはヘッダー（固定70px）と「1行・高さ40px・
  横スクロール」のタブだけ。PANDORA の絞り込みは 390px 幅で4〜5行に折り返すので、
  貼り付けると画面の3分の1を占める（2026-12-08 の利用者の苦情）。PC は貼り付く
- **スマホのヘッダー高 70px は `index.html` と `build_static.py` の両方にある。**
  片方だけ変えると `.cat-bar` が nav の下に潜る。検査項目15 が突き合わせている
- 既知の副作用: **768〜1236px で題名の2行が切れる。** 字だけ 14px で下限が効き、
  行送りと枠高には下限が無いため。uufinds 自身も同じ挙動。直すなら
  `card_css()` の `.card-title` の `line-height` と `height` にも `max()` を足す

## 購入リンク（2026-12-08 に Kakobuy から Oopbuy へ総入れ替え）

- **正本は `oopbuy.py`（Python）と `oopbuy-link.js`（ブラウザ）の2つだけ。**
  招待コード `LAWWFQBZ7` とクエリ文字列を他の場所に書かない。
  検査項目16(a) が両方を読んで突き合わせる。片方だけ直すと
  **報酬が付かないのに画面は正常に見える**
- 形は
  `https://oopbuy.com/product/<WEIDIAN|TAOBAO|1688>/<商品ID>?&inviteCode=…&goodsInviteCode=…&sourceChannel=41&idp=1`。
  `?` の直後の `&` は見本どおり。**整えない**
- `goodsInviteCode` を落とさないこと。これが無いとクリックが
  「リンク報酬の共有」として記録されない（Oopbuy の商品ページの実測）
- Kakobuy のように `?url=` で包む入口は Oopbuy に**無い**。商品IDが必要。
  **読めないものを推測で埋めない。** 元の商品URLに落とす（34件）
- `/foundry/OFFICIAL/<ID>` は Oopbuy 自社在庫の形。PANDORA の商品には使えない
- **`products.json` の `kakobuy` 項目を消さないこと。** これは購入リンクではなく
  「価格を読みに行くページ」。消すと毎日の価格更新が静かに止まる（検査項目16(g)）
- `data/cat/*.json` の **`c`（仕入先1文字）を落とさないこと。**
  落とすと仕入先の絞り込みが黙って全件0になる（検査項目16(e)）。
  Oopbuy のリンクには元URLが入っていないので、ビルド時に畳むしかない
- `shopify_export.py` の `get_item_id()` は `oopbuy.source_of` に**統合しない**。
  `make_handle()` が使っていて、ハンドルが変わると Shopify で商品が重複する
- 短縮リンク `k.youshop10.com` は `shortlinks.json`（`resolve_shortlinks.py` が作る）。
  `products.json` の `purchase` は書き換えない — 再スクレイプで黙って失われる
- `toOopbuyLink` などを使うページは `<script src="/oopbuy-link.js">` を読むこと
  （検査項目16(c)）
- **購入ボタンが「Oopbuy」と名乗るのは行き先が Oopbuy のときだけ**。そうでない78件は
  `購入` のまま（`btn-buy` に `oop` を付けない）。付けると行き先を偽ることになる。
  マーク `/oopbuy-mark.png` は Oopbuy 公式ロゴから切り出した**他社の商標**。
  カードを組む3箇所すべてで出し分けること（検査項目15(e2)）
- **そのページは `oopbuyLoadShortlinks()` も必ず呼ぶこと**（`test_ui.js` が全ページを見ている）。
  短縮リンクには商品IDが無い。表が無いとブラウザは Oopbuy を組めず、479 件が
  出品者の店（`k.youshop10.com`）へ直行する。代行業者を通らないので買えず報酬も付かない。
  **カードを組む前に `await` すること。** `data/cat/*.json` は `oopbuy` 済みなので
  この穴は `products.json` をそのまま読む経路（トップページ・`?new=`・`admin`）だけに出る
- **ページが読む JS は必ず git に入れる**（検査項目17）。Cloudflare Pages は無いファイルに
  404 ではなく 200 とトップページの HTML を返すので、上がり損ねると購入ボタンが黙って
  全部死ぬ。デプロイ後は `python check_site.py --live` で本番の配信そのものを見る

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
- `check_site.py` の要約（`すべて通った` を出すところ）は**必ずファイルの最後**。
  途中に置くと、それより下の検査の NG が報告されず終了コードも 0 になる。
  項目16 を追記したとき実際にそうなった
- デプロイのファイル数は 19,478 / 20,000（無料枠の上限）
