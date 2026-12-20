# -*- coding: utf-8 -*-
"""
build_static.py — PR1 SSG ビルドスクリプト

生成物:
  products/{album_id}.html     個別商品ページ（全件）
                               ※URLは /products/{album_id}（Pagesが拡張子を除く）
  category/{type}/index.html   カテゴリ別ランディングページ
  brand/{slug}/index.html      ブランド別ランディングページ
  data/cat/{type_slug}.json    カテゴリ別分割JSON（PR10 lazy load用）
  data/cats_meta.json          カテゴリ一覧メタ（件数のみ）
  sitemap.xml                  全URL列挙
  robots.txt                   クローラー指示
  _headers                     Cloudflare Cache-Control
  index.html                   トップ12商品を静的埋め込み済みに更新

使い方:
  python build_static.py
  python build_static.py --domain https://example.com  # 独自ドメイン指定
"""

import json, re, sys, io, os, argparse, time, hashlib
from pathlib import Path
from urllib.parse import urlparse, quote

# 配色・比例拡縮・px→unit 変換は 1 箇所（fluid_css.py）に持つ。
# catalog.html / index.html も同じものを使う。写してはいけない（§32.3）。
from fluid_css import UI_UNIT_CSS, TOKENS_CSS, fluidize, fluidize_html

# 購入リンクも 1 箇所（oopbuy.py）に持つ。2026-12-08 に Kakobuy から
# Oopbuy へ総入れ替えした。招待コードとクエリ文字列の出どころはそこだけ。
import oopbuy
from oopbuy import OOPBUY_HOME

# スクリプトとして走るときだけ stdout を差し替える。
# import されたときにやると、呼んだ側のラッパーが参照を失って回収され、
# その __del__ が実体の stdout を閉じる（check_site.py から import して実際に落ちた）。
if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT   = Path(__file__).parent
DOMAIN = "https://pandora-doj.pages.dev"

# ── CSS（全ページ共通） ──────────────────────────────────────────────
# 寸法は uufinds の実測値。配色と比例拡縮は fluid_css.py が持つ。
# ここは「素の px」で書き、最後に fluidize() を通して
# calc(N * var(--ui-unit,1px)) に変換する。手で unit 形式を書かないこと。
#
# ヘッダーの構造だけは uufinds と違う（§32.1 で記録済みの意図的な差）。
# uufinds は SPA で 2段バンド（高さ100px）、PANDORA は多ページ構成なので
# ナビ1段。1段の実測値は uufinds のモバイルヘッダー 66px を採る。
# 全ページ共通の土台。手書き3ページにも同期させるため、カード/帯とは別に持つ。
# （_SHARED_CSS_RAW は生成ページと /product.css にしか入らない。手書きページへ
#   届くのは HANDWRITTEN のマーカー間、つまり shared_block() が返す物だけ。
#   2026-12-14、focus 規則をここに置いたつもりで届いておらず検査で捕まえた。）
_BASE_CSS_RAW = """
/* 「詳しい条件」。セラー（37業者の屋号）を既定の視界から外す折りたたみ。
   godmall / huskyreps は買い手に意味を持たないが、気に入ったセラーで
   絞る道は残す。#se は DOM に残るので ?seller= も検査も今までどおり動く。 */
.adv{flex:0 0 auto}
/* 読み上げ専用。見える位置に出すと貼り付きヘッダーの高さが変わる。 */
.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0 0 0 0);clip-path:inset(50%);white-space:nowrap;border:0}
.adv>summary{list-style:none;cursor:pointer;font-size:12px;font-weight:700;color:var(--muted2);padding:5px 11px;border:1px solid var(--border2);border-radius:999px;background:var(--s1);white-space:nowrap}
.adv>summary::-webkit-details-marker{display:none}
.adv>summary::after{content:"▾";margin-left:5px}
.adv[open]>summary{color:var(--accent);border-color:var(--accent)}
.adv[open]>summary::after{content:"▴"}
.adv-body{display:flex;flex-wrap:wrap;align-items:center;gap:9px;padding-top:9px}
/* キーボードでの居場所。これが無いと tab で通る209要素が全部無印になる。
   outline 系は fluid_css.NO_SCALE_PROPS なので拡縮されない。 */
a:focus-visible,button:focus-visible,select:focus-visible,input:focus-visible,summary:focus-visible,[tabindex]:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:3px}

/* ── スマホの下タブバー ───────────────────────────────────────────
   2026-12-15 に uufinds のスマホを実機相当（390×844・iPhone の UA・
   touch 有効）で描画して測った値。uufinds は一覧ページで画面に貼り付く
   ものが「上のヘッダー64px」と「下のタブバー50px」の2つだけで、
   絞り込みの類は一切上に置いていない。その形をそのまま採る。

     view.nut-tabbar  position:fixed; height:50px; z-index:888;
                      justify-content:space-around; background:#fff
     .nut-tabbar-item flex:1 1 0; height:50px
       アイコン 20×20 / ラベル font-size:10px / line-height:12px
     中央だけ 44×44・border-radius:50%・background:#0a5ef7・影つき

   PC では出さない（uufinds も PC には無い）。 */
.tabbar{display:none}
.backtop{display:none}
@media(max-width:767.98px){
  /* top:auto と border-bottom:0 を明記するのは、生成ページの
     nav{position:sticky;top:0;border-bottom:1px solid …} が <nav class=tabbar>
     にも当たるから。top と bottom と height が同時に決まると top が勝ち、
     下タブが画面の一番上に出てヘッダーを覆っていた（2026-12-15 に実測で発見。
     catalog.html は nav{} の写しを持たないので、そこだけ正しく見えていた）。 */
  .tabbar{display:flex;position:fixed;left:0;right:0;top:auto;bottom:0;z-index:888;height:50px;align-items:center;justify-content:space-around;background:var(--s1);border-top:1px solid var(--border);border-bottom:0;box-shadow:0 -1px 8px rgba(0,0,0,.05)}
  .tabbar-item{flex:1 1 0;min-width:0;height:50px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;color:var(--muted)}
  .tabbar-item.on{color:var(--accent)}
  .tabbar-ico{width:20px;height:20px;display:block;flex:0 0 auto}
  .tabbar-lb{font-size:10px;line-height:12px;white-space:nowrap}
  /* 中央の丸。uufinds は 44×44 で左右に 15px の余白を取っている。 */
  .tabbar-fab{flex:0 0 auto;width:44px;height:44px;margin:0 15px;display:flex;align-items:center;justify-content:center;border:1px solid var(--accent);border-radius:50%;background:var(--accent);color:var(--on-accent);box-shadow:0 4px 12px rgba(0,0,0,.18);cursor:pointer;font:inherit;padding:0}
  .tabbar-fab svg{width:20px;height:20px;display:block}
  /* 効いている絞り込みの数。シートを閉じていると中が見えないので、
     ここに出さないと「なぜ件数が少ないのか」が画面のどこにも無くなる。 */
  .tabbar-fab{position:relative}
  .tabbar-fab .fab-badge{position:absolute;top:-2px;right:-2px;min-width:16px;height:16px;display:inline-flex;align-items:center;justify-content:center;padding:0 4px;border-radius:999px;border:1px solid var(--accent);background:var(--s1);color:var(--accent);font-size:10px;font-weight:800;line-height:1}
  .tabbar-fab .fab-badge:empty{display:none}
  /* 最後の行がタブバーに隠れないように場所を空ける。
     body は * より詳しいので *{padding:0} に負けない。 */
  body{padding-bottom:50px}
  /* 右下に浮く「先頭へ」。uufinds の .floating-backtop__item は
     44×44・角丸10px・background:rgba(0,0,0,.45)・bottom:100px。 */
  .backtop{display:flex;position:fixed;right:10px;bottom:100px;z-index:887;width:44px;height:44px;align-items:center;justify-content:center;border:0;border-radius:10px;background:rgba(0,0,0,.45);color:#fff;font-size:18px;line-height:1;cursor:pointer;opacity:0;pointer-events:none;transition:opacity .2s;padding:0;font-family:inherit}
  .backtop.on{opacity:1;pointer-events:auto}
}
"""

_SHARED_CSS_RAW = """
.theme-btn{appearance:none;font:inherit;font-size:14px;line-height:1;cursor:pointer;flex:0 0 auto;padding:6px 11px;border-radius:23px;border:1px solid var(--border2);background:var(--s1);color:var(--muted)}.theme-btn:hover{color:var(--accent);border-color:var(--accent)}.theme-btn:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:system-ui,-apple-system,'Segoe UI','Hiragino Sans','Noto Sans JP',sans-serif;font-size:16px;line-height:1.5;background:var(--bg);color:var(--text);min-height:100vh}
a{color:inherit;text-decoration:none}
nav{position:sticky;top:0;z-index:200;background:var(--s1);border-bottom:1px solid var(--border);box-shadow:0 1px 8px rgba(0,0,0,.04)}
.nav-inner{max-width:1430px;margin:0 auto;padding:0 14px;height:66px;display:flex;align-items:center;gap:10px;overflow-x:auto;scrollbar-width:none}
/* 横に送れることを見せる（2026-12-13 の UX 監査）。
   .nav-inner は overflow-x:auto だが scrollbar-width:none でつまみを
   消してあるので、390px のスマホでは 6本中3本（商品検索・ツール・Oopbuy）と
   配色の切り替えボタン、計 282px 分が画面の外に居るのに気づけなかった。
   送れる側だけ端を薄くする。印を付けるのは click-tracker.js。
   覆い（::after）ではなく mask なのは、中のリンクを押せなくしないため。 */
.nav-inner.sc-right{-webkit-mask-image:linear-gradient(to right,#000 calc(100% - 28px),transparent 100%);mask-image:linear-gradient(to right,#000 calc(100% - 28px),transparent 100%)}
.nav-inner.sc-left{-webkit-mask-image:linear-gradient(to right,transparent 0,#000 28px);mask-image:linear-gradient(to right,transparent 0,#000 28px)}
.nav-inner.sc-left.sc-right{-webkit-mask-image:linear-gradient(to right,transparent 0,#000 28px,#000 calc(100% - 28px),transparent 100%);mask-image:linear-gradient(to right,transparent 0,#000 28px,#000 calc(100% - 28px),transparent 100%)}
.nav-inner::-webkit-scrollbar{display:none}
.nav-logo{font-weight:700;font-size:20px;letter-spacing:.06em;white-space:nowrap;color:var(--text);flex-shrink:0;margin-right:10px}
.nav-logo span{color:var(--accent)}
.nav-link{flex:0 0 auto;font-size:14px;font-weight:500;color:var(--muted);padding:0 14px;height:45px;display:inline-flex;align-items:center;border-radius:23px;border:1px solid var(--border);background:var(--s1);white-space:nowrap;transition:border-color .15s,color .15s}
.nav-link:hover{color:var(--accent);border-color:var(--accent)}
.nav-luxury{color:#8a6a00!important;border-color:rgba(212,175,55,.45)!important}html[data-theme=dark] .nav-luxury{color:var(--gold)!important}
.nav-luxury:hover{color:#6f5500!important;border-color:rgba(212,175,55,.8)!important}
.wrap{max-width:1430px;margin:0 auto;padding:24px 14px 60px}
footer{text-align:center;padding:24px;font-size:12px;color:var(--muted)}
footer a{color:var(--accent)}
@media(max-width:767.98px){
  /* 高さ70px・左右12px・間10px は uufinds のスマホヘッダーの実測値
     （QcFindsMobileHeader の .qc-mobile-header）。index.html の .nav-inner と
     同じ値にしてある。ずれると index 側の .cat-bar が nav の下に潜る。
     朝に書いた 66px は calc(100vh - 66px) からの推定だった。 */
  /* 2026-12-15 に測り直した。uufinds の header.site-header-mobile は
     height:64px / padding:0 16px / align-items:center。70px は 12-08 に
     読んだ古い版（.qc-mobile-header）の値で、作り直された今は 64px。 */
  .nav-inner{gap:10px;padding:0 16px;height:64px}
  .nav-logo{font-size:18px}
  .nav-link{font-size:13px;padding:0 11px;height:40px}
  /* 中身の左右も 16px に揃える。uufinds のスマホは本文が一律 16px 内寄せで、
     #grid（0 16px）だけ直しても生成ページの .grid は .wrap の 14px のままで、
     カードが 171px になって一覧とズレていた。 */
  .wrap{padding-left:16px;padding-right:16px}
}
"""

SHARED_CSS = ("\n" + UI_UNIT_CSS + TOKENS_CSS + fluidize(_BASE_CSS_RAW)
              + fluidize(_SHARED_CSS_RAW))

NAV_HTML = f"""\
<nav>
  <div class="nav-inner">
    <a class="nav-logo" href="/">PANDORA<span>REPS</span></a>
    <a class="nav-link" href="/catalog">全商品</a>
    <a class="nav-link" href="/popular/">人気</a>
    <a class="nav-link" href="/sellers/">優秀セラー</a>
    <a class="nav-link nav-luxury" href="/luxury/">LUXURY</a>
    <a class="nav-link" href="/search">商品検索</a>
    <a class="nav-link" href="/tools">ツール</a>
    <a class="nav-link" href="{OOPBUY_HOME}" target="_blank" rel="noopener">Oopbuy</a>
    <button class="theme-btn" id="theme-btn" type="button" onclick="toggleTheme()" aria-label="配色を切り替える">🌙</button>
  </div>
</nav>"""

# 下タブバーと「先頭へ」。全ページに入るのはこの一行だけで、
# 中身（markup と配線）の正本は tabbar.js、見た目の正本は _BASE_CSS_RAW。
# 生成ページには FOOTER_HTML 経由で、手書き3ページには
# ==PANDORA:TABBAR:== のマーカー間に sync_shared_css() が書き込む。
#
# markup と script を各ページに焼くと、商品ページ 19,217枚で1枚あたり
# 4,345 バイト増え、合計が 95MB -> 178MB になった（2026-12-15 に実測）。
# <script src> なら 44 バイトで済む。
TABBAR_HTML = '<script src="/tabbar.js" defer></script>'

FOOTER_HTML = (f'<footer>PANDORA &nbsp;·&nbsp; <a href="{OOPBUY_HOME}" target="_blank"'
               f' rel="noopener">Oopbuy で購入</a></footer>\n'
               + TABBAR_HTML + '\n<script src="/click-tracker.js" defer></script>')

CAT_JA = {
    "Other": "その他",
    "SNEAKERS": "スニーカー", "HOODIES": "パーカー", "T-SHIRTS": "Tシャツ",
    "JACKETS": "ジャケット", "JEANS": "ジーンズ", "PANTS": "パンツ",
    "SHORTS": "ショーツ", "SWEATERS": "スウェット", "TOPS": "トップス",
    "SHIRTS": "シャツ", "BAGS": "バッグ", "BELTS": "ベルト", "ACCESSORIES": "アクセサリー",
    "HATS": "ハット", "SOCKS": "ソックス", "OTHER": "その他",
    "WALLETS": "財布", "CARDHOLDERS": "カードホルダー",
    "JEWELRY": "ジュエリー", "SCARVES": "スカーフ", "SUNGLASSES": "サングラス",
    "BLANK": "ブランク",
}

FONTS = ''

# ── ユーティリティ ───────────────────────────────────────────────────
def esc(s):
    return str(s or "").replace("&","&amp;").replace('"',"&quot;").replace("<","&lt;").replace(">","&gt;")

#: 生成ページの中身の指紋。相対パス → md5 の先頭12桁。
#
#  これは **sitemap の <lastmod> を正しく出すため**だけにある（2026-12-17）。
#  それまで build_sitemap は全商品の lastmod に**ビルドした日**を入れていた。
#  商品が1件も変わっていなくても、日付をまたいで1回ビルドすれば
#  sitemap.xml の 19,217行が全部書き換わる。生成物をコミットしている構成
#  なので、その差分が毎回そのまま履歴に積まれ（.git は既に2GB）、検索
#  エンジンにも「全商品が今日更新された」と毎日申告することになっていた。
#
#  products.json に「その商品が最後に変わった日」は無い。日付らしき項目は
#  sku_fetched だけで、36.9% にしか無く、中身も SKU を取った日。だから
#  「前回のページと中身が違うか」で判断する。
#
#  **ページを読み直して比べるのではなく、指紋を1ファイルに持つ。**
#  19,217枚を読み直す実装も書いて測ったが、この環境では 9秒 のビルドが
#  22秒〜5分37秒（振れ幅が大きい。読むたびにウイルス対策が噛むと思われる）
#  になった。指紋なら読むのは data/page-hashes.json の1枚だけで済む。
#
#  **ページは毎回書く。**「中身が同じなら書かない」ようにすると速くはなるが、
#  手で直したページがビルドで元に戻らなくなる。生成物を手で直したら次の
#  ビルドで消える、という前提（CLAUDE.md）が崩れるので、書くのはやめない。
PAGE_HASHES = ROOT / "data" / "page-hashes.json"
_HASH_BEFORE = {}   # ビルド前（前回のビルドが残したもの）
_HASH_NOW    = {}   # このビルドで書いたもの


def load_page_hashes():
    """前回のビルドが残した指紋を読む。無ければ空（＝全部「変わった」扱い）。"""
    global _HASH_BEFORE
    try:
        _HASH_BEFORE = json.loads(PAGE_HASHES.read_text(encoding="utf-8"))
    except Exception:
        _HASH_BEFORE = {}


def save_page_hashes():
    """このビルドで書いたページの指紋を残す。**全部書き終わってから呼ぶこと。**

    patch_index() が build_sitemap() より後に index.html を書くので、
    main() の終わりで呼ぶ。今回書かなかったページは落ちる（消えたページの
    指紋を残しても使い道が無い）。
    """
    PAGE_HASHES.parent.mkdir(parents=True, exist_ok=True)
    PAGE_HASHES.write_text(
        json.dumps(_HASH_NOW, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        encoding="utf-8")
    moved = sum(1 for k, v in _HASH_NOW.items() if _HASH_BEFORE.get(k) != v)
    print(f"  [hashes] {len(_HASH_NOW):,} ページの指紋 → data/page-hashes.json"
          f"（中身が変わったのは {moved:,} 枚）")


def page_changed(path) -> bool:
    """このビルドでそのページの中身が変わったか。build_sitemap が見る。"""
    k = _page_key(path)
    return _HASH_NOW.get(k) != _HASH_BEFORE.get(k)


#: ROOT の絶対パス。_page_key が毎回 resolve() を呼ぶとディスクに 19,355回
#  問い合わせることになり、ビルドが 9秒 → 29秒 になる。一度だけ解決する。
_ROOT_ABS = ROOT.resolve()


def _page_key(path) -> str:
    """指紋の見出し。どの OS でも同じになるよう ROOT からの相対パス・スラッシュ区切り。

    **ディスクを見ない。** ROOT は `Path(__file__).parent`（= "."）なので、
    渡ってくるのは "products/xxx.html" のような相対パス。
    """
    f = Path(path)
    if not f.is_absolute():
        f = _ROOT_ABS / f
    try:
        return f.relative_to(_ROOT_ABS).as_posix()
    except ValueError:
        return f.as_posix()


def write_html(path, html):
    """HTML を書き出す唯一の口。<style> を必ず unit 形式に直してから書く。

    ページ個別の CSS（.product-wrap や .luxury-hero など）は f-string の中に
    素の px で書かれている。ここを通せば書き手が unit 形式を意識しなくて済み、
    px の書き忘れも起きない。fluidize は冪等なので二重に通っても変わらない。

    ついでに中身の指紋を控える（PAGE_HASHES の注を読むこと）。
    同じページが1回のビルドで2回以上書かれることがある
    （1つの Yupoo アルバムに複数商品が入ると aid がぶつかる。21,284商品 →
    20,688 aid、498 の aid は2件以上が共有、計1,094商品）。最後に書いたものが
    残るので、**指紋も最後の1回で上書きする**。途中の書き込みで数えると
    464件が毎日 lastmod を更新してしまう。
    """
    out = fluidize_html(html)
    Path(path).write_text(out, encoding="utf-8")
    _HASH_NOW[_page_key(path)] = hashlib.md5(out.encode("utf-8")).hexdigest()[:12]


def abs_img(img):
    """相対パス 'images/xxx' を '/images/xxx' に変換する"""
    if img and img != "null" and not img.startswith(("http", "/")):
        return "/" + img
    return img or ""

def slugify(s):
    s = re.sub(r"[^\w\s-]", "", str(s or "")).strip()
    return re.sub(r"[\s_-]+", "-", s).lower() or "unknown"

def album_id_from_yupoo(url):
    m = re.search(r"/albums/(\d+)", str(url or ""))
    return m.group(1) if m else None

def product_uid(p):
    """商品ページ/ルックアップ用の一意キー。yupoo album_id 優先、無ければ pid（非yupoo商品）。"""
    return album_id_from_yupoo(p.get("yupoo","")) or (p.get("pid") or None)

def qc_link(p):
    """QCボタンのURL。yupooがあればyupoo、無ければUUFinds(qc)。どちらも無ければ空。"""
    return (p.get("yupoo") or "").strip() or (p.get("qc") or "").strip()

def clean_title(raw):
    s = str(raw or "").strip()
    # 行頭の価格表記 (+¥165, 209¥ 等) を除去
    s = re.sub(r"^[+\s]*[¥￥]?\s*\d[\d,\.]*\s*[¥￥]?\s*(cny|CNY|rmb|usd|USD|yuan|元)?\s*", "", s)
    s = re.sub(r"^(ON SALE\s*)?[¥￥][\d,.\s]+(cny|CNY|usd|USD)?\s*", "", s, flags=re.IGNORECASE)
    # 題名の末尾に残っている仕入元の管理番号を落とす（2026-12-14）。実測:
    #   「Adidas スニーカー #206514567」  # + 6桁以上 … 3,866件
    #   「ESSENTIALS ESS LOGO S-XL 6215#」3桁以上 + # …    76件
    #   「NIKE SALE HOODIE 88031941」     裸の8桁     … 3,175件
    # 裸の6〜7桁は残す。Nike の品番（921826 等）と見分けが付かないため。
    #
    # **stripped ではなく s に掛ける。** 最初 stripped 側に置いたら、
    # 消して2文字以下になる題名（「帽子 #204284005」など4件）が
    # len(stripped) > 2 の条件で落ちてフォールバックに回り、
    # 番号付きの生の題名が返っていた（検査18-5 が捕まえた）。
    #
    # 同じ規則が catalog-ui.js の cleanTitle と admin.html にもある。
    # 片方だけ直すと表示が食い違う（過去に2,245件で起きた）。
    s = re.sub(r"\s*#\s*\d{6,}\s*$", "", s)
    s = re.sub(r"\s*\d{3,}\s*#\s*$", "", s)
    s = re.sub(r"\s+\d{8}\s*$", "", s)
    # ブラケット類（【】[]（））をすべて除去
    stripped = re.sub(r"[（【\[][^）\]】]*[）\]】]", "", s)
    # 中国語除去はここでは行わない。題名は clean_titles.py で日本語化済みで、
    # 漢字の並びを消すと「財布」「刺繍」「腕時計」まで一緒に落ちる
    # 残った単独の価格記号・縦棒を整理
    stripped = re.sub(r"[¥￥][\d,]+|[\d,]+[¥￥]", "", stripped)
    stripped = re.sub(r"\s*[｜|]\s*", " ", stripped)
    stripped = re.sub(r"\s{2,}", " ", stripped).strip().strip("-+").strip()
    if len(stripped) > 2:
        return stripped
    # フォールバック: ブラケット内の最後の有用コンテンツを使用
    inner = re.findall(r"[（【\([]([^）\]】\)]+)[）\]】\)]", s)
    for text in reversed(inner):
        t = re.sub(r"^\s*\d+\s*[¥￥yuan元cny]*\s*$", "", text.strip(), flags=re.IGNORECASE).strip()
        t = re.sub(r"^[A-Z\s]{1,5}$", "", t).strip()
        t = re.sub(r"[｜|]", " ", t)
        t = re.sub(r"\s{2,}", " ", t).strip()
        if len(t) > 2:
            return t
    # 最終フォールバック: 原文を返す（上と同じ理由で漢字は消さない）
    # raw ではなく s。raw に戻すと価格表記と管理番号が復活する
    # （JS 側のフォールバックも s を使っている）。
    fb = re.sub(r"\s{2,}", " ", s).strip()
    return fb or raw[:50]

def fmt_price(p):
    jpy = p.get("price_jpy")
    if jpy and str(jpy) not in ("None","null",""):
        try:
            return f"¥{int(float(str(jpy))):,}"
        except Exception:
            pass
    cny = p.get("price_cny")
    if cny:
        try:
            return f"¥{int(float(str(cny)) * 23.15):,}"
        except Exception:
            pass
    return ""

def fmt_cny(p):
    cny = p.get("price_cny")
    if cny and str(cny) not in ("None","null",""):
        try:
            n = int(float(str(cny)))
            if n > 0:
                return f"{n}元"
        except Exception:
            pass
    return ""

# 絞り込みバーの体裁。**性別（.gender-bar）とカテゴリ（.catf-bar）で同じものを使う。**
# 写し取らないこと。同じ見た目のはずの2本が、片方だけ直して黙ってずれる
# （/seller/ と /brand/ のセクション CSS を1箇所にまとめたのと同じ理由）。
#
# **`.cat-bar` という名前は使えない。** スマホの貼り付くカテゴリタブが
# それで、高さを index.html と突き合わせている（検査項目15）。別物なので
# `.catf-bar`（category facet bar）にする。
GENDER_FILTER_CSS = """
.gender-bar,.catf-bar{display:flex;gap:8px;margin:14px 0 4px;flex-wrap:wrap}
.catf-bar+.gender-bar{margin-top:6px}
.gf-btn,.cf-btn{font-size:10px;font-weight:800;letter-spacing:1.2px;text-transform:uppercase;
  padding:5px 14px;border-radius:999px;border:1px solid var(--border);
  background:var(--s1);color:var(--muted2);cursor:pointer;transition:.15s}
/* **:not(.active) を外さないこと。** これが無いと、選んだボタンが
   暗い地に暗い字で読めなくなる（2026-12-19、Dior で実測）。
   `:hover:not(:disabled)` は詳細度 (0,3,0) で、`.active` の (0,2,0) を
   追い越す。地だけ hover に奪われ、字と枠は .active のまま残るため。
   もとの `:hover` は (0,2,0) で、後に書いた .active が勝っていた。
   押したあともマウスは乗ったままなので、必ず起きる。 */
.gf-btn:hover:not(:disabled):not(.active),
.cf-btn:hover:not(:disabled):not(.active){background:var(--s2)}
.gf-btn.active,.cf-btn.active{background:var(--accent);color:var(--on-accent);border-color:var(--accent2)}
/* いまの組み合わせで0枚になるものは押させない。押せる見た目のまま0枚に
   するのは、この日の朝に消した「行き止まりのボタン」と同じことになる。 */
.gf-btn:disabled,.cf-btn:disabled{opacity:.38;cursor:not-allowed}
/* **2本は重ねられる。** 隠す class を別にしてあるので、両方掛かった
   カードは2つとも持つ。片方を ALL に戻すとその class だけ外れる。
   片方がもう片方を消さない（2026-12-09 の決め事）。 */
.card.g-hidden,.card.c-hidden{display:none}
.tag-women{background:rgba(236,72,153,.09);color:#be185d;border-color:rgba(236,72,153,.25)}
.tag-men{background:rgba(59,130,246,.09);color:#1d4ed8;border-color:rgba(59,130,246,.25)}
"""

# 絞り込みの JS。性別（.gf-btn / data-g）とカテゴリ（.cf-btn / data-c）の
# 2本を見る。カテゴリのバーはブランドページにしか出ないので、カテゴリページでは
# .cf-btn が0個になって、性別だけが動く。
#
# **2つは重ねられる。片方を押しても、もう片方を消さない**（2026-12-09 の決め事）。
# 隠す class を g-hidden / c-hidden と別にしてあるので、消し合いようがない。
#
# **件数は相手を掛けた残りから数え直す。** ♀WOMEN を押したあともカテゴリの
# 数字が24枚ぶんのままだと、「3」と書いてあるボタンを押して0枚になる。
# それは 2026-12-19 の朝に消した行き止まりのボタンと同じ。0になるものは
# disabled にして押させない（いま選んでいるものは、効いている絞り込みなので残す）。
#
# 件数を書き換えるので、ボタンは data-label に**字だけ**を持つ。
# 画面の字は「字 + 空白 + 数」。text から数を剥がして推測しない
# （カテゴリ名に数が入った日に黙って壊れる）。
GENDER_FILTER_JS = """<script>
(function(){
  var cards = [].slice.call(document.querySelectorAll('.card'));
  var gb = [].slice.call(document.querySelectorAll('.gf-btn'));
  var cb = [].slice.call(document.querySelectorAll('.cf-btn'));
  if(!gb.length && !cb.length) return;
  var sel = {g:'all', c:'all'};
  function okG(card, g){
    if(g === 'all') return true;
    var cg = card.dataset.gender || '';
    if(g === 'UNISEX') return (cg === '' || cg === 'UNISEX');
    return cg === g;
  }
  function okC(card, c){
    if(c === 'all') return true;
    return (card.dataset.cat || '') === c;
  }
  function recount(btns, key, other){
    btns.forEach(function(b){
      var v = b.dataset[key];
      var n = 0;
      cards.forEach(function(card){
        if(!other(card)) return;
        if(key === 'g' ? okG(card, v) : okC(card, v)) n++;
      });
      b.textContent = b.dataset.label + ' ' + n;
      b.disabled = (n === 0 && !b.classList.contains('active'));
    });
  }
  function apply(){
    cards.forEach(function(card){
      card.classList.toggle('g-hidden', !okG(card, sel.g));
      card.classList.toggle('c-hidden', !okC(card, sel.c));
    });
    recount(gb, 'g', function(card){ return okC(card, sel.c); });
    recount(cb, 'c', function(card){ return okG(card, sel.g); });
  }
  function wire(btns, key){
    btns.forEach(function(btn){
      btn.addEventListener('click', function(){
        if(this.disabled) return;
        btns.forEach(function(b){ b.classList.remove('active'); });
        this.classList.add('active');
        sel[key] = this.dataset[key];
        apply();
      });
    });
  }
  wire(gb, 'g');
  wire(cb, 'c');
})();
</script>"""

def _facet_bar_html(pairs, total, bar_cls, btn_cls, attr):
    """絞り込みバー1本。性別とカテゴリの両方がここを通る。

    **写し取らないこと。** 同じ規則を2箇所に置くと、片方だけ直して
    同じはずの2本が黙ってずれる。

    pairs は (値, 字, 枚数)。**枚数が0のものは出さない。**
    残りが1つしか無ければバーごと出さない：ALL と同じものしか出ない
    ボタンは絞り込みではない。

    data-label には**字だけ**を入れる。JS が件数を書き換えるときに読む。
    画面の字から数を剥がして推測させない（カテゴリ名に数が入った日に
    黙って壊れる）。
    """
    live = [(k, lab, n) for k, lab, n in pairs if n]
    if len(live) < 2:
        return ""
    btns = "\n".join(
        f'  <button class="{btn_cls}" {attr}="{k}" data-label="{lab}">{lab} {n}</button>'
        for k, lab, n in live)
    return (f'<div class="{bar_cls}">\n'
            f'  <button class="{btn_cls} active" {attr}="all" data-label="ALL">ALL {total}</button>\n'
            f"{btns}\n</div>")


def gender_bar_html(featured):
    """性別の絞り込みバー。**カードに1枚も無いボタンは出さない。**

    2026-12-19 までは出すかどうかを
    `any(p.get("gender") for p in items)` で決めていた。
    items はそのブランド/カテゴリの**全商品**（Dior なら 1,833件）なのに、
    ページに並ぶのは `pick_featured(items, 24)` の24枚だけ。
    pick_featured は gender を見ない（上の注を読むこと。gender で並べると
    uufinds の商品が1枚も出なくなるので、**わざと**見ないようにしてある）ので、
    24枚にその性別が1枚も無いことがふつうに起きる。

    実測（2026-12-19）: バーを出していた 72ページのうち **69ページ**に、
    押すと0枚になるボタンがあった。10ページは3つとも0枚で、バーが飾りだった。
    Dior は 24枚中 23枚が gender 無し・1枚 UNISEX なので、♀WOMEN を押すと
    画面から商品が全部消えた（利用者の報告。「絞り込みができなくなる」）。

    GENDER_FILTER_JS の UNISEX は gender 無しも拾う
    （`cg !== '' && cg !== 'UNISEX'`）ので、数えるときも無印を UNISEX 側に入れる。
    ここを変えるなら JS の判定も揃えること。

    ボタンが1つしか残らないときはバーごと出さない。
    ALL と同じものしか出ないボタンは、絞り込みではない。
    件数を添えるのは、一覧の chips と同じやり方に揃えるため。
    「1件以上と書いてあるものを選んだ先が0件にならない」を目で見て分かるようにする。
    """
    gs = [str(p.get("gender") or "").upper() for p in featured]
    return _facet_bar_html(
        [("WOMEN",  "♀ WOMEN", sum(1 for g in gs if g == "WOMEN")),
         ("MEN",    "♂ MEN",   sum(1 for g in gs if g == "MEN")),
         ("UNISEX", "UNISEX",  sum(1 for g in gs if g in ("", "UNISEX")))],
        len(gs), "gender-bar", "gf-btn", "data-g")


def cat_bar_html(featured):
    """カテゴリの絞り込みバー。**ブランドページにだけ出す。**

    2026-12-19、利用者の報告。LUXURY からブランドを選ぶと
    「絞り込みができなくなる」。実測すると、LUXURY の27ブランドのうち
    **19枚のページに絞り込む部品が1つも無かった**（Dior・Louis Vuitton・
    Prada など）。カード24枚が並ぶだけで、その先は「すべて見る」しか無い。

    なぜ19枚かというと、この日の朝に性別バーの行き止まりを直したとき、
    使えるボタンが1つしか残らないバーを出さないことにしたため。
    Dior は24枚中23枚が gender 無しなので、バーごと消える。
    **消したのは正しいが、代わりが無かった。** カテゴリなら24枚は
    たいてい数種類に散っているので、こちらが本来の絞り込みになる。

    性別バーと同じ規則で組む。**カードに1枚も無いボタンは出さない**し、
    1つしか残らないときはバーごと出さない（ALL と同じものしか出ない
    ボタンは絞り込みではない）。

    カテゴリページには出さない。あそこは元から1カテゴリなので、
    ALL と同じボタンが1つ出るだけになる（_facet_bar_html が弾く）。

    並びは枚数の多い順。一覧の chips は CAT_ORDER の順だが、ここは24枚
    しか無いので、多いものから出す方が押したいものに近い。
    """
    from collections import Counter
    ts = [p.get("type") or "" for p in featured]
    n  = Counter(t for t in ts if t)
    return _facet_bar_html(
        [(t, esc(CAT_JA.get(t, t)), c) for t, c in n.most_common()],
        len(ts), "catf-bar", "cf-btn", "data-c")


def card_css():
    return fluidize(GENDER_FILTER_CSS + """
a{color:inherit;text-decoration:none}
.grid{display:grid;grid-template-columns:repeat(5,minmax(200px,1fr));gap:20px 16px;margin:10px 0 0}
/* catalog.html と index.html の #grid は body 直下の #app の中にあり、.wrap の外。
   つまり中央寄せも左右の余白も効いていない。auto-fill で画面幅いっぱいに詰めて
   いた間は「全幅のグリッド」として成立していたが、固定5列にした途端に左端へ
   張り付き、中央寄せのヘッダーとずれた。ここで .wrap と同じ内寄せをする。
   .wrap の中にある生成ページの .grid には影響しない（#grid は動的一覧だけ）。 */
#grid{max-width:1430px;margin-left:auto;margin-right:auto;padding:0 14px;box-sizing:border-box}
.card{width:100%;background:var(--s1);border-radius:var(--r);box-sizing:border-box;padding:10px 10px 0;transition:background .8s ease}
.card-ph{position:relative;width:100%;display:flex;align-items:center;justify-content:center;height:270px;overflow:hidden;box-sizing:border-box;border-radius:var(--r2) var(--r2) 0 0;border:1px solid var(--border);background:var(--s1);cursor:pointer;transition:border-color .8s ease}
.card:hover .card-ph{border-color:var(--border2)}
.card-img{width:100%;height:100%;object-fit:cover;display:block}
.card-noimag{width:100%;height:100%;display:flex;align-items:center;justify-content:center;font-size:10px;letter-spacing:1px;color:var(--muted);text-transform:uppercase;font-weight:700}
.card-noimag span{font-size:10px;letter-spacing:1px;color:var(--muted);text-transform:uppercase;font-weight:700}
.brb{position:absolute;left:10px;top:10px;background:var(--accent);color:var(--on-accent);font-size:10px;font-weight:700;padding:3px 8px;border-radius:999px;max-width:88%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.chb{position:absolute;right:10px;top:10px;background:var(--pill);color:var(--muted2);font-size:10px;font-weight:600;padding:3px 8px;border-radius:999px;max-width:50%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.card-body{font-size:14px;width:100%;display:flex;flex-direction:column;justify-content:space-between;padding:16px 10px;box-sizing:border-box;background:var(--s2);border-radius:0 0 var(--r2) var(--r2)}
.card-title a{padding:5px 0;margin:-5px 0}
.card-title{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;text-overflow:ellipsis;height:50px;line-height:25px;font-size:14px;color:var(--text);overflow-wrap:anywhere;word-break:normal;margin-bottom:15px}
.card-num{display:flex;align-items:center;justify-content:space-between;gap:6px}
.card-price{height:21px;font-weight:700;font-size:18px;color:var(--text);white-space:nowrap}
.card-price span{font-weight:400;font-size:14px}
.card-price-cny{font-weight:400;font-size:14px;color:var(--muted);white-space:nowrap}
/* 価格が取れていないとき。行ごと消すとボタンが詰まるので場所は空ける */
.card-price-na{color:var(--muted2);font-weight:400;font-size:13px}
.card-qc{display:flex;align-items:center;gap:4px;font-weight:500;font-size:12px;color:var(--muted);line-height:1;margin-top:10px}
.card-weight{font-weight:500;font-size:12px;color:var(--muted);display:flex;align-items:center;gap:4px;overflow:hidden;white-space:nowrap;margin-top:10px}
.card-weight svg{opacity:.55;flex:0 0 auto}
.card-actions{margin-top:12px;display:flex;align-items:center;justify-content:space-between}
.btn-buy{flex:1;height:36px;display:inline-flex;align-items:center;justify-content:center;gap:6px;margin-right:10px;border-radius:23px;font-size:14px;font-weight:700;background:var(--accent);color:var(--on-accent)}
.btn-buy:hover{filter:brightness(1.12)}
/* 行き先が Oopbuy のときだけマークを出す。uufinds の .good-channel は
   代理店のロゴ(16px)＋代理店名で、それに合わせた。
   .oop が付いていないボタンは行き先が Oopbuy ではない（元URLや短縮リンク、
   78件ある）。**そこにマークと「Oopbuy」を出してはいけない** — 行き先を
   偽ることになる。だからビルダー側で class と文字を出し分けている。
   ::before にしてあるのは、カードを組む3箇所の HTML を増やさないため。 */
.btn-buy.oop::before{content:"";flex:0 0 auto;width:16px;height:16px;background:url(/oopbuy-mark.png) center/contain no-repeat}
/* uufinds の副ボタンは 36×36 の丸（絵柄だけ）だが、虫眼鏡だけでは何のボタンか
   分からないため「QC」の文字を添えている。意図的な相違点。高さ36pxと角丸23pxは
   .btn-buy と揃えてある。 */
.btn-qc{flex:0 0 auto;height:36px;padding:0 13px;display:inline-flex;align-items:center;justify-content:center;gap:5px;border:1px solid var(--border2);border-radius:23px;background:var(--s1);color:var(--accent);font-size:13px;font-weight:700;white-space:nowrap}
.btn-qc:hover{border-color:var(--accent)}
.btn-qc svg{width:14px;height:14px;flex:0 0 auto}
@media(max-width:767.98px){
  /* 2026-12-15 実測の uufinds 一覧（390×844）。CSS ファイルではなく
     描画結果を測った値:
       外側 16px / 列の間 20px / 行の間 20px  → カード 169px
       .li      169×329・border-radius:15px・border:1px・overflow:hidden
       .topImg  165×167（ほぼ正方）・object-fit:cover
       .details padding:10px 12px・background は1段明るい面
       .name    font-size:12px / line-height:18.5px / 2行 = 37px / 下 5px
       価格      font-size:15px / font-weight:700
       買うボタン min-height:44px（iOS の最小当たり判定と同じ）
     前は 外側13 / 間13 / 本文 10px 8px 12px / 行送り18px / ボタン36px。 */
  /* uufinds は最初の商品がヘッダーの真下 y=64 に出る。.grid の上の
     10px（PC 用）を残すとそこに隙間ができるので、スマホでは 0 にする。 */
  .grid{grid-template-columns:repeat(2,minmax(100px,1fr));gap:20px;margin-top:0}
  #grid{padding:0 16px}
  .card{padding:0;overflow:hidden;border:1px solid var(--border)}
  .card-ph{aspect-ratio:1/1;height:auto}
  .card-body{padding:10px 12px}
  .card-title{font-size:12px;line-height:18.5px;height:37px;margin-bottom:5px}
  .card-price{font-size:15px;line-height:20px;height:auto}
  .card-price span,.card-price-cny{font-size:12px}
  .brb{left:8px;top:8px}
  .chb{right:8px;top:8px}
  /* 2列だとカードの内寸が約145pxしかない。QCの丸を詰めて購入ボタンの幅を残す */
  .card-actions{margin-top:8px}
  .btn-buy{height:44px;margin-right:6px;gap:4px;font-size:13px}
  .btn-buy.oop::before{width:14px;height:14px}
  .btn-qc{height:44px;padding:0 9px;gap:3px;font-size:12px}
  .btn-qc svg{width:12px;height:12px}
}
""")

# 手書きページ（catalog.html / index.html）に標準CSSを流し込むためのマーカー。
# §32.3 で同じ正規表現を3箇所に写して事故になったのと同じ構図を避ける:
# 配色とカードCSSの正本はここ1箇所で、手書きページへは機械が書き込む。
MARK = {
    "TOKENS": ("/* ==PANDORA:TOKENS:BEGIN== 機械が書き込む。手で触らない */",
               "/* ==PANDORA:TOKENS:END== */"),
    "CARD":   ("/* ==PANDORA:CARD:BEGIN== 機械が書き込む。手で触らない */",
               "/* ==PANDORA:CARD:END== */"),
    "BAND":   ("/* ==PANDORA:BAND:BEGIN== 機械が書き込む。手で触らない */",
               "/* ==PANDORA:BAND:END== */"),
    # これだけ CSS ではなく HTML。手書き3ページの </body> の手前に置く。
    "TABBAR": ("<!-- ==PANDORA:TABBAR:BEGIN== 機械が書き込む。手で触らない -->",
               "<!-- ==PANDORA:TABBAR:END== -->"),
}
# どの手書きページにどのマーカーを置くか。
# search.html は商品IDを引く単体ツールでカードのグリッドを持たない（§32.6）ので
# 配色と拡縮だけ。ツール系（tools.html / converter.html / admin.html /
# tools/*.html）は独自のダーク配色を持つので対象外にする。

def band_css():
    """モデル（シリーズ）別の「帯」。index.html と catalog.html の正本。

    2026-05-18 に作り（カード/帯 のトグル付き）、2026-12-07 に利用者の指示で
    削除し、2026-12-11 に利用者の指示で復元した。復元の理由は利用者の言葉で
    「帯があるのはスニーカーのみだから、スニーカーに絞り込みを行った際に
    帯で表示しなければ非常に使いにくい」。

    実データ（2026-12-11 実測）: model を持つのは 21,284件のうち 1,861件だけ。
    そのうち 1,782件が SNEAKERS。帯になる（2件以上の）シリーズは 12 種
    （AF1 321 / XLシリーズ+その他 287 / AJ1 284 / DUNK 261 / Air Max 245 /
    AJ4 240 / AJ3 89 / AJ5 37 / NOCTA 32 / テックフリース 27 /
    Yeezy Slide 18 / GA2100 7）。残り 19,423件は model が無いので、
    帯モードでもふつうのカードで出る。

    削除時の理由2つへの対処:
      1. 「列の途中に横長の帯が挟まって並びが断ち切られる」
         → カード/帯 のトグルを戻した。帯は選んだときだけ
      2. 「件数表示とタイルの数が合わない（19,264 対 17,434）」
         → 件数は商品の実数のままにし（それは正しかった）、帯モードでは
           「うち N 件を M シリーズにまとめています」を併記する

    配色は素の rgba を書かずトークンを使う。2026-12-07 に入れたダークモードで
    素の rgba だと暗転しない（削除前の index.html 版は rgba 直書きだった）。
    .tag / .tag-brand は帯が唯一の出し手。search.html と tools.html は
    自分の写しを持っているので、そちらは触らない（§31.4 の教訓）。
    """
    return fluidize("""
.model-group{grid-column:1/-1;margin-bottom:2px}
.model-band-thumb{width:120px;min-width:120px;aspect-ratio:4/3;object-fit:cover;border-radius:8px;flex-shrink:0;background:var(--s2)}
.model-band-header{display:flex;align-items:center;gap:14px;padding:10px 16px;background:var(--s1);border:1px solid var(--border);border-radius:10px;cursor:pointer;transition:border-color .15s,background .15s;user-select:none}
.model-band-header:hover{border-color:var(--border2);background:var(--s2)}
.model-group.open .model-band-header{border-radius:10px 10px 0 0;border-bottom-color:transparent;border-color:var(--accent);background:var(--s2)}
.model-group-rest .model-band-header{border-style:dashed}
.model-group-rest.open .model-band-header{border-style:solid}
.model-band-text{display:flex;align-items:center;gap:14px;flex:1;min-width:0}
.model-band-name{font-size:16px;font-weight:800;color:var(--text);line-height:1;flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.model-band-meta{display:flex;align-items:center;gap:8px;flex-shrink:0}
.model-band-badge{font-size:10px;font-weight:800;letter-spacing:.5px;padding:3px 9px;border-radius:999px;white-space:nowrap}
.model-band-badge.bb-batch{background:var(--accent-soft);color:var(--accent-dark);border:1px solid var(--border2)}
.model-band-badge.bb-count{background:var(--s2);color:var(--muted2);border:1px solid var(--border)}
.model-band-arrow{font-size:16px;color:var(--muted);transition:transform .22s;flex-shrink:0}
.model-group.open .model-band-arrow{transform:rotate(180deg);color:var(--accent)}
.model-band-body{display:none;border:1px solid var(--accent);border-top:none;border-radius:0 0 10px 10px;padding:14px 16px 16px;background:var(--s1)}
.model-group.open .model-band-body{display:block}
.model-batch-bar{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:14px}
.model-batch-bar:empty{display:none}
.model-batch-btn{font-size:11px;font-weight:700;padding:5px 14px;border-radius:999px;border:1px solid var(--border);background:transparent;color:var(--muted2);cursor:pointer;transition:all .12s;white-space:nowrap;font-family:inherit}
.model-batch-btn:hover{border-color:var(--border2);color:var(--text)}
.model-batch-btn.active{border-color:var(--accent);background:var(--accent-soft);color:var(--accent)}
.model-band-body .grid{max-width:none;margin:0;padding:0}
.tag{font-size:10px;font-weight:800;letter-spacing:.6px;text-transform:uppercase;padding:3px 8px;border-radius:999px;border:1px solid var(--border)}
.tag-brand{background:var(--accent);color:var(--on-accent);border-color:var(--accent)}
.views{display:inline-flex;border:1px solid var(--border);border-radius:999px;overflow:hidden;background:var(--s1);flex:0 0 auto}
.view{appearance:none;font:inherit;font-size:13px;border:0;background:none;color:var(--muted2);padding:7px 14px;cursor:pointer;white-space:nowrap;transition:color .12s}
.view+.view{border-left:1px solid var(--border)}
.view:hover{color:var(--accent)}
.view.on{background:var(--accent);color:var(--on-accent);font-weight:700}
.view:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}
.views[hidden]{display:none}
.band-note{font-size:12px;color:var(--muted)}
@media(max-width:768px){
.model-band-thumb{width:72px;min-width:72px}
.model-band-header{gap:10px;padding:10px 12px}
.model-band-text{flex-wrap:wrap;gap:6px 8px}
.model-band-name{font-size:14px;flex:1 1 auto;white-space:normal;line-height:1.35;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2}
.model-band-meta{flex:1 1 100%;gap:6px}
.model-band-arrow{margin-left:auto}
.tag{font-size:10px;letter-spacing:0;padding:3px 7px}
}
""")

# 「対象外と決めたファイルは対象リストに入れない」— §31.4 のやらかしの教訓。
HANDWRITTEN = {
    "catalog.html": ["TOKENS", "CARD", "BAND", "TABBAR"],
    "index.html":   ["TOKENS", "CARD", "BAND", "TABBAR"],
    "search.html":  ["TOKENS", "TABBAR"],
}

def shared_block(kind):
    if kind == "TOKENS":
        # 手書き3ページ全部に届く唯一のブロック。土台もここに乗せる。
        return UI_UNIT_CSS + TOKENS_CSS + fluidize(_BASE_CSS_RAW)
    if kind == "BAND":
        return band_css()
    if kind == "TABBAR":
        return TABBAR_HTML
    return card_css()

def sync_shared_css():
    """手書きページのマーカー間を正本で上書きする。冪等。"""
    for name, kinds in HANDWRITTEN.items():
        path = ROOT / name
        if not path.exists():
            print(f"  [css] {name} が無い（スキップ）")
            continue
        s = orig = path.read_text(encoding="utf-8")
        for kind in kinds:
            beg, end = MARK[kind]
            if beg not in s or end not in s:
                print(f"  ★[css] {name} に {kind} のマーカーが無い")
                continue
            body = shared_block(kind)
            s = re.sub(re.escape(beg) + r"[\s\S]*?" + re.escape(end),
                       lambda _m, b=beg, e=end, v=body: b + "\n" + v + e,
                       s, count=1)
        if s != orig:
            path.write_text(s, encoding="utf-8")
            print(f"  [css] {name} の標準CSSを更新")
        else:
            print(f"  [css] {name} は最新")

def make_card_html(p, link_to_product=True, cat_attr=False):
    title  = clean_title(p.get("title",""))
    price  = fmt_price(p)
    cny    = fmt_cny(p)
    buy    = esc(oopbuy.buy_link(p) or "#")
    # 行き先が Oopbuy のときだけ「Oopbuy」とマークを出す。そうでない 78 件
    # （元URLしか無い・行き先が無い）は今までどおり「購入」。行き先を偽らない。
    buy_cls, buy_txt = (("btn-buy oop", "Oopbuy")
                        if buy.startswith("https://oopbuy.com/")
                        else ("btn-buy", "購入"))
    qc_url = qc_link(p)
    qc     = esc(qc_url)
    brand  = esc(p.get("brand",""))
    ptype  = esc(p.get("type",""))
    gender = p.get("gender","")
    img    = abs_img(p.get("image",""))
    weight_g  = p.get("weight_g")
    volume_cm = p.get("volume_cm","")
    aid    = product_uid(p)
    prod_url = f"/products/{aid}" if aid and link_to_product else None

    if img and len(img) > 4:
        img_html = f'<img class="card-img" src="{esc(img)}" alt="{esc(title)}" loading="lazy" referrerpolicy="no-referrer">'
    else:
        img_html = '<div class="card-noimag">NO IMAGE</div>'

    # 画像の上のバッジ（ブランド＝左上、カテゴリ＝右上）。PANDORA 固有で、
    # 押すと絞り込む。uufinds の画像上には .recommendImg と .icon しか無い
    badges = ''
    if brand and brand != 'Other':
        badges += f'<div class="brb">{brand}</div>'
    if ptype:
        badges += f'<div class="chb">{esc(CAT_JA.get(p.get("type",""), ptype))}</div>'

    ph_inner = f'{img_html}{badges}'
    if prod_url:
        img_html = f'<a class="card-ph" href="{prod_url}">{ph_inner}</a>'
    else:
        img_html = f'<div class="card-ph">{ph_inner}</div>'

    title_html = f'<a href="{prod_url}">{esc(title)}</a>' if prod_url else esc(title)

    # 価格。uufinds は通貨記号だけ 400/14px、数字が 700/18px（.price span:first-child）
    price_html = ''
    if price:
        sym, num = (price[0], price[1:]) if price[:1] in '¥￥$' else ('', price)
        cny_html = f'<div class="card-price-cny">{cny}</div>' if cny else ''
        price_html = (f'<div class="card-num"><div class="card-price">'
                      f'{f"<span>{sym}</span>" if sym else ""}{num}</div>{cny_html}</div>')

    # QC写真の枚数は uufinds 由来の商品だけが持つ（9.5%）。
    # uufinds は枚数を details の中に文字で出す（.fromType .QcFrom）ので同じ位置に置く
    qc_n = p.get("qc_photos") or 0
    qc_html = f'<div class="card-qc">QC写真 {qc_n:,}枚</div>' if (qc_url and qc_n) else ''

    # メタ行。性別・重量・寸法をまとめる（デザインの .mt にあたる枠）
    meta = []
    if gender == 'WOMEN':
        meta.append('♀ レディース')
    elif gender == 'MEN':
        meta.append('♂ メンズ')
    elif gender == 'UNISEX':
        meta.append('兼用')
    if weight_g:
        vol_str = volume_cm.replace("*", "×") if volume_cm else ""
        meta.append(f'{weight_g}g' + (f' {vol_str}cm' if vol_str else ''))
    weight_html = f'<div class="card-weight">{" · ".join(meta)}</div>' if meta else ''

    gender_attr = f' data-gender="{esc(gender)}"' if gender else ''
    # カテゴリは**頼まれたページだけ**に付ける。既定で付けると商品ページ
    # 19,217枚ぶんが差分になる（12-15 に 95MB → 178MB を出している）。
    # いま要るのはブランドページのカテゴリバーだけ。
    cat_attr_html = f' data-cat="{ptype}"' if (cat_attr and ptype) else ''

    # 虫眼鏡 + 「QC」の文字。uufinds の .buyList は絵柄だけの 36×36 の丸だが、
    # それだと何のボタンか分からないので文字を添えている（意図的な相違点）。
    qc_btn = (f'<a class="btn-qc" href="{qc}" target="_blank" rel="noopener"'
              f' title="QC写真を見る" aria-label="QC写真を見る">'
              f'<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8"'
              f' aria-hidden="true"><circle cx="6.5" cy="6.5" r="4.5"/>'
              f'<line x1="10" y1="10" x2="14" y2="14"/></svg>QC</a>') if qc_url else ''

    return f"""<div class="card"{gender_attr}{cat_attr_html}>
  {img_html}
  <div class="card-body">
    <div class="card-title">{title_html}</div>
    {price_html}
    {qc_html}
    {weight_html}
    <div class="card-actions">
      <a class="{buy_cls}" href="{buy}" target="_blank" rel="noopener">{buy_txt}</a>
      {qc_btn}
    </div>
  </div>
</div>"""

# ── ラグジュアリーブランド定義 ───────────────────────────────────────
LUXURY_BRANDS = {
    # ファッションハウス
    "Balenciaga", "Gucci", "Dior", "Louis Vuitton", "Celine", "Prada",
    "Hermes", "Moncler", "Lanvin", "Maison Margiela", "Givenchy",
    "Saint Laurent", "Bottega Veneta", "Valentino", "Loewe",
    # ラグジュアリーストリート
    "Off-White", "Amiri", "Purple Brand", "Chrome Hearts", "Vetements",
    "WE11DONE", "Gallery Dept", "Rhude", "Fear of God",
    # コンテンポラリーラグジュアリー
    "Ami Paris", "Jacquemus", "Casablanca", "Acne Studios",
    "A-Cold-Wall*", "Rick Owens",
}

# ── 1. 商品個別ページ ────────────────────────────────────────────────
def select_product_pages(products, limit):
    """商品ページを作る対象を選ぶ。

    Cloudflare Pages は 1 サイトのファイル数に上限がある（無料 20,000 / 有料 100,000）。
    全商品分を作ると上限を超えるので、Yupoo 商品（batch/SKU/色まで揃った中核）を優先し、
    残り枠を uufinds 商品の QC 写真が多い順（＝実際に売れている順）で埋める。
    limit を 0 以下にすると無制限。
    """
    yupoo, other = [], []
    for p in products:
        if not product_uid(p):
            continue
        if album_id_from_yupoo(p.get("yupoo", "")):
            yupoo.append(p)
        else:
            other.append(p)
    # ブランドが分かっている商品を先に。ブランドページと検索が流入口なので、
    # brand=Other の商品にページを作っても SEO 上の価値がほとんど無い。
    other.sort(key=lambda p: (0 if (p.get("brand") and p["brand"] != "Other") else 1,
                              -(p.get("qc_photos") or 0)))
    if not limit or limit <= 0:
        return yupoo + other
    sel  = yupoo[:limit]
    room = limit - len(sel)
    if room > 0:
        sel += other[:room]
    return sel


def build_product_index(products_dir, out_path):
    """カタログのカードから商品ページへリンクするための一覧（2026-12-13）。

    どの商品にページがあるかは select_product_pages() と
    --product-page-limit（既定 19,800）で決まるので、ブラウザ側では計算できない。
    実データでは yupoo の album_id 18,668 のうち 1,471 にページが無い。
    当て推量でリンクすると既定の表示（品質優先＝yupoo のみ）の 8% が 404 になる。

    `made`（そのビルドで書いたもの）ではなく **products/ の実ファイル**から作る。
    過去に中断したビルドの取りこぼしがあっても嘘をつかないため。
    いまの中身は yupoo 17,197 + uufinds 2,020 = 19,217 で、
    これは select_product_pages() が今日選ぶ組み合わせとは違う。

    197KB（転送 69KB）。products.json の転送 1.36MB に対して 5%。
    """
    ids = sorted(p.stem for p in products_dir.glob("*.html"))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps({"ids": ",".join(ids)}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8")
    return ids


# 商品ページだけの CSS。2026-12-13 に <style> から外へ出した。
# 19,217枚に同じ 6,936バイトを埋めていて、重複だけで 127MB あった。
# Pages は .css を no-cache, must-revalidate + ETag で配るので、
# ファイル名にハッシュを付けなくても次の訪問で入れ替わる。
# （付けると CSS を直すたびに19,217枚書き直しになる）
PRODUCT_CSS = """
.product-wrap{max-width:800px;margin:40px auto;padding:0 24px 60px;display:flex;gap:32px;align-items:flex-start}
.product-img{width:380px;flex-shrink:0;border-radius:var(--r);overflow:hidden;background:var(--s1);border:1px solid var(--border)}
.product-img img{width:100%;aspect-ratio:4/3;object-fit:cover;display:block}
.product-img .noimag{width:100%;aspect-ratio:4/3;display:flex;align-items:center;justify-content:center;font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:1px}
.product-info{flex:1;min-width:0}
.product-tags{display:flex;gap:6px;margin-bottom:12px;flex-wrap:wrap}
.tag{font-size:9px;font-weight:800;letter-spacing:.8px;text-transform:uppercase;padding:3px 9px;border-radius:999px;border:1px solid var(--border)}
.tag-brand{background:var(--accent);color:var(--on-accent);border-color:var(--accent)}
.tag-type{background:var(--s2);color:var(--muted2);border-color:var(--border)}
.product-title{font-size:20px;font-weight:700;line-height:1.4;margin-bottom:12px;color:var(--text)}
.product-price{font-size:30px;font-weight:800;color:var(--text);margin-bottom:20px;letter-spacing:-.01em}
.btn-primary{display:flex;align-items:center;justify-content:center;gap:8px;text-align:center;font-size:15px;font-weight:700;color:var(--on-accent);background:var(--accent);padding:13px 20px;border-radius:8px;margin-bottom:10px}
.btn-primary:hover{filter:brightness(1.12)}
/* 行き先が Oopbuy のときだけマークを出す。カードの .btn-buy.oop と同じ規則 */
.btn-primary.oop::before{content:"";flex:0 0 auto;width:18px;height:18px;background:url(/oopbuy-mark.png) center/contain no-repeat}
.btn-secondary{display:block;text-align:center;font-size:13px;font-weight:700;color:var(--accent);background:var(--accent-soft);padding:11px 20px;border-radius:8px;margin-bottom:24px}
.back-link{font-size:12px;color:var(--muted2);}
.back-link:hover{color:var(--accent)}
.product-spec{display:grid;grid-template-columns:auto 1fr;gap:7px 14px;margin:0 0 14px;font-size:13px;align-items:baseline}
.product-spec dt{color:var(--muted);font-weight:700;white-space:nowrap}
.product-spec dd{color:var(--text);margin:0;min-width:0;overflow-wrap:anywhere}
.spec-sizes{display:flex;flex-wrap:wrap;gap:5px}
.spec-sizes .sz{display:inline-block;padding:2px 9px;border-radius:999px;border:1px solid var(--border2);background:var(--s2);font-size:12px;font-weight:700;color:var(--muted2)}
.spec-sizes .sz.out{opacity:.45;text-decoration:line-through}
.spec-note{font-size:11px;color:var(--muted);line-height:1.6;margin:0 0 18px}
a.tag{text-decoration:none}
a.tag:hover{filter:brightness(1.12)}
@media(max-width:640px){.product-wrap{flex-direction:column}.product-img{width:100%}}
"""


def build_product_css(out_path):
    """/product.css を書く。中身は商品ページの <style> にあったものと同じ。"""
    Path(out_path).write_text(fluidize(SHARED_CSS + PRODUCT_CSS), encoding="utf-8")
    return len(fluidize(SHARED_CSS + PRODUCT_CSS))


def build_product_pages(products, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    made = set()
    for p in products:
        aid = product_uid(p)
        if not aid:
            continue
        title  = clean_title(p.get("title",""))
        brand  = p.get("brand","")
        ptype  = p.get("type","")
        price  = fmt_price(p)
        buy    = oopbuy.buy_link(p)
        qc     = qc_link(p)
        qc_label = "Yupoo" if (p.get("yupoo") or "").strip() else "UUFinds"
        img    = abs_img(p.get("image",""))
        desc   = f"{brand} {ptype} レプリカ — {title[:60]}"

        og_img = img if img else ""
        price_val = ""
        if p.get("price_jpy"):
            try: price_val = str(int(float(p["price_jpy"])))
            except: pass

        # ── 出品情報（サイズ / カラー / 対象 / バッチ）2026-12-14 ──────
        # それまで商品ページは画像・題名・価格・ボタン2つだけ（body 1,951バイト）
        # で、products.json に入っている sizes(7,044件) colors(4,221件)
        # skus(7,851件) gender(7,176件) batch(2,001件) を1つも出していなかった。
        # 12-13 に一覧のカードをここへのリンクにしたので、初めて主導線に乗った。
        #
        # **stock の数値は出さない。** 仕入元の在庫表は 200 を 22,717行に入れ、
        # 最大 999,999,999、479,386 のような値も並ぶ（2026-12-14 実測）。
        # 数として信用できないので「在庫 N 個」とは名乗れない。
        # 0 だけは明示的に入っている（1,705行）ので、そのサイズを薄く見せる。
        sizes = [str(x).strip() for x in (p.get("sizes") or []) if str(x).strip()]
        by_size = {}
        for sk in (p.get("skus") or []):
            if not isinstance(sk, dict):
                continue
            sz = str(sk.get("size", "")).strip()
            if sz:
                by_size.setdefault(sz, []).append(sk.get("stock"))
        zero = {sz for sz, v in by_size.items() if v and all(x == 0 for x in v)}
        # 在庫表が丸ごと0 のものは「未記入」とみなす。全サイズに取り消し線を
        # 引いても売り切れとは限らず、埋めていない出品のほうが多い。
        if by_size and len(zero) == len(by_size):
            zero = set()
        if not sizes:
            sizes = list(by_size.keys())
        colors = [str(c.get("name", "")).strip() for c in (p.get("colors") or [])
                  if isinstance(c, dict) and str(c.get("name", "")).strip()]
        # or "" を挟む。JSON の null は get の既定値を素通りするので、
        # str(None) == "None" が <dd>None</dd> として出てしまう（実際に出た）。
        gender = {"MEN": "メンズ", "WOMEN": "レディース",
                  "UNISEX": "ユニセックス"}.get(str(p.get("gender") or "").upper(), "")
        batch = str(p.get("batch") or "").strip()
        rows = []
        if sizes:
            chips = "".join(
                '<span class="sz%s">%s</span>' % (" out" if x in zero else "", esc(x))
                for x in sizes)
            rows.append('<dt>サイズ</dt><dd class="spec-sizes">%s</dd>' % chips)
        if colors:
            rows.append("<dt>カラー</dt><dd>%s</dd>" % esc(" / ".join(colors)))
        if gender:
            rows.append("<dt>対象</dt><dd>%s</dd>" % esc(gender))
        if batch:
            rows.append("<dt>バッチ</dt><dd>%s</dd>" % esc(batch))
        spec = ""
        if rows:
            note = ""
            if sizes or colors:
                note = ("サイズ・カラーは仕入元の出品情報です。"
                        + ("薄いサイズは在庫表が0のもの。" if zero & set(sizes) else "")
                        + "最新の在庫は購入ページで確認してください。")
            spec = ('<dl class="product-spec">' + "".join(rows) + "</dl>"
                    + ('<p class="spec-note">' + note + "</p>" if note else ""))

        jsonld = json.dumps({
            "@context": "https://schema.org",
            "@type": "Product",
            "name": title,
            "brand": {"@type": "Brand", "name": brand},
            "description": desc,
            "image": og_img or "",
            "offers": {
                "@type": "Offer",
                "priceCurrency": "JPY",
                "price": price_val or "0",
                "availability": "https://schema.org/InStock",
                "url": f"{DOMAIN}/products/{aid}"
            }
        }, ensure_ascii=False)

        html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} | PANDORA</title>
<meta name="description" content="{esc(desc)}">
<meta property="og:title" content="{esc(title)} | PANDORA">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:type" content="product">
<meta property="og:url" content="{DOMAIN}/products/{aid}">
{f'<meta property="og:image" content="{esc(og_img)}">' if og_img else ''}
<meta name="twitter:card" content="summary_large_image">
<link rel="canonical" href="{DOMAIN}/products/{aid}">
{FONTS}
<script>
/* 配色（明/暗）。描画前に適用するので head に置く。
   保存が無いときは OS の設定に従い、ボタンで選んだら以後そちらを優先する。 */
(function(){{
  var d=document.documentElement;
  function ap(t){{
    d.dataset.theme=t;
    var b=document.getElementById('theme-btn');
    if(b){{
      var k=(t==='dark');
      b.textContent=k?'☀️':'🌙';
      b.title=k?'明るい配色にする':'暗い配色にする';
      b.setAttribute('aria-label',b.title);
      b.setAttribute('aria-pressed',k?'true':'false');
    }}
  }}
  var t=null;
  try{{t=localStorage.getItem('pdra_theme');}}catch(e){{}}
  if(t!=='dark'&&t!=='light'){{
    t=(window.matchMedia&&matchMedia('(prefers-color-scheme:dark)').matches)?'dark':'light';
  }}
  ap(t);
  window.toggleTheme=function(){{
    var n=(d.dataset.theme==='dark')?'light':'dark';
    try{{localStorage.setItem('pdra_theme',n);}}catch(e){{}}
    ap(n);
  }};
  /* ボタンは head の時点では無いので、出てきてから見た目を合わせる */
  document.addEventListener('DOMContentLoaded',function(){{ap(d.dataset.theme||'light');}});
}})();
</script>
<link rel="stylesheet" href="/product.css">
<script type="application/ld+json">{jsonld}</script>
</head>
<body>
{NAV_HTML}
<div class="product-wrap">
  <div class="product-img">
    {f'<img src="{esc(img)}" alt="{esc(title)}" loading="eager" referrerpolicy="no-referrer">' if img else '<div class="noimag">NO IMAGE</div>'}
  </div>
  <div class="product-info">
    <div class="product-tags">
      {f'<a class="tag tag-brand" href="/catalog?brand={quote(brand)}">{esc(brand)}</a>' if brand else ''}
      {f'<a class="tag tag-type" href="/catalog?cat={quote(ptype)}">{esc(ptype)}</a>' if ptype else ''}
    </div>
    <h1 class="product-title">{esc(title)}</h1>
    {f'<div class="product-price">{price}</div>' if price else ''}
    {spec}
    {f'<a class="btn-primary{" oop" if buy.startswith("https://oopbuy.com/") else ""}" href="{esc(buy)}" target="_blank" rel="noopener">{"Oopbuyで見る →" if buy.startswith("https://oopbuy.com/") else "購入ページを見る →"}</a>' if buy else ''}
    {f'<a class="btn-secondary" href="{esc(qc)}" target="_blank" rel="noopener">QC写真を見る ({qc_label})</a>' if qc else ''}
    <a class="back-link" href="/catalog?cat={esc(ptype)}">&larr; {esc(ptype)} を全部見る</a>
  </div>
</div>
{FOOTER_HTML}
</body>
</html>"""
        write_html(out_dir / f"{aid}.html", html)
        made.add(aid)

    # 前回のビルドで作られ、今回は対象外になったページを消す。
    # 残すと sitemap に載らない孤立ページになり、ファイル数上限も無駄に圧迫する。
    # out_dir は build_static.py 専用の出力先で、中身は全て生成物。
    stale = [f for f in out_dir.glob("*.html") if f.stem not in made]
    for f in stale:
        f.unlink()
    if stale:
        print(f"  [products] 対象外になった古いページ {len(stale):,} 件を削除")

    print(f"  [products] {len(made)} ページ生成")
    return made

# ── 2. カテゴリページ ────────────────────────────────────────────────
def pick_featured(items, n=24):
    """カテゴリ/ブランドページの注目枠を選ぶ。品質モードとコスパモードを混ぜる。

    以前は gender の有無を第一キーに並べていた。しかし gender は
    Yupoo 36% / uufinds 13% しか持たないため、gender 付きの Yupoo 商品が
    24枠を埋め尽くし、uufinds（コスパモード）の商品が一切出なかった。
    カテゴリページの静的部分＝Googleが見る部分に、安価な選択肢が出ない状態。

    qc_photos で並べ替えるのも駄目で、これは uufinds にしか無い
    （Yupoo 0% / uufinds 100%）ので、逆に uufinds だけになる。

    どちらの指標も公平に使えないので、両モードから明示的に取る。
    枠の割り当てを変えたいときは下の n // 4 を変える。
    """
    ok = [q for q in items if q.get("image") and q["image"] != "null"] or list(items)
    ok.sort(key=lambda q: 0 if q.get("price_jpy") else 1)   # 価格のあるものを先に
    quality = [q for q in ok if q.get("source") != "uufinds"]
    budget  = [q for q in ok if q.get("source") == "uufinds"]
    take_b  = min(len(budget), n // 4)        # 24枠なら最大6枠をコスパモードに
    out = quality[: n - take_b] + budget[:take_b]
    return (out or ok)[:n]


def build_category_pages(products, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    from collections import defaultdict
    by_cat = defaultdict(list)
    for p in products:
        if p.get("type"):
            by_cat[p["type"]].append(p)

    CAT_DESC = {
        "SNEAKERS":"最新バッチのレプリカスニーカーを網羅。Nike、Jordan、Adidas、New Balanceなど人気モデルを厳選。",
        "HOODIES":"高品質レプリカのパーカー・フーディー。Supreme、Stussy、Palace、Off-Whiteなど。",
        "T-SHIRTS":"レプリカTシャツ。ストリートブランドからラグジュアリーまで幅広く取り揃え。",
        "JACKETS":"レプリカジャケット・コート。秋冬コレクション多数。",
        "JEANS":"レプリカジーンズ・デニムパンツ。Amiri、Purple Brand、Denim Tearsなど人気ブランドを厳選。",
        "PANTS":"レプリカパンツ・スウェット・ジョガーパンツ。",
        "SHORTS":"レプリカショーツ・ショートパンツ。",
        "SWEATERS":"レプリカスウェット・ニット・クルーネック。",
        "TOPS":"レプリカトップス・ベスト・ポロシャツ。",
        "SHIRTS":"レプリカシャツ・フランネル・ワークシャツ。",
        "BAGS":"レプリカバッグ・トート・バックパック。",
        "BELTS":"レプリカベルト。Louis Vuitton・Gucci・Hermesなど高級ブランドのベルトを厳選。",
        "ACCESSORIES":"レプリカアクセサリー・キャップ・ソックス。",
        "WALLETS":"レプリカ財布・長財布・コンパクトウォレット。Louis Vuitton・Dior・Goyardなど。",
        "CARDHOLDERS":"レプリカカードホルダー・カードケース・パスケース。薄型小型のカード収納アイテム。",
        "JEWELRY":"レプリカジュエリー・ネックレス・ブレスレット・リング。",
        "SCARVES":"レプリカスカーフ・ストール・シルクスカーフ。",
        "SUNGLASSES":"レプリカサングラス・アイウェア。",
        "BLANK":"無地・ブランクアイテム。プリントやロゴのないベース向けアイテムを取り揃え。",
    }

    count = 0
    for cat, items in by_cat.items():
        slug = slugify(cat)
        cat_dir = out_dir / slug
        cat_dir.mkdir(parents=True, exist_ok=True)
        desc = CAT_DESC.get(cat, f"PANDORAのレプリカ {cat} コレクション。厳選セラーから仕入れた高品質アイテム。")
        featured = pick_featured(items, 24)
        cards = "\n".join(make_card_html(p) for p in featured)
        gender_bar = gender_bar_html(featured)
        jsonld = json.dumps({
            "@context":"https://schema.org","@type":"CollectionPage",
            "name":f"{cat} レプリカ | PANDORA",
            "description":desc,
            "url":f"{DOMAIN}/category/{slug}/"
        }, ensure_ascii=False)
        html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(CAT_JA.get(cat,cat))} レプリカ — 厳選{len(items)}点 | PANDORA</title>
<meta name="description" content="{esc(desc[:150])}">
<meta property="og:title" content="{esc(CAT_JA.get(cat,cat))} レプリカ | PANDORA">
<meta property="og:description" content="{esc(desc[:150])}">
<meta property="og:type" content="website">
<meta property="og:url" content="{DOMAIN}/category/{slug}/">
<link rel="canonical" href="{DOMAIN}/category/{slug}/">
{FONTS}
<script>
/* 配色（明/暗）。描画前に適用するので head に置く。
   保存が無いときは OS の設定に従い、ボタンで選んだら以後そちらを優先する。 */
(function(){{
  var d=document.documentElement;
  function ap(t){{
    d.dataset.theme=t;
    var b=document.getElementById('theme-btn');
    if(b){{
      var k=(t==='dark');
      b.textContent=k?'☀️':'🌙';
      b.title=k?'明るい配色にする':'暗い配色にする';
      b.setAttribute('aria-label',b.title);
      b.setAttribute('aria-pressed',k?'true':'false');
    }}
  }}
  var t=null;
  try{{t=localStorage.getItem('pdra_theme');}}catch(e){{}}
  if(t!=='dark'&&t!=='light'){{
    t=(window.matchMedia&&matchMedia('(prefers-color-scheme:dark)').matches)?'dark':'light';
  }}
  ap(t);
  window.toggleTheme=function(){{
    var n=(d.dataset.theme==='dark')?'light':'dark';
    try{{localStorage.setItem('pdra_theme',n);}}catch(e){{}}
    ap(n);
  }};
  /* ボタンは head の時点では無いので、出てきてから見た目を合わせる */
  document.addEventListener('DOMContentLoaded',function(){{ap(d.dataset.theme||'light');}});
}})();
</script>
<style>{SHARED_CSS}{card_css()}
h1{{font-size:28px;font-weight:800;letter-spacing:-.015em;margin-bottom:6px}}
.sub{{font-size:13px;color:var(--muted2);margin-bottom:4px}}
.more-link{{display:inline-block;margin-top:28px;font-size:12px;font-weight:700;color:var(--accent-dark);border:1px solid var(--border2);padding:8px 18px;border-radius:23px}}
</style>
<script type="application/ld+json">{jsonld}</script>
</head>
<body>
{NAV_HTML}
<div class="wrap">
  <h1>{esc(CAT_JA.get(cat,cat))}</h1>
  <p class="sub">{esc(desc)}</p>
  <p class="sub">{len(items)}点のアイテム</p>
  {gender_bar}
  <div class="grid">{cards}</div>
  <a class="more-link" href="/catalog?cat={esc(cat)}">全{len(items)}点を見る &rarr;</a>
</div>
{FOOTER_HTML}
{GENDER_FILTER_JS if gender_bar else ''}
</body>
</html>"""
        write_html(cat_dir / "index.html", html)
        count += 1
    print(f"  [category] {count} ページ生成")

# ── 2.5 人気商品ページ /popular/ ──────────────────────────────────────
def build_popular_page(products, out_dir):
    """
    /popular/ - 人気商品ページ
    - /api/popular?limit=100 から動的にデータ取得 (D1 経由)
    - フォールバック: lookup を使って候補商品を出す
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    desc = "PANDORAでクリック数の多い人気商品ランキング。リアルタイム集計（過去のクリック数ベース）。"
    html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>人気商品ランキング | PANDORA</title>
<meta name="description" content="{esc(desc[:150])}">
<meta property="og:title" content="人気商品ランキング | PANDORA">
<meta property="og:description" content="{esc(desc[:150])}">
<link rel="canonical" href="{DOMAIN}/popular/">
{FONTS}
<script>
/* 配色（明/暗）。描画前に適用するので head に置く。
   保存が無いときは OS の設定に従い、ボタンで選んだら以後そちらを優先する。 */
(function(){{
  var d=document.documentElement;
  function ap(t){{
    d.dataset.theme=t;
    var b=document.getElementById('theme-btn');
    if(b){{
      var k=(t==='dark');
      b.textContent=k?'☀️':'🌙';
      b.title=k?'明るい配色にする':'暗い配色にする';
      b.setAttribute('aria-label',b.title);
      b.setAttribute('aria-pressed',k?'true':'false');
    }}
  }}
  var t=null;
  try{{t=localStorage.getItem('pdra_theme');}}catch(e){{}}
  if(t!=='dark'&&t!=='light'){{
    t=(window.matchMedia&&matchMedia('(prefers-color-scheme:dark)').matches)?'dark':'light';
  }}
  ap(t);
  window.toggleTheme=function(){{
    var n=(d.dataset.theme==='dark')?'light':'dark';
    try{{localStorage.setItem('pdra_theme',n);}}catch(e){{}}
    ap(n);
  }};
  /* ボタンは head の時点では無いので、出てきてから見た目を合わせる */
  document.addEventListener('DOMContentLoaded',function(){{ap(d.dataset.theme||'light');}});
}})();
</script>
<style>{SHARED_CSS}{card_css()}
h1{{font-size:28px;font-weight:800;letter-spacing:-.015em;margin-bottom:6px}}
.sub{{font-size:13px;color:var(--muted2);margin-bottom:4px}}
.rank{{position:absolute;top:8px;left:8px;background:var(--accent);color:var(--on-accent);font-size:14px;font-weight:800;width:32px;height:32px;border-radius:50%;display:flex;align-items:center;justify-content:center;z-index:2;box-shadow:0 2px 6px rgba(0,0,0,.18)}}
.rank.top1{{background:#FFD700;color:#3a2e00}}   /* 9.5:1 */
.rank.top2{{background:#C0C0C0;color:#262626}}   /* 8.3:1 */
.rank.top3{{background:#CD7F32;color:#2b1a08}}   /* 5.3:1（白だと 3.14:1 だった）*/
.click-badge{{position:absolute;top:8px;right:8px;background:rgba(0,0,0,.7);color:#fff;font-size:10px;font-weight:700;padding:3px 8px;border-radius:999px;z-index:2}}
.card{{position:relative}}
.brb{{top:auto;bottom:7px;left:auto;right:7px;max-width:62%}}
.empty{{text-align:center;padding:80px 24px;color:var(--muted)}}
.empty h2{{font-size:20px;margin-bottom:12px;color:var(--muted2)}}
.period-tabs{{display:flex;gap:8px;margin:10px 0 14px;flex-wrap:wrap}}
.ptab{{font-size:12px;font-weight:800;letter-spacing:1px;padding:7px 16px;border-radius:999px;border:1px solid var(--border);background:var(--s1);color:var(--muted2);cursor:pointer;transition:.15s}}
.ptab:hover{{background:var(--s2)}}
.ptab.active{{background:var(--accent);color:var(--on-accent);border-color:var(--accent2)}}
</style>
</head>
<body>
{NAV_HTML}
<div class="wrap">
  <h1>人気商品ランキング</h1>
  <p class="sub">pt = 購入ボタンと QC写真ボタンが押された回数の合計です。</p>
  <div class="period-tabs" id="period-tabs">
    <button class="ptab active" data-period="all">全期間</button>
    <button class="ptab" data-period="today">今日</button>
    <button class="ptab" data-period="week">今週</button>
    <button class="ptab" data-period="month">今月</button>
  </div>
  <p class="sub" id="status">読み込み中...</p>
  <div class="grid" id="popular-grid"></div>
</div>
{FOOTER_HTML}
<script>
const POP_LOOKUP = {{ data: null }};
async function getLookup(){{
  if(POP_LOOKUP.data) return POP_LOOKUP.data;
  const r = await fetch('/data/popular-lookup.json');
  POP_LOOKUP.data = await r.json();
  return POP_LOOKUP.data;
}}
async function renderPopular(period){{
  const grid = document.getElementById('popular-grid');
  const status = document.getElementById('status');
  status.textContent = '読み込み中...';
  grid.innerHTML = '';
  try {{
    const [popRes, byId] = await Promise.all([
      fetch('/api/popular?limit=100&period=' + encodeURIComponent(period)),
      getLookup(),
    ]);
    if(!popRes.ok) throw new Error('popular api failed');
    const pop = await popRes.json();

    if(!pop.items || pop.items.length === 0){{
      const noData = period === 'all' ? 'まだクリックデータがありません' : 'この期間のクリックデータがまだありません';
      grid.innerHTML = '<div class="empty" style="grid-column:1/-1"><h2>' + noData + '</h2><p>カタログから商品を見て、購入・QCリンクをクリックするとランキングに反映されます。</p></div>';
      status.textContent = '';
      return;
    }}

    status.textContent = '集計件数: ' + pop.items.length + '件';

    let html = '';
    // 画像の alt。98枚すべてが alt="" だった（2026-12-13 の監査）。
    const escAttr = v => String(v == null ? '' : v).replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
    pop.items.forEach((row, idx) => {{
      const id = row.yupoo_id;
      const item = byId[id];
      if(!item) return;
      const rank = idx + 1;
      const rankClass = rank === 1 ? 'top1' : rank === 2 ? 'top2' : rank === 3 ? 'top3' : '';
      const img = item.i || '';
      const img_abs = img.startsWith('http') || img.startsWith('/') ? img : ('/' + img);
      const title = item.t || '';
      const price = item.p ? '¥' + Number(item.p).toLocaleString() : '';
      const buy = item.k || '#';
      // 行き先が Oopbuy のときだけ「Oopbuy」とマークを出す（make_card_html と同じ規則）
      const buyCls = buy.startsWith('https://oopbuy.com/') ? 'btn-buy oop' : 'btn-buy';
      const buyTxt = buy.startsWith('https://oopbuy.com/') ? 'Oopbuy' : '購入';
      const qc = item.y || '#';
      const brand = item.b || '';
      const total = (row.clicks || 0) + (row.qc_clicks || 0);
      html += '<div class="card" data-yupoo="' + id + '">'
        + '<span class="rank ' + rankClass + '">' + rank + '</span>'
        + '<span class="click-badge">' + total + ' pt</span>'
        + '<div class="card-ph">'
        +   (img ? '<img class="card-img" src="' + img_abs + '" alt="' + escAttr(title) + '" loading="lazy" referrerpolicy="no-referrer">' : '<div class="card-noimag">NO IMAGE</div>')
        +   (brand ? '<div class="brb">' + brand + '</div>' : '')
        + '</div>'
        + '<div class="card-body">'
        +   '<div class="card-title">' + title + '</div>'
        +   (price ? '<div class="card-num"><div class="card-price">'
        +              '<span>¥</span>' + price.replace('¥','') + '</div></div>' : '')
        +   '<div class="card-actions">'
        +     '<a class="' + buyCls + '" href="' + buy + '" target="_blank" rel="noopener">' + buyTxt + '</a>'
        +     '<a class="btn-qc" href="' + qc + '" target="_blank" rel="noopener"'
        +       ' title="QC写真を見る" aria-label="QC写真を見る">'
        +       '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8"'
        +       ' aria-hidden="true"><circle cx="6.5" cy="6.5" r="4.5"/>'
        +       '<line x1="10" y1="10" x2="14" y2="14"/></svg>QC</a>'
        +   '</div>'
        + '</div>'
        + '</div>';
    }});
    grid.innerHTML = html || '<div class="empty" style="grid-column:1/-1"><h2>表示できる商品がありません</h2></div>';
  }} catch(e) {{
    console.error(e);
    grid.innerHTML = '<div class="empty" style="grid-column:1/-1"><h2>データを取得できませんでした</h2><p>D1データベースが未設定の可能性があります。</p></div>';
    status.textContent = '';
  }}
}}
(function(){{
  const tabs = document.getElementById('period-tabs');
  tabs.addEventListener('click', (e) => {{
    const btn = e.target.closest('.ptab');
    if(!btn) return;
    tabs.querySelectorAll('.ptab').forEach(b => b.classList.toggle('active', b === btn));
    renderPopular(btn.dataset.period);
  }});
  renderPopular('all');
}})();
</script>
</body>
</html>"""
    write_html(out_dir / "index.html", html)
    print(f"  [popular] /popular/ ページ生成")


# ── 3. ブランドページ ────────────────────────────────────────────────
# ブランド一覧の先頭に、カード付きで出すブランドの数。
# セラー一覧は37社ぜんぶをセクションにできたが、ブランドは116ある。
# 全部カードにすると 580枚・800KB を超え、ページ高も 5万px になる。
# **上位だけカードにして、残りは頭文字の一覧で引かせる。**
BRAND_SECTIONS = 8


def build_brand_pages(products, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    from collections import defaultdict
    by_brand = defaultdict(list)
    for p in products:
        if p.get("brand"):
            by_brand[p["brand"]].append(p)

    # ── ブランド一覧（/brand/） ──
    #
    # 2026-12-19 まで **ここが 404 だった**。/brand/<slug>/ は116枚あるのに
    # 索引が無く、Cloudflare は無いファイルにトップページの HTML を 200 で
    # 返すので、壊れていることに気づけなかった。実際ブランドページへの
    # リンクは /luxury/ からの27本しか無く、89ブランドはどこからも辿れなかった。
    #
    # 件数は**この関数の by_brand から出す**。ブランドページ自身と同じ辞書なので、
    # 一覧に「1,897点」と書いてページを開いたら違った、が起こらない。
    ranked = sorted(by_brand.items(), key=lambda kv: (-len(kv[1]), kv[0].upper()))

    # "Other" は屋号ではなく「どれにも当てはまらなかったもの」の置き場。
    # セラー一覧から "uufinds"（出どころであって業者名ではない）を外したのと
    # 同じ理由で、**目立つ枠には出さない**。ページはあるので下の一覧には出す。
    secs = []
    for name, items in [kv for kv in ranked if kv[0] != "Other"][:BRAND_SECTIONS]:
        cards = "\n".join(make_card_html(q) for q in pick_featured(items, SELLER_CARDS))
        secs.append(f"""<section class="brand-sec">
  <div class="brand-head">
    <div class="brand-name">{esc(name)}</div>
    <div class="brand-meta">{esc(brand_meta_line(items))}</div>
    <a class="brand-more" href="/brand/{slugify(name)}/">このブランドを見る &rarr;</a>
  </div>
  <div class="grid">{cards}</div>
</section>""")

    # 頭文字ごとの一覧。**116ブランド全部**をここに出す。
    groups = {}
    for name in sorted(by_brand, key=lambda b: b.upper()):
        head = name[0].upper()
        groups.setdefault(head if (head.isascii() and head.isalpha()) else "#",
                          []).append(name)
    letters = [chr(c) for c in range(65, 91)] + (["#"] if "#" in groups else [])

    def _aid(letter):
        return "num" if letter == "#" else letter

    # その文字のブランドが無いときはリンクにしない。押しても何も起きない
    # 飛び先を出さないのは、性別の絞り込みバー（2026-12-19）と同じ考え。
    bar = "".join(
        f'<a class="az-btn" href="#az-{_aid(L)}">{L}</a>' if L in groups
        else f'<span class="az-btn off" aria-hidden="true">{L}</span>'
        for L in letters)

    blocks = []
    for L in letters:
        if L not in groups:
            continue
        lis = "".join(
            f'<a class="az-item" href="/brand/{slugify(b)}/">{esc(b)}'
            f'<span class="az-n">{len(by_brand[b]):,}</span></a>'
            for b in groups[L])
        blocks.append(f'<div class="az-group" id="az-{_aid(L)}">'
                      f'<div class="az-letter">{L}</div>'
                      f'<div class="az-list">{lis}</div></div>')

    n_brand = len(by_brand)
    n_item  = sum(len(v) for v in by_brand.values())
    desc = (f"PANDORA が掲載している {n_brand} ブランドの一覧。合計 {n_item:,} 点。"
            f"頭文字から引けます。")
    html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ブランド一覧 — {n_brand}ブランド | PANDORA</title>
<meta name="description" content="{esc(desc[:150])}">
<link rel="canonical" href="{DOMAIN}/brand/">
{FONTS}
{SELLER_THEME_JS}
<style>{SHARED_CSS}{card_css()}{_INDEX_HEAD_CSS}{_section_css("brand")}{BRAND_INDEX_CSS}</style>
</head>
<body>
{NAV_HTML}
<div class="wrap">
  <h1>ブランド一覧</h1>
  <p class="sub">{esc(desc)}</p>
  <div class="az-bar">{bar}</div>
  <h2 class="sec-h2">掲載点数の多いブランド</h2>
  {"".join(secs)}
  <h2 class="sec-h2">すべてのブランド（{n_brand}）</h2>
  {"".join(blocks)}
  <a class="more-link" href="/catalog">全カタログへ</a>
</div>
{FOOTER_HTML}
</body>
</html>"""
    write_html(out_dir / "index.html", html)

    count = 0
    for brand, items in by_brand.items():
        slug = slugify(brand)
        b_dir = out_dir / slug
        b_dir.mkdir(parents=True, exist_ok=True)
        desc = f"{brand} のレプリカアイテム一覧。PANDORAが厳選したセラーから{len(items)}点を掲載。"
        featured = pick_featured(items, 24)
        cards = "\n".join(make_card_html(p, cat_attr=True) for p in featured)
        gender_bar = gender_bar_html(featured)
        cat_bar    = cat_bar_html(featured)
        html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(brand)} レプリカ | PANDORA</title>
<meta name="description" content="{esc(desc[:150])}">
<link rel="canonical" href="{DOMAIN}/brand/{slug}/">
{FONTS}
<script>
/* 配色（明/暗）。描画前に適用するので head に置く。
   保存が無いときは OS の設定に従い、ボタンで選んだら以後そちらを優先する。 */
(function(){{
  var d=document.documentElement;
  function ap(t){{
    d.dataset.theme=t;
    var b=document.getElementById('theme-btn');
    if(b){{
      var k=(t==='dark');
      b.textContent=k?'☀️':'🌙';
      b.title=k?'明るい配色にする':'暗い配色にする';
      b.setAttribute('aria-label',b.title);
      b.setAttribute('aria-pressed',k?'true':'false');
    }}
  }}
  var t=null;
  try{{t=localStorage.getItem('pdra_theme');}}catch(e){{}}
  if(t!=='dark'&&t!=='light'){{
    t=(window.matchMedia&&matchMedia('(prefers-color-scheme:dark)').matches)?'dark':'light';
  }}
  ap(t);
  window.toggleTheme=function(){{
    var n=(d.dataset.theme==='dark')?'light':'dark';
    try{{localStorage.setItem('pdra_theme',n);}}catch(e){{}}
    ap(n);
  }};
  /* ボタンは head の時点では無いので、出てきてから見た目を合わせる */
  document.addEventListener('DOMContentLoaded',function(){{ap(d.dataset.theme||'light');}});
}})();
</script>
<style>{SHARED_CSS}{card_css()}
h1{{font-size:28px;font-weight:800;letter-spacing:-.015em;margin-bottom:6px}}
.sub{{font-size:13px;color:var(--muted2);margin-bottom:4px}}
.more-link{{display:inline-block;margin-top:28px;font-size:12px;font-weight:700;color:var(--accent-dark);border:1px solid var(--border2);padding:8px 18px;border-radius:23px}}
</style>
</head>
<body>
{NAV_HTML}
<div class="wrap">
  <h1>{esc(brand)}</h1>
  <p class="sub">{esc(desc)}</p>
  {cat_bar}
  {gender_bar}
  <div class="grid">{cards}</div>
  <a class="more-link" href="/catalog?brand={quote(brand)}">{esc(brand)}をすべて見る（セラー別に絞込可） &rarr;</a>
  <a class="more-link" href="/catalog" style="margin-left:8px">全カタログへ</a>
</div>
{FOOTER_HTML}
{GENDER_FILTER_JS if (gender_bar or cat_bar) else ''}
</body>
</html>"""
        write_html(b_dir / "index.html", html)
        count += 1
    print(f"  [brand] 一覧1ページ + {count} ブランド生成（合計 {n_item:,} 点）")

# ── 3.5 セラー別ページ ───────────────────────────────────────────────
#
# uufinds の /vdSettlement（HTML の title は "Yupoo store"）に当たるもの。
# 向こうは1セクションに「セラー名 / Item 件数 / QC 枚数 / FOLLOW /
# BROWSE SHOP / 商品5枚の帯」を出している。こちらで**埋まらないのは3つ**:
#   * QC 枚数 … qc_photos は seller=="uufinds" の 2,020件にしか無い。
#               yupoo の36業者は1件も持たないので全部 0 になる。出さない
#   * FOLLOW  … 静的サイトなのでアカウントも状態も無い
#   * 販売数  … 持っていない
# 代わりに、持っているデータだけから「何屋か」を出す（seller_profile）。
# godmall=バッグ72%、repsmaster=スニーカーほぼ専門、baymaxsocks=靴下で
# 中央値816円、のように業者の性格がはっきり出るので、QC枚数より効く。
#
# **肩書きを手書きの表にしないこと。** 36業者ぶん手で書くと、商品が増えた
# ときに黙って古くなる。必ず products.json から算出する。

SELLER_CARDS = 5    # 1セクションに出す枚数。PC の .grid は5列固定なので1行ぴったり

# セラー名そのものは屋号（godmall / 2335499519 / wholesale9696）で、
# 日本語の利用者には意味が無い。表示は「屋号 + 算出した肩書き」の2段にする。

def seller_profile(items):
    """セラー1業者の性格を products.json から算出する。手書きの表は作らない。"""
    from collections import Counter
    n  = len(items)
    ty = Counter(p["type"] for p in items if p.get("type"))
    pr = sorted(p["price_jpy"] for p in items if p.get("price_jpy"))
    brands = {p["brand"] for p in items if p.get("brand")}
    head = ""
    if ty:
        t1, c1 = ty.most_common(1)[0]
        share = c1 / n if n else 0
        if share >= 0.8:
            head = f"{CAT_JA.get(t1, t1)}専門"
        elif share >= 0.5:
            head = f"{CAT_JA.get(t1, t1)}中心（{round(share * 100)}%）"
        else:
            head = "・".join(CAT_JA.get(t, t) for t, _ in ty.most_common(2)) + "が中心"
    return {
        "n": n, "head": head,
        "median": (pr[len(pr) // 2] if pr else None),
        "brands": len(brands), "cats": len(ty),
        "top": ty.most_common(3),
    }


def seller_meta_line(pf):
    """セクションの見出しに出す1行。QC枚数の代わりになるもの。"""
    bits = [f"{pf['n']:,}点"]
    if pf["head"]:
        bits.append(pf["head"])
    if pf["median"]:
        bits.append(f"中央値 {pf['median']:,}円")
    bits.append(f"{pf['brands']}ブランド")
    return " ・ ".join(bits)



def brand_meta_line(items):
    """ブランドのセクション見出しに出す1行。seller_profile をそのまま使う。

    seller_meta_line との違いは最後の1つだけ。あちらは「何ブランド扱うか」を
    出すが、ブランドのページでそれは常に 1 になる。代わりに**何社のセラーが
    そのブランドを扱っているか**を出す。1社しか無いときは書かない
    （「1セラー」は情報量が無いうえ、少なく見える）。
    """
    pf   = seller_profile(items)
    bits = [f"{pf['n']:,}点"]
    if pf["head"]:
        bits.append(pf["head"])
    if pf["median"]:
        bits.append(f"中央値 {pf['median']:,}円")
    sellers = {p["seller"] for p in items if p.get("seller")}
    if len(sellers) > 1:
        bits.append(f"{len(sellers)}セラー")
    return " ・ ".join(bits)

# 配色の切り替え。既存の生成ページ10箇所にも同じものが inline で入っているが、
# それらを書き換えると商品ページ 19,217枚が全部差分になるので触っていない。
# 新しいページ（セラー一覧・セラー個別）はこの1つを使う。
SELLER_THEME_JS = """<script>
(function(){
  var d=document.documentElement;
  function ap(t){
    d.dataset.theme=t;
    var b=document.getElementById('theme-btn');
    if(b){
      var k=(t==='dark');
      b.textContent=k?'\\u2600\\ufe0f':'\\ud83c\\udf19';
      b.title=k?'\\u660e\\u308b\\u3044\\u914d\\u8272\\u306b\\u3059\\u308b':'\\u6697\\u3044\\u914d\\u8272\\u306b\\u3059\\u308b';
      b.setAttribute('aria-label',b.title);
      b.setAttribute('aria-pressed',k?'true':'false');
    }
  }
  var t=null;
  try{t=localStorage.getItem('pdra_theme');}catch(e){}
  if(t!=='dark'&&t!=='light'){
    t=(window.matchMedia&&matchMedia('(prefers-color-scheme:dark)').matches)?'dark':'light';
  }
  ap(t);
  window.toggleTheme=function(){
    var n=(d.dataset.theme==='dark')?'light':'dark';
    try{localStorage.setItem('pdra_theme',n);}catch(e){}
    ap(n);
  };
  document.addEventListener('DOMContentLoaded',function(){ap(d.dataset.theme||'light');});
})();
</script>"""

# セクションの見た目。素の px で書いてよい（write_html が fluidize_html を通す）。
# スマホでは .grid が2列になるので、3枚目以降を畳んで1行に収める。
# そうしないと 36業者 x 3行 = 108行の帯になる。
# 一覧ページの共通部分。/seller/ と /brand/ は「見出し＋数行の説明＋カード数枚」の
# セクションを縦に積む、同じ形のページ。**写し取らないこと。** 同じものを2箇所に
# 置くと、片方だけ直して同じ見た目のはずの2ページが黙ってずれる（CLAUDE.md の
# 「同じ正規表現が3ファイルに写してあった」事故と同じ筋）。
# クラス名だけ差し替えて使う。
_INDEX_HEAD_CSS = """
h1{font-size:28px;font-weight:800;letter-spacing:-.015em;margin-bottom:6px}
.sub{font-size:13px;color:var(--muted2);margin-bottom:18px}
.more-link{display:inline-block;margin-top:28px;font-size:12px;font-weight:700;
  color:var(--accent-dark);border:1px solid var(--border2);padding:8px 18px;border-radius:23px}
"""


def _section_css(prefix):
    """セクション1本の体裁。prefix は seller / brand。

    スマホで3枚目以降を畳むのは、PC の .grid が5列固定だから。
    390px に5枚並べると1枚 70px になって何も読めない。
    """
    return """
.%(p)s-sec{margin:0 0 34px}
.%(p)s-head{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;
  padding-bottom:8px;border-bottom:1px solid var(--border2)}
.%(p)s-name{font-size:17px;font-weight:800;letter-spacing:-.01em;color:var(--text)}
.%(p)s-meta{font-size:12px;color:var(--muted2);flex:1 1 auto}
.%(p)s-more{font-size:12px;font-weight:700;color:var(--accent-dark);white-space:nowrap}
@media(max-width:767.98px){
  .%(p)s-sec{margin-bottom:24px}
  .%(p)s-sec .grid>*:nth-child(n+3){display:none}
}
""" % {"p": prefix}


SELLER_CSS = _INDEX_HEAD_CSS + _section_css("seller")

# ブランド一覧だけが使うもの。116ブランドあるので、頭文字で引ける一覧を足す。
# **その文字のブランドが無いときはボタンにしない**（.off）。押しても何も
# 起きない飛び先を出さないのは、性別の絞り込みバー（2026-12-19）と同じ考え。
BRAND_INDEX_CSS = """
.az-bar{display:flex;flex-wrap:wrap;gap:4px;margin:0 0 20px;padding-bottom:14px;
  border-bottom:1px solid var(--border2)}
.az-btn{font-size:11px;font-weight:800;min-width:24px;height:24px;display:flex;
  align-items:center;justify-content:center;border-radius:5px;padding:0 5px;
  border:1px solid var(--border2);color:var(--accent-dark);background:var(--s1)}
.az-btn:hover{background:var(--accent);color:var(--on-accent);border-color:var(--accent)}
.az-btn.off{color:var(--muted);border-color:transparent;background:transparent}
.az-group{margin:0 0 16px;scroll-margin-top:84px}
.az-letter{font-size:13px;font-weight:800;color:var(--muted2);letter-spacing:.08em;
  margin-bottom:7px}
.az-list{display:flex;flex-wrap:wrap;gap:6px}
.az-item{font-size:12px;font-weight:700;color:var(--text);background:var(--s1);
  border:1px solid var(--border);border-radius:999px;padding:5px 12px}
.az-item:hover{border-color:var(--accent);color:var(--accent-dark)}
.az-n{font-weight:600;color:var(--muted2);margin-left:5px}
.sec-h2{font-size:15px;font-weight:800;letter-spacing:-.01em;margin:34px 0 14px}
"""


def build_seller_pages(products, out_dir):
    """セラー一覧（36セクション）1枚と、セラーごとのページ36枚を作る。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    from collections import defaultdict
    by_seller = defaultdict(list)
    for p in products:
        s = p.get("seller")
        # "uufinds" はセラーではなく出どころ（後から合流した 2,020件）。
        # 業者の屋号ではないので一覧に出さない。
        if s and s != "uufinds":
            by_seller[s].append(p)

    ranked = sorted(by_seller.items(), key=lambda kv: -len(kv[1]))

    # ── セラー一覧（/seller/） ──
    secs = []
    for name, items in ranked:
        slug = slugify(name)
        pf   = seller_profile(items)
        cards = "\n".join(make_card_html(p) for p in pick_featured(items, SELLER_CARDS))
        secs.append(f"""<section class="seller-sec">
  <div class="seller-head">
    <div class="seller-name">{esc(name)}</div>
    <div class="seller-meta">{esc(seller_meta_line(pf))}</div>
    <a class="seller-more" href="/seller/{slug}/">この業者を見る &rarr;</a>
  </div>
  <div class="grid">{cards}</div>
</section>""")

    total = sum(len(v) for v in by_seller.values())
    desc  = (f"PANDORA が掲載している仕入れ業者 {len(ranked)} 社の一覧。"
             f"合計 {total:,} 点。業者ごとに取扱カテゴリと価格帯が違います。")
    html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>セラー一覧 — {len(ranked)}社 | PANDORA</title>
<meta name="description" content="{esc(desc[:150])}">
<link rel="canonical" href="{DOMAIN}/seller/">
{FONTS}
{SELLER_THEME_JS}
<style>{SHARED_CSS}{card_css()}{SELLER_CSS}</style>
</head>
<body>
{NAV_HTML}
<div class="wrap">
  <h1>セラー一覧</h1>
  <p class="sub">{esc(desc)}</p>
  {"".join(secs)}
  <a class="more-link" href="/sellers/">優秀セラーリスト（評価順）へ</a>
  <a class="more-link" href="/catalog" style="margin-left:8px">全カタログへ</a>
</div>
{FOOTER_HTML}
</body>
</html>"""
    write_html(out_dir / "index.html", html)

    # ── セラーごとのページ（/seller/<slug>/） ──
    count = 0
    for name, items in ranked:
        slug  = slugify(name)
        s_dir = out_dir / slug
        s_dir.mkdir(parents=True, exist_ok=True)
        pf    = seller_profile(items)
        cards = "\n".join(make_card_html(p) for p in pick_featured(items, 24))
        tops  = "・".join(f"{CAT_JA.get(t, t)} {c:,}点" for t, c in pf["top"])
        d2 = (f"仕入れ業者 {name} の取扱商品 {pf['n']:,} 点。{pf['head']}。"
              f"主な内訳は {tops}。")
        html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(name)} の取扱商品 — {pf['n']:,}点 | PANDORA</title>
<meta name="description" content="{esc(d2[:150])}">
<link rel="canonical" href="{DOMAIN}/seller/{slug}/">
{FONTS}
{SELLER_THEME_JS}
<style>{SHARED_CSS}{card_css()}{SELLER_CSS}</style>
</head>
<body>
{NAV_HTML}
<div class="wrap">
  <h1>{esc(name)}</h1>
  <p class="sub">{esc(seller_meta_line(pf))}<br>{esc(f"主な内訳は {tops}。" if tops else "")}</p>
  <div class="grid">{cards}</div>
  <a class="more-link" href="/catalog?seller={quote(name)}">{esc(name)}の商品をすべて見る &rarr;</a>
  <a class="more-link" href="/seller/" style="margin-left:8px">セラー一覧へ</a>
</div>
{FOOTER_HTML}
</body>
</html>"""
        write_html(s_dir / "index.html", html)
        count += 1
    print(f"  [seller] 一覧1ページ + {count} 業者ページ生成（合計 {total:,} 点）")

# ── 3.6 優秀セラーリスト（/sellers/） ────────────────────────────────
#
# **/seller/ とは別物。** あちらは「在庫を持つ36業者」を products.json から
# 算出した一覧で、こちらは**利用者が手で付けた評価**（品質・価格・総合）の順位表。
# 評価は算出できない。出どころは data/seller-ratings.json ただ1つで、
# import_seller_ratings.py が xlsx から作る。
#
# **JSON が無ければ何も作らない。** 評価は利用者の判断なので、ここに既定値を
# 書くと「まだ評価していない業者」が「評価済み」に見える。先に HTML だけ要る
# ときは、JSON を置かずにこのまま回せばよい（/sellers/ が出来ないだけ）。
#
# 載っている100社のうち PANDORA が在庫を持つのは34社。残り66社は商品ページが
# 無いので Yupoo へ外に出す。**在庫がある業者だけに絞らないこと** —— 順位表と
# しての価値は「買っていい業者/避ける業者」が全部載っていることにある。
RATINGS_JSON = "data/seller-ratings.json"

SRK_TYPE_JA = {"apparel": "アパレル", "shoes": "スニーカー", "bags": "バッグ・小物"}

# 素の px で書いてよい（write_html が fluidize_html を通す）。
# 見出し部分は /seller/ /brand/ と同じ _INDEX_HEAD_CSS を使い回す。写さない。
SELLERS_RANK_CSS = _INDEX_HEAD_CSS + """
.srk-filter{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 18px}
.srk-chip{font-size:12px;font-weight:700;color:var(--text);background:var(--s1);
  border:1px solid var(--border);border-radius:999px;padding:6px 14px;cursor:pointer}
.srk-chip[aria-pressed="true"]{background:var(--accent);color:var(--on-accent);
  border-color:var(--accent)}
.srk-list{display:flex;flex-direction:column;gap:10px}
.srk-row{display:flex;gap:12px;align-items:flex-start;padding:13px 14px;
  background:var(--s1);border:1px solid var(--border);border-radius:12px}
.srk-rank{font-size:15px;font-weight:800;color:var(--muted2);min-width:26px;
  text-align:right;padding-top:3px;font-variant-numeric:tabular-nums}
.srk-main{flex:1 1 auto;min-width:0}
.srk-head{display:flex;align-items:baseline;gap:7px;flex-wrap:wrap}
.srk-name{font-size:15px;font-weight:800;letter-spacing:-.01em;color:var(--text)}
.srk-cat{font-size:11px;font-weight:700;color:var(--accent-dark);
  border:1px solid var(--border2);border-radius:999px;padding:2px 9px}
.srk-note{font-size:12px;line-height:1.7;color:var(--muted2);margin:6px 0 0}
.srk-links{display:flex;flex-wrap:wrap;gap:12px;margin-top:8px}
.srk-links a{font-size:12px;font-weight:700;color:var(--accent-dark)}
.srk-links a.out{color:var(--muted2)}
.srk-score{flex:0 0 auto;min-width:104px}
.srk-total{font-size:22px;font-weight:800;letter-spacing:-.02em;text-align:center;
  color:var(--accent-dark);line-height:1.1;font-variant-numeric:tabular-nums}
.srk-total small{display:block;font-size:10px;font-weight:700;color:var(--muted2);
  letter-spacing:.04em;margin-top:1px}
.srk-sub{margin-top:8px;display:flex;flex-direction:column;gap:5px}
.srk-kv{display:flex;align-items:center;gap:5px;font-size:10px;font-weight:700;
  color:var(--muted2)}
.srk-kv b{font-weight:800;color:var(--text);font-variant-numeric:tabular-nums}
.srk-meter{flex:1 1 auto;height:3px;border-radius:999px;background:var(--border2);
  overflow:hidden;min-width:44px}
.srk-meter i{display:block;height:3px;border-radius:999px;background:var(--accent)}
.srk-empty{font-size:13px;color:var(--muted2);padding:18px 2px}
@media(max-width:767.98px){
  .srk-row{padding:11px 12px;gap:9px}
  .srk-rank{min-width:20px;font-size:13px}
  .srk-score{min-width:84px}
  .srk-total{font-size:19px}
  .srk-note{font-size:11px;line-height:1.65}
}
"""

# 絞り込みは1行だけ。並べ替えは付けない（順位表なので順番そのものが中身）。
SRK_JS = """<script>
(function(){
  var bar=document.getElementById('srk-filter');
  if(!bar)return;
  var rows=[].slice.call(document.querySelectorAll('.srk-row'));
  var out=document.getElementById('srk-none');
  bar.addEventListener('click',function(e){
    var b=e.target.closest('.srk-chip');
    if(!b)return;
    var t=b.dataset.t||'';
    [].forEach.call(bar.querySelectorAll('.srk-chip'),function(x){
      x.setAttribute('aria-pressed',x===b?'true':'false');
    });
    var n=0;
    rows.forEach(function(r){
      var ok=(!t||r.dataset.t===t);
      r.style.display=ok?'':'none';
      if(ok)n++;
    });
    if(out)out.style.display=n?'none':'';
  });
})();
</script>"""


def _srk_meter(label, v):
    """品質・価格の1行。評価が無いときは棒を出さない（0点に見えるため）。"""
    if v is None:
        return f'<div class="srk-kv">{label} <b>—</b></div>'
    w = max(0, min(100, v))
    return (f'<div class="srk-kv">{label} <b>{v}</b>'
            f'<span class="srk-meter"><i style="width:{w}%"></i></span></div>')


def build_sellers_ranking(products, out_dir):
    """評価順のセラー順位表（/sellers/）。data/seller-ratings.json が正本。"""
    src = ROOT / RATINGS_JSON
    if not src.exists():
        print(f"  [sellers] {RATINGS_JSON} が無いので作らない"
              f"（python import_seller_ratings.py <xlsx> で作る）")
        return
    rows = json.loads(src.read_text(encoding="utf-8")).get("sellers", [])
    if not rows:
        print("  [sellers] 評価が0件なので作らない")
        return

    from collections import Counter
    have = Counter(p["seller"] for p in products
                   if p.get("seller") and p["seller"] != "uufinds")

    # 同じ Yupoo を指す行は xlsx 側の取り違え。黙って同じページへ飛ばさない。
    dups = [s for s, c in Counter(r["slug"] for r in rows if r["slug"]).items() if c > 1]

    items, linked = [], 0
    for i, r in enumerate(rows, 1):
        n = have.get(r["slug"], 0)
        links = []
        if n:
            linked += 1
            links.append(f'<a href="/seller/{r["slug"]}/">'
                         f'PANDORA の取扱 {n:,}点 &rarr;</a>')
        if r.get("yupoo"):
            # 他社サイト。評価は PANDORA のものなので nofollow で外に出す。
            links.append(f'<a class="out" href="{esc(r["yupoo"])}" target="_blank" '
                         f'rel="nofollow noopener">Yupoo &nearr;</a>')
        cat = (f'<span class="srk-cat">{esc(r["cat"])}</span>' if r.get("cat") else "")
        tot = (f'{r["total"]}' if r.get("total") is not None else "—")
        items.append(f"""<li class="srk-row" data-t="{esc(r.get("type") or "")}">
  <div class="srk-rank">{i}</div>
  <div class="srk-main">
    <div class="srk-head"><span class="srk-name">{esc(r["icon"])} {esc(r["name"])}</span>{cat}</div>
    <p class="srk-note">{esc(r["note"])}</p>
    <div class="srk-links">{"".join(links)}</div>
  </div>
  <div class="srk-score">
    <div class="srk-total">{tot}<small>総合</small></div>
    <div class="srk-sub">{_srk_meter("品質", r.get("q"))}{_srk_meter("価格", r.get("p"))}</div>
  </div>
</li>""")

    present = [t for t in ("apparel", "shoes", "bags")
               if any(r.get("type") == t for r in rows)]
    chips = ['<button class="srk-chip" data-t="" aria-pressed="true">すべて</button>']
    for t in present:
        chips.append(f'<button class="srk-chip" data-t="{t}" '
                     f'aria-pressed="false">{SRK_TYPE_JA[t]}</button>')

    desc = (f"PANDORA が品質・価格・総合の3点で評価した仕入れ業者 {len(rows)} 社の順位表。"
            f"うち {linked} 社は PANDORA のカタログに取扱商品があります。")
    out_dir.mkdir(parents=True, exist_ok=True)
    html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>優秀セラーリスト — {len(rows)}社の評価 | PANDORA</title>
<meta name="description" content="{esc(desc[:150])}">
<link rel="canonical" href="{DOMAIN}/sellers/">
{FONTS}
{SELLER_THEME_JS}
<style>{SHARED_CSS}{SELLERS_RANK_CSS}</style>
</head>
<body>
{NAV_HTML}
<div class="wrap">
  <h1>優秀セラーリスト</h1>
  <p class="sub">{esc(desc)}<br>評価は PANDORA 独自のもので、満点は100です。</p>
  <div class="srk-filter" id="srk-filter">{"".join(chips)}</div>
  <ol class="srk-list">{"".join(items)}</ol>
  <p class="srk-empty" id="srk-none" style="display:none">該当するセラーがありません。</p>
  <a class="more-link" href="/seller/">在庫のあるセラー一覧へ</a>
  <a class="more-link" href="/catalog" style="margin-left:8px">全カタログへ</a>
</div>
{FOOTER_HTML}
{SRK_JS}
</body>
</html>"""
    write_html(out_dir / "index.html", html)
    print(f"  [sellers] 優秀セラーリスト {len(rows)} 社"
          f"（うち取扱あり {linked} 社／外部リンクのみ {len(rows) - linked} 社）")
    if dups:
        print(f"    ▲同じ Yupoo を指す行がある: {', '.join(sorted(dups))}"
              f" — xlsx の URL を直すまで、別の業者が同じページへ飛ぶ")

# ── 4. ラグジュアリーページ ──────────────────────────────────────────
def build_luxury_page(products, out_dir):
    from collections import defaultdict
    out_dir.mkdir(parents=True, exist_ok=True)

    luxury_products = [p for p in products if p.get("brand") in LUXURY_BRANDS]
    if not luxury_products:
        print("  [luxury] 対象商品なし（スキップ）")
        return

    by_brand = defaultdict(list)
    for p in luxury_products:
        by_brand[p["brand"]].append(p)

    # ブランドカード HTML
    brand_cards_html = ""
    for brand, items in sorted(by_brand.items(), key=lambda x: -len(x[1])):
        slug = slugify(brand)
        thumb = next((abs_img(p["image"]) for p in items if p.get("image") and p["image"] != "null"), "")
        thumb_html = (f'<img src="{esc(thumb)}" alt="{esc(brand)}" loading="lazy" referrerpolicy="no-referrer">'
                      if thumb else f'<div class="brand-noimag">{esc(brand)}</div>')
        brand_cards_html += f"""<a class="brand-card" href="/brand/{slug}/">
  <div class="brand-thumb">{thumb_html}</div>
  <div class="brand-info">
    <div class="brand-name">{esc(brand)}</div>
    <div class="brand-count">{len(items)} items</div>
  </div>
</a>"""

    # 注目商品（画像あり・各ブランドから均等に・ブランド横断インターリーブ・最大96件）
    FEATURED_MAX = 96
    pools = {}
    for brand, items in by_brand.items():
        # Oopbuy に変換できたものだけを注目商品にする。元URLへ落ちた商品
        # （商品IDが読めなかった約3%）をトップに出しても報酬にならないため。
        pool = [p for p in items
                if p.get("image") and p["image"] != "null" and oopbuy.to_oopbuy(oopbuy.source_url(p))]
        if pool:
            pools[brand] = pool
    order = sorted(pools, key=lambda b: -len(pools[b]))  # 件数の多いブランド順
    featured = []
    while len(featured) < FEATURED_MAX:
        progressed = False
        for brand in order:
            if pools[brand]:
                featured.append(pools[brand].pop(0))
                progressed = True
                if len(featured) >= FEATURED_MAX:
                    break
        if not progressed:
            break
    cards_html = "\n".join(make_card_html(p) for p in featured)

    html = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LUXURY — ハイブランドレプリカ | PANDORA</title>
<meta name="description" content="Balenciaga・Off-White・Amiri・Chrome Hearts など厳選ハイブランドのレプリカを掲載。{len(luxury_products)}点のラグジュアリーアイテム。">
<meta property="og:title" content="LUXURY | PANDORA">
<meta property="og:type" content="website">
<meta property="og:url" content="{DOMAIN}/luxury/">
<link rel="canonical" href="{DOMAIN}/luxury/">
{FONTS}
<script>
/* 配色（明/暗）。描画前に適用するので head に置く。
   保存が無いときは OS の設定に従い、ボタンで選んだら以後そちらを優先する。 */
(function(){{
  var d=document.documentElement;
  function ap(t){{
    d.dataset.theme=t;
    var b=document.getElementById('theme-btn');
    if(b){{
      var k=(t==='dark');
      b.textContent=k?'☀️':'🌙';
      b.title=k?'明るい配色にする':'暗い配色にする';
      b.setAttribute('aria-label',b.title);
      b.setAttribute('aria-pressed',k?'true':'false');
    }}
  }}
  var t=null;
  try{{t=localStorage.getItem('pdra_theme');}}catch(e){{}}
  if(t!=='dark'&&t!=='light'){{
    t=(window.matchMedia&&matchMedia('(prefers-color-scheme:dark)').matches)?'dark':'light';
  }}
  ap(t);
  window.toggleTheme=function(){{
    var n=(d.dataset.theme==='dark')?'light':'dark';
    try{{localStorage.setItem('pdra_theme',n);}}catch(e){{}}
    ap(n);
  }};
  /* ボタンは head の時点では無いので、出てきてから見た目を合わせる */
  document.addEventListener('DOMContentLoaded',function(){{ap(d.dataset.theme||'light');}});
}})();
</script>
<style>{SHARED_CSS}{card_css()}
:root{{--gold:#d4af37;--gold2:#f0cc5a;--gold-bg:rgba(212,175,55,.08);--gold-border:rgba(212,175,55,.25)}}
.luxury-hero{{background:linear-gradient(160deg,#111 0%,#1a1500 100%);border-bottom:1px solid var(--gold-border);padding:56px 24px 48px;text-align:center}}
.luxury-hero h1{{font-size:42px;font-weight:800;letter-spacing:.04em;color:var(--gold);line-height:1}}
.luxury-hero p{{color:var(--muted2);font-size:14px;margin-top:12px;letter-spacing:1px}}
.luxury-hero .total{{display:inline-block;margin-top:16px;font-size:11px;font-weight:700;letter-spacing:2px;color:var(--gold);border:1px solid var(--gold-border);padding:6px 18px;border-radius:999px;background:var(--gold-bg)}}
.section-title{{font-size:22px;font-weight:800;letter-spacing:-.01em;color:var(--gold);margin:40px 0 16px}}
.brand-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px;margin-bottom:48px}}
.brand-card{{background:var(--s1);border:1px solid var(--gold-border);border-radius:10px;overflow:hidden;display:flex;flex-direction:column;transition:border-color .2s}}
.brand-card:hover{{border-color:var(--gold)}}
.brand-thumb{{aspect-ratio:4/3;overflow:hidden;background:var(--s2)}}
.brand-thumb img{{width:100%;height:100%;object-fit:cover;display:block}}
.brand-noimag{{width:100%;height:100%;display:flex;align-items:center;justify-content:center;font-size:9px;font-weight:800;letter-spacing:1px;color:var(--gold);text-transform:uppercase;text-align:center;padding:8px}}
.brand-info{{padding:10px 12px}}
.brand-name{{font-size:12px;font-weight:800;letter-spacing:.5px;color:var(--text)}}
.brand-count{{font-size:10px;color:var(--gold);margin-top:3px;font-weight:600}}
.tag-brand{{background:rgba(212,175,55,.1);color:var(--gold);border-color:var(--gold-border)}}
</style>
</head>
<body>
{NAV_HTML}
<div class="luxury-hero">
  <h1>LUXURY</h1>
  <p>厳選ハイブランド・レプリカコレクション</p>
  <span class="total">{len(luxury_products)} ITEMS · {len(by_brand)} BRANDS</span>
</div>
<div class="wrap">
  <div class="section-title">BRANDS</div>
  <div class="brand-grid">{brand_cards_html}</div>
  <div class="section-title">FEATURED</div>
  <div class="grid">{cards_html}</div>
  <div style="text-align:center;margin-top:28px">
    <a href="/catalog" style="font-size:12px;font-weight:700;color:var(--gold);border:1px solid var(--gold-border);padding:10px 24px;border-radius:6px;display:inline-block">全カタログを見る &rarr;</a>
  </div>
</div>
{FOOTER_HTML}
</body>
</html>"""
    write_html(out_dir / "index.html", html)
    print(f"  [luxury] {len(by_brand)} ブランド / {len(luxury_products)} 件")

# ── 5. sitemap.xml ───────────────────────────────────────────────────
def build_sitemap(products, out_path: Path, uids=None):
    today = time.strftime("%Y-%m-%d")

    # 商品の <lastmod> は**ページが実際に変わった日**。
    #
    # 2026-12-17 まではここに無条件で today を入れていた。商品が1件も
    # 変わっていなくても、日付をまたいで1回ビルドすれば 19,217行が全部
    # 書き換わる。生成物をコミットしている構成なので、その差分が毎回
    # 履歴に積まれていた（.git は既に2GB）。検索エンジンにも「全商品が
    # 今日更新された」と毎日申告することになり、lastmod としての意味が無い。
    #
    # products.json に「その商品が最後に変わった日」は無い（日付らしき項目は
    # sku_fetched だけで、36.9% にしか無く、中身も SKU を取った日）。そこで
    # **前回の sitemap.xml を引き継ぐ**:
    #   ページの中身が変わった商品（write_html が CHANGED_HTML に入れた）
    #   と、前回に無い商品だけ today。残りは前回の日付をそのまま使う。
    #
    # sitemap.xml が無い（新規クローン）ときは全部 today。リポジトリには
    # sitemap.xml が入っているので、Pages 側でビルドしても引き継がれる。
    prev = {}
    if out_path.exists():
        prev = dict(re.findall(
            r"<loc>[^<]*/products/([^<]+)</loc><lastmod>(\d{4}-\d{2}-\d{2})</lastmod>",
            out_path.read_text(encoding="utf-8")))

    urls = [
        f"  <url><loc>{DOMAIN}/</loc><changefreq>daily</changefreq><priority>1.0</priority></url>",
        f"  <url><loc>{DOMAIN}/catalog</loc><changefreq>daily</changefreq><priority>0.9</priority></url>",
        f"  <url><loc>{DOMAIN}/luxury/</loc><changefreq>weekly</changefreq><priority>0.9</priority></url>",
    ]
    # カテゴリ
    cats = {p["type"] for p in products if p.get("type")}
    for cat in sorted(cats):
        urls.append(f'  <url><loc>{DOMAIN}/category/{slugify(cat)}/</loc><changefreq>weekly</changefreq><priority>0.8</priority></url>')
    # ブランド（一覧 /brand/ は 2026-12-19 まで 404 だった。索引を作ったので載せる）
    urls.append(f'  <url><loc>{DOMAIN}/brand/</loc><changefreq>weekly</changefreq><priority>0.7</priority></url>')
    brands = {p["brand"] for p in products if p.get("brand")}
    for brand in sorted(brands):
        urls.append(f'  <url><loc>{DOMAIN}/brand/{slugify(brand)}/</loc><changefreq>weekly</changefreq><priority>0.7</priority></url>')
    # セラー（屋号。uufinds は出どころなので除く）
    urls.append(f'  <url><loc>{DOMAIN}/seller/</loc><changefreq>weekly</changefreq><priority>0.7</priority></url>')
    # 優秀セラーリスト。評価の JSON を入れたときだけ実在するので、
    # ページが出来ているかを見てから載せる（無い URL を申告しない）。
    if (ROOT / "sellers" / "index.html").exists():
        urls.append(f'  <url><loc>{DOMAIN}/sellers/</loc><changefreq>weekly</changefreq><priority>0.7</priority></url>')
    sellers = {p["seller"] for p in products if p.get("seller") and p["seller"] != "uufinds"}
    for s in sorted(sellers):
        urls.append(f'  <url><loc>{DOMAIN}/seller/{slugify(s)}/</loc><changefreq>weekly</changefreq><priority>0.6</priority></url>')
    # 商品
    seen_aid = set()
    for p in products:
        # 実際に生成したページだけを載せる（存在しないURLを申告しないため）。
        # 1つの Yupoo アルバムに複数商品が入ることがあるので重複も排除する。
        aid = product_uid(p)
        if aid and (uids is None or aid in uids) and aid not in seen_aid:
            seen_aid.add(aid)
            page = ROOT / "products" / f"{aid}.html"
            lastmod = today if (page_changed(page) or aid not in prev) \
                            else prev[aid]
            urls.append(f'  <url><loc>{DOMAIN}/products/{aid}</loc><lastmod>{lastmod}</lastmod><changefreq>monthly</changefreq><priority>0.6</priority></url>')

    xml = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    xml += "\n".join(urls) + "\n</urlset>"
    out_path.write_text(xml, encoding="utf-8")
    moved = sum(1 for a in seen_aid
                if page_changed(ROOT / "products" / f"{a}.html") or a not in prev)
    print(f"  [sitemap] {len(urls)} URL → sitemap.xml"
          f"（lastmod を今日にしたのは {moved:,} 件。残りは前回の日付を引き継ぎ）")

# ── 5. robots.txt ────────────────────────────────────────────────────
def build_robots(out_path: Path):
    out_path.write_text(
        f"User-agent: *\nAllow: /\nSitemap: {DOMAIN}/sitemap.xml\n",
        encoding="utf-8"
    )
    print("  [robots] robots.txt 生成")

# ── 6. index.html にトップ商品を埋め込み ─────────────────────────────
def patch_index(products):
    index_path = ROOT / "index.html"
    if not index_path.exists():
        print("  [index] index.html が見つかりません（スキップ）")
        return

    # カテゴリ別に均等に選んで多様性を確保
    from collections import defaultdict
    CAT_ORDER = ["SNEAKERS","HOODIES","T-SHIRTS","JACKETS","JEANS","PANTS","SHORTS","SWEATERS","TOPS","SHIRTS","BAGS","WALLETS","CARDHOLDERS","BELTS","ACCESSORIES"]
    by_cat = defaultdict(list)
    for p in products:
        t = p.get("type","")
        if p.get("image") and p["image"] != "null" and t and oopbuy.to_oopbuy(oopbuy.source_url(p)):
            by_cat[t].append(p)
    cats_sorted = [c for c in CAT_ORDER if c in by_cat] + [c for c in by_cat if c not in CAT_ORDER]
    featured = []
    used_brands = set()
    seen_ids = set()

    def take(cat, avoid_used_brands):
        """そのカテゴリから1件選ぶ。既に出したブランドは避ける。

        カテゴリだけで分散させても、products.json の先頭に並ぶセラーが
        全カテゴリの1番目を占めてトップが1ブランドだらけになる
        （実測: 12枠のうち10枠が Broken Planet だった）。
        """
        items = by_cat.get(cat, [])
        pool = [p for p in items if p.get("price_jpy")] or items
        for p in pool:
            if id(p) in seen_ids:
                continue
            if avoid_used_brands and (p.get("brand") or "") in used_brands:
                continue
            return p
        return None

    # 1周目: カテゴリごとに1件ずつ、ブランドも重ねない
    for cat in cats_sorted:
        p = take(cat, True)
        if p:
            featured.append(p)
            seen_ids.add(id(p))
            used_brands.add(p.get("brand") or "")
    # 2周目: 枠が余っていればブランドの重複を許して埋める
    for cat in cats_sorted:
        if len(featured) >= 12:
            break
        p = take(cat, False)
        if p:
            featured.append(p)
            seen_ids.add(id(p))
    featured = featured[:12]
    if not featured:
        print("  [index] 特集商品なし（スキップ）")
        return

    cards = "\n".join(make_card_html(p) for p in featured)
    static_block = f"""
<!-- SSG: 静的埋め込みコンテンツ（SEO用 / JSオフ対応） -->
<section id="static-products" aria-label="注目商品">
<style>
#static-products{{position:relative;z-index:1;max-width:1430px;margin:0 auto;padding:0 14px 48px}}
#static-products h2{{font-size:20px;font-weight:800;letter-spacing:-.01em;color:var(--muted2);margin-bottom:16px}}
{card_css()}
</style>
<h2>注目商品</h2>
<div class="grid">{cards}</div>
<div style="text-align:center;margin-top:24px">
  <a href="/catalog" style="font-size:12px;font-weight:700;color:var(--accent);border:1px solid var(--border2);padding:10px 24px;border-radius:23px;display:inline-block">全カタログを見る &rarr;</a>
</div>
</section>
<!-- /SSG -->
"""

    content = index_path.read_text(encoding="utf-8")

    # 既存の埋め込みブロックを置換
    content = re.sub(
        r"<!-- SSG:.*?<!-- /SSG -->",
        static_block.strip(),
        content,
        flags=re.DOTALL
    )

    # 初回なら <footer> の直前に挿入
    if "<!-- SSG:" not in content:
        content = content.replace("<footer>", static_block + "\n<footer>", 1)

    write_html(index_path, content)
    print(f"  [index] トップ {len(featured)} 件を index.html に埋め込み")

# ── 7. カテゴリ別JSON分割（PR10: lazy load用） ──────────────────────
def split_products_json(products, updated):
    """
    data/cat/{type_slug}.json を生成する。
    catalog.html が ?cat=TYPE の時だけこれをフェッチ → 初回転送量を大幅削減。
    - purchase / kakobuy は除外し、代わりに oopbuy（購入リンク）を入れる
    - price_cny も除外（price_jpy に変換済み）

    kakobuy を外して oopbuy を入れる理由（2026-12-08）:
      以前は purchase を外して kakobuy を残していた（-9% サイズ）。kakobuy は
      元URLを ?url= に包んでいたので、catalog-ui.js の channelOf() はそこから
      元URLを取り出して仕入先（Weidian/Taobao/Tmall/1688）を判定できた。
      Oopbuy のリンクは元URLを含まないので同じ手が使えない。そこで仕入先は
      ビルド時に 1 文字（c）に畳んでここで渡す。purchase を戻す（+9%）より軽い。
      c を落とすと仕入先の絞り込みが黙って全部「該当なし」になる。
    """
    from collections import defaultdict
    cat_dir = ROOT / "data" / "cat"
    cat_dir.mkdir(parents=True, exist_ok=True)

    EXCLUDE = {"purchase", "price_cny", "kakobuy"}
    by_cat = defaultdict(list)
    for p in sorted(products, key=lambda p: 0 if p.get("price_jpy") else 1):
        cat = p.get("type") or "other"
        slim = {k: v for k, v in p.items() if k not in EXCLUDE}
        slim["oopbuy"] = oopbuy.buy_link(p)
        letter = oopbuy.channel_letter(p)
        if letter:
            slim["c"] = letter
        by_cat[cat].append(slim)

    sizes = []
    for cat, items in by_cat.items():
        slug = cat.lower().replace("-", "_").replace(" ", "_")
        payload = json.dumps(
            {"type": cat, "count": len(items), "updated": updated, "products": items},
            ensure_ascii=False, separators=(',', ':')
        )
        out_path = cat_dir / f"{slug}.json"
        out_path.write_text(payload, encoding="utf-8")
        sizes.append((cat, len(items), len(payload) // 1024))

    # カテゴリ一覧メタ（件数のみ、nav 描画用）
    CAT_ORDER = ["SNEAKERS","HOODIES","T-SHIRTS","JACKETS","JEANS","PANTS","SHORTS",
                 "SWEATERS","TOPS","SHIRTS","BAGS","WALLETS","CARDHOLDERS","BELTS","ACCESSORIES"]
    sorted_cats = (
        [c for c in CAT_ORDER if c in by_cat] +
        sorted(c for c in by_cat if c not in CAT_ORDER)
    )
    cats_meta = [{"type": c, "count": len(by_cat[c]), "slug": c.lower().replace("-","_").replace(" ","_")} for c in sorted_cats]
    (ROOT / "data" / "cats_meta.json").write_text(
        json.dumps({"total": len(products), "categories": cats_meta}, ensure_ascii=False, separators=(',', ':')),
        encoding="utf-8"
    )

    print(f"  [split] {len(by_cat)} カテゴリ → data/cat/")
    for cat, cnt, kb in sorted(sizes, key=lambda x: -x[1])[:5]:
        print(f"    {cat}: {cnt}件 / {kb}KB")


def build_headers():
    """Cloudflare Pages 用 _headers（Cache-Control）

    注意: _headers はリクエストパスで照合する。Pages は /catalog.html を
    /catalog へ 308 するので、利用者が実際に叩くのは拡張子なしの方。
    拡張子つきの規則だけでは当たらないので両方書く。
    ここを直さずに _headers を手で書き換えても、次のビルドで消える。

    JS の規則はファイル名を直書きせず、ページの <script src="/x.js"> から
    引く。直書きしていたせいで /oopbuy-link.js を書き漏らした（検査項目17）。
    """
    js = []
    for page in ("index.html", "catalog.html", "search.html",
                 "tools.html", "converter.html", "admin.html"):
        path = ROOT / page
        if not path.exists():
            continue
        for src in re.findall(r'<script[^>]+src="/([^"?]+\.js)"',
                              path.read_text(encoding="utf-8")):
            if src not in js:
                js.append(src)
    js_rules = ""
    if js:
        js_rules = ("# HTML と同じ扱いにする。"
                    "長く残ると新しい HTML に古い JS が当たって壊れる\n")
        for f in js:
            js_rules += "/%s\n  Cache-Control: no-cache, must-revalidate\n" % f

    headers = """\
# Cloudflare Pages Cache-Control
#
# 拡張子なしと拡張子つきの両方を書く理由は build_headers() の説明を見ること。
/
  Cache-Control: no-cache, must-revalidate
/catalog
  Cache-Control: no-cache, must-revalidate
/search
  Cache-Control: no-cache, must-revalidate
/catalog.html
  Cache-Control: no-cache, must-revalidate
/index.html
  Cache-Control: no-cache, must-revalidate
/search.html
  Cache-Control: no-cache, must-revalidate
%(js_rules)s/products.json
  Cache-Control: public, max-age=3600, stale-while-revalidate=86400
/data/*.json
  Cache-Control: public, max-age=3600, stale-while-revalidate=86400
/data/cat/*.json
  Cache-Control: public, max-age=3600, stale-while-revalidate=86400
/products/*
  Cache-Control: public, max-age=86400, stale-while-revalidate=604800
/images/*
  Cache-Control: public, max-age=2592000
/category/*
  Cache-Control: public, max-age=3600, stale-while-revalidate=86400
/brand/*
  Cache-Control: public, max-age=3600, stale-while-revalidate=86400
/luxury/*
  Cache-Control: public, max-age=3600, stale-while-revalidate=86400
""" % {"js_rules": js_rules}
    (ROOT / "_headers").write_text(headers, encoding="utf-8")
    print("  [headers] _headers 生成完了")


# ── 商品ルックアップJSON生成 ────────────────────────────────────────────
def generate_lookup_json(products: list):
    by_album = {}
    by_item  = {}
    for p in products:
        row = [
            p.get("title", "")[:80],
            p.get("brand", ""),
            p.get("type", ""),
            p.get("image", ""),
            p.get("price_cny") or "",
            p.get("price_jpy") or "",
            p.get("weight_g") or "",
            p.get("volume_cm") or "",
            oopbuy.buy_link(p),
            oopbuy.source_url(p),
        ]
        yupoo = p.get("yupoo", "")
        if yupoo:
            m = re.search(r'/albums?/(\d+)', yupoo)
            if m:
                by_album[m.group(1)] = row
        # 商品ID索引。weidian/taobao/tmall/1688 の読み取りは oopbuy.source_of に
        # まとめた（Oopbuy のリンクを作るのに同じ解析が要るので、2 つ持たない）。
        # purchase が空で kakobuy だけの商品 1,334 件もこれで索引に入る。
        got = oopbuy.source_of(oopbuy.source_url(p))
        if got:
            by_item[got[1]] = row

        purchase = p.get("purchase", "")
        if purchase:
            try:
                parsed = urlparse(purchase)
                netloc = parsed.netloc.lower()
                if "jadeship.com" in netloc:
                    # jadeship universal link: /item/{weidian|taobao|1688}/{id}
                    m = re.search(r'/item/(?:weidian|taobao|1688)/(\w+)', parsed.path)
                    if m:
                        by_item[m.group(1)] = row
            except Exception:
                pass
    lookup = {"a": by_album, "i": by_item}
    out_path = ROOT / "product-lookup.json"
    out_path.write_text(json.dumps(lookup, ensure_ascii=False, separators=(",", ":")), "utf-8")

    # /popular/ ページ用の軽量lookup（album_id → 商品データ）
    pop_lookup = {}
    for p in products:
        yupoo = p.get("yupoo", "")
        m = re.search(r'/albums?/(\d+)', yupoo)
        if not m:
            continue
        pop_lookup[m.group(1)] = {
            "t": (p.get("title","") or "")[:80],
            "b": p.get("brand","") or "",
            "i": p.get("image","") or "",
            "p": p.get("price_jpy"),
            "k": oopbuy.buy_link(p),
            "y": yupoo,
        }
    (ROOT / "data" / "popular-lookup.json").write_text(
        json.dumps(pop_lookup, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8"
    )
    print(f"  [popular-lookup] {len(pop_lookup)} items → data/popular-lookup.json")
    print(f"  [lookup] {len(by_album)} albums / {len(by_item)} items → product-lookup.json")


# ── 商品数の注入（index.html / tools.html を実数に同期） ──────────────
def patch_counts(products):
    """表示用の商品数を index.html / tools.html に注入して全ページで一致させる。"""
    count = len(products)
    cstr = f"{count:,}"
    # 「N件超」は「それ以上ある」という言い方なので、千の位で切り捨てる。
    # 実数をそのまま入れると「19,779件超」と、超えていない数を超えたと書くことになる。
    over = f"{(count // 1000) * 1000:,}"
    # index.html / catalog.html: "X,XXX アイテム掲載中" と "X,XXX件超"
    #   「3,000件超」が meta description と og:description に残っていた。
    #   検索結果に出る文言なので実数に合わせる。
    for name in ("index.html", "catalog.html"):
        fp = ROOT / name
        if not fp.exists():
            continue
        c = fp.read_text(encoding="utf-8")
        c2 = re.sub(r"[\d,]+\s*アイテム掲載中", f"{cstr} アイテム掲載中", c)
        c2 = re.sub(r"[\d,]+\s*件超", f"{over}件超", c2)
        # 帯の「優秀セラー N社」。**手で書かないこと。** 評価を足し引きすると
        # 黙って古くなる（ヒーローの #stat-count が誰も更新しない 8,015 の
        # まま残っていたのと同じ筋）。正本は data/seller-ratings.json。
        rsrc = ROOT / RATINGS_JSON
        if rsrc.exists():
            n = len(json.loads(rsrc.read_text(encoding="utf-8")).get("sellers", []))
            c2 = re.sub(r"<!--SELLERCOUNT-->.*?<!--/SELLERCOUNT-->",
                        f"<!--SELLERCOUNT-->{n:,}<!--/SELLERCOUNT-->", c2, flags=re.DOTALL)
        if c2 != c:
            fp.write_text(c2, encoding="utf-8")
    # tools.html: 商品数 + カタログ誘導サムネイル
    tp = ROOT / "tools.html"
    if tp.exists():
        c = tp.read_text(encoding="utf-8")
        c = re.sub(r"<!--COUNT-->.*?<!--/COUNT-->", f"<!--COUNT-->{cstr}<!--/COUNT-->", c, flags=re.DOTALL)
        # カテゴリごとに1枚ずつ画像付き商品を選んでサムネイル化
        from collections import defaultdict
        CAT_ORDER = ["SNEAKERS","JACKETS","T-SHIRTS","HOODIES","PANTS","BAGS","SWEATERS","ACCESSORIES"]
        by_cat = defaultdict(list)
        for p in products:
            img = p.get("image","")
            if img and img != "null" and img.startswith("http") and p.get("type"):
                by_cat[p["type"]].append(p)
        thumbs = []
        for cat in CAT_ORDER:
            pool = [p for p in by_cat.get(cat, []) if p.get("price_jpy")] or by_cat.get(cat, [])
            if pool:
                thumbs.append(esc(pool[0]["image"]))
        if thumbs:
            imgs = "".join(f'<img src="{u}" alt="" loading="lazy" referrerpolicy="no-referrer">' for u in thumbs)
            c = re.sub(r"<!--THUMBS-->.*?<!--/THUMBS-->", f"<!--THUMBS-->{imgs}<!--/THUMBS-->", c, flags=re.DOTALL)
        tp.write_text(c, encoding="utf-8")
    print(f"  [counts] 商品数 {cstr} を index.html / tools.html に注入")


# ── メイン ──────────────────────────────────────────────────────────
# Cloudflare Pages が実際に配信するファイル数。
# 生成物は .gitignore してあり、Pages 側のビルドコマンドで作り直される。
GEN_PATHS = ("products", "category", "brand", "luxury", "popular", "data/cat",
             "sitemap.xml", "robots.txt", "_headers", "product-lookup.json",
             "data/cats_meta.json", "data/popular-lookup.json")


def count_deploy_files():
    """(合計, 追跡ファイル数, 生成ファイル数) を返す。gitが使えなければ (None, None, None)。

    生成物をコミットしている構成と、.gitignore して Pages 側でビルドする構成の
    どちらでも正しく数える必要がある。追跡分と生成分は重なりうるので
    （前者の構成では完全に重なる）、単純に足すと二重計上になる。集合の和で数える。
    """
    import subprocess
    try:
        # -z にするのは、git が非ASCIIのパスを "..." でクォートして返すのを避けるため
        r = subprocess.run(["git", "-c", "safe.directory=*", "ls-files", "-z",
                            "--cached", "--others", "--exclude-standard"],
                           cwd=str(ROOT), capture_output=True, timeout=120, check=True)
    except Exception:
        return None, None, None
    tracked = {x.decode("utf-8", "replace") for x in r.stdout.split(bytes([0])) if x}

    gen = set()
    for g in GEN_PATHS:
        path = ROOT / g
        if path.is_file():
            gen.add(g)
        elif path.is_dir():
            for dirpath, _, filenames in os.walk(path):
                rel = os.path.relpath(dirpath, ROOT).replace(os.sep, "/")
                for fn in filenames:
                    gen.add(f"{rel}/{fn}")

    return len(tracked | gen), len(tracked), len(gen)


def main():
    global DOMAIN
    parser = argparse.ArgumentParser()
    parser.add_argument("--domain", default=DOMAIN, help="サイトのドメイン（例: https://example.com）")
    parser.add_argument("--product-page-limit", type=int, default=19800,
                        help="商品ページの生成上限。Cloudflare Pages 無料プランは1サイト20,000ファイルまで。"
                             "有料プラン(100,000)なら 0 を渡して無制限にできる")
    args = parser.parse_args()
    DOMAIN = args.domain.rstrip("/")

    load_page_hashes()   # 前回のページの指紋。sitemap の lastmod に使う

    data     = json.loads((ROOT / "products.json").read_text(encoding="utf-8"))
    products = data.get("products", [])

    # Taobao購入リンクがあるが価格未取得の商品は除外（削除済みリスティング）
    def _is_taobao(url: str) -> bool:
        return bool(url) and "taobao.com" in urlparse(url).netloc.lower()
    before = len(products)
    products = [
        p for p in products
        if not (_is_taobao(p.get("purchase", "")) and not p.get("price_jpy"))
    ]
    print(f"[build] {len(products)} 件の商品を処理中... (domain: {DOMAIN})")
    print(f"  (Taobao削除済み除外: {before - len(products)} 件)")

    targets  = select_product_pages(products, args.product_page_limit)
    skipped  = sum(1 for p in products if product_uid(p)) - len(targets)
    if skipped > 0:
        print(f"  (商品ページ上限 {args.product_page_limit} のため {skipped} 件はページ化せず"
              f"、カタログ側のみで表示)")
    made = build_product_pages(targets, ROOT / "products")
    build_product_index(ROOT / "products", ROOT / "data" / "product-pages.json")
    _css_n = build_product_css(ROOT / "product.css")
    print(f"  (/product.css {_css_n:,} バイトを 1本だけ置く。以前は全ページに埋めていた)")
    sync_shared_css()      # 手書きページの配色・カードCSSを正本に合わせる
    build_category_pages(products, ROOT / "category")
    build_brand_pages(products, ROOT / "brand")
    build_seller_pages(products, ROOT / "seller")
    build_sellers_ranking(products, ROOT / "sellers")
    build_luxury_page(products, ROOT / "luxury")
    build_popular_page(products, ROOT / "popular")
    build_sitemap(products, ROOT / "sitemap.xml", uids=made)
    build_robots(ROOT / "robots.txt")
    split_products_json(products, data.get("updated", ""))
    build_headers()
    patch_index(products)
    patch_counts(products)
    generate_lookup_json(products)
    save_page_hashes()   # **全部書き終わってから。** patch_index が最後に書く

    # products.json をminify化（モバイルロード高速化）
    pjson_path = ROOT / "products.json"
    pjson_path.write_text(
        json.dumps(data, ensure_ascii=False, separators=(',', ':')),
        encoding="utf-8"
    )
    size_mb = pjson_path.stat().st_size / 1024 / 1024
    print(f"  [minify] products.json: {size_mb:.1f} MB")

    # Cloudflare Pages のファイル数上限（無料 20,000 / 有料 100,000）を確認する。
    # Pages はリポジトリをチェックアウトしてからビルドするので、配信されるのは
    #   「Gitが追跡しているファイル」＋「このスクリプトが生成したファイル」
    # だけ。ローカルには .gitignore 済みのファイル（images/ の24,000件など）が
    # 残っているため、単純に os.walk で数えると実際のデプロイ数と合わない。
    nfiles, n_tracked, n_gen = count_deploy_files()
    if nfiles is None:
        print("  [files] ファイル数を確認できませんでした（gitが使えない）")
        nfiles = 0
    else:
        print(f"  [files] デプロイ対象ファイル数: {nfiles:,} "
              f"（追跡 {n_tracked:,} + 生成 {n_gen:,}）")
    if nfiles >= 20000:
        print("  ★無料プランの上限 20,000 を超えています。"
              "--product-page-limit を下げるか、有料プラン（100,000）が必要です")
    elif nfiles >= 19000:
        print(f"  ▲無料プラン上限 20,000 まで残り {20000 - nfiles:,} 件。"
              f"商品を増やす前に --product-page-limit の調整か有料プランの検討が必要")
    else:
        print(f"  無料プラン上限 20,000 まで残り {20000 - nfiles:,}")

    print(f"\n[build] 完了！")

if __name__ == "__main__":
    main()
