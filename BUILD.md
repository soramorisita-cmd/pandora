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
