# ビルドとデプロイ

> **現在の状態（2026-12-06）**
>
> Pages のビルドコマンドが未設定だったため、生成物をリポジトリにコミットしている。
> ビルドコマンド無しで push すると Pages はリポジトリをそのまま配信するので、
> 生成物が無いと `/products/*` `/brand/*` `/category/*` `/sitemap.xml`
> `/data/cat/*.json` `/product-lookup.json` がすべて 404 になる（実際に一度起きた）。
>
> 下記の設定を入れれば「Pages 側でビルド」構成に移行できる。手順は `.gitignore` の冒頭にある。

## 構成

```
products.json  ──[build_static.py]──>  商品ページ 19,238
  (リポジトリ)                          カテゴリ 19 / ブランド 116
                                        sitemap.xml / data/cat/*.json
                                        （リポジトリには入れない）
```

生成物は **Cloudflare Pages 側のビルドで作る**。リポジトリに入れない。

理由: 生成物は 19,400ファイル / 174MB あり、コミットすると毎ビルドそれが
Git履歴に積まれる。実際これを続けた結果 .git が 2GB になった。
ソースは 90ファイル / 30MB しかない。

## Cloudflare Pages の設定

Workers & Pages → pandora → Settings → Build

| 項目 | 値 |
|---|---|
| Framework preset | None |
| Build command | `python build_static.py` |
| Build output directory | `/` |
| Root directory | `/` |

環境変数（Settings → Environment variables、Production と Preview の両方）:

| 変数 | 値 | 理由 |
|---|---|---|
| `SKIP_DEPENDENCY_INSTALL` | `1` | `requirements.txt` の requests / playwright は
スクレイパー用で、ビルドには不要。自動インストールを止めて高速化・失敗回避 |

`build_static.py` は**標準ライブラリのみ**で動く（`json, re, sys, io, os, argparse,
time, pathlib, urllib.parse, subprocess, collections`）。Pages のビルド環境には
Python 3.13.3 が標準で入っているので、追加インストールは一切不要。

### ⚠ 設定の順序

**必ず先に上記の設定を入れてから push する。**

ビルドコマンド未設定のまま push すると、Pages はリポジトリをそのまま配信する。
生成物はリポジトリに無いので、商品ページ・カテゴリ・ブランド・sitemap が
すべて 404 になる（トップとカタログは products.json をJSで読むので動く）。

ビルドコマンドは先に設定しても次のデプロイまで何も起きないため、
先に入れておくのが安全。失敗しても Pages は直前のデプロイを配信し続け、
ダッシュボードから即ロールバックできる。

## ローカルでの確認

```bash
python build_static.py                      # 全部生成（約3分）
python build_static.py --product-page-limit 200   # 商品ページを200件だけ（高速）
python -m http.server 8000                  # http://localhost:8000
```

**商品ページのURLは拡張子なし**（`/products/199754476`）。Cloudflare Pages が
`products/199754476.html` から拡張子を除いて配信し、`.html` 付きのURLは 308 で
拡張子なしにリダイレクトする。canonical と sitemap もこれに合わせている。

`python -m http.server` は拡張子を除いてくれないので、ローカルでは
カード経由の商品リンクが404になる。商品ページを見るときは
`http://localhost:8000/products/199754476.html` と直接開く。
カテゴリ・ブランド・トップの表示確認には影響しない。

生成物は .gitignore 済みなので、ローカルでいくら作っても `git status` は汚れない。

## 商品データの更新

```bash
python -I merge_uufinds.py --dry-run   # 件数だけ確認
python -I merge_uufinds.py             # products.json に反映
python build_static.py                 # 確認用（Pagesが本番で作り直す）
git add products.json && git commit && git push
```

`merge_uufinds.py` は `source == "uufinds"` の商品を入れ替えるので、何度実行してもよい。
入力は `uufinds/uufinds_popular.json`（9MB、.gitignore 済み）。
再取得は `python uufinds/harvest.py`。

## ファイル数の上限

Cloudflare Pages 無料プランは **1サイト 20,000ファイル**。現在 19,488（残り 512）。

`build_static.py` は毎回この数を表示する。足りなくなったら:

- `--product-page-limit` を下げる（既定 19800）
- 有料プラン（上限 100,000）にする

ページ化する商品は、Yupoo商品 → ブランド判明分 → QC写真の多い順で選ばれる。
ページ化されなかった商品もカタログ側（products.json / data/cat）には出る。

## 注意

- `products.json` は 23.2MB。**1ファイルの上限 25MiB** に対して余裕 1.8MiB しかない。
  超えるとデプロイが失敗する。`data/cat/*.json` への分割は既に実装済み。
- ドラッグ&ドロップでのデプロイは **1,000ファイル上限**なので使えない。git 経由のみ。
- 公開リポジトリは **60日間活動がないと GitHub Actions のスケジュール実行が自動停止**する。
  `daily_price_update.yml`（毎日 02:00 JST）は停止している可能性が高い。
  Actions タブから手動で再有効化する。

## 検査

ビルドしたらコミット前にこれを走らせる。

```
python check_site.py
```

35項目。壊れていたら終了コード1。中で `node test_ui.js` も呼ぶ
（node が無ければその項目だけ飛ばす）。

検査する内容:

| | 何を見るか | なぜ |
|---|---|---|
| 1 | 題名から漢字の並びを消す操作が残っていないか | 下記 |
| 2 | `clean_title` が「財布」「腕時計」を保つか | 同 |
| 3 | 絞り込みUIの部品11個が両ページに揃っているか | 片方だけ直す事故を防ぐ |
| 4 | 旧レイアウト（サイドバー等）が markup に残っていないか | |
| 5 | 定義のない関数を呼んでいないか | 関数を消したときの参照切れ |
| 6 | nav の高さと sticky の位置が合っているか | ずれると絞り込みバーが nav に潜る |
| 7 | 内部リンクに `.html` が残っていないか | Pages が 308 する無駄な往復 |
| 8 | 旧配色・webフォントが残っていないか | 商品ページ200件を無作為に見る |
| 9 | データと生成物の整合（件数・日本語率・`data/cat/`・ファイル数） | |
| 10 | 3つの JS が構文エラーでないか | |
| 11 | **両ページが同じ絞り込み結果を返し、既知の件数と一致するか** | 下記 |

項目5bは `/catalog-ui.js` と同じ名前をページ側で再定義していないかを見る。
再定義するとそのページだけ挙動が変わり、1箇所にまとめた意味が無くなる。

### なぜ 1・2・11 があるか

2026-12-06、題名から日本語が消えるという不具合を出した。

```
データ  Louis Vuitton 財布 M13901-1
表示    Louis Vuitton M13901-1      ← 財布 が消える
検索    「財布」→ 0 件               ← 1,766件あるのに
```

原因は「2文字以上の漢字の並びを消す」という同じ規則が
`build_static.py` / `catalog.html` / `index.html` の**3箇所に写してあり、
1箇所だけ直した**こと。しかも正規表現の書き方が微妙に違っていたので
一括置換も grep も片方しか当たらなかった。
消えていたのは31種・延べ2,245件（財布1,766 / 刺繍66 / 腕時計63 / 帽子57 …）。

重複は 2026-12-07 に **`/catalog-ui.js` へ切り出して解消した**。

```
                      切り出し前   切り出し後
index.html の JS          298行       53行
catalog.html の JS        344行       88行
catalog-ui.js（共有）         —       301行
合計                      642行      442行
```

| ファイル | 中身 |
|---|---|
| `catalog-ui.js` | 共有27関数（整形・並び・カード・絞り込み・配線） |
| `index.html` | `renderNewArrivals` `onHeroInput` `doHeroSearch` `resetPageExtras` `init` |
| `catalog.html` | `fetchCat` `ensureFullData` `onCatalogSearchInput` `doCatalogSearch` `resetPageExtras` `init` |

`resetPageExtras()` は任意のフック。共有の `resetFilters()` が
あれば呼ぶ仕組みで、ページごとの後片付け（ヒーロー検索欄を消す、
URLを `/catalog` に戻す）をそこに置く。

読み込み順は **defer を付けない**こと。インライン `<script>` は
defer されないので、共有側に defer を付けると後から実行されて壊れる。

```html
<script src="/catalog-ui.js"></script>
<script> ... init() ... </script>
```

それでも init と resetPageExtras はページごとに別なので、
項目11（両ページに同じ条件を与えて件数を比べる）と
項目5b（共有関数の再定義を禁じる）は残してある。

### 切り出しのときに見つかった食い違い3件

件数は同じだったので項目11では落ちなかったもの。良い方を採った。

| 関数 | 食い違い | 採った方 |
|---|---|---|
| `isShopLink` | catalog 側は URL 形式を2つしか見ていなかった | index 側（広い） |
| `getFiltered` | catalog だけ「価格ありを前に寄せる」追加ソートを持つ | 両方に適用。`ensureFullData` が既に同じ並びを作っていたので実質変化なし |
| `buildChips` | catalog は0件カテゴリに「 0」と出す | index 側（出さない） |

### 検査自体が効いているかの確認

わざと壊して落ちることを確認してある。
`cleanTitle` に漢字除去を1行入れると項目1が
`index.html に漢字を消す操作が 1 件` で落ちる。


## 並べ方のモード（品質優先 / コスパ）

絞り込みバーの左端にある3つのボタン。`catalog-ui.js` の `MODES` と
`setMode()` が実装。トップと `/catalog` の両方に出る。

| モード | 並べ方 | 定義 |
|---|---|---|
| 標準 | 価格が分かるものを前に、同じブランドが続かないよう混ぜる | `buildPageOrder()` |
| 品質優先 | QC写真の枚数が多い順（同数なら価格が高い順） | `qc_photos` の降順 |
| コスパ | QC写真1枚あたりの価格が安い順 | `qc_photos / price_jpy` の降順 |

### なぜ QC写真の枚数を品質の目安にするのか

QC写真は**代行業者が実際に発注して検品したとき**に生まれる。
つまり枚数が多い＝それだけ注文が入り、現物が確認された商品。
このデータで手に入る唯一の品質の手がかりがこれ。

実データでの上位（2026-12-07）:

```
品質優先   QC 39,301枚  2,991円  Dior B30 スニーカー
          QC 29,487枚  1,380円  Fear of God スウェット
          QC 21,276枚    575円  Stussy パーカー

コスパ     37.00枚/円  QC 21,276枚    575円  Stussy パーカー
          32.82枚/円  QC 21,172枚    645円  Casablanca
          29.59枚/円  QC  6,776枚    229円  Van Cleef ブレスレット
```

### 絞り込みではなく並べ替えである理由

**枚数が分かるのは 2,020件（全体の 9.5%）しかない。**
絞り込みにすると 21,284件が 2,020件に落ちて、残りが消えてしまう。
そのため並べ替えにだけ使い、枚数が分からない商品は**後ろに回すだけ**。

どのモードでも件数は 21,284件のまま。`test_ui.js` がこれを見張る。
枚数で絞りたいときは「QC写真」の欄（1/10/50/100/1,000枚以上）を使う。

### 「並び」との関係

同時に効いていると何順なのか分からなくなるので、**片方を触ったら
もう片方を解除する**。

- モードのボタンを押す → 「並び」を標準に戻す
- 「並び」を変える → モードを標準に戻す
- 条件をリセット → どちらも標準に戻る

### その他

- 選んだモードは `localStorage` の `pdra_mode` に残る。
  知らない値が入っていたら標準に落とす
- 標準のときは説明文を出さない（既定の挙動の説明は邪魔なだけ）
- コスパは定義上どうしても絶対価格の安いもの（138円のタオルなど）が
  上に来る。「実績あたりの安さ」という定義をそのまま出しているので、
  高いものから見たいときは価格の下限を入れて使う
